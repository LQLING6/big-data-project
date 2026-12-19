from __future__ import annotations

import sqlite3

from bs4 import BeautifulSoup

from campuscomp import create_app
from campuscomp.services.ai_recommender import profile_payload
from campuscomp.services.catalog import registration_action
from campuscomp.services.cleaning import clean_competition_item
from campuscomp.services.parsers import _parse_172_detail, _pick_article_link


def test_registration_action_priority():
    demo = registration_action({
        "detail_url": "demo://seed/example",
        "official_url": None,
        "registration_url": None,
    })
    assert demo["kind"] == "demo"
    assert demo["url"] == ""

    notice = registration_action({
        "detail_url": "https://example.test/notice",
        "official_url": None,
        "registration_url": None,
    })
    assert (notice["kind"], notice["url"]) == ("notice", "https://example.test/notice")

    official = registration_action({
        "detail_url": "https://example.test/notice",
        "official_url": "https://example.test/official",
        "registration_url": None,
    })
    assert (official["kind"], official["url"]) == ("official", "https://example.test/official")

    register = registration_action({
        "detail_url": "https://example.test/notice",
        "official_url": "https://example.test/official",
        "registration_url": "https://example.test/register",
    })
    assert (register["kind"], register["url"], register["label"]) == (
        "registration",
        "https://example.test/register",
        "立即报名",
    )


def test_detail_page_removes_source_trace_and_marks_demo(app, client):
    text = client.get("/competitions/1").get_data(as_text=True)
    assert "来源与追溯" not in text
    assert "数据来源" not in text
    assert "抓取时间" not in text
    assert "入库时间" not in text
    assert "来源页面" not in text
    assert "报名入口" in text
    assert "示例赛事" in text


def test_detail_page_registration_cta_detail_and_closed_state(app, client):
    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        connection.execute(
            "UPDATE competition SET is_demo = 0, registration_url = ?, official_url = ?, "
            "event_start = ?, event_end = ?, detail_content = ? WHERE id = 1",
            (
                "https://example.test/register",
                "https://example.test/official",
                "2026-11-20 00:00:00",
                "2026-12-20 00:00:00",
                "完整赛事介绍第一段\n第二段：参赛对象与提交材料。",
            ),
        )
        connection.commit()
    finally:
        connection.close()

    html = client.get("/competitions/1").get_data(as_text=True)
    soup = BeautifulSoup(html, "html.parser")
    links = soup.find_all("a", href="https://example.test/register")
    assert links
    assert any("立即报名" in link.get_text(" ", strip=True) for link in links)
    assert "完整赛事介绍第一段" in html
    assert "第二段：参赛对象与提交材料" in html
    assert "2026年11月20日" in html
    assert "2026年12月20日" in html

    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    try:
        connection.execute(
            "UPDATE competition SET registration_deadline = ? WHERE id = 1",
            ("2020-01-01",),
        )
        connection.commit()
    finally:
        connection.close()

    closed_html = client.get("/competitions/1").get_data(as_text=True)
    closed_soup = BeautifulSoup(closed_html, "html.parser")
    closed_links = closed_soup.find_all("a", href="https://example.test/register")
    assert closed_links
    assert any("查看报名页面" in link.get_text(" ", strip=True) for link in closed_links)


def test_home_removes_demo_workbench_and_course_demo_labels(client):
    text = client.get("/").get_data(as_text=True)
    assert "数据链路总览" in text
    assert "Live overview" in text
    assert "课堂演示工作台" not in text
    assert "课程演示版" not in text
    assert "课堂" not in text
    assert "课程演示" not in text
    login_text = client.get("/login").get_data(as_text=True)
    assert "体验账号" in login_text
    assert "演示账号" not in login_text
    assert "课堂" not in login_text


def test_recommendations_page_removes_classroom_cheatsheet(student_client):
    text = student_client.get("/recommendations").get_data(as_text=True)
    assert "课堂讲解小抄" not in text
    assert "How the demo works" not in text
    assert "本地规则演示" not in text
    assert "课程演示" not in text
    assert "课堂" not in text


def test_profile_page_has_completeness_editor_and_extended_sections(student_client):
    text = student_client.get("/profile").get_data(as_text=True)
    for label in [
        "资料完整度",
        "基础信息",
        "能力与经历",
        "参赛偏好",
        "技能标签",
        "证书与奖项",
        "竞赛与项目经历",
        "参赛目标",
        "期望赛事级别",
        "兴趣赛道",
        "保存画像",
    ]:
        assert label in text
    assert 'id="skill-input"' in text
    assert 'id="skills" name="skills"' in text
    assert 'name="profile_extended"' in text
    assert 'name="competition_goals"' in text
    assert 'name="preferred_levels"' in text


def test_profile_saves_extended_fields_for_ai(student_client, app):
    response = student_client.post(
        "/profile",
        data={
            "display_name": "林晓",
            "grade": "大三",
            "major": "计算机科学与技术",
            "skills": "Python、数据分析、Flask",
            "interest_tracks": ["人工智能", "计算机"],
            "custom_tracks": "数据科学",
            "profile_extended": "1",
            "certificates": "CET-6、计算机二级",
            "experience": "参与校级数学建模竞赛，负责数据清洗与 Python 建模。\n完成过一个 Flask 项目。",
            "competition_goals": ["保研加分", "提升能力"],
            "weekly_hours": "5–10 小时",
            "team_preference": "组队参赛",
            "preferred_levels": ["省赛", "国赛"],
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "画像已保存" in response.get_data(as_text=True)

    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    try:
        user = dict(connection.execute(
            'SELECT * FROM "user" WHERE username = ?', ("student",)
        ).fetchone())
    finally:
        connection.close()

    assert "CET-6" in user["certificates"]
    assert "保研加分" in user["competition_goals"]
    assert user["weekly_hours"] == "5–10 小时"
    assert user["team_preference"] == "组队参赛"
    assert "国赛" in user["preferred_levels"]
    assert "数据清洗" in user["experience"]

    payload = profile_payload(user)
    assert payload["certificates"] == ["CET-6", "计算机二级"]
    assert payload["competition_goals"] == ["保研加分", "提升能力"]
    assert payload["preferred_levels"] == ["省赛", "国赛"]
    assert payload["team_preference"] == "组队参赛"

    page = student_client.get("/profile").get_data(as_text=True)
    assert "CET-6、计算机二级" in page
    assert "参与校级数学建模竞赛" in page
    assert "5–10 小时" in page
    assert "证书 2" in page


def test_172_detail_parser_extracts_content_and_skips_material_links():
    html = """
    <html><body>
      <div class="arzbt"><h2>2026年测试赛事报名通知</h2></div>
      <div class="arznn">
        <p>大赛名称：2026年测试赛事</p>
        <p>报名入口：<a href="https://signup.example.com/?reg=3">立即报名</a></p>
        <p>资料下载：<a href="https://pan.baidu.com/s/abcd">下载报名表</a></p>
        <p>本文信息搜集整理自互联网，信息版权及活动解释权归主办单位所有，全国大学生比赛信息网仅作媒体支持。</p>
      </div>
    </body></html>
    """
    data = _parse_172_detail(html, "http://bisai.172xiaoyuan.com/x/1.html")
    assert data["title"] == "2026年测试赛事报名通知"
    assert data["registration_url"] == "https://signup.example.com/?reg=3"
    assert "立即报名" in data["detail_content"]
    assert "本文信息搜集整理自互联网" not in data["detail_content"]
    assert "全国大学生比赛信息网仅作媒体支持" not in data["detail_content"]


def test_pick_article_link_prefers_registration_system_over_file_host():
    soup = BeautifulSoup(
        '<div><p><a href="https://pan.baidu.com/s/abcd">下载附件</a>'
        '<a href="https://contest.example.org/">中国好创意大赛报名系统</a></p></div>',
        "html.parser",
    )
    registration_url, official_url = _pick_article_link(
        soup, "https://jingsaitongzhi.com/notices/example"
    )
    assert registration_url == "https://contest.example.org/"
    assert official_url == "https://contest.example.org/"


def test_172_detail_parser_falls_back_to_plain_text_official_url():
    html = """
    <html><body>
      <div class="arznn">
        <p>大赛名称：纯文本官网示例</p>
        <p>报名请登录大赛官网（https://official.example.org/）注册报名。</p>
      </div>
    </body></html>
    """
    data = _parse_172_detail(html, "http://bisai.172xiaoyuan.com/x/2.html")
    assert data["official_url"] == "https://official.example.org/"
    assert data["registration_url"] == ""


def test_cleaner_preserves_new_detail_fields():
    cleaned = clean_competition_item(
        {
            "title": "2026年测试赛事",
            "detail_url": "https://example.test/notices/1",
            "summary": "一段简介",
            "detail_content": "第一段正文\n\n第二段正文",
            "registration_url": "https://example.test/register",
            "event_start": "2026-11-20 00:00:00",
            "event_end": "2026-12-20 00:00:00",
        },
        {"name": "测试来源", "base_url": "https://example.test"},
    )
    assert cleaned["registration_url"] == "https://example.test/register"
    assert cleaned["detail_content"] == "第一段正文\n第二段正文"
    assert cleaned["event_start"] == "2026-11-20"
    assert cleaned["event_end"] == "2026-12-20"


def test_init_db_adds_detail_columns_to_existing_database(tmp_path):
    database = tmp_path / "legacy.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE competition (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            organizer TEXT,
            category TEXT NOT NULL DEFAULT '其他',
            tags TEXT NOT NULL DEFAULT '[]',
            summary TEXT,
            registration_start TEXT,
            registration_deadline TEXT,
            detail_url TEXT NOT NULL UNIQUE,
            official_url TEXT,
            source_name TEXT NOT NULL,
            source_url TEXT,
            published_at TEXT,
            fetched_at TEXT NOT NULL,
            is_demo INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    connection.commit()
    connection.close()

    create_app({
        "TESTING": True,
        "SECRET_KEY": "legacy-test",
        "DATABASE_PATH": str(database),
        "SEED_DEMO": False,
        "DEMO_MODE": False,
        "CSRF_ENABLED": False,
        "RATE_LIMIT_ENABLED": False,
    })

    connection = sqlite3.connect(database)
    try:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(competition)")}
        user_columns = {row[1] for row in connection.execute('PRAGMA table_info("user")')}
    finally:
        connection.close()
    assert {"registration_url", "event_start", "event_end", "detail_content"} <= columns
    assert {
        "experience", "certificates", "competition_goals",
        "weekly_hours", "team_preference", "preferred_levels",
    } <= user_columns
