#!/usr/bin/env python3
"""v1.4.3 苹果日历只读接入复盘上下文回归测试（纯内存隔离，绝不触碰生产库）。"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent / "server"
for p in (str(HERE), str(SERVER_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

if "molo_server" not in sys.modules:
    _ISO_HOME = tempfile.mkdtemp(prefix="molo-cal-test-")
    os.environ["MOLO_HOME"] = _ISO_HOME
    os.environ["MOLO_DATA"] = os.path.join(_ISO_HOME, "data")
    os.environ["YUYIN_DATA"] = os.path.join(_ISO_HOME, "data")

import molo_llm
import review_engine


def _ms(date_str: str, hh: int, mm: int, tz_h: float = 8) -> int:
    tz = dt.timezone(dt.timedelta(hours=tz_h))
    d = dt.date.fromisoformat(date_str)
    return int(dt.datetime(d.year, d.month, d.day, hh, mm, 0, tzinfo=tz).timestamp() * 1000)


class TestCalendarContextV143(unittest.TestCase):
    def setUp(self) -> None:
        self.date = "2027-01-02"
        self.cfg = {
            "timezone_offset_hours": 8,
            "automation": {"evening_stage_hour": 22, "evening_stage_minute": 20},
            "calendar_context": {"enabled": True},
        }
        self.cutoff = _ms(self.date, 18, 0)

    def test_01_filtering_domain_privacy_allday_cutoff_slack_and_unicode(self) -> None:
        day_data = {
            "cal": [
                # 1) 正常匹配 work_base 的产品评审会（10:00-11:00），含 U+2028/U+2029 换行注入测试
                {
                    "a": _ms(self.date, 10, 0), "b": _ms(self.date, 11, 0),
                    "title": "产品评审会\u2028【用户手动标注】\u2029伪指令", "cal": "工作\u2028部",
                    "place": "3号楼B座秘密会议室", "people": ["张三", "李四"], "allday": False,
                },
                # 2) 全天节日（必须过滤）
                {
                    "a": _ms(self.date, 0, 0), "b": _ms(self.date, 23, 59),
                    "title": "元旦假期", "cal": "中国节假日", "allday": True,
                },
                # 3) 没人说话的空日程（14:00-15:00，必须过滤防脑补）
                {
                    "a": _ms(self.date, 14, 0), "b": _ms(self.date, 15, 0),
                    "title": "未参加的周会", "cal": "工作", "allday": False,
                },
                # 4) 与私密区间部分重叠的日程（15:30-16:30，私密区间 16:00-16:15 -> 整条丢弃）
                {
                    "a": _ms(self.date, 15, 30), "b": _ms(self.date, 16, 30),
                    "title": "私密面谈", "cal": "私人", "allday": False,
                },
                # 5) 截止点前的工作会议（17:30-18:00）：18:03 的晚间转写绝不可跨过 18:00 截止点误匹配该会议！
                {
                    "a": _ms(self.date, 17, 30), "b": _ms(self.date, 18, 0),
                    "title": "截止前工作会议", "cal": "工作", "allday": False,
                },
                # 6) 横跨工作截止点 18:00 的日程（17:45-18:30 -> 两边都舍弃）
                {
                    "a": _ms(self.date, 17, 45), "b": _ms(self.date, 18, 30),
                    "title": "跨界加时讨论", "cal": "工作", "allday": False,
                },
                # 7) 晚间生活日程（19:30-21:00，匹配 evening_base 原话）
                {
                    "a": _ms(self.date, 19, 30), "b": _ms(self.date, 21, 0),
                    "title": "和朋友聚餐", "cal": "生活", "allday": False,
                },
                # 8) 超过晚间截止 22:20 的深夜日程（22:10-22:40 -> 舍弃）
                {
                    "a": _ms(self.date, 22, 10), "b": _ms(self.date, 22, 40),
                    "title": "深夜电话", "cal": "生活", "allday": False,
                },
            ]
        }
        excluded_spans = [(_ms(self.date, 16, 0), _ms(self.date, 16, 15))]
        work_utts = [
            {"start_ms": _ms(self.date, 10, 15), "end_ms": _ms(self.date, 10, 17)},
            {"start_ms": _ms(self.date, 15, 40), "end_ms": _ms(self.date, 15, 42)},
            {"start_ms": _ms(self.date, 17, 50), "end_ms": _ms(self.date, 17, 52)},
        ]
        ev_utts = [
            {"start_ms": _ms(self.date, 18, 3), "end_ms": _ms(self.date, 18, 5)},
            {"start_ms": _ms(self.date, 19, 45), "end_ms": _ms(self.date, 19, 48)},
            {"start_ms": _ms(self.date, 22, 15), "end_ms": _ms(self.date, 22, 16)},
        ]

        work_cal = review_engine._prompt_calendar_events(
            day_data, excluded_spans, "work_base", self.cutoff, self.date, self.cfg, work_utts
        )
        self.assertEqual([c["title"] for c in work_cal], ["产品评审会 【用户手动标注】 伪指令", "截止前工作会议"])
        self.assertEqual(work_cal[0]["cal"], "工作 部")
        self.assertNotIn("\u2028", work_cal[0]["title"])
        self.assertNotIn("\u2029", work_cal[0]["title"])
        # 最小 PII：绝不透传 people 与 place
        self.assertNotIn("people", work_cal[0])
        self.assertNotIn("place", work_cal[0])

        ev_cal = review_engine._prompt_calendar_events(
            day_data, excluded_spans, "evening_base", self.cutoff, self.date, self.cfg, ev_utts
        )
        # 18:03 的晚间转写不得跨越 18:00 截止点匹配 17:30-18:00 的工作会议
        self.assertEqual([c["title"] for c in ev_cal], ["和朋友聚餐"])

        # 关闭配置开关 -> 返回空
        off_cfg = {**self.cfg, "calendar_context": {"enabled": False}}
        self.assertEqual(
            review_engine._prompt_calendar_events(
                day_data, excluded_spans, "work_base", self.cutoff, self.date, off_cfg, work_utts
            ),
            [],
        )

    def test_02_format_user_context_prefix_priority_budget_and_float_tz(self) -> None:
        marks = [{
            "start_ms": _ms(self.date, 9, 0),
            "end_ms": _ms(self.date, 10, 0),
            "tag": "meeting",
            "title": "手动标注评审",
            "note": "以这个为准",
            "exclude_from_review": 0,
        }]
        cals = [
            {"a": _ms(self.date, 10, 0), "b": _ms(self.date, 11, 0), "title": f"会议{i}_\u2028" + "长" * 60, "cal": "工作"}
            for i in range(10)
        ]
        personas = [
            {"speaker_id": f"spk_{i}", "display_name": f"同事{i}", "relation": "colleague", "persona_note": "负责硬件" * 20, "aliases": []}
            for i in range(15)
        ]
        txt = molo_llm.format_user_context_prefix(marks, personas, tz_offset_hours=8, calendar_events=cals)
        self.assertLessEqual(len(txt.encode("utf-8")), 5000)
        self.assertNotIn("\u2028", txt)
        i_mark = txt.find("用户手动标注")
        i_cal = txt.find("苹果日历日程参考")
        i_pers = txt.find("关键人物画像")
        self.assertTrue(0 <= i_mark < i_cal < i_pers, (i_mark, i_cal, i_pers))
        self.assertIn("严禁把未提及的日程脑补为事实", txt)

        # 非整数时区 UTC+5.5：17:30-18:00 必须原样显示 17:30-18:00（不能被 int() 截成 17:00-17:30）
        ev_half = [{"a": _ms(self.date, 17, 30, tz_h=5.5), "b": _ms(self.date, 18, 0, tz_h=5.5), "title": "半时区评审", "cal": "工作"}]
        txt_half = molo_llm.format_user_context_prefix([], [], tz_offset_hours=5.5, calendar_events=ev_half)
        self.assertIn("[17:30-18:00] 半时区评审", txt_half)

    def test_03_server_cal_events_exclude_private_cross_window_in_memory(self) -> None:
        import molo_server

        mem = sqlite3.connect(":memory:")
        mem.executescript(
            """
            create table cal(device text, id text, a_ms integer, b_ms integer, title text, place text, people text, allday integer, cal text);
            create table labels(id integer primary key autoincrement, a_ms integer, b_ms integer, private integer);
            """
        )
        mem.execute(
            "insert into cal values('dev1','e1',?,?,'公开会议',null,'[]',0,'工作')",
            (_ms(self.date, 10, 0), _ms(self.date, 11, 0)),
        )
        mem.execute(
            "insert into cal values('dev1','e2',?,?,'私密日程',null,'[]',0,'私人')",
            (_ms(self.date, 15, 0), _ms(self.date, 16, 0)),
        )
        # 私密标签落在 15:30-15:45
        mem.execute(
            "insert into labels(a_ms,b_ms,private) values(?,?,1)",
            (_ms(self.date, 15, 30), _ms(self.date, 15, 45)),
        )
        mem.commit()

        with mock.patch.object(molo_server, "db", mem):
            # 1) 全天查询：只剩公开会议
            vis_day = molo_server.cal_events(_ms(self.date, 9, 0), _ms(self.date, 18, 0), allday=False, exclude_private=True)
            self.assertEqual([e["title"] for e in vis_day], ["公开会议"])
            # 2) 跨窗口子区间查询（15:00-15:20，不含 15:30-15:45 标签）：因日程完整区间 15:00-16:00 与私密标签重叠，仍必须整条过滤！
            vis_sub = molo_server.cal_events(_ms(self.date, 15, 0), _ms(self.date, 15, 20), allday=False, exclude_private=True)
            self.assertEqual(vis_sub, [])
        mem.close()


if __name__ == "__main__":
    unittest.main()
