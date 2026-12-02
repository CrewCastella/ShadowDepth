"""Windows と Mac の違いを吸収する部分のテスト（どの OS でも動くように、OS の判定を差し替える）。"""

import contextlib
import io
import plistlib
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shadowdepth"))
import make_shortcut  # noqa: E402
import osutil  # noqa: E402


class OpenTest(unittest.TestCase):
    def test_mac_uses_open_and_finder_reveal(self):
        with mock.patch.object(osutil, "IS_WINDOWS", False), mock.patch.object(osutil, "IS_MAC", True), \
                mock.patch.object(osutil.subprocess, "Popen") as popen:
            osutil.open_target("https://example.com/")
            osutil.reveal_file(Path("/tmp/a b.png"))
        self.assertEqual([c.args[0] for c in popen.call_args_list],
                         [["open", "--", "https://example.com/"], ["open", "-R", "--", "/tmp/a b.png"]])

    def test_windows_uses_startfile_and_explorer(self):
        with mock.patch.object(osutil, "IS_WINDOWS", True), mock.patch.object(osutil, "IS_MAC", False), \
                mock.patch.object(osutil.os, "startfile", create=True) as startfile, \
                mock.patch.object(osutil.subprocess, "Popen") as popen:
            osutil.open_target("C:/photos")
            osutil.reveal_file(Path("C:/photos/a.png"))
        startfile.assert_called_once_with("C:/photos")
        self.assertEqual(popen.call_args.args[0][:2], ["explorer", "/select,"])

    def test_site_packages_location(self):
        with mock.patch.object(osutil, "IS_WINDOWS", True):
            self.assertEqual(osutil.site_packages(Path("v")), Path("v/Lib/site-packages"))
        with mock.patch.object(osutil, "IS_WINDOWS", False):
            version = f"python{sys.version_info.major}.{sys.version_info.minor}"
            self.assertEqual(osutil.site_packages(Path("v")), Path("v/lib") / version / "site-packages")

    def test_windows_only_calls_do_nothing_on_mac(self):
        with mock.patch.object(osutil, "IS_WINDOWS", False):
            osutil.enable_dpi_awareness()
            osutil.mark_running()


class MacAppTest(unittest.TestCase):
    def setUp(self):
        stdout = contextlib.redirect_stdout(io.StringIO())  # "created ..." を出さない
        stdout.__enter__()
        self.addCleanup(stdout.__exit__, None, None, None)

    def test_app_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "ShadowDepth.app"
            make_shortcut.make_app(app)
            launcher = app / "Contents" / "MacOS" / "ShadowDepth"
            self.assertTrue(launcher.stat().st_mode & stat.S_IXUSR)
            text = launcher.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("#!/bin/sh\n"))
            self.assertIn(str(ROOT / "shadowdepth" / "app.py"), text)
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            self.assertEqual((info["CFBundleExecutable"], info["CFBundleName"]), ("ShadowDepth", "ShadowDepth"))
            self.assertTrue((app / "Contents" / "Resources" / "ShadowDepth.icns").stat().st_size > 1000)
            make_shortcut.make_app(app)  # 作り直せる

    def test_paths_with_spaces_and_quotes_are_quoted(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(make_shortcut.sys, "executable", "/Users/o'neil/My Folder/.venv/bin/python"):
            app = Path(tmp) / "ShadowDepth.app"
            make_shortcut.make_app(app)
            text = (app / "Contents" / "MacOS" / "ShadowDepth").read_text(encoding="utf-8")
            self.assertIn("exec '/Users/o'\"'\"'neil/My Folder/.venv/bin/python' ", text)


if __name__ == "__main__":
    unittest.main()
