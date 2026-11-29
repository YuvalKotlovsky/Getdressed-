import tempfile
import unittest
from pathlib import Path

from ranker.tests.helpers import needs_pil, needs_torch


@needs_torch
class LossHandling(unittest.TestCase):
    def setUp(self):
        import torch

        self.t = torch
        self.z = torch.zeros(0)

    def terms(self, sw=None, sl=None, ta=None, tb=None, al=None, ay=None, tw=1.0, aw=1.0):
        from ranker.train import loss_terms

        z = self.z
        T = self.t.tensor
        return loss_terms(T(sw) if sw is not None else z, T(sl) if sl is not None else z, T(ta) if ta is not None else z,
                          T(tb) if tb is not None else z, T(al) if al is not None else z, T(ay) if ay is not None else z, tw, aw)

    def test_bradley_terry_prefers_winner_higher(self):
        good = self.terms(sw=[2.0], sl=[0.0])["bt"]
        bad = self.terms(sw=[0.0], sl=[2.0])["bt"]
        self.assertLess(float(good), float(bad))
        self.assertAlmostEqual(float(self.terms(sw=[0.0], sl=[0.0])["bt"]), 0.6931, places=3)

    def test_tie_term_only_pulls_scores_together_and_has_no_decisive_effect(self):
        t = self.terms(ta=[3.0], tb=[1.0])
        self.assertAlmostEqual(float(t["tie"]), 4.0)
        self.assertEqual(float(t["bt"]), 0.0)
        self.assertEqual(float(t["accept"]), 0.0)
        self.assertEqual(float(self.terms(ta=[1.0], tb=[1.0])["tie"]), 0.0)

    def test_tie_weight_scales_total(self):
        a = self.terms(ta=[3.0], tb=[1.0], tw=0.0)["total"]
        b = self.terms(ta=[3.0], tb=[1.0], tw=0.5)["total"]
        self.assertEqual(float(a), 0.0)
        self.assertAlmostEqual(float(b), 2.0)

    def test_neither_negative_and_tie_positive_for_acceptability(self):
        pos_ok = self.terms(al=[5.0], ay=[1.0])["accept"]
        pos_bad = self.terms(al=[-5.0], ay=[1.0])["accept"]
        neg_ok = self.terms(al=[-5.0], ay=[0.0])["accept"]
        neg_bad = self.terms(al=[5.0], ay=[0.0])["accept"]
        self.assertLess(float(pos_ok), float(pos_bad))
        self.assertLess(float(neg_ok), float(neg_bad))

    def test_collect_routes_choices(self):
        from ranker.train import collect

        base = {"occasion": "work", "band": "mild", "rain": False}
        recs = [{**base, "a": ["x"], "b": ["y"], "outcome": "b"}, {**base, "a": ["x"], "b": ["z"], "outcome": "tie"},
                {**base, "a": ["p"], "b": ["q"], "outcome": "neither"}]
        c = collect(recs)
        self.assertEqual([o["ids"] for o in c["win"]], [["y"]])
        self.assertEqual([o["ids"] for o in c["lose"]], [["x"]])
        self.assertEqual(len(c["tie_a"]), 1)
        self.assertEqual(c["acc_y"], [1.0, 1.0, 0.0, 0.0])  # tie -> 2 positives, neither -> 2 negatives, decisive adds nothing

    def test_pair_accuracy_ties_half(self):
        import numpy as np

        from ranker.train import pair_accuracy

        self.assertEqual(pair_accuracy(np.array([1.0, 1.0]), np.array([0.0, 1.0])), 0.75)


@needs_torch
class ModelShape(unittest.TestCase):
    def test_permutation_invariant_and_small(self):
        import numpy as np
        import torch

        from ranker.model import OutfitScorer, count_params, encode_outfits
        from ranker import config

        rng = np.random.default_rng(0)
        emb = {k: rng.standard_normal(16).astype(np.float32) for k in "abc"}
        gar = {"a": {"category": "top"}, "b": {"category": "bottom"}, "c": {"category": "shoes"}}
        m = OutfitScorer(16, 32, 32, dropout=0.0).eval()
        o1 = encode_outfits([{"ids": ["a", "b", "c"], "occasion": "work", "band": "cold", "rain": True}], emb, gar, 16)
        o2 = encode_outfits([{"ids": ["c", "a", "b"], "occasion": "work", "band": "cold", "rain": True}], emb, gar, 16)
        s1, a1 = m(*(o1[k] for k in ("E", "C", "M", "X")))
        s2, a2 = m(*(o2[k] for k in ("E", "C", "M", "X")))
        self.assertTrue(torch.allclose(s1, s2, atol=1e-6))
        self.assertTrue(torch.allclose(a1, a2, atol=1e-6))
        self.assertLess(count_params(OutfitScorer(1152, 64, 64)), config.MAX_PARAMS)

    def test_context_changes_score(self):
        import numpy as np
        import torch

        from ranker.model import OutfitScorer, encode_outfits

        torch.manual_seed(0)
        emb = {"a": np.ones(8, dtype=np.float32)}
        gar = {"a": {"category": "top"}}
        m = OutfitScorer(8, 16, 16, dropout=0.0).eval()
        x = [{"ids": ["a"], "occasion": o, "band": "mild", "rain": False} for o in ("work", "workout")]
        t = encode_outfits(x, emb, gar, 8)
        s, _ = m(*(t[k] for k in ("E", "C", "M", "X")))
        self.assertNotAlmostEqual(float(s[0]), float(s[1]), places=5)


@needs_pil
class Pipeline(unittest.TestCase):
    def test_hash_encoder_deterministic_normalised(self):
        import numpy as np
        from PIL import Image

        from ranker.encoders import HashEncoder

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.jpg"
            Image.new("RGB", (20, 20), (200, 30, 30)).save(p)
            e = HashEncoder(16)
            a, b = e.encode_images([p]), e.encode_images([p])
            self.assertTrue(np.array_equal(a, b))
            self.assertAlmostEqual(float(np.linalg.norm(a[0])), 1.0, places=5)
            self.assertIn("SYNTHETIC", e.name)

    def test_embedding_cache_is_incremental(self):
        from PIL import Image

        from ranker.embeddings import extract
        from ranker.encoders import HashEncoder

        class Counting(HashEncoder):
            calls = 0

            def encode_images(self, paths):
                Counting.calls += len(paths)
                return super().encode_images(paths)

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "photos").mkdir()
            gs = []
            for i, col in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
                Image.new("RGB", (16, 16), col).save(d / "photos" / f"{i}.jpg")
                from ranker.data import sha256_file

                gs.append({"id": f"g{i}", "file": f"photos/{i}.jpg", "sha256": sha256_file(d / "photos" / f"{i}.jpg")})
            e = Counting(16)
            v1, s1 = extract(gs[:2], d, e)
            self.assertEqual((s1["encoded"], Counting.calls), (2, 2))
            v2, s2 = extract(gs, d, e)
            self.assertEqual((s2["encoded"], s2["from_cache"], Counting.calls), (1, 2, 3))
            self.assertIn("peak_rss_mb", s2)

    def test_synthetic_generator_refuses_repo_dir(self):
        from fixtures.make_synthetic import ROOT, make

        with self.assertRaises(SystemExit):
            make(ROOT / "ranker" / "tmp_should_not_exist")

    @needs_torch
    def test_smoke_end_to_end_learns_planted_rule_on_heldout_garments(self):
        from ranker import cli

        self.assertEqual(cli.main(["smoke", "--epochs", "120"]), 0)

    @needs_torch
    def test_real_split_refuses_synthetic_without_flag(self):
        from fixtures.make_synthetic import make
        from ranker import cli

        with tempfile.TemporaryDirectory() as d:
            make(Path(d) / "data")
            self.assertEqual(cli.main(["split", "--data-dir", str(Path(d) / "data")]), 2)
            self.assertEqual(cli.main(["split", "--data-dir", str(Path(d) / "data"), "--allow-synthetic-only"]), 0)


if __name__ == "__main__":
    unittest.main()
