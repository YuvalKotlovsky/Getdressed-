"""Reading state.json (see docs/DATA_FORMAT.md) and small image helpers."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from . import config


class DataError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_state(data_dir: Path) -> Dict[str, Any]:
    p = Path(data_dir) / "state.json"
    with open(p, "r", encoding="utf-8") as f:
        st = json.load(f)
    validate_state(st)
    return st


def validate_state(st: Dict[str, Any]) -> None:
    if st.get("schema_version") != config.SCHEMA_VERSION:
        raise DataError(f"unsupported schema_version {st.get('schema_version')!r}")
    ids = set()
    for g in st.get("garments", []):
        if g["id"] in ids:
            raise DataError(f"duplicate garment id {g['id']}")
        ids.add(g["id"])
        if g.get("category") not in config.CATEGORIES:
            raise DataError(f"garment {g['id']}: bad category {g.get('category')!r}")
    for j in st.get("judgments", []):
        if j.get("deleted"):
            continue
        for k in ("outfit_a", "outfit_b"):
            o = j[k]
            if not (1 <= len(o) <= 6) or len(set(o)) != len(o):
                raise DataError(f"judgment {j['id']}: bad {k}")
            for gid in o:
                if gid not in ids:
                    raise DataError(f"judgment {j['id']}: unknown garment {gid}")
        if j["choice"] not in config.CHOICES:
            raise DataError(f"judgment {j['id']}: bad choice {j['choice']!r}")
        if j["occasion"] not in config.OCCASIONS:
            raise DataError(f"judgment {j['id']}: bad occasion")
        if j["weather"]["band"] not in config.BANDS:
            raise DataError(f"judgment {j['id']}: bad weather band")
        if j.get("annotation_source") not in config.SOURCES:
            raise DataError(f"judgment {j['id']}: bad annotation_source")


def state_hash(data_dir: Path) -> str:
    return sha256_file(Path(data_dir) / "state.json")


def dhash_file(path: Path) -> str:
    """64-bit difference hash (9x8 grayscale), 16 hex chars. Needs Pillow."""
    from PIL import Image  # lazy

    with Image.open(path) as im:
        g = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        px = list(g.getdata())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if px[row * 9 + col] > px[row * 9 + col + 1] else 0)
    return f"{bits:016x}"


def hamming_hex(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def ensure_dhashes(garments: List[Dict[str, Any]], data_dir: Path) -> List[Dict[str, Any]]:
    """Return garment dicts (copies) with a dhash; compute with Pillow when missing in state."""
    out = []
    for g in garments:
        g = dict(g)
        if not g.get("dhash"):
            g["dhash"] = dhash_file(Path(data_dir) / g["file"])
        out.append(g)
    return out
