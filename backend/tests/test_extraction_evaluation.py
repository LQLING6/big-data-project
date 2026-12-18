from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.crawlers.normalized import load_source_samples
from app.services.extraction_evaluation import (
    ExtractionEvaluationDataset,
    FactSet,
    SampleEvaluationRecord,
    evaluate_extraction_dataset,
    evaluate_extraction_file,
    extract_key_facts,
)


BACKEND = Path(__file__).resolve().parents[1]
TRIAL_DATASET = BACKEND / "app" / "fixtures" / "extraction_trial.json"
SAMPLES = {item.case: item.notice for item in load_source_samples()}
REVIEWED_AT = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


def facts(*, eligibility=(), deadlines=(), entry_url=()) -> FactSet:
    return FactSet(
        eligibility=list(eligibility),
        deadlines=list(deadlines),
        entry_url=list(entry_url),
    )


def complete_sample(sample_id: str, gold: FactSet, predicted: FactSet | None = None) -> SampleEvaluationRecord:
    return SampleEvaluationRecord(
        sample_id=sample_id,
        case="evaluation",
        sample_type="real",
        retention_confirmed=True,
        parser_version="parser-v1",
        predicted=predicted or gold,
        annotation_a=gold,
        annotation_b=gold,
        adjudicated=gold,
        annotator_a="标注员A",
        annotator_b="标注员B",
        reviewer="复核员",
        reviewed_at=REVIEWED_AT,
    )


def dataset(samples: list[SampleEvaluationRecord]) -> ExtractionEvaluationDataset:
    return ExtractionEvaluationDataset(
        dataset_name="unit-evaluation",
        dataset_version="v1",
        parser_version="parser-v1",
        samples=samples,
    )


def test_existing_12_samples_are_reported_as_trial_not_formal_result():
    report = evaluate_extraction_file(TRIAL_DATASET)

    assert report["mode"] == "trial"
    assert report["status"] == "trial"
    assert report["formal_threshold_met"] is False
    assert report["sample_count"] == 12
    assert report["required_sample_count"] == 100
    assert report["missing_formal_sample_count"] == 88
    assert report["parser_versions"] == ["fixture-v1"]
    assert len(report["samples_missing_annotations"]) == 12
    assert report["gold_sources"] == {"synthetic_reference": 12}
    assert report["metrics"]["overall"]["accuracy"] == 1.0
    assert report["metrics"]["overall"]["recall"] == 1.0
    assert report["metrics"]["overall"]["actual_extracted"] == 70
    assert report["metrics"]["overall"]["annotated_should_extract"] == 70
    assert report["metrics"]["overall"]["correct_extracted"] == 70
    assert any("样本数不足" in reason for reason in report["blocking_reasons"])
    assert any("合成样本" in reason for reason in report["blocking_reasons"])
    assert any("缺少双人标注" in reason for reason in report["blocking_reasons"])


def test_metrics_report_accuracy_recall_denominators_and_category_errors():
    sample_one_gold = facts(
        eligibility=("level:本科", "major:计算机科学与技术"),
        deadlines=("deadline:organizer_registration:datetime:2027-03-15T10:00:00+00:00",),
        entry_url=("entry_url:https://example.org/apply",),
    )
    sample_one_predicted = facts(
        eligibility=("level:本科", "major:计算机科学与技术", "level:硕士"),
        deadlines=(),
        entry_url=("entry_url:https://example.org/apply",),
    )
    sample_two_gold = facts(
        deadlines=("deadline:school_selection:date:2027-02-10",),
        entry_url=("entry_url_state:not_published",),
    )
    sample_two_predicted = sample_two_gold

    report = evaluate_extraction_dataset(dataset([
        complete_sample("s-001", sample_one_gold, sample_one_predicted),
        complete_sample("s-002", sample_two_gold, sample_two_predicted),
    ]))

    eligibility = report["metrics"]["by_category"]["eligibility"]
    deadlines = report["metrics"]["by_category"]["deadlines"]
    entry_url = report["metrics"]["by_category"]["entry_url"]
    overall = report["metrics"]["overall"]

    assert eligibility == {
        "correct_extracted": 2,
        "actual_extracted": 3,
        "annotated_should_extract": 2,
        "accuracy": 2 / 3,
        "recall": 1.0,
    }
    assert deadlines["correct_extracted"] == 1
    assert deadlines["actual_extracted"] == 1
    assert deadlines["annotated_should_extract"] == 2
    assert deadlines["accuracy"] == 1.0
    assert deadlines["recall"] == 0.5
    assert entry_url["correct_extracted"] == 2
    assert entry_url["actual_extracted"] == 2
    assert entry_url["accuracy"] == 1.0
    assert entry_url["recall"] == 1.0
    assert overall["correct_extracted"] == 5
    assert overall["actual_extracted"] == 6
    assert overall["annotated_should_extract"] == 6
    assert overall["accuracy"] == 5 / 6
    assert overall["recall"] == 5 / 6
    assert report["mode"] == "trial"
    assert report["status"] == "trial"
    assert report["formal_threshold_met"] is False
    assert report["errors"] == [
        {
            "sample_id": "s-001",
            "category": "eligibility",
            "false_positives": ["level:硕士"],
            "false_negatives": [],
        },
        {
            "sample_id": "s-001",
            "category": "deadlines",
            "false_positives": [],
            "false_negatives": ["deadline:organizer_registration:datetime:2027-03-15T10:00:00+00:00"],
        },
    ]


def test_formal_100_sample_evaluation_reports_pass_only_when_thresholds_met():
    gold = facts(
        eligibility=("level:本科",),
        deadlines=("deadline:organizer_registration:datetime:2027-03-15T10:00:00+00:00",),
    )
    samples = [complete_sample(f"real-{index:03d}", gold) for index in range(100)]

    report = evaluate_extraction_dataset(dataset(samples))

    assert report["mode"] == "formal"
    assert report["status"] == "passed"
    assert report["formal_threshold_met"] is True
    assert report["sample_count"] == 100
    assert report["missing_formal_sample_count"] == 0
    assert report["blocking_reasons"] == []
    assert report["metrics"]["overall"]["accuracy"] == 1.0
    assert report["metrics"]["overall"]["recall"] == 1.0


def test_formal_100_sample_evaluation_below_threshold_is_marked_failed():
    gold = facts(
        eligibility=("level:本科",),
        deadlines=("deadline:organizer_registration:datetime:2027-03-15T10:00:00+00:00",),
    )
    empty = facts()
    samples = [complete_sample(f"real-{index:03d}", gold, empty) for index in range(100)]

    report = evaluate_extraction_dataset(dataset(samples))

    assert report["mode"] == "formal"
    assert report["status"] == "below_threshold"
    assert report["formal_threshold_met"] is False
    assert report["metrics"]["overall"]["accuracy"] == 0.0
    assert report["metrics"]["overall"]["recall"] == 0.0
    assert len(report["errors"]) == 200


def test_missing_annotation_or_review_record_keeps_100_samples_in_trial_mode():
    gold = facts(eligibility=("level:本科",))
    samples = [complete_sample(f"real-{index:03d}", gold) for index in range(100)]
    samples[0].adjudicated = None
    samples[1].reviewer = None

    report = evaluate_extraction_dataset(dataset(samples))

    assert report["mode"] == "trial"
    assert report["status"] == "trial"
    assert report["formal_threshold_met"] is False
    assert report["sample_count"] == 100
    assert report["missing_formal_sample_count"] == 0
    assert report["samples_missing_annotations"] == ["real-000", "real-001"]
    assert any("缺少双人标注" in reason for reason in report["blocking_reasons"])


def test_manifest_hash_is_reproducible_and_changes_with_predictions():
    gold = facts(eligibility=("level:本科",), deadlines=("deadline:organizer_registration:unknown:not_published",))
    first_dataset = dataset([complete_sample("s-001", gold)])
    second_dataset = dataset([complete_sample("s-001", gold)])
    changed_prediction = facts(eligibility=("level:硕士",), deadlines=gold.deadlines)
    changed_dataset = dataset([complete_sample("s-001", gold, changed_prediction)])

    first = evaluate_extraction_dataset(first_dataset)
    second = evaluate_extraction_dataset(second_dataset)
    changed = evaluate_extraction_dataset(changed_dataset)

    assert first["manifest_sha256"] == second["manifest_sha256"]
    assert first["manifest_sha256"] != changed["manifest_sha256"]
    assert first["sample_manifest"][0]["sample_id"] == "s-001"
    assert first["annotation_records"][0]["reviewer"] == "复核员"


def test_extract_key_facts_keeps_unknown_deadline_reason_and_missing_entry_state():
    normal = extract_key_facts(SAMPLES["normal_datetime"])
    unknown = extract_key_facts(SAMPLES["unknown_deadline"])
    missing_entry = extract_key_facts(SAMPLES["missing_entry"])

    assert "level:本科" in normal.eligibility
    assert "major:计算机科学与技术" in normal.eligibility
    assert normal.entry_url == ["entry_url:https://example.org/campuscomp-samples/synthetic-001/entry"]
    assert "deadline:organizer_registration:unknown:not_published" in unknown.deadlines
    assert missing_entry.entry_url == []
