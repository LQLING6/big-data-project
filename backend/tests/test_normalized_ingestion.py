from __future__ import annotations


import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.crawlers.normalized import NormalizedNotice, load_source_samples
from app.db import utc
from app.models import AuditLog, CalendarEntry, Competition, Notice, NoticeVersion, Source
from app.services.normalized_ingestion import ingest_normalized_notice, notice_content_hash


SAMPLES = {item.case: item.notice for item in load_source_samples()}


def _demo_source(db) -> Source:
    return db.scalar(select(Source).where(Source.is_demo.is_(True)))


def _retarget(
    notice: NormalizedNotice,
    *,
    external_key: str,
    slug: str,
    url: str | None = None,
    sample_type: str | None = None,
    origin: str | None = None,
    states: dict | None = None,
    unknown_reason: str | None = None,
) -> NormalizedNotice:
    data = notice.model_dump(mode="json")
    target = url or f"https://example.org/campuscomp-samples/{slug}"
    data["external_key"] = external_key
    data["source_url"] = target
    if sample_type is not None:
        data["sample_type"] = sample_type
    if states is not None:
        data["field_states"] = states
    for evidence in data["field_evidence"].values():
        evidence["source_url"] = target
        if origin is not None:
            evidence["origin"] = origin
    for deadline in data["deadlines"]:
        deadline["evidence"]["source_url"] = target
        if origin is not None:
            deadline["evidence"]["origin"] = origin
        if unknown_reason is not None and deadline["precision"] == "unknown":
            deadline["unknown_reason"] = unknown_reason
    for state in data.get("field_states", {}).values():
        if state.get("evidence") is not None:
            state["evidence"]["source_url"] = target
            if origin is not None:
                state["evidence"]["origin"] = origin
    return NormalizedNotice.model_validate(data)


def _with_new_capture_time(notice: NormalizedNotice) -> NormalizedNotice:
    data = notice.model_dump(mode="json")
    captured_at = "2026-12-17T10:00:00+08:00"
    for evidence in data["field_evidence"].values():
        evidence["captured_at"] = captured_at
    for deadline in data["deadlines"]:
        deadline["evidence"]["captured_at"] = captured_at
    for state in data.get("field_states", {}).values():
        if state.get("evidence") is not None:
            state["evidence"]["captured_at"] = captured_at
    return NormalizedNotice.model_validate(data)


def test_repeat_import_is_idempotent_even_when_capture_time_changes(session_factory):
    with session_factory.begin() as db:
        source = _demo_source(db)
        notice = SAMPLES["normal_datetime"]
        first = ingest_normalized_notice(db, source, notice, approve_demo=True)

        assert first.changed and first.version_created
        assert first.competition.version == 1
        assert first.competition.review_status == "approved"
        assert first.competition.deadline_at == utc(notice.deadlines[0].at)

        refreshed = _with_new_capture_time(notice)
        assert notice_content_hash(refreshed) == notice_content_hash(notice)
        second = ingest_normalized_notice(db, source, refreshed, approve_demo=True)

        assert not second.changed
        assert not second.version_created
        assert second.competition.version == 1
        notice_row = db.scalar(select(Notice).where(Notice.canonical_url == notice.source_url))
        assert notice_row is not None
        assert db.scalar(select(func.count()).select_from(NoticeVersion).where(
            NoticeVersion.notice_id == notice_row.id,
        )) == 1


def test_one_notice_stores_three_deadline_kinds_separately_with_evidence(session_factory):
    with session_factory.begin() as db:
        source = _demo_source(db)
        notice = SAMPLES["multiple_deadlines"]
        result = ingest_normalized_notice(db, source, notice, approve_demo=True)
        competition = result.competition

        organizer = notice.deadlines[1]
        assert competition.deadline_kind == "organizer_registration"
        assert competition.deadline_precision == "datetime"
        assert competition.deadline_at == utc(organizer.at)
        assert competition.evidence["deadline"]["quote"] == organizer.evidence.quote
        assert competition.evidence["entry_url"] == notice.entry_url
        assert competition.evidence["fields"]["title"]["quote"] == notice.field_evidence["title"].quote

        by_kind = {
            entry.kind: entry
            for entry in db.scalars(select(CalendarEntry).where(
                CalendarEntry.competition_id == competition.id,
            )).all()
        }
        assert set(by_kind) == {"school_selection", "competition_schedule"}
        assert by_kind["school_selection"].deadline_precision == "date"
        assert by_kind["school_selection"].deadline_at is None
        assert by_kind["school_selection"].deadline_date == "2027-02-10"
        assert by_kind["school_selection"].evidence["quote"] == notice.deadlines[0].evidence.quote
        assert by_kind["competition_schedule"].deadline_precision == "date"
        assert by_kind["competition_schedule"].deadline_at is None
        assert by_kind["competition_schedule"].deadline_date == "2027-05-15"
        assert len(result.calendar_entry_ids) == 2


def test_calendar_entry_delay_keeps_previous_value_and_new_precision(session_factory):
    original = SAMPLES["multiple_deadlines"]
    payload = original.model_dump(mode="json")
    payload["deadlines"][0]["on_date"] = "2027-02-12"
    payload["deadlines"][0]["evidence"]["quote"] = "校内选拔截止延期至 2027-02-12"
    delayed = NormalizedNotice.model_validate(payload)

    with session_factory.begin() as db:
        source = _demo_source(db)
        first = ingest_normalized_notice(db, source, original, approve_demo=True)
        first_entries = {
            entry.kind: entry
            for entry in db.scalars(select(CalendarEntry).where(
                CalendarEntry.competition_id == first.competition.id,
            )).all()
        }
        old_date = first_entries["school_selection"].deadline_date

        second = ingest_normalized_notice(db, source, delayed, approve_demo=True)

        updated = db.scalar(select(CalendarEntry).where(
            CalendarEntry.competition_id == second.competition.id,
            CalendarEntry.kind == "school_selection",
        ))
        assert updated.deadline_date == "2027-02-12"
        assert updated.previous_deadline_precision == "date"
        assert updated.previous_deadline_date == old_date
        assert updated.previous_deadline_at is None
        assert updated.evidence["quote"] == "校内选拔截止延期至 2027-02-12"


def test_delayed_notice_creates_new_version_and_records_previous_deadline(session_factory):
    with session_factory.begin() as db:
        source = _demo_source(db)
        first_notice = SAMPLES["normal_datetime"]
        delayed_notice = SAMPLES["delayed_v2"]
        first = ingest_normalized_notice(db, source, first_notice, approve_demo=True)
        old_deadline = first.competition.deadline_at

        second = ingest_normalized_notice(db, source, delayed_notice, approve_demo=True)

        assert second.changed and second.version_created
        assert second.competition.version == 2
        assert second.competition.deadline_at == utc(delayed_notice.deadlines[0].at)
        assert second.competition.deadline_at != old_deadline
        assert second.competition.evidence["deadline"]["previous"]["deadline_at"] == utc(old_deadline).isoformat()

        notice_row = db.scalar(select(Notice).where(Notice.canonical_url == first_notice.source_url))
        assert notice_row is not None
        versions = db.scalars(select(NoticeVersion).where(
            NoticeVersion.notice_id == notice_row.id,
        ).order_by(NoticeVersion.id)).all()
        assert len(versions) == 2
        assert versions[0].id == first.notice_version_id
        assert versions[1].id == second.notice_version_id
        assert versions[0].body == first_notice.body
        audit = db.scalar(select(AuditLog).where(
            AuditLog.action == "normalized_notice_ingested",
        ).order_by(AuditLog.id.desc()))
        assert audit.detail["input_notice_version"] == delayed_notice.notice_version
        assert audit.detail["competition_version"] == 2


def test_same_title_with_different_scope_is_separate_and_conflicting_scope_is_rejected(session_factory):
    with session_factory.begin() as db:
        source = _demo_source(db)
        for case in ("normal_datetime", "cross_edition", "cross_track", "different_school"):
            ingest_normalized_notice(db, source, SAMPLES[case], approve_demo=True)

        rows = {
            row.external_key: row
            for row in db.scalars(select(Competition).where(
                Competition.external_key.in_([
                    "synthetic-001", "synthetic-001-2028", "synthetic-001-ai", "synthetic-007",
                ]),
            )).all()
        }
        assert len(rows) == 4
        assert rows["synthetic-001-2028"].edition == "2028"
        assert rows["synthetic-001-ai"].edition == "2027"
        assert rows["synthetic-001-ai"].evidence["scope"]["track"] == "人工智能"
        assert rows["synthetic-007"].allowed_school == "示例大学"

        conflict = SAMPLES["normal_datetime"].model_copy(update={"edition": "2028"})
        with pytest.raises(ValueError, match="届次"):
            ingest_normalized_notice(db, source, conflict, approve_demo=True)


def test_unknown_deadline_reason_preserves_not_published_and_extraction_failure(session_factory):
    with session_factory.begin() as db:
        source = _demo_source(db)
        not_published = _retarget(
            SAMPLES["unknown_deadline"],
            external_key="synthetic-003-not-published",
            slug="synthetic-003-not-published",
        )
        failed = _retarget(
            SAMPLES["unknown_deadline"],
            external_key="synthetic-003-extraction-failed",
            slug="synthetic-003-extraction-failed",
            unknown_reason="extraction_failed",
        )
        first = ingest_normalized_notice(db, source, not_published, approve_demo=True)
        second = ingest_normalized_notice(db, source, failed, approve_demo=True)

        assert first.competition.deadline_precision == "unknown"
        assert first.competition.deadline_at is None
        assert first.competition.deadline_date is None
        assert first.competition.evidence["deadlines"]["organizer_registration"]["unknown_reason"] == "not_published"
        assert second.competition.deadline_precision == "unknown"
        assert second.competition.evidence["deadlines"]["organizer_registration"]["unknown_reason"] == "extraction_failed"

        payload = SAMPLES["normal_datetime"].model_dump(mode="json")
        payload["deadlines"][0]["unknown_reason"] = "extraction_failed"
        with pytest.raises(ValidationError, match="已知精度"):
            NormalizedNotice.model_validate(payload)


def test_explicit_unlimited_not_published_and_extraction_failed_fields_are_distinct(session_factory):
    base = SAMPLES["missing_major"]
    states = {
        "explicit_unlimited": {
            "status": "explicit_unlimited",
            "evidence": {
                "quote": "专业不限",
                "source_url": "https://example.org/campuscomp-samples/missing-major-unlimited",
                "captured_at": "2026-11-07T12:00:00+08:00",
                "origin": "synthetic",
                "version": "fixture-v1",
            },
        },
        "not_published": {
            "status": "not_published",
            "evidence": {
                "quote": "专业要求尚未公布",
                "source_url": "https://example.org/campuscomp-samples/missing-major-not-published",
                "captured_at": "2026-11-07T12:00:00+08:00",
                "origin": "synthetic",
                "version": "fixture-v1",
            },
        },
        "extraction_failed": {"status": "extraction_failed", "evidence": None},
    }
    with session_factory.begin() as db:
        source = _demo_source(db)
        for status, state in states.items():
            notice = _retarget(
                base,
                external_key=f"missing-major-{status}",
                slug=f"missing-major-{status}",
                states={"allowed_majors": state},
            )
            result = ingest_normalized_notice(db, source, notice, approve_demo=True)
            saved = result.competition.evidence["missing_fields"]["allowed_majors"]
            assert saved["status"] == status
            if status == "extraction_failed":
                assert saved["evidence"] is None
            else:
                assert saved["evidence"]["quote"] == state["evidence"]["quote"]

    bad_payload = base.model_dump(mode="json")
    bad_payload["field_states"] = {"allowed_majors": {"status": "extraction_failed"}}
    bad_payload["allowed_majors"] = ["计算机科学与技术"]
    with pytest.raises(ValidationError, match="已有值"):
        NormalizedNotice.model_validate(bad_payload)


def test_real_update_to_published_competition_is_staged_without_replacing_public_deadline(session_factory):
    with session_factory.begin() as db:
        source = Source(
            name="测试官方来源",
            base_url="https://official.example",
            is_demo=False,
            network_enabled=False,
            policy_status="pending",
        )
        db.add(source)
        db.flush()
        url = "https://official.example/notices/2027-001"
        original = _retarget(
            SAMPLES["normal_datetime"],
            external_key="official-001",
            slug="unused",
            url=url,
            sample_type="real",
            origin="source_page",
        )
        delayed = _retarget(
            SAMPLES["delayed_v2"],
            external_key="official-001",
            slug="unused",
            url=url,
            sample_type="real",
            origin="source_page",
        )

        first = ingest_normalized_notice(db, source, original)
        assert first.changed
        assert first.competition.review_status == "pending"
        published_deadline = first.competition.deadline_at
        first.competition.review_status = "approved"
        db.flush()

        staged = ingest_normalized_notice(db, source, delayed)

        assert not staged.changed
        assert staged.version_created
        assert staged.staged_for_review
        assert staged.competition.version == 1
        assert staged.competition.deadline_at == published_deadline
        assert staged.competition.review_status == "approved"
        notice_row = db.scalar(select(Notice).where(Notice.canonical_url == url))
        assert notice_row is not None
        assert db.scalar(select(func.count()).select_from(NoticeVersion).where(
            NoticeVersion.notice_id == notice_row.id,
        )) == 2
        audit = db.scalar(select(AuditLog).where(
            AuditLog.action == "normalized_notice_staged",
        ))
        assert audit.detail["notice_version_id"] == staged.notice_version_id

        duplicate = ingest_normalized_notice(db, source, delayed)
        assert duplicate.staged_for_review
        assert not duplicate.changed
        assert not duplicate.version_created
