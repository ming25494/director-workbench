"""电商生图：白底图必传、细节图可选、张数与尺寸、参考图注入测试。"""
import json
import unittest
from unittest.mock import patch

from backend import ecom_visual as ev


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPG = b"\xff\xd8\xff" + b"0" * 64
WEBP = b"RIFF" + b"0" * 4 + b"WEBP" + b"0" * 64


class EcomVisualTests(unittest.TestCase):
    def test_upload_accepts_png_jpg_webp_and_rejects_other(self):
        with patch.object(ev, "GENERATED_IMAGES_DIR", __import__("pathlib").Path("/tmp")) as _:
            pass
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(ev, "GENERATED_IMAGES_DIR", Path(tmp)):
                for data, ext in ((PNG, ".png"), (JPG, ".jpg"), (WEBP, ".webp")):
                    info = ev.upload_ecom_image(data, "product" + ext, "white")
                    self.assertTrue(info["url"].startswith("/api/studio/generated/ecom_white_"))
                    self.assertTrue(info["url"].endswith(ext))
                    self.assertEqual(info["role"], "white")
                    self.assertTrue((Path(tmp) / info["url"].rsplit("/", 1)[-1]).is_file())
                with self.assertRaises(ValueError):
                    ev.upload_ecom_image(b"GIF89a...", "a.gif", "white")
                with self.assertRaises(ValueError):
                    ev.upload_ecom_image(PNG * 400000, "big.png", "detail")

    def test_plan_requires_white_image(self):
        with patch.object(ev, "resolve_ai_config", return_value=("https://api.example", "KEY", "gpt", "openai")):
            ok, msg = ev.plan_ecom_visual({"productName": "太力锁鲜袋"})
        self.assertFalse(ok)
        self.assertIn("白底图", msg)

    def test_plan_respects_gen_type_counts_and_size(self):
        ai_reply = json.dumps({
            "optimizedProduct": {"name": "太力锁鲜袋", "positioning": "锁鲜", "coreSellingPoints": ["不串味"], "complianceNote": "无极限词"},
            "mainImages": [{"index": i, "role": f"主图{i}", "headline": "H", "subline": "S", "visualPrompt": "P"} for i in range(1, 4)],
            "detailSections": [{"index": i, "sectionTitle": f"屏{i}", "copy": "C", "visualPrompt": "P"} for i in range(1, 3)],
        }, ensure_ascii=False)
        saved = {}
        def fake_upsert(kind, item, prefix="evp"):
            saved.update(item)
            return item
        with patch.object(ev, "resolve_ai_config", return_value=("https://api.example", "KEY", "gpt", "openai")), \
             patch.object(ev, "call_llm", return_value=(True, ai_reply, {})), \
             patch.object(ev.store, "upsert_item", side_effect=fake_upsert):
            ok, item = ev.plan_ecom_visual({
                "platform": "xiaohongshu",
                "whiteImageUrl": "/api/studio/generated/ecom_white_a1.png",
                "detailImageUrls": ["/api/studio/generated/ecom_detail_b2.jpg"],
                "genType": "both",
                "mainCount": 3,
                "detailCount": 2,
                "size": "1:1",
                "productName": "太力锁鲜袋",
            })
        self.assertTrue(ok)
        self.assertEqual(len(item["mainImages"]), 3)
        self.assertEqual(len(item["detailSections"]), 2)
        self.assertEqual(item["aspectMain"], "1:1")
        self.assertEqual(item["aspectDetail"], "1:1")
        self.assertEqual(item["whiteImageUrl"], "/api/studio/generated/ecom_white_a1.png")
        self.assertEqual(item["detailImageUrls"], ["/api/studio/generated/ecom_detail_b2.jpg"])
        self.assertEqual(saved["mainCount"], 3)

    def test_plan_main_only_skips_detail_sections(self):
        ai_reply = json.dumps({"optimizedProduct": {}, "mainImages": [{"index": i, "role": "主图", "visualPrompt": "P"} for i in range(1, 7)], "detailSections": []}, ensure_ascii=False)
        with patch.object(ev, "resolve_ai_config", return_value=("https://api.example", "KEY", "gpt", "openai")), \
             patch.object(ev, "call_llm", return_value=(True, ai_reply, {})), \
             patch.object(ev.store, "upsert_item", side_effect=lambda *a, **k: a[1]):
            ok, item = ev.plan_ecom_visual({"whiteImageUrl": "/api/studio/generated/w.png", "genType": "main", "mainCount": 6, "detailCount": 9, "size": "3:4", "productName": "太力锁鲜袋"})
        self.assertTrue(ok)
        self.assertEqual(len(item["mainImages"]), 6)
        self.assertEqual(item["detailSections"], [])
        self.assertEqual(item["aspectMain"], "3:4")

    def test_generate_slot_injects_white_and_detail_references(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "w.png").write_bytes(PNG)
            (pdir / "d.jpg").write_bytes(JPG)
            proj = {
                "id": "evp_test", "whiteImageUrl": "/api/studio/generated/w.png",
                "detailImageUrls": ["/api/studio/generated/d.jpg"],
                "aspectMain": "3:4", "aspectDetail": "9:16",
                "mainImages": [{"index": 1, "visualPrompt": "商品主图"}],
            }
            with patch.object(ev, "GENERATED_IMAGES_DIR", pdir), \
                 patch.object(ev.store, "get_item", return_value=proj), \
                 patch.object(ev.store, "upsert_item", side_effect=lambda *a, **k: a[1]), \
                 patch.object(ev, "generate_image", return_value=(True, PNG, {})) as gen:
                ok, res = ev.generate_ecom_slot_image("evp_test", "main", 1)
            self.assertTrue(ok)
            args, kwargs = gen.call_args
            self.assertEqual(kwargs["aspect"], "3:4")
            self.assertEqual(len(kwargs["reference_images"]), 2)
            self.assertIn("白底图", args[0])


if __name__ == "__main__":
    unittest.main()
