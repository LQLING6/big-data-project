"""赛事列表、详情和订阅。"""
from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from ..db import get_db
from ..decorators import login_required
from ..services.catalog import (
    categories,
    get_competition,
    is_subscribed,
    list_competitions,
    registration_action,
    related_competitions,
    subscription_ids,
    total_pages,
)
from ..services.deadlines import (
    list_competition_deadlines,
    list_deadline_changes,
)
from ..services.eligibility import (
    evaluate_eligibility,
    parse_eligibility_json,
    summarize_eligibility_rules,
)
from ..services.notifications import sync_deadline_reminders
from ..utils import clean_text, safe_next_url


bp = Blueprint("competitions", __name__)


@bp.route("/competitions")
def index():
    db = get_db()
    query = clean_text(request.args.get("q"))
    category = clean_text(request.args.get("category"))
    page = request.args.get("page", 1, type=int) or 1
    page = max(1, page)
    per_page = current_app.config["PER_PAGE"]
    rows, total = list_competitions(
        db, query=query, category=category, page=page, per_page=per_page
    )
    pages = total_pages(total, per_page)
    if page > pages:
        page = pages
        rows, total = list_competitions(
            db, query=query, category=category, page=page, per_page=per_page
        )
    subscribed = subscription_ids(db, g.user["id"]) if g.user else set()
    return render_template(
        "competitions/list.html",
        competitions=rows,
        total=total,
        page=page,
        pages=pages,
        per_page=per_page,
        categories=categories(db),
        q=query,
        category=category,
        subscribed_ids=subscribed,
    )


@bp.route("/competitions/<int:competition_id>")
def detail(competition_id: int):
    db = get_db()
    competition = get_competition(db, competition_id)
    if competition is None:
        abort(404)
    deadlines = list_competition_deadlines(db, competition, sync=True)
    db.commit()
    deadline_changes = list_deadline_changes(db, competition_id, limit=6)
    eligibility_rules = parse_eligibility_json(competition.get("eligibility_json"))
    eligibility = evaluate_eligibility(competition, g.user) if g.user else None
    is_subscribed_now = is_subscribed(db, g.user["id"], competition_id) if g.user else False
    return render_template(
        "competitions/detail.html",
        competition=competition,
        registration=registration_action(competition),
        deadlines=deadlines,
        deadline_changes=deadline_changes,
        eligibility=eligibility,
        eligibility_summary=summarize_eligibility_rules(eligibility_rules),
        subscribed=is_subscribed_now,
        subscribed_ids={competition_id} if is_subscribed_now else set(),
        related=related_competitions(db, competition["category"], competition_id),
    )


@bp.route("/competitions/<int:competition_id>/subscribe", methods=["POST"])
@login_required
def toggle_subscription(competition_id: int):
    db = get_db()
    competition = get_competition(db, competition_id)
    if competition is None:
        abort(404)
    subscribed = is_subscribed(db, g.user["id"], competition_id)
    if subscribed:
        db.execute(
            "DELETE FROM subscribe WHERE user_id = ? AND competition_id = ?",
            (g.user["id"], competition_id),
        )
        flash("已取消订阅这项赛事。", "info")
    else:
        db.execute(
            "INSERT OR IGNORE INTO subscribe (user_id, competition_id, created_at) "
            "VALUES (?, ?, datetime('now', 'localtime'))",
            (g.user["id"], competition_id),
        )
        flash("订阅成功，截止前 7 天内会生成站内提醒。", "success")
    sync_deadline_reminders(db, user_id=g.user["id"])
    db.commit()
    return redirect(safe_next_url(
        request.form.get("next"),
        url_for("competitions.detail", competition_id=competition_id),
    ))


@bp.route("/demo/notices")
def demo_notices():
    """本地教学样例的“通知列表”入口，跳转到真实赛事列表。"""
    return redirect(url_for("competitions.index"))


@bp.route("/demo/notices/<slug>")
def demo_notice_detail(slug: str):
    """把教学样例中保存的相对详情链接转到本地赛事详情页。"""
    db = get_db()
    row = db.execute(
        "SELECT id FROM competition WHERE detail_url = ?",
        (f"/demo/notices/{slug}",),
    ).fetchone()
    if row is None:
        abort(404)
    return redirect(url_for("competitions.detail", competition_id=row["id"]))
