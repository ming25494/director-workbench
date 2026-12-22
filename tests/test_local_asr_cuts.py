"""本地 ASR 句尾切点、幻觉拦截与无断句切片的回归测试。"""
from __future__ import annotations

import array
import math
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from backend import local_asr, remix_studio

ROOT = Path(__file__).resolve().parents[1]


def _make_tok(text: str, start: float, end: float, p: float = 0.9) -> dict:
    return {"text": text, "start": start, "end": end, "p": p}


class LocalAsrCutTests(unittest.TestCase):
    def test_hallucination_loop_rejected(self):
        bgm_segs = [{"text": "你不认识我吗"} for _ in range(12)]
        self.assertTrue(local_asr._is_hallucination_loop(bgm_segs))
        real_segs = [
            {"text": "以前我家的肉就是这样冻坏的"},
            {"text": "解冻后一点肉味都没有"},
            {"text": "现在换成这款锁鲜袋"},
            {"text": "放半年都像刚买的一样"},
        ]
        self.assertFalse(local_asr._is_hallucination_loop(real_segs))

    def test_consecutive_duplicate_loop_rejected(self):
        segs = [
            {"text": "开场正常一句"},
            {"text": "你好吗"},
            {"text": "你好吗"},
            {"text": "你好吗"},
            {"text": "结尾另一句"},
        ]
        self.assertTrue(local_asr._is_hallucination_loop(segs))

    def test_extract_candidates_filters_filler_and_keeps_sentence_ends(self):
        segs = [
            {
                "start": 0.0,
                "end": 9.32,
                "text": "这款卖得这么火爆。很多人啊!根本没见过。",
                "tokens": [
                    _make_tok("这款卖得这么火爆", 0.0, 3.8),
                    _make_tok("。", 3.8, 4.07, 0.72),
                    _make_tok("很多人啊", 4.1, 4.77),
                    _make_tok("!", 4.77, 5.0, 0.35),   # low-prob mid-segment filler
                    _make_tok("根本没见过", 5.0, 9.05),
                    _make_tok("。", 9.05, 9.32, 0.85),
                ],
            },
            {
                "start": 9.32,
                "end": 13.9,
                "text": "你看现在吃不完的肉都是用它装的。",
                "tokens": [
                    _make_tok("你看现在吃不完的肉都是用它装的", 9.32, 13.6),
                    _make_tok("。", 13.6, 13.9, 0.16),  # segment-end punct still accepted
                ],
            },
        ]
        cands = local_asr._extract_candidates(segs, total=20.0)
        self.assertEqual([t for t, _ in cands], [4.07, 9.32, 13.9])

    def test_extract_candidates_skips_short_filler_exclamation_even_mid_prob(self):
        segs = [
            {
                "start": 0.0,
                "end": 8.0,
                "text": "很多人啊!其实都用错了方法。",
                "tokens": [
                    _make_tok("很多人啊", 0.0, 3.0),
                    _make_tok("!", 3.0, 3.2, 0.55),
                    _make_tok("其实都用错了方法", 3.3, 7.6),
                    _make_tok("。", 7.6, 7.9, 0.88),
                ],
            }
        ]
        cands = local_asr._extract_candidates(segs, total=12.0)
        self.assertEqual([t for t, _ in cands], [7.9])

    def test_extract_candidates_keeps_real_inter_segment_gap(self):
        segs = [
            {"start": 0.0, "end": 11.4, "text": "2016年的葱花", "tokens": []},
            {"start": 13.0, "end": 14.2, "text": "这还不是那葱吗", "tokens": []},
            {"start": 14.25, "end": 16.0, "text": "这葱还是很辣", "tokens": []},
        ]
        cands = local_asr._extract_candidates(segs, total=20.0)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0][1], "gap")
        self.assertAlmostEqual(cands[0][0], 12.92, places=2)

    def test_snap_to_energy_valley_hits_quiet_gap(self):
        sr = 16000
        samples = array.array("h")
        # 0.00-0.95 loud tone, 0.95-1.15 quiet valley, 1.15-2.00 loud tone
        for i in range(sr * 2):
            t = i / sr
            amp = 200 if 0.95 <= t < 1.15 else 16000
            samples.append(int(amp * math.sin(2 * math.pi * 440 * t)))
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "test.wav"
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples.tobytes())
            snapped = local_asr._snap_to_energy_valley(wav, 0.90)
            self.assertTrue(0.95 <= snapped <= 1.15, f"expected cut inside valley, got {snapped}")

    def test_snap_to_energy_valley_prefers_closer_valley(self):
        sr = 16000
        samples = array.array("h")
        # Near valley at 0.90-0.96 (amp=750), far slightly quieter valley at 1.12-1.18 (amp=700)
        for i in range(sr * 2):
            t = i / sr
            if 0.90 <= t < 0.96:
                amp = 750
            elif 1.12 <= t < 1.18:
                amp = 700
            else:
                amp = 16000
            samples.append(int(amp * math.sin(2 * math.pi * 440 * t)))
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "test.wav"
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(samples.tobytes())
            snapped = local_asr._snap_to_energy_valley(wav, 1.00)
            self.assertTrue(0.90 <= snapped <= 0.96, f"expected closer valley, got {snapped}")

    def test_speech_safe_cuts_routing(self):
        fake = Path("/tmp/fake.mp4")
        with patch.object(local_asr, "is_available", return_value=True), \
             patch.object(local_asr, "analyze_speech", return_value={"has_speech": True, "hallucinated": False, "cut_points": [4.1, 9.5], "segments": []}), \
             patch.object(remix_studio, "_pause_cut_points") as pause_mock:
            self.assertEqual(remix_studio._speech_safe_cuts(fake, 15.0), [0.0, 4.1, 9.5, 15.0])
            pause_mock.assert_not_called()

        with patch.object(local_asr, "is_available", return_value=True), \
             patch.object(local_asr, "analyze_speech", return_value={"has_speech": True, "hallucinated": False, "cut_points": [], "segments": [{"text": "连贯长句"}]}), \
             patch.object(remix_studio, "_pause_cut_points") as pause_mock:
            self.assertEqual(remix_studio._speech_safe_cuts(fake, 30.0), [0.0, 30.0])
            pause_mock.assert_not_called()

        with patch.object(local_asr, "is_available", return_value=True), \
             patch.object(local_asr, "analyze_speech", return_value={"has_speech": False, "hallucinated": True, "cut_points": [], "segments": []}), \
             patch.object(remix_studio, "_pause_cut_points", return_value=[6.2]) as pause_mock:
            self.assertEqual(remix_studio._speech_safe_cuts(fake, 15.0), [0.0, 6.2, 15.0])
            pause_mock.assert_called_once()

    def test_remix_studio_uses_speech_safe_cuts_without_forced_12s_split(self):
        src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("_speech_safe_cuts("), 3)  # def + import_cloud_video + _directory_clips
        self.assertNotIn("> 12:", src)
        self.assertNotIn("bounds[-1]+12", src)


if __name__ == "__main__":
    unittest.main()
