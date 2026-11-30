"""Image encoders. `HashEncoder` is a SYNTHETIC stand-in for pipeline tests only; `OpenClipEncoder` is the real one."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import List, Protocol, Sequence, runtime_checkable

import numpy as np

from . import config


@runtime_checkable
class Encoder(Protocol):
    name: str
    revision: str
    dim: int

    def encode_images(self, paths: Sequence[Path]) -> np.ndarray:
        """Return float32 array [N, dim], rows L2-normalised."""
        ...


def _l2(x: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return (x / np.maximum(n, 1e-12)).astype(np.float32)


class HashEncoder:
    """SYNTHETIC. Deterministic fake embedding, NOT a vision model. For pipeline/smoke tests only.

    dims 0..4 = mean R, G, B, saturation, brightness of the image (when Pillow is available), so the planted
    colour rule in fixtures is learnable; the remaining dims are small noise derived from the file bytes (sha256).
    """

    name = "SYNTHETIC-hash"
    revision = "synthetic-1"

    def __init__(self, dim: int = 32) -> None:
        if dim < 6:
            raise ValueError("dim must be >= 6")
        self.dim = dim

    def _features(self, path: Path) -> np.ndarray:
        f = np.zeros(5, dtype=np.float64)
        try:
            from PIL import Image  # lazy

            with Image.open(path) as im:
                arr = np.asarray(im.convert("RGB").resize((8, 8)), dtype=np.float64) / 255.0
            rgb = arr.reshape(-1, 3).mean(axis=0)
            f[:3] = rgb
            f[3] = float(rgb.max() - rgb.min())
            f[4] = float(rgb.mean())
        except Exception:  # Pillow missing or unreadable: only the hash part remains
            pass
        return f

    def encode_images(self, paths: Sequence[Path]) -> np.ndarray:
        out = np.zeros((len(paths), self.dim), dtype=np.float64)
        for i, p in enumerate(paths):
            data = Path(p).read_bytes()
            seed = int.from_bytes(hashlib.sha256(data).digest()[:8], "little")
            noise = np.random.default_rng(seed).standard_normal(self.dim - 5) * 0.05
            out[i, :5] = self._features(Path(p))
            out[i, 5:] = noise
        return _l2(out)


def pick_device() -> str:
    import torch  # lazy

    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class OpenClipEncoder:
    """open_clip model loaded as `hf-hub:<model_id>` at a pinned revision. fp32, eval mode, L2-normalised outputs.

    No network access unless the weights are not in the local Hugging Face cache. Refuses an unpinned revision
    (`REVISION_TO_PIN`) unless allow_unpinned=True.
    """

    def __init__(self, model_id: str | None = None, revision: str | None = None, batch_size: int = 16,
                 device: str | None = None, allow_unpinned: bool = False) -> None:
        self.model_id = model_id or config.model_id()
        self.revision = revision or config.model_revision()
        if self.model_id == config.UNSET_MODEL:
            raise RuntimeError("model.lock.json has no model_id yet (placeholder); the lead must set it")
        if self.revision == config.UNPINNED and not allow_unpinned:
            raise RuntimeError("model.lock.json revision is the placeholder REVISION_TO_PIN; pin it or pass allow_unpinned=True")
        self.name = self.model_id
        self.batch_size = batch_size
        self._device = device
        self._model = None
        self._preprocess = None
        self.dim = -1
        self.pin_warning = ""

    def _load(self) -> None:
        if self._model is not None:
            return
        import open_clip  # lazy
        import torch

        dev = self._device or pick_device()
        self._device = dev
        # Pin the revision: resolve the snapshot of exactly `revision` through huggingface_hub (served from the local
        # cache when present; network only if it is missing), then load that directory. UNVERIFIED against the
        # installed open_clip version: if "local-dir:" is not supported we fall back to plain `hf-hub:` (which follows
        # the cache's `main` ref) and record `pin_warning` so the run metadata shows the pin was NOT enforced.
        self.pin_warning = ""
        spec = f"hf-hub:{self.model_id}"
        if self.revision != config.UNPINNED:
            try:
                from huggingface_hub import snapshot_download

                local = snapshot_download(
                    self.model_id, revision=self.revision,
                    allow_patterns=["open_clip_config.json", "open_clip_model.safetensors"],  # ~0.8 GB; the repo is ~4 GB with duplicate .bin/ONNX copies
                )
                spec = f"local-dir:{local}"
            except Exception as e:  # noqa: BLE001
                self.pin_warning = f"snapshot at pinned revision unavailable ({type(e).__name__}); loaded hf-hub main"
        try:
            model, _, preprocess = open_clip.create_model_and_transforms(spec, precision="fp32", device=dev)
        except Exception as e:  # noqa: BLE001
            if spec.startswith("local-dir:"):
                self.pin_warning = f"local-dir load failed ({type(e).__name__}); loaded hf-hub main, revision NOT enforced"
                model, _, preprocess = open_clip.create_model_and_transforms(f"hf-hub:{self.model_id}", precision="fp32", device=dev)
            else:
                raise
        model.eval()
        self._model, self._preprocess = model, preprocess
        with torch.no_grad():
            d = int(model.encode_image(torch.zeros(1, 3, *self._image_size(preprocess), device=dev)).shape[-1])
        self.dim = d

    @staticmethod
    def _image_size(preprocess) -> tuple:
        for t in getattr(preprocess, "transforms", []):
            size = getattr(t, "size", None)
            if size is not None:
                return (size, size) if isinstance(size, int) else tuple(size)
        return (224, 224)

    def encode_images(self, paths: Sequence[Path]) -> np.ndarray:
        import torch
        from PIL import Image

        self._load()
        assert self._model is not None and self._preprocess is not None
        outs: List[np.ndarray] = []
        with torch.no_grad():
            for i in range(0, len(paths), self.batch_size):
                batch = []
                for p in paths[i:i + self.batch_size]:
                    with Image.open(p) as im:
                        batch.append(self._preprocess(im.convert("RGB")))
                x = torch.stack(batch).to(self._device)
                f = self._model.encode_image(x).float()
                f = f / f.norm(dim=-1, keepdim=True).clamp_min(1e-12)
                outs.append(f.cpu().numpy())
        return np.concatenate(outs, axis=0).astype(np.float32) if outs else np.zeros((0, self.dim), np.float32)
