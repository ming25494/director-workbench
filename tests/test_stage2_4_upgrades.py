"""阶段二～四深度优化单测：五维声景/运镜、投前四维质检、动态保本 ROI、
剪映草稿包结构、换头裂变拼接与 8768 Brief 同步。"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import backend.analytics as analytics_mod
import backend.audio_stem_analyzer as stem_mod
import backend.brief_sync as brief_sync
import backend.camera_motion_analyzer as motion_mod
import backend.config as cfg
import backend.jianying_exporter as exporter
import backend.promo_card_renderer as promo
import backend.preflight_qc as qc
import backend.remix_fission as fission
import backend.store as store_mod
from backend.edit_media import FFMPEG


def _make_video(path: Path, duration: float = 4.0, with_audio: bool = True) -> Path:
    cmd = [FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i",
           f"testsrc2=s=360x640:r=30:d={duration}"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:d={duration}"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-600:]
    return path


class Stage24UpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._orig_data_dir = store_mod.DATA_DIR
        self._orig_cfg_data = cfg.DATA_DIR
        self._orig_stem_dir = stem_mod.DATA_DIR
        self._orig_motion_dir = motion_mod.DATA_DIR
        self._orig_exporter_dir = exporter.DATA_DIR
        self._orig_qc_dir = qc.DATA_DIR
        self._orig_fission_root = fission.REMIX_ROOT
        self._orig_fission_dir = fission.FISSION_DIR
        self._orig_analytics_dir = analytics_mod.DATA_DIR
        self._orig_promo_dir = promo.DATA_DIR
        self._orig_promo_videos = promo.GENERATED_VIDEOS_DIR
        self._orig_locks = dict(store_mod._LOCK_FILES)
        store_mod._LOCK_FILES.clear()
        for mod in (store_mod, cfg, stem_mod, motion_mod, exporter, qc, analytics_mod, promo):
            mod.DATA_DIR = root
        promo.GENERATED_VIDEOS_DIR = root / "generated_videos"
        fission.REMIX_ROOT = root / "remix_outputs"
        fission.FISSION_DIR = fission.REMIX_ROOT / "head_swap"
        (root / "media_thumbs").mkdir(parents=True, exist_ok=True)
        self.root = root
        self.video = _make_video(root / "sample.mp4", 4.0)
        self.hook = _make_video(root / "hook.mp4", 3.0)

    def tearDown(self) -> None:
        for f in store_mod._LOCK_FILES.values():
            try:
                f.close()
            except Exception:
                pass
        store_mod._LOCK_FILES.clear()
        store_mod._LOCK_FILES.update(self._orig_locks)
        store_mod.DATA_DIR = self._orig_data_dir
        cfg.DATA_DIR = self._orig_cfg_data
        stem_mod.DATA_DIR = self._orig_stem_dir
        motion_mod.DATA_DIR = self._orig_motion_dir
        exporter.DATA_DIR = self._orig_exporter_dir
        qc.DATA_DIR = self._orig_qc_dir
        analytics_mod.DATA_DIR = self._orig_analytics_dir
        promo.DATA_DIR = self._orig_promo_dir
        promo.GENERATED_VIDEOS_DIR = self._orig_promo_videos
        fission.REMIX_ROOT = self._orig_fission_root
        fission.FISSION_DIR = self._orig_fission_dir
        self._tmp.cleanup()

    def test_soundscape_profile_contract(self) -> None:
        sp = stem_mod.analyze_soundscape(self.video)
        for key in ("engine", "vocalSegments", "bgmProfile", "sfxCuePoints", "replicationAdvice"):
            self.assertIn(key, sp)
        self.assertIsInstance(sp["vocalSegments"], list)
        self.assertIsInstance(sp["sfxCuePoints"], list)
        self.assertIn("hasContinuousBgm", sp["bgmProfile"])
        self.assertIn("recommendedDuckingDb", sp["bgmProfile"])
        self.assertTrue(sp["replicationAdvice"])

    def test_five_dim_shots_and_camera_motion_contract(self) -> None:
        res = motion_mod.analyze_camera_motion(self.video)
        shots = res["shots"]
        self.assertGreaterEqual(len(shots), 1)
        for key in ("shotIndex", "startSec", "endSec", "durationSec", "shotScale", "cameraMotion"):
            self.assertIn(key, shots[0])
        pacing = res["pacingSummary"]
        for key in ("totalShots", "avgShotSec", "first3sCuts", "rhythmTag"):
            self.assertIn(key, pacing)

    def test_preflight_four_dimensions_and_delivery_meta(self) -> None:
        bad = qc.run_preflight({
            "videoPath": str(self.video),
            "text": "全网第一最便宜100%根治零风险",
            "subtitleY": -0.18, "subtitleX": 0.95,
            "breakevenRoi": 2.3,
        })
        self.assertTrue(bad["ok"])
        self.assertEqual(bad["deliveryMeta"]["sandbox"], True)
        self.assertEqual(bad["deliveryMeta"]["networkCallsMade"], 0)
        self.assertEqual(bad["deliveryMeta"]["simLaunchEndpoint"], "/api/remix/simulate-qianchuan-upload")
        self.assertFalse(bad["compliance"]["pass"])
        self.assertFalse(bad["readyToLaunch"])
        self.assertGreaterEqual(len(bad["compliance"]["hits"]), 1)

        good = qc.run_preflight({
            "videoPath": str(self.video),
            "text": "厨房实测加厚保鲜袋承重表现",
            "first3sCuts": 1, "subtitleY": -0.38, "subtitleX": 0.0,
        })
        self.assertTrue(good["compliance"]["pass"])
        self.assertTrue(good["safeZone"]["pass"])
        self.assertIn("dedup", good["deliveryMeta"]["dimensions"])
        self.assertIn("hook3s", good["deliveryMeta"]["dimensions"])

    def test_dynamic_breakeven_roi_and_metric_compat(self) -> None:
        store_mod.store.upsert_item("cloud_assets", {
            "id": "ca_1", "title": "加厚保鲜袋实测", "vault": "qianchuan",
            "qcCost": 120.0, "qcRoi": 2.10, "qcPlay3s": 42.0, "qcPlay5s": 28.0,
            "createdAt": "2026-12-29T10:00:00",
        }, prefix="ca")
        res = analytics_mod.analytics(period="30d", breakeven_roi=1.45)
        self.assertTrue(res["ok"])
        self.assertEqual(res["breakevenContext"]["source"], "请求指定")
        self.assertEqual(res["breakevenContext"]["breakevenRoi"], 1.45)
        rows = res.get("templates") or []
        self.assertTrue(rows)
        self.assertIn("roiStatus", rows[0])
        self.assertIn("roiSafetyMargin", rows[0])
        self.assertEqual(rows[0]["breakevenRoi"], 1.45)
        self.assertEqual(rows[0]["play3sAvg"], 42.0)
        self.assertEqual(rows[0]["play5sAvg"], 28.0)

    def test_backfill_formulas(self) -> None:
        store_mod.store.upsert_item("cloud_assets", {
            "id": "ca_2", "title": "暴力拉扯实测加厚保鲜袋不破",
            "vault": "qianchuan", "qcCost": 560.0, "duration": 22,
            "createdAt": "2026-12-29T10:00:00",
        }, prefix="ca")
        res = analytics_mod.backfill_formulas(limit=2)
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["updatedCount"], 1)
        item = store_mod.store.get_item("cloud_assets", "ca_2")
        self.assertTrue(item.get("reusableFormula"))
        self.assertIn("+", item["reusableFormula"])
        self.assertEqual(item.get("formulaSource"), "backfill_rules")

    def test_jianying_draft_json_structure(self) -> None:
        res = exporter.export_draft({"videoPath": str(self.video), "name": "test_draft"})
        self.assertTrue(res["ok"])
        content = res["draftContent"]
        self.assertIn("tracks", content)
        names = [t.get("name") for t in content["tracks"]]
        self.assertIn("主视频轨", names)
        self.assertIn("旁白轨", names)
        self.assertIn("BGM 闪避轨", names)
        self.assertIn("花字字幕轨", names)
        self.assertEqual(res["subtitleY"], -0.38)
        self.assertTrue((exporter.EXPORT_DIR / res["zipName"]).is_file())

    def test_head_swap_fission_concat_and_qc(self) -> None:
        batch = store_mod.store.upsert_item("remix_batches", {
            "id": "batch_fission", "name": "母片批次", "items": [{
                "index": 1, "mp4": "mother.mp4", "duration": 4.0,
            }],
        }, prefix="batch")
        mother = fission.REMIX_ROOT / "batch_fission" / "mother.mp4"
        mother.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.video, mother)
        res = fission.head_swap_fission({
            "batchId": batch["id"], "mp4": "mother.mp4", "lockSec": 2.0,
            "hooks": [{"path": str(self.hook), "category": "痛点反问"}],
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["variantCount"], 1)
        v = res["variants"][0]
        self.assertIn("deliveryMeta", v)
        self.assertGreaterEqual(v["qcTotalScore"], 0)
        self.assertTrue(Path(v["path"]).is_file())

    def test_8768_brief_sync_local_readonly_fallback(self) -> None:
        fixture = {
            "assortment": [{"id": "ast_x", "name": "加厚保鲜袋主推装", "role": "hero",
                            "price": 24.9, "margin_rate": 36.1, "break_even_roi": 2.77,
                            "selling_point": "双层加厚实测承重2倍"}],
            "competitors": [{"id": "cmp_x", "name": "竞品保鲜袋", "pain_points": ["袋子太薄装排骨容易破"],
                             "selling_points": ["加厚"]}],
            "pricing_models": [{"id": "prc_x", "product_name": "加厚保鲜袋主推装",
                                "metrics": {"break_even_roi": 2.8, "margin_rate": 35.7}}],
        }
        def _fake_fetch(path, filename, modes=None):
            key = "pricing_models" if path == "pricing/models" else path
            if modes is not None:
                modes.append("local_readonly")
            return fixture[key]
        with mock.patch.object(brief_sync, "_fetch", side_effect=_fake_fetch):
            res = brief_sync.sync_from_8768()
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "local_readonly")
        self.assertEqual(res["imported"], 1)
        item = store_mod.store.get_item("products", "8768_ast_x")
        self.assertIsNotNone(item)
        self.assertEqual(item["breakevenRoi"], 2.77)
        self.assertEqual(item["roleLabel"], "主推品")
        self.assertEqual(item["competitorContrast"][0]["painPoint"], "袋子太薄装排骨容易破")
        self.assertIn("差评反击", item["counterScript"])

    def test_promo_card_template_metadata(self) -> None:
        self.assertIn("lab_contrast", promo.TEMPLATES)
        self.assertIn("pain_poster", promo.TEMPLATES)
        self.assertIn("offer_break", promo.TEMPLATES)
        ctx = promo._collect_body({"productName": "测试商品", "template": "offer_break"})
        self.assertEqual(ctx["template"], "offer_break")
        self.assertEqual(ctx["tpl"]["label"], "福利机制破价风")
        self.assertEqual(len(ctx["sellingPoints"]), 3)


if __name__ == "__main__":
    unittest.main()
