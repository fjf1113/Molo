#!/usr/bin/env python3
"""声纹识别阈值、全量对话浏览、人工纠错保护与声纹重置测试。"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = REPO_ROOT / "server"
ASR_DIR = REPO_ROOT / "asr"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))


def _load_asr_module():
    spec = importlib.util.spec_from_file_location("molo_asr_server_test", str(ASR_DIR / "server.py"))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestAsrSpeakerThresholds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asr = _load_asr_module()

    def setUp(self):
        self._orig_known = dict(self.asr.KNOWN)
        self.asr.KNOWN.clear()

    def tearDown(self):
        self.asr.KNOWN.clear()
        self.asr.KNOWN.update(self._orig_known)

    @staticmethod
    def _unit(v):
        arr = np.asarray(v, dtype=np.float32)
        return arr / np.linalg.norm(arr)

    def test_dual_threshold_me_vs_third_party(self):
        # 构造两个正交基向量：e0 给 me，e1 给 spk_alpha
        e0 = self._unit([1.0, 0.0, 0.0])
        e1 = self._unit([0.0, 1.0, 0.0])
        self.asr.KNOWN["me"] = {"vec": e0, "samples": 3, "seconds": 90.0, "updated": 1}
        self.asr.KNOWN["spk_alpha"] = {"vec": e1, "samples": 2, "seconds": 24.0, "updated": 1}

        # 与 me 余弦相似度 0.42 (>= 0.40) -> 识别为 me
        v_me = self._unit([0.42, 0.0, np.sqrt(1.0 - 0.42**2)])
        name, score = self.asr.who(v_me, dur_s=1.2)
        self.assertEqual(name, "me")
        self.assertAlmostEqual(score, 0.42, places=2)

        # 与 spk_alpha 余弦相似度 0.41 (昨天路人聊自行车的分数，< 0.48) -> 拒识为 None
        v_passerby = self._unit([0.0, 0.41, np.sqrt(1.0 - 0.41**2)])
        name, score = self.asr.who(v_passerby, dur_s=4.0)
        self.assertIsNone(name)
        self.assertAlmostEqual(score, 0.41, places=2)

        # 与 spk_alpha 余弦相似度 0.52 (>= 0.48) 且时长 2.5s (>= 1.5s) -> 识别为 spk_alpha
        v_alpha = self._unit([0.0, 0.52, np.sqrt(1.0 - 0.52**2)])
        name, score = self.asr.who(v_alpha, dur_s=2.5)
        self.assertEqual(name, "spk_alpha")
        self.assertAlmostEqual(score, 0.52, places=2)

        # 与 spk_alpha 相似度 0.55 但时长仅 1.1s (< 1.5s) -> 拒识为 None
        name, _ = self.asr.who(v_alpha, dur_s=1.1)
        self.assertIsNone(name)

    def test_third_party_margin_guard(self):
        e0 = self._unit([1.0, 0.0, 0.0])
        e1 = self._unit([0.0, 1.0, 0.0])
        self.asr.KNOWN["spk_a"] = {"vec": e0, "samples": 1, "seconds": 10.0, "updated": 1}
        self.asr.KNOWN["spk_b"] = {"vec": e1, "samples": 1, "seconds": 10.0, "updated": 1}

        # Top1=0.51, Top2=0.49, 差值 0.02 < 0.04 且 < 0.60 -> 拒识
        v_ambig = self._unit([0.51, 0.49, np.sqrt(max(0.0, 1.0 - 0.51**2 - 0.49**2))])
        name, score = self.asr.who(v_ambig, dur_s=3.0)
        self.assertIsNone(name)
        self.assertAlmostEqual(score, 0.51, places=2)

        # Top1=0.54, Top2=0.48, 差值 0.06 >= 0.04 -> 识别为 spk_a
        v_clear = self._unit([0.54, 0.48, np.sqrt(max(0.0, 1.0 - 0.54**2 - 0.48**2))])
        name, _ = self.asr.who(v_clear, dur_s=3.0)
        self.assertEqual(name, "spk_a")

        # only="spk_b" 单人比对不受 margin 限制
        name, _ = self.asr.who(v_ambig, only="spk_b", dur_s=1.1)
        self.assertEqual(name, "spk_b")


class _FakeReq:
    def __init__(self, body=None, query=None, app=None, principal_role="admin"):
        self._body = body
        self.query = query or {}
        self.app = app or {}
        self.can_read_body = body is not None
        self._meta = {"principal_role": principal_role}

    def get(self, k, default=None):
        return self._meta.get(k, default)

    async def json(self):
        return self._body


class _FakeResp:
    def __init__(self, status=200, payload=None, text_body="ok"):
        self.status = status
        self._payload = payload or {}
        self._text = text_body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        return self._payload

    async def text(self):
        return self._text


class TestServerSpeakerFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        os.environ["MOLO_DATA"] = cls._tmpdir.name
        import molo_server

        cls.srv = molo_server

    @classmethod
    def tearDownClass(cls):
        cls._tmpdir.cleanup()

    def setUp(self):
        # 每次测试使用干净内存库
        conn = sqlite3.connect(":memory:")
        conn.executescript(
            """
            create table utt(
                id integer primary key, device text, start_ms integer, end_ms integer,
                text text, lang text, engine text, flags text, agree real, alt text,
                emotion text, event text, spk integer, who text, score real, pass integer,
                conf real, alt2 text, lvl real, snr real, hf real, lf real, ver text
            );
            create table checks(
                device text, start_ms integer, end_ms integer, orig text,
                verdict text, fixed text, fixed_who text, pick text,
                created_ms integer, updated_ms integer,
                primary key(device, start_ms)
            );
            create table variants(
                device text, start_ms integer, end_ms integer, method text,
                text text, ms integer, created_ms integer
            );
            """
        )
        self._orig_db = self.srv.db
        self.srv.db = conn
        self.srv.STATE["me"] = True
        self.srv.STATE["relabel"] = None

        rows = [
            (1, "dev1", 1000, 3500, "这是一句普通路人甲的话", "zh", "qwen", "", 1.0, None, None, None, 0, "other", 0.21, 1, 0.85, None, -30, 20, -40, -35, "v1"),
            (2, "dev1", 5000, 9500, "路人讨论自行车价格被误认成张总", "zh", "qwen", "", 1.0, None, None, None, 0, "spk_alpha", 0.405, 1, 0.81, None, -30, 20, -40, -35, "v2"),
            (3, "dev1", 11000, 17000, "张总在会议室里清晰连续讲了六秒钟方案", "zh", "qwen", "", 1.0, None, None, None, 0, "spk_alpha", 0.72, 1, 0.90, None, -28, 22, -38, -32, "v3"),
            (4, "dev1", 20000, 22000, "我自己的回答", "zh", "qwen", "", 1.0, None, None, None, 0, "me", 0.65, 1, 0.92, None, -25, 25, -35, -30, "v4"),
            (5, "dev1", 25000, 26500, "嗯", "zh", "qwen", "", 1.0, None, None, None, 0, "me", 0.50, 1, 0.90, None, -25, 25, -35, -30, "v5"),
        ]
        conn.executemany("insert into utt values(" + ",".join("?" * 23) + ")", rows)
        conn.commit()

    def tearDown(self):
        self.srv.db.close()
        self.srv.db = self._orig_db

    def test_block_samples_modes_and_filters(self):
        # all 模式 + 按时长倒序 + >=3s
        items, meta = self.srv.block_samples(0, 30000, mode="all", min_dur_ms=3000, sort="dur", limit=10, offset=0)
        self.assertEqual([x["id"] for x in items], [3, 2])
        self.assertEqual(items[0]["device"], "dev1")
        self.assertAlmostEqual(items[0]["score"], 0.72, places=2)
        self.assertEqual(meta["total_matched"], 2)
        self.assertFalse(meta["has_more"])

        # low_score 筛选只命中 <0.48 的第三方（id=2）
        low_items, low_meta = self.srv.block_samples(0, 30000, mode="all", min_dur_ms=1200, who_filter="low_score")
        self.assertEqual([x["id"] for x in low_items], [2])
        self.assertEqual(low_meta["total_matched"], 1)

        # 分页校验
        p1, m1 = self.srv.block_samples(0, 30000, mode="all", min_dur_ms=1200, limit=2, offset=0)
        self.assertEqual(len(p1), 2)
        self.assertTrue(m1["has_more"])
        p2, m2 = self.srv.block_samples(0, 30000, mode="all", min_dur_ms=1200, limit=2, offset=2)
        self.assertEqual(len(p2), 2)
        self.assertFalse(m2["has_more"])

    def test_post_check_updates_utt_who_and_relabel_respects_manual_fix(self):
        # 1. 手动把 id=2 标为路人 other
        resp = asyncio.run(self.srv.post_check(_FakeReq(body={"id": 2, "fixed_who": "other"})))
        self.assertEqual(resp.status, 200)
        who, score, ver = self.srv.db.execute("select who, score, ver from utt where id=2").fetchone()
        self.assertEqual(who, "other")
        self.assertIsNone(score)
        self.assertNotEqual(ver, "v2")

        # 2. 手动把 id=1 指定为具体人物 spk_alpha
        resp2 = asyncio.run(self.srv.post_check(_FakeReq(body={"id": 1, "fixed_who": "spk_alpha"})))
        self.assertEqual(resp2.status, 200)
        who1, _, _ = self.srv.db.execute("select who, score, ver from utt where id=1").fetchone()
        self.assertEqual(who1, "spk_alpha")

        # 3. 非法 fixed_who 被拒绝
        bad = asyncio.run(self.srv.post_check(_FakeReq(body={"id": 1, "fixed_who": "bad speaker!"})))
        self.assertEqual(bad.status, 400)

        # 4. 模拟 relabel：ASR 对所有句子都返回 me(0.88)，但手动锁定的 id=1 和 id=2 绝不能被覆盖！
        class _FakeHTTP:
            def get(self, url, **kw):
                return _FakeResp(200, {"speakers": [{"name": "me"}]})

            def post(self, url, **kw):
                return _FakeResp(200, {"speaker": "me", "score": 0.88})

        fake_pcm = np.ones(16000 * 2, dtype=np.int16)
        with mock.patch.object(self.srv, "clip", return_value=fake_pcm):
            asyncio.run(self.srv.relabel({"http": _FakeHTTP()}, 0, 30000))

        # id=1 保持人工指定的 spk_alpha，id=2 保持人工指定的 other
        self.assertEqual(self.srv.db.execute("select who from utt where id=1").fetchone()[0], "spk_alpha")
        self.assertEqual(self.srv.db.execute("select who from utt where id=2").fetchone()[0], "other")
        # id=3 未人工锁定，被 ASR 重标为 me 且 ver 更新
        who3, score3, ver3 = self.srv.db.execute("select who, score, ver from utt where id=3").fetchone()
        self.assertEqual(who3, "me")
        self.assertAlmostEqual(score3, 0.88, places=2)
        self.assertNotEqual(ver3, "v3")
        # id=4 原来就是 me，仅分数变化为 0.88，ver 保持 v4 不变（避免无谓触发复盘）
        who4, score4, ver4 = self.srv.db.execute("select who, score, ver from utt where id=4").fetchone()
        self.assertEqual(who4, "me")
        self.assertAlmostEqual(score4, 0.88, places=2)
        self.assertEqual(ver4, "v4")

    def test_voice_audio_validation(self):
        with self.assertRaises(ValueError):
            self.srv.voice_audio({"start_ms": 5000, "end_ms": 5000})
        with self.assertRaises(ValueError):
            self.srv.voice_audio({"start_ms": 0, "end_ms": 130_000})
        with self.assertRaises(ValueError):
            self.srv.voice_audio({"ids": list(range(1, 105))})
        with self.assertRaises(ValueError):
            self.srv.voice_audio({"ids": [10**20]})
        # 缺失 ID 拒绝静默忽略
        with self.assertRaises(self.srv._ConflictError):
            self.srv.voice_audio({"ids": [2, 9999]})
        # ver 过期或空 ver 均拒绝录入
        with self.assertRaises(self.srv._ConflictError):
            self.srv.voice_audio({"items": [{"id": 2, "ver": "wrong_ver"}]})
        with self.assertRaises(self.srv._ConflictError):
            self.srv.voice_audio({"items": [{"id": 2, "ver": ""}]})
        # 布尔/浮点 ID 拒绝
        with self.assertRaises(ValueError):
            self.srv.voice_audio({"ids": [True]})
        with self.assertRaises(ValueError):
            self.srv.voice_audio({"ids": [2.9]})

    def test_clip_utt_sample_exact_and_ver_guard(self):
        # 构造一段长度 3.0s 的唯一标识 PCM，验证 clip_utt 按与 get_audio 一致的采样点精准切片
        full = np.arange(16000 * 3, dtype=np.int16)
        with mock.patch.object(self.srv, "clip", return_value=full):
            sliced = self.srv.voice_audio({"clip_utt": {"id": 2, "ver": "v2", "start_s": 0.5, "end_s": 2.5}})
        self.assertEqual(len(sliced), 16000 * 2)
        self.assertTrue(np.array_equal(sliced, full[8000:40000]))
        # ver 不匹配 -> _ConflictError (409)
        with self.assertRaises(self.srv._ConflictError):
            self.srv.voice_audio({"clip_utt": {"id": 2, "ver": "stale_ver", "start_s": 0.5, "end_s": 2.5}})

    def test_tidy_preserves_manual_fixed_who_boundary(self):
        # 三句相隔 <=1200ms：A、B(手动改为A)、A。若没有边界保护，第二句会被合并进第一句，失去 checks 关联！
        self.srv.db.execute("delete from utt")
        self.srv.db.execute("delete from checks")
        self.srv.db.executemany(
            "insert into utt values(" + ",".join("?" * 23) + ")",
            [
                (10, "dev1", 10000, 12000, "第一句方案", "zh", "qwen", "", 0.95, None, None, None, 0, "spk_a", 0.7, 1, 0.9, None, -30, 20, -40, -35, "va"),
                (11, "dev1", 12500, 14500, "第二句人工改归属", "zh", "qwen", "", 0.95, None, None, None, 0, "spk_b", 0.4, 1, 0.9, None, -30, 20, -40, -35, "vb"),
                (12, "dev1", 15000, 17000, "第三句方案", "zh", "qwen", "", 0.95, None, None, None, 0, "spk_a", 0.7, 1, 0.9, None, -30, 20, -40, -35, "vc"),
            ],
        )
        self.srv.db.execute("insert into checks values('dev1', 12500, 14500, 'orig', '', '', 'spk_a', '', 1, 1)")
        self.srv.db.commit()
        cols = "id,start_ms,end_ms,text,lang,engine,flags,agree,alt,emotion,event,spk,who,score,conf,alt2,ver"
        rows = [dict(zip(cols.split(","), r)) for r in self.srv.db.execute(f"select {cols} from utt order by start_ms").fetchall()]
        out = asyncio.run(self.srv._tidy_in_memory({"http": None}, "dev1", rows))
        self.assertEqual([r["start_ms"] for r in out], [10000, 12500, 15000])
        self.assertEqual(out[1]["who"], "spk_a")
        self.assertIsNone(out[1]["score"])

    def test_relabel_aborts_on_voiceprint_epoch_change_and_tracks_failures(self):
        # 1. ASR 请求进行中发生声纹清空 -> epoch 递增 -> 旧结果绝不写回
        srv = self.srv
        class _RacyHTTP:
            def get(self, url, **kw):
                return _FakeResp(200, {"speakers": [{"name": "me"}], "match_other": 0.48})
            def post(self, url, **kw):
                srv._bump_voiceprint_epoch()
                return _FakeResp(200, {"speaker": "spk_deleted", "score": 0.90})

        fake_pcm = np.ones(16000 * 2, dtype=np.int16)
        with mock.patch.object(self.srv, "clip", return_value=fake_pcm):
            asyncio.run(self.srv.relabel({"http": _RacyHTTP()}, 0, 30000))
        self.assertEqual(self.srv.db.execute("select count(*) from utt where who='spk_deleted'").fetchone()[0], 0)
        self.assertEqual(self.srv.STATE["relabel"]["last_error"], "superseded_by_voiceprint_change")

        # 2. ASR 全部返回 503 -> 计入 failed，不计为 scanned
        class _FailHTTP:
            def get(self, url, **kw):
                return _FakeResp(200, {"speakers": [{"name": "me"}]})
            def post(self, url, **kw):
                return _FakeResp(503, {})

        with mock.patch.object(self.srv, "clip", return_value=fake_pcm):
            asyncio.run(self.srv.relabel({"http": _FailHTTP()}, 0, 30000))
        self.assertGreater(self.srv.STATE["relabel"]["failed"], 0)
        self.assertEqual(self.srv.STATE["relabel"]["scanned"], 0)

    def test_reset_voice_auth_reserved_and_sync_failure(self):
        # capture 角色禁止清空 me 声纹（与 DELETE /v1/voice 一致）
        resp_forbid = asyncio.run(self.srv.post_molo_speaker_reset_voice(_FakeReq(body={"speaker_id": "me"}, principal_role="capture")))
        self.assertEqual(resp_forbid.status, 403)
        # 禁止对保留系统身份 other 操作
        resp_reserved = asyncio.run(self.srv.post_molo_speaker_reset_voice(_FakeReq(body={"speaker_id": "other"}, principal_role="admin")))
        self.assertEqual(resp_reserved.status, 400)
        # 状态库同步返回 503 时必须透传错误，不能返回虚假 200
        class _OkHTTP:
            def delete(self, url, **kw):
                return _FakeResp(200, {"ok": True})
        async def _run_503():
            with mock.patch("molo_review_api._run_bounded", new=mock.AsyncMock(return_value=(503, {"error": "busy"}))):
                return await self.srv.post_molo_speaker_reset_voice(_FakeReq(body={"speaker_id": "spk_alpha"}, app={"http": _OkHTTP(), "tasks": set()}, principal_role="admin"))
        resp_503 = asyncio.run(_run_503())
        self.assertEqual(resp_503.status, 503)

    def test_reset_voice_preserves_manual_locks(self):
        # 把 id=3 人工锁定为 spk_alpha；id=2 未锁定
        self.srv.db.execute(
            "insert into checks values('dev1', 11000, 17000, 'orig', '', '', 'spk_alpha', '', 1, 1)"
        )
        self.srv.db.commit()

        class _FakeHTTP:
            def delete(self, url, **kw):
                return _FakeResp(200, {"ok": True})

            def get(self, url, **kw):
                return _FakeResp(200, {"speakers": [{"name": "me"}]})

            def post(self, url, **kw):
                return _FakeResp(200, {"speaker": None, "score": 0.2})

        async def _run():
            tasks = set()
            app = {"http": _FakeHTTP(), "tasks": tasks}
            with mock.patch("molo_review_api._run_bounded", new=mock.AsyncMock(return_value=(200, {"ok": True}))):
                with mock.patch.object(self.srv, "relabel", new=mock.AsyncMock(return_value=None)):
                    resp = await self.srv.post_molo_speaker_reset_voice(_FakeReq(body={"speaker_id": "spk_alpha"}, app=app))
                    for t in list(tasks):
                        await t
                    return resp

        resp = asyncio.run(_run())
        self.assertEqual(resp.status, 200)
        body = json.loads(resp.text)
        self.assertEqual(body["cleared_rows"], 1)
        # 未锁定的 id=2 被清成 other，人工锁定的 id=3 保留 spk_alpha
        self.assertEqual(self.srv.db.execute("select who from utt where id=2").fetchone()[0], "other")
        self.assertEqual(self.srv.db.execute("select who from utt where id=3").fetchone()[0], "spk_alpha")


if __name__ == "__main__":
    unittest.main()
