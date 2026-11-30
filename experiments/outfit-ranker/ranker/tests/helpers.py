import unittest


def _have(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


HAVE_NUMPY, HAVE_PIL, HAVE_TORCH = _have("numpy"), _have("PIL"), _have("torch")
needs_numpy = unittest.skipUnless(HAVE_NUMPY, "numpy missing")
needs_pil = unittest.skipUnless(HAVE_NUMPY and HAVE_PIL, "Pillow/numpy missing")
needs_torch = unittest.skipUnless(HAVE_NUMPY and HAVE_TORCH, "torch/numpy missing")


def jd(i, a, b, choice, occ="casual", band="mild", rain=False, source="editorial", deleted=False, annotator="editorial"):
    return {"id": f"j{i}", "outfit_a": a, "outfit_b": b, "choice": choice, "occasion": occ,
            "weather": {"band": band, "rain": rain}, "annotation_source": source, "annotator_id": annotator, "deleted": deleted}


def garment(gid, cat="top", sha=None, dhash="0000000000000000", color=None, pool=None):
    g = {"id": gid, "category": cat, "sha256": sha or gid, "dhash": dhash, "color": color, "file": f"photos/{gid}.jpg"}
    if pool:
        g["pool"] = pool
    return g
