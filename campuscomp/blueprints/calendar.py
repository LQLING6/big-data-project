"""竞赛日历：按月份展示多截止项和比赛时间，支持 ICS 导出。"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from flask import (
    Blueprint,
    Response,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from ..db import get_db
from ..services.deadlines import (
    calendar_events,
    month_grid,
    shift_month,
)
from ..utils import parse_datetime_value


bp = Blueprint("calendar", __name__)
WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _requested_scope() -> str:
    return "subscribed" if request.args.get("scope") == "subscribed" else "all"


def _month_events(events: list[dict]) -> tuple[list[dict], dict[str, list[dict]]]:
    by_day: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        parsed = parse_datetime_value(event.get("due_at"))
        if parsed is None:
            continue
        event["day"] = parsed.date()
        by_day[parsed.date().isoformat()].append(event)
    return events, by_day


@bp.route("/calendar")
def index():
    db = get_db()
    scope = _requested_scope()
    if scope == "subscribed" and g.user is None:
        flash("登录后可以按订阅赛事筛选日历。", "info")
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    year, month, weeks = month_grid(request.args.get("month"))
    events = calendar_events(
        db,
        user_id=g.user["id"] if g.user else None,
        subscribed_only=scope == "subscribed",
    )
    events, by_day = _month_events(events)
    month_events = [
        event for event in events
        if event["day"].year == year and event["day"].month == month
    ]
    return render_template(
        "calendar.html",
        year=year,
        month=month,
        month_label=f"{year}年{month}月",
        weeks=weeks,
        weekday_labels=WEEKDAY_LABELS,
        events_by_day=by_day,
        month_events=month_events,
        prev_month=shift_month(year, month, -1),
        next_month=shift_month(year, month, 1),
        current_month=f"{date.today():%Y-%m}",
        scope=scope,
        today=date.today(),
        subscribed_count=sum(1 for event in events if event.get("state", {}).get("tone") != "closed"),
    )


def _ics_escape(value) -> str:
    return (
        str(value or "")
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


@bp.route("/calendar.ics")
def ics():
    db = get_db()
    scope = _requested_scope()
    events = calendar_events(
        db,
        user_id=g.user["id"] if g.user else None,
        subscribed_only=scope == "subscribed",
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CampusComp AI//Competition Calendar//ZH",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:赛知 CampusComp AI 竞赛日历",
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]
    for event in events:
        parsed = parse_datetime_value(event.get("due_at"))
        if parsed is None:
            continue
        day = parsed.date()
        day_text = day.strftime("%Y%m%d")
        end_text = (day + timedelta(days=1)).strftime("%Y%m%d")
        url = (
            request.url_root.rstrip("/")
            + url_for("competitions.detail", competition_id=event["competition_id"])
        )
        description = (
            f"{event.get('kind_label') or event.get('label')}｜{event.get('competition_title')}\n"
            f"状态：{event.get('state', {}).get('label', '')}\n{url}"
        )
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:deadline-{event['id']}@campuscomp.local",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day_text}",
            f"DTEND;VALUE=DATE:{end_text}",
            f"SUMMARY:{_ics_escape(event.get('label') or '赛事时间')}：{_ics_escape(event.get('competition_title'))}",
            f"DESCRIPTION:{_ics_escape(description)}",
            f"URL:{url}",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    body = "\r\n".join(lines) + "\r\n"
    response = Response(body, mimetype="text/calendar")
    response.headers["Content-Type"] = "text/calendar; charset=utf-8"
    response.headers["Content-Disposition"] = 'inline; filename="campuscomp-calendar.ics"'
    response.headers["Cache-Control"] = "no-store"
    return response
