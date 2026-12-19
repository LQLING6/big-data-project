from __future__ import annotations

import re

from bs4 import BeautifulSoup


def csrf_from_form(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "页面里没有找到 csrf_token"
    return match.group(1)


def csrf_from_meta(html: str) -> str:
    match = re.search(r'<meta name="csrf-token" content="([^"]+)">', html)
    assert match, "页面里没有找到 csrf-token meta"
    return match.group(1)


def login_with_csrf(client, username: str, password: str):
    page = client.get("/login")
    token = csrf_from_form(page.get_data(as_text=True))
    response = client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": token},
    )
    assert response.status_code == 302


def test_csrf_rejects_missing_token_and_accepts_form_token(app_factory):
    app = app_factory(CSRF_ENABLED=True, RATE_LIMIT_ENABLED=False)
    client = app.test_client()
    page = client.get("/login")
    token = csrf_from_form(page.get_data(as_text=True))

    missing = client.post(
        "/login", data={"username": "student", "password": "student123"}
    )
    assert missing.status_code == 400

    accepted = client.post(
        "/login",
        data={
            "username": "student",
            "password": "student123",
            "csrf_token": token,
        },
    )
    assert accepted.status_code == 302


def test_csrf_admin_json_uses_header(app_factory):
    app = app_factory(CSRF_ENABLED=True, RATE_LIMIT_ENABLED=False)
    client = app.test_client()
    login_with_csrf(client, "admin", "admin123")
    admin_page = client.get("/admin").get_data(as_text=True)
    token = csrf_from_meta(admin_page)

    no_header = client.post("/admin/crawl/start", json={"source_ids": []})
    assert no_header.status_code == 400
    assert "CSRF" in no_header.get_json()["error"]

    with_header = client.post(
        "/admin/crawl/start",
        json={"source_ids": []},
        headers={"X-CSRFToken": token},
    )
    assert with_header.status_code == 400
    assert "至少选择一个来源" in with_header.get_json()["error"]


def test_all_post_forms_include_csrf_token(app_factory):
    app = app_factory(CSRF_ENABLED=True, RATE_LIMIT_ENABLED=False)
    public = app.test_client()
    for path in ["/login", "/register"]:
        html = public.get(path).get_data(as_text=True)
        soup = BeautifulSoup(html, "html.parser")
        for form in soup.find_all("form"):
            if (form.get("method") or "").lower() != "post":
                continue
            token = form.find("input", attrs={"name": "csrf_token"})
            assert token is not None and token.get("value"), f"{path} 的 POST 表单缺少 CSRF token"

    student = app.test_client()
    login_with_csrf(student, "student", "student123")
    for path in [
        "/",
        "/competitions",
        "/competitions/1",
        "/profile",
        "/recommendations",
        "/notifications",
    ]:
        html = student.get(path).get_data(as_text=True)
        soup = BeautifulSoup(html, "html.parser")
        for form in soup.find_all("form", method=lambda value: value and value.lower() == "post"):
            token = form.find("input", attrs={"name": "csrf_token"})
            assert token is not None and token.get("value"), f"{path} 的 POST 表单缺少 CSRF token"

    admin = app.test_client()
    login_with_csrf(admin, "admin", "admin123")
    admin_html = admin.get("/admin").get_data(as_text=True)
    soup = BeautifulSoup(admin_html, "html.parser")
    for form in soup.find_all("form", method=lambda value: value and value.lower() == "post"):
        token = form.find("input", attrs={"name": "csrf_token"})
        assert token is not None and token.get("value"), "/admin 的 POST 表单缺少 CSRF token"


def test_security_headers_on_html_and_api(app_factory):
    app = app_factory()
    client = app.test_client()
    for path in ["/", "/login", "/admin"]:
        response = client.get(path)
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert "default-src 'self'" in response.headers["Content-Security-Policy"]
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "no-store" in response.headers["Cache-Control"]


def test_login_rate_limit_after_failed_attempts(app_factory):
    app = app_factory(
        RATE_LIMIT_ENABLED=True,
        CSRF_ENABLED=False,
        LOGIN_MAX_ATTEMPTS=2,
        LOGIN_IP_MAX_ATTEMPTS=10,
    )
    client = app.test_client()
    for _ in range(2):
        response = client.post(
            "/login", data={"username": "student", "password": "wrong"}
        )
        assert response.status_code == 200
    blocked = client.post(
        "/login", data={"username": "student", "password": "student123"}
    )
    assert blocked.status_code == 429


def test_ai_generate_rate_limit(app_factory):
    app = app_factory(
        RATE_LIMIT_ENABLED=True,
        CSRF_ENABLED=False,
        AI_GENERATE_MAX_ATTEMPTS=1,
    )
    client = app.test_client()
    response = client.post(
        "/login", data={"username": "student", "password": "student123"}
    )
    assert response.status_code == 302
    first = client.post("/recommendations/generate")
    assert first.status_code == 302
    blocked = client.post("/recommendations/generate")
    assert blocked.status_code == 429


def test_admin_crawl_rate_limit(app_factory):
    app = app_factory(
        RATE_LIMIT_ENABLED=True,
        CSRF_ENABLED=False,
        CRAWL_MAX_ATTEMPTS=1,
    )
    client = app.test_client()
    response = client.post(
        "/login", data={"username": "admin", "password": "admin123"}
    )
    assert response.status_code == 302
    first = client.post(
        "/admin/crawl/start", json={"source_ids": ["not-exists"]}
    )
    assert first.status_code == 400
    blocked = client.post(
        "/admin/crawl/start", json={"source_ids": ["not-exists"]}
    )
    assert blocked.status_code == 429
    assert "频繁" in blocked.get_json()["error"]
