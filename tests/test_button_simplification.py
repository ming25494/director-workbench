"""Offline coverage for the archive analysis boundary and real metric joins."""
from unittest import TestCase, main
from unittest.mock import patch

from backend import reverse_prompt as rp


class ButtonSimplificationTests(TestCase):
    def pack(self):
        return {
            "jobId": "demo-job", "displayName": "测试参考", "archivedAt": "2026-12-20",
            "analyzedWithVision": False,
            "viralAnalysis": {"topicCategory": "对比实测/实验证明", "grade": "S", "whyItWorks": "对比", "hookMechanism": "前后对照", "emotionalTriggers": ["惊讶"], "reusableFormula": "提出问题→验证"},
            "scriptDetail": {"fullVoiceoverText": "真实口播", "pacingSummary": "先快后慢", "rows": [{"start": 0, "end": 3, "narrativeRole": "钩子", "voiceover": "实测|台词\n换行"}]},
            "shotPrompts": [{"thumbUrl": "thumb.jpg", "imagePromptZh": "IMAGE_PROMPT_SENTINEL"}],
            "globalSpec": {"globalPromptPrefixZh": "GLOBAL_PROMPT_SENTINEL"},
            "negativePrompts": {"combinedZh": "NEGATIVE_SENTINEL"},
            "storyBookMeta": {"fullPromptZh": "STORYBOOK_SENTINEL"},
            "replicationBlueprint": {"canReplace": ["产品"], "pitfalls": "不能虚构指标"},
        }

    def list_fixture(self, cloud=None, radar=None):
        collections = {"reverse_packs": [self.pack()], "cloud_assets": cloud or [], "hot_radar": radar or [], "creative_projects": [{"sourceJobId": "demo-job"}, {"sourceJobId": "other"}]}
        with patch.object(rp.store, "list_items", side_effect=lambda name: collections.get(name, [])), patch.object(rp, "list_all_jobs", return_value=[{"id": "demo-job", "filename": "source.mp4", "duration": 12.5}]):
            return rp.list_archived_topics()

    def test_join_is_by_explicit_job_identity_not_title(self):
        result = self.list_fixture(cloud=[{"sourceKey": "job:demo-job", "duration": 12.5}, {"title": "测试参考", "qcRoi": 99}, {"jobId": "other", "qcPlay3s": 99}], radar=[{"jobId": "demo-job", "qcPlay3s": 0.45, "qcRoi": 2.1, "qcCost": 0}])[0]
        self.assertEqual(result["qcPlay3s"], 0.45)
        self.assertEqual(result["qcRoi"], 2.1)
        self.assertEqual(result["qcCost"], 0)
        self.assertEqual(result["duration"], 12.5)
        self.assertEqual(result["usageCount"], 1)
        self.assertEqual(result["fullVoiceoverText"], "真实口播")
        self.assertEqual(result["shotCount"], 1)
        self.assertFalse(result["analyzedWithVision"])

    def test_missing_metrics_remain_none(self):
        result = self.list_fixture()[0]
        for key in ("qcPlay3s", "qcRoi", "qcCost"):
            self.assertIsNone(result[key])

    def test_report_excludes_all_generation_content(self):
        report = rp.export_viral_analysis_report(self.pack(), {"duration": 12.5, "qcPlay3s": 0.45, "qcRoi": 0, "qcCost": 0})
        for marker in ("IMAGE_PROMPT_SENTINEL", "GLOBAL_PROMPT_SENTINEL", "NEGATIVE_SENTINEL", "STORYBOOK_SENTINEL", "storyBookMeta"):
            self.assertNotIn(marker, report)
        for text in ("爆点分析报告", "真实口播", "45.0%", "ROI：0", "消耗：0", "0–3s", "实测／台词 换行"):
            self.assertIn(text, report)

    def test_report_handles_missing_data_without_inventing(self):
        report = rp.export_viral_analysis_report({"jobId": "empty"})
        self.assertIn("未完成（仅实测拆解字段）", report)
        self.assertIn("3 秒播放率：—", report)
        self.assertNotIn("0.0%", report)


if __name__ == "__main__":
    main(verbosity=2)
