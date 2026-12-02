"""インストーラの GPU 判定と、入れるパッケージの指定のテスト（何もインストールしない）。"""

import re
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "installer"))
import setup  # noqa: E402


def gpu(name, vendor):
    return {"Name": name, "PNPDeviceID": f"PCI\\VEN_{vendor}&DEV_0000&SUBSYS_00000000\\0"}


NVIDIA, AMD, INTEL = "10DE", "1002", "8086"
VIRTUAL = {"Name": "Virtual Desktop Monitor", "PNPDeviceID": "ROOT\\DISPLAY\\0000"}


class ChoosePlanTest(unittest.TestCase):
    def check(self, gpus, backend, gfx=None):
        plan = setup.choose_plan(gpus)
        self.assertEqual((plan.backend, plan.gfx), (backend, gfx), [g["Name"] for g in gpus])

    def test_nvidia(self):
        self.check([gpu("NVIDIA GeForce RTX 4070", NVIDIA)], "nvidia")
        self.check([gpu("Intel(R) UHD Graphics 770", INTEL), gpu("NVIDIA GeForce RTX 3060", NVIDIA)], "nvidia")
        self.check([gpu("AMD Radeon(TM) Graphics", AMD), gpu("NVIDIA GeForce RTX 5080", NVIDIA)], "nvidia")

    def test_supported_radeon(self):
        for name, gfx in [("AMD Radeon RX 9070 XT", "gfx1201"), ("AMD Radeon RX 9070 GRE", "gfx1201"),
                          ("AMD Radeon AI PRO R9700", "gfx1201"), ("AMD Radeon RX 9060 XT", "gfx1200"),
                          ("AMD Radeon RX 7900 XTX", "gfx1100"), ("AMD Radeon PRO W7900", "gfx1100"),
                          ("AMD Radeon RX 7800 XT", "gfx1101"), ("AMD Radeon RX 7700 XT", "gfx1101")]:
            with self.subTest(name=name):
                self.check([VIRTUAL, gpu(name, AMD)], "amd", gfx)

    def test_dedicated_radeon_wins_over_integrated(self):
        self.check([gpu("AMD Radeon(TM) Graphics", AMD), gpu("AMD Radeon RX 9070 XT", AMD)], "amd", "gfx1201")

    def test_other_radeon_gets_cpu_with_a_hint(self):
        # 7700S はノート向けの別のチップ (gfx1102) なので、7700 XT と同じ扱いにしない
        for name in ["AMD Radeon RX 6800 XT", "AMD Radeon RX 7600", "AMD Radeon RX 7700S", "AMD Radeon(TM) 780M"]:
            with self.subTest(name=name):
                self.check([gpu(name, AMD)], "cpu")
                self.assertIn("-Backend amd -Gfx", setup.choose_plan([gpu(name, AMD)]).note)

    def test_intel_arc(self):
        for name in ["Intel(R) Arc(TM) B580 Graphics", "Intel(R) Arc(TM) A770 Graphics", "Intel(R) Arc(TM) Graphics"]:
            with self.subTest(name=name):
                self.check([gpu(name, INTEL)], "intel")

    def test_no_supported_gpu(self):
        self.check([gpu("Intel(R) UHD Graphics 770", INTEL)], "cpu")
        self.check([VIRTUAL], "cpu")
        self.check([{"Name": "Microsoft Basic Display Adapter", "PNPDeviceID": None}], "cpu")
        self.check([], "cpu")


class MacTest(unittest.TestCase):
    def test_apple_silicon_uses_mps(self):
        plan = setup.choose_plan_mac("arm64", "Apple M2 Pro")
        self.assertEqual((plan.backend, plan.gpu), ("apple", "Apple M2 Pro"))
        self.assertEqual(setup.choose_plan_mac("arm64").gpu, "Apple Silicon")
        self.assertEqual(setup.TORCH_DEVICE["apple"], "mps")
        self.assertEqual(setup.torch_args(plan), ["torch>=2.4"])  # CUDA や ROCm の指定を付けない

    def test_intel_mac_is_refused(self):
        with self.assertRaises(ValueError) as e:
            setup.choose_plan_mac("x86_64")
        self.assertIn("Apple Silicon", str(e.exception))

    def test_options_on_mac(self):
        with mock.patch.object(setup, "IS_MAC", True), mock.patch.object(setup.platform, "machine", lambda: "arm64"):
            gpus = [{"Name": "Apple M5", "PNPDeviceID": None}]
            resolve = lambda argv: setup.resolve_plan(setup.parse_args(argv), gpus)  # noqa: E731
            self.assertEqual(resolve([]).backend, "apple")
            self.assertEqual(resolve(["--backend", "apple"]).backend, "apple")
            self.assertEqual(resolve(["--backend", "cpu"]).backend, "cpu")
            for argv in (["--backend", "nvidia"], ["--backend", "amd", "--gfx", "gfx1100"], ["--gfx", "gfx1100"]):
                with self.subTest(argv=argv), self.assertRaises(ValueError):
                    resolve(argv)

    def test_apple_backend_is_refused_elsewhere(self):
        with mock.patch.object(setup, "IS_MAC", False), self.assertRaises(ValueError):
            setup.resolve_plan(setup.parse_args(["--backend", "apple"]), [])

    def test_venv_python_location(self):
        expected = ("Scripts", "python.exe") if setup.IS_WINDOWS else ("bin", "python")
        self.assertEqual(setup.VENV_PYTHON, setup.VENV.joinpath(*expected))

    def test_command_file_is_runnable(self):
        path = setup.ROOT / "install.command"
        self.assertTrue(path.stat().st_mode & stat.S_IXUSR, "実行権限が無いと、ダブルクリックしても開けない")
        data = path.read_bytes()
        self.assertTrue(data.startswith(b"#!/bin/bash\n"))
        self.assertNotIn(b"\r", data)  # CRLF だとシェルが動かない
        script = data.decode("utf-8")
        self.assertIn('installer/setup.py "$@"', script)
        self.assertIn("arm64", script)


class OptionsTest(unittest.TestCase):
    def setUp(self):
        # Windows の GPU 判定の確認なので、Mac で実行しても Windows として扱う
        patcher = mock.patch.object(setup, "IS_MAC", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def plan(self, argv, gpus):
        return setup.resolve_plan(setup.parse_args(argv), gpus)

    def test_manual_backend(self):
        radeon = [gpu("AMD Radeon RX 9070 XT", AMD)]
        self.assertEqual(self.plan(["--backend", "cpu"], radeon).backend, "cpu")
        self.assertEqual(self.plan(["--backend", "amd"], radeon).gfx, "gfx1201")
        self.assertEqual(self.plan(["--backend", "amd", "--gfx", "gfx1102"], []).gfx, "gfx1102")

    def test_bad_options(self):
        for argv in [["--backend", "amd"], ["--backend", "amd", "--gfx", "gfx1201]; evil"], ["--gfx", "gfx1201"]]:
            with self.subTest(argv=argv), self.assertRaises(ValueError):
                self.plan(argv, [gpu("AMD Radeon RX 6800", AMD)])

    def test_torch_arguments(self):
        self.assertEqual(setup.torch_args(setup.Plan("amd", gfx="gfx1100")),
                         ["--index", setup.AMD_INDEX, f"torch[device-gfx1100]=={setup.AMD_TORCH}"])
        for backend, expected in [("nvidia", "auto"), ("intel", "xpu"), ("cpu", "cpu")]:
            self.assertEqual(setup.torch_args(setup.Plan(backend))[:2], ["--torch-backend", expected])

    def test_requirements_do_not_pull_torch(self):
        lines = (setup.ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        names = [l.strip() for l in lines if l.strip() and not l.startswith("#")]
        self.assertFalse([n for n in names if n.lower().startswith(("torch", "timm"))], names)


class FilesTest(unittest.TestCase):
    def test_exe_recursive_file_patterns_stay_inside_one_folder(self):
        # NSIS の File /r "dir\name" は、下の階層にある同じ名前のものもすべて取り込む。
        # 手元の backup\...\shadowdepth が exe に入った不具合があったので、"dir\*.*" の形だけを許す
        script = (setup.ROOT / "installer" / "ShadowDepth.nsi").read_text(encoding="utf-8")
        recursive = [line.strip() for line in script.splitlines() if line.strip().startswith("File /r ")]
        self.assertTrue(recursive)
        for line in recursive:
            self.assertTrue(line.endswith('\\*.*"'), line)

    def test_exe_leaves_out_local_only_files(self):
        # 手元だけの追加モデル（local_models.py）と開発用の撮影スクリプトは、exe に入れない
        script = (setup.ROOT / "installer" / "ShadowDepth.nsi").read_text(encoding="utf-8")
        line = next(l for l in script.splitlines() if l.strip().startswith("File /r ") and "shadowdepth" in l)
        for name in ("local_models.py", "capture_window.ps1"):
            self.assertIn(f'/x "{name}"', line)

    def test_exe_powershell_commands_do_not_use_inner_double_quotes(self):
        # -Command "..." の中の " は PowerShell に渡る前に消える。@("cache", ...) が構文エラーになり、
        # 更新とアンインストールが毎回止まった
        script = (setup.ROOT / "installer" / "ShadowDepth.nsi").read_text(encoding="utf-8")
        commands = [line for line in script.splitlines() if line.strip().startswith("nsExec::")]
        self.assertTrue(commands)
        for line in commands:
            self.assertNotIn('$\\"', line)
            self.assertEqual(line.split(" -Command ", 1)[1].count('"'), 2, line)

    def test_wizard_knows_every_setup_step(self):
        # インストーラの画面は「==> …」の行で進み具合を出すので、文を変えたら Wizard.cs も直す
        wizard = (setup.ROOT / "installer" / "wizard" / "Wizard.cs").read_text(encoding="utf-8")
        markers = re.findall(r'new Phase\("([^"]+)"', wizard)
        source = (setup.ROOT / "installer" / "setup.py").read_text(encoding="utf-8")
        steps = [s for call in re.findall(r"\bstep\((.*)\)$", source, re.MULTILINE)
                 if not call.startswith("text:") for s in re.findall(r'"([^"]*[ぁ-んァ-ン一-龠][^"]*)"', call)]
        steps += re.findall(r"Write-Host '==> ([^']+)'", (setup.ROOT / "install.ps1").read_text(encoding="ascii"))
        self.assertGreater(len(steps), 10)
        for text in steps:
            self.assertTrue(any(text.startswith(m) for m in markers), text)
        for marker in markers:
            self.assertTrue(any(s.startswith(marker) for s in steps), marker)

    def test_installer_does_not_cut_off_a_program_pipeline(self):
        # PowerShell 5.1 では、プログラムの出力を Select-Object -First に流すと途中で打ち切られ、
        # 終了コードが -1 になる（インストールがほぼ毎回失敗した）
        for line in (setup.ROOT / "install.ps1").read_text(encoding="ascii").splitlines():
            if "& $" in line and not line.lstrip().startswith("#"):
                self.assertNotRegex(line, r"\|\s*Select-Object\b.*-First", line)

    def test_powershell_installer_is_ascii(self):
        # Windows PowerShell 5.1 は BOM の無い UTF-8 を読み違える
        for name in ["install.ps1", "install.cmd"]:
            (setup.ROOT / name).read_bytes().decode("ascii")


if __name__ == "__main__":
    unittest.main()
