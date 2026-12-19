"""站内通知：新赛事摘要、截止提醒和欢迎消息。"""
from __future__ import annotations

import sqlite3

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
) -> bool:
    """写入一条通知；同一用户的 dedupe_key 已存在时忽略。"""
    cursor = connection.execute(
        "INSERT OR IGNORE INTO notification "
        "(user_id, competition_id, type, title, content, link, is_read, dedupe_key, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
        (
            user_id, competition_id, notification_type, title, content,
            link, dedupe_key, now_iso(),
        ),
    )
    return cursor.rowcount > 0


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
    """为已订阅、7天内截止的赛事生成一次性站内提醒。

    课堂演示不引入额外调度进程；登录、打开通知页和爬虫结束时都会同步一次。
    生产环境可把同一个函数放进定时任务。
    """
    params: list = []
    condition = "u.role = 'student'"
    if user_id is not None:
        condition = "u.id = ?"
        params.append(user_id)
    rows = connection.execute(
        "SELECT s.user_id, c.id AS competition_id, c.title, "
        "c.registration_deadline "
        "FROM subscribe s "
        "JOIN competition c ON c.id = s.competition_id "
        'JOIN "user" u ON u.id = s.user_id '
        f"WHERE {condition} AND c.registration_deadline IS NOT NULL "
        "ORDER BY c.registration_deadline ASC",
        params,
    ).fetchall()
    now = now_local()
    created = 0
    for row in rows:
        deadline = effective_deadline(row["registration_deadline"])
        if deadline is None:
            continue
        seconds_left = (deadline - now).total_seconds()
        if seconds_left < 0 or seconds_left > window_days * 86400:
            continue
        days = int(seconds_left // 86400)
        when = format_datetime(row["registration_deadline"])
        if seconds_left <= 86400:
            relative = "今天截止"
        elif days == 1:
            relative = "明天截止"
        else:
            relative = f"还有 {days} 天截止"
        inserted = create_notification(
            connection,
            user_id=row["user_id"],
            notification_type="deadline",
            title=f"报名提醒：{row['title']}",
            content=f"报名将于 {when} 截止（{relative}）。请及时核对官方通知并完成报名。",
            competition_id=row["competition_id"],
            link=f"/competitions/{row['competition_id']}",
            dedupe_key=f"deadline:{row['competition_id']}",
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
