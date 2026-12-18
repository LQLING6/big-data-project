from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.crawlers.normalized import NormalizedNotice, load_source_samples


REQUIRED_SAMPLE_COUNT = 100
REQUIRED_ACCURACY = 0.95
REQUIRED_RECALL = 0.90
CATEGORIES = ("eligibility", "deadlines", "entry_url")


class FactSet(BaseModel):
    """Canonical extracted facts grouped by evaluation category."""

    model_config = ConfigDict(extra="forbid")

    eligibility: list[str] = Field(default_factory=list, max_length=200)
    deadlines: list[str] = Field(default_factory=list, max_length=100)
    entry_url: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("eligibility", "deadlines", "entry_url")
    @classmethod
    def clean_facts(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value and value.strip()]
        return sorted(dict.fromkeys(cleaned))


class SampleEvaluationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: str = Field(min_length=1, max_length=120)
    case: str = Field(default="", max_length=80)
    sample_type: Literal["synthetic", "real"] = "real"
    retention_confirmed: bool = False
    parser_version: str | None = Field(default=None, max_length=80)
    predicted: FactSet
    annotation_a: FactSet | None = None
    annotation_b: FactSet | None = None
    adjudicated: FactSet | None = None
    annotator_a: str | None = Field(default=None, max_length=80)
    annotator_b: str | None = Field(default=None, max_length=80)
    reviewer: str | None = Field(default=None, max_length=80)
    reviewed_at: datetime | None = None
    reference: FactSet | None = None
    reference_note: str | None = Field(default=None, max_length=300)

    @field_validator("reviewed_at")
    @classmethod
    def validate_reviewed_at(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("复核时间必须包含时区")
        return value


class ExtractionEvaluationDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_name: str = Field(min_length=1, max_length=120)
    dataset_version: str = Field(min_length=1, max_length=60)
    parser_version: str = Field(min_length=1, max_length=80)
    samples: list[SampleEvaluationRecord] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def unique_sample_ids(self) -> "ExtractionEvaluationDataset":
        ids = [sample.sample_id for sample in self.samples]
        if len(ids) != len(set(ids)):
            raise ValueError("评估样本编号不能重复")
        return self


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _canonical_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, ""))


def extract_key_facts(notice: NormalizedNotice) -> FactSet:
    """Map a normalized notice into the canonical facts used by evaluation."""

    eligibility: list[str] = []
    if notice.school_scope:
        eligibility.append(f"school_scope:{notice.school_scope}")
    else:
        state = notice.field_states.get("school_scope")
        if state is not None:
            eligibility.append(f"school_scope_state:{state.status}")
    for level in notice.allowed_levels:
        eligibility.append(f"level:{level}")
    if not notice.allowed_levels:
        state = notice.field_states.get("allowed_levels")
        if state is not None:
            eligibility.append(f"level_state:{state.status}")
    for major in notice.allowed_majors:
        eligibility.append(f"major:{major}")
    if not notice.allowed_majors:
        state = notice.field_states.get("allowed_majors")
        if state is not None:
            eligibility.append(f"major_state:{state.status}")
    if notice.grade_min is not None:
        eligibility.append(f"grade_min:{notice.grade_min}")
    if notice.grade_max is not None:
        eligibility.append(f"grade_max:{notice.grade_max}")
    if notice.grade_min is None and notice.grade_max is None:
        state = notice.field_states.get("grade_range")
        if state is not None:
            eligibility.append(f"grade_range_state:{state.status}")

    deadlines: list[str] = []
    for deadline in notice.deadlines:
        if deadline.precision == "datetime" and deadline.at is not None:
            value = _utc_iso(deadline.at)
        elif deadline.precision == "date" and deadline.on_date is not None:
            value = deadline.on_date.isoformat()
        else:
            value = deadline.unknown_reason or "not_published"
        deadlines.append(f"deadline:{deadline.kind}:{deadline.precision}:{value}")
    if notice.event_date is not None:
        deadlines.append(f"event_date:{notice.event_date.isoformat()}")

    entry_url: list[str] = []
    if notice.entry_url:
        entry_url.append(f"entry_url:{_canonical_url(notice.entry_url)}")
    else:
        state = notice.field_states.get("entry_url")
        if state is not None:
            entry_url.append(f"entry_url_state:{state.status}")

    return FactSet(eligibility=eligibility, deadlines=deadlines, entry_url=entry_url)


def build_synthetic_trial_dataset() -> ExtractionEvaluationDataset:
    """Build a clearly marked synthetic trial from the existing 12 offline samples."""

    records: list[SampleEvaluationRecord] = []
    for envelope in load_source_samples():
        facts = extract_key_facts(envelope.notice)
        records.append(SampleEvaluationRecord(
            sample_id=f"synthetic:{envelope.case}",
            case=envelope.case,
            sample_type="synthetic",
            retention_confirmed=False,
            parser_version=envelope.notice.parser_version,
            predicted=facts,
            reference=facts,
            reference_note="由合成样本规范生成的回归参照，不是人工标注",
        ))
    return ExtractionEvaluationDataset(
        dataset_name="campuscomp-synthetic-trial",
        dataset_version="c12-v1",
        parser_version="fixture-v1",
        samples=records,
    )


def load_extraction_dataset(path: Path) -> ExtractionEvaluationDataset:
    return ExtractionEvaluationDataset.model_validate_json(path.read_text(encoding="utf-8-sig"))


def evaluate_extraction_file(path: Path) -> dict:
    return evaluate_extraction_dataset(load_extraction_dataset(path))


def evaluate_extraction_dataset(dataset: ExtractionEvaluationDataset) -> dict:
    manifest_payload = dataset.model_dump(mode="json")
    manifest_sha256 = hashlib.sha256(
        json.dumps(manifest_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    annotation_gaps: list[dict] = []
    samples_missing_annotations: list[str] = []
    for sample in dataset.samples:
        gaps = _annotation_gaps(sample)
        if gaps:
            samples_missing_annotations.append(sample.sample_id)
            annotation_gaps.append({"sample_id": sample.sample_id, "missing": gaps})

    blocking_reasons: list[str] = []
    if len(dataset.samples) < REQUIRED_SAMPLE_COUNT:
        blocking_reasons.append(f"样本数不足：当前 {len(dataset.samples)} 条，正式评估需要 {REQUIRED_SAMPLE_COUNT} 条")
    if any(sample.sample_type != "real" for sample in dataset.samples):
        blocking_reasons.append("包含合成样本，不能进入正式评估")
    if any(not sample.retention_confirmed for sample in dataset.samples):
        blocking_reasons.append("存在未确认可留存的通知样本")
    if samples_missing_annotations:
        blocking_reasons.append(
            f"{len(samples_missing_annotations)} 条样本缺少双人标注、复核记录或复核人信息"
        )

    mode = "formal" if not blocking_reasons else "trial"
    totals = {category: {"correct": 0, "predicted": 0, "gold": 0} for category in CATEGORIES}
    errors: list[dict] = []
    sample_manifest: list[dict] = []
    unscored_samples: list[str] = []
    gold_sources: dict[str, int] = {}

    for sample in dataset.samples:
        gold, gold_source = _select_gold(sample)
        predicted_sets = _category_sets(sample.predicted)
        if gold is None:
            unscored_samples.append(sample.sample_id)
            gold_sets = {category: set() for category in CATEGORIES}
        else:
            gold_sets = _category_sets(gold)
            gold_sources[gold_source] = gold_sources.get(gold_source, 0) + 1
            for category in CATEGORIES:
                predicted = predicted_sets[category]
                expected = gold_sets[category]
                correct = predicted & expected
                totals[category]["correct"] += len(correct)
                totals[category]["predicted"] += len(predicted)
                totals[category]["gold"] += len(expected)
                false_positives = sorted(predicted - expected)
                false_negatives = sorted(expected - predicted)
                if false_positives or false_negatives:
                    errors.append({
                        "sample_id": sample.sample_id,
                        "category": category,
                        "false_positives": false_positives,
                        "false_negatives": false_negatives,
                    })

        sample_manifest.append({
            "sample_id": sample.sample_id,
            "case": sample.case,
            "sample_type": sample.sample_type,
            "retention_confirmed": sample.retention_confirmed,
            "parser_version": sample.parser_version or dataset.parser_version,
            "annotation_complete": not _annotation_gaps(sample),
            "gold_source": gold_source if gold is not None else None,
            "predicted_counts": {category: len(predicted_sets[category]) for category in CATEGORIES},
            "gold_counts": {category: len(gold_sets[category]) for category in CATEGORIES},
        })

    by_category = {
        category: _metric_payload(**totals[category])
        for category in CATEGORIES
    }
    overall_totals = {
        key: sum(totals[category][key] for category in CATEGORIES)
        for key in ("correct", "predicted", "gold")
    }
    overall = _metric_payload(**overall_totals)
    formal_candidate = mode == "formal"
    passed = (
        formal_candidate
        and overall["accuracy"] is not None
        and overall["recall"] is not None
        and overall["accuracy"] >= REQUIRED_ACCURACY
        and overall["recall"] >= REQUIRED_RECALL
    )
    status = "passed" if passed else ("below_threshold" if formal_candidate else "trial")

    parser_versions = sorted({
        sample.parser_version or dataset.parser_version
        for sample in dataset.samples
    } | {dataset.parser_version})

    return {
        "evaluation_schema_version": "c05-v1",
        "dataset_name": dataset.dataset_name,
        "dataset_version": dataset.dataset_version,
        "mode": mode,
        "status": status,
        "formal_threshold_met": passed,
        "sample_count": len(dataset.samples),
        "required_sample_count": REQUIRED_SAMPLE_COUNT,
        "missing_formal_sample_count": max(0, REQUIRED_SAMPLE_COUNT - len(dataset.samples)),
        "parser_versions": parser_versions,
        "manifest_sha256": manifest_sha256,
        "thresholds": {
            "accuracy": REQUIRED_ACCURACY,
            "recall": REQUIRED_RECALL,
            "minimum_samples": REQUIRED_SAMPLE_COUNT,
        },
        "blocking_reasons": blocking_reasons,
        "annotation_gaps": annotation_gaps,
        "samples_missing_annotations": samples_missing_annotations,
        "unscored_samples": unscored_samples,
        "gold_sources": gold_sources,
        "metrics": {
            "overall": overall,
            "by_category": by_category,
        },
        "errors": errors,
        "sample_manifest": sample_manifest,
        "annotation_records": [_annotation_record(sample) for sample in dataset.samples],
    }


def _annotation_gaps(sample: SampleEvaluationRecord) -> list[str]:
    gaps: list[str] = []
    for field in ("annotation_a", "annotation_b", "adjudicated"):
        if getattr(sample, field) is None:
            gaps.append(field)
    for field in ("annotator_a", "annotator_b"):
        if not getattr(sample, field):
            gaps.append(field)
    if sample.annotator_a and sample.annotator_b and sample.annotator_a.strip() == sample.annotator_b.strip():
        gaps.append("distinct_annotators")
    if not sample.reviewer:
        gaps.append("reviewer")
    if sample.reviewed_at is None:
        gaps.append("reviewed_at")
    return gaps


def _select_gold(sample: SampleEvaluationRecord) -> tuple[FactSet | None, str | None]:
    if sample.adjudicated is not None:
        return sample.adjudicated, "adjudicated"
    if sample.annotation_a is not None and sample.annotation_b is not None and sample.annotation_a == sample.annotation_b:
        return sample.annotation_a, "agreed_annotations"
    if sample.reference is not None:
        return sample.reference, "synthetic_reference"
    return None, None


def _category_sets(facts: FactSet) -> dict[str, set[str]]:
    return {
        "eligibility": set(facts.eligibility),
        "deadlines": set(facts.deadlines),
        "entry_url": set(facts.entry_url),
    }


def _metric_payload(*, correct: int, predicted: int, gold: int) -> dict:
    if predicted:
        accuracy = correct / predicted
    else:
        accuracy = None if gold == 0 else 0.0
    recall = correct / gold if gold else None
    return {
        "correct_extracted": correct,
        "actual_extracted": predicted,
        "annotated_should_extract": gold,
        "accuracy": accuracy,
        "recall": recall,
    }


def _annotation_record(sample: SampleEvaluationRecord) -> dict:
    return {
        "sample_id": sample.sample_id,
        "annotation_a": sample.annotation_a.model_dump(mode="json") if sample.annotation_a else None,
        "annotation_b": sample.annotation_b.model_dump(mode="json") if sample.annotation_b else None,
        "adjudicated": sample.adjudicated.model_dump(mode="json") if sample.adjudicated else None,
        "annotator_a": sample.annotator_a,
        "annotator_b": sample.annotator_b,
        "reviewer": sample.reviewer,
        "reviewed_at": sample.reviewed_at.isoformat() if sample.reviewed_at else None,
    }
