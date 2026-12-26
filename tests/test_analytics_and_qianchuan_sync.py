"""Regression tests for Top-3 average-spend viral templates and Qianchuan live CDP sync."""
from __future__ import annotations

import datetime
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import analytics as analytics_mod
from backend import cloud_vault


class AnalyticsTop3AndQianchuanSyncTests(unittest.TestCase):
    def test_analytics_top3_by_avg_spend_from_cloud_only(self):
        today = datetime.date.today().isoformat()
        fake_cloud = [
            # 实验对比: 2 paid assets -> avg = 600, max = 700 (Rank #1 by avg)
            {"id": "c1", "materialId": "m1", "vault": "qianchuan", "title": "实验A", "firstShotHookType": "实验对比", "qcCost": 700, "qcRoi": 2.4, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": "2026-07-01T10:00:00"},
            {"id": "c2", "materialId": "m2", "vault": "qianchuan", "title": "实验B", "firstShotHookType": "实验对比", "qcCost": 500, "qcRoi": 2.0, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": "2026-07-02T10:00:00"},
            # 剧情: 2 paid assets -> avg = 450, max = 800 (higher max than 实验对比, but lower avg -> Rank #2!)
            {"id": "c3", "materialId": "m3", "vault": "qianchuan", "title": "剧情A", "firstShotHookType": "剧情", "qcCost": 800, "qcRoi": 2.1, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": today},
            {"id": "c4", "materialId": "m4", "vault": "qianchuan", "title": "剧情B", "firstShotHookType": "剧情", "qcCost": 100, "qcRoi": 1.9, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": today},
            # 产品演示: 1 paid + 1 zero-spend -> paid avg = 300 (Rank #3)
            {"id": "c5", "materialId": "m5", "vault": "qianchuan", "title": "演示A", "firstShotHookType": "产品演示", "qcCost": 300, "qcRoi": 2.5, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": today},
            {"id": "c6", "materialId": "m6", "vault": "qianchuan", "title": "演示未投", "firstShotHookType": "产品演示", "qcCost": 0, "qcRoi": 0, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": today},
            # 混剪快切: 1 paid -> avg = 150 (Rank #4 -> MUST be excluded from Top 3!)
            {"id": "c7", "materialId": "m7", "vault": "qianchuan", "title": "混剪A", "firstShotHookType": "混剪快切", "qcCost": 150, "qcRoi": 1.8, "qcSyncedAt": today, "qcPeriodKey": "7d", "createdAt": today},
        ]
        # External hot_radar with huge estimated cost MUST NOT pollute viral templates
        fake_radar = [
            {"id": "r1", "title": "外部短剧爆款", "firstShotHookType": "口播干货", "qcCost": 100000, "createdAt": today},
        ]

        def fake_list_items(col: str):
            return {"cloud_assets": fake_cloud, "hot_radar": fake_radar}.get(col, [])

        with patch.object(analytics_mod.store, "list_items", side_effect=fake_list_items), \
             patch.object(analytics_mod.store, "get_settings", return_value={"breakevenRoi": 2.0}):
            res = analytics_mod.analytics(period="30d")

        templates = res["templates"]
        self.assertEqual(len(templates), 3)
        self.assertEqual([t["category"] for t in templates], ["实验对比", "剧情", "产品演示"])
        self.assertEqual([t["costAvg"] for t in templates], [600.0, 450.0, 300.0])
        self.assertEqual([t["rank"] for t in templates], [1, 2, 3])
        self.assertEqual(res["sourceBreakdown"]["radar"], 0)
        self.assertEqual(res["sourceBreakdown"]["paidCloud"], 6)
        # Old upload date (2026-07-01) was kept because qcSyncedAt/qcPeriodKey is recent
        self.assertEqual(templates[0]["paidSamples"], 2)
        self.assertEqual(len(templates[0]["topAssets"]), 2)

    def test_extract_metric_num_prefers_nonzero_roi2_over_zero_normal_roi(self):
        stats = {
            "metrics": {"statCost": {"value": 12722.21, "valueStr": "12,722.21"}},
            "normalStatsData": {
                "statCost": {"value": 0, "valueStr": "0.00"},
                "prepayAndPayOrderRoi": {"value": 0, "valueStr": "0.00"},
                "ctr": {"value": 0, "valueStr": "0.00%"},
            },
            "roi2StatsData": {
                "totalPrepayAndPayOrderRoi2": {"value": 1.72, "valueStr": "1.72"},
            },
        }
        cost = cloud_vault._extract_metric_num(stats, ("statCost", "stat_cost"))
        roi = cloud_vault._extract_metric_num(
            stats,
            ("totalPrepayAndPayOrderRoi2", "prepayAndPayOrderRoi", "roi"),
            group_order=("roi2StatsData", "metrics", "normalStatsData"),
        )
        self.assertEqual(cost, 12722.21)
        self.assertEqual(roi, 1.72)

    def test_account_browser_slots_are_isolated_and_stable(self):
        reg = {"111111111111": {"port": 9340, "profile": "/tmp/qc_a"}, "222222222222": {"port": 9341, "profile": "/tmp/qc_b"}}
        with patch.object(cloud_vault, "QIANCHUAN_SLOTS_FILE", Path("/tmp/qc_slots_test.json")), \
             patch.object(Path, "exists", return_value=True), \
             patch.object(Path, "read_text", return_value=json.dumps(reg)):
            self.assertEqual(cloud_vault._account_browser_slot("1870961139812364"), (9333, cloud_vault.QIANCHUAN_PROFILE_DIR))
            self.assertEqual(cloud_vault._account_browser_slot("111111111111"), (9340, Path("/tmp/qc_a")))
            self.assertEqual(cloud_vault._account_browser_slot("222222222222"), (9341, Path("/tmp/qc_b")))
            port_new, prof_new = cloud_vault._account_browser_slot("333333333333")
            self.assertEqual(port_new, 9342)
            self.assertEqual(cloud_vault._account_browser_slot("333333333333"), (port_new, prof_new))

    def test_live_cdp_fetch_uses_selected_account_slot_only(self):
        reg = {"111111111111": {"port": 9340, "profile": "/tmp/qc_a"}}
        with patch.object(cloud_vault, "QIANCHUAN_SLOTS_FILE", Path("/tmp/qc_slots_test.json")), \
             patch.object(Path, "exists", return_value=True), \
             patch.object(Path, "read_text", return_value=json.dumps(reg)), \
             patch.object(cloud_vault, "_probe_cdp_port", side_effect=lambda p: {"webSocketDebuggerUrl": "ws://localhost:%d/x" % p} if p == 9340 else None), \
             patch.object(cloud_vault, "_fetch_qianchuan_on_port", return_value=(True, [{"materialId": "771", "title": "test"}])) as mock_fetch:
            ok, rows = cloud_vault._try_live_cdp_qianchuan_fetch("111111111111", "2026-12-17", "2026-12-23", max_count=20)
        self.assertTrue(ok)
        self.assertEqual(len(rows), 1)
        mock_fetch.assert_called_once_with(9340, "111111111111", "2026-12-17", "2026-12-23", max_count=20)

    def test_multi_account_list_isolation_with_same_material_id(self):
        fake_items = [
            {"id": "cv1", "vault": "qianchuan", "accountId": "111", "materialId": "m_shared", "title": "同素材", "duration": 15, "qcCost": 500},
            {"id": "cv2", "vault": "qianchuan", "accountId": "222", "materialId": "m_shared", "title": "同素材", "duration": 15, "qcCost": 800},
        ]
        with patch.object(cloud_vault.store, "list_items", return_value=fake_items):
            acc1 = cloud_vault.list_cloud_assets(vault="qianchuan", account_id="111")
            acc2 = cloud_vault.list_cloud_assets(vault="qianchuan", account_id="222")
            both = cloud_vault.list_cloud_assets(vault="qianchuan", account_id="all")
        self.assertEqual(len(acc1), 1)
        self.assertEqual(acc1[0]["id"], "cv1")
        self.assertEqual(len(acc2), 1)
        self.assertEqual(acc2[0]["id"], "cv2")
        self.assertEqual(len(both), 2)

    def test_extract_accounts_from_payload_shop_and_talent(self):
        payload = {
            "data": {
                "list": [
                    {"aavid": "1870961139812364", "advName": "太力旗舰店-店铺", "accountType": "shop"},
                    {"advertiser_id": "1888999900001234", "awemeName": "达人测试号", "accountRole": "talent"},
                ]
            }
        }
        rows = cloud_vault._extract_accounts_from_payload(payload, default_role="shop")
        by_id = {r["id"]: r for r in rows}
        self.assertEqual(by_id["1870961139812364"]["role"], "shop")
        self.assertEqual(by_id["1870961139812364"]["name"], "太力旗舰店-店铺")
        self.assertEqual(by_id["1888999900001234"]["role"], "talent")
        self.assertEqual(by_id["1888999900001234"]["name"], "达人测试号")


if __name__ == "__main__":
    unittest.main()
