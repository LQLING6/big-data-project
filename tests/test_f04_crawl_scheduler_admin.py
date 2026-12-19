from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from campuscomp.services.crawler import start_crawl


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def login(client, username="admin", password="admin123"):
    response = client.post("/login", data={"username": username, "password": password})
    assert response.status_code == 302


def wait_run(client, run_id: int) -> dict:
    for _ in range(200):
        response = client.get(f"/admin/crawl/status/{run_id}")
        data = response.get_json()
        if data["status"] != "running":
            return data
        time.sleep(0.02)
    raise AssertionError("爬虫运行未结束")


def test_requires_permission_source_cannot_start_crawl(app_factory, tmp_path):
    source_file = tmp_path / "sources.json"
    source_file.write_text(json.dumps({
        "sources": [{
            "id": "permission-source",
            "name": "需授权来源",
            "kind": "http",
            "parser": "generic",
            "enabled": True,
            "requires_permission": True,
            "list_url": "https://notices.example/list",
            "base_url": "https://notices.example",
            "request_interval_seconds": 0,
            "respect_robots": False,
            "max_items": 5,
        }],
    }, ensure_ascii=False), encoding="utf-8")
    app = app_factory(SOURCES_PATH=str(source_file))
    with pytest.raises(ValueError, match="需要站点授权"):
        start_crawl(app, ["permission-source"])


def test_disabled_source_is_rejected_by_admin_api(app_factory):
    app = app_factory()
    client = app.test_client()
    login(client)
    response = client.post("/admin/crawl/start", json={"source_ids": ["w52jingsai"]})
    assert response.status_code == 400
    assert "不存在或未启用" in response.get_json()["error"]


def test_manual_fixture_crawl_records_run_logs_and_status(app_factory):
    app = app_factory()
    client = app.test_client()
    login(client)
    started = client.post("/admin/crawl/start", json={"source_ids": ["campus-demo"]})
    assert started.status_code == 202
    data = wait_run(client, started.get_json()["run_id"])
    assert data["status"] == "completed"
    assert data["new_count"] == 3
    assert data["trigger"] == "manual"
    assert data["finished_at"]
    assert data["logs"]

    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    try:
        run = connection.execute(
            "SELECT * FROM crawl_run WHERE id = ?", (data["id"],)
        ).fetchone()
        logs = connection.execute(
            "SELECT * FROM crawl_log WHERE run_id = ?", (data["id"],)
        ).fetchall()
        items = connection.execute(
            "SELECT * FROM crawl_item WHERE run_id = ?", (data["id"],)
        ).fetchall()
        assert run["trigger"] == "manual"
        assert run["new_count"] == 3
        assert len(logs) >= 3
        assert len(items) == 3
    finally:
        connection.close()
