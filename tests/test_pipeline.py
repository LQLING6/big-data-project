from __future__ import annotations

import time
from contextlib import contextmanager
import sqlite3

from campuscomp.services.cleaning import extract_registration_window


@contextmanager
def db_connection(app):
    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def test_home_and_catalog_pages(app, client):
    home = client.get("/")
    assert home.status_code == 200
    assert "赛知" in home.get_data(as_text=True)
    assert "AI 个性化推荐" in home.get_data(as_text=True)

    catalog = client.get("/competitions")
    assert catalog.status_code == 200
    page_text = catalog.get_data(as_text=True)
    assert "赛事广场" in page_text
    assert "全国大学生人工智能应用创新赛" in page_text
    assert "已截止" in page_text

    search = client.get("/competitions", query_string={"q": "Python"})
    assert search.status_code == 200
    assert "全国大学生数学建模竞赛校内选拔赛" in search.get_data(as_text=True)

    filtered = client.get("/competitions", query_string={"category": "艺术设计"})
    assert filtered.status_code == 200
    filtered_text = filtered.get_data(as_text=True)
    assert "全国大学生广告艺术大赛" in filtered_text
    assert "全国大学生人工智能应用创新赛" not in filtered_text

    detail = client.get("/competitions/1")
    assert detail.status_code == 200
    assert "赛事简介" in detail.get_data(as_text=True)


def test_catalog_pagination(app_factory, client):
    app = app_factory(PER_PAGE=2)
    with app.test_client() as paged_client:
        page = paged_client.get("/competitions", query_string={"page": 2})
        assert page.status_code == 200
        text = page.get_data(as_text=True)
        assert "共找到" in text
        assert "下一页" in text
        assert "上一页" in text


def test_student_login_profile_and_fallback_recommendations(app, student_client):
    profile_page = student_client.get("/profile")
    assert profile_page.status_code == 200
    assert "你的竞赛画像" in profile_page.get_data(as_text=True)

    saved = student_client.post(
        "/profile",
        data={
            "display_name": "林晓",
            "grade": "大三",
            "major": "计算机科学与技术",
            "skills": "Python、数据分析、Flask",
            "interest_tracks": ["人工智能", "计算机"],
            "custom_tracks": "数据科学",
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "画像已保存" in saved.get_data(as_text=True)

    with db_connection(app) as connection:
        user = connection.execute(
            'SELECT grade, major, skills, interest_tracks FROM "user" WHERE username = ?',
            ("student",),
        ).fetchone()
        assert user["grade"] == "大三"
        assert "Flask" in user["skills"]
        assert "数据科学" in user["interest_tracks"]

    generated = student_client.post("/recommendations/generate", follow_redirects=True)
    assert generated.status_code == 200
    text = generated.get_data(as_text=True)
    assert "本地规则" in text
    assert "本地规则结果已缓存" in text
    assert "你的兴趣赛道" in text

    with db_connection(app) as connection:
        cache = connection.execute(
            "SELECT provider, model, result_json FROM recommendation_cache "
            "WHERE user_id = 2"
        ).fetchone()
        assert cache is not None
        assert cache["provider"] == "local-rules"
        assert "recommendations" in cache["result_json"]


def test_profile_update_marks_recommendation_cache_stale(app, student_client):
    student_client.post("/recommendations/generate")
    profile = student_client.post(
        "/profile",
        data={
            "display_name": "林晓",
            "grade": "大四",
            "major": "数据科学",
            "skills": "Python、机器学习",
            "interest_tracks": ["数据科学"],
        },
        follow_redirects=True,
    )
    assert profile.status_code == 200
    page = student_client.get("/recommendations")
    assert "画像或赛事库已经更新" in page.get_data(as_text=True)


def test_subscription_toggle_and_deadline_reminder(app, student_client):
    with db_connection(app) as connection:
        competition = connection.execute(
            "SELECT id, title FROM competition "
            "WHERE detail_url = 'demo://seed/data-quality-2027'"
        ).fetchone()
        assert competition is not None
        before = connection.execute(
            "SELECT COUNT(*) FROM subscribe WHERE user_id = 2 AND competition_id = ?",
            (competition["id"],),
        ).fetchone()[0]
        assert before == 0

    response = student_client.post(
        f"/competitions/{competition['id']}/subscribe",
        data={"next": "/notifications"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "订阅成功" in response.get_data(as_text=True)

    with db_connection(app) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM subscribe WHERE user_id = 2 AND competition_id = ?",
            (competition["id"],),
        ).fetchone()[0] == 1
        reminder = connection.execute(
            "SELECT id, title FROM notification "
            "WHERE user_id = 2 AND type = 'deadline' AND competition_id = ?",
            (competition["id"],),
        ).fetchone()
        assert reminder is not None

    notifications = student_client.get("/notifications")
    assert notifications.status_code == 200
    assert "报名提醒" in notifications.get_data(as_text=True)

    mark_read = student_client.post(
        f"/notifications/{reminder['id']}/read",
        data={"next": "/notifications"},
        follow_redirects=True,
    )
    assert mark_read.status_code == 200
    with db_connection(app) as connection:
        assert connection.execute(
            "SELECT is_read FROM notification WHERE id = ?",
            (reminder["id"],),
        ).fetchone()[0] == 1

    unsubscribe = student_client.post(
        f"/competitions/{competition['id']}/subscribe",
        data={"next": "/competitions"},
        follow_redirects=True,
    )
    assert unsubscribe.status_code == 200
    assert "取消订阅" in unsubscribe.get_data(as_text=True)


def test_parser_and_cleaning_helpers():
    assert extract_registration_window("报名时间：2026年11月1日-12月31日") == (
        "2026-11-01",
        "2026-12-31",
    )
    assert extract_registration_window("高校统一报名截至2027年3月26日18:00。") == (
        None,
        "2027-03-26 18:00",
    )
    assert extract_registration_window("比赛时间：2027年6月1日-6月5日") == (None, None)


def test_fixture_crawl_logs_cleaning_and_dedupe(app, admin_client, student_client):
    with db_connection(app) as connection:
        before = connection.execute("SELECT COUNT(*) FROM competition").fetchone()[0]

    start = admin_client.post(
        "/admin/crawl/start", json={"source_ids": ["campus-demo"]}
    )
    assert start.status_code == 202
    run_id = start.get_json()["run_id"]
    data = None
    for _ in range(150):
        data = admin_client.get(f"/admin/crawl/status/{run_id}").get_json()
        if data["status"] != "running":
            break
        time.sleep(0.05)
    assert data is not None and data["status"] == "completed"
    assert data["new_count"] == 3
    assert data["duplicate_count"] == 0
    assert any("入库成功" in item["message"] for item in data["logs"])

    with db_connection(app) as connection:
        assert connection.execute("SELECT COUNT(*) FROM competition").fetchone()[0] == before + 3
        new_titles = [
            row["title"] for row in connection.execute(
                "SELECT title FROM competition WHERE is_demo = 1 ORDER BY id"
            ).fetchall()
        ]
        assert "大学生人工智能应用创新赛（校赛）" in new_titles
        assert connection.execute(
            "SELECT COUNT(*) FROM crawl_item WHERE run_id = ? AND status = 'inserted'",
            (run_id,),
        ).fetchone()[0] == 3
        first = connection.execute(
            "SELECT id, detail_url FROM competition WHERE detail_url = ?",
            ("/demo/notices/ai-campus-2028",),
        ).fetchone()
        assert first is not None

    # 教学样例的详情链接是本应用提供的可点击相对路径。
    follow = admin_client.get("/demo/notices/ai-campus-2028")
    assert follow.status_code == 302
    assert f"/competitions/{first['id']}" in follow.headers["Location"]

    page = admin_client.get("/admin")
    page_text = page.get_data(as_text=True)
    assert "查看原始 JSON" in page_text
    assert "原始抓取数据" in page_text

    # 第二次运行应该全部按 detail_url 判重。
    time.sleep(0.1)
    second = admin_client.post(
        "/admin/crawl/start", json={"source_ids": ["campus-demo"]}
    )
    assert second.status_code == 202
    run2 = second.get_json()["run_id"]
    data2 = None
    for _ in range(150):
        data2 = admin_client.get(f"/admin/crawl/status/{run2}").get_json()
        if data2["status"] != "running":
            break
        time.sleep(0.05)
    assert data2 is not None
    assert data2["new_count"] == 0
    assert data2["duplicate_count"] == 3

    # 教学样例标记为演示数据，不进入“新赛事”摘要通知。
    with db_connection(app) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM notification WHERE dedupe_key = ?",
            (f"crawl-run:{run_id}",),
        ).fetchone()[0] == 0


def test_admin_authorization_and_api(client, student_client, admin_client):
    assert client.get("/admin").status_code == 302
    assert student_client.get("/admin").status_code == 403
    assert student_client.post(
        "/admin/crawl/start", json={"source_ids": ["campus-demo"]}
    ).status_code == 403
    assert client.post(
        "/admin/crawl/start", json={"source_ids": ["campus-demo"]}
    ).status_code == 401
    assert admin_client.get("/admin").status_code == 200
    assert admin_client.post(
        "/admin/crawl/start", json={"source_ids": ["not-exists"]}
    ).status_code == 400


def test_register_creates_student_and_welcome_notification(app, client):
    response = client.post(
        "/register",
        data={
            "username": "new_student",
            "display_name": "新同学",
            "password": "secret123",
            "confirm_password": "secret123",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "注册成功" in response.get_data(as_text=True)
    with db_connection(app) as connection:
        row = connection.execute(
            'SELECT id, role FROM "user" WHERE username = ?', ("new_student",)
        ).fetchone()
        assert row["role"] == "student"
        assert connection.execute(
            "SELECT COUNT(*) FROM notification WHERE user_id = ? AND type = 'system'",
            (row["id"],),
        ).fetchone()[0] == 1
