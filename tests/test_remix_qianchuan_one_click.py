import unittest
from unittest.mock import patch

from backend import remix_studio
from backend.remix_studio import _qianchuan_video_asset_ids


class QianchuanOneClickTests(unittest.TestCase):
    def test_selects_only_selected_account_qianchuan_video_assets(self):
        rows = [
            {"id": "v1", "accountId": "acct-a", "vault": "qianchuan", "mediaKind": "video"},
            {"id": "v1", "accountId": "acct-a", "vault": "qianchuan", "mediaKind": "video"},
            {"id": "v2", "accountId": "acct-b", "vault": "qianchuan", "mediaKind": "video"},
            {"id": "img", "accountId": "acct-a", "vault": "qianchuan", "mediaKind": "image"},
            {"id": "local", "accountId": "acct-a", "vault": "local_uploads", "mediaKind": "video"},
        ]
        self.assertEqual(_qianchuan_video_asset_ids("acct-a", rows), ["v1"])

    def test_one_click_uses_account_assets_and_forces_single_local_output(self):
        with patch.object(remix_studio, "_qianchuan_video_asset_ids", return_value=["v1", "v2"]), patch.object(remix_studio.threading, "Thread") as thread:
            result = remix_studio.generate_directory({"qianchuanAccountId": "acct-a", "targetDuration": 35})
        self.assertEqual(result["total"], 1)
        args = thread.call_args.kwargs["args"][2][0]
        self.assertEqual(args["assetIds"], ["v1", "v2"])
        self.assertEqual(args["targetDuration"], 35)
        self.assertEqual(args["count"], 1)
        self.assertEqual(args["sourceAccountId"], "acct-a")
        self.assertEqual(args["storageTarget"], "local")
        self.assertTrue(args["instruction"])
        thread.return_value.start.assert_called_once_with()

    def test_one_click_respects_requested_count_and_validates_range(self):
        with patch.object(remix_studio, "_qianchuan_video_asset_ids", return_value=["v1", "v2"]), patch.object(remix_studio.threading, "Thread") as thread:
            result = remix_studio.generate_directory({"qianchuanAccountId": "acct-a", "targetDuration": 25, "count": 4})
        self.assertEqual(result["total"], 4)
        args = thread.call_args.kwargs["args"][2][0]
        self.assertEqual(args["count"], 4)
        for bad in (0, 21, 2.5, "abc"):
            with patch.object(remix_studio, "_qianchuan_video_asset_ids", return_value=["v1"]):
                with self.assertRaisesRegex(ValueError, "1 到 20"):
                    remix_studio.generate_directory({"qianchuanAccountId": "acct-a", "targetDuration": 25, "count": bad})

    def test_empty_account_materials_explain_sync_action(self):
        with self.assertRaisesRegex(ValueError, "没有可用的视频素材"):
            _qianchuan_video_asset_ids("acct-a", [])

    def test_select_top_volume_qianchuan_assets_keeps_only_top_qc_cost_pool(self):
        items = [{"id": f"v{i}", "title": f"【类别{i}】{i}", "qcCost": float(i * 100), "qcRoi": 0.0, "qcCtr": 1.0} for i in range(1, 15)]
        picked = remix_studio._select_top_volume_qianchuan_assets(items, top_k=10)
        self.assertEqual(len(picked), 10)
        self.assertEqual([x["id"] for x in picked], [f"v{i}" for i in range(14, 4, -1)])
        # Self-optimization can re-order within the top 10, never pull items ranked > 10
        profile = {"sourceScores": {"v1": 99.0, "v5": 5.0}}
        reranked = remix_studio._select_top_volume_qianchuan_assets(items, top_k=10, profile=profile)
        self.assertNotIn("v1", [x["id"] for x in reranked])
        self.assertEqual(reranked[0]["id"], "v5")

    def test_interleave_diverse_clips_spreads_across_sources_and_slots(self):
        clips = [
            {"id": "h1", "slot": "hook", "sourceFileName": "s1.mp4", "duration": 3},
            {"id": "h2", "slot": "hook", "sourceFileName": "s1.mp4", "duration": 2},
            {"id": "p1", "slot": "pain", "sourceFileName": "s2.mp4", "duration": 4},
            {"id": "d1", "slot": "demo", "sourceFileName": "s3.mp4", "duration": 5},
        ]
        picked = remix_studio._interleave_diverse_clips(clips, 3)
        self.assertEqual(len({x["sourceFileName"] for x in picked}), 3)
        self.assertEqual(picked[0]["id"], "h1")

    def test_three_variants_require_top5_unique_openings_and_disjoint_middle_endings(self):
        def clip(cid, source, duration=5):
            return {"id": cid, "sourceFileName": source + ".mp4", "duration": duration}
        clips = [
            clip("a1", "top1"), clip("bad2", "top1"), clip("a2", "mid1"), clip("a3", "end1"),
            clip("b1", "top2"), clip("b2", "mid2"), clip("b3", "end2"),
            clip("c1", "top3"), clip("c2", "mid3"), clip("c3", "end3"),
            clip("d1", "low"), clip("d2", "mid4"), clip("d3", "end4"),
        ]
        by_id = {c["id"]: c for c in clips}
        rows = [
            {"clipIds": ["a1", "bad2", "a3"]},  # source-local distinct cuts are acceptable
            {"clipIds": ["a1", "a2", "a3"]},
            {"clipIds": ["a1", "d1", "d2"]},  # overlapping opening/material must be rejected
            {"clipIds": ["d1", "d2", "d3"]},  # non-Top5 opening must be rejected
            {"clipIds": ["b1", "b2", "b3"]},
            {"clipIds": ["c1", "c2", "c3"]},
        ]
        variants = remix_studio._select_distinct_variant_plans(rows, by_id, 3, ["top1", "top2", "top3", "top4", "top5"], 15)
        self.assertEqual(len(variants), 3)
        self.assertEqual([v[0]["sourceFileName"] for v in variants], ["top1.mp4", "top2.mp4", "top3.mp4"])
        all_ids = [c["id"] for variant in variants for c in variant]
        self.assertEqual(len(all_ids), len(set(all_ids)))
        self.assertEqual([v[-1]["sourceFileName"] for v in variants], ["end1.mp4", "end2.mp4", "end3.mp4"])

    def test_variant_selector_rejects_reused_clip_ids_between_outputs(self):
        clips = [
            {"id": "h1", "sourceFileName": "top1.mp4", "duration": 5},
            {"id": "m1", "sourceFileName": "mid1.mp4", "duration": 5},
            {"id": "e1", "sourceFileName": "shared_end.mp4", "duration": 5},
            {"id": "h2", "sourceFileName": "top2.mp4", "duration": 5},
            {"id": "m2", "sourceFileName": "mid2.mp4", "duration": 5},
            {"id": "e2", "sourceFileName": "shared_end.mp4", "duration": 5},
        ]
        rows = [{"clipIds": [c["id"] for c in clips[:3]]}, {"clipIds": ["h2", "m2", "e1"]}]
        variants = remix_studio._select_distinct_variant_plans(rows, {c["id"]: c for c in clips}, 2, ["top1", "top2"], 15)
        self.assertEqual(len(variants), 1)

    def test_variant_selector_rejects_semantically_repeated_top5_hook(self):
        clips = [
            {"id": "h1", "sourceFileName": "top1.mp4", "duration": 5, "transcript": "2016年冻的十年了这是十六年冻的十年冻的"},
            {"id": "m1", "sourceFileName": "mid1.mp4", "duration": 5, "transcript": "把食材装进锁鲜袋放入冰箱保存"},
            {"id": "e1", "sourceFileName": "end1.mp4", "duration": 5, "transcript": "直播间活动现在点击下单购买"},
            {"id": "h2", "sourceFileName": "top2.mp4", "duration": 5, "transcript": "2016年动达十年了这是十六年动达十年动达"},
            {"id": "m2", "sourceFileName": "mid2.mp4", "duration": 5, "transcript": "肉类密封冷藏使用收纳袋"},
            {"id": "e2", "sourceFileName": "end2.mp4", "duration": 5, "transcript": "趁着活动赶快来直播间囤货"},
            {"id": "h3", "sourceFileName": "top3.mp4", "duration": 5, "transcript": "以前的肉冷冻后解冻一点肉味都没有"},
            {"id": "m3", "sourceFileName": "mid3.mp4", "duration": 5, "transcript": "用锁鲜袋隔绝空气把蔬菜分类收纳"},
            {"id": "e3", "sourceFileName": "end3.mp4", "duration": 5, "transcript": "现在点击购买享受直播间优惠"},
        ]
        rows = [{"clipIds": ["h1", "m1", "e1"]}, {"clipIds": ["h2", "m2", "e2"]}, {"clipIds": ["h3", "m3", "e3"]}]
        variants = remix_studio._select_distinct_variant_plans(rows, {c["id"]: c for c in clips}, 2, ["top1", "top2", "top3"], 15)
        self.assertEqual([v[0]["id"] for v in variants], ["h1", "h3"])

    def test_anchor_plan_requires_exact_opening_and_unique_disjoint_middle_and_end(self):
        clips = {
            "h": {"id": "h", "duration": 4},
            "m": {"id": "m", "duration": 5},
            "e": {"id": "e", "duration": 6},
        }
        row = {"clipIds": ["h", "m", "e"], "joins": [
            {"from": "h", "to": "m", "evidence": "开场痛点由演示回应"},
            {"from": "m", "to": "e", "evidence": "演示之后明确引导购买"},
        ], "endingReason": "CTA收束"}
        valid = remix_studio._validated_anchor_plan(row, "h", clips, set(), 15)
        self.assertIsNotNone(valid)
        self.assertIsNone(remix_studio._validated_anchor_plan(row, "different-hook", clips, set(), 15))
        self.assertIsNone(remix_studio._validated_anchor_plan(row, "h", clips, {"m"}, 15))

    def test_anchor_plan_rejects_duration_outside_user_tolerance(self):
        clips = {key: {"id": key, "duration": 12} for key in ("h", "m", "e")}
        row = {"clipIds": ["h", "m", "e"], "joins": [
            {"from": "h", "to": "m", "evidence": "问题被演示回应"},
            {"from": "m", "to": "e", "evidence": "CTA完成收束"},
        ], "endingReason": "明确CTA"}
        self.assertIsNone(remix_studio._validated_anchor_plan(row, "h", clips, set(), 20))

    def test_semantic_review_accepts_asr_evidence_even_if_visual_role_confidence_is_unknown(self):
        picks = [
            {"id": "h", "transcript": "以前的肉冻坏了。", "confidence": 0.0, "visualEvidence": []},
            {"id": "d", "transcript": "现在用锁鲜袋收纳。", "confidence": 0.0, "visualEvidence": []},
            {"id": "c", "transcript": "现在直播间有活动，点击下单。", "confidence": 0.0, "visualEvidence": []},
        ]
        response = '{"pass":true,"opening":{"pass":true,"evidence":"痛点可独立理解"},"joins":[{"from":"h","to":"d","pass":true,"evidence":"产品回应冻坏痛点"},{"from":"d","to":"c","pass":true,"evidence":"产品展示接购买CTA"}],"ending":{"pass":true,"evidence":"明确CTA收口"}}'
        with patch.object(remix_studio, "call_llm", return_value=(True, response, {})):
            result = remix_studio._review_semantic_plan(picks, "保留完整句子")
        self.assertTrue(result["pass"])

    def test_build_editable_draft_avoids_submillisecond_overlap(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            segs = []
            for i in range(4):
                p = out / f"seg_{i}.mp4"
                p.write_bytes(b"fake")
                segs.append(p)
            # Fractional durations whose formatted %.3fs previously rounded into 1ms overlaps
            with patch("backend.jianying_draft.DraftProject.add_clip") as add_clip, \
                 patch("backend.jianying_draft.DraftProject.save", return_value={"draft_path": str(out)}), \
                 patch("backend.draft_package.package_draft"):
                remix_studio._build_editable_draft(out, 1, segs, [3.1236, 3.1236, 3.1236, 5.6292], "9:16")
            starts = [float(c.kwargs["target_start"].rstrip("s")) for c in add_clip.call_args_list]
            durs = [float(c.args[2].rstrip("s")) for c in add_clip.call_args_list]
            for i in range(1, len(starts)):
                self.assertGreaterEqual(round(starts[i], 3), round(starts[i - 1] + durs[i - 1], 3))

    def test_learning_profile_updates_selection_and_hint(self):
        items = [
            {"id": "low", "title": "【剧情】1", "qcCost": 500.0, "qcRoi": 0.0, "duration": 30},
            {"id": "boosted", "title": "【产品演示】1", "qcCost": 400.0, "qcRoi": 0.0, "duration": 20},
        ]
        profile = {"sourceScores": {"boosted": 2.0}, "bucketScores": {"产品演示": 1.5, "剧情": -0.5}, "durationErrorAvg": 0.9}
        picked = remix_studio._select_top_volume_qianchuan_assets(items, top_k=2, profile=profile)
        self.assertEqual(picked[0]["id"], "boosted")
        hint = remix_studio._learning_hint(profile)
        self.assertIn("产品演示", hint)
        self.assertIn("剧情", hint)

    def test_add_local_and_delete_outputs_update_learning_without_duplicates(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            bid = "remix_test_batch"
            bdir = out_dir / bid
            bdir.mkdir()
            mp4 = bdir / "v_001.mp4"
            mp4.write_bytes(b"mp4data")
            srt = bdir / "v_001_subtitles.srt"
            srt.write_text("", encoding="utf-8")
            fake_store_data = {
                "remix_batches": {
                    bid: {
                        "id": bid, "status": "done", "done": 1, "total": 1,
                        "sourceAccountId": "acct-a",
                        "items": [{"index": 1, "mp4": "v_001.mp4", "srt": "v_001_subtitles.srt", "duration": 15.0,
                                   "clipMeta": [{"sourceAssetId": "s1", "bucket": "产品演示", "slot": "demo"}]}],
                    }
                },
                "remix_learning": {},
                "cloud_assets": {},
            }

            class FakeStore:
                def get_item(self, col, item_id):
                    return fake_store_data.get(col, {}).get(item_id)
                def upsert_item(self, col, item, prefix=""):
                    fake_store_data.setdefault(col, {})[item["id"]] = item
                    return item
                def delete_item(self, col, item_id):
                    fake_store_data.get(col, {}).pop(item_id, None)
                    return True

            with patch.object(remix_studio, "OUT_DIR", out_dir), \
                 patch.object(remix_studio, "store", FakeStore()), \
                 patch("backend.cloud_vault.archive_generated_asset", return_value={"id": "cv_local_1", "vault": "local_uploads"}) as arch:
                r1 = remix_studio.add_outputs_to_local_library([{"batchId": bid, "mp4": "v_001.mp4"}])
                self.assertEqual(len(r1["added"]), 1)
                self.assertEqual(r1["learning"]["keptCount"], 1)
                self.assertEqual(r1["learning"]["bucketScores"]["产品演示"], 1.0)
                r2 = remix_studio.add_outputs_to_local_library([{"batchId": bid, "mp4": "v_001.mp4"}])
                self.assertEqual(len(r2["added"]), 0)
                self.assertEqual(len(r2["already"]), 1)
                self.assertEqual(arch.call_count, 1)
                r3 = remix_studio.delete_remix_outputs([{"batchId": bid, "mp4": "v_001.mp4"}])
                self.assertEqual(len(r3["deleted"]), 1)
                self.assertEqual(r3["learning"]["deletedCount"], 1)
                self.assertFalse(mp4.exists())
                self.assertNotIn(bid, fake_store_data["remix_batches"])


if __name__ == "__main__":
    unittest.main()
