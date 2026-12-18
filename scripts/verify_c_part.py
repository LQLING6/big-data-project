"""Run an offline end-to-end verification of the C-part source and review flow."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.path.insert(0, str(BACKEND))

    with tempfile.TemporaryDirectory(prefix="campuscomp-c-verify-", ignore_cleanup_errors=True) as temporary:
        database_path = Path(temporary, "verify.db").as_posix()
        os.environ["DATABASE_URL"] = f"sqlite:///{database_path}"
        os.environ["DEMO_MODE"] = "true"
        os.environ["PYTHONUTF8"] = "1"

        from fastapi.testclient import TestClient

        from app.crawlers.normalized import NormalizedNotice
        from app.crawlers.source_run import evaluate_source_access, source_readiness_report
        from app.db import Base, SessionLocal, engine
        from app.main import app
        from app.models import Source
        from app.seed import DEMO_CREDENTIALS, seed_demo
        from app.services.extraction_evaluation import evaluate_extraction_file
        from app.services.normalized_ingestion import ingest_normalized_notice
        from app.services.review_records import list_review_records

        Base.metadata.create_all(engine)
        seed_demo(SessionLocal)

        notice_path = ROOT / "docs" / "sources" / "examples" / "demo-pending-review.json"
        notice = NormalizedNotice.model_validate_json(notice_path.read_text(encoding="utf-8-sig"))
        with SessionLocal.begin() as db:
            source = Source(
                name=notice.organizer,
                base_url="https://demo-official.example",
                is_demo=False,
                network_enabled=False,
                policy_status="pending",
            )
            db.add(source)
            db.flush()
            staged = ingest_normalized_notice(db, source, notice)
            review = next(
                item for item in list_review_records(db, status="pending")
                if item["competition_id"] == staged.competition.id
            )
            competition_id = staged.competition.id
            review_id = review["review_id"]

        with TestClient(app) as client:
            public_before = client.get("/api/v1/competitions").json()
            hidden_before_approval = all(item["id"] != competition_id for item in public_before)

            admin_login = client.post("/api/v1/auth/login", json={
                "username": "admin",
                "password": DEMO_CREDENTIALS["admin"],
            })
            admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
            pending = client.get("/api/v1/admin/reviews", headers=admin_headers).json()
            detail = client.get(f"/api/v1/admin/reviews/{review_id}", headers=admin_headers).json()
            changed_fields = [item["field"] for item in detail["field_comparison"] if item["changed"]]

            student_login = client.post("/api/v1/auth/login", json={
                "username": "student",
                "password": DEMO_CREDENTIALS["student"],
            })
            student_headers = {"Authorization": f"Bearer {student_login.json()['access_token']}"}
            student_admin_status = client.get("/api/v1/admin/reviews", headers=student_headers).status_code

            approval = client.post(
                f"/api/v1/admin/reviews/{review_id}/approve",
                headers=admin_headers,
                json={"reason": "离线一键验证：已核对演示通知和原文证据"},
            )
            public_after = client.get(f"/api/v1/competitions/{competition_id}")
            public_item = public_after.json() if public_after.status_code == 200 else {}

        readiness = source_readiness_report(ROOT / "docs" / "sources" / "registry.csv")
        pending_gate = evaluate_source_access(SimpleNamespace(
            is_demo=False,
            policy_status="pending",
            network_enabled=True,
        ))
        trial = evaluate_extraction_file(BACKEND / "app" / "fixtures" / "extraction_trial.json")

        checks = {
            "C1_no_allowed_source": readiness["status"] == "blocked_no_allowed_source",
            "C2_three_deadlines_staged": len(staged.calendar_entry_ids) == 2 and len(notice.deadlines) == 3,
            "C3_pending_gate_closed": pending_gate.allowed is False,
            "C4_pending_record_listed": any(item["review_id"] == review_id for item in pending),
            "C4_pending_hidden_publicly": hidden_before_approval,
            "C4_student_forbidden": student_admin_status == 403,
            "C4_approval_published": approval.status_code == 200 and public_after.status_code == 200,
            "C4_version_visible": public_item.get("version") == 1 and public_item.get("review_status") == "approved",
            "C5_trial_not_formal": trial["mode"] == "trial" and trial["formal_threshold_met"] is False,
        }
        passed = all(checks.values())
        report = {
            "network_requests": 0,
            "temporary_database": True,
            "passed": passed,
            "checks": checks,
            "C1_source_readiness": {
                "status": readiness["status"],
                "counts": readiness["counts"],
                "offline_sample_count": readiness["offline_validation"]["sample_count"],
            },
            "C3_source_gate": {
                "pending_allowed": pending_gate.allowed,
                "reason_code": pending_gate.reason_code,
            },
            "C2_C4_review_flow": {
                "review_id": review_id,
                "competition_id": competition_id,
                "comparison_changed_fields": changed_fields,
                "student_admin_status": student_admin_status,
                "approval_status": approval.status_code,
                "published_version": public_item.get("version"),
                "published_evidence_quote": public_item.get("evidence", {}).get("fields", {}).get("title", {}).get("quote"),
            },
            "C5_trial": {
                "mode": trial["mode"],
                "status": trial["status"],
                "sample_count": trial["sample_count"],
                "missing_formal_sample_count": trial["missing_formal_sample_count"],
                "accuracy": trial["metrics"]["overall"]["accuracy"],
                "recall": trial["metrics"]["overall"]["recall"],
            },
        }
        engine.dispose()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
