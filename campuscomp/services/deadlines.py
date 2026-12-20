"""多截止项、改期记录与日历查询。

设计原则：
- ``competition.registration_deadline/event_start/event_end`` 继续保留，作为抓取/兼容字段；
- 页面、日历和提醒逐渐读取 ``competition_deadline``；
- 已有赛事首次启动时自动回填，旧库不需要删表重建。
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime

from ..utils import (
    clean_text,
    effective_deadline,
    format_datetime,
    now_iso,
    parse_datetime_value,
)
from .cleaning import extract_registration_window, normalize_date


PRIMARY_KIND = "registration"
PRIMARY_LABEL = "报名/投稿截止"
REMINDER_KINDS = ("registration", "school", "submission", "preliminary", "semifinal", "final")
EVENT_KINDS = ("event_start", "event_end", "event")
KIND_LABELS = {
    "registration": PRIMARY_LABEL,
    "school": "校赛/校内截止",
    "submission": "作品/材料提交截止",
    "preliminary": "初赛",
    "semifinal": "复赛",
    "final": "决赛",
    "event_start": "比赛开始",
    "event_end": "比赛结束",
    "event": "比赛时间",
}


_FULL_DATE_RE = re.compile(
    r"(?P<year>\d{4})\s*[年/-]\s*(?P<month>\d{1,2})\s*[月/-]\s*(?P<day>\d{1,2})\s*日?"
    r"(?:\s*(?P<hour>\d{1,2})\s*[:：时点]\s*(?P<minute>\d{1,2})?\s*分?)?"
)
_TAIL_DATE_RE = re.compile(
    r"\s*(?:[-–—~～至到]\s*)?(?:(?P<year>\d{4})\s*年\s*)?"
    r"(?:(?P<month>\d{1,2})\s*月\s*)?(?P<day>\d{1,2})\s*日"
)


def _precision(value: str | None) -> str:
    if not value:
        return "unknown"
    if re.search(r"\d{1,2}\s*[:：时点]\s*\d{1,2}", value):
        return "exact"
    return "day"


def _dates_in_text(text: str) -> list[str]:
    """提取句子中的完整日期；支持同年的“6月1日-6月5日”简写范围。"""
    text = clean_text(text)
    dates: list[str] = []
    for match in _FULL_DATE_RE.finditer(text):
        normalized = normalize_date(match.group(0))
        if not normalized:
            continue
        if normalized not in dates:
            dates.append(normalized)
        tail = _TAIL_DATE_RE.match(text[match.end():])
        if not tail:
            continue
        try:
            year = int(tail.group("year") or match.group("year"))
            month = int(tail.group("month") or match.group("month"))
            day = int(tail.group("day"))
            tail_value = date(year, month, day).isoformat()
        except (TypeError, ValueError):
            continue
        if tail_value not in dates:
            dates.append(tail_value)
    return dates


def _extra_deadline_specs() -> list[tuple[str, str, tuple[str, ...], bool]]:
    """(kind, label, keywords, 是否要求出现截止语义)。"""
    return [
        ("school", KIND_LABELS["school"], ("校赛", "校内"), True),
        ("submission", KIND_LABELS["submission"], ("作品提交", "投稿", "材料提交", "论文提交"), True),
        ("preliminary", KIND_LABELS["preliminary"], ("初赛",), False),
        ("semifinal", KIND_LABELS["semifinal"], ("复赛",), False),
        ("final", KIND_LABELS["final"], ("决赛",), False),
        ("event", KIND_LABELS["event"], ("比赛时间", "赛事时间", "竞赛时间", "大赛时间"), False),
    ]


def extract_extra_deadlines(
    text: str | None,
    *,
    has_event_dates: bool = False,
) -> list[dict]:
    """从正文中保守提取带明确标签的额外时间点。

    只匹配“初赛/决赛/作品提交截止/校赛截止”等明确提示，宁缺毋滥；
    抽不到的行保持 unknown，不生成假截止。
    """
    content = clean_text(text)
    if not content:
        return []
    results: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for chunk in re.split(r"[\n。；;]+", content):
        sentence = clean_text(chunk)
        if not sentence or len(sentence) > 360:
            continue
        for kind, label, keywords, needs_cutoff in _extra_deadline_specs():
            if not any(keyword in sentence for keyword in keywords):
                continue
            if needs_cutoff and not any(word in sentence for word in ("截止", "截至")):
                continue
            if kind == "event" and has_event_dates:
                continue
            if not any(word in sentence for word in ("时间", "截止", "截至", "开始", "结束", "举办")):
                continue
            dates = _dates_in_text(sentence)
            if not dates:
                continue
            key = (kind, label)
            if key in seen:
                continue
            seen.add(key)
            start_at = dates[0] if len(dates) > 1 else None
            due_at = dates[-1]
            results.append({
                "kind": kind,
                "label": label,
                "start_at": start_at,
                "due_at": due_at,
                "precision": _precision(due_at),
                "is_primary": 0,
                "evidence_text": sentence[:260],
            })
            break
    return results


def build_deadline_candidates(competition: dict) -> list[dict]:
    """根据赛事字段/正文生成待同步的截止项列表。"""
    rows: list[dict] = []
    registration_start = clean_text(competition.get("registration_start")) or None
    registration_deadline = clean_text(competition.get("registration_deadline")) or None
    event_start = clean_text(competition.get("event_start")) or None
    event_end = clean_text(competition.get("event_end")) or None
    source_url = (
        clean_text(competition.get("source_url"))
        or clean_text(competition.get("detail_url"))
        or None
    )
    if registration_start or registration_deadline:
        rows.append({
            "kind": PRIMARY_KIND,
            "label": PRIMARY_LABEL,
            "start_at": registration_start,
            "due_at": registration_deadline,
            "precision": _precision(registration_deadline),
            "is_primary": 1,
            "evidence_text": None,
            "source_url": source_url,
        })
    if event_start:
        rows.append({
            "kind": "event_start",
            "label": KIND_LABELS["event_start"],
            "start_at": None,
            "due_at": event_start,
            "precision": _precision(event_start),
            "is_primary": 0,
            "evidence_text": None,
            "source_url": source_url,
        })
    if event_end:
        rows.append({
            "kind": "event_end",
            "label": KIND_LABELS["event_end"],
            "start_at": None,
            "due_at": event_end,
            "precision": _precision(event_end),
            "is_primary": 0,
            "evidence_text": None,
            "source_url": source_url,
        })
    text = competition.get("detail_content") or competition.get("summary") or ""
    for extra in extract_extra_deadlines(
        text,
        has_event_dates=bool(event_start or event_end),
    ):
        extra["source_url"] = extra.get("source_url") or source_url
        rows.append(extra)

    # 同一 kind+label 只保留第一条；报名截止行必须拥有至少一个时间字段。
    deduped: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["kind"], row["label"])
        if key in seen:
            continue
        if row["kind"] == PRIMARY_KIND and not (row.get("start_at") or row.get("due_at")):
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def _deadline_row(connection: sqlite3.Connection, deadline_id: int) -> dict | None:
    row = connection.execute(
        "SELECT * FROM competition_deadline WHERE id = ?", (deadline_id,)
    ).fetchone()
    return dict(row) if row else None


def sync_competition_deadlines(
    connection: sqlite3.Connection,
    competition: dict,
    *,
    candidates: list[dict] | None = None,
    record_changes: bool = True,
) -> list[dict]:
    """把赛事当前字段同步到多截止项表，并在时间变化时写入改期记录。

    返回本次产生的 deadline_change 记录（没有则为空列表）。
    """
    competition_id = int(competition["id"])
    candidates = candidates if candidates is not None else build_deadline_candidates(competition)
    existing_rows = [
        dict(row) for row in connection.execute(
            "SELECT * FROM competition_deadline WHERE competition_id = ?",
            (competition_id,),
        ).fetchall()
    ]
    by_key = {(row["kind"], row["label"]): row for row in existing_rows}
    now = now_iso()
    changes: list[dict] = []

    for candidate in candidates:
        kind = candidate["kind"]
        label = candidate["label"]
        key = (kind, label)
        new_start = candidate.get("start_at") or None
        new_due = candidate.get("due_at") or None
        current = by_key.get(key)
        if current is None:
            cursor = connection.execute(
                "INSERT INTO competition_deadline "
                "(competition_id, kind, label, start_at, due_at, precision, "
                "is_primary, evidence_text, source_url, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    competition_id, kind, label, new_start, new_due,
                    candidate.get("precision") or _precision(new_due),
                    int(candidate.get("is_primary", 0)),
                    candidate.get("evidence_text"),
                    candidate.get("source_url"),
                    now, now,
                ),
            )
            by_key[key] = _deadline_row(connection, cursor.lastrowid) or {}
            continue

        # 新抓取结果为空时，不用空值覆盖已有时间；已有值只在确实变化时更新。
        merged_start = new_start if new_start else current.get("start_at")
        merged_due = new_due if new_due else current.get("due_at")
        merged_precision = (
            candidate.get("precision")
            if new_due
            else current.get("precision")
        ) or _precision(merged_due)
        merged_evidence = current.get("evidence_text")
        if candidate.get("evidence_text"):
            merged_evidence = candidate["evidence_text"]
        merged_source = candidate.get("source_url") or current.get("source_url")
        old_start = current.get("start_at")
        old_due = current.get("due_at")
        time_changed = (old_start, old_due) != (merged_start, merged_due)
        other_changed = (
            current.get("precision") != merged_precision
            or current.get("is_primary") != int(candidate.get("is_primary", 0))
            or current.get("evidence_text") != merged_evidence
            or current.get("source_url") != merged_source
        )
        if not time_changed and not other_changed:
            continue
        connection.execute(
            "UPDATE competition_deadline SET start_at = ?, due_at = ?, precision = ?, "
            "is_primary = ?, evidence_text = ?, source_url = ?, updated_at = ? "
            "WHERE id = ?",
            (
                merged_start, merged_due, merged_precision,
                int(candidate.get("is_primary", 0)), merged_evidence,
                merged_source, now, current["id"],
            ),
        )
        if time_changed and record_changes:
            change_type = "updated"
            old_ref = old_due or old_start
            new_ref = merged_due or merged_start
            if old_ref and new_ref and old_ref != new_ref:
                cursor = connection.execute(
                    "INSERT INTO deadline_change "
                    "(competition_id, deadline_id, kind, label, change_type, "
                    "old_start_at, new_start_at, old_due_at, new_due_at, reason, "
                    "detected_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        competition_id, current["id"], kind, label, change_type,
                        old_start, merged_start, old_due, merged_due,
                        clean_text(current.get("evidence_text")) or None,
                        now, now,
                    ),
                )
                changes.append({
                    "id": cursor.lastrowid,
                    "competition_id": competition_id,
                    "deadline_id": current["id"],
                    "kind": kind,
                    "label": label,
                    "old_start_at": old_start,
                    "new_start_at": merged_start,
                    "old_due_at": old_due,
                    "new_due_at": merged_due,
                })
        by_key[key] = _deadline_row(connection, current["id"]) or current
    return changes


def sync_all_deadlines(
    connection: sqlite3.Connection,
    *,
    record_changes: bool = False,
) -> dict:
    """回填/同步全部赛事的截止项，供启动迁移和爬虫结束收尾使用。"""
    competitions = [
        dict(row) for row in connection.execute("SELECT * FROM competition").fetchall()
    ]
    changes: list[dict] = []
    for competition in competitions:
        changes.extend(
            sync_competition_deadlines(
                connection,
                competition,
                record_changes=record_changes,
            )
        )
    return {"competitions": len(competitions), "changes": changes}


def _deadline_row_state(row: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    deadline = effective_deadline(row.get("due_at"))
    if deadline is None:
        return {"tone": "neutral", "label": "时间待定", "days": None}
    if deadline < now:
        return {
            "tone": "closed",
            "label": "已结束" if row.get("kind") in EVENT_KINDS else "已截止",
            "days": None,
        }
    days = (deadline - now).total_seconds() / 86400
    if row.get("kind") in EVENT_KINDS:
        if days <= 7:
            return {"tone": "closing", "label": "即将开始", "days": max(0, int(days))}
        return {"tone": "open", "label": "已排期", "days": max(0, int(days))}
    if days <= 7:
        return {"tone": "closing", "label": "即将截止", "days": max(0, int(days))}
    return {"tone": "open", "label": "进行中", "days": max(0, int(days))}


def list_competition_deadlines(
    connection: sqlite3.Connection,
    competition: dict | None = None,
    *,
    competition_id: int | None = None,
    sync: bool = True,
) -> list[dict]:
    """读取赛事截止项；传入 competition 时顺手同步当前字段，避免旧数据不一致。"""
    if competition is not None:
        competition_id = int(competition["id"])
        if sync:
            sync_competition_deadlines(
                connection,
                competition,
                record_changes=False,
            )
    if competition_id is None:
        return []
    rows = [
        dict(row) for row in connection.execute(
            "SELECT * FROM competition_deadline WHERE competition_id = ? "
            "ORDER BY is_primary DESC, "
            "CASE WHEN due_at IS NULL OR due_at = '' THEN 1 ELSE 0 END, "
            "due_at ASC, id ASC",
            (competition_id,),
        ).fetchall()
    ]
    for row in rows:
        row["state"] = _deadline_row_state(row)
        row["kind_label"] = KIND_LABELS.get(row["kind"], row["label"])
    return rows


def list_deadline_changes(
    connection: sqlite3.Connection,
    competition_id: int,
    *,
    limit: int = 8,
) -> list[dict]:
    rows = connection.execute(
        "SELECT * FROM deadline_change WHERE competition_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (competition_id, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def calendar_events(
    connection: sqlite3.Connection,
    *,
    user_id: int | None = None,
    subscribed_only: bool = False,
) -> list[dict]:
    """返回日历可用的事件行；日期精度不足的行不强行放到某一天。"""
    params: list = []
    join = ""
    where = ["d.due_at IS NOT NULL", "d.due_at != ''"]
    if subscribed_only:
        if user_id is None:
            return []
        join = "JOIN subscribe s ON s.competition_id = c.id AND s.user_id = ? "
        params.append(user_id)
    sql = (
        "SELECT d.*, c.title AS competition_title, c.category, c.is_demo, "
        "c.registration_deadline AS primary_deadline "
        "FROM competition_deadline d "
        "JOIN competition c ON c.id = d.competition_id "
        f"{join} WHERE {' AND '.join(where)} "
        "ORDER BY d.due_at ASC, c.id ASC"
    )
    rows = [dict(row) for row in connection.execute(sql, params).fetchall()]
    events: list[dict] = []
    for row in rows:
        state = _deadline_row_state(row)
        row["state"] = state
        row["kind_label"] = KIND_LABELS.get(row["kind"], row["label"])
        row["display_date"] = format_datetime(row["due_at"])
        events.append(row)
    return events


def month_grid(month_value: str | None) -> tuple[int, int, list[list[date]]]:
    """解析 YYYY-MM 并返回月历网格；非法输入回退到当前月份。"""
    today = date.today()
    year, month = today.year, today.month
    match = re.fullmatch(r"(\d{4})-(\d{2})", str(month_value or "").strip())
    if match:
        candidate_year, candidate_month = int(match.group(1)), int(match.group(2))
        if 2000 <= candidate_year <= 2100 and 1 <= candidate_month <= 12:
            year, month = candidate_year, candidate_month
    import calendar as calendar_module
    cal = calendar_module.Calendar(firstweekday=0)
    weeks = [
        [day if day != 0 else None for day in week]
        for week in cal.monthdatescalendar(year, month)
    ]
    return year, month, weeks


def shift_month(year: int, month: int, delta: int) -> str:
    current = year * 12 + (month - 1) + delta
    return f"{current // 12:04d}-{current % 12 + 1:02d}"
