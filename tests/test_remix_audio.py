"""混剪默认使用原素材音频、TTS 互斥的回归测试。"""
import unittest
from unittest.mock import patch
from pathlib import Path

from backend import remix_studio


class AudioModeTests(unittest.TestCase):
    def test_defaults_to_source_audio(self):
        # 未传任何开关时，默认直接用原素材音频，不启用 TTS
        with patch.object(remix_studio.shutil, "which", return_value="/bin/say"):
            mute, src, tts = remix_studio._audio_mode({})
        self.assertFalse(mute)
        self.assertTrue(src)
        self.assertFalse(tts)

    def test_explicit_source_audio_off_enables_tts_when_requested(self):
        with patch.object(remix_studio.shutil, "which", return_value="/bin/say"):
            mute, src, tts = remix_studio._audio_mode({"useSourceAudio": False, "useTts": True})
        self.assertFalse(src)
        self.assertTrue(tts)

    def test_source_audio_on_overrides_tts(self):
        # 两个都勾选时原声优先，TTS 不启用（前端也做互斥）
        with patch.object(remix_studio.shutil, "which", return_value="/bin/say"):
            mute, src, tts = remix_studio._audio_mode({"useSourceAudio": True, "useTts": True})
        self.assertTrue(src)
        self.assertFalse(tts)

    def test_tts_without_engine_falls_back_to_source_audio(self):
        with patch.object(remix_studio.shutil, "which", return_value=None):
            mute, src, tts = remix_studio._audio_mode({"useSourceAudio": False, "useTts": True})
        self.assertFalse(src)
        self.assertFalse(tts)


    def test_mute_output_is_respected(self):
        with patch.object(remix_studio.shutil, "which", return_value="/bin/say"):
            mute, src, tts = remix_studio._audio_mode({"muteOutput": True, "useSourceAudio": True, "useTts": True})
        self.assertTrue(mute)
        # 静音时音源选择已无实际意义，但保持默认值不被 TTS 覆盖
        self.assertTrue(src)
        self.assertFalse(tts)

    def test_mute_output_without_flag_is_false(self):
        mute, _, _ = remix_studio._audio_mode({})
        self.assertFalse(mute)


class FrontendAudioWiringTests(unittest.TestCase):
    def test_both_generators_pass_use_source_audio(self):
        root = Path(__file__).resolve().parents[1]
        js = (root / "web" / "app.js").read_text(encoding="utf-8")
        html = (root / "web" / "index.html").read_text(encoding="utf-8")
        # 配音定长开启时由 voiceLocked 接管音频，否则沿用原声勾选
        self.assertEqual(js.count("useSourceAudio:$('remixVoiceLocked')?.checked===true?false:$('remixSourceAudio')?.checked!==false"), 2)
        self.assertEqual(js.count("voiceLocked:$('remixVoiceLocked')?.checked===true"), 2)
        self.assertIn('id="remixSourceAudio" checked', html)
        self.assertIn("remixSourceAudio')?.addEventListener('change'", js)
        self.assertEqual(js.count("muteOutput:$('remixMuteOutput')?.checked===true"), 2)
        self.assertIn('id="remixMuteOutput"', html)


if __name__ == "__main__":
    unittest.main()
