#!/usr/bin/env python3
"""Molo Phase 1B 两段式 + 双模型后台调度守护脚本（Codex 终审全量加固版）。

闭环全部调度 P0/P1/P2：
0. 最高优先级（即使 ASR/yuyin 离线也必跑）：
   - 崩溃恢复 stale attempts & logical_stage_reservations；
   - 重试待执行 Apple 提醒（成功后自动重渲染）；
   - 刷出单调 iCloud 镜像出箱；
   - 重发未送达的正式阶段 Bark（bark_notified=0）；
   - 若 >= 21:00 且今日 work_base 仍未完成，即使 ASR 离线也发出 1 次去重延迟 Bark（P1-12）；
1. 今日 work_base：仅当区间就绪（21:00 后才传 hard_fallback=1）+ 冻结前二次 /v1/day(rev+fp) 核验 →
   主模型完成后**不等 Gemini 立即发脱敏 Bark**！
2. 今日 evening_base（22:20 起跑，传 hard_fallback=1）：确保互斥 work_cutoff_ms 冻结，
   可写集严格限定在已核验区间 [v_from, ev_cutoff) 内（P1-08），仅高信号立即发 Bark；
3. 近期已完成日期巡检 diff（P1-05）：捕获历史迟到/精修音频自动入队 correction_delta + 昨日遗留未完成核心阶段恢复 + 昨日 late_delta；
4. 历史 pending_stage_queue（仅剩余 Codex 逻辑额度 > 当日预留核心阶段时执行）；
5. 延后/异步 Gemini 第二视角静默补挂（严格 primary_hash 匹配，零重复 Bark，绝不阻塞主送达）；
6. 租约一律以实时 now_ms() 续期并校验返回值；stdout 仅输出阶段/计数/状态/错误码，不泄露正文（P2-05）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import molo_llm  # noqa: E402
import molo_reminders  # noqa: E402
import notify_bark  # noqa: E402
import review_engine as re_mod  # noqa: E402
from molo_state import MoloStateStore, now_ms  # noqa: E402


def _default_auto_cfg(cfg: dict[str, Any]) -> dict[str, int]:
    raw = cfg.get("automation") or {}
    return {
        "review_start_hour": int(raw.get("review_start_hour", 17)),
        "review_start_minute": int(raw.get("review_start_minute", 0)),
        "work_settle_minutes": int(raw.get("work_settle_minutes", 15)),
        "work_delay_alert_hour": int(raw.get("work_delay_alert_hour", 21)),
        "work_delay_alert_minute": int(raw.get("work_delay_alert_minute", 0)),
        "evening_stage_hour": int(raw.get("evening_stage_hour", 22)),
        "evening_stage_minute": int(raw.get("evening_stage_minute", 20)),
        "track_grace_seconds": max(0, int(raw.get("track_grace_seconds", 180))),
        "backfill_days": max(1, int(raw.get("backfill_days", 3))),
    }


def _stage_status(store: MoloStateStore, date_str: str, stage: str) -> Optional[dict[str, Any]]:
    with store.read_tx() as conn:
        row = conn.execute("select * from stage_runs where run_key=?", (f"{date_str}:{stage}",)).fetchone()
        return dict(row) if row else None


def _day_plan(store: MoloStateStore, date_str: str) -> Optional[dict[str, Any]]:
    with store.read_tx() as conn:
        row = conn.execute("select * from day_plans where date=?", (date_str,)).fetchone()
        return dict(row) if row else None


def _check_interval_readiness_with_grace(
    store: MoloStateStore,
    cfg: dict[str, Any],
    fetch: Callable[[dict[str, Any], str], dict[str, Any]],
    *,
    date_str: str,
    stage: str,
    from_ms: int,
    to_ms: int,
    now_ts: float,
    track_grace_sec: int,
    hard_fallback: bool = False,
) -> tuple[bool, dict[str, Any], str]:
    # P0-01: Pass stage & date so server enforces wall-clock fallback eligibility (never client-forced hard_fallback=1)!
    rd_url = (
        f"/v1/molo/readiness?from={int(from_ms)}&to={int(to_ms)}"
        f"&stage={urllib.parse.quote(stage)}&date={urllib.parse.quote(date_str)}"
    )
    rd = fetch(cfg, rd_url)
    if not rd.get("audio_ready"):
        reasons = rd.get("blocking_reasons")
        reason_str = ",".join(str(x) for x in reasons) if isinstance(reasons, list) and reasons else str(rd.get("reason") or "audio_not_ready")
        return False, rd, reason_str

    if rd.get("track_ready", True):
        return True, rd, "gps_complete"

    ev_key = f"track_grace:{date_str}:{stage}"
    with store.write_tx() as conn:
        row = conn.execute("select created_ms from day_events where event_key=?", (ev_key,)).fetchone()
        if row is None:
            conn.execute(
                "insert into day_events(event_key, date, kind, payload_json, created_ms) values(?,?,?,?,?)",
                (ev_key, date_str, "track_grace", "{}", int(now_ts * 1000)),
            )
            waited = 0.0
        else:
            waited = max(0.0, now_ts - float(row["created_ms"]) / 1000.0)

    if waited < track_grace_sec:
        return False, rd, f"waiting_track_grace:{int(waited)}s"
    return True, rd, "provisional"


def _fetch_track_safe(fetch: Callable[[dict[str, Any], str], dict[str, Any]], cfg: dict[str, Any], date_str: str) -> list[dict[str, Any]]:
    try:
        td = fetch(cfg, f"/v1/track?date={urllib.parse.quote(date_str)}")
        return td.get("points") or []
    except Exception:  # noqa: BLE001
        return []


def _send_stage_bark(
    cfg: dict[str, Any],
    state_dir: Path,
    *,
    event: str,
    date_str: str,
    dry_run: bool,
    now_dt: Optional[dt.datetime],
    bark_fn: Optional[Callable[..., dict[str, Any]]] = None,
    **kwargs: Any,
) -> dict[str, Any]:
    fn = bark_fn or notify_bark.send_bark_event
    return fn(
        cfg, state_dir, event=event, dedup_key=f"{event}:{date_str}",
        dry_run=dry_run, now_dt=now_dt, date_str=date_str, **kwargs,
    )


def _bark_confirmed_delivered(res: dict[str, Any], dry_run: bool) -> bool:
    """P1-12 FIX: inflight_dedup MUST NOT count as delivered! Only real sent or dedup_cooldown counts."""
    if dry_run:
        return True
    if not isinstance(res, dict) or not res.get("ok"):
        return False
    if res.get("sent") is True:
        return True
    if res.get("skipped") == "dedup_cooldown":
        return True
    return False


def _mark_stage_bark_notified(store: MoloStateStore, date_str: str, stage: str) -> None:
    with store.write_tx() as conn:
        conn.execute(
            "update stage_runs set bark_notified=1, updated_ms=? where run_key=?",
            (now_ms(), f"{date_str}:{stage}"),
        )


def _safe_nonneg_int(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, int):
        return max(0, val)
    try:
        return max(0, int(str(val).strip()))
    except (ValueError, TypeError):
        return 0


def _flush_pending_stage_barks(
    store: MoloStateStore,
    cfg: dict[str, Any],
    state_dir: Path,
    *,
    today_str: str,
    dry_run: bool,
    now: dt.datetime,
    bark_now_dt: Optional[dt.datetime] = None,
    bark_fn: Optional[Callable[..., dict[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """P1-12 + P1 FIX: 跨午夜扫描最近 3 天未送达通知；单条异常隔离绝不阻塞调度；inflight_dedup 绝不误记已送达。"""
    out: list[dict[str, Any]] = []
    cutoff_d = (dt.date.fromisoformat(today_str) - dt.timedelta(days=2)).isoformat()
    with store.read_tx() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "select * from stage_runs where date>=? and status='done' and bark_notified=0 "
                "and stage in ('work_base','evening_base') order by date asc, updated_ms asc",
                (cutoff_d,),
            ).fetchall()
        ]
    for sr in rows:
        d_str = str(sr["date"])
        stage = str(sr["stage"])
        try:
            primary = json.loads(sr["primary_json"]) if sr.get("primary_json") else {}
            if not isinstance(primary, dict):
                primary = {}
            with store.read_tx() as conn:
                td_cnt = int(
                    conn.execute("select count(*) from todos where date=? and stage=?", (d_str, stage)).fetchone()[0] or 0
                )
            if stage == "work_base":
                gi = primary.get("growth_insights")
                pc = primary.get("playbook_cards")
                insights_cnt = (len(gi) if isinstance(gi, list) else 0) + (len(pc) if isinstance(pc, list) else 0)
                res = _send_stage_bark(
                    cfg, state_dir, event="work_review_ready", date_str=d_str,
                    dry_run=dry_run, now_dt=bark_now_dt, bark_fn=bark_fn,
                    insights=insights_cnt, todos=td_cnt,
                )
                if _bark_confirmed_delivered(res, dry_run):
                    _mark_stage_bark_notified(store, d_str, stage)
                out.append({"kind": "bark", "date": d_str, "event": "work_review_ready", "ok": bool(res.get("ok")), "sent": bool(res.get("sent"))})
            elif stage == "evening_base":
                sig_cnt = _safe_nonneg_int(primary.get("notable_signal_count"))
                has_friction = bool(primary.get("has_friction_or_key_social") is True) or sig_cnt > 0
                if has_friction or td_cnt > 0:
                    res = _send_stage_bark(
                        cfg, state_dir, event="life_signal", date_str=d_str,
                        dry_run=dry_run, now_dt=bark_now_dt, bark_fn=bark_fn,
                        signals=max(sig_cnt, 1 if has_friction else 0), todos=td_cnt,
                    )
                    if _bark_confirmed_delivered(res, dry_run):
                        _mark_stage_bark_notified(store, d_str, stage)
                    out.append({"kind": "bark", "date": d_str, "event": "life_signal", "ok": bool(res.get("ok")), "sent": bool(res.get("sent"))})
                else:
                    _mark_stage_bark_notified(store, d_str, stage)
        except Exception as exc:  # noqa: BLE001
            out.append({"kind": "bark_error", "date": d_str, "stage": stage, "ok": False, "reason": type(exc).__name__})
    return out


def _maybe_send_21h_work_delay_bark(
    store: MoloStateStore,
    cfg: dict[str, Any],
    state_dir: Path,
    *,
    today_str: str,
    auto_cfg: dict[str, int],
    now: dt.datetime,
    bark_now_dt: Optional[dt.datetime] = None,
    dry_run: bool,
    pending_min: float,
    bark_fn: Optional[Callable[..., dict[str, Any]]] = None,
) -> Optional[dict[str, Any]]:
    work_run = _stage_status(store, today_str, "work_base")
    if work_run and work_run["status"] in ("done", "empty"):
        return None
    delay_min = auto_cfg["work_delay_alert_hour"] * 60 + auto_cfg["work_delay_alert_minute"]
    if (now.hour * 60 + now.minute) < delay_min:
        return None
    ev_key = f"work_delay_bark:{today_str}"
    if store.has_day_event(ev_key):
        return None
    res = _send_stage_bark(
        cfg, state_dir, event="work_review_delayed", date_str=today_str,
        dry_run=dry_run, now_dt=bark_now_dt, bark_fn=bark_fn,
        pending_min=max(1.0, float(pending_min)),
    )
    if _bark_confirmed_delivered(res, dry_run) and not dry_run:
        store.record_day_event(ev_key, today_str, "work_delay_bark")
    return {"kind": "bark", "date": today_str, "event": "work_review_delayed", "ok": bool(res.get("ok")), "sent": bool(res.get("sent"))}


_SAFE_ACTION_KEYS = (
    "ok", "date", "stage", "status", "skipped", "reason", "kind", "event",
    "sent", "count", "new_todos", "explicit_todos", "deleted_sources", "second_opinion_status",
)


def _sanitize_stage_action(res: dict[str, Any]) -> dict[str, Any]:
    """P2-05 FIX: 严格白名单脱敏日志，绝不输出模型正文、嵌套 AppleScript 错误或镜像路径异常！"""
    clean = {k: res[k] for k in _SAFE_ACTION_KEYS if k in res and isinstance(res[k], (str, int, float, bool, type(None)))}
    if isinstance(res.get("reminder_ops"), list):
        clean["reminder_ops_count"] = len(res["reminder_ops"])
    if isinstance(res.get("mirror_ops"), list):
        clean["mirror_ops_count"] = len(res["mirror_ops"])
    return clean


def _run_stage_with_double_check(
    *,
    store: MoloStateStore,
    cfg: dict[str, Any],
    output_dir: Path,
    fetch: Callable[[dict[str, Any], str], dict[str, Any]],
    date_str: str,
    stage: str,
    day_data_1: dict[str, Any],
    track_points: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    vo_cfg: dict[str, Any],
    work_cutoff_ms: int,
    cutoff_reason: str,
    verified_from_ms: int,
    verified_to_ms: int,
    readiness: dict[str, Any],
    classification_quality: str,
    dry_run: bool,
    force_mock_llm: bool,
    fence_token: int,
    lease_owner: str,
    now: dt.datetime,
    llm_runner_fn: Optional[Callable[[list[str], str, bool, int, dict[str, str]], tuple[int, str, str]]] = None,
    apple_exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    """P0-07 / P0-08 FIX: 冻结前核验目标时间窗 [verified_from_ms, verified_to_ms) 指纹一致（不被窗口外实时录音误阻塞）；实时续租校验。"""
    fp1 = re_mod.compute_day_fingerprint(day_data_1, from_ms=verified_from_ms, to_ms=verified_to_ms)
    day_data_2 = fetch(cfg, f"/v1/day?date={urllib.parse.quote(date_str)}")
    fp2 = re_mod.compute_day_fingerprint(day_data_2, from_ms=verified_from_ms, to_ms=verified_to_ms)
    if fp1 != fp2:
        return {"ok": False, "date": date_str, "stage": stage, "skipped": "day_mutated_before_freeze"}

    if not store.renew_lease("auto_review", lease_owner, fence_token, ttl_ms=300_000):
        return {"ok": False, "date": date_str, "stage": stage, "status": "lease_fenced"}

    def _recheck_snapshot():
        fd = fetch(cfg, f"/v1/day?date={urllib.parse.quote(date_str)}")
        ft = _fetch_track_safe(fetch, cfg, date_str)
        fr, _ = re_mod.apply_voice_overrides(rules, fd, dt.date.fromisoformat(date_str), vo_cfg)
        return fd, ft, fr

    rd_url = (
        f"/v1/molo/readiness?from={int(verified_from_ms)}&to={int(verified_to_ms)}"
        f"&stage={urllib.parse.quote(stage)}&date={urllib.parse.quote(date_str)}"
    )

    def _recheck_readiness():
        try:
            return fetch(cfg, rd_url)
        except Exception:  # noqa: BLE001
            return {"audio_ready": False, "reason": "readiness_recheck_failed"}

    tail_conf = str(readiness.get("tail_confidence") or "provisional_tail")
    return re_mod.run_stage_pipeline(
        store=store, date_str=date_str, stage=stage, cfg=cfg,
        day_data=day_data_2, track_points=track_points, output_dir=output_dir,
        rules=rules, work_cutoff_ms=work_cutoff_ms, cutoff_reason=cutoff_reason,
        verified_from_ms=verified_from_ms, verified_to_ms=verified_to_ms,
        classification_quality=classification_quality, tail_confidence=tail_conf,
        dry_run=dry_run, force_mock_llm=force_mock_llm,
        run_second_opinion=False,  # P1-12 FIX: Decouple Gemini so primary Bark delivers IMMEDIATELY!
        fence_token=fence_token, lease_owner=lease_owner, now_dt=now,
        recheck_snapshot_fn=_recheck_snapshot,
        recheck_readiness_fn=_recheck_readiness,
        llm_runner_fn=llm_runner_fn, apple_exec_fn=apple_exec_fn,
    )


def evaluate_and_run(
    cfg: dict[str, Any],
    state_dir: Path,
    output_dir: Path,
    *,
    now_dt: Optional[dt.datetime] = None,
    dry_run: bool = False,
    force_mock_llm: bool = False,
    fetcher: Optional[Callable[[dict[str, Any], str], dict[str, Any]]] = None,
    llm_runner_fn: Optional[Callable[[list[str], str, bool, int, dict[str, str]], tuple[int, str, str]]] = None,
    apple_exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
    bark_fn: Optional[Callable[..., dict[str, Any]]] = None,
) -> dict[str, Any]:
    tz = re_mod.tz_from_cfg(cfg)
    now = now_dt.astimezone(tz) if now_dt is not None else dt.datetime.now(tz)
    now_ts = now.timestamp()
    today = now.date()
    today_str = today.isoformat()
    yesterday_str = (today - dt.timedelta(days=1)).isoformat()

    auto_cfg = _default_auto_cfg(cfg)
    fetch = fetcher or re_mod.fetch_yuyin_json
    eff_state_dir = (state_dir / "dry_run") if dry_run else state_dir
    store = MoloStateStore(eff_state_dir)

    # P0-08 FIX: Lease timestamps ALWAYS use real wall-clock now_ms(); unique owner prevents same-PID steal!
    lease_owner = f"pid-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    fence_token = store.acquire_lease("auto_review", lease_owner, ttl_ms=300_000)
    if fence_token is None:
        return {"checked_at": now.isoformat(), "dry_run": dry_run, "skipped": "lease_held", "actions": []}

    report: dict[str, Any] = {
        "checked_at": now.isoformat(),
        "dry_run": dry_run,
        "fence_token": fence_token,
        "actions": [],
    }

    try:
        # Only forward injected now_dt to Bark during deterministic tests; in real prod pass None so Bark records real post-send time.time()!
        bark_now_arg = now if now_dt is not None else None

        # ---------- Priority 0: ALWAYS runs even if ASR / yuyin is offline ----------
        recovered = store.recover_stale_attempts()
        if recovered:
            report["actions"].append({"kind": "recover_stale_attempts", "count": len(recovered)})

        # P1-12 FIX: Recover stale 'running' stage_runs left behind by crashed processes!
        stale_stage_cutoff = now_ms() - 600_000
        with store.write_tx() as conn:
            if store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token):
                cur_sr = conn.execute(
                    "update stage_runs set status='unknown_outcome', updated_ms=? "
                    "where status='running' and updated_ms < ?",
                    (now_ms(), stale_stage_cutoff),
                )
                if (cur_sr.rowcount or 0) > 0:
                    report["actions"].append({"kind": "recover_stale_stages", "count": int(cur_sr.rowcount)})

        rem_ops = molo_reminders.sync_pending_apple_ops(store, cfg, dry_run=dry_run, now_dt=now, exec_fn=apple_exec_fn)
        if rem_ops:
            report["actions"].append({"kind": "pending_apple_ops", "count": len(rem_ops)})
            if not dry_run:
                # P1-10 FIX: Re-materialize EVERY affected date (including historical dates!), not just today!
                affected_dates = sorted({str(r.get("date") or "") for r in rem_ops if r.get("date")} | {today_str})
                for ad in affected_dates:
                    re_mod.materialize_day_outputs(store, ad, output_dir, cfg, dry_run=False)

        mir_ops = re_mod.flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)
        if mir_ops:
            report["actions"].append({"kind": "delivery_outbox", "count": len(mir_ops)})

        pending_barks = _flush_pending_stage_barks(
            store, cfg, state_dir, today_str=today_str, dry_run=dry_run, now=now, bark_now_dt=bark_now_arg, bark_fn=bark_fn
        )
        report["actions"].extend(pending_barks)

        # ---------- Check M1 server & ASR availability ----------
        try:
            overview = fetch(cfg, f"/v1/overview?days={auto_cfg['backfill_days']}")
            status = fetch(cfg, "/v1/status")
        except Exception as err:  # noqa: BLE001
            # P1-12 FIX: Even if yuyin is unreachable at >= 21:00, still emit 21:00 delayed Bark!
            db_res = _maybe_send_21h_work_delay_bark(
                store, cfg, state_dir, today_str=today_str, auto_cfg=auto_cfg,
                now=now, bark_now_dt=bark_now_arg, dry_run=dry_run, pending_min=1.0, bark_fn=bark_fn,
            )
            if db_res:
                report["actions"].append(db_res)
            report["skipped"] = f"yuyin_unreachable:{type(err).__name__}"
            return report

        ov_status = overview.get("status") or {}
        if not ov_status.get("asr_ok", False):
            # P1-12 FIX: Even when ASR is offline at >= 21:00, emit 21:00 delayed Bark!
            pend_ms = int(ov_status.get("pending_ms") or 0)
            db_res = _maybe_send_21h_work_delay_bark(
                store, cfg, state_dir, today_str=today_str, auto_cfg=auto_cfg,
                now=now, bark_now_dt=bark_now_arg, dry_run=dry_run, pending_min=max(1.0, pend_ms / 60000.0), bark_fn=bark_fn,
            )
            if db_res:
                report["actions"].append(db_res)
            report["skipped"] = "asr_not_ready"
            return report

        rebuild = status.get("rebuild")
        if (isinstance(rebuild, dict) and rebuild.get("running")) or (rebuild and not isinstance(rebuild, dict)):
            # P1-12 FIX: Even when rebuild is running at >= 21:00, emit 21:00 delayed Bark!
            pend_ms = int(ov_status.get("pending_ms") or 0)
            db_res = _maybe_send_21h_work_delay_bark(
                store, cfg, state_dir, today_str=today_str, auto_cfg=auto_cfg,
                now=now, bark_now_dt=bark_now_arg, dry_run=dry_run, pending_min=max(1.0, pend_ms / 60000.0), bark_fn=bark_fn,
            )
            if db_res:
                report["actions"].append(db_res)
            report["skipped"] = "rebuild_in_progress"
            return report

        overrides_path = state_dir / "overrides.json"
        mem_rules = re_mod.load_json(overrides_path, [])
        vo_cfg = (cfg.get("classification") or {}).get("voice_overrides") or {}
        day_s, day_e = re_mod.day_bounds_ms(today_str, tz)
        ev_cutoff_ms = re_mod._evening_cutoff_ms(today_str, cfg)
        now_min = now.hour * 60 + now.minute
        delay_min = auto_cfg["work_delay_alert_hour"] * 60 + auto_cfg["work_delay_alert_minute"]
        ev_min = auto_cfg["evening_stage_hour"] * 60 + auto_cfg["evening_stage_minute"]

        today_cache: dict[str, Any] = {}

        def _load_today() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
            nonlocal mem_rules
            if "day" not in today_cache:
                d_data = fetch(cfg, f"/v1/day?date={urllib.parse.quote(today_str)}")
                t_pts = _fetch_track_safe(fetch, cfg, today_str)
                rules2, changed = re_mod.apply_voice_overrides(mem_rules, d_data, today, vo_cfg)
                if changed and not dry_run:
                    re_mod.save_json(overrides_path, rules2)
                mem_rules = rules2
                today_cache["day"] = d_data
                today_cache["track"] = t_pts
            return today_cache["day"], today_cache["track"], mem_rules

        # ---------- Priority 1: Today's work_base ----------
        work_run = _stage_status(store, today_str, "work_base")
        work_done = bool(work_run and work_run["status"] in ("done", "empty"))
        if not work_done:
            t_day, t_track, t_rules = _load_today()
            dp = _day_plan(store, today_str)
            utts_preview = re_mod.normalize_day_utterances(today_str, t_day, t_track, t_rules, cfg)
            re_mod.sync_utterance_ledger(store, today_str, utts_preview, fence_token=fence_token, lease_owner=lease_owner)

            if dp and int(dp.get("cutoff_frozen") or 0) and dp.get("work_cutoff_ms"):
                cand_cutoff = int(dp["work_cutoff_ms"])
                cand_reason = str(dp.get("cutoff_reason") or "frozen")
            else:
                cp = re_mod.compute_work_cutoff_candidate(today_str, t_day, t_track, utts_preview, cfg, now)
                cand_cutoff = cp[0] if cp else None
                cand_reason = cp[1] if cp else ""

            if cand_cutoff is not None:
                work_fb = now_min >= delay_min
                ok_rd, rd, cls_qual = _check_interval_readiness_with_grace(
                    store, cfg, fetch,
                    date_str=today_str, stage="work_base",
                    from_ms=day_s, to_ms=cand_cutoff,
                    now_ts=now_ts, track_grace_sec=auto_cfg["track_grace_seconds"],
                    hard_fallback=work_fb,
                )
                if ok_rd:
                    res = _run_stage_with_double_check(
                        store=store, cfg=cfg, output_dir=output_dir, fetch=fetch,
                        date_str=today_str, stage="work_base",
                        day_data_1=t_day, track_points=t_track, rules=t_rules, vo_cfg=vo_cfg,
                        work_cutoff_ms=cand_cutoff, cutoff_reason=cand_reason,
                        verified_from_ms=day_s, verified_to_ms=cand_cutoff,
                        readiness=rd, classification_quality=cls_qual,
                        dry_run=dry_run, force_mock_llm=force_mock_llm,
                        fence_token=fence_token, lease_owner=lease_owner, now=now,
                        llm_runner_fn=llm_runner_fn, apple_exec_fn=apple_exec_fn,
                    )
                    report["actions"].append(_sanitize_stage_action(res))
                    if res.get("ok") and res.get("status") == "done":
                        work_done = True
                        report["actions"].extend(
                            _flush_pending_stage_barks(
                                store, cfg, state_dir, today_str=today_str, dry_run=dry_run,
                                now=now, bark_now_dt=bark_now_arg, bark_fn=bark_fn,
                            )
                        )
                else:
                    report["actions"].append({"date": today_str, "stage": "work_base", "skipped": cls_qual})
                    pend_ms = int(ov_status.get("pending_ms") or 0)
                    ps = ov_status.get("phone_sync") or {}
                    if ps.get("pending_ms"):
                        pend_ms += int(ps["pending_ms"])
                    db_res = _maybe_send_21h_work_delay_bark(
                        store, cfg, state_dir, today_str=today_str, auto_cfg=auto_cfg,
                        now=now, bark_now_dt=bark_now_arg, dry_run=dry_run,
                        pending_min=max(1.0, pend_ms / 60000.0), bark_fn=bark_fn,
                    )
                    if db_res:
                        report["actions"].append(db_res)

        # ---------- Priority 2: Today's evening_base (>= 22:20) ----------
        ev_run = _stage_status(store, today_str, "evening_base")
        ev_done = bool(ev_run and ev_run["status"] in ("done", "empty"))
        if not ev_done and now_min >= ev_min:
            t_day, t_track, t_rules = _load_today()
            dp = _day_plan(store, today_str)
            utts_preview = re_mod.normalize_day_utterances(today_str, t_day, t_track, t_rules, cfg)
            if dp and int(dp.get("cutoff_frozen") or 0) and dp.get("work_cutoff_ms"):
                w_cut = int(dp["work_cutoff_ms"])
                w_reason = str(dp.get("cutoff_reason") or "frozen")
            else:
                cp = re_mod.compute_work_cutoff_candidate(
                    today_str, t_day, t_track, utts_preview, cfg, now, force_evening_split=True
                )
                w_cut, w_reason = cp if cp else (ev_cutoff_ms, "deterministic_evening_split")

            # P1-08 FIX: If work_base is already done, verify [day_s, ev_cutoff_ms) so morning life utterances are covered;
            # otherwise verify [w_cut, ev_cutoff_ms) and defer any pre-cutoff life utterances to correction_delta!
            ev_v_from = day_s if work_done else w_cut
            ok_rd, rd, cls_qual = _check_interval_readiness_with_grace(
                store, cfg, fetch,
                date_str=today_str, stage="evening_base",
                from_ms=ev_v_from, to_ms=ev_cutoff_ms,
                now_ts=now_ts, track_grace_sec=auto_cfg["track_grace_seconds"],
                hard_fallback=True,
            )
            if not ok_rd and ev_v_from == day_s:
                # Fallback to post-cutoff interval only so evening still delivers on time!
                ev_v_from = w_cut
                ok_rd, rd, cls_qual = _check_interval_readiness_with_grace(
                    store, cfg, fetch,
                    date_str=today_str, stage="evening_base",
                    from_ms=ev_v_from, to_ms=ev_cutoff_ms,
                    now_ts=now_ts, track_grace_sec=auto_cfg["track_grace_seconds"],
                    hard_fallback=True,
                )
            if ok_rd:
                res = _run_stage_with_double_check(
                    store=store, cfg=cfg, output_dir=output_dir, fetch=fetch,
                    date_str=today_str, stage="evening_base",
                    day_data_1=t_day, track_points=t_track, rules=t_rules, vo_cfg=vo_cfg,
                    work_cutoff_ms=w_cut, cutoff_reason=w_reason,
                    verified_from_ms=ev_v_from, verified_to_ms=ev_cutoff_ms,
                    readiness=rd, classification_quality=cls_qual,
                    dry_run=dry_run, force_mock_llm=force_mock_llm,
                    fence_token=fence_token, lease_owner=lease_owner, now=now,
                    llm_runner_fn=llm_runner_fn, apple_exec_fn=apple_exec_fn,
                )
                report["actions"].append(_sanitize_stage_action(res))
                if res.get("ok") and res.get("status") == "done":
                    ev_done = True
                    report["actions"].extend(
                        _flush_pending_stage_barks(
                            store, cfg, state_dir, today_str=today_str, dry_run=dry_run,
                            now=now, bark_now_dt=bark_now_arg, bark_fn=bark_fn,
                        )
                    )
            else:
                report["actions"].append({"date": today_str, "stage": "evening_base", "skipped": cls_qual})

        # ---------- Priority 3A: Same-day (when done) + Recent-days diff patrol (day + full track + geofence + rules! P1-05) & multi-day core recovery (P1-12) ----------
        patrol_start = 0 if (work_done and ev_done) else 1
        rules_fp = molo_llm.sha256_short(json.dumps(mem_rules, sort_keys=True, ensure_ascii=False), 12)
        geo_fp = molo_llm.sha256_short(json.dumps((cfg.get("classification") or {}).get("geofences") or {}, sort_keys=True, ensure_ascii=False), 12)
        for offset in range(patrol_start, auto_cfg["backfill_days"] + 1):
            hd = (today - dt.timedelta(days=offset)).isoformat()
            h_dp = _day_plan(store, hd)
            if not h_dp:
                continue
            try:
                h_day = fetch(cfg, f"/v1/day?date={urllib.parse.quote(hd)}")
            except Exception:  # noqa: BLE001
                continue
            h_track = _fetch_track_safe(fetch, cfg, hd)
            track_fp = molo_llm.sha256_short(
                json.dumps(
                    [[p.get("t"), p.get("lat"), p.get("lon"), p.get("acc")] for p in h_track if isinstance(p, dict)],
                    separators=(",", ":"),
                ),
                16,
            )
            h_fp = molo_llm.sha256_short(
                f"{re_mod.compute_day_fingerprint(h_day)}|{track_fp}|{geo_fp}|{rules_fp}",
                20,
            )
            if h_fp != str(h_dp.get("input_rev") or ""):
                h_cut = int(h_dp["work_cutoff_ms"]) if h_dp.get("work_cutoff_ms") else re_mod._evening_cutoff_ms(hd, cfg)
                h_utts = re_mod.normalize_day_utterances(hd, h_day, h_track, mem_rules, cfg, work_cutoff_ms=h_cut)
                diff = re_mod.sync_utterance_ledger(store, hd, h_utts, fence_token=fence_token, lease_owner=lease_owner)
                if diff.get("invalidated_todos") or diff.get("invalidated_cards"):
                    re_mod.materialize_day_outputs(store, hd, output_dir, cfg, dry_run=dry_run)
                    re_mod.flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)
                if diff.get("enqueued_correction"):
                    report["actions"].append({"kind": "patrol_enqueued_correction", "date": hd})
                with store.write_tx() as conn:
                    if store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token):
                        conn.execute("update day_plans set input_rev=?, updated_ms=? where date=?", (h_fp, now_ms(), hd))

        # P1-12 FIX: Recover ANY unfinished OR never-created OR stale-running core stage across the FULL backfill_days window!
        ov_days = overview.get("days") if isinstance(overview.get("days"), dict) else {}
        for offset in range(1, auto_cfg["backfill_days"] + 1):
            rec_d = (today - dt.timedelta(days=offset)).isoformat()
            for st_name in ("work_base", "evening_base"):
                rsr = _stage_status(store, rec_d, st_name)
                if rsr is None or rsr["status"] not in ("done", "empty", "superseded_deleted"):
                    has_d_data = (rsr is not None) or (_day_plan(store, rec_d) is not None) or (rec_d in ov_days)
                    if has_d_data:
                        ts_q = now_ms()
                        with store.write_tx() as conn:
                            if store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token):
                                conn.execute(
                                    "insert into pending_stage_queue(queue_key, date, stage, reason, status, created_ms, updated_ms) "
                                    "values(?, ?, ?, 'cross_day_recovery', 'pending', ?, ?) "
                                    "on conflict(queue_key) do update set status=case when status='done' then 'pending' else status end, "
                                    "updated_ms=excluded.updated_ms",
                                    (f"{rec_d}:{st_name}", rec_d, st_name, ts_q, ts_q),
                                )

        # ---------- Priority 3B: Yesterday's late_delta ----------
        y_late = _stage_status(store, yesterday_str, "late_delta")
        if not (y_late and y_late["status"] in ("done", "empty")):
            y_ev_cut = re_mod._evening_cutoff_ms(yesterday_str, cfg)
            _, y_end = re_mod.day_bounds_ms(yesterday_str, tz)
            ok_rd, rd, cls_qual = _check_interval_readiness_with_grace(
                store, cfg, fetch,
                date_str=yesterday_str, stage="late_delta",
                from_ms=y_ev_cut, to_ms=y_end,
                now_ts=now_ts, track_grace_sec=auto_cfg["track_grace_seconds"],
                hard_fallback=True,
            )
            if ok_rd:
                y_day = fetch(cfg, f"/v1/day?date={urllib.parse.quote(yesterday_str)}")
                y_track = _fetch_track_safe(fetch, cfg, yesterday_str)
                y_dp = _day_plan(store, yesterday_str)
                y_cut = int(y_dp["work_cutoff_ms"]) if (y_dp and y_dp.get("work_cutoff_ms")) else y_ev_cut
                res = _run_stage_with_double_check(
                    store=store, cfg=cfg, output_dir=output_dir, fetch=fetch,
                    date_str=yesterday_str, stage="late_delta",
                    day_data_1=y_day, track_points=y_track, rules=mem_rules, vo_cfg=vo_cfg,
                    work_cutoff_ms=y_cut, cutoff_reason="yesterday_late",
                    verified_from_ms=y_ev_cut, verified_to_ms=y_end,
                    readiness=rd, classification_quality=cls_qual,
                    dry_run=dry_run, force_mock_llm=force_mock_llm,
                    fence_token=fence_token, lease_owner=lease_owner, now=now,
                    llm_runner_fn=llm_runner_fn, apple_exec_fn=apple_exec_fn,
                )
                report["actions"].append(_sanitize_stage_action(res))

        # ---------- Priority 4: Historical pending_stage_queue (reserve today core quota!) ----------
        quotas_cfg = ((cfg.get("llm") or {}).get("quotas") or {})
        codex_lim = max(1, min(10, int(quotas_cfg.get("codex_daily_logical_limit", 5))))
        reserved_today_core = (0 if work_done else 1) + (0 if ev_done else 1)
        q_codex = store.get_quota_snapshot("codex", today_str)
        rem_codex_logical = codex_lim - (q_codex["logical_used"] + q_codex["logical_reserved"])

        if rem_codex_logical > reserved_today_core:
            with store.read_tx() as conn:
                q_items = [
                    dict(r)
                    for r in conn.execute(
                        "select * from pending_stage_queue where status='pending' order by date desc, created_ms asc limit 3"
                    ).fetchall()
                ]
            for qi in q_items:
                qd = qi["date"]
                qs = qi["stage"]
                qs_s, qs_e = re_mod.day_bounds_ms(qd, tz)
                ok_rd, rd, cls_qual = _check_interval_readiness_with_grace(
                    store, cfg, fetch,
                    date_str=qd, stage=qs,
                    from_ms=qs_s, to_ms=qs_e,
                    now_ts=now_ts, track_grace_sec=auto_cfg["track_grace_seconds"],
                    hard_fallback=(qd < today_str),
                )
                if not ok_rd:
                    continue
                q_day = fetch(cfg, f"/v1/day?date={urllib.parse.quote(qd)}")
                q_track = _fetch_track_safe(fetch, cfg, qd)
                q_dp = _day_plan(store, qd)
                q_cut = int(q_dp["work_cutoff_ms"]) if (q_dp and q_dp.get("work_cutoff_ms")) else re_mod._evening_cutoff_ms(qd, cfg)
                res = _run_stage_with_double_check(
                    store=store, cfg=cfg, output_dir=output_dir, fetch=fetch,
                    date_str=qd, stage=qs,
                    day_data_1=q_day, track_points=q_track, rules=mem_rules, vo_cfg=vo_cfg,
                    work_cutoff_ms=q_cut, cutoff_reason="queued_recovery",
                    verified_from_ms=qs_s, verified_to_ms=qs_e,
                    readiness=rd, classification_quality=cls_qual,
                    dry_run=dry_run, force_mock_llm=force_mock_llm,
                    fence_token=fence_token, lease_owner=lease_owner, now=now,
                    llm_runner_fn=llm_runner_fn, apple_exec_fn=apple_exec_fn,
                )
                report["actions"].append(_sanitize_stage_action(res))
                break

        # ---------- Priority 5: Async Decoupled Gemini Second Opinion (silent merge, zero duplicate Bark!) ----------
        so_cfg = ((cfg.get("llm") or {}).get("second_opinion") or {})
        so_enabled = bool(so_cfg.get("enabled", True))
        if so_enabled:
            g_lim = max(1, min(10, int(quotas_cfg.get("gemini_daily_logical_limit", 5))))
            q_gem = store.get_quota_snapshot("gemini", today_str)
            gh = store.get_provider_health("gemini")
            # P1-03 FIX: Low-frequency (1h) re-probe so Gemini auth_broken self-heals after user re-login!
            if int(gh.get("auth_broken") or 0) and llm_runner_fn is None and (now_ms() - int(gh.get("updated_ms") or 0)) >= 3600_000:
                agy_cmd = list(so_cfg.get("agy_cmd") or ["~/.local/antigravity-cli/bin/agy"])
                ok_re, msg_re = molo_llm.verify_subscription_auth("gemini", agy_cmd, cfg)
                if ok_re:
                    store.update_provider_health("gemini", auth_broken=0, last_error=None, fence_token=fence_token, lease_owner=lease_owner)
                    gh = store.get_provider_health("gemini")
                else:
                    store.update_provider_health("gemini", auth_broken=1, last_error=msg_re, fence_token=fence_token, lease_owner=lease_owner)
            if (
                not int(gh.get("auth_broken") or 0)
                and float(gh.get("retry_after_ts") or 0) <= now_ts
                and (q_gem["logical_used"] + q_gem["logical_reserved"]) < g_lim
            ):
                cutoff_date = (today - dt.timedelta(days=auto_cfg["backfill_days"])).isoformat()
                with store.read_tx() as conn:
                    cand_rows = [
                        dict(r)
                        for r in conn.execute(
                            "select * from stage_runs where date>=? and status='done' and primary_json is not null "
                            "order by date desc, updated_ms desc",
                            (cutoff_date,),
                        ).fetchall()
                    ]
                for sr in cand_rows:
                    need_so = False
                    if not sr.get("second_opinion_json"):
                        need_so = True
                    else:
                        try:
                            so_obj = json.loads(sr["second_opinion_json"])
                            if so_obj.get("status") in ("deferred_quota", "failed_retryable", "blocked"):
                                need_so = True
                        except ValueError:
                            need_so = True
                    if not need_so:
                        continue
                    if not store.renew_lease("auto_review", lease_owner, fence_token, ttl_ms=300_000):
                        break
                    cov = set(json.loads(sr.get("covered_source_keys_json") or "[]"))
                    primary_obj = json.loads(sr["primary_json"])
                    if not cov or primary_obj.get("_failover_from") == "codex":
                        continue
                    # 延迟复核时私密标签或原文可能已变。旧摘要也可能包含失效内容，任一来源不再可用就跳过整次。
                    try:
                        current_day = fetch(cfg, f"/v1/day?date={urllib.parse.quote(sr['date'])}")
                    except Exception:
                        continue
                    day_marks = store.list_context_marks(sr["date"])
                    ex_spans = re_mod._excluded_spans(current_day, day_marks)
                    hashes = json.loads(sr["covered_hashes_json"] or "{}")
                    filtered_u = [
                        u for u in re_mod.normalize_day_utterances(sr["date"], current_day, [], [], cfg)
                        if u["source_key"] in cov and re_mod._reviewable(u)
                        and not re_mod._overlaps_exclusion(u, ex_spans)
                        and u["content_hash"] == (hashes.get(u["source_key"]) or [None])[0]
                    ]
                    if len(filtered_u) != len(cov):
                        continue
                    personas = store.list_speaker_personas()
                    sp_map = molo_llm.speaker_labels(personas)
                    for u in filtered_u:
                        if u.get("who") in sp_map:
                            u["who_name"] = sp_map[u["who"]]
                    digest = "\n".join(molo_llm._format_utt_line(u) for u in filtered_u)
                    u_ctx = molo_llm.format_user_context_prefix(
                        re_mod._prompt_marks(current_day, day_marks), personas,
                        tz_offset_hours=int(cfg.get("timezone_offset_hours", 8))
                    )
                    so_res = molo_llm.run_second_opinion_gemini(
                        store=store, date_str=sr["date"], stage=sr["stage"],
                        primary_summary=primary_obj, primary_hash=str(sr["primary_hash"]),
                        dialogue_digest=digest, cfg=cfg, quota_day_key=today_str,
                        user_context_prefix=u_ctx,
                        fence_token=fence_token, lease_owner=lease_owner,
                        force_mock=force_mock_llm, runner_fn=llm_runner_fn,
                    )
                    merged = re_mod.merge_second_opinion_result(
                        store, date_str=sr["date"], stage=sr["stage"], second_opinion=so_res,
                        fence_token=fence_token, lease_owner=lease_owner,
                    )
                    if merged:
                        re_mod.materialize_day_outputs(store, sr["date"], output_dir, cfg, dry_run=dry_run)
                        re_mod.flush_delivery_outbox(store, cfg, output_dir, dry_run=dry_run)
                    report["actions"].append({
                        "kind": "gemini_backfill",
                        "date": sr["date"],
                        "stage": sr["stage"],
                        "status": so_res.get("status"),
                        "merged": merged,
                    })
                    break

        # 5. v1.4.4 每月 1-5 号自动生成上个完整自然月的「AI 眼里的你」正式人物志
        # （有效日 >= 20 天、非 dry_run/mock、为当日复盘预留 2 个逻辑额度、失败后 6 小时持久化冷却）
        if 1 <= today.day <= 5 and not dry_run and not force_mock_llm:
            try:
                import molo_mirror
                rd_m = molo_mirror.compute_mirror_readiness(store, cfg, ref_date=today)
                prev_mk = str(rd_m["prev_month_key"])
                fail_ev_key = f"mirror_auto_fail:{prev_mk}"
                cooldown_ok = True
                now_ms_val = int(now_ts * 1000) if now_dt is not None else now_ms()
                with store.read_tx() as conn:
                    fr = conn.execute(
                        "select created_ms from day_events where event_key=?", (fail_ev_key,)
                    ).fetchone()
                    if fr and (now_ms_val - int(fr["created_ms"] or 0)) < 6 * 3_600_000:
                        cooldown_ok = False
                _, _, c_eff_log, c_eff_phys = molo_mirror.resolve_quota_limits(cfg, "codex", auto_mode=True)
                q_c = store.get_quota_snapshot("codex", today_str)
                ph_c = store.get_provider_health("codex")
                codex_health_ok = (
                    not int(ph_c.get("auth_broken") or 0)
                    and float(ph_c.get("retry_after_ts") or 0) <= now_ts
                )
                quota_headroom = (
                    codex_health_ok
                    and (q_c["logical_used"] + q_c["logical_reserved"]) < c_eff_log
                    and (q_c["physical_attempted"] + q_c["reserved"]) < c_eff_phys
                )
                mirror_lease_busy = store.is_lease_active(f"self_mirror:monthly:{prev_mk}")
                mirror_ttl_ms = max(360_000, (molo_mirror._mirror_timeout_sec(cfg, "codex") + 120) * 1000)
                if (
                    cooldown_ok
                    and quota_headroom
                    and not mirror_lease_busy
                    and not rd_m.get("has_prev_monthly")
                    and int(rd_m.get("prev_month_active_days") or 0) >= molo_mirror.MIN_MONTHLY_AUTO_DAYS
                    and store.renew_lease("auto_review", lease_owner, fence_token, ttl_ms=mirror_ttl_ms)
                ):
                    wrapped_runner = None
                    if llm_runner_fn is not None:
                        def _wrap_runner(prov, cmd, stdin_payload, timeout_sec, env):
                            return llm_runner_fn(cmd, stdin_payload, True, timeout_sec, env)
                        wrapped_runner = _wrap_runner
                    try:
                        m_res = molo_mirror.run_self_mirror(
                            store=store,
                            cfg=cfg,
                            output_dir=output_dir,
                            kind="monthly",
                            month_key=prev_mk,
                            provider="codex",
                            alt_view=False,
                            auto_mode=True,
                            ref_date=today,
                            dry_run=False,
                            force_mock_llm=False,
                            fence_token=fence_token,
                            lease_owner=lease_owner,
                            runner_fn=wrapped_runner,
                        )
                    except Exception as m_call_exc:  # noqa: BLE001
                        m_res = {
                            "ok": False,
                            "status": "error",
                            "reason": type(m_call_exc).__name__,
                        }
                    _non_cooldown_statuses = frozenset({
                        "deferred_quota",
                        "in_progress",
                        "already_exists",
                        "lease_fenced",
                        "insufficient_data",
                        "superseded_privacy_changed",
                        "blocked",
                    })
                    if not m_res.get("ok") and str(m_res.get("status") or "") not in _non_cooldown_statuses:
                        fail_ms_val = int(now_ts * 1000) if now_dt is not None else now_ms()
                        with store.write_tx() as conn:
                            if store.assert_lease_in_tx(conn, "auto_review", lease_owner, fence_token):
                                conn.execute(
                                    "insert into day_events(event_key, date, kind, payload_json, created_ms) values(?,?,?,?,?) "
                                    "on conflict(event_key) do update set date=excluded.date, payload_json=excluded.payload_json, created_ms=excluded.created_ms",
                                    (
                                        fail_ev_key, today_str, "mirror_auto_fail",
                                        json.dumps({"status": m_res.get("status"), "reason": m_res.get("reason")}, ensure_ascii=False),
                                        fail_ms_val,
                                    ),
                                )
                    report["actions"].append({
                        "kind": "self_mirror_monthly",
                        "month_key": prev_mk,
                        "ok": bool(m_res.get("ok")),
                        "status": m_res.get("status", "done" if m_res.get("ok") else "failed"),
                        "reason": m_res.get("reason"),
                    })
            except Exception as m_exc:  # noqa: BLE001
                report["actions"].append({
                    "kind": "self_mirror_monthly",
                    "ok": False,
                    "status": "error",
                    "reason": type(m_exc).__name__,
                })

        return report
    finally:
        store.release_lease("auto_review", lease_owner, fence_token)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Molo Phase 1B 自动复盘守护脚本（单轮评估触发）")
    parser.add_argument("--config", help="配置文件路径（默认 scripts/config.json）")
    parser.add_argument("--dry-run", action="store_true", help="演练模式（完全隔离，不写正式状态、不写提醒）")
    parser.add_argument("--mock-llm", action="store_true", help="使用 mock LLM（仅调试）")
    args = parser.parse_args(argv)

    if args.config:
        cfg_path = Path(os.path.expanduser(args.config)).resolve()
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
    cfg = re_mod.load_json(cfg_path, {})

    raw_state = os.path.expanduser(str((cfg.get("paths") or {}).get("state_dir", "state")))
    raw_output = os.path.expanduser(str((cfg.get("paths") or {}).get("output_dir", "output")))
    state_dir = Path(raw_state).resolve() if os.path.isabs(raw_state) else (cfg_path.parent / raw_state).resolve()
    output_dir = Path(raw_output).resolve() if os.path.isabs(raw_output) else (cfg_path.parent / raw_output).resolve()
    state_dir.mkdir(parents=True, exist_ok=True)

    result = evaluate_and_run(
        cfg, state_dir, output_dir,
        dry_run=args.dry_run, force_mock_llm=args.mock_llm,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    has_err = any(
        isinstance(a, dict) and ("error" in a or a.get("status") == "failed_permanent")
        for a in result.get("actions", [])
    )
    return 1 if has_err else 0


if __name__ == "__main__":
    raise SystemExit(main())
