"""登录、注册和退出。"""
from __future__ import annotations

import re
import sqlite3

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import get_db
from ..services.notifications import create_welcome_notification, sync_deadline_reminders
from ..services.security import client_ip
from ..utils import clean_text, now_iso, safe_next_url


bp = Blueprint("auth", __name__)
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,30}$")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("main.index"))
    next_url = safe_next_url(request.values.get("next"))
    if request.method == "POST":
        username = clean_text(request.form.get("username"))
        password = request.form.get("password", "")
        limiter = current_app.extensions.get("rate_limiter")
        rate_enabled = bool(
            current_app.config.get("RATE_LIMIT_ENABLED", True) and limiter is not None
        )
        login_keys: list[tuple[str, int]] = []
        login_window = int(current_app.config.get("LOGIN_WINDOW_SECONDS", 600))
        if rate_enabled:
            ip = client_ip()
            login_keys = [
                (
                    f"login:{ip}:{username.lower()}",
                    int(current_app.config.get("LOGIN_MAX_ATTEMPTS", 8)),
                ),
                (
                    f"login-ip:{ip}",
                    int(current_app.config.get("LOGIN_IP_MAX_ATTEMPTS", 30)),
                ),
            ]
            if any(
                not limiter.check(key, limit, login_window)
                for key, limit in login_keys
            ):
                current_app.logger.warning("登录触发限流：ip=%s username=%s", ip, username)
                flash("登录尝试过于频繁，请稍后再试。", "warning")
                abort(429, description="登录尝试过于频繁，请稍后再试。")
        row = get_db().execute(
            'SELECT * FROM "user" WHERE username = ?', (username,)
        ).fetchone()
        if row is None or not check_password_hash(row["password_hash"], password):
            if rate_enabled:
                for key, _limit in login_keys:
                    limiter.record(key, login_window)
            flash("用户名或密码不正确，请重新输入。", "error")
        else:
            if rate_enabled:
                for key, _limit in login_keys:
                    limiter.reset(key)
            session.clear()
            session["user_id"] = row["id"]
            session.permanent = True
            # 登录时顺手检查一次订阅赛事的截止提醒，避免课堂演示必须等后台任务。
            db = get_db()
            sync_deadline_reminders(db, user_id=row["id"])
            db.commit()
            flash(f"欢迎回来，{row['display_name'] or row['username']}！", "success")
            return redirect(next_url)
    return render_template("auth/login.html", next=next_url)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("main.index"))
    if request.method == "POST":
        limiter = current_app.extensions.get("rate_limiter")
        if current_app.config.get("RATE_LIMIT_ENABLED", True) and limiter is not None:
            limit = int(current_app.config.get("REGISTER_MAX_ATTEMPTS", 5))
            window = int(current_app.config.get("REGISTER_WINDOW_SECONDS", 3600))
            if not limiter.allow(f"register:{client_ip()}", limit, window):
                current_app.logger.warning("注册触发限流：ip=%s", client_ip())
                flash("注册操作过于频繁，请稍后再试。", "warning")
                abort(429, description="注册操作过于频繁，请稍后再试。")
        username = clean_text(request.form.get("username"))
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        display_name = clean_text(request.form.get("display_name")) or username
        if not USERNAME_PATTERN.fullmatch(username):
            flash("用户名需为 3–30 位字母、数字或下划线。", "error")
        elif len(password) < 6:
            flash("密码至少 6 位。", "error")
        elif password != confirm:
            flash("两次输入的密码不一致。", "error")
        else:
            now = now_iso()
            db = get_db()
            try:
                cursor = db.execute(
                    'INSERT INTO "user" '
                    "(username, password_hash, role, display_name, skills, "
                    "interest_tracks, created_at, updated_at) "
                    "VALUES (?, ?, 'student', ?, '[]', '[]', ?, ?)",
                    (username, generate_password_hash(password), display_name, now, now),
                )
                create_welcome_notification(db, cursor.lastrowid)
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                flash("这个用户名已被使用，请换一个。", "error")
            else:
                session.clear()
                session["user_id"] = cursor.lastrowid
                session.permanent = True
                flash("注册成功，已经自动登录。", "success")
                return redirect(url_for("profile.index"))
    return render_template("auth/register.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("已退出登录。", "info")
    return redirect(url_for("main.index"))
