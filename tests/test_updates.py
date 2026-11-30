"""起動時の更新確認のテスト（GitHub には接続しない）。"""

import contextlib
import io
import json
import re
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shadowdepth"))
import server  # noqa: E402
import updates  # noqa: E402
from version import REPO, VERSION  # noqa: E402


def release(tag):
    return json.dumps({"tag_name": tag, "html_url": "https://example.invalid/"}).encode()


class UpdateCheckTest(unittest.TestCase):
    def check(self, **fetch):
        with mock.patch.object(updates, "_fetch_latest", **fetch), \
                mock.patch.object(updates, "VERSION", "0.2.0"), \
                contextlib.redirect_stdout(io.StringIO()):
            return updates.check_for_update()

    def test_newer_release_is_reported_with_a_page_built_from_the_tag(self):
        found = self.check(return_value=release("v0.10.0"))
        self.assertEqual(found, {"version": "0.10.0",
                                 "url": f"https://github.com/{REPO}/releases/tag/v0.10.0"})

    def test_same_older_or_unreadable_tags_are_not_updates(self):
        for tag in ["v0.2.0", "0.1.9", "v0.3.0-beta", "latest", "v0.3.0/../../evil", "v0.3.0\n"]:
            with self.subTest(tag=tag):
                self.assertIsNone(self.check(return_value=release(tag)))

    def test_failures_are_silent(self):
        not_found = urllib.error.HTTPError(updates.LATEST_URL, 404, "Not Found", None, None)
        limited = urllib.error.HTTPError(updates.LATEST_URL, 403, "rate limit", None, None)
        for error in [not_found, limited, urllib.error.URLError("offline"), TimeoutError()]:
            with self.subTest(error=error):
                self.assertIsNone(self.check(side_effect=error))
        for body in [b"<html>", b"[]", b"{}", b'{"tag_name": null}']:
            with self.subTest(body=body):
                self.assertIsNone(self.check(return_value=body))

    def test_server_reports_current_and_latest_versions(self):
        self.addCleanup(setattr, server, "_update", None)
        with mock.patch.object(updates, "check_for_update", return_value={"version": "9.0.0", "url": "u"}):
            self.assertEqual(server.check_update(), {"current": VERSION, "latest": "9.0.0"})
        with mock.patch.object(updates, "check_for_update", return_value=None):
            self.assertEqual(server.check_update(), {"current": VERSION, "latest": None})

    def test_versions_and_repository_agree_with_the_installer(self):
        self.assertIsNotNone(updates.parse_version(VERSION))
        # build.ps1 はこの形の行から版を読む
        text = (ROOT / "shadowdepth" / "version.py").read_text(encoding="utf-8")
        self.assertRegex(text, re.compile(rf'^VERSION = "{re.escape(VERSION)}"$', re.MULTILINE))
        self.assertIn(f"[string]$Repo = '{REPO}'", (ROOT / "install.ps1").read_text(encoding="ascii"))


if __name__ == "__main__":
    unittest.main()
