from __future__ import annotations

import re

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect


def _login(page, base_url: str, username: str, password: str, expected_url: re.Pattern) -> None:
    if "/login" not in page.url:
        page.goto(f"{base_url}/login", wait_until="domcontentloaded")
    page.locator("#login-username").fill(username)
    page.locator("#login-password").fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    expect(page).to_have_url(expected_url)


def test_admin_fixture_crawl_and_student_learning_flow(browser, live_server: str) -> None:
    admin_context = browser.new_context(viewport={"width": 1440, "height": 1000})
    admin_page = admin_context.new_page()
    try:
        admin_page.goto(f"{live_server}/admin", wait_until="domcontentloaded")
        expect(admin_page).to_have_url(re.compile(r"/login\?next=/admin"))
        _login(admin_page, live_server, "admin", "admin123", re.compile(r"/admin$"))
        expect(admin_page.get_by_role("heading", name="来源与采集", exact=True)).to_be_visible()

        enabled_checkboxes = admin_page.locator(".source-checkbox:not([disabled])")
        for index in range(enabled_checkboxes.count()):
            enabled_checkboxes.nth(index).uncheck()
        campus_demo = admin_page.get_by_role(
            "checkbox", name="选择来源 校园竞赛通知（本地教学样例）", exact=True
        )
        campus_demo.check()
        expect(campus_demo).to_be_checked()

        admin_page.get_by_role("button", name="手动启动爬虫", exact=True).click()
        expect(admin_page.locator("#crawl-status-badge")).to_have_text("已完成", timeout=45000)
        expect(admin_page.locator("#crawl-progress")).to_contain_text("已结束", timeout=15000)
        expect(admin_page.locator("#log-terminal")).to_contain_text(
            "来源完成：校园竞赛通知（本地教学样例）",
            timeout=15000,
        )
        expect(admin_page.locator("#crawl-error")).to_be_hidden()
    finally:
        admin_context.close()

    student_context = browser.new_context(viewport={"width": 1440, "height": 1000})
    student_page = student_context.new_page()
    try:
        _login(student_page, live_server, "student", "student123", re.compile(r"/$"))

        student_page.goto(f"{live_server}/recommendations", wait_until="domcontentloaded")
        expect(
            student_page.get_by_role("heading", name="AI 个性化赛事推荐", exact=True)
        ).to_be_visible()
        student_page.locator("#generate-form button[type='submit']").click()
        expect(student_page.get_by_text("本地规则结果已缓存", exact=False)).to_be_visible(
            timeout=20000
        )
        expect(student_page.locator("main article.card").first).to_be_visible()

        student_page.goto(f"{live_server}/competitions", wait_until="domcontentloaded")
        expect(student_page.get_by_role("heading", name="赛事广场", exact=True)).to_be_visible()
        detail_link = student_page.locator("main article.card h3 a").first
        expect(detail_link).to_be_visible()
        detail_link.click()
        expect(student_page).to_have_url(re.compile(r"/competitions/\d+$"))

        subscribe_button = student_page.get_by_role("button", name="订阅截止提醒", exact=True)
        expect(subscribe_button).to_be_visible()
        subscribe_button.click()
        expect(
            student_page.get_by_role("button", name="取消订阅", exact=True)
        ).to_be_visible(timeout=10000)

        student_page.goto(f"{live_server}/notifications", wait_until="domcontentloaded")
        expect(student_page.get_by_role("heading", name="通知中心", exact=True)).to_be_visible()
    finally:
        student_context.close()

