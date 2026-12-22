import unittest
from unittest.mock import patch

from backend import auto_editor


class FakeStore:
    def __init__(self):
        self.data = {
            "generations": [
                {"id": "g1", "approvalStatus": "approved", "linkedQianchuanAssetId": "a1"},
                {"id": "g2", "approvalStatus": "approved", "linkedQianchuanAssetId": "a2"},
                {"id": "pending", "approvalStatus": "pending"},
            ],
            "cloud_assets": [
                {"id": "a1", "vault": "qianchuan", "linkedGenerationId": "g1", "qcRoi": 2.1},
                {"id": "a2", "vault": "qianchuan", "linkedGenerationId": "g2", "qcRoi": 3.2},
                {"id": "local", "vault": "local_uploads"},
            ],
            "edit_templates": [],
        }

    def get_item(self, collection, item_id):
        return next((dict(x) for x in self.data.get(collection, []) if x.get("id") == item_id), None)

    def list_items(self, collection):
        return [dict(x) for x in self.data.get(collection, [])]

    def upsert_item(self, collection, item, prefix):
        row = dict(item)
        row.setdefault("id", f"{prefix}_new")
        items = self.data.setdefault(collection, [])
        for i, old in enumerate(items):
            if old.get("id") == row["id"]:
                items[i] = row
                break
        else:
            items.append(row)
        return dict(row)


class EditFeedbackTests(unittest.TestCase):
    def test_links_approved_video_and_replaces_old_one_to_one_link(self):
        store = FakeStore()
        with patch.object(auto_editor, "store", store):
            ok, asset = auto_editor.link_qianchuan_asset("g1", "a2")
        self.assertTrue(ok)
        self.assertEqual(asset["linkedGenerationId"], "g1")
        self.assertEqual(store.get_item("generations", "g1")["linkedQianchuanAssetId"], "a2")
        self.assertNotIn("linkedGenerationId", store.get_item("cloud_assets", "a1"))
        self.assertNotIn("linkedQianchuanAssetId", store.get_item("generations", "g2"))

    def test_rejects_pending_generation_and_non_qianchuan_asset(self):
        store = FakeStore()
        with patch.object(auto_editor, "store", store):
            self.assertFalse(auto_editor.link_qianchuan_asset("pending", "a1")[0])
            self.assertFalse(auto_editor.link_qianchuan_asset("g1", "local")[0])


if __name__ == "__main__":
    unittest.main()
