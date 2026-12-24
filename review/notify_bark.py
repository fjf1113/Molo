#!/usr/bin/env python3
"""Molo 脱敏主动推送模块（Bark）。

设计原则（经 Codex 高强度安全审查定稿）：
1. 仅使用 POST /push JSON 提交，严格校验 server_url（仅允许 https:// 或本机测试地址，
   禁止 URL 路径包含 device_key）；
2. 零自由文本外泄通道：所有事件标题/正文均由固定白名单模板与严格校验的数字/日期/原因枚举构造，
   绝不外发伴侣对话、公司名、待办原文或异常堆栈；
3. 独立文件锁（state/notify_bark.lock）覆盖「读状态 → 去重 → 发送 → 写状态」全流程，杜绝并发双发；
4. 严格校验 Bark 响应 JSON 且 code == 200 才判定成功并写入冷却状态；
5. 内置夜间静默窗口（默认 23:00–07:30），--test 跳过静默与去重但不写冷却状态。
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import review_engine as re_mod  # noqa: E402

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 固定原因枚举白名单：绝不允许将自由错误文本或业务原文拼入推送正文
QUEUE_ALERT_REASONS: dict[str, str] = {
    "asr_down": "本地转写服务暂时不可达",
    "disk_low": "Mac 剩余磁盘空间不足",
    "corrupt_chunk": "检测到损坏或无法解码的音频包",
    "worker_stalled": "后台转写队列心跳异常",
    "unknown": "后台同步队列需要检查",
}


def _bark_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    raw = ((cfg.get("notifications") or {}).get("bark") or {})
    return {
        "enabled": bool(raw.get("enabled", False)),
        "server_url": str(raw.get("server_url") or "https://api.day.app").rstrip("/"),
        "device_key": str(raw.get("device_key") or "").strip(),
        "group": str(raw.get("group") or "Molo").strip()[:24] or "Molo",
        "quiet_start_hour": int(raw.get("quiet_start_hour", 23)),
        "quiet_end_hour": int(raw.get("quiet_end_hour", 7)),
        "quiet_end_minute": int(raw.get("quiet_end_minute", 30)),
        "dedup_cooldown_sec": max(0, int(raw.get("dedup_cooldown_sec", 1800))),
        "timeout_sec": max(2, int(raw.get("timeout_sec", 10))),
        "dashboard_url": str(raw.get("dashboard_url") or "").strip(),
    }


def validate_server_url(server_url: str, device_key: str) -> str:
    """严格校验 Bark server_url：仅允许 https://（或本机 localhost/127.0.0.1），禁止携带密钥或 query。"""
    if device_key and device_key in server_url:
        raise ValueError("server_url_contains_device_key")
    try:
        parsed = urllib.parse.urlparse(server_url)
        host = (parsed.hostname or "").lower()
        netloc = parsed.netloc
    except ValueError as exc:
        raise ValueError("invalid_server_url") from exc
    if parsed.scheme == "https":
        if not host:
            raise ValueError("invalid_server_url_host")
    elif parsed.scheme == "http" and host in ("127.0.0.1", "localhost", "::1"):
        pass
    else:
        raise ValueError("insecure_server_url_scheme")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError("invalid_server_url_components")
    return f"{parsed.scheme}://{netloc}"


def is_quiet_hours(now_dt: dt.datetime, bcfg: dict[str, Any]) -> bool:
    start_m = int(bcfg["quiet_start_hour"]) * 60
    end_m = int(bcfg["quiet_end_hour"]) * 60 + int(bcfg["quiet_end_minute"])
    cur_m = now_dt.hour * 60 + now_dt.minute
    if start_m == end_m:
        return False
    if start_m > end_m:
        return cur_m >= start_m or cur_m < end_m
    return start_m <= cur_m < end_m


def _validate_date_str(date_str: str) -> str:
    if not date_str:
        return ""
    if not DATE_RE.match(date_str):
        raise ValueError("invalid_date_format")
    try:
        dt.date.fromisoformat(date_str)
    except ValueError as exc:
        raise ValueError("invalid_date_format") from exc
    return date_str


def build_desensitized_message(
    event: str,
    *,
    insights: int = 0,
    todos: int = 0,
    signals: int = 0,
    pending_min: float = 0.0,
    failed: int = 0,
    reason_code: str = "unknown",
    date_str: str = "",
) -> tuple[str, str, str]:
    """仅用白名单枚举与非负数字构造 (title, body, level)，彻底阻断原文外泄。"""
    safe_date = _validate_date_str(date_str)
    day_tag = f"（{safe_date}）" if safe_date else ""
    if event == "work_review_ready":
        return (
            f"Molo · 今日工作复盘已完成{day_tag}",
            f"沉淀 {max(0, int(insights))} 条可复用经验，提取 {max(0, int(todos))} 条明日待办，点开查看详情。",
            "active",
        )
    if event == "work_review_delayed":
        mins = max(1, int(round(pending_min)))
        return (
            f"Molo · 白天录音仍在转写中{day_tag}",
            f"电脑后台还剩约 {mins} 分钟录音待转写，完成后将自动补发今日工作复盘。",
            "passive",
        )
    if event == "life_signal":
        parts = []
        if int(signals) > 0:
            parts.append(f"{int(signals)} 条沟通参考")
        if int(todos) > 0:
            parts.append(f"{int(todos)} 条新增明日待办")
        summary = "、".join(parts) if parts else "新的晚间整理结果"
        return (
            f"Molo · 睡前复盘有值得回看的内容{day_tag}",
            f"包含 {summary}（已隐藏细节），方便时点开查看。",
            "passive",
        )
    if event == "queue_alert":
        safe_reason = QUEUE_ALERT_REASONS.get(str(reason_code or "unknown"), QUEUE_ALERT_REASONS["unknown"])
        return (
            "Molo · 后台同步需要关注",
            f"{safe_reason}（异常包 {max(0, int(failed))} 个），请检查 Mac 端状态。",
            "timeSensitive",
        )
    if event == "test":
        return (
            "Molo · Bark 推送已连通",
            "来自家里的 M1：工作复盘出炉、转写延迟或后台异常时，都会通过这里发脱敏提醒（绝不外发原话）。",
            "active",
        )
    raise ValueError(f"unsupported_event:{event}")


@contextlib.contextmanager
def _notify_lock(state_dir: Path) -> Iterator[None]:
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / "notify_bark.lock"
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _build_ssl_context() -> ssl.SSLContext:
    """构造严格校验证书的 SSLContext；兼容 macOS Python.org 未安装默认 CA 路径的场景。"""
    paths = ssl.get_default_verify_paths()
    if paths.cafile or paths.capath:
        return ssl.create_default_context()
    for candidate in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt"):
        if Path(candidate).is_file():
            return ssl.create_default_context(cafile=candidate)
    try:
        import certifi  # type: ignore[import-not-found]
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _http_post_json(url: str, payload: dict[str, Any], timeout_sec: int) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    ctx = _build_ssl_context() if url.lower().startswith("https://") else None
    with urllib.request.urlopen(req, timeout=timeout_sec, context=ctx) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError("non_object_json_response")
        return obj


def send_bark_event(
    cfg: dict[str, Any],
    state_dir: Path,
    *,
    event: str,
    dedup_key: Optional[str] = None,
    bypass_quiet: bool = False,
    dry_run: bool = False,
    now_dt: Optional[dt.datetime] = None,
    poster: Optional[Callable[[str, dict[str, Any], int], dict[str, Any]]] = None,
    **msg_kwargs: Any,
) -> dict[str, Any]:
    """按配置、白名单脱敏、静默窗口与进程锁去重规则发送 Bark 推送。"""
    tz = re_mod.tz_from_cfg(cfg)
    now = now_dt.astimezone(tz) if now_dt is not None else dt.datetime.now(tz)
    now_ts = now.timestamp()
    bcfg = _bark_cfg(cfg)

    if not bcfg["enabled"]:
        return {"ok": False, "skipped": "bark_disabled", "event": event}
    key = bcfg["device_key"]
    if not key or key.startswith("REPLACE_"):
        return {"ok": False, "skipped": "bark_key_unconfigured", "event": event}

    try:
        base_url = validate_server_url(bcfg["server_url"], key)
    except ValueError as err:
        return {"ok": False, "event": event, "error": str(err)}

    if not bypass_quiet and is_quiet_hours(now, bcfg):
        return {"ok": False, "skipped": "quiet_hours", "event": event}

    try:
        title, body, level = build_desensitized_message(event, **msg_kwargs)
    except ValueError as err:
        return {"ok": False, "event": event, "error": str(err)}

    dkey = dedup_key or f"{event}:{msg_kwargs.get('date_str') or now.date().isoformat()}"
    state_path = state_dir / "notify_state.json"

    payload: dict[str, Any] = {
        "device_key": key,
        "title": title,
        "body": body,
        "group": bcfg["group"],
        "level": level,
    }
    if bcfg["dashboard_url"]:
        dash = urllib.parse.urlparse(bcfg["dashboard_url"])
        if dash.scheme in ("http", "https", "molo") and dash.netloc and key not in bcfg["dashboard_url"]:
            target_url = bcfg["dashboard_url"]
            d_str = str(msg_kwargs.get("date_str") or "").strip()
            if dash.scheme == "molo" and d_str and not target_url.rstrip("/").endswith(d_str):
                target_url = f"{target_url.rstrip('/')}/{d_str}"
            payload["url"] = target_url

    # 短锁 #1（<5ms）：检查去重冷却并写入带所有者 token 的在途预留，绝不在持锁期间执行网络 HTTP 请求（P1-14, P2-04）
    inflight_ttl = max(30, bcfg["timeout_sec"] * 3)
    res_id = uuid.uuid4().hex[:12]
    reserved = False
    with _notify_lock(state_dir):
        state = re_mod.load_json(state_path, {"sent": {}, "inflight": {}})
        if not isinstance(state.get("sent"), dict):
            state["sent"] = {}
        if not isinstance(state.get("inflight"), dict):
            state["inflight"] = {}
        cleaned_inflight: dict[str, Any] = {}
        for k, v in state["inflight"].items():
            v_ts = float(v["ts"]) if isinstance(v, dict) and "ts" in v else float(v)
            if (now_ts - v_ts) < inflight_ttl:
                cleaned_inflight[k] = v
        state["inflight"] = cleaned_inflight

        if bcfg["dedup_cooldown_sec"] > 0 and event != "test":
            last_ts = state["sent"].get(dkey)
            if last_ts is not None and (now_ts - float(last_ts)) < bcfg["dedup_cooldown_sec"]:
                return {
                    "ok": True,
                    "skipped": "dedup_cooldown",
                    "event": event,
                    "dedup_key": dkey,
                    "remaining_sec": int(bcfg["dedup_cooldown_sec"] - (now_ts - float(last_ts))),
                }
            if dkey in state["inflight"]:
                return {
                    "ok": True,
                    "skipped": "inflight_dedup",
                    "event": event,
                    "dedup_key": dkey,
                }

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "event": event,
                "title": title,
                "body": body,
                "level": level,
                "group": bcfg["group"],
            }

        if event != "test":
            state["inflight"][dkey] = {"id": res_id, "ts": now_ts}
            re_mod.save_json(state_path, state)
            reserved = True

    push_url = f"{base_url}/push"
    send_fn = poster or _http_post_json
    err_resp: Optional[dict[str, Any]] = None
    sent_ok = False
    try:
        res = send_fn(push_url, payload, bcfg["timeout_sec"])
        # 严格校验 Bark 响应必须为 dict 且 code 为严格 int 200（拒绝 bool/float 200.0 及任意字符串防密钥反射泄露）
        code_val = res.get("code") if isinstance(res, dict) else None
        if not isinstance(res, dict) or type(code_val) is not int or code_val != 200:
            safe_code = str(code_val) if type(code_val) is int else "invalid"
            err_resp = {"ok": False, "event": event, "error": f"bark_rejected_code_{safe_code}"}
        else:
            sent_ok = True
    except urllib.error.HTTPError as exc:
        err_resp = {"ok": False, "event": event, "error": f"http_status_{exc.code}"}
    except (urllib.error.URLError, TimeoutError, OSError):
        err_resp = {"ok": False, "event": event, "error": "network_error"}
    except ValueError:
        err_resp = {"ok": False, "event": event, "error": "invalid_json_response"}
    finally:
        # 短锁 #2（<5ms）：仅按匹配 res_id 清除在途预留并在发送成功时记录冷却时间戳（P2-04）
        if reserved:
            with _notify_lock(state_dir):
                st2 = re_mod.load_json(state_path, {"sent": {}, "inflight": {}})
                if not isinstance(st2.get("sent"), dict):
                    st2["sent"] = {}
                if not isinstance(st2.get("inflight"), dict):
                    st2["inflight"] = {}
                cur_inf = st2["inflight"].get(dkey)
                owns_res = isinstance(cur_inf, dict) and cur_inf.get("id") == res_id
                if owns_res:
                    st2["inflight"].pop(dkey, None)
                # P2-04 STRICT: Only update sent[dkey] when we strictly still own the active reservation!
                if sent_ok and owns_res:
                    done_ts = now_ts if (now_dt is not None and poster is not None) else time.time()
                    prev_sent = float(st2["sent"].get(dkey) or 0.0)
                    st2["sent"][dkey] = max(prev_sent, done_ts)
                    cutoff = done_ts - 7 * 86400
                    st2["sent"] = {k: v for k, v in st2["sent"].items() if float(v) >= cutoff}
                re_mod.save_json(state_path, st2)

    if err_resp is not None:
        return err_resp

    return {
        "ok": True,
        "sent": True,
        "event": event,
        "title": title,
        "body": body,
        "level": level,
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Molo 脱敏 Bark 推送工具")
    parser.add_argument("--config", help="配置文件路径（默认 scripts/config.json）")
    parser.add_argument("--test", action="store_true", help="发送一条连通测试推送")
    parser.add_argument("--event", help="事件类型：work_review_ready / work_review_delayed / life_signal / queue_alert / test")
    parser.add_argument("--date", default="", help="日期标签 YYYY-MM-DD")
    parser.add_argument("--insights", type=int, default=0)
    parser.add_argument("--todos", type=int, default=0)
    parser.add_argument("--signals", type=int, default=0)
    parser.add_argument("--pending-min", type=float, default=0.0)
    parser.add_argument("--failed", type=int, default=0)
    parser.add_argument("--reason-code", default="unknown", choices=sorted(QUEUE_ALERT_REASONS.keys()))
    parser.add_argument("--force", action="store_true", help="无视夜间静默窗口")
    parser.add_argument("--dry-run", action="store_true", help="仅打印脱敏文案，不实际发送")
    args = parser.parse_args(argv)

    cfg_path = Path(args.config) if args.config else (HERE / "config.json")
    if not cfg_path.exists():
        cfg_path = HERE / "config.example.json"
    cfg = re_mod.load_json(cfg_path, {})
    state_dir = (cfg_path.parent / cfg["paths"]["state_dir"]).resolve()

    event = "test" if args.test else (args.event or "test")
    res = send_bark_event(
        cfg,
        state_dir,
        event=event,
        bypass_quiet=args.force or args.test,
        dry_run=args.dry_run,
        insights=args.insights,
        todos=args.todos,
        signals=args.signals,
        pending_min=args.pending_min,
        failed=args.failed,
        reason_code=args.reason_code,
        date_str=args.date,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
