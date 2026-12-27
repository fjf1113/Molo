import asyncio
import contextlib
import copy
import io
import os
import re
import sys
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import auto_review as ar_mod
import molo_llm
import molo_reminders
import notify_bark as nb_mod
import review_engine as re_mod
from molo_state import MoloStateStore, now_ms

SERVER_DIR = str(Path(__file__).resolve().parents[1] / "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

TZ8 = dt.timezone(dt.timedelta(hours=8))


def to_ms(y: int, mo: int, d: int, h: int, mi: int = 0) -> int:
    return int(dt.datetime(y, mo, d, h, mi, tzinfo=TZ8).timestamp() * 1000)


class ReviewEnginePhase1BTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = re_mod.load_json(Path(__file__).resolve().parent / "config.example.json", {})

    # ---------- 1. Existing Core Classification & Voice Override Regression ----------

    def test_voice_override_edge_cases(self) -> None:
        vo_cfg = self.cfg["classification"]["voice_overrides"]
        ref = dt.date(2026, 12, 16)

        self.assertIsNone(re_mod.parse_voice_override_sentence("日程，明天休息", "other", 1000, ref, vo_cfg))
        self.assertIsNone(re_mod.parse_voice_override_sentence("好累啊明天真想休息", "me", 1000, ref, vo_cfg))

        r_cn = re_mod.parse_voice_override_sentence("日程，周六上午九点到十二点加班", "me", 1000, ref, vo_cfg)
        self.assertEqual((r_cn["start_date"], r_cn["start_time"], r_cn["end_time"], r_cn["mode"]), ("2026-12-19", "09:00", "12:00", "work"))

        r_iso = re_mod.parse_voice_override_sentence("日程，2026-12-19 上午9点到12点加班", "me", 1000, ref, vo_cfg)
        self.assertEqual((r_iso["start_date"], r_iso["start_time"], r_iso["end_time"], r_iso["mode"]), ("2026-12-19", "09:00", "12:00", "work"))

        r_off = re_mod.parse_voice_override_sentence("日程，明天不上班", "me", 1000, ref, vo_cfg)
        self.assertEqual(r_off["mode"], "life")
        r_no_cancel = re_mod.parse_voice_override_sentence("日程，明天别取消出差", "me", 1000, ref, vo_cfg)
        self.assertEqual((r_no_cancel["action"], r_no_cancel["mode"]), ("set", "work"))

        r_span = re_mod.parse_voice_override_sentence("日程，明天到后天休息", "me", 1000, ref, vo_cfg)
        self.assertEqual((r_span["start_date"], r_span["end_date"], r_span["mode"]), ("2026-12-17", "2026-12-18", "life"))
        self.assertIsNone(re_mod.parse_voice_override_sentence("日程，2月30日出差", "me", 1000, ref, vo_cfg))
        self.assertIsNone(re_mod.parse_voice_override_sentence("日程，明天22点到2点值班", "me", 1000, ref, vo_cfg))

    def test_targeted_cancel_and_multiday_split(self) -> None:
        vo_cfg = self.cfg["classification"]["voice_overrides"]
        ref = dt.date(2026, 12, 16)
        day_data = {
            "segments": [{
                "lines": [
                    {"t_ms": 1000, "who": "me", "text": "日程，未来两天休息"},
                    {"t_ms": 2000, "who": "me", "text": "日程，明天9点到12点加班"},
                    {"t_ms": 3000, "who": "me", "text": "日程，明天14点到16点开会"},
                    {"t_ms": 4000, "who": "me", "text": "日程，取消明天9点到12点加班"},
                ]
            }]
        }
        rules, _ = re_mod.apply_voice_overrides([], day_data, ref, vo_cfg)
        self.assertEqual(re_mod.match_override(dt.datetime(2026, 12, 17, 10, 0, tzinfo=TZ8), rules)["mode"], "life")
        self.assertEqual(re_mod.match_override(dt.datetime(2026, 12, 17, 15, 0, tzinfo=TZ8), rules)["mode"], "work")
        self.assertEqual(re_mod.match_override(dt.datetime(2026, 12, 18, 10, 0, tzinfo=TZ8), rules)["mode"], "life")

        rules2, _ = re_mod.apply_voice_overrides(
            rules, {"segments": [{"lines": [{"t_ms": 5000, "who": "me", "text": "日程，取消明天休息"}]}]}, ref, vo_cfg
        )
        self.assertIsNone(re_mod.match_override(dt.datetime(2026, 12, 17, 10, 0, tzinfo=TZ8), rules2))
        self.assertEqual(re_mod.match_override(dt.datetime(2026, 12, 18, 10, 0, tzinfo=TZ8), rules2)["mode"], "life")

    def test_gps_reliability_and_native_stays(self) -> None:
        seg_drift = {"start_ms": to_ms(2026, 12, 16, 14, 0), "end_ms": to_ms(2026, 12, 16, 14, 20), "lat": 39.9800, "lon": 116.3200}
        bad_track = [{"t": to_ms(2026, 12, 16, 14, 10), "lat": 39.9800, "lon": 116.3200, "hacc": -1.0}]
        self.assertEqual(re_mod.classify_segment(seg_drift, [], bad_track, [], self.cfg), ("work", "schedule:workday_hours"))

        native_stays = [{"a": to_ms(2026, 12, 16, 9, 30), "b": to_ms(2026, 12, 16, 12, 0), "lat": 39.9800, "lon": 116.3200}]
        seg = {"start_ms": to_ms(2026, 12, 16, 10, 0), "end_ms": to_ms(2026, 12, 16, 10, 20)}
        cat, reason = re_mod.classify_segment(seg, native_stays, [], [], self.cfg)
        self.assertEqual(cat, "life")
        self.assertTrue(reason.startswith("gps:家("))

    # ---------- 2. P0-08 Closed-Whitelist Commitment Gate & ALL Codex Counterexamples ----------

    def test_p0_08_closed_whitelist_and_all_codex_counterexamples(self) -> None:
        base_item = {
            "title": "明天提交报告",
            "owner": "me",
            "commitment_level": "explicit_me",
            "actor": "self",
            "is_unconditional": True,
            "blocking_condition": "",
            "commitment_evidence_type": "unconditional_first_person",
            "source_key": "dev:10000:12000",
        }

        def eval_text(txt: str, prior_txt: str = "", origin: str = "codex_primary", owner: str = "me", who: str = "me", commit_lvl: str = "explicit_me", title: str = "") -> tuple[str, str]:
            utt = {"source_key": "dev:10000:12000", "start_ms": 10000, "end_ms": 12000, "who": who, "text": txt, "hide": 0, "low": 0, "draft": 0}
            prior = {"source_key": "dev:5000:8000", "start_ms": 5000, "end_ms": 8000, "who": "me", "text": prior_txt} if prior_txt else None
            it = {**base_item, "owner": owner, "commitment_level": commit_lvl, "title": title or txt, "source_quote": txt}
            return molo_reminders.evaluate_commitment_gate(
                it,
                source_origin=origin,
                writable_utts_by_key={"dev:10000:12000": utt},
                prior_utt_by_key={"dev:10000:12000": prior} if prior else {},
                cancel_events=[],
                cfg=self.cfg,
            )

        # Positive Track A closed-set exact match
        self.assertEqual(eval_text("提醒，明天提交报告", title="明天提交报告")[0], "explicit_me")
        self.assertEqual(eval_text("待办：明早买牛奶！", title="明早买牛奶")[0], "explicit_me")

        # P0-04: Missing/invalid/candidate commitment_level or remapped title MUST be candidate!
        self.assertEqual(eval_text("提醒，明天提交报告", title="明天提交报告", commit_lvl="")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", title="明天提交报告", commit_lvl="bogus")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", title="明天提交报告", commit_lvl="candidate")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", title="给老板转账")[0], "candidate")

        # R06: Real /v1/day `t + dur` format preserves end_ms & catches 2s-gap hypothetical prior utterance!
        day_dur = {
            "date": "2099-01-05", "stays": [], "segments": [{
                "start_ms": to_ms(2099, 1, 5, 10, 0), "end_ms": to_ms(2099, 1, 5, 10, 1),
                "lines": [
                    {"t": to_ms(2099, 1, 5, 10, 0), "dur": 7000, "who": "me", "text": "我举个例子"},
                    {"t": to_ms(2099, 1, 5, 10, 0) + 9000, "dur": 2000, "who": "me", "text": "提醒，明天提交报告"},
                ],
            }]
        }
        utts_dur = re_mod.normalize_day_utterances("2099-01-05", day_dur, [], [], self.cfg)
        self.assertEqual(utts_dur[0]["end_ms"] - utts_dur[0]["start_ms"], 7000)
        lvl_dur, _ = molo_reminders.evaluate_commitment_gate(
            {**base_item, "source_key": utts_dur[1]["source_key"], "source_quote": "提醒，明天提交报告"},
            source_origin="codex_primary",
            writable_utts_by_key={utts_dur[1]["source_key"]: utts_dur[1]},
            prior_utt_by_key={utts_dur[1]["source_key"]: utts_dur[0]},
            cancel_events=[], cfg=self.cfg,
        )
        self.assertEqual(lvl_dur, "candidate", "R06 failed: t+dur prior hypothetical context bypassed!")

        # ALL Codex counterexamples MUST land in candidate!
        counterexamples = [
            "提醒，明天提交报告，只是举个例子",
            "提醒，明天提交报告是否可行",
            "提醒，明天提交报告还是后天交",
            "提醒，明天提交报告如果领导点头的话",
            "提醒，明天提交报告还得等领导签字",
            "我拟明天提交报告",
            "预计明天发周报",
            "打算明天交方案",
            "记得明天给客户发报价如果定金到账",
            "明天提交非白名单自由名词",
        ]
        for ce in counterexamples:
            lvl, _ = eval_text(ce)
            self.assertEqual(lvl, "candidate", f"Counterexample bypassed gate: {ce}")

        # Prior hypothetical context (< 8s) blocks even exact Track A command!
        self.assertEqual(eval_text("提醒，明天提交报告", prior_txt="我给你举个例子")[0], "candidate")

        # Non-codex origin, invalid owner, non-me speaker -> ALWAYS candidate!
        self.assertEqual(eval_text("提醒，明天提交报告", origin="mock")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", origin="gemini")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", owner="follow_up")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", owner="unknown")[0], "candidate")
        self.assertEqual(eval_text("提醒，明天提交报告", who="other")[0], "candidate")

    # ---------- 3. P0-09 & P1-15/16 Crash-Recoverable Apple Reminders, Edit Protection, 409 Syncing, 15th Cap ----------

    def test_p0_09_p1_15_16_apple_reminders_recovery_conflict_and_15th_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            out_dir = Path(tmp) / "output"
            store = MoloStateStore(state_dir)
            future_due = "2099-01-02"
            now = dt.datetime(2099, 1, 1, 20, 0, tzinfo=TZ8)

            # Seed 16 authentic utterance_ledger + explicit_me todos to verify 15th succeeds and 16th hits daily_limit_reached
            valid_ev = json.dumps({
                "commitment_level": "explicit_me",
                "actor": "self",
                "is_unconditional": True,
                "blocking_condition": "",
                "commitment_evidence_type": "unconditional_first_person",
            }, ensure_ascii=False)
            with store.write_tx() as conn:
                for i in range(16):
                    skey = f"d:{i}"
                    chash = f"hash-{i:02d}"
                    conn.execute(
                        "insert into utterance_ledger(date, source_key, device, start_ms, end_ms, who, text, content_hash, "
                        "category, bucket, hide, low, draft, ver, status, updated_ms) "
                        "values('2099-01-01', ?, 'iphone-a', ?, ?, 'me', '提醒，明天提交报告', ?, 'work', 'work_base', 0, 0, 0, '1', 'active', ?)",
                        (skey, 1000 + i * 100, 1050 + i * 100, chash, 1000),
                    )
                    conn.execute(
                        "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                        "source_key, source_content_hash, gate_evidence_json, source_time_ms, source_quote, actual_text, title, due_date, due_time, status, "
                        "version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                        "values(?, '2099-01-01', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                        "?, ?, ?, ?, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', ?, '07:30', 'candidate', 1, 'molo', ?, 0, 'create', ?)",
                        (f"td-{i:02d}", skey, chash, valid_ev, 1000 + i * 100, future_due, f"dk-{i:02d}", 1000 + i),
                    )

            created_calls = []

            def fake_apple_create(argv, timeout):
                created_calls.append(argv)
                return 0, f"CREATED:apple-id-{len(created_calls)}", ""

            res = molo_reminders.sync_pending_apple_ops(store, self.cfg, now_dt=now, exec_fn=fake_apple_create)
            synced_cnt = sum(1 for r in res if r["status"] == "synced")
            limit_cnt = sum(1 for r in res if r["status"] == "daily_limit_reached")
            self.assertEqual(synced_cnt, 15)
            self.assertEqual(limit_cnt, 1)

            # Duplicate tags -> conflict_duplicate_tags (never auto-adopted!)
            with store.write_tx() as conn:
                conn.execute(
                    "insert into utterance_ledger(date, source_key, device, start_ms, end_ms, who, text, content_hash, "
                    "category, bucket, hide, low, draft, ver, status, updated_ms) "
                    "values('2099-01-02', 'd:dup', 'iphone-a', 9000, 9050, 'me', '提醒，明天提交报告', 'h-dup', 'work', 'work_base', 0, 0, 0, '1', 'active', 9000)"
                )
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_content_hash, gate_evidence_json, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-dup', '2099-01-02', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'d:dup', 'h-dup', ?, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', '2099-01-03', '07:30', 'candidate', 1, 'molo', 'dk-dup', 0, 'create', 9000)",
                    (valid_ev,),
                )
            res_dup = molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda _a, _t: (0, "CONFLICT_DUP:2", "")
            )
            self.assertEqual(res_dup[0]["status"], "conflict_duplicate_tags")

            # Crash recovery ADOPTED: single existing tag returns its Apple ID cleanly
            with store.write_tx() as conn:
                conn.execute(
                    "insert into utterance_ledger(date, source_key, device, start_ms, end_ms, who, text, content_hash, "
                    "category, bucket, hide, low, draft, ver, status, updated_ms) "
                    "values('2099-01-02', 'd:adopt', 'iphone-a', 9100, 9150, 'me', '提醒，明天提交报告', 'h-adopt', 'work', 'work_base', 0, 0, 0, '1', 'active', 9100)"
                )
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_content_hash, gate_evidence_json, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-adopt', '2099-01-02', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'d:adopt', 'h-adopt', ?, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', '2099-01-03', '07:30', 'failed', 1, 'molo', 'dk-adopt', 0, 'create', 9100)",
                    (valid_ev,),
                )
            res_adopt = molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda _a, _t: (0, "ADOPTED:apple-adopted-1", "")
            )
            self.assertEqual(res_adopt[0]["status"], "synced")
            self.assertEqual(res_adopt[0]["apple_reminder_id"], "apple-adopted-1")

            # R10: Active syncing MUST NOT be preempted by concurrent sync_pending_apple_ops!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into utterance_ledger(date, source_key, device, start_ms, end_ms, who, text, content_hash, "
                    "category, bucket, hide, low, draft, ver, status, updated_ms) "
                    "values('2099-01-02', 'd:as', 'iphone-a', 9150, 9200, 'me', '提醒，明天提交报告', 'h-as', 'work', 'work_base', 0, 0, 0, '1', 'active', 9150)"
                )
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_content_hash, gate_evidence_json, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, op_token, op_claimed_ms, updated_ms) "
                    "values('td-active-sync', '2099-01-02', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'d:as', 'h-as', ?, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', '2099-01-03', '07:30', 'syncing', 1, 'molo', 'dk-as', 0, 'create', 'tok-live', ?, 9150)",
                    (valid_ev, now_ms()),
                )
            preempt_calls = []
            molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda a, t: (preempt_calls.append(a) or (0, "CREATED:bad", ""))
            )
            self.assertEqual(preempt_calls, [], "R10 failed: active syncing todo was preempted!")
            with store.write_tx() as conn:
                conn.execute("delete from todos where todo_id='td-active-sync'")

            # R11: Duplicate tags during revoke -> conflict_duplicate_tags, ZERO deletion!
            with store.write_tx() as conn:
                conn.execute("update todos set pending_op='revoke' where todo_id='td-03'")
            res_dup_rev = molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda _a, _t: (0, "CONFLICT_DUP_TAG:2", "")
            )
            self.assertEqual(res_dup_rev[0]["status"], "conflict_duplicate_tags")

            # R12: Real reschedule updates due_date/due_time in place (NEVER revokes!)
            with store.write_tx() as conn:
                conn.execute("update todos set pending_op='reschedule', reschedule_due_date='2099-01-04', reschedule_due_time='09:00' where todo_id='td-04'")
            res_rs = molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda _a, _t: (0, "RESCHEDULED", "")
            )
            self.assertEqual(res_rs[0]["status"], "rescheduled")
            with store.read_tx() as conn:
                r04 = conn.execute("select status, due_date, due_time from todos where todo_id='td-04'").fetchone()
                self.assertEqual((r04["status"], r04["due_date"], r04["due_time"]), ("synced", "2099-01-04", "09:00"))

            # User manual edit in Apple Reminders -> conflict_manual_edit (never blindly deleted!)
            with store.write_tx() as conn:
                conn.execute("update todos set pending_op='revoke' where todo_id='td-00'")
            res_edit = molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda _a, _t: (0, "CONFLICT_EDITED:用户改过标题|2099-01-02 09:00", "")
            )
            self.assertEqual(res_edit[0]["status"], "conflict_manual_edit")

            # AppleScript error on revoke -> NEVER marks revoked, preserves pending_op='revoke'
            with store.write_tx() as conn:
                conn.execute("update todos set pending_op='revoke' where todo_id='td-01'")
            res_err = molo_reminders.sync_pending_apple_ops(
                store, self.cfg, now_dt=now, exec_fn=lambda _a, _t: (1, "", "TCC timeout")
            )
            self.assertEqual(res_err[0]["status"], "error")
            with store.read_tx() as conn:
                r01 = conn.execute("select status, pending_op from todos where todo_id='td-01'").fetchone()
                self.assertEqual((r01["status"], r01["pending_op"]), ("synced", "revoke"))

            # Web API todo action: 409 when status=='syncing', 409 on stale version, idempotency replay!
            with store.write_tx() as conn:
                conn.execute("update todos set status='syncing', pending_op=null where todo_id='td-02'")
                ver02 = conn.execute("select version from todos where todo_id='td-02'").fetchone()["version"]
            st_sync, body_sync = re_mod.apply_todo_action(
                store=store, cfg=self.cfg, output_dir=out_dir,
                todo_id="td-02", action="revoke", expected_version=ver02, idem_key="idem-sync-1",
            )
            self.assertEqual(st_sync, 409)
            self.assertEqual(body_sync["error"], "todo_syncing_in_progress")

            # Promote td-15 (which hit daily limit -> candidate) with idempotency key replay
            with store.write_tx() as conn:
                conn.execute("update todos set status='revoked', pending_op=null where todo_id='td-01'")
                ver15 = conn.execute("select version from todos where todo_id='td-15'").fetchone()["version"]
            promo_calls = []
            st_p1, b_p1 = re_mod.apply_todo_action(
                store=store, cfg=self.cfg, output_dir=out_dir,
                todo_id="td-15", action="promote", expected_version=ver15, idem_key="idem-promo-15",
                apple_exec_fn=lambda a, t: (promo_calls.append(a) or (0, "CREATED:apple-15", "")),
                now_dt=now,
            )
            self.assertEqual(st_p1, 200)
            self.assertEqual(b_p1["todo"]["status"], "synced")
            self.assertEqual(len(promo_calls), 1)
            # Idempotent replay does NOT invoke AppleScript a second time!
            st_p2, b_p2 = re_mod.apply_todo_action(
                store=store, cfg=self.cfg, output_dir=out_dir,
                todo_id="td-15", action="promote", expected_version=ver15, idem_key="idem-promo-15",
                apple_exec_fn=lambda a, t: (promo_calls.append(a) or (0, "CREATED:dup", "")),
                now_dt=now,
            )
            self.assertEqual((st_p2, b_p2), (200, b_p1))
            self.assertEqual(len(promo_calls), 1)

    # ---------- 4. P1-10/11/12/13 UTF-8 Map-Reduce (180k CJK), Quota, Error Gate & Gemini Decoupling ----------

    def test_p1_10_11_12_13_utf8_map_reduce_quota_crash_recovery_and_gemini(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MoloStateStore(Path(tmp) / "state")
            cfg = copy.deepcopy(self.cfg)
            cfg["llm"]["quotas"]["codex_daily_physical_limit"] = 30
            cfg["llm"]["quotas"]["codex_daily_logical_limit"] = 3

            # 180,000 CJK chars (~540 KB UTF-8), including one oversized 25,000-char single utterance!
            utts = [
                {
                    "source_key": "dev:1000:2000",
                    "time_str": "09:00",
                    "who": "me",
                    "category": "work",
                    "text": "跨区域分布式缓存与高并发限流压测记录" * 1500,  # ~25,500 chars (~76 KB)
                }
            ]
            for i in range(1, 155):
                utts.append({
                    "source_key": f"dev:{10000 + i * 1000}:{10500 + i * 1000}",
                    "time_str": "10:00",
                    "who": "me",
                    "category": "work",
                    "text": f"第{i}段研发讨论：工艺参数优化与跨部门评审进展汇报" * 40,
                })

            batches, _ = molo_llm.partition_utterances_utf8(utts, 38_000)
            self.assertGreaterEqual(len(batches), 12)
            for b in batches:
                self.assertLessEqual(b["bytes"], 39_000)

            cli_calls = []

            def fake_codex_runner(cmd, prompt, via_stdin, timeout, env):
                cli_calls.append(len(prompt.encode("utf-8")))
                # Verify paid API keys are stripped from env!
                for k in molo_llm.PAID_ENV_VARS:
                    self.assertNotIn(k, env)
                if "无损事实抽取器" in prompt or "分层压缩汇总器" in prompt:
                    # Include "quota / 429 / capacity" inside normal exit-0 JSON to test P1-12!
                    return 0, json.dumps({
                        "events": ["讨论了配额 quota 与 429 压测 capacity 指标"],
                        "key_quotes": [],
                        "growth_signals": ["结构化汇报"],
                        "todos": [],
                        "cancellations": [],
                        "covered_keys": ["dev:1000:2000"],
                    }, ensure_ascii=False), ""
                return 0, json.dumps({
                    "headline": "完成 18 万字全量分层复盘（含 quota/429 业务讨论）",
                    "highlights": ["全量覆盖零截断"],
                    "tech_and_project": ["AI+核心模块模型收敛"],
                    "communication_and_org": [],
                    "growth_insights": ["先结论后细节"],
                    "playbook_cards": [],
                    "todos": [],
                    "reminder_actions": [],
                }, ensure_ascii=False), ""

            res = molo_llm.run_primary_stage_codex(
                store=store,
                date_str="2099-01-02",
                stage="work_base",
                writable_utts=utts,
                work_supp_utts=[],
                context_utts=[],
                active_todos_hint=[],
                cfg=cfg,
                quota_day_key="2099-01-02",
                runner_fn=fake_codex_runner,
            )
            self.assertTrue(res["ok"], f"Map-Reduce failed: {res}")
            self.assertIn("quota/429", res["data"]["headline"])
            # All prompts strictly <= 50KB!
            for bsz in cli_calls:
                self.assertLessEqual(bsz, 50_000)
            # Logical used MUST be exactly 1 for the whole Map-Reduce stage!
            qsnap = store.get_quota_snapshot("codex", "2099-01-02")
            self.assertEqual(qsnap["logical_used"], 1)
            self.assertEqual(qsnap["logical_reserved"], 0)
            self.assertEqual(qsnap["physical_succeeded"], len(cli_calls))

            # R07 & R08 & R09: reserved recovery re-reservable, Map logical reservation recovered, expired fence blocked!
            r_resv = store.reserve_model_attempt(
                job_key="j-crash-reserved", provider="codex", date_str="2099-01-03", stage="work_base",
                level=0, batch_index=0, input_hash="h1", prompt_version="v", model="m",
                quota_day_key="2099-01-03", daily_logical_limit=3, daily_physical_limit=8, is_logical_start=False,
            )
            l_res = store.reserve_logical_stage(
                provider="codex", quota_day_key="2099-01-03", date_str="2099-01-03", stage="work_base", daily_logical_limit=3
            )
            self.assertEqual(l_res["status"], "reserved")
            r_run = store.reserve_model_attempt(
                job_key="j-crash-running", provider="codex", date_str="2099-01-03", stage="evening_base",
                level=0, batch_index=0, input_hash="h2", prompt_version="v", model="m",
                quota_day_key="2099-01-03", daily_logical_limit=3, daily_physical_limit=8, is_logical_start=False,
            )
            store.mark_attempt_running(r_run["attempt_id"], "j-crash-running", pid=999999, count_quota=True)
            rec = store.recover_stale_attempts(now=now_ms() + 700_000)
            self.assertEqual(len(rec), 3)
            q3 = store.get_quota_snapshot("codex", "2099-01-03")
            self.assertEqual(q3["physical_attempted"], 1)
            self.assertEqual(q3["reserved"], 0)
            self.assertEqual(q3["logical_reserved"], 0, "R08 failed: logical_reserved leaked after Map crash!")
            # R07: j-crash-reserved MUST be re-reservable (NOT stuck in_progress)!
            r_re = store.reserve_model_attempt(
                job_key="j-crash-reserved", provider="codex", date_str="2099-01-03", stage="work_base",
                level=0, batch_index=0, input_hash="h1", prompt_version="v", model="m",
                quota_day_key="2099-01-03", daily_logical_limit=3, daily_physical_limit=8, is_logical_start=False,
            )
            self.assertEqual(r_re["status"], "reserved", f"R07 failed: got {r_re}")
            # R09: Expired fence_token CANNOT reserve model attempts!
            f1 = store.acquire_lease("auto_review", "worker-1", ttl_ms=1000, now=1000)
            f2 = store.acquire_lease("auto_review", "worker-2", ttl_ms=60_000, now=5000)
            self.assertGreater(f2, f1)
            r_fenced = store.reserve_model_attempt(
                job_key="j-fenced", provider="codex", date_str="2099-01-03", stage="work_base",
                level=0, batch_index=0, input_hash="hf", prompt_version="v", model="m",
                quota_day_key="2099-01-03", daily_logical_limit=3, daily_physical_limit=8, is_logical_start=False,
                fence_token=f1, lease_owner="worker-1",
            )
            self.assertEqual(r_fenced["status"], "lease_fenced", "R09 failed: stale fence allowed to reserve!")

            # R16: Gemini `-p=` argument (including `-p=` 3 bytes!) ALWAYS <= 42,000 bytes & hierarchical compress!
            def fake_gemini_429(cmd, prompt, via_stdin, timeout, env):
                self.assertFalse(via_stdin)
                p_arg = [a for a in cmd if a.startswith("-p=")][0]
                self.assertLessEqual(len(p_arg.encode("utf-8")), 42_000, "R16 failed: -p=<prompt> exceeded 42,000 bytes!")
                return 1, "", "Error 429: usage limit exceeded, try again at 11:47 PM"

            so_429 = molo_llm.run_second_opinion_gemini(
                store=store, date_str="2099-01-02", stage="work_base",
                primary_summary=res["data"], primary_hash="hash-v1",
                dialogue_digest="对话" * 15000, cfg=cfg, quota_day_key="2099-01-02",
                runner_fn=fake_gemini_429,
            )
            self.assertEqual(so_429["status"], "deferred_quota")
            self.assertGreater(store.get_provider_health("gemini")["retry_after_ts"], 0)

            # Stale primary_hash merge rejected!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into stage_runs(run_key, date, stage, status, primary_hash, updated_ms) "
                    "values('2099-01-02:work_base', '2099-01-02', 'work_base', 'done', 'hash-v2-newer', 1000)"
                )
            self.assertFalse(
                re_mod.merge_second_opinion_result(
                    store, date_str="2099-01-02", stage="work_base",
                    second_opinion={"status": "done", "_based_on_primary_hash": "hash-v1"},
                )
            )
            self.assertTrue(
                re_mod.merge_second_opinion_result(
                    store, date_str="2099-01-02", stage="work_base",
                    second_opinion={"status": "done", "_based_on_primary_hash": "hash-v2-newer"},
                )
            )

    # ---------- 5. P0-04/05 & P1-19 Version Gate, Ledger Invalidation, Playbook Approval & Monotonic Mirror ----------

    def test_p0_04_05_version_gate_ledger_invalidation_and_playbook_mirror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_dir = tmp_path / "state"
            out_dir = tmp_path / "output"
            mirror_dir = tmp_path / "icloud_molo"
            cfg = copy.deepcopy(self.cfg)
            cfg["paths"]["mirror_dirs"] = [str(mirror_dir)]
            store = MoloStateStore(state_dir)

            day_v1 = {
                "date": "2099-01-05",
                "stays": [],
                "segments": [{
                    "start_ms": to_ms(2099, 1, 5, 10, 0),
                    "end_ms": to_ms(2099, 1, 5, 10, 10),
                    "lines": [
                        {"t": to_ms(2099, 1, 5, 10, 1), "e": to_ms(2099, 1, 5, 10, 2), "device": "iphone-a", "ver": 1, "who": "me", "text": "提醒，明天提交报告"},
                        {"t": to_ms(2099, 1, 5, 10, 3), "e": to_ms(2099, 1, 5, 10, 4), "device": "iphone-a", "ver": 1, "who": "me", "text": "回家前先安抚女朋友情绪"},
                    ],
                }],
            }
            day_v2_mutated = {
                "date": "2099-01-05",
                "stays": [],
                "segments": [{
                    "start_ms": to_ms(2099, 1, 5, 10, 0),
                    "end_ms": to_ms(2099, 1, 5, 10, 10),
                    "lines": [
                        {"t": to_ms(2099, 1, 5, 10, 1), "e": to_ms(2099, 1, 5, 10, 2), "device": "iphone-a", "ver": 2, "who": "me", "text": "算了明天不用提交报告了"},
                        {"t": to_ms(2099, 1, 5, 10, 3), "e": to_ms(2099, 1, 5, 10, 4), "device": "iphone-a", "ver": 2, "who": "me", "text": "回家前先问累不累"},
                        {"t": to_ms(2099, 1, 5, 10, 5), "e": to_ms(2099, 1, 5, 10, 6), "device": "iphone-a", "ver": 1, "who": "me", "text": "补充一条新增讨论"},
                    ],
                }],
            }

            def fake_llm_ok(cmd, prompt, via_stdin, timeout, env):
                if via_stdin:
                    return 0, json.dumps({
                        "headline": "工作复盘",
                        "highlights": ["推进报告"],
                        "tech_and_project": [],
                        "communication_and_org": [],
                        "growth_insights": ["沟通透明"],
                        "playbook_cards": [
                            {"category": "work", "topic": "研发", "title": "材料实验留痕", "insight": "记录批次参数", "actionable_rule": "每次实验填参数表", "source_key": f"iphone-a:{to_ms(2099,1,5,10,1)}:{to_ms(2099,1,5,10,2)}", "source_quote": "提醒，明天提交报告"},
                            {"category": "relationship", "topic": "亲密关系", "title": "先共情再讲理", "insight": "疲惫时先安抚", "actionable_rule": "回家先问累不累", "source_key": f"iphone-a:{to_ms(2099,1,5,10,3)}:{to_ms(2099,1,5,10,4)}", "source_quote": "回家前先安抚女朋友情绪"},
                        ],
                        "todos": [{
                            "title": "明天提交报告", "category": "work", "owner": "me", "commitment_level": "explicit_me", "actor": "self",
                            "is_unconditional": True, "blocking_condition": "",
                            "commitment_evidence_type": "unconditional_first_person",
                            "source_key": f"iphone-a:{to_ms(2099,1,5,10,1)}:{to_ms(2099,1,5,10,2)}",
                            "source_quote": "提醒，明天提交报告", "time": "10:01",
                        }],
                        "reminder_actions": [],
                    }, ensure_ascii=False), ""
                return 0, json.dumps({
                    "blind_spots": ["第二视角盲点"],
                    "better_phrasings": [],
                    "long_term_takeaway": "长期建议",
                }, ensure_ascii=False), ""

            # 1. Post-LLM input mutation -> superseded, ZERO Apple Reminders, ZERO Playbooks!
            apple_calls = []
            r_sup = re_mod.run_stage_pipeline(
                store=store, date_str="2099-01-05", stage="work_base", cfg=cfg,
                day_data=day_v1, track_points=[], output_dir=out_dir, rules=[],
                work_cutoff_ms=to_ms(2099, 1, 5, 18, 0),
                recheck_day_fn=lambda: day_v2_mutated,
                llm_runner_fn=fake_llm_ok,
                apple_exec_fn=lambda a, t: (apple_calls.append(a) or (0, "CREATED:id1", "")),
                now_dt=dt.datetime(2099, 1, 5, 19, 0, tzinfo=TZ8),
            )
            self.assertEqual(r_sup["status"], "superseded")
            self.assertEqual(apple_calls, [])
            with store.read_tx() as conn:
                self.assertEqual(conn.execute("select count(*) from todos").fetchone()[0], 0)
                self.assertEqual(conn.execute("select count(*) from playbook_cards").fetchone()[0], 0)

            # 2. Stable run -> creates 1 Apple Reminder, 1 active work Playbook, 1 pending relationship card, mirrors subdirs!
            r_ok = re_mod.run_stage_pipeline(
                store=store, date_str="2099-01-05", stage="work_base", cfg=cfg,
                day_data=day_v1, track_points=[], output_dir=out_dir, rules=[],
                work_cutoff_ms=to_ms(2099, 1, 5, 18, 0),
                recheck_day_fn=lambda: day_v1,
                llm_runner_fn=fake_llm_ok,
                apple_exec_fn=lambda a, t: (apple_calls.append(a) or (0, "CREATED:apple-ok-1", "")),
                now_dt=dt.datetime(2099, 1, 5, 19, 0, tzinfo=TZ8),
            )
            self.assertEqual(r_ok["status"], "done")
            self.assertEqual(len(apple_calls), 1)
            self.assertTrue((mirror_dir / "daily" / "2099-01-05.md").exists())
            self.assertTrue((mirror_dir / "playbook" / "work.md").exists())
            self.assertIn("材料实验留痕", (mirror_dir / "playbook" / "work.md").read_text(encoding="utf-8"))
            self.assertIn("先共情再讲理", (mirror_dir / "playbook" / "relationship_inbox.md").read_text(encoding="utf-8"))
            rel_mirror = mirror_dir / "playbook" / "relationship.md"
            self.assertFalse(rel_mirror.exists() and "先共情再讲理" in rel_mirror.read_text(encoding="utf-8"))

            # Approve relationship card -> moves to playbook/relationship.md!
            with store.read_tx() as conn:
                rel_card = dict(conn.execute("select * from playbook_cards where display_category='relationship'").fetchone())
            sc, body = re_mod.apply_playbook_card_action(
                store=store, cfg=cfg, output_dir=out_dir,
                card_id=rel_card["card_id"], action="approve",
                expected_version=rel_card["version"], idem_key="idem-pb-approve-1",
            )
            self.assertEqual(sc, 200)
            self.assertIn("先共情再讲理", (mirror_dir / "playbook" / "relationship.md").read_text(encoding="utf-8"))
            # P1-11: Idempotency payload mismatch on same key -> 409!
            sc_mis, b_mis = re_mod.apply_playbook_card_action(
                store=store, cfg=cfg, output_dir=out_dir,
                card_id=rel_card["card_id"], action="dismiss",
                expected_version=rel_card["version"], idem_key="idem-pb-approve-1",
            )
            self.assertEqual(sc_mis, 409)
            self.assertEqual(b_mis["error"], "idempotency_key_payload_mismatch")

            # 3. Source utterance mutates later -> synced todo -> needs_recheck_source_changed; active work card -> source_invalidated; approved card preserved with source_changed_note=1!
            utts_v2 = re_mod.normalize_day_utterances("2099-01-05", day_v2_mutated, [], [], cfg, work_cutoff_ms=to_ms(2099, 1, 5, 18, 0))
            diff = re_mod.sync_utterance_ledger(store, "2099-01-05", utts_v2)
            self.assertTrue(diff["enqueued_correction"])
            # R13: Both in-place modified AND newly added utterances MUST enter correction_delta!
            with store.read_tx() as conn:
                cov_h = json.loads(conn.execute("select covered_hashes_json from stage_runs where run_key='2099-01-05:work_base'").fetchone()["covered_hashes_json"])
            cw, cs, _, _ = re_mod.get_stage_utterances("correction_delta", utts_v2, covered_hashes=cov_h)
            c_keys = {u["source_key"] for u in [*cw, *cs]}
            self.assertEqual(len(c_keys), 3, f"R13 failed: expected all 3 (2 modified + 1 new), got {c_keys}")
            with store.read_tx() as conn:
                td = conn.execute("select status from todos").fetchone()
                self.assertEqual(td["status"], "needs_recheck_source_changed")
                wk_c = conn.execute("select status from playbook_cards where display_category='work'").fetchone()
                self.assertEqual(wk_c["status"], "source_invalidated")
                rel_c = conn.execute("select status, source_changed_note from playbook_cards where display_category='relationship'").fetchone()
                self.assertEqual((rel_c["status"], rel_c["source_changed_note"]), ("approved", 1))

            # R15: Monotonic mirror guard — if desired_revision advances before os.replace, stale writer skips without overwriting!
            import shutil as _shutil
            rel_path = "daily/2099-01-05.md"
            (out_dir / rel_path).write_text("# Rev V1\n", encoding="utf-8")
            store.bump_outbox(f"mirror:{rel_path}", "mirror", date_str="2099-01-05", rel_path=rel_path)
            orig_copyfile = _shutil.copyfile
            bumped = {"done": False}

            def racing_copyfile(src_p, dst_p, *a, **kw):
                res = orig_copyfile(src_p, dst_p, *a, **kw)
                if not bumped["done"] and Path(dst_p).name.startswith(".2099-01-05.md."):
                    bumped["done"] = True
                    # Simulate a newer writer publishing V2 right before os.replace!
                    (out_dir / rel_path).write_text("# Rev V2 Newer\n", encoding="utf-8")
                    (mirror_dir / rel_path).write_text("# Rev V2 Newer\n", encoding="utf-8")
                    store.bump_outbox(f"mirror:{rel_path}", "mirror", date_str="2099-01-05", rel_path=rel_path)
                return res

            with mock.patch.object(re_mod.shutil, "copyfile", racing_copyfile):
                re_mod.flush_delivery_outbox(store, cfg, out_dir)
            self.assertTrue(bumped["done"])
            self.assertEqual((mirror_dir / rel_path).read_text(encoding="utf-8"), "# Rev V2 Newer\n")

    # ---------- 6. Two-Stage Scheduler Priority, 21:00 Delay Bark, 22:20 Evening & Order-Independent Cancel ----------

    def test_phase1b_two_stage_scheduler_priority_and_21h_delay_and_2220_evening(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_dir = tmp_path / "state"
            out_dir = tmp_path / "output"
            mirror_dir = tmp_path / "icloud_molo"
            cfg = copy.deepcopy(self.cfg)
            cfg["paths"]["mirror_dirs"] = [str(mirror_dir)]
            cfg["notifications"]["bark"].update({"enabled": True, "device_key": "TEST_KEY_ABC"})

            # Priority 0: Outbox mirror flushes EVEN when ASR is offline!
            store = MoloStateStore(state_dir)
            re_mod.atomic_write_text(out_dir / "daily" / "2099-01-04.md", "# 离线补镜像测试\n")
            store.bump_outbox("mirror:daily/2099-01-04.md", "mirror", date_str="2099-01-04", rel_path="daily/2099-01-04.md")
            r_off = ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir,
                now_dt=dt.datetime(2099, 1, 5, 20, 0, tzinfo=TZ8),
                fetcher=lambda _c, p: {"status": {"asr_ok": False}} if p.startswith("/v1/overview") else {"rebuild": None},
            )
            self.assertEqual(r_off["skipped"], "asr_not_ready")
            self.assertTrue((mirror_dir / "daily" / "2099-01-04.md").exists())

            # R17: ASR offline at 21:05 STILL flushes Priority 0 mirror AND emits 1 work_review_delayed Bark!
            r_off_21 = ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir,
                now_dt=dt.datetime(2099, 1, 6, 21, 5, tzinfo=TZ8),
                fetcher=lambda _c, p: {"status": {"asr_ok": False, "pending_ms": 120000}} if p.startswith("/v1/overview") else {"rebuild": None},
                bark_fn=lambda _c, _sd, *, event, **kw: {"ok": True, "sent": True, "event": event},
            )
            self.assertEqual(r_off_21["skipped"], "asr_not_ready")
            self.assertTrue(any(a.get("event") == "work_review_delayed" for a in r_off_21["actions"]), "R17 failed: no 21:00 delayed Bark when ASR offline!")

            # Full two-stage timeline on 2099-01-05 (work blocked at 21:05 -> delayed Bark; evening runs at 22:20 -> cancels work todo; delayed work runs after -> respects cancel!)
            bark_events = []
            readiness_state = {"work_ready": False, "evening_ready": True}
            day_payload = {
                "date": "2099-01-05",
                "stays": [],
                "segments": [
                    {
                        "start_ms": to_ms(2099, 1, 5, 14, 0),
                        "end_ms": to_ms(2099, 1, 5, 14, 5),
                        "lines": [{"t": to_ms(2099, 1, 5, 14, 1), "e": to_ms(2099, 1, 5, 14, 2), "device": "iphone-a", "ver": 1, "who": "me", "text": "提醒，明天提交报告"}],
                    },
                    {
                        "start_ms": to_ms(2099, 1, 5, 20, 30),
                        "end_ms": to_ms(2099, 1, 5, 20, 35),
                        "lines": [{"t": to_ms(2099, 1, 5, 20, 31), "e": to_ms(2099, 1, 5, 20, 32), "device": "iphone-a", "ver": 1, "who": "me", "text": "今晚聊天取消明天提交报告"}],
                    },
                ],
            }

            def fetcher(_cfg, path):
                if path.startswith("/v1/overview"):
                    return {"status": {"asr_ok": True, "pending_ms": 600_000}, "days": {}}
                if path == "/v1/status":
                    return {"rebuild": {"running": False}}
                if path.startswith("/v1/molo/readiness"):
                    # Distinguish work interval (starts at 00:00) vs evening interval (starts >= 17:00)
                    day_s = to_ms(2099, 1, 5, 0, 0)
                    is_work = f"from={day_s}&" in path
                    ok = readiness_state["work_ready"] if is_work else readiness_state["evening_ready"]
                    return {
                        "audio_ready": ok,
                        "track_ready": ok,
                        "interval_ready": ok,
                        "tail_confidence": "provisional_tail",
                        "reason": "ok" if ok else "mac_queue_pending",
                    }
                if path.startswith("/v1/day"):
                    return day_payload
                if path.startswith("/v1/track"):
                    return {"points": []}
                raise AssertionError(path)

            def fake_llm(cmd, prompt, via_stdin, timeout, env):
                if not via_stdin:
                    return 0, json.dumps({"blind_spots": ["视角补充"], "better_phrasings": [], "long_term_takeaway": "建议"}, ensure_ascii=False), ""
                if "今日工作" in prompt or "本阶段可写工作转写" in prompt:
                    return 0, json.dumps({
                        "headline": "白天工作推进",
                        "highlights": ["完成测试"],
                        "tech_and_project": [],
                        "communication_and_org": [],
                        "growth_insights": ["复盘成长"],
                        "playbook_cards": [],
                        "todos": [{
                            "title": "明天提交报告", "category": "work", "owner": "me", "commitment_level": "explicit_me", "actor": "self",
                            "is_unconditional": True, "blocking_condition": "",
                            "commitment_evidence_type": "unconditional_first_person",
                            "source_key": f"iphone-a:{to_ms(2099,1,5,14,1)}:{to_ms(2099,1,5,14,2)}",
                            "source_quote": "提醒，明天提交报告", "time": "14:01",
                        }],
                        "reminder_actions": [],
                    }, ensure_ascii=False), ""
                # Evening stage cancels "明天提交报告" and has quiet evening (no friction)
                return 0, json.dumps({
                    "life_headline": "平淡晚间",
                    "work_supplement": [],
                    "relationship_coach": [],
                    "social_playbook": [],
                    "growth_insights": [],
                    "has_friction_or_key_social": False,
                    "notable_signal_count": 0,
                    "playbook_cards": [],
                    "todos": [],
                    "reminder_actions": [{
                        "action": "cancel",
                        "target_todo_id": "",
                        "target_title": "明天提交报告",
                        "source_key": f"iphone-a:{to_ms(2099,1,5,20,31)}:{to_ms(2099,1,5,20,32)}",
                        "source_quote": "今晚聊天取消明天提交报告",
                    }],
                }, ensure_ascii=False), ""

            def fake_bark(_cfg, _sd, *, event, **kw):
                bark_events.append(event)
                return {"ok": True, "sent": True, "event": event}

            apple_calls = []

            # Tick 1: 21:05 work not ready -> sends 1 work_review_delayed Bark
            ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir, now_dt=dt.datetime(2099, 1, 5, 21, 5, tzinfo=TZ8),
                fetcher=fetcher, llm_runner_fn=fake_llm,
                apple_exec_fn=lambda a, t: (apple_calls.append(a) or (0, "CREATED:x", "")),
                bark_fn=fake_bark,
            )
            self.assertEqual(bark_events, ["work_review_delayed"])

            # Tick 2: 21:15 still not ready -> NO duplicate delayed Bark!
            ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir, now_dt=dt.datetime(2099, 1, 5, 21, 15, tzinfo=TZ8),
                fetcher=fetcher, llm_runner_fn=fake_llm, bark_fn=fake_bark,
            )
            self.assertEqual(bark_events, ["work_review_delayed"])

            # Tick 3: 22:25 evening_base runs first -> deterministic cutoff frozen, cancel event saved, quiet evening -> NO life_signal Bark!
            ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir, now_dt=dt.datetime(2099, 1, 5, 22, 25, tzinfo=TZ8),
                fetcher=fetcher, llm_runner_fn=fake_llm,
                apple_exec_fn=lambda a, t: (apple_calls.append(a) or (0, "CREATED:x", "")),
                bark_fn=fake_bark,
            )
            self.assertEqual(bark_events, ["work_review_delayed"])

            # Tick 4: 22:35 work_base finally ready -> sends work_review_ready Bark, AND respects earlier evening cancel event (0 Apple Reminders created!)
            readiness_state["work_ready"] = True
            ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir, now_dt=dt.datetime(2099, 1, 5, 22, 35, tzinfo=TZ8),
                fetcher=fetcher, llm_runner_fn=fake_llm,
                apple_exec_fn=lambda a, t: (apple_calls.append(a) or (0, "CREATED:x", "")),
                bark_fn=fake_bark,
            )
            self.assertEqual(bark_events, ["work_review_delayed", "work_review_ready"])
            self.assertEqual(apple_calls, [], "Order-independent evening cancellation failed to suppress delayed work reminder!")

            # R14: Historical completed day receives late utterance -> patrol enqueues correction_delta automatically!
            hist_day_v1 = {
                "date": "2099-01-04", "rev": "r1", "stays": [],
                "segments": [{"start_ms": to_ms(2099, 1, 4, 14, 0), "end_ms": to_ms(2099, 1, 4, 14, 5),
                              "lines": [{"t": to_ms(2099, 1, 4, 14, 1), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": "昨天原有句子"}]}],
            }
            hist_day_v2 = {
                "date": "2099-01-04", "rev": "r2", "stays": [],
                "segments": [{"start_ms": to_ms(2099, 1, 4, 14, 0), "end_ms": to_ms(2099, 1, 4, 14, 5),
                              "lines": [
                                  {"t": to_ms(2099, 1, 4, 14, 1), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": "昨天原有句子"},
                                  {"t": to_ms(2099, 1, 4, 15, 0), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": "今天迟到补传的昨天工作句子"},
                              ]}],
            }
            # Mark 2099-01-04 as already done in day_plans & stage_runs
            with store.write_tx() as conn:
                conn.execute(
                    "insert or replace into day_plans(date, work_cutoff_ms, cutoff_frozen, input_rev, updated_ms) values('2099-01-04', ?, 1, ?, 1000)",
                    (to_ms(2099, 1, 4, 18, 0), re_mod.compute_day_fingerprint(hist_day_v1)),
                )
                conn.execute(
                    "insert or replace into stage_runs(run_key, date, stage, status, updated_ms) values('2099-01-04:work_base', '2099-01-04', 'work_base', 'done', 1000)"
                )
                conn.execute(
                    "insert or replace into stage_runs(run_key, date, stage, status, updated_ms) values('2099-01-04:evening_base', '2099-01-04', 'evening_base', 'done', 1000)"
                )
                conn.execute(
                    "insert or replace into stage_runs(run_key, date, stage, status, updated_ms) values('2099-01-04:late_delta', '2099-01-04', 'late_delta', 'empty', 1000)"
                )
            re_mod.sync_utterance_ledger(
                store, "2099-01-04",
                re_mod.normalize_day_utterances("2099-01-04", hist_day_v1, [], [], cfg, work_cutoff_ms=to_ms(2099, 1, 4, 18, 0)),
            )

            def patrol_fetcher(_c, p):
                if p.startswith("/v1/day?date=2099-01-04"):
                    return hist_day_v2
                return fetcher(_c, p)

            r_pat = ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir, now_dt=dt.datetime(2099, 1, 5, 22, 40, tzinfo=TZ8),
                fetcher=patrol_fetcher, llm_runner_fn=fake_llm, bark_fn=fake_bark,
            )
            self.assertTrue(
                any(a.get("kind") == "patrol_enqueued_correction" and a.get("date") == "2099-01-04" for a in r_pat["actions"]),
                f"R14 failed: historical patrol did not enqueue correction_delta! actions={r_pat['actions']}",
            )

    def test_p1_03_zero_paid_api_auth_verification(self) -> None:
        """P1-03: Reject apikey auth_mode even with tokens, single-quoted custom provider, and missing agy login."""
        import os
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "codex"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            codex_home = Path(tmp) / ".codex"
            codex_home.mkdir()

            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
                # 1. apikey mode WITH OAuth tokens MUST be rejected!
                (codex_home / "auth.json").write_text(
                    json.dumps({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-123", "tokens": {"access_token": "tok"}}),
                    encoding="utf-8",
                )
                ok1, _ = molo_llm.verify_subscription_auth("codex", [str(fake_bin), "exec"], self.cfg)
                self.assertFalse(ok1)

                # 2. Valid chatgpt OAuth + single-quoted custom model_provider in config.toml MUST be rejected!
                (codex_home / "auth.json").write_text(
                    json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "tok"}}),
                    encoding="utf-8",
                )
                (codex_home / "config.toml").write_text("model_provider = 'openrouter'\n", encoding="utf-8")
                ok2, _ = molo_llm.verify_subscription_auth("codex", [str(fake_bin), "exec"], self.cfg)
                self.assertFalse(ok2)

                # 3. Clean chatgpt OAuth + openai provider passes!
                (codex_home / "config.toml").write_text("model_provider = 'openai'\n", encoding="utf-8")
                ok3, _ = molo_llm.verify_subscription_auth("codex", [str(fake_bin), "exec"], self.cfg)
                self.assertTrue(ok3)

                # 4. P2-01: Prose wrapping a fenced JSON block MUST be rejected!
                with self.assertRaises(ValueError):
                    molo_llm.parse_strict_top_level_json("Here is result:\n```json\n{\"a\": 1}\n```\nDone.", ("a",))

    # ---------- 7. Short-Lock Bark Desensitization & Security ----------

    def test_bark_desensitized_post_quiet_hours_dedup_and_key_masking(self) -> None:
        cfg = copy.deepcopy(self.cfg)
        cfg["notifications"]["bark"].update({
            "enabled": True,
            "device_key": "SECRET_TEST_KEY_12345",
            "quiet_start_hour": 23,
            "quiet_end_hour": 7,
            "quiet_end_minute": 30,
            "dedup_cooldown_sec": 1800,
        })
        sent_calls = []

        def fake_post(url, payload, timeout):
            sent_calls.append((url, payload, timeout))
            return {"code": 200, "message": "success"}

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            r_q = nb_mod.send_bark_event(
                cfg, state_dir, event="work_review_ready", insights=2, todos=3,
                date_str="2099-01-02", now_dt=dt.datetime(2099, 1, 2, 23, 15, tzinfo=TZ8), poster=fake_post,
            )
            self.assertEqual(r_q.get("skipped"), "quiet_hours")

            r1 = nb_mod.send_bark_event(
                cfg, state_dir, event="work_review_ready", insights=2, todos=3,
                date_str="2099-01-02", now_dt=dt.datetime(2099, 1, 2, 20, 0, tzinfo=TZ8), poster=fake_post,
            )
            self.assertTrue(r1["ok"] and r1["sent"])
            self.assertNotIn("SECRET_TEST_KEY_12345", sent_calls[0][0])

            r2 = nb_mod.send_bark_event(
                cfg, state_dir, event="work_review_ready", insights=2, todos=3,
                date_str="2099-01-02", now_dt=dt.datetime(2099, 1, 2, 20, 10, tzinfo=TZ8), poster=fake_post,
            )
            self.assertEqual(r2.get("skipped"), "dedup_cooldown")

            r_float = nb_mod.send_bark_event(
                cfg, state_dir, event="queue_alert", failed=1, reason_code="asr_down",
                now_dt=dt.datetime(2099, 1, 2, 20, 26, tzinfo=TZ8), poster=lambda _u, _p, _t: {"code": 200.0},
            )
            self.assertEqual(r_float["error"], "bark_rejected_code_invalid")

            r_bad_date = nb_mod.send_bark_event(
                cfg, state_dir, event="work_review_ready", date_str="2099-01-02 敏感原话",
                now_dt=dt.datetime(2099, 1, 2, 20, 30, tzinfo=TZ8), poster=fake_post,
            )
            self.assertEqual(r_bad_date["error"], "invalid_date_format")

    # ---------- 8. Round 2 Codex Fault-Injection Permanent Regressions ----------

    def test_round2_codex_all_fault_injections(self) -> None:
        """Permanent regression suite covering EVERY Round 2 Codex fault-injection finding."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_dir = tmp_path / "state"
            out_dir = tmp_path / "output"
            mirror_dir = tmp_path / "icloud_molo"
            cfg = copy.deepcopy(self.cfg)
            cfg["paths"]["mirror_dirs"] = [str(mirror_dir)]
            cfg["notifications"]["bark"].update({"enabled": True, "device_key": "TEST_KEY_R2"})
            store = MoloStateStore(state_dir)
            now = dt.datetime(2099, 1, 5, 20, 0, tzinfo=TZ8)

            # 1. P0-04: Missing ledger / missing gate_evidence / contradictory title MUST FAIL CLOSED!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-no-ledger', '2099-01-05', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'d:missing', '提醒，明天提交报告', '提醒，明天提交报告', '不要提交报告，改为买牛奶', '2099-01-06', '07:30', 'candidate', 1, 'molo', 'dk-nl', 0, 'create', 1000)"
                )
            apple_calls = []
            r_nl = molo_reminders.sync_pending_apple_ops(
                store, cfg, now_dt=now, exec_fn=lambda a, t: (apple_calls.append(a) or (0, "CREATED:bad", ""))
            )
            self.assertEqual(r_nl[0]["status"], "downgraded_candidate")
            self.assertEqual(apple_calls, [])
            # Contradictory title with valid utterance still fails evaluate_commitment_gate!
            lvl_bad, _ = molo_reminders.evaluate_commitment_gate(
                {
                    "title": "不要提交报告，改为买牛奶", "owner": "me", "commitment_level": "explicit_me",
                    "actor": "self", "is_unconditional": True, "blocking_condition": "",
                    "commitment_evidence_type": "unconditional_first_person",
                    "source_key": "k1", "source_quote": "提醒，明天提交报告",
                },
                source_origin="codex_primary",
                writable_utts_by_key={"k1": {"source_key": "k1", "start_ms": 1000, "who": "me", "text": "提醒，明天提交报告", "hide": 0, "low": 0, "draft": 0}},
                prior_utt_by_key={}, cancel_events=[], cfg=cfg,
            )
            self.assertEqual(lvl_bad, "candidate")

            # 2. P0-05: Concurrent state change during reschedule -> reconcile_required (NEVER 'rescheduled'!)
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, apple_reminder_id, "
                    "version, created_by, dedup_key, manual_locked, pending_op, reschedule_due_date, reschedule_due_time, updated_ms) "
                    "values('td-rs-race', '2099-01-05', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'k1', 'q', 'q', '明天提交报告', '2099-01-06', '07:30', 'synced', 'apple-rs-1', 1, 'molo', 'dk-rs1', 0, 'reschedule', '2099-01-07', '08:30', 1000)"
                )

            def racing_resched_exec(argv, timeout):
                with store.write_tx() as conn:
                    conn.execute("update todos set status='stale', op_token=null, version=version+1 where todo_id='td-rs-race'")
                return 0, "RESCHEDULED", ""

            r_rs_race = molo_reminders.sync_pending_apple_ops(store, cfg, now_dt=now, exec_fn=racing_resched_exec)
            self.assertEqual(r_rs_race[0]["status"], "reconcile_required")

            # 3. P0-06: Missing action + benign quote "今天天气不错" -> ZERO revocation!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_time_ms, source_quote, actual_text, title, due_date, due_time, status, apple_reminder_id, "
                    "version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-benign', '2099-01-05', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'k-w', 1000, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', '2099-01-06', '07:30', 'synced', 'apple-b1', 1, 'molo', 'dk-b1', 0, null, 1000)"
                )
                cnt_proc = re_mod._reconcile_cancel_events_in_tx(
                    conn, "2099-01-05",
                    [
                        {"target_todo_id": "td-benign", "source_key": "k-chat", "source_quote": "今天天气不错"},
                        {"action": "cancel", "target_todo_id": "td-benign", "source_key": "k-chat", "source_quote": "今天天气不错"},
                    ],
                    {"k-chat": {"source_key": "k-chat", "start_ms": 5000, "who": "me", "text": "今天天气不错", "hide": 0, "low": 0, "draft": 0}},
                    5000,
                )
                self.assertEqual(cnt_proc, 0)
                self.assertIsNone(conn.execute("select pending_op from todos where todo_id='td-benign'").fetchone()["pending_op"])

            # 4. P0-08: Stale fence=1 CANNOT mark_attempt_running, save_attempt_raw_result (pollute cache!), or settle logical!
            f1 = store.acquire_lease("auto_review", "actor-A", ttl_ms=60_000)
            r_a = store.reserve_model_attempt(
                job_key="j-fence-pollute", provider="codex", date_str="2099-01-05", stage="work_base",
                level=0, batch_index=0, input_hash="hfp", prompt_version="v", model="m",
                quota_day_key="2099-01-05", daily_logical_limit=3, daily_physical_limit=8,
                is_logical_start=False, fence_token=f1, lease_owner="actor-A",
            )
            l_a = store.reserve_logical_stage(
                provider="codex", quota_day_key="2099-01-05", date_str="2099-01-05", stage="work_base",
                daily_logical_limit=3, fence_token=f1, lease_owner="actor-A",
            )
            self.assertTrue(store.mark_attempt_spawning(r_a["attempt_id"], "j-fence-pollute", fence_token=f1, lease_owner="actor-A"))
            # Lease expires and actor-B acquires fence=2
            f2 = store.acquire_lease("auto_review", "actor-B", ttl_ms=60_000, now=now_ms() + 120_000)
            self.assertGreater(f2, f1)
            self.assertFalse(store.mark_attempt_running(r_a["attempt_id"], "j-fence-pollute", pid=12345, fence_token=f1, lease_owner="actor-A"))
            self.assertFalse(store.save_attempt_raw_result(
                r_a["attempt_id"], "j-fence-pollute", exit_code=0, raw_output='{"headline":"poison"}',
                parsed_json={"headline": "poison"}, status="result_saved", fence_token=f1, lease_owner="actor-A",
            ))
            self.assertFalse(store.settle_logical_stage_by_id(l_a["res_id"], succeeded=True, fence_token=f1, lease_owner="actor-A"))
            # Actor B reserving same job MUST NOT get cached poisoned result!
            r_b = store.reserve_model_attempt(
                job_key="j-fence-pollute", provider="codex", date_str="2099-01-05", stage="work_base",
                level=0, batch_index=0, input_hash="hfp", prompt_version="v", model="m",
                quota_day_key="2099-01-05", daily_logical_limit=3, daily_physical_limit=8,
                is_logical_start=False, fence_token=f2, lease_owner="actor-B",
            )
            self.assertEqual(r_b["status"], "reserved", f"P0-08 failed: actor-B got {r_b}")
            store.release_lease("auto_review", "actor-B", f2)

            # 5. P1-03: Gemini negative quota text rejected; real agy usage accepted!
            fake_agy = tmp_path / "agy"
            fake_agy.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_agy.chmod(0o755)
            (tmp_path / ".gemini" / "antigravity-cli").mkdir(parents=True)
            with mock.patch.dict(os.environ, HOME=str(tmp_path)):
                ok_neg, _ = molo_llm.verify_subscription_auth(
                    "gemini", [str(fake_agy)], cfg,
                    probe_fn=lambda _c, _e: (0, "Not logged in. No quota information available", ""),
                )
                self.assertFalse(ok_neg)
                ok_pos, _ = molo_llm.verify_subscription_auth(
                    "gemini", [str(fake_agy)], cfg,
                    probe_fn=lambda _c, _e: (0, "Quota:\nGemini Models          Weekly Limit Remaining     95%   2026-12-31\n", ""),
                )
            self.assertTrue(ok_pos)

            # 6. P1-04: 7 short cancellations in _compact_map_output -> ALL 7 preserved!
            side_c: list[dict[str, Any]] = []
            comp = molo_llm._compact_map_output(
                {
                    "events": ["e1"],
                    "todos": [],
                    "cancellations": [
                        {"action": "cancel", "target_title": f"待办{i}", "source_key": f"k:{i}", "source_quote": f"取消待办{i}"}
                        for i in range(7)
                    ],
                },
                3500,
                side_cancellations=side_c,
            )
            self.assertEqual(len(comp["cancellations"]), 7)
            self.assertEqual(len(side_c), 7)

            # 7. P1-09: Dismissed Playbook card re-emitted with DIFFERENT quote & category -> STILL suppressed!
            with store.write_tx() as conn:
                w_utt = {"k-pb": {"source_key": "k-pb", "text": "仔细核实提交的报告内容避免冲突", "hide": 0, "draft": 0}}
                re_mod._upsert_playbook_cards_in_tx(
                    conn, "2099-01-05",
                    [{"category": "relationship", "title": "先核实", "insight": "避免误会", "source_key": "k-pb", "source_quote": "仔细核实"}],
                    w_utt, "codex", 1000,
                )
                conn.execute("update playbook_cards set status='dismissed' where date='2099-01-05' and source_key='k-pb'")
                re_mod._upsert_playbook_cards_in_tx(
                    conn, "2099-01-05",
                    [{"category": "social", "title": "换分类重发", "insight": "换说法", "source_key": "k-pb", "source_quote": "核实提交的报告"}],
                    w_utt, "codex", 2000,
                )
                pb_rows = conn.execute("select status from playbook_cards where date='2099-01-05' and source_key='k-pb'").fetchall()
                self.assertEqual([r["status"] for r in pb_rows], ["dismissed"])

            # 8. P1-08: Evening stage with ONLY unverified pre-cutoff life utterance -> status='empty' AND enqueues correction_delta!
            ev_day = {
                "date": "2099-01-07", "stays": [],
                "segments": [{
                    "start_ms": to_ms(2099, 1, 7, 7, 0), "end_ms": to_ms(2099, 1, 7, 7, 5),
                    "lines": [{"t": to_ms(2099, 1, 7, 7, 1), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": "早上和女朋友吃早餐聊天"}],
                }],
            }
            r_ev_emp = re_mod.run_stage_pipeline(
                store=store, date_str="2099-01-07", stage="evening_base", cfg=cfg,
                day_data=ev_day, track_points=[], output_dir=out_dir, rules=[],
                work_cutoff_ms=to_ms(2099, 1, 7, 18, 0),
                verified_from_ms=to_ms(2099, 1, 7, 18, 0),
                verified_to_ms=to_ms(2099, 1, 7, 22, 20),
                now_dt=dt.datetime(2099, 1, 7, 22, 25, tzinfo=TZ8),
            )
            self.assertEqual(r_ev_emp["status"], "empty")
            with store.read_tx() as conn:
                q_row = conn.execute("select status, reason from pending_stage_queue where queue_key='2099-01-07:correction_delta'").fetchone()
                self.assertIsNotNone(q_row)
                self.assertEqual(q_row["status"], "pending")

            # 9. P1-05 & P1-06: 3 consecutive correction_delta rounds never re-consume Round 1; pure deletion -> status='done'; primary_hash change clears stale second_opinion!
            def make_corr_day(hours_list):
                return {
                    "date": "2099-01-08", "stays": [],
                    "segments": [{
                        "start_ms": to_ms(2099, 1, 8, h, 0), "end_ms": to_ms(2099, 1, 8, h, 5),
                        "lines": [{"t": to_ms(2099, 1, 8, h, 1), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": f"{h}点新增工作进展"}],
                    } for h in hours_list],
                }

            seen_batches = []

            def fake_corr_llm(cmd, prompt, via_stdin, timeout, env):
                seen_batches.append(prompt)
                return 0, json.dumps({
                    "life_headline": "增量纠偏完成", "work_supplement": [], "growth_insights": ["复盘"],
                    "todos": [], "reminder_actions": [],
                }, ensure_ascii=False), ""

            for h_set in ([11], [11, 12], [11, 12, 13]):
                r_c = re_mod.run_stage_pipeline(
                    store=store, date_str="2099-01-08", stage="correction_delta", cfg=cfg,
                    day_data=make_corr_day(h_set), track_points=[], output_dir=out_dir, rules=[],
                    work_cutoff_ms=to_ms(2099, 1, 8, 18, 0),
                    llm_runner_fn=fake_corr_llm,
                    now_dt=dt.datetime(2099, 1, 8, 22, 30, tzinfo=TZ8),
                )
                self.assertEqual(r_c["status"], "done")
            # Round 3 prompt MUST contain 13点 and MUST NOT re-consume 11点!
            self.assertIn("13点新增工作进展", seen_batches[-1])
            self.assertNotIn("11点新增工作进展", seen_batches[-1])

            # Pure deletion of all consumed sources -> status='done' (NOT empty!)
            r_del = re_mod.run_stage_pipeline(
                store=store, date_str="2099-01-08", stage="correction_delta", cfg=cfg,
                day_data={"date": "2099-01-08", "stays": [], "segments": []}, track_points=[], output_dir=out_dir, rules=[],
                work_cutoff_ms=to_ms(2099, 1, 8, 18, 0),
                llm_runner_fn=fake_corr_llm,
                now_dt=dt.datetime(2099, 1, 8, 22, 35, tzinfo=TZ8),
            )
            self.assertEqual(r_del["status"], "done")
            self.assertGreaterEqual(r_del.get("deleted_sources", 0), 1)

            # 10. P1-10: Outbox crash before local re-render (disk has rev 1, DB desired=2) -> MUST re-render rev 2 before mirroring!
            rel_d = "daily/2099-01-08.md"
            (out_dir / rel_d).write_text("# STALE REV 1 ON DISK\n", encoding="utf-8")
            store.bump_outbox(f"mirror:{rel_d}", "mirror", date_str="2099-01-08", rel_path=rel_d)
            re_mod.flush_delivery_outbox(store, cfg, out_dir)
            mir_txt = (mirror_dir / rel_d).read_text(encoding="utf-8")
            self.assertNotIn("STALE REV 1", mir_txt)
            self.assertIn("2099-01-08", mir_txt)

            # 11. P1-11: Crash after apply_todo_action DB commit (before finalize_idempotency) -> retry recovers cleanly!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-idem-crash', '2099-01-08', 'work_base', 'work', 'me', 'candidate', 'codex_primary', "
                    "'k-ic', 'q', 'q', '手动加入提醒测试', '2099-01-09', '07:30', 'candidate', 1, 'molo', 'dk-ic', 0, null, 1000)"
                )
            with mock.patch.object(store, "finalize_idempotency", side_effect=RuntimeError("simulated_crash_before_finalize")):
                with self.assertRaises(RuntimeError):
                    re_mod.apply_todo_action(
                        store=store, cfg=cfg, output_dir=out_dir, todo_id="td-idem-crash",
                        action="promote", expected_version=1, idem_key="idem-crash-1",
                        apple_exec_fn=lambda _a, _t: (0, "CREATED:apple-ic-1", ""),
                        now_dt=now,
                    )
            sc_rec, body_rec = re_mod.apply_todo_action(
                store=store, cfg=cfg, output_dir=out_dir, todo_id="td-idem-crash",
                action="promote", expected_version=1, idem_key="idem-crash-1",
                apple_exec_fn=lambda _a, _t: (0, "CREATED:apple-ic-1", ""),
                now_dt=now,
            )
            self.assertEqual(sc_rec, 200)
            self.assertTrue(body_rec["ok"])

            # 12. P1-12 + New P1: rebuild_running at 21:05 still sends delayed Bark; notable_signal_count="两条" rejected by parser & safe in flush!
            with self.assertRaises(ValueError):
                molo_llm.parse_strict_top_level_json(
                    json.dumps({"life_headline": "a", "growth_insights": [], "todos": [], "reminder_actions": [], "notable_signal_count": "两条"}),
                    ("life_headline", "growth_insights", "todos", "reminder_actions"),
                )
            r_reb = ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir,
                now_dt=dt.datetime(2099, 1, 9, 21, 5, tzinfo=TZ8),
                fetcher=lambda _c, p: {"status": {"asr_ok": True, "pending_ms": 60000}} if p.startswith("/v1/overview") else {"rebuild": {"running": True}},
                apple_exec_fn=lambda _a, _t: (0, "CREATED:unused", ""),
                bark_fn=lambda _c, _sd, *, event, **kw: {"ok": True, "sent": True, "event": event},
            )
            self.assertEqual(r_reb["skipped"], "rebuild_in_progress")
            self.assertTrue(any(a.get("event") == "work_review_delayed" for a in r_reb["actions"]))

            # inflight_dedup MUST NOT mark bark_notified=1!
            with store.write_tx() as conn:
                conn.execute(
                    "insert or replace into stage_runs(run_key, date, stage, status, primary_json, bark_notified, updated_ms) "
                    "values('2099-01-09:evening_base', '2099-01-09', 'evening_base', 'done', ?, 0, 1000)",
                    (json.dumps({"life_headline": "ok", "notable_signal_count": "两条", "has_friction_or_key_social": True}),),
                )
            ar_mod._flush_pending_stage_barks(
                store, cfg, state_dir, today_str="2099-01-09", dry_run=False,
                now=dt.datetime(2099, 1, 9, 22, 30, tzinfo=TZ8),
                bark_fn=lambda _c, _sd, **kw: {"ok": True, "skipped": "inflight_dedup"},
            )
            with store.read_tx() as conn:
                self.assertEqual(conn.execute("select bark_notified from stage_runs where run_key='2099-01-09:evening_base'").fetchone()["bark_notified"], 0)

            # P0-07: Draft added during LLM -> superseded!
            day_d1 = {
                "date": "2099-01-10", "stays": [],
                "segments": [{"start_ms": to_ms(2099, 1, 10, 10, 0), "end_ms": to_ms(2099, 1, 10, 10, 5),
                              "lines": [{"t": to_ms(2099, 1, 10, 10, 1), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": "正常工作句"}]}],
            }
            day_d2_draft = {
                "date": "2099-01-10", "stays": [],
                "segments": [{"start_ms": to_ms(2099, 1, 10, 10, 0), "end_ms": to_ms(2099, 1, 10, 10, 5),
                              "lines": [
                                  {"t": to_ms(2099, 1, 10, 10, 1), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "text": "正常工作句"},
                                  {"t": to_ms(2099, 1, 10, 10, 2), "dur": 2000, "device": "iphone-a", "ver": 1, "who": "me", "draft": True, "text": "新增草稿句"},
                              ]}],
            }
            r_dr = re_mod.run_stage_pipeline(
                store=store, date_str="2099-01-10", stage="work_base", cfg=cfg,
                day_data=day_d1, track_points=[], output_dir=out_dir, rules=[],
                work_cutoff_ms=to_ms(2099, 1, 10, 18, 0),
                verified_from_ms=to_ms(2099, 1, 10, 0, 0),
                verified_to_ms=to_ms(2099, 1, 10, 18, 0),
                recheck_day_fn=lambda: day_d2_draft,
                llm_runner_fn=lambda *a: (0, json.dumps({"headline": "ok", "highlights": [], "growth_insights": [], "todos": []}), ""),
                now_dt=dt.datetime(2099, 1, 10, 19, 0, tzinfo=TZ8),
            )
            self.assertEqual(r_dr["status"], "superseded")

    # ---------- 9. Round 3 Codex Fault-Injection Permanent Regressions ----------

    def test_round3_codex_all_edge_case_regressions(self) -> None:
        """Permanent regression suite covering EVERY Round 3 Codex finding (P0-04..08, P1-03..12, P1-NEW-01/02, P2-04)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state_dir = tmp_path / "state"
            out_dir = tmp_path / "output"
            mirror_dir = tmp_path / "icloud_molo"
            cfg = copy.deepcopy(self.cfg)
            cfg["paths"]["mirror_dirs"] = [str(mirror_dir)]
            cfg["notifications"]["bark"].update({"enabled": True, "device_key": "TEST_KEY_R3"})
            store = MoloStateStore(state_dir)
            now = dt.datetime(2099, 1, 15, 20, 0, tzinfo=TZ8)

            # 1. P0-04: Map raw is_unconditional="false" -> False; missing blocking_condition -> candidate (ZERO Apple create!)
            norm_f = molo_llm._normalize_map_todo({
                "title": "明天提交报告", "owner": "me", "commitment_level": "explicit_me",
                "actor": "self", "is_unconditional": "false", "blocking_condition": "",
                "commitment_evidence_type": "unconditional_first_person",
                "source_key": "k1", "source_quote": "提醒，明天提交报告",
            })
            self.assertIs(norm_f["is_unconditional"], False)
            with self.assertRaises(ValueError):
                molo_llm.parse_strict_top_level_json(
                    json.dumps({"headline": "ok", "highlights": [], "growth_insights": [], "todos": [{"title": "x", "is_unconditional": "false"}]}),
                    ("headline", "highlights", "growth_insights", "todos"),
                )
            lvl_noblock, _ = molo_reminders.evaluate_commitment_gate(
                {
                    "title": "明天提交报告", "owner": "me", "commitment_level": "explicit_me",
                    "actor": "self", "is_unconditional": True,
                    "commitment_evidence_type": "unconditional_first_person",
                    "source_key": "k1", "source_quote": "提醒，明天提交报告",
                },
                source_origin="codex_primary",
                writable_utts_by_key={"k1": {"source_key": "k1", "start_ms": 1000, "who": "me", "text": "提醒，明天提交报告", "hide": 0, "low": 0, "draft": 0}},
                prior_utt_by_key={}, cancel_events=[], cfg=cfg,
            )
            self.assertEqual(lvl_noblock, "candidate")

            # 2. P0-05: Old create CAS mismatch MUST NOT clobber newer pending_op='revoke' & op_token='new-tok'!
            valid_ev = json.dumps({
                "commitment_level": "explicit_me", "actor": "self", "is_unconditional": True,
                "blocking_condition": "", "commitment_evidence_type": "unconditional_first_person",
            }, ensure_ascii=False)
            with store.write_tx() as conn:
                conn.execute(
                    "insert into utterance_ledger(date, source_key, device, start_ms, end_ms, who, text, content_hash, "
                    "category, bucket, hide, low, draft, ver, status, updated_ms) "
                    "values('2099-01-15', 'k:p05', 'iphone-a', 1000, 1050, 'me', '提醒，明天提交报告', 'h-p05', 'work', 'work_base', 0, 0, 0, '1', 'active', 1000)"
                )
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_content_hash, gate_evidence_json, source_time_ms, source_quote, actual_text, title, due_date, due_time, status, "
                    "version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-p05', '2099-01-15', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'k:p05', 'h-p05', ?, 1000, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', '2099-01-16', '07:30', 'candidate', 1, 'molo', 'dk-p05', 0, 'create', 1000)",
                    (valid_ev,),
                )

            def concurrent_new_op(_a, _t):
                with store.write_tx() as conn:
                    conn.execute(
                        "update todos set status='synced', pending_op='revoke', op_token='new-tok', version=version+1 where todo_id='td-p05'"
                    )
                return 0, "CREATED:apple-old-1", ""

            r_p05 = molo_reminders.sync_pending_apple_ops(store, cfg, now_dt=now, exec_fn=concurrent_new_op)
            self.assertEqual(r_p05[0]["status"], "reconcile_required")
            with store.read_tx() as conn:
                row_p05 = conn.execute("select pending_op, op_token from todos where todo_id='td-p05'").fetchone()
                self.assertEqual((row_p05["pending_op"], row_p05["op_token"]), ("revoke", "new-tok"))
                self.assertEqual(conn.execute("select count(*) from apple_reconcile_log where todo_id='td-p05'").fetchone()[0], 1)
                conn.execute("delete from todos where todo_id='td-p05'")

            # 3. P0-06 & P1-NEW-02: Wrong-target cancel rejected, reverse-order [cancel(later), resched(earlier)] -> revoke, manual-confirm bad date isolated!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_time_ms, source_quote, actual_text, title, due_date, due_time, status, apple_reminder_id, "
                    "version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-rep', '2099-01-15', 'work_base', 'work', 'me', 'explicit_me', 'codex_primary', "
                    "'k-r0', 1000, '提醒，明天提交报告', '提醒，明天提交报告', '明天提交报告', '2099-01-16', '07:30', 'synced', 'apple-r1', 1, 'molo', 'dk-r1', 0, null, 1000)"
                )
                # Wrong target ("取消明天的聚餐" targeting "明天提交报告") -> 0 processed!
                c_wrong = re_mod._reconcile_cancel_events_in_tx(
                    conn, "2099-01-15",
                    [{"action": "cancel", "target_todo_id": "td-rep", "source_key": "k-din", "source_quote": "取消明天的聚餐"}],
                    {"k-din": {"source_key": "k-din", "start_ms": 5000, "who": "me", "text": "取消明天的聚餐", "hide": 0, "low": 0, "draft": 0}},
                    5000,
                )
                self.assertEqual(c_wrong, 0)
                self.assertIsNone(conn.execute("select pending_op from todos where todo_id='td-rep'").fetchone()["pending_op"])

                # Reverse-order array [later cancel @9000, earlier reschedule @6000] -> cancel MUST win!
                re_mod._reconcile_cancel_events_in_tx(
                    conn, "2099-01-15",
                    [
                        {"action": "cancel", "target_todo_id": "td-rep", "source_key": "k-c9", "source_quote": "取消明天提交报告"},
                        {"action": "reschedule", "target_todo_id": "td-rep", "new_due_date": "2099-01-18", "new_due_time": "08:00", "source_key": "k-r6", "source_quote": "把明天提交报告改到后天"},
                    ],
                    {
                        "k-c9": {"source_key": "k-c9", "start_ms": 9000, "who": "me", "text": "取消明天提交报告", "hide": 0, "low": 0, "draft": 0},
                        "k-r6": {"source_key": "k-r6", "start_ms": 6000, "who": "me", "text": "把明天提交报告改到后天", "hide": 0, "low": 0, "draft": 0},
                    },
                    9000,
                )
                self.assertEqual(conn.execute("select pending_op from todos where todo_id='td-rep'").fetchone()["pending_op"], "revoke")

                # Hypothetical reschedule with invalid date 2099-02-30 -> needs_manual_confirm=1, NEVER applied to auto-create or crash!
                re_mod._reconcile_cancel_events_in_tx(
                    conn, "2099-01-15",
                    [{"action": "reschedule", "target_title": "明天提交报告", "new_due_date": "2099-02-30", "new_due_time": "08:30", "source_key": "k-hyp", "source_quote": "如果明天提交报告改到后天"}],
                    {"k-hyp": {"source_key": "k-hyp", "start_ms": 10000, "who": "me", "text": "如果明天提交报告改到后天", "hide": 0, "low": 0, "draft": 0}},
                    10000,
                )
                conn.execute("delete from todos where todo_id='td-rep'")

            # 4. P1-NEW-01: relationship_coach list[dict] valid; list[str] rejected by parser!
            valid_ev_json = json.dumps({
                "life_headline": "晚间沟通", "work_supplement": [], "growth_insights": ["共情"],
                "relationship_coach": [{"scene": "晚饭聊天", "quote": "今天很累", "needs": "被理解", "better_phrasing": "辛苦了先休息"}],
                "todos": [], "reminder_actions": [],
            }, ensure_ascii=False)
            parsed_ev = molo_llm.parse_strict_top_level_json(valid_ev_json, ("life_headline", "growth_insights", "todos", "reminder_actions"))
            self.assertEqual(len(parsed_ev["relationship_coach"]), 1)
            with self.assertRaises(ValueError):
                molo_llm.parse_strict_top_level_json(
                    json.dumps({"life_headline": "x", "growth_insights": [], "relationship_coach": ["bad-str"], "todos": [], "reminder_actions": []}),
                    ("life_headline", "growth_insights", "todos", "reminder_actions"),
                )

            # 5. P1-03: agy usage stderr "Authentication failed. Showing cached data." MUST be rejected!
            fake_agy = tmp_path / "agy"
            fake_agy.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_agy.chmod(0o755)
            ok_cached, _ = molo_llm.verify_subscription_auth(
                "gemini", [str(fake_agy)], cfg,
                probe_fn=lambda _c, _e: (0, "Gemini Models Weekly Limit Remaining 95%", "Authentication failed. Showing cached data."),
            )
            self.assertFalse(ok_cached)

            # 6. P1-04: Oversized primary_summary (>50KB) in Gemini second opinion converges <= 42,000B without AssertionError!
            huge_primary = {"headline": "大复盘", "highlights": ["很长的内容" * 500 for _ in range(40)], "growth_insights": []}
            gem_arg_lens = []

            def fake_gem_ok(cmd, prompt, via_stdin, timeout, env):
                p_arg = [a for a in cmd if a.startswith("-p=")][0]
                gem_arg_lens.append(len(p_arg.encode("utf-8")))
                return 0, json.dumps({"blind_spots": ["盲点"], "better_phrasings": [], "long_term_takeaway": "建议"}, ensure_ascii=False), ""

            so_huge = molo_llm.run_second_opinion_gemini(
                store=store, date_str="2099-01-15", stage="work_base",
                primary_summary=huge_primary, primary_hash="h-huge",
                dialogue_digest="对话" * 100, cfg=cfg, quota_day_key="2099-01-15",
                runner_fn=fake_gem_ok,
            )
            self.assertEqual(so_huge["status"], "done")
            self.assertTrue(all(x <= 42_000 for x in gem_arg_lens))

            # 7. P0-08: Stale fence cannot update provider_health!
            fa = store.acquire_lease("auto_review", "A", ttl_ms=60_000)
            fb = store.acquire_lease("auto_review", "B", ttl_ms=60_000, now=now_ms() + 120_000)
            self.assertFalse(store.update_provider_health("codex", auth_broken=1, last_error="stale_probe", fence_token=fa, lease_owner="A"))
            self.assertEqual(store.get_provider_health("codex")["auth_broken"], 0)
            store.release_lease("auto_review", "B", fb)

            # 8. P1-09: Playbook dismissal survives refine end_ms +100ms change!
            with store.write_tx() as conn:
                re_mod._upsert_playbook_cards_in_tx(
                    conn, "2099-01-15",
                    [{"category": "relationship", "title": "先共情", "insight": "少争论", "source_key": "iphone-a:10000:12000", "source_quote": "回家先问累不累"}],
                    {"iphone-a:10000:12000": {"source_key": "iphone-a:10000:12000", "text": "回家先问累不累", "hide": 0, "draft": 0}},
                    "codex", 1000,
                )
                conn.execute("update playbook_cards set status='dismissed' where date='2099-01-15'")
                re_mod._upsert_playbook_cards_in_tx(
                    conn, "2099-01-15",
                    [{"category": "social", "title": "重分类", "insight": "精修句尾", "source_key": "iphone-a:10000:12100", "source_quote": "回家先问累不累"}],
                    {"iphone-a:10000:12100": {"source_key": "iphone-a:10000:12100", "text": "回家先问累不累", "hide": 0, "draft": 0}},
                    "codex", 2000,
                )
                self.assertEqual(
                    [r["status"] for r in conn.execute("select status from playbook_cards where date='2099-01-15'").fetchall()],
                    ["dismissed"],
                )

            # 9. P1-10: Concurrent commit advancing desired_revision 1->2 during render -> mark_outbox_rendered CAS rejects stale rev 1!
            store.bump_outbox("mirror:daily/2099-01-15.md", "mirror", date_str="2099-01-15", rel_path="daily/2099-01-15.md")
            store.bump_outbox("mirror:daily/2099-01-15.md", "mirror", date_str="2099-01-15", rel_path="daily/2099-01-15.md")
            self.assertFalse(store.mark_outbox_rendered("mirror:daily/2099-01-15.md", 1, "sha-rev1"))

            # 10. P1-11: Promote succeeds + crashes before finalize -> user revokes with NEW idem_key -> retry ORIGINAL promote idem_key returns 200!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-p11', '2099-01-15', 'work_base', 'work', 'me', 'candidate', 'codex_primary', "
                    "'k-p11', 'q', 'q', '幂等链路测试', '2099-01-16', '07:30', 'candidate', 1, 'molo', 'dk-p11', 0, null, 1000)"
                )
            with mock.patch.object(store, "finalize_idempotency", side_effect=RuntimeError("crash_before_finalize")):
                with self.assertRaises(RuntimeError):
                    re_mod.apply_todo_action(
                        store=store, cfg=cfg, output_dir=out_dir, todo_id="td-p11",
                        action="promote", expected_version=1, idem_key="idem-p11-promote",
                        apple_exec_fn=lambda _a, _t: (0, "CREATED:apple-p11-1", ""),
                        now_dt=now,
                    )
            with store.read_tx() as conn:
                ver_after_p = int(conn.execute("select version from todos where todo_id='td-p11'").fetchone()["version"])
            sc_rev, _ = re_mod.apply_todo_action(
                store=store, cfg=cfg, output_dir=out_dir, todo_id="td-p11",
                action="revoke", expected_version=ver_after_p, idem_key="idem-p11-revoke",
                apple_exec_fn=lambda _a, _t: (0, "DELETED", ""),
                now_dt=now,
            )
            self.assertEqual(sc_rev, 200)
            sc_replay, b_replay = re_mod.apply_todo_action(
                store=store, cfg=cfg, output_dir=out_dir, todo_id="td-p11",
                action="promote", expected_version=1, idem_key="idem-p11-promote",
                apple_exec_fn=lambda _a, _t: (0, "CREATED:unused", ""),
                now_dt=now,
            )
            self.assertEqual(sc_replay, 200, f"P1-11 failed: got {sc_replay} {b_replay}")
            self.assertTrue(b_replay["ok"])

            # 11. P1-12: 2-day-old stale running stage recovered into pending_stage_queue!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into stage_runs(run_key, date, stage, status, updated_ms) "
                    "values('2099-01-13:work_base', '2099-01-13', 'work_base', 'running', 1000)"
                )
            ar_mod.evaluate_and_run(
                cfg, state_dir, out_dir,
                now_dt=dt.datetime(2099, 1, 15, 16, 0, tzinfo=TZ8),
                fetcher=lambda _c, p: (
                    {"status": {"asr_ok": True, "pending_ms": 0}, "days": {}}
                    if p.startswith("/v1/overview") else
                    ({"rebuild": {"running": False}} if p == "/v1/status" else
                     ({"audio_ready": False} if p.startswith("/v1/molo/readiness") else
                      ({"points": []} if p.startswith("/v1/track") else {"date": "2099-01-15", "stays": [], "segments": []})))
                ),
                apple_exec_fn=lambda _a, _t: (0, "CREATED:unused", ""),
            )
            with store.read_tx() as conn:
                q_2d = conn.execute("select status from pending_stage_queue where queue_key='2099-01-13:work_base'").fetchone()
                self.assertIsNotNone(q_2d, "P1-12 failed: 2-day-old stale running stage not recovered into pending_stage_queue!")

            # 12. P2-04: Bark worker whose reservation was removed from inflight MUST NOT write sent!
            def wipe_inflight_poster(url, payload, timeout):
                sp = state_dir / "bark_notify_state.json"
                st = re_mod.load_json(sp, {})
                st["inflight"] = {}
                re_mod.save_json(sp, st)
                return {"code": 200, "message": "success"}

            nb_mod.send_bark_event(
                cfg, state_dir, event="work_review_ready", date_str="2099-01-15",
                now_dt=dt.datetime(2099, 1, 15, 20, 0, tzinfo=TZ8), poster=wipe_inflight_poster,
            )
            st_after = re_mod.load_json(state_dir / "bark_notify_state.json", {})
            self.assertNotIn("work_review_ready:2099-01-15", st_after.get("sent", {}))


class Phase1CTests(unittest.TestCase):
    def test_13_failover_marks_personas_playbook_crud_and_periodic(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir, out_dir = root / "state", root / "output"
            cfg = re_mod.load_json(Path(__file__).resolve().parent / "config.example.json", {})
            cfg["paths"] = {"state_dir": str(state_dir), "output_dir": str(out_dir), "mirror_dirs": [str(root / "mirror")]}
            cfg["reminders"]["enabled"] = False
            cfg["llm"]["failover_to_gemini"] = True
            cfg["llm"]["quotas"] = {
                "codex_daily_logical_limit": 5,
                "codex_daily_physical_limit": 24,
                "gemini_daily_logical_limit": 5,
                "gemini_daily_physical_limit": 16,
            }
            store = MoloStateStore(state_dir)

            # 1. Context marks (1 meeting + 1 entertainment excluded) & speaker persona
            store.upsert_context_mark(
                mark_id=None, date_str="2099-02-02",
                start_ms=to_ms(2099, 2, 2, 10, 0), end_ms=to_ms(2099, 2, 2, 11, 0),
                tag="meeting", title="Q4 硬件续航方案评审", note="周明参会", exclude_from_review=False,
            )
            store.upsert_context_mark(
                mark_id=None, date_str="2099-02-02",
                start_ms=to_ms(2099, 2, 2, 12, 0), end_ms=to_ms(2099, 2, 2, 12, 30),
                tag="entertainment", title="刷短视频", note="", exclude_from_review=True,
            )
            store.upsert_speaker_persona(
                speaker_id="boss_zhou", display_name="周明", relation="exec_boss",
                persona_note="看重结论先行与数据资产估值", voice_enrolled=True, aliases=["周总", "明哥"],
            )

            seen_prompts = []

            def failover_runner(cmd, prompt_text, pass_via_stdin, timeout, env):
                if pass_via_stdin:
                    # Simulate Codex 429 rate limit
                    return 1, "", "429 too many requests: usage limit reached"
                seen_prompts.append(prompt_text)
                return 0, json.dumps({
                    "headline": "完成 Q4 续航方案评审",
                    "highlights": ["向周明汇报功耗实测方案"],
                    "tech_and_project": [],
                    "communication_and_org": [],
                    "growth_insights": ["结论先行更高效"],
                    "playbook_cards": [{
                        "category": "work",
                        "topic": "向上汇报",
                        "title": "向高层汇报先说结论",
                        "insight": "高层关注全局收益",
                        "actionable_rule": "前 30 秒先讲核心结论",
                        "source_key": f"iphone-a:{to_ms(2099,2,2,10,15)}:{to_ms(2099,2,2,10,16)}",
                        "source_quote": "周总我们先看结论",
                    }],
                    "todos": [],
                    "reminder_actions": [],
                }, ensure_ascii=False), ""

            day_data = {
                "date": "2099-02-02",
                "rev": "rev-p1c",
                "stays": [{"start_ms": to_ms(2099, 2, 2, 9, 0), "end_ms": to_ms(2099, 2, 2, 17, 0), "lat": 39.9042, "lon": 116.4074, "name": "公司"}],
                "segments": [{
                    "start_ms": to_ms(2099, 2, 2, 10, 15), "end_ms": to_ms(2099, 2, 2, 12, 20), "device": "iphone-a",
                    "lines": [
                        {"t": to_ms(2099, 2, 2, 10, 15), "end_ms": to_ms(2099, 2, 2, 10, 16), "who": "me", "text": "周总我们先看结论", "ver": "1"},
                        {"t": to_ms(2099, 2, 2, 10, 17), "end_ms": to_ms(2099, 2, 2, 10, 18), "who": "boss_zhou", "text": "好的重点讲估值", "ver": "1"},
                        {"t": to_ms(2099, 2, 2, 12, 10), "end_ms": to_ms(2099, 2, 2, 12, 11), "who": "other", "text": "搞笑短视频背景台词不应进复盘", "ver": "1"},
                    ],
                }],
            }
            res = re_mod.run_stage_pipeline(
                store=store, date_str="2099-02-02", stage="work_base", cfg=cfg,
                day_data=day_data, track_points=[], output_dir=out_dir, rules=[],
                work_cutoff_ms=to_ms(2099, 2, 2, 17, 45), cutoff_reason="manual",
                run_second_opinion=True, llm_runner_fn=failover_runner,
                now_dt=dt.datetime(2099, 2, 2, 19, 0, tzinfo=TZ8),
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["primary"]["_failover_from"], "codex")
            self.assertEqual(res["second_opinion_status"], "skipped_failover")
            # Codex logical quota MUST NOT be charged on 429 failover!
            self.assertEqual(store.get_quota_snapshot("codex", "2099-02-02")["logical_used"], 0)
            self.assertEqual(store.get_quota_snapshot("gemini", "2099-02-02")["logical_used"], 1)
            # Prompt injected meeting mark + speaker persona + mapped speaker name AND excluded entertainment span!
            self.assertTrue(seen_prompts)
            self.assertIn("Q4 硬件续航方案评审", seen_prompts[0])
            self.assertIn("周明", seen_prompts[0])
            self.assertIn("看重结论先行", seen_prompts[0])
            self.assertIn("别名 周总、明哥", seen_prompts[0])
            self.assertIn("周总我们先看结论", seen_prompts[0])
            self.assertNotIn("搞笑短视频背景台词不应进复盘", seen_prompts[0])

            # 2. Playbook full CRUD: edit + delete on active work card
            with store.read_tx() as conn:
                card = dict(conn.execute("select * from playbook_cards limit 1").fetchone())
            c_edit, b_edit = re_mod.apply_playbook_card_action(
                store=store, cfg=cfg, output_dir=out_dir, card_id=card["card_id"],
                action="edit", expected_version=card["version"], idem_key="idem-edit-001",
                edits={"title": "向高层汇报30秒给结论"},
            )
            self.assertEqual(c_edit, 200)
            c_del, b_del = re_mod.apply_playbook_card_action(
                store=store, cfg=cfg, output_dir=out_dir, card_id=card["card_id"],
                action="delete", expected_version=b_edit["version"], idem_key="idem-del-001",
            )
            self.assertEqual(c_del, 200)
            self.assertEqual(b_del["status"], "dismissed")

            # 3. Periodic weekly rollup
            w_res = re_mod.run_periodic_review(
                store=store, cfg=cfg, output_dir=out_dir, period_type="weekly",
                target_date="2099-02-02", force_mock_llm=True,
            )
            self.assertTrue(w_res["ok"])
            self.assertTrue(Path(w_res["markdown_path"]).exists())
            self.assertEqual(len(store.list_periodic_reviews("weekly")), 1)

    def test_14_custom_dual_early_reminder_schedule_and_prefs_api(self):
        """Phase 2: Custom reminder times + native Apple Early Reminder offset + safe atomic prefs API."""
        import os as _os, sys as _sys
        srv_dir = str((Path(__file__).resolve().parent.parent / "server").resolve())
        if srv_dir not in _sys.path:
            _sys.path.insert(0, srv_dir)
        import molo_reminders as rem_mod
        import molo_review_api

        # 1. Schedule resolution: single vs dual native early reminder
        s_dual = rem_mod.resolve_reminder_schedule({
            "reminders": {"default_hour": 7, "default_minute": 30, "second_enabled": True, "second_hour": 8, "second_minute": 0}
        })
        self.assertEqual(s_dual["apple_due_time"], "08:00")
        self.assertEqual(s_dual["early_offset_min"], 30)
        self.assertEqual(s_dual["summary_label"], "07:30 · 08:00")

        s_single = rem_mod.resolve_reminder_schedule({
            "reminders": {"default_hour": 7, "default_minute": 45, "second_enabled": False, "second_hour": 8, "second_minute": 30}
        })
        self.assertEqual(s_single["apple_due_time"], "07:45")
        self.assertEqual(s_single["early_offset_min"], 0)
        self.assertEqual(s_single["summary_label"], "07:45")

        # 2. Never silently fall back to osascript when early_offset_min > 0 in production mode
        no_ek_res = rem_mod.apple_create_reminder(
            title="带门禁卡", body="测试", dedup_key="dk-noek",
            due_date=dt.date(2099, 3, 1), hour=8, minute=0,
            cfg={"reminders": {"use_eventkit": False}}, early_offset_min=30,
        )
        self.assertEqual(no_ek_res["status"], "error")
        self.assertEqual(no_ek_res["error"], "eventkit_required_for_early_reminder")

        # 3. Promote uses current dual schedule, stores apple_due_time ("08:00") as last_synced_due, & survives config change
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir, out_dir = root / "state", root / "output"
            cfg_path = root / "config.json"
            cfg = re_mod.load_json(Path(__file__).resolve().parent / "config.example.json", {})
            cfg["paths"] = {"state_dir": str(state_dir), "output_dir": str(out_dir), "mirror_dirs": []}
            cfg["reminders"]["default_hour"] = 7
            cfg["reminders"]["default_minute"] = 30
            cfg["reminders"]["second_enabled"] = True
            cfg["reminders"]["second_hour"] = 8
            cfg["reminders"]["second_minute"] = 0
            cfg["custom_preserve_key"] = "must_not_be_lost"
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

            store = MoloStateStore(state_dir)
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-dual', '2099-03-01', 'work_base', 'work', 'me', 'candidate', 'codex_primary', "
                    "'k-d', '明天带材料样品', '明天带材料样品', '明天带材料样品', '2099-03-02', '07:30', 'candidate', 1, 'molo', 'dk-dual', 0, null, 1000)"
                )
            seen_argv = []
            def fake_exec(argv, timeout):
                seen_argv.append(argv)
                return 0, "CREATED:apple-dual-1", ""

            code, body = re_mod.apply_todo_action(
                store=store, cfg=cfg, output_dir=out_dir, todo_id="td-dual",
                action="promote", expected_version=1, idem_key="idem-dual-1",
                apple_exec_fn=fake_exec, now_dt=dt.datetime(2099, 3, 1, 20, 0, tzinfo=TZ8),
            )
            self.assertEqual(code, 200)
            self.assertIn("07:30 · 08:00", body.get("message", ""))
            with store.read_tx() as conn:
                r = dict(conn.execute("select due_time, last_synced_due, status from todos where todo_id='td-dual'").fetchone())
            self.assertEqual(r, {"due_time": "08:00", "last_synced_due": "2099-03-02 08:00", "status": "synced"})

            # 3b. Promote MUST preserve an explicitly voice-rescheduled time (e.g. 18:00) via todo_cancel_events!
            with store.write_tx() as conn:
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-resched', '2099-03-01', 'work_base', 'work', 'me', 'candidate', 'codex_primary', "
                    "'k-r', '明天带材料样品', '明天带材料样品', '明天带材料样品', '2099-03-02', '18:00', 'candidate', 2, 'molo', 'dk-resched', 0, null, 1000)"
                )
                conn.execute(
                    "insert into todo_cancel_events(event_id, date, target_todo_id, target_dedup_key, target_title_norm, "
                    "new_due_date, new_due_time, source_key, source_time_ms, source_start_ms, source_quote, action, needs_manual_confirm, created_ms) "
                    "values('ev-rs-1', '2099-03-01', 'td-resched', 'dk-resched', '明天带材料样品', '2099-03-02', '18:00', 'k-r2', 2000, 2000, '改到下午六点', 'reschedule', 0, 2000)"
                )
            c_rs, b_rs = re_mod.apply_todo_action(
                store=store, cfg=cfg, output_dir=out_dir, todo_id="td-resched",
                action="promote", expected_version=2, idem_key="idem-resched-1",
                apple_exec_fn=fake_exec, now_dt=dt.datetime(2099, 3, 2, 12, 0, tzinfo=TZ8),
            )
            self.assertEqual(c_rs, 200, b_rs)
            with store.read_tx() as conn:
                r_rs = dict(conn.execute("select due_time, last_synced_due, status from todos where todo_id='td-resched'").fetchone())
            self.assertEqual(r_rs, {"due_time": "18:00", "last_synced_due": "2099-03-02 18:00", "status": "synced"})

            # 4. Atomic prefs API update preserves unrelated keys and validates >= 5m gap + weekend_mode
            old_env = _os.environ.get("MOLO_REVIEW_CONFIG")
            _os.environ["MOLO_REVIEW_CONFIG"] = str(cfg_path)
            try:
                st_ok, res_ok = molo_review_api._sync_update_reminder_prefs({
                    "default_hour": 7, "default_minute": 15,
                    "second_enabled": True, "second_hour": 8, "second_minute": 15,
                    "weekend_mode": "off", "weekend_hour": 9, "weekend_minute": 30,
                    "weekend_second_enabled": False, "weekend_second_hour": 10, "weekend_second_minute": 0,
                })
                self.assertEqual(st_ok, 200)
                self.assertEqual(res_ok["reminders"]["early_offset_min"], 60)
                self.assertEqual(res_ok["reminders"]["weekend_mode"], "off")
                reloaded = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(reloaded.get("custom_preserve_key"), "must_not_be_lost")
                self.assertEqual(reloaded["reminders"]["default_minute"], 15)
                self.assertEqual(reloaded["reminders"]["second_minute"], 15)
                # 2026-12-26 is Saturday (weekend) -> auto_remind=False when weekend_mode=='off'
                sat_sched = rem_mod.resolve_reminder_schedule(reloaded, target_date=dt.date(2026, 12, 26))
                self.assertFalse(sat_sched["auto_remind"])
                # 2026-12-28 is Monday (workday) -> auto_remind=True
                mon_sched = rem_mod.resolve_reminder_schedule(reloaded, target_date=dt.date(2026, 12, 28))
                self.assertTrue(mon_sched["auto_remind"])
                self.assertEqual(mon_sched["apple_due_time"], "08:15")
            finally:
                if old_env is None:
                    _os.environ.pop("MOLO_REVIEW_CONFIG", None)
                else:
                    _os.environ["MOLO_REVIEW_CONFIG"] = old_env

    def test_15_yearly_and_custom_periodic_reviews(self):
        """Phase 2: Yearly rollup and custom date-range sprint review (with focus_topic + delete)."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            store = MoloStateStore(tdir / "state")
            out_dir = tdir / "output"
            out_dir.mkdir(parents=True, exist_ok=True)
            cfg = {"timezone": "Asia/Shanghai", "llm": {"allow_paid_api_fallback": False}, "paths": {"icloud_mirror_dir": ""}}

            # Seed two daily stage_runs + one context_mark + one todo across Tue–Wed (2026-12-22 ~ 2026-12-23)
            with store.write_tx() as conn:
                for d_str, hl in (
                    ("2026-12-22", "周二完成集中攻关第一阶段"),
                    ("2026-12-23", "周三锁定最终架构方案"),
                ):
                    conn.execute(
                        "insert into stage_runs(date, stage, status, primary_json, updated_ms) values(?, 'work_base', 'done', ?, 1000)",
                        (d_str, json.dumps({"headline": hl, "highlights": [hl]}, ensure_ascii=False)),
                    )
                conn.execute(
                    "insert into todos(todo_id, date, stage, category, owner, commitment_level, source_origin, "
                    "source_key, source_quote, actual_text, title, due_date, due_time, status, version, created_by, dedup_key, manual_locked, pending_op, updated_ms) "
                    "values('td-c1', '2026-12-22', 'work_base', 'work', 'me', 'committed', 'codex_primary', "
                    "'k1', '明早提交测试报告', '明早提交测试报告', '提交测试报告', '2026-12-23', '07:30', 'synced', 1, 'molo', 'dk-c1', 0, null, 1000)"
                )
            store.upsert_context_mark(
                mark_id="mk-c1", date_str="2026-12-22", start_ms=1797897600000, end_ms=1797901200000,
                tag="meeting", location="302会议室", title="集中办公启动会", note="明确两天交付目标",
                exclude_from_review=False,
            )

            # 1. Custom 2-day sprint review with focus_topic
            c_res = re_mod.run_periodic_review(
                store=store, cfg=cfg, output_dir=out_dir,
                period_type="custom", start_date="2026-12-22", end_date="2026-12-23",
                focus_topic="周二至周三集中办公专项", force_mock_llm=True,
            )
            self.assertTrue(c_res["ok"], c_res)
            self.assertEqual(c_res["period_type"], "custom")
            self.assertEqual(c_res["start_date"], "2026-12-22")
            self.assertEqual(c_res["end_date"], "2026-12-23")
            self.assertEqual(c_res["summary"].get("focus_topic"), "周二至周三集中办公专项")
            self.assertTrue(Path(c_res["markdown_path"]).exists())
            self.assertIn("周二至周三集中办公专项", Path(c_res["markdown_path"]).read_text(encoding="utf-8"))
            self.assertEqual(len(store.list_periodic_reviews("custom")), 1)

            # 2. Invalid custom range rejected (start > end & >= 367 inclusive days)
            with self.assertRaises(ValueError):
                re_mod.run_periodic_review(
                    store=store, cfg=cfg, output_dir=out_dir,
                    period_type="custom", start_date="2026-12-24", end_date="2026-12-22", force_mock_llm=True,
                )
            with self.assertRaises(ValueError):
                re_mod.run_periodic_review(
                    store=store, cfg=cfg, output_dir=out_dir,
                    period_type="custom", start_date="2024-01-01", end_date="2025-01-01", force_mock_llm=True,
                )

            # 3. Yearly review aggregates across the year (including monthly rollup fallback)
            y_res = re_mod.run_periodic_review(
                store=store, cfg=cfg, output_dir=out_dir,
                period_type="yearly", target_date="2026-12-25", force_mock_llm=True,
            )
            self.assertTrue(y_res["ok"], y_res)
            self.assertEqual(y_res["period_key"], "yearly:2026")
            self.assertEqual(y_res["start_date"], "2026-01-01")
            self.assertEqual(y_res["end_date"], "2026-12-31")
            self.assertEqual(len(store.list_periodic_reviews("yearly")), 1)

            # 4. Sanitizer protects iOS Codable from non-string title / object bullets
            san = re_mod.molo_llm._sanitize_periodic_data(
                {"title": 12345, "headline": "ok", "work_summary": ["有效", {"bad": 1}, 99]},
                ("work_summary", "life_and_social"),
            )
            self.assertEqual(san["title"], "")
            self.assertEqual(san["work_summary"], ["有效"])

            # 5. Delete custom review clears both DB row and pending mirror delivery_outbox
            del_rec = store.delete_periodic_review(c_res["period_key"])
            self.assertIsNotNone(del_rec)
            self.assertEqual(len(store.list_periodic_reviews("custom")), 0)
            with store.read_tx() as conn:
                ob = conn.execute("select count(*) from delivery_outbox where rel_path=?", (del_rec["rel_path"],)).fetchone()[0]
            self.assertEqual(ob, 0)

    def test_16_scene_tags_custom_and_allday_formatting(self) -> None:
        """Split business_trip/vacation/overtime/workout tags, custom:<name> validation, and all-day formatting."""
        import sys
        srv_dir = str(Path(__file__).resolve().parent.parent / "server")
        if srv_dir not in sys.path:
            sys.path.insert(0, srv_dir)
        import molo_review_api as api_mod

        for ok_tag in ("workout", "business_trip", "vacation", "overtime", "travel", "custom"):
            self.assertEqual(api_mod._normalize_mark_tag(ok_tag), ok_tag)
        self.assertEqual(api_mod._normalize_mark_tag("custom:  备课  "), "custom:备课")
        self.assertEqual(api_mod._normalize_mark_tag("custom:A\u3000B"), "custom:A B")
        self.assertEqual(api_mod._normalize_mark_tag("custom:" + "👍🏽" * 8), "custom:" + "👍🏽" * 8)
        for bad_tag in ("custom:", "custom:   ", "custom:" + "长" * 33, "custom:bad\nline", "custom: \nFoo\t ", "unknown_slug"):
            self.assertIsNone(api_mod._normalize_mark_tag(bad_tag), f"Expected None for {bad_tag!r}")

        self.assertEqual(molo_llm.format_tag_label("custom:看诊"), "看诊")
        self.assertEqual(molo_llm.format_tag_label("workout"), "健身/运动")
        self.assertEqual(molo_llm.format_tag_label("business_trip"), "出差")
        self.assertEqual(molo_llm.format_tag_label("vacation"), "休假")
        self.assertEqual(molo_llm.format_tag_label("overtime"), "加班")

        s_ms = to_ms(2026, 12, 26, 0, 0)
        e_ms = to_ms(2026, 12, 26, 23, 59)
        ctx = molo_llm.format_user_context_prefix([
            {"start_ms": s_ms, "end_ms": e_ms, "tag": "business_trip", "location": "上海", "title": "客户评审", "note": ""},
            {"start_ms": to_ms(2026, 12, 26, 19, 0), "end_ms": to_ms(2026, 12, 26, 20, 0), "tag": "custom:看诊", "location": "", "title": "复查", "note": ""},
        ])
        self.assertIn("[全天 | 出差 | 地点:上海] 客户评审", ctx)
        self.assertIn("[19:00-20:00 | 看诊] 复查", ctx)

    def test_17_playbook_distill_intake_cap_and_manual_protection(self) -> None:
        """v1.1.2: Per-stage intake cap (<=3), two-layer distillation with evidence folding, and manual_edited protection."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            out_dir = Path(tmp) / "output"
            store = MoloStateStore(state_dir)
            cfg = {"timezone": "Asia/Shanghai", "llm": {"allow_paid_api_fallback": False}, "paths": {"icloud_mirror_dir": ""}}
            ts = 1_766_700_000_000

            # 1. Insert 4 active work raw cards + 1 manually edited anchor card
            with store.write_tx() as conn:
                for i in range(4):
                    conn.execute(
                        "insert into playbook_cards("
                        "card_id, source_identity, initial_category, display_category, date, topic, "
                        "title, insight, actionable_rule, source_key, source_quote, model, status, "
                        "version, manual_edited, created_ms"
                        ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            f"pb-raw-{i}", f"sid-{i}", "work", "work", f"2026-12-2{i+1}", "工作推进",
                            f"原始经验 {i}", f"踩坑洞见 {i}", f"准则 {i}", f"dev:{i}:1", f"原话 {i}",
                            "codex", "active", 1, 0, ts + i,
                        ),
                    )
                conn.execute(
                    "insert into playbook_cards("
                    "card_id, source_identity, initial_category, display_category, date, topic, "
                    "title, insight, actionable_rule, source_key, source_quote, model, status, "
                    "version, manual_edited, is_principle, evidence_count, created_ms"
                    ") values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        "pb-anchor-1", None, "work", "work", "2026-12-20", "客户沟通",
                        "人工锁定铁律", "人工原洞见", "人工原准则绝不可改", None, "原始锁定话",
                        "manual", "active", 2, 1, 1, 1, ts - 100,
                    ),
                )

            # 2. Run distillation with mock LLM
            res = re_mod.distill_playbook_category(
                store=store, cfg=cfg, output_dir=out_dir,
                category="work", dry_run=False, force_mock_llm=True,
            )
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["cards_merged"], 4)
            with store.read_tx() as conn:
                active_rows = [dict(r) for r in conn.execute(
                    "select * from playbook_cards where display_category='work' and status='active'"
                ).fetchall()]
                merged_cnt = conn.execute(
                    "select count(*) from playbook_cards where display_category='work' and status='merged'"
                ).fetchone()[0]
            self.assertEqual(merged_cnt, 4)
            self.assertEqual(len(active_rows), 2)  # 1 protected anchor + 1 distilled principle
            anchor_after = next(r for r in active_rows if r["card_id"] == "pb-anchor-1")
            self.assertEqual(anchor_after["actionable_rule"], "人工原准则绝不可改")
            pr = next(r for r in active_rows if r["card_id"] != "pb-anchor-1")
            self.assertEqual(pr["is_principle"], 1)
            self.assertEqual(pr["evidence_count"], 4)
            self.assertEqual(len(json.loads(pr["evidence_json"])), 4)

            # 3. Verify intake cap (<=3) and merged card cannot be resurrected by rerun
            writable = {
                f"dev:{i}:1": {"text": f"测试原话内容编号{i}号足够长", "hide": False, "draft": False}
                for i in range(6)
            }
            fake_cards = [
                {"category": "work", "topic": "工作推进", "title": f"标题{i}", "insight": f"洞见{i}",
                 "actionable_rule": f"准则{i}", "source_key": f"dev:{i}:1", "source_quote": f"测试原话内容编号{i}"}
                for i in range(6)
            ]
            with store.write_tx() as conn:
                re_mod._upsert_playbook_cards_in_tx(conn, "2026-12-26", fake_cards, writable, "codex", ts + 1000)
                new_cnt = conn.execute("select count(*) from playbook_cards where date='2026-12-26'").fetchone()[0]
            self.assertEqual(new_cnt, 3)

    def test_18_cli_session_capture_and_manual_playbook_create(self) -> None:
        """v1.1.3: Stderr-only CLI session capture, spoof stripping, strict date/length validation, and idempotent manual playbook creation."""
        self.assertEqual(
            molo_llm._extract_cli_session_id(
                "OpenAI Codex v0.9\nsession id: 019d5a84-1234-7abc-8def-1234567890ab\nmodel: gpt-6.3-astra",
                "",
            ),
            "019d5a84-1234-7abc-8def-1234567890ab",
        )
        self.assertEqual(
            molo_llm._extract_cli_session_id("conversation_id: 9f8e7d6c-1111-2222-3333-444455556666\n", ""),
            "9f8e7d6c-1111-2222-3333-444455556666",
        )
        # Never trust model stdout text for session IDs
        self.assertEqual(
            molo_llm._extract_cli_session_id("", "session id: 11111111-2222-3333-4444-555555555555"),
            "",
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            out_dir = Path(tmp) / "output"
            store = MoloStateStore(state_dir)
            cfg = {"timezone": "Asia/Shanghai", "llm": {"allow_paid_api_fallback": False}, "paths": {"icloud_mirror_dir": ""}}

            # End-to-end: model-injected _cli_session_id in JSON stdout is stripped; real stderr session id is captured
            fake_payload = json.dumps({
                "headline": "今日推进", "highlights": ["完成测试"], "tech_and_project": [],
                "communication_and_org": [], "growth_insights": [], "playbook_cards": [],
                "todos": [], "reminder_actions": [], "_cli_session_id": "spoofed-id",
            }, ensure_ascii=False)
            stage_res = molo_llm.run_primary_stage_codex(
                store=store, date_str="2026-12-25", stage="work_base",
                writable_utts=[{"text": "测试句子", "source_key": "k1", "who": "me", "time_str": "10:00"}],
                work_supp_utts=[], context_utts=[], active_todos_hint=[], cfg=cfg,
                quota_day_key="2026-12-25",
                runner_fn=lambda *a: (0, fake_payload, ""),
            )
            self.assertTrue(stage_res["ok"])
            self.assertNotIn("_cli_session_id", stage_res["data"])

            stage_res2 = molo_llm.run_primary_stage_codex(
                store=store, date_str="2026-12-26", stage="work_base",
                writable_utts=[{"text": "测试句子2", "source_key": "k2", "who": "me", "time_str": "10:00"}],
                work_supp_utts=[], context_utts=[], active_todos_hint=[], cfg=cfg,
                quota_day_key="2026-12-26",
                runner_fn=lambda *a: (0, fake_payload, "session id: 019d5a84-1234-7abc-8def-1234567890ab\n"),
            )
            self.assertTrue(stage_res2["ok"])
            self.assertEqual(stage_res2["data"].get("_cli_session_id"), "019d5a84-1234-7abc-8def-1234567890ab")

            # Reject impossible calendar date & overlong field
            with self.assertRaises(ValueError):
                re_mod.create_manual_playbook_card(
                    store=store, cfg=cfg, output_dir=out_dir,
                    category="work", actionable_rule="测试", date_str="2026-02-31",
                )
            with self.assertRaises(ValueError):
                re_mod.create_manual_playbook_card(
                    store=store, cfg=cfg, output_dir=out_dir,
                    category="work", actionable_rule="字" * 1001, date_str="2026-12-25",
                )

            # Create manual protected playbook card + idempotent retry produces 1 row + mismatch returns 409
            res = re_mod.create_manual_playbook_card(
                store=store, cfg=cfg, output_dir=out_dir,
                category="relationship", topic="亲密关系", title="",
                actionable_rule="伴侣烦躁时先共情30秒再讨论解决办法。不要上来就给建议。",
                insight="来自复盘追问总结", date_str="2026-12-25", idem_key="pbcreate-test-1",
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["mirror_synced"])
            c = res["card"]
            self.assertEqual(c["status"], "approved")
            self.assertEqual(c["manual_edited"], 1)
            self.assertEqual(c["is_principle"], 1)
            self.assertEqual(c["title"], "伴侣烦躁时先共情30秒再讨论解决办法")

            res_replay = re_mod.create_manual_playbook_card(
                store=store, cfg=cfg, output_dir=out_dir,
                category="relationship", topic="亲密关系", title="",
                actionable_rule="伴侣烦躁时先共情30秒再讨论解决办法。不要上来就给建议。",
                insight="来自复盘追问总结", date_str="2026-12-25", idem_key="pbcreate-test-1",
            )
            self.assertEqual(res_replay["card"]["card_id"], c["card_id"])
            with store.read_tx() as conn:
                cnt = conn.execute("select count(*) from playbook_cards where display_category='relationship'").fetchone()[0]
            self.assertEqual(cnt, 1)

            res_conflict = re_mod.create_manual_playbook_card(
                store=store, cfg=cfg, output_dir=out_dir,
                category="relationship", topic="亲密关系", title="",
                actionable_rule="完全不同的另一条准则",
                date_str="2026-12-25", idem_key="pbcreate-test-1",
            )
            self.assertFalse(res_conflict["ok"])
            self.assertEqual(res_conflict.get("_http_status"), 409)
            md_path = out_dir / "playbook" / "relationship.md"
            self.assertTrue(md_path.exists())
            self.assertIn("伴侣烦躁时先共情30秒再讨论解决办法", md_path.read_text(encoding="utf-8"))

    def test_19_mark_driven_scenes_and_piggybacked_scene_cards(self):
        """v1.1.8: Promoted activity marks vs background tags, scene candidate selection, piggybacked scene_cards & server enrichment."""
        import molo_review_api as api_mod

        # 1. Background / all-day / excluded / quick-pin marks MUST NOT slice timeline; activity range marks MUST
        t0 = 1798182000000  # 2026-12-25 15:00 +08:00
        self.assertTrue(api_mod.is_promoted_scene_mark({
            "mark_id": "m1", "start_ms": t0, "end_ms": t0 + 3600_000,
            "tag": "meeting", "exclude_from_review": 0,
        }))
        self.assertTrue(api_mod.is_promoted_scene_mark({
            "mark_id": "m2", "start_ms": t0, "end_ms": t0 + 2700_000,
            "tag": "custom:客户评审", "exclude_from_review": 0,
        }))
        self.assertFalse(api_mod.is_promoted_scene_mark({
            "mark_id": "m3", "start_ms": t0, "end_ms": t0 + 3600_000,
            "tag": "business_trip", "exclude_from_review": 0,
        }))
        self.assertFalse(api_mod.is_promoted_scene_mark({
            "mark_id": "m4", "start_ms": t0, "end_ms": t0 + 3600_000,
            "tag": "vacation", "exclude_from_review": 0,
        }))
        self.assertFalse(api_mod.is_promoted_scene_mark({
            "mark_id": "m5", "start_ms": t0, "end_ms": t0 + 3600_000,
            "tag": "overtime", "exclude_from_review": 0,
        }))
        self.assertFalse(api_mod.is_promoted_scene_mark({
            "mark_id": "m6", "start_ms": t0, "end_ms": None,
            "tag": "meeting", "exclude_from_review": 0,
        }))
        self.assertFalse(api_mod.is_promoted_scene_mark({
            "mark_id": "m7", "start_ms": t0, "end_ms": t0 + 23 * 3600_000,
            "tag": "meeting", "exclude_from_review": 0,
        }))
        self.assertFalse(api_mod.is_promoted_scene_mark({
            "mark_id": "m8", "start_ms": t0, "end_ms": t0 + 3600_000,
            "tag": "meeting", "exclude_from_review": 1,
        }))
        self.assertEqual(api_mod.mark_tag_scene_label("custom:项目复盘"), "项目复盘")

        # 2. Candidate selection prioritizes marked scenes (with speech) + high-dialogue scenes, skips silent workout/sleep
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_dir = root / "state"
            out_dir = root / "output"
            cfg = {
                "timezone": "Asia/Shanghai",
                "timezone_offset_hours": 8,
                "llm": {"allow_paid_api_fallback": False},
                "paths": {"icloud_mirror_dir": ""},
                "reminders": {"apple_due_time": "07:30"},
                "classification": {"voice_overrides": {"enabled": False}},
            }
            store = MoloStateStore(state_dir)
            mk = store.upsert_context_mark(
                mark_id="mk-meet-1", date_str="2026-12-25",
                start_ms=t0, end_ms=t0 + 5400_000, tag="meeting", location="会议室",
                title="核心模块稳定性评审会", note="重点客户汇报", exclude_from_review=False, source="ios",
            )
            mk_gym = store.upsert_context_mark(
                mark_id="mk-gym-1", date_str="2026-12-25",
                start_ms=t0 + 7200_000, end_ms=t0 + 9900_000, tag="workout", location="健身房",
                title="力量训练", note="", exclude_from_review=False, source="ios",
            )
            utts = [
                {"source_key": "u1", "start_ms": t0 + 60_000, "end_ms": t0 + 70_000, "who": "me", "text": "这个批次接口超时异常我们做了全链路日志分析，先看指标对比。", "time_str": "15:01", "content_hash": "h1", "category": "work", "bucket": "work"},
                {"source_key": "u2", "start_ms": t0 + 180_000, "end_ms": t0 + 190_000, "who": "other", "text": "客户最关心的是什么时候能给出复测结论和预防措施。", "time_str": "15:03", "content_hash": "h2", "category": "work", "bucket": "work"},
            ]
            # Add a non-marked office scene with 6 utterances
            t_office = t0 - 3600_000
            for idx in range(6):
                utts.append({
                    "source_key": f"uo{idx}", "start_ms": t_office + idx * 60_000, "end_ms": t_office + idx * 60_000 + 10_000,
                    "who": "me" if idx % 2 == 0 else "other",
                    "text": f"办公室里对齐实验进度和排期细节，确认第 {idx + 1} 项验证材料准备完毕。",
                    "time_str": f"14:0{idx}", "content_hash": f"ho{idx}", "category": "work", "bucket": "work",
                })
            day_data = {
                "date": "2026-12-25",
                "scenes": [
                    {"a": t_office, "b": t_office + 1800_000, "scene": "办公室", "place": "办公室", "v5": {"stress": 55}},
                    {"a": t0, "b": t0 + 5400_000, "scene": "开会 / 评审", "place": "会议室", "mark_id": mk["mark_id"], "mark_tag": "meeting", "mark_title": mk["title"], "mark_note": mk["note"], "v5": {"stress": 72}},
                    {"a": mk_gym["start_ms"], "b": mk_gym["end_ms"], "scene": "健身 / 运动", "place": "健身房", "mark_id": mk_gym["mark_id"], "mark_tag": "workout", "mark_title": "力量训练"},
                ],
            }
            cands = re_mod.select_stage_scene_candidates(day_data, [mk, mk_gym], utts, max_cards=6)
            self.assertEqual(len(cands), 2)  # meeting + office; silent workout excluded from AI speech summary
            self.assertEqual({c["mark_id"] for c in cands}, {"", mk["mark_id"]})

            # 3. Mock primary stage produces & atomically stores scene_cards in molo_state.db
            llm_res = molo_llm.run_primary_stage_codex(
                store=store, date_str="2026-12-25", stage="work_base",
                writable_utts=utts, work_supp_utts=[], context_utts=[], active_todos_hint=[],
                cfg=cfg, quota_day_key="2026-12-25", scene_candidates=cands, force_mock=True,
            )
            self.assertTrue(llm_res["ok"])
            self.assertEqual(len(llm_res["data"].get("scene_cards") or []), 2)

            commit = re_mod._commit_primary_stage_result(
                store, date_str="2026-12-25", stage="work_base",
                primary_data=llm_res["data"], primary_hash="ph1", input_fingerprint="fp1",
                writable_utts=utts, work_supp_utts=[], all_day_utts=utts, deferred_unverified_utts=[],
                tail_confidence="final", cfg=cfg, source_origin="mock", scene_candidates=cands,
            )
            self.assertTrue(commit["ok"])
            saved = store.list_scene_cards("2026-12-25")
            self.assertEqual(len(saved), 2)
            meet_card = next(c for c in saved if c["mark_id"] == mk["mark_id"])
            self.assertEqual(meet_card["title"], "核心模块稳定性评审会")
            self.assertTrue(bool(meet_card["good"]))
            self.assertTrue(bool(meet_card["improve"]))

            # Deleting mark also cleans up its scene_card
            self.assertTrue(store.delete_context_mark(mk["mark_id"]))
            remaining = store.list_scene_cards("2026-12-25")
            self.assertEqual(len(remaining), 1)
            self.assertEqual(remaining[0]["mark_id"], "")

            # 4. High mark count (30 marks) MUST stay within single_pass_max_bytes in backfill (Codex regression)
            many_marks = [
                {"mark_id": f"m-{i}", "start_ms": t0 + i * 180_000, "end_ms": t0 + (i + 1) * 180_000,
                 "tag": "meeting", "title": f"会议{i}", "note": "", "exclude_from_review": 0}
                for i in range(30)
            ]
            many_utts = [
                {"source_key": f"mu-{i}-{j}", "start_ms": t0 + i * 180_000 + j * 30_000,
                 "end_ms": t0 + i * 180_000 + j * 30_000 + 5_000, "who": "me", "text": "讨论详情" * 300}
                for i in range(30) for j in range(2)
            ]
            cands_many = re_mod.select_stage_scene_candidates({}, many_marks, many_utts, max_cards=8)
            self.assertLessEqual(len(cands_many), 16)
            bf = molo_llm.run_scene_cards_backfill_codex(
                store=store, date_str="2026-12-25", candidates=cands_many,
                scene_transcripts={c["scene_id"]: "长对话" * 2000 for c in cands_many},
                cfg=cfg, quota_day_key="2026-12-25",
                runner_fn=lambda *a: (0, '{"scene_cards":[]}', ""),
            )
            self.assertTrue(bf["ok"], bf)


class SceneCardRegressionTests(unittest.TestCase):
    date = "2026-12-16"
    t = to_ms(2026, 12, 16, 10)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = MoloStateStore(self.root / "state")
        self.cfg = re_mod.load_json(Path(__file__).with_name("config.example.json"), {})
        self.cfg["paths"] = {"state_dir": str(self.store.state_dir), "icloud_mirror_dir": ""}
        self.cfg["llm"] = {"failover_to_gemini": True, "second_opinion": {"enabled": True}}
        self.mark = dict(mark_id="focus", date_str=self.date, start_ms=self.t, end_ms=self.t+600000,
                         tag="meeting", title="主题", note="", exclude_from_review=False)
        self.mk = self.store.upsert_context_mark(**self.mark)
        self.card = dict(mark_id="focus", a_ms=self.t, b_ms=self.t+600000, title="讨论", stage="work_base")

    def line(self, offset, text="这是一次关于产品进度与验收标准的讨论，需要确认下一步时间。", **kw):
        return dict(start_ms=self.t+offset, end_ms=self.t+offset+1000, text=text, **kw)

    def test_p2_1_p2_2_readonly_snapshot_revision_and_degraded(self):
        import molo_review_api as api
        with mock.patch.object(api, "_resolve_paths_and_cfg", return_value=({}, self.store.state_dir, None)):
            with self.store.write_tx() as conn:
                card = dict(self.card, quote_text="原话", quote_who="甲", quote_t_ms=self.t)
                self.store.upsert_scene_cards_in_tx(conn, self.date, [card], ts=123)
            marks, cards, rev, degraded = asyncio.run(api.read_day_scene_extras_async(self.date))
            self.assertFalse(degraded)
            self.assertEqual((marks[0]["mark_id"], cards[0]["quote_who"]), ("focus", "甲"))
            with self.store.write_tx() as conn:
                self.store.upsert_scene_cards_in_tx(conn, self.date, [dict(card, quote_who="乙")], ts=123)
            self.assertNotEqual(api.read_day_scene_extras(self.date)[2], rev)
            with mock.patch.object(api, "_MAX_READ_INFLIGHT", 0):
                self.assertEqual(asyncio.run(api.read_day_scene_extras_async(self.date)), ([], [], "", True))
            with self.store.write_tx() as conn:
                conn.execute("drop table scene_cards")
            marks, cards, _, degraded = api.read_day_scene_extras(self.date)
            self.assertEqual((len(marks), cards, degraded), (1, [], False))
            self.assertEqual(self.store.db_path.exists(), True)
            with self.store.read_tx() as conn:
                self.assertIsNone(conn.execute("select name from sqlite_master where name='scene_cards'").fetchone())

    def load_server(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("scene_server", Path(SERVER_DIR) / "molo_server.py")
        srv = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = srv
        self.addCleanup(sys.modules.pop, spec.name)
        with mock.patch.dict(os.environ, MOLO_HOME=str(self.root), MOLO_DATA=str(self.root / "data")):
            spec.loader.exec_module(srv)
        self.addCleanup(srv.db.close)
        return srv

    def test_p0_1_p1_1_p1_3_extras_roles_boundaries_matching_and_feedback(self):
        import molo_review_api as api
        srv = self.load_server()
        t = self.t
        for role, device, allowed in [("master", None, True), ("admin", None, True), ("capture", "bound", True),
                                      ("capture", None, False), ("readonly_agent", "bound", False), (None, None, False)]:
            req = dict(principal_role=role, principal_bound_device=device)
            with mock.patch.object(api, "_resolve_paths_and_cfg", return_value=({}, self.store.state_dir, None)):
                extras = asyncio.run(srv._molo_day_extras_async(self.date, req))
            self.assertEqual(bool(extras[0]), allowed)
            if not allowed:
                self.assertEqual(extras, ([], [], "", False))
        scene = dict(a=t, b=t+600000, mark_id="focus", source="mark", scene="开会", place=None)
        plain = dict(self.card, mark_id="")
        self.assertIsNone(srv._match_scene_card(scene, [plain, dict(self.card, a_ms=t+600000, b_ms=t+700000)]))
        self.assertIsNone(srv._match_scene_card(dict(scene, mark_id="", b=t+100000), [plain, self.card]))
        self.assertEqual(srv._match_scene_card(scene, [self.card]), self.card)
        for offset in (-1000, 0, 599000, 600000):
            srv.db.execute("insert into utt(device,start_ms,end_ms,text) values(?,?,?,?)",
                           ("test", t+offset, t+offset+3000, "内容"))
        srv.db.commit()
        scenes = srv.scenes_of(self.date, promoted_marks=[self.mk])
        self.assertEqual([(s["a"], s["b"]) for s in scenes if s.get("mark_id")], [(t, t+600000)])
        self.assertTrue(all(s["b"] <= n["a"] for s, n in zip(scenes, scenes[1:])))
        self.assertEqual([len(srv.scene_lines(s)) for s in scenes], [1, 2, 1])
        class Request(dict):
            query = {"date": self.date, "a": str(t)}
            app = {}
            async def json(inner):
                return {"date": self.date, "a": t, "fix": "用户修正"}
        req = Request(principal_role="master")
        self.store.upsert_scene_cards(self.date, [dict(self.card, quote_text="内容", quote_t_ms=t)])
        with mock.patch.object(api, "_resolve_paths_and_cfg", return_value=({}, self.store.state_dir, None)), \
             mock.patch.object(srv, "kick_think"), mock.patch.object(srv, "get_ingest") as ingest:
            ingest.return_value.day_queue_rev.return_value = "stable"
            with mock.patch.object(req, "json", return_value={"date": self.date, "a": t, "mark_id": "gone", "fix": "错误"}):
                self.assertEqual(asyncio.run(srv.post_feedback(req)).status, 409)
            self.assertEqual(asyncio.run(srv.post_feedback(req)).status, 200)
            self.assertEqual(srv.db.execute("select count(*) from labels").fetchone()[0], 0)
            detail = json.loads(asyncio.run(srv.get_scene(req)).text)
            day = json.loads(asyncio.run(srv.get_day(req)).text)
            marked = next(s for s in day["scenes"] if s.get("mark_id"))
            self.assertEqual(marked["fb"]["fix"], "用户修正")
            self.assertEqual(marked["v5"], detail["v5"])
            self.assertNotEqual(marked["v5"]["quote"]["who"], "我")
            self.assertEqual([s["n"] for s in day["segments"]], [1, 1, 1, 1])
            req.query["rev"] = day["rev"]
            self.assertTrue(json.loads(asyncio.run(srv.get_day(req)).text)["same"])
            # 旧卡生成后才划私密区间，禁止把原摘要附到两侧公开片段。
            srv.db.execute("insert into labels(a_ms,b_ms,scene,private) values(?,?,?,?)",
                           (t+200000, t+300000, "私密", 1))
            srv.db.commit()
            split = json.loads(asyncio.run(srv.get_day(req)).text)["scenes"]
            self.assertEqual(len([s for s in split if s.get("mark_id")]), 2)
            self.assertFalse(any(s.get("ai") == "讨论" for s in split))
            srv.db.execute("insert into labels(a_ms,b_ms,scene,private) values(?,?,?,?)",
                           (t+100000, t+400000, "外层公开标签", 0))
            srv.db.commit()
            spans = srv.scenes_of(self.date)
            self.assertIn((t+200000, t+300000), [(s["a"], s["b"]) for s in spans if s["private"]])
            with mock.patch.object(api, "_MAX_READ_INFLIGHT", 0):
                degraded = json.loads(asyncio.run(srv.get_day(req)).text)
                self.assertNotEqual(degraded["rev"], day["rev"])
                self.assertFalse(degraded.get("same"))
                self.assertEqual(asyncio.run(srv.post_feedback(req)).status, 503)

    def test_private_overrides_mark_and_public_label_in_export_and_ai(self):
        srv, t = self.load_server(), self.t
        srv.db.executemany("insert into labels(a_ms,b_ms,scene,private) values(?,?,?,?)", [
            (t-30000, t+700000, "历史", 0), (t+200000, t+300000, "", 1)])
        srv.db.executemany("insert into utt(device,start_ms,end_ms,text) values('test',?,?,?)", [
            (t+1000, t+2000, "公开"), (t+199000, t+201000, "跨界"), (t+210000, t+220000, "私密")])
        srv.db.commit()
        scenes = srv.scenes_of(self.date, promoted_marks=[self.mk])
        with self.subTest("priority"):
            self.assertEqual([(s["a"]-t, s["b"]-t, s["source"], s["private"]) for s in scenes], [
                (-30000, 0, "label", False), (0, 200000, "mark", False),
                (200000, 300000, "label", True), (300000, 600000, "mark", False),
                (600000, 700000, "label", False)])
        with self.subTest("export"):
            labs = json.loads(asyncio.run(srv.get_export({})).text)["labels"]
            self.assertEqual([u["text"] for u in labs[0]["data"]["lines"]], ["公开"])
        with self.subTest("ai"):
            self.assertEqual([r[3] for p in srv.scene_plan(self.date) if not p["s"]["private"]
                              for r in p["rows"]], ["公开"])
        with self.subTest("old cache"):
            srv.db.execute("insert into scene_sum(day,a_ms,b_ms,body) values(?,?,?,?)",
                           (self.date, t-30000, t+700000, '{"title":"过期摘要"}'))
            self.assertIsNone(srv.scene_plan(self.date)[0]["cache"])
        with self.subTest("legacy card"):
            srv.db.execute("insert into cards(day,a_ms,b_ms,title,state) values(?,?,?,?,?)",
                           (self.date, t-30000, t+700000, "过期卡片", "saved"))
            class Request(dict):
                query = {"date": self.date, "a": str(t-30000)}
                app = {}
            req = Request()
            with mock.patch.object(srv, "kick_think"), mock.patch.object(srv, "get_ingest"):
                self.assertEqual(json.loads(asyncio.run(srv.get_scene(req)).text)["cards"], [])
                self.assertEqual(json.loads(asyncio.run(srv.get_day(req)).text)["scenes"][0]["cards"], 0)

    def test_nested_mark_blocks_old_cards_but_preserves_valid_fragments(self):
        srv, t = self.load_server(), self.t
        inner = dict(self.mk, mark_id="inner", start_ms=t+360000, end_ms=t+480000)
        scenes = srv.scenes_of(self.date, promoted_marks=[self.mk, inner])
        split = dict(self.card, spans=[[t, t+360000], [t+480000, t+600000]])
        self.assertEqual(srv._public_scene_cards(scenes, [self.card, split]), [split])
        ordinary = [dict(s, mark_id="", source="label") if s.get("mark_id") == "focus" else s
                    for s in scenes]
        self.assertEqual(srv._public_scene_cards(ordinary, [dict(self.card, mark_id="")]), [])

    def test_cross_midnight_private_line_invalidates_day(self):
        srv = self.load_server()
        _, b = srv.day_bounds(self.date)
        srv.db.execute("insert into utt(device,start_ms,end_ms,text) values('test',?,?,?)",
                       (b-1000, b+3000, "跨午夜"))
        class Request(dict):
            query = {"date": self.date}
            app = {}
        req = Request()
        with mock.patch.object(srv, "kick_think"), mock.patch.object(srv, "get_ingest") as ingest:
            ingest.return_value.day_queue_rev.return_value = "stable"
            req.query["rev"] = json.loads(asyncio.run(srv.get_day(req)).text)["rev"]
            srv.db.execute("insert into labels(a_ms,b_ms,private) values(?,?,1)", (b, b+5000))
            day = json.loads(asyncio.run(srv.get_day(req)).text)
            self.assertFalse(day.get("same"))
            line, = re_mod.normalize_day_utterances(self.date, day, [], [], self.cfg)
            self.assertFalse(re_mod._reviewable(line))

    def test_queued_summary_rechecks_privacy(self):
        srv, t = self.load_server(), self.t
        for i in range(4):
            a = t + i*600000
            srv.db.execute("insert into labels(a_ms,b_ms,scene) values(?,?,?)", (a, a+600000, str(i)))
            srv.db.executemany("insert into utt(device,start_ms,end_ms,text) values('test',?,?,?)",
                               [(a+j, a+j+100, "第四段私密文字"*3 if i == 3 else "公开文字"*4)
                                for j in (0, 1000, 2000)])
        srv.db.commit()
        sent = []
        async def chat(system, prompt, **kw):
            sent.append(prompt)
            if len(sent) == 3:
                srv.db.execute("insert into labels(a_ms,b_ms,private) values(?,?,1)", (a, a+600000))
                srv.db.commit()
            await asyncio.sleep(0)
            return '{"title":"摘要"}'
        with mock.patch.object(srv, "llm_key", return_value=True), mock.patch.object(srv, "LLM_PROVIDER", "claude-cli"), \
             mock.patch.object(srv, "claude_cli_chat", chat):
            asyncio.run(srv.write_summaries({"http": None}, self.date))
        self.assertEqual(len(sent), 3)
        self.assertNotIn("第四段私密文字", "".join(sent))

    def test_backfill_ignores_stale_and_fully_private_mark_metadata(self):
        t = self.t
        self.store.upsert_context_mark(**{**self.mark, "mark_id": "secret", "start_ms": t+700000,
                                          "end_ms": t+800000, "note": "私密备注"})
        day = {"segments": [{"lines": [self.line(1000), self.line(5000)]}], "scenes": [
            {"a": t, "b": t+600000, "mark_id": "focus", "mark_title": "过时标题", "mark_note": "已删备注"},
            {"a": t+700000, "b": t+800000, "private": True}]}
        seen = []
        def runner(cmd, prompt, *args):
            seen.append(prompt)
            return 0, '{"scene_cards":[]}', ""
        re_mod.backfill_scene_cards_for_day(store=self.store, date_str=self.date, cfg=self.cfg,
                                             day_data=day, track_points=[], llm_runner_fn=runner)
        self.assertIn("主题", seen[0])
        self.assertNotRegex(seen[0], "私密备注|过时标题|已删备注")

    def test_partial_correction_keeps_unaffected_scene_and_rechecks_private(self):
        t = self.t
        self.store.upsert_context_mark(**{**self.mark, "mark_id": "other", "start_ms": t+700000,
                                          "end_ms": t+900000})
        day = {"segments": [{"lines": [self.line(i) for i in (1000, 5000, 701000, 705000)]}]}
        private = dict(day, scenes=[dict(a=t, b=t+600000, private=True)])
        params = dict(store=self.store, date_str=self.date, cfg=self.cfg, track_points=[], rules=[],
                      output_dir=self.root / "out", work_cutoff_ms=t+3600000, dry_run=True, force_mock_llm=True)
        re_mod.run_stage_pipeline(**params, stage="work_base", day_data=day)
        self.assertEqual(len(self.store.list_scene_cards(self.date)), 2)
        with self.subTest("privacy changed during recheck"):
            result = re_mod.run_stage_pipeline(**params, stage="correction_delta", day_data=private,
                                               recheck_day_fn=lambda: day)
            self.assertEqual(result["status"], "superseded")
        with self.subTest("only affected card removed"):
            re_mod.run_stage_pipeline(**params, stage="correction_delta", day_data=private)
            self.assertEqual([c["mark_id"] for c in self.store.list_scene_cards(self.date)], ["other"])

    def test_edit_in_gap_does_not_delete_split_card(self):
        t = self.t
        def sync(text):
            day = {"segments": [{"lines": [self.line(250000, text)]}]}
            utts = re_mod.normalize_day_utterances(self.date, day, [], [], self.cfg)
            re_mod.sync_utterance_ledger(self.store, self.date, utts)
        sync("原文")
        self.store.upsert_scene_cards(self.date, [dict(self.card, spans=[[t, t+200000], [t+300000, t+600000]])])
        sync("改文")
        self.assertEqual(len(self.store.list_scene_cards(self.date)), 1)
        self.store.upsert_context_mark(**{**self.mark, "mark_id": "skip", "exclude_from_review": True,
                                          "start_ms": t+220000, "end_ms": t+280000})
        self.assertEqual(len(self.store.list_scene_cards(self.date)), 1)
        self.store.upsert_context_mark(**{**self.mark, "mark_id": "skip", "exclude_from_review": True,
                                          "start_ms": t+180000, "end_ms": t+280000})
        self.assertEqual(self.store.list_scene_cards(self.date), [])

    def test_delayed_gemini_does_not_send_deleted_or_newly_private_sources(self):
        day = {"date": self.date, "segments": [{"lines": [self.line(1000, "后来设为私密")]}], "scenes": []}
        params = dict(store=self.store, date_str=self.date, cfg=self.cfg, track_points=[], rules=[],
                      output_dir=self.root / "out", work_cutoff_ms=self.t+3600000, dry_run=True,
                      force_mock_llm=True, run_second_opinion=False, day_data=day)
        re_mod.run_stage_pipeline(**params, stage="work_base")
        prompts = []
        def runner(cmd, prompt, *args):
            prompts.append(prompt)
            return 0, '{"blind_spots":[],"better_phrasings":[],"long_term_takeaway":"建议"}', ""
        def tick():
            ar_mod.evaluate_and_run(self.cfg, self.store.state_dir, self.root / "out",
                now_dt=dt.datetime(2026, 12, 16, 12, tzinfo=TZ8), llm_runner_fn=runner,
                fetcher=lambda cfg, url: day if url.startswith("/v1/day") else {"status": {"asr_ok": True}},
                bark_fn=lambda *args, **kw: {"ok": True})
        day["scenes"] = [dict(a=self.t, b=self.t+600000, private=True)]
        with self.subTest("pending primary"):
            tick()
            self.assertEqual(prompts, [])
        prompts.clear()
        re_mod.run_stage_pipeline(**params, stage="correction_delta")
        with self.subTest("deletion with empty coverage"):
            tick()
            self.assertEqual(prompts, [])
        # 修订历史只留本地。新一轮来源可见时，允许复核当前摘要及原话。
        with self.store.write_tx() as conn:
            conn.execute("update stage_runs set primary_json=? where stage='correction_delta'",
                         (json.dumps({"revisions": [{"headline": "旧版私密结论"}]}),))
        day["segments"][0]["lines"].append(self.line(700000, "公开修订原文"))
        re_mod.run_stage_pipeline(**params, stage="correction_delta")
        tick()
        self.assertEqual(len(prompts), 1)
        self.assertIn("公开修订原文", prompts[0])
        self.assertNotRegex(prompts[0], "旧版私密结论|后来设为私密")

    def test_optional_cards_do_not_force_extra_model_calls(self):
        self.cfg["llm"]["single_pass_max_bytes"] = 12000
        candidates = [dict(self.card, scene_id=f"s{i}", mark_title="议"*120, mark_note="要"*80)
                      for i in range(16)]
        calls = []
        def runner(cmd, prompt, stdin, *args):
            calls.append(prompt)
            return 0, '{"events":[],"todos":[],"headline":"总结","highlights":[],"growth_insights":[],"scene_cards":[{"scene_id":"s15","title":"未发送"}]}', ""
        res = molo_llm.run_primary_stage_codex(
            store=self.store, date_str=self.date, stage="work_base", cfg=self.cfg, quota_day_key=self.date,
            writable_utts=[self.line(1000, "原文"*900, source_key="u1")], work_supp_utts=[], context_utts=[],
            active_todos_hint=[], scene_candidates=candidates, runner_fn=runner)
        self.assertTrue(res["ok"], res)
        self.assertEqual(len(calls), 1)
        self.assertLessEqual(len(calls[0].encode()), 12000)
        self.assertIn("原文"*900, calls[0])
        self.assertIn('scene_id="s0"', calls[0])
        self.assertNotIn('scene_id="s15"', calls[0])
        self.assertFalse(res["data"].get("scene_cards"))

    def test_map_batch_fits_small_primary_budget(self):
        self.cfg["llm"]["single_pass_max_bytes"] = 12000
        def runner(cmd, prompt, *args):
            return 0, '{"events":[],"todos":[],"headline":"总结","highlights":[],"growth_insights":[]}', ""
        params = dict(
            store=self.store, date_str=self.date, stage="work_base", cfg=self.cfg, quota_day_key=self.date,
            writable_utts=[self.line(1000, "转写"*3000, source_key="u1")], work_supp_utts=[], context_utts=[],
            active_todos_hint=[], scene_candidates=[dict(self.card, scene_id="s1")], runner_fn=runner)
        res = molo_llm.run_primary_stage_codex(**params)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["data"]["_covered_source_ranges"][-1][-1], 6000)
        before = self.store.get_quota_snapshot("codex", self.date)
        self.assertTrue(molo_llm.run_primary_stage_codex(**params)["ok"])
        self.assertEqual(self.store.get_quota_snapshot("codex", self.date), before)

    def test_gemini_compression_obeys_argument_limit(self):
        self.cfg["llm"]["second_opinion"]["max_prompt_bytes"] = 20000
        sizes = []
        def runner(cmd, *args):
            sizes.append(len(cmd[-1].encode()))
            return 0, '{"events":[],"todos":[],"blind_spots":[],"long_term_takeaway":"总结"}', ""
        result = molo_llm.run_second_opinion_gemini(
            store=self.store, date_str=self.date, stage="work_base", cfg=self.cfg, quota_day_key=self.date,
            primary_summary={}, primary_hash="p", dialogue_digest="长对话"*4000, runner_fn=runner)
        self.assertEqual(result["status"], "done")
        self.assertLessEqual(max(sizes), 20000)

    def test_small_explicit_limits_are_not_raised_for_primary_or_failover(self):
        self.cfg["llm"]["single_pass_max_bytes"] = 8000
        self.cfg["llm"]["second_opinion"]["max_prompt_bytes"] = 8000
        for gemini in (False, True):
            with self.subTest(gemini=gemini):
                if gemini:
                    self.store.update_provider_health("codex", auth_broken=1)
                sizes = []
                def runner(cmd, prompt, stdin, *args):
                    sizes.append(len((prompt if stdin else cmd[-1]).encode()))
                    return 0, '{"events":[],"todos":[],"headline":"小结","highlights":[],"growth_insights":[]}', ""
                result = molo_llm.run_primary_stage_codex(
                    store=self.store, date_str=self.date, stage="work_base", cfg=self.cfg, quota_day_key=self.date,
                    writable_utts=[self.line(1000, "讨论"*950, source_key="u")], work_supp_utts=[], context_utts=[],
                    active_todos_hint=[], scene_candidates=[dict(self.card, scene_id="s1")], runner_fn=runner)
                self.assertTrue(result["ok"], result)
                self.assertLessEqual(max(sizes), 8000)

    def test_gemini_oversized_header_fails_without_billing(self):
        self.cfg["llm"]["second_opinion"]["max_prompt_bytes"] = 3000
        result = molo_llm.run_second_opinion_gemini(
            store=self.store, date_str=self.date, stage="work_base", cfg=self.cfg, quota_day_key=self.date,
            primary_summary={}, primary_hash="p", dialogue_digest="原文", user_context_prefix="背景"*700,
            runner_fn=lambda *args: (0, '{"events":[],"todos":[]}', ""))
        self.assertEqual(result["status"], "failed_permanent")
        self.assertEqual(self.store.get_quota_snapshot("gemini", self.date)["physical_attempted"], 0)

    def test_primary_auth_expiry_and_gemini_relogin(self):
        self.store.update_provider_health("gemini", auth_broken=1)
        with mock.patch.object(molo_llm, "verify_subscription_auth", return_value=(True, "")), \
             mock.patch.object(molo_llm.subprocess, "Popen") as popen:
            popen.return_value.pid = os.getpid()
            popen.return_value.returncode = 0
            def respond(**kw):
                if kw.get("input"):
                    popen.return_value.returncode = 1
                    return "", "401 unauthorized"
                popen.return_value.returncode = 0
                return '{"headline":"小结","highlights":[],"growth_insights":[],"todos":[]}', ""
            popen.return_value.communicate.side_effect = respond
            res = molo_llm.run_primary_stage_codex(
                store=self.store, date_str=self.date, stage="work_base", cfg=self.cfg, quota_day_key=self.date,
                writable_utts=[self.line(1000, source_key="u1")], work_supp_utts=[], context_utts=[],
                active_todos_hint=[], scene_candidates=[dict(self.card, scene_id="s1")])
        self.assertEqual(res.get("_actual_provider"), "gemini_failover", res)
        self.assertEqual(self.store.get_provider_health("gemini")["auth_broken"], 0)

    def test_p0_2_mark_holes_and_readonly_partition(self):
        t = self.t
        private = {"a": t+200000, "b": t+300000, "private": True}
        lines = [self.line(i) for i in (10000, 199500, 210000, 320000, 400000)]
        fragments = [{"a": t, "b": t+200000, "mark_id": "focus"}, private,
                     {"a": t+390000, "b": t+600000, "mark_id": "focus"}]
        picks = re_mod.select_stage_scene_candidates({"scenes": fragments}, [self.mk], lines)
        self.assertEqual([(c["mark_id"], c["utt_count"]) for c in picks], [("focus", 2)])
        self.assertEqual(picks[0]["spans"], [(t, t+200000), (t+390000, t+600000)])
        # readonly_agent 普通场景覆盖整个区间，不能把活动内部或私密段算进前后两段。
        ordinary = {"a": t-100000, "b": t+720000}
        lines += [self.line(i*10000) for i in [*range(-6, 0), *range(60, 66)]]
        picks = re_mod.select_stage_scene_candidates({"scenes": [ordinary, private]}, [self.mk], lines)
        self.assertEqual([(c["mark_id"], c["utt_count"]) for c in picks], [("", 6), ("focus", 3), ("", 6)])
        self.assertEqual(picks[1]["spans"], [(t, t+200000), (t+300000, t+600000)])

    def test_p0_3_backfill_only_sends_clean_spans(self):
        t = self.t
        lines = [self.line(1000), self.line(480000), self.line(2000, "隐藏", hide=True),
                 self.line(3000, "初稿", draft=True), self.line(199500, "跨界"),
                 self.line(210000, "私密"), self.line(360000, "空洞")]
        day = {"segments": [{"lines": lines}], "scenes": [
            {"a": t, "b": t+200000, "mark_id": "focus"},
            {"a": t+200000, "b": t+300000, "private": True},
            {"a": t+400000, "b": t+600000, "mark_id": "focus"}]}
        prompts = []
        def runner(cmd, prompt, *args):
            prompts.append(prompt)
            return 0, '{"scene_cards":[{"scene_id":"s1","title":"验收","quote":"空洞"}]}', ""
        result = re_mod.backfill_scene_cards_for_day(store=self.store, date_str=self.date, cfg=self.cfg,
                                                     day_data=day, track_points=[], llm_runner_fn=runner)
        self.assertEqual(result["written"], 1)
        self.assertEqual(prompts[0].count("产品进度"), 2)
        for phrase in ("隐藏", "初稿", "跨界", "私密", "空洞"):
            self.assertNotIn(phrase, prompts[0])
        self.assertEqual(self.store.list_scene_cards(self.date)[0]["quote_text"], "")

    def test_p0_3_mock_file_and_dry_run_keep_formal_db_readonly(self):
        self.store.upsert_context_mark(**{**self.mark, "mark_id": "skip", "start_ms": self.t+60000,
                                          "exclude_from_review": True})
        cfg = self.root / "cfg.json"
        cfg.write_text(json.dumps(self.cfg))
        data = self.root / "fixture.json"
        day = {"segments": [{"lines": [self.line(i) for i in (1000, 2000, 90000)]}]}
        data.write_text(json.dumps({"date": self.date, "day": day}))
        before = self.store.db_path.read_bytes()
        with mock.patch.object(re_mod, "fetch_yuyin_json", side_effect=AssertionError("live fetch")), \
             mock.patch.object(molo_llm.subprocess, "Popen", side_effect=AssertionError("live CLI")), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(re_mod.main(["--backfill-scene-cards", "--config", str(cfg),
                                          "--mock-file", str(data), "--dry-run"]), 0)
        self.assertEqual(before, self.store.db_path.read_bytes())
        self.assertEqual(self.store.list_scene_cards(self.date), [])
        cards = MoloStateStore(self.store.state_dir / "dry_run").list_scene_cards(self.date)
        self.assertEqual([(c["mark_id"], c["gist"]) for c in cards], [("focus", "补全该时段 2 句对话摘要（mock）。")])

    def test_p1_2_stale_mark_and_empty_or_deleted_stage(self):
        put = lambda: self.store.upsert_scene_cards(self.date, [self.card])
        self.assertEqual(put(), 1)
        self.store.upsert_context_mark(**{**self.mark, "start_ms": self.t+10000})
        self.assertEqual(self.store.list_scene_cards(self.date), [])
        self.assertEqual(put(), 0)  # 编辑后旧快照仍有交集
        self.store.delete_context_mark("focus")
        self.assertEqual(put(), 0)
        self.store.upsert_context_mark(**self.mark)
        self.assertEqual(put(), 1)
        params = dict(store=self.store, date_str=self.date, cfg=self.cfg, track_points=[], rules=[],
                      output_dir=self.root / "out", work_cutoff_ms=self.t+3600000, dry_run=True, force_mock_llm=True)
        result = re_mod.run_stage_pipeline(**params, stage="work_base", day_data={})
        self.assertEqual(result["status"], "empty")
        self.assertEqual(self.store.list_scene_cards(self.date), [])
        lines = [self.line(1000), self.line(5000)]
        result = re_mod.run_stage_pipeline(**params, stage="work_base", day_data={"segments": [{"lines": lines}]})
        self.assertEqual(result["status"], "done")
        self.assertEqual(len(self.store.list_scene_cards(self.date)), 1)
        result = re_mod.run_stage_pipeline(**params, stage="correction_delta", day_data={})
        self.assertEqual(result["deleted_sources"], 2)
        self.assertEqual(self.store.list_scene_cards(self.date), [])

    def test_primary_private_filter_and_unverified_quotes_never_reach_day_results(self):
        lines = [self.line(1000), self.line(5000), self.line(100000, "私密原话"), self.line(99999, "跨界原话")]
        day = {"segments": [{"lines": lines}], "scenes": [{"a": self.t+100000, "b": self.t+130000, "private": True}]}
        with self.store.write_tx() as conn:
            conn.executemany("insert into todos(todo_id,date,stage,source_key,source_time_ms,title,due_date) "
                             "values(?,?,'work_base',?,?,?,?)", [
                (str(i), self.date, f"default:{self.t+i}:{self.t+i+1000}", self.t+i, title, self.date)
                for i, title in [(1000, "公开待办"), (99999, "跨界待办"), (100000, "私密待办")]])
        seen = []
        def runner(cmd, prompt, *args):
            seen.append(prompt)
            return 0, json.dumps({"headline": "小结", "highlights": [], "growth_insights": [], "todos": [],
                                  "scene_cards": [{"scene_id": "s1", "title": "提议", "quote": "虚构内容"}]}), ""
        result = re_mod.run_stage_pipeline(
            store=self.store, date_str=self.date, stage="work_base", day_data=day, cfg=self.cfg, track_points=[],
            output_dir=self.root / "out", rules=[], work_cutoff_ms=self.t+3600000, dry_run=True, llm_runner_fn=runner)
        self.assertEqual(result["status"], "done")
        self.assertNotIn("私密原话", seen[0])
        self.assertNotIn("跨界原话", seen[0])
        self.assertIn("公开待办", seen[0])
        self.assertNotRegex(seen[0], "私密待办|跨界待办")
        self.assertEqual(self.store.list_scene_cards(self.date)[0]["quote_text"], "")
        with self.store.read_tx() as conn:
            raw = conn.execute("select primary_json from stage_runs where stage='work_base'").fetchone()[0]
        self.assertNotIn("虚构内容", raw)
        self.assertNotIn("虚构内容", json.dumps(result["primary"], ensure_ascii=False))

    def test_backfill_concurrent_edit_rejects_old_result(self):
        day = {"segments": [{"lines": [self.line(1000), self.line(5000)]}]}
        def runner(*args):
            self.store.upsert_context_mark(**{**self.mark, "end_ms": self.t+620000})
            return 0, '{"scene_cards":[{"scene_id":"s1","title":"过期"}]}', ""
        result = re_mod.backfill_scene_cards_for_day(store=self.store, date_str=self.date, cfg=self.cfg,
                                                     day_data=day, track_points=[], llm_runner_fn=runner)
        self.assertEqual(result["status"], "superseded")
        self.assertEqual(self.store.list_scene_cards(self.date), [])

    def test_backfill_recheck_and_empty_clear_stale_cards(self):
        day = {"segments": [{"lines": [self.line(1000), self.line(5000)]}]}
        hidden = copy.deepcopy(day)
        for line in hidden["segments"][0]["lines"]:
            line["hide"] = True
        args = dict(store=self.store, date_str=self.date, cfg=self.cfg, track_points=[], force_mock_llm=True)
        self.assertEqual(re_mod.backfill_scene_cards_for_day(**args, day_data=day)["written"], 1)
        self.assertEqual(re_mod.backfill_scene_cards_for_day(**args, day_data=hidden)["written"], 0)
        self.assertEqual(self.store.list_scene_cards(self.date), [])
        result = re_mod.backfill_scene_cards_for_day(**args, day_data=day, recheck_day_fn=lambda: hidden)
        self.assertEqual(result["status"], "superseded")
        self.assertEqual(self.store.list_scene_cards(self.date), [])

    def test_mark_edit_and_short_fragment(self):
        self.store.upsert_scene_cards(self.date, [self.card])
        self.store.upsert_context_mark(**{**self.mark, "title": "新标题"})
        self.assertEqual(self.store.list_scene_cards(self.date), [])
        day = {"scenes": [{"a": self.t+45000, "b": self.t+300000, "source": "label", "private": True}]}
        self.assertEqual(re_mod.select_stage_scene_candidates(day, [self.mk], [self.line(1000), self.line(2000)]), [])

    def test_primary_concurrent_mark_edit_requeues_stage(self):
        def runner(*args):
            self.store.upsert_context_mark(**{**self.mark, "title": "新标题"})
            return 0, '{"headline":"旧","highlights":[],"growth_insights":[],"todos":[]}', ""
        result = re_mod.run_stage_pipeline(
            store=self.store, date_str=self.date, stage="work_base", day_data={"segments": [{"lines": [self.line(1000)]}]},
            cfg=self.cfg, track_points=[], output_dir=self.root / "out", rules=[], work_cutoff_ms=self.t+3600000,
            dry_run=True, llm_runner_fn=runner)
        self.assertEqual(result["status"], "superseded")
        with self.store.read_tx() as conn:
            self.assertEqual(conn.execute("select status from stage_runs").fetchone()[0], "superseded")
            self.assertEqual(conn.execute("select status from pending_stage_queue").fetchone()[0], "pending")

    def test_p2_5_exact_quote_source_and_real_speaker(self):
        t = self.t
        cand = dict(self.card, scene_id="s1", spans=[(t, t+200000), (t+400000, t+600000)])
        lines = [self.line(0, who="other"), self.line(10000, "已确认", who="me"), self.line(200000, "空洞"),
                 self.line(400000, "未知说话人"), self.line(599500, "跨到下一段"), self.line(-2000, "上一段")]
        def quote(text):
            row, = re_mod._build_scene_card_records(
                [{"scene_id": "s1", "title": "讨论", "quote": text, "quote_who": "我"}], [cand], lines,
                stage="work_base", source_origin="mock")
            return row["quote_text"], row["quote_t_ms"], row["quote_who"]
        for txt in ("空洞", "上一段", "跨到下一段", lines[0]["text"][:18]+"编造", "未出现"):
            self.assertEqual(quote(txt), ("", None, ""))
        self.assertEqual(quote("已确认"), ("已确认", t+10000, "我"))
        self.assertNotEqual(quote("产品进度")[2], "我")
        self.assertNotEqual(quote("未知说话人")[2], "我")

    def test_p2_3_exact_prompt_budget_and_mark_priority(self):
        for cap, gemini in [(12000, False), (20000, True), (58000, True)]:
            with self.subTest(cap=cap):
                store = MoloStateStore(self.root / str(cap))
                if gemini:
                    store.update_provider_health("codex", auth_broken=1)
                self.cfg["llm"].update(single_pass_max_bytes=cap, second_opinion={"max_prompt_bytes": cap})
                cands = [dict(self.card, scene_id=f"s{i}", mark_id="focus" if i == 39 else "",
                              mark_title="长标题🎙️"*60, mark_note="详情"*60) for i in range(40)]
                prompts = []
                def runner(cmd, prompt, stdin, *args):
                    prompts.append(prompt)
                    self.assertLessEqual(len((prompt if stdin else cmd[-1]).encode()), cap)
                    return 0, '{"scene_cards":[{"scene_id":"s38","title":"不应落库"}]}', ""
                res = molo_llm.run_scene_cards_backfill_codex(
                    store=store, date_str=self.date, cfg=self.cfg, quota_day_key=self.date, candidates=cands,
                    scene_transcripts={f"s{i}": f"原文{i}。" * 1000 for i in range(40) if i != 38},
                    user_context_prefix="背景" * 400, runner_fn=runner)
                self.assertTrue(res["ok"], res)
                ids = re.findall(r'scene_id="s(\d+)"', prompts[0])
                self.assertIn("39", ids)
                self.assertNotIn("38", ids)
                self.assertEqual(ids, re.findall(r'--- \[s(\d+)\]', prompts[0]))
                for sid in ids:
                    self.assertIn(f"原文{sid}。", prompts[0])
                self.assertEqual(res["cards"], [])

    def test_p2_4_auth_fallback_and_relogin(self):
        args = dict(store=self.store, date_str=self.date, cfg=self.cfg, quota_day_key=self.date,
                    candidates=[dict(self.card, scene_id="s1")], scene_transcripts={"s1": "转写"})
        health = lambda provider: self.store.get_provider_health(provider)["auth_broken"]
        with mock.patch.object(molo_llm, "verify_subscription_auth",
                               side_effect=[(False, "login"), (False, "login"), (False, "login"), (True, ""), (True, "")]), \
             mock.patch.object(molo_llm.subprocess, "Popen") as popen:
            popen.return_value.pid = os.getpid()
            popen.return_value.returncode = 0
            popen.return_value.communicate.return_value = ('{"scene_cards":[]}', "")
            self.assertFalse(molo_llm.run_scene_cards_backfill_codex(**args)["ok"])
            self.assertEqual((health("codex"), health("gemini")), (1, 1))
            self.assertEqual(molo_llm.run_scene_cards_backfill_codex(**args)["_provider"], "gemini_failover")
            self.assertEqual((health("codex"), health("gemini")), (1, 0))
            self.assertEqual(molo_llm.run_scene_cards_backfill_codex(**args)["_provider"], "codex-cli")
            self.assertEqual(health("codex"), 0)
        def expired(cmd, prompt, stdin, *args):
            return (1, "", "401 unauthorized") if stdin else (0, '{"scene_cards":[]}', "")
        res = molo_llm.run_scene_cards_backfill_codex(**args, runner_fn=expired, user_context_prefix="新输入")
        self.assertEqual(res.get("_provider"), "gemini_failover")
        self.assertEqual(health("codex"), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
