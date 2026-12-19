"""登录与管理员权限装饰器。"""
from __future__ import annotations

from functools import wraps

from flask import abort, flash, g, jsonify, redirect, request, url_for

from .utils import safe_next_url


def _is_admin_json_request() -> bool:
    return request.path.startswith("/admin/crawl")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if _is_admin_json_request():
                return jsonify({"error": "请先登录"}), 401
            flash("请先登录后继续操作。", "warning")
            return redirect(url_for(
                "auth.login",
                next=safe_next_url(request.full_path.rstrip("?")),
            ))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            if _is_admin_json_request():
                return jsonify({"error": "请先登录"}), 401
            flash("请先使用管理员账号登录。", "warning")
            return redirect(url_for(
                "auth.login",
                next=safe_next_url(request.full_path.rstrip("?")),
            ))
        if g.user.get("role") != "admin":
            if _is_admin_json_request():
                return jsonify({"error": "需要管理员权限"}), 403
            abort(403)
        return view(*args, **kwargs)
    return wrapped
