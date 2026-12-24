#!/usr/bin/env python3
"""macOS 专用 BLE 裸板测试脚本：先读加密特征触发系统配对，再录 25 秒传给本地 yuyin 并打印转写。"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

YUYIN_TOOLS = Path.home() / "Projects" / "yuyin" / "tools"
sys.path.insert(0, str(YUYIN_TOOLS))

import phone_sim as ps  # noqa: E402
from bleak import BleakClient, BleakScanner  # noqa: E402

AUDIO = "19b10001-e8f2-537e-4f6c-d104768a1214"
SERVICE = "19b10000-e8f2-537e-4f6c-d104768a1214"


async def run_ble_encrypted(seconds: int) -> None:
    print("正在扫描附近的 Molo / Yuyin 主板…")
    found = await BleakScanner.discover(timeout=8, return_adv=True)
    dev = next(
        (
            d
            for d, adv in found.values()
            if SERVICE in [u.lower() for u in (adv.service_uuids or [])]
            or (d.name or "").startswith("Yuyin")
            or (d.name or "") in ("Friend", "Omi")
        ),
        None,
    )
    if not dev:
        sys.exit("没找到主板（请确认 USB-C 已插稳、且没有被手机或其他程序连着）")

    frames, cur, last_id, t_first, sent, lost = [], bytearray(), None, None, 0, 0

    def flush() -> None:
        nonlocal cur
        if cur:
            frames.append(bytes(cur))
            cur = bytearray()

    def on_notify(_c, data: bytearray) -> None:
        nonlocal last_id, t_first, lost
        if len(data) <= 3:
            return
        pid, frag = data[0] | (data[1] << 8), data[2]
        t_first = t_first or time.time()
        if last_id is not None:
            gap = (pid - last_id - 1) & 0xFFFF
            if 0 < gap < 50:
                flush()
                frames.extend([b""] * gap)
                lost += gap
        last_id = pid
        if frag == 0:
            flush()
        cur.extend(data[3:])
        if frag == 0 and len(data) < 180:
            flush()

    print(f"找到 {dev.name}，正在连接并触发加密配对（若屏幕弹出蓝牙配对窗，请点「连接/配对」）…")
    async with BleakClient(dev, timeout=30.0) as client:
        # 先读一次带 BT_GATT_PERM_READ_ENCRYPT 的 AUDIO 特征，触发 macOS Just-Works 加密配对
        for attempt in range(1, 4):
            try:
                await client.read_gatt_char(AUDIO)
                break
            except Exception as err:  # noqa: BLE001
                if attempt == 3:
                    raise
                print(f"  等待蓝牙加密配对完成（第 {attempt} 次重试）：{err}")
                await asyncio.sleep(2.0)

        await client.start_notify(AUDIO, on_notify)
        print(f"✓ 加密配对成功！开始录 {seconds} 秒，每 10 秒传一包——现在请对着主板麦克风说话！")
        t_end, start_ms = time.time() + seconds, None
        while time.time() < t_end or len(frames) >= ps.CHUNK_FRAMES:
            await asyncio.sleep(0.2)
            if t_first and start_ms is None:
                start_ms = int(t_first * 1000)
            if len(frames) >= ps.CHUNK_FRAMES:
                part, frames[:] = frames[: ps.CHUNK_FRAMES], frames[ps.CHUNK_FRAMES :]
                r = await asyncio.to_thread(
                    ps.call,
                    f"/v1/chunks?device=sim-ble&start_ms={start_ms + sent * 10}&final=0",
                    ps.pack(part),
                )
                sent += len(part)
                print(f"  已传 {sent / 100:.0f} 秒，丢 {lost} 帧 → {r}")
        if frames and start_ms is not None:
            r = await asyncio.to_thread(
                ps.call,
                f"/v1/chunks?device=sim-ble&start_ms={start_ms + sent * 10}&final=1",
                ps.pack(frames),
            )
            sent += len(frames)
            print(f"  收尾已传共 {sent / 100:.1f} 秒 → {r}")

    print("\n等待 M1 本地转写几秒，马上拉取识别结果…")
    await asyncio.sleep(3.0)
    ps.show_day()


def main() -> None:
    ap = argparse.ArgumentParser(description="macOS 加密 BLE 裸板测试")
    ap.add_argument("--seconds", type=int, default=25)
    args = ap.parse_args()
    asyncio.run(run_ble_encrypted(args.seconds))


if __name__ == "__main__":
    main()
