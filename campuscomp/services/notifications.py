"""站内通知：新赛事摘要、截止提醒、改期提醒和欢迎消息。"""
from __future__ import annotations

import sqlite3

from .deadlines import list_competition_deadlines, REMINDER_KINDS
from .outbox import enqueue_notification_email
from ..utils import effective_deadline, format_datetime, now_iso, now_local


def create_notification(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    notification_type: str,
    title: str,
    content: str,
    dedupe_key: str,
    competition_id: int | None = None,
    link: str | None = None,
    enqueue_email: bool = True,
) -> bool:
    """写入一条通知；同一用户的 dedupe_key 已存在时忽略。

    写入成功后同步入队邮件 Outbox；用户未填邮箱或关闭邮件时不入队。
    """
    cursor = connection.execute(
        "INSERT OR IGNORE INTO notification "
        "(user_id, competition_id, type, title, content, link, is_read, dedupe_key, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
        (
            user_id, competition_id, notification_type, title, content,
            link, dedupe_key, now_iso(),
        ),
    )
    inserted = cursor.rowcount > 0
    if inserted and enqueue_email:
        enqueue_notification_email(
            connection,
            notification_id=cursor.lastrowid,
            user_id=user_id,
            subject=title,
            content=content,
            link=link,
            dedupe_key=dedupe_key,
        )
    return inserted


def create_welcome_notification(connection: sqlite3.Connection, user_id: int) -> None:
    create_notification(
        connection,
        user_id=user_id,
        notification_type="system",
        title="欢迎进入你的竞赛日历",
        content="先完善画像，再去赛事广场浏览或在“AI 推荐”中生成个性化清单。",
        link="/profile",
        dedupe_key="welcome",
    )


def sync_deadline_reminders(
    connection: sqlite3.Connection,
    *,
    user_id: int | None = None,
    window_days: int = 7,
) -> int:
    """为已订阅赛事在 7 天内到期的截止项生成一次性站内提醒。

    多截止项上线后，报名、校赛/校内、作品提交、初赛/复赛/决赛都会提醒；
    比赛开始/结束只进入日历，不生成倒计时提醒。登录、打开通知页和爬虫结束
    时都会同步一次，生产环境可把同一个函数放进定时任务。
    """
    params: list = []
    condition = "u.role = 'student'"
    if user_id is not None:
        condition = "u.id = ?"
        params.append(user_id)
    rows = connection.execute(
        "SELECT s.user_id, c.id AS competition_id, c.title, c.registration_deadline, "
        "c.registration_start, c.event_start, c.event_end, c.detail_url "
        "FROM subscribe s "
        "JOIN competition c ON c.id = s.competition_id "
        'JOIN "user" u ON u.id = s.user_id '
        f"WHERE {condition} "
        "ORDER BY c.id ASC",
        params,
    ).fetchall()
    now = now_local()
    created = 0
    for row in rows:
        deadlines = list_competition_deadlines(
            connection,
            dict(row) | {"id": row["competition_id"]},
            sync=True,
        )
        for item in deadlines:
            if item["kind"] not in REMINDER_KINDS:
                continue
            deadline = effective_deadline(item.get("due_at"))
            if deadline is None:
                continue
            seconds_left = (deadline - now).total_seconds()
            if seconds_left < 0 or seconds_left > window_days * 86400:
                continue
            days = int(seconds_left // 86400)
            when = format_datetime(item["due_at"])
            if seconds_left <= 86400:
                relative = "今天截止"
            elif days == 1:
                relative = "明天截止"
            else:
                relative = f"还有 {days} 天截止"
            if item["kind"] == "registration":
                title = f"报名提醒：{row['title']}"
                content = f"报名将于 {when} 截止（{relative}）。请及时核对官方通知并完成报名。"
            else:
                title = f"截止提醒：{row['title']}（{item['label']}）"
                content = f"{item['label']}将于 {when} 截止（{relative}）。请及时核对官方通知并完成材料提交。"
            inserted = create_notification(
                connection,
                user_id=row["user_id"],
                notification_type="deadline",
                title=title,
                content=content,
                competition_id=row["competition_id"],
                link=f"/competitions/{row['competition_id']}",
                dedupe_key=f"deadline:{row['competition_id']}:{item['id']}:{item['due_at']}",
            )
            created += int(inserted)
    return created


def notify_deadline_changes(
    connection: sqlite3.Connection,
    *,
    competition_id: int,
    changes: list[dict],
) -> int:
    """赛事时间调整后通知订阅者；同一改期记录不会重复通知。"""
    if not changes:
        return 0
    competition = connection.execute(
        "SELECT id, title FROM competition WHERE id = ?", (competition_id,)
    ).fetchone()
    if competition is None:
        return 0
    subscribers = connection.execute(
        "SELECT user_id FROM subscribe WHERE competition_id = ?", (competition_id,)
    ).fetchall()
    if not subscribers:
        return 0
    created = 0
    for change in changes:
        old_due = change.get("old_due_at")
        new_due = change.get("new_due_at")
        old_start = change.get("old_start_at")
        new_start = change.get("new_start_at")
        if old_due and new_due and old_due != new_due:
            label = change.get("label") or "截止时间"
            title = f"赛事时间调整：{competition['title']}"
            content = (
                f"{label}由 {format_datetime(old_due)} 调整为 {format_datetime(new_due)}。"
                "请以官方最新通知为准，并重新安排报名或材料准备。"
            )
        elif old_start and new_start and old_start != new_start:
            label = change.get("label") or "开始时间"
            title = f"赛事时间调整：{competition['title']}"
            content = (
                f"{label}由 {format_datetime(old_start)} 调整为 {format_datetime(new_start)}。"
                "请以官方最新通知为准。"
            )
        else:
            continue
        for subscriber in subscribers:
            inserted = create_notification(
                connection,
                user_id=subscriber["user_id"],
                notification_type="deadline_change",
                title=title,
                content=content,
                competition_id=competition_id,
                link=f"/competitions/{competition_id}",
                dedupe_key=(
                    f"deadline-change:{competition_id}:{change.get('deadline_id')}:"
                    f"{new_due or new_start}"
                ),
            )
            created += int(inserted)
    return created


def notify_new_competitions(
    connection: sqlite3.Connection,
    *,
    run_id: int,
    competition_ids: list[int],
) -> int:
    """一次爬虫批次只生成一条“新赛事”摘要，避免大量逐条刷屏。"""
    if not competition_ids:
        return 0
    placeholders = ",".join("?" for _ in competition_ids)
    rows = connection.execute(
        "SELECT id, title, registration_deadline, is_demo FROM competition "
        f"WHERE id IN ({placeholders}) ORDER BY id",
        competition_ids,
    ).fetchall()
    if not rows:
        return 0
    # “新赛事”摘要不把已截止的历史通知算进去，避免一次导入历史赛事时
    # 给所有学生推送 40 多条早已截止的赛事。无截止时间的保留并明确提示。
    now = now_local()
    active_rows = []
    for row in rows:
        if row["is_demo"]:
            continue
        deadline = effective_deadline(row["registration_deadline"])
        if deadline is None or deadline >= now:
            active_rows.append(row)
    rows = active_rows
    if not rows:
        return 0
    titles = [row["title"] for row in rows]
    count = len(titles)
    if count == 1:
        title = f"发现新赛事：{titles[0]}"
        link = f"/competitions/{rows[0]['id']}"
    else:
        title = f"本轮发现 {count} 个新赛事"
        link = "/competitions"
    content = "、".join(titles[:4])
    if count > 4:
        content += f" 等 {count} 个赛事"
    students = connection.execute(
        'SELECT id FROM "user" WHERE role = \'student\''
    ).fetchall()
    created = 0
    for student in students:
        inserted = create_notification(
            connection,
            user_id=student["id"],
            notification_type="new_competition",
            title=title,
            content=content,
            competition_id=rows[0]["id"] if count == 1 else None,
            link=link,
            dedupe_key=f"crawl-run:{run_id}",
        )
        created += int(inserted)
    return created


def unread_count(connection: sqlite3.Connection, user_id: int) -> int:
    return int(connection.execute(
        "SELECT COUNT(*) FROM notification WHERE user_id = ? AND is_read = 0",
        (user_id,),
    ).fetchone()[0])


def migrate_legacy_deadline_dedupe_keys(connection: sqlite3.Connection) -> int:
    """把旧版 ``deadline:<赛事id>`` 去重键迁移到包含截止项/due 的新格式。

    只迁移内容仍与当前主要截止时间一致的通知；发生过改期的旧提醒保留原键，
    这样新的截止时间仍能产生新的提醒。
    """
    migrated = 0
    rows = connection.execute(
        "SELECT id, competition_id, content FROM notification "
        "WHERE type = 'deadline' AND competition_id IS NOT NULL "
        "AND dedupe_key = 'deadline:' || competition_id"
    ).fetchall()
    for row in rows:
        deadline = connection.execute(
            "SELECT id, due_at FROM competition_deadline "
            "WHERE competition_id = ? AND kind = 'registration' "
            "ORDER BY is_primary DESC, id ASC LIMIT 1",
            (row["competition_id"],),
        ).fetchone()
        if deadline is None or not deadline["due_at"]:
            continue
        if format_datetime(deadline["due_at"]) not in (row["content"] or ""):
            continue
        new_key = (
            f"deadline:{row['competition_id']}:{deadline['id']}:{deadline['due_at']}"
        )
        try:
            connection.execute(
                "UPDATE notification SET dedupe_key = ? WHERE id = ?",
                (new_key, row["id"]),
            )
            migrated += 1
        except sqlite3.IntegrityError:
            # 已有同键的新通知时保持原样，避免覆盖新提醒。
            continue
    return migrated
