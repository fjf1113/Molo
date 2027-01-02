#!/usr/bin/env python3
"""v1.4.4「AI 眼里的你」每月一篇人物志全量回归测试（含 Codex 终审 P0/P1/P2 全路径覆盖）。"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent / "server"
for p in (str(HERE), str(SERVER_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

if "molo_server" not in sys.modules:
    _ISO_HOME = tempfile.mkdtemp(prefix="molo-mirror-test-")
    os.environ["MOLO_HOME"] = _ISO_HOME
    os.environ["MOLO_DATA"] = os.path.join(_ISO_HOME, "data")
    os.environ["YUYIN_DATA"] = os.path.join(_ISO_HOME, "data")

import molo_mirror
from molo_state import MoloStateStore


def _ms(date_str: str, hh: int, mm: int) -> int:
    tz = dt.timezone(dt.timedelta(hours=8))
    d = dt.date.fromisoformat(date_str)
    return int(dt.datetime(d.year, d.month, d.day, hh, mm, 0, tzinfo=tz).timestamp() * 1000)


class TestSelfMirrorV144(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="molo_mirror_reg_")
        self.root = Path(self.tmp.name)
        self.state_dir = self.root / "state"
        self.output_dir = self.root / "out"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.yuyin_db = self.root / "yuyin.db"
        self._init_yuyin_db(self.yuyin_db)
        self.store = MoloStateStore(self.state_dir)
        self.cfg = {
            "timezone_offset_hours": 8,
            "paths": {"yuyin_db": str(self.yuyin_db)},
            "llm": {
                "user_profile": "SHOULD_NEVER_BE_COPIED_AS_EVIDENCE",
                "allow_paid_api_fallback": False,
                "second_opinion": {"enabled": True},
                "quotas": {"codex_daily_logical_limit": 10, "gemini_daily_logical_limit": 10},
            },
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @staticmethod
    def _init_yuyin_db(db_path: Path) -> None:
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "create table if not exists labels("
            "id integer primary key autoincrement, a_ms integer, b_ms integer, private integer default 0)"
        )
        conn.commit()
        conn.close()

    def _seed_month(
        self,
        year: int,
        month: int,
        days: int,
        work_min_per_day: int,
        life_min_per_day: int,
        explicit_todos: int,
    ) -> None:
        with self.store.write_tx() as conn:
            for i in range(1, days + 1):
                d = f"{year:04d}-{month:02d}-{i:02d}"
                work_keys: list[str] = []
                ws = _ms(d, 10, 0)
                we = ws + work_min_per_day * 60_000
                t = ws
                idx = 0
                while t < we:
                    nxt = min(we, t + 300_000)
                    sk = f"w:{d}:{idx}"
                    work_keys.append(sk)
                    conn.execute(
                        "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                        "values(?,?,'d',?,?,'1','h','me','工作讨论',0,0,0,'work','work_base','active',1000)",
                        (d, sk, t, nxt),
                    )
                    t = nxt
                    idx += 1
                ls = _ms(d, 20, 0)
                le = ls + life_min_per_day * 60_000
                t = ls
                while t < le:
                    nxt = min(le, t + 300_000)
                    conn.execute(
                        "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                        "values(?,?,'d',?,?,'1','h','me','生活聊天',0,0,0,'life','evening_base','active',1000)",
                        (d, f"l:{d}:{idx}", t, nxt),
                    )
                    t = nxt
                    idx += 1
                conn.execute(
                    "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                    "values(?,?,?,?,?,?,?,?,1000)",
                    (
                        f"{d}:work_base",
                        d,
                        "work_base",
                        "done",
                        f"ph_{d}",
                        json.dumps({"headline": f"{d} 推进核心评审", "highlights": [f"{d} 对齐边界"]}, ensure_ascii=False),
                        json.dumps(work_keys),
                        json.dumps({k: "h" for k in work_keys}),
                    ),
                )
            for k in range(explicit_todos):
                d = f"{year:04d}-{month:02d}-{(k % days) + 1:02d}"
                conn.execute(
                    "insert into todos(todo_id,date,stage,category,owner,commitment_level,title,due_date,source_key,status,updated_ms) "
                    "values(?,?,'work_base','work','me','explicit_me',?,'2027-02-01',?,'synced',1000)",
                    (f"td_{year}_{month}_{k}", d, f"显式承诺{k}", f"w:{d}:0"),
                )

    def _make_fake_runner(
        self,
        captured_prompts: list[tuple[str, str]],
        *,
        share_summary: str = "务实导向，偏好清晰边界与可执行方案。",
        on_call=None,
    ):
        def fake_runner(prov, cmd, stdin_payload, timeout_sec, env):
            for bad in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "MOLO_TOKEN"):
                self.assertNotIn(bad, env)
            captured_prompts.append((prov, stdin_payload))
            if on_call is not None:
                on_call(prov, cmd, stdin_payload)
            portrait = {
                "rhythm_tag": "稳步收口" if prov == "codex" else "探索转向",
                "rhythm_note": "基于真实客观推进节奏",
                "one_liner": f"UNIQUE_MARKER_{prov}_PORTRAIT_TEXT_NEVER_ECHO",
                "sections": [
                    {"key": "care", "title": "你最近真正在意什么", "body": "专注把核心事项收口落地。"},
                    {"key": "relate", "title": "你如何与人相处", "body": "表达清晰克制。"},
                    {"key": "tension", "title": "你内心的拉扯与反差", "body": "工作讲边界、生活偏温和。"},
                    {"key": "shift", "title": "正在松动的习惯与一面镜子", "body": "开始先确认排期再接任务。"},
                ],
                "evidences": [
                    {"section": "care", "date": "2026-12-10", "fact": "明确对齐核心边界", "counter": ""}
                ],
                "share_summary": share_summary,
            }
            raw_json = json.dumps(portrait, ensure_ascii=False)
            if prov == "gemini":
                self.assertIn("--input-format=stream-json", cmd)
                self.assertIn("-p=", cmd)
                stream = json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": raw_json}})
                return 0, stream, ""
            return 0, raw_json, ""

        return fake_runner

    def test_01_snapshot_monthly_mom_deltas_outbox_zero_echo_and_alt_view(self) -> None:
        self._seed_month(2026, 11, days=20, work_min_per_day=60, life_min_per_day=40, explicit_todos=20)
        self._seed_month(2026, 12, days=20, work_min_per_day=40, life_min_per_day=40, explicit_todos=10)

        captured_prompts: list[tuple[str, str]] = []
        fake_runner = self._make_fake_runner(captured_prompts)

        # 1) 正式写入 2026-11（验证同事务 outbox + 统一发布锁渲染 rendered_revision == desired_revision）
        r1 = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-11", provider="codex",
            ref_date=dt.date(2027, 1, 2), dry_run=False, runner_fn=fake_runner,
        )
        self.assertTrue(r1["ok"], r1)
        m1 = r1["mirror"]["metrics"]
        self.assertEqual(m1["work_ratio_pct"], 60)
        self.assertEqual(m1["avg_daily_speech_min"], 100.0)
        self.assertEqual(m1["weekly_explicit_todos"], 7.0)
        self.assertEqual(m1["deltas"], {})
        self.assertNotIn("SHOULD_NEVER_BE_COPIED_AS_EVIDENCE", captured_prompts[-1][1])
        self.assertTrue((self.output_dir / "mirrors" / "2026-11.md").exists())
        with self.store.read_tx() as conn:
            ob = conn.execute(
                "select desired_revision, rendered_revision from delivery_outbox where rel_path='mirrors/2026-11.md'"
            ).fetchone()
            self.assertIsNotNone(ob)
            self.assertEqual(int(ob["desired_revision"]), int(ob["rendered_revision"]))

        # 2) 生成相邻自然月 2026-12 -> 计算环比差值且绝不回流 2026-11 文本（零回声室）
        r2 = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="codex",
            ref_date=dt.date(2027, 1, 2), dry_run=False, runner_fn=fake_runner,
        )
        self.assertTrue(r2["ok"], r2)
        self.assertNotIn("UNIQUE_MARKER_codex_PORTRAIT_TEXT_NEVER_ECHO", captured_prompts[-1][1])
        m2 = r2["mirror"]["metrics"]
        self.assertEqual(m2["work_ratio_pct"], 50)
        self.assertEqual(m2["deltas"]["work_ratio_pct"], -10)
        self.assertEqual(m2["deltas"]["avg_daily_speech_min"], -20.0)
        self.assertEqual(m2["deltas"]["weekly_explicit_todos"], -3.5)

        # 3) 「换个视角读我」(alt_view=True, Gemini) -> 保留主视角 Codex，仅写入 alt_portrait
        r_alt = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="gemini", alt_view=True,
            ref_date=dt.date(2027, 1, 2), dry_run=False, runner_fn=fake_runner,
        )
        self.assertTrue(r_alt["ok"], r_alt)
        rec_dec = self.store.get_self_mirror("monthly:2026-12")
        self.assertEqual(rec_dec["provider"], "codex")
        self.assertEqual(rec_dec["portrait"]["rhythm_tag"], "稳步收口")
        self.assertEqual(rec_dec["alt_provider"], "gemini")
        self.assertEqual(rec_dec["alt_portrait"]["rhythm_tag"], "探索转向")
        self.assertEqual(rec_dec["metrics"]["deltas"]["work_ratio_pct"], -10)

        # 4) 未结束的当月禁止生成正式自然月
        r_cur = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2027-01", provider="codex",
            ref_date=dt.date(2027, 1, 2), dry_run=True, runner_fn=fake_runner,
        )
        self.assertFalse(r_cur["ok"])
        self.assertEqual(r_cur["status"], "month_not_finished")

        # 5) 手动近 30 天试看快照：不参与环比；空 share_summary 不回退到 one_liner
        empty_share_runner = self._make_fake_runner(captured_prompts, share_summary="")
        r_snap = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex",
            ref_date=dt.date(2027, 1, 2), dry_run=True, runner_fn=empty_share_runner,
        )
        self.assertTrue(r_snap["ok"], r_snap)
        self.assertEqual(r_snap["mirror"]["kind"], "snapshot")
        self.assertEqual(r_snap["mirror"]["metrics"]["deltas"], {})
        self.assertEqual(r_snap["mirror"]["portrait"]["share_summary"], "")

    def test_02_insufficient_days_and_http_handlers_contract(self) -> None:
        self._seed_month(2026, 12, days=3, work_min_per_day=30, life_min_per_day=30, explicit_todos=2)
        rd = molo_mirror.compute_mirror_readiness(self.store, self.cfg, ref_date=dt.date(2026, 12, 10))
        self.assertEqual(rd["active_days_30d"], 3)
        self.assertFalse(rd["can_generate_snapshot"])
        res = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", ref_date=dt.date(2026, 12, 10), dry_run=True, force_mock_llm=True,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "insufficient_data")

        import molo_review_api
        import molo_server
        from aiohttp.test_utils import make_mocked_request

        class _JsonReq:
            def __init__(self, payload):
                self._payload = payload

            async def json(self):
                return self._payload

        async def _http_check():
            with mock.patch.object(molo_review_api, "_resolve_paths_and_cfg", return_value=(self.cfg, self.state_dir, self.output_dir)):
                r1 = await molo_server.get_molo_mirrors(make_mocked_request("GET", "/v1/molo/mirrors"))
                self.assertEqual(r1.status, 200)
                b1 = json.loads(r1.text)
                self.assertTrue(b1["ok"])
                self.assertIn("readiness", b1)

                # alt_view 传字符串 "false" 必须 400 拒绝（P1-04）
                r_bad_alt = await molo_server.post_molo_mirrors_generate(
                    _JsonReq({"kind": "snapshot", "provider": "codex", "alt_view": "false"})
                )
                self.assertEqual(r_bad_alt.status, 400)
                self.assertEqual(json.loads(r_bad_alt.text)["error"], "invalid_alt_view")

                # 天数不足返回 400 insufficient_data
                r2 = await molo_server.post_molo_mirrors_generate(_JsonReq({"kind": "snapshot", "provider": "codex"}))
                self.assertEqual(r2.status, 400)
                self.assertEqual(json.loads(r2.text)["error"], "insufficient_data")

            # second_opinion.enabled=False 时拒绝 Gemini 请求（P1-04）
            cfg_no_gem = json.loads(json.dumps(self.cfg))
            cfg_no_gem["llm"]["second_opinion"]["enabled"] = False
            with mock.patch.object(molo_review_api, "_resolve_paths_and_cfg", return_value=(cfg_no_gem, self.state_dir, self.output_dir)):
                r_nogem = await molo_server.post_molo_mirrors_generate(_JsonReq({"kind": "snapshot", "provider": "gemini"}))
                self.assertEqual(r_nogem.status, 400)
                self.assertEqual(json.loads(r_nogem.text)["error"], "gemini_disabled")

        asyncio.run(_http_check())

        # 种足 8 天数据（在真实今天往前 10 天内），校验 handle_generate_mirror 返回嵌套 job.job_id 且 job.kind == 'self_mirror'（P1-01）
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
        with self.store.write_tx() as conn:
            for offset in range(1, 9):
                d = (today - dt.timedelta(days=offset)).isoformat()
                sk = f"recent:{d}:0"
                ws = _ms(d, 10, 0)
                conn.execute(
                    "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                    "values(?,?,'d',?,?,'1','h','me','近期工作',0,0,0,'work','work_base','active',1000)",
                    (d, sk, ws, ws + 300_000),
                )
                conn.execute(
                    "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                    "values(?,?,?,?,?,?,?,?,1000)",
                    (
                        f"{d}:work_base", d, "work_base", "done", f"ph_{d}",
                        json.dumps({"headline": f"{d} 正常推进"}, ensure_ascii=False),
                        json.dumps([sk]), json.dumps({sk: "h"}),
                    ),
                )

        async def _spawn_check():
            def _fake_spawn(kind, label, cli_args, meta, dedup_key=""):
                job = {"job_id": "job_mirror_test_01", "kind": kind, "label": label, "status": "running", "meta": meta}
                return 202, {"ok": True, "already_running": False, "job": job}

            with mock.patch.object(molo_review_api, "_resolve_paths_and_cfg", return_value=(self.cfg, self.state_dir, self.output_dir)), \
                 mock.patch.object(molo_review_api, "_spawn_engine_job", side_effect=_fake_spawn):
                r_ok = await molo_server.post_molo_mirrors_generate(_JsonReq({"kind": "snapshot", "provider": "codex"}))
                self.assertEqual(r_ok.status, 202)
                body = json.loads(r_ok.text)
                self.assertEqual(body["job"]["job_id"], "job_mirror_test_01")
                self.assertEqual(body["job"]["kind"], "self_mirror")
                self.assertEqual(body["job"]["meta"]["mirror_kind"], "snapshot")

        asyncio.run(_spawn_check())

    def test_03_privacy_exclusions_yuyin_private_labels_and_invalidation(self) -> None:
        # 种入 8 天有效数据（2026-12-01..08）
        self._seed_month(2026, 12, days=8, work_min_per_day=20, life_min_per_day=20, explicit_todos=8)

        # 1) 在 2026-12-09 制造一条落入 yuyin.db labels.private=1 的私密对话 + stage_run + todo + 普通标记
        d_priv = "2026-12-09"
        p_s = _ms(d_priv, 14, 0)
        p_e = p_s + 300_000
        yconn = sqlite3.connect(str(self.yuyin_db))
        yconn.execute("insert into labels(a_ms, b_ms, private) values(?,?,1)", (p_s - 60_000, p_e + 60_000))
        yconn.commit()
        yconn.close()

        # 2) 在 2026-12-10 制造一条落入 context_marks.exclude_from_review=1（end_ms=NULL 默认 15 分钟）的对话
        d_excl = "2026-12-10"
        e_s = _ms(d_excl, 15, 0)
        e_e = e_s + 300_000

        with self.store.write_tx() as conn:
            # 2026-12-09 私密区间内容（绝不可进入指标或提示词）
            conn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values(?,?,'d',?,?,'1','hp','me','SECRET_YUYIN_PRIVATE',0,0,0,'work','work_base','active',1000)",
                (d_priv, "priv:sk:1", p_s, p_e),
            )
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                "values(?,?,?,?,?,?,?,?,1000)",
                (
                    f"{d_priv}:work_base", d_priv, "work_base", "done", "ph_priv",
                    json.dumps({"headline": "SECRET_PRIVATE_HEADLINE"}, ensure_ascii=False),
                    json.dumps(["priv:sk:1"]), json.dumps({"priv:sk:1": "hp"}),
                ),
            )
            conn.execute(
                "insert into todos(todo_id,date,stage,category,owner,commitment_level,title,due_date,source_key,source_time_ms,status,updated_ms) "
                "values('td_priv',?,'work_base','work','me','explicit_me','SECRET_PRIVATE_TODO','2027-02-01','priv:sk:1',?,'synced',1000)",
                (d_priv, p_s),
            )
            conn.execute(
                "insert into context_marks(mark_id,date,start_ms,end_ms,tag,title,note,exclude_from_review,source,created_ms,updated_ms) "
                "values('mk_overlap',?,?,?,'meeting','SECRET_OVERLAP_MARK','私密备注',0,'ios',1000,1000)",
                (d_priv, p_s, p_e),
            )

            # 2026-12-10 context_marks 排除区间（end_ms=NULL 缺省 15 分钟）
            conn.execute(
                "insert into context_marks(mark_id,date,start_ms,end_ms,tag,title,note,exclude_from_review,source,created_ms,updated_ms) "
                "values('mk_excl',?,?,NULL,'entertainment','排除区间','',1,'ios',1000,1000)",
                (d_excl, e_s - 60_000),
            )
            conn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values(?,?,'d',?,?,'1','he','me','SECRET_EXCL_MARK',0,0,0,'work','work_base','active',1000)",
                (d_excl, "excl:sk:1", e_s, e_e),
            )
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                "values(?,?,?,?,?,?,?,?,1000)",
                (
                    f"{d_excl}:work_base", d_excl, "work_base", "done", "ph_excl",
                    json.dumps({"headline": "SECRET_EXCL_HEADLINE"}, ensure_ascii=False),
                    json.dumps(["excl:sk:1"]), json.dumps({"excl:sk:1": "he"}),
                ),
            )

            # 3) deterministic_deletion_revision 占位复盘不应算作有效日或进入 prompt（P2-04）
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,updated_ms) "
                "values('2026-12-11:work_base','2026-12-11','work_base','done','ph_del',?,1000)",
                (json.dumps({"_provider": "deterministic_deletion_revision", "headline": "DELETED_PLACEHOLDER"}, ensure_ascii=False),),
            )

            # 4) 已撤销/失效待办（phone_revoked / stale）与来源变更 playbook_card 不得计入（P2-03 / P0-01）
            conn.execute(
                "insert into todos(todo_id,date,stage,category,owner,commitment_level,title,due_date,source_key,status,updated_ms) "
                "values('td_revoked','2026-12-01','work_base','work','me','explicit_me','SECRET_REVOKED_TODO','2027-02-01','w:2026-12-01:0','phone_revoked',1000)"
            )
            conn.execute(
                "insert into todos(todo_id,date,stage,category,owner,commitment_level,title,due_date,source_key,status,updated_ms) "
                "values('td_stale','2026-12-02','work_base','work','me','explicit_me','SECRET_STALE_TODO','2027-02-01','w:2026-12-02:0','stale',1000)"
            )
            conn.execute(
                "insert into playbook_cards(card_id,initial_category,display_category,date,title,insight,actionable_rule,status,source_changed_note,created_ms) "
                "values('pb_changed','work','work','2026-12-03','SECRET_CHANGED_PB','旧洞察','旧规则','active',1,1000)"
            )
            # 4b) 空 source_key 且无法追溯证据的自动聚合卡不得通过；子卡指向私密来源的聚合卡不得通过；manual_chat 允许通过
            conn.execute(
                "insert into playbook_cards(card_id,initial_category,display_category,date,title,insight,actionable_rule,model,source_key,evidence_json,status,source_changed_note,created_ms) "
                "values('pb_untraced','work','work','2026-12-03','SECRET_UNTRACED_DISTILL','未知来源','不可进画像','gpt-6.3-astra',NULL,'[]','active',0,1000)"
            )
            conn.execute(
                "insert into playbook_cards(card_id,initial_category,display_category,date,title,insight,actionable_rule,model,source_key,evidence_json,status,source_changed_note,created_ms) "
                "values('pb_priv_child','work','work','2026-12-09','SECRET_CHILD_PB','私密子卡','不可进画像','gpt-6.3-astra','priv:sk:1','[]','merged',0,1000)"
            )
            conn.execute(
                "insert into playbook_cards(card_id,initial_category,display_category,date,title,insight,actionable_rule,model,source_key,evidence_json,status,source_changed_note,created_ms) "
                "values('pb_distill_bad','work','work','2026-12-03','SECRET_DISTILL_WITH_PRIV_CHILD','聚合含私密子卡','不可进画像','gpt-6.3-astra',NULL,?,'active',0,1000)",
                (json.dumps([{"card_id": "pb_priv_child"}]),),
            )
            conn.execute(
                "insert into playbook_cards(card_id,initial_category,display_category,date,title,insight,actionable_rule,model,source_key,evidence_json,status,source_changed_note,created_ms) "
                "values('pb_manual_ok','work','work','2026-12-03','ALLOWED_MANUAL_PB','人工录入洞察','先确认边界','manual_chat',NULL,'[]','active',0,1000)"
            )
            # 4c) 文本哈希变更（用户事后编辑原话）的 stage_run 必须被拦截（P0-1）
            conn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values('2026-12-12','edited:sk:1','d',?,?,'2','NEW_EDITED_HASH','me','编辑后普通话',0,0,0,'work','work_base','active',1000)",
                (_ms("2026-12-12", 10, 0), _ms("2026-12-12", 10, 5)),
            )
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                "values('2026-12-12:work_base','2026-12-12','work_base','done','ph_edit',?,?,?,1000)",
                (
                    json.dumps({"headline": "SECRET_BEFORE_TEXT_EDIT"}, ensure_ascii=False),
                    json.dumps(["edited:sk:1"]),
                    json.dumps({"edited:sk:1": ["OLD_SENSITIVE_HASH", "work", "work_base"]}),
                ),
            )
            # 4d) draft=1 原话不得进入公开来源（P0-2）
            conn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values('2026-12-13','draft:sk:1','d',?,?,'1','hd','me','草稿句',1,0,0,'work','work_base','active',1000)",
                (_ms("2026-12-13", 10, 0), _ms("2026-12-13", 10, 5)),
            )
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                "values('2026-12-13:work_base','2026-12-13','work_base','done','ph_draft',?,?,?,1000)",
                (
                    json.dumps({"headline": "SECRET_DRAFT_HEADLINE"}, ensure_ascii=False),
                    json.dumps(["draft:sk:1"]),
                    json.dumps({"draft:sk:1": "hd"}),
                ),
            )
            # 4e) 空 covered_hashes_json 或损坏哈希必须拒绝（P0-1）；manual_locked=1 但 source_content_hash 过期的待办必须拒绝（P0-2）
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                "values('2026-12-12:evening_base','2026-12-12','evening_base','done','ph_empty_h',?,?,?,1000)",
                (
                    json.dumps({"headline": "SECRET_EMPTY_HASH_BYPASS"}, ensure_ascii=False),
                    json.dumps(["edited:sk:1"]),
                    "{}",
                ),
            )
            conn.execute(
                "insert into todos(todo_id,date,stage,category,owner,commitment_level,title,due_date,source_key,source_content_hash,source_quote,manual_locked,status,updated_ms) "
                "values('td_locked_stale','2026-12-12','work_base','work','me','explicit_me','SECRET_LOCKED_STALE_TODO','2027-02-01','edited:sk:1','OLD_SENSITIVE_HASH','SECRET_OLD_QUOTE',1,'synced',1000)"
            )
            # 4f) 跨午夜 23:59~00:01 (low=1) 原话与次日 00:00~00:01 私密标签重叠 -> 必须拦截（P0-4）
            cross_priv_s = _ms("2026-12-14", 23, 59)
            cross_priv_e = cross_priv_s + 120_000  # 2026-12-15 00:01
            conn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values('2026-12-14','cross_priv:1','d',?,?,'1','hcp','me','跨午夜句',0,0,1,'life','evening_base','active',1000)",
                (cross_priv_s, cross_priv_e),
            )
            conn.execute(
                "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,covered_source_keys_json,covered_hashes_json,updated_ms) "
                "values('2026-12-14:evening_base','2026-12-14','evening_base','done','ph_cp',?,?,?,1000)",
                (
                    json.dumps({"life_headline": "SECRET_CROSS_MIDNIGHT"}, ensure_ascii=False),
                    json.dumps(["cross_priv:1"]),
                    json.dumps({"cross_priv:1": "hcp"}),
                ),
            )

        yconn2 = sqlite3.connect(str(self.yuyin_db))
        yconn2.execute(
            "insert into labels(a_ms, b_ms, private) values(?,?,1)",
            (_ms("2026-12-15", 0, 0), _ms("2026-12-15", 0, 2)),
        )
        yconn2.commit()
        yconn2.close()

        captured: list[tuple[str, str]] = []
        res = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=dt.date(2026, 12, 15),
            dry_run=True, runner_fn=self._make_fake_runner(captured),
        )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["mirror"]["active_days"], 8)
        self.assertEqual(res["mirror"]["metrics"]["explicit_todos_count"], 8)
        prompt_text = captured[-1][1]
        self.assertIn("ALLOWED_MANUAL_PB", prompt_text)
        for secret in (
            "SECRET_PRIVATE_HEADLINE",
            "SECRET_PRIVATE_TODO",
            "SECRET_OVERLAP_MARK",
            "SECRET_EXCL_HEADLINE",
            "DELETED_PLACEHOLDER",
            "SECRET_REVOKED_TODO",
            "SECRET_STALE_TODO",
            "SECRET_CHANGED_PB",
            "SECRET_UNTRACED_DISTILL",
            "SECRET_DISTILL_WITH_PRIV_CHILD",
            "SECRET_BEFORE_TEXT_EDIT",
            "SECRET_DRAFT_HEADLINE",
            "SECRET_EMPTY_HASH_BYPASS",
            "SECRET_LOCKED_STALE_TODO",
            "SECRET_OLD_QUOTE",
            "SECRET_CROSS_MIDNIGHT",
        ):
            self.assertNotIn(secret, prompt_text)

        # 6b) 显式配置了 yuyin_db 却文件缺失，或仅设 MOLO_DATA 但目录无主库 -> 均必须 fail-closed（P0-3）
        res_missing = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=dt.date(2026, 12, 15),
            dry_run=True, yuyin_db_path=self.root / "nonexistent_yuyin.db",
            runner_fn=self._make_fake_runner(captured),
        )
        self.assertFalse(res_missing["ok"])
        self.assertEqual(res_missing["status"], "privacy_check_failed")

        empty_data_dir = self.root / "empty_molo_data"
        empty_data_dir.mkdir(exist_ok=True)
        cfg_env_only = json.loads(json.dumps(self.cfg))
        cfg_env_only.pop("paths", None)
        with mock.patch.dict(os.environ, {"MOLO_DATA": str(empty_data_dir)}, clear=False):
            res_env_miss = molo_mirror.run_self_mirror(
                store=self.store, cfg=cfg_env_only, output_dir=self.output_dir,
                kind="snapshot", provider="codex", ref_date=dt.date(2026, 12, 15),
                dry_run=True, runner_fn=self._make_fake_runner(captured),
            )
            self.assertFalse(res_env_miss["ok"])
            self.assertEqual(res_env_miss["status"], "privacy_check_failed")

        # 5) 推理期间用户新增排除标记 -> 提交前隐私指纹复核必须拦截（superseded_privacy_changed）
        def _mutate_privacy_midrun(_prov, _cmd, _payload):
            with self.store.write_tx() as conn:
                conn.execute(
                    "insert into context_marks(mark_id,date,start_ms,end_ms,tag,title,note,exclude_from_review,source,created_ms,updated_ms) "
                    "values('mk_midrun','2026-12-01',?,?,'entertainment','中途排除','',1,'ios',2000,2000)",
                    (_ms("2026-12-01", 9, 55), _ms("2026-12-01", 10, 30)),
                )

        res_mid = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=dt.date(2026, 12, 15),
            dry_run=True, runner_fn=self._make_fake_runner(captured, on_call=_mutate_privacy_midrun),
        )
        self.assertFalse(res_mid["ok"])
        self.assertEqual(res_mid["status"], "superseded_privacy_changed")

        # 6) yuyin.db 损坏时必须 fail-closed（privacy_check_failed）
        bad_db = self.root / "corrupt_yuyin.db"
        bad_db.write_bytes(b"NOT_A_VALID_SQLITE_DB_HEADER")
        res_bad = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=dt.date(2026, 12, 15),
            dry_run=True, yuyin_db_path=bad_db, runner_fn=self._make_fake_runner(captured),
        )
        self.assertFalse(res_bad["ok"])
        self.assertEqual(res_bad["status"], "privacy_check_failed")

    def test_04_adjacent_month_delta_cross_month_clipping_cas_and_guards(self) -> None:
        # 1) mock_requires_dry_run (P1-07) & gemini_disabled (P1-04)
        r_mock = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", dry_run=False, force_mock_llm=True,
        )
        self.assertFalse(r_mock["ok"])
        self.assertEqual(r_mock["status"], "mock_requires_dry_run")

        cfg_no_gem = json.loads(json.dumps(self.cfg))
        cfg_no_gem["llm"]["second_opinion"]["enabled"] = False
        r_gem = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_no_gem, output_dir=self.output_dir,
            kind="snapshot", provider="gemini", dry_run=True,
        )
        self.assertFalse(r_gem["ok"])
        self.assertEqual(r_gem["status"], "gemini_disabled")

        # 2) 非相邻月不计算环比（P2-01）：仅种入 2026-10 和 2026-12（跳过 2026-11）
        self._seed_month(2026, 10, days=15, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)
        self._seed_month(2026, 12, days=15, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)

        # 3) 跨月边界裁剪（P2-02）：2026-12-31 23:57 ~ 2027-01-01 00:03（6 分钟，仅 3 分钟落在 12 月内）
        with self.store.write_tx() as conn:
            cross_s = _ms("2026-12-31", 23, 57)
            cross_e = cross_s + 360_000
            conn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values('2026-12-31','cross:1','d',?,?,'1','hc','me','跨月句子',0,0,0,'work','work_base','active',1000)",
                (cross_s, cross_e),
            )

        captured: list[tuple[str, str]] = []
        fake_runner = self._make_fake_runner(captured)
        r_oct = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-10", provider="codex",
            ref_date=dt.date(2027, 1, 2), dry_run=False, runner_fn=fake_runner,
        )
        self.assertTrue(r_oct["ok"], r_oct)

        r_dec = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="codex",
            ref_date=dt.date(2027, 1, 2), dry_run=False, runner_fn=fake_runner,
        )
        self.assertTrue(r_dec["ok"], r_dec)
        # 2026-11 不存在，2026-12 严禁把 2026-10 当“较上月”环比
        self.assertEqual(r_dec["mirror"]["metrics"]["deltas"], {})
        # 15 天各 60 分钟 = 900 分钟 + 跨月裁剪后的 3 分钟 = 903 分钟 / 16 个发言日 = 56.4 分钟
        self.assertEqual(r_dec["mirror"]["metrics"]["speech_days"], 16)
        self.assertEqual(r_dec["mirror"]["metrics"]["avg_daily_speech_min"], 56.4)

        # 4) alt_view CAS 并发保护（P1-03）：若主视角在第二视角推理中途被改写，禁止写入旧窗 alt_portrait
        def _bump_primary_midrun(_prov, _cmd, _payload):
            with self.store.write_tx() as conn:
                conn.execute(
                    "update self_mirrors set updated_ms = updated_ms + 9999 where mirror_key='monthly:2026-12'"
                )

        r_cas = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="gemini", alt_view=True,
            ref_date=dt.date(2027, 1, 2), dry_run=False,
            runner_fn=self._make_fake_runner(captured, on_call=_bump_primary_midrun),
        )
        self.assertFalse(r_cas["ok"])
        self.assertEqual(r_cas["status"], "conflict_or_fenced")
        rec_after = self.store.get_self_mirror("monthly:2026-12")
        self.assertIsNone(rec_after.get("alt_portrait"))

    def test_05_auto_review_monthly_mirror_no_nameerror_and_cooldown(self) -> None:
        import auto_review

        tz = dt.timezone(dt.timedelta(hours=8))

        def _fake_fetch(_cfg, path: str) -> dict:
            if path.startswith("/v1/overview"):
                return {"status": {"asr_ok": True, "pending_ms": 0}, "days": []}
            if path == "/v1/status":
                return {"ok": True, "asr_ok": True, "rebuild": {"running": False}}
            if path.startswith("/v1/day"):
                return {"utterances": [], "labels": [], "context_marks": [], "rev": 1, "fp": "empty"}
            if path.startswith("/v1/track"):
                return {"points": []}
            if path.startswith("/v1/rules"):
                return {"rules": []}
            if path.startswith("/v1/molo/readiness"):
                return {"audio_ready": False, "reason": "no_audio"}
            raise AssertionError(f"unexpected fetch path: {path}")

        # 1) 上月不足 20 天（10 天）：月初 1-5 日走 auto_review 不应抛 NameError，也不应触发人物志
        self._seed_month(2026, 12, days=10, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)
        rep1 = auto_review.evaluate_and_run(
            self.cfg, self.state_dir, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 10, 0, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
        )
        mirror_acts_1 = [a for a in rep1["actions"] if a.get("kind") == "self_mirror_monthly"]
        self.assertEqual(mirror_acts_1, [], rep1)

        # 2) 满 20 天 + 额度边界测试：(used=2, reserved=1) 达到 limit-2=3 时应安静跳过
        state_dir2 = self.root / "state_full"
        self.store = MoloStateStore(state_dir2)
        self._seed_month(2026, 12, days=20, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)
        cfg_q = json.loads(json.dumps(self.cfg))
        cfg_q["llm"]["quotas"]["codex_daily_logical_limit"] = 5
        with self.store.write_tx() as conn:
            conn.execute(
                "insert into quota_ledger(provider, day_key, logical_used, logical_reserved, physical_attempted, physical_succeeded, reserved, updated_ms) "
                "values('codex', '2027-01-02', 2, 1, 2, 2, 0, 1000) "
                "on conflict(provider, day_key) do update set logical_used=2, logical_reserved=1"
            )
        calls: list[int] = []

        def _counting_fail_runner(cmd, stdin_payload, use_stdin, timeout_sec, env):
            calls.append(1)
            return 1, "", "boom"

        rep_q = auto_review.evaluate_and_run(
            cfg_q, state_dir2, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 10, 10, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            llm_runner_fn=_counting_fail_runner,
        )
        self.assertEqual([a for a in rep_q["actions"] if a.get("kind") == "self_mirror_monthly"], [], rep_q)
        self.assertEqual(calls, [])

        # 3) deferred_quota 竞争不写冷却；异常路径写冷却；失租不写冷却
        with self.store.write_tx() as conn:
            conn.execute("update quota_ledger set logical_used=2, logical_reserved=0 where provider='codex' and day_key='2027-01-02'")

        with mock.patch.object(
            molo_mirror, "run_self_mirror",
            return_value={"ok": False, "status": "deferred_quota", "reason": "quota_race"},
        ):
            rep_dq = auto_review.evaluate_and_run(
                cfg_q, state_dir2, self.output_dir,
                now_dt=dt.datetime(2027, 1, 2, 10, 12, tzinfo=tz),
                dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            )
            self.assertEqual(len([a for a in rep_dq["actions"] if a.get("kind") == "self_mirror_monthly"]), 1)
        with self.store.read_tx() as conn:
            self.assertIsNone(conn.execute("select 1 from day_events where event_key='mirror_auto_fail:2026-12'").fetchone())

        def _steal_lease_then_fail(**_kwargs):
            with self.store.write_tx() as conn:
                conn.execute(
                    "update scheduler_lease set owner='other-owner', fence_token=fence_token+1 where lease_name='auto_review'"
                )
            return {"ok": False, "status": "failed_retryable", "reason": "lost_lease"}

        with mock.patch.object(molo_mirror, "run_self_mirror", side_effect=_steal_lease_then_fail):
            auto_review.evaluate_and_run(
                cfg_q, state_dir2, self.output_dir,
                now_dt=dt.datetime(2027, 1, 2, 10, 13, tzinfo=tz),
                dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            )
        with self.store.read_tx() as conn:
            self.assertIsNone(conn.execute("select 1 from day_events where event_key='mirror_auto_fail:2026-12'").fetchone())
        with self.store.write_tx() as conn:
            conn.execute("delete from scheduler_lease where lease_name='auto_review'")

        with mock.patch.object(molo_mirror, "run_self_mirror", side_effect=OSError("sandbox_io_err")):
            rep_exc = auto_review.evaluate_and_run(
                cfg_q, state_dir2, self.output_dir,
                now_dt=dt.datetime(2027, 1, 2, 10, 15, 0, tzinfo=tz),
                dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            )
            ma_exc = [a for a in rep_exc["actions"] if a.get("kind") == "self_mirror_monthly"]
            self.assertEqual(len(ma_exc), 1)
            self.assertEqual(ma_exc[0]["reason"], "OSError")

        # 4) 精确 6h 冷却边界：5h59m59s 拦截，满 6h 放行并成功落库，成功后再次调度幂等不重复调模型
        rep_cool = auto_review.evaluate_and_run(
            cfg_q, state_dir2, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 16, 14, 59, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            llm_runner_fn=_counting_fail_runner,
        )
        self.assertEqual([a for a in rep_cool["actions"] if a.get("kind") == "self_mirror_monthly"], [], rep_cool)
        self.assertEqual(calls, [])

        captured: list[tuple[str, str]] = []
        base_runner = self._make_fake_runner(captured)

        def _ok_auto_runner(cmd, stdin_payload, use_stdin, timeout_sec, env):
            return base_runner("codex", cmd, stdin_payload, timeout_sec, env)

        rep_ok = auto_review.evaluate_and_run(
            cfg_q, state_dir2, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 16, 15, 0, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            llm_runner_fn=_ok_auto_runner,
        )
        ma_ok = [a for a in rep_ok["actions"] if a.get("kind") == "self_mirror_monthly"]
        self.assertEqual(len(ma_ok), 1, rep_ok)
        self.assertTrue(ma_ok[0]["ok"], ma_ok)
        self.assertEqual(len(captured), 1)
        self.assertIsNotNone(self.store.get_self_mirror("monthly:2026-12"))

        rep_idem = auto_review.evaluate_and_run(
            cfg_q, state_dir2, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 23, 0, 0, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            llm_runner_fn=_ok_auto_runner,
        )
        self.assertEqual([a for a in rep_idem["actions"] if a.get("kind") == "self_mirror_monthly"], [], rep_idem)
        self.assertEqual(len(captured), 1)

    def test_06_physical_quota_lifecycle_privacy_and_recovery(self) -> None:
        import auto_review
        from molo_state import now_ms

        self._seed_month(2026, 12, days=20, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)
        cfg_p = json.loads(json.dumps(self.cfg))
        cfg_p["llm"]["quotas"] = {
            "codex_daily_logical_limit": 6,
            "codex_daily_physical_limit": 6,
            "gemini_daily_logical_limit": 6,
            "gemini_daily_physical_limit": 6,
        }
        ref_d = dt.date(2027, 1, 2)
        day_k = ref_d.isoformat()

        # 1) 物理额度到达 auto_mode limit-2 (4) 时：直接返回 deferred_quota，不调模型，不泄漏逻辑预留
        with self.store.write_tx() as conn:
            conn.execute(
                "insert into quota_ledger(provider, day_key, logical_used, logical_reserved, physical_attempted, physical_succeeded, reserved, updated_ms) "
                "values('codex', ?, 0, 0, 3, 3, 1, 1000)",
                (day_k,),
            )
        calls: list[int] = []
        base_runner = self._make_fake_runner([])

        def _count_runner(prov, cmd, stdin_payload, timeout_sec, env):
            calls.append(1)
            return base_runner(prov, cmd, stdin_payload, timeout_sec, env)

        r_auto_lim = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_p, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="codex", auto_mode=True,
            ref_date=ref_d, dry_run=False, runner_fn=_count_runner,
        )
        self.assertFalse(r_auto_lim["ok"])
        self.assertEqual(r_auto_lim["status"], "deferred_quota")
        self.assertEqual(r_auto_lim["reason"], "daily_physical_limit_reached")
        self.assertEqual(calls, [])
        q0 = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q0["logical_reserved"], 0)
        self.assertEqual(q0["reserved"], 1)  # 原先预置的 1，未增加也未多扣

        # auto_review 预检看到 reserved 占满物理槽 (3+1 >= 6-2) 同样直接安静跳过
        tz = dt.timezone(dt.timedelta(hours=8))

        def _fake_fetch(_cfg, path: str) -> dict:
            if path.startswith("/v1/overview"):
                return {"status": {"asr_ok": True, "pending_ms": 0}, "days": []}
            if path == "/v1/status":
                return {"ok": True, "asr_ok": True, "rebuild": {"running": False}}
            if path.startswith("/v1/day"):
                return {"utterances": [], "labels": [], "context_marks": [], "rev": 1, "fp": "empty"}
            if path.startswith("/v1/track"):
                return {"points": []}
            if path.startswith("/v1/molo/readiness"):
                return {"audio_ready": False, "reason": "no_audio"}
            raise AssertionError(path)

        rep_phys = auto_review.evaluate_and_run(
            cfg_p, self.state_dir, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 10, 0, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
            llm_runner_fn=lambda cmd, p, s, t, e: _count_runner("codex", cmd, p, t, e),
        )
        self.assertEqual([a for a in rep_phys["actions"] if a.get("kind") == "self_mirror_monthly"], [])
        self.assertEqual(calls, [])

        # 清零配额后验证全状态机
        with self.store.write_tx() as conn:
            conn.execute("delete from quota_ledger")

        # 2) 正常两次相同输入：都真实调用，两条独立 attempt，无正文残留在 model_jobs/model_job_attempts
        cfg_p["llm"]["quotas"]["codex_daily_physical_limit"] = 10
        for expected_n in (1, 2):
            r_ok = molo_mirror.run_self_mirror(
                store=self.store, cfg=cfg_p, output_dir=self.output_dir,
                kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False, runner_fn=_count_runner,
            )
            self.assertTrue(r_ok["ok"], r_ok)
            q = self.store.get_quota_snapshot("codex", day_k)
            self.assertEqual(q["logical_used"], expected_n)
            self.assertEqual(q["logical_reserved"], 0)
            self.assertEqual(q["physical_attempted"], expected_n)
            self.assertEqual(q["physical_succeeded"], expected_n)
            self.assertEqual(q["reserved"], 0)
        self.assertEqual(len(calls), 2)
        with self.store.read_tx() as conn:
            mj_rows = conn.execute("select raw_output, parsed_json from model_jobs").fetchall()
            ma_rows = conn.execute("select raw_output, error_msg from model_job_attempts").fetchall()
            self.assertEqual(len(mj_rows), 2)
            self.assertEqual(len(ma_rows), 2)
            for row in mj_rows:
                self.assertNotIn("UNIQUE_MARKER_codex", str(row["raw_output"] or ""))
                self.assertIsNone(row["parsed_json"])
            for row in ma_rows:
                self.assertNotIn("UNIQUE_MARKER_codex", str(row["raw_output"] or ""))

        # 3) CLI 已退出（PID 死亡）但在 save_attempt_raw_result 前触发 recover_stale_attempts：
        #    因 mirror_lease 仍有效，不得误回收该 attempt！
        def _recover_midrun(_prov, _cmd, _payload):
            with self.store.write_tx() as conn:
                conn.execute("update model_job_attempts set pid=999999 where state='running'")
            rec = self.store.recover_stale_attempts()
            self.assertEqual(rec, [], f"active mirror lease attempt should not be reaped: {rec}")

        r_midrec = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_p, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            runner_fn=self._make_fake_runner([], on_call=_recover_midrun),
        )
        self.assertTrue(r_midrec["ok"], r_midrec)
        q = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q["physical_attempted"], 3)
        self.assertEqual(q["physical_succeeded"], 3)

        # 4) 启动前 Popen OSError：reserved 归零，physical_attempted 不增
        with mock.patch.object(molo_mirror, "_probe_mirror_subscription_auth", return_value=(True, "ok")), \
             mock.patch.object(molo_mirror.os.path, "exists", return_value=True), \
             mock.patch.object(molo_mirror.subprocess, "Popen", side_effect=OSError("enoent")):
            r_os = molo_mirror.run_self_mirror(
                store=self.store, cfg=cfg_p, output_dir=self.output_dir,
                kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            )
        self.assertFalse(r_os["ok"])
        self.assertEqual(r_os["status"], "failed_retryable")
        q = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q["physical_attempted"], 3)
        self.assertEqual(q["physical_succeeded"], 3)
        self.assertEqual(q["reserved"], 0)
        self.assertEqual(q["logical_reserved"], 0)

        # 5) 启动后超时 / 非零 / 解析失败 / 限流：attempted 各 +1，succeeded 不增，且隐私哨兵不落库
        class _TimeoutProc:
            pid = os.getpid()
            returncode = None
            stdin = stdout = stderr = None

            def communicate(self, input=None, timeout=None):
                raise subprocess.TimeoutExpired(cmd="codex", timeout=1)

            def terminate(self):
                pass

            def kill(self):
                pass

            def wait(self, timeout=None):
                return -9

        with mock.patch.object(molo_mirror, "_probe_mirror_subscription_auth", return_value=(True, "ok")), \
             mock.patch.object(molo_mirror.os.path, "exists", return_value=True), \
             mock.patch.object(molo_mirror, "_kill_proc_group"), \
             mock.patch.object(molo_mirror.subprocess, "Popen", return_value=_TimeoutProc()):
            r_to = molo_mirror.run_self_mirror(
                store=self.store, cfg=cfg_p, output_dir=self.output_dir,
                kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            )
        self.assertFalse(r_to["ok"])
        self.assertEqual(r_to["status"], "unknown_outcome")
        q = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q["physical_attempted"], 4)
        self.assertEqual(q["physical_succeeded"], 3)
        self.assertEqual(q["reserved"], 0)

        r_bad_json = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_p, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            runner_fn=lambda p, c, s, t, e: (0, "SECRET_RAW_SENTINEL_NEVER_STORE not json", ""),
        )
        self.assertFalse(r_bad_json["ok"])
        self.assertEqual(r_bad_json["status"], "parse_failed")
        q = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q["physical_attempted"], 5)
        self.assertEqual(q["physical_succeeded"], 3)

        r_rl = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_p, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            runner_fn=lambda p, c, s, t, e: (1, "", "SECRET_ERR_SENTINEL 429 rate limit exceeded"),
        )
        self.assertFalse(r_rl["ok"])
        self.assertEqual(r_rl["status"], "deferred_quota")
        self.assertEqual(r_rl["reason"], "provider_rate_limited")
        q = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q["physical_attempted"], 6)
        self.assertEqual(q["physical_succeeded"], 3)
        ph = self.store.get_provider_health("codex")
        self.assertEqual(ph["consecutive_rate_limits"], 1)
        self.assertGreater(ph["retry_after_ts"], time.time())
        self.assertNotIn("SECRET_ERR_SENTINEL", str(ph.get("last_error") or ""))
        with self.store.read_tx() as conn:
            for row in conn.execute("select raw_output, error_msg from model_job_attempts").fetchall():
                self.assertNotIn("SECRET_RAW_SENTINEL", str(row["raw_output"] or ""))
                self.assertNotIn("SECRET_ERR_SENTINEL", str(row["error_msg"] or ""))

        # 6) 并发限流保护：任务 A 启动后，并发任务 B 写入新限流，A 成功后不得抹掉 B 的新限流
        self.store.update_provider_health("codex", reset_on_success=True)
        future_retry = time.time() + 3600.0

        def _concurrent_rate_limit(_prov, _cmd, _payload):
            time.sleep(0.01)
            self.store.update_provider_health(
                "codex", retry_after_ts=future_retry, increment_rate_limit=True, last_error="other_task_rl"
            )

        r_conc = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_p, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            runner_fn=self._make_fake_runner([], on_call=_concurrent_rate_limit),
        )
        self.assertTrue(r_conc["ok"], r_conc)
        ph_after = self.store.get_provider_health("codex")
        self.assertGreaterEqual(ph_after["retry_after_ts"], future_retry - 1.0)
        self.assertEqual(ph_after["consecutive_rate_limits"], 1)

    def test_07_mirror_claim_lock_concurrency_fencing_and_http_contract(self) -> None:
        import auto_review
        import molo_review_api
        import molo_server

        self._seed_month(2026, 12, days=20, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)
        ref_d = dt.date(2027, 1, 2)
        day_k = ref_d.isoformat()

        # 1) 同 mirror_key 双线程并发：仅调用一次 runner，另一方立即返回 in_progress 不耗额度
        entered = threading.Event()
        release = threading.Event()
        calls: list[int] = []
        base_runner = self._make_fake_runner([])

        def _gated_runner(prov, cmd, stdin_payload, timeout_sec, env):
            calls.append(1)
            entered.set()
            release.wait(timeout=5.0)
            return base_runner(prov, cmd, stdin_payload, timeout_sec, env)

        res_holder: dict[str, dict] = {}

        def _run_t1():
            res_holder["t1"] = molo_mirror.run_self_mirror(
                store=self.store, cfg=self.cfg, output_dir=self.output_dir,
                kind="monthly", month_key="2026-12", provider="codex",
                ref_date=ref_d, dry_run=False, runner_fn=_gated_runner,
            )

        t1 = threading.Thread(target=_run_t1)
        t1.start()
        self.assertTrue(entered.wait(timeout=5.0))

        # 线程 2（自动调度 / 另一请求）撞上同一 mirror_key -> 立即 in_progress
        r_t2 = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="codex", auto_mode=True,
            ref_date=ref_d, dry_run=False, runner_fn=_gated_runner,
        )
        self.assertFalse(r_t2["ok"])
        self.assertEqual(r_t2["status"], "in_progress")
        self.assertEqual(r_t2["reason"], "mirror_already_running")

        # 同时测试 auto_review 撞上在途手动任务：安静跳过，不写 6h 失败冷却
        tz = dt.timezone(dt.timedelta(hours=8))

        def _fake_fetch(_cfg, path: str) -> dict:
            if path.startswith("/v1/overview"):
                return {"status": {"asr_ok": True, "pending_ms": 0}, "days": []}
            if path == "/v1/status":
                return {"ok": True, "asr_ok": True, "rebuild": {"running": False}}
            if path.startswith("/v1/day"):
                return {"utterances": [], "labels": [], "context_marks": [], "rev": 1, "fp": "empty"}
            if path.startswith("/v1/track"):
                return {"points": []}
            if path.startswith("/v1/molo/readiness"):
                return {"audio_ready": False, "reason": "no_audio"}
            raise AssertionError(path)

        rep_busy = auto_review.evaluate_and_run(
            self.cfg, self.state_dir, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 10, 0, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
        )
        self.assertEqual([a for a in rep_busy["actions"] if a.get("kind") == "self_mirror_monthly"], [])
        with self.store.read_tx() as conn:
            self.assertIsNone(conn.execute("select 1 from day_events where event_key='mirror_auto_fail:2026-12'").fetchone())

        release.set()
        t1.join(timeout=5.0)
        self.assertTrue(res_holder["t1"]["ok"], res_holder["t1"])
        self.assertEqual(len(calls), 1)
        q1 = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q1["physical_attempted"], 1)
        self.assertEqual(q1["logical_used"], 1)

        # 2) 手动刚完成释放锁后，auto_mode 进入 -> claim_mirror_lock(skip_if_exists=True) 原子返回 already_exists 零扣账
        r_after = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="codex", auto_mode=True,
            ref_date=ref_d, dry_run=False, runner_fn=_gated_runner,
        )
        self.assertFalse(r_after["ok"])
        self.assertEqual(r_after["status"], "already_exists")
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.store.get_quota_snapshot("codex", day_k)["physical_attempted"], 1)

        # 3) 同 mirror_key 主视角与 alt_view 互斥
        entered.clear()
        release.clear()

        def _run_alt():
            res_holder["alt"] = molo_mirror.run_self_mirror(
                store=self.store, cfg=self.cfg, output_dir=self.output_dir,
                kind="monthly", month_key="2026-12", provider="gemini", alt_view=True,
                ref_date=ref_d, dry_run=False, runner_fn=_gated_runner,
            )

        t_alt = threading.Thread(target=_run_alt)
        t_alt.start()
        self.assertTrue(entered.wait(timeout=5.0))
        r_prim_collide = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="monthly", month_key="2026-12", provider="codex", alt_view=False,
            ref_date=ref_d, dry_run=False, runner_fn=_gated_runner,
        )
        self.assertFalse(r_prim_collide["ok"])
        self.assertEqual(r_prim_collide["status"], "in_progress")
        release.set()
        t_alt.join(timeout=5.0)
        self.assertTrue(res_holder["alt"]["ok"], res_holder["alt"])

        # 4) mirror 失租（但 auto 租约仍有效）-> 阻止提交、不覆盖新结果、旧 owner finally 不释放新一代锁
        auto_fence = self.store.acquire_lease("auto_review", "auto-owner-x", ttl_ms=300_000)
        self.assertIsNotNone(auto_fence)

        def _steal_mirror_lease(_prov, _cmd, _payload):
            with self.store.write_tx() as conn:
                conn.execute(
                    "update scheduler_lease set owner='newer-owner', fence_token=fence_token+1, expires_ms=? "
                    "where lease_name='self_mirror:snapshot:latest'",
                    (int(time.time() * 1000) + 600_000,),
                )

        r_fenced = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex",
            fence_token=int(auto_fence), lease_owner="auto-owner-x",
            ref_date=ref_d, dry_run=False,
            runner_fn=self._make_fake_runner([], on_call=_steal_mirror_lease),
        )
        self.assertFalse(r_fenced["ok"])
        self.assertEqual(r_fenced["status"], "lease_fenced")
        self.assertIsNone(self.store.get_self_mirror("snapshot:latest"))
        # 新一代锁必须仍有效（未被旧 owner 的 finally 误释放）
        self.assertTrue(self.store.is_lease_active("self_mirror:snapshot:latest"))
        with self.store.write_tx() as conn:
            conn.execute("delete from scheduler_lease where lease_name in ('self_mirror:snapshot:latest', 'auto_review')")

        # 5) 异常退出后锁正确释放，后续可正常认领并生成
        def _boom_runner(prov, cmd, stdin_payload, timeout_sec, env):
            raise RuntimeError("boom_mid_runner")

        with self.assertRaises(RuntimeError):
            molo_mirror.run_self_mirror(
                store=self.store, cfg=self.cfg, output_dir=self.output_dir,
                kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
                runner_fn=_boom_runner,
            )
        self.assertFalse(self.store.is_lease_active("self_mirror:snapshot:latest"))
        r_recover = molo_mirror.run_self_mirror(
            store=self.store, cfg=self.cfg, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            runner_fn=base_runner,
        )
        self.assertTrue(r_recover["ok"], r_recover)

        # 6) HTTP 契约：同请求复用 202 + 原 job_id；不同 provider/alt 或外部锁占用 -> 409 mirror_already_running；错误码白名单提取
        self.assertEqual(
            molo_review_api._format_mirror_job_error({"ok": False, "status": "in_progress", "reason": "mirror_already_running"}),
            "in_progress",
        )
        self.assertEqual(
            molo_review_api._format_mirror_job_error({"raw": "SECRET_PROSE\n}"}),
            "self_mirror_failed",
        )

        class _JsonReq:
            def __init__(self, payload):
                self._payload = payload

            async def json(self):
                return self._payload

        async def _http_concurrency_check():
            with molo_review_api._JOBS_LOCK:
                molo_review_api._JOBS.clear()
                molo_review_api._JOBS["job-running-m1"] = {
                    "job_id": "job-running-m1",
                    "dedup": "self_mirror:monthly:2026-12:primary:codex",
                    "kind": "self_mirror",
                    "mirror_key": "monthly:2026-12",
                    "status": "running",
                    "started_ms": int(time.time() * 1000),
                }
            # 即使此时 DB 中 mirror lease 也处于活跃态，同一手动请求仍必须返回 202 + 原 job_id
            lk_f = self.store.acquire_lease("self_mirror:monthly:2026-12", "manual-worker-1", ttl_ms=300_000)
            self.assertIsNotNone(lk_f)
            try:
                with mock.patch.object(molo_review_api, "_resolve_paths_and_cfg", return_value=(self.cfg, self.state_dir, self.output_dir)):
                    r_same = await molo_server.post_molo_mirrors_generate(
                        _JsonReq({"kind": "monthly", "month": "2026-12", "provider": "codex", "alt_view": False})
                    )
                    self.assertEqual(r_same.status, 202)
                    b_same = json.loads(r_same.text)
                    self.assertTrue(b_same["already_running"])
                    self.assertEqual(b_same["job"]["job_id"], "job-running-m1")

                    # 同月不同 provider -> 409 mirror_already_running
                    r_diff_p = await molo_server.post_molo_mirrors_generate(
                        _JsonReq({"kind": "monthly", "month": "2026-12", "provider": "gemini", "alt_view": False})
                    )
                    self.assertEqual(r_diff_p.status, 409)
                    self.assertEqual(json.loads(r_diff_p.text)["error"], "mirror_already_running")

                    # 同月 alt_view -> 409 mirror_already_running
                    r_alt_c = await molo_server.post_molo_mirrors_generate(
                        _JsonReq({"kind": "monthly", "month": "2026-12", "provider": "gemini", "alt_view": True})
                    )
                    self.assertEqual(r_alt_c.status, 409)
                    self.assertEqual(json.loads(r_alt_c.text)["error"], "mirror_already_running")

                    # 清空 _JOBS（模拟外部 auto_review 占锁）-> 409 mirror_already_running
                    with molo_review_api._JOBS_LOCK:
                        molo_review_api._JOBS.clear()
                    r_auto_lk = await molo_server.post_molo_mirrors_generate(
                        _JsonReq({"kind": "monthly", "month": "2026-12", "provider": "codex", "alt_view": False})
                    )
                    self.assertEqual(r_auto_lk.status, 409)
                    self.assertEqual(json.loads(r_auto_lk.text)["error"], "mirror_already_running")
            finally:
                with molo_review_api._JOBS_LOCK:
                    molo_review_api._JOBS.clear()
                self.store.release_lease("self_mirror:monthly:2026-12", "manual-worker-1", int(lk_f))

        asyncio.run(_http_concurrency_check())

    def test_08_codex_post_review_p1_p2_regressions(self) -> None:
        import auto_review
        import molo_review_api
        import molo_server
        from molo_state import now_ms

        self._seed_month(2026, 12, days=20, work_min_per_day=30, life_min_per_day=30, explicit_todos=5)
        ref_d = dt.date(2027, 1, 2)
        day_k = ref_d.isoformat()

        # P1-1: Popen 成功后 mark_attempt_running 抛 SQLite 异常 -> 必须清理进程组且补计 physical_attempted=1
        class _DummyProc:
            pid = os.getpid()
            returncode = 0
            stdin = stdout = stderr = None

        kill_calls: list[int] = []
        with mock.patch.object(molo_mirror, "_probe_mirror_subscription_auth", return_value=(True, "ok")), \
             mock.patch.object(molo_mirror.os.path, "exists", return_value=True), \
             mock.patch.object(molo_mirror.subprocess, "Popen", return_value=_DummyProc()), \
             mock.patch.object(molo_mirror, "_kill_proc_group", side_effect=lambda *a, **kw: kill_calls.append(1)), \
             mock.patch.object(self.store, "mark_attempt_running", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                molo_mirror.run_self_mirror(
                    store=self.store, cfg=self.cfg, output_dir=self.output_dir,
                    kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
                )
        self.assertEqual(len(kill_calls), 1)
        q_p1 = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q_p1["physical_attempted"], 1)
        self.assertEqual(q_p1["reserved"], 0)
        self.assertEqual(q_p1["logical_reserved"], 0)

        # P1-2: 长超时任务（timeout_sec=580）在第 541 秒触发 recover_stale_attempts 不得误回收逻辑预留
        with self.store.write_tx() as conn:
            conn.execute("delete from quota_ledger")
        cfg_long = json.loads(json.dumps(self.cfg))
        cfg_long["llm"]["timeout_sec"] = 580

        def _recover_at_541s(_prov, _cmd, _payload):
            rec = self.store.recover_stale_attempts(now=now_ms() + 541_000)
            self.assertEqual(rec, [], f"long-timeout mirror logical/physical reservation reaped early: {rec}")

        r_long = molo_mirror.run_self_mirror(
            store=self.store, cfg=cfg_long, output_dir=self.output_dir,
            kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
            runner_fn=self._make_fake_runner([], on_call=_recover_at_541s),
        )
        self.assertTrue(r_long["ok"], r_long)
        q_long = self.store.get_quota_snapshot("codex", day_k)
        self.assertEqual(q_long["logical_used"], 1)
        self.assertEqual(q_long["physical_succeeded"], 1)

        # P1-3: 采集完成后、CLI 启动前新增排除标记 -> 启动前隐私复核直接拦截，零模型调用、零物理扣账
        pre_spawn_calls: list[int] = []
        orig_build_prompt = molo_mirror._build_mirror_prompt

        def _build_prompt_and_mutate(**kwargs):
            p = orig_build_prompt(**kwargs)
            with self.store.write_tx() as conn:
                conn.execute(
                    "insert into context_marks(mark_id,date,start_ms,end_ms,tag,title,note,exclude_from_review,source,created_ms,updated_ms) "
                    "values('mk_pre_spawn','2026-12-05',?,?,'entertainment','启动前排除','',1,'ios',2000,2000)",
                    (_ms("2026-12-05", 9, 55), _ms("2026-12-05", 10, 30)),
                )
            return p

        with mock.patch.object(molo_mirror, "_build_mirror_prompt", side_effect=_build_prompt_and_mutate):
            r_pre = molo_mirror.run_self_mirror(
                store=self.store, cfg=self.cfg, output_dir=self.output_dir,
                kind="snapshot", provider="codex", ref_date=ref_d, dry_run=False,
                runner_fn=lambda *a: (pre_spawn_calls.append(1) or (0, "{}", "")),
            )
        self.assertFalse(r_pre["ok"])
        self.assertEqual(r_pre["status"], "superseded_privacy_changed")
        self.assertEqual(pre_spawn_calls, [])
        self.assertEqual(self.store.get_quota_snapshot("codex", day_k)["physical_attempted"], 1)
        with self.store.write_tx() as conn:
            conn.execute("delete from context_marks where mark_id='mk_pre_spawn'")

        # P1-4: Codex auth_broken=1 后，旧 auth.json 未更新时 auto_review 不得清除 auth_broken 循环重试
        self.store.update_provider_health("codex", auth_broken=1, last_error="mirror_auth_expired")
        tz = dt.timezone(dt.timedelta(hours=8))

        def _fake_fetch(_cfg, path: str) -> dict:
            if path.startswith("/v1/overview"):
                return {"status": {"asr_ok": True, "pending_ms": 0}, "days": []}
            if path == "/v1/status":
                return {"ok": True, "asr_ok": True, "rebuild": {"running": False}}
            if path.startswith("/v1/day"):
                return {"utterances": [], "labels": [], "context_marks": [], "rev": 1, "fp": "empty"}
            if path.startswith("/v1/track"):
                return {"points": []}
            if path.startswith("/v1/molo/readiness"):
                return {"audio_ready": False, "reason": "no_audio"}
            raise AssertionError(path)

        rep_ab = auto_review.evaluate_and_run(
            self.cfg, self.state_dir, self.output_dir,
            now_dt=dt.datetime(2027, 1, 2, 10, 0, tzinfo=tz),
            dry_run=False, force_mock_llm=False, fetcher=_fake_fetch,
        )
        self.assertEqual([a for a in rep_ab["actions"] if a.get("kind") == "self_mirror_monthly"], [])
        self.assertEqual(self.store.get_provider_health("codex")["auth_broken"], 1)
        # molo_llm 普通复盘路径同样不得仅凭旧 auth.json 清除 401 后的 auth_broken
        import molo_llm
        stale_codex_home = self.root / "stale_codex_home"
        stale_codex_home.mkdir(exist_ok=True)
        auth_f = stale_codex_home / "auth.json"
        auth_f.write_text('{"auth_mode":"chatgpt","tokens":{"access_token":"old"}}', encoding="utf-8")
        os.utime(auth_f, (1000, 1000))
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(stale_codex_home)}, clear=False):
            self.assertFalse(molo_llm._codex_can_clear_auth_broken(self.store.get_provider_health("codex")))
        self.store.update_provider_health("codex", reset_on_success=True)

        # P2-6 & P2-8: 路径脱敏 + 限流与配额耗尽错误码区分
        self.assertEqual(
            molo_mirror._sanitize_mirror_reason("cli_binary_missing:/Users/secret_user/.local/bin/agy"),
            "cli_binary_missing",
        )
        self.assertEqual(
            molo_review_api._format_mirror_job_error({"ok": False, "status": "deferred_quota", "reason": "provider_rate_limited"}),
            "provider_rate_limited",
        )
        self.assertEqual(
            molo_review_api._format_mirror_job_error({"ok": False, "status": "deferred_quota", "reason": "daily_physical_limit_reached"}),
            "deferred_quota",
        )

        # P2-7: 首次生成主视角期间（尚无 self_mirrors 记录）请求 alt_view -> 返回 409 mirror_already_running 而非 400 base_mirror_missing
        class _JsonReq:
            def __init__(self, payload):
                self._payload = payload

            async def json(self):
                return self._payload

        async def _first_gen_alt_check():
            lk = self.store.acquire_lease("self_mirror:monthly:2026-12", "primary-first-gen", ttl_ms=300_000)
            self.assertIsNotNone(lk)
            try:
                with mock.patch.object(molo_review_api, "_resolve_paths_and_cfg", return_value=(self.cfg, self.state_dir, self.output_dir)):
                    r_alt_409 = await molo_server.post_molo_mirrors_generate(
                        _JsonReq({"kind": "monthly", "month": "2026-12", "provider": "gemini", "alt_view": True})
                    )
                    self.assertEqual(r_alt_409.status, 409)
                    self.assertEqual(json.loads(r_alt_409.text)["error"], "mirror_already_running")
            finally:
                self.store.release_lease("self_mirror:monthly:2026-12", "primary-first-gen", int(lk))

        asyncio.run(_first_gen_alt_check())


if __name__ == "__main__":
    unittest.main()
