from __future__ import annotations

import itertools
import sqlite3
from pathlib import Path

import pytest

from campuscomp import create_app


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app_factory(tmp_path):
    counter = itertools.count(1)

    def factory(**overrides):
        config = {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE_PATH": str(tmp_path / f"test-{next(counter)}.db"),
            "SOURCES_PATH": str(PROJECT_ROOT / "sources.json"),
            "SEED_DEMO": True,
            "DEMO_MODE": True,
            "AI_ENABLED": False,
            "AI_API_KEY": "",
            "CSRF_ENABLED": False,
            "RATE_LIMIT_ENABLED": False,
        }
        config.update(overrides)
        return create_app(config)

    return factory


@pytest.fixture
def app(app_factory):
    return app_factory()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username: str, password: str):
    response = client.post(
        "/login",
        data={"username": username, "password": password},
    )
    assert response.status_code == 302
    return response


@pytest.fixture
def student_client(app):
    test_client = app.test_client()
    login(test_client, "student", "student123")
    return test_client


@pytest.fixture
def admin_client(app):
    test_client = app.test_client()
    login(test_client, "admin", "admin123")
    return test_client


def db_connection(app) -> sqlite3.Connection:
    connection = sqlite3.connect(app.config["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection
