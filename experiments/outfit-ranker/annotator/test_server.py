"""Tests for the annotator server (stdlib unittest, generated images only).

Run from the repo root:
    python3 -m unittest experiments/outfit-ranker/annotator/test_server.py -v
or:
    python3 experiments/outfit-ranker/annotator/test_server.py -v
"""
import base64
import http.client
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402

# 16x16 gradient JPEG, used only when no image backend (Pillow/sips) exists.
JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQAASABIAAD/4QBMRXhpZgAATU0AKgAAAAgAAYdpAAQAAAABAAAAGgAAAAAAA6AB"
    "AAMAAAABAAEAAKACAAQAAAABAAAAEKADAAQAAAABAAAAEAAAAAD/7QA4UGhvdG9zaG9wIDMuMAA4QklN"
    "BAQAAAAAAAA4QklNBCUAAAAAABDUHYzZjwCyBOmACZjs+EJ+/8AAEQgAEAAQAwEiAAIRAQMRAf/EAB8A"
    "AAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFB"
    "BhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RVVldY"
    "WVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfI"
    "ycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/EAB8BAAMBAQEBAQEBAQEAAAAAAAABAgMEBQYH"
    "CAkKC//EALURAAIBAgQEAwQHBQQEAAECdwABAgMRBAUhMQYSQVEHYXETIjKBCBRCkaGxwQkjM1LwFWJy"
    "0QoWJDThJfEXGBkaJicoKSo1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5eoKDhIWG"
    "h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uLj5OXm5+jp6vLz"
    "9PX29/j5+v/bAEMABAQEBAQEBgQEBgkGBgYJDAkJCQkMDwwMDAwMDxIPDw8PDw8SEhISEhISEhUVFRUV"
    "FRkZGRkZHBwcHBwcHBwcHP/bAEMBBAUFBwcHDAcHDB0UEBQdHR0dHR0dHR0dHR0dHR0dHR0dHR0dHR0d"
    "HR0dHR0dHR0dHR0dHR0dHR0dHR0dHR0dHR0dHf/dAAQAAf/aAAwDAQACEQMRAD8A+edL8L9Pkr0jS/C/"
    "T5P0r0XS/C/T5P0r0jS/C/T5P0r0Mz4k394ngji74feP/9k="
)


def _png(w, h, f):
    raw = b"".join(b"\0" + b"".join(bytes(f(x, y)) for x in range(w)) for y in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


PATTERNS = [
    lambda x, y: (x * 15, 40, 90),
    lambda x, y: (200, y * 15, 30),
    lambda x, y: (255 if (x // 4 + y // 4) % 2 else 10, 80, 160),
    lambda x, y: ((x + y) * 7 % 256, (x * y) % 256, 60),
    lambda x, y: (255 - x * 15, 255 - y * 15, 20),
    lambda x, y: ((x * 37 + y * 11) % 256, (x * 5) % 256, (y * 29) % 256),
]


def make_image(i, tweak=False):
    """Distinct generated image number i (no real photos)."""
    if server.backend_name() != "none":
        f = PATTERNS[i]
        if tweak:
            return _png(16, 16, lambda x, y: (0, 0, 0) if (x, y) == (3, 3) else f(x, y))
        return _png(16, 16, f)
    base = base64.b64decode(JPEG_B64)
    comment = b"test-%d" % i
    return base[:2] + b"\xff\xfe" + struct.pack(">H", len(comment) + 2) + comment + base[2:]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wmw-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data_dir = os.path.join(self.tmp, "data")
        self.start()

    def start(self):
        self.srv = server.make_server(self.data_dir, 0, quiet=True)
        self.port = self.srv.server_port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(5)

    def tearDown(self):
        try:
            self.stop()
        except Exception:
            pass

    def req(self, method, path, body=None, headers=None, host=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        hd = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            hd.setdefault("Content-Type", "application/json")
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", host or "127.0.0.1:%d" % self.port)
        if data is not None:
            c.putheader("Content-Length", str(len(data)))
        for k, v in hd.items():
            c.putheader(k, v)
        c.endheaders(data)
        r = c.getresponse()
        payload = r.read()
        c.close()
        try:
            j = json.loads(payload.decode())
        except ValueError:
            j = None
        return r.status, j, payload

    def upload(self, data, **kw):
        return self.req("POST", "/api/garments", raw=data, headers={
            "Content-Type": "application/octet-stream", "X-Filename": "p.jpg"}, **kw)

    def add(self, i, confirm=True, category=None):
        s, j, _ = self.upload(make_image(i))
        self.assertEqual(s, 201, j)
        gid = j["garment"]["id"]
        if confirm:
            body = {"category_confirmed": True}
            if category:
                body["category"] = category
            s, j2, _ = self.req("PATCH", "/api/garments/" + gid, body)
            self.assertEqual(s, 200, j2)
        return gid

    def state(self):
        s, j, _ = self.req("GET", "/api/state")
        self.assertEqual(s, 200)
        return j["state"]

    def judgment(self, a, b, **over):
        body = {"outfit_a": a, "outfit_b": b, "occasion": "work",
                "weather": {"band": "mild", "rain": False}, "choice": "a"}
        body.update(over)
        return self.req("POST", "/api/judgments", body)


class GarmentTests(Base):
    def test_pool_on_import_and_patch(self):
        s, j, _ = self.req("POST", "/api/garments", raw=make_image(0), headers={
            "Content-Type": "application/octet-stream", "X-Pool": "set1"})
        self.assertEqual(s, 201, j)
        self.assertEqual(j["garment"]["pool"], "set1")
        gid = j["garment"]["id"]
        s, j, _ = self.req("PATCH", "/api/garments/" + gid, {"pool": "set 2"})
        self.assertEqual((s, j["garment"]["pool"]), (200, "set 2"))
        s, j, _ = self.req("PATCH", "/api/garments/" + gid, {"pool": "<script>"})
        self.assertEqual(s, 400)
        s, j, _ = self.req("PATCH", "/api/garments/" + gid, {"pool": ""})
        self.assertIsNone(j["garment"]["pool"])

    def test_import_confirm_color_and_photo(self):
        s, j, _ = self.upload(make_image(0))
        self.assertEqual(s, 201, j)
        g = j["garment"]
        self.assertTrue(g["id"].startswith("g_"))
        self.assertFalse(g["category_confirmed"])
        self.assertEqual(g["source"], "user_photo")
        self.assertEqual(len(g["sha256"]), 64)
        if server.backend_name() != "none":
            self.assertEqual(len(g["dhash"]), 16)
        s, _, payload = self.req("GET", "/photos/%s.jpg" % g["id"])
        self.assertEqual(s, 200)
        self.assertEqual(payload[:3], b"\xff\xd8\xff")
        s, j, _ = self.req("PATCH", "/api/garments/" + g["id"],
                           {"category": "dress", "category_confirmed": True, "color": "  navy "})
        self.assertEqual(s, 200)
        self.assertEqual(j["garment"]["category"], "dress")
        self.assertTrue(j["garment"]["category_confirmed"])
        self.assertEqual(j["garment"]["color"], "navy")
        mode = os.stat(self.data_dir).st_mode & 0o777
        self.assertEqual(mode, 0o700)

    def test_duplicate_refused(self):
        s, j, _ = self.upload(make_image(0))
        self.assertEqual(s, 201)
        s2, j2, _ = self.upload(make_image(0))
        self.assertEqual(s2, 409)
        self.assertEqual(j2["duplicate_of"], j["garment"]["id"])
        self.assertEqual(len(self.state()["garments"]), 1)

    @unittest.skipIf(server.backend_name() == "none", "needs an image backend for dhash")
    def test_near_duplicate_warning(self):
        self.upload(make_image(0))
        s, j, _ = self.upload(make_image(0, tweak=True))
        self.assertEqual(s, 201, j)
        self.assertTrue(j["warnings"], "near-duplicate should be reported")

    def test_bad_uploads(self):
        s, j, _ = self.upload(b"not an image at all")
        self.assertEqual(s, 415)
        s, j, _ = self.upload(b"")
        self.assertEqual(s, 400)
        s, j, _ = self.req("POST", "/api/garments", raw=make_image(0), headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 415)
        # declared size over the cap is rejected without sending the body
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest("POST", "/api/garments", skip_host=True)
        c.putheader("Host", "127.0.0.1:%d" % self.port)
        c.putheader("Content-Type", "application/octet-stream")
        c.putheader("Content-Length", str(server.MAX_UPLOAD + 1))
        c.endheaders()
        self.assertEqual(c.getresponse().status, 413)
        c.close()
        self.assertEqual(self.state()["garments"], [])

    def test_patch_validation(self):
        gid = self.add(0, confirm=False)
        self.assertEqual(self.req("PATCH", "/api/garments/" + gid, {"category": "hat"})[0], 400)
        self.assertEqual(self.req("PATCH", "/api/garments/" + gid, {"category_confirmed": "yes"})[0], 400)
        self.assertEqual(self.req("PATCH", "/api/garments/" + gid, {"id": "x"})[0], 400)
        self.assertEqual(self.req("PATCH", "/api/garments/g_000000000000", {"color": "x"})[0], 404)
        self.assertEqual(self.req("PATCH", "/api/garments/" + gid, raw=b"{}",
                                  headers={"Content-Type": "text/plain"})[0], 415)

    def test_delete_blocked_when_used(self):
        a, b, c = self.add(0), self.add(1), self.add(2)
        s, j, _ = self.judgment([a], [b])
        self.assertEqual(s, 201, j)
        jid = j["judgment"]["id"]
        s, j, _ = self.req("DELETE", "/api/garments/" + a)
        self.assertEqual(s, 409)
        self.assertIn("judgment", j["error"])
        self.assertEqual(self.req("DELETE", "/api/garments/" + c)[0], 200)
        self.assertEqual(self.req("GET", "/photos/%s.jpg" % c)[0], 404)
        self.assertFalse(os.path.exists(os.path.join(self.data_dir, "photos", c + ".jpg")))
        # after soft-deleting the judgment the garment may go; the judgment can no longer be restored
        self.req("PATCH", "/api/judgments/" + jid, {"deleted": True})
        self.assertEqual(self.req("DELETE", "/api/garments/" + a)[0], 200)
        self.assertEqual(self.req("PATCH", "/api/judgments/" + jid, {"deleted": False})[0], 409)


class JudgmentTests(Base):
    def test_create_edit_soft_delete(self):
        a, b, c = self.add(0), self.add(1), self.add(2)
        s, j, _ = self.judgment([a, b], [c], reasons=["colors_clash", "colors_clash"], note="שלום עולם",
                                weather={"band": "cold", "rain": True})
        self.assertEqual(s, 201, j)
        jd = j["judgment"]
        self.assertEqual(jd["revision"], 1)
        self.assertEqual(jd["annotator_id"], "editorial")
        self.assertEqual(jd["reasons"], ["colors_clash"])
        self.assertEqual(jd["note"], "שלום עולם")
        self.assertFalse(jd["deleted"])
        s, j, _ = self.req("PATCH", "/api/judgments/" + jd["id"],
                           {"choice": "tie", "occasion": "formal", "reasons": ["comfort"], "note": "x",
                            "weather": {"band": "hot", "rain": False}})
        self.assertEqual(s, 200, j)
        e = j["judgment"]
        self.assertEqual((e["choice"], e["occasion"], e["revision"]), ("tie", "formal", 2))
        self.assertGreaterEqual(e["updated_at"], jd["updated_at"])
        s, j, _ = self.req("PATCH", "/api/judgments/" + jd["id"], {"deleted": True})
        self.assertTrue(j["judgment"]["deleted"])
        self.assertEqual(j["judgment"]["revision"], 3)
        s, j, _ = self.req("PATCH", "/api/judgments/" + jd["id"], {"deleted": False})
        self.assertFalse(j["judgment"]["deleted"])
        self.assertEqual(self.state()["judgments"][0]["revision"], 4)

    def test_user_personal(self):
        a, b = self.add(0), self.add(1)
        s, j, _ = self.judgment([a], [b], annotation_source="user_personal")
        self.assertEqual(s, 400)
        s, j, _ = self.judgment([a], [b], annotation_source="user_personal", annotator_name="Dana")
        self.assertEqual(s, 201, j)
        self.assertEqual(j["judgment"]["annotator_id"], "user:Dana")
        self.assertEqual(j["judgment"]["annotation_source"], "user_personal")
        s, j, _ = self.judgment([a], [b], annotation_source="synthetic")
        self.assertEqual(s, 400)

    def test_validation_errors(self):
        a, b = self.add(0), self.add(1)
        cases = [
            self.judgment([a], [b], choice="maybe"),
            self.judgment([a], [b], occasion="beach"),
            self.judgment([a], [b], weather={"band": "freezing", "rain": False}),
            self.judgment([a], [b], weather={"band": "mild", "rain": "no"}),
            self.judgment([a], [b], reasons=["because"]),
            self.judgment([a, a], [b]),
            self.judgment([a], [a]),
            self.judgment([a, b], [b, a]),
            self.judgment([a], ["g_000000000000"]),
            self.judgment([], [b]),
            self.judgment([a, "x"], [b]),
            self.judgment([a], [b], bogus=1),
            self.judgment("g", [b]),
            self.judgment([a], [b], note=5),
        ]
        for s, j, _ in cases:
            self.assertEqual(s, 400, j)
            self.assertIn("error", j)
        extra = [self.add(i) for i in range(2, 6)]
        self.assertEqual(self.req("POST", "/api/judgments", {"outfit_a": [a]})[0], 400)
        self.assertEqual(self.req("POST", "/api/judgments", raw=b"{nope",
                                  headers={"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.req("POST", "/api/judgments", raw=b"{}",
                                  headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.state()["judgments"], [])
        # exactly 6 is fine, 7 is not
        six = [a, b] + extra
        self.assertEqual(len(six), 6)
        s, j, _ = self.judgment(six, [a])
        self.assertEqual(s, 201, j)
        s, j, _ = self.judgment(six + ["g_aaaaaaaaaaaa"], [a])
        self.assertEqual(s, 400)

    def test_patch_validation(self):
        a, b = self.add(0), self.add(1)
        jid = self.judgment([a], [b])[1]["judgment"]["id"]
        for body in ({"choice": "x"}, {"occasion": "x"}, {"reasons": ["x"]}, {"deleted": "yes"},
                     {"outfit_a": [b]}, {}, {"weather": {"band": "mild"}}):
            self.assertEqual(self.req("PATCH", "/api/judgments/" + jid, body)[0], 400, body)
        self.assertEqual(self.req("PATCH", "/api/judgments/j_000000000000", {"choice": "a"})[0], 404)
        self.assertEqual(self.state()["judgments"][0]["revision"], 1)


class PersistenceTests(Base):
    def test_restart_persistence(self):
        a, b = self.add(0), self.add(1)
        jid = self.judgment([a], [b])[1]["judgment"]["id"]
        before = self.state()
        self.stop()
        self.start()
        after = self.state()
        self.assertEqual(before, after)
        self.assertEqual(after["judgments"][0]["id"], jid)
        self.assertEqual(self.req("GET", "/photos/%s.jpg" % a)[0], 200)
        self.assertTrue(os.path.exists(os.path.join(self.data_dir, "state.json.bak")))
        with open(os.path.join(self.data_dir, "state.json")) as f:
            self.assertEqual(json.load(f)["schema_version"], 1)

    def test_corrupt_state_falls_back_to_bak(self):
        self.add(0, confirm=False)
        self.add(1, confirm=False)  # second save creates the .bak (state with 1 garment)
        self.stop()
        sp = os.path.join(self.data_dir, "state.json")
        with open(sp, "w") as f:
            f.write("{ this is not json")
        self.start()
        self.assertEqual(len(self.state()["garments"]), 1)
        s, j, _ = self.req("GET", "/api/state")
        self.assertIn("Restored from state.json.bak", j["meta"]["message"])
        names = os.listdir(self.data_dir)
        self.assertTrue(any(n.startswith("state.json.corrupt-") for n in names))

    def test_corrupt_without_bak_is_not_overwritten(self):
        self.add(0, confirm=False)  # only one save: no .bak yet
        self.stop()
        sp = os.path.join(self.data_dir, "state.json")
        bad = '{"schema_version": 1, "garments": "oops", "judgments": []}'
        with open(sp, "w") as f:
            f.write(bad)
        with self.assertRaises(server.StateError):
            server.make_server(self.data_dir, 0, quiet=True)
        with open(sp) as f:
            self.assertEqual(f.read(), bad)
        # both corrupt
        with open(sp + ".bak", "w") as f:
            f.write("garbage")
        with self.assertRaises(server.StateError):
            server.make_server(self.data_dir, 0, quiet=True)
        with open(sp) as f:
            self.assertEqual(f.read(), bad)
        # wrong schema version
        with open(sp, "w") as f:
            json.dump({"schema_version": 2, "garments": [], "judgments": []}, f)
        with self.assertRaises(server.StateError):
            server.make_server(self.data_dir, 0, quiet=True)
        # leave a valid state so the server can be restarted (tearDown stops it)
        with open(sp, "w") as f:
            json.dump(server.empty_state(), f)
        self.start()

    def test_second_server_on_same_data_dir_refused(self):
        with self.assertRaises(server.StateError):
            server.make_server(self.data_dir, 0, quiet=True)

    def test_refuses_data_dir_inside_repo(self):
        root = server.repo_root()
        if root is None:
            self.skipTest("not inside a git checkout")
        with self.assertRaises(server.StateError):
            server.Store(os.path.join(str(root), "some-data"))
        self.assertFalse(os.path.exists(os.path.join(str(root), "some-data")))


class SecurityTests(Base):
    def test_path_traversal(self):
        self.add(0)
        for p in ("/photos/../state.json", "/photos/..%2fstate.json", "/photos/%2e%2e/state.json",
                  "/../../etc/passwd", "/photos/g_000000000000.jpg", "/photos/state.json",
                  "/photos/g_000000000000.jpg/../../state.json", "/state.json", "/server.py", "/photos/"):
            s, _, payload = self.req("GET", p)
            self.assertEqual(s, 404, p)
            self.assertNotIn(b"schema_version", payload, p)

    def test_bad_host_and_origin(self):
        for host in ("evil.example.com", "evil.example.com:%d" % self.port, "127.0.0.1:1", "localhost"):
            self.assertEqual(self.req("GET", "/api/state", host=host)[0], 403, host)
            self.assertEqual(self.req("POST", "/api/judgments", {}, host=host)[0], 403, host)
        self.assertEqual(self.req("GET", "/api/state", host="localhost:%d" % self.port)[0], 200)
        self.assertEqual(self.req("GET", "/api/state", headers={"Origin": "http://evil.example.com"})[0], 403)
        self.assertEqual(self.req("POST", "/api/judgments", {}, headers={"Origin": "null"})[0], 403)
        ok = {"Origin": "http://127.0.0.1:%d" % self.port}
        self.assertEqual(self.req("GET", "/api/state", headers=ok)[0], 200)
        # a bad host must not even reach upload handling
        self.assertEqual(self.upload(make_image(0), host="evil.example.com")[0], 403)
        self.assertEqual(self.state()["garments"], [])

    def test_index_and_headers(self):
        s, _, payload = self.req("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn(b"Outfit annotator", payload)
        self.assertNotIn(b"http://", payload.replace(b"http://127", b""))  # no external URLs
        self.assertNotIn(b"https://", payload)

    def test_binds_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
