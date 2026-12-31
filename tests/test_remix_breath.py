"""原声混剪完整气口：不压缩时长、不变速、不补静音的回归测试。"""
import unittest
from pathlib import Path

from backend import remix_studio

ROOT = Path(__file__).resolve().parents[1]


class SourceAudioBreathTests(unittest.TestCase):
    def setUp(self):
        self.src = (ROOT / "backend" / "remix_studio.py").read_text(encoding="utf-8")

    def test_source_mode_uses_real_duration(self):
        # 原声模式用 _probe_duration 取源素材真实时长，不按目标时长比例压缩
        self.assertIn("if use_source_audio and not use_tts:", self.src)
        self.assertIn("real=_probe_duration(_media_path(c[\"mediaPath\"]))", self.src)
        self.assertIn("durations.append(round(real,3))", self.src)

    def test_source_mode_disables_speed_change(self):
        # 原声模式 speed 固定 1.0，不做随机变速
        self.assertIn("speed=1.0 if (voice_locked or (use_source_audio and not use_tts))", self.src)

    def test_source_mode_no_tpad_clone(self):
        # 不再用 tpad=clone 补静帧（段尾停顿的来源）
        self.assertNotIn("tpad=stop_mode=clone", self.src)

    def test_source_audio_no_atempo_no_apad(self):
        # 原声分支：atrim 到真实时长，不做 atempo/apad
        self.assertIn('if speed==1.0:', self.src)
        self.assertIn('af=f"atrim=duration={dur},loudnorm=I=-14:TP=-1.5:LRA=11"', self.src)

    def test_tts_mode_still_uses_voice_duration(self):
        # TTS 模式保持原逻辑：口播时长定段长
        self.assertIn("vd=voice_durs[n] if n < len(voice_durs) else 0.0", self.src)
        self.assertIn("base = (vd + 0.3)", self.src)


    def test_source_audio_has_crossfade(self):
        # 原声模式相邻段做 60ms 交叉淡化，消除切点音量突变
        self.assertIn("AUDIO_XFADE=0.03", self.src)
        self.assertIn("if use_source_audio and total>1:", self.src)
        self.assertIn("afade=t=in:st=0", self.src)
        self.assertIn("afade=t=out", self.src)
        # 后段提前 AUDIO_XFADE 开始，保证总时长不偏移
        self.assertIn("cursor+=dur", self.src)


if __name__ == "__main__":
    unittest.main()
