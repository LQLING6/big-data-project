"""赛知 CampusComp AI：Flask 应用工厂。

完整链路：爬虫采集 -> 清洗入库 -> 用户画像 -> AI 个性化推荐。
所有页面、接口和后台任务共享同一个 SQLite 数据库。
"""
from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime

from flask import Flask, g, jsonify, render_template, request, session, url_for

from config import Config

from .db import connect_db, database_path, get_db, init_app as init_db_hooks, init_db
from .seed import seed_demo
from .services.deadlines import sync_all_deadlines
from .services.eligibility import backfill_eligibility
from .services.ai_recommender import provider_info
from .services.notifications import (
    migrate_legacy_deadline_dedupe_keys,
    unread_count,
)
from .services.security import init_security
from .utils import (
    deadline_state,
    format_datetime,
    format_short_datetime,
    is_linkable_url,
    json_list,
)


def create_app(config_override: dict | None = None) -> Flask:
    project_root = Config.BASE_DIR
    app = Flask(
        __name__,
        template_folder=str(project_root / "templates"),
        static_folder=str(project_root / "static"),
        static_url_path="/static",
    )
    app.config.from_object(Config)
    if config_override:
        app.config.update(config_override)

    init_db(app)
    with closing(connect_db(database_path(app.config), autocommit=True)) as connection:
        if app.config.get("SEED_DEMO", True):
            seed_demo(connection, app.config)
        # 多截止项/资格条件上线后自动回填旧库；函数本身幂等，不覆盖人工已填内容。
        sync_all_deadlines(connection, record_changes=False)
        migrate_legacy_deadline_dedupe_keys(connection)
        backfill_eligibility(connection)
    init_db_hooks(app)

    from .blueprints.admin import bp as admin_bp
    from .blueprints.auth import bp as auth_bp
    from .blueprints.calendar import bp as calendar_bp
    from .blueprints.competitions import bp as competitions_bp
    from .blueprints.main import bp as main_bp
    from .blueprints.notifications import bp as notifications_bp
    from .blueprints.profile import bp as profile_bp
    from .blueprints.recommendations import bp as recommendations_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(calendar_bp)
    app.register_blueprint(competitions_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(recommendations_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(admin_bp)

    @app.before_request
    def load_logged_in_user() -> None:
        user_id = session.get("user_id")
        g.user = None
        if user_id is None:
            return
        row = get_db().execute(
            'SELECT id, username, role, display_name, school, degree_level, '
            'graduation_year, email, email_enabled, grade, major, skills, '
            'interest_tracks, experience, certificates, competition_goals, '
            'weekly_hours, team_preference, preferred_levels, created_at, updated_at '
            'FROM "user" WHERE id = ?',
            (user_id,),
        ).fetchone()
        if row is None:
            session.clear()
            return
        g.user = dict(row)

    @app.context_processor
    def inject_template_globals() -> dict:
        user = g.get("user")
        unread = unread_count(get_db(), user["id"]) if user else 0
        demo_accounts = []
        if app.config.get("DEMO_MODE", True):
            demo_accounts = [
                {
                    "role": "学生体验",
                    "username": app.config["DEMO_STUDENT_USERNAME"],
                    "password": app.config["DEMO_STUDENT_PASSWORD"],
                },
                {
                    "role": "设计专业体验",
                    "username": app.config["DEMO_STUDENT2_USERNAME"],
                    "password": app.config["DEMO_STUDENT2_PASSWORD"],
                },
                {
                    "role": "管理员体验",
                    "username": app.config["DEMO_ADMIN_USERNAME"],
                    "password": app.config["DEMO_ADMIN_PASSWORD"],
                },
            ]
        return {
            "current_user": user,
            "unread_count": unread,
            "ai_status": provider_info(app.config),
            "demo_accounts": demo_accounts,
            "current_year": datetime.now().year,
        }

    @app.template_filter("json_list")
    def json_list_filter(value):
        return json_list(value)

    @app.template_filter("format_datetime")
    def format_datetime_filter(value, with_time=True):
        return format_datetime(value, with_time=with_time)

    @app.template_filter("format_short_datetime")
    def format_short_datetime_filter(value):
        return format_short_datetime(value)

    @app.template_filter("deadline_state")
    def deadline_state_filter(competition):
        if isinstance(competition, dict):
            return deadline_state(competition)
        return {"tone": "neutral", "label": "时间待定", "days": None}

    @app.template_filter("is_linkable")
    def is_linkable_filter(value):
        return is_linkable_url(value)

    @app.template_filter("pretty_json")
    def pretty_json_filter(value):
        try:
            return json.dumps(json.loads(value), ensure_ascii=False, indent=2)
        except (TypeError, json.JSONDecodeError):
            return str(value)

    @app.template_global()
    def catalog_url(query: str = "", category: str = "", page: int = 1) -> str:
        """生成保留搜索/分类条件的赛事列表链接。"""
        params = {}
        if query:
            params["q"] = query
        if category:
            params["category"] = category
        if page and int(page) > 1:
            params["page"] = int(page)
        return url_for("competitions.index", **params)

    def show_error(code: int, title: str, message: str):
        return render_template(
            f"errors/{code}.html", code=code, title=title, message=message
        ), code

    @app.errorhandler(403)
    def forbidden(_error):
        return show_error(403, "没有访问权限", "这个页面只对管理员开放。")

    @app.errorhandler(404)
    def not_found(_error):
        return show_error(404, "页面不存在", "链接可能已经失效，或赛事已被删除。")

    @app.errorhandler(400)
    def bad_request(error):
        message = getattr(error, "description", "") or "请求格式或参数不正确。"
        if request.is_json or request.path.startswith("/admin/crawl"):
            return jsonify({"error": message}), 400
        return show_error(400, "请求无法处理", message)

    @app.errorhandler(429)
    def too_many_requests(error):
        message = getattr(error, "description", "") or "操作过于频繁，请稍后再试。"
        if request.is_json or request.path.startswith("/admin/crawl"):
            return jsonify({"error": message}), 429
        return show_error(429, "操作过于频繁", message)

    @app.errorhandler(413)
    def payload_too_large(error):
        message = "提交内容超过大小限制，请精简后重试。"
        if request.is_json:
            return jsonify({"error": message}), 413
        return show_error(413, "请求内容过大", message)

    @app.errorhandler(500)
    def server_error(_error):
        return show_error(500, "服务暂时不可用", "请查看终端日志，然后再试一次。")

    # 放在用户加载之后注册，这样 CSRF 校验失败时错误页仍能显示登录身份。
    init_security(app)
    return app
