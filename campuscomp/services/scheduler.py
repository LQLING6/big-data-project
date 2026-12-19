"""单进程自动抓取调度：每天固定时间启动一次爬虫，支持启动重试和缺失补跑。"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

from ..db import connect_db, database_path
from .crawler import CrawlBusy, start_crawl
from .sources import SourceConfigError, load_source_config


DEFAULT_AUTO_CRAWL_TIME = "08:30"


def parse_auto_crawl_time(value, default: str = DEFAULT_AUTO_CRAWL_TIME) -> tuple[int, int]:
    for candidate in (value, default):
        parts = str(candidate or "").strip().split(":")
        if len(parts) != 2:
            continue
        try:
            hour, minute = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        if 0 <= hour < 24 and 0 <= minute < 60:
            return hour, minute
    return 8, 30


def auto_crawl_sources(config) -> list[dict]:
    """自动抓取只使用明确启用的非教学样例来源。"""
    try:
        source_config = load_source_config(config)
    except SourceConfigError:
        return []
    return [
        source for source in source_config["sources"]
        if source.get("enabled", True)
        and source.get("auto_crawl", source.get("kind") != "fixture")
    ]


def next_auto_crawl_at(config, now: datetime | None = None) -> datetime | None:
    if not config.get("AUTO_CRAWL_ENABLED", True):
        return None
    hour, minute = parse_auto_crawl_time(config.get("AUTO_CRAWL_TIME"))
    now = now or datetime.now()
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def _has_auto_run_today(app, now: datetime) -> bool:
    connection = None
    try:
        connection = connect_db(database_path(app.config), autocommit=True)
        row = connection.execute(
            "SELECT 1 FROM crawl_run WHERE trigger = 'auto' "
            "AND substr(started_at, 1, 10) = ? LIMIT 1",
            (now.date().isoformat(),),
        ).fetchone()
        return row is not None
    except Exception:
        # 数据库尚未初始化或旧库未迁移时，不阻塞调度线程启动。
        return False
    finally:
        if connection is not None:
            connection.close()


def initial_auto_run_at(app, now: datetime | None = None) -> datetime | None:
    """决定启动后的第一次自动抓取时间。

    如果今天已经过了定时时间且今天还没有自动批次，启动后延迟一小段时间补跑；
    否则等待下一个定时点。补跑保证服务重启后不会漏掉当天更新。
    """
    if not app.config.get("AUTO_CRAWL_ENABLED", True):
        return None
    now = now or datetime.now()
    hour, minute = parse_auto_crawl_time(app.config.get("AUTO_CRAWL_TIME"))
    scheduled_today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if (
        app.config.get("AUTO_CRAWL_CATCH_UP", True)
        and now > scheduled_today
        and not _has_auto_run_today(app, now)
    ):
        delay = max(0, int(app.config.get("AUTO_CRAWL_STARTUP_DELAY_SECONDS", 20)))
        return now + timedelta(seconds=delay)
    return next_auto_crawl_at(app.config, now)


class AutoCrawler:
    def __init__(self, app):
        self.app = app
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.next_run_at: datetime | None = None
        self.last_attempt_at: datetime | None = None
        self.last_error = ""
        self.last_run_id: int | None = None
        hour, minute = parse_auto_crawl_time(app.config.get("AUTO_CRAWL_TIME"))
        self.time_label = f"{hour:02d}:{minute:02d}"

    def start(self) -> "AutoCrawler":
        self.next_run_at = initial_auto_run_at(self.app)
        self.thread = threading.Thread(
            target=self._loop, name="auto-crawler", daemon=True
        )
        self.thread.start()
        return self

    def _set_error(self, message: str) -> None:
        with self._lock:
            self.last_error = message[:500]
        print(f"[auto-crawl] {message}", flush=True)

    def _trigger(self) -> None:
        with self._lock:
            self.last_attempt_at = datetime.now()
        sources = auto_crawl_sources(self.app.config)
        source_ids = [source["id"] for source in sources]
        if not source_ids:
            self._set_error("没有启用自动抓取的来源，跳过本次任务")
            return
        attempts = max(1, int(self.app.config.get("AUTO_CRAWL_RETRY_ATTEMPTS", 2)))
        retry_delay = max(0, int(self.app.config.get("AUTO_CRAWL_RETRY_DELAY_SECONDS", 60)))
        for attempt in range(1, attempts + 1):
            try:
                run_id = start_crawl(self.app, source_ids, trigger="auto")
                with self._lock:
                    self.last_error = ""
                    self.last_run_id = run_id
                print(f"[auto-crawl] 已启动自动抓取批次 #{run_id}", flush=True)
                return
            except CrawlBusy as exc:
                self._set_error(f"自动抓取启动失败：{exc}")
            except Exception as exc:  # 配置错误、数据库异常等都需要记录，不能静默失败。
                self._set_error(f"自动抓取启动异常：{exc}")
            if attempt < attempts and retry_delay:
                print(
                    f"[auto-crawl] {retry_delay} 秒后进行第 {attempt + 1}/{attempts} 次尝试",
                    flush=True,
                )
                if self._stop.wait(retry_delay):
                    return

    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                next_run = self.next_run_at
            if next_run is None:
                return
            wait_seconds = (next_run - datetime.now()).total_seconds()
            if wait_seconds > 0 and self._stop.wait(wait_seconds):
                return
            if self._stop.is_set():
                return
            self._trigger()
            with self._lock:
                self.next_run_at = next_auto_crawl_at(
                    self.app.config, datetime.now()
                )

    def status(self) -> dict:
        with self._lock:
            return {
                "running": bool(self.thread and self.thread.is_alive()),
                "next_run_at": self.next_run_at,
                "last_attempt_at": self.last_attempt_at,
                "last_error": self.last_error,
                "last_run_id": self.last_run_id,
            }

    def stop(self) -> None:
        self._stop.set()
        if self.thread is not None:
            self.thread.join(timeout=2)


def start_auto_crawler(app) -> AutoCrawler | None:
    if not app.config.get("AUTO_CRAWL_ENABLED", True):
        return None
    existing = app.extensions.get("auto_crawler")
    if existing is not None:
        return existing
    crawler = AutoCrawler(app).start()
    app.extensions["auto_crawler"] = crawler
    return crawler


def auto_crawl_status(app) -> dict:
    config = app.config
    enabled = bool(config.get("AUTO_CRAWL_ENABLED", True))
    hour, minute = parse_auto_crawl_time(config.get("AUTO_CRAWL_TIME"))
    sources = auto_crawl_sources(config) if enabled else []
    crawler = app.extensions.get("auto_crawler")
    state = crawler.status() if crawler is not None else {}
    next_run = state.get("next_run_at")
    if enabled and next_run is None:
        next_run = next_auto_crawl_at(config)
    return {
        "enabled": enabled,
        "time_label": f"{hour:02d}:{minute:02d}",
        "source_ids": [source["id"] for source in sources],
        "source_names": [source.get("name", source["id"]) for source in sources],
        "next_run_at": next_run.isoformat(timespec="minutes") if next_run else None,
        "scheduler_running": bool(state.get("running")),
        "last_attempt_at": (
            state["last_attempt_at"].isoformat(timespec="minutes")
            if state.get("last_attempt_at") else None
        ),
        "last_error": state.get("last_error", ""),
        "last_run_id": state.get("last_run_id"),
        "retry_attempts": max(1, int(config.get("AUTO_CRAWL_RETRY_ATTEMPTS", 2))),
        "retry_delay_seconds": max(
            0, int(config.get("AUTO_CRAWL_RETRY_DELAY_SECONDS", 60))
        ),
        "source_retries": max(0, int(config.get("CRAWL_SOURCE_RETRIES", 1))),
        "refresh_existing": bool(config.get("CRAWL_REFRESH_EXISTING", True)),
        "catch_up": bool(config.get("AUTO_CRAWL_CATCH_UP", True)),
    }
