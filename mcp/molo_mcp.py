#!/usr/bin/env python3
"""Molo 本地只读记忆 MCP Server（Stdio）。

安全与架构边界：
1. 严格只读短事务：SQLite 强制 URI `mode=ro` + `PRAGMA query_only=ON` + `PRAGMA busy_timeout=500` + `BEGIN DEFERRED`（禁用 `immutable=1`，兼容 WAL 并发）；连接内仅执行原始 SQL 拉取，关闭连接后再在内存做过滤与格式化，绝不长时间占用读事务；
2. 零敏感文件读取：不读取 `config.json`、`server.env`、`token`、`admin_password`、`track`(GPS)、`devices`、`pair_codes`、`admin_sessions`；
3. Fail-Closed 隐私保护：任一隐私依赖库（`molo_state.db` / `molo.db`）或隐私表（`labels` / `context_marks`）缺失或不可读时，拒绝返回受保护数据；严格校验 `labels.private=1`、`context_marks.exclude_from_review=1`（含跨午夜、全天闭区间、无 `end_ms` 按 15 分钟）以及 `hide=1`/`low=1`/`conf<0.5`；
4. 默认严格 `work` 隔离：伴侣画像、生活复盘、生活待办、周期复盘生活段均不在默认 `work` 中暴露；今日实时转写按局部标记优先于全天背景标记保守分类；
5. 防幻觉与预算可控：Playbook 仅返回生效态且复核来源隐私；Todos 默认仅返回已确认 `synced`；声纹低置信度按原始浮点比较 `< match_other` 拦截；所有工具强制整包字符预算，上下文围绕锚点对称裁剪，分页采用稳定 keyset 游标；
6. stdout 严禁打印日志，所有诊断信息仅写 stderr。
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import re
import sqlite3
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Iterator, Optional

from mcp.server.fastmcp import FastMCP

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [molo-mcp] %(levelname)s %(message)s",
    stream=sys.stderr,
)
LOG = logging.getLogger("molo-mcp")

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SOURCE_KEY_RE = re.compile(r"^([^:]+):(\d+):(\d+)(?:#(\d+))?$")
CURSOR_RE = re.compile(r"^(\d+)\|(.+)$")

MIN_DATE = dt.date(2020, 1, 1)
MAX_DATE = dt.date(2100, 12, 31)
MIN_MS = 946_684_800_000        # 2000-01-01 UTC
MAX_MS = 4_102_444_800_000      # 2100-01-01 UTC

CONF_HIDE = 0.5
CONF_OK = 0.7
LOW_QUALITY_FLAGS = frozenset({"no_speech", "music", "noise", "asr_down", "low_snr", "clipped", "low_agree", "fallback", "runaway"})
DEFAULT_MATCH_OTHER = 0.48
DEFAULT_MAX_CHARS = 7500
MAX_DATE_SPAN_DAYS = 90
MAX_REVIEW_SPAN_DAYS = 60
POINT_MARK_WINDOW_MS = 15 * 60_000

WORK_MARK_TAGS = frozenset({"meeting", "one_on_one", "overtime", "business_trip"})
LIFE_MARK_TAGS = frozenset({"relationship", "social", "workout", "vacation", "entertainment", "travel"})

mcp = FastMCP(
    "molo-memory",
    instructions=(
        "Molo 本地只读记忆库（默认只查工作范围 work，不编造事实）。"
        "写周报/总结优先调 get_reviews + get_todos；查原话防扯皮先调 search_transcripts 再用 get_transcript_context 拉前后上下文；"
        "重要谈话前调 get_person_brief。关键结论必须附带 [YYYY-MM-DD HH:MM] 出处；未查到记录必须明确说明。"
    ),
)


class _PrivacyDependencyError(RuntimeError):
    """隐私过滤所需的数据库或核心表不可用时抛出，强制 fail-closed。"""


# ---------------------------------------------------------------------------
# 运行时配置与严格只读短事务
# ---------------------------------------------------------------------------

def _resolve_runtime() -> dict[str, Any]:
    """仅从环境变量与标准目录约定解析路径，绝不读取含 token/Bark key/GPS 坐标的 config.json。"""
    molo_home = Path(os.path.expanduser(os.environ.get("MOLO_HOME", "~/.molo"))).resolve()
    state_db = Path(
        os.path.expanduser(os.environ.get("MOLO_STATE_DB", str(molo_home / "review" / "state" / "molo_state.db")))
    ).resolve()
    data_db = Path(
        os.path.expanduser(
            os.environ.get(
                "MOLO_DATA_DB",
                str(Path(os.path.expanduser(os.environ.get("MOLO_DATA", str(molo_home / "data")))) / "molo.db"),
            )
        )
    ).resolve()

    try:
        tz_hours = float(os.environ.get("MOLO_TZ_OFFSET_HOURS", "8"))
    except ValueError:
        tz_hours = 8.0
    tz = dt.timezone(dt.timedelta(hours=max(-12.0, min(14.0, tz_hours))))

    try:
        match_other = float(os.environ.get("MOLO_MATCH_OTHER", os.environ.get("ASR_SPK_MATCH_OTHER", str(DEFAULT_MATCH_OTHER))))
    except ValueError:
        match_other = DEFAULT_MATCH_OTHER

    work_start = os.environ.get("MOLO_WORK_START", "08:30")
    work_end = os.environ.get("MOLO_WORK_END", "18:00")
    holidays = {x.strip() for x in os.environ.get("MOLO_HOLIDAYS", "").split(",") if x.strip()}
    extra_workdays = {x.strip() for x in os.environ.get("MOLO_EXTRA_WORKDAYS", "").split(",") if x.strip()}
    force_scope = os.environ.get("MOLO_FORCE_SCOPE", "").strip().lower()
    if force_scope not in ("", "work"):
        force_scope = "work"

    return {
        "state_db": state_db,
        "data_db": data_db,
        "tz": tz,
        "match_other": match_other,
        "work_weekdays": {0, 1, 2, 3, 4},
        "work_start": work_start,
        "work_end": work_end,
        "holidays": holidays,
        "extra_workdays": extra_workdays,
        "force_scope": force_scope,
    }


@contextlib.contextmanager
def _open_ro(db_path: Path, *, required_name: str = "") -> Iterator[sqlite3.Connection]:
    """严格只读短事务打开 SQLite（兼容 WAL，禁用 immutable=1）。文件不存在抛出 _PrivacyDependencyError。"""
    if not db_path.exists():
        label = required_name or db_path.name
        raise _PrivacyDependencyError(f"必需数据库 {label} 不存在或不可访问，已拒绝读取以保护隐私边界")
    conn: Optional[sqlite3.Connection] = None
    in_tx = False
    try:
        uri = f"file:{urllib.parse.quote(str(db_path), safe='/:')}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0, isolation_level=None)
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 500")
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN DEFERRED")
        in_tx = True
        yield conn
    except sqlite3.Error as exc:
        raise _PrivacyDependencyError(f"只读打开 {db_path.name} 失败：{exc}") from exc
    finally:
        if conn is not None:
            if in_tx:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
            try:
                conn.close()
            except Exception:
                pass


def _query_required(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = (), *, dep_name: str) -> list[dict[str, Any]]:
    """隐私/核心依赖查询：缺表或异常时 fail-closed 抛出 _PrivacyDependencyError。"""
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except sqlite3.OperationalError as exc:
        raise _PrivacyDependencyError(f"关键依赖表 {dep_name} 不可用（{exc}），已拒绝返回数据") from exc


def _query_optional(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """非隐私附属表查询：仅在 no such table/column 时返回空列表。"""
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if "no such table" in msg or "no such column" in msg:
            return []
        raise


# ---------------------------------------------------------------------------
# 参数、时间、隐私区间与预算工具函数
# ---------------------------------------------------------------------------

def _parse_date(raw: str, default: dt.date) -> dt.date:
    s = str(raw or "").strip()
    if not s:
        return default
    if not DATE_RE.match(s):
        raise ValueError(f"日期格式须为 YYYY-MM-DD，收到：{s!r}")
    try:
        d = dt.date.fromisoformat(s)
    except ValueError as exc:
        raise ValueError(f"无效日期：{s!r}") from exc
    if d < MIN_DATE or d > MAX_DATE:
        raise ValueError(f"日期超出有效范围 ({MIN_DATE} .. {MAX_DATE})：{s!r}")
    return d


def _day_bounds_ms(d: dt.date, tz: dt.timezone) -> tuple[int, int]:
    start_ms = int(dt.datetime(d.year, d.month, d.day, tzinfo=tz).timestamp() * 1000)
    nxt = d + dt.timedelta(days=1)
    end_ms = int(dt.datetime(nxt.year, nxt.month, nxt.day, tzinfo=tz).timestamp() * 1000)
    return start_ms, end_ms


def _resolve_date_range(
    start_date: str,
    end_date: str,
    *,
    tz: dt.timezone,
    default_days: int,
    max_days: int,
) -> tuple[str, str, int, int]:
    today = dt.datetime.now(tz).date()
    end_d = _parse_date(end_date, today)
    start_d = _parse_date(start_date, max(MIN_DATE, end_d - dt.timedelta(days=max(0, default_days - 1))))
    if start_d > end_d:
        raise ValueError(f"start_date ({start_d}) 不能晚于 end_date ({end_d})")
    if (end_d - start_d).days + 1 > max_days:
        start_d = end_d - dt.timedelta(days=max_days - 1)
    start_ms, _ = _day_bounds_ms(start_d, tz)
    _, end_ms = _day_bounds_ms(end_d, tz)
    return start_d.isoformat(), end_d.isoformat(), start_ms, end_ms


def _validate_ms(ms: int, label: str = "start_ms") -> int:
    if isinstance(ms, bool) or not isinstance(ms, int) or not (MIN_MS <= ms <= MAX_MS):
        raise ValueError(f"{label} 超出有效毫秒时间戳范围")
    return ms


def _fmt_time(ms: Optional[int], tz: dt.timezone, with_sec: bool = False) -> str:
    if not ms or not (MIN_MS <= int(ms) <= MAX_MS):
        return ""
    d = dt.datetime.fromtimestamp(int(ms) / 1000.0, tz)
    return d.strftime("%H:%M:%S" if with_sec else "%H:%M")


def _fmt_datetime(ms: Optional[int], tz: dt.timezone) -> str:
    if not ms or not (MIN_MS <= int(ms) <= MAX_MS):
        return ""
    return dt.datetime.fromtimestamp(int(ms) / 1000.0, tz).strftime("%Y-%m-%d %H:%M")


def _norm_scope(raw: str, rt: Optional[dict[str, Any]] = None) -> str:
    s = str(raw or "work").strip().lower()
    if s not in ("work", "life", "all"):
        raise ValueError("scope 仅支持 'work' | 'life' | 'all'")
    if rt and rt.get("force_scope") == "work" and s != "work":
        raise PermissionError("当前远程入口已强制锁定为 work 范围，禁止访问 life / all 数据")
    return s


def _json_len(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def _trim_text(text: Any, max_len: int = 320) -> str:
    s = str(text or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"


def _parse_hhmm(raw: str, fallback: tuple[int, int]) -> tuple[int, int]:
    try:
        h, m = str(raw).strip().split(":")
        return int(h), int(m)
    except Exception:
        return fallback


def _source_key_span(source_key: str, fallback_t_ms: int = 0) -> tuple[int, int]:
    m = SOURCE_KEY_RE.match(str(source_key or "").strip())
    if m:
        a, b = int(m.group(2)), int(m.group(3))
        return (a, max(a, b))
    if fallback_t_ms > 0:
        return fallback_t_ms, fallback_t_ms + 1000
    return 0, 0


def _build_exclusion_spans(
    private_labels: list[dict[str, Any]],
    exclude_marks: list[dict[str, Any]],
) -> list[tuple[int, int]]:
    """合并私密标签与排除标记为有序区间表，用于快速闭区间重叠判断。"""
    raw_spans: list[tuple[int, int]] = []
    for r in private_labels:
        a, b = int(r["a_ms"]), int(r["b_ms"])
        if b >= a:
            raw_spans.append((a, b))
    for r in exclude_marks:
        a = int(r["start_ms"] or 0)
        b_raw = r.get("end_ms")
        # 对齐 review_engine.py：无 end_ms 的快捷打点按 15 分钟窗口处理，而非吞掉全天
        b = int(b_raw) if b_raw is not None else (a + POINT_MARK_WINDOW_MS)
        if b >= a:
            raw_spans.append((a, b))
    if not raw_spans:
        return []
    raw_spans.sort()
    merged: list[tuple[int, int]] = [raw_spans[0]]
    for a, b in raw_spans[1:]:
        pa, pb = merged[-1]
        if a <= pb + 1:
            merged[-1] = (pa, max(pb, b))
        else:
            merged.append((a, b))
    return merged


def _is_excluded(a_ms: int, b_ms: int, spans: list[tuple[int, int]]) -> bool:
    """闭区间重叠判断（兼容 iOS 全天 23:59:59.999 边界），利用有序表二分加速。"""
    if not spans:
        return False
    lo, hi = 0, len(spans) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        sa, sb = spans[mid]
        if sb < a_ms:
            lo = mid + 1
        elif sa > b_ms:
            hi = mid - 1
        else:
            return True
    return False


def _day_fully_excluded(date_str: str, spans: list[tuple[int, int]], tz: dt.timezone) -> bool:
    """判断某天是否已被单段或多段排除区间覆盖 ≥20 小时（用于过滤补打的全天排除标记对应的旧复盘）。"""
    if not spans:
        return False
    d = dt.date.fromisoformat(date_str)
    da, db = _day_bounds_ms(d, tz)
    covered = 0
    for sa, sb in spans:
        if sb < da:
            continue
        if sa > db:
            break
        ov = min(db, sb) - max(da, sa)
        if ov > 0:
            covered += ov
    return covered >= 20 * 3600_000


def _day_has_stale_private_leak(
    date_str: str,
    private_labels: list[dict[str, Any]],
    exclude_marks: list[dict[str, Any]],
    tz: dt.timezone,
    *,
    stage_updated_ms: int = 0,
) -> bool:
    """检查该日是否被全天排除，或存在覆盖该日的新增局部私密标签（updated_ms >= stage_updated_ms，或无时间戳时保守拦截）。"""
    d = dt.date.fromisoformat(date_str)
    da, db = _day_bounds_ms(d, tz)
    spans = _build_exclusion_spans(private_labels, exclude_marks)
    if _day_fully_excluded(date_str, spans, tz):
        return True
    for r in private_labels:
        a, b = int(r["a_ms"]), int(r["b_ms"])
        if a <= db and b >= da:
            u_ms = int(r.get("updated_ms") or 0)
            if stage_updated_ms <= 0 or u_ms == 0 or u_ms >= stage_updated_ms:
                return True
    return False


def _build_personas(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        try:
            aliases = json.loads(r.get("aliases_json") or "[]")
            if not isinstance(aliases, list):
                aliases = []
        except ValueError:
            aliases = []
        sid = str(r["speaker_id"])
        out[sid] = {
            "speaker_id": sid,
            "display_name": str(r.get("display_name") or sid),
            "relation": str(r.get("relation") or "other"),
            "persona_note": str(r.get("persona_note") or ""),
            "aliases": [str(a).strip() for a in aliases if str(a).strip()],
            "voice_enrolled": bool(r.get("voice_enrolled")),
        }
    return out


def _speaker_display(who: Optional[str], personas: dict[str, dict[str, Any]]) -> str:
    w = str(who or "").strip()
    if not w or w == "other":
        return "别人"
    if w == "me":
        return "我"
    p = personas.get(w)
    return p["display_name"] if p else w


def _match_persona(query: str, personas: dict[str, dict[str, Any]]) -> Optional[dict[str, Any]]:
    q = str(query or "").strip().lower()
    if not q:
        return None
    if q in ("me", "我", "本人", "自己"):
        return {"speaker_id": "me", "display_name": "我", "relation": "self", "persona_note": "", "aliases": [], "voice_enrolled": True}
    for p in personas.values():
        if q == p["speaker_id"].lower() or q == p["display_name"].lower():
            return p
        if any(q == a.lower() for a in p["aliases"]):
            return p
    for p in personas.values():
        if q in p["display_name"].lower() or any(q in a.lower() for a in p["aliases"]):
            return p
    return None


def _is_low_quality_live_utt(row: dict[str, Any]) -> bool:
    """对齐 molo_server.py：conf < 0.7 或异常 flags 判为低质量噪声。"""
    conf = row.get("conf")
    if conf is not None and float(conf) < CONF_OK:
        return True
    raw_flags = str(row.get("flags") or "").strip()
    if raw_flags:
        fset = {f.strip().lower() for f in raw_flags.split(",") if f.strip()}
        if fset & LOW_QUALITY_FLAGS:
            return True
    return False


def _classify_provisional_category(
    start_ms: int,
    end_ms: int,
    marks: list[dict[str, Any]],
    rt: dict[str, Any],
) -> str:
    """为今日实时转写做保守的 work/life 预分类：局部具体活动标记（如 relationship）严格优先于全天背景标记（如 business_trip）。"""
    overlapping: list[tuple[int, str]] = []
    for mk in marks:
        if mk.get("exclude_from_review"):
            continue
        ma = int(mk.get("start_ms") or 0)
        mb_raw = mk.get("end_ms")
        mb = int(mb_raw) if mb_raw is not None else (ma + POINT_MARK_WINDOW_MS)
        if start_ms <= mb and end_ms >= ma:
            tag = str(mk.get("tag") or "")
            if tag in LIFE_MARK_TAGS:
                overlapping.append((max(0, mb - ma), "life"))
            elif tag in WORK_MARK_TAGS:
                overlapping.append((max(0, mb - ma), "work"))
    if overlapping:
        # 时长更短的局部标记优先；同长度时 life 优先（保守隔离）
        overlapping.sort(key=lambda t: (t[0], 0 if t[1] == "life" else 1))
        return overlapping[0][1]

    d = dt.datetime.fromtimestamp(start_ms / 1000.0, rt["tz"])
    ds = d.date().isoformat()
    is_workday = (ds in rt["extra_workdays"]) or (d.weekday() in rt["work_weekdays"] and ds not in rt["holidays"])
    if not is_workday:
        return "life"
    sh, sm = _parse_hhmm(rt["work_start"], (8, 30))
    eh, em = _parse_hhmm(rt["work_end"], (18, 0))
    cur_min = d.hour * 60 + d.minute
    if (sh * 60 + sm) <= cur_min < (eh * 60 + em):
        return "work"
    return "life"


# ---------------------------------------------------------------------------
# 短事务快照拉取（连接内只做 SQL，内存做所有逻辑）
# ---------------------------------------------------------------------------

def _query_personas_rows(sc: sqlite3.Connection, rt: dict[str, Any]) -> list[dict[str, Any]]:
    """读取 speaker_personas；兼容旧库缺 aliases_json 列，强制 work 模式下缺表时 fail-closed。"""
    try:
        return [
            dict(r)
            for r in sc.execute(
                "SELECT speaker_id, display_name, relation, persona_note, aliases_json, voice_enrolled "
                "FROM speaker_personas ORDER BY speaker_id"
            ).fetchall()
        ]
    except sqlite3.OperationalError as exc:
        if "no such column" in str(exc).lower():
            try:
                rows = [
                    dict(r)
                    for r in sc.execute(
                        "SELECT speaker_id, display_name, relation, persona_note, voice_enrolled "
                        "FROM speaker_personas ORDER BY speaker_id"
                    ).fetchall()
                ]
                for r in rows:
                    r["aliases_json"] = "[]"
                return rows
            except sqlite3.OperationalError as exc2:
                if rt.get("force_scope") == "work":
                    raise _PrivacyDependencyError(f"强制工作模式下关键依赖表 speaker_personas 不可用（{exc2}），已拒绝返回数据") from exc2
                return []
        if rt.get("force_scope") == "work":
            raise _PrivacyDependencyError(f"强制工作模式下关键依赖表 speaker_personas 不可用（{exc}），已拒绝返回数据") from exc
        return []


def _fetch_privacy_and_utterance_snapshot(
    rt: dict[str, Any],
    *,
    start_date: str,
    end_date: str,
    start_ms: int,
    end_ms: int,
) -> dict[str, Any]:
    """在极短只读事务中分别从 molo_state.db 和 molo.db 拉取原始行并立即释放连接。"""
    # 跨午夜扩展 1 天窗口，确保覆盖前夜开始、今日结束的排除/私密标记与跨日转写
    pad_ms = 86_400_000
    ext_s_ms = max(0, start_ms - pad_ms)
    ext_e_ms = end_ms + pad_ms

    with _open_ro(rt["state_db"], required_name="molo_state.db") as sc:
        exclude_marks = _query_required(
            sc,
            "SELECT date, start_ms, end_ms, tag, exclude_from_review FROM context_marks "
            "WHERE exclude_from_review = 1 AND start_ms <= ? AND (coalesce(end_ms, start_ms + ?) >= ?)",
            (ext_e_ms, POINT_MARK_WINDOW_MS, ext_s_ms),
            dep_name="context_marks",
        )
        all_marks = _query_optional(
            sc,
            "SELECT date, start_ms, end_ms, tag, location, title, note, exclude_from_review FROM context_marks "
            "WHERE start_ms <= ? AND (coalesce(end_ms, start_ms + ?) >= ?) ORDER BY start_ms ASC",
            (end_ms, POINT_MARK_WINDOW_MS, start_ms),
        )
        persona_rows = _query_personas_rows(sc, rt)
        # 强依赖 utterance_ledger（缺表时 fail-closed，杜绝隐藏句借由实时补查复活！）
        ledger_rows = _query_required(
            sc,
            "SELECT date, source_key, device, start_ms, end_ms, who, text, hide, low, category, status "
            "FROM utterance_ledger WHERE date >= ? AND date <= ? ORDER BY start_ms ASC",
            (start_date, end_date),
            dep_name="utterance_ledger",
        )

    with _open_ro(rt["data_db"], required_name="molo.db") as dc:
        private_labels = _query_required(
            dc,
            "SELECT a_ms, b_ms FROM labels WHERE private = 1 AND b_ms >= ? AND a_ms <= ?",
            (ext_s_ms, ext_e_ms),
            dep_name="labels",
        )
        checks_rows = _query_optional(
            dc,
            "SELECT device, start_ms, fixed, fixed_who FROM checks WHERE start_ms >= ? AND start_ms < ?",
            (ext_s_ms, ext_e_ms),
        )
        # 兼容极简表结构（测试/老库可能无 flags 列）
        try:
            live_rows = [
                dict(r)
                for r in dc.execute(
                    "SELECT device, start_ms, end_ms, text, who, score, conf, flags FROM utt "
                    "WHERE start_ms >= ? AND start_ms < ? ORDER BY start_ms ASC, id ASC",
                    (ext_s_ms, ext_e_ms),
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            live_rows = _query_optional(
                dc,
                "SELECT device, start_ms, end_ms, text, who, score, conf FROM utt "
                "WHERE start_ms >= ? AND start_ms < ? ORDER BY start_ms ASC, id ASC",
                (ext_s_ms, ext_e_ms),
            )

    return {
        "exclude_marks": exclude_marks,
        "all_marks": all_marks,
        "personas": _build_personas(persona_rows),
        "ledger_rows": ledger_rows,
        "private_labels": private_labels,
        "checks_rows": checks_rows,
        "live_rows": live_rows,
    }


def _split_partner_personas(
    personas: dict[str, dict[str, Any]],
    rt: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], set[str], set[str]]:
    """在强制 work 模式下彻底剥离伴侣人物并返回其 ID/称呼集合，用于输出侧统一脱敏并消除存在性探测。"""
    if rt.get("force_scope") != "work":
        return personas, set(), set()
    visible: dict[str, dict[str, Any]] = {}
    partner_ids: set[str] = set()
    partner_tokens: set[str] = set()
    for pid, p in personas.items():
        if p.get("relation") == "partner":
            partner_ids.add(pid)
            partner_tokens.add(pid.lower())
            dn = str(p.get("display_name") or "").strip().lower()
            if dn:
                partner_tokens.add(dn)
            for a in p.get("aliases") or []:
                al = str(a or "").strip().lower()
                if al:
                    partner_tokens.add(al)
        else:
            visible[pid] = p
    return visible, partner_ids, partner_tokens


def _build_merged_utterances(
    snap: dict[str, Any],
    *,
    start_ms: int,
    end_ms: int,
    scope: str,
    include_provisional: bool,
    rt: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[tuple[int, int]], dict[tuple[str, int], dict[str, Any]]]:
    """纯内存组装干净转写，不持有任何 SQLite 事务。"""
    tz = rt["tz"]
    today_str = dt.datetime.now(tz).date().isoformat()
    match_other = float(rt["match_other"])
    personas, partner_ids, partner_tokens = _split_partner_personas(snap["personas"], rt)
    ex_spans = _build_exclusion_spans(snap["private_labels"], snap["exclude_marks"])
    marks = snap["all_marks"]

    checks_map: dict[tuple[str, int], dict[str, str]] = {}
    for r in snap["checks_rows"]:
        checks_map[(str(r["device"]), int(r["start_ms"]))] = {
            "fixed": str(r.get("fixed") or "").strip(),
            "fixed_who": str(r.get("fixed_who") or "").strip(),
        }

    # 用 live_meta_map 记录 molo.db 最新状态（区分「utt 中存在且 who=NULL」vs「utt 中不存在」）
    live_meta_map: dict[tuple[str, int], dict[str, Any]] = {}
    for r in snap["live_rows"]:
        key = (str(r["device"]), int(r["start_ms"]))
        live_meta_map[key] = {
            "who": str(r["who"]) if r.get("who") is not None else None,
            "raw_score": float(r["score"]) if r.get("score") is not None else None,
            "conf": float(r["conf"]) if r.get("conf") is not None else None,
            "flags": str(r.get("flags") or ""),
            "low_quality": _is_low_quality_live_utt(r),
        }

    def _enrich(
        *,
        date_s: str,
        source_key: str,
        dev: str,
        s_ms: int,
        e_ms: int,
        raw_who: Optional[str],
        raw_text: str,
        category: str,
        provisional: bool,
    ) -> dict[str, Any]:
        chk = checks_map.get((dev, s_ms)) or {}
        text = chk.get("fixed") or raw_text
        speaker_manual = bool(chk.get("fixed_who"))
        live_meta = live_meta_map.get((dev, s_ms))
        if speaker_manual:
            who = chk["fixed_who"]
            raw_score = None
        elif live_meta is not None:
            # 若 molo.db 已存在该句（含被清空为 NULL 的情形），以最新 molo.db 为准，绝不回退旧 ledger 身份
            who = live_meta["who"] or "other"
            raw_score = live_meta["raw_score"]
        else:
            who = raw_who or "other"
            raw_score = None

        # 强制 work 模式下仅按精确 partner speaker_id 脱敏，绝不用伴侣别名覆盖同名/重名合法同事
        if partner_ids and who in partner_ids:
            who = "other"
            raw_score = None

        is_third_party = who not in ("", "me", "other")
        # 严格用未四舍五入的原始浮点做门槛比较（杜绝 0.4799 -> 0.480 误放行）
        low_conf = bool(is_third_party and not speaker_manual and raw_score is not None and raw_score < match_other)
        score_out = round(raw_score, 3) if raw_score is not None else None
        item: dict[str, Any] = {
            "date": date_s,
            "time": _fmt_time(s_ms, tz, with_sec=True),
            "timestamp": _fmt_datetime(s_ms, tz),
            "start_ms": s_ms,
            "end_ms": e_ms,
            "source_key": source_key,
            "speaker_id": who,
            "speaker": _speaker_display(who, personas),
            "score": score_out,
            "_raw_score": raw_score,
            "speaker_manual": speaker_manual,
            "speaker_low_confidence": low_conf,
            "category": category,
            "provisional": provisional,
            "text": text,
        }
        if low_conf and score_out is not None:
            item["speaker_warning"] = f"声纹低置信度({score_out:.2f}<{match_other:.2f})，疑为路人误认"
        return item

    records: list[dict[str, Any]] = []
    seen_sk: set[str] = set()
    seen_dev_start: set[tuple[str, int]] = set()

    # 1. 先登记所有 ledger 键（含 hide=1 / low=1 / 非 active），杜绝被实时补查复活！
    for r in snap["ledger_rows"]:
        dev = str(r.get("device") or "default")
        s_ms = int(r["start_ms"])
        e_ms = int(r["end_ms"])
        sk = str(r["source_key"])
        seen_sk.add(sk)
        seen_dev_start.add((dev, s_ms))

        if int(r.get("hide") or 0) != 0 or int(r.get("low") or 0) != 0 or str(r.get("status") or "") != "active":
            continue
        # 若 molo.db 最新复核已把该句判为极低可信度 (<0.5)，同步隐藏
        live_meta = live_meta_map.get((dev, s_ms))
        if live_meta and live_meta["conf"] is not None and live_meta["conf"] < CONF_HIDE:
            continue
        if _is_excluded(s_ms, e_ms, ex_spans):
            continue
        cat = str(r.get("category") or "life")
        if scope != "all" and cat != scope:
            continue
        txt = str(r.get("text") or "").strip()
        if not txt:
            continue
        records.append(
            _enrich(
                date_s=str(r["date"]),
                source_key=sk,
                dev=dev,
                s_ms=s_ms,
                e_ms=e_ms,
                raw_who=r.get("who"),
                raw_text=txt,
                category=cat,
                provisional=False,
            )
        )

    # 2. 仅对「今天」尚未入 utterance_ledger 的实时转写做补查，并立即写入去重集合防止自身重复
    if include_provisional:
        for r in snap["live_rows"]:
            dev = str(r.get("device") or "default")
            s_ms = int(r["start_ms"])
            e_ms = int(r["end_ms"])
            if not (start_ms <= s_ms < end_ms):
                continue
            date_s = dt.datetime.fromtimestamp(s_ms / 1000.0, tz).date().isoformat()
            if date_s != today_str:
                continue
            sk = f"{dev}:{s_ms}:{e_ms}"
            if sk in seen_sk or (dev, s_ms) in seen_dev_start:
                continue
            seen_sk.add(sk)
            seen_dev_start.add((dev, s_ms))
            if _is_low_quality_live_utt(r):
                continue
            if _is_excluded(s_ms, e_ms, ex_spans):
                continue
            txt = str(r.get("text") or "").strip()
            if not txt:
                continue
            prov_cat = _classify_provisional_category(s_ms, e_ms, marks, rt)
            if scope != "all" and prov_cat != scope:
                continue
            records.append(
                _enrich(
                    date_s=date_s,
                    source_key=sk,
                    dev=dev,
                    s_ms=s_ms,
                    e_ms=e_ms,
                    raw_who=r.get("who"),
                    raw_text=txt,
                    category=prov_cat,
                    provisional=True,
                )
            )

    records.sort(key=lambda x: (x["start_ms"], x["source_key"]))
    return records, ex_spans, live_meta_map


def _query_private_labels(dc: sqlite3.Connection, where_sql: str = "", params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    """查询 labels(private=1)，兼容测试表无 updated_ms 列的情形，缺 labels 表强制 fail-closed。"""
    clause = f"WHERE private = 1 {where_sql}" if where_sql else "WHERE private = 1"
    try:
        return [dict(r) for r in dc.execute(f"SELECT a_ms, b_ms, updated_ms FROM labels {clause}", params).fetchall()]
    except sqlite3.OperationalError as exc:
        if "no such column" in str(exc).lower():
            return _query_required(dc, f"SELECT a_ms, b_ms FROM labels {clause}", params, dep_name="labels")
        raise _PrivacyDependencyError(f"关键依赖表 labels 不可用（{exc}），已拒绝返回数据") from exc


def _collect_card_source_keys(
    row: dict[str, Any],
    card_sk_map: dict[str, str],
) -> tuple[list[str], bool]:
    """收集 Playbook 卡片自身及 evidence_json 中全部来源键，并返回是否存在无法核验的截断/缺失来源（fail-closed）。"""
    keys: list[str] = []
    unverifiable = False
    sk = str(row.get("source_key") or "").strip()
    if sk:
        keys.append(sk)
    raw_ev = row.get("evidence_json")
    ev_list: list[Any] = []
    if raw_ev not in (None, "", "[]"):
        try:
            parsed = json.loads(raw_ev) if isinstance(raw_ev, str) else raw_ev
        except ValueError:
            return keys, True
        if not isinstance(parsed, list):
            return keys, True
        ev_list = parsed
        for ev in ev_list:
            if not isinstance(ev, dict):
                unverifiable = True
                continue
            found_one = False
            esk = str(ev.get("source_key") or "").strip()
            if esk:
                keys.append(esk)
                found_one = True
            cid = str(ev.get("card_id") or "").strip()
            if cid:
                if cid not in card_sk_map or not card_sk_map[cid]:
                    unverifiable = True
                else:
                    keys.append(card_sk_map[cid])
                    found_one = True
            if not found_one:
                unverifiable = True

    ev_cnt = int(row.get("evidence_count") or 1)
    if ev_list:
        if ev_cnt > len(ev_list):
            unverifiable = True
    elif ev_cnt > 1:
        unverifiable = True
    return keys, unverifiable


def _playbook_card_excluded(
    row: dict[str, Any],
    ex_spans: list[tuple[int, int]],
    card_sk_map: dict[str, str],
    hidden_sks: Optional[set[str]] = None,
    ledger_cat_by_sk: Optional[dict[str, str]] = None,
) -> bool:
    """检查 Playbook 卡片自身及精炼合并卡所有原始子卡片是否落入隐私/排除区间、已隐藏或来源缺失/截断（fail-closed）。"""
    keys, unverifiable = _collect_card_source_keys(row, card_sk_map)
    if unverifiable:
        return True
    for sk in keys:
        if hidden_sks and sk in hidden_sks:
            return True
        if ledger_cat_by_sk is not None and sk not in ledger_cat_by_sk:
            return True
        ta, tb = _source_key_span(sk)
        if ta and _is_excluded(ta, tb, ex_spans):
            return True
    return False


def _playbook_card_is_life_sourced(
    row: dict[str, Any],
    card_sk_map: dict[str, str],
    ledger_cat_by_sk: dict[str, str],
) -> bool:
    """判断一张 Playbook 卡片的原始来源（含精炼合并子卡）是否来自 life 对话，防止 work 范围混入生活内容。"""
    keys, unverifiable = _collect_card_source_keys(row, card_sk_map)
    if unverifiable:
        return True
    for sk in keys:
        cat = ledger_cat_by_sk.get(sk)
        if cat == "life":
            return True
    return False


def _query_playbook_rows(state_conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """读取生效 Playbook 卡片以及全量 card_id -> source_key 映射（用于追溯精炼卡的子卡隐私来源）。"""
    all_sk_rows = _query_optional(state_conn, "SELECT card_id, source_key FROM playbook_cards")
    card_sk_map = {str(r["card_id"]): str(r.get("source_key") or "").strip() for r in all_sk_rows}
    try:
        active_rows = [
            dict(r)
            for r in state_conn.execute(
                "SELECT card_id, display_category, date, topic, title, insight, actionable_rule, "
                "source_key, source_quote, is_principle, evidence_count, evidence_json "
                "FROM playbook_cards "
                "WHERE (display_category IN ('work','social') AND status = 'active') "
                "   OR (display_category = 'relationship' AND status = 'approved') "
                "ORDER BY is_principle DESC, evidence_count DESC, date DESC, created_ms DESC"
            ).fetchall()
        ]
    except sqlite3.OperationalError:
        active_rows = _query_optional(
            state_conn,
            "SELECT card_id, display_category, date, topic, title, insight, actionable_rule, "
            "source_key, source_quote, is_principle, evidence_count "
            "FROM playbook_cards "
            "WHERE (display_category IN ('work','social') AND status = 'active') "
            "   OR (display_category = 'relationship' AND status = 'approved') "
            "ORDER BY is_principle DESC, evidence_count DESC, date DESC, created_ms DESC",
        )
    return active_rows, card_sk_map


def _strip_internal(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if not k.startswith("_")}


def _pack_with_budget(
    items: list[dict[str, Any]],
    *,
    base_payload: dict[str, Any],
    items_key: str,
    total_matched: Optional[int] = None,
    has_more_after_page: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
    trim_base_lists: tuple[str, ...] = (),
    reserve_chars: int = 0,
) -> dict[str, Any]:
    """严格按整包总字符预算打包（覆盖基础载荷、主列表与预留字段），绝不超预算且不误报末页截断。"""
    budget = max(1500, int(max_chars) - max(0, int(reserve_chars)))
    out = dict(base_payload)
    base_trimmed = False

    out[items_key] = []
    out["returned_count"] = 0
    out["total_matched"] = total_matched if total_matched is not None else len(items)
    out["truncated"] = False
    out["hint"] = "结果已按上下文预算截断，请缩小日期范围、补充关键词或使用游标继续查看。"

    for bk in trim_base_lists:
        lst = out.get(bk)
        if not isinstance(lst, list):
            continue
        while lst and _json_len(out) > int(budget * 0.65):
            lst.pop()
            base_trimmed = True

    kept: list[dict[str, Any]] = []
    out[items_key] = kept
    used = _json_len(out)
    item_clipped = False
    for raw_it in items:
        it = _strip_internal(raw_it)
        cost = _json_len(it) + 2
        if used + cost > budget:
            item_clipped = True
            break
        kept.append(it)
        used += cost

    out["returned_count"] = len(kept)
    truncated = base_trimmed or item_clipped or has_more_after_page
    out["truncated"] = truncated
    if not truncated:
        out.pop("hint", None)
    return out


# ---------------------------------------------------------------------------
# 6 个核心只读 MCP Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_reviews(
    start_date: str = "",
    end_date: str = "",
    scope: str = "work",
    include_periodic: bool = True,
    include_scene_cards: bool = True,
    include_second_opinion: bool = False,
) -> dict[str, Any]:
    """获取指定日期范围内的 Molo 结构化复盘摘要（日复盘 + 场景精炼卡 + 周/月复盘）。

    Args:
        start_date: 开始日期 YYYY-MM-DD（默认近 7 天）
        end_date: 结束日期 YYYY-MM-DD（默认今天）
        scope: 范围 'work'（默认，仅工作）| 'life'（生活/社交/亲密）| 'all'
        include_periodic: 是否附带覆盖该时间段的周/月复盘汇总
        include_scene_cards: 是否附带结构化场景精炼卡
        include_second_opinion: 是否附带第二视角（Gemini）盲点与表达补充
    """
    rt = _resolve_runtime()
    try:
        sc = _norm_scope(scope, rt)
    except PermissionError as exc:
        return {"error": str(exc), "scope": "work", "days": []}
    s_date, e_date, s_ms, e_ms = _resolve_date_range(
        start_date, end_date, tz=rt["tz"], default_days=7, max_days=MAX_REVIEW_SPAN_DAYS
    )
    tz = rt["tz"]

    try:
        with _open_ro(rt["state_db"], required_name="molo_state.db") as state_conn:
            exclude_marks = _query_required(
                state_conn,
                "SELECT date, start_ms, end_ms FROM context_marks WHERE exclude_from_review = 1",
                dep_name="context_marks",
            )
            persona_rows = _query_personas_rows(state_conn, rt)
            stage_rows = _query_optional(
                state_conn,
                "SELECT date, stage, status, primary_hash, primary_json, second_opinion_json, updated_ms "
                "FROM stage_runs WHERE date >= ? AND date <= ? AND status = 'done' ORDER BY date DESC, updated_ms ASC",
                (s_date, e_date),
            )
            sc_rows = (
                _query_optional(
                    state_conn,
                    "SELECT date, a_ms, b_ms, stage, scene_name, title, gist, quote_text, quote_who, quote_t_ms, good, improve "
                    "FROM scene_cards WHERE date >= ? AND date <= ? ORDER BY date DESC, a_ms ASC",
                    (s_date, e_date),
                )
                if include_scene_cards
                else []
            )
            p_rows = (
                _query_optional(
                    state_conn,
                    "SELECT period_key, period_type, start_date, end_date, summary_json, updated_ms "
                    "FROM periodic_reviews WHERE status = 'done' AND end_date >= ? AND start_date <= ? ORDER BY start_date DESC LIMIT 6",
                    (s_date, e_date),
                )
                if include_periodic
                else []
            )
            if include_periodic and not p_rows:
                p_rows = _query_optional(
                    state_conn,
                    "SELECT period_key, period_type, start_date, end_date, summary_json "
                    "FROM periodic_reviews WHERE status = 'done' AND end_date >= ? AND start_date <= ? ORDER BY start_date DESC LIMIT 6",
                    (s_date, e_date),
                )
        with _open_ro(rt["data_db"], required_name="molo.db") as data_conn:
            private_labels = _query_private_labels(data_conn)
    except _PrivacyDependencyError as exc:
        return {"error": str(exc), "scope": sc, "start_date": s_date, "end_date": e_date, "days": []}

    raw_personas = _build_personas(persona_rows)
    personas, partner_ids, partner_tokens = _split_partner_personas(raw_personas, rt)
    ex_spans = _build_exclusion_spans(private_labels, exclude_marks)
    excluded_days: set[str] = set()

    by_day: dict[str, dict[str, Any]] = {}
    for r in stage_rows:
        d = str(r["date"])
        if d in excluded_days or _day_has_stale_private_leak(
            d, private_labels, exclude_marks, tz, stage_updated_ms=int(r.get("updated_ms") or 0)
        ):
            excluded_days.add(d)
            continue
        stage = str(r["stage"])
        try:
            pj = json.loads(r.get("primary_json") or "{}")
        except ValueError:
            pj = {}
        if not isinstance(pj, dict):
            pj = {}
        day_obj = by_day.setdefault(d, {"date": d})

        if stage == "work_base" and sc in ("work", "all"):
            work_block: dict[str, Any] = {
                "headline": _trim_text(pj.get("headline", ""), 180),
                "highlights": [_trim_text(x, 220) for x in (pj.get("highlights") or [])[:8]],
                "tech_and_project": [_trim_text(x, 220) for x in (pj.get("tech_and_project") or [])[:8]],
                "communication_and_org": [_trim_text(x, 220) for x in (pj.get("communication_and_org") or [])[:6]],
                "growth_insights": [_trim_text(x, 200) for x in (pj.get("growth_insights") or [])[:5]],
            }
            day_obj["work"] = {k: v for k, v in work_block.items() if v}

        if stage in ("evening_base", "late_delta", "correction_delta"):
            ws = pj.get("work_supplement") or []
            if ws and sc in ("work", "all"):
                day_obj.setdefault("work_supplement", []).extend(_trim_text(x, 200) for x in ws[:6])
            if sc in ("life", "all"):
                if pj.get("life_headline") and not day_obj.get("life_headline"):
                    day_obj["life_headline"] = _trim_text(pj.get("life_headline"), 180)
                sp = pj.get("social_playbook") or []
                if sp:
                    day_obj.setdefault("social_playbook", []).extend(_trim_text(x, 200) for x in sp[:5])
                rc = pj.get("relationship_coach") or []
                if rc:
                    filtered_rc = []
                    for x in rc[:5]:
                        if not isinstance(x, dict):
                            continue
                        sk = str(x.get("source_key") or "")
                        ta, tb = _source_key_span(sk)
                        if ta and _is_excluded(ta, tb, ex_spans):
                            continue
                        filtered_rc.append({
                            "scene": _trim_text(x.get("scene", ""), 100),
                            "quote": _trim_text(x.get("quote", ""), 160),
                            "needs": _trim_text(x.get("needs", ""), 140),
                            "better_phrasing": _trim_text(x.get("better_phrasing", ""), 180),
                            "source_key": sk,
                        })
                    if filtered_rc:
                        day_obj.setdefault("relationship_coach", []).extend(filtered_rc)

        if include_second_opinion and r.get("second_opinion_json"):
            try:
                so = json.loads(r["second_opinion_json"])
            except ValueError:
                so = {}
            if (
                isinstance(so, dict)
                and so.get("status") == "done"
                and str(so.get("_based_on_primary_hash") or "") == str(r.get("primary_hash") or "")
            ):
                is_work_stage = stage == "work_base"
                if (is_work_stage and sc in ("work", "all")) or ((not is_work_stage) and sc in ("life", "all")):
                    day_obj.setdefault("second_opinion", []).append({
                        "stage": stage,
                        "blind_spots": [_trim_text(x, 200) for x in (so.get("blind_spots") or [])[:4]],
                        "long_term_takeaway": _trim_text(so.get("long_term_takeaway", ""), 200),
                    })

    for r in sc_rows:
        d = str(r["date"])
        if d in excluded_days or _day_fully_excluded(d, ex_spans, tz):
            continue
        a_ms, b_ms = int(r["a_ms"]), int(r["b_ms"])
        if _is_excluded(a_ms, b_ms, ex_spans):
            continue
        stg = str(r.get("stage") or "")
        is_work_card = stg == "work_base" or "work" in stg
        if sc == "work" and not is_work_card:
            continue
        if sc == "life" and is_work_card:
            continue
        day_obj = by_day.setdefault(d, {"date": d})
        raw_qw = str(r.get("quote_who") or "").strip()
        if not raw_qw:
            qw_out = ""
        elif rt.get("force_scope") == "work":
            # 强制 work 模式下 scene_cards.quote_who 仅白名单放行「我/别人」与当前非伴侣人物（消除改名/截断/重名后缀绕过及伴侣别名干扰同事）
            if raw_qw in ("me", "我"):
                qw_out = "我"
            elif raw_qw in ("other", "别人"):
                qw_out = "别人"
            elif raw_qw in personas:
                qw_out = personas[raw_qw]["display_name"]
            else:
                matched_non_partner = next(
                    (p["display_name"] for p in personas.values() if p["display_name"] == raw_qw),
                    None,
                )
                qw_out = matched_non_partner if matched_non_partner is not None else "别人"
        else:
            qw_out = _speaker_display(raw_qw, personas)
        day_obj.setdefault("scene_cards", []).append({
            "time": f"{_fmt_time(a_ms, tz)}-{_fmt_time(b_ms, tz)}",
            "scene": str(r.get("scene_name") or ""),
            "title": _trim_text(r.get("title"), 100),
            "gist": _trim_text(r.get("gist"), 200),
            "quote": _trim_text(r.get("quote_text"), 160),
            "quote_who": qw_out,
            "quote_time": _fmt_time(r.get("quote_t_ms"), tz) if r.get("quote_t_ms") else "",
        })

    periodic_list: list[dict[str, Any]] = []
    for r in p_rows:
        # 若周期覆盖范围内存在被全天排除的日期，跳过该周期复盘防泄漏
        try:
            ps = dt.date.fromisoformat(str(r["start_date"]))
            pe = dt.date.fromisoformat(str(r["end_date"]))
        except ValueError:
            continue
        cur_d = ps
        has_excluded_day = False
        p_upd = int(r.get("updated_ms") or 0)
        while cur_d <= pe:
            if _day_has_stale_private_leak(cur_d.isoformat(), private_labels, exclude_marks, tz, stage_updated_ms=p_upd):
                has_excluded_day = True
                break
            cur_d += dt.timedelta(days=1)
        if has_excluded_day:
            continue
        try:
            sj = json.loads(r.get("summary_json") or "{}")
        except ValueError:
            sj = {}
        if not isinstance(sj, dict):
            continue
        p_item: dict[str, Any] = {
            "period_key": str(r["period_key"]),
            "period_type": str(r["period_type"]),
            "range": f"{r['start_date']} ~ {r['end_date']}",
        }
        if sc == "work":
            # 周期复盘的 headline / growth_wins / next_period_focus 混合工作与生活，work 范围仅输出纯工作段
            p_item["work_summary"] = [_trim_text(x, 220) for x in (sj.get("work_summary") or [])[:6]]
        elif sc == "life":
            p_item["life_and_social"] = [_trim_text(x, 220) for x in (sj.get("life_and_social") or [])[:6]]
            p_item["recurring_patterns"] = [_trim_text(x, 200) for x in (sj.get("recurring_patterns") or [])[:4]]
        else:
            p_item["headline"] = _trim_text(sj.get("headline", ""), 180)
            p_item["work_summary"] = [_trim_text(x, 220) for x in (sj.get("work_summary") or [])[:6]]
            p_item["life_and_social"] = [_trim_text(x, 220) for x in (sj.get("life_and_social") or [])[:5]]
            p_item["growth_wins"] = [_trim_text(x, 200) for x in (sj.get("growth_wins") or [])[:4]]
            p_item["next_period_focus"] = [_trim_text(x, 200) for x in (sj.get("next_period_focus") or [])[:4]]
        periodic_list.append(p_item)

    days_sorted = [by_day[d] for d in sorted(by_day.keys(), reverse=True) if len(by_day[d]) > 1]
    base: dict[str, Any] = {
        "scope": sc,
        "start_date": s_date,
        "end_date": e_date,
        "periodic_reviews": periodic_list,
    }
    return _pack_with_budget(
        days_sorted,
        base_payload=base,
        items_key="days",
        total_matched=len(days_sorted),
        trim_base_lists=("periodic_reviews",),
    )


@mcp.tool()
def get_todos(
    start_date: str = "",
    end_date: str = "",
    scope: str = "work",
    include_candidates: bool = False,
    keyword: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """查询 Molo 待办与口头承诺（默认只查工作范围 + 已确认同步进 Apple 提醒的正式待办）。

    Args:
        start_date: 开始日期 YYYY-MM-DD（默认近 14 天）
        end_date: 结束日期 YYYY-MM-DD（默认今天）
        scope: 'work'（默认）| 'life' | 'all'
        include_candidates: 默认 False（仅返回已确认 synced 待办）；设为 True 时才附带标注为 [未确认候选] 的自动提取项
        keyword: 可选关键词过滤（匹配标题或原话，空格分隔多词 AND）
        limit: 最大返回条数（1..100，默认 50）
    """
    rt = _resolve_runtime()
    try:
        sc = _norm_scope(scope, rt)
    except PermissionError as exc:
        return {"error": str(exc), "scope": "work", "todos": []}
    s_date, e_date, s_ms, e_ms = _resolve_date_range(
        start_date, end_date, tz=rt["tz"], default_days=14, max_days=MAX_DATE_SPAN_DAYS
    )
    lim = max(1, min(100, int(limit)))
    kws = [k.lower() for k in str(keyword or "").split() if k.strip()]
    tz = rt["tz"]
    pad_ms = 86_400_000

    try:
        with _open_ro(rt["state_db"], required_name="molo_state.db") as state_conn:
            exclude_marks = _query_required(
                state_conn,
                "SELECT date, start_ms, end_ms FROM context_marks WHERE exclude_from_review = 1 AND start_ms <= ? AND coalesce(end_ms, start_ms + ?) >= ?",
                (e_ms + pad_ms, POINT_MARK_WINDOW_MS, max(0, s_ms - pad_ms)),
                dep_name="context_marks",
            )
            allowed_statuses = ("synced", "candidate") if include_candidates else ("synced",)
            marks_sql = ",".join("?" * len(allowed_statuses))
            sql = (
                "SELECT todo_id, date, category, owner, commitment_level, source_key, source_time_ms, source_quote, "
                "title, due_date, due_time, status "
                f"FROM todos WHERE date >= ? AND date <= ? AND status IN ({marks_sql}) "
            )
            params: list[Any] = [s_date, e_date, *allowed_statuses]
            if sc != "all":
                sql += "AND category = ? "
                params.append(sc)
            sql += "ORDER BY CASE WHEN status = 'synced' THEN 0 ELSE 1 END, date DESC, source_time_ms DESC"
            rows = _query_optional(state_conn, sql, tuple(params))
            ledger_cat_rows = _query_required(
                state_conn,
                "SELECT source_key, device, start_ms, category, hide, low, status FROM utterance_ledger WHERE date >= ? AND date <= ?",
                (s_date, e_date),
                dep_name="utterance_ledger",
            )
        with _open_ro(rt["data_db"], required_name="molo.db") as data_conn:
            private_labels = _query_required(
                data_conn,
                "SELECT a_ms, b_ms FROM labels WHERE private = 1 AND b_ms >= ? AND a_ms <= ?",
                (max(0, s_ms - pad_ms), e_ms + pad_ms),
                dep_name="labels",
            )
            low_conf_utts = _query_optional(
                data_conn,
                "SELECT device, start_ms FROM utt WHERE start_ms >= ? AND start_ms < ? AND conf IS NOT NULL AND conf < ?",
                (max(0, s_ms - pad_ms), e_ms + pad_ms, CONF_HIDE),
            )
    except _PrivacyDependencyError as exc:
        return {"error": str(exc), "scope": sc, "todos": []}

    ex_spans = _build_exclusion_spans(private_labels, exclude_marks)
    ledger_meta = {str(r["source_key"]): r for r in ledger_cat_rows}
    hidden_live_keys = {(str(r["device"]), int(r["start_ms"])) for r in low_conf_utts}

    items: list[dict[str, Any]] = []
    for r in rows:
        sk = str(r.get("source_key") or "").strip()
        if sk:
            lm = ledger_meta.get(sk)
            if not lm:
                continue
            if int(lm.get("hide") or 0) != 0 or int(lm.get("low") or 0) != 0 or str(lm.get("status") or "") != "active":
                continue
            if (str(lm.get("device") or "default"), int(lm.get("start_ms") or 0)) in hidden_live_keys:
                continue
            if sc != "all" and str(lm.get("category") or "") != sc:
                continue
        t_ms = int(r.get("source_time_ms") or 0)
        ta, tb = _source_key_span(sk, t_ms)
        if ta and _is_excluded(ta, tb, ex_spans):
            continue
        title = str(r.get("title") or "").strip()
        quote = str(r.get("source_quote") or "").strip()
        blob = f"{title} {quote}".lower()
        if kws and not all(k in blob for k in kws):
            continue
        is_confirmed = str(r["status"]) == "synced"
        items.append({
            "todo_id": str(r["todo_id"]),
            "date": str(r["date"]),
            "time": _fmt_time(t_ms or ta, tz) if (t_ms or ta) else "",
            "category": str(r["category"]),
            "confirmed": is_confirmed,
            "status_label": "已确认提醒" if is_confirmed else "[未确认候选]",
            "title": _trim_text(title, 180),
            "due_date": str(r.get("due_date") or ""),
            "due_time": str(r.get("due_time") or ""),
            "owner": str(r.get("owner") or ""),
            "source_key": sk,
            "source_quote": _trim_text(quote, 220),
        })

    total = len(items)
    page = items[:lim]
    base = {
        "scope": sc,
        "start_date": s_date,
        "end_date": e_date,
        "include_candidates": bool(include_candidates),
    }
    return _pack_with_budget(
        page,
        base_payload=base,
        items_key="todos",
        total_matched=total,
        has_more_after_page=len(page) < total,
    )


@mcp.tool()
def search_transcripts(
    query: str = "",
    speaker: str = "",
    start_date: str = "",
    end_date: str = "",
    scope: str = "work",
    include_provisional: bool = True,
    allow_low_confidence_speaker: bool = False,
    limit: int = 25,
    cursor: str = "",
) -> dict[str, Any]:
    """跨天/跨月检索原始转写原话（支持关键词 AND、说话人别名自动展开、今日实时补齐、稳定游标分页与声纹低置信度护栏）。

    Args:
        query: 关键词（空格分隔多个词表示同时包含；可为空，例如单查某人发言）
        speaker: 说话人称呼、别名或 speaker_id（如 '张总'/'张明'/'me'；自动匹配发言与提及）
        start_date: 开始日期 YYYY-MM-DD（默认近 14 天，单次最多跨 90 天）
        end_date: 结束日期 YYYY-MM-DD（默认今天）
        scope: 'work'（默认）| 'life' | 'all'
        include_provisional: 是否补查 molo.db 中今日尚未复盘的实时转写（默认 True，仅限当天）
        allow_low_confidence_speaker: 按 speaker 筛选时是否包含声纹低置信度(<0.48)匹配（默认 False，防路人误认）
        limit: 单页返回条数（1..50，默认 25）
        cursor: 上一次返回的 next_cursor 稳定游标（留空从最新开始）
    """
    rt = _resolve_runtime()
    try:
        sc = _norm_scope(scope, rt)
    except PermissionError as exc:
        return {"error": str(exc), "scope": "work", "hits": []}
    s_date, e_date, s_ms, e_ms = _resolve_date_range(
        start_date, end_date, tz=rt["tz"], default_days=14, max_days=MAX_DATE_SPAN_DAYS
    )
    kws = [k.lower() for k in str(query or "").split() if k.strip()]
    spk_q = str(speaker or "").strip()
    if not kws and not spk_q:
        return {"error": "请至少提供 query 关键词或 speaker 说话人之一", "hits": []}
    lim = max(1, min(50, int(limit)))

    cur_pair: Optional[tuple[int, str]] = None
    raw_cur = str(cursor or "").strip()
    if raw_cur:
        m = CURSOR_RE.match(raw_cur)
        if not m:
            raise ValueError("cursor 格式无效，请原样传入上一次返回的 next_cursor")
        cur_pair = (int(m.group(1)), m.group(2))

    try:
        snap = _fetch_privacy_and_utterance_snapshot(rt, start_date=s_date, end_date=e_date, start_ms=s_ms, end_ms=e_ms)
    except _PrivacyDependencyError as exc:
        return {"error": str(exc), "scope": sc, "hits": []}

    raw_personas = snap["personas"]
    # work 模式下从检索人物表彻底剥离伴侣人物，确保模糊查询与普通不存在称呼路径完全一致（消除存在性探测与同事遮蔽）
    search_personas = (
        {pid: p for pid, p in raw_personas.items() if p.get("relation") != "partner"}
        if sc == "work"
        else raw_personas
    )
    matched_persona = _match_persona(spk_q, search_personas) if spk_q else None
    utts, _, _ = _build_merged_utterances(
        snap, start_ms=s_ms, end_ms=e_ms, scope=sc, include_provisional=include_provisional, rt=rt
    )

    matched_hits: list[dict[str, Any]] = []
    skipped_low_conf = 0
    for u in utts:
        txt_l = u["text"].lower()
        if kws and not all(k in txt_l for k in kws):
            continue
        if spk_q:
            if matched_persona:
                target_id = matched_persona["speaker_id"]
                names = [matched_persona["display_name"].lower(), *(a.lower() for a in matched_persona["aliases"])]
                by_voice = u["speaker_id"] == target_id
                by_mention = any(n and n in txt_l for n in names) if target_id != "me" else False
                if by_voice and u["speaker_low_confidence"] and not allow_low_confidence_speaker:
                    skipped_low_conf += 1
                    if not by_mention:
                        continue
                if not by_voice and not by_mention:
                    continue
                match_reason = "speaker_voice" if (by_voice and (not u["speaker_low_confidence"] or allow_low_confidence_speaker)) else "text_mention"
            else:
                q_l = spk_q.lower()
                by_voice = (q_l == u["speaker_id"].lower()) or (q_l in u["speaker"].lower())
                by_mention = q_l in txt_l
                if by_voice and u["speaker_low_confidence"] and not allow_low_confidence_speaker:
                    skipped_low_conf += 1
                    if not by_mention:
                        continue
                if not by_voice and not by_mention:
                    continue
                match_reason = "speaker_voice" if (by_voice and (not u["speaker_low_confidence"] or allow_low_confidence_speaker)) else "text_mention"
        else:
            match_reason = "keyword"

        hit: dict[str, Any] = {
            "date": u["date"],
            "time": u["time"],
            "start_ms": u["start_ms"],
            "source_key": u["source_key"],
            "speaker": u["speaker"],
            "speaker_id": u["speaker_id"],
            "score": u["score"],
            "speaker_low_confidence": u["speaker_low_confidence"],
            "category": u["category"],
            "provisional": u["provisional"],
            "match_reason": match_reason,
            "text": _trim_text(u["text"], 300),
        }
        if u.get("speaker_warning"):
            hit["speaker_warning"] = u["speaker_warning"]
        matched_hits.append(hit)

    # 严格按 (start_ms, source_key) 降序排列，并用稳定 keyset 游标分页（并发新增不重复翻页）
    matched_hits.sort(key=lambda h: (h["start_ms"], h["source_key"]), reverse=True)
    total = len(matched_hits)
    after_cursor = (
        [h for h in matched_hits if (h["start_ms"], h["source_key"]) < cur_pair]
        if cur_pair is not None
        else matched_hits
    )
    page = after_cursor[:lim]
    base: dict[str, Any] = {
        "scope": sc,
        "start_date": s_date,
        "end_date": e_date,
        "query": query,
        "speaker_resolved": matched_persona["display_name"] if matched_persona else (spk_q or None),
        "skipped_low_confidence_speaker_matches": skipped_low_conf,
    }
    res = _pack_with_budget(
        page,
        base_payload=base,
        items_key="hits",
        total_matched=total,
        has_more_after_page=len(after_cursor) > len(page),
        reserve_chars=96,
    )
    returned_hits = res["hits"]
    if returned_hits and (len(after_cursor) > len(returned_hits)):
        last = returned_hits[-1]
        res["next_cursor"] = f"{last['start_ms']}|{last['source_key']}"
        res["truncated"] = True
    return res


@mcp.tool()
def get_transcript_context(
    date: str = "",
    start_ms: int = 0,
    source_key: str = "",
    before: int = 10,
    after: int = 10,
    scope: str = "work",
) -> dict[str, Any]:
    """根据 search_transcripts / get_todos 返回的 source_key 或 date+start_ms，拉取该句前后的完整对话上下文。

    Args:
        date: 日期 YYYY-MM-DD（若传入 source_key 可省略）
        start_ms: 锚点句子开始毫秒时间戳（若传入 source_key 可省略）
        source_key: 锚点句子唯一键（格式 device:start_ms:end_ms 或含 #N 重复后缀）
        before: 向前取多少句（0..30，默认 10）
        after: 向后取多少句（0..30，默认 10）
        scope: 'work'（默认，仅同范围上下文）| 'life' | 'all'
    """
    rt = _resolve_runtime()
    tz = rt["tz"]
    try:
        sc = _norm_scope(scope, rt)
    except PermissionError as exc:
        return {"error": str(exc), "scope": "work", "anchor_found": False, "context": []}
    n_before = max(0, min(30, int(before)))
    n_after = max(0, min(30, int(after)))

    sk = str(source_key or "").strip()
    anchor_ms = int(start_ms or 0)
    date_s = str(date or "").strip()
    if sk:
        m = SOURCE_KEY_RE.match(sk)
        if not m:
            return {"error": f"source_key 格式无效：{sk!r}", "anchor_found": False, "context": []}
        anchor_ms = _validate_ms(int(m.group(2)), "source_key.start_ms")
        if not date_s:
            date_s = dt.datetime.fromtimestamp(anchor_ms / 1000.0, tz).date().isoformat()
    else:
        if not date_s or anchor_ms <= 0:
            return {"error": "请提供 source_key，或同时提供 date (YYYY-MM-DD) 与 start_ms", "anchor_found": False, "context": []}
        anchor_ms = _validate_ms(anchor_ms, "start_ms")

    s_date, e_date, day_s_ms, day_e_ms = _resolve_date_range(date_s, date_s, tz=tz, default_days=1, max_days=1)

    try:
        snap = _fetch_privacy_and_utterance_snapshot(rt, start_date=s_date, end_date=e_date, start_ms=day_s_ms, end_ms=day_e_ms)
    except _PrivacyDependencyError as exc:
        return {"error": str(exc), "date": s_date, "scope": sc, "anchor_found": False, "context": []}

    utts, _, _ = _build_merged_utterances(
        snap, start_ms=day_s_ms, end_ms=day_e_ms, scope=sc, include_provisional=True, rt=rt
    )
    if not utts:
        return {"date": s_date, "scope": sc, "anchor_found": False, "context": [], "hint": "当天在当前 scope 下无可用记录"}

    idx = -1
    if sk:
        # 显式传入 source_key 时必须精确匹配，绝不静默替换成其他句子！
        for i, u in enumerate(utts):
            if u["source_key"] == sk:
                idx = i
                break
    else:
        best_i, best_diff = -1, 120_000
        for i, u in enumerate(utts):
            diff = abs(u["start_ms"] - anchor_ms)
            if diff <= best_diff:
                best_diff = diff
                best_i = i
        idx = best_i

    if idx < 0:
        return {"date": s_date, "scope": sc, "anchor_found": False, "context": [], "hint": "未找到对应锚点句子（可能已被隐私/过滤规则屏蔽，或位于其他 scope）"}

    lo = max(0, idx - n_before)
    hi = min(len(utts), idx + n_after + 1)

    def _fmt_ctx(i: int) -> dict[str, Any]:
        u = utts[i]
        row: dict[str, Any] = {
            "is_anchor": i == idx,
            "time": u["time"],
            "start_ms": u["start_ms"],
            "source_key": u["source_key"],
            "speaker": u["speaker"],
            "speaker_low_confidence": u["speaker_low_confidence"],
            "provisional": u["provisional"],
            "text": _trim_text(u["text"], 320),
        }
        if u.get("speaker_warning"):
            row["speaker_warning"] = u["speaker_warning"]
        return row

    # 从锚点向外对称扩展并受总预算控制，保证 is_anchor=True 永远保留在结果中！
    base_out: dict[str, Any] = {
        "date": s_date,
        "scope": sc,
        "anchor_found": True,
        "anchor_source_key": utts[idx]["source_key"],
        "context": [],
        "returned_count": 0,
        "total_matched": hi - lo,
        "truncated": False,
        "hint": "上下文窗口已围绕锚点对称截断，可缩小 before/after 查看指定方向。",
    }
    used = _json_len(base_out)
    selected_indices: list[int] = [idx]
    anchor_item = _fmt_ctx(idx)
    used += _json_len(anchor_item) + 2
    formatted_map: dict[int, dict[str, Any]] = {idx: anchor_item}
    truncated = False

    step = 1
    while (idx - step >= lo) or (idx + step < hi):
        added_any = False
        for cand_i in (idx - step, idx + step):
            if cand_i < lo or cand_i >= hi:
                continue
            c_item = _fmt_ctx(cand_i)
            cost = _json_len(c_item) + 2
            if used + cost > DEFAULT_MAX_CHARS:
                truncated = True
                continue
            formatted_map[cand_i] = c_item
            selected_indices.append(cand_i)
            used += cost
            added_any = True
        if not added_any and truncated:
            break
        step += 1

    selected_indices.sort()
    ctx_list = [formatted_map[i] for i in selected_indices]
    base_out["context"] = ctx_list
    base_out["returned_count"] = len(ctx_list)
    base_out["truncated"] = truncated or (len(ctx_list) < (hi - lo))
    if not base_out["truncated"]:
        base_out.pop("hint", None)
    return base_out


@mcp.tool()
def get_person_brief(
    person: str = "",
    days: int = 30,
    scope: str = "work",
    include_candidates: bool = False,
) -> dict[str, Any]:
    """重要谈话/汇报前的「30 秒人物备忘速查」：拉取人物画像 + 近期高置信度互动/提及 + 相关待办 + 沟通经验提醒。

    Args:
        person: 人物称呼、别名或 speaker_id（留空则返回当前 scope 允许查看的人物目录）
        days: 回溯天数（1..90，默认 30 天）
        scope: 'work'（默认）| 'life' | 'all'
        include_candidates: 是否附带标注为 [未确认候选] 的待办（默认 False）
    """
    rt = _resolve_runtime()
    try:
        sc = _norm_scope(scope, rt)
    except PermissionError as exc:
        return {"error": str(exc), "scope": "work", "found": False}
    lookback = max(1, min(MAX_DATE_SPAN_DAYS, int(days)))
    tz = rt["tz"]
    s_date, e_date, s_ms, e_ms = _resolve_date_range("", "", tz=tz, default_days=lookback, max_days=MAX_DATE_SPAN_DAYS)

    try:
        snap = _fetch_privacy_and_utterance_snapshot(rt, start_date=s_date, end_date=e_date, start_ms=s_ms, end_ms=e_ms)
        with _open_ro(rt["state_db"], required_name="molo_state.db") as state_conn:
            sc_rows = _query_optional(
                state_conn,
                "SELECT date, a_ms, b_ms, stage, scene_name, title, gist, quote_text, quote_who, quote_t_ms "
                "FROM scene_cards WHERE date >= ? AND date <= ? ORDER BY date DESC, a_ms DESC",
                (s_date, e_date),
            )
            statuses = ("synced", "candidate") if include_candidates else ("synced",)
            marks_sql = ",".join("?" * len(statuses))
            todo_sql = (
                "SELECT todo_id, date, category, title, due_date, due_time, status, source_quote, source_key, source_time_ms "
                f"FROM todos WHERE date >= ? AND date <= ? AND status IN ({marks_sql}) "
            )
            t_params: list[Any] = [s_date, e_date, *statuses]
            if sc != "all":
                todo_sql += "AND category = ? "
                t_params.append(sc)
            todo_sql += "ORDER BY CASE WHEN status='synced' THEN 0 ELSE 1 END, date DESC"
            todo_rows = _query_optional(state_conn, todo_sql, tuple(t_params))
            pb_rows, card_sk_map = _query_playbook_rows(state_conn)
            all_ledger_rows = _query_required(
                state_conn,
                "SELECT source_key, category, hide, low, status FROM utterance_ledger",
                dep_name="utterance_ledger",
            )
            all_ex_marks = _query_required(
                state_conn,
                "SELECT date, start_ms, end_ms FROM context_marks WHERE exclude_from_review = 1",
                dep_name="context_marks",
            )
        with _open_ro(rt["data_db"], required_name="molo.db") as data_conn:
            all_priv_labels = _query_required(
                data_conn,
                "SELECT a_ms, b_ms FROM labels WHERE private = 1",
                dep_name="labels",
            )
    except _PrivacyDependencyError as exc:
        return {"error": str(exc), "found": False}

    personas, _, _ = _split_partner_personas(snap["personas"], rt)
    all_ex_spans = _build_exclusion_spans(all_priv_labels, all_ex_marks)

    if not str(person or "").strip():
        visible = [
            {
                "speaker_id": p["speaker_id"],
                "display_name": p["display_name"],
                "relation": p["relation"],
                "aliases": p["aliases"][:6],
                "voice_enrolled": p["voice_enrolled"],
            }
            for p in personas.values()
            if not (sc == "work" and p["relation"] == "partner")
        ]
        return _pack_with_budget(
            visible,
            base_payload={
                "scope": sc,
                "hint": "传入任意 display_name / alias / speaker_id 即可生成该人物的会前 30 秒备忘。",
            },
            items_key="personas",
            total_matched=len(visible),
        )

    target = _match_persona(person, personas)
    if not target:
        return {
            "found": False,
            "query": person,
            "available_personas": [p["display_name"] for p in personas.values() if not (sc == "work" and p["relation"] == "partner")],
            "hint": "人物库中未找到该称呼，可使用 search_transcripts 按文本关键词搜索。",
        }

    # 严格 work 隔离：伴侣画像与亲密关系信息在 work 下不暴露（强制 work 已提前剥离 partner，绝不干扰同名同事匹配）
    if sc == "work" and target["relation"] == "partner":
        return {
            "found": True,
            "scope": sc,
            "restricted_by_scope": True,
            "hint": "该人物属于亲密关系，当前默认 scope='work' 已屏蔽其个人画像与记录；如需查看请显式传 scope='life' 或 scope='all'。",
        }

    utts, ex_spans, live_meta_map = _build_merged_utterances(
        snap, start_ms=s_ms, end_ms=e_ms, scope=sc, include_provisional=True, rt=rt
    )
    ledger_meta = {str(r["source_key"]): r for r in snap["ledger_rows"]}
    target_id = target["speaker_id"]
    name_tokens = [target["display_name"].lower(), *(a.lower() for a in target["aliases"])]
    target_who_labels = {target_id.lower(), *name_tokens}
    match_other = float(rt["match_other"])

    # 1. 近期高置信度原话与提及
    high_conf_spoken: list[dict[str, Any]] = []
    mentions: list[dict[str, Any]] = []
    skipped_low_conf = 0
    for u in reversed(utts):
        if u["speaker_id"] == target_id:
            if u["speaker_low_confidence"]:
                skipped_low_conf += 1
                continue
            if len(high_conf_spoken) < 12:
                high_conf_spoken.append({
                    "date": u["date"],
                    "time": u["time"],
                    "source_key": u["source_key"],
                    "score": u["score"],
                    "provisional": u["provisional"],
                    "text": _trim_text(u["text"], 200),
                })
        elif target_id != "me" and any(nt and nt in u["text"].lower() for nt in name_tokens):
            if len(mentions) < 8:
                mentions.append({
                    "date": u["date"],
                    "time": u["time"],
                    "source_key": u["source_key"],
                    "speaker": u["speaker"],
                    "text": _trim_text(u["text"], 200),
                })

    # 2. 关联场景卡（兼容 quote_who 为显示名或 speaker_id，并核验原句声纹置信度）
    low_conf_times = {u["start_ms"] for u in utts if u["speaker_low_confidence"]}
    related_scenes: list[dict[str, Any]] = []
    for r in sc_rows:
        if _is_excluded(int(r["a_ms"]), int(r["b_ms"]), ex_spans):
            continue
        stg = str(r.get("stage") or "")
        is_work_card = stg == "work_base" or "work" in stg
        if sc == "work" and not is_work_card:
            continue
        if sc == "life" and is_work_card:
            continue
        q_who = str(r.get("quote_who") or "").strip().lower()
        q_t = int(r.get("quote_t_ms") or 0)
        blob = f"{r.get('title', '')} {r.get('gist', '')} {r.get('quote_text', '')}".lower()
        by_quote_who = bool(q_who and q_who in target_who_labels)
        by_text = any(nt and nt in blob for nt in name_tokens)
        if by_quote_who and q_t:
            # 核验原句是否属于低置信度声纹误认，或已在最新 molo.db 中被清除/改判为他人
            if q_t in low_conf_times:
                by_quote_who = False
            else:
                for (_d, s0), lm in live_meta_map.items():
                    if abs(s0 - q_t) <= 1000:
                        if lm["who"] != target_id:
                            by_quote_who = False
                            break
                        if lm["raw_score"] is not None and lm["raw_score"] < match_other:
                            by_quote_who = False
                            break
        if by_quote_who or by_text:
            related_scenes.append({
                "date": str(r["date"]),
                "time": f"{_fmt_time(r['a_ms'], tz)}-{_fmt_time(r['b_ms'], tz)}",
                "title": _trim_text(r.get("title"), 100),
                "gist": _trim_text(r.get("gist"), 180),
                "quote": _trim_text(r.get("quote_text"), 150),
            })
            if len(related_scenes) >= 6:
                break

    # 3. 关联待办（核验隐私、最新 conf<0.5 与来源 ledger 有效性与分类）
    related_todos: list[dict[str, Any]] = []
    for r in todo_rows:
        sk = str(r.get("source_key") or "").strip()
        if sk:
            lm = ledger_meta.get(sk)
            if not lm:
                continue
            if int(lm.get("hide") or 0) != 0 or int(lm.get("low") or 0) != 0 or str(lm.get("status") or "") != "active":
                continue
            live_m = live_meta_map.get((str(lm.get("device") or "default"), int(lm.get("start_ms") or 0)))
            if live_m and live_m["conf"] is not None and live_m["conf"] < CONF_HIDE:
                continue
            if sc != "all" and str(lm.get("category") or "") != sc:
                continue
        ta, tb = _source_key_span(sk, int(r.get("source_time_ms") or 0))
        if ta and _is_excluded(ta, tb, ex_spans):
            continue
        blob = f"{r.get('title', '')} {r.get('source_quote', '')}".lower()
        if any(nt and nt in blob for nt in name_tokens):
            is_conf = str(r["status"]) == "synced"
            related_todos.append({
                "todo_id": str(r["todo_id"]),
                "date": str(r["date"]),
                "confirmed": is_conf,
                "status_label": "已确认提醒" if is_conf else "[未确认候选]",
                "title": _trim_text(r.get("title"), 140),
                "due_date": str(r.get("due_date") or ""),
                "source_quote": _trim_text(r.get("source_quote"), 160),
            })
            if len(related_todos) >= 8:
                break

    # 4. 匹配的 Playbook 沟通经验（严格核验来源隐私/隐藏及 work 模式下过滤全部生活来源卡片）
    ledger_cat_by_sk = {str(x["source_key"]): str(x.get("category") or "") for x in all_ledger_rows}
    ledger_hidden_sks = {
        str(x["source_key"])
        for x in all_ledger_rows
        if int(x.get("hide") or 0) != 0 or int(x.get("low") or 0) != 0 or str(x.get("status") or "active") != "active"
    }
    pb_cats = {"work", "social"} if sc == "work" else ({"social", "relationship"} if sc == "life" else {"work", "social", "relationship"})
    pb_tips: list[dict[str, Any]] = []
    rel = target["relation"]
    for r in pb_rows:
        cat = str(r["display_category"])
        if cat not in pb_cats:
            continue
        if cat == "relationship" and rel != "partner":
            continue
        if _playbook_card_excluded(r, all_ex_spans, card_sk_map, ledger_hidden_sks, ledger_cat_by_sk):
            continue
        if sc == "work" and _playbook_card_is_life_sourced(r, card_sk_map, ledger_cat_by_sk):
            continue
        blob = f"{r.get('topic', '')} {r.get('title', '')} {r.get('insight', '')} {r.get('actionable_rule', '')}".lower()
        direct_hit = any(nt and nt in blob for nt in name_tokens)
        role_match = (cat == "social" and rel in ("direct_boss", "exec_boss", "client", "colleague")) or (
            cat == "relationship" and rel == "partner"
        )
        if direct_hit or role_match or (cat == "work" and bool(r.get("is_principle")) and rel in ("direct_boss", "exec_boss", "colleague")):
            pb_tips.append({
                "card_id": str(r["card_id"]),
                "category": cat,
                "title": _trim_text(r.get("title"), 100),
                "actionable_rule": _trim_text(r.get("actionable_rule") or r.get("insight"), 200),
            })
            if len(pb_tips) >= 6:
                break

    result: dict[str, Any] = {
        "found": True,
        "scope": sc,
        "range": f"{s_date} ~ {e_date}",
        "persona": {
            "speaker_id": target["speaker_id"],
            "display_name": target["display_name"],
            "relation": target["relation"],
            "aliases": target["aliases"],
            "persona_note": _trim_text(target["persona_note"], 300),
            "voice_enrolled": target["voice_enrolled"],
        },
        "skipped_low_confidence_voice_matches": skipped_low_conf,
        "related_scenes": related_scenes,
        "related_todos": related_todos,
        "playbook_tips": pb_tips,
        "recent_mentions": mentions,
    }
    return _pack_with_budget(
        high_conf_spoken,
        base_payload=result,
        items_key="recent_spoken_utterances",
        total_matched=len(high_conf_spoken),
        trim_base_lists=("recent_mentions", "related_scenes", "related_todos", "playbook_tips"),
    )


@mcp.tool()
def query_playbook(
    category: str = "work",
    query: str = "",
    limit: int = 25,
) -> dict[str, Any]:
    """检索 Molo 长期主题经验库（严格只返回已生效卡片并复核来源隐私：work/social active 与 relationship approved；排除草稿/已合并/已驳回）。

    Args:
        category: 'work'（默认）| 'social' | 'work_and_social' | 'relationship' | 'all'
        query: 可选关键词（空格分隔多词 AND，匹配 topic/title/insight/actionable_rule）
        limit: 最大返回条数（1..50，默认 25）
    """
    rt = _resolve_runtime()
    cat = str(category or "work").strip().lower()
    if cat not in ("work", "social", "work_and_social", "relationship", "all"):
        raise ValueError("category 仅支持 'work' | 'social' | 'work_and_social' | 'relationship' | 'all'")
    if rt.get("force_scope") == "work" and cat not in ("work", "social", "work_and_social"):
        return {"error": "当前远程入口已强制锁定为 work 范围，禁止访问 relationship / all 经验库", "category": cat, "cards": []}
    lim = max(1, min(50, int(limit)))
    kws = [k.lower() for k in str(query or "").split() if k.strip()]

    try:
        with _open_ro(rt["state_db"], required_name="molo_state.db") as state_conn:
            all_ex_marks = _query_required(
                state_conn,
                "SELECT date, start_ms, end_ms FROM context_marks WHERE exclude_from_review = 1",
                dep_name="context_marks",
            )
            rows, card_sk_map = _query_playbook_rows(state_conn)
            all_ledger_rows = _query_required(
                state_conn,
                "SELECT source_key, category, hide, low, status FROM utterance_ledger",
                dep_name="utterance_ledger",
            )
        with _open_ro(rt["data_db"], required_name="molo.db") as data_conn:
            all_priv_labels = _query_required(
                data_conn,
                "SELECT a_ms, b_ms FROM labels WHERE private = 1",
                dep_name="labels",
            )
    except _PrivacyDependencyError as exc:
        return {"error": str(exc), "category": cat, "cards": []}

    ex_spans = _build_exclusion_spans(all_priv_labels, all_ex_marks)
    ledger_cat_by_sk = {str(x["source_key"]): str(x.get("category") or "") for x in all_ledger_rows}
    ledger_hidden_sks = {
        str(x["source_key"])
        for x in all_ledger_rows
        if int(x.get("hide") or 0) != 0 or int(x.get("low") or 0) != 0 or str(x.get("status") or "active") != "active"
    }
    allowed_cats = {
        "work": {"work"},
        "social": {"social"},
        "work_and_social": {"work", "social"},
        "relationship": {"relationship"},
        "all": {"work", "social", "relationship"},
    }[cat]

    cards: list[dict[str, Any]] = []
    for r in rows:
        dc = str(r["display_category"])
        if dc not in allowed_cats:
            continue
        if _playbook_card_excluded(r, ex_spans, card_sk_map, ledger_hidden_sks, ledger_cat_by_sk):
            continue
        if (rt.get("force_scope") == "work" or cat == "work") and _playbook_card_is_life_sourced(r, card_sk_map, ledger_cat_by_sk):
            continue
        sk = str(r.get("source_key") or "")
        blob = f"{r.get('topic', '')} {r.get('title', '')} {r.get('insight', '')} {r.get('actionable_rule', '')} {r.get('source_quote', '')}".lower()
        if kws and not all(k in blob for k in kws):
            continue
        cards.append({
            "card_id": str(r["card_id"]),
            "category": dc,
            "date": str(r["date"]),
            "topic": str(r.get("topic") or ""),
            "title": _trim_text(r.get("title"), 120),
            "insight": _trim_text(r.get("insight"), 220),
            "actionable_rule": _trim_text(r.get("actionable_rule"), 220),
            "is_principle": bool(r.get("is_principle")),
            "evidence_count": int(r.get("evidence_count") or 1),
            "source_key": sk,
            "source_quote": _trim_text(r.get("source_quote"), 160),
        })

    total = len(cards)
    page = cards[:lim]
    base = {
        "category": cat,
        "query": query,
    }
    return _pack_with_budget(
        page,
        base_payload=base,
        items_key="cards",
        total_matched=total,
        has_more_after_page=len(page) < total,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
