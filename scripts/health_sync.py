"""Local control for an already running Molo server. No tokens in argv or output."""

import argparse
import datetime
import http.client
import json
import os
from pathlib import Path


def command(action):
    home = Path(os.environ.get("MOLO_HOME", "~/.molo")).expanduser()
    data = Path(os.environ.get("MOLO_DATA", home / "data")).expanduser()
    token = (data / "token").read_text().strip()
    conn = http.client.HTTPConnection("127.0.0.1", int(os.environ.get("MOLO_PORT", "4450")), timeout=45)
    try:
        body = (
            None if action == "status" else json.dumps({"scan": True} if action == "scan" else {"mode": action})
        )
        conn.request(
            "POST" if body else "GET",
            "/v1/molo/health_sync",
            body,
            {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(f"Molo HTTP {response.status}，请确认本机服务已升级到 1.3.0。")
        return json.loads(response.read())
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="查看健康同步或切换 Mac 接收方式")
    parser.add_argument(
        "action", choices=["status", "scan", "icloud", "shortcut", "off"], nargs="?", default="status"
    )
    try:
        result = command(parser.parse_args().action)
    except (OSError, http.client.HTTPException, ValueError):
        raise SystemExit("无法确认状态，请检查本机 Molo 服务并重新查询。")
    print("接收方式", result["mode"], "已读文件", result["files"], "失败", result["failed"])
    for key, name in [("last_scan", "上次检查"), ("last_import", "JSON 入库"), ("last_shortcut", "上次直传")]:
        if result.get(key):
            print(name, datetime.datetime.fromtimestamp(result[key] / 1000).isoformat(timespec="seconds"))
    if result["mode"] == "icloud":
        if result["has_more"]:
            print("还有数据待导出")
        if result["issue"]:
            raise SystemExit("待处理 " + result["issue"])
