"""SQLite 连接、建表和请求级连接管理。"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from flask import current_app, g

from .utils import now_iso


SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# 旧数据库没有这些后加字段；init_db 会按需 ALTER TABLE，避免重置数据库。
COMPETITION_EXTRA_COLUMNS = (
    ("registration_url", "TEXT"),
    ("event_start", "TEXT"),
    ("event_end", "TEXT"),
    ("detail_content", "TEXT"),
    ("eligibility_json", "TEXT NOT NULL DEFAULT '{}'"),
)
USER_EXTRA_COLUMNS = (
    ("school", "TEXT"),
    ("degree_level", "TEXT"),
    ("graduation_year", "TEXT"),
    ("email", "TEXT"),
    ("email_enabled", "INTEGER NOT NULL DEFAULT 1"),
    ("experience", "TEXT"),
    ("certificates", "TEXT NOT NULL DEFAULT '[]'"),
    ("competition_goals", "TEXT NOT NULL DEFAULT '[]'"),
    ("weekly_hours", "TEXT"),
    ("team_preference", "TEXT"),
    ("preferred_levels", "TEXT NOT NULL DEFAULT '[]'"),
)
CRAWL_RUN_EXTRA_COLUMNS = (
    ("updated_count", "INTEGER NOT NULL DEFAULT 0"),
    ("trigger", "TEXT NOT NULL DEFAULT 'manual'"),
)


def resolve_config_path(value: str | Path, base_dir: str | Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(base_dir) / path
    return path


def database_path(config) -> Path:
    return resolve_config_path(config["DATABASE_PATH"], config["BASE_DIR"])


def connect_db(path: str | Path, *, autocommit: bool = False) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(path),
        timeout=30.0,
        isolation_level=None if autocommit else "",
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def init_db(app) -> None:
    path = database_path(app.config)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect_db(path, autocommit=True)) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for table_name, extra_columns in (
            ("competition", COMPETITION_EXTRA_COLUMNS),
            ("user", USER_EXTRA_COLUMNS),
            ("crawl_run", CRAWL_RUN_EXTRA_COLUMNS),
        ):
            existing_columns = {
                row[1]
                for row in connection.execute(f'PRAGMA table_info("{table_name}")')
            }
            for column_name, column_type in extra_columns:
                if column_name not in existing_columns:
                    connection.execute(
                        f'ALTER TABLE "{table_name}" ADD COLUMN {column_name} {column_type}'
                    )
        # 旧库没有学历层次时，用已有年级做保守推断；学校、邮箱等留空，由用户补全。
        connection.execute(
            'UPDATE "user" SET degree_level = CASE '
            "WHEN grade = '研究生' THEN '硕士' "
            "WHEN grade IN ('大一', '大二', '大三', '大四') THEN '本科' "
            "ELSE degree_level END "
            "WHERE (degree_level IS NULL OR degree_level = '') AND grade IS NOT NULL "
            "AND (school IS NULL OR school = '')"
        )
        # 如果应用上次在爬虫运行期间退出，旧批次不可能继续运行。
        connection.execute(
            "UPDATE crawl_run SET status = 'failed', finished_at = ?, "
            "message = COALESCE(message, '') || '（应用重启，任务中断）' "
            "WHERE status = 'running'",
            (now_iso(),),
        )
        # 应用在投递过程中退出时，把卡在 sending 的邮件恢复为待发送，避免永久丢信。
        connection.execute(
            "UPDATE outbox SET status = 'pending' WHERE status = 'sending'"
        )


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect_db(database_path(current_app.config))
    return g.db


def close_db(_error=None) -> None:
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_app(app) -> None:
    app.teardown_appcontext(close_db)


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None
