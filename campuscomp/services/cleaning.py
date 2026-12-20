"""爬虫结果清洗、日期解析、分类和标签提取。

课堂讲解点：
1. 爬虫只负责把网页读成“原始候选记录”；
2. 本模块统一做空格清理、URL 规范化、日期转换、分类标签和字段兜底；
3. 入库前再以 detail_url 去重，确保同一条赛事不会重复出现。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit, urlunsplit

from ..utils import clean_multiline_text, clean_text, dump_json, json_list, now_iso
from .eligibility import extract_eligibility_rules


class CleaningError(ValueError):
    """单条抓取数据缺少必要字段时抛出。"""


_DATE = (
    r"(?P<{prefix}y>\d{{4}})\s*[年/-]\s*(?P<{prefix}m>\d{{1,2}})\s*[月/-]\s*"
    r"(?P<{prefix}d>\d{{1,2}})\s*日?"
)
_TIME = (
    r"(?:\s*(?P<{prefix}h>\d{{1,2}})\s*[:：时点]\s*"
    r"(?P<{prefix}mi>\d{{1,2}})?\s*分?)?"
)
_DATE_TIME = _DATE + _TIME

_RANGE_PATTERN = re.compile(
    r"(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)[^。；\n]{0,40}?"
    + _DATE.format(prefix="sy")
    + _TIME.format(prefix="s")
    + r"[^。；\n]{0,8}?(?:至|到|—|－|–|-|~|～)\s*"
    + r"(?:(?P<ey>\d{4})\s*[年/-]\s*)?"
    + r"(?P<em>\d{1,2})\s*[月/-]\s*(?P<ed>\d{1,2})\s*日?"
    + _TIME.format(prefix="e")
)

_DEADLINE_PATTERN = re.compile(
    r"(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)[^。；\n]{0,35}?"
    r"(?:截止|截至)[^。；\n]{0,15}?"
    + _DATE_TIME.format(prefix="d")
)

# 有些聚合站列表摘要写作“即日起至12月31日”或“12月19日报名截止”，
# 年份需要结合公告发布日期/当前日期推断。下面是这些无年份写法。
_NO_YEAR_RANGE_PATTERN = re.compile(
    r"(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)[^。；\n]{0,40}?"
    r"(?P<sm>\d{1,2})\s*[月/-]\s*(?P<sd>\d{1,2})\s*日?"
    + _TIME.format(prefix="s")
    + r"[^。；\n]{0,8}?(?:至|到|—|－|–|-|~|～)\s*"
    + r"(?:(?P<ey>\d{4})\s*[年/-]\s*)?"
    + r"(?P<em>\d{1,2})\s*[月/-]\s*(?P<ed>\d{1,2})\s*日?"
    + _TIME.format(prefix="e")
)

_NO_YEAR_DEADLINE_PATTERN = re.compile(
    r"(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)[^。；\n]{0,35}?"
    r"(?:截止|截至)[^。；\n]{0,15}?"
    + r"(?P<dm>\d{1,2})\s*[月/-]\s*(?P<dd>\d{1,2})\s*日?"
    + _TIME.format(prefix="d")
)

_SAME_MONTH_RANGE_PATTERN = re.compile(
    r"(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)[^。；\n]{0,35}?"
    + _DATE.format(prefix="sy")
    + _TIME.format(prefix="s")
    + r"[^。；\n]{0,8}?(?:至|到|—|－|–|-|~|～)\s*"
    + r"(?P<ed>\d{1,2})\s*日?"
    + _TIME.format(prefix="e")
)

_FROM_NOW_PATTERN = re.compile(
    r"(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)[^。；\n]{0,28}?"
    r"(?:即日起|即日|现起|现已开始|已开始|正在报名)"
    r"[^。；\n]{0,12}?(?:至|到|—|－|–|-|~|～)\s*"
    + r"(?:(?P<fy>\d{4})\s*[年/-]\s*)?"
    + r"(?P<em>\d{1,2})\s*[月/-]\s*(?P<ed>\d{1,2})\s*日?"
    + _TIME.format(prefix="e")
)

_DATE_BEFORE_DEADLINE_PATTERN = re.compile(
    r"(?:(?P<by>\d{4})\s*[年/-]\s*)?"
    r"(?P<bm>\d{1,2})\s*[月/-]\s*(?P<bd>\d{1,2})\s*日?"
    + _TIME.format(prefix="b")
    + r"\s*(?:(?:报名|投稿|提交|申报|注册|答题时间|参赛时间|征集时间)\s*)?(?:截止|截至)"
)

_BEFORE_SUBMISSION_PATTERN = re.compile(
    r"(?:(?P<by>\d{4})\s*[年/-]\s*)?"
    r"(?P<bm>\d{1,2})\s*[月/-]\s*(?P<bd>\d{1,2})\s*日?"
    + _TIME.format(prefix="b")
    + r"\s*前[^。；\n]{0,12}?(?:提交|上传|报送|填写|完成)[^。；\n]{0,8}?"
    r"(?:报名|申报)"
)

_BARE_DEADLINE_PATTERN = re.compile(
    r"(?:截止|截至)(?:时间|日期)?\s*(?:为|是|：|:)?\s*"
    r"(?:(?P<by>\d{4})\s*[年/-]\s*)?"
    r"(?P<bm>\d{1,2})\s*[月/-]\s*(?P<bd>\d{1,2})\s*日?"
    + _TIME.format(prefix="b")
)

_BAD_SCHEDULE_CUES = (
    "比赛时间",
    "赛事时间",
    "活动时间",
    "评审时间",
    "报名结束后",
    "报名截止后",
)

_KEYWORD_CATEGORIES = [
    ("数据科学", ("数据要素", "数据可视化", "数据标注", "数据分析", "数据挖掘", "统计学", "大数据")),
    ("人工智能", ("人工智能", "机器学习", "深度学习", "大模型", "智能体")),
    ("数学建模", ("数学建模", "数学竞赛", "建模竞赛")),
    ("机器人", ("机器人", "嵌入式系统", "机器人工程", "无人系统", "无人机")),
    ("生命科学", ("生命科学", "生物学", "医学", "药学", "化学竞赛")),
    ("智能制造", ("三维数字化", "3d大赛", "金相", "机械设计", "材料", "智能制造", "智能装备", "工业绿色", "绿色低碳")),
    ("职业规划", ("职业规划", "职业生涯", "职业发展", "就业", "简历", "面试")),
    ("艺术设计", ("艺术设计", "设计周", "设计学科", "视觉传达", "广告设计", "品牌设计", "工业设计", "绘画", "摄影", "动画", "艺术创意", "文艺", "文创", "文化艺术", "文化创意", "创意设计", "视觉设计", "产品设计", "环境设计", "数字媒体设计", "空间设计", "平面设计", "数字艺术", "非遗")),
    ("创新创业", ("创新创业", "互联网+", "创业计划", "商业计划", "项目路演", "创青春", "创业实践", "创客")),
    ("计算机", ("计算机", "软件开发", "程序设计", "编程", "网络安全", "信息安全", "web", "算法", "先进计算", "计算技术")),
    ("英语", ("英语演讲", "英语", "外语", "翻译")),
    ("经济管理", ("经济", "管理", "金融", "会计", "财经", "市场营销", "市场调查")),
    ("其他", ()),
]

_CATEGORY_HINTS = {
    "英语竞赛": "英语",
    "英语": "英语",
    "设计比赛": "艺术设计",
    "设计大赛": "艺术设计",
    "工业&创意设计": "艺术设计",
    "文化艺术": "艺术设计",
    "动漫书画": "艺术设计",
    "影视摄影": "艺术设计",
    "计算机&信息技术": "计算机",
    "IT应用开发": "计算机",
    "开发应用": "计算机",
    "创业": "创新创业",
    "商业创业": "创新创业",
    "创业大赛": "创新创业",
    "财会金融": "经济管理",
    "金融比赛": "经济管理",
    "营销策划": "经济管理",
    "工程机械": "智能制造",
    "3D建模": "智能制造",
    "电子&自动化": "智能制造",
    "大数据": "数据科学",
    "健康生命&医学": "生命科学",
    "生命科学": "生命科学",
    "人工智能": "人工智能",
    "数学建模": "数学建模",
    "职业规划": "职业规划",
    "机器人": "机器人",
}

_TAG_KEYWORDS = [
    "Python", "机器学习", "深度学习", "数据分析", "数学建模", "创新创业",
    "商业计划书", "项目路演", "机器人", "嵌入式", "算法", "视觉设计",
    "品牌设计", "文案写作", "产品设计", "UI设计", "英语演讲", "论文写作",
    "数据可视化", "智能体", "团队协作",
]


def normalize_url(value, base_url: str = "") -> str:
    """把相对链接补全为可点击地址；去掉片段和首尾空白。"""
    if not value:
        return ""
    raw = str(value).strip()
    if raw.lower().startswith(("javascript:", "mailto:", "tel:")):
        return ""
    url = urljoin(base_url, raw) if base_url else raw
    parts = urlsplit(url)
    if parts.scheme and parts.scheme not in {"http", "https"}:
        return ""
    if not parts.scheme and not url.startswith("/"):
        # 站内相对详情路径（教学样例）允许使用。
        url = "/" + url
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def _valid_date_parts(year: str, month: str, day: str, hour=None, minute=None) -> str | None:
    try:
        hour_value = int(hour) if hour is not None else 0
        minute_value = int(minute) if minute is not None else 0
        # 中文公告常写 24 时；数据库里按当天 23:59 保存，避免 24:00 无法解析。
        if hour_value == 24 and minute_value == 0:
            hour_value, minute_value = 23, 59
        value = datetime(
            int(year), int(month), int(day), hour_value, min(minute_value, 59)
        )
    except (TypeError, ValueError):
        return None
    # 00:00 在赛事通知里通常表示“当天日期”（接口也只给日期）。统一存成
    # 纯日期，截止判断时按当天 23:59 处理，避免最后一天被当成已截止。
    if hour is None or (value.hour == 0 and value.minute == 0):
        return value.strftime("%Y-%m-%d")
    return value.strftime("%Y-%m-%d %H:%M")


def normalize_date(value) -> str | None:
    """把常见日期写法规范化为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM。"""
    text = clean_text(value)
    if not text:
        return None
    match = re.search(
        r"(\d{4})\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})\s*日?"
        r"(?:\s*(\d{1,2})\s*[:：时点]\s*(\d{1,2})?\s*分?)?",
        text,
    )
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    return _valid_date_parts(year, month, day, hour, minute)


def _as_date(value) -> date:
    """把发布日期或测试中的引用日期转换为 date。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value:
        try:
            return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    return date.today()


def _safe_date(year: int, month: str, day: str) -> date | None:
    try:
        return date(year, int(month), int(day))
    except (TypeError, ValueError):
        return None


def _year_for_upcoming(
    reference: date, month: str, day: str, *, recent_past_days: int = 60
) -> int:
    candidate = _safe_date(reference.year, month, day)
    if candidate is not None and candidate < reference:
        # 少数聚合页在截止后仍保留通知。若日期只是刚刚过去，保留本年，
        # 不把它误推成明年的“未来赛事”；更早的日期才视为下一年。
        if (reference - candidate).days <= recent_past_days:
            return reference.year
        return reference.year + 1
    return reference.year


def _end_before_start(start: str | None, end: str | None) -> bool:
    """按日期比较区间首尾，避免同一天 09:00 → 当天日期被误判为跨年。"""
    if not start or not end:
        return False
    try:
        start_day = datetime.strptime(start[:10], "%Y-%m-%d").date()
        end_day = datetime.strptime(end[:10], "%Y-%m-%d").date()
    except ValueError:
        return end < start
    return end_day < start_day


def _looks_like_non_registration(text: str) -> bool:
    """排除“报名结束后，比赛时间……”等把比赛时间误抓成报名时间的语境。"""
    return any(cue in text for cue in _BAD_SCHEDULE_CUES)


def _range_years(reference: date, sm: str, sd: str, em: str, ed: str, end_year) -> tuple[int, int]:
    """推断无年份报名区间的起止年份。

    例如在 12 月看到的“12月15日-3月15日”通常是本年度 12 月到次年 3 月；
    而在 12 月看到的“1月5日-3月1日”则整体属于下一年。
    """
    if end_year:
        year = int(end_year)
        start_year = year if (int(em), int(ed)) >= (int(sm), int(sd)) else year - 1
        return start_year, year
    current_end = _safe_date(reference.year, em, ed)
    if current_end is not None and current_end >= reference:
        return reference.year, reference.year if (int(em), int(ed)) >= (int(sm), int(sd)) else reference.year + 1
    if (int(em), int(ed)) < (int(sm), int(sd)):
        return reference.year, reference.year + 1
    return reference.year + 1, reference.year + 1


def extract_registration_window(
    text: str | None,
    *,
    reference_date=None,
) -> tuple[str | None, str | None]:
    """从公告文本抽取报名开始和截止时间。

    优先匹配“报名时间：某日—某日”的区间，其次匹配“报名截至/截止某日”。
    匹配不到就返回空值。无年份的日期会参考公布日期（或当前日期）
    推断年份；“即日起”的开头没有单独年份时，开始时间取引用日期本身。
    """
    normalized = clean_text(text)
    if not normalized:
        return None, None
    if "未明确统一" in normalized:
        # 页面明确说“没有统一截止日”时，不把某个专项赛的日期当成整体截止时间。
        return None, None
    reference = _as_date(reference_date)

    for match in _RANGE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        start = _valid_date_parts(
            data["syy"], data["sym"], data["syd"], data.get("sh"), data.get("smi")
        )
        end_year = data.get("ey") or data["syy"]
        end = _valid_date_parts(
            end_year, data["em"], data["ed"], data.get("eh"), data.get("emi")
        )
        # 跨年区间：例如“2026年12月20日-1月10日”。用日期比较，避免同一天
        # 的“09:00 → 日期”因为字符串长度被误判成跨年。
        if start and end and data["ey"] is None and _end_before_start(start, end):
            end = _valid_date_parts(
                str(int(end_year) + 1), data["em"], data["ed"],
                data.get("eh"), data.get("emi"),
            )
        if start or end:
            return start, end

    for match in _NO_YEAR_RANGE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        start_year, end_year = _range_years(
            reference, data["sm"], data["sd"], data["em"], data["ed"], data.get("ey")
        )
        start = _valid_date_parts(
            str(start_year), data["sm"], data["sd"], data.get("sh"), data.get("smi")
        )
        end = _valid_date_parts(
            str(end_year), data["em"], data["ed"], data.get("eh"), data.get("emi")
        )
        if start or end:
            return start, end

    for match in _SAME_MONTH_RANGE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        start = _valid_date_parts(
            data["syy"], data["sym"], data["syd"], data.get("sh"), data.get("smi")
        )
        end = _valid_date_parts(
            data["syy"], data["sym"], data["ed"], data.get("eh"), data.get("emi")
        )
        if start or end:
            return start, end

    # “即日起至某日”是明确的报名窗口，优先于后面可能跨句匹配到的截止日期。
    for match in _FROM_NOW_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        if data.get("fy"):
            year = int(data["fy"])
        else:
            year = _year_for_upcoming(reference, data["em"], data["ed"])
        deadline = _valid_date_parts(
            str(year), data["em"], data["ed"], data.get("eh"), data.get("emi")
        )
        if deadline:
            return reference.isoformat(), deadline

    for match in _DEADLINE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        deadline = _valid_date_parts(
            data["dy"], data["dm"], data["dd"], data.get("dh"), data.get("dmi")
        )
        if deadline:
            return None, deadline

    for match in _NO_YEAR_DEADLINE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        year = _year_for_upcoming(reference, data["dm"], data["dd"])
        deadline = _valid_date_parts(
            str(year), data["dm"], data["dd"], data.get("dh"), data.get("dmi")
        )
        if deadline:
            return None, deadline

    # “12月19日报名截止”“2026年12月20日报名截止”等日期在前的写法。
    for match in _DATE_BEFORE_DEADLINE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        year = int(data["by"]) if data.get("by") else _year_for_upcoming(
            reference, data["bm"], data["bd"]
        )
        deadline = _valid_date_parts(
            str(year), data["bm"], data["bd"], data.get("bh"), data.get("bmi")
        )
        if deadline:
            return None, deadline

    for match in _BEFORE_SUBMISSION_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        year = int(data["by"]) if data.get("by") else _year_for_upcoming(
            reference, data["bm"], data["bd"]
        )
        deadline = _valid_date_parts(
            str(year), data["bm"], data["bd"], data.get("bh"), data.get("bmi")
        )
        if deadline:
            return None, deadline

    # 裸“截止时间：某日”（常见于列表摘要或标题）。
    for match in _BARE_DEADLINE_PATTERN.finditer(normalized):
        if _looks_like_non_registration(match.group(0)):
            continue
        data = match.groupdict()
        year = int(data["by"]) if data.get("by") else _year_for_upcoming(
            reference, data["bm"], data["bd"]
        )
        deadline = _valid_date_parts(
            str(year), data["bm"], data["bd"], data.get("bh"), data.get("bmi")
        )
        if deadline:
            return None, deadline

    return None, None


def extract_organizer(text: str | None) -> str:
    """从列表摘要里抽取“主办单位：……”字段。"""
    normalized = clean_text(text)
    if not normalized:
        return ""
    match = re.search(
        r"(?:主办单位|主办方|主办|承办单位|承办)[：:]\s*([^|｜。；\n]{2,80})",
        normalized,
    )
    if not match:
        # 172 等聚合页常用“主办单位 中国 xx 协会 （二）组织单位”这种无冒号写法。
        match = re.search(
            r"(?:主办单位|主办方|承办单位|承办)\s+([^|｜。；\n]{2,80})",
            normalized,
        )
    if not match:
        # 正文常见“本次大赛由中国声学学会主办”“由中国工商银行主办”写法。
        match = re.search(
            r"由([^，。；\n]{2,35}?)(?:主办|承办)(?!单位)", normalized
        )
    if not match:
        return ""
    organizer = match.group(1)
    organizer = re.split(
        r"\s+(?:（[一二三四五六七八九十]+）|\([一二三四五六七八九十]+\)|"
        r"主办单位|承办单位|协办单位|指导单位|组织单位|参赛对象|参赛资格|"
        r"战略合作伙伴|支持单位|媒体支持|赞助|一、|二、|三、|四、|五、)",
        organizer,
    )[0]
    organizer = re.split(
        r"[，,]\s*(?:是|为|系|由|位于|成立于|简称|主要|负责|承担|直属|曾|现有|其)",
        organizer,
    )[0]
    base_match = re.match(r"^([^（(]{2,30})", organizer)
    if base_match:
        base = base_match.group(1).strip()
        repeated_at = organizer.find(base, len(base_match.group(0)))
        if repeated_at > 0:
            organizer = organizer[:repeated_at]
    organizer = re.sub(r"(?:\.{2,}|…+)$", "", organizer).strip(" 　。；;|｜")
    if len(organizer) < 2:
        return ""
    return organizer


def title_dedupe_key(title: str | None) -> str:
    """生成跨来源标题指纹，用于补充数据时减少同赛事不同聚合页的重复。

    它是启发式去重：去掉营销前缀、通知/章程等尾部和标点；保留年份、“第五届”
    等届次以及校赛/国赛/组别等层级信息，宁可漏合并也不把不同赛事误合并。
    """
    text = clean_text(title)
    if not text:
        return ""
    # 去掉【榜单竞赛】、【12月19日报名截止】等营销前缀；但保留
    # 【校赛】、【国赛】、【本科组】这类赛事层级/组别标记。
    level_markers = (
        "校赛", "国赛", "省赛", "市赛", "区赛", "初赛", "复赛", "决赛",
        "赛区", "专项", "赛道", "组别", "本科", "研究生", "高职", "职业",
    )
    while True:
        match = re.match(r"^[【\[]([^】\]]{1,40})[】\]]\s*", text)
        if not match:
            break
        if any(marker in match.group(1) for marker in level_markers):
            break
        text = text[match.end():]
    # 去掉标点和空白后再处理“关于举办……的通知”。
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text).lower()
    text = re.sub(
        r"^(?:[\u4e00-\u9fffA-Za-z0-9·]{1,12})?关于(?:举办|组织开展|开展|组织)?",
        "",
        text,
    )
    while True:
        stripped = re.sub(
            r"(?:报名通知|的通知|通知|章程|公告|方案|火热报名中|正式启动|启动|来袭)$",
            "",
            text,
        )
        if stripped == text:
            break
        text = stripped
    return text


_INFORMATIONAL_TITLE_CUES = (
    "报名办法", "报名入口", "怎么报名", "如何报名", "考试内容", "考试大纲",
    "赛区征集", "承办组织单位", "获奖比例", "获奖率高吗", "报名流程",
    "报名指南", "征集通知",
    "常见问题", "分数线", "真题", "备考", "经验分享", "名单", "公示",
)


def is_informational_title(title: str | None) -> bool:
    """判断标题是否像“报名指南/考试内容/名单”等信息页，而不是可参赛赛事。"""
    text = clean_text(title)
    if not text:
        return False
    return any(cue in text for cue in _INFORMATIONAL_TITLE_CUES)


def infer_category(*values) -> str:
    text = " ".join(clean_text(value) for value in values if value).lower()
    for category, keywords in _KEYWORD_CATEGORIES:
        if any(keyword.lower() in text for keyword in keywords):
            return category
    return "其他"


def category_hint(value) -> str:
    """把来源站点自己的分类名映射到本项目的宽口径分类。"""
    return _CATEGORY_HINTS.get(clean_text(value), "")


def extract_tags(*values, category: str = "其他", limit: int = 5) -> list[str]:
    text = " ".join(clean_text(value) for value in values if value)
    tags: list[str] = []
    if category and category != "其他":
        tags.append(category)
    lowered = text.lower()
    for keyword in _TAG_KEYWORDS:
        if keyword.lower() in lowered and keyword not in tags:
            tags.append(keyword)
        if len(tags) >= limit:
            break
    if not tags:
        tags.append("竞赛通知")
    return tags[:limit]


def clean_competition_item(raw: dict, source: dict) -> dict:
    """把一条原始抓取记录转换为可入库的结构化赛事。"""
    title = clean_text(raw.get("title"))
    if not title:
        raise CleaningError("缺少赛事名称")

    base_url = clean_text(source.get("base_url") or source.get("list_url"))
    detail_url = normalize_url(raw.get("detail_url"), base_url)
    if not detail_url:
        raise CleaningError("缺少赛事详情链接")

    source_url = normalize_url(
        raw.get("source_url") or source.get("list_url"),
        base_url if base_url.startswith(("http://", "https://")) else "",
    )
    official_url = normalize_url(raw.get("official_url"), base_url)
    registration_url = normalize_url(raw.get("registration_url"), base_url)
    if not registration_url.startswith(("http://", "https://")):
        registration_url = ""

    summary = clean_text(raw.get("summary"))
    detail_content = clean_multiline_text(raw.get("detail_content"))
    if not summary and detail_content:
        summary = clean_text(detail_content[:400])
    page_text = clean_text(raw.get("page_text"))
    published_at = normalize_date(raw.get("published_at"))
    start = normalize_date(raw.get("registration_start"))
    deadline = normalize_date(raw.get("registration_deadline"))
    event_start = normalize_date(raw.get("event_start"))
    event_end = normalize_date(raw.get("event_end"))
    if not start or not deadline:
        # 列表摘要、标题和详情正文依次补齐；标题里的“【12月19日报名截止】”
        # 往往比被截断的摘要更可靠。已由 API/解析器给出的字段优先，不被覆盖。
        for text_part in (summary, title, page_text, detail_content):
            if not text_part:
                continue
            found_start, found_deadline = extract_registration_window(
                text_part, reference_date=published_at
            )
            if not start and found_start:
                start = found_start
            if not deadline and found_deadline:
                deadline = found_deadline
            if start and deadline:
                break

    raw_tags = json_list(raw.get("tags"))
    category = clean_text(raw.get("category") or source.get("category"))
    # 标题和来源分类比长摘要更可靠：详情摘要常出现“材料提交”“创业项目”等
    # 通用词，直接全文匹配容易把设计/创业赛事误判为智能制造或人工智能。
    inferred = infer_category(title, " ".join(raw_tags))
    if inferred == "其他" and summary:
        inferred = infer_category(title, summary, " ".join(raw_tags))
    if not category or category == "其他":
        category = inferred

    tags = extract_tags(title, summary, " ".join(raw_tags), category=category)
    for tag in raw_tags:
        if tag and tag not in tags:
            tags.append(tag)
    tags = tags[:6]
    organizer = clean_text(raw.get("organizer"))
    if not organizer:
        for text_part in (summary, page_text, detail_content):
            if not text_part:
                continue
            organizer = extract_organizer(text_part)
            if organizer:
                break

    if len(summary) > 1200:
        summary = summary[:1199].rstrip() + "…"
    if len(detail_content) > 6000:
        detail_content = detail_content[:5999].rstrip() + "…"
    eligibility_rules = extract_eligibility_rules(
        "\n".join(part for part in (title, summary, detail_content) if part)
    )

    return {
        "title": title,
        "organizer": organizer or "来源页面未注明",
        "category": category,
        "tags": tags,
        "tags_json": dump_json(tags),
        "summary": summary,
        "registration_start": start,
        "registration_deadline": deadline,
        "registration_url": registration_url or None,
        "event_start": event_start,
        "event_end": event_end,
        "detail_url": detail_url,
        "official_url": official_url or None,
        "detail_content": detail_content or None,
        "eligibility_json": dump_json(eligibility_rules),
        "source_name": clean_text(source.get("name")) or "未命名来源",
        "source_url": source_url or clean_text(source.get("list_url")) or None,
        "published_at": published_at,
        "fetched_at": now_iso(),
    }
