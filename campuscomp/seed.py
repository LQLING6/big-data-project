"""首次启动时写入课程演示账号、赛事和示例画像。"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, time, timedelta

from werkzeug.security import generate_password_hash

from .services.outbox import enqueue_notification_email
from .utils import dump_json, now_iso


def _date_text(day: date, at: time | None = None) -> str:
    if at is None:
        return day.isoformat()
    return datetime.combine(day, at).strftime("%Y-%m-%d %H:%M")


def seed_demo(connection: sqlite3.Connection, config) -> bool:
    """只在完全空白的用户表上初始化，避免每次启动重复写演示数据。"""
    existing = connection.execute('SELECT COUNT(*) FROM "user"').fetchone()[0]
    if existing:
        return False

    today = date.today()
    now = now_iso()
    admin_username = config["DEMO_ADMIN_USERNAME"]
    student_username = config["DEMO_STUDENT_USERNAME"]
    designer_username = config["DEMO_STUDENT2_USERNAME"]

    users = [
        (
            admin_username, generate_password_hash(config["DEMO_ADMIN_PASSWORD"]),
            "admin", "系统管理员", "示例大学", None, None, None, 1,
            None, None, dump_json([]), dump_json([]),
            None, dump_json([]), dump_json([]), None, None, dump_json([]), now, now,
        ),
        (
            student_username, generate_password_hash(config["DEMO_STUDENT_PASSWORD"]),
            "student", "林晓", "示例大学", "本科", "2027", "student@example.test", 1,
            "大二", "计算机科学与技术",
            dump_json(["Python", "数据分析", "机器学习", "Flask"]),
            dump_json(["人工智能", "计算机", "数学建模"]),
            "参与校级数学建模竞赛，负责数据清洗与 Python 建模；完成过一个 Flask 课程项目，包含数据可视化与用户画像推荐。",
            dump_json(["CET-6", "计算机二级", "校级数学建模三等奖"]),
            dump_json(["保研加分", "提升能力", "积累作品"]),
            "5–10 小时", "组队参赛", dump_json(["省赛", "国赛"]), now, now,
        ),
        (
            designer_username, generate_password_hash(config["DEMO_STUDENT2_PASSWORD"]),
            "student", "陈墨", "示例大学", "本科", "2026", "designer@example.test", 1,
            "大三", "视觉传达设计",
            dump_json(["Photoshop", "品牌设计", "文案写作"]),
            dump_json(["艺术设计", "创新创业"]),
            "参与校园品牌视觉升级项目，负责主视觉与社交媒体物料；完成过一套非遗主题文创设计作品集。",
            dump_json(["Adobe 认证", "校级海报设计一等奖"]),
            dump_json(["积累作品", "就业竞争力"]),
            "3–5 小时", "组队参赛", dump_json(["校赛", "省赛"]), now, now,
        ),
    ]
    connection.executemany(
        'INSERT INTO "user" '
        "(username, password_hash, role, display_name, school, degree_level, "
        "graduation_year, email, email_enabled, grade, major, skills, "
        "interest_tracks, experience, certificates, competition_goals, "
        "weekly_hours, team_preference, preferred_levels, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        users,
    )

    competitions = [
        {
            "title": "全国大学生人工智能应用创新赛（2027）",
            "organizer": "中国人工智能学会",
            "category": "人工智能",
            "tags": ["人工智能", "机器学习", "数据分析", "Python"],
            "summary": "面向本科和研究生的人工智能应用创新赛事，鼓励围绕真实场景完成数据分析、模型训练和应用系统设计。适合具备 Python 基础、希望积累项目作品的同学。",
            "start": _date_text(today - timedelta(days=5)),
            "deadline": _date_text(today + timedelta(days=21), time(23, 59)),
            "slug": "ai-innovation-2027",
        },
        {
            "title": "全国大学生数学建模竞赛校内选拔赛",
            "organizer": "教务处 · 数学学院",
            "category": "数学建模",
            "tags": ["数学建模", "Python", "数据分析", "论文写作"],
            "summary": "校内选拔以三人团队形式完成建模、求解与论文撰写，优秀队伍将代表学校参加更高层级赛事。建议提前熟悉 Python、数据分析和论文表达。",
            "start": _date_text(today - timedelta(days=3)),
            "deadline": _date_text(today + timedelta(days=6), time(18, 0)),
            "slug": "math-modeling-selection",
        },
        {
            "title": "“互联网+”大学生创新创业大赛校赛",
            "organizer": "创新创业学院",
            "category": "创新创业",
            "tags": ["创新创业", "商业计划书", "项目路演", "团队协作"],
        "summary": "面向在校学生的创新创业项目选拔，覆盖创意组、成长组等赛道。项目需要明确问题、解决方案、商业模式和团队分工，鼓励跨专业组队。",
            "start": _date_text(today - timedelta(days=8)),
            "deadline": _date_text(today + timedelta(days=24)),
            "slug": "internet-plus-school",
        },
        {
            "title": "中国大学生计算机设计大赛",
            "organizer": "计算机学院",
            "category": "计算机",
            "tags": ["计算机", "软件开发", "UI设计", "产品设计"],
            "summary": "围绕软件应用、数字媒体、人工智能应用等方向提交作品。赛事重视创意、技术与展示，适合有 Web 开发、数据分析或视觉设计能力的同学参赛。",
            "start": _date_text(today - timedelta(days=10)),
            "deadline": _date_text(today + timedelta(days=36), time(17, 0)),
            "slug": "computer-design-2027",
        },
        {
            "title": "全国大学生机器人大赛",
            "organizer": "工程训练中心",
            "category": "机器人",
            "tags": ["机器人", "嵌入式", "算法", "硬件设计"],
            "summary": "以机器人系统设计、控制算法和工程实践为核心的综合赛事。适合机械、电子、计算机等专业学生组队，从方案、硬件到软件完成完整作品。",
            "start": _date_text(today - timedelta(days=6)),
            "deadline": _date_text(today + timedelta(days=12), time(12, 0)),
            "slug": "robot-competition-2027",
        },
        {
            "title": "全国大学生广告艺术大赛",
            "organizer": "新闻传播学院",
            "category": "艺术设计",
            "tags": ["艺术设计", "品牌设计", "视觉传达", "文案写作"],
            "summary": "以品牌传播、视觉设计和创意文案为主要方向的综合性赛事。参赛作品需要兼顾创意表达、传播目标和落地效果，欢迎设计、新闻传播等专业同学参加。",
            "start": _date_text(today - timedelta(days=7)),
            "deadline": _date_text(today + timedelta(days=29)),
            "slug": "ad-art-2027",
        },
        {
            "title": "大学生数据要素素质大赛（2027）",
            "organizer": "数据科学学院",
            "category": "数据科学",
            "tags": ["数据分析", "数据标注", "数据可视化", "Python"],
        "summary": "围绕数据生成、数据标注、数据分析、可视化和智能体开发等方向，考察从数据采集到应用表达的完整能力。适合希望把所学技能用于真实项目的同学。",
            "start": _date_text(today - timedelta(days=4)),
            "deadline": _date_text(today + timedelta(days=4), time(23, 59)),
            "slug": "data-quality-2027",
        },
        {
            "title": "大学生英语演讲比赛（往期示例）",
            "organizer": "外国语学院",
            "category": "其他",
            "tags": ["英语演讲", "表达能力"],
        "summary": "一条已经截止的往期赛事，用来展示系统中的“已截止”状态与搜索、筛选能力。",
            "start": _date_text(today - timedelta(days=40)),
            "deadline": _date_text(today - timedelta(days=10)),
            "slug": "english-speech-past",
        },
    ]

    for item in competitions:
        connection.execute(
            "INSERT INTO competition "
            "(title, organizer, category, tags, summary, registration_start, "
            "registration_deadline, detail_url, official_url, source_name, source_url, "
            "published_at, fetched_at, is_demo, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (
                item["title"], item["organizer"], item["category"],
                dump_json(item["tags"]), item["summary"], item["start"],
                item["deadline"], f"demo://seed/{item['slug']}", None,
        "内置示例数据", "demo://seed",
                _date_text(today - timedelta(days=6)), now, now, now,
            ),
        )

    student_id = connection.execute(
        'SELECT id FROM "user" WHERE username = ?', (student_username,)
    ).fetchone()["id"]
    designer_id = connection.execute(
        'SELECT id FROM "user" WHERE username = ?', (designer_username,)
    ).fetchone()["id"]
    math_id = connection.execute(
        "SELECT id FROM competition WHERE detail_url = ?",
        ("demo://seed/math-modeling-selection",),
    ).fetchone()["id"]
    ai_id = connection.execute(
        "SELECT id FROM competition WHERE detail_url = ?",
        ("demo://seed/ai-innovation-2027",),
    ).fetchone()["id"]
    ad_id = connection.execute(
        "SELECT id FROM competition WHERE detail_url = ?",
        ("demo://seed/ad-art-2027",),
    ).fetchone()["id"]

    connection.executemany(
        "INSERT INTO subscribe (user_id, competition_id, created_at) VALUES (?, ?, ?)",
        [
            (student_id, math_id, now),
            (student_id, ai_id, now),
            (designer_id, ad_id, now),
        ],
    )

    welcome = "欢迎使用赛知 CampusComp AI。先去赛事广场浏览，或在“AI 推荐”中生成你的个性化清单。"
    connection.executemany(
        "INSERT INTO notification "
        "(user_id, competition_id, type, title, content, link, is_read, dedupe_key, created_at) "
        "VALUES (?, NULL, 'system', ?, ?, ?, 0, 'welcome', ?)",
        [
            (student_id, "欢迎进入你的竞赛日历", welcome, "/competitions", now),
            (designer_id, "欢迎进入你的竞赛日历", welcome, "/competitions", now),
        ],
    )
    # 演示库也给欢迎通知入队邮件，方便管理员打开后台后直接看到 Outbox 队列。
    for row in connection.execute(
        "SELECT id, user_id, title, content, link, dedupe_key FROM notification "
        "WHERE dedupe_key = 'welcome' ORDER BY id"
    ).fetchall():
        enqueue_notification_email(
            connection,
            notification_id=row["id"],
            user_id=row["user_id"],
            subject=row["title"],
            content=row["content"],
            link=row["link"],
            dedupe_key=row["dedupe_key"],
        )
    connection.commit()
    return True
