"""Health Export schema 1. Files are an inbox, not a snapshot of the health store."""

import datetime as dt
import json
import math
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

MODES = ("icloud", "shortcut", "off")
METRICS = {
    "heartRate": ("hr", "count/min", 0, 350),
    "hrvSDNN": ("hrv", "ms", 0, 5000),
    "restingHeartRate": ("resting_hr", "count/min", 0, 350),
    "respiratoryRate": ("respiratory_rate", "count/min", 0, 300),
    "oxygenSaturation": ("spo2", "%", 0, 100),
    "activeEnergy": ("active_energy", "kcal", 0, 100000),
    "steps": ("steps", "count", 0, 10000000),
    "exerciseMinutes": ("exercise_minutes", "min", 0, 1440),
    "sleep": ("sleep", None, 0, 5),
    "workouts": ("workout", "s", 0, 604800),
}
SLEEP = ("inBed", "asleep", "awake", "core", "deep", "rem")
ACTIVITIES = {
    "Traditional Strength Training": "传统力量训练",
    "Functional Strength Training": "功能性力量训练",
    "Cycling": "骑行",
    "Running": "跑步",
    "Walking": "步行",
    "Swimming": "游泳",
    "Yoga": "瑜伽",
    "Hiking": "徒步",
    "High Intensity Interval Training": "高强度间歇训练",
}

# Keep the legacy tables reversible. Shortcuts truncate timestamps to whole seconds.
# A tombstone with a known start must also mask the old shortcut copy.
SCHEMA = """
create table if not exists health_sync (
 id integer primary key check(id=1), mode text not null, last_scan integer, last_import integer,
 last_export integer, has_more integer default 0, failed integer default 0,
 issue text default '', pending_marks integer default 0, revision integer default 0);
create table if not exists health_files (
 path text primary key, size integer, mtime integer, exported integer);
create table if not exists health_samples (
 kind text not null, uid text not null, stamp integer not null, deleted integer not null,
 t_ms integer, end_ms integer, v real, s text, origin text, primary key(kind,uid));
create index if not exists health_samples_t on health_samples(kind,t_ms);
create index if not exists health_samples_time on health_samples(t_ms);
create table if not exists health_duplicate_workouts(uid text primary key);
create view if not exists active_hr as
 select kind,t_ms,end_ms,v,motion,src from hr h
 where not exists (select 1 from health_samples c where c.kind=h.kind
 and c.t_ms>=h.t_ms/1000*1000 and c.t_ms<h.t_ms/1000*1000+1000
 and abs(c.v-h.v)<0.0001)
 union all select kind,t_ms,end_ms,v,null,'health_export' from health_samples
 where deleted=0 and kind in ('hr','hrv');
-- Replace the projection atomically on upgrade. Do not rewrite legacy samples.
begin;
drop view if exists active_health;
create view active_health as
 select device,kind,t_ms,end_ms,v,s,src from health h
 where not exists (select 1 from health_samples c where c.kind=h.kind
 and c.t_ms>=h.t_ms/1000*1000 and c.t_ms<h.t_ms/1000*1000+1000
 and (h.kind!='workout' or c.uid not in (select uid from health_duplicate_workouts))
 and (h.kind!='sleep' or (c.end_ms/1000=h.end_ms/1000 and c.v=h.v)))
 -- A second app may start recording a workout slightly later. Use the same
 -- 80% overlap rule as the editable marks, including known deleted intervals.
 and not (h.kind='workout' and h.end_ms>h.t_ms and exists (
   select 1 from health_samples c where c.kind='workout'
   and c.t_ms>h.t_ms-604800000 and c.t_ms<h.end_ms and c.end_ms>h.t_ms
   and c.uid not in (select uid from health_duplicate_workouts)
   -- A tombstone can no longer be ranked against live duplicates. Only
   -- suppress a comparable legacy copy, not a different, shorter session.
   and (min(c.end_ms,h.end_ms)-max(c.t_ms,h.t_ms))*5
       >=4*case when c.deleted=1 then max(c.end_ms-c.t_ms,h.end_ms-h.t_ms)
                else min(c.end_ms-c.t_ms,h.end_ms-h.t_ms) end))
 union all select 'icloud',kind,t_ms,end_ms,v,s,'health_export' from health_samples
 where deleted=0 and kind not in ('hr','hrv')
 and (kind!='workout' or uid not in (select uid from health_duplicate_workouts));
commit;
"""


def now():
    return time.time_ns() // 1000000


def timestamp(value):
    d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None or not 2000 <= d.year <= 2100:
        raise ValueError("date")
    return round(d.timestamp() * 1000)


def number(v, lo, hi):
    if type(v) not in (float, int) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError("value")
    return v


def parse(data):
    obj = json.loads(data)
    if obj["schemaVersion"] != 1 or type(obj["hasMore"]) is not bool:
        raise ValueError("schema")
    stamp = timestamp(obj["exportedAt"])
    rows = []
    for deleted, key in enumerate(("samples", "deletions")):
        if not isinstance(obj[key], list):
            raise ValueError("list")
        for x in obj[key]:
            if x["metric"] not in METRICS:
                continue
            kind, unit, lo, hi = METRICS[x["metric"]]
            uid = uuid.UUID(x["id"]).hex
            if deleted:
                rows.append((kind, uid, stamp, 1, None, None, None, None, None))
                continue
            a, b = timestamp(x["start"]), timestamp(x["end"])
            if b < a or (kind in ("sleep", "workout") and not 0 < b - a <= 7 * 86400000):
                raise ValueError("span")
            if x.get("unit") != unit:
                raise ValueError("unit")
            val = SLEEP.index(x["category"]) if kind == "sleep" else number(x["value"], lo, hi)
            source = " ".join(x.get("source", "").split())[:60]
            meta = None
            if kind == "workout":
                w = x["workout"]
                activity = " ".join(w["activity"].split())[:60]
                name = ACTIVITIES.get(
                    activity, "运动" if activity.startswith("Activity ") else activity or "运动"
                )
                info = {"name": name, "duration": val, "activity": activity}
                if w.get("energyKcal") is not None:
                    info["kcal"] = round(number(w["energyKcal"], 0, 1e8))
                if w.get("distanceMeters") is not None:
                    info["km"] = round(number(w["distanceMeters"], 0, 1e8) / 1000, 3)
                meta = json.dumps(info, ensure_ascii=False)
            rows.append((kind, uid, stamp, 0, a, b, val, meta, source))
    return stamp, obj["hasMore"], rows


# Reordered downloads, duplicate exports and late deletion messages must converge.
UPSERT = """
insert into health_samples values(?,?,?,?,?,?,?,?,?)
on conflict(kind,uid) do update set stamp=excluded.stamp, deleted=excluded.deleted,
 t_ms=coalesce(excluded.t_ms,t_ms),end_ms=coalesce(excluded.end_ms,end_ms),
 v=coalesce(excluded.v,v),s=excluded.s,origin=excluded.origin
 where excluded.stamp>stamp or (excluded.stamp=stamp and excluded.deleted>deleted)
"""


def init(db, folder):
    db.executescript(SCHEMA)
    # Keep an unconfigured installation usable until its owner opts into iCloud.
    db.execute(
        "insert or ignore into health_sync(id,mode) values(1,?)", ("icloud" if folder.is_dir() else "shortcut",)
    )
    db.commit()


def mode(db):
    return db.execute("select mode from health_sync where id=1").fetchone()[0]


def status(db):
    cur = db.execute("select * from health_sync where id=1")
    result = dict(zip([c[0] for c in cur.description], cur.fetchone()))
    result["latest"] = dict(
        db.execute(
            """
        select kind,max(end_ms) from active_hr group by kind
        union all select kind,max(end_ms) from active_health where kind in ('sleep','workout') group by kind"""
        )
    )
    result["files"] = db.execute("select count(*) from health_files").fetchone()[0]
    result["last_shortcut"] = db.execute("select max(ms) from rx where kind in ('hr','health')").fetchone()[0]
    return result


def reconcile_workouts(db):
    # Keep every UUID for later deletes, but only project the longest overlapping
    # session. Recompute on workout changes so deleting a winner restores its peer.
    sessions = db.execute(
        """select uid,t_ms,end_ms from health_samples
                             where kind='workout' and deleted=0 order by t_ms-end_ms,uid"""
    )
    by_day = {}
    duplicates = []
    for uid, a, b in sessions:
        days = range(a // 86400000, (b - 1) // 86400000 + 1)
        if any((min(b, y) - max(a, x)) * 5 >= (b - a) * 4 for day in days for x, y in by_day.get(day, ())):
            duplicates.append((uid,))
        else:
            for day in days:
                by_day.setdefault(day, []).append((a, b))
    db.execute("delete from health_duplicate_workouts")
    db.executemany("insert into health_duplicate_workouts values(?)", duplicates)


def review_store():
    import molo_review_api as api

    module, _ = api._load_scripts()
    return module.MoloStateStore(api._resolve_paths_and_cfg()[1])


class HealthSync:
    def __init__(self, path, folder=None, store=review_store):
        self.path = path
        self.folder = Path(
            folder
            or os.environ.get("MOLO_HEALTH_DIR")
            or "~/Library/Mobile Documents/com~apple~CloudDocs/Molo/Health/json"
        ).expanduser()
        self.store = store
        self.lock = threading.Lock()

    def run(self, new_mode=None, scan=False):
        # All worker writes and mode transitions are serialized. Never use the
        # aiohttp thread's connection here, even after request cancellation.
        with self.lock, closing(sqlite3.connect(self.path, timeout=5)) as db:
            if new_mode is not None:
                if new_mode not in MODES:
                    raise ValueError("mode")
                with db:
                    db.execute("update health_sync set mode=? where id=1", (new_mode,))
            if scan and mode(db) == "icloud":
                self.scan(db)
            return status(db)

    def scan(self, db):
        failed, issue = 0, ""
        try:
            paths = sorted(self.folder.iterdir())
        except OSError:
            paths, issue = [], "folder"
        seen = {p: (size, mt) for p, size, mt in db.execute("select path,size,mtime from health_files")}
        for f in paths:
            if f.name.endswith(".json.icloud"):
                issue = "download"
            if f.suffix.lower() != ".json" or f.name.startswith(".") or f.is_symlink():
                continue
            try:
                st = f.stat()
                sig = st.st_size, st.st_mtime_ns
                if seen.get(f.name) == sig:
                    continue
                if not f.is_file() or st.st_size > 32 * 1024**2:
                    raise ValueError("size")
                with f.open("rb") as fp:
                    data = fp.read(st.st_size + 1)
                if len(data) != st.st_size or f.stat().st_mtime_ns != st.st_mtime_ns:
                    raise ValueError("incomplete")
                stamp, more, rows = parse(data)
                with db:
                    db.executemany(UPSERT, rows)
                    changed_workouts = any(r[0] == "workout" for r in rows)
                    if changed_workouts:
                        reconcile_workouts(db)
                    # An older add arriving after a tombstone can still identify a legacy copy.
                    db.executemany(
                        """update health_samples set t_ms=?,end_ms=?,v=?
                        where kind=? and uid=? and deleted=1 and t_ms is null""",
                        ((a, b, v, k, u) for k, u, _, deleted, a, b, v, _, _ in rows if not deleted),
                    )
                    db.execute("insert or replace into health_files values(?,?,?,?)", (f.name, *sig, stamp))
                    db.execute(
                        """update health_sync set last_import=?,revision=revision+1,
                        pending_marks=max(pending_marks,?),
                        has_more=case when coalesce(last_export,0)<=? then ? else has_more end,
                        last_export=max(coalesce(last_export,0),?) where id=1""",
                        (now(), int(changed_workouts), stamp, more, stamp),
                    )
            except (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError, RecursionError):
                failed += 1
                issue = "file"
        if db.execute("select pending_marks from health_sync").fetchone()[0]:
            try:
                workouts = db.execute(
                    """select uid,t_ms,end_ms,s,origin from health_samples
                    where kind='workout' and deleted=0 and uid not in (select uid from health_duplicate_workouts) order by t_ms,uid"""
                ).fetchall()
                self.store().sync_health_workouts(workouts)
                with db:
                    db.execute("update health_sync set pending_marks=0")
            except Exception:
                issue = "marks"  # Keep pending until a later successful, idempotent projection.
        with db:
            db.execute("update health_sync set last_scan=?,failed=?,issue=?", (now(), failed, issue))
