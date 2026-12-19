from __future__ import annotations

from campuscomp.services.cleaning import clean_competition_item, is_informational_title
from campuscomp.services.crawler import _merge_existing_fields
from campuscomp.services.data_quality import competition_quality_summary


def test_informational_titles_cover_guides_exams_and_calls():
    assert is_informational_title("2027大学生算法大赛报名指南")
    assert is_informational_title("2027软件设计大赛考试内容")
    assert is_informational_title("2027校园作品征集通知")
    assert not is_informational_title("2027全国大学生算法大赛报名通知")


def test_cleaning_extracts_organizer_and_deadline_from_available_text():
    cleaned = clean_competition_item(
        {
            "title": "2027全国大学生算法大赛报名通知",
            "summary": "报名时间：即日起至2027年3月20日",
            "detail_content": "本次大赛由中国算法教育协会主办。",
            "detail_url": "https://example.test/notice/1",
            "source_url": "https://example.test/notices",
        },
        {"name": "测试来源", "base_url": "https://example.test", "list_url": "https://example.test/notices"},
    )
    assert cleaned["registration_deadline"] == "2027-03-20"
    assert cleaned["organizer"] == "中国算法教育协会"


def test_existing_field_merge_keeps_content_and_entry_when_new_value_empty():
    existing = {
        "title": "2027算法大赛",
        "organizer": "测试主办方",
        "category": "人工智能",
        "summary": "旧摘要",
        "registration_start": "2027-01-01",
        "registration_deadline": "2027-03-01",
        "registration_url": "https://example.test/register",
        "event_start": None,
        "event_end": None,
        "official_url": "https://example.test/official",
        "detail_content": "旧详情正文",
        "source_name": "旧来源",
        "source_url": "https://example.test/list",
        "published_at": "2027-01-01",
        "tags": '["人工智能"]',
    }
    cleaned = {
        "title": "2027算法大赛",
        "organizer": "来源页面未注明",
        "category": "其他",
        "summary": "更新后的摘要",
        "registration_start": "",
        "registration_deadline": "2027-03-15",
        "registration_url": "",
        "event_start": None,
        "event_end": None,
        "official_url": "",
        "detail_content": "",
        "source_name": "新来源",
        "source_url": "",
        "published_at": "",
        "tags_json": "[]",
    }
    merged = _merge_existing_fields(existing, cleaned)
    assert merged["summary"] == "更新后的摘要"
    assert merged["registration_deadline"] == "2027-03-15"
    assert "registration_url" not in merged
    assert "detail_content" not in merged
    assert "official_url" not in merged


def test_quality_summary_matches_missing_and_entry_counts():
    competitions = [
        {
            "title": "正常赛事", "organizer": "测试主办方", "is_demo": 0,
            "registration_deadline": "2027-03-01", "detail_content": "正文",
            "registration_url": "https://example.test/register",
        },
        {
            "title": "缺失赛事", "organizer": "来源页面未注明", "is_demo": 0,
            "registration_deadline": "", "detail_content": "",
            "registration_url": "",
        },
        {
            "title": "演示赛事", "organizer": "演示", "is_demo": 1,
            "registration_deadline": "2027-03-01", "detail_content": "正文",
            "registration_url": "",
        },
    ]
    summary = competition_quality_summary(competitions)
    assert summary["real_total"] == 2
    assert summary["demo_total"] == 1
    assert summary["missing_deadline"] == 1
    assert summary["missing_organizer"] == 1
    assert summary["missing_detail"] == 1
    assert summary["direct_entry"] == 1
