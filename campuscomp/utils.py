"""通用文本、日期和 URL 工具。"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from urllib.parse import urlsplit


_ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_DATE_VALUE = re.compile(
    r"^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?"
    r"(?:[ T](\d{1,2})[:：时](\d{1,2})?)?"
)


def now_local() -> datetime:
    return datetime.now()


def now_iso() -> str:
    return now_local().isoformat(timespec="seconds")


def clean_text(value, *, fallback: str = "") -> str:
    if value is None:
        return fallback
    text = str(value).replace("\xa0", " ").replace("\u3000", " ")
    text = _ZERO_WIDTH.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or fallback


def clean_multiline_text(value, *, limit: int | None = None) -> str:
    """清理多行正文：保留段落换行，去掉空行和相邻重复行。"""
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for raw_line in text.split("\n"):
        line = clean_text(raw_line)
        if not line:
            continue
        if lines and line == lines[-1]:
            continue
        lines.append(line)
    result = "\n".join(lines)
    if limit and len(result) > limit:
        result = result[: limit - 1].rstrip() + "…"
    return result


def json_list(value) -> list[str]:
    """把数据库中的 JSON 数组或用户输入的逗号分隔文本统一成去重列表。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        text = str(value).strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                loaded = json.loads(text)
                raw_items = loaded if isinstance(loaded, list) else []
            except json.JSONDecodeError:
                raw_items = re.split(r"[,，、;；\n]", text)
        else:
            raw_items = re.split(r"[,，、;；\n]", text)
    result: list[str] = []
    for item in raw_items:
        cleaned = clean_text(item)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def dump_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def parse_datetime_value(value) -> datetime | None:
    """解析入库后的日期/日期时间字符串，用于展示和计算剩余天数。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value).strip()
    if not text:
        return None
    # 兼容 "2027-03-10T23:59:00+08:00" 和 "2027-03-10 23:59"。
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError:
        pass
    match = _DATE_VALUE.match(text)
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    try:
        return datetime(
            int(year), int(month), int(day),
            int(hour or 0), min(int(minute or 0), 59),
        )
    except ValueError:
        return None


def effective_deadline(value) -> datetime | None:
    """报名截止的有效时刻。

    数据库里可能只存了日期，或部分接口把“当天截止”存成 00:00。对用户来说，
    最后一天仍可报名，因此把纯日期 / 00:00 统一视为当天 23:59；明确的
    其他时间（例如 18:00、23:59）保持不变。
    """
    parsed = parse_datetime_value(value)
    if parsed is None:
        return None
    if parsed.hour == 0 and parsed.minute == 0:
        return parsed.replace(hour=23, minute=59)
    return parsed


def format_datetime(value, *, with_time: bool = True) -> str:
    if not value:
        return "时间待定"
    parsed = parse_datetime_value(value)
    if parsed is None:
        return str(value)
    if (
        with_time
        and (" " in str(value) or "T" in str(value))
        and (parsed.hour or parsed.minute)
    ):
        return f"{parsed.year}年{parsed.month}月{parsed.day}日 {parsed:%H:%M}"
    return f"{parsed.year}年{parsed.month}月{parsed.day}日"


def format_short_datetime(value) -> str:
    parsed = parse_datetime_value(value)
    if parsed is None:
        return "—"
    if parsed.hour == 0 and parsed.minute == 0:
        return parsed.strftime("%Y-%m-%d")
    return parsed.strftime("%Y-%m-%d %H:%M")


def deadline_state(competition: dict, now: datetime | None = None) -> dict:
    """给模板提供统一的报名状态，避免页面重复计算日期。"""
    now = now or now_local()
    deadline = effective_deadline(competition.get("registration_deadline"))
    start = parse_datetime_value(competition.get("registration_start"))
    if deadline is None:
        return {"tone": "neutral", "label": "时间待定", "days": None}
    if deadline < now:
        return {"tone": "closed", "label": "已截止", "days": None}
    if start is not None and start > now:
        return {
            "tone": "soon",
            "label": "即将开始",
            "days": (deadline - now).days,
        }
    days = (deadline - now).total_seconds() / 86400
    if days <= 7:
        return {
            "tone": "closing",
            "label": "即将截止",
            "days": max(0, int(days)),
        }
    return {
        "tone": "open",
        "label": "报名中",
        "days": max(0, int(days)),
    }


def is_linkable_url(value) -> bool:
    if not value:
        return False
    return str(value).startswith(("http://", "https://", "/"))


def safe_next_url(value, default: str = "/") -> str:
    """只允许站内相对地址，避免登录后的开放重定向。"""
    if not value:
        return default
    if "\\" in value or "\r" in value or "\n" in value:
        return default
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return default
    if not value.startswith("/") or value.startswith("//"):
        return default
    return value


def local_today() -> date:
    return now_local().date()
