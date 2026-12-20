"""学生画像：基础信息、能力经历、参赛偏好和订阅。"""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..decorators import login_required
from ..services.catalog import subscribed_competitions
from ..utils import clean_multiline_text, clean_text, dump_json, json_list, now_iso


bp = Blueprint("profile", __name__)
GRADE_OPTIONS = ["大一", "大二", "大三", "大四", "研究生"]
DEGREE_OPTIONS = ["专科", "本科", "硕士", "博士"]
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TRACK_OPTIONS = [
    "人工智能", "计算机", "数据科学", "数学建模", "创新创业", "机器人",
    "艺术设计", "生命科学", "智能制造", "职业规划", "英语", "经济管理",
]
GOAL_OPTIONS = ["保研加分", "就业竞争力", "留学申请", "提升能力", "积累作品", "拓展人脉"]
LEVEL_OPTIONS = ["校赛", "省赛", "国赛", "国际赛", "不限"]
WEEKLY_HOURS_OPTIONS = ["1–3 小时", "3–5 小时", "5–10 小时", "10 小时以上"]
TEAM_PREFERENCE_OPTIONS = ["个人参赛", "组队参赛", "都可以"]


def _selected_options(values, options: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        cleaned = clean_text(value)
        if cleaned in options and cleaned not in result:
            result.append(cleaned)
    return result


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def index():
    db = get_db()
    if request.method == "POST":
        display_name = clean_text(request.form.get("display_name")) or g.user["username"]
        grade = clean_text(request.form.get("grade"))
        if grade and grade not in GRADE_OPTIONS:
            flash("请选择有效的年级。", "error")
            return redirect(url_for("profile.index"))
        major = clean_text(request.form.get("major"))[:80]
        # 新增字段用“字段是否存在”判断，兼容旧的客户端/测试提交，避免把已有值误清空。
        extra_fields: dict = {}
        if "school" in request.form:
            extra_fields["school"] = clean_text(request.form.get("school"))[:80] or None
        if "degree_level" in request.form:
            degree_level = clean_text(request.form.get("degree_level"))
            if degree_level and degree_level not in DEGREE_OPTIONS:
                flash("请选择有效的学历层次。", "error")
                return redirect(url_for("profile.index"))
            extra_fields["degree_level"] = degree_level or None
        if "graduation_year" in request.form:
            graduation_year = clean_text(request.form.get("graduation_year"))
            if graduation_year and not re.fullmatch(r"20\d{2}", graduation_year):
                flash("毕业年份请填写四位年份，例如 2027。", "error")
                return redirect(url_for("profile.index"))
            extra_fields["graduation_year"] = graduation_year or None
        if "profile_contact" in request.form:
            email = clean_text(request.form.get("email"))[:120]
            if email and not EMAIL_PATTERN.fullmatch(email):
                flash("邮箱格式不正确，请检查后重试。", "error")
                return redirect(url_for("profile.index"))
            extra_fields["email"] = email or None
            extra_fields["email_enabled"] = 1 if request.form.get("email_enabled") else 0
        skills = json_list(request.form.get("skills"))[:12]
        selected_tracks = [
            clean_text(item) for item in request.form.getlist("interest_tracks")
            if clean_text(item)
        ]
        custom_tracks = json_list(request.form.get("custom_tracks"))
        tracks: list[str] = []
        for track in [*selected_tracks, *custom_tracks]:
            if track and track not in tracks:
                tracks.append(track)
        tracks = tracks[:10]

        fields = {
            "display_name": display_name,
            "grade": grade or None,
            "major": major or None,
            "skills": dump_json(skills),
            "interest_tracks": dump_json(tracks),
        }
        fields.update(extra_fields)
        if request.form.get("profile_extended") == "1":
            experience = clean_multiline_text(request.form.get("experience"), limit=1200)
            certificates = json_list(request.form.get("certificates"))[:12]
            competition_goals = _selected_options(
                request.form.getlist("competition_goals"), GOAL_OPTIONS
            )
            weekly_hours = clean_text(request.form.get("weekly_hours"))
            if weekly_hours not in WEEKLY_HOURS_OPTIONS:
                weekly_hours = ""
            team_preference = clean_text(request.form.get("team_preference"))
            if team_preference not in TEAM_PREFERENCE_OPTIONS:
                team_preference = ""
            preferred_levels = _selected_options(
                request.form.getlist("preferred_levels"), LEVEL_OPTIONS
            )
            fields.update({
                "experience": experience or None,
                "certificates": dump_json(certificates),
                "competition_goals": dump_json(competition_goals),
                "weekly_hours": weekly_hours or None,
                "team_preference": team_preference or None,
                "preferred_levels": dump_json(preferred_levels),
            })

        assignments = ", ".join(f"{column} = ?" for column in fields)
        db.execute(
            f'UPDATE "user" SET {assignments}, updated_at = ? WHERE id = ?',
            [*fields.values(), now_iso(), g.user["id"]],
        )
        db.commit()
        flash("画像已保存。下一次生成推荐时会读取新的专业、技能、经历和参赛偏好。", "success")
        return redirect(url_for("profile.index"))

    skills = json_list(g.user.get("skills"))
    tracks = json_list(g.user.get("interest_tracks"))
    certificates = json_list(g.user.get("certificates"))
    goals = json_list(g.user.get("competition_goals"))
    weekly_hours = clean_text(g.user.get("weekly_hours"))
    team_preference = clean_text(g.user.get("team_preference"))
    levels = json_list(g.user.get("preferred_levels"))
    experience = clean_multiline_text(g.user.get("experience"))

    checks = [
        ("学校与学历", bool(g.user.get("school") and g.user.get("degree_level"))),
        ("年级", bool(g.user.get("grade"))),
        ("专业", bool(g.user.get("major"))),
        ("技能", bool(skills)),
        ("兴趣赛道", bool(tracks)),
        ("参赛目标", bool(goals)),
        ("竞赛/项目经历", bool(experience)),
        ("证书/奖项", bool(certificates)),
        ("每周投入", bool(weekly_hours)),
        ("组队偏好", bool(team_preference)),
        ("期望级别", bool(levels)),
    ]
    completion = sum(1 for _label, done in checks if done)
    completion_total = len(checks)
    completion_percent = int(round(completion / completion_total * 100))
    missing_labels = [label for label, done in checks if not done]

    return render_template(
        "profile.html",
        grade_options=GRADE_OPTIONS,
        degree_options=DEGREE_OPTIONS,
        track_options=TRACK_OPTIONS,
        goal_options=GOAL_OPTIONS,
        level_options=LEVEL_OPTIONS,
        weekly_hours_options=WEEKLY_HOURS_OPTIONS,
        team_preference_options=TEAM_PREFERENCE_OPTIONS,
        skills=skills,
        tracks=tracks,
        certificates=certificates,
        goals=goals,
        levels=levels,
        selected_tracks=[track for track in tracks if track in TRACK_OPTIONS],
        custom_tracks="、".join(track for track in tracks if track not in TRACK_OPTIONS),
        skills_text="、".join(skills),
        certificates_text="、".join(certificates),
        experience=experience,
        selected_goals=[goal for goal in goals if goal in GOAL_OPTIONS],
        selected_levels=[level for level in levels if level in LEVEL_OPTIONS],
        weekly_hours=weekly_hours,
        team_preference=team_preference,
        school=clean_text(g.user.get("school")),
        degree_level=clean_text(g.user.get("degree_level")),
        graduation_year=clean_text(g.user.get("graduation_year")),
        email=clean_text(g.user.get("email")),
        email_enabled=bool(g.user.get("email_enabled", 1)),
        completion=completion,
        completion_total=completion_total,
        completion_percent=completion_percent,
        missing_labels=missing_labels,
        subscriptions=subscribed_competitions(db, g.user["id"]),
    )
