"""写真一覧への追加（「写真を開く」・ドラッグ&ドロップ）のテスト（モデルも GPU も使わない）。

usage: python -m unittest discover -s tests
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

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
