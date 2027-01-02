#!/usr/bin/env python3
"""M1 服务端 Molo Phase 1B 复盘、Playbook 与提醒操作桥接模块。

严格并发与安全边界（phase1b_design.md v2.11）：
1. 独立有界线程池（max_workers=2），绝不阻塞 aiohttp 主事件循环；
2. 按次打开短连接访问 MOLO_DIY_DIR/state/molo_state.db，绝不跨线程复用 yuyin_server.py 的 SQLite 连接；
3. 所有外部入参严格白名单正则校验，写接口强制校验 idempotency_key 与乐观锁 version；
4. 鉴权由 yuyin_server.py 中间件与路由守卫强制限定为 Admin Cookie（POST 需 X-Yuyin: 1）或 Master Token。
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Optional

from aiohttp import web

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^[A-Za-z0-9._:-]{2,80}$")
IDEM_RE = re.compile(r"^[A-Za-z0-9._:-]{6,80}$")
SPEAKER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,40}$")
ALLOWED_TAGS = frozenset({
    "meeting", "one_on_one", "overtime", "business_trip",
    "relationship", "social", "workout", "vacation",
    "idea", "entertainment", "travel", "custom",
})
BACKGROUND_MARK_TAGS = frozenset({
    "business_trip", "vacation", "overtime", "travel", "entertainment",
})
MARK_TAG_SCENE_LABELS = {
    "meeting": "开会 / 评审",
    "one_on_one": "1对1 沟通 / 汇报",
    "relationship": "亲密关系 / 深聊",
    "social": "社交 / 饭局",
    "workout": "健身 / 运动",
    "idea": "灵感 / 备忘",
    "custom": "自定义标记",
}


def mark_tag_scene_label(raw_tag: Any) -> str:
    tag = str(raw_tag or "").strip()
    if tag.startswith("custom:"):
        name = tag[7:].strip()
        return name or "自定义标记"
    return MARK_TAG_SCENE_LABELS.get(tag, tag or "标记")


def is_promoted_scene_mark(mk: dict[str, Any]) -> bool:
    """只有具体时间段内的活动类标记（非出差/休假/加班/过滤、非全天、非未填结束时间的快捷打点）才会切分时间轴并成为独立场景。"""
    if not isinstance(mk, dict):
        return False
    if mk.get("exclude_from_review"):
        return False
    tag = str(mk.get("tag") or "").strip()
    if tag in BACKGROUND_MARK_TAGS:
        return False
    start_ms = mk.get("start_ms")
    end_ms = mk.get("end_ms")
    if start_ms is None or end_ms is None:
        return False
    try:
        dur_ms = int(end_ms) - int(start_ms)
    except (TypeError, ValueError):
        return False
    return 60_000 <= dur_ms < 20 * 3600_000


def read_day_scene_extras(date_str: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, bool]:
    """只读单快照（BEGIN DEFERRED）查询 molo_state.db 当天活动区间标记与 AI 场景精炼卡。
    返回 (promoted_marks, scene_cards, rev_tok, degraded)。
    缺库/缺表返回 degraded=False；锁超时或 I/O 异常返回 degraded=True 以避免客户端缓存降级空数据。
    """
    if not _validate_date(date_str):
        return [], [], "", False
    try:
        _, state_dir, _ = _resolve_paths_and_cfg()
    except Exception:
        return [], [], "", True
    db_path = state_dir / "molo_state.db"
    if not db_path.exists():
        return [], [], "", False
    conn: Optional[sqlite3.Connection] = None
    in_tx = False
    try:
        db_uri = f"file:{urllib.parse.quote(str(db_path), safe='/:')}?mode=ro"
        conn = sqlite3.connect(db_uri, uri=True, timeout=0.5, isolation_level=None)
        conn.execute("pragma query_only=ON")
        conn.execute("pragma busy_timeout=300")
        conn.row_factory = sqlite3.Row
        conn.execute("begin deferred")
        in_tx = True
        promoted: list[dict[str, Any]] = []
        rev_parts: list[str] = []
        try:
            mrows = conn.execute(
                "select mark_id, date, start_ms, end_ms, tag, location, title, note, exclude_from_review, updated_ms "
                "from context_marks where date=? order by start_ms asc, created_ms asc, mark_id",
                (date_str,),
            ).fetchall()
            for r in mrows:
                mk = dict(r)
                rev_parts.append(json.dumps(mk, ensure_ascii=False, sort_keys=True))
                if is_promoted_scene_mark(mk):
                    mk["scene_label"] = mark_tag_scene_label(mk["tag"])
                    promoted.append(mk)
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                return [], [], "", True
        cards: list[dict[str, Any]] = []
        try:
            crows = conn.execute(
                "select * from scene_cards where date=? order by a_ms asc, updated_ms desc, card_key",
                (date_str,),
            ).fetchall()
            for r in crows:
                c = dict(r)
                # 兼容旧库：读取端不执行迁移。
                c["spans"] = json.loads(c.pop("spans_json", "[]")) or [[c["a_ms"], c["b_ms"]]]
                cards.append(c)
                rev_parts.append(json.dumps(c, ensure_ascii=False, sort_keys=True))
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                return [], [], "", True
        rev_tok = hashlib.sha1("|".join(rev_parts).encode("utf-8")).hexdigest()[:12] if rev_parts else ""
        return promoted, cards, rev_tok, False
    except Exception:
        return [], [], "", True
    finally:
        if conn is not None:
            if in_tx:
                try:
                    conn.execute("rollback")
                except Exception:
                    pass
            try:
                conn.close()
            except Exception:
                pass


async def read_day_scene_extras_async(date_str: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, bool]:
    """在有界读线程池中异步执行单快照只读查询，绝不阻塞 aiohttp 主事件循环。"""
    status, res = await _run_bounded("read", read_day_scene_extras, date_str, timeout_sec=3.0)
    if status == 200 and isinstance(res, tuple) and len(res) == 4:
        return res
    return [], [], "", True


def _normalize_mark_tag(raw: Any) -> Optional[str]:
    tag = str(raw or "").strip()
    if tag in ALLOWED_TAGS:
        return tag
    if tag.startswith("custom:"):
        raw_name = tag[7:]
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in "\r\n\t" for ch in raw_name):
            return None
        name = re.sub(r"[ \u3000\u00a0]+", " ", raw_name).strip()
        if 1 <= len(name) <= 32 and all(ch.isprintable() for ch in name):
            return f"custom:{name}"
    return None
ALLOWED_RELATIONS = frozenset({
    "self", "partner", "direct_boss", "exec_boss",
    "colleague", "client", "friend", "family", "other",
})

_JOBS_LOCK = threading.Lock()
_JOBS: dict[str, dict[str, Any]] = {}
_CFG_WRITE_LOCK = threading.Lock()

_READ_EXEC = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="molo-rev-read")
_WRITE_EXEC = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="molo-rev-write")
_INFLIGHT_LOCK = threading.Lock()
_READ_INFLIGHT = 0
_WRITE_INFLIGHT = 0
_MAX_READ_INFLIGHT = 16
_MAX_WRITE_INFLIGHT = 4


def _release_inflight(kind: str) -> None:
    global _READ_INFLIGHT, _WRITE_INFLIGHT
    with _INFLIGHT_LOCK:
        if kind == "read":
            _READ_INFLIGHT = max(0, _READ_INFLIGHT - 1)
        else:
            _WRITE_INFLIGHT = max(0, _WRITE_INFLIGHT - 1)


async def _run_bounded(kind: str, fn, *args, timeout_sec: float = 45.0):
    """P2-02: Release inflight slot ONLY when the worker thread actually finishes (even after 504 timeout)."""
    global _READ_INFLIGHT, _WRITE_INFLIGHT
    with _INFLIGHT_LOCK:
        if kind == "read":
            if _READ_INFLIGHT >= _MAX_READ_INFLIGHT:
                return 503, {"error": "review_api_read_busy"}
            _READ_INFLIGHT += 1
            ex = _READ_EXEC
        else:
            if _WRITE_INFLIGHT >= _MAX_WRITE_INFLIGHT:
                return 503, {"error": "review_api_write_busy"}
            _WRITE_INFLIGHT += 1
            ex = _WRITE_EXEC

    def _wrapped():
        try:
            return fn(*args)
        finally:
            _release_inflight(kind)

    try:
        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(ex, _wrapped)
    except Exception as exc:  # noqa: BLE001
        _release_inflight(kind)
        return 500, {"error": f"review_api_error:{type(exc).__name__}"}

    try:
        res = await asyncio.wait_for(asyncio.shield(fut), timeout=timeout_sec)
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], int):
            return res[0], res[1]
        return 200, res
    except asyncio.TimeoutError:
        return 504, {"error": "review_api_timeout"}
    except Exception as exc:  # noqa: BLE001
        return 500, {"error": f"review_api_error:{type(exc).__name__}"}


def _review_scripts_dir() -> Path:
    env_dir = os.environ.get("MOLO_REVIEW_SCRIPTS_DIR")
    if env_dir:
        return Path(os.path.expanduser(env_dir)).resolve()
    local_dir = (Path(__file__).resolve().parent.parent / "review").resolve()
    if local_dir.exists():
        return local_dir
    return (Path(os.path.expanduser(os.environ.get("MOLO_DIY_DIR", "~/Documents/yuyin-diy"))) / "scripts").resolve()


def _resolve_cfg_path() -> Path:
    explicit = os.environ.get("MOLO_REVIEW_CONFIG")
    if explicit:
        return Path(os.path.expanduser(explicit)).resolve()
    home_cfg = Path(os.path.expanduser(os.environ.get("MOLO_HOME", "~/.molo"))).resolve() / "review" / "config.json"
    if home_cfg.exists():
        return home_cfg
    scripts_dir = _review_scripts_dir()
    legacy_cfg = scripts_dir / "config.json"
    if legacy_cfg.exists():
        return legacy_cfg
    return scripts_dir / "config.example.json"


def _resolve_writable_cfg_path() -> Path:
    explicit = os.environ.get("MOLO_REVIEW_CONFIG")
    if explicit:
        return Path(os.path.expanduser(explicit)).resolve()
    return (Path(os.path.expanduser(os.environ.get("MOLO_HOME", "~/.molo"))).resolve() / "review" / "config.json")


def _load_scripts():
    scripts_dir = str(_review_scripts_dir())
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import molo_state  # type: ignore[import-not-found]
    import review_engine  # type: ignore[import-not-found]

    return molo_state, review_engine


def _resolve_paths_and_cfg():
    _, re_mod = _load_scripts()
    cfg_path = _resolve_cfg_path()
    cfg = re_mod.load_json(cfg_path, {})
    paths = cfg.get("paths") or {}
    raw_state = os.path.expanduser(str(paths.get("state_dir", "state")))
    raw_output = os.path.expanduser(str(paths.get("output_dir", "output")))
    state_dir = Path(raw_state).resolve() if os.path.isabs(raw_state) else (cfg_path.parent / raw_state).resolve()
    output_dir = Path(raw_output).resolve() if os.path.isabs(raw_output) else (cfg_path.parent / raw_output).resolve()
    return cfg, state_dir, output_dir


def _validate_date(raw: str) -> Optional[str]:
    if not raw or not DATE_RE.match(raw):
        return None
    try:
        dt.date.fromisoformat(raw)
        return raw
    except ValueError:
        return None


def _sync_list_reviews(limit: int = 30) -> dict[str, Any]:
    molo_state, re_mod = _load_scripts()
    cfg, state_dir, output_dir = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)

    dates_map: dict[str, dict[str, Any]] = {}
    with store.read_tx() as conn:
        for row in conn.execute("select * from day_plans order by date desc limit ?", (limit,)).fetchall():
            d = row["date"]
            dates_map[d] = {
                "date": d,
                "schema_version": 2,
                "cutoff_frozen": bool(row["cutoff_frozen"]),
                "classification_quality": row["classification_quality"],
                "tail_confidence": row["tail_confidence"],
                "work_status": "pending",
                "evening_status": "pending",
                "has_gemini": False,
                "synced_todos": 0,
                "candidate_todos": 0,
                "conflict_todos": 0,
                "pending_inbox": 0,
                "updated_ms": int(row["updated_ms"] or 0),
            }
        for row in conn.execute(
            "select date, stage, status, primary_hash, second_opinion_json, updated_ms from stage_runs order by date desc"
        ).fetchall():
            d = row["date"]
            item = dates_map.setdefault(
                d,
                {
                    "date": d,
                    "schema_version": 2,
                    "cutoff_frozen": False,
                    "classification_quality": "gps_complete",
                    "tail_confidence": "provisional_tail",
                    "work_status": "pending",
                    "evening_status": "pending",
                    "has_gemini": False,
                    "synced_todos": 0,
                    "candidate_todos": 0,
                    "conflict_todos": 0,
                    "pending_inbox": 0,
                    "updated_ms": int(row["updated_ms"] or 0),
                },
            )
            if row["stage"] == "work_base":
                item["work_status"] = row["status"]
            elif row["stage"] == "evening_base":
                item["evening_status"] = row["status"]
            if row["second_opinion_json"]:
                try:
                    so = json.loads(row["second_opinion_json"])
                    if (
                        isinstance(so, dict)
                        and so.get("status") == "done"
                        and str(so.get("_based_on_primary_hash") or "") == str(row["primary_hash"] or "")
                        and str(row["primary_hash"] or "")
                    ):
                        item["has_gemini"] = True
                except ValueError:
                    pass
            item["updated_ms"] = max(item["updated_ms"], int(row["updated_ms"] or 0))

        for row in conn.execute("select date, status, count(*) as c from todos group by date, status").fetchall():
            d = row["date"]
            if d not in dates_map:
                continue
            st = row["status"]
            if st == "synced":
                dates_map[d]["synced_todos"] += int(row["c"])
            elif st == "candidate":
                dates_map[d]["candidate_todos"] += int(row["c"])
            elif st.startswith("conflict_") or st in ("phone_conflict", "needs_recheck_source_changed"):
                dates_map[d]["conflict_todos"] += int(row["c"])

        inbox_total = int(
            conn.execute("select count(*) from playbook_cards where status='pending'").fetchone()[0] or 0
        )
        for row in conn.execute("select date, count(*) as c from playbook_cards where status='pending' group by date").fetchall():
            if row["date"] in dates_map:
                dates_map[row["date"]]["pending_inbox"] = int(row["c"])

        # Quota snapshot for today
        tz = re_mod.tz_from_cfg(cfg)
        today_str = dt.datetime.now(tz).date().isoformat()
        q_cfg = ((cfg.get("llm") or {}).get("quotas") or {})
        def _qint(key: str, default: int) -> int:
            try:
                v = q_cfg.get(key)
                return default if v is None else int(v)
            except (TypeError, ValueError):
                return default
        c_log_lim = max(1, min(10, _qint("codex_daily_logical_limit", 5)))
        c_phys_lim = max(c_log_lim, _qint("codex_daily_physical_limit", 24))
        g_log_lim = max(1, min(10, _qint("gemini_daily_logical_limit", 5)))
        g_phys_lim = max(g_log_lim, _qint("gemini_daily_physical_limit", 16))
        c_snap = dict(store.get_quota_snapshot("codex", today_str))
        c_snap["logical_limit"] = c_log_lim
        c_snap["physical_limit"] = c_phys_lim
        g_snap = dict(store.get_quota_snapshot("gemini", today_str))
        g_snap["logical_limit"] = g_log_lim
        g_snap["physical_limit"] = g_phys_lim
        quotas = {
            "codex": c_snap,
            "gemini": g_snap,
            "codex_health": store.get_provider_health("codex"),
            "gemini_health": store.get_provider_health("gemini"),
        }

    # Also surface legacy v1 output/*.review.json files if not already in v2 DB
    if output_dir.exists():
        for p in sorted(output_dir.glob("*.review.json"), reverse=True):
            d = p.name.replace(".review.json", "")
            if _validate_date(d) and d not in dates_map:
                dates_map[d] = {
                    "date": d,
                    "schema_version": 1,
                    "cutoff_frozen": True,
                    "classification_quality": "legacy",
                    "tail_confidence": "legacy",
                    "work_status": "done",
                    "evening_status": "done",
                    "has_gemini": False,
                    "synced_todos": 0,
                    "candidate_todos": 0,
                    "conflict_todos": 0,
                    "pending_inbox": 0,
                    "updated_ms": int(p.stat().st_mtime * 1000),
                }

    items = sorted(dates_map.values(), key=lambda x: x["date"], reverse=True)[:limit]
    return {"ok": True, "reviews": items, "pending_inbox_total": inbox_total, "quotas": quotas}


def _sync_get_review(date_str: str) -> tuple[int, dict[str, Any]]:
    molo_state, re_mod = _load_scripts()
    cfg, state_dir, output_dir = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    data = re_mod.load_review_for_api(date_str, store, output_dir, cfg)
    if data is None:
        return 404, {"error": "review_not_found", "date": date_str}
    llm_cfg = cfg.get("llm") or {}
    codex_bin = os.path.expanduser(str((llm_cfg.get("codex_cmd") or ["/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"])[0]))
    agy_bin = os.path.expanduser(str(((llm_cfg.get("second_opinion") or {}).get("agy_cmd") or ["~/.local/antigravity-cli/bin/agy"])[0]))
    agy_model = str(((llm_cfg.get("second_opinion") or {}).get("model") or "gemini-4-neon-high"))
    md_cand = output_dir / "daily" / f"{date_str}.md"
    legacy_json = output_dir / f"{date_str}.review.json"
    legacy_daily_json = output_dir / "daily" / f"{date_str}.review.json"
    if md_cand.exists():
        ref_path = md_cand
    elif legacy_json.exists():
        ref_path = legacy_json
    elif legacy_daily_json.exists():
        ref_path = legacy_daily_json
    else:
        ref_path = md_cand
    data["daily_markdown_path"] = str(ref_path)
    data["cli_resume"] = {
        "codex_bin": codex_bin,
        "agy_bin": agy_bin,
        "agy_model": agy_model,
        "engine_script": str(_review_scripts_dir() / "review_engine.py"),
    }
    return 200, {"ok": True, **data}


def _sync_get_playbooks() -> dict[str, Any]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    with store.read_tx() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "select card_id, source_identity, initial_category, display_category, date, topic, "
                "title, insight, actionable_rule, source_quote, model, status, version, source_changed_note, "
                "coalesce(manual_edited, 0) as manual_edited, coalesce(is_principle, 0) as is_principle, "
                "coalesce(evidence_count, 1) as evidence_count, coalesce(evidence_json, '[]') as evidence_json, "
                "created_ms, decided_ms from playbook_cards "
                "order by coalesce(is_principle, 0) desc, coalesce(evidence_count, 1) desc, date desc, created_ms desc"
            ).fetchall()
        ]
    buckets: dict[str, list[dict[str, Any]]] = {
        "work": [],
        "social": [],
        "relationship": [],
        "relationship_inbox": [],
    }
    for r in rows:
        raw_ev = r.pop("evidence_json", "[]")
        ev_list: list[dict[str, Any]] = []
        if isinstance(raw_ev, str) and raw_ev.strip():
            try:
                parsed_ev = json.loads(raw_ev)
                if isinstance(parsed_ev, list):
                    ev_list = [x for x in parsed_ev if isinstance(x, dict)]
            except ValueError:
                ev_list = []
        r["evidence"] = ev_list
        st = r["status"]
        cat = r["display_category"]
        if st == "pending":
            buckets["relationship_inbox"].append(r)
        elif st == "approved" and cat == "relationship":
            buckets["relationship"].append(r)
        elif st == "active" and cat in ("work", "social"):
            buckets[cat].append(r)
    return {"ok": True, "playbooks": buckets}


def _sync_playbook_action(
    card_id: str, action: str, version: int, idem_key: str, edits: Optional[dict[str, Any]] = None
) -> tuple[int, dict[str, Any]]:
    molo_state, re_mod = _load_scripts()
    cfg, state_dir, output_dir = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    return re_mod.apply_playbook_card_action(
        store=store,
        cfg=cfg,
        output_dir=output_dir,
        card_id=card_id,
        action=action,
        expected_version=version,
        idem_key=idem_key,
        edits=edits,
    )


def _sync_todo_action(todo_id: str, action: str, version: int, idem_key: str, chosen_due: str = "") -> tuple[int, dict[str, Any]]:
    molo_state, re_mod = _load_scripts()
    cfg, state_dir, output_dir = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    return re_mod.apply_todo_action(
        store=store,
        cfg=cfg,
        output_dir=output_dir,
        todo_id=todo_id,
        action=action,
        expected_version=version,
        idem_key=idem_key,
        chosen_due=chosen_due,
    )


async def handle_list_reviews(req: web.Request) -> web.Response:
    try:
        limit = max(1, min(90, int(req.query.get("limit", "30"))))
    except ValueError:
        return web.json_response({"error": "invalid_limit"}, status=400)
    status, body = await _run_bounded("read", _sync_list_reviews, limit, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


async def handle_get_review(req: web.Request) -> web.Response:
    date_str = _validate_date(req.query.get("date", ""))
    if not date_str:
        return web.json_response({"error": "invalid_date"}, status=400)
    status, body = await _run_bounded("read", _sync_get_review, date_str, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


async def handle_get_playbooks(req: web.Request) -> web.Response:
    status, body = await _run_bounded("read", _sync_get_playbooks, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


def _sync_create_playbook(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    molo_state, re_mod = _load_scripts()
    cfg, state_dir, output_dir = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    try:
        res = re_mod.create_manual_playbook_card(
            store=store,
            cfg=cfg,
            output_dir=output_dir,
            category=payload["display_category"],
            title=payload.get("title", ""),
            actionable_rule=payload.get("actionable_rule", ""),
            insight=payload.get("insight", ""),
            topic=payload.get("topic", ""),
            date_str=payload.get("date"),
            source_quote=payload.get("source_quote", ""),
            idem_key=payload.get("idempotency_key"),
            dry_run=False,
        )
        status_code = int(res.pop("_http_status", 200))
        return status_code, res
    except ValueError as exc:
        return 400, {"error": str(exc)}


async def handle_create_playbook(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    cat = str(o.get("display_category") or o.get("category") or "work").strip()
    if cat not in ("work", "social", "relationship"):
        return web.json_response({"error": "invalid_category"}, status=400)
    raw_date = str(o.get("date") or "").strip()
    if raw_date and not _validate_date(raw_date):
        return web.json_response({"error": "invalid_date"}, status=400)
    idem_key = str(o.get("idempotency_key") or req.headers.get("X-Idempotency-Key") or "").strip()
    if idem_key and not IDEM_RE.match(idem_key):
        return web.json_response({"error": "invalid_idempotency_key"}, status=400)
    title = str(o.get("title") or "").strip()
    rule = str(o.get("actionable_rule") or "").strip()
    insight = str(o.get("insight") or "").strip()
    topic = str(o.get("topic") or "").strip()
    source_quote = str(o.get("source_quote") or "").strip()
    limits = (
        ("title", title, 120, "标题"),
        ("actionable_rule", rule, 1000, "核心准则"),
        ("insight", insight, 2000, "补充说明"),
        ("topic", topic, 40, "维度标签"),
        ("source_quote", source_quote, 500, "原话摘录"),
    )
    for fname, fval, lim, label in limits:
        if len(fval) > lim:
            return web.json_response(
                {"error": f"{label}超过最大长度（最多 {lim} 字，当前 {len(fval)} 字）", "field": fname, "limit": lim},
                status=400,
                dumps=lambda x: json.dumps(x, ensure_ascii=False),
            )
    if not rule and not insight:
        return web.json_response({"error": "empty_playbook_content"}, status=400)
    payload = {
        "display_category": cat,
        "title": title,
        "actionable_rule": rule,
        "insight": insight,
        "topic": topic,
        "date": raw_date or None,
        "source_quote": source_quote,
        "idempotency_key": idem_key or None,
    }
    status, body = await _run_bounded("write", _sync_create_playbook, payload, timeout_sec=20.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_distill_playbook(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    cat = str(o.get("category") or "work").strip()
    if cat not in ("work", "social", "relationship"):
        return web.json_response({"error": "invalid_category"}, status=400)
    cat_zh = {"work": "工作经验", "social": "社交秘诀", "relationship": "亲密关系"}[cat]
    status, body = _spawn_engine_job(
        "distill_playbook",
        f"精炼{cat_zh}",
        ["--distill-playbook", cat],
        {"category": cat},
        dedup_key=f"distill_playbook:{cat}",
    )
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


async def handle_playbook_action(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    card_id = str(o.get("card_id") or "").strip()
    action = str(o.get("action") or "").strip()
    idem_key = str(o.get("idempotency_key") or req.headers.get("X-Idempotency-Key") or "").strip()
    raw_ver = o.get("version")
    edits = o.get("edits") if isinstance(o.get("edits"), dict) else None
    if (
        not ID_RE.match(card_id)
        or action not in ("approve", "dismiss", "delete", "edit")
        or not IDEM_RE.match(idem_key)
        or isinstance(raw_ver, bool)
        or not isinstance(raw_ver, int)
        or raw_ver < 1
    ):
        return web.json_response({"error": "invalid_params"}, status=400)

    status, body = await _run_bounded(
        "write", _sync_playbook_action, card_id, action, raw_ver, idem_key, edits, timeout_sec=30.0
    )
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


def _sync_phone_receipt(data):
    molo_state, engine = _load_scripts()
    cfg, state_dir, _ = _resolve_paths_and_cfg()
    rc = cfg.get("reminders") or {}
    account = str(rc.get("account_name") or "").strip()
    if (data.get("account") != account or data.get("list") != (rc.get("list_name") or "Molo")
            or (rc.get("account_id") and not account)):
        return 409, {"error": "提醒列表或账户已变化，请核对"}
    return engine.molo_reminders.receive_phone_receipt(molo_state.MoloStateStore(state_dir), data)


async def handle_todo_action(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)

    todo_id = str(o.get("todo_id") or "").strip()
    action = str(o.get("action") or "").strip()
    idem_key = str(o.get("idempotency_key") or req.headers.get("X-Idempotency-Key") or "").strip()
    raw_ver = o.get("version")
    if (
        not ID_RE.match(todo_id)
        or action not in ("promote", "revoke", "phone_added", "phone_revoked")
        or not IDEM_RE.match(idem_key)
        or isinstance(raw_ver, bool)
        or not isinstance(raw_ver, int)
        or raw_ver < 1
    ):
        return web.json_response({"error": "invalid_params"}, status=400)

    if action.startswith("phone_"):
        data = dict(o, todo_id=todo_id, action=action, idempotency_key=idem_key)
        status, body = await _run_bounded("write", _sync_phone_receipt, data, timeout_sec=10.0)
    else:
        chosen_due = o.get("chosen_due", "")
        if not isinstance(chosen_due, str) or len(chosen_due) > 16 or (chosen_due and action != "promote"):
            return web.json_response({"error": "invalid_due"}, status=400)
        status, body = await _run_bounded("write", _sync_todo_action, todo_id, action, raw_ver, idem_key, chosen_due, timeout_sec=45.0)
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


# ---------- Phase 1C: Background Rerun / Periodic Jobs ----------

_BLOCKING_REASON_ZH = {
    "phone_offline_or_stale": "手机状态未同步（可能是重装后的旧设备未撤销，或手机暂未连上 M1）",
    "phone_never_reported": "手机尚未上报同步状态",
    "queue_pending": "M1 仍有音频在转写队列中",
    "queue_failed": "M1 有音频转写失败待处理",
    "drafts_pending": "仍有初稿语句等待二轮定稿",
    "in_flight_session_overlap": "当前时段仍有录音会话正在实时写入",
    "asr_down": "本机语音转写服务暂不可用",
    "rebuild_running": "服务端正在重建数据，请稍候",
    "phone_observed_before_interval_end": "手机同步进度尚未覆盖到该时段末尾",
}


def _format_rerun_error(parsed: Any, stderr: str, stdout: str, returncode: int) -> str:
    items = parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
    msgs: list[str] = []
    for obj in items:
        if not isinstance(obj, dict):
            continue
        stages = obj.get("stages")
        if isinstance(stages, dict):
            for st_name, st_info in stages.items():
                if not isinstance(st_info, dict):
                    continue
                st = str(st_info.get("status") or "")
                if st in ("done", "empty"):
                    continue
                if st == "blocked_not_ready":
                    raw_reasons = st_info.get("blocking_reasons") or []
                    zh = [_BLOCKING_REASON_ZH.get(str(r), str(r)) for r in raw_reasons if r]
                    detail = "；".join(dict.fromkeys(zh)) if zh else "音频或手机状态尚未就绪"
                    msgs.append(f"{st_name} 未就绪：{detail}")
                elif st == "blocked_cutoff_not_ready":
                    msgs.append(f"{st_name} 尚未到达下班切分时刻")
                elif st == "deferred_quota":
                    msgs.append(f"{st_name} 模型额度受限，已顺延")
                elif st.startswith("waiting_track_grace"):
                    msgs.append(f"{st_name} 正在等待定位轨迹同步，请稍后重试")
                elif st == "day_mutated_before_freeze":
                    msgs.append(f"{st_name} 期间有新录音进入，请稍后再试")
                elif st:
                    msgs.append(f"{st_name}: {st}")
        elif obj.get("error"):
            msgs.append(str(obj["error"]))
    if msgs:
        return "；".join(dict.fromkeys(msgs))[:280]
    raw = (stderr.strip() or stdout.strip() or f"exit_{returncode}")
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    return (lines[-1] if lines else f"exit_{returncode}")[:240]


_MIRROR_SAFE_ERROR_STATUSES = frozenset({
    "in_progress",
    "already_exists",
    "deferred_quota",
    "provider_rate_limited",
    "provider_cooldown",
    "insufficient_data",
    "month_not_finished",
    "base_mirror_missing",
    "same_provider",
    "gemini_disabled",
    "conflict_or_fenced",
    "lease_fenced",
    "superseded_privacy_changed",
    "privacy_changed",
    "privacy_check_failed",
    "parse_failed",
    "blocked",
    "unknown_outcome",
    "failed_retryable",
    "failed_permanent",
})


def _sanitize_mirror_reason_code(raw: Any) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    if "/" in txt or "\\" in txt or " " in txt:
        txt = txt.split(":", 1)[0].strip()
    return txt[:80] if re.fullmatch(r"[A-Za-z0-9_.:-]+", txt) else "mirror_error"


def _format_mirror_job_error(parsed: Any) -> str:
    if isinstance(parsed, dict):
        st = str(parsed.get("status") or "").strip()
        rsn = _sanitize_mirror_reason_code(parsed.get("reason"))
        if st == "deferred_quota" and rsn in ("provider_rate_limited", "provider_cooldown"):
            return rsn
        if st in _MIRROR_SAFE_ERROR_STATUSES:
            return st
    return "self_mirror_failed"


def _spawn_engine_job(
    kind: str, label: str, args: list[str], meta: dict[str, Any], dedup_key: Optional[str] = None
) -> tuple[int, dict[str, Any]]:
    dedup = dedup_key or f"{kind}:{label}"
    now_t = int(time.time() * 1000)
    with _JOBS_LOCK:
        for j in _JOBS.values():
            if j.get("dedup") == dedup and j.get("status") == "running":
                return 202, {"ok": True, "already_running": True, "job": dict(j)}
        job_id = f"job-{uuid.uuid4().hex[:10]}"
        rec = {
            "job_id": job_id,
            "dedup": dedup,
            "kind": kind,
            "label": label,
            "status": "running",
            "started_ms": now_t,
            "finished_ms": None,
            "error": None,
            "result": None,
            **meta,
        }
        _JOBS[job_id] = rec
        # Prune old finished jobs (>30)
        if len(_JOBS) > 40:
            done_ids = sorted(
                (k for k, v in _JOBS.items() if v.get("status") != "running"),
                key=lambda k: int(_JOBS[k].get("started_ms") or 0),
            )
            for old_k in done_ids[:-25]:
                _JOBS.pop(old_k, None)

    scripts_dir = _review_scripts_dir()
    cfg_path = _resolve_cfg_path()
    cmd = [sys.executable, "-u", str(scripts_dir / "review_engine.py"), "--config", str(cfg_path), *args]

    def _worker():
        env = os.environ.copy()
        home = str(Path.home())
        env.setdefault("HOME", home)
        env.setdefault("CODEX_HOME", str(Path(home) / ".codex"))
        extra = (
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS:"
            f"{home}/.local/antigravity-cli/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        )
        env["PATH"] = f"{extra}:{env.get('PATH', '')}"
        try:
            p = subprocess.run(cmd, text=True, capture_output=True, timeout=600, env=env)
            ok = p.returncode == 0
            parsed = None
            if p.stdout.strip():
                try:
                    parsed = json.loads(p.stdout)
                except ValueError:
                    parsed = {"raw": p.stdout.strip()[-500:]}
            err = None if ok else (
                _format_mirror_job_error(parsed)
                if kind == "self_mirror"
                else _format_rerun_error(parsed, p.stderr, p.stdout, p.returncode)
            )
        except subprocess.TimeoutExpired:
            ok, parsed, err = False, None, "补跑超时（超过 10 分钟），请稍后重试"
        except Exception as exc:  # noqa: BLE001
            ok, parsed, err = False, None, f"rerun_error:{type(exc).__name__}:{exc}"[:300]
        with _JOBS_LOCK:
            if job_id in _JOBS:
                _JOBS[job_id]["status"] = "done" if ok else "failed"
                _JOBS[job_id]["finished_ms"] = int(time.time() * 1000)
                _JOBS[job_id]["result"] = parsed
                _JOBS[job_id]["error"] = err

    threading.Thread(target=_worker, name=f"molo-{job_id}", daemon=True).start()
    return 202, {"ok": True, "already_running": False, "job": rec}


async def handle_rerun_review(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    date_str = _validate_date(str(o.get("date") or "").strip())
    stage = str(o.get("stage") or "both").strip()
    if not date_str or stage not in ("both", "work_base", "evening_base", "late_delta", "correction_delta"):
        return web.json_response({"error": "invalid_date_or_stage"}, status=400)
    cli_args = ["--date", date_str, "--stage", stage]
    # Phase 1C FIX #7: Only pass --force for historical dates; today MUST keep readiness gate!
    if date_str < dt.date.today().isoformat():
        cli_args.append("--force")
    status, body = _spawn_engine_job(
        "daily_rerun",
        f"{date_str}:{stage}",
        cli_args,
        {"date": date_str, "stage": stage},
    )
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_list_jobs(req: web.Request) -> web.Response:
    with _JOBS_LOCK:
        jobs = []
        for v in sorted(_JOBS.values(), key=lambda x: int(x.get("started_ms") or 0), reverse=True)[:20]:
            item = dict(v)
            # P1-05 FIX: /jobs 仅返回任务状态与精简元数据，剔除人物志等敏感正文/路径
            if item.get("kind") == "self_mirror" and isinstance(item.get("result"), dict):
                r0 = item["result"]
                clean_res = {
                    k: r0.get(k) for k in ("ok", "mirror_key", "kind", "alt_view", "status") if k in r0
                }
                if "reason" in r0 and r0.get("reason"):
                    clean_res["reason"] = _sanitize_mirror_reason_code(r0.get("reason"))
                item["result"] = clean_res
            jobs.append(item)
    return web.json_response({"ok": True, "jobs": jobs}, dumps=lambda x: json.dumps(x, ensure_ascii=False))


# ---------- Phase 1C: Structured Context Marks ----------

def _sync_list_marks(date_str: Optional[str], limit: int) -> dict[str, Any]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    return {"ok": True, "marks": store.list_context_marks(date_str=date_str, limit=limit)}


def _sync_upsert_mark(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    rec = store.upsert_context_mark(
        mark_id=payload.get("mark_id"),
        date_str=payload["date"],
        start_ms=payload["start_ms"],
        end_ms=payload.get("end_ms"),
        tag=payload["tag"],
        location=payload.get("location", ""),
        title=payload["title"],
        note=payload["note"],
        exclude_from_review=payload["exclude_from_review"],
        source=payload.get("source", "web"),
    )
    return 200, {"ok": True, "mark": rec}


def _sync_delete_mark(mark_id: str) -> tuple[int, dict[str, Any]]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    deleted = store.delete_context_mark(mark_id)
    if not deleted:
        return 404, {"error": "mark_not_found"}
    return 200, {"ok": True, "mark_id": mark_id}


async def handle_list_marks(req: web.Request) -> web.Response:
    raw_d = str(req.query.get("date") or "").strip()
    date_str = _validate_date(raw_d) if raw_d else None
    if raw_d and not date_str:
        return web.json_response({"error": "invalid_date"}, status=400)
    try:
        limit = max(1, min(200, int(req.query.get("limit", "60"))))
    except ValueError:
        return web.json_response({"error": "invalid_limit"}, status=400)
    status, body = await _run_bounded("read", _sync_list_marks, date_str, limit, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_upsert_mark(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    date_str = _validate_date(str(o.get("date") or "").strip())
    tag = _normalize_mark_tag(o.get("tag") or "meeting")
    if not date_str or not tag:
        return web.json_response({"error": "invalid_date_or_tag"}, status=400)
    try:
        start_ms = int(o["start_ms"])
        end_ms = int(o["end_ms"]) if o.get("end_ms") not in (None, "") else None
        if end_ms is not None and end_ms < start_ms:
            start_ms, end_ms = end_ms, start_ms
    except (KeyError, ValueError, TypeError):
        return web.json_response({"error": "invalid_time_ms"}, status=400)
    mark_id = str(o.get("mark_id") or "").strip() or None
    if mark_id and not ID_RE.match(mark_id):
        return web.json_response({"error": "invalid_mark_id"}, status=400)
    excl = bool(o.get("exclude_from_review")) if "exclude_from_review" in o else (tag == "entertainment")
    payload = {
        "mark_id": mark_id,
        "date": date_str,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "tag": tag,
        "location": str(o.get("location") or "").strip()[:60],
        "title": str(o.get("title") or "").strip()[:120],
        "note": str(o.get("note") or "").strip()[:800],
        "exclude_from_review": excl,
        "source": str(o.get("source") or "web")[:24],
    }
    status, body = await _run_bounded("write", _sync_upsert_mark, payload, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_delete_mark(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        mark_id = str(o.get("mark_id") or "").strip()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not ID_RE.match(mark_id):
        return web.json_response({"error": "invalid_mark_id"}, status=400)
    status, body = await _run_bounded("write", _sync_delete_mark, mark_id, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


# ---------- Phase 1C: Speaker Personas ----------

def _sync_list_speakers() -> dict[str, Any]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    return {"ok": True, "supports_aliases": True, "personas": store.list_speaker_personas()}


def _sync_upsert_speaker(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    try:
        rec = store.upsert_speaker_persona(
            speaker_id=payload["speaker_id"],
            display_name=payload["display_name"],
            relation=payload["relation"],
            persona_note=payload["persona_note"],
            voice_enrolled=payload.get("voice_enrolled"),
            enroll_only=payload.get("voice_enrolled") is True,
            aliases=payload.get("aliases"),
        )
    except ValueError as exc:
        return 400, {"error": str(exc)}
    return 200, {"ok": True, "persona": rec}


def _sync_delete_speaker(speaker_id: str) -> tuple[int, dict[str, Any]]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    store.delete_speaker_persona(speaker_id)
    return 200, {"ok": True, "speaker_id": speaker_id}


def _sync_reset_speaker_voice(speaker_id: str) -> tuple[int, dict[str, Any]]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    ts = molo_state.now_ms()
    with store.write_tx() as conn:
        conn.execute(
            "update speaker_personas set voice_enrolled=0, updated_ms=? where speaker_id=?",
            (ts, speaker_id),
        )
    return 200, {"ok": True, "speaker_id": speaker_id}


async def handle_list_speakers(
    req: web.Request,
    asr_speakers: Optional[list[dict[str, Any]]] = None,
    asr_meta: Optional[dict[str, Any]] = None,
    relabel_state: Optional[dict[str, Any]] = None,
) -> web.Response:
    status, body = await _run_bounded("read", _sync_list_speakers, timeout_sec=15.0)
    if status == 200 and asr_speakers is not None:
        by_name = {str(x.get("name") or ""): x for x in asr_speakers if isinstance(x, dict)}
        seen = set()
        for p in body.get("personas", []):
            sid = str(p["speaker_id"])
            seen.add(sid)
            info = by_name.get(sid)
            p["voice_enrolled"] = bool(info)
            p["voice_samples"] = int(info.get("samples", 0)) if info else 0
            p["voice_seconds"] = float(info.get("seconds", 0.0)) if info else 0.0
        for name, info in by_name.items():
            if name and name not in seen:
                body.setdefault("personas", []).append({
                    "speaker_id": name,
                    "display_name": "我" if name == "me" else name,
                    "relation": "self" if name == "me" else "other",
                    "persona_note": "",
                    "aliases": [],
                    "voice_enrolled": True,
                    "voice_samples": int(info.get("samples", 0)),
                    "voice_seconds": float(info.get("seconds", 0.0)),
                })
    if status == 200:
        if isinstance(asr_meta, dict):
            body["thresholds"] = {
                "match_me": asr_meta.get("match_me", asr_meta.get("match")),
                "match_other": asr_meta.get("match_other"),
                "other_min_s": asr_meta.get("other_min_s"),
                "margin": asr_meta.get("margin"),
            }
        if isinstance(relabel_state, dict):
            body["relabel"] = relabel_state
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_upsert_speaker(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    display_name = str(o.get("display_name") or "").strip()[:40]
    speaker_id = str(o.get("speaker_id") or "").strip()
    if not speaker_id:
        speaker_id = f"spk_{uuid.uuid4().hex[:8]}"
    relation = str(o.get("relation") or "other").strip()
    if not display_name or not SPEAKER_ID_RE.match(speaker_id) or speaker_id in ("other", "unknown") or relation not in ALLOWED_RELATIONS:
        return web.json_response({"error": "invalid_speaker_params"}, status=400)
    payload = {
        "speaker_id": speaker_id,
        "display_name": display_name,
        "relation": relation,
        "persona_note": str(o.get("persona_note") or "").strip()[:600],
    }
    # 老客户端省略 aliases 时保留原值，显式传 [] 才清空。
    if "aliases" in o:
        if not isinstance(o["aliases"], list):
            return web.json_response({"error": "别名须为字符串列表"}, status=400)
        payload["aliases"] = o["aliases"]
    status, body = await _run_bounded("write", _sync_upsert_speaker, payload, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_delete_speaker(req: web.Request, delete_asr_fn=None) -> web.Response:
    try:
        o = await req.json()
        speaker_id = str(o.get("speaker_id") or "").strip()
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    if not SPEAKER_ID_RE.match(speaker_id) or speaker_id == "me":
        return web.json_response({"error": "invalid_or_protected_speaker_id"}, status=400)
    if delete_asr_fn is not None:
        try:
            ok_asr, asr_err = await delete_asr_fn(speaker_id)
        except Exception as exc:  # noqa: BLE001
            ok_asr, asr_err = False, f"asr_delete_exception:{type(exc).__name__}"
        if not ok_asr:
            return web.json_response(
                {"error": "asr_delete_failed", "detail": asr_err},
                status=502,
                dumps=lambda x: json.dumps(x, ensure_ascii=False),
            )
    status, body = await _run_bounded("write", _sync_delete_speaker, speaker_id, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


# ---------- Phase 1C/2: Periodic Reviews (Weekly / Monthly / Yearly / Custom Range) ----------

VALID_PERIOD_TYPES = ("weekly", "monthly", "yearly", "custom")


def _sync_list_periodic(period_type: Optional[str]) -> dict[str, Any]:
    molo_state, _ = _load_scripts()
    _, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    return {"ok": True, "periodic": store.list_periodic_reviews(period_type=period_type, limit=48)}


async def handle_list_periodic(req: web.Request) -> web.Response:
    pt = str(req.query.get("type") or "").strip() or None
    if pt is not None and pt not in VALID_PERIOD_TYPES:
        return web.json_response({"error": "invalid_period_type"}, status=400)
    status, body = await _run_bounded("read", _sync_list_periodic, pt, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_generate_periodic(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    pt = str(o.get("period_type") or "weekly").strip()
    if pt not in VALID_PERIOD_TYPES:
        return web.json_response({"error": "invalid_period_type"}, status=400)
    _, re_mod = _load_scripts()
    if pt == "custom":
        start_str = _validate_date(str(o.get("start_date") or "").strip())
        end_str = _validate_date(str(o.get("end_date") or "").strip())
        if not start_str or not end_str:
            return web.json_response({"error": "invalid_custom_date_range"}, status=400)
        sd = dt.date.fromisoformat(start_str)
        ed = dt.date.fromisoformat(end_str)
        if sd > ed:
            return web.json_response({"error": "start_date_after_end_date"}, status=400)
        if (ed - sd).days >= 366:
            return web.json_response({"error": "custom_range_too_long"}, status=400)
        topic = " ".join(str(o.get("focus_topic") or "").strip().split())[:80]
        canonical_key, _, _ = re_mod._period_bounds("custom", ed, start_date=start_str, end_date=end_str, focus_topic=topic)
        cli_args = ["--period", "custom", "--start-date", start_str, "--end-date", end_str]
        if topic:
            cli_args.extend(["--topic", topic])
        label = f"custom:{start_str}~{end_str}" + (f" ({topic[:20]})" if topic else "")
        status, body = _spawn_engine_job(
            "periodic_custom",
            label,
            cli_args,
            {"period_type": "custom", "start_date": start_str, "end_date": end_str, "focus_topic": topic, "period_key": canonical_key},
            dedup_key=f"periodic:{canonical_key}",
        )
        return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    date_str = _validate_date(str(o.get("date") or dt.date.today().isoformat()).strip())
    if not date_str:
        return web.json_response({"error": "invalid_period_or_date"}, status=400)
    canonical_key, _, _ = re_mod._period_bounds(pt, dt.date.fromisoformat(date_str))
    status, body = _spawn_engine_job(
        f"periodic_{pt}",
        canonical_key,
        ["--period", pt, "--date", date_str],
        {"period_type": pt, "date": date_str, "period_key": canonical_key},
        dedup_key=f"periodic:{canonical_key}",
    )
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


def _safe_unlink_within(base_dir: Path, target_rel: str) -> None:
    try:
        root = base_dir.resolve()
        cand = (root / target_rel).resolve()
        cand.relative_to(root)
        if cand.is_file():
            cand.unlink()
    except Exception:
        pass


def _sync_delete_periodic(period_key: str) -> dict[str, Any]:
    molo_state, _ = _load_scripts()
    cfg, state_dir, output_dir = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    deleted_rec = store.delete_periodic_review(period_key)
    if deleted_rec:
        rel_path = str(deleted_rec.get("rel_path") or "")
        if rel_path.startswith("custom/") and rel_path.endswith(".md"):
            _safe_unlink_within(output_dir / "custom", rel_path.split("/", 1)[1])
            raw_icloud = str((cfg.get("paths") or {}).get("icloud_mirror_dir") or "").strip()
            if raw_icloud:
                _safe_unlink_within(Path(os.path.expanduser(raw_icloud)) / "custom", rel_path.split("/", 1)[1])
    return {"ok": True, "deleted": bool(deleted_rec), "period_key": period_key}


async def handle_delete_periodic(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    pk = str(o.get("period_key") or "").strip()
    if not pk or len(pk) > 120 or not pk.startswith("custom:") or "/" in pk or "\\" in pk or ".." in pk:
        return web.json_response({"error": "only_custom_periodic_deletable"}, status=400)
    status, body = await _run_bounded("write", _sync_delete_periodic, pk, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


# ---------- v1.4.4: AI 眼里的你（每月一篇人物志 + 近 30 天试看快照） ----------

MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _sync_list_mirrors() -> dict[str, Any]:
    molo_state, _ = _load_scripts()
    import molo_mirror  # type: ignore[import-not-found]
    cfg, state_dir, _ = _resolve_paths_and_cfg()
    store = molo_state.MoloStateStore(state_dir)
    items = store.list_self_mirrors(limit=24)
    snapshot = next((x for x in items if x.get("kind") == "snapshot"), None)
    monthly = [x for x in items if x.get("kind") == "monthly"]
    readiness = molo_mirror.compute_mirror_readiness(store, cfg)
    return {
        "ok": True,
        "readiness": readiness,
        "snapshot": snapshot,
        "monthly": monthly,
    }


def _sync_validate_mirror_request(
    kind: str, month_key: str, provider: str, alt_view: bool
) -> tuple[int, dict[str, Any]]:
    molo_state, _ = _load_scripts()
    import molo_mirror  # type: ignore[import-not-found]
    cfg, state_dir, _ = _resolve_paths_and_cfg()
    llm_cfg = cfg.get("llm") or {}
    so_cfg = llm_cfg.get("second_opinion") or {}
    gemini_enabled = bool(so_cfg.get("enabled", True))
    store = molo_state.MoloStateStore(state_dir)
    rd = molo_mirror.compute_mirror_readiness(store, cfg)
    tz = molo_mirror._tz_from_cfg(cfg)
    ydb, ydb_must_exist = molo_mirror._resolve_yuyin_db_path(cfg)

    if kind == "monthly":
        mk = month_key or str(rd["prev_month_key"])
        try:
            ms, end_d = molo_mirror.month_bounds(mk)
        except ValueError:
            return 400, {"error": "invalid_month_key"}
        today_str = dt.datetime.now(tz).date().isoformat()
        if end_d >= today_str:
            return 400, {"error": "month_not_finished"}
        mirror_key = f"monthly:{mk}"
        min_days = molo_mirror.MIN_MONTHLY_MANUAL_DAYS
        check_s, check_e = ms, end_d
    else:
        mk = ""
        mirror_key = "snapshot:latest"
        min_days = molo_mirror.MIN_SNAPSHOT_DAYS
        check_s, check_e = str(rd["snapshot_start_date"]), str(rd["snapshot_end_date"])

    lease_active = store.is_lease_active(f"self_mirror:{mirror_key}")
    # P2-05 + P1-04 FIX: 第二视角先加载原记录并校验其保存的时间窗，且绝不静默切到被禁用的模型；
    # 若该 mirror_key 正在首次生成主视角（lease_active 或同 key 内存任务在途），返回 409 而非误报 base_mirror_missing
    if alt_view:
        base = store.get_self_mirror(mirror_key)
        if not base or not base.get("portrait"):
            with _JOBS_LOCK:
                job_busy = any(
                    j.get("status") == "running"
                    and j.get("kind") == "self_mirror"
                    and j.get("mirror_key") == mirror_key
                    for j in _JOBS.values()
                )
            if lease_active or job_busy:
                return 409, {"error": "mirror_already_running"}
            return 400, {"error": "base_mirror_missing"}
        if provider == base.get("provider"):
            provider = "gemini" if base.get("provider") == "codex" else "codex"
        check_s, check_e = str(base["start_date"]), str(base["end_date"])

    if provider == "gemini" and not gemini_enabled:
        return 400, {"error": "gemini_disabled"}

    with store.read_tx() as conn:
        ws, we = molo_mirror._window_ms_bounds(check_s, check_e, tz)
        ok_ex, ex = molo_mirror._load_window_exclusion_spans(conn, ws, we, ydb, must_exist=ydb_must_exist)
        if not ok_ex:
            return 503, {"error": "privacy_check_failed"}
        pub = molo_mirror._load_public_ledger_map(conn, check_s, check_e, ex)
        act = molo_mirror._count_active_review_days(conn, check_s, check_e, excl_spans=ex, public_ledger=pub)
    if act < min_days:
        return 400, {"error": "insufficient_data", "active_days": act, "min_days": min_days}

    return 200, {
        "mirror_key": mirror_key,
        "month_key": mk,
        "provider": provider,
        "lease_active": lease_active,
    }


async def handle_list_mirrors(req: web.Request) -> web.Response:
    status, body = await _run_bounded("read", _sync_list_mirrors, timeout_sec=15.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_generate_mirror(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    kind = str(o.get("kind") or "snapshot").strip().lower()
    if kind not in ("snapshot", "monthly"):
        return web.json_response({"error": "invalid_mirror_kind"}, status=400)
    provider = str(o.get("provider") or "codex").strip().lower()
    if provider not in ("codex", "gemini"):
        return web.json_response({"error": "invalid_provider"}, status=400)
    raw_alt = o.get("alt_view", False)
    if not isinstance(raw_alt, bool):
        return web.json_response({"error": "invalid_alt_view"}, status=400)
    alt_view = raw_alt
    month_key = str(o.get("month") or "").strip()
    if month_key and not MONTH_RE.match(month_key):
        return web.json_response({"error": "invalid_month_key"}, status=400)

    v_code, v_body = await _run_bounded(
        "read", _sync_validate_mirror_request, kind, month_key, provider, alt_view, timeout_sec=15.0
    )
    if v_code != 200:
        return web.json_response(v_body, status=v_code, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    eff_mk = str(v_body.get("month_key") or "")
    eff_prov = str(v_body.get("provider") or provider)
    mirror_key = str(v_body["mirror_key"])
    cli_args = ["--self-mirror", kind, "--mirror-provider", eff_prov]
    if kind == "monthly" and eff_mk:
        cli_args.extend(["--mirror-month", eff_mk])
    if alt_view:
        cli_args.append("--mirror-alt")
    label = f"{'换视角 · ' if alt_view else ''}{mirror_key} ({eff_prov})"
    dedup = f"self_mirror:{mirror_key}:{'alt' if alt_view else 'primary'}:{eff_prov}"
    with _JOBS_LOCK:
        for j in _JOBS.values():
            if j.get("status") != "running":
                continue
            if j.get("dedup") == dedup:
                return web.json_response(
                    {"ok": True, "already_running": True, "job": dict(j)},
                    status=202,
                    dumps=lambda x: json.dumps(x, ensure_ascii=False),
                )
            if j.get("kind") == "self_mirror" and j.get("mirror_key") == mirror_key:
                return web.json_response(
                    {"error": "mirror_already_running"},
                    status=409,
                    dumps=lambda x: json.dumps(x, ensure_ascii=False),
                )
    if v_body.get("lease_active"):
        return web.json_response(
            {"error": "mirror_already_running"},
            status=409,
            dumps=lambda x: json.dumps(x, ensure_ascii=False),
        )
    # P1-01 FIX: 元数据键使用 mirror_kind，避免覆盖 job.kind == 'self_mirror'
    status, body = _spawn_engine_job(
        "self_mirror",
        label,
        cli_args,
        {"mirror_kind": kind, "month": eff_mk, "provider": eff_prov, "alt_view": alt_view, "mirror_key": mirror_key},
        dedup_key=dedup,
    )
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


# ---------- Phase 2: Customizable & Dual Apple Reminders Preferences ----------

def _sync_get_reminder_prefs() -> dict[str, Any]:
    _load_scripts()
    import molo_reminders  # type: ignore[import-not-found]
    cfg, _, _ = _resolve_paths_and_cfg()
    sched = molo_reminders.resolve_reminder_schedule(cfg)
    return {"ok": True, "reminders": sched}


def _sync_update_reminder_prefs(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    _, re_mod = _load_scripts()
    import molo_reminders  # type: ignore[import-not-found]
    target_path = _resolve_writable_cfg_path()
    with _CFG_WRITE_LOCK:
        src_path = target_path if target_path.exists() else _resolve_cfg_path()
        cfg = re_mod.load_json(src_path, {})
        if not isinstance(cfg, dict):
            cfg = {}
        rem = dict(cfg.get("reminders") or {})
        rem["default_hour"] = int(payload["default_hour"])
        rem["default_minute"] = int(payload["default_minute"])
        rem["second_enabled"] = bool(payload["second_enabled"])
        rem["second_hour"] = int(payload["second_hour"])
        rem["second_minute"] = int(payload["second_minute"])
        if "weekend_mode" in payload:
            rem["weekend_mode"] = str(payload["weekend_mode"])
            rem["weekend_hour"] = int(payload["weekend_hour"])
            rem["weekend_minute"] = int(payload["weekend_minute"])
            rem["weekend_second_enabled"] = bool(payload["weekend_second_enabled"])
            rem["weekend_second_hour"] = int(payload["weekend_second_hour"])
            rem["weekend_second_minute"] = int(payload["weekend_second_minute"])
        cfg["reminders"] = rem
        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.parent / f".{target_path.name}.{uuid.uuid4().hex[:8]}.tmp"
        raw = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        sched = molo_reminders.resolve_reminder_schedule(cfg)
    return 200, {"ok": True, "reminders": sched}


async def handle_get_reminder_prefs(req: web.Request) -> web.Response:
    status, body = await _run_bounded("read", _sync_get_reminder_prefs, timeout_sec=10.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def handle_update_reminder_prefs(req: web.Request) -> web.Response:
    try:
        o = await req.json()
        if not isinstance(o, dict):
            raise ValueError
    except Exception:
        return web.json_response({"error": "invalid_json"}, status=400)
    h1, m1 = o.get("default_hour"), o.get("default_minute")
    sec_on = o.get("second_enabled", False)
    h2, m2 = o.get("second_hour", 8), o.get("second_minute", 0)
    if (
        isinstance(h1, bool) or not isinstance(h1, int) or not (0 <= h1 <= 23)
        or isinstance(m1, bool) or not isinstance(m1, int) or not (0 <= m1 <= 59)
        or not isinstance(sec_on, bool)
        or isinstance(h2, bool) or not isinstance(h2, int) or not (0 <= h2 <= 23)
        or isinstance(m2, bool) or not isinstance(m2, int) or not (0 <= m2 <= 59)
    ):
        return web.json_response({"error": "invalid_reminder_time"}, status=400)
    if sec_on and ((h2 * 60 + m2) - (h1 * 60 + m1) < 5):
        return web.json_response({"error": "second_time_must_be_at_least_5m_after_first"}, status=400)
    payload = {
        "default_hour": h1,
        "default_minute": m1,
        "second_enabled": sec_on,
        "second_hour": h2,
        "second_minute": m2,
    }
    if "weekend_mode" in o:
        wk_mode = str(o.get("weekend_mode") or "").strip().lower()
        wh1, wm1 = o.get("weekend_hour", 9), o.get("weekend_minute", 30)
        wsec_on = o.get("weekend_second_enabled", False)
        wh2, wm2 = o.get("weekend_second_hour", 10), o.get("weekend_second_minute", 0)
        if (
            wk_mode not in ("same", "off", "custom")
            or isinstance(wh1, bool) or not isinstance(wh1, int) or not (0 <= wh1 <= 23)
            or isinstance(wm1, bool) or not isinstance(wm1, int) or not (0 <= wm1 <= 59)
            or not isinstance(wsec_on, bool)
            or isinstance(wh2, bool) or not isinstance(wh2, int) or not (0 <= wh2 <= 23)
            or isinstance(wm2, bool) or not isinstance(wm2, int) or not (0 <= wm2 <= 59)
        ):
            return web.json_response({"error": "invalid_weekend_reminder_time"}, status=400)
        if wk_mode == "custom" and wsec_on and ((wh2 * 60 + wm2) - (wh1 * 60 + wm1) < 5):
            return web.json_response({"error": "weekend_second_time_must_be_at_least_5m_after_first"}, status=400)
        payload.update({
            "weekend_mode": wk_mode,
            "weekend_hour": wh1,
            "weekend_minute": wm1,
            "weekend_second_enabled": wsec_on,
            "weekend_second_hour": wh2,
            "weekend_second_minute": wm2,
        })
    status, body = await _run_bounded("write", _sync_update_reminder_prefs, payload, timeout_sec=10.0)
    return web.json_response(body, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))
