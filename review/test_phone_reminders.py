"""Phone receipts never ask the Mac to create or remove an Apple reminder."""
import concurrent.futures
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import molo_reminders as rem
from molo_state import MoloStateStore
import review_engine


class PhoneReminders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = MoloStateStore(self.root)
        self.cfg = {"reminders": {"second_enabled": True, "second_hour": 8, "second_minute": 0}}
        self.key = "1234567890abcdef"
        with self.store.write_tx() as db:
            db.execute("insert into todos(todo_id,date,stage,title,due_date,dedup_key) "
                       "values('td-1','2099-01-01','work_base','交报告','2099-01-02',?)", (self.key,))
        self.calls = []
        self.receipt = dict(todo_id="td-1", action="phone_added", version=1, idempotency_key="phone-001",
                            dedup_key=self.key, due="2099-01-02 08:00")

    def row(self):
        with self.store.read_tx() as db:
            return dict(db.execute("select * from todos").fetchone())

    def send(self, **changes):
        return rem.receive_phone_receipt(self.store, {**self.receipt, **changes})

    def probe(self, result):
        def fake(argv, timeout):
            self.calls.append(argv[1])
            self.assertEqual(argv[1], "lookup")
            return 0, result, ""
        return rem.sync_pending_apple_ops(self.store, self.cfg, exec_fn=fake)

    def test_offline_duplicate_reconnect_delay_and_adopt(self):
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            responses = list(pool.map(lambda _: self.send(), range(10)))
        self.assertTrue(all(code == 200 for code, _ in responses))
        self.assertEqual(self.row()["version"], 2)
        for output in ("MISSING", "MISSING", "BAD_OUTPUT"):
            self.probe(output)
            self.assertEqual(self.row()["pending_op"], "phone_added")
        self.probe("FOUND:mac-local-id")
        self.assertEqual(self.row()["apple_reminder_id"], "mac-local-id")
        self.assertEqual(self.row()["status"], "synced")
        self.assertEqual(self.send()[0], 200)
        self.probe("MISSING")
        self.assertEqual(self.calls, ["lookup"] * 4)

    def test_revocation_before_and_after_upload(self):
        revoke = dict(action="phone_revoked", idempotency_key="phone-002", previous="phone-001")
        self.assertEqual(self.send(**revoke)[0], 200)
        self.assertEqual(self.send()[0], 409)
        self.probe("FOUND:lagging")
        self.assertEqual(self.row()["status"], "phone_revoked")
        self.probe("MISSING")
        self.assertEqual(self.row()["status"], "revoked")
        self.assertEqual(self.send(**revoke)[0], 200)
        self.assertEqual(self.send(version=3, idempotency_key="phone-003")[0], 200)
        self.probe("FOUND:mac-id")
        self.assertEqual(self.send(**revoke)[0], 409)
        self.assertEqual(self.send(action="phone_revoked", version=3, previous="phone-003",
                                   idempotency_key="phone-004")[0], 200)
        self.probe("MISSING")
        self.assertEqual(self.row()["status"], "revoked")

    def test_stale_receipt_cannot_override_auto_or_manual_changes(self):
        for changes in (dict(version=99), dict(dedup_key="other"), dict(due="2099-02-31 24:70")):
            self.assertGreaterEqual(self.send(**changes)[0], 400)
        with self.store.write_tx() as db:
            db.execute("update todos set pending_op='create'")
        self.assertEqual(self.send()[0], 409)
        self.assertIsNone(rem.phone_plan(self.row(), self.cfg))
        self.assertEqual(self.row()["version"], 1)

    def test_duplicate_tag_never_deletes_or_creates(self):
        self.send()
        self.probe("DUPLICATE")
        self.assertEqual(self.row()["status"], "phone_conflict")
        self.probe("MISSING")
        self.assertEqual(self.calls, ["lookup"])

    def test_web_cannot_promote_after_phone_receipt(self):
        self.send()
        code, _ = review_engine.apply_todo_action(store=self.store, cfg=self.cfg, output_dir=self.root,
                    todo_id="td-1", action="promote", expected_version=2, idem_key="web-001")
        self.assertEqual(code, 409)
        self.assertEqual(self.row()["pending_op"], "phone_added")

    def test_picked_time_concurrent_replay_and_revoke_after_lost_ack(self):
        choice = dict(original_day="2099-01-02", due="2099-01-04 15:10")
        for bad in [dict(original_day=""), dict(version=2), dict(early_minutes=30), dict(original_day=None)]:
            self.assertGreaterEqual(self.send(**{**choice, **bad})[0], 400)
        self.assertEqual(self.send(due=choice["due"])[0], 409)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: self.send(**choice), range(12)))
        self.assertTrue(all(code == 200 for code, _ in replies))
        self.assertEqual(self.row()["version"], 2)
        self.probe("MISSING")
        self.probe("FOUND:mac-id")
        self.assertEqual(self.send(**choice)[1]["status"], "synced")
        row = self.row()
        self.assertEqual((row["date"], row["due_date"], row["due_time"], row["due_kind"]),
                         ("2099-01-01", "2099-01-04", "15:10", "clock"))
        self.assertEqual(rem.phone_plan(row, self.cfg)["early_minutes"], 0)
        revoke = dict(choice, action="phone_revoked", previous="phone-001", idempotency_key="phone-002")
        self.assertEqual(self.send(**dict(revoke, previous="other"))[0], 409)
        self.assertEqual(self.send(**revoke)[0], 200)
        self.assertEqual(self.send(**choice)[0], 409)
        self.probe("MISSING")
        self.assertEqual(self.send(**revoke)[1]["status"], "revoked")
        self.assertEqual(self.calls, ["lookup"] * 3)

    def test_skipped_past_offline_revoke_before_first_upload(self):
        with self.store.write_tx() as db:
            db.execute("update todos set status='skipped_past',due_date='2000-01-03'")
        self.assertIsNone(rem.phone_plan(self.row(), self.cfg))
        self.assertEqual(rem.phone_plan(self.row(), self.cfg, for_selection=True)["due"], "")
        self.assertEqual(self.send(due="2000-01-03 08:00")[0], 409)
        # By reconnect time even the new date can have passed.
        choice = dict(original_day="2000-01-03", due="2000-01-04 11:00")
        self.assertEqual(self.send(**choice, action="phone_revoked", previous="phone-001",
                                   idempotency_key="phone-002")[0], 200)
        self.assertEqual(self.send(**choice)[0], 409)
        self.probe("MISSING")
        self.assertEqual(self.row()["status"], "revoked")

    def test_unknown_choice_route_and_old_clients(self):
        import asyncio
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
        self.addCleanup(sys.path.pop, 0)
        import molo_review_api as api
        with self.store.write_tx() as db:
            db.execute("insert into day_plans(date) values('2099-01-01')")
            db.execute("update todos set due_date='',due_time='',due_kind='unknown'")
        for disabled in [dict(enabled=False), dict(use_eventkit=False), dict(account_id="mac-only")]:
            self.assertIsNone(rem.phone_plan(self.row(), {"reminders": disabled}, for_selection=True))
        with mock.patch.object(api, "_resolve_paths_and_cfg", return_value=(self.cfg, self.root, self.root)):
            req = mock.Mock(query={"date": "2099-01-01"})
            item = json.loads(asyncio.run(api.handle_get_review(req)).text)["todos"][0]
            self.assertIsNone(item["phone_plan"])
            plan = item["phone_choice"]
            self.assertEqual((plan["key"], plan["due"]), (self.key, ""))
            payload = dict(self.receipt, original_day="", due="2099-02-03 11:30", account=plan["account"])
            for name, code in [("wrong", 409), (plan["list"], 200), (plan["list"], 200)]:
                req.json = mock.AsyncMock(return_value=dict(payload, list=name))
                self.assertEqual(asyncio.run(api.handle_todo_action(req)).status, code)
            self.probe("FOUND:mac-local")
            self.assertEqual(rem.phone_plan(self.row(), self.cfg)["due"], payload["due"])

    def test_schedule(self):
        with mock.patch.object(rem, "is_workday_date", return_value=True):
            plan = rem.phone_plan(self.row(), self.cfg)
            self.assertEqual((plan["due"], plan["early_minutes"]), ("2099-01-02 08:00", 30))
        self.cfg["reminders"].update(weekend_mode="custom", weekend_hour=10, weekend_minute=0)
        with mock.patch.object(rem, "is_workday_date", return_value=False):
            self.assertEqual(rem.phone_plan(self.row(), self.cfg)["due"], "2099-01-02 10:00")
            self.cfg["reminders"]["weekend_mode"] = "off"
            self.assertEqual(rem.phone_plan(self.row(), self.cfg)["due"], "2099-01-02 08:00")

    def test_receipt_route_and_cached_plan(self):
        import asyncio
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
        self.addCleanup(sys.path.pop, 0)
        import molo_review_api as api
        with self.store.write_tx() as db:
            db.execute("insert into day_plans(date) values('2099-01-01')")
        with mock.patch.object(api, "_resolve_paths_and_cfg", return_value=(self.cfg, self.root, self.root)):
            req = mock.Mock(query={"date": "2099-01-01"})
            detail = json.loads(asyncio.run(api.handle_get_review(req)).text)
            plan = detail["todos"][0]["phone_plan"]
            self.assertEqual(plan["key"], self.key)
            self.assertTrue(plan["notes"].endswith(f"[molo:{self.key}]"))
            req.json = mock.AsyncMock(return_value=dict(self.receipt, due=plan["due"], account=plan["account"], list=plan["list"]))
            with mock.patch.object(rem, "apple_create_reminder", side_effect=AssertionError("unexpected insert")):
                for _ in range(3):
                    reply = asyncio.run(api.handle_todo_action(req))
                    self.assertEqual(reply.status, 200)
                    self.assertEqual(json.loads(reply.text)["status"], "phone_added")
            self.assertEqual(self.row()["version"], 2)
            req.json = mock.AsyncMock(return_value=dict(self.receipt, version=True))
            self.assertEqual(asyncio.run(api.handle_todo_action(req)).status, 400)

    def test_revoke_while_mac_is_looking_up_old_receipt(self):
        self.send()

        def delayed(argv, timeout):
            self.assertEqual(argv[1], "lookup")
            self.assertEqual(self.send(action="phone_revoked", idempotency_key="phone-002", previous="phone-001")[0], 200)
            return 0, "FOUND:old", ""

        rem.sync_pending_apple_ops(self.store, self.cfg, exec_fn=delayed)
        self.assertEqual(self.row()["pending_op"], "phone_revoked")
        self.assertIsNone(self.row()["apple_reminder_id"])
        self.probe("MISSING")
        self.assertEqual(self.row()["status"], "revoked")

    def test_lookup_failure_and_dry_run_leave_receipt_intact(self):
        self.send()
        initial = self.row()
        with mock.patch.object(rem, "_eventkit_bin_path", return_value=None):
            rem.sync_pending_apple_ops(self.store, self.cfg)
        rem.sync_pending_apple_ops(self.store, self.cfg, dry_run=True, exec_fn=mock.Mock(side_effect=AssertionError()))
        rem.sync_pending_apple_ops(self.store, self.cfg, exec_fn=lambda argv, timeout: (1, "MISSING", "no_access"))
        self.assertEqual(initial, self.row())

    def test_alarm_snapshot_and_account_scope(self):
        self.send(early_minutes=30)
        self.probe("FOUND:mac-id")
        self.cfg["reminders"]["second_enabled"] = False
        plan = rem.phone_plan(self.row(), self.cfg)
        self.assertEqual((plan["due"], plan["early_minutes"]), ("2099-01-02 08:00", 30))
        self.cfg["reminders"]["account_id"] = "mac-only-id"
        self.assertIsNone(rem.phone_plan(self.row(), self.cfg))
        self.cfg["reminders"]["account_name"] = "iCloud"
        self.assertEqual(rem.phone_plan(self.row(), self.cfg)["account"], "iCloud")

    def test_locked_receipt_does_not_force_delete_on_web(self):
        self.send()
        self.probe("FOUND:mac-id")
        self.assertEqual(self.row()["manual_locked"], 1)
        with self.store.write_tx() as db:
            db.execute("update todos set pending_op='revoke'")
        with mock.patch.object(rem, "apple_revoke_reminder", return_value={"status": "conflict_manual_edit"}) as revoke:
            rem.sync_pending_apple_ops(self.store, self.cfg)
        self.assertFalse(revoke.call_args.kwargs["force_manual"])
        self.assertNotEqual(self.row()["status"], "revoked")
