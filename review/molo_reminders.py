#!/usr/bin/env python3
"""Molo Phase 1B 07:30 精准可撤销/可改期 Apple 提醒事项模块（Codex 终审加固版）。

严格闭环 P0-04 / P0-05 / P0-06 / P0-08 / P0-09 / P1-15 / P1-16：
1. P0-04 六重完整门禁：要求模型显式 commitment_level=='explicit_me' + 闭集解析动作/宾语与标题一致 + 执行层重查权威台账全量复验；
2. P0-05 零并发抢占与重复标签保护：create/revoke/reschedule 统一带 op_claimed_ms 租约原子认领，活跃 syncing 严禁抢占；
   撤销与改期前均先检查 [molo:<dedup_key>] 标签唯一性（>1 立即 conflict_duplicate_tags，零删除）；
3. P0-06 独立实现 apple_reschedule_reminder（带用户修改保护与标签唯一性校验），绝不把改期降级成撤销；
4. 15 条全天名额严格排除自身（todo_id != ?），macOS 本地时区与配置一致性校验。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import molo_dates
from molo_state import MoloStateStore, now_ms

OP_LEASE_MS = 90_000

TRIGGER_SET = frozenset({"提醒", "待办"})
TIME_SET = frozenset({"明天", "明早", "明天早上", "明天上午", "明天下午"})
ACTION_SET = frozenset({
    "发", "交", "提交", "买", "约", "联系", "安排", "整理", "确认", "跟进",
    "写", "做", "寄", "带", "还", "打", "回复", "同步", "更新", "汇总", "测试", "检查",
})
DEFAULT_OBJECT_WHITELIST = frozenset({
    "报告", "材料报告", "测试报告", "周报", "方案", "PPT", "数据", "实验", "样品",
    "会议", "邮件", "快递", "牛奶", "菜", "缴费", "充电", "体检", "取件",
})
PRIOR_HYPOTHETICAL_RE = re.compile(r"(举例|例子|比如|如果|假设|假如|不是|别|不要|不用)")
IMPLICIT_BLOCK_RE = re.compile(
    r"(不|没|别|无|算了|取消|撤销|暂|放弃|打算|准备|计划|拟|预计|估计|想|仅限|限于|"
    r"如果|假如|要是|倘若|万一|一旦|除非|只要|的话|前提|条件|取决于|得|须|必须|需|才|方可|"
    r"看|视|等|待|可能|也许|大概|或许|尽量|争取|考虑|再说|再定|批准|同意|点头|签字|审批|审核|"
    r"复核|核准|允许|定金|预付款|回复|反馈|意见|吗|呢|\?|？|他|她|领导|老板|经理|主任|部长|客户|同事|对方|别人|让|叫)"
)


def normalize_text(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", str(s or "").lower(), flags=re.UNICODE)


def compute_todo_dedup_key(due_date: str, owner: str, title: str, source_key: str = "") -> str:
    norm_t = normalize_text(title)
    base = f"{due_date}|{owner}|{norm_t}|{source_key}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def check_local_timezone_matches(cfg: dict[str, Any]) -> tuple[bool, str]:
    want_hours = float(cfg.get("timezone_offset_hours", 8))
    local_offset = dt.datetime.now().astimezone().utcoffset()
    if local_offset is None:
        return False, "local_tz_unknown"
    actual_hours = local_offset.total_seconds() / 3600.0
    if abs(actual_hours - want_hours) > 0.01:
        return False, f"tz_mismatch:local={actual_hours},cfg={want_hours}"
    return True, "ok"


def parse_closed_whitelist_command(
    actual_text: str,
    prior_text: str,
    object_whitelist: frozenset[str],
) -> Optional[tuple[str, str, str]]:
    """P0-08 v2.11 轨道 A：精确四段封闭集合拼接，返回 (time_word, action_word, object_word) 或 None。"""
    clean = str(actual_text or "").strip().rstrip("。！!.")
    m = re.match(r"^(提醒|待办)[，,：:\s]+(.+)$", clean)
    if not m:
        return None
    trig, rest = m.group(1), m.group(2).strip()
    if trig not in TRIGGER_SET:
        return None
    matched_time = None
    for tm in sorted(TIME_SET, key=len, reverse=True):
        if rest.startswith(tm):
            matched_time = tm
            rest = rest[len(tm):].strip()
            break
    if not matched_time:
        # Extend only the date/time slot; keep the closed trigger/action/object checks.
        date = molo_dates.DAY.match(rest)
        if not date:
            return None
        matched_time = date[0]
        rest = rest[date.end():].strip()
    clock = molo_dates.CLOCK.match(rest)
    if clock:
        matched_time += clock[0]
        rest = rest[clock.end():].strip()
    matched_act = None
    for act in sorted(ACTION_SET, key=len, reverse=True):
        if rest.startswith(act):
            matched_act = act
            rest = rest[len(act):].strip()
            break
    if not matched_act:
        return None
    if rest not in object_whitelist:
        return None
    if prior_text and PRIOR_HYPOTHETICAL_RE.search(prior_text):
        return None
    return matched_time, matched_act, rest


def matches_closed_whitelist_command(
    actual_text: str,
    prior_text: str,
    object_whitelist: frozenset[str],
) -> bool:
    return parse_closed_whitelist_command(actual_text, prior_text, object_whitelist) is not None


def _get_whitelist(cfg: dict[str, Any]) -> frozenset[str]:
    rem_cfg = cfg.get("reminders") or {}
    raw_wl = rem_cfg.get("auto_create_object_whitelist")
    if isinstance(raw_wl, list):
        return frozenset(str(x).strip() for x in raw_wl if str(x).strip())
    return DEFAULT_OBJECT_WHITELIST


TITLE_CONTRADICTION_RE = re.compile(r"(不要|别|不用|不必|改为|改成|取消|算了|作废|撤销|换成)")


def build_deterministic_todo_title(actual_text: str, act_w: str, obj_w: str) -> str:
    """P0-04: Build deterministic canonical title strictly from verified closed-set (act_w, obj_w) + time cue."""
    # A relative day in the title goes stale when the reminder fires or moves.
    return f"{act_w}{obj_w}"


def evaluate_commitment_gate(
    item: dict[str, Any],
    *,
    source_origin: str,
    writable_utts_by_key: dict[str, dict[str, Any]],
    prior_utt_by_key: dict[str, dict[str, Any]],
    cancel_events: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> tuple[str, str]:
    """完整六重门禁（P0-04 / P0-08）：返回 ('explicit_me'|'candidate', gate_reason)。"""
    # 1. Non-codex primary (Gemini/mock/v1) NEVER auto-creates!
    if source_origin != "codex_primary":
        return "candidate", "non_codex_origin"

    # 2. P0-04 FIX: Model MUST explicitly declare owner=='me' AND commitment_level=='explicit_me'!
    owner = str(item.get("owner") or "").strip()
    raw_lvl = str(item.get("commitment_level") or "").strip()
    if owner != "me":
        return "candidate", "owner_not_me"
    if raw_lvl != "explicit_me":
        return "candidate", "model_commitment_level_not_explicit_me"

    # 3. Codex structured semantic declaration (strict presence & types, ZERO affirmative defaults!)
    if (
        str(item.get("actor") or "").strip() != "self"
        or type(item.get("is_unconditional")) is not bool
        or item.get("is_unconditional") is not True
        or "blocking_condition" not in item
        or not isinstance(item.get("blocking_condition"), str)
        or item["blocking_condition"].strip() != ""
        or str(item.get("commitment_evidence_type") or "").strip() != "unconditional_first_person"
    ):
        return "candidate", "semantic_not_unconditional_self"

    # 4. Source utterance must exist in THIS stage's writable set & be clean who=='me'
    skey = str(item.get("source_key") or "").strip()
    utt = writable_utts_by_key.get(skey)
    if utt is None:
        return "candidate", "source_not_in_writable_stage"
    if utt.get("who") != "me" or utt.get("hide") or utt.get("low") or utt.get("draft"):
        return "candidate", "source_utt_untrusted_or_not_me"

    # 5. Verbatim contiguous substring quote verification
    actual_text = str(utt.get("text") or "").strip()
    quote = str(item.get("source_quote") or "").strip()
    norm_actual = normalize_text(actual_text)
    norm_quote = normalize_text(quote)
    min_q = min(6, len(norm_actual))
    if not norm_actual or len(norm_quote) < min_q or norm_quote not in norm_actual:
        return "candidate", "quote_not_verbatim_substring"

    # 6. Check order-independent cancellation events (ONLY action=='cancel' AND strict source_start_ms > utt_t!)
    title = str(item.get("title") or "").strip()
    norm_title = normalize_text(title)
    utt_t = int(utt.get("start_ms") or 0)
    for ev in cancel_events:
        ev_act = str(ev.get("action") or "").strip().lower()
        if ev_act != "cancel":
            continue
        ev_t = int(ev.get("source_start_ms") or ev.get("source_time_ms") or 0)
        if ev_t > utt_t:
            ev_tn = str(ev.get("target_title_norm") or "")
            if ev_tn and (ev_tn == norm_title):
                return "candidate", "superseded_by_cancel_event"

    # 7. Closed whitelist Track A (strict non-contradictory deterministic alignment!) vs opt-in Track B
    wl = _get_whitelist(cfg)
    prior_utt = prior_utt_by_key.get(skey)
    prior_txt = ""
    if prior_utt is not None and (utt_t - int(prior_utt.get("end_ms") or prior_utt.get("start_ms") or 0)) < 8000:
        prior_txt = str(prior_utt.get("text") or "")

    parsed_cmd = parse_closed_whitelist_command(actual_text, prior_txt, wl)
    if parsed_cmd is not None:
        _, act_w, obj_w = parsed_cmd
        if TITLE_CONTRADICTION_RE.search(title):
            return "candidate", "title_contradicts_command"
        canon_title = build_deterministic_todo_title(actual_text, act_w, obj_w)
        norm_canon = normalize_text(canon_title)
        # Strict check: title must contain act_w & obj_w AND be either the deterministic canonical title or a verbatim substring of actual_text!
        if obj_w in title and act_w in title and (norm_title == norm_canon or norm_title in norm_actual):
            return "explicit_me", "track_a_closed_whitelist"
        return "candidate", "title_mismatch_with_closed_whitelist"

    rem_cfg = cfg.get("reminders") or {}
    if bool(rem_cfg.get("auto_create_implicit", False)):
        clean_len = len(norm_actual)
        if (
            clean_len <= 24
            and not TITLE_CONTRADICTION_RE.search(title)
            and not IMPLICIT_BLOCK_RE.search(actual_text)
            and not (prior_txt and IMPLICIT_BLOCK_RE.search(prior_txt))
        ):
            return "explicit_me", "track_b_opt_in_implicit"

    return "candidate", "default_manual_confirm"


# ---------- Crash-Recoverable AppleScript Execution (P0-05, P0-06, P0-09) ----------

def _target_list_applescript_preamble() -> str:
    return (
        "    if acctId is not \"\" then\n"
        "      set matchedAccts to (every account whose id is acctId)\n"
        "      if (count of matchedAccts) is not 1 then error \"account_id_not_found\"\n"
        "      set targetAcct to item 1 of matchedAccts\n"
        "      set matchedLists to (every list of targetAcct whose name is listName)\n"
        "      if (count of matchedLists) is 0 then\n"
        "        set targetList to make new list at targetAcct with properties {name:listName}\n"
        "      else if (count of matchedLists) is 1 then\n"
        "        set targetList to item 1 of matchedLists\n"
        "      else\n"
        "        error \"duplicate_list_name\"\n"
        "      end if\n"
        "    else if acctName is not \"\" then\n"
        "      set matchedAccts to (every account whose name is acctName)\n"
        "      if (count of matchedAccts) is not 1 then error \"account_name_not_unique\"\n"
        "      set targetAcct to item 1 of matchedAccts\n"
        "      set matchedLists to (every list of targetAcct whose name is listName)\n"
        "      if (count of matchedLists) is 0 then\n"
        "        set targetList to make new list at targetAcct with properties {name:listName}\n"
        "      else if (count of matchedLists) is 1 then\n"
        "        set targetList to item 1 of matchedLists\n"
        "      else\n"
        "        error \"duplicate_list_name\"\n"
        "      end if\n"
        "    else\n"
        "      if not (exists list listName) then make new list with properties {name:listName}\n"
        "      set targetList to list listName\n"
        "    end if\n"
    )


def is_workday_date(target_date: dt.date, cfg: dict[str, Any]) -> bool:
    """复用 classification.schedule（含工作日/节假日/调休）判断指定日期是否为工作日。"""
    sched = ((cfg.get("classification") or {}).get("schedule")) or {}
    d_str = target_date.isoformat()
    holidays = set(sched.get("holidays") or [])
    extra_workdays = set(sched.get("extra_workdays") or [])
    if d_str in extra_workdays:
        return True
    raw_wd = sched.get("work_weekdays", [0, 1, 2, 3, 4])
    work_weekdays = set([0, 1, 2, 3, 4] if raw_wd is None else raw_wd)
    return (target_date.weekday() in work_weekdays) and (d_str not in holidays)


def _compute_pair_schedule(h1: int, m1: int, sec_on: bool, h2: int, m2: int) -> dict[str, Any]:
    h1, m1 = max(0, min(23, int(h1))), max(0, min(59, int(m1)))
    h2, m2 = max(0, min(23, int(h2))), max(0, min(59, int(m2)))
    first_str = f"{h1:02d}:{m1:02d}"
    second_str = f"{h2:02d}:{m2:02d}"
    diff = (h2 * 60 + m2) - (h1 * 60 + m1)
    if sec_on and diff >= 5:
        return {
            "first_time": first_str,
            "second_enabled": True,
            "second_time": second_str,
            "apple_due_hour": h2,
            "apple_due_minute": m2,
            "apple_due_time": second_str,
            "early_offset_min": diff,
            "pair_label": f"{first_str} · {second_str}",
        }
    return {
        "first_time": first_str,
        "second_enabled": False,
        "second_time": second_str,
        "apple_due_hour": h1,
        "apple_due_minute": m1,
        "apple_due_time": first_str,
        "early_offset_min": 0,
        "pair_label": first_str,
    }


def resolve_reminder_schedule(
    cfg: dict[str, Any],
    target_date: Optional[dt.date] = None,
) -> dict[str, Any]:
    """解析用户自定义提醒时间（支持工作日/周末策略与原生「到期 + 提前提醒」双响逻辑）。

    - 未开二次提醒：Apple 提醒事项到期时间 = 第一次时间（如 07:30），early_offset_min = 0；
    - 开启二次提醒（且第二次晚于第一次至少 5 分钟）：Apple 提醒事项到期时间 = 第二次时间（如 08:00），
      并附加负偏移 early_offset_min = 30（07:30 提前提醒 + 08:00 到期提醒，对应 iOS 原生「提前提醒」）；
    - weekend_mode: 'same'（同工作日）| 'off'（周末/节假日不自动提醒，仍保留候选）| 'custom'（周末自定义时间）。
    """
    rem_cfg = cfg.get("reminders") or {}
    h1 = max(0, min(23, int(rem_cfg.get("default_hour", 7))))
    m1 = max(0, min(59, int(rem_cfg.get("default_minute", 30))))
    sec_on = bool(rem_cfg.get("second_enabled", False))
    h2 = max(0, min(23, int(rem_cfg.get("second_hour", 8))))
    m2 = max(0, min(59, int(rem_cfg.get("second_minute", 0))))
    wd = _compute_pair_schedule(h1, m1, sec_on, h2, m2)

    wk_mode = str(rem_cfg.get("weekend_mode") or "same").strip().lower()
    if wk_mode not in ("same", "off", "custom"):
        wk_mode = "same"
    wh1 = max(0, min(23, int(rem_cfg.get("weekend_hour", 9))))
    wm1 = max(0, min(59, int(rem_cfg.get("weekend_minute", 30))))
    wsec_on = bool(rem_cfg.get("weekend_second_enabled", False))
    wh2 = max(0, min(23, int(rem_cfg.get("weekend_second_hour", 10))))
    wm2 = max(0, min(59, int(rem_cfg.get("weekend_second_minute", 0))))
    wk = _compute_pair_schedule(wh1, wm1, wsec_on, wh2, wm2)

    is_wkday = True if target_date is None else is_workday_date(target_date, cfg)
    auto_remind = True
    active = wd
    if not is_wkday:
        if wk_mode == "off":
            auto_remind = False
            active = wd
        elif wk_mode == "custom":
            active = wk

    if target_date is not None:
        summary = "周末不自动提醒" if not auto_remind else active["pair_label"]
    elif wk_mode == "off":
        summary = f"工作日 {wd['pair_label']}"
    elif wk_mode == "custom":
        summary = f"{wd['pair_label']} / 周末 {wk['pair_label']}"
    else:
        summary = wd["pair_label"]

    return {
        "enabled": bool(rem_cfg.get("enabled", True)),
        "auto_remind": auto_remind,
        "is_workday": is_wkday,
        "default_hour": h1,
        "default_minute": m1,
        "first_time": active["first_time"],
        "second_enabled": active["second_enabled"] if target_date is not None else wd["second_enabled"],
        "second_hour": h2,
        "second_minute": m2,
        "second_time": active["second_time"],
        "weekend_mode": wk_mode,
        "weekend_hour": wh1,
        "weekend_minute": wm1,
        "weekend_second_enabled": wk["second_enabled"],
        "weekend_second_hour": wh2,
        "weekend_second_minute": wm2,
        "weekend_summary_label": "不提醒" if wk_mode == "off" else (wd["pair_label"] if wk_mode == "same" else wk["pair_label"]),
        "apple_due_hour": active["apple_due_hour"],
        "apple_due_minute": active["apple_due_minute"],
        "apple_due_time": active["apple_due_time"],
        "early_offset_min": active["early_offset_min"],
        "summary_label": summary,
    }


def _eventkit_bin_path(cfg: dict[str, Any]) -> Optional[str]:
    rem_cfg = cfg.get("reminders") or {}
    if not rem_cfg.get("use_eventkit", True):
        return None
    molo_home = Path(os.path.expanduser(os.environ.get("MOLO_HOME", "~/.molo"))).resolve()
    for p in (molo_home / "bin" / "molo_ek_reminders", Path(__file__).resolve().parent / "bin" / "molo_ek_reminders"):
        if p.exists() and os.access(p, os.X_OK):
            return str(p)
    return None


def apple_create_reminder(
    *,
    title: str,
    body: str,
    dedup_key: str,
    due_date: dt.date,
    hour: int,
    minute: int,
    cfg: dict[str, Any],
    early_offset_min: int = 0,
    exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    if exec_fn is None and platform.system() != "Darwin":
        return {"status": "error", "error": "macos_required"}
    rem_cfg = cfg.get("reminders") or {}
    list_name = str(rem_cfg.get("list_name", "Molo"))
    acct_id = str(rem_cfg.get("account_id") or "").strip()
    acct_name = str(rem_cfg.get("account_name") or "").strip()
    timeout_sec = int(rem_cfg.get("osascript_timeout_sec", 30))
    tag = f"[molo:{dedup_key}]"
    full_body = body if tag in body else f"{body}\n{tag}"

    script = (
        "on run argv\n"
        "  set listName to item 1 of argv\n"
        "  set rTitle to item 2 of argv\n"
        "  set rBody to item 3 of argv\n"
        "  set tagStr to item 4 of argv\n"
        "  set y to (item 5 of argv) as integer\n"
        "  set mo to (item 6 of argv) as integer\n"
        "  set d to (item 7 of argv) as integer\n"
        "  set h to (item 8 of argv) as integer\n"
        "  set mi to (item 9 of argv) as integer\n"
        "  set acctId to item 10 of argv\n"
        "  set acctName to item 11 of argv\n"
        "  set dueDt to current date\n"
        "  set day of dueDt to 1\n"
        "  set year of dueDt to y\n"
        "  set month of dueDt to mo\n"
        "  set day of dueDt to d\n"
        "  set hours of dueDt to h\n"
        "  set minutes of dueDt to mi\n"
        "  set seconds of dueDt to 0\n"
        "  tell application \"Reminders\"\n"
        + _target_list_applescript_preamble()
        + "    set existingMatches to (every reminder of targetList whose body contains tagStr)\n"
        "    set matchCnt to count of existingMatches\n"
        "    if matchCnt > 1 then\n"
        "      return \"CONFLICT_DUP:\" & (matchCnt as text)\n"
        "    else if matchCnt is 1 then\n"
        "      return \"ADOPTED:\" & (id of item 1 of existingMatches)\n"
        "    end if\n"
        "    tell targetList\n"
        "      set newRem to make new reminder with properties {name:rTitle, body:rBody, remind me date:dueDt}\n"
        "      return \"CREATED:\" & (id of newRem)\n"
        "    end tell\n"
        "  end tell\n"
        "end run\n"
    )
    ek_bin = _eventkit_bin_path(cfg) if exec_fn is None else None
    early_min = max(0, int(early_offset_min or 0))
    if ek_bin:
        argv = [
            ek_bin, "create",
            list_name, title, full_body, tag,
            str(due_date.year), str(due_date.month), str(due_date.day),
            str(hour), str(minute), acct_id, acct_name,
        ]
        if early_min > 0:
            argv.append(str(early_min))
    else:
        if early_min > 0 and exec_fn is None:
            return {"status": "error", "error": "eventkit_required_for_early_reminder"}
        argv = [
            "osascript", "-e", script,
            list_name, title, full_body, tag,
            str(due_date.year), str(due_date.month), str(due_date.day),
            str(hour), str(minute), acct_id, acct_name,
        ]
    try:
        if exec_fn is not None:
            rc, out, err = exec_fn(argv, timeout_sec)
        else:
            p = subprocess.run(argv, text=True, capture_output=True, timeout=timeout_sec)
            rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "osascript_timeout"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": f"osascript_exception:{type(exc).__name__}"}

    if rc != 0:
        return {"status": "error", "error": (err or out or f"rc_{rc}").strip()[:240]}
    line = (out or "").strip()
    if line.startswith("CREATED:"):
        return {"status": "created", "apple_reminder_id": line[len("CREATED:"):].strip()}
    if line.startswith("ADOPTED:"):
        return {"status": "adopted", "apple_reminder_id": line[len("ADOPTED:"):].strip()}
    if line.startswith("CONFLICT_DUP:"):
        return {"status": "conflict_duplicate_tags", "count": int(line.split(":", 1)[1] or "2")}
    return {"status": "error", "error": f"unexpected_osascript_out:{line[:120]}"}


def apple_revoke_reminder(
    *,
    apple_reminder_id: str,
    dedup_key: str,
    expected_title: str,
    expected_due: str,
    cfg: dict[str, Any],
    force_manual: bool = False,
    expected_notes: str = "",
    expected_early: Optional[int] = None,
    exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    """Exact ID-only revocation with duplicate-tag check AND user-edit protection (P0-05, P0-09)."""
    if not apple_reminder_id:
        return {"status": "error", "error": "missing_apple_reminder_id"}
    if exec_fn is None and platform.system() != "Darwin":
        return {"status": "error", "error": "macos_required"}

    rem_cfg = cfg.get("reminders") or {}
    list_name = str(rem_cfg.get("list_name", "Molo"))
    acct_id = str(rem_cfg.get("account_id") or "").strip()
    acct_name = str(rem_cfg.get("account_name") or "").strip()
    timeout_sec = int(rem_cfg.get("osascript_timeout_sec", 30))
    tag = f"[molo:{dedup_key}]"

    script = (
        "on run argv\n"
        "  set listName to item 1 of argv\n"
        "  set targetId to item 2 of argv\n"
        "  set tagStr to item 3 of argv\n"
        "  set expTitle to item 4 of argv\n"
        "  set expDue to item 5 of argv\n"
        "  set forceFlag to item 6 of argv\n"
        "  set acctId to item 7 of argv\n"
        "  set acctName to item 8 of argv\n"
        "  tell application \"Reminders\"\n"
        + _target_list_applescript_preamble()
        + "    set tagMatches to (every reminder of targetList whose body contains tagStr)\n"
        "    if (count of tagMatches) > 1 then return \"CONFLICT_DUP_TAG:\" & ((count of tagMatches) as text)\n"
        "    set foundList to (every reminder of targetList whose id is targetId)\n"
        "    if (count of foundList) is 0 then return \"NOT_FOUND\"\n"
        "    if (count of foundList) > 1 then return \"CONFLICT_DUP_ID\"\n"
        "    set r to item 1 of foundList\n"
        "    if completed of r then return \"CONFLICT_EDITED:completed\"\n"
        "    set rBody to (body of r) as text\n"
        "    if rBody does not contain tagStr then return \"CONFLICT_TAG\"\n"
        "    set curTitle to (name of r) as text\n"
        "    set curDueStr to \"\"\n"
        "    try\n"
        "      set dtVal to remind me date of r\n"
        "      set yy to year of dtVal as integer\n"
        "      set mm to (month of dtVal as integer)\n"
        "      set dd to day of dtVal as integer\n"
        "      set hh to hours of dtVal as integer\n"
        "      set mi to minutes of dtVal as integer\n"
        "      set pad2 to (text -2 thru -1 of (\"0\" & mm))\n"
        "      set padD to (text -2 thru -1 of (\"0\" & dd))\n"
        "      set padH to (text -2 thru -1 of (\"0\" & hh))\n"
        "      set padM to (text -2 thru -1 of (\"0\" & mi))\n"
        "      set curDueStr to (yy as text) & \"-\" & pad2 & \"-\" & padD & \" \" & padH & \":\" & padM\n"
        "    end try\n"
        "    if forceFlag is not \"1\" then\n"
        "      if (curTitle is not expTitle) or (expDue is not \"\" and curDueStr is not expDue) then\n"
        "        return \"CONFLICT_EDITED:\" & curTitle & \"|\" & curDueStr\n"
        "      end if\n"
        "    end if\n"
        "    delete r\n"
        "    return \"DELETED\"\n"
        "  end tell\n"
        "end run\n"
    )
    ek_bin = _eventkit_bin_path(cfg) if exec_fn is None else None
    if ek_bin:
        argv = [
            ek_bin, "revoke",
            list_name, apple_reminder_id, tag, expected_title, expected_due,
            "1" if force_manual else "0", acct_id, acct_name,
            expected_notes, str(expected_early) if expected_early is not None else "",
        ]
    else:
        argv = [
            "osascript", "-e", script,
            list_name, apple_reminder_id, tag, expected_title, expected_due,
            "1" if force_manual else "0", acct_id, acct_name,
        ]
    try:
        if exec_fn is not None:
            rc, out, err = exec_fn(argv, timeout_sec)
        else:
            p = subprocess.run(argv, text=True, capture_output=True, timeout=timeout_sec)
            rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "osascript_timeout"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": f"osascript_exception:{type(exc).__name__}"}

    if rc != 0:
        return {"status": "error", "error": (err or out or f"rc_{rc}").strip()[:240]}
    line = (out or "").strip()
    if line in ("DELETED", "NOT_FOUND"):
        return {"status": "revoked", "detail": line}
    if line.startswith("CONFLICT_DUP_TAG"):
        return {"status": "conflict_duplicate_tags", "detail": line}
    if line.startswith("CONFLICT_EDITED:"):
        return {"status": "conflict_manual_edit", "detail": line[len("CONFLICT_EDITED:"):]}
    if line.startswith("CONFLICT_"):
        return {"status": "conflict_manual_edit", "detail": line}
    return {"status": "error", "error": f"unexpected_osascript_out:{line[:120]}"}


def apple_reschedule_reminder(
    *,
    apple_reminder_id: str,
    dedup_key: str,
    expected_title: str,
    expected_due: str,
    new_due_date: dt.date,
    new_hour: int,
    new_minute: int,
    cfg: dict[str, Any],
    expected_notes: str = "",
    expected_early: Optional[int] = None,
    early_offset_min: int = 0,
    exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> dict[str, Any]:
    """P0-06 FIX: Real in-place reschedule with duplicate-tag & user-edit protection (NEVER deletes!)."""
    if not apple_reminder_id:
        return {"status": "error", "error": "missing_apple_reminder_id"}
    if exec_fn is None and platform.system() != "Darwin":
        return {"status": "error", "error": "macos_required"}

    rem_cfg = cfg.get("reminders") or {}
    list_name = str(rem_cfg.get("list_name", "Molo"))
    acct_id = str(rem_cfg.get("account_id") or "").strip()
    acct_name = str(rem_cfg.get("account_name") or "").strip()
    timeout_sec = int(rem_cfg.get("osascript_timeout_sec", 30))
    tag = f"[molo:{dedup_key}]"

    script = (
        "on run argv\n"
        "  set listName to item 1 of argv\n"
        "  set targetId to item 2 of argv\n"
        "  set tagStr to item 3 of argv\n"
        "  set expTitle to item 4 of argv\n"
        "  set expDue to item 5 of argv\n"
        "  set y to (item 6 of argv) as integer\n"
        "  set mo to (item 7 of argv) as integer\n"
        "  set d to (item 8 of argv) as integer\n"
        "  set h to (item 9 of argv) as integer\n"
        "  set mi to (item 10 of argv) as integer\n"
        "  set acctId to item 11 of argv\n"
        "  set acctName to item 12 of argv\n"
        "  set newDt to current date\n"
        "  set day of newDt to 1\n"
        "  set year of newDt to y\n"
        "  set month of newDt to mo\n"
        "  set day of newDt to d\n"
        "  set hours of newDt to h\n"
        "  set minutes of newDt to mi\n"
        "  set seconds of newDt to 0\n"
        "  tell application \"Reminders\"\n"
        + _target_list_applescript_preamble()
        + "    set tagMatches to (every reminder of targetList whose body contains tagStr)\n"
        "    if (count of tagMatches) > 1 then return \"CONFLICT_DUP_TAG:\" & ((count of tagMatches) as text)\n"
        "    set foundList to (every reminder of targetList whose id is targetId)\n"
        "    if (count of foundList) is 0 then return \"NOT_FOUND\"\n"
        "    if (count of foundList) > 1 then return \"CONFLICT_DUP_ID\"\n"
        "    set r to item 1 of foundList\n"
        "    set rBody to (body of r) as text\n"
        "    if rBody does not contain tagStr then return \"CONFLICT_TAG\"\n"
        "    set curTitle to (name of r) as text\n"
        "    set curDueStr to \"\"\n"
        "    try\n"
        "      set dtVal to remind me date of r\n"
        "      set yy to year of dtVal as integer\n"
        "      set mm to (month of dtVal as integer)\n"
        "      set dd to day of dtVal as integer\n"
        "      set hh to hours of dtVal as integer\n"
        "      set mi0 to minutes of dtVal as integer\n"
        "      set curDueStr to (yy as text) & \"-\" & (text -2 thru -1 of (\"0\" & mm)) & \"-\" & (text -2 thru -1 of (\"0\" & dd)) & \" \" & (text -2 thru -1 of (\"0\" & hh)) & \":\" & (text -2 thru -1 of (\"0\" & mi0))\n"
        "    end try\n"
        "    if (curTitle is not expTitle) or (expDue is not \"\" and curDueStr is not expDue) then\n"
        "      return \"CONFLICT_EDITED:\" & curTitle & \"|\" & curDueStr\n"
        "    end if\n"
        "    set remind me date of r to newDt\n"
        "    return \"RESCHEDULED\"\n"
        "  end tell\n"
        "end run\n"
    )
    ek_bin = _eventkit_bin_path(cfg) if exec_fn is None else None
    early_min = max(0, int(early_offset_min or 0))
    if ek_bin:
        argv = [
            ek_bin, "reschedule",
            list_name, apple_reminder_id, tag, expected_title, expected_due,
            str(new_due_date.year), str(new_due_date.month), str(new_due_date.day),
            str(new_hour), str(new_minute), acct_id, acct_name,
            str(early_min), expected_notes, str(expected_early) if expected_early is not None else "",
        ]
    else:
        if early_min > 0 and exec_fn is None:
            return {"status": "error", "error": "eventkit_required_for_early_reminder"}
        argv = [
            "osascript", "-e", script,
            list_name, apple_reminder_id, tag, expected_title, expected_due,
            str(new_due_date.year), str(new_due_date.month), str(new_due_date.day),
            str(new_hour), str(new_minute), acct_id, acct_name,
        ]
    try:
        if exec_fn is not None:
            rc, out, err = exec_fn(argv, timeout_sec)
        else:
            p = subprocess.run(argv, text=True, capture_output=True, timeout=timeout_sec)
            rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "osascript_timeout"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "error": f"osascript_exception:{type(exc).__name__}"}

    if rc != 0:
        return {"status": "error", "error": (err or out or f"rc_{rc}").strip()[:240]}
    line = (out or "").strip()
    if line == "RESCHEDULED":
        return {"status": "rescheduled"}
    if line == "NOT_FOUND":
        return {"status": "conflict_manual_edit", "detail": "not_found_during_reschedule"}
    if line.startswith("CONFLICT_DUP_TAG"):
        return {"status": "conflict_duplicate_tags", "detail": line}
    if line.startswith("CONFLICT_"):
        return {"status": "conflict_manual_edit", "detail": line}
    return {"status": "error", "error": f"unexpected_osascript_out:{line[:120]}"}


# ---------- Short-Transaction Execution-Layer Sync with Full Re-Verification ----------

def _reverify_auto_create_against_ledger(
    store: MoloStateStore, row: dict[str, Any], cfg: dict[str, Any]
) -> tuple[bool, str, Optional[str], Optional[tuple[str, str]]]:
    """P0-04 STRICT FAIL-CLOSED: Re-verify ALL 6 gates against authoritative utterance_ledger & real model evidence.

    Returns (ok, reason, deterministic_title_override, rescheduled_due_override).
    - Missing utterance_ledger row -> FAIL CLOSED
    - Missing/mismatched source_content_hash -> FAIL CLOSED
    - Missing/incomplete gate_evidence_json -> FAIL CLOSED (ZERO affirmative defaults!)
    - Applies chronologically ordered cancel/reschedule events for same-day delayed creation (P0-06).
    """
    if int(row.get("manual_locked") or 0):
        return True, "manual_locked", None, None
    if (
        row.get("owner") != "me"
        or row.get("commitment_level") != "explicit_me"
        or row.get("source_origin") != "codex_primary"
    ):
        return False, "gate_fields_invalid", None, None

    skey = str(row.get("source_key") or "").strip()
    date_str = str(row.get("date") or "").strip()
    exp_hash = str(row.get("source_content_hash") or "").strip()
    if not skey or not date_str or not exp_hash:
        return False, "missing_source_key_or_hash", None, None

    with store.read_tx() as conn:
        u_row = conn.execute(
            "select * from utterance_ledger where date=? and source_key=?",
            (date_str, skey),
        ).fetchone()
        if u_row is None:
            return False, "missing_ledger_source", None, None
        utt = dict(u_row)
        if utt["status"] != "active":
            return False, "source_utt_not_active", None, None
        if str(utt.get("content_hash") or "") != exp_hash:
            return False, "source_hash_changed", None, None
        prior_row = conn.execute(
            "select * from utterance_ledger where date=? and status='active' and start_ms < ? order by start_ms desc limit 1",
            (date_str, int(utt["start_ms"])),
        ).fetchone()
        prior_utt = dict(prior_row) if prior_row else None

        all_events = [
            dict(r)
            for r in conn.execute(
                "select * from todo_cancel_events where (date=? or target_todo_id=?) and needs_manual_confirm=0 "
                "order by coalesce(nullif(source_start_ms, 0), source_time_ms) asc, created_ms asc",
                (date_str, row["todo_id"]),
            ).fetchall()
        ]

    # Parse persisted structured evidence with ZERO affirmative defaults (including blocking_condition!)
    raw_ev = row.get("gate_evidence_json")
    if not raw_ev or not str(raw_ev).strip():
        return False, "missing_gate_evidence", None, None
    try:
        ev = json.loads(raw_ev)
    except ValueError:
        return False, "invalid_gate_evidence_json", None, None
    if not isinstance(ev, dict):
        return False, "invalid_gate_evidence_type", None, None
    for req_k in ("commitment_level", "actor", "is_unconditional", "blocking_condition", "commitment_evidence_type"):
        if req_k not in ev:
            return False, f"missing_gate_evidence_field:{req_k}", None, None

    # Chronological merge of verified (needs_manual_confirm=0) cancel/reschedule events strictly AFTER utt.start_ms (P0-06)
    norm_title = normalize_text(str(row.get("title") or ""))
    utt_t = int(utt["start_ms"])
    effective_resched: Optional[tuple[str, str]] = None
    matching_cancel_events: list[dict[str, Any]] = []
    for ce in all_events:
        ev_t = int(ce.get("source_start_ms") or ce.get("source_time_ms") or 0)
        if ev_t <= utt_t:
            continue
        ev_tn = str(ce.get("target_title_norm") or "")
        ev_tid = str(ce.get("target_todo_id") or "")
        if not (ev_tid == row.get("todo_id") if ev_tid else ev_tn and ev_tn == norm_title):
            continue
        ev_act = str(ce.get("action") or "").strip().lower()
        if ev_act == "cancel":
            matching_cancel_events.append(ce)
            effective_resched = None
        elif ev_act == "reschedule":
            nd = str(ce.get("new_due_date") or "").strip()
            nt = str(ce.get("new_due_time") or row.get("due_time") or "07:30").strip()
            if nd:
                try:
                    dt.date.fromisoformat(nd)
                    thh, tmm = (int(x) for x in nt.split(":"))
                    if 0 <= thh <= 23 and 0 <= tmm <= 59:
                        effective_resched = (nd, f"{thh:02d}:{tmm:02d}")
                except (ValueError, TypeError):
                    pass

    synth_item = {
        "title": row["title"],
        "owner": row["owner"],
        "commitment_level": ev.get("commitment_level"),
        "actor": ev.get("actor"),
        "is_unconditional": ev.get("is_unconditional"),
        "blocking_condition": ev.get("blocking_condition"),
        "commitment_evidence_type": ev.get("commitment_evidence_type"),
        "source_key": skey,
        "source_quote": str(row.get("source_quote") or ""),
    }
    lvl, reason = evaluate_commitment_gate(
        synth_item,
        source_origin=str(row.get("source_origin") or ""),
        writable_utts_by_key={skey: utt},
        prior_utt_by_key={skey: prior_utt} if prior_utt else {},
        cancel_events=matching_cancel_events,
        cfg=cfg,
    )
    if lvl != "explicit_me":
        return False, reason, None, None

    det_title: Optional[str] = None
    if reason == "track_a_closed_whitelist":
        wl = _get_whitelist(cfg)
        prior_txt = ""
        if prior_utt is not None and (utt_t - int(prior_utt.get("end_ms") or prior_utt.get("start_ms") or 0)) < 8000:
            prior_txt = str(prior_utt.get("text") or "")
        parsed_cmd = parse_closed_whitelist_command(str(utt.get("text") or ""), prior_txt, wl)
        if parsed_cmd is None:
            return False, "track_a_reparse_failed", None, None
        _, act_w, obj_w = parsed_cmd
        det_title = build_deterministic_todo_title(str(utt.get("text") or ""), act_w, obj_w)
    return True, reason, det_title, effective_resched


def _log_reconcile_in_tx(
    conn: Any,
    *,
    todo_id: str,
    date_str: str,
    op: str,
    op_token: str,
    external_status: str,
    apple_reminder_id: Optional[str] = None,
    synced_title: Optional[str] = None,
    synced_due: Optional[str] = None,
    detail: str = "",
    ts: int = 0,
) -> None:
    """P0-05 FIX: Append external CAS-mismatch outcome to apple_reconcile_log WITHOUT clobbering newer pending_op/op_token!"""
    conn.execute(
        "insert into apple_reconcile_log("
        "log_id, todo_id, date, op, op_token, external_status, apple_reminder_id, synced_title, synced_due, detail, created_ms"
        ") values(?,?,?,?,?,?,?,?,?,?,?)",
        (
            f"rec-{uuid.uuid4().hex[:12]}",
            todo_id,
            date_str,
            op,
            op_token,
            external_status,
            apple_reminder_id,
            synced_title,
            synced_due,
            detail[:240],
            ts or now_ms(),
        ),
    )


def _record_api_op_outcome_in_tx(
    store: MoloStateStore,
    conn: Any,
    snap: dict[str, Any],
    action: str,
    *,
    status_code: int,
    ok: bool,
    message: str,
    state: str = "done",
) -> None:
    api_tok = str(snap.get("api_op_token") or "").strip()
    if not api_tok:
        return
    r = conn.execute("select * from todos where todo_id=?", (snap["todo_id"],)).fetchone()
    todo_obj = dict(r) if r else {}
    store.record_todo_op_result_in_tx(
        conn, api_tok, snap["todo_id"], action,
        state=state, status_code=status_code,
        body={"ok": ok, "pending_retry": bool(todo_obj.get("pending_op")), "todo": todo_obj, "message": message},
    )


def _bump_daily_outbox_in_tx(store: MoloStateStore, conn: Any, date_str: str) -> None:
    if date_str:
        rel = f"daily/{date_str}.md"
        store.bump_outbox_in_tx(conn, f"mirror:{rel}", "mirror", date_str=date_str, rel_path=rel)


def reminder_notes(row: dict[str, Any]) -> str:
    return f"来源原话（{row['date']} / {row['category']}）：{row['source_quote']}\n[molo:{row['dedup_key']}]"


def phone_plan(row: dict[str, Any], cfg: dict[str, Any], rescheduled: bool = False,
               *, for_selection: bool = False) -> Optional[dict[str, Any]]:
    """Freeze the Mac's calendar/holiday rules when caching a daily review."""
    status = row["status"]
    # Keep incomplete plans separate so older clients cannot write a placeholder date.
    needs_choice = status == "skipped_past" or (status == "candidate" and row.get("due_kind") == "unknown")
    if needs_choice != for_selection or (needs_choice and row.get("apple_reminder_id")):
        return None
    if (row.get("created_by") != "molo" or row.get("pending_op")
            or status not in ("candidate", "revoked", "failed", "synced", "skipped_past")
            or not re.fullmatch(r"[0-9a-f]{16}", row.get("dedup_key") or "")):
        return None
    rc = cfg.get("reminders") or {}
    # A Mac-only account identifier is not a portable iPhone account selector.
    if str(rc.get("account_id") or "").strip() and not str(rc.get("account_name") or "").strip():
        return None
    if not rc.get("use_eventkit", True) or (status != "synced" and not rc.get("enabled", True)):
        return None
    plan = {
        "key": row["dedup_key"], "list": rc.get("list_name") or "Molo",
        "account": str(rc.get("account_name") or "").strip(),
        "zone_minutes": round(float(cfg.get("timezone_offset_hours", 8)) * 60),
        "notes": reminder_notes(row),
    }
    if for_selection:
        return dict(plan, due="", early_minutes=0)
    try:
        day = dt.date.fromisoformat(row["due_date"])
    except (ValueError, TypeError):
        return None
    sched = resolve_reminder_schedule(cfg, day)
    time = row["due_time"] if rescheduled or row.get("due_kind") == "clock" else sched["apple_due_time"]
    due = f"{day} {time}"
    if status == "synced":
        due = row.get("last_synced_due") or f"{day} {row['due_time']}"
    early = sched["early_offset_min"] if row.get("due_kind") != "clock" and due.endswith(" " + sched["apple_due_time"]) else 0
    if status == "synced" and row.get("last_synced_early_minutes") is not None:
        early = row["last_synced_early_minutes"]
    return dict(plan, due=due, early_minutes=early)


def receive_phone_receipt(store: MoloStateStore, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Record an already committed EventKit action. Never enqueue create/revoke."""
    tid, op, token = data["todo_id"], data["action"], data["idempotency_key"]
    due, key, previous = data.get("due"), data.get("dedup_key"), data.get("previous", "")
    early = data.get("early_minutes", 0)
    if type(early) is not int or not 0 <= early <= 1440:
        return 400, {"error": "invalid_alarm"}
    picked = "original_day" in data
    if picked and (early or not isinstance(data["original_day"], str)):
        return 400, {"error": "invalid_selection"}
    if (op not in ("phone_added", "phone_revoked") or not isinstance(due, str)
            or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16}", key)
            or not isinstance(previous, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{0,80}", previous)):
        return 400, {"error": "invalid_receipt"}
    try:
        parsed = dt.datetime.strptime(due, "%Y-%m-%d %H:%M")
    except ValueError:
        return 400, {"error": "invalid_due"}
    if parsed.strftime("%Y-%m-%d %H:%M") != due:
        return 400, {"error": "invalid_due"}
    with store.write_tx() as conn:
        row = conn.execute("select * from todos where todo_id=?", (tid,)).fetchone()
        if not row or row["created_by"] != "molo" or key != row["dedup_key"]:
            return 409, {"error": "提醒与复盘不匹配，请核对原生提醒事项"}
        # Keep the receipt identity through reconciliation. A late ACK cannot replay the OS action.
        receipt = f"{op}:{token}"
        if row["op_token"] == receipt and row["last_synced_due"] == due:
            return 200, {"ok": True, "version": row["version"], "status": row["status"]}
        version = data["version"]
        candidate = row["status"] in ("candidate", "revoked", "failed")
        # The phone already wrote the selected time. A delayed receipt may arrive after it fired.
        if picked:
            candidate = candidate or (row["status"] == "skipped_past" and not row["apple_reminder_id"])
        original_day = data.get("original_day", due[:10])
        allowed = (row["version"] == version and not row["pending_op"] and original_day == row["due_date"]
                   and ((candidate and (op == "phone_added" or bool(previous)))
                        or (not picked and op == "phone_revoked" and row["status"] == "synced")))
        # Removed on phone before the add receipt was acknowledged, including a lost HTTP response.
        if (op == "phone_revoked" and previous and row["op_token"] == "phone_added:" + previous
                and row["status"] in ("phone_added", "synced") and row["version"] in (version + 1, version + 2)
                and row["last_synced_due"] == due):
            allowed = True
        if not allowed:
            return 409, {"error": "待办已变更，请核对原生提醒事项"}
        conn.execute(
            "update todos set status=?,pending_op=?,op_token=?,manual_locked=1,api_op_token='',"
            "last_synced_due=?,last_synced_early_minutes=?,last_synced_title=title,due_date=?,due_kind=?,"
            "due_time=?,apple_reminder_id=null,"
            "conflict_reason=null,version=version+1,updated_ms=? where todo_id=?",
            (op, op, receipt, due, early, due[:10], "clock" if picked else row["due_kind"], due[11:], now_ms(), tid))
        _bump_daily_outbox_in_tx(store, conn, row["date"])
        return 200, {"ok": True, "version": row["version"] + 1, "status": op}


def reconcile_phone(store, row, cfg, exec_fn=None):
    """Only query the Mac's own EventKit ID. Absence after an add is not permission to create."""
    rc = cfg.get("reminders") or {}
    tool = _eventkit_bin_path(cfg) if exec_fn is None else "mock"
    if not tool:
        return None
    argv = [tool, "lookup", str(rc.get("list_name") or "Molo"), f"[molo:{row['dedup_key']}]",
            str(rc.get("account_id") or ""), str(rc.get("account_name") or "")]
    try:
        if exec_fn:
            code, out, _ = exec_fn(argv, 30)
        else:
            result = subprocess.run(argv, text=True, capture_output=True, timeout=30)
            code, out = result.returncode, result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    if code:
        return None
    output = out.strip()
    apple_id, reason = None, None
    if output == "DUPLICATE":
        status, reason = "phone_conflict", "发现多条相同标识的提醒，请在苹果提醒事项中核对"
    elif row["pending_op"] == "phone_added" and output.startswith("FOUND:") and output[6:]:
        status, apple_id = "synced", output[6:]
    elif row["pending_op"] == "phone_revoked" and output == "MISSING":
        status = "revoked"
    else:
        return None
    with store.write_tx() as conn:
        updated = conn.execute(
            "update todos set status=?,pending_op=null,apple_reminder_id=?,conflict_reason=?,"
            "version=version+1,updated_ms=? where todo_id=? and version=? and pending_op=? and op_token=?",
            (status, apple_id, reason, now_ms(), row["todo_id"], row["version"], row["pending_op"], row["op_token"]))
        if updated.rowcount != 1:
            return None
        _bump_daily_outbox_in_tx(store, conn, row["date"])
    return {"todo_id": row["todo_id"], "date": row["date"], "status": status}


def sync_pending_apple_ops(
    store: MoloStateStore,
    cfg: dict[str, Any],
    *,
    dry_run: bool = False,
    now_dt: Optional[dt.datetime] = None,
    exec_fn: Optional[Callable[[list[str], int], tuple[int, str, str]]] = None,
) -> list[dict[str, Any]]:
    """Execute pending create / revoke / reschedule ops with strict version+op_token CAS & reconciliation (P0-04/05/06)."""
    rem_cfg = cfg.get("reminders") or {}
    enabled = bool(rem_cfg.get("enabled", True))
    max_per_day = int(rem_cfg.get("max_per_day", 15))
    skip_past = bool(rem_cfg.get("skip_past_reminders", True))
    tz = dt.timezone(dt.timedelta(hours=float(cfg.get("timezone_offset_hours", 8))))
    now = now_dt.astimezone(tz) if now_dt is not None else dt.datetime.now(tz)

    tz_ok, tz_msg = check_local_timezone_matches(cfg)
    results: list[dict[str, Any]] = []

    with store.read_tx() as conn:
        pending_ids = [
            (r["todo_id"], r["pending_op"])
            for r in conn.execute(
                "select todo_id, pending_op from todos where pending_op in ('create', 'revoke', 'reschedule', 'phone_added', 'phone_revoked') order by updated_ms asc"
            ).fetchall()
        ]

    for tid, _initial_op in pending_ids:
        ts = now_ms()
        lease_cutoff = ts - OP_LEASE_MS

        # Always inspect fresh row inside claim tx — NEVER act on stale pre-loop snapshot!
        with store.read_tx() as conn:
            fresh_r = conn.execute("select * from todos where todo_id=?", (tid,)).fetchone()
        if fresh_r is None:
            continue
        row = dict(fresh_r)
        op = row.get("pending_op")
        if op in ("phone_added", "phone_revoked"):
            if not dry_run:
                confirmed = reconcile_phone(store, row, cfg, exec_fn)
                if confirmed:
                    results.append(confirmed)
            continue
        if op not in ("create", "revoke", "reschedule"):
            continue
        row_date = str(row.get("date") or "")

        if op == "create":
            if not enabled:
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='disabled', pending_op=null, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and pending_op='create' and status!='syncing'",
                        (ts, tid, int(row["version"])),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "disabled"})
                continue

            verified_ver = int(row["version"])
            ok_gate, gate_reason, det_title, resched_override = _reverify_auto_create_against_ledger(store, row, cfg)
            if not ok_gate:
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='candidate', pending_op=null, conflict_reason=?, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and pending_op='create' and status!='syncing'",
                        (gate_reason[:120], ts, tid, verified_ver),
                    )
                    if (cur.rowcount or 0) == 1:
                        _record_api_op_outcome_in_tx(store, conn, row, "promote", status_code=422, ok=False, message=f"未通过提醒门禁（{gate_reason}）")
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "downgraded_candidate", "reason": gate_reason})
                continue

            eff_due_date = resched_override[0] if resched_override else str(row["due_date"])
            eff_due_time = resched_override[1] if resched_override else str(row.get("due_time") or "07:30")
            eff_title = det_title if (det_title and not int(row.get("manual_locked") or 0)) else str(row["title"])

            # P1-NEW-02 FIX: Isolate invalid due_date/due_time on single todo instead of crashing entire scheduler!
            try:
                due_d = dt.date.fromisoformat(eff_due_date)
                hh, mm = (int(x) for x in eff_due_time.split(":"))
                due_dt = dt.datetime(due_d.year, due_d.month, due_d.day, hh, mm, tzinfo=tz)
            except (ValueError, TypeError):
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='candidate', pending_op=null, conflict_reason='invalid_due_datetime', "
                        "version=version+1, updated_ms=? where todo_id=? and version=? and pending_op='create' and status!='syncing'",
                        (ts, tid, verified_ver),
                    )
                    if (cur.rowcount or 0) == 1:
                        _record_api_op_outcome_in_tx(store, conn, row, "promote", status_code=422, ok=False, message="提醒日期时间无效")
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "invalid_due_datetime"})
                continue

            if not int(row.get("manual_locked") or 0):
                day_sched = resolve_reminder_schedule(cfg, target_date=due_d)
                if not day_sched["auto_remind"]:
                    with store.write_tx() as conn:
                        cur = conn.execute(
                            "update todos set status='candidate', pending_op=null, op_token=null, op_claimed_ms=0, "
                            "conflict_reason='weekend_auto_reminder_disabled', version=version+1, updated_ms=? "
                            "where todo_id=? and version=? and pending_op='create' "
                            "and (status!='syncing' or op_claimed_ms < ?)",
                            (ts, tid, verified_ver, lease_cutoff),
                        )
                        if (cur.rowcount or 0) == 1:
                            _bump_daily_outbox_in_tx(store, conn, row_date)
                    results.append({"todo_id": tid, "date": row_date, "status": "skipped_weekend_off"})
                    continue

            if (skip_past or row.get("due_kind")) and due_dt <= now:
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='skipped_past', pending_op=null, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and pending_op='create' and status!='syncing'",
                        (ts, tid, verified_ver),
                    )
                    if (cur.rowcount or 0) == 1:
                        _record_api_op_outcome_in_tx(store, conn, row, "promote", status_code=422, ok=False, message="提醒时间已过")
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "skipped_past"})
                continue

            if not dry_run and exec_fn is None and not tz_ok:
                results.append({"todo_id": tid, "date": row_date, "status": "error", "error": tz_msg})
                continue

            # P0-05 FIX: Bind claim strictly to verified_ver so concurrent mutations between verify & claim are never overwritten!
            token = uuid.uuid4().hex[:12]
            claimed_ver = 0
            snap: Optional[dict[str, Any]] = None
            with store.write_tx() as conn:
                cur_r = conn.execute("select * from todos where todo_id=?", (tid,)).fetchone()
                if cur_r is None or cur_r["pending_op"] != "create" or int(cur_r["version"]) != verified_ver:
                    continue
                if cur_r["status"] == "syncing" and int(cur_r["op_claimed_ms"] or 0) >= lease_cutoff:
                    continue
                if cur_r["status"] not in ("candidate", "failed", "revoked", "syncing"):
                    continue
                cnt = int(
                    conn.execute(
                        "select count(*) from todos where due_date=? and status in ('synced','syncing','phone_added') and todo_id!=?",
                        (eff_due_date, tid),
                    ).fetchone()[0]
                    or 0
                )
                if cnt >= max_per_day:
                    cur = conn.execute(
                        "update todos set status='candidate', pending_op=null, conflict_reason='daily_limit_reached', "
                        "version=version+1, updated_ms=? where todo_id=? and version=? and pending_op='create'",
                        (ts, tid, verified_ver),
                    )
                    if (cur.rowcount or 0) == 1:
                        _record_api_op_outcome_in_tx(store, conn, dict(cur_r), "promote", status_code=422, ok=False, message="已达每日 Apple 提醒上限")
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                    results.append({"todo_id": tid, "date": row_date, "status": "daily_limit_reached"})
                    continue
                cur = conn.execute(
                    "update todos set status='syncing', title=?, due_date=?, due_time=?, op_token=?, op_claimed_ms=?, "
                    "version=version+1, updated_ms=? "
                    "where todo_id=? and version=? and pending_op='create' "
                    "and (status in ('candidate','failed','revoked') or (status='syncing' and op_claimed_ms < ?))",
                    (eff_title, eff_due_date, f"{hh:02d}:{mm:02d}", token, ts, ts, tid, verified_ver, lease_cutoff),
                )
                if (cur.rowcount or 0) != 1:
                    continue
                claimed_ver = verified_ver + 1
                snap = dict(cur_r)
                snap["title"] = eff_title
                snap["due_date"] = eff_due_date
                snap["due_time"] = f"{hh:02d}:{mm:02d}"

            assert snap is not None
            sched = resolve_reminder_schedule(cfg, target_date=due_d)
            due_hhmm = f"{hh:02d}:{mm:02d}"
            early_min = sched["early_offset_min"] if (snap.get("due_kind") != "clock" and sched["second_enabled"] and due_hhmm == sched["apple_due_time"]) else 0
            due_str = f"{snap['due_date']} {due_hhmm}"
            body = f"来源原话（{snap.get('date', '')} / {snap.get('category', '')}）：{snap.get('source_quote', '')}"
            if dry_run:
                res = {"status": "created", "apple_reminder_id": f"dryrun-{tid}"}
            else:
                res = apple_create_reminder(
                    title=snap["title"], body=body, dedup_key=snap["dedup_key"],
                    due_date=due_d, hour=hh, minute=mm, cfg=cfg,
                    early_offset_min=early_min, exec_fn=exec_fn,
                )

            ts2 = now_ms()
            if res["status"] in ("created", "adopted"):
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='synced', apple_reminder_id=?, last_synced_title=?, last_synced_due=?, last_synced_early_minutes=?, "
                        "pending_op=null, op_token=null, op_claimed_ms=0, conflict_reason=null, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='create' and status='syncing'",
                        (res["apple_reminder_id"], snap["title"], due_str, early_min, ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) != 1:
                        # P0-05 FIX: Log to apple_reconcile_log & NEVER clobber a newer worker's pending_op / op_token!
                        _log_reconcile_in_tx(
                            conn, todo_id=tid, date_str=row_date, op="create", op_token=token,
                            external_status=res["status"], apple_reminder_id=res["apple_reminder_id"],
                            synced_title=snap["title"], synced_due=due_str,
                            detail="cas_mismatch_after_external_create", ts=ts2,
                        )
                        conn.execute(
                            "update todos set apple_reminder_id=coalesce(apple_reminder_id, ?), "
                            "last_synced_title=coalesce(last_synced_title, ?), last_synced_due=coalesce(last_synced_due, ?), "
                            "updated_ms=? where todo_id=?",
                            (res["apple_reminder_id"], snap["title"], due_str, ts2, tid),
                        )
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                        results.append({"todo_id": tid, "date": row_date, "status": "reconcile_required", "ok": False, "apple_reminder_id": res["apple_reminder_id"]})
                        continue
                    ok_msg = f"已加入提醒（{sched['summary_label']}）" if early_min > 0 else f"已加入提醒（{due_hhmm}）"
                    _record_api_op_outcome_in_tx(store, conn, snap, "promote", status_code=200, ok=True, message=ok_msg)
                    _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "synced", "apple_reminder_id": res["apple_reminder_id"]})
            elif res["status"] == "conflict_duplicate_tags":
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='conflict_duplicate_tags', pending_op=null, op_token=null, op_claimed_ms=0, "
                        "conflict_reason='duplicate_molo_tags_in_apple_reminders', version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='create' and status='syncing'",
                        (ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "conflict_duplicate_tags"})
            else:
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='failed', op_token=null, op_claimed_ms=0, conflict_reason=?, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='create' and status='syncing'",
                        (str(res.get("error") or "create_failed")[:200], ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "error", "error": res.get("error")})

        elif op == "revoke":
            token = uuid.uuid4().hex[:12]
            claimed_ver = 0
            prev_status = ""
            snap = None
            with store.write_tx() as conn:
                cur_r = conn.execute("select * from todos where todo_id=?", (tid,)).fetchone()
                if cur_r is None or cur_r["pending_op"] != "revoke":
                    continue
                if cur_r["created_by"] != "molo" or not cur_r["apple_reminder_id"]:
                    cur = conn.execute(
                        "update todos set pending_op=null, conflict_reason='cannot_revoke_without_molo_apple_id', "
                        "version=version+1, updated_ms=? where todo_id=? and version=? and status!='syncing'",
                        (ts, tid, int(cur_r["version"])),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                    results.append({"todo_id": tid, "date": row_date, "status": "skipped_no_apple_id"})
                    continue
                if cur_r["status"] == "syncing" and int(cur_r["op_claimed_ms"] or 0) >= lease_cutoff:
                    continue
                prev_status = str(cur_r["status"])
                cur = conn.execute(
                    "update todos set status='syncing', op_token=?, op_claimed_ms=?, version=version+1, updated_ms=? "
                    "where todo_id=? and version=? and pending_op='revoke' and (status!='syncing' or op_claimed_ms < ?)",
                    (token, ts, ts, tid, int(cur_r["version"]), lease_cutoff),
                )
                if (cur.rowcount or 0) != 1:
                    continue
                claimed_ver = int(cur_r["version"]) + 1
                snap = dict(cur_r)

            assert snap is not None
            if dry_run:
                res = {"status": "revoked"}
            else:
                res = apple_revoke_reminder(
                    apple_reminder_id=snap["apple_reminder_id"],
                    dedup_key=snap["dedup_key"],
                    expected_title=str(snap.get("last_synced_title") or snap["title"]),
                    expected_due=str(snap.get("last_synced_due") or ""),
                    cfg=cfg,
                    force_manual=False,  # manual_locked protects against AI edits, never overrides Apple edits.
                    expected_notes=reminder_notes(snap),
                    expected_early=snap.get("last_synced_early_minutes"),
                    exec_fn=exec_fn,
                )

            ts2 = now_ms()
            if res["status"] == "revoked":
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='revoked', pending_op=null, op_token=null, op_claimed_ms=0, "
                        "conflict_reason=null, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='revoke' and status='syncing'",
                        (ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) != 1:
                        _log_reconcile_in_tx(
                            conn, todo_id=tid, date_str=row_date, op="revoke", op_token=token,
                            external_status="revoked", apple_reminder_id=snap.get("apple_reminder_id"),
                            detail="cas_mismatch_after_external_revoke", ts=ts2,
                        )
                        # Only clear stale pending_op if NO newer worker holds an active op_token!
                        conn.execute(
                            "update todos set pending_op=null, conflict_reason='external_revoke_reconcile_required', "
                            "version=version+1, updated_ms=? where todo_id=? and op_token is null and pending_op='revoke'",
                            (ts2, tid),
                        )
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                        results.append({"todo_id": tid, "date": row_date, "status": "reconcile_required", "ok": False})
                        continue
                    _record_api_op_outcome_in_tx(store, conn, snap, "revoke", status_code=200, ok=True, message="已撤销提醒")
                    _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "revoked"})
            elif res["status"] == "conflict_duplicate_tags":
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='conflict_duplicate_tags', pending_op=null, op_token=null, op_claimed_ms=0, "
                        "conflict_reason='duplicate_molo_tags_during_revoke', version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='revoke' and status='syncing'",
                        (ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "conflict_duplicate_tags"})
            elif res["status"] == "conflict_manual_edit":
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='conflict_manual_edit', pending_op=null, op_token=null, op_claimed_ms=0, "
                        "conflict_reason=?, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='revoke' and status='syncing'",
                        (str(res.get("detail") or "edited_in_apple_reminders")[:200], ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "conflict_manual_edit"})
            else:
                restore_st = prev_status if prev_status != "syncing" else "synced"
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status=?, op_token=null, op_claimed_ms=0, conflict_reason=?, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='revoke' and status='syncing'",
                        (restore_st, str(res.get("error") or "revoke_failed")[:200], ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "error", "error": res.get("error")})

        elif op == "reschedule":
            token = uuid.uuid4().hex[:12]
            claimed_ver = 0
            prev_status = ""
            snap = None
            new_d: Optional[dt.date] = None
            nhh, nmm = 7, 30
            new_d_str = ""
            with store.write_tx() as conn:
                cur_r = conn.execute("select * from todos where todo_id=?", (tid,)).fetchone()
                if cur_r is None or cur_r["pending_op"] != "reschedule":
                    continue
                new_d_str = str(cur_r["reschedule_due_date"] or "").strip()
                new_t_str = str(cur_r["reschedule_due_time"] or cur_r["due_time"] or "07:30").strip()
                if not new_d_str or not cur_r["apple_reminder_id"]:
                    cur = conn.execute(
                        "update todos set pending_op=null, conflict_reason='invalid_reschedule_target', "
                        "version=version+1, updated_ms=? where todo_id=? and version=? and status!='syncing'",
                        (ts, tid, int(cur_r["version"])),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                    results.append({"todo_id": tid, "date": row_date, "status": "skipped_invalid_reschedule"})
                    continue
                if cur_r["status"] == "syncing" and int(cur_r["op_claimed_ms"] or 0) >= lease_cutoff:
                    continue
                try:
                    new_d = dt.date.fromisoformat(new_d_str)
                    nhh, nmm = (int(x) for x in new_t_str.split(":"))
                    valid = dt.datetime.combine(new_d, dt.time(nhh, nmm), tz) > now
                except (ValueError, TypeError):
                    valid = False
                if not valid:
                    # A crashed EventKit write may have committed. Never replay it or claim certainty.
                    uncertain = cur_r["status"] == "syncing"
                    conn.execute(
                        "update todos set status=?, pending_op=null, op_token=null, op_claimed_ms=0, "
                        "reschedule_due_date=null, reschedule_due_time=null, reschedule_kind='', conflict_reason=?, "
                        "version=version+1, updated_ms=? where todo_id=? and version=?",
                        ("conflict_manual_edit" if uncertain else cur_r["status"],
                         "改期结果不确定，请核对苹果提醒事项" if uncertain else "改期时间已过或无效，保留原提醒",
                         ts, tid, int(cur_r["version"])))
                    _bump_daily_outbox_in_tx(store, conn, row_date)
                    continue
                prev_status = str(cur_r["status"])
                cur = conn.execute(
                    "update todos set status='syncing', op_token=?, op_claimed_ms=?, version=version+1, updated_ms=? "
                    "where todo_id=? and version=? and pending_op='reschedule' and (status!='syncing' or op_claimed_ms < ?)",
                    (token, ts, ts, tid, int(cur_r["version"]), lease_cutoff),
                )
                if (cur.rowcount or 0) != 1:
                    continue
                claimed_ver = int(cur_r["version"]) + 1
                snap = dict(cur_r)

            assert snap is not None and new_d is not None
            sched = resolve_reminder_schedule(cfg, target_date=new_d)
            new_hhmm = f"{nhh:02d}:{nmm:02d}"
            early_min = sched["early_offset_min"] if (snap.get("reschedule_kind") != "clock" and sched["second_enabled"] and new_hhmm == sched["apple_due_time"]) else 0
            if dry_run:
                res = {"status": "rescheduled"}
            else:
                res = apple_reschedule_reminder(
                    apple_reminder_id=snap["apple_reminder_id"],
                    dedup_key=snap["dedup_key"],
                    expected_title=str(snap.get("last_synced_title") or snap["title"]),
                    expected_due=str(snap.get("last_synced_due") or ""),
                    expected_notes=reminder_notes(snap),
                    expected_early=snap.get("last_synced_early_minutes"),
                    new_due_date=new_d,
                    new_hour=nhh,
                    new_minute=nmm,
                    cfg=cfg,
                    early_offset_min=early_min,
                    exec_fn=exec_fn,
                )

            ts2 = now_ms()
            if res["status"] == "rescheduled":
                new_due_full = f"{new_d_str} {nhh:02d}:{nmm:02d}"
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='synced', due_date=?, due_time=?, last_synced_due=?, last_synced_early_minutes=?, "
                        "due_kind=reschedule_kind, reschedule_kind='', reschedule_due_date=null, reschedule_due_time=null, pending_op=null, op_token=null, "
                        "op_claimed_ms=0, conflict_reason=null, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='reschedule' and status='syncing'",
                        (new_d_str, f"{nhh:02d}:{nmm:02d}", new_due_full, early_min, ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) != 1:
                        # P0-05 FIX: Log to apple_reconcile_log; NEVER clear a newer worker's op_token or pending_op!
                        _log_reconcile_in_tx(
                            conn, todo_id=tid, date_str=row_date, op="reschedule", op_token=token,
                            external_status="rescheduled", apple_reminder_id=snap.get("apple_reminder_id"),
                            synced_due=new_due_full, detail="cas_mismatch_after_external_reschedule", ts=ts2,
                        )
                        conn.execute(
                            "update todos set pending_op=null, last_synced_due=?, "
                            "conflict_reason='external_reschedule_reconcile_required', "
                            "status=case when status='stale' then 'needs_recheck_source_changed' else status end, "
                            "version=version+1, updated_ms=? where todo_id=? and op_token is null and pending_op='reschedule'",
                            (new_due_full, ts2, tid),
                        )
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                        results.append({"todo_id": tid, "date": row_date, "status": "reconcile_required", "ok": False})
                        continue
                    _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "rescheduled", "due": new_due_full})
            elif res["status"] == "conflict_duplicate_tags":
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='conflict_duplicate_tags', pending_op=null, op_token=null, op_claimed_ms=0, "
                        "conflict_reason='duplicate_molo_tags_during_reschedule', version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='reschedule' and status='syncing'",
                        (ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "conflict_duplicate_tags"})
            elif res["status"] == "conflict_manual_edit":
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status='conflict_manual_edit', pending_op=null, op_token=null, op_claimed_ms=0, "
                        "conflict_reason=?, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='reschedule' and status='syncing'",
                        (str(res.get("detail") or "edited_in_apple_reminders")[:200], ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "conflict_manual_edit"})
            else:
                restore_st = prev_status if prev_status != "syncing" else "synced"
                with store.write_tx() as conn:
                    cur = conn.execute(
                        "update todos set status=?, op_token=null, op_claimed_ms=0, conflict_reason=?, version=version+1, updated_ms=? "
                        "where todo_id=? and version=? and op_token=? and pending_op='reschedule' and status='syncing'",
                        (restore_st, str(res.get("error") or "reschedule_failed")[:200], ts2, tid, claimed_ver, token),
                    )
                    if (cur.rowcount or 0) == 1:
                        _bump_daily_outbox_in_tx(store, conn, row_date)
                results.append({"todo_id": tid, "date": row_date, "status": "error", "error": res.get("error")})

    return results
