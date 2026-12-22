"""逐镜转场 / 音效建议进入精剪时间线的回归测试。"""
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import edit_media, post_studio


def _asset_rows():
    return [
        {"clipId": "c1", "title": "钩子", "duration": 5.0, "kind": "video", "mediaKind": "video", "frames": []},
        {"clipId": "c2", "title": "卖点", "duration": 6.0, "kind": "video", "mediaKind": "video", "frames": []},
    ]


class TransitionPlanTests(unittest.TestCase):
    def test_uses_per_shot_transition_and_falls_back_to_global(self):
        segments = [
            {"duration": 2},
            {"duration": 3, "transition": "slideleft"},
            {"duration": 2, "transition": "hard"},
            {"duration": 2, "transition": "INVALID"},
        ]
        plan = post_studio._transition_plan(segments, "fade")
        self.assertEqual(plan, [("slideleft", 0.25), ("fade", 0.04), ("fade", 0.25)])

    def test_all_hard_plan_is_hard_cut(self):
        segments = [
            {"duration": 2},
            {"duration": 2, "transition": "hard"},
            {"duration": 2, "transition": "hard"},
        ]
        plan = post_studio._transition_plan(segments, "hard")
        self.assertEqual(plan, [("fade", 0.04), ("fade", 0.04)])
        self.assertTrue(all(d <= post_studio.HARD_CUT_DURATION for _, d in plan))

    def test_global_hard_defaults_to_fade_for_untagged_shots(self):
        self.assertEqual(
            post_studio._transition_plan([{"duration": 2}, {"duration": 2}], "hard"),
            [("fade", 0.25)],
        )

    def test_single_segment_has_no_join(self):
        self.assertEqual(post_studio._transition_plan([{"duration": 2}], "fade"), [])


class AnalyzeFieldsTests(unittest.TestCase):
    def _analyze(self, data):
        assets = {x["id"]: x for x in ({"id": "c1"}, {"id": "c2"})}
        with patch.object(post_studio, "_assets", return_value=assets), \
             patch.object(edit_media, "inspect_assets", return_value=(_asset_rows(), [])), \
             patch.object(edit_media, "parse_json", return_value=data), \
             patch.object(post_studio, "call_llm", return_value=(True, "raw", {"model": "fake"})):
            return post_studio.analyze({"sourceIds": ["c1", "c2"], "instruction": "test"})

    def test_normalizes_transition_and_sound_hint(self):
        data = {
            "summary": "总思路", "structure": ["钩子", "卖点"], "musicArc": "先紧后松",
            "shots": [
                {"clipId": "c1", "keep": True, "inSec": 0, "outSec": 2, "duration": 2,
                 "slot": "hook", "motion": "快切卡点", "transition": "wipeleft",
                 "soundEffectHint": "重音鼓点强调点击", "voiceover": "", "subtitle": ""},
                {"clipId": "c2", "keep": True, "inSec": 0, "outSec": 3, "duration": 3,
                 "slot": "demo", "motion": "急推强调", "transition": "NOT_VALID",
                 "soundEffectHint": "  提升音建议  ", "voiceover": "", "subtitle": ""},
            ],
        }
        result = self._analyze(data)
        shots = {s["clipId"]: s for s in result["shots"]}
        self.assertEqual(result["musicArc"], "先紧后松")
        self.assertEqual(shots["c1"]["transition"], "wipeleft")
        self.assertEqual(shots["c1"]["soundEffectHint"], "重音鼓点强调点击")
        self.assertEqual(shots["c2"]["transition"], "fade")
        self.assertEqual(shots["c2"]["soundEffectHint"], "提升音建议")

    def test_unused_asset_gets_default_fields(self):
        data = {"shots": [{"clipId": "c1", "keep": True, "inSec": 0, "outSec": 2, "duration": 2}]}
        result = self._analyze(data)
        c2 = next(s for s in result["shots"] if s["clipId"] == "c2")
        self.assertFalse(c2["keep"])
        self.assertEqual(c2["transition"], "fade")
        self.assertEqual(c2["soundEffectHint"], "")


class PostAudioTests(unittest.TestCase):
    def setUp(self):
        self.src = (Path(__file__).resolve().parents[1] / "backend" / "post_studio.py").read_text(encoding="utf-8")

    def test_source_audio_not_double_attenuated(self):
        # 原声提取不再叠加 volume=0.35 的重复衰减
        self.assertNotIn("volume=0.35", self.src)
        self.assertIn("afade=t=out:st=", self.src)

    def test_source_audio_track_level_raised(self):
        # audio_tracks 中原声从 0.55 提到 0.9
        self.assertIn('seg["sourceAudioPath"],seg["timelineStart"],0.22 if has_tts else 0.9', self.src)

    def test_source_audio_crossfade(self):
        # 相邻段原声做 60ms 交叉淡化
        self.assertIn("XF=0.06", self.src)
        self.assertIn("afade=t=in:st=0", self.src)
        self.assertIn("is_src=any(", self.src)


class FrontendMappingTests(unittest.TestCase):
    def test_timeline_carries_ai_suggestions(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("soundEffectHint:x.soundEffectHint||''", src)
        self.assertIn("transition:x.transition||'fade'", src)
        self.assertIn("reason:x.reason||''", src)
        self.assertIn("AI 音效建议：'+esc(seg.soundEffectHint)", src)
        self.assertIn("' · 转场 '+esc(s.transition)", src)

class EditorialRulesTests(unittest.TestCase):
    def test_normalize_preserves_semantic_order_and_repeated_roles(self):
        rows = [
            {"clipId": "h", "keep": True, "slot": "hook"},
            {"clipId": "d1", "keep": True, "slot": "demo"},
            {"clipId": "d2", "keep": True, "slot": "demo"},
            {"clipId": "c", "keep": True, "slot": "cta"},
        ]
        kept = [x for x in post_studio._normalize_structure(rows) if x.get("keep")]
        self.assertEqual([x["clipId"] for x in kept], ["h", "d1", "d2", "c"])

    def test_diagnose_does_not_treat_sentence_completeness_as_closure(self):
        with patch.object(post_studio, "call_llm", return_value=(True, '{"summary":"需补结尾","advice":[]}', {"model": "fake"})):
            result = post_studio.diagnose([
                {"slot": "hook", "clipId": "h", "duration": 2.5, "voiceover": "问题已经说完。"},
                {"slot": "demo", "clipId": "d", "duration": 3, "voiceover": "产品展示完成。"},
            ])
        titles = {x["title"]: x for x in result["checks"]}
        self.assertIn("句子完整 ≠ 叙事闭环", titles)
        self.assertFalse(titles["结尾收束 / CTA"]["pass"])

    def test_independent_review_separates_links_from_claim_evidence(self):
        response = '{"summary":"中段衔接弱","continuityPass":false,"endingStatus":"open","issues":[{"clipId":"d","type":"link","detail":"展示镜头未回应痛点","repair":"插入对应演示"}],"claimEvidence":[{"clipId":"d","status":"needs_brief","claim":"保鲜一年","evidence":"缺产品测试报告"}]}'
        with patch.object(post_studio, "call_llm", return_value=(True, response, {"model": "fake-review"})):
            result = post_studio._review_edit_plan([{"clipId": "d"}], [{"clipId": "d"}], "")
        self.assertFalse(result["continuityPass"])
        self.assertEqual(result["endingStatus"], "open")
        self.assertEqual(result["claimEvidence"][0]["status"], "needs_brief")

if __name__ == "__main__":
    unittest.main()
