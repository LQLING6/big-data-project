"""首页。"""
from __future__ import annotations

from flask import Blueprint, current_app, g, render_template

from ..db import get_db
from ..services.ai_recommender import (
    cache_is_usable,
    catalog_hash,
    load_cache,
    profile_hash,
    profile_payload,
    recommendation_pool,
)
from ..services.catalog import (
    all_competitions,
    categories,
    stats,
    subscription_ids,
    upcoming_competitions,
)
from ..services.notifications import sync_deadline_reminders
from ..services.sources import SourceConfigError, enabled_sources


bp = Blueprint("main", __name__)


@bp.route("/")
def index():
    db = get_db()
    data_stats = stats(db)
    category_list = categories(db)
    upcoming = upcoming_competitions(db, limit=6)
    source_count = 0
    try:
        source_count = len(enabled_sources(current_app.config))
    except SourceConfigError:
        source_count = 0
    subscribed_ids = subscription_ids(db, g.user["id"]) if g.user else set()

    home_recommendations: list[dict] = []
    home_cache = None
    if g.user is not None:
        sync_deadline_reminders(db, user_id=g.user["id"])
        db.commit()
        if g.user["role"] == "student":
            competitions = all_competitions(db)
            profile = profile_payload(g.user)
            pool, _pool_meta = recommendation_pool(
                competitions, profile, config=current_app.config
            )
            cache = load_cache(db, g.user["id"])
            if cache_is_usable(
                cache,
                profile_fingerprint=profile_hash(profile),
                catalog_fingerprint=catalog_hash(pool, current_app.config),
                config=current_app.config,
            ):
                home_cache = cache
                by_id = {item["id"]: item for item in competitions}
                for recommendation in cache["result"].get("recommendations", [])[:2]:
                    competition = by_id.get(recommendation.get("competition_id"))
                    if competition:
                        home_recommendations.append({
                            "competition": competition,
                            "reason": recommendation.get("reason", ""),
                            "match_score": recommendation.get("match_score", 0),
                        })

    return render_template(
        "home.html",
        stats=data_stats,
        categories=category_list,
        upcoming=upcoming,
        source_count=source_count,
        home_recommendations=home_recommendations,
        home_cache=home_cache,
        subscribed_ids=subscribed_ids,
    )
