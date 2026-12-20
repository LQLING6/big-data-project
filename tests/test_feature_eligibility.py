from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from campuscomp.services.ai_recommender import recommendation_pool
from campuscomp.services.eligibility import (
    evaluate_eligibility,
    extract_eligibility_rules,
)


def test_eligibility_extraction_is_conservative_and_handles_postgraduate():
    rules = extract_eligibility_rules(
        "面向全国高校在校本科生、硕士研究生，专业不限，每队不超过 5 人。"
    )
    assert rules["degree_levels"] == ["本科", "硕士"]
    assert rules["majors_include"] == ["不限"]
    assert rules["team_max"] == 5

    rules = extract_eligibility_rules("参赛资格：大二及以上本科生，个人参赛。")
    assert rules["degree_levels"] == ["本科"]
    assert rules["grades"] == ["大二", "大三", "大四"]

    rules = extract_eligibility_rules("仅限计算机、软件工程等相关专业本科生，3-5人团队。")
    assert rules["degree_levels"] == ["本科"]
    assert set(rules["majors_include"]) == {"计算机", "软件工程"}
    assert (rules["team_min"], rules["team_max"]) == (3, 5)

    assert extract_eligibility_rules("大赛设置初赛、复赛和决赛，具体时间另行通知。") == {}


def test_evaluate_eligibility_returns_three_states():
    competition = {
        "eligibility_json": json.dumps({
            "degree_levels": ["本科", "硕士"],
            "grades": ["大二", "大三", "大四"],
            "majors_include": ["计算机", "软件工程"],
            "team_min": 3,
            "team_max": 5,
        }, ensure_ascii=False)
    }
    eligible = evaluate_eligibility(competition, {
        "degree_level": "本科", "grade": "大三",
        "major": "计算机科学与技术", "team_preference": "组队参赛",
    })
    assert eligible["status"] == "eligible"
    assert eligible["tone"] == "moss"

    ineligible = evaluate_eligibility(competition, {
        "degree_level": "硕士", "grade": "研究生",
        "major": "视觉传达设计", "team_preference": "个人参赛",
    })
    assert ineligible["status"] == "ineligible"
    assert len(ineligible["reasons"]) >= 2

    # 画像缺少学历时不直接判不符合，保留 unknown 让用户核对。
    unknown = evaluate_eligibility(competition, {
        "degree_level": "", "grade": "大三",
        "major": "计算机科学与技术", "team_preference": "组队参赛",
    })
    assert unknown["status"] == "unknown"
    assert "学历" in "；".join(unknown["reasons"])

    assert evaluate_eligibility({"eligibility_json": "{}"}, {
        "degree_level": "本科", "grade": "大三", "major": "计算机",
    })["status"] == "unknown"


def test_recommendation_pool_filters_ineligible_but_keeps_unknown():
    profile = {
        "degree_level": "本科", "grade": "大三", "major": "计算机科学与技术",
        "skills": ["Python"], "interest_tracks": ["计算机"], "team_preference": "组队参赛",
    }
    competitions = [
        {
            "id": 1, "title": "本科可报", "registration_deadline": "2027-06-01",
            "is_demo": 0, "eligibility_json": json.dumps({"degree_levels": ["本科"]}),
        },
        {
            "id": 2, "title": "仅硕士", "registration_deadline": "2027-06-01",
            "is_demo": 0, "eligibility_json": json.dumps({"degree_levels": ["硕士"]}),
        },
        {
            "id": 3, "title": "资格未公布", "registration_deadline": "2027-06-01",
            "is_demo": 0, "eligibility_json": "{}",
        },
    ]
    selected, meta = recommendation_pool(
        competitions, profile,
        now=datetime(2026, 12, 20, 12, 0), limit=10, min_real=1,
    )
    assert [item["id"] for item in selected] == [1, 3]
    assert meta["eligibility_excluded"] == 1


def test_profile_saves_eligibility_and_email_fields(student_client, app):
    response = student_client.post(
        "/profile",
        data={
            "display_name": "林晓",
            "grade": "大三",
            "major": "计算机科学与技术",
            "school": "示例大学",
            "degree_level": "本科",
            "graduation_year": "2027",
            "email": "student2@example.test",
            "email_enabled": "1",
            "profile_contact": "1",
            "skills": "Python、Flask",
            "interest_tracks": ["计算机"],
            "profile_extended": "1",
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
    assert (user["school"], user["degree_level"], user["graduation_year"]) == (
        "示例大学", "本科", "2027",
    )
    assert user["email"] == "student2@example.test"
    assert user["email_enabled"] == 1

    bad = student_client.post(
        "/profile",
        data={
            "display_name": "林晓", "grade": "大三", "major": "计算机科学与技术",
            "email": "not-an-email", "profile_contact": "1",
        },
        follow_redirects=True,
    )
    assert "邮箱格式不正确" in bad.get_data(as_text=True)


def test_detail_page_shows_eligibility_for_student_and_anonymous(app, client, student_client):
    anonymous = client.get("/competitions/1").get_data(as_text=True)
    assert "登录查看资格匹配" in anonymous
    assert "学历：本科/硕士/博士" in anonymous

    logged_in = student_client.get("/competitions/1").get_data(as_text=True)
    assert "资格符合" in logged_in
    assert "学历符合（本科）" in logged_in
    page = student_client.get("/profile").get_data(as_text=True)
    assert 'name="school"' in page
    assert 'name="degree_level"' in page
    assert 'name="email"' in page
    assert 'name="email_enabled"' in page
