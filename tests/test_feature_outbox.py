from __future__ import annotations

import sqlite3

from campuscomp.services.notifications import create_notification
from campuscomp.services.outbox import (
    SendResult,
    process_outbox,
)


class FakeProvider:
    name = "fake"

    def __init__(self, fail_times: int = 0):
        self.fail_times = fail_times
        self.calls = []

    def send(self, *, to_email, subject, body, from_email):
        self.calls.append({
            "to_email": to_email, "subject": subject,
            "body": body, "from_email": from_email,
        })
        if len(self.calls) <= self.fail_times:
            raise RuntimeError("smtp down")
        return SendResult(message_id=f"<test-{len(self.calls)}@campuscomp.local>", provider=self.name)


def _connection(app):
    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _enqueue(connection, dedupe_key: str, *, user_id: int = 2) -> bool:
    return create_notification(
        connection,
        user_id=user_id,
        notification_type="test",
        title=f"测试通知 {dedupe_key}",
        content="这是一条用于验证邮件 Outbox 的通知。",
        link="/notifications",
        dedupe_key=dedupe_key,
    )


def test_notification_creates_deduped_outbox_and_respects_email_switch(app_factory):
    app = app_factory()
    connection = _connection(app)
    try:
        connection.execute("DELETE FROM outbox")
        assert _enqueue(connection, "outbox-dedupe-1")
        assert not _enqueue(connection, "outbox-dedupe-1")
        connection.commit()
        rows = connection.execute(
            "SELECT * FROM outbox WHERE dedupe_key = 'email:2:outbox-dedupe-1'"
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["status"] == "pending"
        assert rows[0]["to_email"] == "student@example.test"

        connection.execute('UPDATE "user" SET email_enabled = 0 WHERE id = 2')
        connection.commit()
        assert _enqueue(connection, "outbox-dedupe-2")
        connection.commit()
        assert connection.execute(
            "SELECT COUNT(*) FROM outbox WHERE dedupe_key = 'email:2:outbox-dedupe-2'"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_process_outbox_retries_then_succeeds_and_marks_permanent_failure(app_factory):
    app = app_factory()
    connection = _connection(app)
    try:
        connection.execute("DELETE FROM outbox")
        assert _enqueue(connection, "retry-1")
        connection.commit()

        provider = FakeProvider(fail_times=1)
        first = process_outbox(connection, app.config, provider=provider, max_attempts=3)
        connection.commit()
        assert (first["processed"], first["sent"], first["retried"], first["failed"]) == (1, 0, 1, 0)
        row = connection.execute("SELECT * FROM outbox").fetchone()
        assert row["status"] == "pending"
        assert row["attempts"] == 1
        assert "smtp down" in row["last_error"]
        assert row["next_attempt_at"]

        connection.execute(
            "UPDATE outbox SET next_attempt_at = '2000-01-01T00:00:00' WHERE id = ?",
            (row["id"],),
        )
        connection.commit()
        second = process_outbox(
            connection, app.config, provider=provider, max_attempts=3,
            now="2999-01-01T00:00:00",
        )
        connection.commit()
        assert second["sent"] == 1
        row = connection.execute("SELECT * FROM outbox").fetchone()
        assert row["status"] == "sent"
        assert row["attempts"] == 2
        assert row["provider"] == "fake"
        assert row["provider_message_id"].startswith("<test-")

        assert _enqueue(connection, "retry-fail")
        connection.commit()
        failing = FakeProvider(fail_times=10)
        failed = process_outbox(connection, app.config, provider=failing, max_attempts=1)
        connection.commit()
        assert failed["failed"] == 1
        row = connection.execute(
            "SELECT * FROM outbox WHERE dedupe_key = 'email:2:retry-fail'"
        ).fetchone()
        assert row["status"] == "failed"
        assert row["next_attempt_at"] is None
    finally:
        connection.close()


def test_admin_can_process_outbox_and_disabled_provider_skips(app_factory, admin_client):
    # 默认 console 通道：种子欢迎通知已经在队列中。
    page = admin_client.get("/admin").get_data(as_text=True)
    assert "邮件 Outbox" in page
    assert "处理待发邮件" in page
    response = admin_client.post("/admin/outbox/process", follow_redirects=True)
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "邮件 Outbox 处理完成" in text
    assert "成功" in text

    app = app_factory(EMAIL_PROVIDER="disabled")
    connection = _connection(app)
    try:
        result = process_outbox(connection, app.config)
    finally:
        connection.close()
    assert result["skipped_reason"] == "EMAIL_PROVIDER=disabled"
