"""Three-output planning and failure auto-purge tests without touching live media."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import remix_studio as r
from test_remix_purge import FakeStore


class VisibilityTests(unittest.TestCase):
    def tearDown(self):
        r._PURGED_BATCHES.discard("visibility_test")
        r._BATCH_CONTROLS.pop("visibility_test", None)

    def test_three_outputs_one_type_have_three_attempts(self):
        self.assertEqual(r._hook_attempt_schedule(["demo"], 3), ["demo"] * 3)
        self.assertEqual(r._hook_attempt_schedule(["demo", "result"], 3), ["demo", "result", "demo"])
        self.assertEqual(r._hook_attempt_schedule([], 3), [])

    def test_failed_three_output_worker_auto_purges(self):
        store = FakeStore()
        with tempfile.TemporaryDirectory() as tmp, patch.object(r, "OUT_DIR", Path(tmp)), patch.object(r, "store", store), patch.object(r, "get_learning_profile", return_value={}), patch.object(r, "_directory_clips", side_effect=ValueError("测试：候选不足")):
            r._run_directory_batch("visibility_test", {"directory": tmp, "instruction": "test", "count": 3})
            rows = r.batches()
            self.assertEqual(rows, [])
            self.assertIsNone(store.get_item("remix_batches", "visibility_test"))

    def test_paused_interrupted_keeps_existing_output(self):
        item = {"id": "visibility_test", "status": "paused", "total": 3, "done": 1, "items": [{"mp4": "v_001.mp4"}]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(r, "OUT_DIR", Path(tmp)), patch.object(r, "store", FakeStore(batches=[item])), patch.object(r, "purge_batch") as purge:
            rows = r.batches()
        self.assertEqual(rows[0]["status"], "partial")
        self.assertEqual(rows[0]["items"], item["items"])
        purge.assert_not_called()
