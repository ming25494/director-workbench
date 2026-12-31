"""单测：热点素材榜多账号爆款共性提炼 + 千川一键混剪安全沙箱模拟投放。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import backend.config as cfg
import backend.store as store_mod
from backend import hot_radar, qc_sim_sandbox


class TestCommonalityAndSimLaunch(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_data_dir = store_mod.DATA_DIR
        self._orig_cfg_data_dir = cfg.DATA_DIR
        self._orig_lock_files = dict(store_mod._LOCK_FILES)
        store_mod._LOCK_FILES.clear()
        new_dir = Path(self._tmp.name)
        store_mod.DATA_DIR = new_dir
        cfg.DATA_DIR = new_dir

        # 写入 5 个不同账号的热点素材样本
        samples = [
            {"id": "r1", "title": "三种规格足足180只保鲜袋！太香了吧 #密封保鲜袋 #双筋密封袋", "accountName": "一粒芋圆", "categoryL1": "家居日用", "categoryL2": "保鲜袋/锁鲜袋", "diggCount": 8200, "platform": "douyin"},
            {"id": "r2", "title": "加厚密封保鲜袋，生鲜锁鲜不串味，囤肉必备 #密封保鲜袋", "accountName": "鲜厨日记企业店", "categoryL1": "家居日用", "categoryL2": "保鲜袋/锁鲜袋", "diggCount": 6400, "platform": "douyin"},
            {"id": "r3", "title": "大中小三组保鲜袋放一个盒子里，厨房收纳好物 #厨房好物分享", "accountName": "丸子的家", "categoryL1": "家居日用", "categoryL2": "保鲜袋/锁鲜袋", "diggCount": 5300, "platform": "douyin"},
            {"id": "r4", "title": "这个够用一整年的保鲜袋，密封蔬菜不发黄 #保鲜袋 #自封袋", "accountName": "晚晚不早睡", "categoryL1": "家居日用", "categoryL2": "保鲜袋/锁鲜袋", "diggCount": 9100, "platform": "douyin"},
            {"id": "r5", "title": "180只密封保鲜袋大中小号配齐，性价比闭眼冲 #密封保鲜袋", "accountName": "峰叔的生活宝藏", "categoryL1": "家居日用", "categoryL2": "保鲜袋/锁鲜袋", "diggCount": 7500, "platform": "douyin"},
        ]
        (new_dir / "hot_radar.json").write_text(json.dumps(samples, ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        for f in store_mod._LOCK_FILES.values():
            try:
                f.close()
            except Exception:
                pass
        store_mod._LOCK_FILES.clear()
        store_mod._LOCK_FILES.update(self._orig_lock_files)
        store_mod.DATA_DIR = self._orig_data_dir
        cfg.DATA_DIR = self._orig_cfg_data_dir
        self._tmp.cleanup()

    def test_extract_commonality_local_fallback(self) -> None:
        with mock.patch("backend.ai_client.call_llm", return_value=(False, "mock offline", {})):
            res = hot_radar.extract_radar_commonality({})
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "local_fallback")
        self.assertEqual(res["itemCount"], 5)
        self.assertEqual(res["distinctAccountCount"], 5)
        self.assertGreaterEqual(len(res["painPointScripts"]), 1)
        self.assertGreaterEqual(len(res["visualHooks"]), 1)
        self.assertTrue(res["summary"])
        self.assertTrue(res["openingSuggestion"])
        self.assertTrue(res["remixInstruction"])

    def test_extract_commonality_llm_json(self) -> None:
        fake_json = json.dumps({
            "painPointScripts": ["普通薄袋一扯就破还串味，换双筋加厚款一按锁鲜"],
            "visualHooks": ["前3秒双手拉扯承重+倒置装水防漏实测"],
            "summary": "5个账号均围绕大容量规格+密封防串味切入。",
            "openingSuggestion": "特写装水倒置不漏+180只整盒铺开。",
            "reusableFormula": "规格份量钩子 -> 密封实测 -> 性价比逼单",
            "topicCategory": "家居日用 · 保鲜袋/锁鲜袋",
            "tags": ["密封保鲜袋", "180只"],
        }, ensure_ascii=False)
        with mock.patch("backend.ai_client.call_llm", return_value=(True, fake_json, {"model": "gpt-6.1-sol"})):
            res = hot_radar.extract_radar_commonality({"ids": ["r1", "r2", "r3"]})
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "llm")
        self.assertEqual(res["model"], "gpt-6.1-sol")
        self.assertEqual(res["itemCount"], 3)
        self.assertEqual(res["distinctAccountCount"], 3)
        self.assertIn("双筋加厚", res["painPointScripts"][0])

    def test_save_commonality_to_topics(self) -> None:
        with mock.patch("backend.ai_client.call_llm", return_value=(False, "offline", {})):
            res = hot_radar.extract_radar_commonality({})
        saved = hot_radar.save_commonality_to_topics(res)
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["item"]["source"], "hot_radar_commonality")
        packs = store_mod.store.list_items("reverse_packs")
        self.assertEqual(len(packs), 1)

    def test_simulate_qianchuan_upload_sandbox_only(self) -> None:
        # 静态安全审计：沙箱模块不得包含任何网络请求库或线上千川域名
        src = Path(qc_sim_sandbox.__file__).read_text(encoding="utf-8")
        for forbidden in ("import urllib", "import requests", "import http", "qianchuan.jinritemai.com", "browser_cdp"):
            self.assertNotIn(forbidden, src)

        res = qc_sim_sandbox.simulate_qianchuan_upload({
            "videoName": "remix_001.mp4",
            "accountId": "1870961139812364",
            "accountName": "测试千川旗舰店",
            "objective": "conversion",
            "dailyBudget": 800,
            "targetRoi": 2.8,
            "planName": "SIM-TPL-20261228-TEST",
        })
        self.assertTrue(res["ok"])
        self.assertTrue(res["sandbox"])
        self.assertEqual(res["networkCallsMade"], 0)
        self.assertIn("沙箱模拟", res["safetyNotice"])
        self.assertTrue(res["receiptId"].startswith("SIM-RCV-"))
        self.assertEqual(len(res["steps"]), 3)
        self.assertEqual(len(res["history"]), 1)

        # 验证已持久化到 data/qc_sim_launches.json
        persisted = json.loads((store_mod.DATA_DIR / "qc_sim_launches.json").read_text(encoding="utf-8"))
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0]["planName"], "SIM-TPL-20261228-TEST")

    def test_frontend_contract(self) -> None:
        root = Path(__file__).resolve().parent.parent
        html = (root / "web" / "index.html").read_text(encoding="utf-8")
        js = (root / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("btnRadarExtractCommonality", html)
        self.assertIn("radarCommonalityPanel", html)
        self.assertIn("btnRemixSimLaunch", html)
        self.assertIn("remixSimModal", html)
        self.assertIn("沙箱模拟 · 不会改动真实千川素材与计划", html)
        self.assertIn("/api/hot-radar/extract-commonality", js)
        self.assertIn("/api/remix/simulate-qianchuan-upload", js)
        self.assertIn("remixOneClickInstruction", js)


if __name__ == "__main__":
    unittest.main()
