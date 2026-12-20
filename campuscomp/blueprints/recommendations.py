"""AI 推荐页面和生成接口。"""
from __future__ import annotations

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    url_for,
)

from ..db import get_db
from ..decorators import login_required
from ..services.ai_recommender import (
    cache_is_usable,
    catalog_hash,
    generate_recommendations,
    load_cache,
    profile_hash,
    profile_payload,
    recommendation_pool,
    save_cache,
)
from ..services.catalog import all_competitions
from ..services.eligibility import evaluate_eligibility


bp = Blueprint("recommendations", __name__)


def _rec_items(cache_result: dict | None, by_id: dict, profile: dict) -> list[dict]:
    items: list[dict] = []
    if not cache_result:
        return items
    for recommendation in cache_result.get("recommendations", []):
        competition = by_id.get(recommendation.get("competition_id"))
        if competition is None:
            continue
        items.append({
            "competition": competition,
            "reason": recommendation.get("reason", ""),
            "match_score": recommendation.get("match_score", 0),
            "eligibility": evaluate_eligibility(competition, profile),
        })
    return items


@bp.route("/recommendations")
@login_required
def index():
    db = get_db()
    competitions = all_competitions(db)
    by_id = {item["id"]: item for item in competitions}
    profile = profile_payload(g.user)
    pool, pool_meta = recommendation_pool(
        competitions, profile, config=current_app.config
    )
    current_profile_hash = profile_hash(profile)
    current_catalog_hash = catalog_hash(pool, current_app.config)
    cache = load_cache(db, g.user["id"])
    cache_usable = cache_is_usable(
        cache,
        profile_fingerprint=current_profile_hash,
        catalog_fingerprint=current_catalog_hash,
        config=current_app.config,
    )
    cache_result = cache["result"] if cache_usable else None
    stale = bool(cache) and not cache_usable
    return render_template(
        "recommendations.html",
        items=_rec_items(cache_result, by_id, profile),
        cache_result=cache_result,
        cache=cache,
        stale=stale,
        competition_count=len(competitions),
        candidate_count=len(pool),
        pool_meta=pool_meta,
        profile=profile,
        profile_complete=bool(profile["major"] and profile["skills"] and profile["interest_tracks"]),
    )


@bp.route("/recommendations/generate", methods=["POST"])
@login_required
def generate():
    db = get_db()
    limiter = current_app.extensions.get("rate_limiter")
    if current_app.config.get("RATE_LIMIT_ENABLED", True) and limiter is not None:
        limit = int(current_app.config.get("AI_GENERATE_MAX_ATTEMPTS", 10))
        window = int(current_app.config.get("AI_GENERATE_WINDOW_SECONDS", 600))
        if not limiter.allow(f"ai-generate:{g.user['id']}", limit, window):
            current_app.logger.warning("AI 生成触发限流：user_id=%s", g.user["id"])
            flash("生成推荐过于频繁，请稍后再试。", "warning")
            abort(429, description="生成推荐过于频繁，请稍后再试。")
    competitions = all_competitions(db)
    profile = profile_payload(g.user)
    pool, _pool_meta = recommendation_pool(
        competitions, profile, config=current_app.config
    )
    result = generate_recommendations(current_app.config, profile, pool)
    save_cache(
        db,
        user_id=g.user["id"],
        profile_fingerprint=profile_hash(profile),
        catalog_fingerprint=catalog_hash(pool, current_app.config),
        result=result,
    )
    db.commit()
    provider = result.get("provider")
    if provider == "local-rules":
        if "AI 接口暂时不可用" in result.get("summary", ""):
            flash("AI 接口调用失败，已使用本地规则备用推荐并写入缓存。", "warning")
        else:
            flash("已生成本地规则备用推荐并写入缓存。", "success")
    else:
        flash("AI 推荐已生成，并写入缓存。", "success")
    return redirect(url_for("recommendations.index"))
