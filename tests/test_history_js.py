"""編集の履歴（static/history.js）のテストを Node で実行する。Node が無ければ飛ばす。"""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node.js が無いので history.js のテストは飛ばす")
class HistoryJsTest(unittest.TestCase):
    def test_node_tests_pass(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "history_test.js")], capture_output=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_edit_storage(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "edit_storage_test.js")], capture_output=True,
                           encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
