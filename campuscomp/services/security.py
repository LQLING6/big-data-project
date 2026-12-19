"""轻量安全基线：CSRF、安全响应头和进程内限流。

课程演示保持单进程 SQLite + 线程模型，因此这里不引入 Redis 或外部组件；
生产环境应把限流状态换成 Redis/网关限流，并在反向代理后正确配置客户端 IP。
"""
from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict, deque

from flask import abort, current_app, jsonify, request, session


CSRF_SESSION_KEY = "_csrf_token"
CSRF_FORM_FIELD = "csrf_token"
CSRF_HEADER = "X-CSRFToken"


def get_csrf_token() -> str:
    """取得当前会话的 CSRF token；没有时生成一个。"""
    token = session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CSRF_SESSION_KEY] = token
    return token


def _csrf_failure():
    if request.is_json or request.path.startswith("/admin/crawl"):
        return jsonify({"error": "CSRF 校验失败，请刷新页面后重试"}), 400
    abort(400, description="页面安全校验失败或已过期，请刷新页面后重试。")


def validate_csrf():
    """所有写请求必须携带表单字段或 X-CSRFToken 头。"""
    if not current_app.config.get("CSRF_ENABLED", True):
        return None
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None
    expected = session.get(CSRF_SESSION_KEY)
    submitted = request.form.get(CSRF_FORM_FIELD) or request.headers.get(CSRF_HEADER)
    if (
        not expected
        or not submitted
        or not secrets.compare_digest(str(expected), str(submitted))
    ):
        return _csrf_failure()
    return None


class RateLimiter:
    """单进程滑动窗口限流器。

    key 维度由调用方决定（IP、用户 id、IP+用户名等）。``check`` 只判断，
    ``record`` 记录一次尝试，``allow`` 是“判断并记录”的原子操作；
    登录失败需要先判断再记录，登录成功可以 reset。
    """

    def __init__(self):
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    @staticmethod
    def _prune(events: deque[float], now: float, window: int) -> None:
        while events and now - events[0] >= window:
            events.popleft()

    def check(self, key: str, limit: int, window: int) -> bool:
        if limit <= 0:
            return False
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            self._prune(events, now, window)
            return len(events) < limit

    def record(self, key: str, window: int) -> None:
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            self._prune(events, now, window)
            events.append(now)

    def allow(self, key: str, limit: int, window: int) -> bool:
        if limit <= 0:
            return False
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            self._prune(events, now, window)
            if len(events) >= limit:
                return False
            events.append(now)
            return True

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


def client_ip() -> str:
    return request.remote_addr or "unknown"


def apply_security_headers(response):
    """统一安全响应头。"""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    # 当前页面使用少量内联样式和管理员内联配置脚本。允许内联，但禁止外部资源；
    # 后续若把内联脚本移出模板，可去掉 script-src 的 'unsafe-inline'。
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; base-uri 'self'; form-action 'self'; "
        "frame-ancestors 'none'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; font-src 'self'; object-src 'none'",
    )
    if request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    if response.mimetype == "text/html":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def init_security(app) -> None:
    app.extensions["rate_limiter"] = RateLimiter()
    app.before_request(validate_csrf)
    app.after_request(apply_security_headers)

    @app.context_processor
    def inject_csrf():
        return {"csrf_token": get_csrf_token}
