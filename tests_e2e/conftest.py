from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _log_tail(log_path: Path, limit: int = 4000) -> str:
    if not log_path.exists():
        return "<no server log>"
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return text[-limit:] or "<empty server log>"


def _wait_for_server(base_url: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Flask E2E server exited early with code {process.returncode}.\n"
                f"{_log_tail(log_path)}"
            )
        try:
            with urllib.request.urlopen(f"{base_url}/", timeout=1.5) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Flask E2E server did not become ready in 30 seconds.\n{_log_tail(log_path)}")


@pytest.fixture(scope="session")
def live_server(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("campuscomp-e2e")
    database_path = data_dir / "e2e.db"
    log_path = data_dir / "server.log"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env.update(
        {
            "HOST": "127.0.0.1",
            "PORT": str(port),
            "DATABASE_PATH": str(database_path),
            "SOURCES_PATH": str(PROJECT_ROOT / "sources.json"),
            "SECRET_KEY": "e2e-only-secret-key-not-for-production",
            "DEMO_MODE": "true",
            "SEED_DEMO": "true",
            "AUTO_CRAWL_ENABLED": "false",
            "AI_ENABLED": "false",
            "AI_API_KEY": "",
            "RATE_LIMIT_ENABLED": "false",
            "CSRF_ENABLED": "true",
            "PYTHONUNBUFFERED": "1",
        }
    )

    log_file = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_for_server(base_url, process, log_path)
        yield base_url
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        log_file.close()


@pytest.fixture(scope="session")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch(headless=True)
        except sync_api.Error as exc:
            pytest.fail(
                "Chromium 启动失败。请先运行 `python -m playwright install chromium`。"
                f"\n原始错误：{exc}"
            )
        try:
            yield chromium
        finally:
            chromium.close()
