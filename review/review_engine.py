#!/usr/bin/env python3
"""Molo Phase 1B 两段式 + 双模型「多方取经」复盘与 07:30 提醒引擎（Codex 终审全量加固版）。

闭环全部 P0/P1/P2：
- P0-04: source_origin 严格取自真实执行模型；持久化 source_content_hash 与 gate_evidence_json 供执行层复核；
- P0-06: 独立实现 cancel 与 reschedule，要求本阶段可写本人原话证据、时间顺序与精确标题唯一匹配；
- P0-07: 兼容真实 /v1/day 的 t+dur 时间格式，完整指纹含 rev/draft/hide/low，后置核验重查轨迹与规则；
- P0-08: 全链路写事务校验 scheduler_lease 与 fence_token；
- P1-05/06: correction_delta 对比 (source_key, content_hash, category, bucket) 并完整渲染进 Markdown/API；
- P1-07: 正式 CLI 共用租约、readiness 与后置核验，仅 --force 放行显式历史跳过；
- P1-08: 严格时间区间与可写集合对齐（越界未就绪白天生活句自动登记待补算，绝不消费未核验区间）；
- P1-09: 不可变 Playbook 来源身份（仅含 date|source_key|real_quote_norm，不含可变分类与模型 insight）；
- P1-10: 状态更新与出箱登记同事务 + 串行发布锁防旧写覆盖新版 iCloud 文件；
- P1-11: 业务变更与 api_idempotency 认领同事务原子提交（带 request_hash 校验）；
- P2-05: 权威时间戳确定性渲染，不因当前时间抖动产生无意义 diff。
"""
from __future__ import annotations

import argparse
import bisect
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import molo_llm  # noqa: E402
import molo_dates  # noqa: E402
import molo_reminders  # noqa: E402
from molo_state import MoloStateStore, now_ms  # noqa: E402

SCHEMA_VERSION = 2

CN_NUM_MAP = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
WEEKDAY_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
WORK_KEYWORDS = ("出差", "加班", "工作", "居家办公", "见客户", "开会", "上班", "值班")
LIFE_KEYWORDS = ("休息", "休假", "请假", "放假", "年假", "调休", "生活", "旅游", "度假")
NEGATED_WORK_PATTERNS = ("不上班", "不加班", "不出差", "不开会", "不工作")
NEGATED_CANCEL_PATTERNS = ("别取消", "不要取消", "不用取消", "别撤销", "不要撤销")
CANCEL_KEYWORDS = ("取消", "撤销", "删掉", "作废")
RELATIONSHIP_HINTS = ("女朋友", "伴侣", "亲密关系", "吵架", "哄", "生气", "委屈", "冷战", "对象", "老婆")
DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


@contextlib.contextmanager
def review_lock(state_dir: Path, blocking: bool = True):
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / "molo_review.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_f:
        flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(lock_f.fileno(), flags)
        try:
            yield lock_path
        finally:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def _publish_lock(state_dir: Path):
    """串行化本地物化与 iCloud 原子替换，彻底杜绝旧执行者覆盖新版文件（P1-10）。"""
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / "publish_mirror.lock"
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def tz_from_cfg(cfg: dict[str, Any]) -> dt.timezone:
    return dt.timezone(dt.timedelta(hours=float(cfg.get("timezone_offset_hours", 8))))


def ms_to_local_dt(ms: int, tz: dt.timezone) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000.0, tz=tz)


def day_bounds_ms(date_str: str, tz: dt.timezone) -> tuple[int, int]:
    d = dt.date.fromisoformat(date_str)
    s = dt.datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tz)
    e = s + dt.timedelta(days=1)
    return int(s.timestamp() * 1000), int(e.timestamp() * 1000)


def parse_hhmm(s: str) -> int:
    h, m = s.strip().split(":")
    return int(h) * 60 + int(m)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def parse_cn_or_int(token: str) -> Optional[int]:
    token = token.strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in CN_NUM_MAP:
        return CN_NUM_MAP[token]
    if len(token) == 2 and token[0] == "十" and token[1] in CN_NUM_MAP:
        return 10 + CN_NUM_MAP[token[1]]
    if len(token) == 2 and token[1] == "十" and token[0] in CN_NUM_MAP:
        return CN_NUM_MAP[token[0]] * 10
    if len(token) == 3 and token[1] == "十" and token[0] in CN_NUM_MAP and token[2] in CN_NUM_MAP:
        return CN_NUM_MAP[token[0]] * 10 + CN_NUM_MAP[token[2]]
    return None


def _safe_date(y: int, mo: int, da: int) -> Optional[dt.date]:
    try:
        return dt.date(y, mo, da)
    except ValueError:
        return None


def _extract_time_window(text: str) -> tuple[Optional[str], Optional[str]]:
    cleaned = re.sub(r"\d{4}-\d{1,2}-\d{1,2}", " ", text)
    cleaned = re.sub(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]?", " ", cleaned)
    num_pat = r"(?:\d{1,2}|[一二两三四五六七八九十]{1,3})"
    m = re.search(
        rf"(上午|下午|晚上|早上)?\s*({num_pat})\s*(?:[:：](\d{{1,2}})|[点时](半|\d{{1,2}})?)\s*(?:到|至|-|~)\s*"
        rf"(上午|下午|晚上|早上)?\s*({num_pat})\s*(?:[:：](\d{{1,2}})|[点时](半|\d{{1,2}})?)?",
        cleaned,
    )
    if not m:
        return None, None
    p1, h1_s, m1_c, m1_d, p2, h2_s, m2_c, m2_d = m.groups()
    h1 = parse_cn_or_int(h1_s)
    h2 = parse_cn_or_int(h2_s)
    if h1 is None or h2 is None:
        return None, None
    m1_raw = m1_c or m1_d
    m2_raw = m2_c or m2_d
    m1 = 30 if m1_raw == "半" else (int(m1_raw) if m1_raw and m1_raw.isdigit() else 0)
    m2 = 30 if m2_raw == "半" else (int(m2_raw) if m2_raw and m2_raw.isdigit() else 0)

    if p1 in ("下午", "晚上") and h1 < 12:
        h1 += 12
    eff_p2 = p2 or p1
    if eff_p2 in ("下午", "晚上") and h2 < 12:
        h2 += 12
    if not (0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59):
        return None, None
    if h2 * 60 + m2 <= h1 * 60 + m1:
        return None, None
    return f"{h1:02d}:{m1:02d}", f"{h2:02d}:{m2:02d}"


def _extract_date_range(text: str, ref_date: dt.date) -> Optional[tuple[dt.date, dt.date]]:
    iso = re.findall(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if iso:
        parsed_iso = [_safe_date(int(y), int(mo), int(da)) for y, mo, da in iso[:2]]
        if any(d is None for d in parsed_iso):
            return None
        return (min(parsed_iso), max(parsed_iso))  # type: ignore[type-var]

    m_future = re.search(r"未来\s*([0-9一二两三四五六七八九十]{1,3})\s*天", text)
    if m_future:
        days = parse_cn_or_int(m_future.group(1))
        if days and 1 <= days <= 30:
            start = ref_date + dt.timedelta(days=1)
            return (start, start + dt.timedelta(days=days - 1))

    md = re.findall(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", text)
    if md:
        dates: list[dt.date] = []
        for mo, da in md[:2]:
            yr = ref_date.year
            cand = _safe_date(yr, int(mo), int(da))
            if cand is None:
                return None
            if cand < ref_date - dt.timedelta(days=30):
                cand = _safe_date(yr + 1, int(mo), int(da))
                if cand is None:
                    return None
            dates.append(cand)
        return (min(dates), max(dates))

    rel_map = {
        "今天": ref_date, "今日": ref_date, "今晚": ref_date,
        "明天": ref_date + dt.timedelta(days=1), "明日": ref_date + dt.timedelta(days=1),
        "后天": ref_date + dt.timedelta(days=2),
        "大后天": ref_date + dt.timedelta(days=3),
    }
    m_rel_span = re.search(r"(今天|今日|明天|明日|后天)\s*(?:到|至|-|~)\s*(明天|明日|后天|大后天)", text)
    if m_rel_span:
        d1, d2 = rel_map[m_rel_span.group(1)], rel_map[m_rel_span.group(2)]
        return (min(d1, d2), max(d1, d2))

    for k in ("大后天", "后天", "明天", "明日", "今天", "今日", "今晚"):
        if k in text:
            d = rel_map[k]
            return (d, d)

    m_wk = re.search(r"(下周|本周|这周|周|星期)([一二三四五六日天])", text)
    if m_wk:
        prefix, wd_ch = m_wk.groups()
        target_wd = WEEKDAY_MAP[wd_ch]
        monday = ref_date - dt.timedelta(days=ref_date.weekday())
        if prefix == "下周":
            d = monday + dt.timedelta(days=7 + target_wd)
        else:
            d = monday + dt.timedelta(days=target_wd)
            if prefix in ("周", "星期") and d < ref_date:
                d += dt.timedelta(days=7)
        return (d, d)
    return None


def _detect_mode_intent(text: str) -> Optional[str]:
    if any(p in text for p in NEGATED_WORK_PATTERNS):
        return "life"
    is_work = any(k in text for k in WORK_KEYWORDS)
    is_life = any(k in text for k in LIFE_KEYWORDS)
    if is_work and not is_life:
        return "work"
    if is_life and not is_work:
        return "life"
    return None


def parse_voice_override_sentence(
    text: str,
    who: Optional[str],
    t_ms: int,
    ref_date: dt.date,
    vo_cfg: dict[str, Any],
) -> Optional[dict[str, Any]]:
    if not vo_cfg.get("enabled", True):
        return None
    if vo_cfg.get("require_speaker_me", True) and who != "me":
        return None
    clean = text.strip()
    prefixes = tuple(vo_cfg.get("trigger_prefixes", ["日程", "备忘", "模式"]))
    if not any(clean.startswith(p) or f"，{p}" in clean or f" {p}" in clean for p in prefixes):
        return None

    date_range = _extract_date_range(clean, ref_date)
    if not date_range:
        return None
    start_d, end_d = date_range

    looks_like_time_span = bool(
        re.search(r"(?:\d{1,2}|[一二两三四五六七八九十]{1,3})\s*[点时:]\s*.*?(?:到|至|-|~)\s*(?:\d{1,2}|[一二两三四五六七八九十]{1,3})\s*[点时:]?", clean)
    )
    start_t, end_t = _extract_time_window(clean)
    if looks_like_time_span and not (start_t and end_t):
        return None

    has_cancel = any(k in clean for k in CANCEL_KEYWORDS) and not any(p in clean for p in NEGATED_CANCEL_PATTERNS)
    target_mode = _detect_mode_intent(clean)
    if has_cancel:
        return {
            "action": "cancel",
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "start_time": start_t,
            "end_time": end_t,
            "mode": target_mode,
            "created_at_ms": t_ms,
            "source_text": clean,
            "source_date": ref_date.isoformat(),
        }

    if target_mode is None:
        return None

    sig = f"{start_d.isoformat()}|{end_d.isoformat()}|{start_t or ''}|{end_t or ''}|{target_mode}|{t_ms}"
    rule_id = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:12]
    return {
        "action": "set",
        "id": rule_id,
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "start_time": start_t,
        "end_time": end_t,
        "mode": target_mode,
        "created_at_ms": t_ms,
        "source_text": clean,
        "source_date": ref_date.isoformat(),
        "cancelled": False,
    }


def _subtract_date_range(r: dict[str, Any], c_start: dt.date, c_end: dt.date) -> list[dict[str, Any]]:
    rs = dt.date.fromisoformat(r["start_date"])
    re_ = dt.date.fromisoformat(r["end_date"])
    remain: list[dict[str, Any]] = []
    if rs < c_start:
        left = dict(r)
        left["end_date"] = (c_start - dt.timedelta(days=1)).isoformat()
        left["id"] = f"{r['id']}_L"
        remain.append(left)
    if re_ > c_end:
        right = dict(r)
        right["start_date"] = (c_end + dt.timedelta(days=1)).isoformat()
        right["id"] = f"{r['id']}_R"
        remain.append(right)
    return remain


def _cancel_matches_rule(cancel_cmd: dict[str, Any], rule: dict[str, Any]) -> bool:
    if rule.get("cancelled"):
        return False
    if rule.get("created_at_ms", 0) > cancel_cmd.get("created_at_ms", 0):
        return False
    if not (rule["start_date"] <= cancel_cmd["end_date"] and rule["end_date"] >= cancel_cmd["start_date"]):
        return False
    if cancel_cmd.get("mode") and rule.get("mode") != cancel_cmd["mode"]:
        return False
    cs, ce = cancel_cmd.get("start_time"), cancel_cmd.get("end_time")
    if cs and ce:
        rs, re_ = rule.get("start_time"), rule.get("end_time")
        if not (rs and re_):
            return False
        if not (parse_hhmm(rs) < parse_hhmm(ce) and parse_hhmm(re_) > parse_hhmm(cs)):
            return False
    return True


def _line_time_ms(ln: dict[str, Any]) -> int:
    for k in ("t", "t_ms", "start_ms"):
        if ln.get(k) is not None:
            return int(ln[k])
    return 0


def _line_end_ms(ln: dict[str, Any], fallback_start: int) -> int:
    """P0-07 FIX: 支持真实 yuyin /v1/day 的 `t + dur` 格式以及 `end_ms`/`e`/`e_ms`！"""
    for k in ("end_ms", "e", "e_ms"):
        if ln.get(k) is not None:
            return max(fallback_start, int(ln[k]))
    if ln.get("dur") is not None:
        try:
            return fallback_start + max(0, int(ln["dur"]))
        except (TypeError, ValueError):
            pass
    return fallback_start


def apply_voice_overrides(
    existing_rules: list[dict[str, Any]],
    day_data: dict[str, Any],
    ref_date: dt.date,
    vo_cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rules = [dict(r) for r in existing_rules]
    if not vo_cfg.get("enabled", True):
        return rules, []

    known_ids = {r.get("id") for r in rules if r.get("id")}
    changes: list[dict[str, Any]] = []

    lines: list[dict[str, Any]] = []
    for seg in (day_data.get("segments") or []):
        for ln in (seg.get("lines") or []):
            lines.append(ln)
    for ln in (day_data.get("lines") or []):
        lines.append(ln)
    lines.sort(key=_line_time_ms)

    for ln in lines:
        t_ms = _line_time_ms(ln)
        parsed = parse_voice_override_sentence(
            text=str(ln.get("text") or ""), who=ln.get("who"), t_ms=t_ms, ref_date=ref_date, vo_cfg=vo_cfg,
        )
        if not parsed:
            continue
        if parsed["action"] == "cancel":
            c_start = dt.date.fromisoformat(parsed["start_date"])
            c_end = dt.date.fromisoformat(parsed["end_date"])
            new_split_rules: list[dict[str, Any]] = []
            for r in rules:
                if _cancel_matches_rule(parsed, r):
                    r["cancelled"] = True
                    r["cancelled_by"] = parsed["source_text"]
                    changes.append(parsed)
                    if not (parsed.get("start_time") and parsed.get("end_time")):
                        for piece in _subtract_date_range(r, c_start, c_end):
                            piece["cancelled"] = False
                            piece.pop("cancelled_by", None)
                            if piece["id"] not in known_ids:
                                known_ids.add(piece["id"])
                                new_split_rules.append(piece)
            rules.extend(new_split_rules)
        else:
            if parsed["id"] not in known_ids:
                known_ids.add(parsed["id"])
                rules.append(parsed)
                changes.append(parsed)
    return rules, changes


def match_override(seg_dt: dt.datetime, rules: list[dict[str, Any]], enabled: bool = True) -> Optional[dict[str, Any]]:
    if not enabled:
        return None
    d_str = seg_dt.date().isoformat()
    minute_of_day = seg_dt.hour * 60 + seg_dt.minute
    time_hits: list[dict[str, Any]] = []
    day_hits: list[dict[str, Any]] = []

    for r in rules:
        if r.get("cancelled"):
            continue
        if not (r["start_date"] <= d_str <= r["end_date"]):
            continue
        st, et = r.get("start_time"), r.get("end_time")
        if st and et:
            if parse_hhmm(st) <= minute_of_day < parse_hhmm(et):
                time_hits.append(r)
        else:
            day_hits.append(r)

    if time_hits:
        time_hits.sort(key=lambda x: x.get("created_at_ms", 0))
        return time_hits[-1]
    if day_hits:
        day_hits.sort(key=lambda x: x.get("created_at_ms", 0))
        return day_hits[-1]
    return None


def effective_rules_for_date(date_str: str, rules: list[dict[str, Any]], enabled: bool = True) -> list[dict[str, Any]]:
    if not enabled:
        return []
    active = [r for r in rules if not r.get("cancelled") and r["start_date"] <= date_str <= r["end_date"]]
    full_day = [r for r in active if not (r.get("start_time") and r.get("end_time"))]
    timed = [r for r in active if r.get("start_time") and r.get("end_time")]
    out: list[dict[str, Any]] = []
    if full_day:
        full_day.sort(key=lambda x: x.get("created_at_ms", 0))
        out.append(full_day[-1])
    timed.sort(key=lambda x: (x["start_time"], x.get("created_at_ms", 0)))
    out.extend(timed)
    return out


def _is_valid_coord(lat: Any, lon: Any) -> bool:
    if lat is None or lon is None:
        return False
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
        return False
    return not (abs(la) < 1e-6 and abs(lo) < 1e-6)


def _match_geofence(lat: float, lon: float, gf_cfg: dict[str, Any]) -> Optional[tuple[str, str]]:
    for mode in ("work", "life"):
        for zone in gf_cfg.get(mode, []):
            dist = haversine_m(lat, lon, float(zone["lat"]), float(zone["lon"]))
            if dist <= float(zone.get("radius_m", 300)):
                return mode, f"gps:{zone.get('name', mode)}({int(dist)}m)"
    return None


def _segment_reliable_coords(
    seg: dict[str, Any],
    stays: list[dict[str, Any]],
    track_points: list[dict[str, Any]],
    max_hacc_m: float,
    min_stay_overlap_ms: int = 30000,
) -> Optional[tuple[float, float]]:
    s0 = int(seg.get("start_ms") or 0)
    s1 = int(seg.get("end_ms") or s0)
    seg_dur = max(1, s1 - s0)
    req_ov = min(min_stay_overlap_ms, max(1, seg_dur // 2))

    best_stay = None
    best_overlap = 0
    for st in stays:
        if not _is_valid_coord(st.get("lat"), st.get("lon")):
            continue
        st0 = int(st.get("a") if st.get("a") is not None else (st.get("start_ms") or 0))
        st1 = int(st.get("b") if st.get("b") is not None else (st.get("end_ms") or st0))
        ov = min(s1, st1) - max(s0, st0)
        if ov >= req_ov and ov > best_overlap:
            best_overlap = ov
            best_stay = st
    if best_stay is not None:
        return float(best_stay["lat"]), float(best_stay["lon"])

    mid = (s0 + s1) // 2
    in_window = [
        p for p in track_points
        if (s0 - 300_000) <= int(p.get("t") or 0) <= (s1 + 300_000)
        and _is_valid_coord(p.get("lat"), p.get("lon"))
    ]
    reliable = [
        p for p in in_window
        if p.get("hacc") is None or (0.0 <= float(p["hacc"]) <= max_hacc_m)
    ]
    if reliable:
        reliable.sort(key=lambda p: abs(int(p.get("t") or 0) - mid))
        return float(reliable[0]["lat"]), float(reliable[0]["lon"])

    if in_window:
        return None
    if _is_valid_coord(seg.get("lat"), seg.get("lon")):
        return float(seg["lat"]), float(seg["lon"])
    return None


def classify_segment(
    seg: dict[str, Any],
    stays: list[dict[str, Any]],
    track_points: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> tuple[str, str]:
    tz = tz_from_cfg(cfg)
    s0 = int(seg.get("start_ms") or 0)
    s1 = int(seg.get("end_ms") or s0)
    mid_dt = ms_to_local_dt((s0 + s1) // 2, tz)

    vo_enabled = bool(cfg["classification"]["voice_overrides"].get("enabled", True))
    ov = match_override(mid_dt, rules, enabled=vo_enabled)
    if ov:
        scope = f"{ov['start_time']}-{ov['end_time']}" if ov.get("start_time") else "全天"
        return ov["mode"], f"override:{scope}({ov['source_text'][:18]})"

    gf_cfg = cfg["classification"]["geofences"]
    coords = _segment_reliable_coords(
        seg, stays, track_points,
        float(gf_cfg.get("max_hacc_m", 150.0)),
        int(gf_cfg.get("min_stay_overlap_ms", 30000)),
    )
    if coords:
        hit = _match_geofence(coords[0], coords[1], gf_cfg)
        if hit:
            return hit

    sched = cfg["classification"]["schedule"]
    d_str = mid_dt.date().isoformat()
    holidays = set(sched.get("holidays", []))
    extra_workdays = set(sched.get("extra_workdays", []))
    is_workday = (d_str in extra_workdays) or (
        mid_dt.weekday() in set(sched.get("work_weekdays", [0, 1, 2, 3, 4])) and d_str not in holidays
    )
    minute_of_day = mid_dt.hour * 60 + mid_dt.minute
    in_work_hours = parse_hhmm(sched.get("work_start", "08:30")) <= minute_of_day < parse_hhmm(
        sched.get("work_end", "18:00")
    )
    if is_workday and in_work_hours:
        return "work", "schedule:workday_hours"
    return "life", "schedule:off_hours"


def fetch_yuyin_json(cfg: dict[str, Any], path_and_query: str) -> dict[str, Any]:
    srv_cfg = cfg.get("molo_server") or cfg.get("yuyin") or {}
    base = str(srv_cfg.get("base_url") or "http://127.0.0.1:4450").rstrip("/")
    token = str(srv_cfg.get("token") or "")
    req = urllib.request.Request(
        f"{base}{path_and_query}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    host = (urllib.parse.urlsplit(base).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1") or host.startswith(("192.168.", "10.")):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    else:
        opener = urllib.request.build_opener()
    with opener.open(req, timeout=int(srv_cfg.get("timeout_sec", 20))) as resp:
        return json.loads(resp.read().decode("utf-8"))


def compute_day_fingerprint(
    day_data: dict[str, Any],
    *,
    from_ms: Optional[int] = None,
    to_ms: Optional[int] = None,
) -> str:
    """P0-07 FIX: 完整指纹包含 device + start_ms + end_ms + ver + who + text + draft + hide + low；
    全天模式含 rev，窗口模式仅对 [from_ms, to_ms) 内话语求指纹，防止窗口外实时新录音误阻塞冻结。"""
    windowed = (from_ms is not None) or (to_ms is not None)
    canonical: list[list[Any]] = []
    for seg in (day_data.get("segments") or []):
        if not seg or not seg.get("start_ms"):
            continue
        lines = []
        for ln in (seg.get("lines") or []):
            txt = str(ln.get("text") or "").strip()
            if not txt:
                continue
            t0 = _line_time_ms(ln)
            t1 = _line_end_ms(ln, t0)
            if from_ms is not None and t1 <= from_ms:
                continue
            if to_ms is not None and t0 >= to_ms:
                continue
            lines.append([
                str(ln.get("device") or seg.get("device") or "default"),
                t0, t1,
                str(ln.get("ver") if ln.get("ver") is not None else 0),
                str(ln.get("who") or ""),
                txt,
                1 if ln.get("draft") else 0,
                1 if ln.get("hide") or ln.get("private") else 0,
                1 if ln.get("low") else 0,
            ])
        if lines:
            canonical.append([int(seg["start_ms"]), int(seg.get("end_ms") or seg["start_ms"]), lines])
    canonical.sort(key=lambda x: (x[0], x[1]))
    payload: dict[str, Any] = {"segments": canonical}
    if not windowed:
        payload["rev"] = str(day_data.get("rev") or "")
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]


# ==============================================================================
# Phase 1B: Immutable Utterance Ledger, Cutoff Computation & Stage Pipeline
# ==============================================================================

def _evening_cutoff_ms(date_str: str, cfg: dict[str, Any]) -> int:
    tz = tz_from_cfg(cfg)
    auto = cfg.get("automation") or {}
    h = int(auto.get("evening_stage_hour", 22))
    m = int(auto.get("evening_stage_minute", 20))
    d = dt.date.fromisoformat(date_str)
    return int(dt.datetime(d.year, d.month, d.day, h, m, 0, tzinfo=tz).timestamp() * 1000)


def normalize_day_utterances(
    date_str: str,
    day_data: dict[str, Any],
    track_points: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    cfg: dict[str, Any],
    *,
    work_cutoff_ms: Optional[int] = None,
) -> list[dict[str, Any]]:
    tz = tz_from_cfg(cfg)
    day_s, day_e = day_bounds_ms(date_str, tz)
    ev_cutoff = _evening_cutoff_ms(date_str, cfg)
    stays = day_data.get("stays") or []

    utts: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}

    for seg in (day_data.get("segments") or []):
        if not seg:
            continue
        seg_start = int(seg.get("start_ms") or 0)
        cat_seg, reason_seg = classify_segment(seg, stays, track_points, rules, cfg) if seg_start else ("life", "default")
        place = str(seg.get("place") or "")

        for ln in (seg.get("lines") or []):
            txt = str(ln.get("text") or "").strip()
            if not txt:
                continue
            t0 = _line_time_ms(ln)
            if not (day_s <= t0 < day_e):
                continue
            t1 = _line_end_ms(ln, t0)
            dev = str(ln.get("device") or seg.get("device") or "default").strip() or "default"
            ver = str(ln.get("ver") if ln.get("ver") is not None else 0)
            who = ln.get("who")
            draft = 1 if ln.get("draft") else 0
            hide = 1 if ln.get("hide") or ln.get("private") else 0
            low = 1 if ln.get("low") else 0

            line_seg = {
                "start_ms": t0, "end_ms": t1,
                "lat": ln.get("lat") if ln.get("lat") is not None else seg.get("lat"),
                "lon": ln.get("lon") if ln.get("lon") is not None else seg.get("lon"),
            }
            cat, reason = classify_segment(line_seg, stays, track_points, rules, cfg)
            if not cat:
                cat, reason = cat_seg, reason_seg

            base_key = f"{dev}:{t0}:{t1}"
            cnt = seen_keys.get(base_key, 0)
            seen_keys[base_key] = cnt + 1
            skey = base_key if cnt == 0 else f"{base_key}#{cnt}"

            chash = hashlib.sha256(
                f"{dev}|{t0}|{t1}|{ver}|{who or ''}|{txt}|{draft}|{hide}|{low}".encode("utf-8")
            ).hexdigest()[:16]

            if work_cutoff_ms is not None and t0 < work_cutoff_ms and cat == "work":
                bucket = "work_base"
            elif work_cutoff_ms is None and cat == "work" and t0 < ev_cutoff:
                bucket = "work_base"
            elif t0 >= ev_cutoff:
                bucket = "late_delta"
            else:
                bucket = "evening_base"

            utts.append({
                "date": date_str, "source_key": skey, "device": dev,
                "start_ms": t0, "end_ms": t1, "ver": ver, "content_hash": chash,
                "who": who, "text": txt, "draft": draft, "hide": hide, "low": low,
                "category": cat, "reason": reason, "place": place, "bucket": bucket,
                "time_str": ms_to_local_dt(t0, tz).strftime("%H:%M"),
            })

    utts.sort(key=lambda u: (u["start_ms"], u["end_ms"], u["source_key"]))
    return utts


def _invalidate_scene_sources(conn, date_str, keys):
    if not keys:
        return
    starts = sorted(r[0] for r in conn.execute(
        "select start_ms, source_key from utterance_ledger where date=?", (date_str,)
    ) if r[1] in keys)
    for row in conn.execute("select * from scene_cards where date=?", (date_str,)).fetchall():
        spans = json.loads(row["spans_json"]) or [(row["a_ms"], row["b_ms"])]
        if any(bisect.bisect_left(starts, a) < bisect.bisect_left(starts, b) for a, b in spans):
            conn.execute("delete from scene_cards where card_key=?", (row["card_key"],))


def sync_utterance_ledger(
    store: MoloStateStore,
    date_str: str,
    utts: list[dict[str, Any]],
    *,
    fence_token: int = 0,
    lease_owner: str = "",
) -> dict[str, Any]:
    """将当前日转写与 utterance_ledger 做完整 diff，触发来源变更全量失效、出箱登记与 correction_delta 入队。"""
    ts = now_ms()
    cur_map = {u["source_key"]: u for u in utts}
    added: list[str] = []
    modified: list[str] = []
    deleted: list[str] = []
    affected_buckets: set[str] = set()
    invalidated_todos = 0
    invalidated_cards = 0

    with store.write_tx() as conn:
        if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts):
            return {"ok": False, "reason": "lease_fenced"}

        prev_rows = {
            r["source_key"]: dict(r)
            for r in conn.execute("select * from utterance_ledger where date=?", (date_str,)).fetchall()
        }

        for skey, u in cur_map.items():
            prev = prev_rows.get(skey)
            if prev is None:
                added.append(skey)
                affected_buckets.add(u["bucket"])
                conn.execute(
                    "insert into utterance_ledger("
                    "date, source_key, device, start_ms, end_ms, ver, content_hash, who, text, "
                    "draft, hide, low, category, reason, bucket, status, updated_ms"
                    ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'active',?)",
                    (
                        date_str, skey, u["device"], u["start_ms"], u["end_ms"], u["ver"],
                        u["content_hash"], u["who"], u["text"], u["draft"], u["hide"], u["low"],
                        u["category"], u["reason"], u["bucket"], ts,
                    ),
                )
            else:
                changed = (
                    prev["status"] != "active"
                    or prev["content_hash"] != u["content_hash"]
                    or prev["category"] != u["category"]
                    or prev["bucket"] != u["bucket"]
                )
                if changed:
                    modified.append(skey)
                    affected_buckets.add(prev["bucket"])
                    affected_buckets.add(u["bucket"])
                    conn.execute(
                        "update utterance_ledger set ver=?, content_hash=?, who=?, text=?, draft=?, hide=?, low=?, "
                        "category=?, reason=?, bucket=?, status='active', updated_ms=? where date=? and source_key=?",
                        (
                            u["ver"], u["content_hash"], u["who"], u["text"], u["draft"], u["hide"], u["low"],
                            u["category"], u["reason"], u["bucket"], ts, date_str, skey,
                        ),
                    )

        for skey, prev in prev_rows.items():
            if skey not in cur_map and prev["status"] == "active":
                deleted.append(skey)
                affected_buckets.add(prev["bucket"])
                conn.execute(
                    "update utterance_ledger set status='deleted', updated_ms=? where date=? and source_key=?",
                    (ts, date_str, skey),
                )

        # Side-effect invalidation (invalidates active op_token too per P0-05!)
        _invalidate_scene_sources(conn, date_str, set(modified + deleted))
        for skey in [*modified, *deleted]:
            c1 = conn.execute(
                "update todos set status='stale', pending_op=null, op_token=null, op_claimed_ms=0, "
                "version=version+1, updated_ms=? "
                "where date=? and source_key=? and manual_locked=0 and (status in ('candidate','syncing','failed') or pending_op is not null)",
                (ts, date_str, skey),
            )
            c2 = conn.execute(
                "update todos set status='needs_recheck_source_changed', conflict_reason='source_utterance_changed', "
                "op_token=null, op_claimed_ms=0, version=version+1, updated_ms=? "
                "where date=? and source_key=? and manual_locked=0 and status='synced'",
                (ts, date_str, skey),
            )
            invalidated_todos += (c1.rowcount or 0) + (c2.rowcount or 0)

            p1 = conn.execute(
                "update playbook_cards set status='superseded', version=version+1 "
                "where date=? and source_key=? and status='pending'",
                (date_str, skey),
            )
            p2 = conn.execute(
                "update playbook_cards set status='source_invalidated', version=version+1 "
                "where date=? and source_key=? and status='active'",
                (date_str, skey),
            )
            conn.execute(
                "update playbook_cards set source_changed_note=1 "
                "where date=? and source_key=? and status in ('approved','dismissed','merged')",
                (date_str, skey),
            )
            invalidated_cards += (p1.rowcount or 0) + (p2.rowcount or 0)

        # P1-10: Bump outbox atomically inside the SAME tx if side-effects changed!
        if invalidated_todos > 0:
            store.bump_outbox_in_tx(conn, f"mirror:daily/{date_str}.md", "mirror", date_str=date_str, rel_path=f"daily/{date_str}.md")
        if invalidated_cards > 0:
            for pcat in ("work", "social", "relationship", "relationship_inbox"):
                store.bump_outbox_in_tx(conn, f"mirror:playbook/{pcat}.md", "mirror", rel_path=f"playbook/{pcat}.md")

        enqueued_correction = False
        if affected_buckets:
            done_stages = {
                r["stage"]
                for r in conn.execute(
                    "select stage from stage_runs where date=? and status in ('done','empty')",
                    (date_str,),
                ).fetchall()
            }
            if affected_buckets & done_stages:
                qkey = f"{date_str}:correction_delta"
                reason = f"changed:{len(added)}a/{len(modified)}m/{len(deleted)}d"
                conn.execute(
                    "insert into pending_stage_queue(queue_key, date, stage, reason, status, created_ms, updated_ms) "
                    "values(?, ?, 'correction_delta', ?, 'pending', ?, ?) "
                    "on conflict(queue_key) do update set reason=excluded.reason, status='pending', updated_ms=excluded.updated_ms",
                    (qkey, date_str, reason, ts, ts),
                )
                enqueued_correction = True

    return {
        "ok": True,
        "added": len(added),
        "modified": len(modified),
        "deleted": len(deleted),
        "affected_buckets": sorted(affected_buckets),
        "invalidated_todos": invalidated_todos,
        "invalidated_cards": invalidated_cards,
        "enqueued_correction": enqueued_correction,
    }


def compute_work_cutoff_candidate(
    date_str: str,
    day_data: dict[str, Any],
    track_points: list[dict[str, Any]],
    utts: list[dict[str, Any]],
    cfg: dict[str, Any],
    now_dt: dt.datetime,
    *,
    force_evening_split: bool = False,
) -> Optional[tuple[int, str]]:
    tz = tz_from_cfg(cfg)
    d = dt.date.fromisoformat(date_str)
    day_s, _ = day_bounds_ms(date_str, tz)
    sched = (cfg.get("classification") or {}).get("schedule") or {}
    auto = cfg.get("automation") or {}
    gf_cfg = (cfg.get("classification") or {}).get("geofences") or {}

    ws_min = parse_hhmm(str(sched.get("work_start", "08:30")))
    we_min = parse_hhmm(str(sched.get("work_end", "18:00")))
    settle_ms = max(0, int(auto.get("work_settle_minutes", 15))) * 60_000
    work_start_ms = day_s + ws_min * 60_000
    work_end_ms = day_s + we_min * 60_000
    ev_start_ms = _evening_cutoff_ms(date_str, cfg)

    min_cutoff = work_end_ms - 60 * 60_000
    max_cutoff = min(ev_start_ms - 10 * 60_000, day_s + (22 * 60 + 10) * 60_000)
    if max_cutoff < min_cutoff:
        max_cutoff = ev_start_ms

    def clamp(val: int) -> int:
        return max(min_cutoff, min(max_cutoff, int(val)))

    if force_evening_split:
        return min(work_end_ms + settle_ms, ev_start_ms), "deterministic_evening_split"

    earliest_home_ms = max(work_start_ms + 180 * 60_000, min_cutoff)
    life_zones = gf_cfg.get("life") or []
    max_hacc = float(gf_cfg.get("max_hacc_m", 150.0))

    def _hits_life(lat: Any, lon: Any) -> bool:
        if not _is_valid_coord(lat, lon):
            return False
        la, lo = float(lat), float(lon)
        for z in life_zones:
            if haversine_m(la, lo, float(z["lat"]), float(z["lon"])) <= float(z.get("radius_m", 250)):
                return True
        return False

    home_arrivals: list[int] = []
    for st in (day_data.get("stays") or []):
        st0 = int(st.get("a") if st.get("a") is not None else (st.get("start_ms") or 0))
        if st0 >= earliest_home_ms and _hits_life(st.get("lat"), st.get("lon")):
            home_arrivals.append(st0)
    for p in track_points:
        pt = int(p.get("t") or 0)
        hacc = p.get("hacc")
        if pt >= earliest_home_ms and (hacc is None or 0.0 <= float(hacc) <= max_hacc) and _hits_life(p.get("lat"), p.get("lon")):
            home_arrivals.append(pt)

    if home_arrivals:
        return clamp(min(home_arrivals)), "gps_home_arrival"

    now_m = int(now_dt.astimezone(tz).timestamp() * 1000)
    delay_h = int(auto.get("work_delay_alert_hour", 21))
    delay_m = int(auto.get("work_delay_alert_minute", 0))
    day_delay_ms = int(dt.datetime(d.year, d.month, d.day, delay_h, delay_m, 0, tzinfo=tz).timestamp() * 1000)

    if now_m >= work_end_ms + settle_ms:
        work_ends = [u["end_ms"] for u in utts if u["category"] == "work" and not u["hide"]]
        last_work_end = max(work_ends) if work_ends else 0
        if now_m >= day_delay_ms:
            base = max(work_end_ms, last_work_end + 1000) if last_work_end else work_end_ms
            return clamp(base), "work_delay_cutoff"
        if last_work_end == 0 or (now_m - last_work_end) >= 10 * 60_000:
            base = max(work_end_ms, last_work_end + 1000) if last_work_end else work_end_ms
            return clamp(base), "work_end_quiet"

    return None


def _reviewable(u: dict[str, Any]) -> bool:
    return not u.get("hide") and not u.get("draft")


def get_stage_utterances(
    stage: str,
    utts: list[dict[str, Any]],
    *,
    work_cutoff_ms: Optional[int] = None,
    verified_from_ms: Optional[int] = None,
    verified_to_ms: Optional[int] = None,
    covered_hashes: Optional[dict[str, list[str]]] = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (writable_utts, work_supp_utts, context_utts, deferred_unverified_utts)。

    P1-08 FIX: 所有进入可写集的句子必须严格位于已核验区间 [verified_from_ms, verified_to_ms) 内；
    未就绪区间的白天生活句返回于 deferred_unverified_utts 由调用方登记待补算。
    P1-05 FIX: correction_delta 按 (content_hash, category, bucket) 对比，同时捕获新增与原地修改！
    """
    clean = [u for u in utts if _reviewable(u)]

    def _in_verified(u: dict[str, Any]) -> bool:
        if verified_from_ms is not None and u["start_ms"] < verified_from_ms:
            return False
        if verified_to_ms is not None and u["start_ms"] >= verified_to_ms:
            return False
        return True

    if stage == "work_base":
        writable = [u for u in clean if u["bucket"] == "work_base" and _in_verified(u)]
        ctx: list[dict[str, Any]] = []
        if work_cutoff_ms is not None:
            ctx = [u for u in clean if u["bucket"] != "work_base" and abs(u["start_ms"] - work_cutoff_ms) <= 600_000][:10]
        return writable, [], ctx, []

    if stage == "evening_base":
        ev_all = [u for u in clean if u["bucket"] == "evening_base"]
        in_ver = [u for u in ev_all if _in_verified(u)]
        deferred = [u for u in ev_all if not _in_verified(u)]
        writable = [u for u in in_ver if u["category"] == "life"]
        work_supp = [u for u in in_ver if u["category"] == "work"]
        ctx = [u for u in clean if u["bucket"] == "work_base"][-10:]
        return writable, work_supp, ctx, deferred

    if stage == "late_delta":
        late_all = [u for u in clean if u["bucket"] == "late_delta" and _in_verified(u)]
        writable = [u for u in late_all if u["category"] == "life"]
        work_supp = [u for u in late_all if u["category"] == "work"]
        ctx = [u for u in clean if u["bucket"] == "evening_base"][-10:]
        return writable, work_supp, ctx, []

    # P1-05 FIX: correction_delta compares (content_hash, category, bucket) against consumed map!
    cov = covered_hashes or {}
    delta_all = [
        u for u in clean
        if _in_verified(u) and cov.get(u["source_key"]) != [u["content_hash"], u["category"], u["bucket"]]
    ]
    writable = [u for u in delta_all if u["category"] == "life"]
    work_supp = [u for u in delta_all if u["category"] == "work"]
    if not writable and work_supp:
        return work_supp, [], [], []
    return writable, work_supp, [], []


def compute_stage_fingerprint(
    writable_utts: list[dict[str, Any]],
    work_supp_utts: list[dict[str, Any]],
    prior_utts: Optional[list[dict[str, Any]]] = None,
    raw_interval_utts: Optional[list[dict[str, Any]]] = None,
    context_utts: Optional[list[dict[str, Any]]] = None,
    deferred_utts: Optional[list[dict[str, Any]]] = None,
) -> str:
    """P0-07 FIX: 指纹全量覆盖可写句、紧邻前句、区间内全量原始句（含 draft/hide/low）、参考上下文与待补算句！"""
    items = sorted(
        [(u["source_key"], u["content_hash"], u["category"], u["bucket"]) for u in [*writable_utts, *work_supp_utts]],
        key=lambda x: x[0],
    )
    priors = sorted(
        [(u["source_key"], u["content_hash"]) for u in (prior_utts or [])],
        key=lambda x: x[0],
    )
    raws = sorted(
        [(u["source_key"], u["content_hash"], int(u.get("draft") or 0), int(u.get("hide") or 0), int(u.get("low") or 0))
         for u in (raw_interval_utts or [])],
        key=lambda x: x[0],
    )
    ctxs = sorted(
        [(u["source_key"], u["content_hash"]) for u in (context_utts or [])],
        key=lambda x: x[0],
    )
    defs = sorted(
        [(u["source_key"], u["content_hash"]) for u in (deferred_utts or [])],
        key=lambda x: x[0],
    )
    raw = json.dumps({"w": items, "p": priors, "r": raws, "c": ctxs, "d": defs}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:20]


def freeze_day_plan_and_stage(
    store: MoloStateStore,
    *,
    date_str: str,
    stage: str,
    work_cutoff_ms: Optional[int],
    cutoff_reason: str,
    input_fingerprint: str,
    day_rev_fp: str,
    classification_quality: str,
    tail_confidence: str,
    active_rules: list[dict[str, Any]],
    upcoming_rules: list[dict[str, Any]],
    fence_token: int = 0,
    lease_owner: str = "",
) -> bool:
    ts = now_ms()
    run_key = f"{date_str}:{stage}"
    with store.write_tx() as conn:
        if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts):
            return False
        prev = conn.execute("select * from day_plans where date=?", (date_str,)).fetchone()
        if prev is None:
            conn.execute(
                "insert into day_plans("
                "date, work_cutoff_ms, cutoff_frozen, cutoff_reason, input_rev, classification_quality, "
                "tail_confidence, active_rules_json, upcoming_rules_json, updated_ms"
                ") values(?,?,?,?,?,?,?,?,?,?)",
                (
                    date_str, work_cutoff_ms, 1 if work_cutoff_ms is not None else 0,
                    cutoff_reason, day_rev_fp, classification_quality, tail_confidence,
                    json.dumps(active_rules, ensure_ascii=False),
                    json.dumps(upcoming_rules, ensure_ascii=False), ts,
                ),
            )
        else:
            eff_cutoff = prev["work_cutoff_ms"] if int(prev["cutoff_frozen"] or 0) else work_cutoff_ms
            eff_frozen = 1 if (int(prev["cutoff_frozen"] or 0) or work_cutoff_ms is not None) else 0
            eff_reason = prev["cutoff_reason"] if int(prev["cutoff_frozen"] or 0) else cutoff_reason
            conn.execute(
                "update day_plans set work_cutoff_ms=?, cutoff_frozen=?, cutoff_reason=?, input_rev=?, "
                "classification_quality=?, tail_confidence=?, active_rules_json=?, upcoming_rules_json=?, updated_ms=? "
                "where date=?",
                (
                    eff_cutoff, eff_frozen, eff_reason, day_rev_fp,
                    classification_quality, tail_confidence,
                    json.dumps(active_rules, ensure_ascii=False),
                    json.dumps(upcoming_rules, ensure_ascii=False), ts, date_str,
                ),
            )
        conn.execute(
            "insert into stage_runs("
            "run_key, date, stage, status, input_fingerprint, tail_confidence, created_ms, updated_ms"
            ") values(?,?,?,'running',?,?,?,?) "
            "on conflict(run_key) do update set status='running', input_fingerprint=excluded.input_fingerprint, "
            "tail_confidence=excluded.tail_confidence, updated_ms=excluded.updated_ms",
            (run_key, date_str, stage, input_fingerprint, tail_confidence, ts, ts),
        )
    return True


CANCEL_INTENT_RE = re.compile(r"(取消|不用了|不用|别提醒|删掉|删除|不做了|算了|作废|撤销|不提交|不发了|不开了|撤回)")
RESCHEDULE_INTENT_RE = re.compile(r"(改到|改成|改期|推迟|延后|挪到|换成|调整到|改为|顺延)")
DESTRUCTIVE_BLOCK_RE = re.compile(r"(如果|要是|万一|假设|假如|别取消|不要取消|没有取消|不是取消|要不要|吗[？?]?$|[？?])")
_TARGET_STRIP_RE = re.compile(r"(明天|明早|明日|次日|今天|今晚|后天|下周|提醒|记得|待办|安排|一下|我去|我要|我得|帮忙|给我)")


def _utterance_references_target(norm_actual: str, target_title: str) -> bool:
    """P0-06 FIX: Verify destructive/reschedule utterance actually names the target todo's core object/action!"""
    cleaned = _TARGET_STRIP_RE.sub("", target_title or "")
    core = molo_reminders.normalize_text(cleaned)
    if len(core) < 2:
        core = molo_reminders.normalize_text(target_title or "")
    if len(core) < 2:
        return False
    if core in norm_actual:
        return True
    # Match the object suffix (e.g. '报告' in '提交报告') — prevents '取消明天的聚餐' revoking '明天提交报告'!
    tail = core[-2:]
    return bool(len(tail) >= 2 and tail in norm_actual)


def _spoken_due(text, ref, cfg, title="", quote=""):
    day, clock = molo_dates.resolve(text, ref, title, quote)
    if not day:
        return "", "", "unknown"
    if clock:
        return day, clock, "clock"
    sched = molo_reminders.resolve_reminder_schedule(cfg, dt.date.fromisoformat(day))
    return day, sched["apple_due_time"], "default"


def _reconcile_cancel_events_in_tx(
    conn,
    date_str: str,
    actions: list[dict[str, Any]],
    utts_by_key: dict[str, dict[str, Any]],
    ts: int,
    cfg=None,
    store=None,
) -> int:
    """P0-06 STRICT: 按真实发生时间排序、绑定真实目标对象、拒绝缺失/非法 action 与无效日期，防误删与倒序覆盖！"""
    processed = 0
    # P0-06 FIX: Sort actions strictly by real utterance start_ms ASC before applying!
    indexed_actions: list[tuple[int, int, dict[str, Any]]] = []
    for idx, act in enumerate(actions):
        if not isinstance(act, dict):
            continue
        skey_pre = str(act.get("source_key") or "").strip()
        u_pre = utts_by_key.get(skey_pre)
        t_pre = int(u_pre["start_ms"]) if u_pre is not None else 0
        indexed_actions.append((t_pre, idx, act))
    indexed_actions.sort(key=lambda x: (x[0], x[1]))

    for _src_t_sort, _idx, act in indexed_actions:
        # P0-06 FIX: NEVER default missing action to "cancel"!
        kind = str(act.get("action") or "").strip().lower()
        if kind not in ("cancel", "reschedule"):
            continue
        skey = str(act.get("source_key") or "").strip()
        utt = utts_by_key.get(skey)
        # Strict source validation: MUST exist in this stage's writable set & be clean who=='me'!
        if utt is None or utt.get("who") != "me" or utt.get("hide") or utt.get("low") or utt.get("draft"):
            continue
        actual_txt = str(utt.get("text") or "").strip()
        src_q = str(act.get("source_quote") or "").strip()[:200]
        norm_act = molo_reminders.normalize_text(actual_txt)
        norm_q = molo_reminders.normalize_text(src_q)
        if not norm_act or len(norm_q) < min(4, len(norm_act)) or norm_q not in norm_act:
            continue

        # P0-06 FIX: Explicit destructive/reschedule intent check on REAL utterance text!
        intent_ok = True
        if DESTRUCTIVE_BLOCK_RE.search(actual_txt):
            intent_ok = False
        elif kind == "cancel" and not CANCEL_INTENT_RE.search(actual_txt):
            intent_ok = False
        elif kind == "reschedule" and not RESCHEDULE_INTENT_RE.search(actual_txt):
            intent_ok = False

        src_t = int(utt["start_ms"])
        target_id = str(act.get("target_todo_id") or "").strip()
        target_title = str(act.get("target_title") or "").strip()
        target_norm = molo_reminders.normalize_text(target_title)
        new_due_d, new_due_t, new_kind = "", "", ""
        if kind == "reschedule" and intent_ok:
            # Only the spoken destination may change a reminder.
            parts = re.split(r"[，,。;；!?！？]", actual_txt)
            index = next(i for i, c in enumerate(parts) if RESCHEDULE_INTENT_RE.search(c))
            move_clause = parts[index]
            tail = RESCHEDULE_INTENT_RE.split(move_clause)[-1].strip()
            # A pause between the new day and a standalone clock is common in ASR.
            if index + 1 < len(parts):
                suffix = molo_dates.clean(parts[index + 1]).rstrip("吧。")
                if molo_dates.CLOCK.fullmatch(suffix):
                    tail += "，" + suffix
            if len(RESCHEDULE_INTENT_RE.findall(actual_txt)) == 1:
                new_due_d, new_due_t, new_kind = _spoken_due(tail, dt.date.fromisoformat(date_str), cfg or {})
                if not molo_dates.DAY.search(molo_dates.clean(tail)):
                    # A time-only change keeps the identified item's existing date.
                    old = conn.execute(
                        "select case when pending_op='reschedule' then reschedule_due_date else due_date end as due_date "
                        "from todos where todo_id=?", (target_id,)
                    ).fetchone()
                    new_due_d = old["due_date"] if old and new_kind == "clock" else ""
            if not new_due_d or new_due_d < date_str or re.search(
                r"不要|不用|别改|别挪|别推|先不|暂不|不改|不想|没说|举例|比如|考虑|可能|也许|要不要", actual_txt
            ):
                intent_ok = False

        ev_id = "cev-" + hashlib.sha256(f"{date_str}|{kind}|{target_id}|{target_norm}|{skey}".encode("utf-8")).hexdigest()[:12]

        if conn.execute("select 1 from todo_cancel_events where event_id=?", (ev_id,)).fetchone():
            continue
        matched_row = None
        needs_manual = 0 if intent_ok else 1
        if intent_ok and kind == "reschedule":
            # Require one explicitly spoken action, not a model ID or a shared noun alone.
            pool = conn.execute(
                "select * from todos where date<=? and created_by='molo' "
                "and status in ('synced','candidate','phone_added','syncing') "
                "and (date=? or due_date>=?) and source_time_ms<?",
                (date_str, date_str, date_str, src_t),
            ).fetchall()
            hits = []
            for row in pool:
                key = molo_dates.action_key(row["title"])
                if len(key) >= 2 and key in molo_dates.action_key(move_clause):
                    hits.append(row)
            if len(hits) == 1 and (not target_id or hits[0]["todo_id"] == target_id):
                row = hits[0]
                later = conn.execute(
                    "select 1 from todo_cancel_events where target_todo_id=? and needs_manual_confirm=0 "
                    "and source_start_ms>=?", (row["todo_id"], src_t)
                ).fetchone()
                if (row["manual_locked"] or later or row["status"] not in ("candidate", "synced")
                        or row["pending_op"] not in (None, "create", "reschedule")
                        or (row["date"] != date_str and not target_id)):
                    needs_manual = 1
                else:
                    matched_row = dict(row)
                    target_norm = molo_reminders.normalize_text(row["title"])
            elif target_id or hits or len(target_norm) < 2 or target_norm not in norm_act:
                needs_manual = 1
        elif intent_ok:
            if target_id:
                r = conn.execute(
                    "select * from todos where todo_id=? and date=? and created_by='molo' and manual_locked=0 and status!='syncing'",
                    (target_id, date_str),
                ).fetchone()
                if r and src_t > int(r["source_time_ms"] or 0) and _utterance_references_target(norm_act, str(r["title"] or "")):
                    matched_row = dict(r)
                else:
                    needs_manual = 1
            elif len(target_norm) >= 4:
                if not _utterance_references_target(norm_act, target_title):
                    needs_manual = 1
                else:
                    cands = [
                        dict(r)
                        for r in conn.execute(
                            "select * from todos where date=? and created_by='molo' and manual_locked=0 "
                            "and status in ('synced','candidate')",
                            (date_str,),
                        ).fetchall()
                    ]
                    hits = [
                        c for c in cands
                        if target_norm == molo_reminders.normalize_text(c["title"]) and src_t > int(c["source_time_ms"] or 0)
                    ]
                    if len(hits) == 1:
                        matched_row = hits[0]
                    elif len(hits) > 1:
                        needs_manual = 1
            else:
                needs_manual = 1

        applied = 0
        if intent_ok and needs_manual == 0 and matched_row is not None:
            if kind == "cancel":
                if matched_row["status"] == "synced" and matched_row.get("apple_reminder_id"):
                    conn.execute(
                        "update todos set pending_op='revoke', reschedule_due_date=null, reschedule_due_time=null, "
                        "version=version+1, updated_ms=? where todo_id=?",
                        (ts, matched_row["todo_id"]),
                    )
                    applied = 1
                elif matched_row["status"] == "candidate":
                    conn.execute(
                        "update todos set status='revoked', pending_op=null, version=version+1, updated_ms=? where todo_id=?",
                        (ts, matched_row["todo_id"]),
                    )
                    applied = 1
                processed += 1
            elif kind == "reschedule" and new_due_d:
                if matched_row["status"] == "synced" and matched_row.get("apple_reminder_id"):
                    conn.execute(
                        "update todos set pending_op='reschedule', reschedule_kind=?, reschedule_due_date=?, reschedule_due_time=?, "
                        "version=version+1, updated_ms=? where todo_id=?",
                        (new_kind, new_due_d, new_due_t, ts, matched_row["todo_id"]),
                    )
                    applied = 1
                    processed += 1
                elif matched_row["status"] == "candidate":
                    conn.execute(
                        "update todos set due_kind=?, due_date=?, due_time=?, conflict_reason=null, version=version+1, updated_ms=? where todo_id=?",
                        (new_kind, new_due_d, new_due_t, ts, matched_row["todo_id"]),
                    )
                    applied = 1
                    processed += 1

        if applied and store and matched_row["date"] != date_str:
            molo_reminders._bump_daily_outbox_in_tx(store, conn, matched_row["date"])
        conn.execute(
            "insert or ignore into todo_cancel_events("
            "event_id, date, target_todo_id, target_dedup_key, target_title_norm, new_due_date, new_due_time, "
            "new_due_kind, action, source_key, source_time_ms, source_start_ms, source_quote, applied, needs_manual_confirm, created_ms"
            ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ev_id, date_str, matched_row["todo_id"] if matched_row else target_id,
                matched_row["dedup_key"] if matched_row else "", target_norm,
                new_due_d, new_due_t, new_kind, kind, skey, src_t, src_t, src_q, applied, needs_manual, ts,
            ),
        )
    return processed


def _upsert_playbook_cards_in_tx(
    conn,
    date_str: str,
    cards: list[dict[str, Any]],
    writable_by_key: dict[str, dict[str, Any]],
    model_name: str,
    ts: int,
) -> list[str]:
    """P1-09 FIX: 不可变 Playbook 身份 100% 由服务端权威原文锚定（不采用模型自选引用片段），人工决策覆盖重分类！
    v1.1.2: 源头限流每阶段最多入库 3 条高价值候选，且已合并（merged）的原始卡片不再被重跑复活。"""
    touched_cats: set[str] = set()
    accepted_n = 0
    for c in cards:
        if accepted_n >= 3:
            break
        if not isinstance(c, dict):
            continue
        title = str(c.get("title") or "").strip()[:100]
        insight = str(c.get("insight") or "").strip()[:500]
        if not title or not insight:
            continue
        skey = str(c.get("source_key") or "").strip()
        utt = writable_by_key.get(skey)
        # Reject untrusted / non-existent source_key from auto-publishing!
        if utt is None or utt.get("hide") or utt.get("draft"):
            continue
        actual_txt = str(utt.get("text") or "").strip()
        squote = str(c.get("source_quote") or "").strip()[:240]
        norm_actual = molo_reminders.normalize_text(actual_txt)
        norm_quote = molo_reminders.normalize_text(squote)
        if not norm_actual:
            continue
        # Server-authoritative immutable anchor: strictly derived from REAL transcript text, NEVER model-selected quote!
        real_anchor = norm_actual[:64]
        # Store ONLY verified quote (if model quote is not verbatim substring, replace with real transcript prefix!)
        verified_quote = squote if (norm_quote and norm_quote in norm_actual) else actual_txt[:120]

        topic = str(c.get("topic") or "").strip()[:60]
        rule = str(c.get("actionable_rule") or "").strip()[:300]
        raw_cat = str(c.get("category") or "work").strip().lower()

        combined_hint = f"{topic} {title} {insight}"
        is_rel = raw_cat == "relationship" or any(k in combined_hint for k in RELATIONSHIP_HINTS)
        if is_rel:
            display_cat = "relationship"
            init_status = "pending"
        elif raw_cat in ("work", "social"):
            display_cat = raw_cat
            init_status = "active"
        else:
            display_cat = "relationship"
            init_status = "pending"

        # Immutable server-anchored identity: (date | source_key | server_norm_actual_anchor)
        source_identity = hashlib.sha256(f"{date_str}|{skey}|{real_anchor}".encode("utf-8")).hexdigest()[:20]
        card_id = f"pb-{source_identity[:12]}"

        # Source-level dismissal / merged guard (including refine end_ms shifts on same device:start_ms prefix! P1-09)
        skey_parts = skey.split(":")
        skey_prefix = f"{skey_parts[0]}:{skey_parts[1]}:%" if len(skey_parts) >= 2 else skey
        blocked_src = conn.execute(
            "select 1 from playbook_cards where date=? and status in ('dismissed', 'merged') "
            "and (source_key=? or source_key like ? or source_identity=?) limit 1",
            (date_str, skey, skey_prefix, source_identity),
        ).fetchone()
        if blocked_src is not None:
            continue

        existing = conn.execute(
            "select card_id, status, display_category, manual_edited from playbook_cards where source_identity=?",
            (source_identity,),
        ).fetchone()
        if existing is not None:
            if existing["status"] in ("approved", "dismissed", "merged"):
                continue
            if int(existing["manual_edited"] or 0):
                # Preserve user's manual edits; only note source change if needed
                continue
            if existing["display_category"] != display_cat:
                continue
            recover_status = init_status if existing["status"] == "source_invalidated" else existing["status"]
            conn.execute(
                "update playbook_cards set topic=?, title=?, insight=?, actionable_rule=?, source_quote=?, "
                "model=?, status=?, source_changed_note=0, version=version+1 where source_identity=?",
                (topic, title, insight, rule, verified_quote, model_name, recover_status, source_identity),
            )
            touched_cats.add(existing["display_category"])
        else:
            conn.execute(
                "insert into playbook_cards("
                "card_id, source_identity, initial_category, display_category, date, topic, title, insight, "
                "actionable_rule, source_key, source_quote, model, status, version, source_changed_note, created_ms"
                ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,1,0,?)",
                (
                    card_id, source_identity, raw_cat, display_cat, date_str, topic,
                    title, insight, rule, skey, verified_quote, model_name, init_status, ts,
                ),
            )
            touched_cats.add(display_cat)
        accepted_n += 1
    return sorted(touched_cats)


_BACKGROUND_MARK_TAGS = frozenset({
    "business_trip", "vacation", "overtime", "travel", "entertainment",
})


def _is_promoted_scene_mark(mk: dict[str, Any]) -> bool:
    if not isinstance(mk, dict) or mk.get("exclude_from_review"):
        return False
    if str(mk.get("tag") or "").strip() in _BACKGROUND_MARK_TAGS:
        return False
    s_ms, e_ms = mk.get("start_ms"), mk.get("end_ms")
    if s_ms is None or e_ms is None:
        return False
    try:
        dur = int(e_ms) - int(s_ms)
    except (TypeError, ValueError):
        return False
    return 60_000 <= dur < 20 * 3600_000


def _scene_ranges(day_data):
    for sc in day_data.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        try:
            a, b = int(sc["a"]), int(sc["b"])
        except (KeyError, TypeError, ValueError):
            continue
        if a < b:
            yield sc, a, b


def _excluded_spans(day_data, day_marks):
    spans = [(a, b) for sc, a, b in _scene_ranges(day_data) if sc.get("private")]
    for mark in day_marks:
        if mark.get("exclude_from_review"):
            a = int(mark["start_ms"])
            spans.append((a, int(mark.get("end_ms") or a + 900_000)))
    return spans


def _overlaps_exclusion(u, spans):
    a = int(u["start_ms"])
    b = max(a + 1, int(u.get("end_ms") or a))
    return any(a < y and b > x for x, y in spans)


def _subtract_spans(a, b, cuts):
    for x, y in sorted(cuts):
        if x >= b:
            break
        if y <= a:
            continue
        if a < x:
            yield a, x
        a = y
    if a < b:
        yield a, b


def _prompt_marks(day_data, marks):
    private = _excluded_spans(day_data, [])
    return [m for m in marks if any(_subtract_spans(
        m["start_ms"], max(m["start_ms"] + 1, m.get("end_ms") or 0), private
    ))]


def _prompt_calendar_events(
    day_data: dict[str, Any],
    excluded_spans: list[tuple[int, int]],
    stage: str,
    work_cutoff_ms: Optional[int],
    date_str: str,
    cfg: dict[str, Any],
    stage_utts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """v1.4.3 只读苹果日历辅助上下文筛选：
    1. 仅作 work_base / evening_base 辅助参考，不纳入 stage_fp（避免日历微动触发重复扣额重跑）；
    2. 严格排除全天事件、超长跨天事件与任何与私密/排除区间重叠的日程（部分重叠即整条丢弃）；
    3. 按工作截止点/晚间截止点裁去跨界日程，并要求至少与本阶段 1 条公开转写命中（±10 分钟容差），
       既防跨轨混入，又防止模型把未发生的日程脑补成已发生事实；
    4. 仅透传起止时间、标题与日历名（省略参会人/详细地址减少不必要 PII）。
    """
    cal_cfg = cfg.get("calendar_context")
    if isinstance(cal_cfg, dict) and cal_cfg.get("enabled") is False:
        return []
    if stage not in ("work_base", "evening_base") or not stage_utts:
        return []
    raw_cal = day_data.get("cal")
    if not isinstance(raw_cal, list) or not raw_cal:
        return []

    tz = tz_from_cfg(cfg)
    day_s, day_e = day_bounds_ms(date_str, tz)
    ev_cutoff = _evening_cutoff_ms(date_str, cfg)
    has_cutoff = work_cutoff_ms is not None and day_s < int(work_cutoff_ms) < day_e
    cutoff_val = int(work_cutoff_ms) if has_cutoff else None
    slack_ms = 600_000  # ±10 分钟匹配本阶段真实转写

    utt_spans: list[tuple[int, int]] = []
    for u in stage_utts:
        try:
            us = int(u["start_ms"])
            ue = max(us + 1, int(u.get("end_ms") or us))
            utt_spans.append((us, ue))
        except (KeyError, TypeError, ValueError):
            continue
    if not utt_spans:
        return []

    seen: set[tuple[int, int, str]] = set()
    out: list[dict[str, Any]] = []
    for ev in raw_cal:
        if not isinstance(ev, dict):
            continue
        if ev.get("allday"):
            continue
        title = re.sub(r"[\x00-\x1f\x7f\u0085\u2028\u2029]+", " ", str(ev.get("title") or "")).strip()
        if not title:
            continue
        try:
            a_ms = int(ev["a"])
            b_ms = int(ev["b"])
        except (KeyError, TypeError, ValueError):
            continue
        if a_ms >= b_ms or (b_ms - a_ms) > 16 * 3_600_000:
            continue
        # 严格完整落在当天区间内，拒绝跨午夜日程
        if not (day_s <= a_ms and b_ms <= day_e):
            continue
        # 分轨硬边界：跨工作截止点或晚间截止点的日程默认舍弃，且匹配容差严禁跨越截止点
        match_lo = max(day_s, a_ms - slack_ms)
        match_hi = min(day_e, b_ms + slack_ms)
        if stage == "work_base":
            work_end = cutoff_val if cutoff_val is not None else ev_cutoff
            if b_ms > work_end:
                continue
            match_hi = min(match_hi, work_end)
        else:
            if b_ms > ev_cutoff:
                continue
            match_hi = min(match_hi, ev_cutoff)
            if cutoff_val is not None:
                if a_ms < cutoff_val < b_ms:
                    continue
                if b_ms <= cutoff_val:
                    # 截止点前的日程只允许匹配截止点前的白天生活转写，禁止被截止点后的晚间转写误命中
                    match_hi = min(match_hi, cutoff_val)
                else:
                    match_lo = max(match_lo, cutoff_val)
        # 隐私硬红线：与任何私密场景或 exclude_from_review 区间存在部分重叠即整条丢弃
        if any(a_ms < ex_e and b_ms > ex_s for ex_s, ex_e in excluded_spans):
            continue
        # 必须与本阶段至少一条已过隐私校验的真实转写时间重叠（受边界裁剪的 ±10 分钟容差）
        if not any(us < match_hi and ue > match_lo for us, ue in utt_spans):
            continue
        cal_name = re.sub(r"[\x00-\x1f\x7f\u0085\u2028\u2029]+", " ", str(ev.get("cal") or "")).strip()
        dedup_k = (a_ms, b_ms, title)
        if dedup_k in seen:
            continue
        seen.add(dedup_k)
        out.append({"a": a_ms, "b": b_ms, "title": title, "cal": cal_name})

    out.sort(key=lambda x: (x["a"], x["b"], x["title"]))
    return out[:10]


def select_stage_scene_candidates(
    day_data: dict[str, Any],
    day_marks: list[dict[str, Any]],
    writable_all: list[dict[str, Any]],
    *,
    max_cards: int = 6,
) -> list[dict[str, Any]]:
    """挑选本阶段需要产出「今日」场景卡片的候选分段：
    1) 用户手动标记的活动区间（非出差/休假/加班/过滤、非全天）100% 优先；
    2) 其余高对话量/高压力重点段按权重补齐至 max_cards（静默/无话段不强行编造摘要）。
    """
    if not writable_all:
        return []
    excluded = _excluded_spans(day_data, day_marks)
    scenes = list(_scene_ranges(day_data))
    raw_items = []
    by_mark_id = {}
    occupied = []
    known_ids = set()
    marks = sorted((m for m in day_marks if _is_promoted_scene_mark(m)),
                   key=lambda m: (int(m["end_ms"]) - int(m["start_ms"]), int(m["start_ms"])))
    current = {m["mark_id"]: m for m in marks}
    # 优先采用服务端已切好的标记片段。同一标记只发一项，所有取词都按 spans。
    for sc, sa, sb in scenes:
        mid = str(sc.get("mark_id") or "").strip()
        if sc.get("private") or mid:
            occupied.append((sa, sb))
        mk = current.get(mid)
        if not mk or not (mk["start_ms"] <= sa < sb <= mk["end_ms"]):
            continue
        known_ids.add(mid)
        if sc.get("private"):
            continue
        spans = list(_subtract_spans(sa, sb, excluded))
        if not spans:
            continue
        item = by_mark_id.setdefault(mid, {
            "spans": [], "mark_id": mid, "mark_tag": mk["tag"],
            "mark_title": mk.get("title") or "", "mark_note": mk.get("note") or "",
            "scene_name": molo_llm.format_tag_label(mk["tag"]),
            "stress": None,
        })
        item["spans"].extend(spans)
        stress = (sc.get("v5") or {}).get("stress") if isinstance(sc.get("v5"), dict) else None
        if isinstance(stress, (int, float)):
            item["stress"] = max(item["stress"] or 0, int(stress))

    # readonly_agent 不带标记。私密标签优先，短活动先占位，再分配普通场景。
    for mk in marks:
        mid = str(mk.get("mark_id") or "").strip()
        if not mid or mid in known_ids:
            continue
        # 服务端先按标签/其他活动切分并丢弃不足一分钟的片段，再扣除仅复盘侧可见的排除区间。
        visible = [(a, b) for a, b in _subtract_spans(int(mk["start_ms"]), int(mk["end_ms"]), occupied)
                   if b - a >= 60_000]
        occupied.extend(visible)
        spans = [span for a, b in visible for span in _subtract_spans(a, b, excluded)]
        if spans:
            by_mark_id[mid] = {
                "spans": spans, "mark_id": mid, "mark_tag": mk.get("tag") or "",
                "mark_title": mk.get("title") or "", "mark_note": mk.get("note") or "",
                "scene_name": molo_llm.format_tag_label(mk.get("tag")), "stress": None,
            }

    activity = [span for item in by_mark_id.values() for span in item["spans"]]
    raw_items.extend(by_mark_id.values())
    for sc, sa, sb in scenes:
        if sc.get("private") or sc.get("mark_id"):
            continue
        v5 = sc.get("v5") if isinstance(sc.get("v5"), dict) else {}
        stress = v5.get("stress")
        for span in _subtract_spans(sa, sb, excluded + activity):
            raw_items.append({
                "spans": [span], "mark_id": "", "mark_tag": "", "mark_title": "", "mark_note": "",
                "scene_name": str(sc.get("scene") or sc.get("place") or sc.get("title") or "对话"),
                "stress": int(stress) if isinstance(stress, (int, float)) else None,
            })

    marked_cands: list[dict[str, Any]] = []
    other_cands: list[dict[str, Any]] = []
    for item in raw_items:
        item["spans"].sort()
        item["a_ms"] = item["spans"][0][0]
        item["b_ms"] = max(b for _, b in item["spans"])
        in_u = [u for u in writable_all if molo_llm.scene_contains_utterance(item, u)]
        n_utt = len(in_u)
        n_chars = sum(len(str(u.get("text") or "").strip()) for u in in_u)
        item["utt_count"] = n_utt
        item["total_chars"] = n_chars
        if item["mark_id"]:
            if n_utt >= 2 and n_chars >= 20:
                marked_cands.append(item)
        else:
            sname = item["scene_name"]
            if any(k in sname for k in ("睡", "路上")):
                continue
            if n_utt >= 6 and n_chars >= 120:
                other_cands.append(item)

    hard_mark_cap = max(max_cards, 16)
    if len(marked_cands) > hard_mark_cap:
        marked_cands.sort(key=lambda x: (x["utt_count"], x["total_chars"]), reverse=True)
        marked_cands = marked_cands[:hard_mark_cap]
    other_cands.sort(
        key=lambda x: (x["utt_count"] + (40 if (x.get("stress") or 0) >= 45 else 0), x["total_chars"]),
        reverse=True,
    )
    remain = max(0, max_cards - len(marked_cands))
    picked = [*marked_cands, *other_cands[:remain]]
    picked.sort(key=lambda x: x["a_ms"])
    for idx, p in enumerate(picked, start=1):
        p["scene_id"] = f"s{idx}"
    return picked


def _build_scene_card_records(
    raw_cards: Any,
    candidates: list[dict[str, Any]],
    writable_all: list[dict[str, Any]],
    *,
    stage: str,
    source_origin: str,
) -> list[dict[str, Any]]:
    if not isinstance(raw_cards, list) or not candidates:
        return []
    cand_by_id = {str(c.get("scene_id") or ""): c for c in candidates if c.get("scene_id")}
    records: list[dict[str, Any]] = []
    for rc in raw_cards:
        if not isinstance(rc, dict):
            continue
        sid = str(rc.get("scene_id") or "").strip()
        cand = cand_by_id.get(sid)
        if not cand:
            continue
        title = str(rc.get("title") or "").strip()[:40]
        gist = str(rc.get("gist") or "").strip()[:300]
        quote = str(rc.get("quote") or "").strip()
        quote_text = quote_who = ""
        good = str(rc.get("good") or "").strip()[:120]
        improve = str(rc.get("improve") or "").strip()[:120]
        sa, sb = int(cand["a_ms"]), int(cand["b_ms"])
        q_t_ms: Optional[int] = None
        if quote:
            for u in writable_all:
                if molo_llm.scene_contains_utterance(cand, u) and quote in str(u.get("text") or ""):
                    q_t_ms = int(u["start_ms"])
                    quote_text = quote[:120]
                    quote_who = molo_llm.utterance_speaker(u)[:24]
                    break
        if not (title or gist or quote_text or good or improve):
            continue
        records.append({
            "a_ms": sa,
            "b_ms": sb,
            "mark_id": str(cand.get("mark_id") or ""),
            "spans": cand.get("spans") or [(sa, sb)],
            "stage": stage,
            "scene_name": str(cand.get("scene_name") or ""),
            "title": title or str(cand.get("mark_title") or cand.get("scene_name") or "")[:40],
            "gist": gist,
            "quote_text": quote_text,
            "quote_who": quote_who,
            "quote_t_ms": q_t_ms,
            "good": good,
            "improve": improve,
            "source_origin": source_origin,
        })
    return records


def _supersede_changed_marks(conn, date_str, stage, ts):
    key = f"{date_str}:{stage}"
    conn.execute("update stage_runs set status='superseded', updated_ms=? where run_key=?", (ts, key))
    conn.execute(
        "insert into pending_stage_queue(queue_key,date,stage,reason,status,created_ms,updated_ms) "
        "values(?,?,?,'marks_changed','pending',?,?) on conflict(queue_key) do update set "
        "status='pending',reason=excluded.reason,updated_ms=excluded.updated_ms", (key, date_str, stage, ts, ts)
    )
    return {"ok": False, "date": date_str, "stage": stage, "status": "superseded", "reason": "marks_changed"}


def _commit_primary_stage_result(
    store: MoloStateStore,
    *,
    date_str: str,
    stage: str,
    primary_data: dict[str, Any],
    primary_hash: str,
    input_fingerprint: str,
    writable_utts: list[dict[str, Any]],
    work_supp_utts: list[dict[str, Any]],
    all_day_utts: list[dict[str, Any]],
    deferred_unverified_utts: list[dict[str, Any]],
    tail_confidence: str,
    cfg: dict[str, Any],
    source_origin: str,
    expected_marks: Optional[list[dict[str, Any]]] = None,
    scene_candidates: Optional[list[dict[str, Any]]] = None,
    fence_token: int = 0,
    lease_owner: str = "",
) -> dict[str, Any]:
    ts = now_ms()
    target_date = dt.date.fromisoformat(date_str)

    # 原始模型场景字段只用于验证。日报、二次复盘和 API 不另存未经验证的副本。
    primary_data = dict(primary_data)
    raw_cards = primary_data.pop("scene_cards", None)
    writable_all = [*writable_utts, *work_supp_utts]
    writable_by_key = {u["source_key"]: u for u in writable_all}
    all_sorted = sorted(all_day_utts, key=lambda u: (u["start_ms"], u["end_ms"]))
    prior_by_key: dict[str, dict[str, Any]] = {}
    for idx, u in enumerate(all_sorted):
        if idx > 0:
            prior_by_key[u["source_key"]] = all_sorted[idx - 1]

    covered_keys = [u["source_key"] for u in writable_all]
    covered_hashes = {u["source_key"]: [u["content_hash"], u["category"], u["bucket"]] for u in writable_all}
    run_key = f"{date_str}:{stage}"
    new_todos = 0
    explicit_todos = 0
    touched_pb_cats: list[str] = []

    with store.write_tx() as conn:
        if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts):
            return {"ok": False, "reason": "lease_fenced"}

        if expected_marks is not None and store.day_marks_in_tx(conn, date_str) != expected_marks:
            return _supersede_changed_marks(conn, date_str, stage, ts)

        # P1-05 & P1-06 FIX: Clear stale second_opinion whenever primary_hash changes, AND accumulate revision history!
        if stage == "correction_delta":
            prev_cd = conn.execute("select primary_json from stage_runs where run_key=?", (run_key,)).fetchone()
            prev_revs: list[dict[str, Any]] = []
            if prev_cd and prev_cd["primary_json"]:
                try:
                    prev_obj = json.loads(prev_cd["primary_json"])
                    if isinstance(prev_obj, dict):
                        if isinstance(prev_obj.get("revisions"), list):
                            prev_revs = list(prev_obj["revisions"])
                        elif prev_obj.get("headline") or prev_obj.get("life_headline"):
                            prev_revs = [{
                                "headline": prev_obj.get("life_headline") or prev_obj.get("headline") or "",
                                "highlights": prev_obj.get("highlights") or [],
                                "work_supplement": prev_obj.get("work_supplement") or [],
                                "growth_insights": prev_obj.get("growth_insights") or [],
                                "deleted_source_keys": prev_obj.get("deleted_source_keys") or [],
                            }]
                except ValueError:
                    prev_revs = []
            cur_rev_entry = {
                "headline": primary_data.get("life_headline") or primary_data.get("headline") or "",
                "highlights": primary_data.get("highlights") or [],
                "work_supplement": primary_data.get("work_supplement") or [],
                "growth_insights": primary_data.get("growth_insights") or [],
                "deleted_source_keys": primary_data.get("deleted_source_keys") or [],
                "ts": ts,
            }
            primary_data = {**primary_data, "revisions": [*prev_revs[-19:], cur_rev_entry]}

        conn.execute(
            "insert into stage_runs("
            "run_key, date, stage, status, input_fingerprint, primary_hash, primary_json, "
            "covered_source_keys_json, covered_hashes_json, tail_confidence, bark_notified, created_ms, updated_ms"
            ") values(?,?,?,'done',?,?,?,?,?,?,0,?,?) "
            "on conflict(run_key) do update set status='done', input_fingerprint=excluded.input_fingerprint, "
            "second_opinion_json=case when stage_runs.primary_hash!=excluded.primary_hash then null else stage_runs.second_opinion_json end, "
            "second_opinion_primary_hash=case when stage_runs.primary_hash!=excluded.primary_hash then '' else stage_runs.second_opinion_primary_hash end, "
            "primary_hash=excluded.primary_hash, primary_json=excluded.primary_json, "
            "covered_source_keys_json=excluded.covered_source_keys_json, "
            "covered_hashes_json=excluded.covered_hashes_json, "
            "tail_confidence=excluded.tail_confidence, updated_ms=excluded.updated_ms",
            (
                run_key, date_str, stage, input_fingerprint, primary_hash,
                json.dumps(primary_data, ensure_ascii=False),
                json.dumps(covered_keys, ensure_ascii=False),
                json.dumps(covered_hashes, ensure_ascii=False),
                tail_confidence, ts, ts,
            ),
        )

        # P1-05 FIX: Record cumulative per-source consumption ledger (NEVER overwritten by later correction rounds!)
        for u in writable_all:
            conn.execute(
                "insert into stage_consumed_utterances("
                "date, source_key, content_hash, category, bucket, deleted, consumed_by_stage, updated_ms"
                ") values(?,?,?,?,?,0,?,?) "
                "on conflict(date, source_key) do update set content_hash=excluded.content_hash, "
                "category=excluded.category, bucket=excluded.bucket, deleted=0, "
                "consumed_by_stage=excluded.consumed_by_stage, updated_ms=excluded.updated_ms",
                (date_str, u["source_key"], u["content_hash"], u["category"], u["bucket"], stage, ts),
            )
        for dkey_del in (primary_data.get("deleted_source_keys") or []):
            conn.execute(
                "update stage_consumed_utterances set deleted=1, consumed_by_stage=?, updated_ms=? "
                "where date=? and source_key=?",
                (stage, ts, date_str, str(dkey_del)),
            )
        # P1-06 FIX: If ALL sources of an earlier stage have been deleted/hidden, mark that prior stage 'superseded_deleted'!
        if primary_data.get("deleted_source_keys"):
            del_set = set(map(str, primary_data["deleted_source_keys"]))
            _invalidate_scene_sources(conn, date_str, del_set)
            del_set.update(r[0] for r in conn.execute(
                "select source_key from stage_consumed_utterances where date=? and deleted=1", (date_str,)
            ))
            for prev_sr in conn.execute(
                "select run_key, stage, covered_source_keys_json from stage_runs where date=? and stage!='correction_delta' and status='done'",
                (date_str,),
            ).fetchall():
                try:
                    prev_keys = set(json.loads(prev_sr["covered_source_keys_json"] or "[]"))
                except ValueError:
                    prev_keys = set()
                if prev_keys and prev_keys.issubset(del_set):
                    store.delete_scene_cards_for_stage_in_tx(conn, date_str, prev_sr["stage"])
                    conn.execute(
                        "update stage_runs set status='superseded_deleted', updated_ms=? where run_key=?",
                        (ts, prev_sr["run_key"]),
                    )

        # 1. Reconcile reminder_actions FIRST (strict source & intent & reschedule support)
        actions = primary_data.get("reminder_actions") or []
        if source_origin != "codex_primary":
            actions = [a for a in actions if isinstance(a, dict) and a.get("action") == "cancel"]
        _reconcile_cancel_events_in_tx(conn, date_str, actions, writable_by_key, ts, cfg, store)

        # 2. Load verified chronological cancel/reschedule events (ONLY needs_manual_confirm=0!)
        all_verified_events = [
            dict(r)
            for r in conn.execute(
                "select * from todo_cancel_events where date=? and needs_manual_confirm=0 "
                "order by coalesce(nullif(source_start_ms, 0), source_time_ms) asc, created_ms asc",
                (date_str,),
            ).fetchall()
        ]
        cancel_events = [e for e in all_verified_events if str(e.get("action") or "").strip().lower() == "cancel"]

        # 3. Insert ALL todos under full P0-04 / P0-08 gate (ZERO max_per_day*2 truncation of candidates! P1-04)
        for td in (primary_data.get("todos") or [])[:500]:
            if not isinstance(td, dict):
                continue
            title = str(td.get("title") or "").strip()[:120]
            if not title:
                continue
            raw_owner = str(td.get("owner") or "").strip()
            owner = raw_owner if raw_owner in ("me", "follow_up") else "unknown"
            cat = str(td.get("category") or ("work" if stage == "work_base" else "life")).strip()
            if cat not in ("work", "life"):
                cat = "work" if stage == "work_base" else "life"
            skey = str(td.get("source_key") or "").strip()
            utt = writable_by_key.get(skey)
            actual_text = str(utt["text"]) if utt else ""
            src_hash = str(utt["content_hash"]) if utt else ""
            src_time = int(utt["start_ms"]) if utt else 0
            squote = str(td.get("source_quote") or "").strip()[:200]

            commit_lvl, gate_rsn = molo_reminders.evaluate_commitment_gate(
                td,
                source_origin=source_origin,
                writable_utts_by_key=writable_by_key,
                prior_utt_by_key=prior_by_key,
                cancel_events=cancel_events,
                cfg=cfg,
            )
            if commit_lvl == "explicit_me" and gate_rsn == "track_a_closed_whitelist" and utt is not None:
                prior_u = prior_by_key.get(skey)
                prior_txt = ""
                if prior_u is not None and (src_time - int(prior_u.get("end_ms") or prior_u.get("start_ms") or 0)) < 8000:
                    prior_txt = str(prior_u.get("text") or "")
                parsed_cmd = molo_reminders.parse_closed_whitelist_command(
                    actual_text, prior_txt, molo_reminders._get_whitelist(cfg)
                )
                if parsed_cmd is not None:
                    _, act_w, obj_w = parsed_cmd
                    title = molo_reminders.build_deterministic_todo_title(actual_text, act_w, obj_w)

            # P0-06 FIX: Apply chronological verified (needs_manual_confirm=0) out-of-order reschedule events!
            schedule_text = actual_text
            destination = molo_dates.clean(RESCHEDULE_INTENT_RE.split(actual_text)[-1])
            if RESCHEDULE_INTENT_RE.search(actual_text) and (
                any(isinstance(a, dict) and a.get("source_key") == skey and a.get("action") == "reschedule"
                    for a in actions) or molo_dates.DAY.search(destination) or molo_dates.CLOCK.search(destination)
            ):
                # A separate clause can contain a different new task. Never replay the move itself.
                key = molo_dates.action_key(title)
                clauses = re.split(r"[，,。;；!?！？]", actual_text)
                hits = [c for c in clauses if len(key) >= 2 and key in molo_dates.action_key(c)]
                if len(hits) != 1 or RESCHEDULE_INTENT_RE.search(hits[0]):
                    continue
                schedule_text = hits[0]
                commit_lvl = "candidate"
            eff_due_date, eff_due_time, due_kind = _spoken_due(schedule_text, target_date, cfg, title, squote)
            norm_t = molo_reminders.normalize_text(title)
            for ev in all_verified_events:
                ev_t = int(ev.get("source_start_ms") or ev.get("source_time_ms") or 0)
                if ev_t <= src_time:
                    continue
                if ev.get("target_todo_id") or str(ev.get("target_title_norm") or "") != norm_t:
                    continue
                ev_act = str(ev.get("action") or "").strip().lower()
                if ev_act == "cancel":
                    break
                elif ev_act == "reschedule" and ev.get("new_due_date"):
                    cand_d = str(ev["new_due_date"]).strip()
                    cand_t = str(ev.get("new_due_time") or "").strip()
                    try:
                        dt.date.fromisoformat(cand_d)
                        ch, cm = (int(x) for x in cand_t.split(":"))
                        if 0 <= ch <= 23 and 0 <= cm <= 59:
                            eff_due_date, eff_due_time = cand_d, f"{ch:02d}:{cm:02d}"
                            due_kind = ev.get("new_due_kind") or "clock"
                    except (ValueError, TypeError):
                        pass

            if due_kind == "unknown":
                commit_lvl, gate_rsn = "candidate", "date_needs_confirmation"
            # Retain the original Apple tag on replay after an upgrade or reschedule.
            key = molo_dates.action_key(title)
            if skey and key and any(
                molo_dates.action_key(r["title"]) == key
                for r in conn.execute("select title from todos where date=? and source_key=? and status!='stale'",
                                      (date_str, skey))
            ):
                continue
            dkey = molo_reminders.compute_todo_dedup_key(eff_due_date, owner, title, skey)
            existing = conn.execute("select todo_id from todos where dedup_key=?", (dkey,)).fetchone()
            if existing is not None:
                continue

            todo_id = f"td-{dkey[:12]}"
            pending_op = "create" if commit_lvl == "explicit_me" else None
            # P0-04 STRICT: Preserve exact field presence (NEVER synthesize missing blocking_condition=''!)
            ev_dict: dict[str, Any] = {
                "commitment_level": td.get("commitment_level"),
                "actor": td.get("actor"),
                "is_unconditional": td.get("is_unconditional"),
                "commitment_evidence_type": td.get("commitment_evidence_type"),
                "gate_reason": gate_rsn,
            }
            if "blocking_condition" in td:
                ev_dict["blocking_condition"] = td.get("blocking_condition")
            ev_json = json.dumps(ev_dict, ensure_ascii=False)
            conn.execute(
                "insert into todos("
                "todo_id, date, stage, category, owner, commitment_level, source_origin, source_key, "
                "source_content_hash, gate_evidence_json, source_time_ms, source_quote, actual_text, "
                "title, due_date, due_time, due_kind, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms"
                ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'candidate',1,'molo',?,0,?,?)",
                (
                    todo_id, date_str, stage, cat, owner, commit_lvl, source_origin, skey,
                    src_hash, ev_json, src_time, squote, actual_text,
                    title, eff_due_date, eff_due_time, due_kind, dkey, pending_op, ts,
                ),
            )
            new_todos += 1
            if commit_lvl == "explicit_me":
                explicit_todos += 1

        # 4. Playbook cards (immutable source_identity)
        touched_pb_cats = _upsert_playbook_cards_in_tx(
            conn, date_str, primary_data.get("playbook_cards") or [],
            writable_by_key, str(primary_data.get("_model") or "codex"), ts,
        )

        # 4B. Scene cards for Today timeline & detail view (piggybacked, 0 extra quota)
        store.delete_scene_cards_for_stage_in_tx(conn, date_str, stage)
        sc_records = _build_scene_card_records(
            raw_cards,
            scene_candidates or [],
            writable_all,
            stage=stage,
            source_origin=source_origin,
        )
        if sc_records:
            store.upsert_scene_cards_in_tx(conn, date_str, sc_records, ts=ts)

        # 5. P1-08: If evening ran with unverified pre-cutoff life utterances, persist them for correction_delta!
        if deferred_unverified_utts:
            conn.execute(
                "insert into pending_stage_queue(queue_key, date, stage, reason, status, created_ms, updated_ms) "
                "values(?, ?, 'correction_delta', 'deferred_pre_cutoff_life', 'pending', ?, ?) "
                "on conflict(queue_key) do update set status='pending', reason=excluded.reason, updated_ms=excluded.updated_ms",
                (f"{date_str}:correction_delta", date_str, ts, ts),
            )

        # 6. P1-10: Atomically register delivery_outbox inside THIS committing transaction!
        store.bump_outbox_in_tx(conn, f"mirror:daily/{date_str}.md", "mirror", date_str=date_str, rel_path=f"daily/{date_str}.md")
        for pcat in touched_pb_cats:
            rel_p = f"playbook/{'relationship_inbox' if pcat == 'relationship' else pcat}.md"
            store.bump_outbox_in_tx(conn, f"mirror:{rel_p}", "mirror", rel_path=rel_p)

        conn.execute(
            "update pending_stage_queue set status='done', updated_ms=? where date=? and stage=?",
            (ts, date_str, stage),
        )

    return {
        "ok": True,
        "new_todos": new_todos,
        "explicit_todos": explicit_todos,
        "touched_playbook_cats": touched_pb_cats,
    }


def merge_second_opinion_result(
    store: MoloStateStore,
    *,
    date_str: str,
    stage: str,
    second_opinion: dict[str, Any],
    fence_token: int = 0,
    lease_owner: str = "",
) -> bool:
    run_key = f"{date_str}:{stage}"
    based_hash = str(second_opinion.get("_based_on_primary_hash") or "")
    if not based_hash:
        return False
    ts = now_ms()
    with store.write_tx() as conn:
        if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts):
            return False
        row = conn.execute("select primary_hash from stage_runs where run_key=?", (run_key,)).fetchone()
        if not row or str(row["primary_hash"] or "") != based_hash:
            return False
        conn.execute(
            "update stage_runs set second_opinion_json=?, second_opinion_primary_hash=?, updated_ms=? "
            "where run_key=? and primary_hash=?",
            (json.dumps(second_opinion, ensure_ascii=False), based_hash, ts, run_key, based_hash),
        )
        store.bump_outbox_in_tx(conn, f"mirror:daily/{date_str}.md", "mirror", date_str=date_str, rel_path=f"daily/{date_str}.md")
        return True


# ==============================================================================
# Deterministic Pure Markdown Rendering & Serialized Monotonic Mirror (P1-10, P2-05)
# ==============================================================================

def _render_second_opinion_md(so: Optional[dict[str, Any]]) -> list[str]:
    if not so or so.get("status") != "done":
        return []
    out = [f"### Gemini 第二视角补充（`{so.get('_model', 'gemini-4-neon-high')}`）"]
    if so.get("blind_spots"):
        out.append("- **盲点与另一种解读**：")
        for b in so["blind_spots"]:
            out.append(f"  - {b}")
    if so.get("better_phrasings"):
        out.append("- **更圆滑 / 更有温度的替代话术**：")
        for p in so["better_phrasings"]:
            out.append(f"  - 原话：「{p.get('original') or ''}」 → 建议：「{p.get('suggested') or ''}」（{p.get('why') or ''}）")
    if so.get("long_term_takeaway"):
        out.append(f"- **长期个人成长建议**：{so['long_term_takeaway']}")
    out.append("")
    return out


def render_daily_markdown_v2(
    date_str: str,
    day_plan: dict[str, Any],
    stages: dict[str, dict[str, Any]],
    todos: list[dict[str, Any]],
    utts: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> str:
    tz = tz_from_cfg(cfg)
    sched = molo_reminders.resolve_reminder_schedule(cfg)
    rem_time = sched["summary_label"]
    tail_conf = str(day_plan.get("tail_confidence") or "provisional_tail")
    cls_qual = str(day_plan.get("classification_quality") or "gps_complete")

    # P2-05 FIX: Deterministic updated_at derived solely from authoritative DB updated_ms!
    max_ts = int(day_plan.get("updated_ms") or 0)
    for st_obj in stages.values():
        max_ts = max(max_ts, int(st_obj.get("updated_ms") or 0))
    for td in todos:
        max_ts = max(max_ts, int(td.get("updated_ms") or 0))
    upd_iso = ms_to_local_dt(max_ts, tz).isoformat(timespec="seconds") if max_ts > 0 else date_str

    lines = [
        "---",
        f"date: {date_str}",
        f"schema_version: {SCHEMA_VERSION}",
        "tags: [molo, daily-review]",
        f"tail_confidence: {tail_conf}",
        f"classification_quality: {cls_qual}",
        f"updated_at: {upd_iso}",
        "---",
        "",
        f"# {date_str} Molo 每日双视角复盘",
        "",
    ]
    if tail_conf == "provisional_tail":
        lines.append("> 注：基于手机队列清空的暂定尾包（`provisional_tail`）；如有迟到录音将自动增量纠偏。")
        lines.append("")

    active_rules = json.loads(day_plan.get("active_rules_json") or "[]")
    upcoming_rules = json.loads(day_plan.get("upcoming_rules_json") or "[]")
    if active_rules or upcoming_rules:
        lines.append("## 口头日程规则")
        for tag, rlist in (("今日生效", active_rules), ("明日生效", upcoming_rules)):
            for r in rlist:
                scope = f"{r['start_time']}-{r['end_time']}" if r.get("start_time") else "全天"
                mode_zh = "工作" if r.get("mode") == "work" else "生活"
                lines.append(f"- **{tag}**（{r['start_date']}~{r['end_date']} {scope} → **{mode_zh}**）：`{r['source_text']}`")
        lines.append("")

    ws = stages.get("work_base") or {}
    lines.append("## 一、今日工作复盘（Codex 主视角）")
    if ws.get("status") == "done" and ws.get("primary"):
        p = ws["primary"]
        if p.get("headline"):
            lines.append(f"**主线**：{p['headline']}\n")
        for sec_title, key in (
            ("核心推进与产出", "highlights"),
            ("技术研发与项目管理", "tech_and_project"),
            ("向上沟通与跨部门协同", "communication_and_org"),
            ("个人长期成长洞察", "growth_insights"),
        ):
            items = p.get(key) or []
            if items:
                lines.append(f"### {sec_title}")
                for it in items:
                    lines.append(f"- {it}")
                lines.append("")
        lines.extend(_render_second_opinion_md(ws.get("second_opinion")))
    elif ws.get("status") == "superseded_deleted":
        lines.append("- （原工作结论所依据的转写来源已全部删除或隐藏，旧结论已作废，详见第四节修订记录）\n")
    elif ws.get("status") == "empty":
        lines.append("- （今日无工作录音记录）\n")
    else:
        lines.append(f"- （状态：{ws.get('status', 'pending')}）\n")

    es = stages.get("evening_base") or {}
    lines.append("## 二、今日生活复盘 & 晚间工作补充（沟通表达教练）")
    if es.get("status") == "done" and es.get("primary"):
        p = es["primary"]
        if p.get("life_headline"):
            lines.append(f"**主线**：{p['life_headline']}\n")
        if p.get("work_supplement"):
            lines.append("### 晚间工作补充")
            for it in p["work_supplement"]:
                lines.append(f"- {it}")
            lines.append("")
        if p.get("relationship_coach"):
            lines.append("### 亲密关系沟通教练")
            for c in p["relationship_coach"]:
                if isinstance(c, dict):
                    lines.append(f"- **{c.get('scene', '沟通片段')}**")
                    if c.get("quote"):
                        lines.append(f"  - 原话：「{c['quote']}」")
                    if c.get("needs"):
                        lines.append(f"  - 双方需求：{c['needs']}")
                    if c.get("better_phrasing"):
                        lines.append(f"  - 下次可换说法：「{c['better_phrasing']}」")
                elif c:
                    lines.append(f"- {c}")
            lines.append("")
        if p.get("social_playbook"):
            lines.append("### 社交与向上表达观察")
            for it in p["social_playbook"]:
                lines.append(f"- {it}")
            lines.append("")
        if p.get("growth_insights"):
            lines.append("### 个人长期成长洞察")
            for it in p["growth_insights"]:
                lines.append(f"- {it}")
            lines.append("")
        lines.extend(_render_second_opinion_md(es.get("second_opinion")))
    elif es.get("status") == "superseded_deleted":
        lines.append("- （原生活结论所依据的转写来源已全部删除或隐藏，旧结论已作废，详见第四节修订记录）\n")
    elif es.get("status") == "empty":
        lines.append("- （今晚无生活/补充录音记录）\n")
    else:
        lines.append(f"- （状态：{es.get('status', 'pending')}）\n")

    ld = stages.get("late_delta") or {}
    if ld.get("status") == "done" and ld.get("primary"):
        p = ld["primary"]
        lines.append("## 三、22:20 后静默补齐")
        if p.get("life_headline"):
            lines.append(f"- {p['life_headline']}")
        for it in (p.get("work_supplement") or []) + (p.get("growth_insights") or []):
            lines.append(f"- {it}")
        lines.append("")

    # P1-06 FIX: Render correction_delta & cumulative deletion/revision notices explicitly in Daily Markdown!
    cd = stages.get("correction_delta") or {}
    if cd.get("status") == "done" and cd.get("primary"):
        p = cd["primary"]
        lines.append("## 四、迟到 / 精修增量纠偏与来源修订")
        if p.get("deleted_source_keys"):
            lines.append(f"> ⚠️ 注意：原有 {len(p['deleted_source_keys'])} 条来源转写已被删除或隐藏，上方早先阶段涉及相关来源的旧结论请以本节修订为准。")
            lines.append("")
        revs = p.get("revisions") if isinstance(p.get("revisions"), list) and p.get("revisions") else [p]
        for idx, rv in enumerate(revs, 1):
            hl = rv.get("life_headline") or rv.get("headline")
            if hl:
                lines.append(f"**修订 #{idx}**：{hl}")
            for it in (rv.get("highlights") or []) + (rv.get("work_supplement") or []) + (rv.get("growth_insights") or []):
                lines.append(f"- {it}")
        lines.append("")
        lines.extend(_render_second_opinion_md(cd.get("second_opinion")))

    lines.append(f"## 待办事项")
    if todos:
        badge_map = {
            "synced": "已入提醒",
            "phone_added": "手机已加入，待核对",
            "phone_revoked": "手机已撤销，待核对",
            "phone_conflict": "请核对苹果提醒事项",
            "candidate": "待确认候选",
            "revoked": "已撤销",
            "needs_recheck_source_changed": "来源变更请核对",
            "conflict_manual_edit": "手机已修改",
            "conflict_duplicate_tags": "重复冲突",
            "stale": "已过期",
        }
        for td in todos:
            mark = "x" if td["status"] == "revoked" else " "
            badge = badge_map.get(td["status"], td["status"])
            lines.append(f"- [{mark}] [{badge}] **{td['title']}** — _{td.get('due_date') or '待选日期'} {td.get('due_time') or ''} | 原话：「{td.get('source_quote', '')}」_")
    else:
        lines.append("- （无提取待办）")
    lines.append("")

    lines.append("## 原始分块转写归档")
    for label, cat_key in (("工作转写", "work"), ("生活转写", "life")):
        sub = [u for u in utts if u.get("category") == cat_key and not u.get("hide")]
        lines.append(f"### {label}（{len(sub)} 句）")
        for u in sub:
            who = "我" if u.get("who") == "me" else ("他人" if u.get("who") == "other" else "未知")
            lines.append(f"- `{u.get('time_str', '')}` **{who}**：{u.get('text', '')}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_playbook_markdown(category: str, cards: list[dict[str, Any]], tz: dt.timezone) -> str:
    titles = {
        "work": "Molo 工作经验库（研发 / 项目管理 / 组织协同）",
        "social": "Molo 社交与向上表达秘诀库",
        "relationship": "Molo 亲密关系相处经验库（仅经本人认可入库）",
        "relationship_inbox": "Molo 亲密关系待审批候选池",
    }
    max_ts = max((int(c.get("decided_ms") or c.get("created_ms") or 0) for c in cards), default=0)
    upd_iso = ms_to_local_dt(max_ts, tz).isoformat(timespec="seconds") if max_ts > 0 else "empty"
    lines = [
        "---",
        "type: molo-playbook",
        f"category: {category}",
        f"count: {len(cards)}",
        f"updated_at: {upd_iso}",
        "---",
        "",
        f"# {titles.get(category, category)}",
        "",
    ]
    if not cards:
        lines.append("（暂无沉淀条目）\n")
        return "\n".join(lines)
    for c in cards:
        ev_n = max(1, int(c.get("evidence_count") or 1))
        badge = f" · 已印证 {ev_n} 次" if (int(c.get("is_principle") or 0) or ev_n > 1) else ""
        lines.append(f"## {c['title']}（{c['date']}{' · ' + c['topic'] if c.get('topic') else ''}{badge}）")
        if c.get("actionable_rule"):
            lines.append(f"- **核心准则**：{c['actionable_rule']}")
        if c.get("insight"):
            lines.append(f"- **底层洞见**：{c['insight']}")
        ev_list: list[dict[str, Any]] = []
        raw_ev = c.get("evidence_json")
        if isinstance(raw_ev, str) and raw_ev.strip():
            try:
                parsed_ev = json.loads(raw_ev)
                if isinstance(parsed_ev, list):
                    ev_list = [x for x in parsed_ev if isinstance(x, dict)]
            except ValueError:
                ev_list = []
        if ev_list:
            lines.append(f"- **历史印证案例（{len(ev_list)} 条）**：")
            for ev in ev_list[:10]:
                q_part = f" — 「{ev.get('source_quote')}」" if ev.get("source_quote") else ""
                lines.append(f"  - `{ev.get('date', '')}` {ev.get('title', '')}{q_part}")
        elif c.get("source_quote"):
            lines.append(f"- **依据原话**：「{c['source_quote']}」")
        if c.get("source_changed_note"):
            lines.append("- _注：来源转写曾有修订_")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _record_local_rendered(store: MoloStateStore, rel: str, content_text: str, snap_desired_rev: Optional[int], dry_run: bool) -> bool:
    """P1-10 STRICT CAS: Stamp rendered_revision ONLY against the exact snap_desired_rev read in the same DB snapshot!"""
    if dry_run or snap_desired_rev is None or snap_desired_rev <= 0:
        return False
    tkey = f"mirror:{rel}"
    h = hashlib.sha256(content_text.encode("utf-8")).hexdigest()
    return store.mark_outbox_rendered(tkey, int(snap_desired_rev), h)


def _read_day_render_snapshot(store: MoloStateStore, date_str: str, output_dir: Path, cfg: dict[str, Any]) -> tuple[Optional[dict[str, Any]], dict[str, Any], list[dict[str, Any]], Optional[int]]:
    """Read day review data AND delivery_outbox.desired_revision in ONE single consistent read_tx snapshot (P1-10)."""
    tz = tz_from_cfg(cfg)
    daily_rel = f"daily/{date_str}.md"
    with store.read_tx() as conn:
        dp = conn.execute("select * from day_plans where date=?", (date_str,)).fetchone()
        s_rows = conn.execute("select * from stage_runs where date=?", (date_str,)).fetchall()
        t_rows = conn.execute("select * from todos where date=? order by updated_ms asc", (date_str,)).fetchall()
        pb_rows = conn.execute("select * from playbook_cards where date=? order by created_ms desc", (date_str,)).fetchall()
        utts = [
            dict(r)
            for r in conn.execute(
                "select * from utterance_ledger where date=? and status='active' order by start_ms asc",
                (date_str,),
            ).fetchall()
        ]
        ob_r = conn.execute("select desired_revision from delivery_outbox where target_key=?", (f"mirror:{daily_rel}",)).fetchone()
        snap_rev = int(ob_r["desired_revision"]) if ob_r is not None else None
    if dp is None and not s_rows:
        return None, {}, [], snap_rev
    for u in utts:
        u["time_str"] = ms_to_local_dt(int(u["start_ms"]), tz).strftime("%H:%M")
    stages: dict[str, dict[str, Any]] = {}
    for r in s_rows:
        p_hash = str(r["primary_hash"] or "")
        so_parsed = None
        if r["second_opinion_json"]:
            try:
                so_cand = json.loads(r["second_opinion_json"])
                if isinstance(so_cand, dict) and p_hash and str(so_cand.get("_based_on_primary_hash") or "") == p_hash:
                    so_parsed = so_cand
            except ValueError:
                so_parsed = None
        stages[r["stage"]] = {
            "status": r["status"],
            "input_fingerprint": r["input_fingerprint"],
            "primary_hash": r["primary_hash"],
            "primary": json.loads(r["primary_json"]) if r["primary_json"] else None,
            "second_opinion": so_parsed,
            "tail_confidence": r["tail_confidence"],
            "bark_notified": bool(r["bark_notified"]),
            "updated_ms": int(r["updated_ms"] or 0),
        }
    day_plan = dict(dp) if dp else {"date": date_str, "cutoff_frozen": 0}
    data = {
        "date": date_str,
        "schema_version": SCHEMA_VERSION,
        "day_plan": day_plan,
        "stages": stages,
        "todos": [dict(r) for r in t_rows],
        "playbook_cards": [dict(r) for r in pb_rows],
    }
    return data, day_plan, utts, snap_rev


def materialize_day_outputs(
    store: MoloStateStore,
    date_str: str,
    output_dir: Path,
    cfg: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    with _publish_lock(store.state_dir):
        data, day_plan, utts, snap_rev = _read_day_render_snapshot(store, date_str, output_dir, cfg)
        if data is None:
            return {"ok": False, "reason": "no_data"}

        eff_out = (output_dir / "dry_run") if dry_run else output_dir
        daily_rel = f"daily/{date_str}.md"
        daily_md_path = eff_out / daily_rel
        md_text = render_daily_markdown_v2(date_str, day_plan, data["stages"], data["todos"], utts, cfg)
        atomic_write_text(daily_md_path, md_text)
        _record_local_rendered(store, daily_rel, md_text, snap_rev, dry_run)

        rev_json_path = eff_out / f"{date_str}.review.json"
        if not dry_run and rev_json_path.exists():
            ver, _ = load_review_v1_or_v2(rev_json_path)
            if ver == 1:
                bak = rev_json_path.with_name(f"{date_str}.review.json.v1.bak")
                if not bak.exists():
                    shutil.copyfile(rev_json_path, bak)
        save_json(rev_json_path, data)

        pb_paths = _materialize_playbooks_unlocked(store, output_dir, cfg, dry_run=dry_run)
        return {"ok": True, "daily_md": str(daily_md_path), "review_json": str(rev_json_path), "playbooks": pb_paths}


def _materialize_playbooks_unlocked(
    store: MoloStateStore,
    output_dir: Path,
    cfg: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, str]:
    tz = tz_from_cfg(cfg)
    eff_out = (output_dir / "dry_run") if dry_run else output_dir
    with store.read_tx() as conn:
        rows = [
            dict(r)
            for r in conn.execute("select * from playbook_cards order by date desc, created_ms desc").fetchall()
        ]
        ob_revs = {
            r["target_key"]: int(r["desired_revision"])
            for r in conn.execute("select target_key, desired_revision from delivery_outbox where target_key like 'mirror:playbook/%'").fetchall()
        }
    buckets: dict[str, list[dict[str, Any]]] = {
        "work": [r for r in rows if r["display_category"] == "work" and r["status"] == "active"],
        "social": [r for r in rows if r["display_category"] == "social" and r["status"] == "active"],
        "relationship": [r for r in rows if r["display_category"] == "relationship" and r["status"] == "approved"],
        "relationship_inbox": [r for r in rows if r["status"] == "pending"],
    }
    paths: dict[str, str] = {}
    for cat, cards in buckets.items():
        rel = f"playbook/{cat}.md"
        dst = eff_out / rel
        pb_text = render_playbook_markdown(cat, cards, tz)
        atomic_write_text(dst, pb_text)
        _record_local_rendered(store, rel, pb_text, ob_revs.get(f"mirror:{rel}"), dry_run)
        paths[cat] = str(dst)
    return paths


def materialize_playbooks(
    store: MoloStateStore,
    output_dir: Path,
    cfg: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, str]:
    with _publish_lock(store.state_dir):
        return _materialize_playbooks_unlocked(store, output_dir, cfg, dry_run=dry_run)


def flush_delivery_outbox(
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    *,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """P1-10 + P1-NEW-01 FIX: 串行化发布锁 + 同快照版本 CAS 重渲染 + 单条损坏异常隔离！"""
    mirror_dirs = [str(d).strip() for d in ((cfg.get("paths") or {}).get("mirror_dirs") or []) if str(d).strip()]
    if dry_run:
        return []
    pending = store.pending_outbox(kind="mirror")
    if not pending:
        return []
    results: list[dict[str, Any]] = []
    with _publish_lock(store.state_dir):
        pending_now = store.pending_outbox(kind="mirror")
        for item in pending_now:
            tkey = item["target_key"]
            rel = str(item.get("rel_path") or "").strip()
            copy_rev = int(item["desired_revision"])
            src = output_dir / rel
            try:
                rend_rev = int(item.get("rendered_revision") or 0)
                rend_sha = str(item.get("rendered_sha256") or "")
                local_matches = (
                    bool(rel)
                    and src.exists()
                    and rend_rev == copy_rev
                    and bool(rend_sha)
                    and _file_sha256(src) == rend_sha
                )
                if not local_matches:
                    if rel.startswith("daily/") and item.get("date"):
                        _render_single_daily_unlocked(store, item["date"], output_dir, cfg)
                    elif rel.startswith("playbook/"):
                        _materialize_playbooks_unlocked(store, output_dir, cfg, dry_run=False)
                    elif rel.startswith("mirrors/") and rel.endswith(".md"):
                        import molo_mirror as _mm
                        mk = rel.split("/", 1)[1][:-3]
                        _mm.render_single_mirror_unlocked(store, mk, output_dir, dry_run=False, expected_rev=copy_rev)
                    with store.read_tx() as conn:
                        ref_r = conn.execute("select * from delivery_outbox where target_key=?", (tkey,)).fetchone()
                    if ref_r is not None:
                        copy_rev = int(ref_r["desired_revision"])
                        rend_rev = int(ref_r["rendered_revision"] or 0)
                        rend_sha = str(ref_r["rendered_sha256"] or "")
                        if rend_rev < copy_rev and src.exists():
                            with store.read_tx() as conn:
                                has_db_data = bool(
                                    item.get("date")
                                    and conn.execute("select 1 from day_plans where date=?", (item["date"],)).fetchone()
                                ) or rel.startswith("playbook/")
                            if has_db_data:
                                store.mark_outbox_failed(tkey, f"render_revision_mismatch:{rend_rev}<{copy_rev}")
                                results.append({"target_key": tkey, "ok": False, "error": "render_revision_mismatch"})
                                continue

                if not rel or not src.exists():
                    store.mark_outbox_failed(tkey, f"source_missing:{rel}")
                    results.append({"target_key": tkey, "ok": False, "error": "source_missing"})
                    continue

                if not mirror_dirs:
                    store.mark_outbox_delivered(tkey, copy_rev)
                    results.append({"target_key": tkey, "ok": True, "mirrors": 0})
                    continue

                all_ok = True
                last_err = ""
                for raw_dir in mirror_dirs:
                    target_root = Path(os.path.expanduser(raw_dir))
                    dst = target_root / rel
                    try:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        tmp = dst.with_name(f".{dst.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:6]}")
                        shutil.copyfile(src, tmp)
                        with tmp.open("rb") as fh:
                            os.fsync(fh.fileno())
                        with store.read_tx() as conn:
                            cur_r = conn.execute("select desired_revision from delivery_outbox where target_key=?", (tkey,)).fetchone()
                            if cur_r and int(cur_r["desired_revision"]) > copy_rev:
                                tmp.unlink(missing_ok=True)
                                all_ok = False
                                last_err = "superseded_before_replace"
                                break
                        os.replace(tmp, dst)
                    except Exception as exc:  # noqa: BLE001
                        all_ok = False
                        last_err = f"{type(exc).__name__}:{exc}"

                if all_ok:
                    store.mark_outbox_delivered(tkey, copy_rev)
                    results.append({"target_key": tkey, "rel_path": rel, "rev": copy_rev, "ok": True})
                elif last_err != "superseded_before_replace":
                    store.mark_outbox_failed(tkey, last_err)
                    results.append({"target_key": tkey, "rel_path": rel, "ok": False, "error": last_err})
            except Exception as item_exc:  # noqa: BLE001
                err_code = f"outbox_item_error:{type(item_exc).__name__}"
                store.mark_outbox_failed(tkey, err_code)
                results.append({"target_key": tkey, "rel_path": rel, "ok": False, "error": err_code})
    return results


def _render_single_daily_unlocked(store: MoloStateStore, date_str: str, output_dir: Path, cfg: dict[str, Any]) -> None:
    data, day_plan, utts, snap_rev = _read_day_render_snapshot(store, date_str, output_dir, cfg)
    if data is None:
        return
    daily_rel = f"daily/{date_str}.md"
    md_text = render_daily_markdown_v2(date_str, day_plan, data["stages"], data["todos"], utts, cfg)
    atomic_write_text(output_dir / daily_rel, md_text)
    _record_local_rendered(store, daily_rel, md_text, snap_rev, dry_run=False)
    save_json(output_dir / f"{date_str}.review.json", data)


# ==============================================================================
# v1/v2 Compatibility & Transactional Idempotent Web API Bridge (P1-11)
# ==============================================================================

def load_review_v1_or_v2(review_json_path: Path) -> tuple[int, dict[str, Any]]:
    payload = load_json(review_json_path, {})
    if not isinstance(payload, dict):
        return 0, {}
    ver = payload.get("schema_version")
    if ver is None:
        return 1, payload
    ver_int = int(ver)
    if ver_int > SCHEMA_VERSION:
        raise ValueError(f"unsupported_future_schema_version:{ver_int}")
    return ver_int, payload


def load_review_for_api(
    date_str: str,
    store: MoloStateStore,
    output_dir: Path,
    cfg: dict[str, Any],
) -> Optional[dict[str, Any]]:
    with store.read_tx() as conn:
        dp = conn.execute("select * from day_plans where date=?", (date_str,)).fetchone()
        s_rows = conn.execute("select * from stage_runs where date=?", (date_str,)).fetchall()
        t_rows = conn.execute("select * from todos where date=? order by updated_ms asc", (date_str,)).fetchall()
        moves = conn.execute("select target_todo_id,target_title_norm from todo_cancel_events "
                             "where date=? and action='reschedule' and needs_manual_confirm=0", (date_str,)).fetchall()
        pb_rows = conn.execute("select * from playbook_cards where date=? order by created_ms desc", (date_str,)).fetchall()

    if dp is None and not s_rows:
        legacy_path = output_dir / f"{date_str}.review.json"
        if not legacy_path.exists():
            return None
        ver, legacy = load_review_v1_or_v2(legacy_path)
        if ver == 1:
            rev = legacy.get("review") or {}
            return {
                "date": date_str,
                "schema_version": 1,
                "day_plan": {"date": date_str, "classification_quality": "legacy", "tail_confidence": "legacy"},
                "stages": {
                    "work_base": {"status": "done", "primary": {"headline": "历史 v1 归档", "highlights": rev.get("work_summary") or []}, "second_opinion": None, "tail_confidence": "legacy"},
                    "evening_base": {"status": "done", "primary": {"life_headline": "历史 v1 归档", "growth_insights": rev.get("life_summary") or []}, "second_opinion": None, "tail_confidence": "legacy"},
                },
                "todos": [
                    {"todo_id": f"v1-{i}", "title": td.get("title", ""), "category": td.get("category", "work"), "due_date": "", "due_time": "08:00", "status": "legacy_readonly", "source_quote": td.get("quote", ""), "version": 1}
                    for i, td in enumerate(rev.get("tomorrow_todos") or [])
                ],
                "playbook_cards": [],
            }
        return legacy

    stages: dict[str, dict[str, Any]] = {}
    for r in s_rows:
        st = r["stage"]
        p_hash = str(r["primary_hash"] or "")
        so_parsed = None
        if r["second_opinion_json"]:
            try:
                so_cand = json.loads(r["second_opinion_json"])
                # P1-06 FIX: API read MUST verify second_opinion matches current primary_hash!
                if isinstance(so_cand, dict) and p_hash and str(so_cand.get("_based_on_primary_hash") or "") == p_hash:
                    so_parsed = so_cand
            except ValueError:
                so_parsed = None
        stages[st] = {
            "status": r["status"],
            "input_fingerprint": r["input_fingerprint"],
            "primary_hash": r["primary_hash"],
            "primary": json.loads(r["primary_json"]) if r["primary_json"] else None,
            "second_opinion": so_parsed,
            "tail_confidence": r["tail_confidence"],
            "bark_notified": bool(r["bark_notified"]),
            "updated_ms": int(r["updated_ms"] or 0),
        }

    return {
        "date": date_str,
        "schema_version": SCHEMA_VERSION,
        "day_plan": dict(dp) if dp else {"date": date_str, "cutoff_frozen": 0},
        "stages": stages,
        "todos": [dict(r, phone_plan=molo_reminders.phone_plan(dict(r), cfg, any(
            m[0] == r["todo_id"] or (not m[0] and m[1] and m[1] == molo_reminders.normalize_text(r["title"])) for m in moves
        )), phone_choice=molo_reminders.phone_plan(dict(r), cfg, for_selection=True)) for r in t_rows],
        "playbook_cards": [dict(r) for r in pb_rows],
        "context_marks": store.list_context_marks(date_str),
        "speaker_personas": store.list_speaker_personas(),
    }


def apply_playbook_card_action(
    *,
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    card_id: str,
    action: str,
    expected_version: int,
    idem_key: str,
    edits: Optional[dict[str, Any]] = None,
) -> tuple[int, dict[str, Any]]:
    endpoint = "playbook_action"
    edits_norm = {
        k: str(v).strip()
        for k, v in (edits or {}).items()
        if k in ("title", "insight", "actionable_rule", "topic", "display_category") and v is not None
    }
    req_hash = molo_llm.sha256_short(
        f"{endpoint}|{card_id}|{action}|{expected_version}|{json.dumps(edits_norm, sort_keys=True, ensure_ascii=False)}",
        20,
    )
    ts = now_ms()
    norm_action = "dismiss" if action == "delete" else action

    # P1-11 FIX: Claim idempotency + mutate card + bump outbox in ONE atomic transaction!
    with store.write_tx() as conn:
        claim_st, code, cached_body = store.claim_idempotency_in_tx(conn, idem_key, endpoint, req_hash)
        if claim_st == "replay":
            return code, cached_body
        if claim_st == "conflict":
            return code, cached_body

        row = conn.execute("select * from playbook_cards where card_id=?", (card_id,)).fetchone()
        if row is None:
            conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
            return 404, {"error": "card_not_found", "card_id": card_id}
        if int(row["version"]) != expected_version:
            conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
            return 409, {"error": "version_conflict", "current_version": int(row["version"])}

        if norm_action == "approve":
            if row["status"] != "pending":
                conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                return 409, {"error": "card_not_pending", "status": row["status"]}
            new_status = "approved" if row["display_category"] == "relationship" else "active"
            conn.execute(
                "update playbook_cards set status=?, decided_ms=?, version=version+1 where card_id=? and version=?",
                (new_status, ts, card_id, expected_version),
            )
        elif norm_action == "dismiss":
            if row["status"] == "dismissed":
                conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                return 409, {"error": "card_already_dismissed", "status": row["status"]}
            new_status = "dismissed"
            conn.execute(
                "update playbook_cards set status=?, decided_ms=?, version=version+1 where card_id=? and version=?",
                (new_status, ts, card_id, expected_version),
            )
        elif norm_action == "edit":
            new_title = edits_norm.get("title") or row["title"]
            new_insight = edits_norm.get("insight") or row["insight"]
            new_rule = edits_norm.get("actionable_rule") if "actionable_rule" in edits_norm else row["actionable_rule"]
            new_topic = edits_norm.get("topic") if "topic" in edits_norm else row["topic"]
            new_cat = edits_norm.get("display_category") if edits_norm.get("display_category") in ("work", "social", "relationship") else row["display_category"]
            new_status = row["status"]
            if new_status == "active" and new_cat == "relationship":
                new_status = "approved"
            elif new_status == "approved" and new_cat in ("work", "social"):
                new_status = "active"
            conn.execute(
                "update playbook_cards set title=?, insight=?, actionable_rule=?, topic=?, display_category=?, status=?, manual_edited=1, version=version+1 "
                "where card_id=? and version=?",
                (new_title, new_insight, new_rule, new_topic, new_cat, new_status, card_id, expected_version),
            )
        else:
            conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
            return 400, {"error": "invalid_action"}

        new_ver = expected_version + 1
        for rel_pb in (
            "playbook/work.md",
            "playbook/social.md",
            "playbook/relationship.md",
            "playbook/relationship_inbox.md",
        ):
            store.bump_outbox_in_tx(conn, f"mirror:{rel_pb}", "mirror", rel_path=rel_pb)
        body = {"ok": True, "card_id": card_id, "status": new_status, "version": new_ver}
        conn.execute(
            "update api_idempotency set state='completed', status_code=200, response_json=? where idem_key=?",
            (json.dumps(body, ensure_ascii=False), idem_key),
        )

    materialize_playbooks(store, output_dir, cfg, dry_run=False)
    flush_delivery_outbox(store, cfg, output_dir, dry_run=False)
    return 200, body


def apply_todo_action(
    *,
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    todo_id: str,
    action: str,
    expected_version: int,
    idem_key: str,
    apple_exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
    now_dt: Optional[dt.datetime] = None,
    chosen_due: str = "",
) -> tuple[int, dict[str, Any]]:
    endpoint = "todo_action"
    payload = f"{endpoint}|{todo_id}|{action}|{expected_version}"
    if chosen_due:
        payload += "|" + chosen_due
    req_hash = molo_llm.sha256_short(payload, 20)
    ts = now_ms()
    todo_date = ""
    op_ref = f"apiop-{uuid.uuid4().hex[:10]}"
    recover_mode = False
    saved_op_tok = ""

    # P1-11 FIX: Claim idempotency as 'accepted' bound to op_ref + todo_op_results + mutate todo + bump outbox in ONE atomic tx!
    with store.write_tx() as conn:
        claim_st, code, cached_body = store.claim_idempotency_in_tx(
            conn, idem_key, endpoint, req_hash, initial_state="accepted", op_token=op_ref, initial_status_code=202
        )
        if claim_st == "replay":
            return code, cached_body
        if claim_st == "conflict":
            return code, cached_body
        if claim_st == "recover":
            recover_mode = True
            saved_op_tok = str(cached_body.get("op_token") or "")
            r_cur = conn.execute("select date from todos where todo_id=?", (todo_id,)).fetchone()
            todo_date = str(r_cur["date"] or "") if r_cur else ""
        else:
            row = conn.execute("select * from todos where todo_id=?", (todo_id,)).fetchone()
            if row is None:
                conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                return 404, {"error": "todo_not_found", "todo_id": todo_id}
            if int(row["version"]) != expected_version:
                conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                return 409, {"error": "version_conflict", "current_version": int(row["version"])}
            cur_st = row["status"]
            if cur_st == "syncing":
                conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                return 409, {"error": "todo_syncing_in_progress"}
            todo_date = row["date"]

            if action == "promote":
                if cur_st not in ("candidate", "revoked", "failed"):
                    conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                    return 409, {"error": "cannot_promote_status", "status": cur_st}
                due_day, due_kind = row["due_date"], row["due_kind"]
                if due_kind == "unknown" or chosen_due:
                    try:
                        tz = dt.timezone(dt.timedelta(hours=float(cfg.get("timezone_offset_hours", 8))))
                        selected = dt.datetime.strptime(chosen_due, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
                        if (selected.strftime("%Y-%m-%d %H:%M") != chosen_due or due_kind != "unknown"
                                or selected <= (now_dt or dt.datetime.now(tz)).astimezone(tz)):
                            raise ValueError
                    except (ValueError, TypeError):
                        conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                        return 400, {"error": "请选择未来的提醒日期和时间"}
                    due_day, due_kind = chosen_due[:10], "clock"
                try:
                    due_d_obj = dt.date.fromisoformat(str(due_day or ""))
                except ValueError:
                    due_d_obj = None
                sched = molo_reminders.resolve_reminder_schedule(cfg, target_date=due_d_obj)
                cur_due_time = chosen_due[11:] if chosen_due else str(row["due_time"] or "").strip()
                norm_t = molo_reminders.normalize_text(str(row["title"] or ""))
                has_resched_ev = conn.execute(
                    "select 1 from todo_cancel_events where date=? and action='reschedule' and needs_manual_confirm=0 "
                    "and (target_todo_id=? or (coalesce(target_todo_id,'')='' and target_title_norm!='' and target_title_norm=?)) limit 1",
                    (todo_date, todo_id, norm_t),
                ).fetchone() is not None
                # 仅当存在已验证的明确改期事件时保留改期时间；其余候选一律套用用户当前提醒配置（避免改完周末时间后旧候选过期）
                next_due_time = cur_due_time if ((has_resched_ev or due_kind == "clock") and cur_due_time) else sched["apple_due_time"]
                conn.execute(
                    "update todos set pending_op='create', api_op_token=?, manual_locked=1, commitment_level='explicit_me', "
                    "owner='me', due_date=?, due_kind=?, due_time=?, conflict_reason=null, version=version+1, updated_ms=? where todo_id=? and version=?",
                    (op_ref, due_day, due_kind, next_due_time, ts, todo_id, expected_version),
                )
                store.record_todo_op_result_in_tx(
                    conn, op_ref, todo_id, action, state="pending", status_code=202,
                    body={"ok": True, "accepted": True, "todo_id": todo_id, "action": action},
                )
            elif action == "revoke":
                if cur_st not in ("synced", "needs_recheck_source_changed", "conflict_manual_edit"):
                    conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                    return 409, {"error": "cannot_revoke_status", "status": cur_st}
                if row["apple_reminder_id"]:
                    conn.execute(
                        "update todos set pending_op='revoke', api_op_token=?, manual_locked=1, version=version+1, updated_ms=? "
                        "where todo_id=? and version=?",
                        (op_ref, ts, todo_id, expected_version),
                    )
                    store.record_todo_op_result_in_tx(
                        conn, op_ref, todo_id, action, state="pending", status_code=202,
                        body={"ok": True, "accepted": True, "todo_id": todo_id, "action": action},
                    )
                else:
                    conn.execute(
                        "update todos set status='revoked', pending_op=null, api_op_token=?, manual_locked=1, version=version+1, updated_ms=? "
                        "where todo_id=? and version=?",
                        (op_ref, ts, todo_id, expected_version),
                    )
                    rev_row = conn.execute("select * from todos where todo_id=?", (todo_id,)).fetchone()
                    store.record_todo_op_result_in_tx(
                        conn, op_ref, todo_id, action, state="done", status_code=200,
                        body={"ok": True, "pending_retry": False, "todo": dict(rev_row) if rev_row else {}, "message": "已撤销提醒"},
                    )
            else:
                conn.execute("delete from api_idempotency where idem_key=?", (idem_key,))
                return 400, {"error": "invalid_action"}

            if todo_date:
                store.bump_outbox_in_tx(conn, f"mirror:daily/{todo_date}.md", "mirror", date_str=todo_date, rel_path=f"daily/{todo_date}.md")
            store.update_idempotency_in_tx(
                conn, idem_key, endpoint, state="accepted", status_code=202,
                body={"ok": True, "accepted": True, "todo_id": todo_id, "action": action, "op_token": op_ref},
                op_token=op_ref,
            )

    eff_op_tok = saved_op_tok if recover_mode else op_ref

    # P1-11 FIX: On recovery, check persisted todo_op_results(eff_op_tok) FIRST so later user actions NEVER corrupt original replay!
    if recover_mode and eff_op_tok:
        op_res_pre = store.get_todo_op_result(eff_op_tok)
        if op_res_pre and op_res_pre["state"] == "done":
            sc_saved = int(op_res_pre["status_code"])
            body_saved = json.loads(op_res_pre["body_json"] or "{}")
            body_saved["recovered"] = True
            store.finalize_idempotency(idem_key, endpoint, sc_saved, body_saved, state="completed")
            return sc_saved, body_saved

    # Execute or reconcile Apple Reminders op outside SQLite lock
    molo_reminders.sync_pending_apple_ops(store, cfg, dry_run=False, now_dt=now_dt, exec_fn=apple_exec_fn)

    # Check if sync_pending_apple_ops recorded an exact terminal outcome for our bound op_token!
    op_res_post = store.get_todo_op_result(eff_op_tok) if eff_op_tok else None
    if todo_date:
        materialize_day_outputs(store, todo_date, output_dir, cfg, dry_run=False)
        flush_delivery_outbox(store, cfg, output_dir, dry_run=False)

    if op_res_post and op_res_post["state"] == "done":
        sc = int(op_res_post["status_code"])
        body = json.loads(op_res_post["body_json"] or "{}")
        body["recovered"] = recover_mode
        store.finalize_idempotency(idem_key, endpoint, sc, body, state="completed")
        return sc, body

    with store.read_tx() as conn:
        updated = conn.execute("select * from todos where todo_id=?", (todo_id,)).fetchone()
        todo_obj = dict(updated) if updated else {}

    st_now = str(todo_obj.get("status") or "")
    c_reason = str(todo_obj.get("conflict_reason") or "")
    pending_still = bool(todo_obj.get("pending_op"))
    if action == "promote" and st_now == "synced":
        sc, ok, msg = 200, True, "已加入提醒"
    elif action == "revoke" and st_now == "revoked":
        sc, ok, msg = 200, True, "已撤销提醒"
    elif st_now in ("conflict_manual_edit", "conflict_duplicate_tags", "needs_recheck_source_changed", "stale"):
        sc, ok, msg = 409, False, f"提醒冲突需人工确认（{c_reason or st_now}）"
    elif st_now in ("disabled", "skipped_past") or c_reason == "daily_limit_reached":
        sc, ok, msg = 422, False, f"未执行 Apple 提醒（{c_reason or st_now}）"
    elif pending_still or st_now == "failed":
        sc, ok, msg = 503, False, f"操作已登记但 Apple 同步待重试（{c_reason or st_now}）"
    else:
        sc, ok, msg = 409, False, f"操作未完成，当前状态：{st_now}"

    body = {"ok": ok, "recovered": recover_mode, "pending_retry": pending_still, "todo": todo_obj, "message": msg}
    # P1-11 FIX: On transient 503 retryable failure, keep state='accepted' so retry after background success returns 200!
    final_state = "accepted" if sc == 503 else "completed"
    store.finalize_idempotency(idem_key, endpoint, sc, body, state=final_state)
    return sc, body


# ==============================================================================
# High-Level Stage Pipeline & Formal CLI (P1-07)
# ==============================================================================

def run_stage_pipeline(
    *,
    store: MoloStateStore,
    date_str: str,
    stage: str,
    cfg: dict[str, Any],
    day_data: dict[str, Any],
    track_points: list[dict[str, Any]],
    output_dir: Path,
    rules: list[dict[str, Any]],
    work_cutoff_ms: Optional[int],
    cutoff_reason: str = "manual",
    verified_from_ms: Optional[int] = None,
    verified_to_ms: Optional[int] = None,
    classification_quality: str = "gps_complete",
    tail_confidence: str = "provisional_tail",
    dry_run: bool = False,
    force_mock_llm: bool = False,
    run_second_opinion: bool = False,
    fence_token: int = 0,
    lease_owner: str = "",
    now_dt: Optional[dt.datetime] = None,
    recheck_snapshot_fn: Optional[Callable[[], tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]]] = None,
    recheck_day_fn: Optional[Callable[[], dict[str, Any]]] = None,
    recheck_readiness_fn: Optional[Callable[[], dict[str, Any]]] = None,
    llm_runner_fn: Optional[Callable[[list[str], str, bool, int, dict[str, str]], tuple[int, str, str]]] = None,
    apple_exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    tz = tz_from_cfg(cfg)
    now = now_dt.astimezone(tz) if now_dt is not None else dt.datetime.now(tz)
    quota_day_key = now.date().isoformat()
    target_date = dt.date.fromisoformat(date_str)
    tomorrow_str = (target_date + dt.timedelta(days=1)).isoformat()
    vo_enabled = bool(cfg["classification"]["voice_overrides"].get("enabled", True))
    active_today = effective_rules_for_date(date_str, rules, enabled=vo_enabled)
    active_tomorrow = effective_rules_for_date(tomorrow_str, rules, enabled=vo_enabled)

    # 1. Normalize & sync utterance ledger (with fencing!)
    utts = normalize_day_utterances(date_str, day_data, track_points, rules, cfg, work_cutoff_ms=work_cutoff_ms)
    diff = sync_utterance_ledger(store, date_str, utts, fence_token=fence_token, lease_owner=lease_owner)
    if not diff.get("ok"):
        return {"ok": False, "date": date_str, "stage": stage, "status": "lease_fenced"}

    # P1-05 FIX: Read CUMULATIVE consumed utterances from stage_consumed_utterances (+ fallback stage_runs for compat)
    covered_hashes: dict[str, list[str]] = {}
    deleted_consumed_keys: list[str] = []
    day_marks = store.list_context_marks(date_str)
    excluded_spans = _excluded_spans(day_data, day_marks)
    if stage == "correction_delta":
        with store.read_tx() as conn:
            for r in conn.execute(
                "select covered_hashes_json from stage_runs where date=? and status='done'",
                (date_str,),
            ).fetchall():
                try:
                    covered_hashes.update(json.loads(r["covered_hashes_json"] or "{}"))
                except ValueError:
                    pass
            for r in conn.execute(
                "select source_key, content_hash, category, bucket, deleted from stage_consumed_utterances where date=?",
                (date_str,),
            ).fetchall():
                if int(r["deleted"] or 0):
                    covered_hashes.pop(r["source_key"], None)
                else:
                    covered_hashes[r["source_key"]] = [r["content_hash"], r["category"], r["bucket"]]
        active_clean_keys = {u["source_key"] for u in utts if _reviewable(u) and not _overlaps_exclusion(u, excluded_spans)}
        deleted_consumed_keys = sorted(k for k in covered_hashes.keys() if k not in active_clean_keys)

    writable_utts_raw, work_supp_utts_raw, context_utts_raw, deferred_unverified = get_stage_utterances(
        stage, utts,
        work_cutoff_ms=work_cutoff_ms,
        verified_from_ms=verified_from_ms,
        verified_to_ms=verified_to_ms,
        covered_hashes=covered_hashes,
    )

    # Phase 1C FIX #6: Load context marks & personas BEFORE fingerprint & empty check so excluded (entertainment) spans
    # are consistently filtered from stage_fp, empty-stage check, LLM input, coverage ledger, and Gemini!
    speaker_personas = store.list_speaker_personas()
    speaker_name_map = molo_llm.speaker_labels(speaker_personas)
    marks_fp = molo_llm.sha256_short(
        json.dumps(
            [[m["mark_id"], m["start_ms"], m.get("end_ms"), m["tag"], m.get("location", ""), m["title"], m["note"], m["exclude_from_review"]] for m in day_marks],
            ensure_ascii=False, separators=(",", ":"),
        ),
        12,
    ) if day_marks else ""

    def _enrich_and_filter(items: list[dict[str, Any]], ex_spans: list[tuple[int, int]]) -> list[dict[str, Any]]:
        out_u: list[dict[str, Any]] = []
        for u in items:
            if _overlaps_exclusion(u, ex_spans):
                continue
            who_id = str(u.get("who") or "")
            if who_id and who_id in speaker_name_map:
                u = {**u, "who_name": speaker_name_map[who_id]}
            out_u.append(u)
        return out_u

    writable_utts = _enrich_and_filter(writable_utts_raw, excluded_spans)
    work_supp_utts = _enrich_and_filter(work_supp_utts_raw, excluded_spans)
    context_utts = _enrich_and_filter(context_utts_raw, excluded_spans)
    deferred_unverified = _enrich_and_filter(deferred_unverified, excluded_spans)

    def _calc_fp_for_utts(
        all_u: list[dict[str, Any]],
        w_u: list[dict[str, Any]],
        s_u: list[dict[str, Any]],
        c_u: list[dict[str, Any]],
        d_u: list[dict[str, Any]],
        m_fp: str = "",
    ) -> str:
        s_all = sorted(all_u, key=lambda u: (u["start_ms"], u["end_ms"]))
        w_keys = {u["source_key"] for u in [*w_u, *s_u]}
        priors = [
            s_all[i - 1]
            for i in range(1, len(s_all))
            if s_all[i]["source_key"] in w_keys and (s_all[i]["start_ms"] - s_all[i - 1]["end_ms"]) < 8000
        ]
        raw_in_int = [
            u for u in s_all
            if (verified_from_ms is None or u["start_ms"] >= verified_from_ms)
            and (verified_to_ms is None or u["start_ms"] < verified_to_ms)
        ]
        base_fp = compute_stage_fingerprint(w_u, s_u, priors, raw_in_int, c_u, d_u)
        return molo_llm.sha256_short(f"{base_fp}|{m_fp}", 20) if m_fp else base_fp

    stage_fp = _calc_fp_for_utts(utts, writable_utts, work_supp_utts, context_utts, deferred_unverified, marks_fp)
    day_rev_fp = compute_day_fingerprint(day_data)

    def _precommit_gate_ok() -> Optional[dict[str, Any]]:
        """P0-07 FIX: Unified pre-commit gate for BOTH done AND empty stages (checks audio_ready, track_ready & full fingerprint)."""
        if recheck_readiness_fn is not None:
            rd_now = recheck_readiness_fn()
            track_degraded = (classification_quality == "gps_complete") and (rd_now.get("track_ready") is False)
            if not rd_now or not rd_now.get("audio_ready") or track_degraded:
                rsn = "readiness_track_degraded_before_commit" if track_degraded else "readiness_lost_before_commit"
                ts_g = now_ms()
                with store.write_tx() as conn:
                    if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts_g):
                        return {"ok": False, "date": date_str, "stage": stage, "status": "lease_fenced"}
                    conn.execute("update stage_runs set status='superseded', updated_ms=? where run_key=?", (ts_g, f"{date_str}:{stage}"))
                    conn.execute(
                        "insert into pending_stage_queue(queue_key, date, stage, reason, status, created_ms, updated_ms) "
                        "values(?, ?, ?, ?, 'pending', ?, ?) "
                        "on conflict(queue_key) do update set status='pending', reason=excluded.reason, updated_ms=excluded.updated_ms",
                        (f"{date_str}:{stage}", date_str, stage, rsn, ts_g, ts_g),
                    )
                return {"ok": False, "date": date_str, "stage": stage, "status": "superseded", "reason": rsn}

        if recheck_snapshot_fn is not None or recheck_day_fn is not None:
            if recheck_snapshot_fn is not None:
                fresh_day, fresh_track, fresh_rules = recheck_snapshot_fn()
            else:
                fresh_day = recheck_day_fn()  # type: ignore[misc]
                fresh_track, fresh_rules = track_points, rules
            fresh_utts = normalize_day_utterances(date_str, fresh_day, fresh_track, fresh_rules, cfg, work_cutoff_ms=work_cutoff_ms)
            fw_raw, fs_raw, fc_raw, fd_u = get_stage_utterances(
                stage, fresh_utts,
                work_cutoff_ms=work_cutoff_ms,
                verified_from_ms=verified_from_ms,
                verified_to_ms=verified_to_ms,
                covered_hashes=covered_hashes,
            )
            fresh_marks = store.list_context_marks(date_str)
            fresh_ex = _excluded_spans(fresh_day, fresh_marks)
            fresh_m_fp = molo_llm.sha256_short(
                json.dumps(
                    [[m["mark_id"], m["start_ms"], m.get("end_ms"), m["tag"], m.get("location", ""), m["title"], m["note"], m["exclude_from_review"]] for m in fresh_marks],
                    ensure_ascii=False, separators=(",", ":"),
                ),
                12,
            ) if fresh_marks else ""
            fw = _enrich_and_filter(fw_raw, fresh_ex)
            fs = _enrich_and_filter(fs_raw, fresh_ex)
            fc = _enrich_and_filter(fc_raw, fresh_ex)
            fd_u = _enrich_and_filter(fd_u, fresh_ex)
            fresh_fp = _calc_fp_for_utts(fresh_utts, fw, fs, fc, fd_u, fresh_m_fp)
            if fresh_fp != stage_fp or fresh_ex != excluded_spans:
                ts_g = now_ms()
                with store.write_tx() as conn:
                    if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts_g):
                        return {"ok": False, "date": date_str, "stage": stage, "status": "lease_fenced"}
                    conn.execute("update stage_runs set status='superseded', updated_ms=? where run_key=?", (ts_g, f"{date_str}:{stage}"))
                    conn.execute(
                        "insert into pending_stage_queue(queue_key, date, stage, reason, status, created_ms, updated_ms) "
                        "values(?, ?, ?, 'input_changed_during_llm', 'pending', ?, ?) "
                        "on conflict(queue_key) do update set status='pending', reason=excluded.reason, updated_ms=excluded.updated_ms",
                        (f"{date_str}:{stage}", date_str, stage, ts_g, ts_g),
                    )
                return {"ok": False, "date": date_str, "stage": stage, "status": "superseded", "reason": "input_changed_during_llm"}
        return None

    # 2. Freeze day plan & stage atomically
    froze = freeze_day_plan_and_stage(
        store, date_str=date_str, stage=stage,
        work_cutoff_ms=work_cutoff_ms, cutoff_reason=cutoff_reason,
        input_fingerprint=stage_fp, day_rev_fp=day_rev_fp,
        classification_quality=classification_quality, tail_confidence=tail_confidence,
        active_rules=active_today, upcoming_rules=active_tomorrow,
        fence_token=fence_token, lease_owner=lease_owner,
    )
    if not froze:
        return {"ok": False, "date": date_str, "stage": stage, "status": "lease_fenced"}

    # 3A. P1-06 FIX: Pure deletion revision for correction_delta (NEVER mark empty when consumed sources were deleted!)
    if stage == "correction_delta" and not writable_utts and not work_supp_utts and deleted_consumed_keys:
        gate_err = _precommit_gate_ok()
        if gate_err is not None:
            return gate_err
        del_primary = {
            "life_headline": f"已修订：原有 {len(deleted_consumed_keys)} 条来源转写被删除/隐藏，相关旧结论与待办已标记作废",
            "highlights": [f"来源已删除/隐藏（共 {len(deleted_consumed_keys)} 条），历史结论已失效请以最新转写为准"],
            "work_supplement": [],
            "growth_insights": [],
            "deleted_source_keys": deleted_consumed_keys,
            "todos": [],
            "playbook_cards": [],
            "reminder_actions": [],
            "_provider": "deterministic_deletion_revision",
            "_model": "deterministic",
            "_generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        }
        del_hash = molo_llm.sha256_short(json.dumps(del_primary, sort_keys=True, ensure_ascii=False), 20)
        commit_res = _commit_primary_stage_result(
            store, date_str=date_str, stage=stage,
            primary_data=del_primary, primary_hash=del_hash,
            input_fingerprint=stage_fp, writable_utts=[], work_supp_utts=[],
            all_day_utts=utts, deferred_unverified_utts=deferred_unverified,
            tail_confidence=tail_confidence, cfg=cfg, source_origin="deterministic_deletion", expected_marks=day_marks,
            fence_token=fence_token, lease_owner=lease_owner,
        )
        if not commit_res.get("ok"):
            return {"date": date_str, "stage": stage, "status": "lease_fenced", **commit_res}
        mat = materialize_day_outputs(store, date_str, output_dir, cfg, dry_run=dry_run)
        mirror_ops = flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)
        return {
            "ok": True, "date": date_str, "stage": stage, "status": "done",
            "deleted_sources": len(deleted_consumed_keys), "mirror_ops": mirror_ops, "materialized": mat,
        }

    # 3B. Empty stage path (ZERO LLM calls, STILL runs pre-commit gate AND persists deferred_unverified! P0-07 & P1-08)
    if not writable_utts and not work_supp_utts:
        gate_err = _precommit_gate_ok()
        if gate_err is not None:
            return gate_err
        ts = now_ms()
        with store.write_tx() as conn:
            if fence_token > 0 and not store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts):
                return {"ok": False, "date": date_str, "stage": stage, "status": "lease_fenced"}
            if store.day_marks_in_tx(conn, date_str) != day_marks:
                return _supersede_changed_marks(conn, date_str, stage, ts)
            store.delete_scene_cards_for_stage_in_tx(conn, date_str, stage)
            conn.execute("update stage_runs set status='empty', updated_ms=? where run_key=?", (ts, f"{date_str}:{stage}"))
            conn.execute("update pending_stage_queue set status='done', updated_ms=? where date=? and stage=?", (ts, date_str, stage))
            # P1-08 FIX: Even if evening_base has 0 verified evening utterances, ALWAYS enqueue deferred pre-cutoff life utterances!
            if deferred_unverified:
                conn.execute(
                    "insert into pending_stage_queue(queue_key, date, stage, reason, status, created_ms, updated_ms) "
                    "values(?, ?, 'correction_delta', 'deferred_pre_cutoff_life', 'pending', ?, ?) "
                    "on conflict(queue_key) do update set status='pending', reason=excluded.reason, updated_ms=excluded.updated_ms",
                    (f"{date_str}:correction_delta", date_str, ts, ts),
                )
            store.bump_outbox_in_tx(conn, f"mirror:daily/{date_str}.md", "mirror", date_str=date_str, rel_path=f"daily/{date_str}.md")
        mat = materialize_day_outputs(store, date_str, output_dir, cfg, dry_run=dry_run)
        flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)
        return {"ok": True, "date": date_str, "stage": stage, "status": "empty", "ledger_diff": diff, "materialized": mat}

    blocked_keys = {u["source_key"] for u in utts if not _reviewable(u) or _overlaps_exclusion(u, excluded_spans)}
    with store.read_tx() as conn:
        active_todos_hint = [
            {"todo_id": r["todo_id"], "title": r["title"], "status": r["status"], "due_date": r["due_date"]}
            for r in conn.execute(
                "select todo_id, title, status, due_date, source_key, source_time_ms from todos "
                "where (date=? or (date<? and due_date>=? and manual_locked=0)) "
                "and status in ('synced','candidate') order by date=? desc, due_date, todo_id limit 60",
                (date_str, date_str, date_str, date_str),
            ).fetchall()
            if r["source_key"] not in blocked_keys
            and not any(a <= r["source_time_ms"] < b for a, b in excluded_spans)
        ]

    tz_off = float(cfg.get("timezone_offset_hours", 8))
    cal_events_ctx = _prompt_calendar_events(
        day_data,
        excluded_spans,
        stage,
        work_cutoff_ms,
        date_str,
        cfg,
        [*writable_utts, *work_supp_utts],
    )
    user_context_prefix = molo_llm.format_user_context_prefix(
        _prompt_marks(day_data, day_marks),
        speaker_personas,
        tz_offset_hours=tz_off,
        calendar_events=cal_events_ctx,
    )
    scene_candidates = (
        select_stage_scene_candidates(day_data, day_marks, [*writable_utts, *work_supp_utts], max_cards=6)
        if stage in ("work_base", "evening_base")
        else []
    )

    # 4. Primary LLM (Codex with automatic Gemini failover when enabled) outside DB locks
    llm_res = molo_llm.run_primary_stage_codex(
        store=store, date_str=date_str, stage=stage,
        writable_utts=writable_utts, work_supp_utts=work_supp_utts,
        context_utts=context_utts, active_todos_hint=active_todos_hint,
        cfg=cfg, quota_day_key=quota_day_key,
        user_context_prefix=user_context_prefix,
        scene_candidates=scene_candidates,
        fence_token=fence_token, lease_owner=lease_owner,
        force_mock=force_mock_llm, runner_fn=llm_runner_fn,
    )
    if not llm_res.get("ok"):
        st_fail = str(llm_res.get("status") or "failed_retryable")
        ts = now_ms()
        with store.write_tx() as conn:
            if fence_token <= 0 or store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token, now=ts):
                conn.execute("update stage_runs set status=?, updated_ms=? where run_key=?", (st_fail, ts, f"{date_str}:{stage}"))
        return {"ok": False, "date": date_str, "stage": stage, "status": st_fail, "reason": llm_res.get("reason")}

    # 5. Post-LLM Input Version & Readiness Gate (P0-07)
    gate_err = _precommit_gate_ok()
    if gate_err is not None:
        return gate_err

    primary_data = {k: v for k, v in llm_res["data"].items() if k != "deleted_source_keys"}
    if stage == "correction_delta" and deleted_consumed_keys:
        primary_data = {**primary_data, "deleted_source_keys": deleted_consumed_keys}
    primary_hash = molo_llm.sha256_short(json.dumps(primary_data, sort_keys=True, ensure_ascii=False), 20)
    # P0-04 FIX: Derive source_origin strictly from ACTUAL executed provider!
    actual_prov = str(llm_res.get("_actual_provider") or "mock")
    source_origin = "codex_primary" if actual_prov == "codex-cli" else actual_prov

    # 6. Commit primary side-effects atomically (including outbox registration!)
    commit_res = _commit_primary_stage_result(
        store, date_str=date_str, stage=stage,
        primary_data=primary_data, primary_hash=primary_hash,
        input_fingerprint=stage_fp, writable_utts=writable_utts, work_supp_utts=work_supp_utts,
        all_day_utts=utts, deferred_unverified_utts=deferred_unverified,
        tail_confidence=tail_confidence, cfg=cfg, source_origin=source_origin,
        scene_candidates=scene_candidates, expected_marks=day_marks,
        fence_token=fence_token, lease_owner=lease_owner,
    )
    if not commit_res.get("ok"):
        return {"date": date_str, "stage": stage, "status": "lease_fenced", **commit_res}
    primary_data = {k: v for k, v in primary_data.items() if k != "scene_cards"}

    # 7. Execute Apple Reminders ops + materialize + flush iCloud mirror IMMEDIATELY (before Gemini!)
    rem_ops = molo_reminders.sync_pending_apple_ops(store, cfg, dry_run=dry_run, now_dt=now, exec_fn=apple_exec_fn)
    mat = materialize_day_outputs(store, date_str, output_dir, cfg, dry_run=dry_run)
    mirror_ops = flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)

    # 8. Optional inline Gemini second opinion (skip if Gemini already served as failover primary!)
    so_res: Optional[dict[str, Any]] = None
    if run_second_opinion:
        if actual_prov == "gemini_failover":
            so_res = {
                "status": "skipped_failover",
                "note": "主模型受限，本次已由 Gemini 自动兜底完成主复盘；待主模型恢复后可随时点击补跑。",
                "_based_on_primary_hash": primary_hash,
            }
        else:
            so_res = molo_llm.run_second_opinion_gemini(
                store=store, date_str=date_str, stage=stage,
                primary_summary=primary_data, primary_hash=primary_hash,
                dialogue_digest=str(llm_res.get("digest") or ""),
                cfg=cfg, quota_day_key=quota_day_key,
                user_context_prefix=user_context_prefix,
                fence_token=fence_token, lease_owner=lease_owner,
                force_mock=force_mock_llm, runner_fn=llm_runner_fn,
            )
        if merge_second_opinion_result(
            store, date_str=date_str, stage=stage, second_opinion=so_res,
            fence_token=fence_token, lease_owner=lease_owner,
        ):
            mat = materialize_day_outputs(store, date_str, output_dir, cfg, dry_run=dry_run)
            mirror_ops = flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)

    return {
        "ok": True,
        "date": date_str,
        "stage": stage,
        "status": "done",
        "primary_hash": primary_hash,
        "new_todos": commit_res["new_todos"],
        "explicit_todos": commit_res["explicit_todos"],
        "reminder_ops": rem_ops,
        "mirror_ops": mirror_ops,
        "second_opinion_status": so_res.get("status") if isinstance(so_res, dict) else "deferred_async",
        "primary": primary_data,
        "materialized": mat,
    }


def process_single_day(
    date_str: str,
    cfg: dict[str, Any],
    day_data: dict[str, Any],
    track_points: list[dict[str, Any]],
    state_dir: Path,
    output_dir: Path,
    dry_run: bool = False,
    force_mock_llm: bool = False,
    rules_in_memory: Optional[list[dict[str, Any]]] = None,
    stage: str = "both",
    force: bool = False,
    now_dt: Optional[dt.datetime] = None,
    fetcher: Optional[Callable[[dict[str, Any], str], dict[str, Any]]] = None,
    llm_runner_fn: Optional[Callable[[list[str], str, bool, int, dict[str, str]], tuple[int, str, str]]] = None,
    apple_exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """P1-07 FIX: 正式 CLI 与自动调度共用完全一致的门禁（服务端阶段时间兜底、禁止对今日 --force、冻结前二次核验、轨迹等待降级）！"""
    tz = tz_from_cfg(cfg)
    now = now_dt.astimezone(tz) if now_dt is not None else dt.datetime.now(tz)
    today_iso = now.date().isoformat()
    if force and not dry_run and date_str >= today_iso:
        raise ValueError("force_only_allowed_for_historical_dates")

    target_date = dt.date.fromisoformat(date_str)
    day_s, day_e = day_bounds_ms(date_str, tz)
    ev_cutoff = _evening_cutoff_ms(date_str, cfg)
    track_grace_sec = max(0, int(((cfg.get("automation") or {}).get("track_grace_seconds", 180))))

    eff_state_dir = (state_dir / "dry_run") if dry_run else state_dir
    store = MoloStateStore(eff_state_dir)

    lease_owner = f"cli-{os.getpid()}"
    fence_token = 0
    if not dry_run:
        ft = store.acquire_lease("auto_review", lease_owner, ttl_ms=300_000)
        if ft is None:
            raise RuntimeError("scheduler_lease_held_by_another_process")
        fence_token = ft

    try:
        overrides_path = state_dir / "overrides.json"
        existing_rules = rules_in_memory if rules_in_memory is not None else load_json(overrides_path, [])
        vo_cfg = cfg["classification"]["voice_overrides"]
        rules, new_changes = apply_voice_overrides(existing_rules, day_data, target_date, vo_cfg)
        if not dry_run and new_changes:
            save_json(overrides_path, rules)

        # Reuse already frozen work_cutoff_ms if present!
        with store.read_tx() as conn:
            dp = conn.execute("select work_cutoff_ms, cutoff_frozen, cutoff_reason from day_plans where date=?", (date_str,)).fetchone()
        if dp and int(dp["cutoff_frozen"] or 0) and dp["work_cutoff_ms"]:
            work_cutoff_ms: Optional[int] = int(dp["work_cutoff_ms"])
            cutoff_reason = str(dp["cutoff_reason"] or "frozen")
        else:
            utts_preview = normalize_day_utterances(date_str, day_data, track_points, rules, cfg)
            cp = compute_work_cutoff_candidate(
                date_str, day_data, track_points, utts_preview, cfg, now,
                force_evening_split=(force or dry_run or date_str < today_iso or stage == "evening_base"),
            )
            if cp is None:
                work_cutoff_ms, cutoff_reason = (ev_cutoff, "cli_dry_run_fallback") if dry_run else (None, "")
            else:
                work_cutoff_ms, cutoff_reason = cp

        stages_to_run = ["work_base", "evening_base"] if stage == "both" else [stage]
        stage_results: dict[str, Any] = {}
        for st in stages_to_run:
            if work_cutoff_ms is None:
                stage_results[st] = {"ok": False, "status": "blocked_cutoff_not_ready"}
                continue
            # P1-07 FIX: Align CLI evening_base interval selection with auto_review (use [day_s, ev_cutoff) when work_base is done)!
            if st == "evening_base":
                with store.read_tx() as conn:
                    w_row = conn.execute("select status from stage_runs where run_key=?", (f"{date_str}:work_base",)).fetchone()
                w_done_now = bool(w_row and w_row["status"] in ("done", "empty"))
                v_from = day_s if w_done_now else work_cutoff_ms
                v_to = ev_cutoff
            elif st in ("work_base", "correction_delta"):
                v_from = day_s
                v_to = work_cutoff_ms if st == "work_base" else day_e
            else:
                v_from = ev_cutoff
                v_to = day_e

            cls_qual = "gps_complete"
            tail_conf = "provisional_tail"
            recheck_rd_fn = None
            eff_day_data = day_data

            if not dry_run and not force and fetcher is not None:
                rd_url = f"/v1/molo/readiness?from={int(v_from)}&to={int(v_to)}&stage={urllib.parse.quote(st)}&date={urllib.parse.quote(date_str)}"
                rd = fetcher(cfg, rd_url)
                if not rd.get("audio_ready") and st == "evening_base" and v_from == day_s:
                    v_from = work_cutoff_ms
                    rd_url = f"/v1/molo/readiness?from={int(v_from)}&to={int(v_to)}&stage={urllib.parse.quote(st)}&date={urllib.parse.quote(date_str)}"
                    rd = fetcher(cfg, rd_url)
                if not rd.get("audio_ready"):
                    stage_results[st] = {"ok": False, "status": "blocked_not_ready", "blocking_reasons": rd.get("blocking_reasons")}
                    continue
                tail_conf = str(rd.get("tail_confidence") or "provisional_tail")
                if not rd.get("track_ready", True):
                    ev_key = f"track_grace:{date_str}:{st}"
                    now_ts = now.timestamp()
                    with store.write_tx() as conn:
                        gr = conn.execute("select created_ms from day_events where event_key=?", (ev_key,)).fetchone()
                        if gr is None:
                            conn.execute(
                                "insert into day_events(event_key, date, kind, payload_json, created_ms) values(?,?,?,?,?)",
                                (ev_key, date_str, "track_grace", "{}", int(now_ts * 1000)),
                            )
                            waited = 0.0
                        else:
                            waited = max(0.0, now_ts - float(gr["created_ms"]) / 1000.0)
                    if waited < track_grace_sec:
                        stage_results[st] = {"ok": False, "status": f"waiting_track_grace:{int(waited)}s"}
                        continue
                    cls_qual = "provisional"

                # Double /v1/day stability check before freeze (matching auto_review!)
                rev1 = str(day_data.get("rev") or "")
                fp1 = compute_day_fingerprint(day_data)
                day_data_2 = fetcher(cfg, f"/v1/day?date={urllib.parse.quote(date_str)}")
                if str(day_data_2.get("rev") or "") != rev1 or compute_day_fingerprint(day_data_2) != fp1:
                    stage_results[st] = {"ok": False, "status": "day_mutated_before_freeze"}
                    continue
                eff_day_data = day_data_2
                recheck_rd_fn = lambda u=rd_url: fetcher(cfg, u)

            recheck_fn = None
            if fetcher is not None and not dry_run:
                def _recheck(d=date_str, base_r=rules):
                    fd = fetcher(cfg, f"/v1/day?date={urllib.parse.quote(d)}")
                    try:
                        ft_pts = (fetcher(cfg, f"/v1/track?date={urllib.parse.quote(d)}") or {}).get("points") or []
                    except Exception:
                        ft_pts = []
                    fr, _ = apply_voice_overrides(base_r, fd, dt.date.fromisoformat(d), vo_cfg)
                    return fd, ft_pts, fr
                recheck_fn = _recheck

            stage_results[st] = run_stage_pipeline(
                store=store, date_str=date_str, stage=st, cfg=cfg,
                day_data=eff_day_data, track_points=track_points, output_dir=output_dir,
                rules=rules, work_cutoff_ms=work_cutoff_ms, cutoff_reason=cutoff_reason,
                verified_from_ms=v_from, verified_to_ms=v_to,
                classification_quality=cls_qual, tail_confidence=tail_conf,
                dry_run=dry_run, force_mock_llm=force_mock_llm,
                run_second_opinion=True,
                fence_token=fence_token, lease_owner=lease_owner,
                now_dt=now, recheck_snapshot_fn=recheck_fn,
                recheck_readiness_fn=recheck_rd_fn,
                llm_runner_fn=llm_runner_fn, apple_exec_fn=apple_exec_fn,
            )

        summary = {
            "date": date_str,
            "dry_run": dry_run,
            "schema_version": SCHEMA_VERSION,
            "content_fingerprint": compute_day_fingerprint(day_data),
            "work_cutoff_ms": work_cutoff_ms,
            "override_changes": len(new_changes),
            "stages": {
                k: {
                    "status": v.get("status"),
                    "new_todos": v.get("new_todos", 0),
                    "second_opinion": v.get("second_opinion_status"),
                    **({"blocking_reasons": v.get("blocking_reasons")} if v.get("blocking_reasons") else {}),
                }
                for k, v in stage_results.items()
            },
            "markdown_path": str(((output_dir / "dry_run") if dry_run else output_dir) / "daily" / f"{date_str}.md"),
        }
        return summary, rules
    finally:
        if fence_token > 0:
            store.release_lease("auto_review", lease_owner, fence_token)


def retry_pending_deliveries(
    date_str: str,
    cfg: dict[str, Any],
    state_dir: Path,
    output_dir: Path,
    dry_run: bool = False,
    apple_exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> Optional[dict[str, Any]]:
    store = MoloStateStore((state_dir / "dry_run") if dry_run else state_dir)
    rem_ops = molo_reminders.sync_pending_apple_ops(store, cfg, dry_run=dry_run, exec_fn=apple_exec_fn)
    if rem_ops and not dry_run:
        materialize_day_outputs(store, date_str, output_dir, cfg, dry_run=False)
    mir_ops = flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)
    if not rem_ops and not mir_ops:
        return None
    return {"date": date_str, "retried_delivery": True, "reminder_ops": rem_ops, "mirror_ops": mir_ops}


def _period_bounds(
    period_type: str,
    ref_date: dt.date,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    focus_topic: str = "",
) -> tuple[str, str, str]:
    if period_type == "weekly":
        iso_y, iso_w, _ = ref_date.isocalendar()
        start = ref_date - dt.timedelta(days=ref_date.weekday())
        end = start + dt.timedelta(days=6)
        return f"weekly:{iso_y}-W{iso_w:02d}", start.isoformat(), end.isoformat()
    if period_type == "yearly":
        start = dt.date(ref_date.year, 1, 1)
        end = dt.date(ref_date.year, 12, 31)
        return f"yearly:{ref_date.year:04d}", start.isoformat(), end.isoformat()
    if period_type == "custom":
        if not start_date or not end_date:
            raise ValueError("custom_period_requires_start_and_end_date")
        sd = dt.date.fromisoformat(start_date)
        ed = dt.date.fromisoformat(end_date)
        if sd > ed:
            raise ValueError("custom_period_start_after_end")
        if (ed - sd).days >= 366:
            raise ValueError("custom_period_exceeds_366_days")
        slug = f"{sd.isoformat()}_to_{ed.isoformat()}"
        topic_clean = " ".join(focus_topic.strip().split())
        if topic_clean:
            slug = f"{slug}_{molo_llm.sha256_short(topic_clean, 6)}"
        return f"custom:{slug}", sd.isoformat(), ed.isoformat()
    start = ref_date.replace(day=1)
    if ref_date.month == 12:
        end = ref_date.replace(year=ref_date.year + 1, month=1, day=1) - dt.timedelta(days=1)
    else:
        end = ref_date.replace(month=ref_date.month + 1, day=1) - dt.timedelta(days=1)
    return f"monthly:{ref_date.year:04d}-{ref_date.month:02d}", start.isoformat(), end.isoformat()


def render_periodic_markdown(
    period_type: str, period_key: str, start_date: str, end_date: str, data: dict[str, Any], provider: str, model: str
) -> str:
    label_map = {
        "weekly": "周复盘",
        "monthly": "月复盘",
        "yearly": "年复盘",
        "custom": "自定义区间专项复盘",
    }
    label = label_map.get(period_type, "周期复盘")
    slug = period_key.split(":", 1)[-1]
    custom_title = str(data.get("title") or "").strip()
    focus_topic = str(data.get("focus_topic") or "").strip()
    heading = (
        f"# {custom_title}（{start_date} ~ {end_date}）"
        if (period_type == "custom" and custom_title)
        else f"# {slug} Molo {label}（{start_date} ~ {end_date}）"
    )
    lines = [
        "---",
        f"period_key: {period_key}",
        f"period_type: {period_type}",
        f"start_date: {start_date}",
        f"end_date: {end_date}",
        f"provider: {provider}",
        f"model: {model}",
        f"tags: [molo, {period_type}-review]",
        f"updated_at: {dt.datetime.now().isoformat(timespec='seconds')}",
        "---",
        "",
        heading,
        "",
    ]
    if focus_topic:
        lines.append(f"**聚焦主题**：{focus_topic}")
        lines.append("")
    lines.append(f"**主线**：{data.get('headline') or ''}")
    lines.append("")
    for title, key in (
        ("## 一、工作与研发项目汇总", "work_summary"),
        ("## 二、生活、社交与亲密关系观察", "life_and_social"),
        ("## 三、反复出现的模式与盲点", "recurring_patterns"),
        ("## 四、可复用亮点与经验沉淀", "growth_wins"),
        ("## 五、下一阶段行动抓手", "next_period_focus"),
    ):
        arr = data.get(key) or []
        if arr:
            lines.append(title)
            for item in arr:
                lines.append(f"- {item}")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def run_periodic_review(
    *,
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    period_type: str,
    target_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    focus_topic: str = "",
    dry_run: bool = False,
    force_mock_llm: bool = False,
    llm_runner_fn: Optional[Callable[[list[str], str, bool, int, dict[str, str]], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    tz = tz_from_cfg(cfg)
    now = dt.datetime.now(tz)
    ref = dt.date.fromisoformat(target_date) if target_date else now.date()
    focus_clean = " ".join(str(focus_topic or "").strip().split())[:80]
    period_key, start_d, end_d = _period_bounds(
        period_type, ref, start_date=start_date, end_date=end_date, focus_topic=focus_clean
    )
    slug = period_key.split(":", 1)[-1]

    blocks: list[str] = []
    priority_blocks: list[str] = []
    covered_months: dict[str, tuple[str, int]] = {}
    if period_type == "yearly":
        # Prefer monthly rollups strictly inside the year; fallback to strictly in-year weekly & newer daily reviews
        with store.read_tx() as conn:
            m_rows = conn.execute(
                "select period_key, start_date, end_date, summary_json, updated_ms from periodic_reviews "
                "where period_type='monthly' and status='done' and start_date>=? and end_date<=? order by start_date asc",
                (start_d, end_d),
            ).fetchall()
            for r in m_rows:
                blocks.append(f"### 月报 {r['period_key']} ({r['start_date']}~{r['end_date']})\n{r['summary_json'] or '{}'}")
                ym = str(r["start_date"])[:7]
                prev = covered_months.get(ym)
                cur_u = int(r["updated_ms"] or 0)
                if prev is None or cur_u >= prev[1]:
                    covered_months[ym] = (str(r["end_date"]), cur_u)
            w_rows = conn.execute(
                "select period_key, start_date, end_date, summary_json from periodic_reviews "
                "where period_type='weekly' and status='done' and start_date>=? and end_date<=? order by start_date asc",
                (start_d, end_d),
            ).fetchall()
            for r in w_rows:
                if str(r["start_date"])[:7] not in covered_months:
                    blocks.append(f"### 周报 {r['period_key']} ({r['start_date']}~{r['end_date']})\n{r['summary_json'] or '{}'}")
    elif period_type == "monthly":
        # Prefer weekly rollups inside this month, supplemented by daily reviews
        with store.read_tx() as conn:
            w_rows = conn.execute(
                "select period_key, start_date, end_date, summary_json from periodic_reviews "
                "where period_type='weekly' and status='done' and end_date>=? and start_date<=? order by start_date asc",
                (start_d, end_d),
            ).fetchall()
            for r in w_rows:
                blocks.append(f"### 周报 {r['period_key']} ({r['start_date']}~{r['end_date']})\n{r['summary_json'] or '{}'}")

    with store.read_tx() as conn:
        sr_rows = conn.execute(
            "select date, stage, primary_json, second_opinion_json, updated_ms from stage_runs "
            "where status='done' and date>=? and date<=? order by date asc, stage asc",
            (start_d, end_d),
        ).fetchall()
        pb_rows = conn.execute(
            "select date, display_category, title, actionable_rule from playbook_cards "
            "where status in ('active','approved') and date>=? and date<=? order by date asc",
            (start_d, end_d),
        ).fetchall()
        mk_rows = (
            conn.execute(
                "select date, start_ms, end_ms, tag, location, title, note from context_marks "
                "where date>=? and date<=? and coalesce(exclude_from_review, 0)=0 order by date asc, start_ms asc limit 40",
                (start_d, end_d),
            ).fetchall()
            if period_type in ("weekly", "custom")
            else []
        )
        td_rows = (
            conn.execute(
                "select date, title, due_date, status from todos "
                "where date>=? and date<=? and status in ('synced','candidate') order by date asc limit 25",
                (start_d, end_d),
            ).fetchall()
            if period_type == "custom"
            else []
        )

    if mk_rows:
        mk_lines = []
        for m in mk_rows:
            loc = f" @{m['location']}" if m["location"] else ""
            note_part = f"（{m['note']}）" if m["note"] else ""
            tag_zh = molo_llm.format_tag_label(m["tag"])
            mk_lines.append(f"- [{m['date']}|{tag_zh}{loc}] {m['title'] or '打点'}{note_part}")
        if mk_lines:
            priority_blocks.append("### 本区间用户场景标记（高优先级线索）\n" + "\n".join(mk_lines))

    if td_rows:
        td_lines = [f"- [{t['date']}|{t['status']}] {t['title']}（目标 {t['due_date'] or ''}）" for t in td_rows]
        priority_blocks.append("### 本区间关键待办\n" + "\n".join(td_lines))

    for r in sr_rows:
        if period_type == "yearly":
            ym = str(r["date"])[:7]
            cov = covered_months.get(ym)
            if cov is not None and str(r["date"]) <= cov[0] and int(r["updated_ms"] or 0) <= cov[1]:
                continue
        try:
            p = json.loads(r["primary_json"]) if r["primary_json"] else {}
        except ValueError:
            p = {}
        keep_keys = (
            "headline", "life_headline", "highlights", "tech_and_project",
            "communication_and_org", "work_supplement", "social_playbook", "growth_insights",
        )
        compact = {k: p.get(k) for k in keep_keys if p.get(k)}
        if period_type == "custom" and p.get("relationship_coach"):
            compact["relationship_coach"] = p.get("relationship_coach")
        if r["second_opinion_json"]:
            try:
                so = json.loads(r["second_opinion_json"])
                if isinstance(so, dict) and so.get("status") == "done":
                    compact["gemini_takeaway"] = so.get("long_term_takeaway") or ""
                    compact["gemini_blind_spots"] = (so.get("blind_spots") or [])[:2]
            except ValueError:
                pass
        blocks.append(f"### {r['date']} / {r['stage']}\n{json.dumps(compact, ensure_ascii=False)}")

    if pb_rows:
        cap = 60 if period_type == "yearly" else 30
        pb_lines = [f"- [{r['date']}|{r['display_category']}] {r['title']}：{r['actionable_rule']}" for r in pb_rows[:cap]]
        blocks.append("### 本周期已确认经验卡\n" + "\n".join(pb_lines))

    all_blocks = priority_blocks + blocks
    if not all_blocks:
        return {"ok": False, "period_key": period_key, "status": "empty", "reason": "no_daily_reviews_in_period"}

    llm_res = molo_llm.run_periodic_review_llm(
        store=store, period_type=period_type, period_key=period_key,
        start_date=start_d, end_date=end_d, source_digest="\n\n".join(all_blocks),
        cfg=cfg, quota_day_key=now.date().isoformat(), focus_topic=focus_clean,
        force_mock=force_mock_llm, runner_fn=llm_runner_fn,
    )
    if not llm_res.get("ok"):
        return {"ok": False, "period_key": period_key, "status": llm_res.get("status", "failed"), "reason": llm_res.get("reason")}

    data = dict(llm_res["data"] or {})
    if focus_clean:
        data["focus_topic"] = focus_clean
        if not str(data.get("title") or "").strip():
            data["title"] = focus_clean
    prov = str(llm_res.get("provider") or "codex")
    model = str(llm_res.get("model") or "")
    rel_path = f"{period_type}/{slug}.md"
    base_out = (output_dir / "dry_run") if dry_run else output_dir
    md_path = base_out / rel_path
    md_text = render_periodic_markdown(period_type, period_key, start_d, end_d, data, prov, model)

    lock_path = store.db_path.parent / f".periodic_{molo_llm.sha256_short(period_key, 12)}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            atomic_write_text(md_path, md_text)
            store.upsert_periodic_review(
                period_key=period_key, period_type=period_type, start_date=start_d, end_date=end_d,
                status="done", provider=prov, model=model, summary_data=data, markdown_path=str(md_path),
            )
            if not dry_run:
                with store.write_tx() as conn:
                    store.bump_outbox_in_tx(conn, f"mirror:{rel_path}", "mirror", rel_path=rel_path)
                _record_local_rendered(store, rel_path, md_text, None, dry_run=False)
                flush_delivery_outbox(store, cfg, output_dir, dry_run=False)
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    return {
        "ok": True, "period_key": period_key, "period_type": period_type,
        "start_date": start_d, "end_date": end_d, "focus_topic": focus_clean,
        "provider": prov, "model": model,
        "summary": data, "markdown_path": str(md_path),
    }


def _collect_card_evidence(card: dict[str, Any]) -> list[dict[str, Any]]:
    """展开某张卡片（无论是旧核心准则还是原始卡片）背后的全部原始证据，确保多次滚动精炼零丢失。"""
    raw_ev = card.get("evidence_json")
    if isinstance(raw_ev, str) and raw_ev.strip():
        try:
            parsed = json.loads(raw_ev)
            if isinstance(parsed, list) and parsed:
                return [x for x in parsed if isinstance(x, dict) and x.get("card_id")]
        except ValueError:
            pass
    return [{
        "card_id": str(card["card_id"]),
        "date": str(card.get("date") or ""),
        "title": str(card.get("title") or "")[:80],
        "source_quote": str(card.get("source_quote") or "")[:180],
        "insight": str(card.get("insight") or "")[:180],
    }]


def distill_playbook_category(
    *,
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    category: str,
    dry_run: bool = False,
    force_mock_llm: bool = False,
    llm_runner_fn: Optional[Any] = None,
) -> dict[str, Any]:
    """将指定分类（work / social / relationship）的碎片经验提炼合并为 5-10 条高密度核心准则，原卡以 merged 状态折叠保留。"""
    if category not in ("work", "social", "relationship"):
        raise ValueError("invalid_playbook_category")
    tz = tz_from_cfg(cfg)
    today_str = dt.datetime.now(tz).date().isoformat()
    active_status = "approved" if category == "relationship" else "active"

    lock_path = store.db_path.parent / f".distill_playbook_{category}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            with store.read_tx() as conn:
                rows = [
                    dict(r)
                    for r in conn.execute(
                        "select card_id, source_identity, initial_category, display_category, date, topic, "
                        "title, insight, actionable_rule, source_key, source_quote, model, status, version, "
                        "manual_edited, is_principle, evidence_count, evidence_json, created_ms, decided_ms "
                        "from playbook_cards where display_category=? and status=? "
                        "order by coalesce(is_principle,0) desc, date desc, created_ms desc",
                        (category, active_status),
                    ).fetchall()
                ]
            if len(rows) < 2:
                return {
                    "ok": True,
                    "category": category,
                    "skipped": "too_few_cards",
                    "before_count": len(rows),
                    "after_count": len(rows),
                }

            by_id = {str(r["card_id"]): r for r in rows}
            protected_anchors = [r for r in rows if int(r.get("manual_edited") or 0) == 1]
            protected_ids = {str(r["card_id"]) for r in protected_anchors}
            editable_cards = [r for r in rows if str(r["card_id"]) not in protected_ids]

            if not editable_cards:
                return {
                    "ok": True,
                    "category": category,
                    "skipped": "all_manual_protected",
                    "before_count": len(rows),
                    "after_count": len(rows),
                }

            llm_res = molo_llm.run_playbook_distill_llm(
                store=store,
                cfg=cfg,
                category=category,
                protected_anchors=protected_anchors,
                source_cards=editable_cards,
                quota_day_key=today_str,
                force_mock=force_mock_llm,
                runner_fn=llm_runner_fn,
            )
            if not llm_res.get("ok"):
                return {
                    "ok": False,
                    "category": category,
                    "status": llm_res.get("status", "failed_retryable"),
                    "error": llm_res.get("reason") or llm_res.get("status") or "distill_failed",
                }

            raw_principles = llm_res.get("principles") or []
            if not raw_principles:
                return {"ok": False, "category": category, "status": "empty_principles", "error": "AI 未输出有效准则"}

            ts = now_ms()
            model_name = str(llm_res.get("model") or "codex")
            consumed_editable: set[str] = set()
            anchor_attached: dict[str, list[str]] = {}
            planned_principles: list[dict[str, Any]] = []

            for p in raw_principles[:12]:
                ex_id = str(p.get("existing_id") or "").strip()
                m_ids = [
                    str(x).strip()
                    for x in (p.get("merged_card_ids") or [])
                    if isinstance(x, (str, int)) and str(x).strip() in by_id
                ]
                uniq_m_ids: list[str] = []
                for mid in m_ids:
                    if mid in protected_ids and mid != ex_id:
                        continue
                    if mid not in uniq_m_ids:
                        uniq_m_ids.append(mid)
                claimed_here = [mid for mid in uniq_m_ids if mid not in consumed_editable or mid == ex_id]
                if ex_id in protected_ids:
                    new_attached = [mid for mid in claimed_here if mid != ex_id and mid not in consumed_editable]
                    if not new_attached:
                        continue
                    consumed_editable.update(new_attached)
                    anchor_attached.setdefault(ex_id, []).extend(new_attached)
                    continue

                editable_claimed = [mid for mid in claimed_here if mid not in consumed_editable and mid not in protected_ids]
                if ex_id in by_id and ex_id not in protected_ids and ex_id not in editable_claimed and ex_id not in consumed_editable:
                    editable_claimed.insert(0, ex_id)
                if not editable_claimed:
                    continue

                title = str(p.get("title") or "").strip()[:80]
                rule = str(p.get("actionable_rule") or "").strip()[:300]
                insight = str(p.get("insight") or rule).strip()[:400]
                topic = str(p.get("topic") or "").strip()[:40]
                if not title or not (rule or insight):
                    continue

                consumed_editable.update(editable_claimed)
                reuse_id = ex_id if (ex_id in editable_claimed and int(by_id[ex_id].get("is_principle") or 0) == 1) else None
                new_id = reuse_id or f"pr-{molo_llm.sha256_short(f'{category}|{title}|{ts}|{len(planned_principles)}', 10)}"
                planned_principles.append({
                    "card_id": new_id,
                    "reuse_id": reuse_id,
                    "topic": topic,
                    "title": title,
                    "insight": insight,
                    "actionable_rule": rule,
                    "claimed": editable_claimed,
                })

            if not anchor_attached and not planned_principles:
                return {"ok": False, "category": category, "status": "no_valid_merges", "error": "精炼结果未匹配到有效卡片"}

            applied_ops = 0
            merged_total = 0
            inserted_new = 0
            if not dry_run:
                with store.write_tx() as conn:
                    # Re-read live rows inside the commit tx so concurrent edits/deletions during LLM run are NEVER overwritten!
                    live_rows = {
                        str(r["card_id"]): dict(r)
                        for r in conn.execute(
                            "select card_id, date, title, insight, actionable_rule, source_quote, status, version, "
                            "coalesce(manual_edited, 0) as manual_edited, coalesce(is_principle, 0) as is_principle, "
                            "coalesce(evidence_count, 1) as evidence_count, coalesce(evidence_json, '[]') as evidence_json "
                            "from playbook_cards where display_category=?",
                            (category,),
                        ).fetchall()
                    }

                    def _is_unchanged_editable(mid: str) -> bool:
                        snap = by_id.get(mid)
                        cur = live_rows.get(mid)
                        if not snap or not cur:
                            return False
                        return (
                            cur["status"] == active_status
                            and int(cur["manual_edited"] or 0) == 0
                            and int(cur["version"]) == int(snap["version"])
                        )

                    # 1. Attach accumulated evidence to protected manual anchors (preserving user text 100%)
                    for a_id, attached_ids in anchor_attached.items():
                        cur_anchor = live_rows.get(a_id)
                        if not cur_anchor or cur_anchor["status"] != active_status:
                            continue
                        valid_new = [mid for mid in attached_ids if _is_unchanged_editable(mid)]
                        if not valid_new:
                            continue
                        ev_map: dict[str, dict[str, Any]] = {}
                        prior_cnt = max(1, int(cur_anchor.get("evidence_count") or 1))
                        anchor_evs = _collect_card_evidence(cur_anchor)
                        for ev in anchor_evs:
                            ev_map[str(ev["card_id"])] = ev
                        added_ev_n = 0
                        for mid in valid_new:
                            src_c = live_rows[mid]
                            src_evs = _collect_card_evidence(src_c)
                            before_n = len(ev_map)
                            for ev in src_evs:
                                ev_map[str(ev["card_id"])] = ev
                            added_ev_n += (len(ev_map) - before_n) + max(0, int(src_c.get("evidence_count") or 1) - len(src_evs))
                            conn.execute(
                                "update playbook_cards set status='merged', version=version+1 where card_id=? and status=? and version=?",
                                (mid, active_status, int(src_c["version"])),
                            )
                            merged_total += 1
                        ev_cnt = max(len(ev_map), prior_cnt + max(1, added_ev_n))
                        ev_list = sorted(ev_map.values(), key=lambda x: str(x.get("date") or ""), reverse=True)
                        conn.execute(
                            "update playbook_cards set is_principle=1, evidence_count=?, evidence_json=?, "
                            "version=version+1 where card_id=?",
                            (ev_cnt, json.dumps(ev_list, ensure_ascii=False), a_id),
                        )
                        applied_ops += 1

                    # 2. Upsert distilled core principles from still-unchanged editable cards
                    for op in planned_principles:
                        valid_claimed = [mid for mid in op["claimed"] if _is_unchanged_editable(mid)]
                        # 若任一参与精炼的来源卡在模型推理期间发生状态/内容变更（如被驳回/私密化），整组放弃本次写入，防止残留内容脱离来源追溯
                        if not valid_claimed or len(valid_claimed) != len(op["claimed"]):
                            continue
                        reuse_id = op["reuse_id"] if op["reuse_id"] in valid_claimed else None
                        ev_map = {}
                        dates_seen: list[str] = []
                        extra_count_overflow = 0
                        for mid in valid_claimed:
                            src_c = live_rows[mid]
                            if src_c.get("date"):
                                dates_seen.append(str(src_c["date"]))
                            src_evs = _collect_card_evidence(src_c)
                            extra_count_overflow += max(0, int(src_c.get("evidence_count") or 1) - len(src_evs))
                            for ev in src_evs:
                                ev_map[str(ev["card_id"])] = ev
                                if ev.get("date"):
                                    dates_seen.append(str(ev["date"]))
                        latest_date = max(dates_seen) if dates_seen else today_str
                        ev_cnt = max(1, len(ev_map) + extra_count_overflow)
                        ev_list = sorted(ev_map.values(), key=lambda x: str(x.get("date") or ""), reverse=True)
                        ev_json = json.dumps(ev_list, ensure_ascii=False)
                        rep_quote = str(ev_list[0].get("source_quote") or "")[:240] if ev_list else ""
                        for mid in valid_claimed:
                            if mid == reuse_id:
                                continue
                            src_c = live_rows[mid]
                            conn.execute(
                                "update playbook_cards set status='merged', version=version+1 where card_id=? and status=? and version=?",
                                (mid, active_status, int(src_c["version"])),
                            )
                            merged_total += 1
                        if reuse_id:
                            conn.execute(
                                "update playbook_cards set date=?, topic=?, title=?, insight=?, actionable_rule=?, "
                                "source_quote=?, model=?, is_principle=1, evidence_count=?, evidence_json=?, "
                                "version=version+1, decided_ms=? where card_id=?",
                                (
                                    latest_date, op["topic"], op["title"], op["insight"], op["actionable_rule"],
                                    rep_quote, model_name, ev_cnt, ev_json, ts, reuse_id,
                                ),
                            )
                        else:
                            conn.execute(
                                "insert into playbook_cards("
                                "card_id, source_identity, initial_category, display_category, date, topic, "
                                "title, insight, actionable_rule, source_key, source_quote, model, status, "
                                "version, source_changed_note, manual_edited, is_principle, evidence_count, "
                                "evidence_json, created_ms, decided_ms"
                                ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (
                                    op["card_id"], None, category, category, latest_date, op["topic"],
                                    op["title"], op["insight"], op["actionable_rule"], None, rep_quote,
                                    model_name, active_status, 1, 0, 0, 1, ev_cnt, ev_json, ts, ts,
                                ),
                            )
                            inserted_new += 1
                        applied_ops += 1

                    if applied_ops > 0:
                        rel_p = f"playbook/{category}.md"
                        store.bump_outbox_in_tx(conn, f"mirror:{rel_p}", "mirror", rel_path=rel_p)

                if applied_ops == 0:
                    return {"ok": False, "category": category, "status": "concurrent_modified", "error": "精炼期间卡片已被修改或删除，请重试"}

                # Serialize local & iCloud playbook markdown publication under _publish_lock (P1-10)
                with _publish_lock(store.state_dir):
                    with store.read_tx() as conn:
                        cur_cards = [
                            dict(r)
                            for r in conn.execute(
                                "select * from playbook_cards where display_category=? and status=? "
                                "order by coalesce(is_principle,0) desc, coalesce(evidence_count,1) desc, date desc, created_ms desc",
                                (category, active_status),
                            ).fetchall()
                        ]
                        ob = conn.execute("select desired_revision from delivery_outbox where target_key=?", (f"mirror:playbook/{category}.md",)).fetchone()
                        snap_rev = int(ob["desired_revision"]) if ob else None
                    md_text = render_playbook_markdown(category, cur_cards, tz)
                    md_path = output_dir / "playbook" / f"{category}.md"
                    md_path.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write_text(md_path, md_text)
                    _record_local_rendered(store, f"playbook/{category}.md", md_text, snap_rev, dry_run=False)
                flush_delivery_outbox(store, cfg, output_dir, dry_run=False)
            else:
                applied_ops = len(anchor_attached) + len(planned_principles)
                merged_total = sum(len(v) for v in anchor_attached.values()) + sum(
                    len([m for m in op["claimed"] if m != op["reuse_id"]]) for op in planned_principles
                )
                inserted_new = sum(1 for op in planned_principles if not op["reuse_id"])

            after_cnt = len(rows) - merged_total + inserted_new
            return {
                "ok": True,
                "category": category,
                "provider": llm_res.get("provider"),
                "model": model_name,
                "before_count": len(rows),
                "after_count": after_cnt,
                "principles_updated": applied_ops,
                "cards_merged": merged_total,
            }
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


PLAYBOOK_FIELD_LIMITS = {
    "title": 120,
    "actionable_rule": 1000,
    "insight": 2000,
    "topic": 40,
    "source_quote": 500,
}


def create_manual_playbook_card(
    *,
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    category: str,
    title: str = "",
    actionable_rule: str = "",
    insight: str = "",
    topic: str = "",
    date_str: Optional[str] = None,
    source_quote: str = "",
    idem_key: Optional[str] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """手动/从追问对话一键存入一条受人工保护的核心经验准则（manual_edited=1，支持幂等重试，AI 精炼不会覆盖其文案）。"""
    if category not in ("work", "social", "relationship"):
        raise ValueError("invalid_playbook_category")
    tz = tz_from_cfg(cfg)
    raw_d = str(date_str or "").strip()
    if raw_d:
        try:
            d_str = dt.date.fromisoformat(raw_d).isoformat()
        except ValueError as exc:
            raise ValueError("invalid_date") from exc
    else:
        d_str = dt.datetime.now(tz).date().isoformat()

    clean_rule = str(actionable_rule or "").strip()
    clean_insight = str(insight or "").strip()
    clean_title = str(title or "").strip()
    clean_topic = str(topic or "").strip()
    clean_quote = str(source_quote or "").strip()
    for fname, fval in (
        ("title", clean_title),
        ("actionable_rule", clean_rule),
        ("insight", clean_insight),
        ("topic", clean_topic),
        ("source_quote", clean_quote),
    ):
        if len(fval) > PLAYBOOK_FIELD_LIMITS[fname]:
            raise ValueError(f"field_too_long:{fname}:{PLAYBOOK_FIELD_LIMITS[fname]}")
    if not clean_rule and not clean_insight:
        raise ValueError("empty_playbook_content")
    if not clean_title:
        seed = clean_rule or clean_insight
        first_part = re.split(r"[。！？；;\n]", seed, maxsplit=1)[0].strip()
        clean_title = (first_part or seed)[:32]
    if not clean_insight:
        clean_insight = clean_rule

    ts = now_ms()
    active_status = "approved" if category == "relationship" else "active"
    clean_idem = str(idem_key or "").strip()[:120]
    req_sig = molo_llm.sha256_short(
        json.dumps(
            {
                "category": category, "date": d_str, "topic": clean_topic,
                "title": clean_title, "rule": clean_rule, "insight": clean_insight, "quote": clean_quote,
            },
            sort_keys=True, ensure_ascii=False,
        ),
        24,
    )
    card_id = f"mp-{molo_llm.sha256_short(f'{category}|{d_str}|{clean_title}|{ts}|{uuid.uuid4().hex[:6]}', 10)}"
    ev_list = [{
        "card_id": card_id,
        "date": d_str,
        "title": clean_title,
        "source_quote": clean_quote,
        "insight": clean_insight[:180],
    }] if clean_quote else []
    card_obj = {
        "card_id": card_id,
        "display_category": category,
        "date": d_str,
        "topic": clean_topic,
        "title": clean_title,
        "insight": clean_insight,
        "actionable_rule": clean_rule,
        "source_quote": clean_quote,
        "status": active_status,
        "version": 1,
        "manual_edited": 1,
        "is_principle": 1,
        "evidence_count": 1,
        "evidence": ev_list,
    }
    mirror_synced = True
    rel_p = f"playbook/{category}.md"
    target_key = f"mirror:{rel_p}"

    if not dry_run:
        replayed_card: Optional[dict[str, Any]] = None
        with store.write_tx() as conn:
            if clean_idem:
                existing_idem = conn.execute(
                    "select request_hash, response_json from api_idempotency where idem_key=? and endpoint='playbook_create'",
                    (clean_idem,),
                ).fetchone()
                if existing_idem is not None:
                    if str(existing_idem["request_hash"] or "") != req_sig:
                        return {"ok": False, "error": "idempotency_key_conflict", "_http_status": 409}
                    try:
                        prev_resp = json.loads(existing_idem["response_json"] or "{}")
                        if isinstance(prev_resp, dict) and isinstance(prev_resp.get("card"), dict):
                            replayed_card = prev_resp["card"]
                    except ValueError:
                        replayed_card = None
            if replayed_card is None:
                conn.execute(
                    "insert into playbook_cards("
                    "card_id, source_identity, initial_category, display_category, date, topic, "
                    "title, insight, actionable_rule, source_key, source_quote, model, status, "
                    "version, source_changed_note, manual_edited, is_principle, evidence_count, "
                    "evidence_json, created_ms, decided_ms"
                    ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        card_id, None, category, category, d_str, clean_topic,
                        clean_title, clean_insight, clean_rule, None, clean_quote,
                        "manual_chat", active_status, 1, 0, 1, 1, 1,
                        json.dumps(ev_list, ensure_ascii=False), ts, ts,
                    ),
                )
                store.bump_outbox_in_tx(conn, target_key, "mirror", rel_path=rel_p)
                if clean_idem:
                    conn.execute(
                        "insert into api_idempotency("
                        "idem_key, endpoint, request_hash, state, response_json, status_code, created_ms, updated_ms"
                        ") values(?,?,?,?,?,?,?,?)",
                        (
                            clean_idem, "playbook_create", req_sig, "completed",
                            json.dumps({"ok": True, "card": card_obj}, ensure_ascii=False), 200, ts, ts,
                        ),
                    )
            else:
                card_obj = replayed_card

        with _publish_lock(store.state_dir):
            with store.read_tx() as conn:
                cur_cards = [
                    dict(r)
                    for r in conn.execute(
                        "select * from playbook_cards where display_category=? and status=? "
                        "order by coalesce(is_principle,0) desc, coalesce(evidence_count,1) desc, date desc, created_ms desc",
                        (category, active_status),
                    ).fetchall()
                ]
                ob = conn.execute("select desired_revision from delivery_outbox where target_key=?", (target_key,)).fetchone()
                snap_rev = int(ob["desired_revision"]) if ob else None
            md_text = render_playbook_markdown(category, cur_cards, tz)
            md_path = output_dir / "playbook" / f"{category}.md"
            md_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(md_path, md_text)
            _record_local_rendered(store, rel_p, md_text, snap_rev, dry_run=False)
        flush_delivery_outbox(store, cfg, output_dir, dry_run=False)
        with store.read_tx() as conn:
            ob_after = conn.execute(
                "select status, desired_revision, delivered_revision from delivery_outbox where target_key=?",
                (target_key,),
            ).fetchone()
            if ob_after is not None:
                mirror_synced = (
                    str(ob_after["status"]) == "delivered"
                    and int(ob_after["delivered_revision"] or 0) >= int(ob_after["desired_revision"] or 0)
                )

    return {
        "ok": True,
        "mirror_synced": mirror_synced,
        "card": card_obj,
    }


def backfill_scene_cards_for_day(
    *,
    store: MoloStateStore,
    date_str: str,
    cfg: dict[str, Any],
    day_data: dict[str, Any],
    track_points: list[dict[str, Any]],
    force_mock_llm: bool = False,
    max_cards: int = 8,
    recheck_day_fn: Optional[Callable[[], dict[str, Any]]] = None,
    llm_runner_fn: Optional[Callable[[list[str], str, bool, int, dict[str, str]], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    """为已完成历史复盘的一天补生成重点场景卡片，不改动待办与日报正文。"""
    tz = tz_from_cfg(cfg)
    tz_off = int(cfg.get("timezone_offset_hours", 8))
    quota_day_key = dt.datetime.now(tz).date().isoformat()
    day_marks = store.list_context_marks(date_str)
    speaker_personas = store.list_speaker_personas()
    ex_ranges = _excluded_spans(day_data, day_marks)
    all_utts = normalize_day_utterances(date_str, day_data, track_points, [], cfg, work_cutoff_ms=None)
    names = molo_llm.speaker_labels(speaker_personas)
    clean_utts = [
        {**u, "who_name": names.get(u.get("who"))}
        for u in all_utts if _reviewable(u) and not _overlaps_exclusion(u, ex_ranges)
    ]
    cands = select_stage_scene_candidates(day_data, day_marks, clean_utts, max_cards=max_cards)
    def snapshot(data):
        # 不能只依赖 /day rev。等长改写、hide/draft 以及私密范围变化都须使旧输入作废。
        lines = [ln for seg in data.get("segments") or [] for ln in seg.get("lines") or []]
        scenes = [(a, b, sc.get("mark_id"), sc.get("source"), sc.get("private"), sc.get("scene"))
                  for sc, a, b in _scene_ranges(data)]
        return molo_llm.sha256_short(json.dumps([lines, scenes], sort_keys=True, ensure_ascii=False))

    before = snapshot(day_data)
    scene_transcripts: dict[str, str] = {}
    for c in cands:
        lines = [
            f"[{u['time_str']}|{molo_llm.utterance_speaker(u)}] {u['text']}"
            for u in clean_utts if molo_llm.scene_contains_utterance(c, u)
        ]
        scene_transcripts[c["scene_id"]] = "\n".join(lines)
    user_context_prefix = molo_llm.format_user_context_prefix(_prompt_marks(day_data, day_marks), speaker_personas, tz_offset_hours=tz_off)
    res = molo_llm.run_scene_cards_backfill_codex(
        store=store, date_str=date_str, candidates=cands, scene_transcripts=scene_transcripts,
        cfg=cfg, quota_day_key=quota_day_key, user_context_prefix=user_context_prefix,
        force_mock=force_mock_llm, runner_fn=llm_runner_fn,
    )
    if not res.get("ok"):
        return {"ok": False, "date": date_str, "status": res.get("status"), "reason": res.get("reason")}
    recs = _build_scene_card_records(
        res.get("cards") or [], cands, clean_utts,
        stage="scene_backfill", source_origin=str(res.get("_provider") or "codex-cli"),
    )
    if snapshot(recheck_day_fn() if recheck_day_fn else day_data) != before:
        return {"ok": False, "date": date_str, "status": "superseded", "reason": "day_changed"}
    with store.write_tx() as conn:
        if store.day_marks_in_tx(conn, date_str) != day_marks:
            return {"ok": False, "date": date_str, "status": "superseded", "reason": "marks_changed"}
        store.delete_scene_cards_for_stage_in_tx(conn, date_str, "scene_backfill")
        written = store.upsert_scene_cards_in_tx(conn, date_str, recs)
    return {"ok": True, "date": date_str, "candidates": len(cands), "written": written, "cards": recs}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Molo Phase 1B/1C 两段式双模型复盘与 07:30 Apple 提醒引擎")
    parser.add_argument("--config", help="配置文件路径（默认 scripts/config.json）")
    parser.add_argument("--date", help="要复盘的日期 YYYY-MM-DD（默认今天）")
    parser.add_argument("--stage", default="both", choices=("both", "work_base", "evening_base", "late_delta", "correction_delta"))
    parser.add_argument("--period", choices=("weekly", "monthly", "yearly", "custom"), help="生成周报、月报、年报或自定义区间专项复盘")
    parser.add_argument("--self-mirror", choices=("snapshot", "monthly"), help="生成「AI 眼里的你」人物志（snapshot=近30天试看快照，monthly=完整自然月正式篇）")
    parser.add_argument("--mirror-month", default="", help="指定自然月 YYYY-MM（仅 --self-mirror monthly，默认上个月）")
    parser.add_argument("--mirror-provider", default="codex", choices=("codex", "gemini"), help="人物志推理模型视角（默认 codex）")
    parser.add_argument("--mirror-alt", action="store_true", help="生成第二视角解读（换个视角读我，不覆盖正式篇）")
    parser.add_argument("--distill-playbook", choices=("work", "social", "relationship"), help="AI 精炼合并指定分类经验库")
    parser.add_argument("--backfill-scene-cards", action="store_true", help="为指定日期补生成今日时间轴重点场景卡片")
    parser.add_argument("--add-playbook", action="store_true", help="直接新增一条受保护核心经验准则到经验库")
    parser.add_argument("--category", default="work", choices=("work", "social", "relationship"), help="经验分类（仅 --add-playbook）")
    parser.add_argument("--title", default="", help="经验标题（选填，仅 --add-playbook）")
    parser.add_argument("--rule", default="", help="核心可执行准则（仅 --add-playbook）")
    parser.add_argument("--insight", default="", help="底层洞见补充（选填，仅 --add-playbook）")
    parser.add_argument("--quote", default="", help="来源原话或案例（选填，仅 --add-playbook）")
    parser.add_argument("--start-date", help="自定义区间开始日期 YYYY-MM-DD（仅 --period custom）")
    parser.add_argument("--end-date", help="自定义区间结束日期 YYYY-MM-DD（仅 --period custom）")
    parser.add_argument("--topic", default="", help="自定义区间聚焦主题（选填，仅 --period custom）")
    parser.add_argument("--backfill", type=int, default=0, help="补算最近 N 天（含今天）")
    parser.add_argument("--force", action="store_true", help="显式允许跳过历史 readiness 等待门禁")
    parser.add_argument("--mock-file", help="使用本地模拟 JSON 文件（强制安全演练模式）")
    parser.add_argument("--mock-llm", action="store_true", help="使用本地确定性 mock 汇总（不调外部 CLI）")
    parser.add_argument("--dry-run", action="store_true", help="演练模式：隔离到 dry_run/，不写正式提醒或状态")
    args = parser.parse_args(argv)

    if args.config:
        cfg_path = Path(os.path.expanduser(args.config)).resolve()
        if not cfg_path.exists():
            raise FileNotFoundError(f"指定的配置文件不存在: {cfg_path}")
    else:
        env_cfg = os.environ.get("MOLO_REVIEW_CONFIG")
        home_cfg = Path(os.path.expanduser(os.environ.get("MOLO_HOME", "~/.molo"))).resolve() / "review" / "config.json"
        if env_cfg and Path(os.path.expanduser(env_cfg)).exists():
            cfg_path = Path(os.path.expanduser(env_cfg)).resolve()
        elif home_cfg.exists():
            cfg_path = home_cfg
        elif (HERE / "config.json").exists():
            cfg_path = HERE / "config.json"
        else:
            cfg_path = HERE / "config.example.json"
    cfg = load_json(cfg_path, {})

    tz = tz_from_cfg(cfg)
    raw_state = os.path.expanduser(str((cfg.get("paths") or {}).get("state_dir", "state")))
    raw_output = os.path.expanduser(str((cfg.get("paths") or {}).get("output_dir", "output")))
    state_dir = Path(raw_state).resolve() if os.path.isabs(raw_state) else (cfg_path.parent / raw_state).resolve()
    output_dir = Path(raw_output).resolve() if os.path.isabs(raw_output) else (cfg_path.parent / raw_output).resolve()

    effective_dry = bool(args.dry_run or args.mock_file)
    if args.add_playbook:
        store_dir = (state_dir / "dry_run") if effective_dry else state_dir
        store = MoloStateStore(store_dir)
        res = create_manual_playbook_card(
            store=store, cfg=cfg, output_dir=output_dir,
            category=args.category, title=args.title, actionable_rule=args.rule,
            insight=args.insight, topic=args.topic, date_str=args.date,
            source_quote=args.quote, dry_run=effective_dry,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.distill_playbook:
        store_dir = (state_dir / "dry_run") if effective_dry else state_dir
        store = MoloStateStore(store_dir)
        res = distill_playbook_category(
            store=store, cfg=cfg, output_dir=output_dir,
            category=args.distill_playbook, dry_run=effective_dry, force_mock_llm=bool(args.mock_llm or args.mock_file),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.backfill_scene_cards:
        bundle = json.loads(Path(args.mock_file).read_text(encoding="utf-8")) if args.mock_file else {}
        d_str = args.date or bundle.get("date") or dt.datetime.now(tz).date().isoformat()
        store = MoloStateStore(state_dir / "dry_run" if effective_dry else state_dir)
        if effective_dry:
            store.copy_day_marks_readonly(state_dir, d_str)
        day_url = f"/v1/day?date={urllib.parse.quote(d_str)}"
        if args.mock_file:
            day_data = bundle.get("day", bundle)
            track_points = (bundle.get("track") or {}).get("points") or []
        else:
            day_data = fetch_yuyin_json(cfg, day_url)
            try:
                track_points = (fetch_yuyin_json(cfg, f"/v1/track?date={urllib.parse.quote(d_str)}") or {}).get("points") or []
            except Exception:
                track_points = []
        res = backfill_scene_cards_for_day(
            store=store, date_str=d_str, cfg=cfg, day_data=day_data, track_points=track_points,
            recheck_day_fn=None if args.mock_file else lambda: fetch_yuyin_json(cfg, day_url),
            force_mock_llm=bool(args.mock_llm or args.mock_file),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.self_mirror:
        import molo_mirror
        # P1-07 FIX: mock 模式强制隔离到 dry_run/，绝不覆盖正式人物志
        mirror_dry = bool(effective_dry or args.mock_llm or args.mock_file)
        store_dir = (state_dir / "dry_run") if mirror_dry else state_dir
        store = MoloStateStore(store_dir)
        res = molo_mirror.run_self_mirror(
            store=store,
            cfg=cfg,
            output_dir=output_dir,
            kind=args.self_mirror,
            month_key=args.mirror_month or None,
            provider=args.mirror_provider,
            alt_view=bool(args.mirror_alt),
            dry_run=mirror_dry,
            force_mock_llm=bool(args.mock_llm or args.mock_file),
        )
        # P1-05 FIX: 命令行 stdout 仅输出精简任务元数据，不把完整人物志正文写入 /v1/molo/jobs 缓存
        compact_out = {
            "ok": bool(res.get("ok")),
            "mirror_key": res.get("mirror_key"),
            "kind": res.get("kind"),
            "alt_view": res.get("alt_view"),
            "status": res.get("status", "done" if res.get("ok") else "failed"),
            "reason": res.get("reason"),
        }
        print(json.dumps(compact_out, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.period:
        store_dir = (state_dir / "dry_run") if effective_dry else state_dir
        store = MoloStateStore(store_dir)
        res = run_periodic_review(
            store=store, cfg=cfg, output_dir=output_dir,
            period_type=args.period, target_date=args.date,
            start_date=args.start_date, end_date=args.end_date, focus_topic=args.topic,
            dry_run=effective_dry, force_mock_llm=bool(args.mock_llm or args.mock_file),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.mock_file:
        bundle = load_json(Path(args.mock_file), {})
        date_str = args.date or bundle.get("date") or dt.datetime.now(tz).date().isoformat()
        res, _ = process_single_day(
            date_str=date_str, cfg=cfg,
            day_data=bundle.get("day", bundle),
            track_points=(bundle.get("track") or {}).get("points") or [],
            state_dir=state_dir, output_dir=output_dir,
            dry_run=True, force_mock_llm=True, stage=args.stage,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    base_date = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(tz).date()
    dates = (
        [(base_date - dt.timedelta(days=i)).isoformat() for i in range(args.backfill - 1, -1, -1)]
        if args.backfill > 1
        else [base_date.isoformat()]
    )

    results = []
    had_error = False
    mem_rules = load_json(state_dir / "overrides.json", [])
    for d_str in dates:
        try:
            day_data = fetch_yuyin_json(cfg, f"/v1/day?date={urllib.parse.quote(d_str)}")
            try:
                track_data = fetch_yuyin_json(cfg, f"/v1/track?date={urllib.parse.quote(d_str)}")
                track_points = track_data.get("points") or []
            except Exception as track_err:
                print(f"[warn] {d_str} 获取 /v1/track 失败: {track_err}", file=sys.stderr)
                track_points = []
            res, mem_rules = process_single_day(
                date_str=d_str, cfg=cfg, day_data=day_data, track_points=track_points,
                state_dir=state_dir, output_dir=output_dir,
                dry_run=args.dry_run, force_mock_llm=args.mock_llm,
                rules_in_memory=mem_rules, stage=args.stage,
                force=args.force, fetcher=fetch_yuyin_json,
            )
            results.append(res)
            st_map = res.get("stages") or {}
            if any(
                (v.get("status") not in ("done", "empty", None))
                for v in st_map.values()
                if isinstance(v, dict)
            ):
                had_error = True
        except Exception as err:
            had_error = True
            results.append({"date": d_str, "error": str(err)})

    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if had_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
