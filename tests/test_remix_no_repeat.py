"""混剪分镜不重复使用的回归测试。"""
import unittest

from backend import remix_studio


class DedupePicksTests(unittest.TestCase):
    def _c(self, cid):
        return {"id": cid, "title": cid}

    def test_duplicate_clip_replaced_from_global_pool(self):
        a, b, c = self._c("A"), self._c("B"), self._c("C")
        pools = [[a, b], [a, c], [a]]  # 三槽位都含 A，第三槽位只有 A
        out = remix_studio._dedupe_picks([a, a, a], pools)
        ids = [x["id"] for x in out]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("A", ids)

    def test_no_duplicate_when_globally_enough(self):
        a, b, c = self._c("A"), self._c("B"), self._c("C")
        pools = [[a, b], [a, c], [a, b, c]]
        out = remix_studio._dedupe_picks([a, a, a], pools)
        self.assertEqual({x["id"] for x in out}, {"A", "B", "C"})

    def test_already_unique_unchanged(self):
        a, b, c = self._c("A"), self._c("B"), self._c("C")
        pools = [[a], [b], [c]]
        self.assertEqual([x["id"] for x in remix_studio._dedupe_picks([a, b, c], pools)], ["A", "B", "C"])


if __name__ == "__main__":
    unittest.main()
