"""应用配置。

课堂演示默认使用 SQLite，并把所有可调参数集中在这里；通过 `.env` 或进程环境变量覆盖。
"""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=False)


def env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


class Config:
    """Flask 配置类；测试时可传入临时数据库路径覆盖这些值。"""

    BASE_DIR = BASE_DIR
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me-in-production")
    DATABASE_PATH = os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "app.db"))
    SOURCES_PATH = os.getenv("SOURCES_PATH", str(BASE_DIR / "sources.json"))
    FIXTURE_DIR = str(BASE_DIR / "fixtures")

    DEMO_MODE = env_bool("DEMO_MODE", True)
    SEED_DEMO = env_bool("SEED_DEMO", True)
    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = env_int("PORT", 5000)
    PER_PAGE = env_int("PER_PAGE", 9)
    APP_BASE_URL = os.getenv("APP_BASE_URL", f"http://{HOST}:{PORT}").rstrip("/")

    # 课堂演示账号；上线前应改成自己的账号体系。
    DEMO_ADMIN_USERNAME = os.getenv("DEMO_ADMIN_USERNAME", "admin")
    DEMO_ADMIN_PASSWORD = os.getenv("DEMO_ADMIN_PASSWORD", "admin123")
    DEMO_STUDENT_USERNAME = os.getenv("DEMO_STUDENT_USERNAME", "student")
    DEMO_STUDENT_PASSWORD = os.getenv("DEMO_STUDENT_PASSWORD", "student123")
    DEMO_STUDENT2_USERNAME = os.getenv("DEMO_STUDENT2_USERNAME", "designer")
    DEMO_STUDENT2_PASSWORD = os.getenv("DEMO_STUDENT2_PASSWORD", "designer123")

    # AI 推荐：兼容 OpenAI Chat Completions 的 Provider。默认 DeepSeek。
    AI_ENABLED = env_bool("AI_ENABLED", True)
    AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
    AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.deepseek.com/v1").strip()
    AI_MODEL = os.getenv("AI_MODEL", "deepseek-chat").strip()
    AI_TIMEOUT_SECONDS = env_int("AI_TIMEOUT_SECONDS", 60)
    AI_USE_JSON_MODE = env_bool("AI_USE_JSON_MODE", True)
    AI_CANDIDATE_LIMIT = env_int("AI_CANDIDATE_LIMIT", 40)
    AI_MIN_REAL_ACTIVE = env_int("AI_MIN_REAL_ACTIVE", 8)
    AI_CACHE_TTL_HOURS = env_int("AI_CACHE_TTL_HOURS", 24)
    AI_UNKNOWN_DEADLINE_MAX_AGE_DAYS = env_int("AI_UNKNOWN_DEADLINE_MAX_AGE_DAYS", 180)

    # 安全基线：表单 CSRF、登录/注册/AI/爬虫限流、会话 Cookie。
    CSRF_ENABLED = env_bool("CSRF_ENABLED", True)
    RATE_LIMIT_ENABLED = env_bool("RATE_LIMIT_ENABLED", True)
    MAX_CONTENT_LENGTH = env_int("MAX_CONTENT_LENGTH", 1_048_576)
    SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", False)
    SESSION_LIFETIME_HOURS = env_int("SESSION_LIFETIME_HOURS", 24)
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_HTTPONLY = True
    PERMANENT_SESSION_LIFETIME = timedelta(hours=SESSION_LIFETIME_HOURS)

    LOGIN_MAX_ATTEMPTS = env_int("LOGIN_MAX_ATTEMPTS", 8)
    LOGIN_IP_MAX_ATTEMPTS = env_int("LOGIN_IP_MAX_ATTEMPTS", 100)
    LOGIN_WINDOW_SECONDS = env_int("LOGIN_WINDOW_SECONDS", 600)
    REGISTER_MAX_ATTEMPTS = env_int("REGISTER_MAX_ATTEMPTS", 20)
    REGISTER_WINDOW_SECONDS = env_int("REGISTER_WINDOW_SECONDS", 3600)
    AI_GENERATE_MAX_ATTEMPTS = env_int("AI_GENERATE_MAX_ATTEMPTS", 10)
    AI_GENERATE_WINDOW_SECONDS = env_int("AI_GENERATE_WINDOW_SECONDS", 600)
    CRAWL_MAX_ATTEMPTS = env_int("CRAWL_MAX_ATTEMPTS", 5)
    CRAWL_WINDOW_SECONDS = env_int("CRAWL_WINDOW_SECONDS", 600)

    # 抓取更新与自动调度（单进程 Flask 内的轻量定时器）。
    CRAWL_REFRESH_EXISTING = env_bool("CRAWL_REFRESH_EXISTING", True)
    CRAWL_SOURCE_RETRIES = env_int("CRAWL_SOURCE_RETRIES", 1)
    CRAWL_RETRY_DELAY_SECONDS = env_int("CRAWL_RETRY_DELAY_SECONDS", 5)
    AUTO_CRAWL_ENABLED = env_bool("AUTO_CRAWL_ENABLED", True)
    AUTO_CRAWL_TIME = os.getenv("AUTO_CRAWL_TIME", "08:30").strip()
    AUTO_CRAWL_CATCH_UP = env_bool("AUTO_CRAWL_CATCH_UP", True)
    AUTO_CRAWL_STARTUP_DELAY_SECONDS = env_int("AUTO_CRAWL_STARTUP_DELAY_SECONDS", 20)
    AUTO_CRAWL_RETRY_ATTEMPTS = env_int("AUTO_CRAWL_RETRY_ATTEMPTS", 2)
    AUTO_CRAWL_RETRY_DELAY_SECONDS = env_int("AUTO_CRAWL_RETRY_DELAY_SECONDS", 60)

    # 邮件 Outbox：默认 console 只打印到终端，适合课程演示；配置 SMTP 后才真实发送。
    # 邮件发送是独立队列，不阻塞页面请求和爬虫任务。
    EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "console").strip().lower()
    EMAIL_FROM = os.getenv("EMAIL_FROM", "noreply@campuscomp.local").strip()
    EMAIL_MAX_ATTEMPTS = env_int("EMAIL_MAX_ATTEMPTS", 3)
    EMAIL_RETRY_DELAY_SECONDS = env_int("EMAIL_RETRY_DELAY_SECONDS", 300)
    EMAIL_BATCH_SIZE = env_int("EMAIL_BATCH_SIZE", 50)
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = env_int("SMTP_PORT", 587)
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    SMTP_USE_TLS = env_bool("SMTP_USE_TLS", True)
    SMTP_USE_SSL = env_bool("SMTP_USE_SSL", False)
