from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.crawlers.normalized import NormalizedNotice, load_source_samples
from app.db import utc
from app.models import AuditLog, Competition, ReminderJob, Source, User
from app.services.normalized_ingestion import ingest_normalized_notice
from app.services.review_records import list_review_records


SAMPLES = {item.case: item.notice for item in load_source_samples()}
SOURCE_BASE = "https://official.example"
NOTICE_URL = "https://official.example/notices/2027-001"
EXTERNAL_KEY = "official-001"


def real_notice(case: str, *, url: str = NOTICE_URL, external_key: str = EXTERNAL_KEY) -> NormalizedNotice:
    data = SAMPLES[case].model_dump(mode="json")
    data.update({
        "sample_type": "real",
        "source_id": "src-test",
        "external_key": external_key,
        "source_url": url,
    })
    for evidence in data["field_evidence"].values():
        evidence["source_url"] = url
        evidence["origin"] = "source_page"
    for deadline in data["deadlines"]:
        deadline["evidence"]["source_url"] = url
        deadline["evidence"]["origin"] = "source_page"
    for state in data.get("field_states", {}).values():
        if state.get("evidence") is not None:
            state["evidence"]["source_url"] = url
            state["evidence"]["origin"] = "source_page"
    return NormalizedNotice.model_validate(data)


def create_pending_initial(session_factory) -> dict:
    with session_factory.begin() as db:
        source = Source(
            name="测试官方来源",
            base_url=SOURCE_BASE,
            is_demo=False,
            network_enabled=True,
            policy_status="allowed",
        )
        db.add(source)
        db.flush()
        notice = real_notice("normal_datetime")
        result = ingest_normalized_notice(db, source, notice)
        return {
            "source_id": source.id,
            "competition_id": result.competition.id,
            "notice_version_id": result.notice_version_id,
            "notice": notice,
        }


def pending_review_for(client, admin_headers, competition_id: int) -> dict:
    items = client.get("/api/v1/admin/reviews", headers=admin_headers).json()
    return next(item for item in items if item["competition_id"] == competition_id)


def approve_initial(client, admin_headers, competition_id: int) -> dict:
    review = pending_review_for(client, admin_headers, competition_id)
    response = client.post(
        f"/api/v1/admin/reviews/{review['review_id']}/approve",
        headers=admin_headers,
        json={"reason": "已逐项核对官方公告与原文证据"},
    )
    assert response.status_code == 200
    return response.json()


def ingest_delayed_update(session_factory, source_id: int) -> NormalizedNotice:
    delayed = real_notice("delayed_v2")
    with session_factory.begin() as db:
        source = db.get(Source, source_id)
        result = ingest_normalized_notice(db, source, delayed)
        assert result.staged_for_review
    return delayed


def test_demo_pending_review_fixture_stages_three_deadlines_without_network(session_factory):
    path = Path(__file__).resolve().parents[2] / "docs" / "sources" / "examples" / "demo-pending-review.json"
    notice = NormalizedNotice.model_validate_json(path.read_text(encoding="utf-8-sig"))
    assert notice.sample_type == "real"
    assert len(notice.deadlines) == 3

    with session_factory.begin() as db:
        source = Source(
            name=notice.organizer,
            base_url="https://demo-official.example",
            is_demo=False,
            network_enabled=False,
            policy_status="pending",
        )
        db.add(source)
        db.flush()
        result = ingest_normalized_notice(db, source, notice)
        pending = list_review_records(db, status="pending")

        assert result.competition.review_status == "pending"
        assert result.competition.deadline_precision == "datetime"
        assert len(result.calendar_entry_ids) == 2
        assert len(pending) == 1
        assert pending[0]["competition_id"] == result.competition.id
        assert pending[0]["review_kind"] == "new"


def test_student_and_anonymous_users_cannot_use_review_endpoints(client, student_headers):
    notice = real_notice("normal_datetime").model_dump(mode="json")
    assert client.get("/api/v1/admin/reviews").status_code == 401
    assert client.get("/api/v1/admin/reviews", headers=student_headers).status_code == 403
    assert client.get("/api/v1/admin/reviews/1", headers=student_headers).status_code == 403
    assert client.post(
        "/api/v1/admin/reviews/1/approve",
        headers=student_headers,
        json={"reason": "学生无权批准"},
    ).status_code == 403
    assert client.post(
        "/api/v1/admin/reviews/1/reject",
        headers=student_headers,
        json={"reason": "学生无权驳回"},
    ).status_code == 403
    assert client.post(
        "/api/v1/admin/reviews/1/correct",
        headers=student_headers,
        json={"reason": "学生无权修正", "notice": notice},
    ).status_code == 403


def test_pending_notice_is_hidden_and_admin_detail_contains_field_evidence(
    client, admin_headers, session_factory,
):
    data = create_pending_initial(session_factory)
    competition_id = data["competition_id"]

    public_items = client.get("/api/v1/competitions").json()
    assert all(item["id"] != competition_id for item in public_items)
    assert client.get(f"/api/v1/competitions/{competition_id}").status_code == 404

    review = pending_review_for(client, admin_headers, competition_id)
    assert review["status"] == "pending"
    assert review["review_kind"] == "new"
    detail = client.get(f"/api/v1/admin/reviews/{review['review_id']}", headers=admin_headers)
    assert detail.status_code == 200
    body = detail.json()

    assert body["published"] is None
    assert body["proposed"]["title"] == "星火程序设计挑战赛"
    assert body["notice"]["deadlines"][0]["kind"] == "organizer_registration"
    comparison = {item["field"]: item for item in body["field_comparison"]}
    assert comparison["title"]["changed"] is True
    assert comparison["title"]["evidence"]["quote"] == data["notice"].field_evidence["title"].quote
    organizer = comparison["deadline.organizer_registration"]
    assert organizer["proposed"]["precision"] == "datetime"
    assert organizer["evidence"]["quote"] == data["notice"].deadlines[0].evidence.quote
    assert organizer["evidence"]["source_url"] == NOTICE_URL


def test_admin_approval_publishes_and_records_operator_time_and_reason(
    client, admin_headers, session_factory,
):
    data = create_pending_initial(session_factory)
    competition_id = data["competition_id"]
    review = pending_review_for(client, admin_headers, competition_id)

    response = client.post(
        f"/api/v1/admin/reviews/{review['review_id']}/approve",
        headers=admin_headers,
        json={"reason": "已逐项核对官方公告与原文证据"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "approved"
    assert result["competition_id"] == competition_id
    assert result["competition_version"] == 1
    assert result["notice_version_id"] == data["notice_version_id"]

    public = client.get(f"/api/v1/competitions/{competition_id}")
    assert public.status_code == 200
    item = public.json()
    assert item["review_status"] == "approved"
    assert item["version"] == 1
    assert item["evidence"]["fields"]["title"]["quote"] == data["notice"].field_evidence["title"].quote

    with session_factory() as db:
        admin = db.scalar(select(User).where(User.username == "admin"))
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "notice_review_approved"))
        assert audit is not None
        assert audit.actor_id == admin.id
        assert audit.created_at is not None
        assert audit.detail["review_id"] == review["review_id"]
        assert audit.detail["reason"] == "已逐项核对官方公告与原文证据"
        assert audit.detail["competition_version"] == 1
        assert audit.detail["notice_version_id"] == data["notice_version_id"]

    assert client.get("/api/v1/admin/reviews", headers=admin_headers).json() == []
    approved = client.get("/api/v1/admin/reviews?status=approved", headers=admin_headers).json()
    assert approved[0]["decision"]["actor_id"] == audit.actor_id
    assert approved[0]["decision"]["reviewed_at"].endswith("+00:00")
    assert client.post(
        f"/api/v1/admin/reviews/{review['review_id']}/approve",
        headers=admin_headers,
        json={"reason": "重复批准应被拒绝"},
    ).status_code == 409


def test_pending_delay_keeps_published_deadline_and_approval_replans_reminders(
    client, admin_headers, student_headers, session_factory,
):
    data = create_pending_initial(session_factory)
    competition_id = data["competition_id"]
    source_id = data["source_id"]
    approve_initial(client, admin_headers, competition_id)

    with session_factory() as db:
        published = db.get(Competition, competition_id)
        old_deadline = utc(published.deadline_at)
        old_deadline_iso = old_deadline.isoformat()

    subscription_response = client.post(
        "/api/v1/me/subscriptions",
        headers=student_headers,
        json={"competition_id": competition_id},
    )
    assert subscription_response.status_code == 200
    assert subscription_response.json()["reminder_scheduled"] is True
    subscription_id = subscription_response.json()["id"]
    with session_factory() as db:
        old_jobs = db.scalars(select(ReminderJob).where(
            ReminderJob.subscription_id == subscription_id,
        )).all()
        assert len(old_jobs) == 1
        old_job_id = old_jobs[0].id
        assert old_jobs[0].state == "pending"
        assert old_jobs[0].competition_version == 1

    delayed = ingest_delayed_update(session_factory, source_id)
    with session_factory() as db:
        competition = db.get(Competition, competition_id)
        assert competition.version == 1
        assert utc(competition.deadline_at).isoformat() == old_deadline_iso

    public_before = client.get(f"/api/v1/competitions/{competition_id}").json()
    assert utc(datetime.fromisoformat(public_before["deadline_at"])).isoformat() == old_deadline_iso
    update_review = pending_review_for(client, admin_headers, competition_id)
    assert update_review["review_kind"] == "update"
    detail = client.get(f"/api/v1/admin/reviews/{update_review['review_id']}", headers=admin_headers).json()
    assert detail["published"]["version"] == 1
    assert detail["published"]["deadline_at"] == old_deadline_iso
    comparison = {item["field"]: item for item in detail["field_comparison"]}
    organizer = comparison["deadline.organizer_registration"]
    assert organizer["changed"] is True
    assert organizer["proposed"]["at"] == "2027-03-20T18:00:00+08:00"
    assert "延期" in organizer["evidence"]["quote"]

    approved = client.post(
        f"/api/v1/admin/reviews/{update_review['review_id']}/approve",
        headers=admin_headers,
        json={"reason": "已核对延期公告并确认新截止时间"},
    )
    assert approved.status_code == 200
    assert approved.json()["competition_version"] == 2

    public_after = client.get(f"/api/v1/competitions/{competition_id}").json()
    assert public_after["version"] == 2
    assert utc(datetime.fromisoformat(public_after["deadline_at"])) == utc(delayed.deadlines[0].at)
    assert public_after["evidence"]["deadline"]["previous"]["deadline_at"] == old_deadline_iso

    with session_factory() as db:
        jobs = db.scalars(select(ReminderJob).where(
            ReminderJob.subscription_id == subscription_id,
        ).order_by(ReminderJob.id)).all()
        assert len(jobs) == 2
        old_job = db.get(ReminderJob, old_job_id)
        assert old_job.state == "cancelled"
        assert jobs[-1].state == "pending"
        assert jobs[-1].competition_version == 2


def test_reject_keeps_published_data_and_records_admin_reason(
    client, admin_headers, session_factory,
):
    data = create_pending_initial(session_factory)
    competition_id = data["competition_id"]
    approve_initial(client, admin_headers, competition_id)
    with session_factory() as db:
        original_deadline = utc(db.get(Competition, competition_id).deadline_at).isoformat()

    ingest_delayed_update(session_factory, data["source_id"])
    review = pending_review_for(client, admin_headers, competition_id)
    rejected = client.post(
        f"/api/v1/admin/reviews/{review['review_id']}/reject",
        headers=admin_headers,
        json={"reason": "来源证据截图不清晰，驳回后重新核对"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    public = client.get(f"/api/v1/competitions/{competition_id}").json()
    assert public["version"] == 1
    assert utc(datetime.fromisoformat(public["deadline_at"])).isoformat() == original_deadline
    assert client.get("/api/v1/admin/reviews", headers=admin_headers).json() == []
    rejected_items = client.get("/api/v1/admin/reviews?status=rejected", headers=admin_headers).json()
    assert rejected_items[0]["review_id"] == review["review_id"]
    assert rejected_items[0]["decision"]["reason"] == "来源证据截图不清晰，驳回后重新核对"

    with session_factory() as db:
        admin = db.scalar(select(User).where(User.username == "admin"))
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "notice_review_rejected"))
        assert audit is not None
        assert audit.actor_id == admin.id
        assert audit.created_at is not None
        assert audit.detail["reason"] == "来源证据截图不清晰，驳回后重新核对"
        assert audit.detail["review_id"] == review["review_id"]


def test_admin_can_correct_review_and_new_version_requires_reapproval(
    client, admin_headers, session_factory,
):
    data = create_pending_initial(session_factory)
    competition_id = data["competition_id"]
    approve_initial(client, admin_headers, competition_id)
    with session_factory() as db:
        original_deadline = utc(db.get(Competition, competition_id).deadline_at)
    delayed = ingest_delayed_update(session_factory, data["source_id"])
    old_review = pending_review_for(client, admin_headers, competition_id)

    payload = delayed.model_dump(mode="json")
    payload["deadlines"][0]["at"] = "2027-03-20T19:00:00+08:00"
    payload["deadlines"][0]["evidence"]["quote"] = "复核更正：报名截止调整为 2027-03-20 19:00"
    corrected_notice = NormalizedNotice.model_validate(payload)

    corrected = client.post(
        f"/api/v1/admin/reviews/{old_review['review_id']}/correct",
        headers=admin_headers,
        json={"reason": "根据公告附件修正截止时刻", "notice": payload},
    )
    assert corrected.status_code == 200
    correction = corrected.json()
    assert correction["old_review_id"] == old_review["review_id"]
    assert correction["review_id"] != old_review["review_id"]
    assert correction["status"] == "pending"
    new_review_id = correction["review_id"]

    old_detail = client.get(
        f"/api/v1/admin/reviews/{old_review['review_id']}", headers=admin_headers,
    ).json()
    assert old_detail["review"]["status"] == "superseded"
    assert old_detail["review"]["superseded_by"] == new_review_id

    pending = client.get("/api/v1/admin/reviews", headers=admin_headers).json()
    assert [item["review_id"] for item in pending] == [new_review_id]
    new_detail = client.get(f"/api/v1/admin/reviews/{new_review_id}", headers=admin_headers).json()
    comparison = {
        item["field"]: item
        for item in new_detail["field_comparison"]
    }
    assert comparison["deadline.organizer_registration"]["proposed"]["at"] == "2027-03-20T19:00:00+08:00"
    assert "复核更正" in comparison["deadline.organizer_registration"]["evidence"]["quote"]
    public = client.get(f"/api/v1/competitions/{competition_id}").json()
    assert public["version"] == 1
    assert utc(datetime.fromisoformat(public["deadline_at"])) == original_deadline

    approved = client.post(
        f"/api/v1/admin/reviews/{new_review_id}/approve",
        headers=admin_headers,
        json={"reason": "确认修正后发布"},
    )
    assert approved.status_code == 200
    published = client.get(f"/api/v1/competitions/{competition_id}").json()
    assert published["version"] == 2
    assert utc(datetime.fromisoformat(published["deadline_at"])) == utc(corrected_notice.deadlines[0].at)

    with session_factory() as db:
        admin = db.scalar(select(User).where(User.username == "admin"))
        correction_audit = db.scalar(select(AuditLog).where(AuditLog.action == "notice_review_corrected"))
        assert correction_audit.actor_id == admin.id
        assert correction_audit.detail["review_id"] == old_review["review_id"]
        assert correction_audit.detail["new_review_id"] == new_review_id
        assert correction_audit.detail["reason"] == "根据公告附件修正截止时刻"
