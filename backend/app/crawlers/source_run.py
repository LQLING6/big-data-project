from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.crawlers.approved_source import NoticeCandidate, StaticNoticeLinkParser
from app.crawlers.base import SourceNotApprovedError
from app.crawlers.network_policy import (
    AccessRestrictedError,
    FetchPolicy,
    RateLimitedError,
    RobotsDeniedError,
    SafeHttpFetcher,
    SafeResponse,
    SourceNetworkError,
    UnsafeUrlError,
)
from app.crawlers.normalized import NormalizedNotice, load_source_samples
from app.models import AuditLog
from app.services.ingestion import canonical_url


class SourceRunStatus(str, Enum):
    COMPLETED = "completed"
    FIELDS_MISSING = "fields_missing"
    NO_UPDATE = "no_update"
    EMPTY_PARSE = "empty_parse"
    STRUCTURE_CHANGED = "structure_changed"
    PARSER_NOT_READY = "parser_not_ready"
    PAUSED_ACCESS_RESTRICTED = "paused_access_restricted"
    PAUSED_RATE_LIMITED = "paused_rate_limited"
    PAUSED_ROBOTS_DENIED = "paused_robots_denied"
    BLOCKED_NOT_ALLOWED = "blocked_not_allowed"
    BLOCKED_NETWORK_DISABLED = "blocked_network_disabled"
    BLOCKED_UNSAFE_URL = "blocked_unsafe_url"
    SKIPPED_PAUSED = "skipped_paused"
    FETCH_ERROR = "fetch_error"
    OFFLINE_VALIDATED = "offline_validated"


@dataclass(frozen=True)
class SourceAccessDecision:
    allowed: bool
    reason_code: str
    message: str


@dataclass(frozen=True)
class OfflineValidationRecord:
    """Evidence that offline samples were checked before resuming a paused source."""

    sample_id: str
    sample_sha256: str
    passed: bool
    checked_at: datetime
    notes: str = ""

    def __post_init__(self):
        if not self.sample_id.strip():
            raise ValueError("离线验证必须提供样本编号")
        if not self.sample_sha256.strip():
            raise ValueError("离线验证必须提供样本指纹")
        if self.checked_at.tzinfo is None or self.checked_at.utcoffset() is None:
            raise ValueError("离线验证时间必须包含时区")


@dataclass(frozen=True)
class SourceRunRecord:
    status: SourceRunStatus
    source_id: int
    list_url: str
    message: str
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    items_seen: int = 0
    items_ready: int = 0
    retry_after_seconds: float | None = None
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "source_id": self.source_id,
            "list_url": self.list_url,
            "message": self.message,
            "occurred_at": self.occurred_at.isoformat(),
            "items_seen": self.items_seen,
            "items_ready": self.items_ready,
            "retry_after_seconds": self.retry_after_seconds,
            "details": self.details,
        }


@dataclass(frozen=True)
class SourceRunResult:
    record: SourceRunRecord
    notices: tuple[NormalizedNotice, ...] = ()
    paused: bool = False
    review_status: str = "pending"


Normalizer = Callable[[NoticeCandidate, SafeResponse, SafeResponse], NormalizedNotice]


def evaluate_source_access(source) -> SourceAccessDecision:
    """Bind the network switch to the source admission conclusion."""

    if bool(getattr(source, "is_demo", False)):
        return SourceAccessDecision(False, "demo_source", "演示来源不参与真实网络采集")
    status = str(getattr(source, "policy_status", "")).strip().lower()
    if status == "rejected":
        return SourceAccessDecision(False, "source_rejected", "来源已拒绝采集，禁止发起网络请求")
    if status != "allowed":
        return SourceAccessDecision(False, "source_not_allowed", "来源仍为待确认状态，禁止发起网络请求")
    if not bool(getattr(source, "network_enabled", False)):
        return SourceAccessDecision(False, "network_disabled", "来源虽已准入，但网络开关未启用")
    return SourceAccessDecision(True, "allowed", "来源已准入且网络开关已启用")


def fetch_policy_from_registry(
    registry_file: Path,
    source_id: str,
    *,
    user_agent: str = "CampusCompAI/0.1",
    connect_timeout_seconds: float = 5.0,
    read_timeout_seconds: float = 10.0,
    max_response_bytes: int = 1_000_000,
    max_redirects: int = 3,
    max_429_retries: int = 1,
    max_retry_after_seconds: float = 30.0,
) -> FetchPolicy:
    """Build a bound network policy from one allowed row in the source ledger."""

    with registry_file.open(encoding="utf-8-sig", newline="") as handle:
        row = next((item for item in csv.DictReader(handle) if item["source_id"] == source_id), None)
    if row is None:
        raise ValueError(f"来源未登记: {source_id}")
    status = row.get("policy_status", "").strip().lower()
    if status != "allowed":
        raise SourceNotApprovedError(f"来源 {source_id} 当前状态为 {status or 'unknown'}，不能建立网络策略")
    base = urlsplit(row["base_url"].strip())
    if base.scheme != "https" or not base.hostname:
        raise ValueError("获准来源必须使用带主机名的HTTPS基础地址")
    paths = tuple(item.strip() for item in row["target_paths"].split(";") if item.strip())
    if not paths or any(not path.startswith("/") for path in paths):
        raise ValueError("获准来源必须登记至少一个以 / 开头的允许路径")
    try:
        interval = float(row["interval_seconds"])
        retention = float(row["retention_days"])
    except (TypeError, ValueError) as exc:
        raise ValueError("获准来源必须填写有效请求间隔和留存天数") from exc
    if interval <= 0 or retention <= 0:
        raise ValueError("获准来源的请求间隔和留存天数必须大于0")
    return FetchPolicy(
        allowed_hosts=frozenset({base.hostname.lower().rstrip(".")}),
        allowed_path_prefixes=paths,
        user_agent=user_agent,
        min_interval_seconds=interval,
        connect_timeout_seconds=connect_timeout_seconds,
        read_timeout_seconds=read_timeout_seconds,
        max_response_bytes=max_response_bytes,
        max_redirects=max_redirects,
        max_429_retries=max_429_retries,
        max_retry_after_seconds=max_retry_after_seconds,
    )


class SourceRunController:
    """Run one controlled source cycle with pause/resume and result recording."""

    def __init__(
        self,
        *,
        source,
        list_url: str,
        policy: FetchPolicy,
        fetcher: SafeHttpFetcher | None = None,
        normalize: Normalizer | None = None,
        title_keywords: tuple[str, ...] = ("通知", "公告", "竞赛", "大赛", "赛事", "报名", "动态"),
        max_items: int = 20,
        parser_version: str = "approved-static-v1",
        known_fingerprints: dict[str, str] | None = None,
        journal: list[SourceRunRecord] | None = None,
        audit_db: Session | None = None,
    ):
        self.source = source
        self.list_url = list_url
        self.policy = policy
        self.fetcher = fetcher or SafeHttpFetcher(policy)
        self.normalize = normalize
        self.title_keywords = title_keywords
        self.max_items = max_items
        self.parser_version = parser_version
        self._known = dict(known_fingerprints or {})
        self.journal = journal if journal is not None else []
        self.audit_db = audit_db
        self._pause_status: SourceRunStatus | None = None
        self._pause_message = ""
        self._pause_details: dict = {}

    @property
    def paused(self) -> bool:
        return self._pause_status is not None

    def run_once(self) -> SourceRunResult:
        if self._pause_status is not None:
            return self._finish(
                SourceRunStatus.SKIPPED_PAUSED,
                "来源处于暂停状态，未发起网络请求",
                details={"pause_status": self._pause_status.value, "pause_reason": self._pause_message},
            )

        decision = evaluate_source_access(self.source)
        if not decision.allowed:
            status = (
                SourceRunStatus.BLOCKED_NETWORK_DISABLED
                if decision.reason_code == "network_disabled"
                else SourceRunStatus.BLOCKED_NOT_ALLOWED
            )
            return self._finish(status, decision.message, details={"reason_code": decision.reason_code, "url": self.list_url})

        try:
            self.fetcher.validate_url(self.list_url)
        except UnsafeUrlError as exc:
            return self._finish(
                SourceRunStatus.BLOCKED_UNSAFE_URL,
                str(exc),
                details={"url": self.list_url, "reason": str(exc)},
            )

        try:
            list_page = self.fetcher.fetch(self.list_url)
        except AccessRestrictedError as exc:
            return self._pause(SourceRunStatus.PAUSED_ACCESS_RESTRICTED, str(exc), url=self.list_url)
        except RateLimitedError as exc:
            return self._pause(
                SourceRunStatus.PAUSED_RATE_LIMITED,
                str(exc),
                url=self.list_url,
                retry_after_seconds=exc.retry_after_seconds,
            )
        except RobotsDeniedError as exc:
            return self._pause(SourceRunStatus.PAUSED_ROBOTS_DENIED, str(exc), url=self.list_url)
        except SourceNetworkError as exc:
            return self._finish(
                SourceRunStatus.FETCH_ERROR,
                str(exc),
                details={"url": self.list_url, "exception": type(exc).__name__},
            )

        parser = StaticNoticeLinkParser(
            base_url=str(list_page.url),
            policy=self.policy,
            title_keywords=self.title_keywords,
        )
        candidates = parser.parse(list_page.text)[: self.max_items]
        list_details = {
            "list_page_url": list_page.url,
            "list_page_sha256": list_page.sha256,
            "parser_version": self.parser_version,
        }
        if not candidates:
            has_links = "<a" in list_page.text.lower()
            status = SourceRunStatus.STRUCTURE_CHANGED if has_links else SourceRunStatus.EMPTY_PARSE
            message = "页面存在链接但未匹配到允许范围内的通知，需核对页面结构" if has_links else "列表页未解析到通知链接"
            return self._finish(status, message, details={**list_details, "has_links": has_links})

        notices: list[NormalizedNotice] = []
        detail_hashes: dict[str, str] = {}
        unchanged = 0
        empty_details = 0
        missing_notices = 0
        parse_errors: list[dict] = []

        for candidate in candidates:
            try:
                detail_page = self.fetcher.fetch(candidate.url)
            except AccessRestrictedError as exc:
                return self._pause(SourceRunStatus.PAUSED_ACCESS_RESTRICTED, str(exc), url=candidate.url)
            except RateLimitedError as exc:
                return self._pause(
                    SourceRunStatus.PAUSED_RATE_LIMITED,
                    str(exc),
                    url=candidate.url,
                    retry_after_seconds=exc.retry_after_seconds,
                )
            except RobotsDeniedError as exc:
                return self._pause(SourceRunStatus.PAUSED_ROBOTS_DENIED, str(exc), url=candidate.url)
            except SourceNetworkError as exc:
                parse_errors.append({"url": candidate.url, "error": str(exc), "type": type(exc).__name__})
                continue

            detail_hashes[candidate.url] = detail_page.sha256
            if self._known.get(candidate.url) == detail_page.sha256:
                unchanged += 1
                continue
            if not detail_page.text.strip():
                empty_details += 1
                continue
            if self.normalize is None:
                return self._finish(
                    SourceRunStatus.PARSER_NOT_READY,
                    "已读取详情页，但尚未配置来源专用字段解析器",
                    items_seen=len(candidates),
                    details={**list_details, "detail_url": detail_page.url, "detail_sha256": detail_page.sha256, "parser_ready": False},
                )
            try:
                notice = self.normalize(candidate, list_page, detail_page)
                _validate_pending_notice(notice, detail_page.url)
            except (ValidationError, ValueError, KeyError) as exc:
                parse_errors.append({"url": detail_page.url, "error": str(exc), "type": type(exc).__name__})
                continue
            notices.append(notice)
            if notice.field_states:
                missing_notices += 1

        self._remember(list_page, detail_hashes)
        if not notices:
            if empty_details == len(candidates):
                return self._finish(SourceRunStatus.EMPTY_PARSE, "详情页正文为空，未生成通知输入", details=list_details)
            if unchanged == len(candidates):
                return self._finish(
                    SourceRunStatus.NO_UPDATE,
                    "通知列表和详情内容与上次一致，没有新增或变化",
                    items_seen=len(candidates),
                    details={**list_details, "detail_hashes": detail_hashes},
                )
            return self._finish(
                SourceRunStatus.FIELDS_MISSING,
                "详情页已读取，但字段或证据不完整，未生成可入库输入",
                items_seen=len(candidates),
                details={**list_details, "errors": parse_errors[:5]},
            )

        status = SourceRunStatus.FIELDS_MISSING if missing_notices else SourceRunStatus.COMPLETED
        message = "已生成待核验输入，但存在缺失字段状态" if missing_notices else "已读取来源并生成待核验输入"
        return self._finish(
            status,
            message,
            notices=tuple(notices),
            items_seen=len(candidates),
            items_ready=len(notices),
            details={**list_details, "detail_hashes": detail_hashes, "parse_errors": parse_errors[:5]},
        )

    def resume(self, validation: OfflineValidationRecord) -> SourceRunRecord:
        """Require a passed offline validation record before lifting a pause."""

        if self._pause_status is None:
            raise RuntimeError("来源当前未处于暂停状态")
        if not validation.passed:
            raise ValueError("离线样本验证未通过，来源保持暂停")
        self._pause_status = None
        self._pause_message = ""
        self._pause_details = {}
        record = SourceRunRecord(
            status=SourceRunStatus.OFFLINE_VALIDATED,
            source_id=self._source_id,
            list_url=self.list_url,
            message="离线样本验证通过，已允许恢复受控请求",
            details={
                "sample_id": validation.sample_id,
                "sample_sha256": validation.sample_sha256,
                "checked_at": validation.checked_at.isoformat(),
                "notes": validation.notes,
            },
        )
        self._record(record)
        return record

    @property
    def _source_id(self) -> int:
        return int(getattr(self.source, "id", 0))

    def _pause(
        self,
        status: SourceRunStatus,
        message: str,
        *,
        url: str,
        retry_after_seconds: float | None = None,
    ) -> SourceRunResult:
        self._pause_status = status
        self._pause_message = message
        self._pause_details = {"url": url, "retry_after_seconds": retry_after_seconds}
        return self._finish(
            status,
            message,
            retry_after_seconds=retry_after_seconds,
            details=self._pause_details,
            paused=True,
        )

    def _remember(self, list_page: SafeResponse, detail_hashes: dict[str, str]) -> None:
        self._known[list_page.url] = list_page.sha256
        self._known.update(detail_hashes)

    def _finish(
        self,
        status: SourceRunStatus,
        message: str,
        *,
        notices: tuple[NormalizedNotice, ...] = (),
        items_seen: int = 0,
        items_ready: int = 0,
        retry_after_seconds: float | None = None,
        details: dict | None = None,
        paused: bool = False,
    ) -> SourceRunResult:
        record = SourceRunRecord(
            status=status,
            source_id=self._source_id,
            list_url=self.list_url,
            message=message,
            items_seen=items_seen,
            items_ready=items_ready,
            retry_after_seconds=retry_after_seconds,
            details=details or {},
        )
        self._record(record)
        return SourceRunResult(
            record=record,
            notices=notices,
            paused=paused or self.paused,
            review_status="pending",
        )

    def _record(self, record: SourceRunRecord) -> None:
        self.journal.append(record)
        if self.audit_db is not None:
            self.audit_db.add(AuditLog(
                action=f"source_run_{record.status.value}",
                object_id=record.source_id,
                detail=record.to_dict(),
            ))


def _validate_pending_notice(notice: NormalizedNotice, detail_url: str) -> None:
    if not isinstance(notice, NormalizedNotice):
        raise ValueError("来源解析器必须返回 NormalizedNotice")
    if notice.sample_type != "real":
        raise ValueError("真实来源解析结果必须标记 sample_type=real")
    expected = canonical_url(detail_url)
    if canonical_url(notice.source_url) != expected:
        raise ValueError("通知来源地址与详情页不一致")
    evidence_refs = [
        *notice.field_evidence.values(),
        *(deadline.evidence for deadline in notice.deadlines),
        *(state.evidence for state in notice.field_states.values() if state.evidence is not None),
    ]
    if any(
        ref.origin not in {"source_page", "source_api"} or canonical_url(ref.source_url) != expected
        for ref in evidence_refs
    ):
        raise ValueError("待核验输入必须保留同一详情页的原文证据")


def source_readiness_report(registry_file: Path, samples_file: Path | None = None) -> dict:
    """Report whether any real source is allowed and retain offline validation evidence."""

    with registry_file.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    counts = {"pending": 0, "allowed": 0, "rejected": 0}
    blockers: list[dict] = []
    allowed_ids: list[str] = []
    for row in rows:
        status = row.get("policy_status", "").strip().lower() or "unknown"
        counts[status] = counts.get(status, 0) + 1
        if status == "allowed":
            allowed_ids.append(row["source_id"])
        else:
            blockers.append({
                "source_id": row["source_id"],
                "policy_status": status,
                "reason": "来源尚未获准联网" if status != "rejected" else "来源已拒绝采集",
            })
    samples = load_source_samples(samples_file)
    return {
        "status": "ready_for_controlled_run" if allowed_ids else "blocked_no_allowed_source",
        "message": "存在获准来源，可执行受控联调" if allowed_ids else "当前没有获准来源，禁止发起真实网络请求",
        "allowed_source_ids": allowed_ids,
        "counts": counts,
        "blockers": blockers,
        "offline_validation": {
            "sample_count": len(samples),
            "cases": [item.case for item in samples],
            "network_used": False,
        },
    }
