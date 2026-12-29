#!/usr/bin/env python3
"""Molo 本地只读记忆 MCP Server 单元测试、隐私回归与真实磁盘 WAL / Stdio 端到端测试。"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

MCP_DIR = Path(__file__).resolve().parent
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

import molo_mcp


def _ms(date_str: str, hour: int, minute: int, sec: int = 0, ms: int = 0) -> int:
    tz = dt.timezone(dt.timedelta(hours=8))
    y, m, d = [int(x) for x in date_str.split("-")]
    return int(dt.datetime(y, m, d, hour, minute, sec, tzinfo=tz).timestamp() * 1000) + ms


class TestMoloMcp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_db = self.root / "molo_state.db"
        self.data_db = self.root / "molo.db"
        self.tz = dt.timezone(dt.timedelta(hours=8))
        self.today = dt.datetime.now(self.tz).date().isoformat()
        self.yesterday = (dt.datetime.now(self.tz).date() - dt.timedelta(days=1)).isoformat()

        self._orig_env = {
            k: os.environ.get(k)
            for k in ("MOLO_STATE_DB", "MOLO_DATA_DB", "MOLO_HOME", "MOLO_MATCH_OTHER", "MOLO_WORK_START", "MOLO_WORK_END")
        }
        os.environ["MOLO_STATE_DB"] = str(self.state_db)
        os.environ["MOLO_DATA_DB"] = str(self.data_db)
        os.environ["MOLO_HOME"] = str(self.root)
        os.environ["MOLO_MATCH_OTHER"] = "0.48"
        os.environ["MOLO_WORK_START"] = "08:30"
        os.environ["MOLO_WORK_END"] = "18:00"

        self._build_fixture_dbs()

    def tearDown(self):
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _build_fixture_dbs(self):
        sc = sqlite3.connect(self.state_db)
        sc.execute("PRAGMA journal_mode=WAL")
        sc.executescript(
            """
            CREATE TABLE stage_runs(
                run_key TEXT PRIMARY KEY, date TEXT, stage TEXT, status TEXT,
                primary_hash TEXT, primary_json TEXT, second_opinion_json TEXT, updated_ms INTEGER
            );
            CREATE TABLE periodic_reviews(
                period_key TEXT PRIMARY KEY, period_type TEXT, start_date TEXT, end_date TEXT,
                status TEXT, summary_json TEXT, updated_ms INTEGER
            );
            CREATE TABLE scene_cards(
                card_key TEXT PRIMARY KEY, date TEXT, a_ms INTEGER, b_ms INTEGER,
                stage TEXT, scene_name TEXT, title TEXT, gist TEXT,
                quote_text TEXT, quote_who TEXT, quote_t_ms INTEGER, good TEXT, improve TEXT
            );
            CREATE TABLE context_marks(
                mark_id TEXT PRIMARY KEY, date TEXT, start_ms INTEGER, end_ms INTEGER,
                tag TEXT, location TEXT, title TEXT, note TEXT, exclude_from_review INTEGER
            );
            CREATE TABLE speaker_personas(
                speaker_id TEXT PRIMARY KEY, display_name TEXT, relation TEXT,
                persona_note TEXT, aliases_json TEXT, voice_enrolled INTEGER
            );
            CREATE TABLE playbook_cards(
                card_id TEXT PRIMARY KEY, display_category TEXT, date TEXT, topic TEXT,
                title TEXT, insight TEXT, actionable_rule TEXT, source_key TEXT,
                source_quote TEXT, status TEXT, is_principle INTEGER, evidence_count INTEGER, created_ms INTEGER, evidence_json TEXT
            );
            CREATE TABLE todos(
                todo_id TEXT PRIMARY KEY, date TEXT, category TEXT, owner TEXT,
                commitment_level TEXT, source_key TEXT, source_time_ms INTEGER,
                source_quote TEXT, title TEXT, due_date TEXT, due_time TEXT, status TEXT
            );
            CREATE TABLE utterance_ledger(
                date TEXT, source_key TEXT, device TEXT, start_ms INTEGER, end_ms INTEGER,
                who TEXT, text TEXT, hide INTEGER, low INTEGER, category TEXT, status TEXT
            );
            """
        )

        sc.executemany(
            "INSERT INTO speaker_personas VALUES(?,?,?,?,?,?)",
            [
                ("spk_alpha", "张明", "exec_boss", "看重结论先行与项目节点", json.dumps(["张总", "老张"], ensure_ascii=False), 1),
                ("spk_partner", "女朋友", "partner", "私密备注：下班先共情", "[]", 1),
            ],
        )

        work_json = json.dumps(
            {
                "headline": "完成核心服务架构方案评审",
                "highlights": ["明确周五前交付第一版压测报告"],
                "tech_and_project": ["缓存过期时间调整到 520 秒"],
                "communication_and_org": ["向张总汇报开发进度与瓶颈"],
                "growth_insights": ["评审会先亮测试数据再给结论"],
            },
            ensure_ascii=False,
        )
        evening_json = json.dumps(
            {
                "life_headline": "晚间居家复盘与散步",
                "work_supplement": ["晚上补发了接口参数表邮件"],
                "social_playbook": ["跨部门对齐先确认对方核心关切"],
                "relationship_coach": [{"scene": "家", "quote": "今晚吃啥", "needs": "放松", "better_phrasing": "直接提两个选项", "source_key": "dev1:1:2"}],
            },
            ensure_ascii=False,
        )
        sc.executemany(
            "INSERT INTO stage_runs VALUES(?,?,?,?,?,?,?,?)",
            [
                ("r1", self.yesterday, "work_base", "done", "h1", work_json, None, 100),
                ("r2", self.yesterday, "evening_base", "done", "h2", evening_json, None, 200),
            ],
        )
        sc.execute(
            "INSERT INTO periodic_reviews VALUES(?,?,?,?,?,?,?)",
            (
                "2026-W52",
                "weekly",
                self.yesterday,
                self.today,
                "done",
                json.dumps(
                    {
                        "headline": "混合标题：本周推进项目方案并陪伴侣过节",
                        "work_summary": ["完成首轮集成测试"],
                        "life_and_social": ["生活平稳"],
                        "growth_wins": ["工作和亲密沟通都有成长"],
                        "next_period_focus": ["推进下周评审"],
                    },
                    ensure_ascii=False,
                ),
                100,
            ),
        )

        t_work1 = _ms(self.yesterday, 10, 0)
        t_work2 = _ms(self.yesterday, 10, 1)
        t_work3 = _ms(self.yesterday, 10, 2)
        t_dup = _ms(self.yesterday, 10, 3)
        t_passerby = _ms(self.yesterday, 17, 38)
        t_borderline = _ms(self.yesterday, 17, 40)   # score 0.4799 (< 0.48)
        t_excluded = _ms(self.yesterday, 12, 30)
        t_point_ok = _ms(self.yesterday, 13, 30)     # 快捷打点 12:50 后 40 分钟，不应被误屏蔽
        t_private = _ms(self.yesterday, 15, 0)
        t_life = _ms(self.yesterday, 20, 30)
        t_hidden_utt = _ms(self.yesterday, 11, 0)
        t_low_utt = _ms(self.yesterday, 11, 5)
        t_cleared_me = _ms(self.yesterday, 11, 10)
        t_cross_mid = _ms(self.today, 0, 10)         # 被昨夜跨午夜排除标记覆盖
        t_today_work = _ms(self.today, 9, 30)
        t_today_rel = _ms(self.today, 10, 15)        # 全天出差 + 局部亲密标记重叠 -> 必须判为 life

        sc.executemany(
            "INSERT INTO scene_cards VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                # 真实引擎常写显示名 "张明" 而非 speaker_id
                ("sc1", self.yesterday, t_work1, t_work3 + 5000, "work_base", "评审会", "项目方案评审", "讨论520秒缓存策略", "周五前给测试报告", "张明", t_work2, "数据扎实", "提前发纪要"),
                # 低分误认路人关联的场景卡，不应归入张明
                ("sc_low", self.yesterday, t_passerby, t_passerby + 5000, "work_base", "路边", "偶遇闲聊", "路边聊天", "这台相机得多少钱", "spk_alpha", t_passerby, "", ""),
                ("sc2", self.yesterday, t_life, t_life + 60000, "evening_base", "居家", "晚间聊天", "讨论周末安排", "周末去公园", "女朋友", t_life, "", ""),
            ],
        )
        sc.executemany(
            "INSERT INTO context_marks VALUES(?,?,?,?,?,?,?,?,?)",
            [
                ("mk_ent", self.yesterday, _ms(self.yesterday, 12, 25), _ms(self.yesterday, 12, 40), "entertainment", "", "刷视频", "", 1),
                # 无 end_ms 的快捷排除打点（12:50 -> 只屏蔽 15 分钟到 13:05，不吞掉 13:30）
                ("mk_pt", self.yesterday, _ms(self.yesterday, 12, 50), None, "entertainment", "", "短打点", "", 1),
                # 跨午夜排除标记（昨晚 23:50 到今天 00:30）
                ("mk_mid", self.yesterday, _ms(self.yesterday, 23, 50), _ms(self.today, 0, 30), "entertainment", "", "跨夜视频", "", 1),
                # 今日全天出差 + 10:00-10:30 局部亲密关系
                ("mk_trip", self.today, _ms(self.today, 0, 0), _ms(self.today, 23, 59, 59, 999), "business_trip", "", "出差", "", 0),
                ("mk_rel", self.today, _ms(self.today, 10, 0), _ms(self.today, 10, 30), "relationship", "", "私聊", "", 0),
            ],
        )

        sc.executemany(
            "INSERT INTO playbook_cards VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("pb_w_active", "work", self.yesterday, "汇报", "结论先行原则", "领导只看关键瓶颈", "先说结论和数据再展开过程", f"dev1:{t_work1}:{t_work1+3000}", "结论先行", "active", 1, 1, 100, "[]"),
                # 截断超过 40 条证据（evidence_count > len(ev_list)）的精炼卡无法核验全部来源 -> fail-closed 拦截
                ("pb_w_trunc", "work", self.yesterday, "汇报", "截断来源卡片", "来源被截断", "不应放行", None, "截断证据", "active", 1, 41, 102, json.dumps([{"card_id": "pb_w_active", "date": self.yesterday}] * 40)),
                # 指向已删除/缺失子卡或缺失 ledger 的卡片 -> fail-closed 拦截
                ("pb_w_missing_child", "work", self.yesterday, "汇报", "缺失子卡卡片", "子卡不存在", "不应放行", None, "子卡缺失", "active", 1, 1, 103, json.dumps([{"card_id": "pb_nonexistent"}])),
                ("pb_w_missing_ledger", "work", self.yesterday, "汇报", "缺失账本卡片", "账本已删", "不应放行", f"dev1:{t_work1 + 999999}:{t_work1 + 1002999}", "账本缺失", "active", 0, 1, 104, "[]"),
                # 来源落入私密标签区间的卡片必须屏蔽
                ("pb_w_priv", "work", self.yesterday, "汇报", "私密来源卡片", "不应出现", "不应出现", f"dev1:{t_private}:{t_private+3000}", "私密内容", "active", 0, 1, 105, "[]"),
                # 精炼卡 source_key=NULL，真实引擎在 evidence_json 里存的是子卡 card_id（指向已 merged 的私密子卡）
                ("pb_w_merged_priv", "work", self.yesterday, "汇报", "已合并私密子卡", "私密", "私密", f"dev1:{t_private}:{t_private+3000}", "私密原话", "merged", 0, 1, 95, "[]"),
                ("pb_w_ev_priv", "work", self.yesterday, "汇报", "精炼卡含私密证据", "不应出现", "不应出现", None, "精炼私密", "active", 1, 2, 106, json.dumps([{"card_id": "pb_w_merged_priv", "date": self.yesterday, "title": "已合并私密子卡"}])),
                ("pb_w_merged", "work", self.yesterday, "汇报", "已被合并的旧草稿", "旧内容", "旧规则", "", "", "merged", 0, 1, 90, "[]"),
                ("pb_w_dismissed", "work", self.yesterday, "汇报", "已驳回卡片", "噪声", "噪声", "", "", "dismissed", 0, 1, 80, "[]"),
                ("pb_s_active", "social", self.yesterday, "跨部门", "对齐交付节点", "口头承诺留痕", "会后发文字确认交付时间", f"dev1:{t_work1}:{t_work1+3000}", "对齐节点", "active", 0, 1, 110, "[]"),
                ("pb_s_life_src", "social", self.yesterday, "饭局", "生活来源社交经验", "生活场景", "生活技巧", f"dev1:{t_life}:{t_life+3000}", "生活饭局", "active", 0, 1, 115, "[]"),
                ("pb_w_life_src", "work", self.yesterday, "复盘", "生活来源误归工作卡", "生活场景", "不应出现在work", f"dev1:{t_life}:{t_life+3000}", "生活原话误入work", "active", 0, 1, 116, "[]"),
                ("pb_w_hidden_src", "work", self.yesterday, "复盘", "隐藏来源卡片", "已隐藏", "不应出现", f"dev1:{t_hidden_utt}:{t_hidden_utt+3000}", "隐藏原话", "active", 0, 1, 117, "[]"),
                ("pb_r_approved", "relationship", self.yesterday, "伴侣", "先共情再给方案", "下班累时别讲道理", "先倾听再提选项", "", "", "approved", 0, 1, 120, "[]"),
                ("pb_r_pending", "relationship", self.yesterday, "伴侣", "未审批亲密草稿", "待审核", "待审核", "", "", "pending", 0, 1, 130, "[]"),
            ],
        )

        sc.executemany(
            "INSERT INTO todos VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("td_w_synced", self.yesterday, "work", "me", "explicit_me", f"dev1:{t_work2}:{t_work2+4000}", t_work2, "我周五前把张总要的项目方案报告发出来", "提交项目方案测试报告给张总", self.today, "07:30", "synced"),
                ("td_w_cand", self.yesterday, "work", "me", "candidate", f"dev1:{t_work3}:{t_work3+4000}", t_work3, "回头看看要不要买新服务器", "评估采购新测试机", self.today, "07:30", "candidate"),
                ("td_l_synced", self.yesterday, "life", "me", "explicit_me", f"dev1:{t_life}:{t_life+3000}", t_life, "明天记得买牛奶", "买牛奶", self.today, "07:30", "synced"),
                # work 待办但来源 ledger 是 life -> work 范围下必须排除
                ("td_cross_life", self.yesterday, "work", "me", "explicit_me", f"dev1:{t_life}:{t_life+3000}", t_life, "生活原话误标成工作", "不应出现在work", self.today, "07:30", "synced"),
                # 带 #1 重复后缀且第 2-3 秒落入私密区间的待办 -> 必须排除
                ("td_priv_dup", self.yesterday, "work", "me", "explicit_me", f"dev1:{t_private-2000}:{t_private+3000}#1", t_private - 2000, "私密时段内容", "私密待办不应出现", self.today, "07:30", "synced"),
            ],
        )

        sc.executemany(
            "INSERT INTO utterance_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [
                (self.yesterday, f"dev1:{t_work1}:{t_work1+3000}", "dev1", t_work1, t_work1 + 3000, "me", "张总，项目方案 520 秒缓存准备好了", 0, 0, "work", "active"),
                (self.yesterday, f"dev1:{t_work2}:{t_work2+4000}", "dev1", t_work2, t_work2 + 4000, "spk_alpha", "好的，周五前把项目方案测试报告发给我", 0, 0, "work", "active"),
                (self.yesterday, f"dev1:{t_work3}:{t_work3+4000}", "dev1", t_work3, t_work3 + 4000, "other", "收到，周四晚上先跑完压测", 0, 0, "work", "active"),
                # 带 #1 重复后缀的合法工作原话
                (self.yesterday, f"dev1:{t_dup}:{t_dup+3000}#1", "dev1", t_dup, t_dup + 3000, "me", "重复键记录的项目方案补充说明", 0, 0, "work", "active"),
                # 声纹低置信度误认（0.405 < 0.48）和边界浮点（0.4799 < 0.48）
                (self.yesterday, f"dev1:{t_passerby}:{t_passerby+5000}", "dev1", t_passerby, t_passerby + 5000, "spk_alpha", "这台相机得多少钱？两万多一台", 0, 0, "work", "active"),
                (self.yesterday, f"dev1:{t_borderline}:{t_borderline+4000}", "dev1", t_borderline, t_borderline + 4000, "spk_alpha", "边界零点四七九九路人发言", 0, 0, "work", "active"),
                # exclude_from_review=1 区间句子
                (self.yesterday, f"dev1:{t_excluded}:{t_excluded+3000}", "dev1", t_excluded, t_excluded + 3000, "other", "短视频里提到项目方案广告", 0, 0, "work", "active"),
                # 12:50 快捷打点 15 分钟后的正常句子（13:30，应保留）
                (self.yesterday, f"dev1:{t_point_ok}:{t_point_ok+3000}", "dev1", t_point_ok, t_point_ok + 3000, "me", "下午一点半正常讨论项目方案", 0, 0, "work", "active"),
                # labels.private=1 区间句子
                (self.yesterday, f"dev1:{t_private}:{t_private+3000}", "dev1", t_private, t_private + 3000, "me", "私密对话里的项目方案秘密", 0, 0, "work", "active"),
                # hide=1 和 low=1，且在 utt 中存在高 conf 对应记录（验证不会被 utt 复活！）
                (self.yesterday, f"dev1:{t_hidden_utt}:{t_hidden_utt+3000}", "dev1", t_hidden_utt, t_hidden_utt + 3000, "me", "被隐藏的项目方案噪声", 1, 0, "work", "active"),
                (self.yesterday, f"dev1:{t_low_utt}:{t_low_utt+3000}", "dev1", t_low_utt, t_low_utt + 3000, "me", "低质量生活项目方案", 0, 1, "life", "active"),
                # ledger 里曾标为 me，但 molo.db 最新已清成 NULL
                (self.yesterday, f"dev1:{t_cleared_me}:{t_cleared_me+3000}", "dev1", t_cleared_me, t_cleared_me + 3000, "me", "声纹已被清除的旧句", 0, 0, "work", "active"),
                # life 句子
                (self.yesterday, f"dev1:{t_life}:{t_life+3000}", "dev1", t_life, t_life + 3000, "spk_partner", "晚上回家煮面条吧", 0, 0, "life", "active"),
            ],
        )
        sc.commit()
        sc.close()

        dc = sqlite3.connect(self.data_db)
        dc.execute("PRAGMA journal_mode=WAL")
        dc.executescript(
            """
            CREATE TABLE utt(
                id INTEGER PRIMARY KEY, device TEXT, start_ms INTEGER, end_ms INTEGER,
                text TEXT, who TEXT, score REAL, conf REAL, flags TEXT
            );
            CREATE TABLE checks(
                device TEXT, start_ms INTEGER, end_ms INTEGER, orig TEXT,
                verdict TEXT, fixed TEXT, fixed_who TEXT, pick TEXT
            );
            CREATE TABLE labels(
                id INTEGER PRIMARY KEY, a_ms INTEGER, b_ms INTEGER, private INTEGER, updated_ms INTEGER
            );
            """
        )
        dc.executemany(
            "INSERT INTO utt VALUES(?,?,?,?,?,?,?,?,?)",
            [
                (1, "dev1", t_work1, t_work1 + 3000, "张总，项目方案 520 秒缓存准备好了", "me", 0.72, 0.92, ""),
                (2, "dev1", t_work2, t_work2 + 4000, "好的，周五前把项目方案测试报告发给我", "spk_alpha", 0.74, 0.91, ""),
                (3, "dev1", t_work3, t_work3 + 4000, "收到，周四晚上先跑完压测", "other", 0.20, 0.90, ""),
                (4, "dev1", t_passerby, t_passerby + 5000, "这台相机得多少钱？两万多一台", "spk_alpha", 0.405, 0.81, ""),
                (5, "dev1", t_borderline, t_borderline + 4000, "边界零点四七九九路人发言", "spk_alpha", 0.4799, 0.85, ""),
                (6, "dev1", t_hidden_utt, t_hidden_utt + 3000, "被隐藏的项目方案噪声", "me", 0.80, 0.98, ""),
                (7, "dev1", t_low_utt, t_low_utt + 3000, "低质量生活项目方案", "me", 0.70, 0.75, ""),
                (8, "dev1", t_cleared_me, t_cleared_me + 3000, "声纹已被清除的旧句", None, None, 0.90, ""),
                # 今日跨午夜排除标记内的句子（应屏蔽）
                (9, "dev1", t_cross_mid, t_cross_mid + 3000, "跨午夜排除的项目方案", "me", 0.70, 0.92, ""),
                # 今日实时工作转写（故意插两条相同 dev+start_ms 验证自身去重！）
                (10, "dev1", t_today_work, t_today_work + 4000, "今天早会刚确认项目方案单号是 A09", "me", 0.75, 0.93, ""),
                (11, "dev1", t_today_work, t_today_work + 4000, "今天早会刚确认项目方案单号是 A09", "me", 0.75, 0.93, ""),
                # 今日全天出差 + 局部亲密标记重叠 -> 必须归为 life，默认 work 不返回！
                (12, "dev1", t_today_rel, t_today_rel + 4000, "出差间隙和伴侣私聊项目方案", "spk_partner", 0.80, 0.95, ""),
                # 今日低质量 conf < 0.7 应过滤
                (13, "dev1", t_today_work + 10000, t_today_work + 12000, "听不清的项目方案杂音", "other", 0.12, 0.60, ""),
            ],
        )
        # 人工把 t_work3 从 other 改为 me，并修正文本
        dc.execute(
            "INSERT INTO checks VALUES(?,?,?,?,?,?,?,?)",
            ("dev1", t_work3, t_work3 + 4000, "原字", "bad", "收到，周四晚上先跑完压测和回归测试", "me", ""),
        )
        # 私密区间标签 [t_private, t_private + 10000]（updated_ms=50 早于 stage_runs updated_ms=100 表示复盘已处理过该私密段）
        dc.execute("INSERT INTO labels VALUES(?,?,?,?,?)", (1, t_private, t_private + 10000, 1, 50))
        dc.commit()
        dc.close()

    def test_fail_closed_when_privacy_db_or_table_missing(self):
        # 缺失 molo.db（含 labels 私密表）时，所有读取工具必须 fail-closed 拒绝返回受保护数据
        orig = os.environ["MOLO_DATA_DB"]
        os.environ["MOLO_DATA_DB"] = str(self.root / "nonexistent_molo.db")
        try:
            r1 = molo_mcp.search_transcripts(query="项目方案", start_date=self.yesterday, end_date=self.today)
            self.assertIn("error", r1)
            self.assertEqual(r1["hits"], [])
            r2 = molo_mcp.get_todos(start_date=self.yesterday, end_date=self.today)
            self.assertIn("error", r2)
            self.assertEqual(r2["todos"], [])
            r3 = molo_mcp.query_playbook()
            self.assertIn("error", r3)
            self.assertEqual(r3["cards"], [])
        finally:
            os.environ["MOLO_DATA_DB"] = orig

    def test_strict_readonly_and_real_disk_wal_concurrent_visibility(self):
        with molo_mcp._open_ro(self.state_db) as conn:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM todos")
        # 真实磁盘 WAL 并发写入可见性：写连接提交后，MCP 新短事务立即可见且不阻塞
        t_new = _ms(self.today, 9, 45)
        wcon = sqlite3.connect(self.data_db)
        wcon.execute("INSERT INTO utt VALUES(99, 'dev1', ?, ?, '并发WAL刚写入的新项目方案', 'me', 0.85, 0.95, '')", (t_new, t_new + 3000))
        wcon.commit()
        wcon.close()
        res = molo_mcp.search_transcripts(query="并发WAL", start_date=self.today, end_date=self.today)
        self.assertEqual(len(res["hits"]), 1)

    def test_get_reviews_work_isolation_and_full_day_exclude(self):
        r_work = molo_mcp.get_reviews(start_date=self.yesterday, end_date=self.today)
        self.assertEqual(len(r_work["days"]), 1)
        day = r_work["days"][0]
        self.assertIn("work", day)
        self.assertNotIn("life_headline", day)
        # 周期复盘 work 模式不返回混合了生活的 headline / growth_wins / next_period_focus
        pr = r_work["periodic_reviews"][0]
        self.assertNotIn("headline", pr)
        self.assertNotIn("growth_wins", pr)
        self.assertNotIn("next_period_focus", pr)
        self.assertEqual(pr["work_summary"], ["完成首轮集成测试"])

        # 补打全天排除标记后，昨日复盘与覆盖昨日的周期复盘都必须被屏蔽
        sc = sqlite3.connect(self.state_db)
        sc.execute(
            "INSERT INTO context_marks VALUES('mk_fullday', ?, ?, ?, 'entertainment', '', '全天屏蔽', '', 1)",
            (self.yesterday, _ms(self.yesterday, 0, 0), _ms(self.yesterday, 23, 59, 59, 999)),
        )
        sc.commit()
        sc.close()
        r_after = molo_mcp.get_reviews(start_date=self.yesterday, end_date=self.today)
        self.assertEqual(r_after["days"], [])
        self.assertEqual(r_after["periodic_reviews"], [])

    def test_get_todos_and_playbook_privacy_and_scope(self):
        r_def = molo_mcp.get_todos(start_date=self.yesterday, end_date=self.today)
        self.assertEqual([t["todo_id"] for t in r_def["todos"]], ["td_w_synced"])

        r_cand = molo_mcp.get_todos(start_date=self.yesterday, end_date=self.today, include_candidates=True)
        ids = [t["todo_id"] for t in r_cand["todos"]]
        self.assertEqual(ids, ["td_w_synced", "td_w_cand"])
        self.assertNotIn("td_cross_life", ids)
        self.assertNotIn("td_priv_dup", ids)

        r_pb = molo_mcp.query_playbook(category="all")
        pb_ids = {c["card_id"] for c in r_pb["cards"]}
        self.assertEqual(pb_ids, {"pb_w_active", "pb_s_active", "pb_s_life_src", "pb_w_life_src", "pb_r_approved"})
        self.assertNotIn("pb_w_priv", pb_ids)
        self.assertNotIn("pb_w_ev_priv", pb_ids)
        self.assertNotIn("pb_w_hidden_src", pb_ids)
        self.assertNotIn("pb_w_trunc", pb_ids)
        self.assertNotIn("pb_w_missing_child", pb_ids)
        self.assertNotIn("pb_w_missing_ledger", pb_ids)

        r_pb_work = molo_mcp.query_playbook(category="work")
        self.assertEqual([c["card_id"] for c in r_pb_work["cards"]], ["pb_w_active"])

    def test_force_work_scope_and_late_private_label_blocks_stale_reviews(self):
        # 1. MOLO_FORCE_SCOPE=work（工位远程硬锁）下主动传 life/all/relationship 均被服务端拒绝
        os.environ["MOLO_FORCE_SCOPE"] = "work"
        try:
            self.assertIn("error", molo_mcp.get_reviews(scope="all"))
            self.assertIn("error", molo_mcp.search_transcripts(query="面条", scope="life"))
            self.assertIn("error", molo_mcp.get_person_brief(person="女朋友", scope="all"))
            self.assertIn("error", molo_mcp.query_playbook(category="relationship"))
            # 强制 work 模式下，即便伴侣发言被归为 work 或出现在 work 场景卡，也绝不泄露其显示名与 speaker_id
            sc_p = sqlite3.connect(self.state_db)
            t_pwork = _ms(self.yesterday, 10, 5)
            sc_p.execute(
                "INSERT INTO utterance_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (self.yesterday, f"dev1:{t_pwork}:{t_pwork+3000}", "dev1", t_pwork, t_pwork + 3000, "spk_partner", "提醒你带好项目方案资料", 0, 0, "work", "active"),
            )
            sc_p.execute(
                "INSERT INTO scene_cards VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("sc_pwork", self.yesterday, t_pwork, t_pwork + 4000, "work_base", "提醒", "出发前提醒", "带资料", "带好资料", "spk_partner", t_pwork, "", ""),
            )
            sc_p.commit()
            sc_p.close()

            r_ps = molo_mcp.search_transcripts(query="提醒你带好", start_date=self.yesterday, end_date=self.yesterday, scope="work")
            self.assertEqual(len(r_ps["hits"]), 1)
            self.assertEqual(r_ps["hits"][0]["speaker"], "别人")
            self.assertEqual(r_ps["hits"][0]["speaker_id"], "other")

            r_pctx = molo_mcp.get_transcript_context(source_key=f"dev1:{t_pwork}:{t_pwork+3000}", before=1, after=1, scope="work")
            self.assertTrue(r_pctx["anchor_found"])
            self.assertTrue(all(c["speaker"] != "女朋友" for c in r_pctx["context"]))

            r_prev = molo_mcp.get_reviews(start_date=self.yesterday, end_date=self.yesterday, scope="work")
            all_qws = [c["quote_who"] for d in r_prev["days"] for c in d.get("scene_cards", [])]
            self.assertNotIn("女朋友", all_qws)
            self.assertNotIn("spk_partner", all_qws)

            # 强制 work 模式下，模糊查询命中伴侣称呼子串与普通未知词走完全相同文本分支（无存在性探测差异）
            r_partner_brief = molo_mcp.get_person_brief(person="女朋", days=7, scope="work")
            self.assertFalse(r_partner_brief["found"])
            self.assertNotIn("display_name", r_partner_brief)
            self.assertNotIn("restricted_by_scope", r_partner_brief)
            self.assertNotIn("女朋友", r_partner_brief.get("available_personas", []))

            r_partner_search = molo_mcp.search_transcripts(speaker="女朋", start_date=self.yesterday, end_date=self.today, scope="work")
            self.assertEqual(r_partner_search["hits"], [])
            self.assertEqual(r_partner_search["speaker_resolved"], "女朋")

            # 强制 work 模式下 query_playbook(work_and_social) 均过滤生活/隐藏/截断/缺失来源卡片
            r_pb_forced = molo_mcp.query_playbook(category="work_and_social")
            forced_ids = {c["card_id"] for c in r_pb_forced["cards"]}
            self.assertEqual(forced_ids, {"pb_w_active", "pb_s_active"})

            # work 人物简报与 work 强制模式下的 social 均过滤生活来源卡片
            r_alpha = molo_mcp.get_person_brief(person="张总", days=7, scope="work")
            tip_ids = {t["card_id"] for t in r_alpha["playbook_tips"]}
            self.assertNotIn("pb_s_life_src", tip_ids)
            self.assertNotIn("pb_w_life_src", tip_ids)
            self.assertNotIn("pb_w_hidden_src", tip_ids)
            self.assertNotIn("pb_w_ev_priv", tip_ids)
        finally:
            os.environ.pop("MOLO_FORCE_SCOPE", None)

        # 2. 复盘生成后（updated_ms=100）事后补打一条局部 private=1 标签（updated_ms=999）-> 自动拦截旧日/周复盘防回流！
        dc = sqlite3.connect(self.data_db)
        t_late = _ms(self.yesterday, 16, 0)
        dc.execute("INSERT INTO labels VALUES(2, ?, ?, 1, 999)", (t_late, t_late + 60000))
        dc.commit()
        dc.close()
        r_after = molo_mcp.get_reviews(start_date=self.yesterday, end_date=self.today)
        self.assertEqual(r_after["days"], [])
        self.assertEqual(r_after["periodic_reviews"], [])

    def test_search_transcripts_all_guards_and_keyset_pagination(self):
        # 1. hide/low 不复活、跨午夜排除、15分钟打点不误伤、局部 relationship 覆盖全天出差、实时去重
        r = molo_mcp.search_transcripts(query="项目方案", start_date=self.yesterday, end_date=self.today)
        texts = [h["text"] for h in r["hits"]]
        self.assertEqual(sum("A09" in t for t in texts), 1)
        self.assertTrue(any("下午一点半正常讨论" in t for t in texts))
        self.assertTrue(any("重复键记录" in t for t in texts))
        for forbidden in ("广告", "秘密", "被隐藏", "低质量生活", "跨午夜排除", "伴侣私聊", "杂音"):
            self.assertFalse(any(forbidden in t for t in texts), f"不应出现: {forbidden}")

        # 2. 0.405 与 0.4799（未四舍五入）均被屏蔽，不归入张总
        r_alpha = molo_mcp.search_transcripts(speaker="张总", start_date=self.yesterday, end_date=self.today)
        self.assertEqual(r_alpha["skipped_low_confidence_speaker_matches"], 2)
        alpha_texts = [h["text"] for h in r_alpha["hits"]]
        self.assertFalse(any("相机" in t or "零点四七九九" in t for t in alpha_texts))

        # 3. checks.fixed_who 把 other 覆盖为 me，且 utt.who=NULL 清除后不再搜到旧 me
        r_me = molo_mcp.search_transcripts(speaker="me", start_date=self.yesterday, end_date=self.yesterday)
        me_texts = [h["text"] for h in r_me["hits"]]
        self.assertTrue(any("回归测试" in t for t in me_texts))
        self.assertFalse(any("声纹已被清除" in t for t in me_texts))

        # 4. 稳定 keyset 分页 + 末页不误报 truncated + 并发新增不重复翻页
        p1 = molo_mcp.search_transcripts(query="项目方案", start_date=self.yesterday, end_date=self.today, limit=2)
        self.assertEqual(len(p1["hits"]), 2)
        self.assertTrue(p1["truncated"])
        self.assertIn("next_cursor", p1)
        p1_keys = {h["source_key"] for h in p1["hits"]}

        # 并发插入更新的一条今天记录
        t_newer = _ms(self.today, 9, 55)
        wcon = sqlite3.connect(self.data_db)
        wcon.execute("INSERT INTO utt VALUES(101, 'dev1', ?, ?, '新增的项目方案最新进展', 'me', 0.85, 0.95, '')", (t_newer, t_newer + 3000))
        wcon.commit()
        wcon.close()

        p2 = molo_mcp.search_transcripts(query="项目方案", start_date=self.yesterday, end_date=self.today, limit=10, cursor=p1["next_cursor"])
        p2_keys = {h["source_key"] for h in p2["hits"]}
        self.assertTrue(p1_keys.isdisjoint(p2_keys))
        self.assertFalse(p2["truncated"])
        self.assertNotIn("next_cursor", p2)

    def test_context_dup_key_strict_anchor_and_symmetric_trim(self):
        # 1. 支持 #1 重复键
        t_dup = _ms(self.yesterday, 10, 3)
        r_dup = molo_mcp.get_transcript_context(source_key=f"dev1:{t_dup}:{t_dup+3000}#1", before=1, after=1)
        self.assertTrue(r_dup["anchor_found"])
        self.assertTrue(any(c["is_anchor"] for c in r_dup["context"]))

        # 2. 私密锚点绝不静默替换成 2 分钟内其他句子
        t_priv = _ms(self.yesterday, 15, 0)
        r_priv = molo_mcp.get_transcript_context(source_key=f"dev1:{t_priv}:{t_priv+3000}", before=2, after=2)
        self.assertFalse(r_priv["anchor_found"])
        self.assertEqual(r_priv["context"], [])

        # 3. 插入 40 条长句子验证截断时锚点始终保留在结果中
        sc = sqlite3.connect(self.state_db)
        base_t = _ms(self.yesterday, 14, 0)
        for i in range(40):
            ts = base_t + i * 5000
            sc.execute(
                "INSERT INTO utterance_ledger VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (self.yesterday, f"dev1:{ts}:{ts+4000}", "dev1", ts, ts + 4000, "me", f"第{i}句长文本" + "数据" * 120, 0, 0, "work", "active"),
            )
        sc.commit()
        sc.close()
        anchor_ts = base_t + 35 * 5000
        r_ctx = molo_mcp.get_transcript_context(source_key=f"dev1:{anchor_ts}:{anchor_ts+4000}", before=30, after=5)
        self.assertTrue(r_ctx["anchor_found"])
        self.assertTrue(r_ctx["truncated"])
        self.assertTrue(any(c["is_anchor"] for c in r_ctx["context"]))
        self.assertLessEqual(len(json.dumps(r_ctx, ensure_ascii=False)), molo_mcp.DEFAULT_MAX_CHARS + 200)

    def test_person_brief_partner_shield_and_scene_display_name(self):
        # 1. 默认 work 下伴侣画像必须被屏蔽
        r_partner = molo_mcp.get_person_brief(person="女朋友")
        self.assertTrue(r_partner.get("restricted_by_scope"))
        self.assertNotIn("persona", r_partner)

        # 2. 张总 brief：匹配显示名 "张明" 场景卡，排除低分路人场景卡 sc_low 和 0.405/0.4799 路人原话
        r_alpha = molo_mcp.get_person_brief(person="张总", days=7)
        self.assertTrue(r_alpha["found"])
        self.assertEqual(r_alpha["skipped_low_confidence_voice_matches"], 2)
        scene_titles = [s["title"] for s in r_alpha["related_scenes"]]
        self.assertIn("项目方案评审", scene_titles)
        self.assertNotIn("偶遇闲聊", scene_titles)

    def test_real_stdio_mcp_handshake_and_tool_call(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def _run():
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(MCP_DIR / "molo_mcp.py")],
                env=dict(os.environ),
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    tools_res = await session.list_tools()
                    tool_names = sorted(t.name for t in tools_res.tools)
                    self.assertEqual(
                        tool_names,
                        ["get_person_brief", "get_reviews", "get_todos", "get_transcript_context", "query_playbook", "search_transcripts"],
                    )
                    call_res = await session.call_tool("query_playbook", {"category": "work"})
                    self.assertFalse(call_res.isError)
                    data = json.loads(call_res.content[0].text)
                    self.assertEqual([c["card_id"] for c in data["cards"]], ["pb_w_active"])

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
