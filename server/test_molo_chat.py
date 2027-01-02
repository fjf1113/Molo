#!/usr/bin/env python3
"""v1.4.2 单篇每日复盘追问（方案 C）全量生产 schema 回归测试。

覆盖：
1. 五个真实 HTTP 路由处理器集成测试（molo_server.get/post_molo_chat_*）
2. 真实生产建表语句（molo_state.SCHEMA_SQL + 真实 utt/labels 表）原话读取与分域过滤
3. 工作/白天生活/晚间/late_delta/跨午夜/跨截止边界隔离
4. 私密标签、跨午夜排除标记、无结束时间 15 分钟（900_000ms）排除标记、隐私表故障 fail-closed
5. superseded_deleted 拒绝、复盘重跑 409 review_revision_changed、late_delta/失效来源待办过滤
6. 生产库绝对只读（空库/只读库零建表零迁移）
7. 真实 scheduler_lease (auto_review) 礼让机制
8. 启动前取消竞态（runner=0、配额归零、失败/取消消息绝不污染后续 Gemini 历史）+ 运行中取消强杀进程组 + shutdown 清理
9. worker 异常边界不崩溃（auth_verifier 抛异常后后续任务仍可执行）
10. 幂等冲突 409（同 ID 切模型）、UTF-8 字节预算硬上限、CLI 最小环境白名单、无沙箱双模型均拒绝、Seatbelt 路径转义
"""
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

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

HERE = Path(__file__).resolve().parent
REVIEW_DIR = HERE.parent / "review"
for p in (str(HERE), str(REVIEW_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

# 首次导入 molo_server 前严格隔离 MOLO_HOME/MOLO_DATA/YUYIN_DATA，绝不触碰用户真实 ~/.molo
_ISOLATED_TEST_HOME = tempfile.mkdtemp(prefix="molo-chat-srv-iso-")
os.environ.setdefault("MOLO_HOME", _ISOLATED_TEST_HOME)
os.environ.setdefault("MOLO_DATA", os.path.join(_ISOLATED_TEST_HOME, "data"))
os.environ.setdefault("YUYIN_DATA", os.path.join(_ISOLATED_TEST_HOME, "data"))

import molo_chat
import molo_state


def _ms(date_str: str, hh: int, mm: int, tz_hours: int = 8) -> int:
    tz = dt.timezone(dt.timedelta(hours=tz_hours))
    d = dt.date.fromisoformat(date_str)
    return int(dt.datetime(d.year, d.month, d.day, hh, mm, 0, tzinfo=tz).timestamp() * 1000)


def _create_prod_yuyin_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        create table utt (
            id integer primary key autoincrement,
            start_ms integer not null,
            end_ms integer not null,
            text text not null,
            lang text,
            who text,
            spk text,
            engine text,
            pass integer not null default 2,
            flags text,
            conf real,
            device text default 'default',
            ver integer default 1
        );
        create table labels (
            id integer primary key autoincrement,
            a_ms integer not null,
            b_ms integer not null,
            private integer not null default 0
        );
        """
    )
    conn.commit()
    return conn


def _create_prod_state_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.executescript(molo_state.SCHEMA_SQL)
    conn.commit()
    return conn


def _wait_job(svc: molo_chat.ChatService, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        code, body = svc.get_job(job_id)
        if code == 200 and body["job"]["status"] not in ("queued", "running"):
            return body
        time.sleep(0.03)
    raise AssertionError(f"job {job_id} did not finish within {timeout}s")


class MoloChatProductionRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="molo_chat_reg_")
        self.root = Path(self.tmp.name)
        self.state_dir = self.root / "state"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_db = self.state_dir / "molo_state.db"
        self.yuyin_db = self.root / "yuyin.db"
        self.output_dir = self.root / "out"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.date = "2027-01-01"

    def tearDown(self) -> None:
        molo_chat.shutdown_chat_service()
        self.tmp.cleanup()

    def _seed_prod_day(self, *, work_status: str = "done", headline: str = "完成核心评审并对齐交付节奏") -> None:
        sconn = _create_prod_state_db(self.state_db)
        yconn = _create_prod_yuyin_db(self.yuyin_db)
        cutoff = _ms(self.date, 18, 30)
        sconn.execute(
            "insert into day_plans(date, work_cutoff_ms, cutoff_frozen, updated_ms) values(?,?,1,1000)",
            (self.date, cutoff),
        )
        # 1) 正常公开工作句（10:00-10:02）
        u1_s, u1_e = _ms(self.date, 10, 0), _ms(self.date, 10, 2)
        # 2) 私密标签工作句（11:00-11:02，yuyin.db labels.private=1）
        u2_s, u2_e = _ms(self.date, 11, 0), _ms(self.date, 11, 2)
        # 3) 无结束时间排除标记后第 5 分钟（12:05-12:06，排除标记起于 12:00，默认 15 分钟）
        u3_s, u3_e = _ms(self.date, 12, 5), _ms(self.date, 12, 6)
        # 4) 前一天跨午夜排除区间内的句子（00:10-00:12）
        u4_s, u4_e = _ms(self.date, 0, 10), _ms(self.date, 0, 12)
        # 5) 横跨工作截止边界（18:29-18:31）
        u5_s, u5_e = _ms(self.date, 18, 29), _ms(self.date, 18, 31)
        # 6) 正常白天生活句（14:00-14:02，bucket=evening_base, category=life）
        u6_s, u6_e = _ms(self.date, 14, 0), _ms(self.date, 14, 2)
        # 7) 晚间生活句（20:00-20:02，bucket=evening_base）
        u7_s, u7_e = _ms(self.date, 20, 0), _ms(self.date, 20, 2)
        # 8) late_delta 句（22:30-22:32，bucket=late_delta）
        u8_s, u8_e = _ms(self.date, 22, 30), _ms(self.date, 22, 32)
        # 9) yuyin.db 里被降级为低置信度/听不清的句（15:00-15:01，conf=0.4）
        u9_s, u9_e = _ms(self.date, 15, 0), _ms(self.date, 15, 1)

        rows = [
            ("default", u1_s, u1_e, "1", "me", "公差与交期必须今天对齐", "work", "work_base", 0.92),
            ("default", u2_s, u2_e, "1", "me", "PRIVATE_LABEL_SECRET", "work", "work_base", 0.95),
            ("default", u3_s, u3_e, "1", "me", "OPEN_ENDED_EXCL_5MIN_SECRET", "work", "work_base", 0.95),
            ("default", u4_s, u4_e, "1", "me", "CROSS_MIDNIGHT_EXCL_SECRET", "life", "evening_base", 0.95),
            ("default", u5_s, u5_e, "1", "me", "STRADDLE_CUTOFF_SECRET", "work", "work_base", 0.95),
            ("default", u6_s, u6_e, "1", "me", "DAYTIME_LIFE_PUBLIC", "life", "evening_base", 0.93),
            ("default", u7_s, u7_e, "1", "me", "EVENING_LIFE_PUBLIC", "life", "evening_base", 0.94),
            ("default", u8_s, u8_e, "1", "me", "LATE_DELTA_SECRET", "work", "late_delta", 0.94),
            ("default", u9_s, u9_e, "1", "me", "LIVE_LOW_CONF_SECRET", "work", "work_base", 0.40),
        ]
        for dev, s0, e0, ver, who, txt, cat, bucket, conf in rows:
            skey = f"{dev}:{s0}:{e0}"
            sconn.execute(
                "insert into utterance_ledger(date,source_key,device,start_ms,end_ms,ver,content_hash,who,text,draft,hide,low,category,bucket,status,updated_ms) "
                "values(?,?,?,?,?,?,?,?,?,0,0,0,?,?,'active',1000)",
                (self.date, skey, dev, s0, e0, ver, "h1", who, txt, cat, bucket),
            )
            yconn.execute(
                "insert into utt(start_ms,end_ms,text,who,pass,flags,conf,device,ver) values(?,?,?,?,2,'',?,?,?)",
                (s0, e0, txt, who, conf, dev, int(ver)),
            )

        # 私密标签覆盖 u2
        yconn.execute("insert into labels(a_ms,b_ms,private) values(?,?,1)", (u2_s - 1000, u2_e + 1000))
        # 无结束时间排除标记（12:00，默认 15 分钟 -> 覆盖 12:05 u3）
        sconn.execute(
            "insert into context_marks(mark_id,date,start_ms,end_ms,tag,exclude_from_review,created_ms,updated_ms) "
            "values('m1',?,?,null,'private',1,1000,1000)",
            (self.date, _ms(self.date, 12, 0)),
        )
        # 前一天跨午夜排除标记（2026-12-31 23:50 ~ 2027-01-01 00:30 -> 覆盖 u4）
        sconn.execute(
            "insert into context_marks(mark_id,date,start_ms,end_ms,tag,exclude_from_review,created_ms,updated_ms) "
            "values('m_prev','2026-12-31',?,?,'private',1,1000,1000)",
            (_ms("2026-12-31", 23, 50), _ms(self.date, 0, 30)),
        )

        # stage_runs
        p_work = {"headline": headline, "highlights": ["确认了首样公差标准"]}
        p_ev = {"life_headline": "晚间居家放松复盘", "growth_insights": ["先共情再提方案"]}
        sconn.execute(
            "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,updated_ms) values(?,?,?,?,?,?,1000)",
            (f"{self.date}:work_base", self.date, "work_base", work_status, "ph_w1", json.dumps(p_work, ensure_ascii=False)),
        )
        sconn.execute(
            "insert into stage_runs(run_key,date,stage,status,primary_hash,primary_json,updated_ms) values(?,?,?,?,?,?,1000)",
            (f"{self.date}:evening_base", self.date, "evening_base", "done", "ph_e1", json.dumps(p_ev, ensure_ascii=False)),
        )
        # todos: 有效工作待办、stale 待办、已私密来源工作待办、late_delta 工作待办、生活待办
        sconn.execute(
            "insert into todos(todo_id,date,stage,category,title,due_date,source_key,source_quote,status,updated_ms) "
            "values('td_ok',?,'work_base','work','跟进首样公差','2027-01-02',?,'公差与交期必须今天对齐','pending_confirm',1000)",
            (self.date, f"default:{u1_s}:{u1_e}"),
        )
        sconn.execute(
            "insert into todos(todo_id,date,stage,category,title,due_date,source_key,source_quote,status,updated_ms) "
            "values('td_stale',?,'work_base','work','已过期作废待办','2027-01-02',?,'STALE_TODO_QUOTE','stale',1000)",
            (self.date, f"default:{u1_s}:{u1_e}"),
        )
        sconn.execute(
            "insert into todos(todo_id,date,stage,category,title,due_date,source_key,source_quote,status,updated_ms) "
            "values('td_priv',?,'work_base','work','私密来源待办','2027-01-02',?,'PRIVATE_TODO_QUOTE','pending_confirm',1000)",
            (self.date, f"default:{u2_s}:{u2_e}"),
        )
        sconn.execute(
            "insert into todos(todo_id,date,stage,category,title,due_date,source_key,source_quote,status,updated_ms) "
            "values('td_late',?,'late_delta','work','深夜补充待办','2027-01-02',?,'LATE_TODO_QUOTE','pending_confirm',1000)",
            (self.date, f"default:{u8_s}:{u8_e}"),
        )
        sconn.execute(
            "insert into todos(todo_id,date,stage,category,title,due_date,source_key,source_quote,status,updated_ms) "
            "values('td_life',?,'evening_base','life','周末买菜','2027-01-02',?,'EVENING_LIFE_PUBLIC','pending_confirm',1000)",
            (self.date, f"default:{u7_s}:{u7_e}"),
        )
        sconn.commit()
        sconn.close()
        yconn.commit()
        yconn.close()

    def test_01_prod_schema_domain_privacy_and_fail_closed(self) -> None:
        self._seed_prod_day()
        cfg = {"timezone_offset_hours": 8, "automation": {"evening_stage_hour": 22, "evening_stage_minute": 20}}

        work_tr, work_keys = molo_chat._load_public_transcript_excerpts(
            self.yuyin_db, self.state_db, self.date, "work_base", cfg=cfg
        )
        self.assertIn("公差与交期必须今天对齐", work_tr)
        for forbidden in (
            "PRIVATE_LABEL_SECRET",
            "OPEN_ENDED_EXCL_5MIN_SECRET",
            "CROSS_MIDNIGHT_EXCL_SECRET",
            "STRADDLE_CUTOFF_SECRET",
            "DAYTIME_LIFE_PUBLIC",
            "EVENING_LIFE_PUBLIC",
            "LATE_DELTA_SECRET",
            "LIVE_LOW_CONF_SECRET",
        ):
            self.assertNotIn(forbidden, work_tr)

        # 验证 production automation.evening_stage_hour=19 生效：20:00 晚间句应被排除
        ev_early, _ = molo_chat._load_public_transcript_excerpts(
            self.yuyin_db, self.state_db, self.date, "evening_base",
            cfg={"timezone_offset_hours": 8, "automation": {"evening_stage_hour": 19, "evening_stage_minute": 0}},
        )
        self.assertIn("DAYTIME_LIFE_PUBLIC", ev_early)
        self.assertNotIn("EVENING_LIFE_PUBLIC", ev_early)

        ev_tr, _ = molo_chat._load_public_transcript_excerpts(
            self.yuyin_db, self.state_db, self.date, "evening_base", cfg=cfg
        )
        self.assertIn("DAYTIME_LIFE_PUBLIC", ev_tr)
        self.assertIn("EVENING_LIFE_PUBLIC", ev_tr)
        for forbidden in ("CROSS_MIDNIGHT_EXCL_SECRET", "LATE_DELTA_SECRET", "公差与交期必须今天对齐"):
            self.assertNotIn(forbidden, ev_tr)

        # 验证 todo 过滤：只保留同阶段 + 公开有效来源（拒绝 stale / 私密来源 / late_delta / 跨域）
        code, payload = molo_chat._load_review_readonly(self.state_db, self.output_dir, self.date)
        self.assertEqual(code, 200)
        ctx = molo_chat._format_review_context(
            self.date, "work_base", payload["stages"]["work_base"], payload["todos"], verified_source_keys=work_keys
        )
        self.assertIn("跟进首样公差", ctx)
        self.assertNotIn("STALE_TODO_QUOTE", ctx)
        self.assertNotIn("PRIVATE_TODO_QUOTE", ctx)
        self.assertNotIn("LATE_TODO_QUOTE", ctx)
        self.assertNotIn("周末买菜", ctx)

        # 破坏 labels 表模拟隐私表读取故障 -> 必须 fail-closed：原话为空且所有待办（含 PRIVATE_TODO_QUOTE）一律禁发！
        yconn = sqlite3.connect(str(self.yuyin_db))
        yconn.execute("drop table labels")
        yconn.commit()
        yconn.close()
        tr_fail, keys_fail = molo_chat._load_public_transcript_excerpts(
            self.yuyin_db, self.state_db, self.date, "work_base", cfg=cfg
        )
        self.assertEqual(tr_fail, "")
        self.assertIsNone(keys_fail)
        ctx_fail = molo_chat._format_review_context(
            self.date, "work_base", payload["stages"]["work_base"], payload["todos"], verified_source_keys=keys_fail
        )
        self.assertNotIn("PRIVATE_TODO_QUOTE", ctx_fail)
        self.assertNotIn("跟进首样公差", ctx_fail)

    def test_02_zero_write_to_production_db(self) -> None:
        # 1) 不存在的 state_db：读取后仍不存在，绝不创建
        code, _ = molo_chat._load_review_readonly(self.state_db, self.output_dir, self.date)
        self.assertEqual(code, 404)
        self.assertFalse(self.state_db.exists())

        # 2) 空的只读 SQLite 文件：读取后表数量仍为 0（绝不 init_schema）
        sqlite3.connect(str(self.state_db)).close()
        os.chmod(self.state_db, 0o444)
        try:
            code2, _ = molo_chat._load_review_readonly(self.state_db, self.output_dir, self.date)
            self.assertEqual(code2, 404)
            chk = sqlite3.connect(f"file:{self.state_db}?mode=ro", uri=True)
            cnt = chk.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
            chk.close()
            self.assertEqual(cnt, 0)
        finally:
            os.chmod(self.state_db, 0o644)

    def test_03_superseded_deleted_and_revision_change_lock(self) -> None:
        # superseded_deleted 必须返回 404，绝不可提交或发送给模型
        self._seed_prod_day(work_status="superseded_deleted")
        captured: list[str] = []

        def runner(prov, prompt, cfg, timeout_sec, reg):
            captured.append(prompt)
            return 0, "ok", ""

        svc = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone": "Asia/Shanghai", "chat": {"daily_limit": 5}},
            output_dir_loader=lambda: self.output_dir,
            runner_fn=runner,
        )
        try:
            c0, b0 = svc.submit_message(self.date, "work_base", "codex", "问一下", "req_del_1")
            self.assertEqual(c0, 404)
            self.assertEqual(b0["error"], "review_stage_not_found")
            self.assertEqual(len(captured), 0)

            # 恢复 done 并完成第一轮
            sconn = sqlite3.connect(str(self.state_db))
            sconn.execute("update stage_runs set status='done' where date=? and stage='work_base'", (self.date,))
            sconn.commit()
            sconn.close()

            c1, b1 = svc.submit_message(self.date, "work_base", "codex", "OLD_SESSION_Q1", "req_rev_1")
            self.assertEqual(c1, 200)
            _wait_job(svc, b1["job"]["job_id"])

            # 模拟复盘重跑修改了 primary_json
            sconn = sqlite3.connect(str(self.state_db))
            sconn.execute(
                "update stage_runs set primary_hash='ph_w2', primary_json=? where date=? and stage='work_base'",
                (json.dumps({"headline": "新版重跑复盘"}, ensure_ascii=False), self.date),
            )
            sconn.commit()
            sconn.close()

            # 旧会话直接追问 -> 409 review_revision_changed，不混入旧历史
            c2, b2 = svc.submit_message(self.date, "work_base", "gemini", "第二问", "req_rev_2")
            self.assertEqual(c2, 409)
            self.assertEqual(b2["error"], "review_revision_changed")

            # 清空后基于新版可正常追问
            svc.clear_session(self.date, "work_base")
            c3, b3 = svc.submit_message(self.date, "work_base", "gemini", "新版第一问", "req_rev_3")
            self.assertEqual(c3, 200)
            _wait_job(svc, b3["job"]["job_id"])
            self.assertIn("新版重跑复盘", captured[-1])
            self.assertNotIn("OLD_SESSION_Q1", captured[-1])
        finally:
            svc.shutdown()

    def test_04_cancel_race_quota_refund_and_no_history_pollution(self) -> None:
        self._seed_prod_day()
        in_review_load = threading.Event()
        release_review_load = threading.Event()
        calls: list[tuple[str, str]] = []
        first_call = [True]

        def slow_review_loader(d: str):
            res = molo_chat._load_review_readonly(self.state_db, self.output_dir, d)
            if first_call[0]:
                first_call[0] = False
                in_review_load.set()
                release_review_load.wait(timeout=3.0)
            return res

        def runner(prov, prompt, cfg, timeout_sec, reg):
            calls.append((prov, prompt))
            return 0, f"{prov} 回答完成", ""

        # 用自定义 review_loader 复现：worker 正在加载复盘时收到 cancel
        svc = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone": "Asia/Shanghai", "chat": {"daily_limit": 5}},
            review_loader=lambda d: molo_chat._load_review_readonly(self.state_db, self.output_dir, d),
            runner_fn=runner,
        )
        try:
            # 替换成仅在 worker 执行期间卡顿的 loader
            svc._review_loader = slow_review_loader
            # 提交前先用无卡顿标志（submit_message 本身会调一次 _load_stage_review）
            first_call[0] = False
            c1, b1 = svc.submit_message(self.date, "work_base", "codex", "SHOULD_NOT_POLLUTE_GEMINI", "req_race_1")
            self.assertEqual(c1, 200)
            jid1 = b1["job"]["job_id"]
            # 等取消或直接取消：改为使用 production_busy 卡住 worker 更确定性地测试启动前取消竞态
            svc.shutdown()
        finally:
            svc.shutdown()

        # 确定性启动前取消竞态测试：production_busy 阻塞 worker，期间 cancel -> runner=0, quota=0, 不污染下轮 Gemini
        busy_flag = [True]
        busy_entered = threading.Event()
        calls.clear()

        def busy_fn() -> bool:
            if busy_flag[0]:
                busy_entered.set()
            return busy_flag[0]

        svc2 = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone": "Asia/Shanghai", "chat": {"daily_limit": 5}},
            output_dir_loader=lambda: self.output_dir,
            production_busy_fn=busy_fn,
            runner_fn=runner,
        )
        try:
            svc2.clear_session(self.date, "work_base")
            c1, b1 = svc2.submit_message(self.date, "work_base", "codex", "CANCELED_CODEX_PROMPT", "req_c_1")
            self.assertEqual(c1, 200)
            jid1 = b1["job"]["job_id"]
            self.assertTrue(busy_entered.wait(timeout=3.0))

            cc, cb = svc2.cancel_job(jid1)
            self.assertEqual(cc, 200)
            self.assertEqual(cb["job"]["status"], "canceled")
            busy_flag[0] = False
            time.sleep(0.2)

            # 1) runner 绝对没有被调用，配额绝对为 0
            self.assertEqual(len(calls), 0)
            _, s_after_cancel = svc2.get_session(self.date, "work_base")
            self.assertEqual(s_after_cancel["quota"]["used"], 0)

            # 2) 下一轮换 Gemini 提交 -> 历史里绝不能出现被取消的 CANCELED_CODEX_PROMPT
            c2, b2 = svc2.submit_message(self.date, "work_base", "gemini", "SECOND_CLEAN_GEMINI_Q", "req_c_2")
            self.assertEqual(c2, 200)
            done2 = _wait_job(svc2, b2["job"]["job_id"])
            self.assertEqual(done2["job"]["status"], "done")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], "gemini")
            self.assertNotIn("CANCELED_CODEX_PROMPT", calls[0][1])
            self.assertEqual(done2["quota"]["used"], 1)
        finally:
            svc2.shutdown()

    def test_05_worker_survives_auth_exception_and_idempotency_conflict(self) -> None:
        self._seed_prod_day()
        boom = [True]

        def flaky_auth(prov, cfg):
            if boom[0]:
                boom[0] = False
                raise RuntimeError("transient_verifier_crash")
            return True, "ok"

        svc = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone": "Asia/Shanghai", "chat": {"daily_limit": 5}},
            output_dir_loader=lambda: self.output_dir,
            auth_verifier=flaky_auth,
            runner_fn=lambda prov, prompt, cfg, t, reg: (0, "recovered ok", ""),
        )
        try:
            # 第 1 个任务触发 auth_verifier 异常 -> 必须落库 failed 且不扣额，且 worker 存活
            c1, b1 = svc.submit_message(self.date, "work_base", "codex", "会崩一次", "req_boom_1")
            self.assertEqual(c1, 200)
            res1 = _wait_job(svc, b1["job"]["job_id"])
            self.assertEqual(res1["job"]["status"], "failed")
            self.assertEqual(res1["quota"]["used"], 0)

            # 同 request_id 换模型 -> 409 idempotency_conflict
            cc, cb = svc.submit_message(self.date, "work_base", "gemini", "会崩一次", "req_boom_1")
            self.assertEqual(cc, 409)
            self.assertEqual(cb["error"], "idempotency_conflict")

            # 第 2 个任务必须正常由同一个 worker 完成
            c2, b2 = svc.submit_message(self.date, "work_base", "gemini", "恢复后正常提问", "req_ok_2")
            self.assertEqual(c2, 200)
            res2 = _wait_job(svc, b2["job"]["job_id"])
            self.assertEqual(res2["job"]["status"], "done")
            self.assertEqual(res2["reply_message"]["content"], "recovered ok")
        finally:
            svc.shutdown()

    def test_06_scheduler_lease_yield_and_cli_hardening(self) -> None:
        self._seed_prod_day()
        # 1) scheduler_lease 有效租约 -> _default_production_busy 必须返回 True
        sconn = sqlite3.connect(str(self.state_db))
        sconn.execute(
            "insert into scheduler_lease(lease_name,owner,fence_token,expires_ms,updated_ms) "
            "values('auto_review','worker-1',1,?,?)",
            (molo_chat._now_ms() + 60_000, molo_chat._now_ms()),
        )
        sconn.commit()
        sconn.close()
        self.assertTrue(molo_chat._default_production_busy(state_db_path=self.state_db))

        # 租约过期 -> False
        sconn = sqlite3.connect(str(self.state_db))
        sconn.execute("update scheduler_lease set expires_ms=1 where lease_name='auto_review'")
        sconn.commit()
        sconn.close()
        self.assertFalse(molo_chat._default_production_busy(state_db_path=self.state_db))

        # 2) 最小环境变量白名单：禁止继承各类付费 API Key 与 MOLO_TOKEN
        with mock.patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-bad",
                "CODEX_API_KEY": "sk-bad2",
                "OPENAI_API_BASE": "https://evil",
                "ANTHROPIC_API_KEY": "sk-ant",
                "GEMINI_API_KEY": "gm-bad",
                "GOOGLE_APPLICATION_CREDENTIALS": "/tmp/fake.json",
                "MOLO_TOKEN": "tok-secret",
            },
            clear=False,
        ):
            for prov in ("codex", "gemini"):
                env = molo_chat._build_chat_cli_env(prov)
                for forbidden in (
                    "OPENAI_API_KEY",
                    "CODEX_API_KEY",
                    "OPENAI_API_BASE",
                    "OPENAI_BASE_URL",
                    "ANTHROPIC_API_KEY",
                    "GEMINI_API_KEY",
                    "GOOGLE_API_KEY",
                    "GOOGLE_APPLICATION_CREDENTIALS",
                    "MOLO_TOKEN",
                ):
                    self.assertNotIn(forbidden, env)

        # 3) sandbox-exec 缺失时 Codex 与 Gemini 均必须拒绝运行
        with mock.patch("os.path.exists", return_value=False):
            rc_c, _, err_c = molo_chat._default_cli_runner("codex", "hi", {}, 30, lambda _p: None)
            rc_g, _, err_g = molo_chat._default_cli_runner("gemini", "hi", {}, 30, lambda _p: None)
            self.assertEqual((rc_c, err_c), (-2, "sandbox_exec_unavailable"))
            self.assertEqual((rc_g, err_g), (-2, "sandbox_exec_unavailable"))

        # 4) Seatbelt 路径转义含双引号 + 拦截自定义路径
        weird = self.root / 'quote"dir'
        weird.mkdir(exist_ok=True)
        sb = self.root / "test.sb"
        molo_chat._write_sandbox_profile(str(sb), str(self.root), "codex", extra_denied_paths=[weird])
        sb_txt = sb.read_text(encoding="utf-8")
        self.assertIn(r'quote\"dir', sb_txt)
        self.assertIn('localhost:4450', sb_txt)

        # 5) UTF-8 字节预算硬上限：即使第一条历史消息 50KB 也绝不超过 GEMINI_PROMPT_BUDGET
        huge_history = [{"role": "assistant", "provider": "codex", "content": "测" * 20000}]
        prompt = molo_chat.build_chat_prompt("复盘" * 5000, "原话" * 5000, huge_history, "提问", "gemini")
        self.assertLessEqual(len(prompt.encode("utf-8")), molo_chat.GEMINI_PROMPT_BUDGET)

    def test_07_real_http_handlers_in_molo_server(self) -> None:
        self._seed_prod_day()
        import molo_server

        svc = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone": "Asia/Shanghai", "chat": {"daily_limit": 5}},
            output_dir_loader=lambda: self.output_dir,
            runner_fn=lambda prov, prompt, cfg, t, reg: (0, f"{prov}:HTTP_OK", ""),
        )
        try:
            async def _flow():
                with mock.patch.object(molo_chat, "_CHAT_SVC", svc), mock.patch.object(molo_server, "DB_PATH", str(self.yuyin_db)):
                    r1 = make_mocked_request("GET", f"/v1/molo/chat/session?date={self.date}&stage=work_base")
                    resp1 = await molo_server.get_molo_chat_session(r1)
                    self.assertEqual(resp1.status, 200)
                    b1 = json.loads(resp1.text)
                    self.assertTrue(b1["has_review"])

                    class _JsonReq:
                        def __init__(self, data):
                            self._data = data
                        async def json(self):
                            return self._data

                    resp2 = await molo_server.post_molo_chat_messages(
                        _JsonReq({"date": self.date, "stage": "work_base", "provider": "gemini", "question": "总结一下", "request_id": "req_http_1"})
                    )
                    self.assertEqual(resp2.status, 200)
                    jid = json.loads(resp2.text)["job"]["job_id"]
                    _wait_job(svc, jid)

                    r3 = make_mocked_request("GET", f"/v1/molo/chat/job?job_id={jid}")
                    resp3 = await molo_server.get_molo_chat_job(r3)
                    self.assertEqual(resp3.status, 200)
                    self.assertEqual(json.loads(resp3.text)["reply_message"]["content"], "gemini:HTTP_OK")

                    resp4 = await molo_server.post_molo_chat_cancel(_JsonReq({"job_id": jid}))
                    self.assertEqual(resp4.status, 200)

                    resp5 = await molo_server.post_molo_chat_clear(_JsonReq({"date": self.date, "stage": "work_base"}))
                    self.assertEqual(resp5.status, 200)
                    self.assertTrue(json.loads(resp5.text)["cleared"])

            asyncio.run(_flow())
        finally:
            svc.shutdown()

    def test_08_posthoc_privacy_invalidation_spawn_refund_pgid_kill_and_orphan_reap(self) -> None:
        self._seed_prod_day()
        # 1) 事后把原本公开的 u1 标私密 -> review_revision 改变，旧会话历史被阻断（409 review_revision_changed）
        svc = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone_offset_hours": 8, "chat": {"daily_limit": 5}},
            output_dir_loader=lambda: self.output_dir,
            runner_fn=lambda prov, prompt, cfg, t, reg: (0, "引用了公差与交期", ""),
        )
        try:
            c1, b1 = svc.submit_message(self.date, "work_base", "codex", "第一轮", "req_priv_1")
            self.assertEqual(c1, 200)
            _wait_job(svc, b1["job"]["job_id"])

            # 事后在 yuyin.db 把 u1 (10:00-10:02) 标记为私密
            yconn = sqlite3.connect(str(self.yuyin_db))
            yconn.execute(
                "insert into labels(a_ms,b_ms,private) values(?,?,1)",
                (_ms(self.date, 9, 59), _ms(self.date, 10, 5)),
            )
            yconn.commit()
            yconn.close()

            c2, b2 = svc.submit_message(self.date, "work_base", "gemini", "第二轮", "req_priv_2")
            self.assertEqual(c2, 409)
            self.assertEqual(b2["error"], "review_revision_changed")
        finally:
            svc.shutdown()

        # 2) Popen 抛 FileNotFoundError -> failed 且自动退还额度（used == 0）
        def failing_spawn_runner(prov, prompt, cfg, t, reg):
            raise FileNotFoundError("missing_cli_bin")

        svc2 = molo_chat.ChatService(
            state_dir=self.state_dir,
            yuyin_db_path=self.yuyin_db,
            cfg_loader=lambda: {"timezone_offset_hours": 8, "chat": {"daily_limit": 5}},
            output_dir_loader=lambda: self.output_dir,
            runner_fn=failing_spawn_runner,
        )
        try:
            svc2.clear_session(self.date, "evening_base")
            c1, b1 = svc2.submit_message(self.date, "evening_base", "codex", "测试启动失败退额", "req_spawn_1")
            self.assertEqual(c1, 200)
            r1 = _wait_job(svc2, b1["job"]["job_id"])
            self.assertEqual(r1["job"]["status"], "failed")
            # 只有 test_08 第 1 步扣了 1 次，本次启动前失败绝不增加额度
            self.assertEqual(r1["quota"]["used"], 1)

            # 3) 模拟遗留 running 任务 -> _reap_orphaned_running_jobs 自动回收防永久卡死
            conn = svc2._connect()
            conn.execute("update chat_jobs set status='running' where job_id=?", (b1["job"]["job_id"],))
            conn.close()
            svc2._reap_orphaned_running_jobs()
            _, j_reaped = svc2.get_job(b1["job"]["job_id"])
            self.assertEqual(j_reaped["job"]["status"], "failed")
        finally:
            svc2.shutdown()

        # 4) 进程组强杀：子进程忽略 SIGTERM，父进程退出后子进程也必须被 _kill_proc_group 彻底清除
        script = (
            "import signal, subprocess, sys, time; "
            "c = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)']); "
            "print(c.pid, flush=True); "
            "time.sleep(30)"
        )
        p = subprocess.Popen(
            [sys.executable, "-c", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        child_pid_line = p.stdout.readline().strip()
        child_pid = int(child_pid_line)
        pgid = os.getpgid(p.pid)
        molo_chat._kill_proc_group(p, pgid=pgid)
        time.sleep(0.1)
        # 确认子进程已死
        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)


if __name__ == "__main__":
    unittest.main()
