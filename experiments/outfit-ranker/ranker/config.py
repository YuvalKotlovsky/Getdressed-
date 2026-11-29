"""Constants and paths. No private data is ever written into the repository: everything goes under WMW_DATA_DIR."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

SCHEMA_VERSION = 1

CATEGORIES: List[str] = ["top", "bottom", "dress", "shoes", "outerwear", "activewear"]
OCCASIONS: List[str] = ["work", "evening", "casual", "workout", "formal"]
BANDS: List[str] = ["hot", "mild", "cold"]
CHOICES: List[str] = ["a", "b", "tie", "neither"]
SOURCES: List[str] = ["editorial", "user_personal", "synthetic"]

# Split / evaluation settings
SPLIT_RATIOS = (0.70, 0.15, 0.15)
DHASH_MAX_HAMMING = 6
MIN_TRAIN_DECISIVE = 100
MIN_TEST_DECISIVE = 50
BOOTSTRAP_RESAMPLES = 1000
DEFAULT_SEED = 0

# Model
MAX_PARAMS = 1_000_000

MODEL_LOCK_PATH = Path(__file__).with_name("model.lock.json")
UNPINNED = "REVISION_TO_PIN"
UNSET_MODEL = "MODEL_ID_TO_SET"


def load_model_lock(path: Path = MODEL_LOCK_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def model_id() -> str:
    return str(load_model_lock()["model_id"])


def model_revision() -> str:
    return str(load_model_lock()["revision"])


def data_dir(override: str | os.PathLike | None = None) -> Path:
    if override:
        return Path(override).expanduser()
    env = os.environ.get("WMW_DATA_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / "WearMyWeekData" / "outfit-ranker"


def cache_dir(dd: Path) -> Path:
    return dd / "cache"


def runs_dir(dd: Path) -> Path:
    return dd / "runs"
