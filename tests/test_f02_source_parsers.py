from __future__ import annotations

from pathlib import Path

from campuscomp.services import parsers
from campuscomp.services.parsers import PARSERS, crawl_jingsaitongzhi
from campuscomp.services.sources import enabled_sources, load_source_config


PROJECT_ROOT = Path(__file__).resolve().parents[1]

LIST_HTML = """
<html><body>
<a href="/notices/a">算法大赛</a>
<a href="/notices/a">2027全国大学生算法大赛报名通知</a>
<a href="/notices/b">2027软件设计大赛考试内容</a>
<a href="/notices/c">2027算法大赛获奖结果</a>
<a href="/api/tournaments/list">公开 API</a>
</body></html>
"""

DETAIL_HTML = """
<html><head>
<meta name="description" content="2027全国大学生算法大赛报名通知摘要">
</head><body>
<article class="notice-article">
  <h1>2027全国大学生算法大赛报名通知</h1>
  <div class="rich-content">报名时间：2027年3月1日-3月20日。主办单位：测试组委会。<a href="https://reg.example/apply">报名入口</a></div>
</article>
<a href="https://official.example/notice">查看原文</a>
</body></html>
"""


class FakeFetcher:
    def __init__(self, source, config):
        self.source = source
        self.config = config

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def get_html(self, url):
        if url.rstrip("/") == "https://jingsaitongzhi.com/notices":
            return LIST_HTML
        if url == "https://jingsaitongzhi.com/notices/a":
            return DETAIL_HTML
        raise AssertionError(f"unexpected fetch: {url}")


def test_parser_registry_contains_all_configured_parsers():
    assert {"generic", "jingsaitongzhi", "w52jingsai", "x172xiaoyuan", "daxueshengjingsai"} <= set(PARSERS)


def test_jingsaitongzhi_parser_uses_title_filter_url_dedupe_and_detail_fields(monkeypatch):
    monkeypatch.setattr(parsers, "PoliteFetcher", FakeFetcher)
    source = {
        "id": "jingsaitongzhi",
        "name": "竞赛通知网",
        "list_url": "https://jingsaitongzhi.com/notices",
        "max_items": 10,
    }
    messages = []
    result = crawl_jingsaitongzhi(source, {}, set(), lambda level, message: messages.append((level, message)))

    assert result.listed_count == 3
    assert result.excluded_count == 1
    assert len(result.items) == 1
    item = result.items[0]
    assert item["detail_url"] == "https://jingsaitongzhi.com/notices/a"
    assert item["title"] == "2027全国大学生算法大赛报名通知"
    assert item["official_url"] == "https://official.example/notice"
    assert item["summary"] == "2027全国大学生算法大赛报名通知摘要"
    assert any("标题不符合" in message for _level, message in messages)
    assert any("非报名通知" in message for _level, message in messages)


def test_w52_parser_is_configured_but_disabled_until_permission():
    config = {
        "BASE_DIR": str(PROJECT_ROOT),
        "SOURCES_PATH": str(PROJECT_ROOT / "sources.json"),
    }
    data = load_source_config(config)
    w52 = next(source for source in data["sources"] if source["id"] == "w52jingsai")
    assert w52["enabled"] is False
    assert w52["requires_permission"] is True
    assert "w52jingsai" not in [source["id"] for source in enabled_sources(config)]
    assert "w52jingsai" in PARSERS
