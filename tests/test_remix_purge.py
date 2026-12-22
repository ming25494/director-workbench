"""停止/失败混剪批次自动清理素材的回归测试。"""
import unittest
from unittest.mock import patch
from pathlib import Path

from backend import remix_studio

ROOT = Path(__file__).resolve().parents[1]


class FakeStore:
    def __init__(self, batches=None, clips=None):
        self.batches = {b["id"]: dict(b) for b in (batches or [])}
        self.clips = {c["id"]: dict(c) for c in (clips or [])}

    def list_items(self, collection):
        return [dict(x) for x in (self.batches if collection == "remix_batches" else self.clips).values()]

    def get_item(self, collection, item_id):
        src = self.batches if collection == "remix_batches" else self.clips
        return dict(src[str(item_id)]) if str(item_id) in src else None

    def upsert_item(self, collection, item, prefix=None):
        row = dict(item)
        (self.batches if collection == "remix_batches" else self.clips)[str(row["id"])] = row
        return dict(row)

    def delete_item(self, collection, item_id):
        src = self.batches if collection == "remix_batches" else self.clips
        return src.pop(str(item_id), None) is not None


class PurgeTests(unittest.TestCase):
    def test_purge_removes_batch_clips_and_record(self):
        store = FakeStore(
            batches=[{"id": "b1", "status": "failed"}],
            clips=[
                {"id": "c1", "sourceRef": "auto:b1", "mediaPath": ""},
                {"id": "c2", "sourceRef": "auto:b2", "mediaPath": ""},
            ],
        )
        with patch.object(remix_studio, "store", store), \
             patch.object(remix_studio.shutil, "rmtree"):
            res = remix_studio.purge_batch("b1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["removedClips"], 1)
        self.assertIsNone(store.get_item("remix_batches", "b1"))
        self.assertIsNone(store.get_item("remix_clips", "c1"))
        self.assertIsNotNone(store.get_item("remix_clips", "c2"))

    def test_purge_empty_batch_id(self):
        res = remix_studio.purge_batch("")
        self.assertFalse(res["ok"])

    def test_batches_auto_purges_interrupted(self):
        store = FakeStore(batches=[{"id": "b1", "status": "running", "done": 0, "total": 3, "items": []}])
        with patch.object(remix_studio, "store", store), \
             patch.object(remix_studio, "purge_batch", wraps=remix_studio.purge_batch) as purge:
            items = remix_studio.batches()
        self.assertFalse(any(x["id"] == "b1" for x in items))
        purge.assert_called_once_with("b1")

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

    def test_worker_end_calls_purge_on_stopped_failed(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        # 两处 worker 收尾（_run_batch / _run_directory_batch）都应在 stopped/failed 时 purge
        self.assertEqual(src.count('if state["status"] in ("stopped","failed"):\n        purge_batch(batch)'), 2)


if __name__ == "__main__":
    unittest.main()
