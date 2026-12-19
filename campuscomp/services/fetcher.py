"""礼貌抓取器：请求头、请求间隔、robots.txt 和可选 Playwright。"""
from __future__ import annotations

import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import requests


class FetchError(RuntimeError):
    """网络请求或 robots.txt 检查失败。"""


class PoliteFetcher:
    """简单但完整的合规抓取封装。

    合规提醒：
    - 仅用于公开、允许学习采集的页面；不绕过登录、验证码或访问控制；
    - 所有请求都使用明确的 User-Agent，并按来源配置保持请求间隔；
    - HTTP 来源默认检查 robots.txt，禁止路径直接暂停；
    - 课堂演示不应对任何网站进行高频、批量或商业转载。
    """

    def __init__(self, source: dict, defaults: dict):
        self.source = source
        self.user_agent = (
            source.get("user_agent")
            or defaults.get("user_agent")
            or "CampusCompCourseBot/1.0"
        )
        # robots.txt 的专属规则一般写成 `User-agent: CampusCompCourseBot`，
        # 而 HTTP User-Agent 里还会带浏览器兼容字段。检查 robots 时使用
        # 机器人名称，避免专属规则被浏览器字段“绕过”。
        if source.get("robots_user_agent") or defaults.get("robots_user_agent"):
            self.robots_user_agent = (
                source.get("robots_user_agent")
                or defaults.get("robots_user_agent")
            )
        elif "CampusCompCourseBot" in self.user_agent:
            self.robots_user_agent = "CampusCompCourseBot"
        else:
            self.robots_user_agent = self.user_agent
        self.min_interval = float(
            source.get(
                "request_interval_seconds",
                defaults.get("request_interval_seconds", 1.0),
            )
        )
        self.respect_robots = bool(
            source.get("respect_robots", defaults.get("respect_robots", True))
        )
        self.timeout = float(source.get("timeout_seconds", 15))
        self.max_bytes = int(source.get("max_bytes", 2_000_000))
        self.use_playwright = bool(source.get("use_playwright", False))
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5",
        })
        self._last_request_at = 0.0
        self._robots: RobotFileParser | None = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self) -> None:
        self.session.close()

    def _wait(self) -> None:
        if self.min_interval <= 0:
            return
        elapsed = time.monotonic() - self._last_request_at
        if self._last_request_at and elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)

    def _request(self, url: str):
        self._wait()
        try:
            response = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        finally:
            self._last_request_at = time.monotonic()
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code}: {url}")
        content = response.content
        if len(content) > self.max_bytes:
            raise FetchError(f"响应超过大小限制 {self.max_bytes} 字节: {url}")
        return response, content

    def _ensure_robots(self, url: str) -> None:
        if not self.respect_robots:
            return
        if self._robots is None:
            parts = urlsplit(url)
            robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
            self._wait()
            try:
                response = self.session.get(
                    robots_url, timeout=self.timeout, allow_redirects=True
                )
            except requests.RequestException as exc:
                raise FetchError(f"无法读取 robots.txt：{exc}") from exc
            finally:
                self._last_request_at = time.monotonic()
            parser = RobotFileParser()
            if response.status_code == 200:
                parser.parse(response.text.splitlines())
            elif response.status_code in {401, 403}:
                raise FetchError(f"robots.txt 拒绝访问: {robots_url}")
            elif response.status_code in {404, 410}:
                # 没有 robots.txt 时按通常约定视为未限制；它仍不是转载授权。
                parser.parse([])
            else:
                raise FetchError(f"robots.txt 返回 {response.status_code}: {robots_url}")
            self._robots = parser
        if not self._robots.can_fetch(self.robots_user_agent, url):
            raise FetchError(f"robots.txt 不允许抓取: {url}")

    @staticmethod
    def _decode(response, content: bytes) -> str:
        encoding = response.encoding
        if not encoding or encoding.lower() == "iso-8859-1":
            encoding = response.apparent_encoding or "utf-8"
        try:
            return content.decode(encoding, errors="replace")
        except LookupError:
            return content.decode("utf-8", errors="replace")

    def _playwright_get(self, url: str) -> str:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise FetchError(
                "该来源启用了 use_playwright，但未安装 playwright。"
                "请先运行：pip install -r requirements-playwright.txt && playwright install chromium"
            ) from exc
        self._wait()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                context = browser.new_context(
                    user_agent=self.user_agent,
                    locale="zh-CN",
                )
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(800)
                html = page.content()
                context.close()
                browser.close()
                return html
        except Exception as exc:
            raise FetchError(f"Playwright 抓取失败: {url}: {exc}") from exc
        finally:
            self._last_request_at = time.monotonic()

    def get_html(self, url: str) -> str:
        if urlsplit(url).scheme not in {"http", "https"}:
            raise FetchError(f"只允许 HTTP/HTTPS 页面: {url}")
        self._ensure_robots(url)
        if self.use_playwright:
            return self._playwright_get(url)
        response, content = self._request(url)
        return self._decode(response, content)
