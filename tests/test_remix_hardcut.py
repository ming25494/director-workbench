"""混剪统一硬切、素材卡片可展开的回归测试。"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RemixHardCutTests(unittest.TestCase):
    def test_no_xfade_in_remix_merge(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        # xfade 只应出现在注释里说明为何不用，不应有实际调用
        calls = re.findall(r"xfade\s*=", src)
        self.assertEqual(calls, [], "混剪合并不应再调用 xfade 转场")

    def test_concat_uses_continuous_timestamps(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertIn("fps=30,setpts=N/FRAME_RATE/TB", src)
        self.assertIn('"-f","concat"', src)


class MaterialCardTests(unittest.TestCase):
    def setUp(self):
        self.js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    def test_card_is_expandable_details(self):
        self.assertIn('<details class="card tpl-card cloud-asset-card"', self.js)
        self.assertIn('<summary class="cloud-card-head">', self.js)
        self.assertIn('<div class="cloud-card-body">', self.js)
        self.assertIn("cloud-card-summary-title", self.js)
        self.assertIn("cloud-card-head .cloud-card-badges input[type=checkbox]", self.css)

    def test_delete_button_visible_in_expanded_body(self):
        # 删除按钮位于 body 内，而不是只在 more-menu 里
        body_start = self.js.index('<div class="cloud-card-body">')
        body_end = self.js.index('</details>', self.js.index('</div>\n      </details>', body_start))
        body = self.js[body_start:body_end]
        self.assertIn('data-cv-del="${esc(it.id)}"', body)
        self.assertIn('class="media-frame"', body)

    def test_preview_and_title_present(self):
        self.assertIn('data-cv-card="${esc(it.id)}"', self.js)
        self.assertIn('const displayTitle =', self.js)
        self.assertIn('class="card-title-2"', self.js)


    def test_cloud_card_defaults_open(self):
        self.assertIn('<details class="card tpl-card cloud-asset-card" data-cv-card="${esc(it.id)}" open>', self.js)
        self.assertIn('收起 ∧', self.js)

    def test_remix_library_tab_renamed(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-vault="storyboard">🎬 混剪素材库', html)
        self.assertIn("['混剪素材',items.length]", self.js)


if __name__ == "__main__":
    unittest.main()
