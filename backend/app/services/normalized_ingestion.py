from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawlers.normalized import DeadlineInput, EvidenceRef, MissingFieldState, NormalizedNotice
from app.db import utc, utcnow
from app.models import AuditLog, CalendarEntry, Competition, Notice, NoticeVersion, Source
from app.services.ingestion import canonical_url
from app.services.reminders import replan_competition
from app.services.review_records import record_review_submission, snapshot_competition


ORGANIZER_KIND = "organizer_registration"
CALENDAR_KINDS = ("school_selection", "competition_schedule")
CALENDAR_LABELS = {
    "school_selection": "校内选拔截止",
    "competition_schedule": "比赛日程",
}


@dataclass(frozen=True)
class NormalizedIngestionResult:
    """Outcome of one normalized notice import."""

    competition: Competition
    changed: bool
    version_created: bool
    notice_version_id: int
    calendar_entry_ids: tuple[int, ...]
    staged_for_review: bool = False
    content_hash: str = ""


def ingest_normalized_notice(
    db: Session,
    source: Source,
    notice: NormalizedNotice,
    *,
    approve_demo: bool = False,
) -> NormalizedIngestionResult:
    """Persist one validated notice, preserving scopes, evidence and prior versions.

    Real updates to an already published competition are staged as a new NoticeVersion
    without replacing public fields. Publishing a staged update belongs to C4.
    """
    if approve_demo and notice.sample_type != "synthetic":
        raise ValueError("真实通知必须经过人工核验，不能直接按演示数据批准")
    url = _validate_source_and_urls(source, notice)
    _require_unique_deadline_kinds(notice)
    digest = notice_content_hash(notice)

    notice_row = db.scalar(select(Notice).where(
        Notice.source_id == source.id,
        Notice.canonical_url == url,
    ))
    competition = db.scalar(select(Competition).where(
        Competition.source_id == source.id,
        Competition.external_key == notice.external_key,
    ))
    if competition is not None:
        _require_compatible_scope(competition, notice)

    if notice_row is not None and notice_row.current_hash == digest and competition is not None:
        version = db.scalar(select(NoticeVersion).where(
            NoticeVersion.notice_id == notice_row.id,
            NoticeVersion.body_hash == digest,
        ))
        if version is not None:
            published_version = db.get(NoticeVersion, competition.notice_version_id)
            staged = (
                notice.sample_type == "real"
                and competition.review_status == "approved"
                and published_version is not None
                and published_version.body_hash != digest
            )
            if notice.sample_type == "real" and (staged or competition.review_status != "approved"):
                record_review_submission(
                    db,
                    source_id=source.id,
                    competition_id=competition.id,
                    notice_id=notice_row.id,
                    notice_version_id=version.id,
                    external_key=notice.external_key,
                    content_hash=digest,
                    payload=notice.model_dump(mode="json"),
                    published_snapshot=snapshot_competition(competition),
                    reason="已发布赛事的真实更新等待人工核验" if staged else "真实通知等待人工核验",
                )
            return NormalizedIngestionResult(
                competition=competition,
                changed=False,
                version_created=False,
                notice_version_id=version.id,
                calendar_entry_ids=tuple(entry.id for entry in competition.calendar_entries),
                staged_for_review=staged,
                content_hash=digest,
            )

    if notice_row is None:
        notice_row = Notice(
            source_id=source.id,
            canonical_url=url,
            title=notice.title,
            current_hash=digest,
        )
        db.add(notice_row)
        db.flush()
    else:
        notice_row.title = notice.title
        notice_row.current_hash = digest
        notice_row.fetched_at = utcnow()

    version = db.scalar(select(NoticeVersion).where(
        NoticeVersion.notice_id == notice_row.id,
        NoticeVersion.body_hash == digest,
    ))
    version_created = version is None
    if version is None:
        version = NoticeVersion(notice_id=notice_row.id, body_hash=digest, body=notice.body)
        db.add(version)
        db.flush()

    published_version = db.get(NoticeVersion, competition.notice_version_id) if competition else None
    staged_for_review = (
        notice.sample_type == "real"
        and competition is not None
        and competition.review_status == "approved"
        and (published_version is None or published_version.body_hash != digest)
    )
    if staged_for_review:
        db.add(AuditLog(
            action="normalized_notice_staged",
            object_id=competition.id,
            detail={
                "notice_id": notice_row.id,
                "notice_version_id": version.id,
                "content_hash": digest,
                "scope": _scope_snapshot(notice),
                "parser_version": notice.parser_version,
                "input_notice_version": notice.notice_version,
                "reason": "已发布赛事的真实更新等待人工核验",
            },
        ))
        record_review_submission(
            db,
            source_id=source.id,
            competition_id=competition.id,
            notice_id=notice_row.id,
            notice_version_id=version.id,
            external_key=notice.external_key,
            content_hash=digest,
            payload=notice.model_dump(mode="json"),
            published_snapshot=snapshot_competition(competition),
            reason="已发布赛事的真实更新等待人工核验",
        )
        db.flush()
        return NormalizedIngestionResult(
            competition=competition,
            changed=False,
            version_created=version_created,
            notice_version_id=version.id,
            calendar_entry_ids=tuple(entry.id for entry in competition.calendar_entries),
            staged_for_review=True,
            content_hash=digest,
        )

    review_status = _review_status(notice, approve_demo=approve_demo)
    previous_competition = competition
    organizer = _single_deadline(notice, ORGANIZER_KIND)
    evidence = _competition_evidence(notice, digest, url, previous_competition, organizer)
    values = _competition_values(notice, url, organizer)

    if competition is None:
        competition = Competition(
            source_id=source.id,
            external_key=notice.external_key,
            notice_version_id=version.id,
            review_status=review_status,
            is_demo=notice.sample_type == "synthetic",
            version=1,
            **values,
            evidence=evidence,
        )
        db.add(competition)
        db.flush()
        was_previously_approved = False
    else:
        was_previously_approved = competition.review_status == "approved"
        for key, value in values.items():
            setattr(competition, key, value)
        competition.notice_version_id = version.id
        competition.review_status = review_status
        competition.is_demo = notice.sample_type == "synthetic"
        competition.evidence = evidence
        competition.version += 1
        db.flush()

    calendar_entries = _upsert_calendar_entries(db, competition, notice, url)
    db.flush()
    if previous_competition is not None and was_previously_approved:
        replan_competition(db, competition)

    db.add(AuditLog(
        action="normalized_notice_ingested",
        object_id=competition.id,
        detail={
            "notice_id": notice_row.id,
            "notice_version_id": version.id,
            "content_hash": digest,
            "competition_version": competition.version,
            "scope": _scope_snapshot(notice),
            "calendar_entry_ids": [entry.id for entry in calendar_entries],
            "parser_version": notice.parser_version,
            "input_notice_version": notice.notice_version,
            "changed": True,
        },
    ))
    if notice.sample_type == "real":
        record_review_submission(
            db,
            source_id=source.id,
            competition_id=competition.id,
            notice_id=notice_row.id,
            notice_version_id=version.id,
            external_key=notice.external_key,
            content_hash=digest,
            payload=notice.model_dump(mode="json"),
            published_snapshot=None,
            reason="真实通知等待人工核验",
        )
    return NormalizedIngestionResult(
        competition=competition,
        changed=True,
        version_created=version_created,
        notice_version_id=version.id,
        calendar_entry_ids=tuple(entry.id for entry in calendar_entries),
        staged_for_review=False,
        content_hash=digest,
    )


def ensure_notice_version(
    db: Session,
    source: Source,
    notice: NormalizedNotice,
    *,
    competition: Competition | None = None,
) -> tuple[Notice, NoticeVersion, str]:
    """Validate a notice and create or reuse its immutable NoticeVersion."""

    url = _validate_source_and_urls(source, notice)
    _require_unique_deadline_kinds(notice)
    if competition is not None:
        if notice.external_key != competition.external_key:
            raise ValueError("修正通知不能更改赛事标识")
        _require_compatible_scope(competition, notice)
    digest = notice_content_hash(notice)
    notice_row = db.scalar(select(Notice).where(
        Notice.source_id == source.id,
        Notice.canonical_url == url,
    ))
    if notice_row is None:
        notice_row = Notice(
            source_id=source.id,
            canonical_url=url,
            title=notice.title,
            current_hash=digest,
        )
        db.add(notice_row)
        db.flush()
    else:
        notice_row.title = notice.title
        notice_row.current_hash = digest
        notice_row.fetched_at = utcnow()
    version = db.scalar(select(NoticeVersion).where(
        NoticeVersion.notice_id == notice_row.id,
        NoticeVersion.body_hash == digest,
    ))
    if version is None:
        version = NoticeVersion(notice_id=notice_row.id, body_hash=digest, body=notice.body)
        db.add(version)
        db.flush()
    return notice_row, version, digest


def publish_normalized_notice(
    db: Session,
    competition: Competition,
    notice: NormalizedNotice,
    *,
    notice_version_id: int,
) -> tuple[Competition, list[CalendarEntry]]:
    """Publish a reviewed normalized notice and hand the new version to reminders."""

    source = db.get(Source, competition.source_id)
    if source is None:
        raise ValueError("赛事来源不存在")
    url = _validate_source_and_urls(source, notice)
    _require_unique_deadline_kinds(notice)
    _require_compatible_scope(competition, notice)
    digest = notice_content_hash(notice)
    version = db.get(NoticeVersion, notice_version_id)
    if version is None or version.body_hash != digest:
        raise ValueError("待发布版本与通知内容不一致")
    notice_row = db.get(Notice, version.notice_id)
    if (
        notice_row is None
        or notice_row.source_id != competition.source_id
        or canonical_url(notice_row.canonical_url) != url
    ):
        raise ValueError("待发布版本不属于该赛事来源")

    was_published = competition.review_status == "approved"
    organizer = _single_deadline(notice, ORGANIZER_KIND)
    evidence = _competition_evidence(
        notice,
        digest,
        url,
        competition if was_published else None,
        organizer,
    )
    values = _competition_values(notice, url, organizer)
    for key, value in values.items():
        setattr(competition, key, value)
    competition.notice_version_id = version.id
    competition.review_status = "approved"
    competition.is_demo = notice.sample_type == "synthetic"
    competition.evidence = evidence
    if was_published:
        competition.version += 1
    db.flush()

    calendar_entries = _upsert_calendar_entries(db, competition, notice, url)
    db.flush()
    replan_competition(db, competition)
    return competition, calendar_entries


def notice_content_hash(notice: NormalizedNotice) -> str:
    """Hash semantic notice facts while ignoring capture time and parser metadata."""
    payload = notice.model_dump(mode="json", exclude={"parser_version", "notice_version"})
    payload["source_url"] = canonical_url(notice.source_url)
    payload["entry_url"] = canonical_url(notice.entry_url) if notice.entry_url else None
    for deadline in payload["deadlines"]:
        _strip_volatile_evidence_fields(deadline["evidence"])
    for evidence in payload["field_evidence"].values():
        _strip_volatile_evidence_fields(evidence)
    for state in payload["field_states"].values():
        if state.get("evidence"):
            _strip_volatile_evidence_fields(state["evidence"])
    payload["deadlines"] = sorted(
        payload["deadlines"],
        key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True),
    )
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _validate_source_and_urls(source: Source, notice: NormalizedNotice) -> str:
    is_synthetic = notice.sample_type == "synthetic"
    if bool(source.is_demo) != is_synthetic:
        raise ValueError("来源类型与样本类型不一致：真实通知不能写入演示来源，合成样本不能冒充真实来源")
    url = canonical_url(notice.source_url)
    source_host = urlsplit(source.base_url).hostname
    if not source_host or urlsplit(url).hostname != source_host:
        raise ValueError("通知链接不属于配置的来源域名")
    evidence_refs: list[EvidenceRef] = [
        *notice.field_evidence.values(),
        *(deadline.evidence for deadline in notice.deadlines),
    ]
    evidence_refs.extend(
        state.evidence for state in notice.field_states.values() if state.evidence is not None
    )
    if any(canonical_url(item.source_url) != url for item in evidence_refs):
        raise ValueError("字段和截止时间证据必须来自同一份通知")
    return url


def _require_unique_deadline_kinds(notice: NormalizedNotice) -> None:
    seen: set[str] = set()
    for deadline in notice.deadlines:
        if deadline.kind in seen:
            raise ValueError(
                f"当前数据库结构每项赛事每种类型只能保存一个节点，重复的 {deadline.kind} 需要在共享模型支持范围后再接入"
            )
        seen.add(deadline.kind)


def _require_compatible_scope(competition: Competition, notice: NormalizedNotice) -> None:
    if competition.edition != notice.edition:
        raise ValueError("同一 external_key 不能同时表示不同届次，请使用独立的 external_key")
    if competition.allowed_school != notice.school_scope:
        raise ValueError("同一 external_key 不能同时表示不同学校范围，请使用独立的 external_key")
    existing_scope = (competition.evidence or {}).get("scope", {})
    if existing_scope and existing_scope.get("track") not in (None, notice.track):
        raise ValueError("同一 external_key 不能同时表示不同赛道，请使用独立的 external_key")


def _review_status(notice: NormalizedNotice, *, approve_demo: bool) -> str:
    if notice.sample_type == "synthetic":
        return "approved" if approve_demo else "pending"
    return "pending"


def _single_deadline(notice: NormalizedNotice, kind: str) -> DeadlineInput | None:
    return next((deadline for deadline in notice.deadlines if deadline.kind == kind), None)


def _deadline_values(deadline: DeadlineInput | None) -> dict:
    if deadline is None:
        return {"deadline_precision": "unknown", "deadline_at": None, "deadline_date": None}
    return {
        "deadline_precision": deadline.precision,
        "deadline_at": utc(deadline.at) if deadline.at is not None else None,
        "deadline_date": deadline.on_date.isoformat() if deadline.on_date is not None else None,
    }


def _competition_values(notice: NormalizedNotice, url: str, organizer: DeadlineInput | None) -> dict:
    values = {
        "title": notice.title,
        "organizer": notice.organizer,
        "category": notice.category,
        "summary": notice.summary,
        "source_url": url,
        "edition": notice.edition,
        "tags": list(notice.tags),
        "skill_tags": list(notice.skill_tags),
        "allowed_majors": list(notice.allowed_majors),
        "allowed_levels": list(notice.allowed_levels),
        "allowed_school": notice.school_scope,
        "grade_min": notice.grade_min,
        "grade_max": notice.grade_max,
        "event_date": notice.event_date.isoformat() if notice.event_date is not None else None,
    }
    values.update(_deadline_values(organizer))
    values["deadline_kind"] = ORGANIZER_KIND
    return values


def _competition_evidence(
    notice: NormalizedNotice,
    digest: str,
    url: str,
    previous: Competition | None,
    organizer: DeadlineInput | None,
) -> dict:
    deadlines = {
        deadline.kind: _deadline_evidence(deadline, notice)
        for deadline in notice.deadlines
    }
    if organizer is not None:
        organizer_evidence = dict(deadlines[ORGANIZER_KIND])
        if previous is not None and _deadline_changed(previous, organizer):
            organizer_evidence["previous"] = {
                "deadline_precision": previous.deadline_precision,
                "deadline_at": utc(previous.deadline_at).isoformat() if previous.deadline_at else None,
                "deadline_date": previous.deadline_date,
                "evidence": (previous.evidence or {}).get("deadline"),
            }
        deadlines[ORGANIZER_KIND] = organizer_evidence
    else:
        organizer_evidence = None

    return {
        "fields": {
            key: _evidence_payload(value, notice, url)
            for key, value in notice.field_evidence.items()
        },
        "deadlines": deadlines,
        "deadline": organizer_evidence,
        "missing_fields": {
            key: _missing_field_payload(state, notice, url)
            for key, state in notice.field_states.items()
        },
        "scope": _scope_snapshot(notice),
        "entry_url": notice.entry_url,
        "schema_version": notice.schema_version,
        "parser_version": notice.parser_version,
        "input_notice_version": notice.notice_version,
        "content_hash": digest,
    }


def _upsert_calendar_entries(
    db: Session,
    competition: Competition,
    notice: NormalizedNotice,
    url: str,
) -> list[CalendarEntry]:
    existing = {
        entry.kind: entry
        for entry in db.scalars(select(CalendarEntry).where(
            CalendarEntry.competition_id == competition.id,
        )).all()
    }
    result: list[CalendarEntry] = []
    for deadline in notice.deadlines:
        if deadline.kind not in CALENDAR_KINDS:
            continue
        evidence = _deadline_evidence(deadline, notice)
        values = _deadline_values(deadline)
        entry = existing.get(deadline.kind)
        if entry is None:
            entry = CalendarEntry(
                competition_id=competition.id,
                kind=deadline.kind,
                label=CALENDAR_LABELS[deadline.kind],
                scope=notice.school_scope or "全部范围",
                source_url=url,
                evidence=evidence,
                **values,
            )
            db.add(entry)
        else:
            if _deadline_changed(entry, deadline):
                entry.previous_deadline_precision = entry.deadline_precision
                entry.previous_deadline_at = entry.deadline_at
                entry.previous_deadline_date = entry.deadline_date
            for key, value in values.items():
                setattr(entry, key, value)
            entry.label = CALENDAR_LABELS[deadline.kind]
            entry.scope = notice.school_scope or "全部范围"
            entry.source_url = url
            entry.evidence = evidence
        db.flush()
        result.append(entry)
    return result


def _deadline_changed(existing: Competition | CalendarEntry, deadline: DeadlineInput) -> bool:
    values = _deadline_values(deadline)
    if existing.deadline_precision != values["deadline_precision"]:
        return True
    if existing.deadline_date != values["deadline_date"]:
        return True
    if existing.deadline_at is None or values["deadline_at"] is None:
        return existing.deadline_at is not values["deadline_at"]
    return utc(existing.deadline_at) != utc(values["deadline_at"])


def _deadline_evidence(deadline: DeadlineInput, notice: NormalizedNotice) -> dict:
    payload = _evidence_payload(deadline.evidence, notice, canonical_url(notice.source_url))
    payload.update({
        "kind": deadline.kind,
        "precision": deadline.precision,
        "unknown_reason": deadline.unknown_reason,
    })
    return payload


def _evidence_payload(evidence: EvidenceRef, notice: NormalizedNotice, url: str) -> dict:
    payload = evidence.model_dump(mode="json")
    payload["source_url"] = url
    payload.update({
        "schema_version": notice.schema_version,
        "parser_version": notice.parser_version,
        "input_notice_version": notice.notice_version,
    })
    return payload


def _missing_field_payload(state: MissingFieldState, notice: NormalizedNotice, url: str) -> dict:
    payload = state.model_dump(mode="json")
    if payload.get("evidence") is not None:
        payload["evidence"]["source_url"] = url
        payload["evidence"].update({
            "schema_version": notice.schema_version,
            "parser_version": notice.parser_version,
            "input_notice_version": notice.notice_version,
        })
    payload["status"] = state.status
    return payload


def _scope_snapshot(notice: NormalizedNotice) -> dict:
    return {
        "external_key": notice.external_key,
        "edition": notice.edition,
        "track": notice.track,
        "school_scope": notice.school_scope,
    }


def _strip_volatile_evidence_fields(evidence: dict) -> None:
    evidence.pop("captured_at", None)
    if evidence.get("source_url"):
        evidence["source_url"] = canonical_url(evidence["source_url"])
