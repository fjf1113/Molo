"""Synthetic utterances and fake EventKit. Never access a live reminder list."""

import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import molo_dates as dates
import molo_reminders as rem
import review_engine as engine
from molo_state import MoloStateStore

TZ = dt.timezone(dt.timedelta(hours=8))
DAY = dt.date(2026, 12, 28)


class Dates(unittest.TestCase):
    def test_anchored_dates(self):
        for text, expected in [
            ("明天交报告", "2026-12-29"),
            ("后天联系供应商", "2026-12-30"),
            ("元旦当天给客户拜年", "2027-01-01"),
            ("元旦第二天买东西", "2027-01-02"),
            ("下周三提交材料", "2027-01-06"),
            ("下个月15号交房租", "2027-01-15"),
            ("十二月三十日订酒店", "2026-12-30"),
            ("2027-01-03交材料", "2027-01-03"),
            ("下下星期一", "2027-01-11"),
            ("交报告", "2026-12-29"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(dates.resolve(text, DAY), (expected, ""))
        self.assertEqual(dates.resolve("元旦出去玩，30号记得订酒店", DAY, "订酒店"), ("2026-12-30", ""))
        self.assertEqual(dates.resolve("明天交报告，后天买菜", DAY, "买菜"), ("2026-12-30", ""))
        self.assertEqual(dates.resolve("周三下午三点半见面", DAY), ("2026-12-30", "15:30"))
        self.assertEqual(dates.resolve("今天 15:05 提交", DAY), ("2026-12-28", "15:05"))
        self.assertEqual(dates.resolve("明早八点交报告", DAY), ("2026-12-29", "08:00"))

    def test_spoken_variants(self):
        self.assertEqual(dates.resolve("下个星期三交材料", DAY), ("2027-01-06", ""))
        self.assertEqual(dates.resolve("十天后交报告", DAY), ("2027-01-07", ""))
        self.assertEqual(dates.resolve("2027-01-05 15:00交报告", DAY), ("2027-01-05", "15:00"))
        self.assertEqual(dates.resolve("明天开会，下午三点", DAY, "开会"), ("2026-12-29", "15:00"))
        self.assertEqual(
            dates.resolve("元旦出行30号记得订酒店", DAY, "订酒店", "30号记得订酒店"), ("2026-12-30", "")
        )
        self.assertEqual(dates.resolve("检查2号样品", DAY), dates.UNKNOWN)

    def test_unclear(self):
        for text in (
            "元旦前后",
            "下周找时间",
            "过几天交",
            "春节买票",
            "明天或后天交报告",
            "2月30日",
            "明天25:61交",
            "明天三点",
            "月底开会",
            "每周三交报告",
            "本周末",
        ):
            with self.subTest(text=text):
                self.assertEqual(dates.resolve(text, DAY), ("", ""))


class Flow(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.out = Path(root.name) / "out"
        self.store = MoloStateStore(Path(root.name) / "state")
        self.cfg = {
            "timezone_offset_hours": 8,
            "reminders": {"enabled": True, "second_enabled": True, "second_hour": 8, "second_minute": 0},
            "mirror_dirs": [],
        }
        self.calls = []
        self.now = dt.datetime(2026, 12, 28, 23, tzinfo=TZ)
        fake = patch.object(rem, "check_local_timezone_matches", return_value=(True, "ok"))
        fake.start()
        self.addCleanup(fake.stop)

    def speak(self, text, title="提交报告", day=DAY, key="k1", target=None, include_todo=True):
        t = int(dt.datetime.combine(day, dt.time(10), TZ).timestamp() * 1000)
        u = dict(
            source_key=key,
            start_ms=t,
            end_ms=t + 1000,
            who="me",
            text=text,
            content_hash="h" + key,
            category="work",
            bucket="work_base",
        )
        with self.store.write_tx() as db:
            db.execute(
                "insert or ignore into utterance_ledger(date,source_key,device,start_ms,end_ms,who,text,"
                "content_hash,category,bucket,hide,low,draft,ver,status,updated_ms) "
                "values(?,?,'test',?,?,'me',?,?,'work','work_base',0,0,0,'1','active',1)",
                (day.isoformat(), key, t, t + 1000, text, "h" + key),
            )
        todo = dict(
            title=title,
            source_key=key,
            source_quote=text,
            owner="me",
            actor="self",
            commitment_level="explicit_me",
            is_unconditional=True,
            blocking_condition="",
            commitment_evidence_type="unconditional_first_person",
            due_date="2099-01-01",
            time="15:37",
        )
        actions = (
            []
            if target is None
            else [
                dict(
                    action="reschedule",
                    source_key=key,
                    source_quote=text,
                    target_todo_id=target,
                    target_title=title,
                    new_due_date="2099-02-01",
                    new_due_time="04:00",
                )
            ]
        )
        result = engine._commit_primary_stage_result(
            self.store,
            date_str=day.isoformat(),
            stage="work_base",
            primary_data=dict(todos=[todo] if include_todo else [], reminder_actions=actions),
            primary_hash="test",
            input_fingerprint="fp",
            writable_utts=[u],
            work_supp_utts=[],
            all_day_utts=[u],
            deferred_unverified_utts=[],
            tail_confidence="final",
            cfg=self.cfg,
            source_origin="codex_primary",
        )
        self.assertTrue(result["ok"])

    def row(self):
        with self.store.read_tx() as db:
            rows = db.execute("select * from todos").fetchall()
            self.assertEqual(len(rows), 1)
            return dict(rows[0])

    def apple(self, argv, timeout):
        operation = "create" if "make new reminder" in argv[2] else "reschedule"
        self.calls.append(operation)
        return 0, {"create": "CREATED:fake", "reschedule": "RESCHEDULED"}[operation], ""

    def sync(self):
        return rem.sync_pending_apple_ops(self.store, self.cfg, now_dt=self.now, exec_fn=self.apple)

    def promote(self, chosen=""):
        return engine.apply_todo_action(
            store=self.store,
            cfg=self.cfg,
            output_dir=self.out,
            todo_id=self.row()["todo_id"],
            action="promote",
            expected_version=1,
            idem_key="test-pick-001",
            chosen_due=chosen,
            apple_exec_fn=self.apple,
            now_dt=self.now,
        )

    def test_mac_and_phone_new_year_then_move_once(self):
        self.speak("提醒，元旦提交报告")
        self.assertEqual(self.row()["pending_op"], "create")
        self.assertIsNone(rem.phone_plan(self.row(), self.cfg))  # Mac is already creating it.
        self.sync()
        original = self.row()
        first = rem.phone_plan(original, self.cfg)
        self.assertEqual(original["last_synced_due"], "2027-01-01 08:00")
        self.assertEqual((first["due"], first["early_minutes"]), (original["last_synced_due"], 30))
        for _ in range(2):
            self.speak(
                "把提交报告改成元旦第二天下午三点",
                day=DAY + dt.timedelta(days=1),
                key="move",
                target=original["todo_id"],
            )
            self.sync()
        self.speak("提醒，元旦提交报告")
        self.sync()
        self.assertEqual(self.calls, ["create", "reschedule"])
        self.assertEqual(self.row()["last_synced_due"], "2027-01-02 15:00")
        self.assertEqual(self.row()["dedup_key"], original["dedup_key"])
        self.assertEqual(self.row()["last_synced_early_minutes"], 0)

    def test_manual_clock_equal_to_default_has_no_early_alarm(self):
        self.speak("下周三早上八点我提交报告")
        plan = rem.phone_plan(self.row(), self.cfg)
        self.assertEqual((plan["due"], plan["early_minutes"]), ("2027-01-06 08:00", 0))
        self.assertEqual(self.promote()[0], 200)
        self.assertEqual(self.row()["last_synced_early_minutes"], 0)

    def test_explicit_time_survives_manual_promotion(self):
        self.speak("下周三下午三点交报告")
        self.assertEqual(self.promote()[0], 200)
        self.assertEqual(self.row()["last_synced_due"], "2027-01-06 15:00")

    def test_ambiguous_needs_future_choice_and_replay_is_safe(self):
        self.speak("下周找时间提交报告")
        self.assertIsNone(rem.phone_plan(self.row(), self.cfg))
        self.assertEqual(self.promote()[0], 400)
        self.assertEqual(self.promote("2026-12-20 07:30")[0], 400)
        self.assertFalse(self.calls)
        for _ in range(2):
            self.assertEqual(self.promote("2027-01-07 13:40")[0], 200)
        self.assertEqual(self.row()["last_synced_due"], "2027-01-07 13:40")
        self.assertEqual(len(self.calls), 1)

    def test_delayed_upload_does_not_create_past_or_shift(self):
        self.now = dt.datetime(2027, 1, 3, tzinfo=TZ)
        self.speak("提醒，明天提交报告")
        self.sync()
        self.assertFalse(self.calls)
        self.assertEqual(self.row()["status"], "skipped_past")
        self.assertEqual(self.row()["due_date"], "2026-12-29")

    def test_target_weekend_uses_its_own_settings(self):
        self.cfg["reminders"].update(weekend_mode="custom", weekend_hour=10, weekend_minute=5)
        with patch.object(rem, "is_workday_date", side_effect=lambda d, cfg: d.weekday() < 5):
            self.speak("提醒，本周六提交报告")
            self.assertEqual(self.row()["due_time"], "10:05")
            self.sync()
        self.assertEqual(self.row()["last_synced_due"], "2027-01-02 10:05")

    def test_do_not_move_wrong_target_or_user_locked(self):
        self.speak("元旦我要提交报告")
        original = self.row()
        self.speak(
            "把聚餐改到下周三", day=DAY + dt.timedelta(days=1), key="unrelated", target=original["todo_id"]
        )
        self.assertEqual(self.row(), original)
        self.promote()
        locked = self.row()
        self.speak(
            "把提交报告改到下周三", day=DAY + dt.timedelta(days=1), key="locked", target=original["todo_id"]
        )
        self.assertEqual(self.row(), locked)

    def test_night_never_becomes_afternoon(self):
        self.assertEqual(dates.resolve("明天夜里一点提交报告", DAY), ("2026-12-29", "01:00"))
        self.assertEqual(dates.resolve("明天晚上十二点提交报告", DAY), dates.UNKNOWN)

    def test_second_move_only_changes_time(self):
        self.speak("提醒，元旦提交报告")
        self.sync()
        tid = self.row()["todo_id"]
        self.speak("把提交报告改到1月3号", day=DAY + dt.timedelta(days=1), key="d", target=tid)
        self.speak("把提交报告改到下午三点", day=DAY + dt.timedelta(days=2), key="t", target=tid)
        self.sync()
        self.assertEqual(self.row()["last_synced_due"], "2027-01-03 15:00")
        self.assertEqual(self.calls, ["create", "reschedule"])

    def test_independent_new_todo_in_same_utterance(self):
        self.speak("提醒，元旦提交报告")
        self.sync()
        tid = self.row()["todo_id"]
        self.speak(
            "明天买菜，把提交报告改到下个星期三",
            title="买菜",
            day=DAY + dt.timedelta(days=1),
            key="multi",
            target=tid,
        )
        self.sync()
        with self.store.read_tx() as db:
            rows = dict(db.execute("select title,due_date from todos"))
            self.assertEqual(rows, {"买菜": "2026-12-30", "提交报告": "2027-01-06"})

    def test_stale_lease_after_expired_move(self):
        self.speak("提醒，元旦提交报告")
        self.sync()
        self.speak(
            "把提交报告改到1月3号", day=DAY + dt.timedelta(days=1), key="d", target=self.row()["todo_id"]
        )
        with self.store.write_tx() as db:
            db.execute("update todos set status='syncing',op_claimed_ms=1,op_token='expired'")
        self.now = dt.datetime(2027, 1, 4, tzinfo=TZ)
        self.sync()
        self.assertIsNone(self.row()["pending_op"])
        self.assertNotEqual(self.row()["status"], "syncing")
        self.assertEqual(self.calls, ["create"])

    def test_no_move_as_new_task_if_model_omits_action(self):
        self.speak("提醒，元旦提交报告")
        self.sync()
        old = self.row()
        for i, verb in enumerate(["改成", "调整到", "推迟到", "改为", "改到"]):
            self.speak(f"把提交报告{verb}下午三点", day=DAY + dt.timedelta(days=1), key="replay" + str(i))
            self.assertEqual(self.row(), old)

    def test_move_with_pause(self):
        self.speak("提醒，元旦提交报告")
        self.sync()
        self.speak(
            "把提交报告改到下周三，下午三点",
            day=DAY + dt.timedelta(days=1),
            key="move",
            target=self.row()["todo_id"],
        )
        self.sync()
        self.assertEqual(self.row()["last_synced_due"], "2027-01-06 15:00")

    def test_clock_word_boundaries(self):
        for text in [
            "明天早一点提交报告",
            "明天晚一点提交报告",
            "1月10点开会",
            "1月2份报告",
            "一月十点开会",
            "明天下午三点十分钟后提醒我",
        ]:
            with self.subTest(text=text):
                self.assertEqual(dates.resolve(text, DAY), dates.UNKNOWN)
        for text in ["明天下午三点一起开会", "明天下午3点半小时会议", "明天下午三点两个人见面"]:
            with self.subTest(text=text):
                self.assertEqual(dates.resolve(text, DAY), ("2026-12-29", "15:00"))
        for text in ["明天下午三点半见", "明天下午三点三十分见", "明天下午3点30见"]:
            self.assertEqual(dates.resolve(text, DAY), ("2026-12-29", "15:30"))
        self.assertEqual(dates.resolve("下午三点开会", DAY), ("2026-12-29", "15:00"))
        self.speak("提醒，明天早一点提交报告")
        self.assertIsNone(self.row()["pending_op"])
        self.assertEqual(self.row()["due_kind"], "unknown")
