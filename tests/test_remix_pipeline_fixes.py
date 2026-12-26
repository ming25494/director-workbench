"""Regression tests for remix pipeline reliability: candidate preservation, ASR reuse, chunked VLM, and planning retry."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import remix_studio as r


class _FakeProc:
    returncode = 0
    stdout = "5.0"
    stderr = ""


class RemixPipelineFixesTests(unittest.TestCase):
    def test_directory_clips_preserves_all_clips_when_llm_returns_partial_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for idx in range(1, 3):
                (root / f"src_{idx}.mp4").write_bytes(b"fake")
            out_dir = root / "out"
            with patch.object(r, "OUT_DIR", out_dir), \
                 patch.object(r, "FFMPEG", "/usr/bin/ffmpeg"), \
                 patch.object(r, "_probe_duration", return_value=10.0), \
                 patch.object(r, "_speech_safe_cuts", return_value=[0.0, 5.0, 10.0]), \
                 patch.object(r, "run_process", return_value=_FakeProc()), \
                 patch.object(r, "_classify_slots", return_value={}), \
                 patch("backend.local_asr.transcribe_segments", return_value=[{"start": 0.0, "end": 4.0, "text": "测试口播"}]), \
                 patch.object(r, "call_llm", return_value=(True, '{"order":[2,1],"transitions":[{"from":2,"to":1,"relation":"延续","evidence":"ok"}],"endingReason":"自然结束"}', {})):
                ordered = r._directory_clips(root, "batch_partial", "测试思路")
        # 2 files * 2 cuts = 4 clips; partial order [2, 1] must NOT drop clips 3 and 4
        self.assertEqual(len(ordered), 4)

    def test_highlight_mode_reuses_full_video_asr_and_preserves_highlight_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "v1.mp4").write_bytes(b"fake")
            out_dir = root / "out"
            segs = [
                {"start": 0.0, "end": 6.0, "text": "普通保鲜袋容易串味。"},
                {"start": 6.0, "end": 12.0, "text": "换上铝箔锁鲜袋就不漏了。"},
            ]
            highlights = [
                {"start": 0.0, "end": 6.0, "hookType": "problem", "reason": "痛点抓人", "claim": "普通保鲜袋容易串味"},
                {"start": 6.0, "end": 12.0, "hookType": "demo", "reason": "演示锁鲜", "claim": "换上铝箔锁鲜袋就不漏"},
            ]
            with patch.object(r, "OUT_DIR", out_dir), \
                 patch.object(r, "FFMPEG", "/usr/bin/ffmpeg"), \
                 patch.object(r, "_probe_duration", return_value=12.0), \
                 patch.object(r, "run_process", return_value=_FakeProc()), \
                 patch.object(r, "_detect_highlight_windows", return_value=highlights), \
                 patch.object(r, "_classify_slots", return_value={}), \
                 patch("backend.local_asr.transcribe_segments", return_value=segs) as asr_mock, \
                 patch.object(r, "call_llm", return_value=(False, "", {})):
                ordered = r._directory_clips(root, "batch_hl", "测试思路", use_highlight=True)
        # Full-video ASR runs once (not 1 + 2 = 3 times)
        self.assertEqual(asr_mock.call_count, 1)
        self.assertEqual(len(ordered), 2)
        self.assertEqual(ordered[0]["hookType"], "problem")
        self.assertEqual(ordered[0]["claim"], "普通保鲜袋容易串味")
        self.assertIn("普通保鲜袋容易串味", ordered[0]["transcript"])
        self.assertEqual(ordered[1]["hookType"], "demo")

    def test_classify_slots_chunks_large_lists_into_batches_of_eight(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(10):
                p = Path(tmp) / f"c_{i}.mp4"
                p.write_bytes(b"fake")
                paths.append(p)

            def fake_run(cmd, **_kwargs):
                Path(cmd[-1]).write_bytes(b"jpg")
                return _FakeProc()

            calls = []

            def fake_llm(_sys, parts, **_kwargs):
                text_items = [p["text"] for p in parts if p.get("type") == "text" and p["text"].startswith("分镜序号")]
                calls.append(len(text_items))
                slots = [{"index": j + 1, "slot": "demo", "hookType": "demo", "claim": "ok", "visualEvidence": ["e"], "endingType": "收束", "confidence": 0.9} for j in range(len(text_items))]
                return True, json.dumps({"slots": slots}), {}

            with patch.object(r, "FFMPEG", "/usr/bin/ffmpeg"), \
                 patch.object(r, "_probe_duration", return_value=5.0), \
                 patch.object(r, "run_process", side_effect=fake_run), \
                 patch.object(r, "call_llm", side_effect=fake_llm):
                out = r._classify_slots(paths, "test", ["t"] * 10, detailed=True)
        self.assertEqual(calls, [8, 2])
        self.assertEqual(len(out), 10)
        self.assertFalse(list(Path(tmp).glob("*_semantic_*.jpg")))

    def test_diagnose_anchor_plan_returns_explicit_reject_reasons(self):
        clips = {
            "h": {"id": "h", "duration": 8.0},
            "m": {"id": "m", "duration": 10.0},
            "e": {"id": "e", "duration": 12.0},
        }
        bad_dur = {
            "clipIds": ["h", "m", "e"],
            "joins": [{"from": "h", "to": "m", "evidence": "a"}, {"from": "m", "to": "e", "evidence": "b"}],
            "endingReason": "收束",
        }
        plan, reason = r._diagnose_anchor_plan(bad_dur, "h", clips, set(), 10.0)
        self.assertIsNone(plan)
        self.assertIn("超出允许范围", reason)

        bad_anchor = dict(bad_dur, clipIds=["m", "h", "e"])
        plan, reason = r._diagnose_anchor_plan(bad_anchor, "h", clips, set(), 30.0)
        self.assertIsNone(plan)
        self.assertIn("首镜", reason)

    def test_directory_batch_retries_rejected_plan_and_succeeds(self):
        class _MemStore:
            def __init__(self):
                self.cols = {}

            def get_item(self, col, item_id):
                return self.cols.get(col, {}).get(item_id)

            def upsert_item(self, col, item, prefix=""):
                self.cols.setdefault(col, {})[item["id"]] = dict(item)
                return item

            def list_items(self, col):
                return list(self.cols.get(col, {}).values())

        mem = _MemStore()
        clips = [
            {"id": "c1", "sourceFileName": "s1.mp4", "slot": "hook", "hookType": "contrast", "duration": 8.0, "transcript": "之前总漏气", "claim": "痛点", "visualEvidence": ["v1"], "endingType": "承接", "confidence": 0.9},
            {"id": "c2", "sourceFileName": "s1.mp4", "slot": "demo", "hookType": "demo", "duration": 12.0, "transcript": "双筋密封不漏水", "claim": "演示", "visualEvidence": ["v2"], "endingType": "承接", "confidence": 0.9},
            {"id": "c3", "sourceFileName": "s1.mp4", "slot": "cta", "hookType": "offer", "duration": 10.0, "transcript": "现在点击下方下单", "claim": "促单", "visualEvidence": ["v3"], "endingType": "收束", "confidence": 0.9},
        ]
        llm_calls = {"n": 0}

        def fake_llm(sys_prompt, _parts, **_kwargs):
            llm_calls["n"] += 1
            if "叙事质检" in sys_prompt:
                return True, '{"pass":true,"opening":{"pass":true,"evidence":"抓人"},"joins":[{"from":"c1","to":"c2","pass":true,"evidence":"回应"},{"from":"c2","to":"c3","pass":true,"evidence":"收口"}],"ending":{"pass":true,"evidence":"明确CTA"}}', {}
            if llm_calls["n"] == 1:
                # First plan intentionally invalid (empty joins) to verify targeted retry
                return True, '{"plans":[{"clipIds":["c1","c2","c3"],"joins":[],"endingReason":""}]}', {}
            return True, '{"plans":[{"clipIds":["c1","c2","c3"],"joins":[{"from":"c1","to":"c2","relation":"因果","evidence":"痛点接演示"},{"from":"c2","to":"c3","relation":"因果","evidence":"演示接CTA"}],"endingReason":"明确CTA收束"}]}', {}

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with patch.object(r, "OUT_DIR", out), \
                 patch.object(r, "store", mem), \
                 patch.object(r, "_directory_clips", return_value=clips), \
                 patch.object(r, "call_llm", side_effect=fake_llm), \
                 patch.object(r, "_render_one", return_value={"index": 1, "mp4": "v_001.mp4", "srt": "v_001.srt", "draft": "v_001.zip", "timeline": "v_001.json", "duration": 30.0}), \
                 patch.object(r, "_probe_duration", return_value=30.0), \
                 patch("backend.compliance_audit.audit", return_value={"counts": {"high": 0}}):
                r._run_directory_batch("batch_retry", {"directory": tmp, "instruction": "test", "count": 1, "targetDuration": 30.0})
            saved = mem.get_item("remix_batches", "batch_retry")
        self.assertEqual(saved["status"], "done")
        self.assertEqual(saved["done"], 1)
        self.assertEqual(saved["selectedUniquePlanCount"], 1)


if __name__ == "__main__":
    unittest.main()
