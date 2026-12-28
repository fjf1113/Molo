"""Deterministic Health Export replay, no real HealthKit or iCloud access."""

import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

import molo_health as sync

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "review"))
from molo_state import MoloStateStore

BASE = dt.datetime(2026, 1, 8, 9, 0).astimezone()
DAY = BASE.date().isoformat()
A = int(BASE.timestamp()) * 1000


def iso(minutes):
    return (BASE + dt.timedelta(minutes=minutes)).isoformat()


def workout(i=1, begin=0, end=45):
    return dict(
        metric="workouts",
        id=str(uuid.UUID(int=i)),
        start=iso(begin),
        end=iso(end),
        unit="s",
        value=(end - begin) * 60,
        source="Test Gym",
        workout={"activity": "Traditional Strength Training", "energyKcal": 180},
    )


class TestSync(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        path = Path(td.name)
        self.folder = path / "json"
        self.folder.mkdir()
        self.store = MoloStateStore(path / "state")
        self.worker = sync.HealthSync(path / "data.db", self.folder, lambda: self.store)
        self.db = sqlite3.connect(self.worker.path)
        self.addCleanup(self.db.close)
        self.db.executescript(
            """
          create table rx(kind,ms);
          create table hr(kind,t_ms,end_ms,v,motion,src);
          create table health(device,kind,t_ms,end_ms,v,s,src);
        """
        )
        sync.init(self.db, self.folder)

    def export(self, rows, minute=1, deletions=(), name="a"):
        obj = dict(exportedAt=iso(minute), samples=rows, deletions=deletions, schemaVersion=1, hasMore=False)
        (self.folder / (name + ".json")).write_text(json.dumps(obj))

    def scan(self):
        return self.worker.run(scan=True)

    def mark(self, mid="ios-record", tag="workout", start=A, end=A + 6600000):
        self.store.upsert_context_mark(
            mark_id=mid,
            date_str=DAY,
            start_ms=start,
            end_ms=end,
            tag=tag,
            title="edited",
            note="",
            source="ios",
            exclude_from_review=False,
        )

    def marks(self):
        return self.store.list_context_marks(DAY)

    def test_existing_watch_spans_two_sets(self):
        self.mark()
        self.export([workout(), workout(2, 46, 102)])
        self.assertFalse(self.scan()["issue"])
        self.assertEqual([m["mark_id"] for m in self.marks()], ["ios-record"])

    def test_deleting_preexisting_watch_mark_does_not_revive_cloud(self):
        self.mark()
        self.export([workout()])
        self.scan()
        self.store.delete_context_mark("ios-record")
        self.export([workout()], name="repeat")
        self.scan()
        self.assertFalse(self.marks())

    def test_adjacent_sets_then_late_watch(self):
        self.export([workout(), workout(2, 46, 102), workout(3, 1, 44)])
        self.scan()
        self.assertEqual(len(self.marks()), 2)
        self.mark()
        self.export([workout()], name="again")
        self.scan()
        self.assertEqual([m["mark_id"] for m in self.marks()], ["ios-record"])

    def test_user_edits_and_deletes_survive(self):
        self.export([workout(), workout(2, 46, 102)])
        self.scan()
        one, two = self.marks()
        self.mark(one["mark_id"], "meeting", end=A + 2400000)
        self.store.delete_context_mark(two["mark_id"])
        self.export([workout(), workout(2, 46, 102)], name="again")
        self.scan()
        self.assertEqual([r["title"] for r in self.marks()], ["edited"])

    def test_tombstone_before_file_and_after_file(self):
        a, b = workout(), workout(2, 46, 102)
        self.export([a])
        self.scan()
        self.export([], minute=3, deletions=[a, b], name="del")
        self.scan()
        self.export([a, b], minute=2, name="late")
        self.scan()
        self.assertFalse(self.marks())
        self.assertFalse(self.db.execute("select * from active_health").fetchall())

    def test_cross_midnight(self):
        self.export([workout(1, 14 * 60, 16 * 60)])
        self.scan()
        marks = self.store.list_context_marks()
        self.assertEqual(len(marks), 2)
        self.assertEqual(marks[0]["start_ms"], marks[1]["end_ms"])

    def test_file_retry_replay_and_mode(self):
        self.export([workout()])
        self.worker.run("shortcut")
        self.assertEqual(self.scan()["files"], 0)
        self.worker.run("off")
        self.assertEqual(self.scan()["files"], 0)
        self.worker.run("icloud")
        (self.folder / "a.json").write_text("{")
        self.assertEqual(self.scan()["failed"], 1)
        self.export([workout()])
        self.export([workout()], name="dup")
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda _: self.scan(), range(3)))
        self.assertEqual([x["revision"] for x in results], [2, 2, 2])
        self.assertEqual(len(self.marks()), 1)
        self.assertEqual(self.db.execute("select count(*) from active_health").fetchone()[0], 1)

    def test_failed_mark_projection_retries(self):
        self.export([workout()])
        self.worker.store = lambda: None
        self.assertEqual(self.scan()["issue"], "marks")
        self.worker.store = lambda: self.store
        self.assertEqual(self.scan()["pending_marks"], 0)
        self.assertEqual(len(self.marks()), 1)

    def test_precision_switch(self):
        hr = dict(
            id=str(uuid.uuid4()), start=iso(0.01), end=iso(0.01), metric="heartRate", value=75, unit="count/min"
        )
        sleep = dict(
            id=str(uuid.uuid4()), start=iso(0.01), end=iso(10.01), metric="sleep", value=4, category="deep"
        )
        self.db.execute("insert into hr values('hr',?,?,75,null,'ios_shortcut_1')", (A, A))
        self.db.execute(
            "insert into health values('phone','sleep',?,?,4,null,'ios_shortcut_1')", (A, A + 600000)
        )
        self.db.commit()
        self.export([hr, sleep])
        self.scan()
        self.worker.run("shortcut")
        for tab in ("active_hr", "active_health"):
            self.assertEqual(self.db.execute("select count(*) from " + tab).fetchone()[0], 1)
        self.assertEqual(self.db.execute("select count(*) from health").fetchone()[0], 1)

    def test_workout_mode_switch_preserves_adjacent_and_deleted_sessions(self):
        self.worker.run("shortcut")
        self.db.executemany(
            "insert into health values('phone','workout',?,?,2700,null,'ios_shortcut_1')",
            [(A, A + 2700000), (A + 2700000, A + 5400000)],
        )
        self.db.commit()
        session = workout(1, 1, 45)
        self.export([session])
        self.worker.run("icloud", scan=True)

        def sources():
            return self.db.execute("select src from active_health order by t_ms").fetchall()

        self.assertEqual(sources(), [("health_export",), ("ios_shortcut_1",)])
        self.export([], 2, [session], "removed")
        self.scan()
        self.worker.run("shortcut")
        self.assertEqual(sources(), [("ios_shortcut_1",)])
        self.assertEqual(self.db.execute("select count(*) from health").fetchone()[0], 2)

    def test_suppressed_cloud_tail_does_not_mask_next_shortcut_session(self):
        self.db.execute("insert into health values('phone','workout',?,?,600,null,'ios_shortcut_1')",
                        (A + 3600000, A + 4200000))
        self.db.commit()
        self.export([workout(1, 0, 60), workout(2, 16, 70)])
        self.scan()
        self.assertEqual(self.db.execute("select src from active_health order by t_ms").fetchall(),
                         [("health_export",), ("ios_shortcut_1",)])
        self.export([], 2, [workout(2, 16, 70)], "del")
        self.scan()
        self.assertEqual(self.db.execute("select src from active_health order by t_ms").fetchall(),
                         [("health_export",), ("ios_shortcut_1",)])

    def test_point_mark_in_either_order(self):
        self.mark("early", end=None)
        self.export([workout(), workout(2, 60, 90)])
        self.scan()
        self.assertEqual(len(self.marks()), 2)
        self.mark("late", start=A + 3600000, end=None)
        self.assertEqual([r["mark_id"] for r in self.marks()], ["early", "late"])

    def test_deleted_hr_does_not_hide_another_reading(self):
        pulse = dict(
            id=str(uuid.uuid4()), start=iso(0.01), end=iso(0.01), metric="heartRate", value=72, unit="count/min"
        )
        self.db.execute("insert into hr values('hr',?,?,78,null,'ios_shortcut_1')", (A, A))
        self.db.commit()
        self.export([pulse])
        self.scan()
        self.assertEqual(self.db.execute("select count(*) from active_hr").fetchone()[0], 2)
        self.export([], 2, [pulse], "del")
        self.scan()
        self.assertEqual(self.db.execute("select v from active_hr").fetchall(), [(78,)])

    def test_different_uuids_same_training(self):
        one, two = workout(), workout(2, 1, 44)
        self.export([one, two])
        self.scan()
        self.assertEqual(self.db.execute("select count(*) from active_health").fetchone()[0], 1)
        self.assertEqual(len(self.marks()), 1)
        self.export([], 2, [one], "del")
        self.scan()
        self.assertEqual(self.db.execute("select t_ms from active_health").fetchall(), [(A + 60000,)])
        self.assertEqual(len(self.marks()), 1)
        self.assertEqual(self.marks()[0]["start_ms"], A + 60000)

    def test_sleep_overlap_does_not_double_count_minutes(self):
        self.export([
            dict(id=str(uuid.UUID(int=i)), start=iso(i), end=iso(30+i), metric="sleep", category="deep")
            for i in range(2)
        ] + [
            dict(id=str(uuid.UUID(int=9)), start=iso(-1), end=iso(37), metric="sleep", category="awake"),
            dict(id=str(uuid.UUID(int=10)), start=iso(35), end=iso(40), metric="sleep", category="awake"),
            dict(id=str(uuid.UUID(int=11)), start=iso(40), end=iso(45), metric="sleep", category="core"),
        ])
        self.scan()
        env = dict(os.environ, MOLO_HOME=str(self.folder.parent), MOLO_DATA=str(self.folder.parent / "server"),
                   MOLO_HEALTH_DIR=str(self.folder), MOLO_REVIEW_CONFIG=str(self.folder.parent / "config.json"))
        script = """
import sqlite3, sys
import molo_server as s
s.db = sqlite3.connect(sys.argv[1])
a = int(sys.argv[2])
run, = s.sleep_runs(a, a + 3600000)
assert run["asleep_min"] == 36 and run["stages"] == {"深睡": 31, "醒着": 9, "核心": 5}, run
assert run["wake_n"] == 1, run
"""
        subprocess.run([sys.executable, "-c", script, str(self.worker.path), str(A)], cwd=ROOT / "server",
                       env=env, check=True, timeout=30)

    def test_workout_float_kcal_coerced_to_int(self):
        w = workout(1, 0, 20)
        w["workout"]["energyKcal"] = 100.33000592279846
        w["workout"]["distanceMeters"] = 5020.15007446644
        self.export([w])
        self.scan()
        self.db.executescript(
            """
            create table if not exists motion(t_ms, end_ms, kind);
            create table if not exists phone(kind, t_ms, s);
            create table if not exists cal(a_ms, b_ms, title, place, people, allday, cal);
            """
        )
        # Pre-existing raw-float JSON row directly in health_samples must also coerce cleanly.
        self.db.execute(
            "insert into health_samples values('workout', ?, ?, 0, ?, ?, 925.149, ?, 'Watch')",
            (uuid.UUID(int=99).hex, A, A + 3600000, A + 4500000,
             json.dumps({"name": "骑行", "duration": 925.149, "kcal": 71.53700000000003, "km": 5.057837})),
        )
        self.db.commit()
        env = dict(os.environ, MOLO_HOME=str(self.folder.parent), MOLO_DATA=str(self.folder.parent / "server"),
                   MOLO_HEALTH_DIR=str(self.folder), MOLO_REVIEW_CONFIG=str(self.folder.parent / "config.json"))
        script = """
import sqlite3, sys
import molo_server as s
s.db = sqlite3.connect(sys.argv[1])
a = int(sys.argv[2])
wks = s.workouts(a, a + 7200000)
assert len(wks) == 2, wks
assert type(wks[0]["kcal"]) is int and wks[0]["kcal"] == 100, wks[0]
assert type(wks[1]["kcal"]) is int and wks[1]["kcal"] == 72, wks[1]
assert wks[0]["km"] == 5.02 and wks[1]["km"] == 5.058, wks
ex = s.extra_signals(a, a + 7200000)
assert all(type(x["kcal"]) is int for x in ex["workout"]), ex["workout"]
"""
        subprocess.run([sys.executable, "-c", script, str(self.worker.path), str(A)], cwd=ROOT / "server",
                       env=env, check=True, timeout=30)

    def test_http_mode_and_roles(self):
        script = """
import asyncio, json, hashlib
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
import molo_server as s
async def check():
    path='/v1/molo/health_sync'
    app=web.Application(middlewares=[s.guard])
    app.add_routes([web.get(path,s.handle_health_sync),web.post(path,s.handle_health_sync),
      web.post('/v1/hr',s.post_hr),web.post('/v1/health',s.post_health),web.post('/v1/context',s.post_context)])
    key='test-device'
    h=hashlib.sha256(key.encode()).hexdigest()
    s.db.execute("insert into devices(name,token_hash,created_ms,last_ms,revoked,role) values('test',?,1,1,0,'health_shortcut')",(h,))
    s.db.commit()
    s.load_devices()
    headers={'Authorization':'Bearer '+key}
    owner={'Authorization':'Bearer '+s.TOKEN}
    async with TestClient(TestServer(app)) as c:
        assert (await c.post(path,headers=headers,json={'mode':'shortcut'})).status==403
        assert (await c.post(path,headers=owner,json={'mode':'other'})).status==400
        for mode, code in [('icloud',409),('shortcut',200),('off',409)]:
            r=await c.post(path,headers=owner,json={'mode':mode})
            assert r.status==200 and (await r.json())['mode']==mode
            if mode == 'shortcut':
                bad_loc={'t':1766620800000,'lat':1,'lon':2}
                for url, bad in [('/v1/context', {'loc':[bad_loc], 'hr':[{}]}),
                                 ('/v1/health', {'samples':[{'kind':'sleep'}]}),
                                 ('/v1/hr', {'samples':[{'kind':'hr'}]})]:
                    r=await c.post(url, headers=owner, json=bad)
                    assert r.status==400 and not s.db.in_transaction, (url,r.status)
                    assert s.db.execute('select count(*) from track').fetchone()[0]==0
            for url in ['/v1/hr','/v1/health']:
                payload={'samples':[{'kind':'hr','t':1766620800000,'v':72}]} if url.endswith('hr') else {'samples':[{'kind':'sleep','t':1766620800000,'end':1766620860000,'v':4}]}
                assert (await c.post(url,headers=headers,json=payload)).status==code
            r=await c.post('/v1/context',headers=owner,json={'hr':[{'t':1766620800000,'bpm':75}]})
            assert r.status==code, r.status
        assert s.v5_of({'stress':88},{'mark_tag':'workout'},[],[],0)['stress'] is None
asyncio.run(check())
"""
        env = dict(
            os.environ,
            MOLO_HOME=str(self.folder.parent),
            MOLO_DATA=str(self.folder.parent / "server"),
            MOLO_HEALTH_DIR=str(self.folder),
            MOLO_REVIEW_CONFIG=str(self.folder.parent / "config.json"),
        )
        subprocess.run([sys.executable, "-c", script], cwd=ROOT / "server", env=env, check=True, timeout=30)
