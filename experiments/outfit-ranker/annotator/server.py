#!/usr/bin/env python3
"""Local annotation server for the outfit-ranker experiment.

Standard library only (Pillow or macOS `sips` are used for images if present).
Binds to 127.0.0.1. Data lives in WMW_DATA_DIR (default ~/WearMyWeekData/outfit-ranker),
never inside the repository. Data contract: ../docs/DATA_FORMAT.md (schema_version 1).

    python3 experiments/outfit-ranker/annotator/server.py [--port 8765]
"""
import argparse
import copy
import datetime
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:  # optional
    from PIL import Image, ImageOps
    HAVE_PIL = True
except Exception:  # pragma: no cover - depends on environment
    HAVE_PIL = False

SIPS = shutil.which("sips")

SCHEMA_VERSION = 1
HERE = Path(__file__).resolve().parent
MAX_UPLOAD = 15 * 1024 * 1024
MAX_JSON = 1024 * 1024
MAX_EDGE = 1400
MAX_PIXELS = 120_000_000
NEAR_DUP_DISTANCE = 6  # of 64 bits

CATEGORIES = ["top", "bottom", "dress", "shoes", "outerwear", "activewear"]
OCCASIONS = ["work", "evening", "casual", "workout", "formal"]
BANDS = ["hot", "mild", "cold"]
CHOICES = ["a", "b", "tie", "neither"]
ASOURCES = ["editorial", "user_personal", "synthetic"]
GSOURCES = ["user_photo", "polyvore", "synthetic"]
REASONS = ["colors_match", "colors_clash", "formality_match", "formality_mismatch",
           "weather_suitable", "weather_unsuitable", "style_match", "style_mismatch",
           "proportions", "comfort", "too_plain", "too_busy", "other"]

G_RE = re.compile(r"^g_[0-9a-f]{12}$")
J_RE = re.compile(r"^j_[0-9a-f]{12}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX16 = re.compile(r"^[0-9a-f]{16}$")


def _clean_pool(v, strict=False):
    """A pool groups garments that form one mini-wardrobe; judgments should compare outfits within one pool."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if not isinstance(v, str) or len(v.strip()) > 40 or not re.fullmatch(r"[\w .\-]+", v.strip()):
        if strict:
            raise ApiError(400, "pool must be short text (letters, digits, space, - _ .) or empty")
        return None
    return v.strip()


class ApiError(Exception):
    def __init__(self, status, msg, **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


class StateError(Exception):
    pass


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


# ----------------------------------------------------------------------------
# Images
# ----------------------------------------------------------------------------

def backend_name():
    if HAVE_PIL:
        return "pillow"
    if SIPS:
        return "sips"
    return "none"


def dhash_from_gray(px):
    """px: 72 gray values, 8 rows x 9 columns -> 16 hex chars."""
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
    return "%016x" % bits


def hamming(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def sniff(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if data[4:8] == b"ftyp":
        return "heic"
    return None


def _pil_normalise(data):
    try:
        im = Image.open(io.BytesIO(data))
        if im.width * im.height > MAX_PIXELS:
            raise ApiError(413, "Image has too many pixels")
        im.load()
    except ApiError:
        raise
    except Exception:
        raise ApiError(415, "Not a readable image")
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((MAX_EDGE, MAX_EDGE))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88, optimize=True)
    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
    gray = im.convert("L").resize((9, 8), resample)
    return out.getvalue(), dhash_from_gray(list(gray.getdata())), []


def _parse_bmp_gray(raw):
    off = int.from_bytes(raw[10:14], "little")
    w = int.from_bytes(raw[18:22], "little", signed=True)
    h = int.from_bytes(raw[22:26], "little", signed=True)
    bpp = int.from_bytes(raw[28:30], "little")
    if w != 9 or abs(h) != 8 or bpp not in (24, 32):
        raise ValueError("unexpected bmp")
    bytespp = bpp // 8
    stride = (w * bytespp + 3) // 4 * 4
    rows = []
    for r in range(8):
        base = off + r * stride
        row = []
        for x in range(9):
            b, g, rr = raw[base + x * bytespp: base + x * bytespp + 3]
            row.append(0.299 * rr + 0.587 * g + 0.114 * b)
        rows.append(row)
    if h > 0:  # bottom-up
        rows.reverse()
    return [v for row in rows for v in row]


def _sips_normalise(data):
    ext = sniff(data)
    if ext is None:
        raise ApiError(415, "Unsupported or unreadable image type")

    def run(args):
        return subprocess.run([SIPS] + args, capture_output=True, timeout=40, check=False)

    with tempfile.TemporaryDirectory(prefix="wmw-") as td:
        src = os.path.join(td, "in." + ext)
        with open(src, "wb") as f:
            f.write(data)
        info = run(["-g", "pixelWidth", "-g", "pixelHeight", src]).stdout.decode("utf-8", "replace")
        mw, mh = re.search(r"pixelWidth:\s*(\d+)", info), re.search(r"pixelHeight:\s*(\d+)", info)
        if not (mw and mh):
            raise ApiError(415, "Not a readable image")
        w, h = int(mw.group(1)), int(mh.group(1))
        if w * h > MAX_PIXELS:
            raise ApiError(413, "Image has too many pixels")
        out = os.path.join(td, "out.jpg")
        args = ["-s", "format", "jpeg", "-s", "formatOptions", "88"]
        if max(w, h) > MAX_EDGE:
            args += ["-Z", str(MAX_EDGE)]
        run(args + [src, "--out", out])
        if not os.path.exists(out):
            raise ApiError(415, "Could not convert the image")
        with open(out, "rb") as f:
            jpeg = f.read()
        if jpeg[:3] != b"\xff\xd8\xff":
            raise ApiError(415, "Could not convert the image")
        dhash = None
        try:
            bmp = os.path.join(td, "h.bmp")
            run(["-z", "8", "9", "-s", "format", "bmp", out, "--out", bmp])
            with open(bmp, "rb") as f:
                dhash = dhash_from_gray(_parse_bmp_gray(f.read()))
        except Exception:
            dhash = None
        return jpeg, dhash, []


def normalise_image(data):
    """-> (jpeg_bytes, dhash_or_None, notes)."""
    if not data:
        raise ApiError(400, "Empty upload")
    if HAVE_PIL:
        return _pil_normalise(data)
    if SIPS:
        return _sips_normalise(data)
    if sniff(data) == "jpg":
        return data, None, ["No Pillow/sips: JPEG stored as-is (not resized), dhash left null for the pipeline."]
    raise ApiError(415, "No image backend available (install Pillow or use macOS sips); only JPEG files are accepted")


# ----------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------

def _enum(v, allowed, name):
    if not isinstance(v, str) or v not in allowed:
        raise ApiError(400, "%s must be one of: %s" % (name, ", ".join(allowed)))
    return v


def _outfit(v, name, known=None):
    if not isinstance(v, list) or not 1 <= len(v) <= 6:
        raise ApiError(400, "%s must be a list of 1 to 6 garment ids" % name)
    if not all(isinstance(x, str) for x in v):
        raise ApiError(400, "%s must contain only ids" % name)
    if len(set(v)) != len(v):
        raise ApiError(400, "%s contains a duplicate garment" % name)
    if known is not None:
        for x in v:
            if x not in known:
                raise ApiError(400, "%s references unknown garment %s" % (name, x))
    return list(v)


def _weather(v):
    if not isinstance(v, dict) or set(v) != {"band", "rain"}:
        raise ApiError(400, 'weather must be {"band": hot|mild|cold, "rain": bool}')
    _enum(v["band"], BANDS, "weather.band")
    if not isinstance(v["rain"], bool):
        raise ApiError(400, "weather.rain must be true or false")
    return {"band": v["band"], "rain": v["rain"]}


def _reasons(v):
    if not isinstance(v, list) or not all(isinstance(x, str) and x in REASONS for x in v):
        raise ApiError(400, "reasons must be a list from: %s" % ", ".join(REASONS))
    out = []
    for x in v:
        if x not in out:
            out.append(x)
    return out


def _note(v):
    if not isinstance(v, str) or len(v) > 2000:
        raise ApiError(400, "note must be text of at most 2000 characters")
    return v


def _check_state_error(fn, *a):
    try:
        fn(*a)
    except ApiError as e:
        raise StateError(e.msg)


def validate_state(o):
    if not isinstance(o, dict):
        raise StateError("top level is not an object")
    if o.get("schema_version") != SCHEMA_VERSION or type(o.get("schema_version")) is not int:
        raise StateError("unsupported or missing schema_version (expected %d)" % SCHEMA_VERSION)
    if not isinstance(o.get("garments"), list) or not isinstance(o.get("judgments"), list):
        raise StateError("garments and judgments must be lists")
    ids = set()
    for g in o["garments"]:
        if not isinstance(g, dict):
            raise StateError("garment is not an object")
        gid = g.get("id")
        if not isinstance(gid, str) or not G_RE.match(gid) or gid in ids:
            raise StateError("bad or duplicate garment id: %r" % (gid,))
        ids.add(gid)
        if g.get("file") != "photos/%s.jpg" % gid:
            raise StateError("garment %s has a bad file path" % gid)
        if not isinstance(g.get("sha256"), str) or not HEX64.match(g["sha256"]):
            raise StateError("garment %s has a bad sha256" % gid)
        if g.get("dhash") is not None and not (isinstance(g["dhash"], str) and HEX16.match(g["dhash"])):
            raise StateError("garment %s has a bad dhash" % gid)
        if g.get("category") not in CATEGORIES:
            raise StateError("garment %s has a bad category" % gid)
        if not isinstance(g.get("category_confirmed"), bool):
            raise StateError("garment %s: category_confirmed must be boolean" % gid)
        if g.get("color") is not None and not isinstance(g["color"], str):
            raise StateError("garment %s: color must be text or null" % gid)
        if g.get("source") not in GSOURCES:
            raise StateError("garment %s has a bad source" % gid)
        if not isinstance(g.get("added_at"), str):
            raise StateError("garment %s: added_at missing" % gid)
    jids = set()
    for j in o["judgments"]:
        if not isinstance(j, dict):
            raise StateError("judgment is not an object")
        jid = j.get("id")
        if not isinstance(jid, str) or not J_RE.match(jid) or jid in jids:
            raise StateError("bad or duplicate judgment id: %r" % (jid,))
        jids.add(jid)
        if j.get("schema_version") != SCHEMA_VERSION:
            raise StateError("judgment %s: bad schema_version" % jid)
        for k in ("created_at", "updated_at"):
            if not isinstance(j.get(k), str):
                raise StateError("judgment %s: %s missing" % (jid, k))
        if type(j.get("revision")) is not int or j["revision"] < 1:
            raise StateError("judgment %s: bad revision" % jid)
        src = j.get("annotation_source")
        if src not in ASOURCES:
            raise StateError("judgment %s: bad annotation_source" % jid)
        aid = j.get("annotator_id")
        if not isinstance(aid, str) or (src == "editorial" and aid != "editorial") or \
                (src == "user_personal" and not (aid.startswith("user:") and len(aid) > 5)):
            raise StateError("judgment %s: annotator_id does not match annotation_source" % jid)
        if not isinstance(j.get("deleted"), bool):
            raise StateError("judgment %s: deleted must be boolean" % jid)
        known = None if j["deleted"] else ids  # removed garments may still be referenced by deleted judgments
        _check_state_error(_outfit, j.get("outfit_a"), "outfit_a", known)
        _check_state_error(_outfit, j.get("outfit_b"), "outfit_b", known)
        _check_state_error(_enum, j.get("occasion"), OCCASIONS, "occasion")
        _check_state_error(_weather, j.get("weather"))
        _check_state_error(_enum, j.get("choice"), CHOICES, "choice")
        _check_state_error(_reasons, j.get("reasons"))
        _check_state_error(_note, j.get("note"))


def empty_state():
    return {"schema_version": SCHEMA_VERSION, "garments": [], "judgments": []}


# ----------------------------------------------------------------------------
# Store
# ----------------------------------------------------------------------------

def repo_root():
    p = HERE
    for cand in [p] + list(p.parents):
        if (cand / ".git").exists():
            return cand
    return None


def resolve_data_dir(raw):
    d = Path(raw).expanduser().resolve()
    root = repo_root()
    if root is not None:
        try:
            d.relative_to(root)
            raise StateError("Refusing to use a data directory inside the repository (%s). Set WMW_DATA_DIR elsewhere." % d)
        except ValueError:
            pass
    return d


class Store:
    def __init__(self, data_dir):
        self.dir = resolve_data_dir(data_dir)
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.photos = self.dir / "photos"
        self.photos.mkdir(mode=0o700, exist_ok=True)
        self.sp = self.dir / "state.json"
        self.bp = self.dir / "state.json.bak"
        self.lock = threading.RLock()
        # one server per data directory: a second instance would silently overwrite the first one's judgments
        import fcntl
        self._lockfile = open(self.dir / ".server.lock", "w")
        try:
            fcntl.flock(self._lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise StateError("Another annotator server is already using %s. Close it first." % self.dir)
        self.message = None
        self.state = self._load()

    @staticmethod
    def _read(p):
        with open(p, "r", encoding="utf-8") as f:
            obj = json.load(f)
        validate_state(obj)
        return obj

    def _load(self):
        err = None
        if self.sp.exists():
            try:
                return self._read(self.sp)
            except (StateError, ValueError, OSError) as e:
                err = "state.json is unusable (%s)" % e
        if self.bp.exists():
            try:
                st = self._read(self.bp)
            except (StateError, ValueError, OSError) as e2:
                raise StateError("%s; state.json.bak is also unusable (%s). Nothing was overwritten. "
                                 "Fix or move the files in %s" % (err or "state.json is missing", e2, self.dir))
            if self.sp.exists():
                q = self.dir / ("state.json.corrupt-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
                os.replace(self.sp, q)
                self.message = "%s. Restored from state.json.bak; the bad file was kept as %s." % (err, q.name)
            else:
                self.message = "state.json was missing. Restored from state.json.bak."
            self._write(st)
            return st
        if err:
            raise StateError("%s and there is no state.json.bak. Nothing was overwritten. Fix or move %s" % (err, self.sp))
        return empty_state()

    def _write(self, obj):
        data = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        tmp = self.dir / "state.json.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if self.sp.exists():
            shutil.copyfile(self.sp, self.bp)
            os.chmod(self.bp, 0o600)
        os.replace(tmp, self.sp)
        try:
            dfd = os.open(self.dir, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass

    def mutate(self, fn):
        with self.lock:
            new = copy.deepcopy(self.state)
            result = fn(new)
            validate_state(new)
            self._write(new)
            self.state = new
            return result

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.state)

    def photo_path(self, gid):
        return self.photos / (gid + ".jpg")

    # --- garments
    def add_garment(self, jpeg, sha, dhash, pool=None):
        gid = "g_" + secrets.token_hex(6)

        def fn(st):
            for g in st["garments"]:
                if g["sha256"] == sha:
                    raise ApiError(409, "Duplicate: this exact photo was already imported", duplicate_of=g["id"])
            warnings = []
            if dhash:
                for g in st["garments"]:
                    if g["dhash"]:
                        d = hamming(dhash, g["dhash"])
                        if d <= NEAR_DUP_DISTANCE:
                            warnings.append({"id": g["id"], "distance": d})
            g = {"id": gid, "file": "photos/%s.jpg" % gid, "sha256": sha, "dhash": dhash,
                 "category": "top", "category_confirmed": False, "color": None, "pool": pool,
                 "source": "user_photo", "added_at": now_iso()}
            st["garments"].append(g)
            p = self.photo_path(gid)
            with open(p, "wb") as f:
                f.write(jpeg)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(p, 0o600)
            return g, warnings

        try:
            return self.mutate(fn)
        except Exception:
            try:
                self.photo_path(gid).unlink()
            except OSError:
                pass
            raise

    def patch_garment(self, gid, body):
        allowed = {"category", "category_confirmed", "color", "pool"}
        if not isinstance(body, dict) or not body or set(body) - allowed:
            raise ApiError(400, "Body must be an object with some of: category, category_confirmed, color")

        def fn(st):
            g = next((x for x in st["garments"] if x["id"] == gid), None)
            if g is None:
                raise ApiError(404, "Unknown garment")
            if "category" in body:
                g["category"] = _enum(body["category"], CATEGORIES, "category")
            if "category_confirmed" in body:
                if not isinstance(body["category_confirmed"], bool):
                    raise ApiError(400, "category_confirmed must be true or false")
                g["category_confirmed"] = body["category_confirmed"]
            if "pool" in body:
                g["pool"] = _clean_pool(body["pool"], strict=True)
            if "color" in body:
                c = body["color"]
                if c is not None and (not isinstance(c, str) or len(c) > 100):
                    raise ApiError(400, "color must be text (max 100 characters) or null")
                g["color"] = (c.strip() or None) if isinstance(c, str) else None
            return g
        return self.mutate(fn)

    def delete_garment(self, gid):
        def fn(st):
            g = next((x for x in st["garments"] if x["id"] == gid), None)
            if g is None:
                raise ApiError(404, "Unknown garment")
            used = [j["id"] for j in st["judgments"]
                    if not j["deleted"] and (gid in j["outfit_a"] or gid in j["outfit_b"])]
            if used:
                raise ApiError(409, "This garment is used by %d judgment(s). Delete those judgments first." % len(used),
                               used_by=used)
            st["garments"].remove(g)
        self.mutate(fn)
        try:
            self.photo_path(gid).unlink()
        except OSError:
            pass

    # --- judgments
    def add_judgment(self, body):
        allowed = {"annotation_source", "annotator_name", "outfit_a", "outfit_b", "occasion",
                   "weather", "choice", "reasons", "note"}
        if not isinstance(body, dict):
            raise ApiError(400, "Body must be a JSON object")
        extra = set(body) - allowed
        if extra:
            raise ApiError(400, "Unknown field(s): %s" % ", ".join(sorted(extra)))
        for k in ("outfit_a", "outfit_b", "occasion", "weather", "choice"):
            if k not in body:
                raise ApiError(400, "Missing field: %s" % k)
        src = body.get("annotation_source", "editorial")
        if src not in ("editorial", "user_personal"):
            raise ApiError(400, "annotation_source must be editorial or user_personal")
        if src == "editorial":
            if body.get("annotator_name"):
                raise ApiError(400, "annotator_name is only for user_personal")
            aid = "editorial"
        else:
            name = body.get("annotator_name")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
                raise ApiError(400, "user_personal needs annotator_name (1 to 60 characters)")
            aid = "user:" + name.strip()

        def fn(st):
            known = {g["id"] for g in st["garments"]}
            a = _outfit(body["outfit_a"], "outfit_a", known)
            b = _outfit(body["outfit_b"], "outfit_b", known)
            if set(a) == set(b):
                raise ApiError(400, "Outfit A and Outfit B are identical")
            t = now_iso()
            j = {"id": "j_" + secrets.token_hex(6), "schema_version": SCHEMA_VERSION,
                 "created_at": t, "updated_at": t, "revision": 1,
                 "annotator_id": aid, "annotation_source": src,
                 "outfit_a": a, "outfit_b": b,
                 "occasion": _enum(body["occasion"], OCCASIONS, "occasion"),
                 "weather": _weather(body["weather"]),
                 "choice": _enum(body["choice"], CHOICES, "choice"),
                 "reasons": _reasons(body.get("reasons", [])),
                 "note": _note(body.get("note", "")),
                 "deleted": False}
            st["judgments"].append(j)
            return j
        return self.mutate(fn)

    def patch_judgment(self, jid, body):
        allowed = {"choice", "occasion", "weather", "reasons", "note", "deleted"}
        if not isinstance(body, dict) or not body or set(body) - allowed:
            raise ApiError(400, "Body must be an object with some of: %s" % ", ".join(sorted(allowed)))

        def fn(st):
            j = next((x for x in st["judgments"] if x["id"] == jid), None)
            if j is None:
                raise ApiError(404, "Unknown judgment")
            if "choice" in body:
                j["choice"] = _enum(body["choice"], CHOICES, "choice")
            if "occasion" in body:
                j["occasion"] = _enum(body["occasion"], OCCASIONS, "occasion")
            if "weather" in body:
                j["weather"] = _weather(body["weather"])
            if "reasons" in body:
                j["reasons"] = _reasons(body["reasons"])
            if "note" in body:
                j["note"] = _note(body["note"])
            if "deleted" in body:
                if not isinstance(body["deleted"], bool):
                    raise ApiError(400, "deleted must be true or false")
                if j["deleted"] and not body["deleted"]:
                    known = {g["id"] for g in st["garments"]}
                    if not set(j["outfit_a"] + j["outfit_b"]) <= known:
                        raise ApiError(409, "Cannot restore: a garment of this judgment was removed")
                j["deleted"] = body["deleted"]
            j["revision"] += 1
            j["updated_at"] = now_iso()
            return j
        return self.mutate(fn)


# ----------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------

CSP = ("default-src 'none'; img-src 'self' blob:; style-src 'unsafe-inline'; "
       "script-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "WMWAnnotator/1"
    timeout = 30

    def log_message(self, fmt, *args):
        if not getattr(self.server, "quiet", False):
            sys.stderr.write("%s %s\n" % (self.command, urllib.parse.urlsplit(self.path).path))

    # -- plumbing
    def _send(self, status, body, ctype, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _check_origin(self):
        port = self.server.server_port
        hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        if self.headers.get("Host") not in hosts:
            raise ApiError(403, "Bad Host header")
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {"http://" + h for h in hosts}:
            raise ApiError(403, "Bad Origin")

    def _length(self, cap):
        if self.headers.get("Transfer-Encoding"):
            raise ApiError(411, "Content-Length required")
        raw = self.headers.get("Content-Length")
        if raw is None or not (raw.isascii() and raw.isdigit()):
            raise ApiError(411, "Content-Length required")
        n = int(raw)
        if n > cap:
            raise ApiError(413, "Body too large (max %d MB)" % (cap // (1024 * 1024) or 1))
        return n

    def _body(self, cap):
        n = self._length(cap)
        chunks, left = [], n
        while left > 0:
            c = self.rfile.read(min(65536, left))
            if not c:
                raise ApiError(400, "Incomplete body")
            chunks.append(c)
            left -= len(c)
        return b"".join(chunks)

    def _ctype(self):
        return (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()

    def _json_body(self):
        if self._ctype() != "application/json":
            raise ApiError(415, "Content-Type must be application/json")
        raw = self._body(MAX_JSON)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "Invalid JSON")

    # -- dispatch
    def _handle(self, method):
        try:
            self._check_origin()
            path = urllib.parse.urlsplit(self.path).path
            store = self.server.store
            if method == "GET":
                if path in ("/", "/index.html"):
                    return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
                if path == "/api/state":
                    return self._json(200, {"state": store.snapshot(), "meta": {
                        "image_backend": backend_name(), "message": store.message,
                        "max_upload_bytes": MAX_UPLOAD}})
                m = re.fullmatch(r"/photos/(g_[0-9a-f]{12})\.jpg", path)
                if m:
                    gid = m.group(1)
                    if not any(g["id"] == gid for g in store.snapshot()["garments"]):
                        raise ApiError(404, "Not found")
                    try:
                        data = store.photo_path(gid).read_bytes()
                    except OSError:
                        raise ApiError(404, "Not found")
                    return self._send(200, data, "image/jpeg", {"Cache-Control": "private, max-age=3600"})
            elif method == "POST":
                if path == "/api/garments":
                    ct = self._ctype()
                    if ct != "application/octet-stream" and not ct.startswith("image/"):
                        raise ApiError(415, "Upload the raw image body as application/octet-stream or image/*")
                    jpeg, dhash, notes = normalise_image(self._body(MAX_UPLOAD))
                    sha = hashlib.sha256(jpeg).hexdigest()
                    g, warnings = store.add_garment(jpeg, sha, dhash, _clean_pool(self.headers.get('X-Pool')))
                    return self._json(201, {"garment": g, "warnings": warnings, "notes": notes})
                if path == "/api/judgments":
                    return self._json(201, {"judgment": store.add_judgment(self._json_body())})
            elif method == "PATCH":
                m = re.fullmatch(r"/api/garments/(g_[0-9a-f]{12})", path)
                if m:
                    return self._json(200, {"garment": store.patch_garment(m.group(1), self._json_body())})
                m = re.fullmatch(r"/api/judgments/(j_[0-9a-f]{12})", path)
                if m:
                    return self._json(200, {"judgment": store.patch_judgment(m.group(1), self._json_body())})
            elif method == "DELETE":
                m = re.fullmatch(r"/api/garments/(g_[0-9a-f]{12})", path)
                if m:
                    store.delete_garment(m.group(1))
                    return self._json(200, {"ok": True})
            raise ApiError(404, "Not found")
        except ApiError as e:
            body = {"error": e.msg}
            body.update(e.extra)
            self.close_connection = True
            self._json(e.status, body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.close_connection = True
            self._json(500, {"error": "Internal error"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PATCH(self):
        self._handle("PATCH")

    def do_DELETE(self):
        self._handle("DELETE")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_close(self):
        super().server_close()
        lf = getattr(getattr(self, "store", None), "_lockfile", None)
        if lf is not None:
            lf.close()  # releases the data-directory lock


def make_server(data_dir, port=0, quiet=False):
    store = Store(data_dir)
    try:
        srv = Server(("127.0.0.1", port), Handler)
    except OSError:
        store._lockfile.close()
        raise
    srv.store = store
    srv.quiet = quiet
    return srv


def main():
    ap = argparse.ArgumentParser(description="Local outfit annotation server (127.0.0.1 only)")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    data_dir = os.environ.get("WMW_DATA_DIR") or os.path.join(os.path.expanduser("~"), "WearMyWeekData", "outfit-ranker")
    try:
        srv = make_server(data_dir, args.port)
    except StateError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)
    except OSError as e:
        print("ERROR: cannot start server on port %d: %s" % (args.port, e), file=sys.stderr)
        sys.exit(2)
    print("Data dir:      %s" % srv.store.dir)
    print("Image backend: %s" % backend_name())
    if srv.store.message:
        print("NOTE: %s" % srv.store.message)
    print("Open http://127.0.0.1:%d  (Ctrl-C to stop)" % srv.server_port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
