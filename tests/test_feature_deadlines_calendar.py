from __future__ import annotations

import json
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

from campuscomp.services.crawler import start_crawl
from campuscomp.services.deadlines import (
    build_deadline_candidates,
    extract_extra_deadlines,
    list_competition_deadlines,
    list_deadline_changes,
    sync_competition_deadlines,
)
from campuscomp.services.notifications import (
    migrate_legacy_deadline_dedupe_keys,
    notify_deadline_changes,
    sync_deadline_reminders,
)
from campuscomp.utils import format_datetime


def _dict_connection(app):
    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _insert_competition(connection, *, deadline: str, title: str = "测试改期赛事") -> int:
    now = "2026-12-20T12:00:00"
    cursor = connection.execute(
        "INSERT INTO competition "
        "(title, organizer, category, tags, summary, registration_start, "
        "registration_deadline, detail_url, source_name, fetched_at, is_demo, "
        "created_at, updated_at) "
        "VALUES (?, '测试主办方', '计算机', '[]', '用于测试改期与提醒的赛事。', "
        "'2026-12-01', ?, ?, '测试来源', ?, 0, ?, ?)",
        (title, deadline, f"https://example.test/{title}", now, now, now),
    )
    return cursor.lastrowid


def _wait_run(app, run_id: int) -> dict:
    for _ in range(400):
        connection = sqlite3.connect(app.config["DATABASE_PATH"])
        connection.row_factory = sqlite3.Row
        try:
            row = connection.execute(
                "SELECT status, updated_count, new_count FROM crawl_run WHERE id = ?",
                (run_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is not None and row["status"] != "running":
            return dict(row)
        time.sleep(0.02)
    raise AssertionError("爬虫任务超时")


def test_extra_deadline_extraction_handles_labels_and_ranges():
    text = (
        "报名时间：2026年12月1日-12月20日。"
        "校赛截止：2026年11月30日。"
        "作品提交截止：2026年12月15日。"
        "初赛时间：2027年1月5日-1月8日。"
        "决赛时间：2027年3月1日。"
    )
    items = extract_extra_deadlines(text)
    by_label = {item["label"]: item for item in items}
    assert by_label["校赛/校内截止"]["due_at"] == "2026-11-30"
    assert by_label["作品/材料提交截止"]["due_at"] == "2026-12-15"
    assert by_label["初赛"]["start_at"] == "2027-01-05"
    assert by_label["初赛"]["due_at"] == "2027-01-08"
    assert by_label["决赛"]["due_at"] == "2027-03-01"

    candidates = build_deadline_candidates({
        "id": 1,
        "registration_start": "2026-12-01",
        "registration_deadline": "2026-12-20",
        "detail_content": text,
        "source_url": "https://example.test/notice",
    })
    assert candidates[0]["kind"] == "registration"
    assert candidates[0]["is_primary"] == 1
    assert any(item["kind"] == "submission" for item in candidates)


def test_sync_detects_reschedule_and_notifies_subscriber(app_factory):
    app = app_factory()
    connection = _dict_connection(app)
    try:
        competition_id = _insert_competition(connection, deadline="2026-12-30")
        connection.execute(
            "INSERT INTO subscribe (user_id, competition_id, created_at) "
            "VALUES (2, ?, '2026-12-20T12:00:00')",
            (competition_id,),
        )
        connection.commit()
        competition = dict(connection.execute(
            "SELECT * FROM competition WHERE id = ?", (competition_id,)
        ).fetchone())
        assert sync_competition_deadlines(connection, competition) == []
        connection.commit()
        assert len(list_competition_deadlines(connection, competition_id=competition_id)) == 1

        connection.execute(
            "UPDATE competition SET registration_deadline = ? WHERE id = ?",
            ("2027-01-05", competition_id),
        )
        connection.commit()
        competition = dict(connection.execute(
            "SELECT * FROM competition WHERE id = ?", (competition_id,)
        ).fetchone())
        changes = sync_competition_deadlines(connection, competition)
        assert len(changes) == 1
        assert changes[0]["old_due_at"] == "2026-12-30"
        assert changes[0]["new_due_at"] == "2027-01-05"

        created = notify_deadline_changes(
            connection, competition_id=competition_id, changes=changes
        )
        connection.commit()
        assert created == 1
        notification = connection.execute(
            "SELECT * FROM notification WHERE user_id = 2 AND type = 'deadline_change' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert notification is not None
        assert "2026年12月30日" in notification["content"]
        assert "2027年1月5日" in notification["content"]
        history = list_deadline_changes(connection, competition_id)
        assert history and history[0]["new_due_at"] == "2027-01-05"
        mail = connection.execute(
            "SELECT * FROM outbox WHERE notification_id = ?", (notification["id"],)
        ).fetchone()
        assert mail is not None and mail["status"] == "pending"
    finally:
        connection.close()


def test_reminders_cover_multiple_deadlines_and_calendar_exports(app_factory):
    app = app_factory()
    connection = _dict_connection(app)
    try:
        math = connection.execute(
            "SELECT id, title FROM competition WHERE detail_url = ?",
            ("demo://seed/math-modeling-selection",),
        ).fetchone()
        due = (date.today() + timedelta(days=3)).isoformat()
        connection.execute(
            "INSERT INTO competition_deadline "
            "(competition_id, kind, label, due_at, precision, is_primary, "
            "created_at, updated_at) VALUES (?, 'submission', '作品/材料提交截止', ?, 'day', 0, ?, ?)",
            (math["id"], due, "2026-12-20T12:00:00", "2026-12-20T12:00:00"),
        )
        connection.execute(
            "INSERT INTO competition_deadline "
            "(competition_id, kind, label, due_at, precision, is_primary, "
            "created_at, updated_at) VALUES (?, 'final', '决赛', '2027-05-15', 'day', 0, ?, ?)",
            (math["id"], "2026-12-20T12:00:00", "2026-12-20T12:00:00"),
        )
        connection.commit()

        created = sync_deadline_reminders(connection, user_id=2)
        connection.commit()
        titles = [
            row["title"] for row in connection.execute(
                "SELECT title FROM notification WHERE user_id = 2 AND type = 'deadline'"
            ).fetchall()
        ]
        assert any("报名提醒" in title for title in titles)
        assert any("作品/材料提交截止" in title for title in titles)
        assert created >= 2
    finally:
        connection.close()

    client = app.test_client()
    html = client.get("/calendar?month=2027-05").get_data(as_text=True)
    assert "竞赛日历" in html
    assert "2027年5月" in html
    assert "决赛" in html
    assert "全国大学生数学建模竞赛校内选拔赛" in html

    subscribed = client.get("/calendar?month=2027-05&scope=subscribed")
    assert subscribed.status_code == 302
    login = client.post("/login", data={"username": "student", "password": "student123"})
    assert login.status_code == 302
    html = client.get("/calendar?month=2027-05&scope=subscribed").get_data(as_text=True)
    assert "决赛" in html

    ics = client.get("/calendar.ics?scope=subscribed")
    assert ics.status_code == 200
    assert ics.headers["Content-Type"].startswith("text/calendar")
    text = ics.get_data(as_text=True)
    assert "BEGIN:VCALENDAR" in text
    assert "UID:deadline-" in text
    assert "SUMMARY:" in text


def test_crawler_update_records_reschedule_and_notifies_subscriber(app_factory, tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    source_config = json.loads(
        (project_root / "sources.json").read_text(encoding="utf-8")
    )
    for source in source_config["sources"]:
        if source["id"] == "campus-demo":
            source["refresh_existing"] = True
    source_file = tmp_path / "sources-reschedule.json"
    source_file.write_text(
        json.dumps(source_config, ensure_ascii=False), encoding="utf-8"
    )
    app = app_factory(SOURCES_PATH=str(source_file))
    first_run = start_crawl(app, ["campus-demo"])
    assert _wait_run(app, first_run)["status"] == "completed"

    connection = _dict_connection(app)
    try:
        competition = connection.execute(
            "SELECT id, detail_url, registration_deadline FROM competition "
            "WHERE detail_url = '/demo/notices/ai-campus-2028'"
        ).fetchone()
        assert competition is not None
        competition_id = competition["id"]
        connection.execute(
            "INSERT INTO subscribe (user_id, competition_id, created_at) "
            "VALUES (2, ?, '2026-12-20T12:00:00')",
            (competition_id,),
        )
        connection.execute(
            "UPDATE competition SET registration_deadline = ? WHERE id = ?",
            ("2027-01-01", competition_id),
        )
        connection.execute(
            "UPDATE competition_deadline SET due_at = ? "
            "WHERE competition_id = ? AND kind = 'registration'",
            ("2027-01-01", competition_id),
        )
        connection.commit()
    finally:
        connection.close()

    second_run = start_crawl(app, ["campus-demo"])
    result = _wait_run(app, second_run)
    assert result["status"] == "completed"
    assert result["updated_count"] == 1

    connection = _dict_connection(app)
    try:
        updated = connection.execute(
            "SELECT registration_deadline FROM competition WHERE id = ?",
            (competition_id,),
        ).fetchone()
        assert updated["registration_deadline"] == "2028-03-15"
        change = connection.execute(
            "SELECT * FROM deadline_change WHERE competition_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (competition_id,),
        ).fetchone()
        assert change is not None
        assert (change["old_due_at"], change["new_due_at"]) == ("2027-01-01", "2028-03-15")
        notification = connection.execute(
            "SELECT * FROM notification WHERE user_id = 2 AND type = 'deadline_change' "
            "AND competition_id = ? ORDER BY id DESC LIMIT 1",
            (competition_id,),
        ).fetchone()
        assert notification is not None
        assert "2028年3月15日" in notification["content"]
    finally:
        connection.close()


def test_legacy_deadline_reminder_dedupe_key_is_migrated(app_factory):
    app = app_factory()
    connection = _dict_connection(app)
    try:
        deadline = connection.execute(
            "SELECT id, due_at FROM competition_deadline "
            "WHERE competition_id = 2 AND kind = 'registration'"
        ).fetchone()
        assert deadline is not None
        connection.execute(
            "INSERT INTO notification "
            "(user_id, competition_id, type, title, content, link, is_read, dedupe_key, created_at) "
            "VALUES (2, 2, 'deadline', '报名提醒', ?, '/competitions/2', 0, 'deadline:2', ?)",
            (
                f"报名将于 {format_datetime(deadline['due_at'])} 截止。",
                "2026-12-20T12:00:00",
            ),
        )
        connection.commit()
        assert migrate_legacy_deadline_dedupe_keys(connection) == 1
        connection.commit()
        row = connection.execute(
            "SELECT dedupe_key FROM notification WHERE competition_id = 2 "
            "AND dedupe_key LIKE 'deadline:2:%'"
        ).fetchone()
        assert row is not None
        assert row["dedupe_key"] == f"deadline:2:{deadline['id']}:{deadline['due_at']}"
    finally:
        connection.close()
