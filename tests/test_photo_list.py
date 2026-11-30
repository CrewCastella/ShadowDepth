"""写真一覧への追加（「写真を開く」・ドラッグ&ドロップ）のテスト（モデルも GPU も使わない）。

usage: python -m unittest discover -s tests
"""

import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shadowdepth"))
import server  # noqa: E402


class AddPhotosTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        # 利用者の設定と、ほかのテストの写真一覧に影響しないようにする
        settings, photos, source = server.SETTINGS, dict(server._photos), dict(server._source)

        def restore():
            server.SETTINGS = settings
            server._photos.clear()
            server._photos.update(photos)
            server._source.update(source)

        self.addCleanup(restore)
        server.SETTINGS = self.tmp / "settings.json"
        server._photos.clear()
        server._source.update(mode="files", folder=None)

    def photo(self, name, mtime):
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8)).save(p)
        os.utime(p, (mtime, mtime))
        return str(p)

    def names(self):
        return [p.name for p in server._photos.values()]

    def selected_name(self, pid):
        return server._photos[pid].name

    def test_output_cannot_go_in_managed_directories(self):
        with patch.object(server, "PROJECT", self.tmp):
            for dirname in ("cache", "shadowdepth", "installer", ".venv"):
                with self.subTest(dirname=dirname), self.assertRaises(ValueError):
                    server.set_out_dir(str(self.tmp / dirname / "exports"))
            self.assertEqual(server.set_out_dir(str(self.tmp / "exports")), self.tmp / "exports")

    def test_corrupt_depth_cache_is_rebuilt(self):
        photo = Path(self.photo("a.png", 100))
        model = next(iter(server.depth.MODELS.values()))
        inverse = np.ones((8, 8), dtype=np.float32)
        with patch.object(server, "CACHE", self.tmp), patch.object(server, "get_model"), patch.dict(
            server.depth.MODELS, {model.key: type(model)(**(vars(model) | {"predict": lambda *_: inverse}))}
        ):
            cache = server.depth_cache_path(photo, model.key)
            cache.parent.mkdir(parents=True)
            cache.write_bytes(b"broken cache")
            np.testing.assert_array_equal(server.compute_inverse_depth(photo, model.key), inverse)
            np.testing.assert_array_equal(np.load(cache), inverse)

    def test_waiting_depth_is_superseded_but_segmentation_can_compute(self):
        photo = Path(self.photo("a.png", 100))
        model = next(iter(server.depth.MODELS.values()))
        inverse = np.ones((8, 8), dtype=np.float32)
        waiting = threading.Event()

        def cache_path(*args):
            waiting.set()
            return self.tmp / "depth.npy"

        with patch.object(server, "depth_cache_path", side_effect=cache_path), patch.object(
            server, "get_model"
        ) as load, patch.dict(
            server.depth.MODELS, {model.key: type(model)(**(vars(model) | {"predict": lambda *_: inverse}))}
        ), ThreadPoolExecutor(max_workers=1) as pool:
            with server._gpu_lock:
                old = server.register_depth_request()
                result = pool.submit(server.compute_inverse_depth, photo, model.key, old)
                self.assertTrue(waiting.wait(5))
                latest = server.register_depth_request()
            with self.assertRaises(server.SupersededDepth):
                result.result(timeout=5)
            load.assert_not_called()
            np.testing.assert_array_equal(server.compute_inverse_depth(photo, model.key), inverse)
            load.assert_called_once()
            np.testing.assert_array_equal(server.compute_inverse_depth(photo, model.key, latest), inverse)

    def test_atomic_write_retries_permission_error(self):
        dst = self.tmp / "settings.json"
        dst.write_bytes(b"old")
        replace = os.replace
        attempts = []

        def temporarily_locked(src, target):
            attempts.append(src)
            self.assertEqual(target.read_bytes(), b"old")
            if len(attempts) <= 2:
                raise PermissionError("busy")
            replace(src, target)

        with patch.object(server.os, "replace", side_effect=temporarily_locked), patch.object(server.time, "sleep") as sleep:
            server.write_atomic(dst, b"new")
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(dst.read_bytes(), b"new")
        self.assertFalse(attempts[0].exists())

    def test_atomic_write_preserves_destination_on_failure(self):
        dst = self.tmp / "settings.json"
        dst.write_bytes(b"old")
        with patch.object(server.os, "replace", side_effect=PermissionError), patch.object(server.time, "sleep") as sleep:
            with self.assertRaises(PermissionError):
                server.write_atomic(dst, b"new")
        self.assertEqual(sleep.call_count, 10)
        self.assertEqual(dst.read_bytes(), b"old")
        self.assertEqual(list(self.tmp.iterdir()), [dst])

    def test_photo_limit_preserves_previous_list(self):
        old = self.photo("existing.png", 50)
        folder = self.tmp / "new"
        paths = [self.photo("new/a.png", 100), self.photo("new/b.png", 200)]
        server.add_photos([old])
        with patch.object(server, "MAX_PHOTOS", 1):
            with self.assertRaises(ValueError):
                server.open_folder(str(folder))
            with self.assertRaises(ValueError):
                server.add_photos(paths[:1])
        self.assertEqual(self.names(), ["existing.png"])

    def test_image_cache_limit_evicts_oldest_without_touching_edits(self):
        with patch.object(server, "CACHE", self.tmp), patch.object(server, "MAX_IMAGE_CACHE_BYTES", 8):
            thumb = self.tmp / "thumbs" / "old.jpg"
            depth = self.tmp / "depth" / "model" / "recent.npy"
            edit = self.tmp / "edits" / "saved.json"
            new_thumb = self.tmp / "thumbs" / "new.jpg"
            for timestamp, path in enumerate((thumb, depth, edit, new_thumb), 100):
                server.write_atomic(path, b"data")
                os.utime(path, (timestamp, timestamp))
            server.trim_image_cache(new_thumb)
            self.assertFalse(thumb.exists())
            self.assertTrue(depth.exists())
            self.assertTrue(edit.exists())
            self.assertTrue(new_thumb.exists())

    def test_adds_after_current_photos(self):
        server.add_photos([self.photo("a.png", 100)])
        selected = server.add_photos([self.photo("b.png", 50), self.photo("c.png", 200)])
        self.assertEqual(self.names(), ["a.png", "c.png", "b.png"])  # 追加分は新しい順
        self.assertEqual(self.selected_name(selected), "c.png")

    def test_same_photo_is_not_duplicated(self):
        a = self.photo("a.png", 100)
        server.add_photos([a, self.photo("b.png", 50)])
        selected = server.add_photos([str(self.tmp / "b.png")])
        self.assertEqual(self.names(), ["a.png", "b.png"])
        self.assertEqual(self.selected_name(selected), "b.png")
        selected = server.add_photos([a, self.photo("c.png", 10)])
        self.assertEqual(self.names(), ["a.png", "b.png", "c.png"])
        self.assertEqual(self.selected_name(selected), "c.png")

    def test_folder_into_empty_list_keeps_folder_mode(self):
        self.photo("dir/a.png", 100)
        server.add_photos([str(self.tmp / "dir")])
        self.assertEqual(server._source, {"mode": "folder", "folder": str(self.tmp / "dir")})
        server.add_photos([str(self.tmp / "dir")])  # 同じものだけなら、読み込み元はそのまま
        self.assertEqual(server._source["mode"], "folder")
        server.add_photos([self.photo("b.png", 50)])
        self.assertEqual(server._source, {"mode": "files", "folder": None})
        self.assertEqual(self.names(), ["a.png", "b.png"])

    def test_remove_keeps_file_and_other_photos(self):
        self.photo("dir/a.png", 100)
        self.photo("dir/b.png", 50)
        server.add_photos([str(self.tmp / "dir")])
        a, b = list(server._photos)
        server.remove_photo(a)
        server.remove_photo("unknown")
        self.assertEqual(self.names(), ["b.png"])
        self.assertTrue((self.tmp / "dir" / "a.png").is_file())
        self.assertEqual(server._source["mode"], "folder")
        server.remove_photo(b)
        self.assertEqual(self.names(), [])
        self.assertEqual(server._source, {"mode": "files", "folder": None})

    def test_deleted_file_does_not_break_list(self):
        server.add_photos([self.photo("a.png", 100), self.photo("b.png", 50)])
        (self.tmp / "a.png").unlink()
        photos = server.state()["photos"]
        self.assertEqual([p["name"] for p in photos], ["a.png", "b.png"])
        self.assertFalse(any(photos[0]["cached"].values()))
        server.remove_photo(photos[0]["id"])
        self.assertEqual(self.names(), ["b.png"])

    def test_no_photo_keeps_list(self):
        server.add_photos([self.photo("a.png", 100)])
        (self.tmp / "memo.txt").write_text("x", encoding="utf-8")
        (self.tmp / "empty").mkdir()
        for paths in [[], [str(self.tmp / "memo.txt")], [str(self.tmp / "empty")]]:
            with self.subTest(paths=paths):
                self.assertIsNone(server.add_photos(paths))
                self.assertEqual(self.names(), ["a.png"])


if __name__ == "__main__":
    unittest.main()
