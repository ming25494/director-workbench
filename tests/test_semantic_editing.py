import unittest
from unittest.mock import patch

from backend.remix_studio import _review_semantic_plan


class SemanticEditingTests(unittest.TestCase):
    def setUp(self):
        self.picks = [
            {"id": "a", "transcript": "以前冻肉解冻后没肉味。", "slot": "pain", "claim": "冻坏肉", "visualEvidence": ["肉"], "endingType": "收束", "confidence": .9},
            {"id": "b", "transcript": "现在用锁鲜袋密封保存，解冻后依然新鲜。", "slot": "demo", "claim": "锁鲜保存", "visualEvidence": ["密封袋"], "endingType": "收束", "confidence": .9},
        ]

    @patch("backend.remix_studio.call_llm")
    def test_reviewer_requires_opening_join_and_ending_evidence(self, call):
        call.return_value = (True, '{"pass":true,"reason":"前后连贯","opening":{"pass":true,"evidence":"痛点可独立理解"},"joins":[{"from":"a","to":"b","pass":true,"evidence":"前段冻肉问题由后段锁鲜方案回应"}],"ending":{"pass":true,"evidence":"方案结果闭合"}}', None)
        self.assertTrue(_review_semantic_plan(self.picks, "")["pass"])
        call.return_value = (True, '{"pass":true,"opening":{"pass":true},"joins":[],"ending":{"pass":true}}', None)
        self.assertFalse(_review_semantic_plan(self.picks, "")["pass"])

    def test_missing_content_evidence_fails_closed_without_ai_call(self):
        with patch("backend.remix_studio.call_llm") as call:
            result = _review_semantic_plan([{"id": "x", "confidence": .2}], "")
        self.assertFalse(result["pass"])
        call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
