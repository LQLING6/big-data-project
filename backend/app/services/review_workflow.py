from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawlers.normalized import NormalizedNotice
from app.db import utc
from app.models import Competition, NoticeVersion, Source
from app.services.normalized_ingestion import ensure_notice_version, publish_normalized_notice
from app.services.review_records import (
    APPROVED_ACTION,
    CORRECTED_ACTION,
    REJECTED_ACTION,
    get_review_record,
    record_review_decision,
    record_review_submission,
)


class ReviewNotFoundError(LookupError):
    """The requested review or related competition does not exist."""


class ReviewStateError(ValueError):
    """The review is not in a state that permits the requested action."""


def get_review_detail(db: Session, review_id: int) -> dict | None:
    record = get_review_record(db, review_id)
    if record is None:
        return None
    notice = NormalizedNotice.model_validate(record["payload"])
    published = record.get("published_snapshot")
    return {
        "review": {key: value for key, value in record.items() if key not in {"payload", "published_snapshot"}},
        "notice": record["payload"],
        "published": published,
        "proposed": _proposed_summary(notice),
        "field_comparison": _field_comparison(published, notice),
    }


def approve_review(db: Session, review_id: int, *, actor_id: int, reason: str) -> dict:
    record = get_review_record(db, review_id)
    if record is None:
        raise ReviewNotFoundError("待审记录不存在")
    if record["status"] != "pending":
        raise ReviewStateError(f"当前审核状态为 {record['status']}，不能批准")
    competition = db.scalar(select(Competition).where(
        Competition.id == record["competition_id"],
    ).with_for_update())
    if competition is None:
        raise ReviewNotFoundError("待审记录关联的赛事不存在")
    if competition.source_id != record["source_id"]:
        raise ReviewStateError("待审记录与赛事来源不一致")
    version = db.get(NoticeVersion, record["notice_version_id"])
    if version is None or version.notice_id != record["notice_id"]:
        raise ReviewStateError("待审记录关联的通知版本不存在")
    notice = NormalizedNotice.model_validate(record["payload"])

    published, calendar_entries = publish_normalized_notice(
        db,
        competition,
        notice,
        notice_version_id=version.id,
    )
    decision = record_review_decision(
        db,
        action=APPROVED_ACTION,
        review_id=review_id,
        competition_id=competition.id,
        actor_id=actor_id,
        reason=reason,
        details={
            "notice_version_id": version.id,
            "competition_version": published.version,
            "content_hash": record.get("content_hash"),
        },
    )
    db.flush()
    return {
        "review_id": review_id,
        "status": "approved",
        "competition_id": published.id,
        "competition_version": published.version,
        "notice_version_id": version.id,
        "calendar_entry_ids": [entry.id for entry in calendar_entries],
        "reviewed_by": actor_id,
        "reviewed_at": utc(decision.created_at).isoformat(),
        "reason": reason,
    }


def reject_review(db: Session, review_id: int, *, actor_id: int, reason: str) -> dict:
    record = get_review_record(db, review_id)
    if record is None:
        raise ReviewNotFoundError("待审记录不存在")
    if record["status"] != "pending":
        raise ReviewStateError(f"当前审核状态为 {record['status']}，不能驳回")
    competition = db.scalar(select(Competition).where(
        Competition.id == record["competition_id"],
    ).with_for_update())
    if competition is None:
        raise ReviewNotFoundError("待审记录关联的赛事不存在")
    decision = record_review_decision(
        db,
        action=REJECTED_ACTION,
        review_id=review_id,
        competition_id=competition.id,
        actor_id=actor_id,
        reason=reason,
        details={
            "notice_version_id": record["notice_version_id"],
            "competition_version": competition.version,
            "content_hash": record.get("content_hash"),
        },
    )
    db.flush()
    return {
        "review_id": review_id,
        "status": "rejected",
        "competition_id": competition.id,
        "competition_version": competition.version,
        "reviewed_by": actor_id,
        "reviewed_at": utc(decision.created_at).isoformat(),
        "reason": reason,
    }


def correct_review(
    db: Session,
    review_id: int,
    *,
    actor_id: int,
    reason: str,
    notice: NormalizedNotice,
) -> dict:
    record = get_review_record(db, review_id)
    if record is None:
        raise ReviewNotFoundError("待审记录不存在")
    if record["status"] not in {"pending", "rejected"}:
        raise ReviewStateError(f"当前审核状态为 {record['status']}，不能提交修正")
    if notice.sample_type != "real":
        raise ValueError("修正后的通知必须标记 sample_type=real")
    competition = db.scalar(select(Competition).where(
        Competition.id == record["competition_id"],
    ).with_for_update())
    if competition is None:
        raise ReviewNotFoundError("待审记录关联的赛事不存在")
    source = db.get(Source, record["source_id"])
    if source is None:
        raise ReviewNotFoundError("待审记录关联的来源不存在")

    notice_row, version, digest = ensure_notice_version(
        db,
        source,
        notice,
        competition=competition,
    )
    if digest == record.get("content_hash"):
        raise ValueError("修正内容与原待审版本相同，无需新建复核记录")

    new_submission = record_review_submission(
        db,
        source_id=source.id,
        competition_id=competition.id,
        notice_id=notice_row.id,
        notice_version_id=version.id,
        external_key=notice.external_key,
        content_hash=digest,
        payload=notice.model_dump(mode="json"),
        published_snapshot=record.get("published_snapshot"),
        reason=reason,
        actor_id=actor_id,
        supersedes_review_id=review_id,
        force_new=True,
    )
    record_review_decision(
        db,
        action=CORRECTED_ACTION,
        review_id=review_id,
        competition_id=competition.id,
        actor_id=actor_id,
        reason=reason,
        details={
            "new_review_id": new_submission.id,
            "new_notice_version_id": version.id,
            "content_hash": digest,
        },
    )
    db.flush()
    return {
        "old_review_id": review_id,
        "review_id": new_submission.id,
        "status": "pending",
        "competition_id": competition.id,
        "notice_id": notice_row.id,
        "notice_version_id": version.id,
        "supersedes_review_id": review_id,
        "reason": reason,
        "submitted_by": actor_id,
    }


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _proposed_summary(notice: NormalizedNotice) -> dict:
    return {
        "source_id": notice.source_id,
        "external_key": notice.external_key,
        "title": notice.title,
        "organizer": notice.organizer,
        "category": notice.category,
        "summary": notice.summary,
        "edition": notice.edition,
        "track": notice.track,
        "school_scope": notice.school_scope,
        "allowed_levels": list(notice.allowed_levels),
        "allowed_majors": list(notice.allowed_majors),
        "grade_min": notice.grade_min,
        "grade_max": notice.grade_max,
        "entry_url": notice.entry_url,
        "event_date": _iso(notice.event_date),
        "deadlines": [item.model_dump(mode="json") for item in notice.deadlines],
        "field_evidence": {
            key: value.model_dump(mode="json")
            for key, value in notice.field_evidence.items()
        },
        "field_states": {
            key: value.model_dump(mode="json")
            for key, value in notice.field_states.items()
        },
        "body": notice.body,
        "notice_version": notice.notice_version,
        "parser_version": notice.parser_version,
    }


def _field_comparison(published: dict | None, notice: NormalizedNotice) -> list[dict]:
    comparisons = [
        _compare_scalar_field(published, notice, field)
        for field in (
            "title", "organizer", "category", "summary", "edition", "track",
            "school_scope", "allowed_levels", "allowed_majors",
            "grade_min", "grade_max", "entry_url", "event_date",
        )
    ]
    comparisons.extend(_compare_deadlines(published, notice))
    return comparisons


def _compare_scalar_field(published: dict | None, notice: NormalizedNotice, field: str) -> dict:
    proposed_value = _proposed_scalar(notice, field)
    published_value = _published_scalar(published, field)
    return {
        "field": field,
        "published": published_value,
        "proposed": proposed_value,
        "changed": (proposed_value is not None) if published is None else published_value != proposed_value,
        "published_evidence": _published_field_evidence(published, field),
        "evidence": _proposed_field_evidence(notice, field),
    }


def _proposed_scalar(notice: NormalizedNotice, field: str):
    if field == "school_scope":
        return notice.school_scope
    if field == "entry_url":
        return notice.entry_url
    if field == "event_date":
        return _iso(notice.event_date)
    value = getattr(notice, field)
    return list(value) if isinstance(value, list) else value


def _published_scalar(published: dict | None, field: str):
    if published is None:
        return None
    if field == "school_scope":
        return published.get("allowed_school")
    if field == "entry_url":
        return published.get("entry_url")
    return published.get(field)


def _published_field_evidence(published: dict | None, field: str) -> dict | None:
    if published is None:
        return None
    fields = (published.get("evidence") or {}).get("fields") or {}
    value = fields.get(field)
    if value is None and field in {"school_scope", "allowed_levels", "allowed_majors", "grade_min", "grade_max"}:
        value = fields.get("eligibility")
    return value


def _proposed_field_evidence(notice: NormalizedNotice, field: str) -> dict | None:
    evidence = notice.field_evidence.get(field)
    if evidence is None and field in {"school_scope", "allowed_levels", "allowed_majors", "grade_min", "grade_max"}:
        evidence = notice.field_evidence.get("eligibility")
    if evidence is not None:
        return evidence.model_dump(mode="json")
    state_key = "grade_range" if field in {"grade_min", "grade_max"} else field
    state = notice.field_states.get(state_key)
    if state is None:
        return None
    payload = state.model_dump(mode="json")
    return payload


def _compare_deadlines(published: dict | None, notice: NormalizedNotice) -> list[dict]:
    published_deadlines = _published_deadlines(published)
    proposed_deadlines = {
        item.kind: {
            "precision": item.precision,
            "at": _iso(item.at),
            "on_date": _iso(item.on_date),
            "unknown_reason": item.unknown_reason,
        }
        for item in notice.deadlines
    }
    order = ("school_selection", "organizer_registration", "competition_schedule")
    kinds = [kind for kind in order if kind in published_deadlines or kind in proposed_deadlines]
    result: list[dict] = []
    for kind in kinds:
        published_value = published_deadlines.get(kind)
        proposed_value = proposed_deadlines.get(kind)
        evidence = next((item.evidence.model_dump(mode="json") for item in notice.deadlines if item.kind == kind), None)
        result.append({
            "field": f"deadline.{kind}",
            "published": published_value,
            "proposed": proposed_value,
            "changed": (proposed_value is not None) if published is None else published_value != proposed_value,
            "published_evidence": (published_value or {}).get("evidence"),
            "evidence": evidence,
        })
    return result


def _published_deadlines(published: dict | None) -> dict[str, dict]:
    if published is None:
        return {}
    result: dict[str, dict] = {
        "organizer_registration": {
            "precision": published.get("deadline_precision"),
            "at": published.get("deadline_at"),
            "on_date": published.get("deadline_date"),
            "unknown_reason": ((published.get("evidence") or {}).get("deadline") or {}).get("unknown_reason"),
            "evidence": (published.get("evidence") or {}).get("deadline"),
        },
    }
    for entry in published.get("calendar_entries") or []:
        result[entry["kind"]] = {
            "precision": entry.get("deadline_precision"),
            "at": entry.get("deadline_at"),
            "on_date": entry.get("deadline_date"),
            "unknown_reason": (entry.get("evidence") or {}).get("unknown_reason"),
            "evidence": entry.get("evidence"),
        }
    return result
