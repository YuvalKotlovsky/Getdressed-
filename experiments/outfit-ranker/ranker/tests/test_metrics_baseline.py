import unittest

from ranker.tests.helpers import needs_numpy


@needs_numpy
class Metrics(unittest.TestCase):
    def test_pair_correct_ties_half(self):
        from ranker.metrics import pair_correct

        self.assertEqual(list(pair_correct([2, 1, 1], [1, 2, 1])), [1.0, 0.0, 0.5])

    def test_bootstrap_ci_brackets_mean_and_is_seeded(self):
        from ranker.metrics import bootstrap_ci

        v = [1] * 30 + [0] * 20
        a, b = bootstrap_ci(v, seed=1), bootstrap_ci(v, seed=1)
        self.assertEqual(a, b)
        self.assertAlmostEqual(a["mean"], 0.6)
        self.assertLess(a["lo"], 0.6)
        self.assertGreater(a["hi"], 0.6)
        self.assertGreater(a["hi"] - a["lo"], 0.05)  # small n => wide interval

    def test_bootstrap_empty(self):
        from ranker.metrics import bootstrap_ci

        self.assertIsNone(bootstrap_ci([])["mean"])

    def test_auc(self):
        from ranker.metrics import auc

        self.assertEqual(auc([3, 4], [1, 2]), 1.0)
        self.assertEqual(auc([1], [1]), 0.5)
        self.assertIsNone(auc([], [1]))


@needs_numpy
class Baselines(unittest.TestCase):
    G = {
        "t": {"id": "t", "category": "top", "color": "White"}, "b": {"id": "b", "category": "bottom", "color": "navy blue"},
        "s": {"id": "s", "category": "shoes", "color": "black"}, "d": {"id": "d", "category": "dress", "color": "red"},
        "t2": {"id": "t2", "category": "top", "color": None}, "w": {"id": "w", "category": "activewear", "color": "pink"},
    }

    def test_color_mapping(self):
        from ranker.baseline import map_color

        self.assertEqual(map_color("White"), "white")
        self.assertEqual(map_color("navy blue"), "navy")
        self.assertEqual(map_color(None), "")
        self.assertEqual(map_color("zzz"), "")

    def test_category_prior(self):
        from ranker.baseline import CategoryPriorBaseline

        c = CategoryPriorBaseline(self.G)
        self.assertGreater(c.score_one(["t", "b", "s"], "casual"), c.score_one(["t", "b"], "casual"))
        self.assertLess(c.score_one(["t", "t2", "b", "s"], "casual"), c.score_one(["t", "b", "s"], "casual"))
        self.assertGreater(c.score_one(["w"], "workout"), c.score_one(["w"], "work"))

    def test_random_deterministic_and_order_invariant(self):
        from ranker.baseline import RandomBaseline

        r = RandomBaseline(5)
        q1 = {"ids": ["t", "b"], "occasion": "work", "band": "mild"}
        q2 = {"ids": ["b", "t"], "occasion": "work", "band": "mild"}
        self.assertEqual(r.score_many([q1])[0], r.score_many([q2])[0])
        self.assertNotEqual(r.score_many([q1])[0], RandomBaseline(6).score_many([q1])[0])

    def test_ts_bridge_scores_with_real_app_logic(self):
        from ranker.baseline import BaselineUnavailable, TsBaseline

        try:
            ts = TsBaseline(self.G)
        except BaselineUnavailable as e:
            self.skipTest(str(e))
        reqs = [
            {"ids": ["t", "b", "s"], "occasion": "casual", "band": "mild"},   # eligible complete outfit -> exact app score
            {"ids": ["b", "t", "s"], "occasion": "casual", "band": "mild"},   # same set, other order
            {"ids": ["t", "b"], "occasion": "casual", "band": "mild"},        # incomplete -> penalised
            {"ids": ["d", "s"], "occasion": "formal", "band": "cold"},        # default tags are not formal -> penalised
        ]
        try:
            sc = ts.score_many(reqs)
        except BaselineUnavailable as e:
            self.skipTest(str(e))
        self.assertAlmostEqual(sc[0], sc[1])
        self.assertGreater(sc[0], sc[2])
        self.assertEqual(ts.modes.get("exact"), 2)  # requests 0 and 1 (different id order = different memo key)
        self.assertEqual(sc[0], ts.score_many(reqs[:1])[0])  # deterministic / memoised


if __name__ == "__main__":
    unittest.main()
