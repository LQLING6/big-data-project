from __future__ import annotations

import copy
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utc
from app.models import AuditLog, Competition


SUBMITTED_ACTION = "notice_review_submitted"
APPROVED_ACTION = "notice_review_approved"
REJECTED_ACTION = "notice_review_rejected"
CORRECTED_ACTION = "notice_review_corrected"
REVIEW_ACTIONS = (SUBMITTED_ACTION, APPROVED_ACTION, REJECTED_ACTION, CORRECTED_ACTION)


def _iso(value: datetime | None) -> str | None:
    return utc(value).isoformat() if value is not None else None


def snapshot_competition(competition: Competition | None) -> dict | None:
    """Capture the currently published competition facts for later comparison."""

    if competition is None or competition.review_status != "approved":
        return None
    evidence = copy.deepcopy(competition.evidence or {})
    return {
        "competition_id": competition.id,
        "version": competition.version,
        "review_status": competition.review_status,
        "title": competition.title,
        "organizer": competition.organizer,
        "category": competition.category,
        "summary": competition.summary,
        "edition": competition.edition,
        "track": (evidence.get("scope") or {}).get("track"),
        "source_url": competition.source_url,
        "tags": copy.deepcopy(competition.tags or []),
        "skill_tags": copy.deepcopy(competition.skill_tags or []),
        "allowed_majors": copy.deepcopy(competition.allowed_majors or []),
        "allowed_levels": copy.deepcopy(competition.allowed_levels or []),
        "allowed_school": competition.allowed_school,
        "grade_min": competition.grade_min,
        "grade_max": competition.grade_max,
        "deadline_precision": competition.deadline_precision,
        "deadline_at": _iso(competition.deadline_at),
        "deadline_date": competition.deadline_date,
        "deadline_kind": competition.deadline_kind,
        "event_date": competition.event_date,
        "entry_url": evidence.get("entry_url"),
        "evidence": evidence,
        "calendar_entries": [
            {
                "kind": entry.kind,
                "label": entry.label,
                "scope": entry.scope,
                "deadline_precision": entry.deadline_precision,
                "deadline_at": _iso(entry.deadline_at),
                "deadline_date": entry.deadline_date,
                "source_url": entry.source_url,
                "evidence": copy.deepcopy(entry.evidence or {}),
            }
            for entry in competition.calendar_entries
        ],
    }


def record_review_submission(
    db: Session,
    *,
    source_id: int,
    competition_id: int,
    notice_id: int,
    notice_version_id: int,
    external_key: str,
    content_hash: str,
    payload: dict,
    published_snapshot: dict | None,
    reason: str,
    actor_id: int | None = None,
    supersedes_review_id: int | None = None,
    force_new: bool = False,
) -> AuditLog:
    """Store one pending normalized notice snapshot in the existing audit store."""

    logs = _review_logs(db)
    existing = next((
        log for log in logs
        if log.action == SUBMITTED_ACTION
        and (log.detail or {}).get("competition_id") == competition_id
        and (log.detail or {}).get("notice_version_id") == notice_version_id
    ), None)
    if existing is not None and not force_new:
        return existing

    if supersedes_review_id is None:
        states = _derive_review_states(logs)
        pending_ids = [
            log.id for log in logs
            if log.action == SUBMITTED_ACTION
            and states.get(log.id) == "pending"
            and (log.detail or {}).get("competition_id") == competition_id
        ]
        if pending_ids:
            supersedes_review_id = max(pending_ids)

    review_kind = "update" if published_snapshot else "new"
    log = AuditLog(
        actor_id=actor_id,
        action=SUBMITTED_ACTION,
        object_id=competition_id,
        detail={
            "review_kind": review_kind,
            "source_id": source_id,
            "competition_id": competition_id,
            "notice_id": notice_id,
            "notice_version_id": notice_version_id,
            "external_key": external_key,
            "content_hash": content_hash,
            "payload": payload,
            "published_snapshot": published_snapshot,
            "supersedes_review_id": supersedes_review_id,
            "reason": reason,
        },
    )
    db.add(log)
    db.flush()
    return log


def record_review_decision(
    db: Session,
    *,
    action: str,
    review_id: int,
    competition_id: int,
    actor_id: int,
    reason: str,
    details: dict | None = None,
) -> AuditLog:
    if action not in {APPROVED_ACTION, REJECTED_ACTION, CORRECTED_ACTION}:
        raise ValueError("不支持的审核动作")
    detail = {
        "review_id": review_id,
        "competition_id": competition_id,
        "reason": reason,
        **(details or {}),
    }
    log = AuditLog(actor_id=actor_id, action=action, object_id=competition_id, detail=detail)
    db.add(log)
    db.flush()
    return log


def list_review_records(db: Session, *, status: str | None = None) -> list[dict]:
    logs = _review_logs(db)
    states = _derive_review_states(logs)
    records = [
        _summary(log, states[log.id], logs)
        for log in logs
        if log.action == SUBMITTED_ACTION
    ]
    records.sort(key=lambda item: item["review_id"], reverse=True)
    return [item for item in records if status is None or item["status"] == status]


def get_review_record(db: Session, review_id: int) -> dict | None:
    logs = _review_logs(db)
    states = _derive_review_states(logs)
    submitted = next((
        log for log in logs
        if log.id == review_id and log.action == SUBMITTED_ACTION
    ), None)
    if submitted is None:
        return None
    record = _summary(submitted, states[review_id], logs)
    record["payload"] = copy.deepcopy((submitted.detail or {}).get("payload") or {})
    record["published_snapshot"] = copy.deepcopy((submitted.detail or {}).get("published_snapshot"))
    record["superseded_by"] = next((
        log.id for log in logs
        if log.action == SUBMITTED_ACTION
        and (log.detail or {}).get("supersedes_review_id") == review_id
    ), None)
    record["corrections"] = [
        {
            "audit_id": log.id,
            "actor_id": log.actor_id,
            "created_at": _iso(log.created_at),
            "reason": (log.detail or {}).get("reason"),
            "new_review_id": (log.detail or {}).get("new_review_id"),
            "new_notice_version_id": (log.detail or {}).get("new_notice_version_id"),
        }
        for log in logs
        if log.action == CORRECTED_ACTION and (log.detail or {}).get("review_id") == review_id
    ]
    return record


def _review_logs(db: Session) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(
        AuditLog.action.in_(REVIEW_ACTIONS),
    ).order_by(AuditLog.id)).all())


def _derive_review_states(logs: list[AuditLog]) -> dict[int, str]:
    submitted_ids = [log.id for log in logs if log.action == SUBMITTED_ACTION]
    decisions: dict[int, str] = {}
    superseded: set[int] = set()
    for log in logs:
        detail = log.detail or {}
        review_id = detail.get("review_id")
        if log.action == APPROVED_ACTION and review_id is not None:
            decisions[int(review_id)] = "approved"
        elif log.action == REJECTED_ACTION and review_id is not None:
            decisions[int(review_id)] = "rejected"
        elif log.action == SUBMITTED_ACTION:
            previous = detail.get("supersedes_review_id")
            if previous is not None:
                superseded.add(int(previous))
    states: dict[int, str] = {}
    for review_id in submitted_ids:
        if review_id in decisions:
            states[review_id] = decisions[review_id]
        elif review_id in superseded:
            states[review_id] = "superseded"
        else:
            states[review_id] = "pending"
    return states


def _summary(log: AuditLog, status: str, logs: list[AuditLog]) -> dict:
    detail = log.detail or {}
    payload = detail.get("payload") or {}
    decision_log = next((
        item for item in reversed(logs)
        if item.action in {APPROVED_ACTION, REJECTED_ACTION}
        and (item.detail or {}).get("review_id") == log.id
    ), None)
    decision = None
    if decision_log is not None:
        decision_detail = decision_log.detail or {}
        decision = {
            "status": "approved" if decision_log.action == APPROVED_ACTION else "rejected",
            "actor_id": decision_log.actor_id,
            "reviewed_at": _iso(decision_log.created_at),
            "reason": decision_detail.get("reason"),
            "competition_version": decision_detail.get("competition_version"),
            "notice_version_id": decision_detail.get("notice_version_id"),
        }
    return {
        "review_id": log.id,
        "status": status,
        "review_kind": detail.get("review_kind"),
        "source_id": detail.get("source_id"),
        "competition_id": detail.get("competition_id"),
        "notice_id": detail.get("notice_id"),
        "notice_version_id": detail.get("notice_version_id"),
        "external_key": detail.get("external_key"),
        "content_hash": detail.get("content_hash"),
        "title": payload.get("title"),
        "edition": payload.get("edition"),
        "track": payload.get("track"),
        "school_scope": payload.get("school_scope"),
        "submitted_at": _iso(log.created_at),
        "submitted_by": log.actor_id,
        "reason": detail.get("reason"),
        "supersedes_review_id": detail.get("supersedes_review_id"),
        "decision": decision,
    }
