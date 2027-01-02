#!/usr/bin/env python3
"""Molo Phase 1B 本地权威事务状态库（SQLite WAL + 短事务 + Fencing Token + 原子幂等）。

严格对齐 phase1b_design.md v2.11 与 Codex 终审加固要求：
1. 唯一权威管理：day_plans / utterance_ledger / pending_stage_queue / stage_runs /
   model_jobs / model_job_attempts / logical_stage_reservations / quota_ledger /
   provider_health / todos / todo_cancel_events / playbook_cards / delivery_outbox /
   api_idempotency / scheduler_lease / day_events；
2. 全链路 Fencing Token 校验：租约用实时 now_ms() 续期，所有后台写事务与 attempt 状态流转强制校验租约与 fence_token；
3. 独立逻辑阶段预留表 logical_stage_reservations + 崩溃恢复同步修复 model_jobs 与逻辑/物理额度；
4. 业务修改与 api_idempotency 认领同事务原子提交（带 request_hash 校验与 processing/completed 状态）。
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import random
import sqlite3
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

SCHEMA_SQL = """
create table if not exists day_plans (
    date text primary key,
    work_cutoff_ms integer,
    cutoff_frozen integer not null default 0,
    cutoff_reason text not null default '',
    input_rev text not null default '',
    classification_quality text not null default 'gps_complete',
    tail_confidence text not null default 'provisional_tail',
    active_rules_json text not null default '[]',
    upcoming_rules_json text not null default '[]',
    updated_ms integer not null default 0
);

create table if not exists utterance_ledger (
    date text not null,
    source_key text not null,
    device text not null default 'default',
    start_ms integer not null,
    end_ms integer not null,
    ver text not null default '0',
    content_hash text not null,
    who text,
    text text not null default '',
    draft integer not null default 0,
    hide integer not null default 0,
    low integer not null default 0,
    category text not null default 'life',
    reason text not null default '',
    bucket text not null default 'evening_base',
    status text not null default 'active',
    updated_ms integer not null default 0,
    primary key (date, source_key)
);
create index if not exists idx_utt_ledger_date_bucket on utterance_ledger(date, bucket, status);

create table if not exists pending_stage_queue (
    queue_key text primary key,
    date text not null,
    stage text not null,
    reason text not null default '',
    status text not null default 'pending',
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);
create index if not exists idx_pending_stage_status on pending_stage_queue(status, date, stage);

create table if not exists stage_runs (
    run_key text primary key,
    date text not null,
    stage text not null,
    status text not null default 'pending',
    input_fingerprint text not null default '',
    primary_hash text not null default '',
    primary_json text,
    second_opinion_json text,
    second_opinion_primary_hash text not null default '',
    covered_source_keys_json text not null default '[]',
    covered_hashes_json text not null default '{}',
    tail_confidence text not null default 'provisional_tail',
    bark_notified integer not null default 0,
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);
create index if not exists idx_stage_runs_date on stage_runs(date, stage);

create table if not exists model_jobs (
    job_key text primary key,
    provider text not null,
    date text not null,
    stage text not null,
    level integer not null default 0,
    batch_index integer not null default 0,
    input_hash text not null,
    prompt_version text not null,
    model text not null,
    status text not null default 'reserved',
    raw_output text,
    parsed_json text,
    error_kind text,
    error_msg text,
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);

create table if not exists model_job_attempts (
    attempt_id text primary key,
    job_key text not null,
    attempt_no integer not null,
    provider text not null,
    quota_day_key text not null,
    is_logical_start integer not null default 0,
    fence_token integer not null default 0,
    lease_name text not null default '',
    lease_owner text not null default '',
    lease_fence_token integer not null default 0,
    stale_after_ms integer not null default 0,
    state text not null,
    pid integer,
    quota_charged integer not null default 0,
    logical_settled integer not null default 0,
    started_ms integer not null default 0,
    finished_ms integer,
    exit_code integer,
    raw_output text,
    error_kind text,
    error_msg text,
    updated_ms integer not null default 0,
    unique (job_key, attempt_no)
);
create index if not exists idx_attempts_state on model_job_attempts(state, provider);

create table if not exists logical_stage_reservations (
    res_id text primary key,
    provider text not null,
    quota_day_key text not null,
    date text not null,
    stage text not null,
    fence_token integer not null default 0,
    lease_name text not null default '',
    lease_owner text not null default '',
    lease_fence_token integer not null default 0,
    stale_after_ms integer not null default 0,
    state text not null default 'active',
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);
create index if not exists idx_logical_res_state on logical_stage_reservations(state, provider);

create table if not exists quota_ledger (
    provider text not null,
    day_key text not null,
    logical_used integer not null default 0,
    logical_reserved integer not null default 0,
    physical_attempted integer not null default 0,
    physical_succeeded integer not null default 0,
    reserved integer not null default 0,
    updated_ms integer not null default 0,
    primary key (provider, day_key)
);

create table if not exists provider_health (
    provider text primary key,
    retry_after_ts real not null default 0,
    consecutive_rate_limits integer not null default 0,
    auth_broken integer not null default 0,
    last_error text,
    updated_ms integer not null default 0
);

create table if not exists todos (
    todo_id text primary key,
    date text not null,
    stage text not null,
    category text not null default 'work',
    owner text not null default 'unknown',
    commitment_level text not null default 'candidate',
    source_origin text not null default 'codex_primary',
    source_key text,
    source_content_hash text not null default '',
    gate_evidence_json text not null default '{}',
    source_time_ms integer not null default 0,
    source_quote text not null default '',
    actual_text text not null default '',
    title text not null,
    due_date text not null,
    due_time text not null default '07:30',
    due_kind text not null default '',
    reschedule_kind text not null default '',
    reschedule_due_date text,
    reschedule_due_time text,
    status text not null default 'candidate',
    version integer not null default 1,
    created_by text not null default 'molo',
    dedup_key text unique,
    apple_reminder_id text,
    last_synced_title text,
    last_synced_due text,
    last_synced_early_minutes integer,
    manual_locked integer not null default 0,
    pending_op text,
    op_token text,
    op_claimed_ms integer not null default 0,
    conflict_reason text,
    updated_ms integer not null default 0
);
create index if not exists idx_todos_date_status on todos(date, status);
create index if not exists idx_todos_due_status on todos(due_date, status);

create table if not exists todo_cancel_events (
    event_id text primary key,
    date text not null,
    target_todo_id text,
    target_dedup_key text,
    target_title_norm text,
    new_due_date text,
    new_due_time text,
    action text not null default 'cancel',
    source_key text,
    source_time_ms integer not null default 0,
    source_quote text not null default '',
    applied integer not null default 0,
    needs_manual_confirm integer not null default 0,
    created_ms integer not null default 0
);
create index if not exists idx_cancel_events_date on todo_cancel_events(date, applied);

create table if not exists playbook_cards (
    card_id text primary key,
    source_identity text unique,
    initial_category text not null,
    display_category text not null,
    date text not null,
    topic text not null default '',
    title text not null,
    insight text not null,
    actionable_rule text not null default '',
    source_key text,
    source_quote text not null default '',
    model text not null default '',
    status text not null default 'pending',
    version integer not null default 1,
    source_changed_note integer not null default 0,
    manual_edited integer not null default 0,
    created_ms integer not null default 0,
    decided_ms integer
);
create index if not exists idx_playbook_cat_status on playbook_cards(display_category, status);

create table if not exists delivery_outbox (
    target_key text primary key,
    kind text not null,
    date text,
    rel_path text,
    desired_revision integer not null default 1,
    delivered_revision integer not null default 0,
    status text not null default 'pending',
    attempts integer not null default 0,
    last_error text,
    rendered_revision integer not null default 0,
    rendered_sha256 text not null default '',
    updated_ms integer not null default 0
);
create index if not exists idx_outbox_status on delivery_outbox(status, kind);

create table if not exists api_idempotency (
    idem_key text primary key,
    endpoint text not null,
    request_hash text not null default '',
    state text not null default 'completed',
    op_token text not null default '',
    response_json text not null default '{}',
    status_code integer not null default 200,
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);

create table if not exists stage_consumed_utterances (
    date text not null,
    source_key text not null,
    content_hash text not null,
    category text not null default 'work',
    bucket text not null default 'work',
    deleted integer not null default 0,
    consumed_by_stage text not null default '',
    updated_ms integer not null default 0,
    primary key (date, source_key)
);
create index if not exists idx_consumed_date on stage_consumed_utterances(date, deleted);

create table if not exists apple_reconcile_log (
    log_id text primary key,
    todo_id text not null,
    date text not null,
    op text not null,
    op_token text not null,
    external_status text not null,
    apple_reminder_id text,
    synced_title text,
    synced_due text,
    detail text,
    created_ms integer not null default 0
);
create index if not exists idx_apple_reconcile_todo on apple_reconcile_log(todo_id, created_ms);

create table if not exists todo_op_results (
    op_token text primary key,
    todo_id text not null,
    action text not null,
    state text not null default 'pending',
    status_code integer not null default 202,
    body_json text not null default '{}',
    updated_ms integer not null default 0
);

create table if not exists scheduler_lease (
    lease_name text primary key,
    owner text not null,
    fence_token integer not null default 0,
    expires_ms integer not null default 0,
    updated_ms integer not null default 0
);

create table if not exists health_mark_links (
    mark_id text primary key, date text not null, start_ms integer not null,
    end_ms integer not null, protected integer not null default 0
);
create index if not exists health_mark_day on health_mark_links(date);

create table if not exists context_marks (
    mark_id text primary key,
    date text not null,
    start_ms integer not null,
    end_ms integer,
    tag text not null default 'meeting',
    location text not null default '',
    title text not null default '',
    note text not null default '',
    exclude_from_review integer not null default 0,
    source text not null default 'web',
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);
create index if not exists idx_context_marks_date on context_marks(date, start_ms);

create table if not exists speaker_personas (
    speaker_id text primary key,
    display_name text not null,
    relation text not null default 'other',
    persona_note text not null default '',
    aliases_json text not null default '[]',
    voice_enrolled integer not null default 0,
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);

create table if not exists periodic_reviews (
    period_key text primary key,
    period_type text not null,
    start_date text not null,
    end_date text not null,
    status text not null default 'pending',
    provider text not null default '',
    model text not null default '',
    summary_json text,
    markdown_path text not null default '',
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);
create index if not exists idx_periodic_type_start on periodic_reviews(period_type, start_date desc);

create table if not exists self_mirrors (
    mirror_key text primary key,
    kind text not null,
    month_key text not null default '',
    start_date text not null,
    end_date text not null,
    active_days integer not null default 0,
    status text not null default 'done',
    provider text not null default 'codex',
    model text not null default '',
    metrics_json text not null default '{}',
    portrait_json text,
    alt_provider text not null default '',
    alt_model text not null default '',
    alt_portrait_json text,
    markdown_path text not null default '',
    created_ms integer not null default 0,
    updated_ms integer not null default 0
);
create index if not exists idx_self_mirrors_kind_start on self_mirrors(kind, start_date desc);

create table if not exists day_events (
    event_key text primary key,
    date text not null,
    kind text not null,
    payload_json text not null default '{}',
    created_ms integer not null default 0
);

create table if not exists scene_cards (
    card_key text primary key,
    spans_json text not null default '[]',
    date text not null,
    a_ms integer not null,
    b_ms integer not null,
    mark_id text not null default '',
    stage text not null default '',
    scene_name text not null default '',
    title text not null default '',
    gist text not null default '',
    quote_text text not null default '',
    quote_who text not null default '',
    quote_t_ms integer,
    good text not null default '',
    improve text not null default '',
    source_origin text not null default '',
    updated_ms integer not null default 0
);
create index if not exists idx_scene_cards_date on scene_cards(date, a_ms);
"""


def now_ms() -> int:
    return int(time.time() * 1000)


def _pid_alive(pid: Optional[int]) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def speaker_name_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name.strip()).casefold()


def normalize_speaker_aliases(display_name: str, aliases: list[str]) -> list[str]:
    """去掉同一画像内的重复称呼，保留用户输入的顺序、字形和大小写。"""
    if not isinstance(aliases, list):
        raise ValueError("别名须为字符串列表")
    seen = {speaker_name_key(display_name)}
    result = []
    for raw in aliases:
        if not isinstance(raw, str) or any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in raw):
            raise ValueError("别名须为单行文本")
        name = raw.strip()
        key = speaker_name_key(name)
        if not key or key in seen:
            continue
        if len(name) > 40 or any(c in name for c in ",，、;；"):
            raise ValueError("请将别名分开填写，每个不超过 40 个字符")
        if len(result) >= 12:
            raise ValueError("每人最多可添加 12 个别名")
        seen.add(key)
        result.append(name)
    return result


def _speaker_record(row: sqlite3.Row) -> dict[str, Any]:
    record = dict(row)
    record["aliases"] = json.loads(record.pop("aliases_json"))
    return record


class MoloStateStore:
    """Short-transaction SQLite WAL authoritative store for Phase 1B."""

    def __init__(self, state_dir: Path | str):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "molo_state.db"
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("pragma journal_mode=WAL")
        conn.execute("pragma synchronous=NORMAL")
        conn.execute("pragma foreign_keys=ON")
        conn.execute("pragma busy_timeout=5000")
        return conn

    def init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            # 并发启动时另一个进程可能已补列。仅在确认列存在后忽略竞争错误。
            def has_aliases():
                return any(r["name"] == "aliases_json" for r in conn.execute("pragma table_info(speaker_personas)"))
            if not has_aliases():
                try:
                    conn.execute("alter table speaker_personas add column aliases_json text not null default '[]'")
                except sqlite3.OperationalError:
                    if not has_aliases():
                        raise
            # Safe additive migrations for DBs created before v2.11 final fixes
            migrations = (
                ("stage_runs", "covered_hashes_json text not null default '{}'"),
                ("todos", "source_content_hash text not null default ''"),
                ("todos", "gate_evidence_json text not null default '{}'"),
                ("todos", "due_kind text not null default ''"),
                ("todos", "reschedule_kind text not null default ''"),
                ("todo_cancel_events", "new_due_kind text not null default ''"),
                ("todos", "reschedule_due_date text"),
                ("todos", "reschedule_due_time text"),
                ("todos", "last_synced_early_minutes integer"),
                ("todos", "op_claimed_ms integer not null default 0"),
                ("todos", "api_op_token text not null default ''"),
                ("todo_cancel_events", "source_start_ms integer not null default 0"),
                ("delivery_outbox", "rendered_revision integer not null default 0"),
                ("delivery_outbox", "rendered_sha256 text not null default ''"),
                ("api_idempotency", "request_hash text not null default ''"),
                ("api_idempotency", "state text not null default 'completed'"),
                ("api_idempotency", "op_token text not null default ''"),
                ("api_idempotency", "updated_ms integer not null default 0"),
                ("playbook_cards", "manual_edited integer not null default 0"),
                ("playbook_cards", "is_principle integer not null default 0"),
                ("playbook_cards", "evidence_count integer not null default 1"),
                ("playbook_cards", "evidence_json text not null default '[]'"),
                ("model_jobs", "cli_session_id text not null default ''"),
                ("model_job_attempts", "lease_name text not null default ''"),
                ("model_job_attempts", "lease_owner text not null default ''"),
                ("model_job_attempts", "lease_fence_token integer not null default 0"),
                ("model_job_attempts", "stale_after_ms integer not null default 0"),
                ("logical_stage_reservations", "lease_name text not null default ''"),
                ("logical_stage_reservations", "lease_owner text not null default ''"),
                ("logical_stage_reservations", "lease_fence_token integer not null default 0"),
                ("logical_stage_reservations", "stale_after_ms integer not null default 0"),
                ("context_marks", "location text not null default ''"),
                ("scene_cards", "spans_json text not null default '[]'"),
            )
            for tbl, col_def in migrations:
                try:
                    conn.execute(f"alter table {tbl} add column {col_def}")
                except sqlite3.OperationalError:
                    pass
        finally:
            conn.close()

    @contextlib.contextmanager
    def read_tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("begin deferred")
            yield conn
        finally:
            try:
                if conn.in_transaction:
                    conn.execute("rollback")
            except sqlite3.Error:
                pass
            conn.close()

    @contextlib.contextmanager
    def write_tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("begin immediate")
            yield conn
            conn.execute("commit")
        except Exception:
            try:
                if conn.in_transaction:
                    conn.execute("rollback")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    # ---------- Scheduler Lease & Fencing Token (P0-08) ----------

    def acquire_lease(
        self, lease_name: str, owner: str, ttl_ms: int = 300_000, now: Optional[int] = None
    ) -> Optional[int]:
        with self.write_tx() as conn:
            ts = now if now is not None else now_ms()
            row = conn.execute(
                "select owner, fence_token, expires_ms from scheduler_lease where lease_name=?",
                (lease_name,),
            ).fetchone()
            if row is not None and row["owner"] != owner and int(row["expires_ms"]) > ts:
                return None
            new_fence = (int(row["fence_token"]) + 1) if row is not None else 1
            conn.execute(
                "insert or replace into scheduler_lease(lease_name, owner, fence_token, expires_ms, updated_ms) "
                "values(?,?,?,?,?)",
                (lease_name, owner, new_fence, ts + ttl_ms, ts),
            )
            return new_fence

    def renew_lease(
        self, lease_name: str, owner: str, fence_token: int, ttl_ms: int = 300_000, now: Optional[int] = None
    ) -> bool:
        """Always renews relative to real wall clock now_ms() unless explicitly injected in tests (P0-08)."""
        with self.write_tx() as conn:
            ts = now if now is not None else now_ms()
            cur = conn.execute(
                "update scheduler_lease set expires_ms=?, updated_ms=? "
                "where lease_name=? and owner=? and fence_token=? and expires_ms>?",
                (ts + ttl_ms, ts, lease_name, owner, fence_token, ts),
            )
            return (cur.rowcount or 0) == 1

    def release_lease(self, lease_name: str, owner: str, fence_token: int) -> None:
        with self.write_tx() as conn:
            conn.execute(
                "update scheduler_lease set expires_ms=0, updated_ms=? "
                "where lease_name=? and owner=? and fence_token=?",
                (now_ms(), lease_name, owner, fence_token),
            )

    def is_lease_active(self, lease_name: str, now: Optional[int] = None) -> bool:
        with self.read_tx() as conn:
            ts = now if now is not None else now_ms()
            row = conn.execute(
                "select 1 from scheduler_lease where lease_name=? and expires_ms>?",
                (lease_name, ts),
            ).fetchone()
            return row is not None

    def assert_lease_in_tx(
        self, conn: sqlite3.Connection, lease_name: str, owner: str, fence_token: int, now: Optional[int] = None
    ) -> bool:
        if fence_token <= 0:
            return True
        ts = now if now is not None else now_ms()
        if owner:
            row = conn.execute(
                "select 1 from scheduler_lease where lease_name=? and owner=? and fence_token=? and expires_ms>?",
                (lease_name, owner, fence_token, ts),
            ).fetchone()
        else:
            row = conn.execute(
                "select 1 from scheduler_lease where lease_name=? and fence_token=? and expires_ms>?",
                (lease_name, fence_token, ts),
            ).fetchone()
        return row is not None

    def require_lease_in_tx(
        self, conn: sqlite3.Connection, lease_name: str, owner: str, fence_token: int, now: Optional[int] = None
    ) -> bool:
        """Strict lease check: rejects missing lease_name/owner or non-positive fence_token."""
        if not lease_name or not owner or fence_token <= 0:
            return False
        ts = now if now is not None else now_ms()
        row = conn.execute(
            "select 1 from scheduler_lease where lease_name=? and owner=? and fence_token=? and expires_ms>?",
            (lease_name, owner, fence_token, ts),
        ).fetchone()
        return row is not None

    def _assert_leases_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        auto_fence_token: int = 0,
        auto_lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
        now: Optional[int] = None,
    ) -> bool:
        if auto_fence_token > 0 and not self.assert_lease_in_tx(
            conn, "auto_review", auto_lease_owner, auto_fence_token, now=now
        ):
            return False
        if extra_lease_name:
            if not self.require_lease_in_tx(
                conn, extra_lease_name, extra_lease_owner, extra_fence_token, now=now
            ):
                return False
        return True

    def claim_mirror_lock(
        self,
        mirror_key: str,
        owner: str,
        ttl_ms: int = 360_000,
        *,
        skip_if_exists: bool = False,
        auto_fence_token: int = 0,
        auto_lease_owner: str = "",
        now: Optional[int] = None,
    ) -> dict[str, Any]:
        """Atomically claim per-mirror_key lease (+ optional skip_if_exists check) in a single write_tx."""
        lease_name = f"self_mirror:{mirror_key}"
        with self.write_tx() as conn:
            ts = now if now is not None else now_ms()
            if auto_fence_token > 0 and not self.assert_lease_in_tx(
                conn, "auto_review", auto_lease_owner, auto_fence_token, now=ts
            ):
                return {"status": "lease_fenced", "reason": "auto_lease_fenced"}
            row = conn.execute(
                "select owner, fence_token, expires_ms from scheduler_lease where lease_name=?",
                (lease_name,),
            ).fetchone()
            if row is not None and row["owner"] != owner and int(row["expires_ms"]) > ts:
                return {"status": "in_progress", "reason": "mirror_already_running"}
            if skip_if_exists:
                ex = conn.execute(
                    "select status from self_mirrors where mirror_key=?", (mirror_key,)
                ).fetchone()
                if ex and str(ex["status"] or "") == "done":
                    return {"status": "already_exists", "reason": "monthly_mirror_already_exists"}
            new_fence = (int(row["fence_token"]) + 1) if row is not None else 1
            conn.execute(
                "insert or replace into scheduler_lease(lease_name, owner, fence_token, expires_ms, updated_ms) "
                "values(?,?,?,?,?)",
                (lease_name, owner, new_fence, ts + ttl_ms, ts),
            )
            return {
                "status": "claimed",
                "lease_name": lease_name,
                "owner": owner,
                "fence_token": new_fence,
            }

    # ---------- Provider Health & Quota Ledger ----------

    def get_provider_health(self, provider: str) -> dict[str, Any]:
        with self.read_tx() as conn:
            row = conn.execute(
                "select provider, retry_after_ts, consecutive_rate_limits, auth_broken, last_error, updated_ms "
                "from provider_health where provider=?",
                (provider,),
            ).fetchone()
            if not row:
                return {
                    "provider": provider,
                    "retry_after_ts": 0.0,
                    "consecutive_rate_limits": 0,
                    "auth_broken": 0,
                    "last_error": None,
                    "updated_ms": 0,
                }
            return dict(row)

    def update_provider_health(
        self,
        provider: str,
        *,
        retry_after_ts: Optional[float] = None,
        consecutive_rate_limits: Optional[int] = None,
        increment_rate_limit: bool = False,
        auth_broken: Optional[int] = None,
        last_error: Optional[str] = None,
        reset_on_success: bool = False,
        reset_if_updated_before_ms: Optional[int] = None,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
    ) -> bool:
        with self.write_tx() as conn:
            ts = now_ms()
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=fence_token,
                auto_lease_owner=lease_owner,
                extra_lease_name=extra_lease_name,
                extra_lease_owner=extra_lease_owner,
                extra_fence_token=extra_fence_token,
                now=ts,
            ):
                return False
            cur = conn.execute(
                "select retry_after_ts, consecutive_rate_limits, auth_broken, last_error, updated_ms "
                "from provider_health where provider=?",
                (provider,),
            ).fetchone()
            ra = float(cur["retry_after_ts"]) if cur else 0.0
            crl = int(cur["consecutive_rate_limits"]) if cur else 0
            ab = int(cur["auth_broken"]) if cur else 0
            le = cur["last_error"] if cur else None
            cur_upd = int(cur["updated_ms"] or 0) if cur else 0
            if reset_on_success:
                # Version guard: never wipe newer rate-limit/auth failures recorded by a concurrent task!
                if reset_if_updated_before_ms is not None and cur_upd > int(reset_if_updated_before_ms):
                    return True
                ra, crl, ab, le = 0.0, 0, 0, None
            else:
                if increment_rate_limit:
                    crl += 1
                    if retry_after_ts is None:
                        backoff = min(7200.0, (300.0 * (2 ** min(crl - 1, 4))) + random.uniform(15.0, 90.0))
                        retry_after_ts = (ts / 1000.0) + backoff
                elif consecutive_rate_limits is not None:
                    crl = int(consecutive_rate_limits)
                if retry_after_ts is not None:
                    ra = max(ra, float(retry_after_ts))
                if auth_broken is not None:
                    ab = int(auth_broken)
                    if not ab:
                        le = None
                if last_error is not None:
                    le = str(last_error)[:300]
            conn.execute(
                "insert or replace into provider_health("
                "provider, retry_after_ts, consecutive_rate_limits, auth_broken, last_error, updated_ms"
                ") values(?,?,?,?,?,?)",
                (provider, ra, crl, ab, le, ts),
            )
            return True

    def get_quota_snapshot(self, provider: str, day_key: str) -> dict[str, int]:
        with self.read_tx() as conn:
            row = conn.execute(
                "select logical_used, logical_reserved, physical_attempted, physical_succeeded, reserved "
                "from quota_ledger where provider=? and day_key=?",
                (provider, day_key),
            ).fetchone()
            if not row:
                return {
                    "logical_used": 0,
                    "logical_reserved": 0,
                    "physical_attempted": 0,
                    "physical_succeeded": 0,
                    "reserved": 0,
                }
            return {k: int(row[k] or 0) for k in row.keys()}

    # ---------- Independent Logical Stage Quota Reservations (P1-02) ----------

    def reserve_logical_stage(
        self,
        *,
        provider: str,
        quota_day_key: str,
        date_str: str,
        stage: str,
        daily_logical_limit: int,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
        stale_after_ms: int = 0,
        now_ts: Optional[float] = None,
    ) -> dict[str, Any]:
        with self.write_tx() as conn:
            ts_sec = now_ts if now_ts is not None else time.time()
            ts = int(ts_sec * 1000)
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=fence_token,
                auto_lease_owner=lease_owner,
                extra_lease_name=extra_lease_name,
                extra_lease_owner=extra_lease_owner,
                extra_fence_token=extra_fence_token,
                now=ts,
            ):
                return {"status": "lease_fenced", "reason": "lease_fenced"}
            ph = conn.execute(
                "select retry_after_ts, auth_broken from provider_health where provider=?",
                (provider,),
            ).fetchone()
            if ph is not None:
                if int(ph["auth_broken"] or 0):
                    return {"status": "blocked", "reason": "auth_broken"}
                if float(ph["retry_after_ts"] or 0) > ts_sec:
                    return {"status": "deferred_quota", "reason": "provider_cooldown"}
            conn.execute(
                "insert or ignore into quota_ledger(provider, day_key, updated_ms) values(?,?,?)",
                (provider, quota_day_key, ts),
            )
            q = conn.execute(
                "select logical_used, logical_reserved from quota_ledger where provider=? and day_key=?",
                (provider, quota_day_key),
            ).fetchone()
            if int(q["logical_used"] or 0) + int(q["logical_reserved"] or 0) >= daily_logical_limit:
                return {"status": "deferred_quota", "reason": "daily_logical_limit_reached"}
            res_id = f"lres-{provider}-{uuid.uuid4().hex[:10]}"
            conn.execute(
                "update quota_ledger set logical_reserved=logical_reserved+1, updated_ms=? "
                "where provider=? and day_key=?",
                (ts, provider, quota_day_key),
            )
            conn.execute(
                "insert into logical_stage_reservations("
                "res_id, provider, quota_day_key, date, stage, fence_token, "
                "lease_name, lease_owner, lease_fence_token, stale_after_ms, state, created_ms, updated_ms"
                ") values(?,?,?,?,?,?,?,?,?,?,'active',?,?)",
                (
                    res_id, provider, quota_day_key, date_str, stage, fence_token,
                    extra_lease_name, extra_lease_owner, int(extra_fence_token or 0), int(stale_after_ms or 0),
                    ts, ts,
                ),
            )
            return {"status": "reserved", "res_id": res_id}

    def settle_logical_stage_by_id(
        self,
        res_id: str,
        *,
        succeeded: bool,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
    ) -> bool:
        """Idempotent & lease-fenced settlement of a logical stage reservation (P0-08)."""
        if not res_id:
            return False
        with self.write_tx() as conn:
            ts = now_ms()
            row = conn.execute(
                "select provider, quota_day_key, fence_token, state from logical_stage_reservations where res_id=?",
                (res_id,),
            ).fetchone()
            if not row or row["state"] != "active":
                return False
            eff_fence = fence_token if fence_token > 0 else int(row["fence_token"] or 0)
            lease_ok = self._assert_leases_in_tx(
                conn,
                auto_fence_token=eff_fence,
                auto_lease_owner=lease_owner,
                extra_lease_name=extra_lease_name,
                extra_lease_owner=extra_lease_owner,
                extra_fence_token=extra_fence_token,
                now=ts,
            )
            if not lease_ok:
                # Fenced actor: release logical_reserved safely without crediting logical_used, and reject!
                cur = conn.execute(
                    "update logical_stage_reservations set state='fenced_stale', updated_ms=? where res_id=? and state='active'",
                    (ts, res_id),
                )
                if (cur.rowcount or 0) == 1:
                    conn.execute(
                        "update quota_ledger set logical_reserved=max(0, logical_reserved-1), updated_ms=? "
                        "where provider=? and day_key=?",
                        (ts, row["provider"], row["quota_day_key"]),
                    )
                return False
            new_state = "succeeded" if succeeded else "aborted"
            cur = conn.execute(
                "update logical_stage_reservations set state=?, updated_ms=? where res_id=? and state='active'",
                (new_state, ts, res_id),
            )
            if (cur.rowcount or 0) != 1:
                return False
            conn.execute(
                "update quota_ledger set logical_reserved=max(0, logical_reserved-1), "
                "logical_used=logical_used+?, updated_ms=? where provider=? and day_key=?",
                (1 if succeeded else 0, ts, row["provider"], row["quota_day_key"]),
            )
            return True

    def recover_stale_attempts(self, timeout_ms: int = 270_000, now: Optional[int] = None) -> list[dict[str, Any]]:
        """Crash recovery for model_job_attempts, model_jobs, AND logical_stage_reservations (P1-02, P0-07)."""
        recovered: list[dict[str, Any]] = []
        with self.write_tx() as conn:
            ts = now if now is not None else now_ms()
            # 1. Recover physical attempts & corresponding model_jobs
            rows = conn.execute(
                "select * from model_job_attempts where state in ('reserved', 'spawning', 'running')"
            ).fetchall()
            for r in rows:
                state = r["state"]
                started = int(r["started_ms"] or 0)
                age = ts - int(r["updated_ms"] or started)
                stale_after = int(r["stale_after_ms"] or 0) if "stale_after_ms" in r.keys() else 0
                eff_timeout_ms = max(timeout_ms, stale_after - started) if (stale_after > 0 and started > 0) else timeout_ms
                bound_lease = str(r["lease_name"] or "") if "lease_name" in r.keys() else ""
                bound_owner = str(r["lease_owner"] or "") if "lease_owner" in r.keys() else ""
                bound_fence = int(r["lease_fence_token"] or 0) if "lease_fence_token" in r.keys() else 0
                pid = r["pid"]
                stale = False
                if bound_lease:
                    # Lease-bound attempt (e.g. self_mirror): while the exact lease generation is active,
                    # do NOT falsely reap just because the child CLI pid exited before save_attempt_raw_result!
                    lease_alive = self.require_lease_in_tx(conn, bound_lease, bound_owner, bound_fence, now=ts)
                    if not lease_alive:
                        stale = True
                    elif stale_after > 0:
                        stale = ts > stale_after
                    else:
                        stale = age > eff_timeout_ms
                elif state == "reserved":
                    stale = age > 60_000
                elif state == "spawning":
                    stale = age > eff_timeout_ms
                elif state == "running":
                    stale = (pid is not None and not _pid_alive(int(pid))) or age > eff_timeout_ms
                if not stale:
                    continue

                prov = r["provider"]
                dkey = r["quota_day_key"]
                charged = int(r["quota_charged"] or 0)
                is_log = int(r["is_logical_start"] or 0)
                log_set = int(r["logical_settled"] or 0)

                if state == "reserved":
                    new_state = "aborted_before_spawn"
                    conn.execute(
                        "update quota_ledger set reserved=max(0, reserved-1), "
                        "logical_reserved=max(0, logical_reserved-?), updated_ms=? "
                        "where provider=? and day_key=?",
                        (1 if (is_log and not log_set) else 0, ts, prov, dkey),
                    )
                    conn.execute(
                        "update model_job_attempts set state=?, logical_settled=1, finished_ms=?, updated_ms=? "
                        "where attempt_id=?",
                        (new_state, ts, ts, r["attempt_id"]),
                    )
                    # P1-02 FIX: ALSO transition model_jobs out of 'reserved' so job can be re-reserved!
                    conn.execute(
                        "update model_jobs set status=?, error_kind='aborted_before_spawn', updated_ms=? "
                        "where job_key=? and status='reserved'",
                        (new_state, ts, r["job_key"]),
                    )
                elif state == "spawning":
                    new_state = "unknown_outcome"
                    if charged == 0:
                        conn.execute(
                            "update quota_ledger set reserved=max(0, reserved-1), "
                            "physical_attempted=physical_attempted+1, "
                            "logical_reserved=max(0, logical_reserved-?), updated_ms=? "
                            "where provider=? and day_key=?",
                            (1 if (is_log and not log_set) else 0, ts, prov, dkey),
                        )
                    conn.execute(
                        "update model_job_attempts set state=?, quota_charged=1, logical_settled=1, "
                        "finished_ms=?, error_kind='crash_spawning', updated_ms=? where attempt_id=?",
                        (new_state, ts, ts, r["attempt_id"]),
                    )
                    conn.execute(
                        "update model_jobs set status='unknown_outcome', error_kind='crash_spawning', updated_ms=? "
                        "where job_key=? and status in ('reserved','spawning','running')",
                        (ts, r["job_key"]),
                    )
                else:
                    # running: already quota_charged==1 -> ZERO extra physical deduction!
                    new_state = "unknown_outcome"
                    if is_log and not log_set:
                        conn.execute(
                            "update quota_ledger set logical_reserved=max(0, logical_reserved-1), updated_ms=? "
                            "where provider=? and day_key=?",
                            (ts, prov, dkey),
                        )
                    conn.execute(
                        "update model_job_attempts set state=?, logical_settled=1, finished_ms=?, "
                        "error_kind='crash_running', updated_ms=? where attempt_id=?",
                        (new_state, ts, ts, r["attempt_id"]),
                    )
                    conn.execute(
                        "update model_jobs set status='unknown_outcome', error_kind='crash_running', updated_ms=? "
                        "where job_key=? and status in ('reserved','spawning','running')",
                        (ts, r["job_key"]),
                    )
                recovered.append({"kind": "attempt", "attempt_id": r["attempt_id"], "job_key": r["job_key"], "from": state, "to": new_state})

            # 2. P1-02 FIX: Recover orphaned logical_stage_reservations (e.g. crash between Map batches!)
            lease_row = conn.execute(
                "select fence_token, expires_ms from scheduler_lease where lease_name='auto_review'"
            ).fetchone()
            cur_fence = int(lease_row["fence_token"]) if lease_row else 0
            cur_exp = int(lease_row["expires_ms"]) if lease_row else 0

            lrows = conn.execute(
                "select * from logical_stage_reservations where state='active'"
            ).fetchall()
            for lr in lrows:
                lf = int(lr["fence_token"] or 0)
                age = ts - int(lr["updated_ms"] or lr["created_ms"] or 0)
                bound_l_lease = str(lr["lease_name"] or "") if "lease_name" in lr.keys() else ""
                bound_l_owner = str(lr["lease_owner"] or "") if "lease_owner" in lr.keys() else ""
                bound_l_fence = int(lr["lease_fence_token"] or 0) if "lease_fence_token" in lr.keys() else 0
                l_stale_after = int(lr["stale_after_ms"] or 0) if "stale_after_ms" in lr.keys() else 0
                orphaned = False
                if lf > 0:
                    if lf < cur_fence or (lf == cur_fence and cur_exp <= ts):
                        orphaned = True
                if not orphaned and bound_l_lease:
                    lease_alive = self.require_lease_in_tx(conn, bound_l_lease, bound_l_owner, bound_l_fence, now=ts)
                    if not lease_alive:
                        orphaned = True
                    elif l_stale_after > 0:
                        orphaned = ts > l_stale_after
                    else:
                        orphaned = age > timeout_ms * 2
                elif not orphaned:
                    if l_stale_after > 0:
                        orphaned = ts > l_stale_after
                    elif age > timeout_ms * 2:
                        orphaned = True
                if not orphaned:
                    continue
                conn.execute(
                    "update logical_stage_reservations set state='aborted', updated_ms=? where res_id=? and state='active'",
                    (ts, lr["res_id"]),
                )
                conn.execute(
                    "update quota_ledger set logical_reserved=max(0, logical_reserved-1), updated_ms=? "
                    "where provider=? and day_key=?",
                    (ts, lr["provider"], lr["quota_day_key"]),
                )
                recovered.append({"kind": "logical_stage", "res_id": lr["res_id"], "provider": lr["provider"], "to": "aborted"})
        return recovered

    def reserve_model_attempt(
        self,
        *,
        job_key: str,
        provider: str,
        date_str: str,
        stage: str,
        level: int,
        batch_index: int,
        input_hash: str,
        prompt_version: str,
        model: str,
        quota_day_key: str,
        daily_logical_limit: int,
        daily_physical_limit: int,
        is_logical_start: bool,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
        stale_after_ms: int = 0,
        now_ts: Optional[float] = None,
        count_quota: bool = True,
    ) -> dict[str, Any]:
        """Atomic check-BEFORE-reserve for physical (& optional inline logical) quotas with strict fencing (P0-08)."""
        with self.write_tx() as conn:
            ts_sec = now_ts if now_ts is not None else time.time()
            ts = int(ts_sec * 1000)
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=fence_token,
                auto_lease_owner=lease_owner,
                extra_lease_name=extra_lease_name,
                extra_lease_owner=extra_lease_owner,
                extra_fence_token=extra_fence_token,
                now=ts,
            ):
                return {"status": "lease_fenced", "reason": "lease_fenced"}

            existing = conn.execute("select * from model_jobs where job_key=?", (job_key,)).fetchone()
            if existing is not None:
                st = existing["status"]
                if st in ("result_saved", "committed") and existing["parsed_json"]:
                    return {"status": "cached", "job": dict(existing)}
                if st in ("reserved", "spawning", "running"):
                    return {"status": "in_progress", "job": dict(existing)}

            if count_quota:
                ph = conn.execute(
                    "select retry_after_ts, auth_broken from provider_health where provider=?",
                    (provider,),
                ).fetchone()
                if ph is not None:
                    if int(ph["auth_broken"] or 0):
                        return {"status": "blocked", "reason": "auth_broken"}
                    if float(ph["retry_after_ts"] or 0) > ts_sec:
                        return {"status": "deferred_quota", "reason": "provider_cooldown", "retry_after_ts": float(ph["retry_after_ts"])}

                conn.execute(
                    "insert or ignore into quota_ledger(provider, day_key, updated_ms) values(?,?,?)",
                    (provider, quota_day_key, ts),
                )
                q = conn.execute(
                    "select logical_used, logical_reserved, physical_attempted, reserved "
                    "from quota_ledger where provider=? and day_key=?",
                    (provider, quota_day_key),
                ).fetchone()
                phys_used = int(q["physical_attempted"] or 0) + int(q["reserved"] or 0)
                if phys_used >= daily_physical_limit:
                    return {"status": "deferred_quota", "reason": "daily_physical_limit_reached"}
                if is_logical_start:
                    log_used = int(q["logical_used"] or 0) + int(q["logical_reserved"] or 0)
                    if log_used >= daily_logical_limit:
                        return {"status": "deferred_quota", "reason": "daily_logical_limit_reached"}

                conn.execute(
                    "update quota_ledger set reserved=reserved+1, logical_reserved=logical_reserved+?, updated_ms=? "
                    "where provider=? and day_key=?",
                    (1 if is_logical_start else 0, ts, provider, quota_day_key),
                )

            conn.execute(
                "insert into model_jobs("
                "job_key, provider, date, stage, level, batch_index, input_hash, prompt_version, model, status, created_ms, updated_ms"
                ") values(?,?,?,?,?,?,?,?,?,'reserved',?,?) "
                "on conflict(job_key) do update set status='reserved', updated_ms=excluded.updated_ms",
                (job_key, provider, date_str, stage, level, batch_index, input_hash, prompt_version, model, ts, ts),
            )
            max_no = conn.execute(
                "select coalesce(max(attempt_no), 0) from model_job_attempts where job_key=?",
                (job_key,),
            ).fetchone()[0]
            attempt_no = int(max_no or 0) + 1
            attempt_id = f"{job_key[:16]}-a{attempt_no}-{uuid.uuid4().hex[:6]}"
            conn.execute(
                "insert into model_job_attempts("
                "attempt_id, job_key, attempt_no, provider, quota_day_key, is_logical_start, fence_token, "
                "lease_name, lease_owner, lease_fence_token, stale_after_ms, "
                "state, pid, quota_charged, logical_settled, started_ms, updated_ms"
                ") values(?,?,?,?,?,?,?,?,?,?,?,'reserved',null,0,0,?,?)",
                (
                    attempt_id, job_key, attempt_no, provider, quota_day_key,
                    1 if is_logical_start else 0, fence_token,
                    extra_lease_name, extra_lease_owner, int(extra_fence_token or 0), int(stale_after_ms or 0),
                    ts, ts,
                ),
            )
            return {"status": "reserved", "attempt_id": attempt_id, "attempt_no": attempt_no}

    def mark_attempt_spawning(
        self,
        attempt_id: str,
        job_key: str,
        *,
        count_quota: bool = True,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
        verify_in_tx: Optional[Callable[[sqlite3.Connection], Optional[tuple[str, str]]]] = None,
        result_meta: Optional[dict[str, Any]] = None,
    ) -> bool:
        with self.write_tx() as conn:
            ts = now_ms()
            row = conn.execute(
                "select provider, quota_day_key, quota_charged, is_logical_start, logical_settled, state, "
                "fence_token, lease_name, lease_owner, lease_fence_token "
                "from model_job_attempts where attempt_id=? and fence_token=?",
                (attempt_id, fence_token),
            ).fetchone()
            if not row or row["state"] != "reserved":
                return False
            eff_fence = fence_token if fence_token > 0 else int(row["fence_token"] or 0)
            eff_extra_name = extra_lease_name or str(row["lease_name"] or "")
            eff_extra_owner = extra_lease_owner or str(row["lease_owner"] or "")
            eff_extra_fence = extra_fence_token if extra_fence_token > 0 else int(row["lease_fence_token"] or 0)
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=eff_fence,
                auto_lease_owner=lease_owner,
                extra_lease_name=eff_extra_name,
                extra_lease_owner=eff_extra_owner,
                extra_fence_token=eff_extra_fence,
                now=ts,
            ):
                if count_quota and int(row["quota_charged"] or 0) == 0:
                    conn.execute(
                        "update quota_ledger set reserved=max(0, reserved-1), "
                        "logical_reserved=max(0, logical_reserved-?), updated_ms=? where provider=? and day_key=?",
                        (
                            1 if (int(row["is_logical_start"] or 0) and not int(row["logical_settled"] or 0)) else 0,
                            ts,
                            row["provider"],
                            row["quota_day_key"],
                        ),
                    )
                conn.execute(
                    "update model_job_attempts set state='fenced_stale', logical_settled=1, "
                    "finished_ms=?, error_kind='lease_fenced', updated_ms=? where attempt_id=? and state='reserved'",
                    (ts, ts, attempt_id),
                )
                conn.execute(
                    "update model_jobs set status='aborted_fenced', error_kind='lease_fenced', updated_ms=? "
                    "where job_key=? and status='reserved'",
                    (ts, job_key),
                )
                if isinstance(result_meta, dict):
                    result_meta["failure_status"] = "lease_fenced"
                    result_meta["failure_reason"] = "lease_fenced"
                return False
            if verify_in_tx is not None:
                v_err = verify_in_tx(conn)
                if v_err is not None:
                    if count_quota and int(row["quota_charged"] or 0) == 0:
                        conn.execute(
                            "update quota_ledger set reserved=max(0, reserved-1), "
                            "logical_reserved=max(0, logical_reserved-?), updated_ms=? where provider=? and day_key=?",
                            (
                                1 if (int(row["is_logical_start"] or 0) and not int(row["logical_settled"] or 0)) else 0,
                                ts,
                                row["provider"],
                                row["quota_day_key"],
                            ),
                        )
                    conn.execute(
                        "update model_job_attempts set state='aborted_before_spawn', logical_settled=1, "
                        "finished_ms=?, error_kind=?, error_msg=?, updated_ms=? where attempt_id=? and state='reserved'",
                        (ts, str(v_err[1])[:80], str(v_err[1])[:80], ts, attempt_id),
                    )
                    conn.execute(
                        "update model_jobs set status='aborted_before_spawn', error_kind=?, error_msg=?, updated_ms=? "
                        "where job_key=? and status='reserved'",
                        (str(v_err[1])[:80], str(v_err[1])[:80], ts, job_key),
                    )
                    if isinstance(result_meta, dict):
                        result_meta["failure_status"] = v_err[0]
                        result_meta["failure_reason"] = v_err[1]
                    return False
            cur = conn.execute(
                "update model_job_attempts set state='spawning', updated_ms=? "
                "where attempt_id=? and state='reserved' and fence_token=?",
                (ts, attempt_id, fence_token),
            )
            if (cur.rowcount or 0) != 1:
                return False
            conn.execute("update model_jobs set status='spawning', updated_ms=? where job_key=?", (ts, job_key))
            return True

    def mark_attempt_running(
        self,
        attempt_id: str,
        job_key: str,
        pid: int,
        *,
        count_quota: bool = True,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
    ) -> bool:
        """P0-08: Verify active scheduler_lease (and optional extra lease) before transitioning attempt to running!"""
        with self.write_tx() as conn:
            ts = now_ms()
            row = conn.execute(
                "select provider, quota_day_key, quota_charged, is_logical_start, logical_settled, state, "
                "fence_token, lease_name, lease_owner, lease_fence_token "
                "from model_job_attempts where attempt_id=? and fence_token=?",
                (attempt_id, fence_token),
            ).fetchone()
            if not row or row["state"] not in ("reserved", "spawning"):
                return False
            eff_fence = fence_token if fence_token > 0 else int(row["fence_token"] or 0)
            eff_extra_name = extra_lease_name or str(row["lease_name"] or "")
            eff_extra_owner = extra_lease_owner or str(row["lease_owner"] or "")
            eff_extra_fence = extra_fence_token if extra_fence_token > 0 else int(row["lease_fence_token"] or 0)
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=eff_fence,
                auto_lease_owner=lease_owner,
                extra_lease_name=eff_extra_name,
                extra_lease_owner=eff_extra_owner,
                extra_fence_token=eff_extra_fence,
                now=ts,
            ):
                # Fenced actor: account for physical spawn if pid > 0, release reservation, never mark job running!
                if count_quota and int(row["quota_charged"] or 0) == 0:
                    conn.execute(
                        "update quota_ledger set reserved=max(0, reserved-1), physical_attempted=physical_attempted+?, "
                        "logical_reserved=max(0, logical_reserved-?), updated_ms=? where provider=? and day_key=?",
                        (
                            1 if pid > 0 else 0,
                            1 if (int(row["is_logical_start"] or 0) and not int(row["logical_settled"] or 0)) else 0,
                            ts,
                            row["provider"],
                            row["quota_day_key"],
                        ),
                    )
                conn.execute(
                    "update model_job_attempts set state='fenced_stale', pid=?, quota_charged=?, logical_settled=1, "
                    "finished_ms=?, error_kind='lease_fenced', updated_ms=? where attempt_id=? and state in ('reserved','spawning')",
                    (pid if pid > 0 else None, 1 if pid > 0 else 0, ts, ts, attempt_id),
                )
                conn.execute(
                    "update model_jobs set status='aborted_fenced', error_kind='lease_fenced', updated_ms=? "
                    "where job_key=? and status in ('reserved','spawning')",
                    (ts, job_key),
                )
                return False

            if count_quota and int(row["quota_charged"] or 0) == 0:
                conn.execute(
                    "update quota_ledger set reserved=max(0, reserved-1), physical_attempted=physical_attempted+1, updated_ms=? "
                    "where provider=? and day_key=?",
                    (ts, row["provider"], row["quota_day_key"]),
                )
            cur = conn.execute(
                "update model_job_attempts set state='running', pid=?, quota_charged=1, updated_ms=? "
                "where attempt_id=? and state in ('reserved','spawning') and fence_token=?",
                (pid, ts, attempt_id, fence_token),
            )
            if (cur.rowcount or 0) != 1:
                return False
            conn.execute("update model_jobs set status='running', updated_ms=? where job_key=?", (ts, job_key))
            return True

    def save_attempt_raw_result(
        self,
        attempt_id: str,
        job_key: str,
        *,
        exit_code: int,
        raw_output: str,
        parsed_json: Optional[dict[str, Any]] = None,
        status: str = "result_saved",
        error_kind: Optional[str] = None,
        error_msg: Optional[str] = None,
        count_quota: bool = True,
        settle_logical_success: bool = False,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
        cli_session_id: Optional[str] = None,
    ) -> bool:
        """P0-08: Verify active leases; fenced actors archive audit-only and NEVER pollute model_jobs cache!"""
        parsed_str = json.dumps(parsed_json, ensure_ascii=False) if parsed_json is not None else None
        with self.write_tx() as conn:
            ts = now_ms()
            row = conn.execute(
                "select provider, quota_day_key, quota_charged, is_logical_start, logical_settled, state, "
                "fence_token, lease_name, lease_owner, lease_fence_token "
                "from model_job_attempts where attempt_id=? and fence_token=?",
                (attempt_id, fence_token),
            ).fetchone()
            if not row or row["state"] not in ("reserved", "spawning", "running"):
                return False

            eff_fence = fence_token if fence_token > 0 else int(row["fence_token"] or 0)
            eff_extra_name = extra_lease_name or str(row["lease_name"] or "")
            eff_extra_owner = extra_lease_owner or str(row["lease_owner"] or "")
            eff_extra_fence = extra_fence_token if extra_fence_token > 0 else int(row["lease_fence_token"] or 0)
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=eff_fence,
                auto_lease_owner=lease_owner,
                extra_lease_name=eff_extra_name,
                extra_lease_owner=eff_extra_owner,
                extra_fence_token=eff_extra_fence,
                now=ts,
            ):
                # Fenced actor: account physical quota if uncharged, archive audit ONLY, NEVER touch model_jobs cache!
                if count_quota:
                    prov, dkey = row["provider"], row["quota_day_key"]
                    charged = int(row["quota_charged"] or 0)
                    is_log = int(row["is_logical_start"] or 0)
                    log_set = int(row["logical_settled"] or 0)
                    if charged == 0:
                        conn.execute(
                            "update quota_ledger set reserved=max(0, reserved-1), physical_attempted=physical_attempted+?, "
                            "logical_reserved=max(0, logical_reserved-?), updated_ms=? where provider=? and day_key=?",
                            (
                                0 if status == "aborted_before_spawn" else 1,
                                1 if (is_log and not log_set) else 0,
                                ts,
                                prov,
                                dkey,
                            ),
                        )
                    elif is_log and not log_set:
                        conn.execute(
                            "update quota_ledger set logical_reserved=max(0, logical_reserved-1), updated_ms=? "
                            "where provider=? and day_key=?",
                            (ts, prov, dkey),
                        )
                conn.execute(
                    "update model_job_attempts set state='fenced_audit', quota_charged=case when ?='aborted_before_spawn' then quota_charged else 1 end, "
                    "logical_settled=1, finished_ms=?, exit_code=?, raw_output=?, error_kind='lease_fenced', error_msg=?, updated_ms=? "
                    "where attempt_id=? and state in ('reserved','spawning','running') and fence_token=?",
                    (status, ts, exit_code, raw_output[:8000] if raw_output else "", "fenced_result_discarded_for_audit", ts, attempt_id, fence_token),
                )
                conn.execute(
                    "update model_jobs set status='aborted_fenced', error_kind='lease_fenced', updated_ms=? "
                    "where job_key=? and status in ('reserved','spawning','running')",
                    (ts, job_key),
                )
                return False

            if count_quota:
                prov, dkey = row["provider"], row["quota_day_key"]
                charged = int(row["quota_charged"] or 0)
                is_log = int(row["is_logical_start"] or 0)
                log_set = int(row["logical_settled"] or 0)
                if status == "aborted_before_spawn":
                    if charged == 0:
                        conn.execute(
                            "update quota_ledger set reserved=max(0, reserved-1), "
                            "logical_reserved=max(0, logical_reserved-?), updated_ms=? "
                            "where provider=? and day_key=?",
                            (1 if (is_log and not log_set) else 0, ts, prov, dkey),
                        )
                else:
                    if charged == 0:
                        conn.execute(
                            "update quota_ledger set reserved=max(0, reserved-1), physical_attempted=physical_attempted+1, updated_ms=? "
                            "where provider=? and day_key=?",
                            (ts, prov, dkey),
                        )
                    if status in ("result_saved", "committed"):
                        conn.execute(
                            "update quota_ledger set physical_succeeded=physical_succeeded+1, updated_ms=? "
                            "where provider=? and day_key=?",
                            (ts, prov, dkey),
                        )
                    if is_log and not log_set and (settle_logical_success or status not in ("result_saved", "committed")):
                        conn.execute(
                            "update quota_ledger set logical_reserved=max(0, logical_reserved-1), "
                            "logical_used=logical_used+?, updated_ms=? where provider=? and day_key=?",
                            (1 if settle_logical_success else 0, ts, prov, dkey),
                        )
            cur = conn.execute(
                "update model_job_attempts set state=?, quota_charged=case when ?='aborted_before_spawn' then quota_charged else 1 end, "
                "logical_settled=case when ? or ? not in ('result_saved','committed') then 1 else logical_settled end, "
                "finished_ms=?, exit_code=?, raw_output=?, error_kind=?, error_msg=?, updated_ms=? "
                "where attempt_id=? and state in ('reserved','spawning','running') and fence_token=?",
                (status, status, 1 if settle_logical_success else 0, status, ts, exit_code, raw_output, error_kind, error_msg, ts, attempt_id, fence_token),
            )
            if (cur.rowcount or 0) != 1:
                return False
            conn.execute(
                "update model_jobs set status=?, raw_output=coalesce(?, raw_output), parsed_json=coalesce(?, parsed_json), "
                "error_kind=?, error_msg=?, cli_session_id=coalesce(nullif(?, ''), cli_session_id), updated_ms=? where job_key=?",
                (status, raw_output if raw_output else None, parsed_str, error_kind, error_msg, str(cli_session_id or ""), ts, job_key),
            )
            return True

    def settle_logical_stage(self, provider: str, quota_day_key: str, *, succeeded: bool) -> None:
        ts = now_ms()
        with self.write_tx() as conn:
            conn.execute(
                "update quota_ledger set logical_reserved=max(0, logical_reserved-1), "
                "logical_used=logical_used+?, updated_ms=? where provider=? and day_key=?",
                (1 if succeeded else 0, ts, provider, quota_day_key),
            )

    # ---------- Delivery Outbox & Monotonic Revision (P1-10) ----------

    def bump_outbox_in_tx(
        self, conn: sqlite3.Connection, target_key: str, kind: str, date_str: Optional[str] = None, rel_path: Optional[str] = None
    ) -> int:
        ts = now_ms()
        row = conn.execute("select desired_revision from delivery_outbox where target_key=?", (target_key,)).fetchone()
        new_rev = (int(row["desired_revision"]) + 1) if row else 1
        if row is None:
            conn.execute(
                "insert into delivery_outbox(target_key, kind, date, rel_path, desired_revision, delivered_revision, status, attempts, updated_ms) "
                "values(?,?,?,?,?,0,'pending',0,?)",
                (target_key, kind, date_str, rel_path, new_rev, ts),
            )
        else:
            conn.execute(
                "update delivery_outbox set desired_revision=?, status='pending', updated_ms=? where target_key=?",
                (new_rev, ts, target_key),
            )
        return new_rev

    def bump_outbox(self, target_key: str, kind: str, date_str: Optional[str] = None, rel_path: Optional[str] = None) -> int:
        with self.write_tx() as conn:
            return self.bump_outbox_in_tx(conn, target_key, kind, date_str=date_str, rel_path=rel_path)

    def mark_outbox_rendered(self, target_key: str, expected_desired_rev: int, sha256_hex: str) -> bool:
        """P1-10 STRICT CAS: Only stamp rendered_revision if desired_revision STILL equals expected_desired_rev!"""
        ts = now_ms()
        with self.write_tx() as conn:
            cur = conn.execute(
                "update delivery_outbox set rendered_revision=?, rendered_sha256=?, updated_ms=? "
                "where target_key=? and desired_revision=? and rendered_revision<=?",
                (int(expected_desired_rev), str(sha256_hex), ts, target_key, int(expected_desired_rev), int(expected_desired_rev)),
            )
            return (cur.rowcount or 0) == 1

    def record_todo_op_result_in_tx(
        self,
        conn: sqlite3.Connection,
        op_token: str,
        todo_id: str,
        action: str,
        *,
        state: str,
        status_code: int,
        body: dict[str, Any],
    ) -> None:
        if not op_token:
            return
        ts = now_ms()
        conn.execute(
            "insert into todo_op_results(op_token, todo_id, action, state, status_code, body_json, updated_ms) "
            "values(?,?,?,?,?,?,?) "
            "on conflict(op_token) do update set state=excluded.state, status_code=excluded.status_code, "
            "body_json=excluded.body_json, updated_ms=excluded.updated_ms",
            (op_token, todo_id, action, state, int(status_code), json.dumps(body, ensure_ascii=False), ts),
        )

    def get_todo_op_result(self, op_token: str) -> Optional[dict[str, Any]]:
        if not op_token:
            return None
        with self.read_tx() as conn:
            r = conn.execute("select * from todo_op_results where op_token=?", (op_token,)).fetchone()
            return dict(r) if r else None

    def mark_outbox_delivered(self, target_key: str, delivered_rev: int) -> bool:
        ts = now_ms()
        with self.write_tx() as conn:
            row = conn.execute(
                "select desired_revision, delivered_revision from delivery_outbox where target_key=?",
                (target_key,),
            ).fetchone()
            if not row:
                return False
            desired = int(row["desired_revision"])
            cur_deliv = int(row["delivered_revision"])
            if delivered_rev < cur_deliv:
                return False
            new_status = "delivered" if delivered_rev >= desired else "pending"
            conn.execute(
                "update delivery_outbox set delivered_revision=?, status=?, last_error=null, updated_ms=? "
                "where target_key=?",
                (delivered_rev, new_status, ts, target_key),
            )
            return True

    def mark_outbox_failed(self, target_key: str, err: str) -> None:
        ts = now_ms()
        with self.write_tx() as conn:
            conn.execute(
                "update delivery_outbox set status='failed', attempts=attempts+1, last_error=?, updated_ms=? "
                "where target_key=?",
                (str(err)[:300], ts, target_key),
            )

    def pending_outbox(self, kind: Optional[str] = None) -> list[dict[str, Any]]:
        with self.read_tx() as conn:
            if kind:
                rows = conn.execute(
                    "select * from delivery_outbox where kind=? and delivered_revision < desired_revision order by updated_ms asc",
                    (kind,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "select * from delivery_outbox where delivered_revision < desired_revision order by updated_ms asc"
                ).fetchall()
            return [dict(r) for r in rows]

    # ---------- Atomic Transactional Idempotency for Web API Actions (P1-11) ----------

    def claim_idempotency_in_tx(
        self,
        conn: sqlite3.Connection,
        idem_key: str,
        endpoint: str,
        request_hash: str,
        *,
        initial_state: str = "processing",
        op_token: str = "",
        initial_status_code: int = 202,
        initial_body: Optional[dict[str, Any]] = None,
    ) -> tuple[str, int, dict[str, Any]]:
        """Must be called INSIDE the same write_tx as the business mutation (P1-11).

        Returns:
          ("claimed", 0, {}) -> proceed with business mutation in this tx
          ("replay", status_code, body) -> already completed, replay response
          ("recover", status_code, {"op_token": ..., "body": ...}) -> interrupted accepted/stale processing, caller must reconcile!
          ("conflict", 409, {"error": ...}) -> payload mismatch or actively in-flight
        """
        ts = now_ms()
        row = conn.execute(
            "select endpoint, request_hash, state, op_token, status_code, response_json, created_ms, updated_ms "
            "from api_idempotency where idem_key=?",
            (idem_key,),
        ).fetchone()
        if row is not None:
            if row["endpoint"] != endpoint or row["request_hash"] != request_hash:
                return "conflict", 409, {"error": "idempotency_key_payload_mismatch"}
            if row["state"] == "completed":
                return "replay", int(row["status_code"]), json.loads(row["response_json"])
            last_ts = int(row["updated_ms"] or row["created_ms"] or 0)
            if row["state"] == "accepted" or (ts - last_ts) >= 15_000:
                try:
                    prev_body = json.loads(row["response_json"] or "{}")
                except ValueError:
                    prev_body = {}
                return "recover", int(row["status_code"] or 202), {
                    "op_token": str(row["op_token"] or ""),
                    "state": str(row["state"] or ""),
                    "body": prev_body,
                }
            return "conflict", 409, {"error": "idempotency_in_progress"}

        conn.execute(
            "insert into api_idempotency(idem_key, endpoint, request_hash, state, op_token, response_json, status_code, created_ms, updated_ms) "
            "values(?,?,?,?,?,?,?,?,?)",
            (
                idem_key,
                endpoint,
                request_hash,
                initial_state,
                op_token,
                json.dumps(initial_body or {}, ensure_ascii=False),
                int(initial_status_code),
                ts,
                ts,
            ),
        )
        conn.execute("delete from api_idempotency where created_ms < ?", (ts - 7 * 86_400_000,))
        return "claimed", 0, {}

    def update_idempotency_in_tx(
        self,
        conn: sqlite3.Connection,
        idem_key: str,
        endpoint: str,
        *,
        state: str,
        status_code: int,
        body: dict[str, Any],
        op_token: Optional[str] = None,
    ) -> None:
        ts = now_ms()
        if op_token is not None:
            conn.execute(
                "update api_idempotency set state=?, op_token=?, status_code=?, response_json=?, updated_ms=? "
                "where idem_key=? and endpoint=?",
                (state, op_token, int(status_code), json.dumps(body, ensure_ascii=False), ts, idem_key, endpoint),
            )
        else:
            conn.execute(
                "update api_idempotency set state=?, status_code=?, response_json=?, updated_ms=? "
                "where idem_key=? and endpoint=?",
                (state, int(status_code), json.dumps(body, ensure_ascii=False), ts, idem_key, endpoint),
            )

    def finalize_idempotency(
        self, idem_key: str, endpoint: str, status_code: int, body: dict[str, Any], state: str = "completed"
    ) -> None:
        ts = now_ms()
        with self.write_tx() as conn:
            conn.execute(
                "update api_idempotency set state=?, status_code=?, response_json=?, updated_ms=? where idem_key=? and endpoint=?",
                (state, int(status_code), json.dumps(body, ensure_ascii=False), ts, idem_key, endpoint),
            )

    def get_idempotency(self, idem_key: str, endpoint: str) -> Optional[tuple[int, dict[str, Any]]]:
        with self.read_tx() as conn:
            row = conn.execute(
                "select status_code, response_json, state from api_idempotency where idem_key=? and endpoint=?",
                (idem_key, endpoint),
            ).fetchone()
            if not row or row["state"] != "completed":
                return None
            return int(row["status_code"]), json.loads(row["response_json"])

    # ---------- Day Events ----------

    def has_day_event(self, event_key: str) -> bool:
        with self.read_tx() as conn:
            return conn.execute("select 1 from day_events where event_key=?", (event_key,)).fetchone() is not None

    def record_day_event(self, event_key: str, date_str: str, kind: str, payload: Optional[dict[str, Any]] = None) -> None:
        with self.write_tx() as conn:
            conn.execute(
                "insert or ignore into day_events(event_key, date, kind, payload_json, created_ms) values(?,?,?,?,?)",
                (event_key, date_str, kind, json.dumps(payload or {}, ensure_ascii=False), now_ms()),
            )

    # ---------- Phase 1C: Context Marks ----------

    def copy_day_marks_readonly(self, source_dir: Path, date_str: str) -> None:
        """演练库只导入当天的标记快照。禁止对正式库初始化、迁移或切换 journal_mode。"""
        path = (source_dir / "molo_state.db").resolve()
        marks = []
        if path.exists():
            with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
                src.row_factory = sqlite3.Row
                if src.execute("select 1 from sqlite_master where type='table' and name='context_marks'").fetchone():
                    marks = [dict(r) for r in src.execute("select * from context_marks where date=?", (date_str,))]
        with self.write_tx() as conn:
            conn.execute("delete from context_marks where date=?", (date_str,))
            conn.execute("delete from scene_cards where date=? and stage='scene_backfill'", (date_str,))
            conn.executemany(
                "insert or replace into context_marks(mark_id,date,start_ms,end_ms,tag,location,title,note,"
                "exclude_from_review,source,created_ms,updated_ms) values(:mark_id,:date,:start_ms,:end_ms,:tag,"
                ":location,:title,:note,:exclude_from_review,:source,:created_ms,:updated_ms)",
                [{"location": "", **m} for m in marks],
            )

    @staticmethod
    def day_marks_in_tx(conn, date_str):
        return [dict(r) for r in conn.execute(
            "select * from context_marks where date=? order by start_ms, created_ms, mark_id", (date_str,)
        )]

    def list_context_marks(self, date_str: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.read_tx() as conn:
            if date_str:
                return self.day_marks_in_tx(conn, date_str)
            else:
                rows = conn.execute(
                    "select * from context_marks order by date desc, start_ms desc limit ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    @staticmethod
    def _same_workout(a, b, x, y):
        # A single Watch session can cover two separate third-party sets.
        # Adjacency alone must never merge consecutive workouts.
        # A single manually entered timestamp is a start mark, not a 15-minute workout.
        if not b or not y or b == a or y == x:
            return abs(x - a) < 60000
        overlap = min(b, y) - max(a, x)
        return overlap > 0 and overlap * 5 >= min(b - a, y - x) * 4

    @staticmethod
    def _remove_auto(conn, mid):
        conn.execute("delete from scene_cards where mark_id=?", (mid,))
        conn.execute("delete from context_marks where mark_id=?", (mid,))

    @classmethod
    def _prefer_user_mark(cls, conn, mid, day, a, b, tag, excluded):
        # Manual edits/deletions must survive every future replay of iCloud.
        conn.execute("update health_mark_links set protected=1 where mark_id=?", (mid,))
        if tag != "workout" and not excluded:
            return
        for row in conn.execute(
            "select * from health_mark_links where date=? and protected=0", (day,)
        ).fetchall():
            x, y = row["start_ms"], row["end_ms"]
            if cls._same_workout(a, b, x, y) or (excluded and x < (b or a + 900000) and y > a):
                cls._remove_auto(conn, row["mark_id"])
                conn.execute("update health_mark_links set protected=1 where mark_id=?", (row["mark_id"],))

    def sync_health_workouts(self, workouts):
        """Reconcile a complete snapshot of live workouts, never individual export pages."""
        by_day = {}
        for uid, a, b, meta, origin in workouts:
            info = json.loads(meta)
            title = info["name"]
            if origin and not any(k in origin.lower() for k in ("watch", "iphone", "ipad")):
                title += " · " + origin
            while a < b:
                day = dt.datetime.fromtimestamp(a / 1000).date()
                midnight = dt.datetime.combine(day + dt.timedelta(days=1), dt.time())
                end = min(b, round(midnight.timestamp() * 1000))
                key = day.isoformat()
                mid = f"hk-{uid}-{key}"
                by_day.setdefault(key, []).append((mid, a, end, title))
                a = end
        with self.write_tx() as conn:
            links = {r["mark_id"]: r for r in conn.execute("select * from health_mark_links")}
            wanted = set()
            ts = now_ms()
            for day, items in by_day.items():
                covered = []
                for r in self.day_marks_in_tx(conn, day):
                    link = links.get(r["mark_id"])
                    if link and not link["protected"]:
                        continue
                    if r["tag"] == "workout" or r["exclude_from_review"]:
                        covered.append((r["start_ms"], r["end_ms"], r["exclude_from_review"]))
                # Keep suppressed intervals so a duplicate export from a second app
                # cannot re-create a workout the user has already removed.
                covered.extend(
                    (r["start_ms"], r["end_ms"], False)
                    for r in links.values()
                    if r["date"] == day and r["protected"]
                )
                user_count = len(covered)
                for mid, a, b, title in sorted(items, key=lambda it: (it[1] - it[2], it[0])):
                    old = links.get(mid)
                    if old and old["protected"]:
                        continue
                    match = next(
                        (
                            i
                            for i, (x, y, private) in enumerate(covered)
                            if self._same_workout(a, b, x, y) or (private and x < b and (y or x + 900000) > a)
                        ),
                        None,
                    )
                    if match is not None:
                        # Remember the user's decision even when their mark arrived first.
                        if match < user_count:
                            if old:
                                self._remove_auto(conn, mid)
                            conn.execute(
                                "insert or replace into health_mark_links values(?,?,?,?,1)", (mid, day, a, b)
                            )
                            wanted.add(mid)
                        continue
                    if (
                        not old
                        and conn.execute("select 1 from context_marks where mark_id=?", (mid,)).fetchone()
                    ):
                        continue
                    wanted.add(mid)
                    covered.append((a, b, False))
                    previous = conn.execute(
                        "select start_ms,end_ms,title from context_marks where mark_id=?", (mid,)
                    ).fetchone()
                    if previous and tuple(previous) == (a, b, title):
                        continue
                    self._remove_auto(conn, mid)
                    conn.execute("insert or replace into health_mark_links values(?,?,?,?,0)", (mid, day, a, b))
                    conn.execute(
                        """insert into context_marks(mark_id,date,start_ms,end_ms,tag,title,source,created_ms,updated_ms)
                                    values(?,?,?,?,'workout',?,'health_export',?,?)""",
                        (mid, day, a, b, title, ts, ts),
                    )
            for mid, link in links.items():
                if not link["protected"] and mid not in wanted:
                    self._remove_auto(conn, mid)
                    conn.execute("delete from health_mark_links where mark_id=?", (mid,))

    def upsert_context_mark(
        self,
        *,
        mark_id: Optional[str],
        date_str: str,
        start_ms: int,
        end_ms: Optional[int],
        tag: str,
        location: str = "",
        title: str,
        note: str,
        exclude_from_review: bool,
        source: str = "web",
    ) -> dict[str, Any]:
        ts = now_ms()
        mid = (mark_id or "").strip() or f"mk-{uuid.uuid4().hex[:10]}"
        with self.write_tx() as conn:
            old = conn.execute(
                "select date, start_ms, end_ms, tag, location, title, note, exclude_from_review from context_marks where mark_id=?",
                (mid,),
            ).fetchone()
            new_end = int(end_ms) if end_ms is not None else None
            new_excl = 1 if exclude_from_review else 0
            self._prefer_user_mark(conn, mid, date_str, int(start_ms), new_end, tag, new_excl)
            if old is not None and (
                str(old["date"]) != date_str
                or int(old["start_ms"]) != int(start_ms)
                or old["end_ms"] != new_end
                or str(old["tag"]) != tag
                or (old["location"], old["title"], old["note"]) != (location, title, note)
                or int(old["exclude_from_review"]) != new_excl
            ):
                conn.execute("delete from scene_cards where mark_id=?", (mid,))
            if new_excl and (not old or not old["exclude_from_review"] or old["date"] != date_str
                             or old["start_ms"] != start_ms or old["end_ms"] != new_end):
                stop = new_end or int(start_ms) + 900_000
                for card in conn.execute(
                    "select card_key, spans_json, a_ms, b_ms from scene_cards where date=? and a_ms<? and b_ms>?",
                    (date_str, stop, int(start_ms)),
                ).fetchall():
                    spans = json.loads(card["spans_json"]) or [(card["a_ms"], card["b_ms"])]
                    if any(x < stop and y > int(start_ms) for x, y in spans):
                        conn.execute("delete from scene_cards where card_key=?", (card["card_key"],))
            conn.execute(
                """
                insert into context_marks(
                    mark_id, date, start_ms, end_ms, tag, location, title, note,
                    exclude_from_review, source, created_ms, updated_ms
                ) values(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(mark_id) do update set
                    date=excluded.date,
                    start_ms=excluded.start_ms,
                    end_ms=excluded.end_ms,
                    tag=excluded.tag,
                    location=excluded.location,
                    title=excluded.title,
                    note=excluded.note,
                    exclude_from_review=excluded.exclude_from_review,
                    source=excluded.source,
                    updated_ms=excluded.updated_ms
                """,
                (
                    mid, date_str, int(start_ms), new_end,
                    tag, location, title, note, new_excl, source, ts, ts,
                ),
            )
            row = conn.execute("select * from context_marks where mark_id=?", (mid,)).fetchone()
            return dict(row)

    def delete_context_mark(self, mark_id: str) -> bool:
        with self.write_tx() as conn:
            conn.execute("update health_mark_links set protected=1 where mark_id=?", (mark_id,))
            cur = conn.execute("delete from context_marks where mark_id=?", (mark_id,))
            conn.execute("delete from scene_cards where mark_id=?", (mark_id,))
            return cur.rowcount > 0

    # ---------- Scene Cards (Timeline Rich Summaries) ----------

    def list_scene_cards(self, date_str: str) -> list[dict[str, Any]]:
        with self.read_tx() as conn:
            rows = conn.execute(
                "select * from scene_cards where date=? order by a_ms asc, updated_ms desc",
                (date_str,),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_scene_cards_in_tx(
        self,
        conn: sqlite3.Connection,
        date_str: str,
        cards: list[dict[str, Any]],
        *,
        ts: Optional[int] = None,
    ) -> int:
        now = int(ts if ts is not None else now_ms())
        written = 0
        for item in cards:
            if not isinstance(item, dict):
                continue
            try:
                a_ms = int(item["a_ms"])
                b_ms = int(item["b_ms"])
            except (KeyError, TypeError, ValueError):
                continue
            if b_ms <= a_ms:
                continue
            mark_id = str(item.get("mark_id") or "").strip()
            if mark_id:
                mk_row = conn.execute(
                    "select date, start_ms, end_ms, exclude_from_review from context_marks where mark_id=?",
                    (mark_id,),
                ).fetchone()
                if mk_row is None or int(mk_row["exclude_from_review"]) != 0 or str(mk_row["date"]) != date_str:
                    continue
                mk_end = mk_row["end_ms"]
                if mk_end is None or a_ms < int(mk_row["start_ms"]) or b_ms > int(mk_end):
                    continue
            card_key = str(item.get("card_key") or "").strip() or (
                f"{date_str}:mk:{mark_id}" if mark_id else f"{date_str}:sc:{a_ms}"
            )
            title = str(item.get("title") or "").strip()[:40]
            gist = str(item.get("gist") or "").strip()[:300]
            quote_text = str(item.get("quote_text") or "").strip()[:120]
            quote_who = str(item.get("quote_who") or "").strip()[:24]
            q_t = item.get("quote_t_ms")
            quote_t_ms = int(q_t) if isinstance(q_t, (int, float)) and int(q_t) > 0 else None
            good = str(item.get("good") or "").strip()[:120]
            improve = str(item.get("improve") or "").strip()[:120]
            if not (title or gist or quote_text or good or improve):
                continue
            scene_name = str(item.get("scene_name") or "").strip()[:40]
            stage = str(item.get("stage") or "").strip()[:32]
            source_origin = str(item.get("source_origin") or "").strip()[:32]
            conn.execute(
                """
                insert into scene_cards(
                    card_key, date, a_ms, b_ms, mark_id, stage, scene_name,
                    title, gist, quote_text, quote_who, quote_t_ms, good, improve,
                    source_origin, updated_ms, spans_json
                ) values(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(card_key) do update set
                    spans_json=excluded.spans_json,
                    a_ms=excluded.a_ms,
                    b_ms=excluded.b_ms,
                    mark_id=excluded.mark_id,
                    stage=excluded.stage,
                    scene_name=excluded.scene_name,
                    title=excluded.title,
                    gist=excluded.gist,
                    quote_text=excluded.quote_text,
                    quote_who=excluded.quote_who,
                    quote_t_ms=excluded.quote_t_ms,
                    good=excluded.good,
                    improve=excluded.improve,
                    source_origin=excluded.source_origin,
                    updated_ms=excluded.updated_ms
                """,
                (
                    card_key, date_str, a_ms, b_ms, mark_id, stage, scene_name,
                    title, gist, quote_text, quote_who, quote_t_ms, good, improve,
                    source_origin, now, json.dumps(item.get("spans") or [(a_ms, b_ms)]),
                ),
            )
            written += 1
        return written

    def upsert_scene_cards(self, date_str: str, cards: list[dict[str, Any]]) -> int:
        if not cards:
            return 0
        with self.write_tx() as conn:
            return self.upsert_scene_cards_in_tx(conn, date_str, cards)

    def delete_scene_cards_for_stage_in_tx(self, conn: sqlite3.Connection, date_str: str, stage: str) -> int:
        cur = conn.execute("delete from scene_cards where date=? and stage=?", (date_str, stage))
        return cur.rowcount

    # ---------- Phase 1C: Speaker Personas ----------

    def list_speaker_personas(self) -> list[dict[str, Any]]:
        with self.read_tx() as conn:
            rows = conn.execute(
                "select * from speaker_personas order by case when speaker_id='me' then 0 else 1 end, updated_ms desc"
            ).fetchall()
            return [_speaker_record(r) for r in rows]

    def upsert_speaker_persona(
        self,
        *,
        speaker_id: str,
        display_name: str,
        relation: str,
        persona_note: str,
        voice_enrolled: Optional[bool] = None,
        aliases: Optional[list[str]] = None,
        enroll_only: bool = False,
    ) -> dict[str, Any]:
        ts = now_ms()
        with self.write_tx() as conn:
            existing = conn.execute("select * from speaker_personas where speaker_id=?", (speaker_id,)).fetchone()
            if existing and enroll_only:
                # 声纹录入请求可能带着旧版客户端缓存的姓名和备注，不能覆盖已保存的画像。
                display_name = existing["display_name"]
                relation = existing["relation"]
                persona_note = existing["persona_note"]
                aliases = None
            if aliases is None:
                aliases = json.loads(existing["aliases_json"]) if existing else []
            clean = normalize_speaker_aliases(display_name, aliases)
            ve = (1 if voice_enrolled else 0) if voice_enrolled is not None else (int(existing["voice_enrolled"]) if existing else 0)
            conn.execute(
                """
                insert into speaker_personas(speaker_id, display_name, relation, persona_note, aliases_json, voice_enrolled, created_ms, updated_ms)
                values(?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(speaker_id) do update set
                    display_name=excluded.display_name,
                    relation=excluded.relation,
                    persona_note=excluded.persona_note,
                    aliases_json=excluded.aliases_json,
                    voice_enrolled=excluded.voice_enrolled,
                    updated_ms=excluded.updated_ms
                """,
                (speaker_id, display_name, relation, persona_note, json.dumps(clean, ensure_ascii=False), ve, ts, ts),
            )
            row = conn.execute("select * from speaker_personas where speaker_id=?", (speaker_id,)).fetchone()
            return _speaker_record(row)

    def delete_speaker_persona(self, speaker_id: str) -> bool:
        with self.write_tx() as conn:
            cur = conn.execute("delete from speaker_personas where speaker_id=?", (speaker_id,))
            return cur.rowcount > 0

    # ---------- Phase 1C: Periodic Reviews (Weekly / Monthly) ----------

    def list_periodic_reviews(self, period_type: Optional[str] = None, limit: int = 36) -> list[dict[str, Any]]:
        with self.read_tx() as conn:
            if period_type:
                rows = conn.execute(
                    "select * from periodic_reviews where period_type=? order by start_date desc limit ?",
                    (period_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "select * from periodic_reviews order by start_date desc limit ?",
                    (limit,),
                ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                if d.get("summary_json"):
                    try:
                        d["summary"] = json.loads(d["summary_json"])
                    except ValueError:
                        d["summary"] = {}
                else:
                    d["summary"] = {}
                out.append(d)
            return out

    def upsert_periodic_review(
        self,
        *,
        period_key: str,
        period_type: str,
        start_date: str,
        end_date: str,
        status: str,
        provider: str,
        model: str,
        summary_data: Optional[dict[str, Any]],
        markdown_path: str = "",
    ) -> dict[str, Any]:
        ts = now_ms()
        s_json = json.dumps(summary_data, ensure_ascii=False) if summary_data is not None else None
        with self.write_tx() as conn:
            conn.execute(
                """
                insert into periodic_reviews(
                    period_key, period_type, start_date, end_date, status,
                    provider, model, summary_json, markdown_path, created_ms, updated_ms
                ) values(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(period_key) do update set
                    status=excluded.status,
                    provider=excluded.provider,
                    model=excluded.model,
                    summary_json=coalesce(excluded.summary_json, periodic_reviews.summary_json),
                    markdown_path=excluded.markdown_path,
                    updated_ms=excluded.updated_ms
                """,
                (period_key, period_type, start_date, end_date, status, provider, model, s_json, markdown_path, ts, ts),
            )
            row = conn.execute("select * from periodic_reviews where period_key=?", (period_key,)).fetchone()
            return dict(row)

    def delete_periodic_review(self, period_key: str) -> Optional[dict[str, Any]]:
        with self.write_tx() as conn:
            row = conn.execute("select * from periodic_reviews where period_key=?", (period_key,)).fetchone()
            if not row:
                return None
            rec = dict(row)
            slug = period_key.split(":", 1)[-1]
            rel_path = f"{rec['period_type']}/{slug}.md"
            conn.execute("delete from periodic_reviews where period_key=?", (period_key,))
            conn.execute(
                "delete from delivery_outbox where target_key=? or rel_path=?",
                (f"mirror:{rel_path}", rel_path),
            )
            rec["rel_path"] = rel_path
            return rec

    # ---------- v1.4.4: AI 眼里的你（每月一篇人物志 + 近 30 天试看快照） ----------

    @staticmethod
    def _decode_self_mirror_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        for jkey, outkey in (
            ("metrics_json", "metrics"),
            ("portrait_json", "portrait"),
            ("alt_portrait_json", "alt_portrait"),
        ):
            raw = d.get(jkey)
            if isinstance(raw, str) and raw.strip():
                try:
                    parsed = json.loads(raw)
                    d[outkey] = parsed if isinstance(parsed, dict) else None
                except ValueError:
                    d[outkey] = None
            else:
                d[outkey] = None
        return d

    def list_self_mirrors(self, limit: int = 24) -> list[dict[str, Any]]:
        with self.read_tx() as conn:
            rows = conn.execute(
                "select * from self_mirrors order by case when kind='snapshot' then 0 else 1 end, start_date desc limit ?",
                (max(1, min(60, int(limit))),),
            ).fetchall()
            return [self._decode_self_mirror_row(r) for r in rows]

    def get_self_mirror(self, mirror_key: str) -> Optional[dict[str, Any]]:
        with self.read_tx() as conn:
            row = conn.execute("select * from self_mirrors where mirror_key=?", (mirror_key,)).fetchone()
            return self._decode_self_mirror_row(row) if row else None

    def upsert_self_mirror(
        self,
        *,
        mirror_key: str,
        kind: str,
        month_key: str,
        start_date: str,
        end_date: str,
        active_days: int,
        status: str,
        provider: str,
        model: str,
        metrics: dict[str, Any],
        portrait: Optional[dict[str, Any]],
        markdown_path: str = "",
        as_alt: bool = False,
        expected_updated_ms: Optional[int] = None,
        expected_provider: Optional[str] = None,
        expected_window: Optional[tuple[str, str]] = None,
        fence_token: int = 0,
        lease_owner: str = "",
        extra_lease_name: str = "",
        extra_lease_owner: str = "",
        extra_fence_token: int = 0,
        skip_if_exists: bool = False,
        outbox_rel_path: str = "",
        verify_in_tx: Optional[Callable[[sqlite3.Connection], Optional[tuple[str, str]]]] = None,
        result_meta: Optional[dict[str, Any]] = None,
    ) -> tuple[Optional[dict[str, Any]], Optional[int]]:
        """原子写入人物志（支持第二视角 CAS 防跨期污染、双租约 fencing、事务内隐私复核及同事务出箱登记）。"""
        m_json = json.dumps(metrics or {}, ensure_ascii=False)
        p_json = json.dumps(portrait, ensure_ascii=False) if portrait is not None else None
        outbox_rev: Optional[int] = None

        def _fail(st: str, rsn: str) -> tuple[None, None]:
            if isinstance(result_meta, dict):
                result_meta["failure_status"] = st
                result_meta["failure_reason"] = rsn
            return None, None

        with self.write_tx() as conn:
            ts = now_ms()
            if not self._assert_leases_in_tx(
                conn,
                auto_fence_token=fence_token,
                auto_lease_owner=lease_owner,
                extra_lease_name=extra_lease_name,
                extra_lease_owner=extra_lease_owner,
                extra_fence_token=extra_fence_token,
                now=ts,
            ):
                return _fail("lease_fenced", "lease_fenced")
            if verify_in_tx is not None:
                v_err = verify_in_tx(conn)
                if v_err is not None:
                    return _fail(v_err[0], v_err[1])
            if as_alt:
                existing = conn.execute(
                    "select mirror_key, provider, start_date, end_date, updated_ms from self_mirrors where mirror_key=?",
                    (mirror_key,),
                ).fetchone()
                if not existing:
                    return _fail("conflict_or_fenced", "base_mirror_missing")
                if expected_updated_ms is not None and int(existing["updated_ms"] or 0) != int(expected_updated_ms):
                    return _fail("conflict_or_fenced", "primary_changed")
                if expected_provider is not None and str(existing["provider"] or "") != str(expected_provider):
                    return _fail("conflict_or_fenced", "primary_provider_changed")
                if expected_window is not None and (str(existing["start_date"]), str(existing["end_date"])) != expected_window:
                    return _fail("conflict_or_fenced", "primary_window_changed")
                conn.execute(
                    "update self_mirrors set alt_provider=?, alt_model=?, alt_portrait_json=?, updated_ms=? "
                    "where mirror_key=?",
                    (provider, model, p_json, ts, mirror_key),
                )
                row = conn.execute("select * from self_mirrors where mirror_key=?", (mirror_key,)).fetchone()
                return self._decode_self_mirror_row(row), None

            if skip_if_exists:
                ex = conn.execute(
                    "select status from self_mirrors where mirror_key=?", (mirror_key,)
                ).fetchone()
                if ex and str(ex["status"] or "") == "done":
                    return _fail("already_exists", "monthly_mirror_already_exists")

            conn.execute(
                """
                insert into self_mirrors(
                    mirror_key, kind, month_key, start_date, end_date, active_days, status,
                    provider, model, metrics_json, portrait_json,
                    alt_provider, alt_model, alt_portrait_json, markdown_path, created_ms, updated_ms
                ) values(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', null, ?, ?, ?)
                on conflict(mirror_key) do update set
                    kind=excluded.kind,
                    month_key=excluded.month_key,
                    start_date=excluded.start_date,
                    end_date=excluded.end_date,
                    active_days=excluded.active_days,
                    status=excluded.status,
                    provider=excluded.provider,
                    model=excluded.model,
                    metrics_json=excluded.metrics_json,
                    portrait_json=coalesce(excluded.portrait_json, self_mirrors.portrait_json),
                    alt_provider='',
                    alt_model='',
                    alt_portrait_json=null,
                    markdown_path=excluded.markdown_path,
                    updated_ms=excluded.updated_ms
                """,
                (
                    mirror_key, kind, month_key, start_date, end_date, int(active_days), status,
                    provider, model, m_json, p_json, markdown_path, ts, ts,
                ),
            )
            if outbox_rel_path:
                outbox_rev = self.bump_outbox_in_tx(
                    conn, f"mirror:{outbox_rel_path}", "mirror", rel_path=outbox_rel_path
                )
            row = conn.execute("select * from self_mirrors where mirror_key=?", (mirror_key,)).fetchone()
            return self._decode_self_mirror_row(row), outbox_rev
