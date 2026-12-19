"""读取 sources.json 来源配置。"""
from __future__ import annotations

import json
from pathlib import Path

from ..db import resolve_config_path


class SourceConfigError(ValueError):
    pass


def source_config_path(config) -> Path:
    return resolve_config_path(config["SOURCES_PATH"], config["BASE_DIR"])


def load_source_config(config) -> dict:
    path = source_config_path(config)
    if not path.exists():
        raise SourceConfigError(f"未找到来源配置文件：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SourceConfigError(f"来源配置不是合法 JSON：{exc}") from exc
    if isinstance(data, list):
        data = {"sources": data}
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        raise SourceConfigError("来源配置必须包含 sources 数组")
    for source in data["sources"]:
        if not source.get("id") or not source.get("name"):
            raise SourceConfigError("每个来源都需要 id 和 name")
    # 顶层默认值（User-Agent、请求间隔、robots 开关）真正下发给每个来源，
    # 避免配置写了却只在后台展示、抓取器实际没有使用。
    defaults = {
        key: data[key]
        for key in ("user_agent", "request_interval_seconds", "respect_robots")
        if key in data
    }
    for source in data["sources"]:
        for key, value in defaults.items():
            source.setdefault(key, value)
    return data


def enabled_sources(config) -> list[dict]:
    return [source for source in load_source_config(config)["sources"] if source.get("enabled", True)]
