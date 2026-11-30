"""ローカルサーバーのアクセス保護のテスト（モデルも GPU も使わない）。

usage: python -m unittest discover -s tests
"""

import contextlib
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shadowdepth"))
import security  # noqa: E402
import server  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"test"


class ServerSecurityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # 利用者の設定やキャッシュに触れない
        original = server.SETTINGS, server.CACHE
        self.addCleanup(lambda: (setattr(server, "SETTINGS", original[0]), setattr(server, "CACHE", original[1])))
        server.SETTINGS, server.CACHE = self.tmp / "settings.json", self.tmp / "cache"

        self.log = io.StringIO()
        redirect = contextlib.redirect_stdout(self.log)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

        self.out = server.set_out_dir(str(self.tmp / "out"))
        Image.new("RGB", (8, 8)).save(self.tmp / "photo.png")
        server._photos.clear()  # 前のテストの写真（削除済み）を残さない
        server.add_photos([str(self.tmp / "photo.png")])
        self.photo_id = server.state()["photos"][0]["id"]

        self.srv = server.make_server(0)
        thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.port = self.srv.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        self.cookie = f"sd_token_{self.port}={self.srv.token}"

    def request(self, method, path, headers=None, body=None, cookie=True, host=None):
        """指定したヘッダーだけを送る（None を値にすると、そのヘッダーを送らない）。"""
        sent = {"Host": host or f"127.0.0.1:{self.port}"}
        if cookie:
            sent["Cookie"] = self.cookie if cookie is True else cookie
        if body is not None:
            sent["Content-Length"] = str(len(body))
        sent.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for k, v in sent.items():
            if v is not None:
                c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read()

    def post_json(self, path, obj, **headers):
        h = {"Origin": self.origin, "Content-Type": "application/json"}
        h.update({k.replace("_", "-"): v for k, v in headers.items()})
        return self.request("POST", path, h, json.dumps(obj).encode())

    def test_edit_manifest_migrates_inline_masks_and_collects_unreferenced_files(self):
        edit = f"/api/edit?id={self.photo_id}"
        mask = f"/api/edit-mask?id={self.photo_id}&mask=12"
        entries = [{"label": "範囲", "state": {"layers": [{"maskId": 12}]}}]
        legacy = {"version": 1, "pos": 0, "entries": entries, "masks": {"12": "legacy"}}
        project = server.project_path(self.photo_id)
        server.write_atomic(project, json.dumps(legacy).encode())
        self.assertEqual(json.loads(self.request("GET", edit)[2]), legacy)
        metadata = {"version": 2, "pos": 0, "entries": entries}
        self.assertEqual(self.post_json(edit, metadata)[0], 400)
        self.assertEqual(json.loads(self.request("GET", edit)[2]), legacy)

        png = (self.tmp / "photo.png").read_bytes()
        self.assertEqual(self.request("POST", mask, {"Origin": self.origin, "Content-Type": "image/png"}, png)[0], 200)
        self.assertEqual(self.post_json(edit, metadata)[0], 200)
        self.assertEqual(json.loads(self.request("GET", edit)[2]), metadata)
        self.assertEqual(self.request("GET", mask)[2], png)
        self.assertEqual(self.post_json(edit, metadata | {"entries": [{"state": {"layers": []}}]})[0], 200)
        self.assertEqual(self.request("GET", mask)[0], 404)

    def test_edit_uses_normal_json_limit(self):
        status, _, _ = self.request("POST", f"/api/edit?id={self.photo_id}", {
            "Origin": self.origin, "Content-Type": "application/json",
            "Content-Length": str(security.MAX_JSON_BYTES + 1),
        })
        self.assertEqual(status, 413)

    def test_images_are_revalidated_after_overwrite(self):
        for endpoint in ("image", "thumb"):
            with self.subTest(endpoint=endpoint):
                path = f"/api/{endpoint}?id={self.photo_id}"
                status, headers, original = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-cache")
                condition = {"If-None-Match": headers["ETag"]}
                self.assertEqual(self.request("GET", path, condition)[0], 304)
                Image.new("RGB", (9, 8), "red").save(self.tmp / "photo.png")
                status, headers, updated = self.request("GET", path, condition)
                self.assertEqual(status, 200)
                self.assertNotEqual(headers["ETag"], condition["If-None-Match"])
                self.assertNotEqual(updated, original)
                Image.new("RGB", (8, 8)).save(self.tmp / "photo.png")

    def test_heic_heif_and_avif_are_served_as_png(self):
        for ext, fmt in (("HEIC", "HEIF"), ("heif", "HEIF"), ("avif", "AVIF")):
            with self.subTest(ext=ext):
                path = self.tmp / f"other.{ext}"
                Image.new("RGB", (16, 12), "red").save(path, format=fmt)
                original = path.read_bytes()
                status, _, body = self.post_json("/api/add-photos", {"paths": [str(path)]})
                self.assertEqual(status, 200)
                photo_id = json.loads(body)["selected"]

                status, headers, body = self.request("GET", f"/api/image?id={photo_id}")
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Type"], "image/png")
                with Image.open(io.BytesIO(body)) as image:
                    self.assertEqual(image.format, "PNG")
                    self.assertEqual(image.size, (16, 12))
                self.assertEqual(self.request("GET", f"/api/thumb?id={photo_id}")[0], 200)
                self.assertEqual(server.depth.load_rgb(path).shape, (12, 16, 3))
                self.assertEqual(path.read_bytes(), original)

    def test_invalid_json_shape_and_missing_png_length_return_bad_request(self):
        self.assertEqual(self.post_json("/api/add-photos", [])[0], 400)
        status, _, _ = self.request("POST", f"/api/save?id={self.photo_id}", {
            "Origin": self.origin, "Content-Type": "image/png",
        })
        self.assertEqual(status, 400)

    # ---------- トークン ----------
    def test_launch_url_moves_token_to_cookie(self):
        status, headers, _ = self.request("GET", f"/?token={self.srv.token}", cookie=False)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        self.assertIn(self.cookie, headers["Set-Cookie"])
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn(self.srv.token.encode(), body)

    def test_everything_needs_the_token(self):
        for path in ["/", "/index.html", "/api/state", "/favicon.ico", "/crop.js", "/history.js",
                     f"/api/thumb?id={self.photo_id}",
                     f"/api/image?id={self.photo_id}", f"/api/depth?id={self.photo_id}", "/?token=wrong",
                     f"/api/state?token={self.srv.token}"]:
            with self.subTest(path=path.replace(self.srv.token, "<token>")):
                status, headers, body = self.request("GET", path, cookie=False)
                self.assertEqual(status, 403)
                self.assertNotIn("Set-Cookie", headers)
                self.assertNotIn(self.srv.token.encode(), body)

    def test_cookie_values(self):
        self.assertEqual(self.request("GET", "/api/state", cookie=f"sd_token_{self.port}=wrong")[0], 403)
        self.assertEqual(self.request("GET", "/api/state", cookie=f"sd_token_{self.port}=\xe9\xe9")[0], 403)
        # 他のローカルアプリの変わった Cookie が混ざっていても使える
        mixed = f'other={{"a": 1}}; bad name=x; {self.cookie}; z=1'
        self.assertEqual(self.request("GET", "/api/state", cookie=mixed)[0], 200)

    def test_each_server_has_its_own_token(self):
        other = server.make_server(0)
        self.addCleanup(other.server_close)
        self.assertNotEqual(other.token, self.srv.token)

    def test_token_is_not_logged(self):
        self.request("GET", f"/?token={self.srv.token}", cookie=False)
        self.request("GET", f"/?token={self.srv.token}", cookie=False, host="evil.example")
        self.request("BREW", f"/?token={self.srv.token}")
        self.assertIn("token=***", self.log.getvalue())
        self.assertNotIn(self.srv.token, self.log.getvalue())

    # ---------- DNS リバインディング・別ページ ----------
    def test_host_must_be_local(self):
        for host in ["rebind.evil.example", f"rebind.evil.example:{self.port}", "127.0.0.1",
                     f"127.0.0.1:{self.port + 1}", f"127.0.0.1.evil.example:{self.port}"]:
            with self.subTest(host=host):
                self.assertEqual(self.request("GET", "/api/state", host=host)[0], 403)
        self.assertEqual(self.request("GET", f"/?token={self.srv.token}", cookie=False,
                                      host="rebind.evil.example")[0], 403)
        self.assertEqual(self.request("GET", "/api/state", host=f"localhost:{self.port}")[0], 200)

    def test_fetch_metadata(self):
        for value, expected in [("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)]:
            with self.subTest(value=value):
                self.assertEqual(self.request("GET", "/api/state", {"Sec-Fetch-Site": value})[0], expected)

    def test_post_needs_own_origin(self):
        target = self.tmp / "attacker"
        for origin in [None, "null", "https://evil.example", f"http://127.0.0.1:{self.port + 1}",
                       f"http://localhost:{self.port}"]:  # 最後は Host と食い違う
            with self.subTest(origin=origin):
                self.assertEqual(self.post_json("/api/out-dir", {"path": str(target)}, Origin=origin)[0], 403)
                self.assertFalse(target.exists())

    def test_post_without_cookie(self):
        target = self.tmp / "attacker"
        status = self.request("POST", "/api/out-dir", {"Origin": self.origin, "Content-Type": "application/json"},
                              json.dumps({"path": str(target)}).encode(), cookie=False)[0]
        self.assertEqual(status, 403)
        self.assertFalse(target.exists())

    def test_simple_cross_site_content_type_is_refused(self):
        target = self.tmp / "attacker"
        for ctype in ["text/plain", "application/x-www-form-urlencoded", None]:
            with self.subTest(ctype=ctype):
                self.assertEqual(self.post_json("/api/out-dir", {"path": str(target)}, Content_Type=ctype)[0], 415)
                self.assertFalse(target.exists())

    def test_no_cors(self):
        self.assertEqual(self.request("OPTIONS", "/api/out-dir", cookie=False)[0], 403)
        status, headers, _ = self.request("OPTIONS", "/api/out-dir")
        self.assertEqual(status, 501)
        self.assertFalse([h for h in headers if h.lower().startswith("access-control-")])

    # ---------- 本文 ----------
    def test_body_length_limits(self):
        base = {"Origin": self.origin, "Content-Type": "application/json"}
        cases = [("/api/add-photos", str(security.MAX_JSON_BYTES + 1), 413),
                 ("/api/save", str(security.MAX_IMAGE_BYTES + 1), 413),
                 ("/api/add-photos", "-1", 400), ("/api/add-photos", "abc", 400),
                 ("/api/add-photos", "9" * 40, 400)]
        for path, length, expected in cases:
            with self.subTest(path=path, length=length):
                self.assertEqual(self.request("POST", path, base | {"Content-Length": length})[0], expected)
        self.assertEqual(self.request("POST", "/api/add-photos", base | {"Transfer-Encoding": "chunked"})[0], 400)

    def test_save_accepts_only_png(self):
        path = f"/api/save?id={self.photo_id}"
        headers = {"Origin": self.origin, "Content-Type": "image/png"}
        self.assertEqual(self.request("POST", path, headers, b"MZ not a png")[0], 400)
        self.assertEqual(list(self.out.iterdir()), [])
        status, _, body = self.request("POST", path, headers, PNG)
        self.assertEqual(status, 200)
        self.assertEqual(Path(json.loads(body)["path"]).read_bytes(), PNG)

    # ---------- 正しい利用 ----------
    def test_own_page_works(self):
        status, headers, _ = self.request("GET", "/api/state", {"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertEqual(self.request("GET", f"/api/thumb?id={self.photo_id}")[0], 200)
        self.assertEqual(self.request("GET", f"/api/image?id={self.photo_id}")[0], 200)
        for script in ["/retouch.js", "/crop.js", "/history.js"]:
            status, headers, _ = self.request("GET", script)
            self.assertEqual((status, headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
        status, headers, body = self.request("GET", "/favicon.ico")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/x-icon")
        self.assertTrue(body.startswith(b"\x00\x00\x01\x00"))
        self.assertEqual(self.post_json("/api/out-dir", {"path": str(self.tmp / "new-out")})[0], 200)
        self.assertEqual(self.post_json("/api/add-photos", {"paths": [str(self.tmp / "photo.png")]})[0], 200)

    @unittest.skipUnless(os.name == "nt", "Windows の SO_REUSEADDR の挙動に対する対策")
    def test_port_cannot_be_shared(self):
        with self.assertRaises(OSError):
            security.LocalServer(self.port, server.Handler).server_close()


if __name__ == "__main__":
    unittest.main()
