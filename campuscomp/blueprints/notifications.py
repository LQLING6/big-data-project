"""站内通知列表与已读操作。"""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..decorators import login_required
from ..services.notifications import sync_deadline_reminders
from ..utils import now_iso, safe_next_url


bp = Blueprint("notifications", __name__)


@bp.route("/notifications")
@login_required
def index():
    db = get_db()
    sync_deadline_reminders(db, user_id=g.user["id"])
    db.commit()
    rows = db.execute(
        "SELECT * FROM notification WHERE user_id = ? "
        "ORDER BY is_read ASC, created_at DESC, id DESC",
        (g.user["id"],),
    ).fetchall()
    return render_template(
        "notifications.html",
        notifications=[dict(row) for row in rows],
    )


@bp.route("/notifications/<int:notification_id>/read", methods=["POST"])
@login_required
def mark_read(notification_id: int):
    db = get_db()
    db.execute(
        "UPDATE notification SET is_read = 1, read_at = ? "
        "WHERE id = ? AND user_id = ? AND is_read = 0",
        (now_iso(), notification_id, g.user["id"]),
    )
    db.commit()
    return redirect(safe_next_url(
        request.form.get("next"),
        url_for("notifications.index"),
    ))


@bp.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_all_read():
    db = get_db()
    db.execute(
        "UPDATE notification SET is_read = 1, read_at = ? "
        "WHERE user_id = ? AND is_read = 0",
        (now_iso(), g.user["id"]),
    )
    db.commit()
    flash("已把全部通知标记为已读。", "success")
    return redirect(url_for("notifications.index"))
