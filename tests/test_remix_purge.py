"""停止/失败混剪批次自动删除与 24 小时未保存混剪素材自动清理回归测试。"""
import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import remix_studio

ROOT = Path(__file__).resolve().parents[1]


class FakeStore:
    def __init__(self, batches=None, clips=None, storyboard=None, cloud=None):
        self.cols = {
            "remix_batches": {b["id"]: dict(b) for b in (batches or [])},
            "remix_clips": {c["id"]: dict(c) for c in (clips or [])},
            "storyboard_pool": {s["id"]: dict(s) for s in (storyboard or [])},
            "cloud_assets": {a["id"]: dict(a) for a in (cloud or [])},
        }

    def list_items(self, collection):
        return [dict(x) for x in self.cols.get(collection, {}).values()]

    def get_item(self, collection, item_id):
        src = self.cols.get(collection, {})
        return dict(src[str(item_id)]) if str(item_id) in src else None

    def upsert_item(self, collection, item, prefix=None):
        row = dict(item)
        self.cols.setdefault(collection, {})[str(row["id"])] = row
        return dict(row)

    def delete_item(self, collection, item_id):
        src = self.cols.get(collection, {})
        return src.pop(str(item_id), None) is not None


class PurgeTests(unittest.TestCase):
    def tearDown(self):
        for bid in ("b1", "b2", "b_old", "b_fresh", "b_saved"):
            remix_studio._PURGED_BATCHES.discard(bid)
            remix_studio._BATCH_CONTROLS.pop(bid, None)

    def test_purge_removes_batch_clips_storyboard_and_record(self):
        store = FakeStore(
            batches=[{"id": "b1", "status": "failed"}],
            clips=[
                {"id": "c1", "sourceRef": "auto:b1", "mediaPath": ""},
                {"id": "c2", "sourceRef": "auto:b2", "mediaPath": ""},
            ],
            storyboard=[
                {"id": "c1", "sourceRef": "auto:b1", "mediaPath": ""},
                {"id": "manual1", "sourceRef": "job_123", "mediaPath": ""},
            ],
        )
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(remix_studio, "OUT_DIR", Path(tmp)), \
             patch.object(remix_studio, "store", store):
            res = remix_studio.purge_batch("b1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["removedClips"], 1)
        self.assertIsNone(store.get_item("remix_batches", "b1"))
        self.assertIsNone(store.get_item("remix_clips", "c1"))
        self.assertIsNone(store.get_item("storyboard_pool", "c1"))
        self.assertIsNotNone(store.get_item("remix_clips", "c2"))
        self.assertIsNotNone(store.get_item("storyboard_pool", "manual1"))

    def test_purge_empty_batch_id(self):
        res = remix_studio.purge_batch("")
        self.assertFalse(res["ok"])

    def test_batches_auto_purges_failed_and_interrupted_empty(self):
        store = FakeStore(
            batches=[
                {"id": "b1", "status": "running", "done": 0, "total": 3, "items": []},
                {"id": "b2", "status": "failed", "done": 0, "total": 3, "items": []},
            ]
        )
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(remix_studio, "OUT_DIR", Path(tmp)), \
             patch.object(remix_studio, "store", store):
            items = remix_studio.batches()
        self.assertEqual(items, [])
        self.assertIsNone(store.get_item("remix_batches", "b1"))
        self.assertIsNone(store.get_item("remix_batches", "b2"))

    def test_stop_action_triggers_purge(self):
        store = FakeStore(batches=[{"id": "b1", "status": "running"}])
        with patch.object(remix_studio, "store", store), \
             patch.object(remix_studio, "purge_batch", return_value={"ok": True}) as purge:
            res = remix_studio.set_batch_control("b1", "stop")
        purge.assert_called_once_with("b1")
        self.assertIsNone(res["item"])

    def test_pause_does_not_purge(self):
        store = FakeStore(batches=[{"id": "b1", "status": "running"}])
        with patch.object(remix_studio, "store", store), \
             patch.object(remix_studio, "purge_batch") as purge:
            remix_studio.set_batch_control("b1", "pause")
        purge.assert_not_called()

    def test_worker_end_purges_stopped_and_failed(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertEqual(src.count('if state["status"] in ("stopped", "failed"):\n        purge_batch(batch)'), 2)

    def test_cleanup_24h_removes_only_unsaved_expired_assets(self):
        old_ts = (datetime.datetime.now() - datetime.timedelta(hours=30)).isoformat(timespec="seconds")
        fresh_ts = (datetime.datetime.now() - datetime.timedelta(hours=2)).isoformat(timespec="seconds")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            # Create files for old unsaved, old saved, fresh unsaved, and auto_clips
            for bid in ("b_old", "b_saved", "b_fresh"):
                (out_dir / bid).mkdir(parents=True, exist_ok=True)
                (out_dir / bid / "v_001.mp4").write_bytes(b"video-data")
            auto_dir = out_dir / "auto_clips" / "b_old"
            auto_dir.mkdir(parents=True, exist_ok=True)
            old_clip_file = auto_dir / "clip_001.mp4"
            old_clip_file.write_bytes(b"clip-data")

            store = FakeStore(
                batches=[
                    {"id": "b_old", "status": "done", "done": 1, "total": 1, "createdAt": old_ts, "updatedAt": old_ts, "items": [{"mp4": "v_001.mp4", "addedToLocal": False}]},
                    {"id": "b_saved", "status": "done", "done": 1, "total": 1, "createdAt": old_ts, "updatedAt": old_ts, "items": [{"mp4": "v_001.mp4", "addedToLocal": True, "cloudAssetId": "cv_1"}]},
                    {"id": "b_fresh", "status": "done", "done": 1, "total": 1, "createdAt": fresh_ts, "updatedAt": fresh_ts, "items": [{"mp4": "v_001.mp4", "addedToLocal": False}]},
                ],
                clips=[
                    {"id": "auto_c1", "sourceRef": "auto:b_old", "mediaPath": str(old_clip_file), "createdAt": old_ts},
                    {"id": "saved_c1", "sourceRef": "auto:b_old", "saved": True, "mediaPath": "", "createdAt": old_ts},
                    {"id": "manual_c1", "sourceRef": "job_999", "mediaPath": "", "createdAt": old_ts},
                ],
                cloud=[
                    {"id": "cv_1", "previewUrl": "/api/remix/file/b_saved/v_001.mp4"},
                ],
            )
            with patch.object(remix_studio, "OUT_DIR", out_dir), \
                 patch.object(remix_studio, "store", store):
                res = remix_studio.cleanup_unsaved_remix_assets(max_age_hours=24)

            self.assertTrue(res["ok"])
            self.assertEqual(res["removedUnsavedOutputs"], 1)
            self.assertEqual(res["removedUnsavedClips"], 1)
            # Expired unsaved batch & file deleted
            self.assertIsNone(store.get_item("remix_batches", "b_old"))
            self.assertFalse((out_dir / "b_old" / "v_001.mp4").exists())
            self.assertFalse(old_clip_file.exists())
            # Saved batch & fresh batch & manual/saved clips preserved
            self.assertIsNotNone(store.get_item("remix_batches", "b_saved"))
            self.assertTrue((out_dir / "b_saved" / "v_001.mp4").exists())
            self.assertIsNotNone(store.get_item("remix_batches", "b_fresh"))
            self.assertTrue((out_dir / "b_fresh" / "v_001.mp4").exists())
            self.assertIsNone(store.get_item("remix_clips", "auto_c1"))
            self.assertIsNotNone(store.get_item("remix_clips", "saved_c1"))
            self.assertIsNotNone(store.get_item("remix_clips", "manual_c1"))


if __name__ == "__main__":
    unittest.main()
