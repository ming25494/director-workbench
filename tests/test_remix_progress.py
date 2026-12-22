"""混剪真实进度条（0-100）的回归测试。"""
import unittest
from unittest.mock import patch
from pathlib import Path

from backend import remix_studio

ROOT = Path(__file__).resolve().parents[1]


class FakeStore:
    def __init__(self):
        self.rows = {}

    def upsert_item(self, collection, item, prefix):
        row = dict(item)
        self.rows[str(row.get("id"))] = row
        return dict(row)

    def get_item(self, collection, item_id):
        return dict(self.rows[str(item_id)]) if str(item_id) in self.rows else None


class ProgressTests(unittest.TestCase):
    def test_set_progress_clamps_and_persists(self):
        store = FakeStore()
        state = {"id": "b1", "status": "running"}
        with patch.object(remix_studio, "store", store):
            remix_studio._set_progress(state, 150, "过界测试")
            self.assertEqual(state["progress"], 100.0)
            remix_studio._set_progress(state, -20)
            self.assertEqual(state["progress"], 0.0)
            remix_studio._set_progress(state, 42.36, "编排中")
            self.assertEqual(state["progress"], 42.4)
            self.assertEqual(state["stage"], "编排中")
        self.assertEqual(store.rows["b1"]["progress"], 42.4)

    def test_batch_initializes_progress_zero(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertIn('"total":len(combinations),"progress":0', src)
        self.assertIn('"progress":0,"done":0,"total":count', src)

    def test_directory_progress_stages(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertIn("_set_progress(state, 5, \"正在准备素材…\")", src)
        self.assertIn("_set_progress(state, 42, \"正在智能编排镜头…\")", src)
        self.assertIn("5 + ratio * 35", src)          # 切镜阶段 5-40%
        self.assertIn('55 + (state["done"] / max(1, count)) * 45', src)  # 按成功数推进合成进度

    def test_directory_clips_accepts_progress_callback(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertIn("on_progress=None,", src)
        self.assertIn("on_progress(f_idx, len(selected)", src)

    def test_final_progress_is_100_when_done(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertIn('state["progress"] = 100 if state["status"]=="done"', src)
        self.assertIn('state["progress"] = 100 if state["status"] == "done"', src)


class FrontendProgressTests(unittest.TestCase):
    def setUp(self):
        self.js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_progress_bar_uses_percentage(self):
        self.assertIn('b.progress!=null?b.progress:((b.done||0)/(b.total||1)*100)', self.js)
        self.assertIn('max="100"', self.js)
        self.assertIn('remix-progress-pct', self.js)
        self.assertIn('remix-progress-wrap', self.css)

    def test_stage_is_visible_below_bar(self):
        self.assertIn("esc(b.stage)+'</div>'", self.js)


if __name__ == "__main__":
    unittest.main()
