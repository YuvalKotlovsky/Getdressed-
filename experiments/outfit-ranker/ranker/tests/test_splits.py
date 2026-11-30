import unittest

from ranker import splits
from ranker.tests.helpers import garment, jd, needs_numpy  # noqa: F401  (numpy not needed here but keeps import order)


class Canonical(unittest.TestCase):
    def test_swapped_duplicate_merged_and_flipped(self):
        js = [jd(1, ["a", "b"], ["c", "d"], "a"), jd(2, ["d", "c"], ["b", "a"], "b")]  # same comparison, swapped, same preference
        recs, rep = splits.canonicalise(js)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["n_repeats"], 2)
        self.assertEqual(rep["merged_repeats"], 1)
        w, l = splits.winner_loser(recs[0])
        self.assertEqual(sorted(w), ["a", "b"])

    def test_conflicting_repeat_excluded_and_counted(self):
        js = [jd(1, ["a"], ["b"], "a"), jd(2, ["b"], ["a"], "a")]  # prefers a, then prefers b
        recs, rep = splits.canonicalise(js)
        self.assertEqual(recs, [])
        self.assertEqual(rep["conflicting_repeats_excluded"], 1)

    def test_context_is_part_of_key(self):
        js = [jd(1, ["a"], ["b"], "a", occ="work"), jd(2, ["a"], ["b"], "b", occ="casual"), jd(3, ["a"], ["b"], "b", band="cold"), jd(4, ["a"], ["b"], "b", rain=True)]
        recs, rep = splits.canonicalise(js)
        self.assertEqual(len(recs), 4)
        self.assertEqual(rep["conflicting_repeats_excluded"], 0)

    def test_mixed_tie_and_decisive_excluded_separately(self):
        recs, rep = splits.canonicalise([jd(1, ["a"], ["b"], "tie"), jd(2, ["a"], ["b"], "a")])
        self.assertEqual(recs, [])
        self.assertEqual(rep["mixed_repeats_excluded"], 1)

    def test_identical_outfits_dropped(self):
        recs, rep = splits.canonicalise([jd(1, ["a", "b"], ["b", "a"], "tie")])
        self.assertEqual((recs, rep["identical_outfit_pairs_dropped"]), ([], 1))


class Sources(unittest.TestCase):
    def st(self, *js):
        return {"judgments": list(js)}

    def test_deleted_ignored(self):
        sel, label = splits.select_judgments(self.st(jd(1, ["a"], ["b"], "a"), jd(2, ["a"], ["c"], "a", deleted=True)))
        self.assertEqual(len(sel), 1)

    def test_mixed_sources_refused_without_explicit_source(self):
        s = self.st(jd(1, ["a"], ["b"], "a"), jd(2, ["a"], ["b"], "a", source="user_personal", annotator="user:me"))
        with self.assertRaises(splits.SourceError):
            splits.select_judgments(s)
        sel, _ = splits.select_judgments(s, "editorial")
        self.assertEqual(len(sel), 1)

    def test_synthetic_requires_flag_and_is_labelled(self):
        s = self.st(jd(1, ["a"], ["b"], "a", source="synthetic"))
        with self.assertRaises(splits.SourceError):
            splits.select_judgments(s)
        sel, label = splits.select_judgments(s, allow_synthetic_only=True)
        self.assertEqual(label, "SYNTHETIC")

    def test_synthetic_never_mixed_even_with_flag(self):
        s = self.st(jd(1, ["a"], ["b"], "a", source="synthetic"), jd(2, ["a"], ["b"], "a"))
        with self.assertRaises(splits.SourceError):
            splits.select_judgments(s, allow_synthetic_only=True)


def make_state(n=40):
    gs = [garment(f"g{i}", dhash=f"{(1 << i) - 1 if i < 63 else 0:016x}", sha=f"sha{i}") for i in range(n)]
    return {"garments": gs}


class Clusters(unittest.TestCase):
    def test_exact_sha_and_near_dup_merge(self):
        gs = [garment("a", sha="same", dhash="ffff000000000000"), garment("b", sha="same", dhash="0000ffff00000000"),
              garment("c", sha="c", dhash="ffff000000000001"), garment("d", sha="d", dhash="00ff00ff00ff00ff")]
        cl = splits.cluster_garments(gs)
        self.assertIn(["a", "b", "c"], cl)
        self.assertIn(["d"], cl)

    def test_hamming_threshold(self):
        near = [garment("a", dhash="0000000000000000"), garment("b", dhash="000000000000003f")]   # 6 bits
        far = [garment("a", dhash="0000000000000000"), garment("b", dhash="000000000000007f")]    # 7 bits
        self.assertEqual(len(splits.cluster_garments(near)), 1)
        self.assertEqual(len(splits.cluster_garments(far)), 2)

    def test_pool_merges(self):
        gs = [garment("a", pool="p", dhash="0" * 16), garment("b", pool="p", dhash="f" * 16), garment("c", dhash="0f0f0f0f0f0f0f0f")]
        self.assertEqual(len(splits.cluster_garments(gs)), 2)


def pooled_state(pools=10, per=6):
    import random

    rng = random.Random(1)
    gs = []
    for p in range(pools):
        for k in range(per):
            gs.append(garment(f"g{p}_{k}", sha=f"s{p}_{k}", dhash=f"{rng.getrandbits(64):016x}", pool=f"p{p}"))
    js = []
    n = 0
    for p in range(pools):
        for _ in range(30):
            ids = [f"g{p}_{k}" for k in range(per)]
            rng.shuffle(ids)
            n += 1
            js.append(jd(n, ids[:2], ids[2:4], rng.choice("ab")))
    # straddling judgments between pool 0 and pool 1
    js.append(jd(9990, ["g0_0", "g1_0"], ["g0_1", "g1_1"], "a"))
    return {"garments": gs, "judgments": js}


class Build(unittest.TestCase):
    def test_disjoint_audit_ok_and_straddle_counted(self):
        st = pooled_state()
        sp = splits.build_split(st, st["judgments"], seed=3, label="X")
        self.assertTrue(sp["audit"]["ok"], sp["audit"]["violations"])
        gs = sp["garment_split"]
        for s, recs in sp["records"].items():
            for r in recs:
                self.assertEqual({gs[g] for g in r["a"] + r["b"]}, {s})
        # pool-level assignment: the straddling judgment (pool0+pool1 garments) is only dropped if the pools differ in split
        total = sum(len(v) for v in sp["records"].values()) + sp["report"]["dropped_straddling"]
        self.assertEqual(total, sp["report"]["comparisons"])

    def test_deterministic_and_seed_changes(self):
        st = pooled_state()
        a = splits.build_split(st, st["judgments"], seed=1)["garment_split"]
        b = splits.build_split(st, st["judgments"], seed=1)["garment_split"]
        c = splits.build_split(st, st["judgments"], seed=2)["garment_split"]
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_too_small_flagged_not_meaningful(self):
        st = pooled_state()
        sp = splits.build_split(st, st["judgments"], seed=1)
        self.assertFalse(sp["report"]["meaningfulness"]["meaningful"])
        self.assertTrue(any("decisive" in r for r in sp["report"]["meaningfulness"]["reasons"]))

    def test_meaningful_when_large(self):
        counts = {"train": {"decisive": 100}, "val": {"decisive": 10}, "test": {"decisive": 50}}
        self.assertTrue(splits.meaningfulness(counts)["meaningful"])
        counts["test"]["decisive"] = 49
        self.assertFalse(splits.meaningfulness(counts)["meaningful"])


class Leakage(unittest.TestCase):
    def setUp(self):
        st = pooled_state()
        self.st = st
        self.sp = splits.build_split(st, st["judgments"], seed=1)

    def test_catches_garment_moved_across_splits(self):
        sp = {**self.sp, "garment_split": dict(self.sp["garment_split"])}
        some = next(r for r in sp["records"]["test"])
        victim = some["a"][0]
        sp["garment_split"][victim] = "train"
        audit = splits.audit_leakage(self.st["garments"], sp)
        self.assertFalse(audit["ok"])

    def test_catches_near_duplicate_across_splits_even_if_clusters_lie(self):
        st = pooled_state()
        gs = list(st["garments"])
        gs.append(garment("dup", sha="other", dhash=gs[0]["dhash"], pool="pdup"))  # near-dup of g0_0 in another pool
        sp = splits.build_split({"garments": gs}, st["judgments"], seed=1)
        self.assertTrue(sp["audit"]["ok"])  # clustering merged them
        lying = {**sp, "garment_split": dict(sp["garment_split"])}
        other = "val" if sp["garment_split"]["g0_0"] != "val" else "test"
        lying["garment_split"]["dup"] = other
        lying["clusters"] = [[g] for g in lying["garment_split"]]  # pretend no clustering happened
        audit = splits.audit_leakage(gs, lying)
        self.assertFalse(audit["ok"])
        self.assertTrue(any("near-duplicate" in v for v in audit["violations"]))

    def test_catches_shared_sha(self):
        gs = [dict(g) for g in self.st["garments"]]
        a, b = gs[0], next(g for g in gs if self.sp["garment_split"][g["id"]] != self.sp["garment_split"][gs[0]["id"]])
        b["sha256"] = a["sha256"]
        audit = splits.audit_leakage(gs, self.sp)
        self.assertFalse(audit["ok"])


if __name__ == "__main__":
    unittest.main()
