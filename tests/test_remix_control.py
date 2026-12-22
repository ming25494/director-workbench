"""混剪批次暂停/停止控制与按素材删除的回归测试。"""
import threading
import unittest
from unittest.mock import patch

from backend import remix_studio


class FakeStore:
    def __init__(self, data):
        self.data = {k: [dict(x) for x in v] for k, v in data.items()}

    def list_items(self, collection):
        return [dict(x) for x in self.data.get(collection, [])]

    def get_item(self, collection, item_id):
        return next((dict(x) for x in self.data.get(collection, []) if str(x.get("id")) == str(item_id)), None)

    def upsert_item(self, collection, item, prefix):
        row = dict(item)
        row.setdefault("id", f"{prefix}_new")
        items = self.data.setdefault(collection, [])
        for i, old in enumerate(items):
            if str(old.get("id")) == str(row["id"]):
                items[i] = row
                break
        else:
            items.append(row)
        return dict(row)

    def delete_item(self, collection, item_id):
        before = len(self.data.get(collection, []))
        self.data[collection] = [x for x in self.data.get(collection, []) if str(x.get("id")) != str(item_id)]
        return len(self.data[collection]) < before


def _batch_data():
    return {
        "remix_batches": [
            {
                "id": "b1", "name": "批次1", "status": "running", "done": 0, "total": 2,
                "items": [
                    {"mp4": "a.mp4", "clipMeta": [{"sourceAssetId": "s1", "bucket": "类别甲"}]},
                    {"mp4": "b.mp4", "clipMeta": [{"sourceAssetId": "s2", "bucket": "类别乙"}]},
                ],
            },
            {
                "id": "b2", "name": "批次2", "status": "running", "done": 0, "total": 1,
                "items": [
                    {"mp4": "c.mp4", "clipMeta": [{"sourceAssetId": "s1", "bucket": "类别甲"}]},
                ],
            },
        ],
        "cloud_assets": [
            {"id": "s1", "title": "素材一号"},
            {"id": "s2", "title": "素材二号"},
        ],
    }


class BatchControlTests(unittest.TestCase):
    def setUp(self):
        remix_studio._BATCH_CONTROLS.clear()
        remix_studio._ACTIVE_BATCHES.clear()
        self.store = FakeStore(_batch_data())

    def tearDown(self):
        remix_studio._BATCH_CONTROLS.clear()

    def test_pause_resume_stop_state_machine(self):
        with patch.object(remix_studio, "store", self.store):
            remix_studio.set_batch_control("b1", "pause")
            self.assertTrue(remix_studio.batch_control_state("b1")["paused"])
            self.assertEqual(self.store.get_item("remix_batches", "b1")["status"], "paused")
            self.assertEqual(self.store.get_item("remix_batches", "b1")["stage"], "已暂停")

            remix_studio.set_batch_control("b1", "resume")
            self.assertFalse(remix_studio.batch_control_state("b1")["paused"])
            self.assertEqual(self.store.get_item("remix_batches", "b1")["status"], "running")

            with patch.object(remix_studio.shutil, "rmtree"):
                remix_studio.set_batch_control("b1", "stop")
            self.assertTrue(remix_studio.batch_control_state("b1")["stopped"])
            # 停止即删除批次记录与素材
            self.assertIsNone(self.store.get_item("remix_batches", "b1"))

    def test_gate_blocks_while_paused_and_unblocks_on_resume(self):
        remix_studio._batch_control("b1")["pause"].set()
        result = {}

        def waiter():
            try:
                remix_studio._gate("b1")
                result["passed"] = True
            except remix_studio._BatchStopped:
                result["stopped"] = True

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        t.join(timeout=0.4)
        self.assertTrue(t.is_alive(), "暂停时 gate 应阻塞")
        remix_studio.set_batch_control("b1", "resume")
        t.join(timeout=1)
        self.assertFalse(t.is_alive())
        self.assertTrue(result.get("passed"))

    def test_gate_stops_waiter_on_stop(self):
        remix_studio._batch_control("b1")["pause"].set()
        result = {}

        def waiter():
            try:
                remix_studio._gate("b1")
                result["passed"] = True
            except remix_studio._BatchStopped:
                result["stopped"] = True

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        t.join(timeout=0.2)
        remix_studio.set_batch_control("b1", "stop")
        t.join(timeout=1)
        self.assertTrue(result.get("stopped"))
        self.assertFalse(result.get("passed"))

    def test_invalid_action_rejected(self):
        with self.assertRaisesRegex(ValueError, "不支持"):
            remix_studio.set_batch_control("b1", "explode")


class DeleteBySourceTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore(_batch_data())
        # 已有成片的批次视为完成态；delete_remix_outputs 不会删除仍在 running 的批次记录
        for rec in self.store.data["remix_batches"]:
            rec["status"] = "done"

    def test_source_usage_aggregates_by_asset(self):
        with patch.object(remix_studio, "store", self.store):
            res = remix_studio.source_usage()
        by_id = {x["id"]: x for x in res["sources"]}
        self.assertEqual(by_id["s1"]["count"], 2)
        self.assertEqual(by_id["s1"]["title"], "素材一号")
        self.assertEqual(by_id["s1"]["buckets"], ["类别甲"])
        self.assertEqual(by_id["s2"]["count"], 1)

    def test_delete_by_source_removes_all_matching_items_across_batches(self):
        with patch.object(remix_studio, "store", self.store), \
             patch.object(remix_studio, "_record_learning_event"):
            res = remix_studio.delete_outputs_by_source(["s1"])
        deleted = {(d["batchId"], d["mp4"]) for d in res["deleted"]}
        self.assertEqual(deleted, {("b1", "a.mp4"), ("b2", "c.mp4")})
        b1 = self.store.get_item("remix_batches", "b1")
        self.assertEqual([i["mp4"] for i in b1["items"]], ["b.mp4"])
        self.assertEqual(b1["done"], 1)
        self.assertIsNone(self.store.get_item("remix_batches", "b2"))

    def test_delete_by_source_with_unknown_id_deletes_nothing(self):
        with patch.object(remix_studio, "store", self.store), \
             patch.object(remix_studio, "_record_learning_event"):
            res = remix_studio.delete_outputs_by_source(["missing"])
        self.assertEqual(res["deleted"], [])
        self.assertEqual(len(self.store.get_item("remix_batches", "b1")["items"]), 2)

    def test_delete_by_source_requires_selection(self):
        with self.assertRaisesRegex(ValueError, "素材"):
            remix_studio.delete_outputs_by_source([])


if __name__ == "__main__":
    unittest.main()
