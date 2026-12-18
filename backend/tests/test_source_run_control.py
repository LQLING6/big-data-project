from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.crawlers.network_policy import FetchPolicy, SafeHttpFetcher, SourceNotApprovedError
from app.crawlers.normalized import NormalizedNotice, load_source_samples
from app.crawlers.source_run import (
    OfflineValidationRecord,
    SourceRunController,
    SourceRunStatus,
    fetch_policy_from_registry,
    source_readiness_report,
)
from app.models import AuditLog, Competition, Source
from app.services.normalized_ingestion import ingest_normalized_notice


ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "docs" / "sources" / "registry.csv"
SAMPLES = {item.case: item.notice for item in load_source_samples()}
PUBLIC_IP = "93.184.216.34"


def source(*, status="allowed", enabled=True, is_demo=False, source_id=7):
    return SimpleNamespace(
        id=source_id,
        name="测试来源",
        base_url="https://notices.example/notices/",
        is_demo=is_demo,
        policy_status=status,
        network_enabled=enabled,
    )


def policy(**overrides):
    values = {
        "allowed_hosts": frozenset({"notices.example"}),
        "allowed_path_prefixes": ("/notices/",),
        "user_agent": "CampusCompAI-test/0.1",
        "min_interval_seconds": 0.0,
        "max_response_bytes": 10000,
        "max_429_retries": 0,
        "max_retry_after_seconds": 30.0,
    }
    values.update(overrides)
    return FetchPolicy(**values)


def make_fetcher(handler, *, fetch_policy=None, sleeps=None):
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return SafeHttpFetcher(
        fetch_policy or policy(),
        client=client,
        resolver=lambda host, port: (PUBLIC_IP,),
        sleeper=(sleeps if sleeps is not None else (lambda seconds: None)),
    )


def retarget_notice(notice: NormalizedNotice, detail_url: str, *, external_key: str = "notice-1") -> NormalizedNotice:
    data = notice.model_dump(mode="json")
    data.update({
        "external_key": external_key,
        "sample_type": "real",
        "source_id": "src-test",
        "source_url": detail_url,
    })
    for evidence in data["field_evidence"].values():
        evidence["source_url"] = detail_url
        evidence["origin"] = "source_page"
    for deadline in data["deadlines"]:
        deadline["evidence"]["source_url"] = detail_url
        deadline["evidence"]["origin"] = "source_page"
    return NormalizedNotice.model_validate(data)


def normal_normalizer(candidate, list_page, detail_page):
    return retarget_notice(SAMPLES["normal_datetime"], detail_page.url)


def missing_field_normalizer(candidate, list_page, detail_page):
    notice = retarget_notice(SAMPLES["missing_major"], detail_page.url)
    data = notice.model_dump(mode="json")
    data["field_states"] = {
        "allowed_majors": {
            "status": "not_published",
            "evidence": {
                "quote": "专业要求尚未公布",
                "source_url": detail_page.url,
                "captured_at": "2026-12-18T10:00:00+08:00",
                "origin": "source_page",
                "version": "approved-static-v1",
            },
        },
    }
    return NormalizedNotice.model_validate(data)


def public_site_handler(*, list_html='<a href="/notices/1">报名通知</a>', detail_text="<html>报名通知正文</html>"):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /notices/\n")
        if request.url.path == "/notices/":
            return httpx.Response(200, text=list_html, headers={"content-type": "text/html; charset=utf-8"})
        if request.url.path == "/notices/1":
            return httpx.Response(200, text=detail_text, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)
    return handler


@pytest.mark.parametrize(
    ("status", "enabled", "expected"),
    [
        ("pending", True, SourceRunStatus.BLOCKED_NOT_ALLOWED),
        ("rejected", True, SourceRunStatus.BLOCKED_NOT_ALLOWED),
        ("allowed", False, SourceRunStatus.BLOCKED_NETWORK_DISABLED),
    ],
)
def test_source_gate_blocks_before_any_transport_call(status, enabled, expected):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200)

    controller = SourceRunController(
        source=source(status=status, enabled=enabled),
        list_url="https://notices.example/notices/",
        policy=policy(),
        fetcher=make_fetcher(handler),
    )
    result = controller.run_once()

    assert result.record.status is expected
    assert calls == []


def test_initial_url_outside_allowed_scope_is_blocked_with_reason():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200)

    controller = SourceRunController(
        source=source(),
        list_url="https://evil.example/notices/",
        policy=policy(),
        fetcher=make_fetcher(handler),
    )
    result = controller.run_once()

    assert result.record.status is SourceRunStatus.BLOCKED_UNSAFE_URL
    assert "域名不在白名单" in result.record.message
    assert calls == []


def test_registry_policy_binds_allowed_status_rate_timeouts_and_size(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "source_id,name,base_url,target_paths,policy_status,interval_seconds,retention_days\n"
        "src-ok,测试来源,https://notices.example/,/notices/;/notices/detail/,allowed,120,30\n"
        "src-pending,待确认来源,https://pending.example/,/notices/,pending,0,\n",
        encoding="utf-8",
    )

    result = fetch_policy_from_registry(
        registry,
        "src-ok",
        connect_timeout_seconds=2.5,
        read_timeout_seconds=4.0,
        max_response_bytes=2048,
        max_redirects=2,
        max_429_retries=3,
        max_retry_after_seconds=20.0,
    )

    assert result.allowed_hosts == frozenset({"notices.example"})
    assert result.allowed_path_prefixes == ("/notices/", "/notices/detail/")
    assert result.min_interval_seconds == 120.0
    assert result.connect_timeout_seconds == 2.5
    assert result.read_timeout_seconds == 4.0
    assert result.max_response_bytes == 2048
    assert result.max_redirects == 2
    assert result.max_429_retries == 3
    assert result.max_retry_after_seconds == 20.0

    with pytest.raises(SourceNotApprovedError, match="不能建立网络策略"):
        fetch_policy_from_registry(registry, "src-pending")


def test_allowed_source_returns_evidence_rich_pending_input_and_audit_record(session_factory):
    with session_factory.begin() as db:
        controller = SourceRunController(
            source=source(),
            list_url="https://notices.example/notices/",
            policy=policy(),
            fetcher=make_fetcher(public_site_handler()),
            normalize=normal_normalizer,
            max_items=1,
            audit_db=db,
        )
        result = controller.run_once()
        db.flush()
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "source_run_completed"))

        assert result.record.status is SourceRunStatus.COMPLETED
        assert result.review_status == "pending"
        assert len(result.notices) == 1
        notice = result.notices[0]
        assert notice.sample_type == "real"
        assert notice.source_url == "https://notices.example/notices/1"
        assert notice.field_evidence["title"].origin == "source_page"
        assert notice.deadlines[0].evidence.source_url == notice.source_url
        assert audit is not None
        assert audit.object_id == 7
        assert audit.detail["items_ready"] == 1


def test_c3_pending_input_flows_into_c2_ingestion_without_publication(session_factory):
    with session_factory.begin() as db:
        source_row = Source(
            name="受控测试来源",
            base_url="https://notices.example/notices/",
            is_demo=False,
            network_enabled=True,
            policy_status="allowed",
        )
        db.add(source_row)
        db.flush()
        controller = SourceRunController(
            source=source_row,
            list_url="https://notices.example/notices/",
            policy=policy(),
            fetcher=make_fetcher(public_site_handler()),
            normalize=normal_normalizer,
            max_items=1,
        )
        run_result = controller.run_once()
        ingested = ingest_normalized_notice(db, source_row, run_result.notices[0])

        assert ingested.changed
        assert ingested.competition.review_status == "pending"
        assert ingested.competition.is_demo is False
        assert ingested.competition.evidence["fields"]["title"]["origin"] == "source_page"
        assert db.scalar(select(Competition).where(
            Competition.source_id == source_row.id,
        )) is ingested.competition


def test_second_run_with_same_detail_content_is_recorded_as_no_update():
    normalize_calls = []
    fetcher = make_fetcher(public_site_handler())

    def counting_normalizer(candidate, list_page, detail_page):
        normalize_calls.append(detail_page.url)
        return normal_normalizer(candidate, list_page, detail_page)

    controller = SourceRunController(
        source=source(),
        list_url="https://notices.example/notices/",
        policy=policy(),
        fetcher=fetcher,
        normalize=counting_normalizer,
        max_items=1,
    )
    first = controller.run_once()
    second = controller.run_once()

    assert first.record.status is SourceRunStatus.COMPLETED
    assert second.record.status is SourceRunStatus.NO_UPDATE
    assert second.notices == ()
    assert normalize_calls == ["https://notices.example/notices/1"]


def test_empty_page_and_unrelated_links_are_distinguished():
    empty = SourceRunController(
        source=source(),
        list_url="https://notices.example/notices/",
        policy=policy(),
        fetcher=make_fetcher(public_site_handler(list_html="<html><body>暂无内容</body></html>", detail_text="")),
    ).run_once()
    changed = SourceRunController(
        source=source(),
        list_url="https://notices.example/notices/",
        policy=policy(),
        fetcher=make_fetcher(public_site_handler(list_html='<a href="/notices/1">其他栏目</a>')),
    ).run_once()

    assert empty.record.status is SourceRunStatus.EMPTY_PARSE
    assert changed.record.status is SourceRunStatus.STRUCTURE_CHANGED
    assert changed.record.details["has_links"] is True


def test_missing_fields_are_recorded_but_pending_input_is_kept():
    controller = SourceRunController(
        source=source(),
        list_url="https://notices.example/notices/",
        policy=policy(),
        fetcher=make_fetcher(public_site_handler()),
        normalize=missing_field_normalizer,
        max_items=1,
    )
    result = controller.run_once()

    assert result.record.status is SourceRunStatus.FIELDS_MISSING
    assert len(result.notices) == 1
    assert result.notices[0].field_states["allowed_majors"].status == "not_published"
    assert result.review_status == "pending"


@pytest.mark.parametrize(
    "restriction",
    [
        ("status", 401),
        ("status", 403),
        ("text", "请输入验证码"),
        ("text", "请先登录后查看"),
    ],
)
def test_restrictions_pause_stop_requests_and_require_offline_validation(restriction):
    mode, blocked_value = restriction
    blocked = True
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /notices/\n")
        if request.url.path == "/notices/":
            if blocked and mode == "status":
                return httpx.Response(blocked_value)
            if blocked:
                return httpx.Response(200, text=blocked_value)
            return httpx.Response(200, text='<a href="/notices/1">报名通知</a>')
        if request.url.path == "/notices/1":
            return httpx.Response(200, text="<html>报名通知正文</html>")
        return httpx.Response(404)

    controller = SourceRunController(
        source=source(),
        list_url="https://notices.example/notices/",
        policy=policy(),
        fetcher=make_fetcher(handler),
        normalize=normal_normalizer,
        max_items=1,
    )
    paused = controller.run_once()

    assert paused.record.status is SourceRunStatus.PAUSED_ACCESS_RESTRICTED
    assert paused.paused
    count_after_pause = len(calls)
    skipped = controller.run_once()
    assert skipped.record.status is SourceRunStatus.SKIPPED_PAUSED
    assert len(calls) == count_after_pause

    failed_validation = OfflineValidationRecord(
        sample_id="normal_datetime",
        sample_sha256="a" * 64,
        passed=False,
        checked_at=datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="保持暂停"):
        controller.resume(failed_validation)
    assert controller.paused

    passed_validation = OfflineValidationRecord(
        sample_id="normal_datetime",
        sample_sha256="b" * 64,
        passed=True,
        checked_at=datetime(2026, 12, 18, 10, 5, tzinfo=timezone.utc),
        notes="离线样本回归通过",
    )
    validated = controller.resume(passed_validation)
    assert validated.status is SourceRunStatus.OFFLINE_VALIDATED
    assert not controller.paused

    blocked = False
    resumed = controller.run_once()
    assert resumed.record.status is SourceRunStatus.COMPLETED
    assert len(calls) > count_after_pause
    assert [item.status for item in controller.journal[-3:]] == [
        SourceRunStatus.SKIPPED_PAUSED,
        SourceRunStatus.OFFLINE_VALIDATED,
        SourceRunStatus.COMPLETED,
    ]


def test_429_pauses_with_retry_after_and_skips_further_requests():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /notices/\n")
        if request.url.path == "/notices/":
            return httpx.Response(429, headers={"retry-after": "60"})
        return httpx.Response(200)

    controller = SourceRunController(
        source=source(),
        list_url="https://notices.example/notices/",
        policy=policy(max_429_retries=1, max_retry_after_seconds=30.0),
        fetcher=make_fetcher(handler),
    )
    paused = controller.run_once()
    count_after_pause = len(calls)
    skipped = controller.run_once()

    assert paused.record.status is SourceRunStatus.PAUSED_RATE_LIMITED
    assert paused.record.retry_after_seconds == 60.0
    assert paused.record.details["url"] == "https://notices.example/notices/"
    assert skipped.record.status is SourceRunStatus.SKIPPED_PAUSED
    assert len(calls) == count_after_pause


def test_readiness_report_records_no_allowed_source_and_retains_offline_samples():
    report = source_readiness_report(REGISTRY)

    assert report["status"] == "blocked_no_allowed_source"
    assert report["allowed_source_ids"] == []
    assert report["counts"]["allowed"] == 0
    assert report["counts"]["pending"] == 6
    assert report["counts"]["rejected"] == 2
    assert len(report["blockers"]) == 8
    assert report["offline_validation"]["sample_count"] == 12
    assert report["offline_validation"]["network_used"] is False
