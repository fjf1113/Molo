"""Resolve spoken reminder dates in the recording's local calendar. No wall clock or model calls."""

import datetime as dt
import re
import unicodedata

UNKNOWN = ("", "")
REL = {
    "今天": 0,
    "今日": 0,
    "今晚": 0,
    "今早": 0,
    "明天": 1,
    "明日": 1,
    "次日": 1,
    "明早": 1,
    "明晚": 1,
    "后天": 2,
    "大后天": 3,
}
HOLIDAYS = {
    "元旦": (1, 1),
    "国庆节": (10, 1),
    "劳动节": (5, 1),
    "儿童节": (6, 1),
    "圣诞节": (12, 25),
    "情人节": (2, 14),
    "妇女节": (3, 8),
}
NUM = r"[0-9零〇一二两三四五六七八九十]{1,3}"
YEAR = r"(?:[0-9零〇一二三四五六七八九]{4}年|今年|明年|后年)"
DAY = re.compile(
    rf"(?P<iso>\d{{4}}[-/]\d{{1,2}}[-/]\d{{1,2}})"
    rf"|(?P<ymd>{YEAR}?{NUM}月{NUM}(?:[日号]|(?![0-9零〇一二两三四五六七八九十点时:份个件张台次])))"
    rf"|(?P<dom>(?:下下个?月|下个?月|这个?月|本月)?{NUM}[日号])"
    rf"|(?P<holiday>{YEAR}?(?:{'|'.join(HOLIDAYS)})(?:当天|第二天|次日)?)"
    r"|(?P<week>(?:下下个?|下个?|本|这个?)?(?:周|礼拜|星期)[一二三四五六日天])"
    rf"|(?P<relative>{'|'.join(sorted(REL, key=len, reverse=True))})"
    rf"|(?P<later>{NUM}天后)"
)
PERIOD = r"凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|晚间|早|晚"
CLOCK = re.compile(
    rf"(?P<period>{PERIOD})?(?P<h>{NUM})(?:[:](?P<min>\d{{2}})(?!\d)|"
    rf"[点时](?P<cn>半(?!小时|个小时)|一刻|三刻|{NUM}分|[0-9]{{2}}(?![0-9]))?(?:钟)?)"
)
UNCLEAR = re.compile(
    rf"(?<!明)(?:早|晚)(?:一|1)?点(?!钟)|{NUM}分钟?(?:以|之)?[后前]|{NUM}月{NUM}(?:点|时|:|份|个|件|张|台|次)|"
    r"大概|左右|前后|改天|过几天|这几天|近期|最近找|回头|择日|待定|有空|找时间|到时候|尽快|"
    r"每(?:个)?(?:天|周|月|年|星期|礼拜)|农历|阴历|春节|过年|除夕|中秋|端午|清明|五一假|假期|"
    r"昨天|前天|上周|上个月|上星期|去年|月底|月初|年初|年底|周末|下旬|上旬|中旬|"
    r"或者|还是|或是|或(?=今天|明|后|下|周|\d)|(?:日|号|节|元旦|明天|后天|今天)(?:之)?[前后](?!天)|"
    r"改到|改期|挪到|调整到|推迟|延后|顺延|提前|(?:点|时)(?:多|左右)"
)
LEFTOVER = re.compile(
    r"下个?月|本月|下个?周|这周|本周|星期|礼拜|五一|国庆|新年|元旦|明年|今年|明晚|晚上|下午|傍晚|中午|凌晨|\d+[年月号点时:]|\d+/\d+|第.天"
)
DIGITS = str.maketrans("零〇一二两三四五六七八九", "001223456789")


def number(s):
    s = s.translate(DIGITS)
    if "十" not in s:
        return int(s)
    a, b = s.split("十")
    if len(a) > 1 or len(b) > 1:
        raise ValueError("number")
    return int(a or 1) * 10 + int(b or 0)


def clean(text):
    # Do not concatenate an ISO date and the clock following it.
    return re.sub(r"(?<!\d)\s+|\s+(?!\d)", "", unicodedata.normalize("NFKC", text))


def _day(m, ref):
    s = m[0]
    if m.lastgroup == "relative":
        return ref + dt.timedelta(days=REL[s])
    if m.lastgroup == "later":
        return ref + dt.timedelta(days=number(s[:-2]))
    if m.lastgroup == "iso":
        return dt.date(*map(int, re.split("[-/]", s)))
    if m.lastgroup == "week":
        offset = 2 if s.startswith("下下") else int(s.startswith("下"))
        delta = "一二三四五六日".index(s[-1].replace("天", "日")) - ref.weekday()
        if delta < 0 and not s.startswith(("下", "本", "这")):
            offset = 1
        return ref + dt.timedelta(days=offset * 7 + delta)
    if m.lastgroup == "dom":
        n = number(s.split("月")[-1][:-1])
        offset = 2 if s.startswith("下下") else int(s.startswith("下") or ("月" not in s and n < ref.day))
        year, month = divmod(ref.month - 1 + offset, 12)
        return dt.date(ref.year + year, month + 1, n)
    y = re.match(YEAR, s)
    year = ref.year
    if y:
        prefix = y[0]
        year = (
            year + ("今年", "明年", "后年").index(prefix)
            if prefix in ("今年", "明年", "后年")
            else number(prefix[:-1])
        )
        s = s[len(prefix) :]
    if m.lastgroup == "holiday":
        month, day = next(v for k, v in HOLIDAYS.items() if s.startswith(k))
    else:
        a, b = s.rstrip("日号").split("月")
        month, day = number(a), number(b)
    if not y and (month, day) < (ref.month, ref.day):
        year += 1
    return dt.date(year, month, day) + dt.timedelta(days=int(s.endswith(("第二天", "次日"))))


def _clock(m, scope):
    h = number(m["h"])
    part = m["cn"] or ""
    minute = (
        int(m["min"])
        if m["min"]
        else (
            {"": 0, "半": 30, "一刻": 15, "三刻": 45}[part]
            if part in ("", "半", "一刻", "三刻")
            else number(part.rstrip("分"))
        )
    )
    period = m["period"] or (
        "晚" if "明晚" in scope or "今晚" in scope else "早" if "明早" in scope or "今早" in scope else ""
    )
    if period in ("夜里", "晚上", "晚", "晚间") and h <= 5:
        if period != "夜里" and h < 5:
            raise ValueError("ambiguous night")
        if h == 5 and period != "夜里":
            h += 12
    elif period in ("夜里", "晚上", "晚", "晚间") and h == 12:
        raise ValueError("ambiguous midnight")
    elif period in ("下午", "晚上", "晚", "傍晚", "夜里", "晚间", "中午"):
        if 1 <= h < 12 and not (period == "中午" and h >= 10):
            h += 12
        if h < 10:
            raise ValueError("period")
    elif period:
        if h > 12:
            raise ValueError("period")
        if h == 12 and period == "凌晨":
            h = 0
    elif not m["min"] and 1 <= h <= 12:
        raise ValueError("ambiguous clock")
    return dt.time(h, minute).strftime("%H:%M")


def action_key(title):
    """Strip scheduling words only for target matching, never for Apple identity."""
    s = CLOCK.sub("", DAY.sub("", clean(title)))
    return re.sub(r"提醒我?|记得|我要|我得|我去|待办|一下|当天|[^\w]", "", s)


def resolve(text, ref, title="", quote=""):
    """Return ISO day and optional explicit clock. Empty day requires user confirmation."""
    text = clean(text)
    if (
        not text
        or UNCLEAR.search(text)
        or re.search(
            r"\d{3,}[:点]|[:点]\d{3,}|[:点]\d{1,2}:|号(?:样品|楼|车间|设备|线|机|文件|房间|试样|实验室)", text
        )
    ):
        return UNKNOWN
    # Without a spoken day (including a clock alone) the configured product
    # rule is next day. A time-only *move* instead keeps the previous date.
    # An exact action-bearing clause can distinguish the event from preparation.
    # Never trust a model-supplied ISO date or an isolated date substring.
    key = action_key(title)
    scope = text
    clauses = re.split(r"[,。;!?]", text)
    hits = [c for c in clauses if len(key) >= 2 and key in c]
    if len(hits) == 1 and DAY.search(hits[0]) and len(list(DAY.finditer(text))) > 1:
        scope = hits[0]
    if quote and len(list(DAY.finditer(scope))) > 1:
        # A model may paraphrase the action. Only accept an entire original
        # clause with a shared object, never an isolated time from another task.
        exact = clean(quote)
        if (
            len(key) >= 2
            and key in exact
            and exact in text
            and DAY.search(exact)
            and any(m.start() == text.find(exact) for m in DAY.finditer(text))
            and not re.search(r"(或|还是|至|到)$", text[: text.find(exact)])
        ):
            scope = exact
    days = list(DAY.finditer(scope))
    remaining = DAY.sub(" ", scope)
    clocks = list(CLOCK.finditer(remaining))
    if (
        len(days) > 1
        or len(clocks) > 1
        or LEFTOVER.search(CLOCK.sub("", remaining))
        or (not clocks and re.search("明晚|今晚", scope))
    ):
        return UNKNOWN
    try:
        day = _day(days[0], ref) if days else ref + dt.timedelta(days=1)
        clock = _clock(clocks[0], scope) if clocks else ""
        return day.isoformat(), clock
    except (ValueError, OverflowError):
        return UNKNOWN
