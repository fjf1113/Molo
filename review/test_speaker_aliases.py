"""Synthetic fixtures only. Exercise the real speaker handlers and a temporary SQLite DB."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import molo_llm
from molo_state import MoloStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import molo_review_api as api


class SpeakerAliasTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        paths = mock.patch.object(api, "_resolve_paths_and_cfg", return_value=({}, self.root, self.root))
        paths.start()
        self.addCleanup(paths.stop)
        self.person = dict(speaker_id="p_zhou", display_name="周明", relation="colleague", persona_note="研发")

    async def post(self, **fields):
        req = mock.Mock(json=mock.AsyncMock(return_value={**self.person, **fields}))
        response = await api.handle_upsert_speaker(req)
        return response.status, json.loads(response.text)

    async def test_upgrade_legacy_and_keep_voice(self):
        conn = sqlite3.connect(self.root / "molo_state.db")
        try:
            conn.executescript("""
                CREATE TABLE speaker_personas(
                    speaker_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, relation TEXT NOT NULL,
                    persona_note TEXT NOT NULL, voice_enrolled INTEGER NOT NULL,
                    created_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL);
                INSERT INTO speaker_personas VALUES('p_zhou','周明','colleague','研发',1,123,124);
            """)
        finally:
            conn.close()
        self.assertEqual(MoloStateStore(self.root).list_speaker_personas()[0]["aliases"], [])
        status, result = await self.post(aliases=[" 周工 ", "周明", "周工", "  ", "Ｍｉｎｇ", "ming"])
        self.assertEqual(status, 200)
        saved = result["persona"]
        self.assertEqual(saved["aliases"], ["周工", "Ｍｉｎｇ"])
        self.assertEqual((saved["created_ms"], saved["voice_enrolled"]), (123, 1))
        self.assertNotIn("aliases_json", saved)
        _, old_client = await self.post(display_name="周晨")
        self.assertEqual(old_client["persona"]["aliases"], saved["aliases"])
        api._sync_upsert_speaker(dict(self.person, voice_enrolled=True))
        listed = await api.handle_list_speakers(None, [{"name": "p_zhou", "samples": 5, "seconds": 21}])
        profile = json.loads(listed.text)["personas"][0]
        self.assertEqual(profile["aliases"], saved["aliases"])
        self.assertEqual(profile["display_name"], "周晨")
        self.assertEqual(profile["voice_samples"], 5)
        self.assertEqual((await self.post(aliases=[]))[1]["persona"]["aliases"], [])

    async def test_invalid_update_is_atomic(self):
        await self.post(aliases=["周工"])
        for bad in ("周工", None, ["周工", 42], ["a\nb"], ["x" * 41], [str(i) for i in range(13)]):
            with self.subTest(bad=bad):
                status, _ = await self.post(aliases=bad, display_name="改名")
                self.assertEqual(status, 400)
        record = MoloStateStore(self.root).list_speaker_personas()[0]
        self.assertEqual((record["display_name"], record["aliases"]), ("周明", ["周工"]))

    async def test_shared_alias_and_primary_do_not_merge_people(self):
        await self.post(aliases=["小明", "周工"])
        await self.post(speaker_id="p_friend", display_name="陈明", relation="friend", aliases=["小明"])
        await self.post(speaker_id="p_other", display_name="周工", relation="client", aliases=["老周"])
        people = MoloStateStore(self.root).list_speaker_personas()
        self.assertEqual(len(people), 3)
        context = molo_llm.format_user_context_prefix([], people)
        self.assertIn("小明（重名）", context)
        self.assertIn("周工（重名）", context)
        self.assertIn("同音", context)
        self.assertIn("保留原称呼", context)
        self.assertEqual(molo_llm._format_utt_line(
            {"who": "p_zhou", "who_name": "周明", "text": "小明说周工到了", "source_key": "x"}
        ), "[|key=x|周明] 小明说周工到了")
        api._sync_delete_speaker("p_friend")
        remaining = MoloStateStore(self.root).list_speaker_personas()
        self.assertEqual(len(remaining), 2)
        self.assertNotIn("小明（重名）", molo_llm.format_user_context_prefix([], remaining))

    def test_same_name_labels_survive_batch_review(self):
        people = [self.person, dict(self.person, speaker_id="p_client", relation="client")]
        labels = molo_llm.speaker_labels(people)
        self.assertEqual(labels, molo_llm.speaker_labels(people[::-1]))
        self.assertEqual(len(set(labels.values())), 2)
        quotes = [dict(who=name, source_key=sid, quote="请问明哥来了没有？") for sid, name in labels.items()]
        compact = molo_llm._compact_map_output({"key_quotes": quotes}, 3200)
        self.assertEqual([q["who"] for q in compact["key_quotes"]], list(labels.values()))
        for name in labels.values():
            self.assertIn(name, molo_llm.format_user_context_prefix([], people))
