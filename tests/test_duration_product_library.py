import inspect
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import post_studio, remix_studio

class DurationAndLibraryTests(unittest.TestCase):
    def test_ten_second_tolerance(self):
        self.assertTrue(remix_studio._duration_within_tolerance(15, 25, 10))
        self.assertTrue(remix_studio._duration_within_tolerance(35, 25, 10))
        self.assertFalse(remix_studio._duration_within_tolerance(35.01, 25, 10))
        with self.assertRaises(ValueError): post_studio._validate_target_duration(40.01, 30, 10)

    def test_auto_cuts_are_not_saved_as_user_selected_library_items(self):
        self.assertNotIn('store.upsert_item("remix_clips"', inspect.getsource(remix_studio._directory_clips))

    def test_post_save_is_idempotent_and_keeps_product_binding(self):
        row={"id":"g1","kind":"video","url":"/api/post/file/e1/final.mp4","duration":12,"productId":"p1"}
        rows={"generations":{"g1":row},"remix_clips":{}}
        class Store:
            def get_item(self,c,i): return rows.get(c,{}).get(i)
            def upsert_item(self,c,item,prefix=None):
                saved=dict(item); rows.setdefault(c,{})[saved['id']]=saved; return saved
        with __import__('tempfile').TemporaryDirectory() as temp:
            root=Path(temp)/'post_edits'; path=root/'e1'/'final.mp4'; path.parent.mkdir(parents=True); path.write_bytes(b'x')
            with patch.object(post_studio,'OUT_DIR',root), patch.object(post_studio,'store',Store()), patch.object(post_studio,'_probe',return_value=12):
                a=post_studio.save_to_remix_library('g1'); b=post_studio.save_to_remix_library('g1')
        self.assertEqual(a['id'],b['id']); self.assertEqual(a['productId'],'p1')

    def test_frontend_controls_and_product_filter_exist(self):
        root=Path(__file__).resolve().parents[1]; html=(root/'web/index.html').read_text(); js=(root/'web/app.js').read_text()
        self.assertIn('id="remixAutoDurationCustom"',html); self.assertIn('id="creativeProductFilter"',html)
        self.assertIn("data-save-post-remix",js); self.assertIn("String(c.productId || '') === productId",js)

if __name__ == "__main__": unittest.main()
