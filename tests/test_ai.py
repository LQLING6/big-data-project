from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

from campuscomp.services import ai_recommender


def login(client, username, password):
    response = client.post(
        "/login", data={"username": username, "password": password}
    )
    assert response.status_code == 302


class FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def test_ai_openai_compatible_call_validates_ids_and_caches(app_factory, monkeypatch):
    app = app_factory(
        AI_ENABLED=True,
        AI_API_KEY="test-key",
        AI_BASE_URL="https://api.deepseek.com/v1",
        AI_MODEL="deepseek-chat",
    )
    captured = {}
    encoded_content = json.dumps({
        "summary": "根据你的计算机背景和人工智能兴趣生成。",
        "recommendations": [
            {
                "competition_id": 1,
                "match_score": 91,
                "reason": "你的专业和 Python 技能与赛事方向相关。",
            },
            {
                "competition_id": 99999,
                "match_score": 99,
                "reason": "这个 id 不在数据库中，应被过滤。",
            },
        ],
    }, ensure_ascii=False)

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = json
        return FakeResponse({
            "choices": [{"message": {"content": encoded_content}}]
        })

    monkeypatch.setattr(ai_recommender.requests, "post", fake_post)

    with app.test_client() as test_client:
        login(test_client, "student", "student123")
        response = test_client.post("/recommendations/generate", follow_redirects=True)
        text = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "DeepSeek" in text
        assert "deepseek-chat" in text
        assert "AI 结果已缓存" in text
        assert "你的专业和 Python 技能与赛事方向相关" in text
        assert "这个 id 不在数据库中" not in text

    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    prompt = "\n".join(
        message["content"] for message in captured["body"]["messages"]
    )
    assert "计算机科学与技术" in prompt
    assert "人工智能" in prompt
    assert "全国大学生人工智能应用创新赛（2027）" in prompt
    assert "大学生英语演讲比赛（往期示例）" not in prompt  # 已截止赛事不进入推荐池
    assert '"is_demo": true' in prompt
    assert "校级数学建模三等奖" in prompt
    assert "保研加分" in prompt
    assert "组队参赛" in prompt
    assert "不要编造学生没有的经历、证书或获奖" in prompt
    assert "不得编造日期" in prompt
    assert "student123" not in prompt

    with closing(sqlite3.connect(app.config["DATABASE_PATH"])) as connection:
        connection.row_factory = sqlite3.Row
        cache = connection.execute(
            "SELECT provider, model, result_json FROM recommendation_cache WHERE user_id = 2"
        ).fetchone()
        assert cache["provider"] == "deepseek"
        assert cache["model"] == "deepseek-chat"
        result = json.loads(cache["result_json"])
        assert len(result["recommendations"]) == 1
        assert result["recommendations"][0]["competition_id"] == 1


def test_ai_failure_shows_actionable_fallback_and_does_not_retry_401(
    app_factory, monkeypatch
):
    app = app_factory(
        AI_ENABLED=True,
        AI_API_KEY="not-a-valid-key",
        AI_BASE_URL="https://api.deepseek.com/v1",
        AI_MODEL="deepseek-chat",
    )
    calls = {"count": 0}

    def fake_post(url, headers, json, timeout):
        calls["count"] += 1
        return FakeResponse({"error": "invalid api key"}, status_code=401)

    monkeypatch.setattr(ai_recommender.requests, "post", fake_post)
    with app.test_client() as test_client:
        login(test_client, "student", "student123")
        response = test_client.post("/recommendations/generate", follow_redirects=True)
        text = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "AI 接口暂时不可用" in text
        assert "HTTP 401" in text
        assert "API Key 无效" in text
        assert "当前未配置可用的 AI 接口" not in text
        assert "本地规则结果已缓存" in text
    assert calls["count"] == 1


def test_ai_non_object_json_falls_back_instead_of_500(app_factory, monkeypatch):
    app = app_factory(
        AI_ENABLED=True,
        AI_API_KEY="test-key",
        AI_BASE_URL="https://api.deepseek.com/v1",
        AI_MODEL="deepseek-chat",
    )
    calls = {"count": 0}

    def fake_post(url, headers, json, timeout):
        calls["count"] += 1
        return FakeResponse({
            "choices": [{"message": {"content": "[]"}}]
        })

    monkeypatch.setattr(ai_recommender.requests, "post", fake_post)
    with app.test_client() as test_client:
        login(test_client, "student", "student123")
        response = test_client.post("/recommendations/generate", follow_redirects=True)
        text = response.get_data(as_text=True)
        assert response.status_code == 200
        assert "AI 接口暂时不可用" in text
        assert "输出校验或解析失败" in text
        assert "本地规则结果已缓存" in text
    # JSON mode 输出不是对象时，会再用普通模式尝试一次。
    assert calls["count"] == 2


def test_normalize_recommendations_rejects_bool_and_non_finite_scores():
    import pytest

    payload = {
        "summary": "测试",
        "recommendations": [
            {"competition_id": 1, "match_score": True, "reason": "布尔值不应变成 100 分"},
            {"competition_id": 2, "match_score": float("inf"), "reason": "无穷大"},
            {"competition_id": 3, "match_score": "88", "reason": "正常理由"},
        ],
    }
    result = ai_recommender._normalize_recommendations(
        payload, {1, 2, 3}, "deepseek", "deepseek-chat"
    )
    assert [item["competition_id"] for item in result["recommendations"]] == [3]
    assert result["recommendations"][0]["match_score"] == 88


def test_recommendation_pool_prioritizes_active_real_events():
    profile = {
        "grade": "大二", "major": "计算机科学与技术",
        "skills": ["Python"], "interest_tracks": ["计算机"],
    }
    competitions = [
        {"id": 1, "title": "真实未截止 A", "registration_deadline": "2026-12-31", "is_demo": 0},
        {"id": 2, "title": "真实未截止 B", "registration_deadline": None, "is_demo": 0},
        {"id": 3, "title": "真实已截止", "registration_deadline": "2026-12-01", "is_demo": 0},
        {"id": 4, "title": "演示未截止", "registration_deadline": "2026-12-31", "is_demo": 1},
        {"id": 5, "title": "演示已截止", "registration_deadline": "2026-12-01", "is_demo": 1},
    ]
    selected, meta = ai_recommender.recommendation_pool(
        competitions, profile, now=datetime(2026, 12, 19, 12, 0), limit=10, min_real=2
    )
    assert [item["id"] for item in selected] == [1, 2]
    assert meta["mode"] == "real"
    assert meta["candidate_count"] == 2

    selected, meta = ai_recommender.recommendation_pool(
        competitions[:1] + competitions[3:],
        profile,
        now=datetime(2026, 12, 19, 12, 0),
        limit=10,
        min_real=2,
    )
    assert [item["id"] for item in selected] == [1, 4]
    assert meta["mode"] == "mixed"

    demo_only, meta = ai_recommender.recommendation_pool(
        competitions[3:], profile, now=datetime(2026, 12, 19, 12, 0), limit=10, min_real=2
    )
    assert [item["id"] for item in demo_only] == [4]
    assert meta["mode"] == "demo"


def test_cache_fingerprint_includes_ai_config_and_ttl():
    competitions = [
        {"id": 1, "title": "赛事", "registration_deadline": "2026-12-31", "is_demo": 0}
    ]
    config_a = {
        "AI_ENABLED": True,
        "AI_API_KEY": "key-a",
        "AI_BASE_URL": "https://api.deepseek.com/v1",
        "AI_MODEL": "deepseek-chat",
        "AI_USE_JSON_MODE": True,
        "AI_CACHE_TTL_HOURS": 24,
    }
    config_b = {**config_a, "AI_API_KEY": "key-b"}
    config_c = {**config_a, "AI_MODEL": "deepseek-reasoner"}
    assert ai_recommender.catalog_hash(competitions, config_a) != ai_recommender.catalog_hash(
        competitions, config_b
    )
    assert ai_recommender.catalog_hash(competitions, config_a) != ai_recommender.catalog_hash(
        competitions, config_c
    )
    cache = {
        "result": {"recommendations": []},
        "profile_hash": "p",
        "catalog_hash": "c",
        "created_at": "2026-12-18T00:00:00",
    }
    kwargs = {
        "profile_fingerprint": "p",
        "catalog_fingerprint": "c",
        "config": {**config_a, "AI_CACHE_TTL_HOURS": 12},
        "now": datetime(2026, 12, 19, 0, 0),
    }
    assert not ai_recommender.cache_is_usable(cache, **kwargs)
    kwargs["config"] = {**config_a, "AI_CACHE_TTL_HOURS": 48}
    assert ai_recommender.cache_is_usable(cache, **kwargs)
