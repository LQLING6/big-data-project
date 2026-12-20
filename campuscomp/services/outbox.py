"""邮件 Outbox：入队、投递、重试与状态查询。

设计目标：
- 站内通知写入时同步写 outbox，保证“通知存在”和“邮件待发”一致；
- 投递由独立 worker（CLI 或管理员按钮）执行，失败可观察、可重试；
- 默认 console provider，本地演示不真实发信；配置 SMTP 后可切换真实投递。
"""
from __future__ import annotations

import smtplib
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from email.message import EmailMessage
from email.utils import make_msgid

from ..utils import clean_text, now_iso, now_local


@dataclass
class SendResult:
    message_id: str
    provider: str


class EmailProvider:
    name = "base"

    def send(self, *, to_email: str, subject: str, body: str, from_email: str) -> SendResult:
        raise NotImplementedError


class ConsoleEmailProvider(EmailProvider):
    name = "console"

    def send(self, *, to_email: str, subject: str, body: str, from_email: str) -> SendResult:
        message_id = make_msgid(domain=from_email.split("@")[-1] if "@" in from_email else "campuscomp.local")
        print(
            f"[email:console] from={from_email} to={to_email} subject={subject}",
            flush=True,
        )
        print(body, flush=True)
        return SendResult(message_id=message_id, provider=self.name)


class SMTPEmailProvider(EmailProvider):
    name = "smtp"

    def __init__(self, config):
        self.host = clean_text(config.get("SMTP_HOST"))
        self.port = int(config.get("SMTP_PORT", 587) or 587)
        self.username = clean_text(config.get("SMTP_USERNAME"))
        self.password = config.get("SMTP_PASSWORD", "") or ""
        self.use_tls = bool(config.get("SMTP_USE_TLS", True))
        self.use_ssl = bool(config.get("SMTP_USE_SSL", False))
        self.from_email = clean_text(config.get("EMAIL_FROM")) or "noreply@campuscomp.local"
        if not self.host:
            raise ValueError("EMAIL_PROVIDER=smtp 但未配置 SMTP_HOST")

    def send(self, *, to_email: str, subject: str, body: str, from_email: str) -> SendResult:
        message = EmailMessage()
        message["From"] = from_email
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content(body)
        message_id = make_msgid(domain=from_email.split("@")[-1] if "@" in from_email else "campuscomp.local")
        message["Message-ID"] = message_id
        smtp_class = smtplib.SMTP_SSL if self.use_ssl else smtplib.SMTP
        with smtp_class(self.host, self.port, timeout=20) as client:
            if self.use_tls and not self.use_ssl:
                client.starttls()
            if self.username:
                client.login(self.username, self.password)
            client.send_message(message)
        return SendResult(message_id=message_id, provider=self.name)


class DisabledEmailProvider(EmailProvider):
    name = "disabled"

    def send(self, *, to_email: str, subject: str, body: str, from_email: str) -> SendResult:
        raise RuntimeError("EMAIL_PROVIDER=disabled，邮件投递已停用")


def build_email_provider(config) -> EmailProvider:
    provider = clean_text(config.get("EMAIL_PROVIDER")).lower() or "console"
    if provider == "smtp":
        return SMTPEmailProvider(config)
    if provider == "disabled":
        return DisabledEmailProvider()
    if provider != "console":
        print(f"[email] 未知 EMAIL_PROVIDER={provider}，回退 console", flush=True)
    return ConsoleEmailProvider()


def email_provider_info(config) -> dict:
    provider = clean_text(config.get("EMAIL_PROVIDER")).lower() or "console"
    configured = True
    if provider == "smtp":
        configured = bool(clean_text(config.get("SMTP_HOST")))
    return {
        "provider": provider,
        "configured": configured,
        "from_email": clean_text(config.get("EMAIL_FROM")) or "noreply@campuscomp.local",
        "max_attempts": int(config.get("EMAIL_MAX_ATTEMPTS", 3) or 3),
    }


def _email_body(content: str, link: str | None, base_url: str) -> str:
    body = clean_text(content) if "\n" not in (content or "") else (content or "").strip()
    if link:
        url = link if link.startswith(("http://", "https://")) else f"{base_url}{link}"
        body += f"\n\n查看详情：{url}"
    body += (
        "\n\n——\n赛知 CampusComp AI\n"
        "你收到这封邮件是因为在个人画像中开启了邮件提醒；可在“我的画像”中关闭。"
    )
    return body


def enqueue_notification_email(
    connection: sqlite3.Connection,
    *,
    notification_id: int,
    user_id: int,
    subject: str,
    content: str,
    dedupe_key: str,
    link: str | None = None,
    max_attempts: int = 3,
) -> bool:
    """为一条站内通知入队邮件；用户未填邮箱或关闭邮件时跳过。"""
    user = connection.execute(
        'SELECT email, email_enabled FROM "user" WHERE id = ?', (user_id,)
    ).fetchone()
    if user is None:
        return False
    to_email = clean_text(user["email"])
    if not to_email or not int(user["email_enabled"] or 0):
        return False
    dedupe = f"email:{user_id}:{dedupe_key}"
    cursor = connection.execute(
        "INSERT OR IGNORE INTO outbox "
        "(user_id, notification_id, channel, to_email, subject, body, link, "
        "dedupe_key, status, attempts, max_attempts, next_attempt_at, created_at) "
        "VALUES (?, ?, 'email', ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?)",
        (
            user_id, notification_id, to_email, clean_text(subject)[:200], content,
            link, dedupe, max(1, int(max_attempts)), now_iso(), now_iso(),
        ),
    )
    return cursor.rowcount > 0


def _next_retry_at(delay_seconds: int) -> str:
    return (now_local() + timedelta(seconds=max(0, int(delay_seconds)))).isoformat(timespec="seconds")


def process_outbox(
    connection: sqlite3.Connection,
    config,
    *,
    provider: EmailProvider | None = None,
    limit: int | None = None,
    now: str | None = None,
    max_attempts: int | None = None,
) -> dict:
    """投递到期的 outbox 行；可通过 provider 注入测试替身。"""
    provider = provider or build_email_provider(config)
    result = {
        "provider": provider.name,
        "processed": 0,
        "sent": 0,
        "failed": 0,
        "retried": 0,
    }
    if provider.name == "disabled":
        result["skipped_reason"] = "EMAIL_PROVIDER=disabled"
        return result
    limit = int(limit if limit is not None else config.get("EMAIL_BATCH_SIZE", 50) or 50)
    max_attempts = int(
        max_attempts
        if max_attempts is not None
        else config.get("EMAIL_MAX_ATTEMPTS", 3) or 3
    )
    base_url = clean_text(config.get("APP_BASE_URL")) or "http://127.0.0.1:5000"
    from_email = clean_text(config.get("EMAIL_FROM")) or "noreply@campuscomp.local"
    retry_delay = int(config.get("EMAIL_RETRY_DELAY_SECONDS", 300) or 300)
    current = now or now_iso()
    rows = connection.execute(
        "SELECT * FROM outbox WHERE status IN ('pending', 'failed') "
        "AND attempts < ? "
        "AND (next_attempt_at IS NULL OR next_attempt_at = '' OR next_attempt_at <= ?) "
        "ORDER BY id LIMIT ?",
        (max_attempts, current, limit),
    ).fetchall()
    for row in rows:
        row = dict(row)
        attempts = int(row["attempts"] or 0) + 1
        connection.execute(
            "UPDATE outbox SET status = 'sending', attempts = ?, last_error = NULL WHERE id = ?",
            (attempts, row["id"]),
        )
        try:
            body = _email_body(row["body"], row.get("link"), base_url)
            sent = provider.send(
                to_email=row["to_email"],
                subject=row["subject"],
                body=body,
                from_email=from_email,
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:500]
            if attempts >= max_attempts:
                connection.execute(
                    "UPDATE outbox SET status = 'failed', attempts = ?, last_error = ?, "
                    "next_attempt_at = NULL, provider = ? WHERE id = ?",
                    (attempts, error, provider.name, row["id"]),
                )
                result["failed"] += 1
            else:
                connection.execute(
                    "UPDATE outbox SET status = 'pending', attempts = ?, last_error = ?, "
                    "next_attempt_at = ?, provider = ? WHERE id = ?",
                    (attempts, error, _next_retry_at(retry_delay), provider.name, row["id"]),
                )
                result["retried"] += 1
        else:
            connection.execute(
                "UPDATE outbox SET status = 'sent', attempts = ?, last_error = NULL, "
                "sent_at = ?, provider = ?, provider_message_id = ?, next_attempt_at = NULL "
                "WHERE id = ?",
                (attempts, now_iso(), sent.provider, sent.message_id, row["id"]),
            )
            result["sent"] += 1
        result["processed"] += 1
    return result


def outbox_summary(connection: sqlite3.Connection, *, recent_limit: int = 8) -> dict:
    counts = {row["status"]: int(row["amount"]) for row in connection.execute(
        "SELECT status, COUNT(*) AS amount FROM outbox GROUP BY status"
    ).fetchall()}
    recent = [
        dict(row) for row in connection.execute(
            "SELECT * FROM outbox ORDER BY id DESC LIMIT ?", (recent_limit,)
        ).fetchall()
    ]
    return {
        "pending": counts.get("pending", 0) + counts.get("sending", 0),
        "sending": counts.get("sending", 0),
        "sent": counts.get("sent", 0),
        "failed": counts.get("failed", 0),
        "total": sum(counts.values()),
        "recent": recent,
    }
