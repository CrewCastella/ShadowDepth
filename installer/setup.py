"""ShadowDepth のセットアップ（install.ps1 / install.command から呼ばれる。標準ライブラリだけで動く）。

GPU を調べて、合った PyTorch と依存パッケージを .venv に入れ、モデルを取得して動作を確かめる。
Mac（Apple Silicon）では、GPU の判定は要らず、MPS 対応の PyTorch を入れる。

usage: python installer/setup.py [--backend auto|nvidia|amd|intel|apple|cpu] [--gfx gfx1201]
                                 [--skip-model] [--no-shortcut] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "cache" / "setup.log"
VENV = ROOT / ".venv"
VENV_PYTHON = VENV / "Scripts" / "python.exe" if IS_WINDOWS else VENV / "bin" / "python"
MARKER = VENV / "shadowdepth-backend.txt"  # このインストーラが作った環境の目印
PYTHON_VERSION = "3.12"

# AMD の公式配布元。GPU の型 (gfx) ごとの追加パッケージを指定して入れる
AMD_INDEX = "https://stable.repo.amd.com/rocm/whl-next/"
AMD_TORCH = "2.15.0+rocm10.2.0"

# Windows で自動的に ROCm を選ぶ GPU（AMD が Windows の対応表に載せている型）。上から順に調べる
AMD_SUPPORTED = [
    ("gfx1201", r"RX 9070|AI PRO R9[67]00"),
    ("gfx1200", r"RX 9060"),
    ("gfx1100", r"RX 7900|PRO W7900"),
    ("gfx1101", r"RX 7800(?! ?S)|RX 7700(?! ?S)"),
]

TORCH_DEVICE = {"nvidia": "cuda", "amd": "cuda", "intel": "xpu", "apple": "mps", "cpu": "cpu"}
LABEL = {"nvidia": "NVIDIA (CUDA)", "amd": "AMD (ROCm)", "intel": "Intel (XPU)", "apple": "Apple Silicon (MPS)",
         "cpu": "CPU のみ"}


@dataclass
class Plan:
    backend: str
    gpu: str | None = None
    gfx: str | None = None
    note: str | None = None


def amd_gfx(name: str) -> str | None:
    return next((gfx for gfx, pattern in AMD_SUPPORTED if re.search(pattern, name, re.IGNORECASE)), None)


def choose_plan(gpus: list[dict]) -> Plan:
    """GPU の一覧（Name と PNPDeviceID）から、入れる PyTorch の種類を決める。"""
    def vendor(g, code):
        return f"VEN_{code}" in (g.get("PNPDeviceID") or "").upper()

    for g in gpus:
        if vendor(g, "10DE"):
            return Plan("nvidia", g["Name"])
    amd = [g for g in gpus if vendor(g, "1002")]
    for g in amd:
        if gfx := amd_gfx(g["Name"]):
            return Plan("amd", g["Name"], gfx)
    for g in gpus:
        # Intel の GPU のうち PyTorch が対応するのは Arc（内蔵の "Arc Graphics" を含む）
        if vendor(g, "8086") and re.search(r"\bArc\b", g["Name"].replace("(TM)", " ").replace("(R)", " ")):
            return Plan("intel", g["Name"])
    if amd:
        return Plan("cpu", amd[0]["Name"], note=(
            f"{amd[0]['Name']} は自動では対応しないため、CPU 版を入れます。\n"
            "ROCm を試す場合は、GPU の型を指定して実行し直してください（動作は未確認です）:\n"
            "  install.cmd -Backend amd -Gfx gfx1102"))
    return Plan("cpu", note="対応する GPU が見つからないため、CPU 版を入れます。")


def torch_args(plan: Plan) -> list[str]:
    """PyTorch を入れる `uv pip install` の引数。torchvision はアプリで使わないので入れない。"""
    if plan.backend == "amd":
        return ["--index", AMD_INDEX, f"torch[device-{plan.gfx}]=={AMD_TORCH}"]
    if plan.backend == "apple":
        return ["torch>=2.4"]  # Mac 向けの標準の配布に MPS が入っている
    backend = {"nvidia": "auto", "intel": "xpu", "cpu": "cpu"}[plan.backend]  # auto はドライバの版から CUDA を選ぶ
    return ["--torch-backend", backend, "torch>=2.4"]


# ---------- 実行 ----------
def powershell(command: str) -> str:
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + command],
        capture_output=True, encoding="utf-8", check=True)
    return r.stdout.strip()


def mac_chip() -> str:
    """Mac のチップの名前（例: Apple M2 Pro）。分からなければ空。"""
    try:
        return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, encoding="utf-8",
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def choose_plan_mac(machine: str, chip: str = "") -> Plan:
    """Mac で入れる PyTorch の種類。Apple Silicon だけが GPU (MPS) を使える。"""
    if machine == "arm64":
        return Plan("apple", chip or "Apple Silicon")
    raise ValueError("Intel の Mac には対応していません（PyTorch が Intel の Mac 向けの配布をやめたため）。"
                     "Apple Silicon（M1 以降）の Mac で実行してください。")


def detect_gpus() -> list[dict]:
    if IS_MAC:
        return [{"Name": mac_chip() or "Apple Silicon", "PNPDeviceID": None}]
    out = powershell("ConvertTo-Json -InputObject @(Get-CimInstance Win32_VideoController |"
                     " Select-Object Name, PNPDeviceID)")
    return json.loads(out or "[]")


def log(text: str) -> None:
    """失敗の原因を後から調べられるように、進み具合を cache/setup.log に残す。"""
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text.strip()}\n")
    except OSError:
        pass  # 記録できなくても導入は続ける


def run(command: list, **kw) -> None:
    """コマンドを実行する。出力は進み具合が見えるようにそのまま画面に出し、結果だけを記録する。"""
    command = [str(c) for c in command]
    log("run: " + subprocess.list2cmdline(command))
    code = subprocess.run(command, **kw).returncode
    log(f"exit code: {code}")
    if code:
        raise subprocess.CalledProcessError(code, command)


def step(text: str) -> None:
    log(f"==> {text}")
    print(f"\n==> {text}", flush=True)


def fail(text: str):
    log(f"[失敗] {text}")
    print(f"\n[失敗] {text}\n記録: {LOG}", flush=True)
    sys.exit(1)


def prepare_venv(uv: str, plan: Plan, force: bool) -> None:
    wanted = f"{plan.backend} {plan.gfx or ''}".strip()
    if VENV.exists():
        current = MARKER.read_text(encoding="utf-8").strip() if MARKER.exists() else None
        if current == wanted and VENV_PYTHON.exists():
            print(f"{VENV} をそのまま使います。")
            return
        if current is None and not force:
            fail(f"{VENV} はこのインストーラが作ったものではないので、消しません。\n"
                 "作り直してよければ -Force を付けて実行してください。")
        print("GPU の種類が変わるので、環境を作り直します。")
    run([uv, "venv", VENV, "--python", sys.executable, "--clear"])
    MARKER.write_text(wanted, encoding="utf-8")


# 実際にアプリが使う種類の計算を GPU で一度通す
SMOKE = r"""
import sys
sys.path.insert(0, sys.argv[1])
import torch, torch.nn.functional as F
import depth
device = depth.pick_device(torch)
if device != sys.argv[2]:
    sys.exit(f"PyTorch {torch.__version__} で {sys.argv[2]} が使えません（使えるのは {device} です）")
x = torch.randn(1, 8, 64, 64, device=device)
with torch.autocast(device_type=device, dtype=torch.float16, enabled=device in depth.AMP_DEVICES):
    y = F.conv_transpose2d(F.conv2d(x, torch.randn(8, 8, 3, 3, device=device), padding=1),
                           torch.randn(8, 8, 2, 2, device=device), stride=2)
    q = torch.randn(1, 4, 256, 64, device=device)
    z = F.scaled_dot_product_attention(q, q, q)
assert torch.isfinite(y.float()).all() and torch.isfinite(z.float()).all()
name = {"cuda": lambda: torch.cuda.get_device_name(0), "xpu": lambda: torch.xpu.get_device_name(0),
        "mps": lambda: "Apple GPU"}.get(device, lambda: "CPU")()
print(f"PyTorch {torch.__version__} / {device}: {name}")
"""

DOWNLOAD = r"""
import sys
sys.path.insert(0, sys.argv[1])
import depth
from huggingface_hub import hf_hub_download
hf_hub_download(depth.REPO, depth.FILENAME, revision=depth.REVISION)
"""

DOWNLOAD_SAM = r"""
import sys
sys.path.insert(0, sys.argv[1])
from segmentation import load_pretrained
load_pretrained()
"""

INFERENCE = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import numpy as np
import depth
model = depth.load_model()
raw = {}
model.register_forward_hook(lambda module, args, output: raw.update(output))
rgb = np.random.default_rng(0).integers(0, 256, (720, 1280, 3), dtype=np.uint8)
t = time.perf_counter()
inverse = depth.predict_inverse_depth(model, rgb)
# 深度の後処理は壊れた値 (NaN) を深度 0 に置き換えるので、モデルの出力そのものも調べる
broken = [k for k in ("points", "mask", "metric_scale") if not raw[k].isfinite().all()]
if broken:
    sys.exit("モデルの出力に壊れた値 (NaN / Inf) があります: " + ", ".join(broken))
assert inverse.shape == (720, 1280) and np.isfinite(inverse).all()
# 正常な GPU では、この乱数の画像でも深度が出る
if not (inverse > 0).any():
    sys.exit("深度がすべて 0 になりました")
print(f"テスト推論に成功しました（{time.perf_counter() - t:.1f} 秒）")
"""


def venv_python(code: str, *args: str, capture: bool = True) -> bool:
    """.venv の Python でコードを実行する。capture なら出力（エラーの内容）も記録に残す。"""
    env = os.environ | {"MIOPEN_FIND_MODE": os.environ.get("MIOPEN_FIND_MODE", "FAST"), "PYTHONUTF8": "1"}
    r = subprocess.run([str(VENV_PYTHON), "-c", code, str(ROOT / "shadowdepth"), *args], env=env,
                       **({"capture_output": True, "encoding": "utf-8", "errors": "replace"} if capture else {}))
    if capture:
        output = (r.stdout + r.stderr).strip()
        print(output, flush=True)
        log(output)
    log(f"exit code: {r.returncode}")
    return r.returncode == 0


def has_webview2() -> bool:
    import winreg

    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, base in [(winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"),
                       (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"), (winreg.HKEY_CURRENT_USER, "SOFTWARE\\")]:
        try:
            with winreg.OpenKey(hive, base + key) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def default_settings() -> None:
    """初めて入れるときは、保存先をピクチャの中にする（設定があれば変えない）。"""
    settings = ROOT / "cache" / "settings.json"
    if settings.exists():
        return
    pictures = str(Path.home() / "Pictures") if IS_MAC else powershell("[Environment]::GetFolderPath('MyPictures')")
    if pictures:
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"out_dir": str(Path(pictures) / "ShadowDepth")}, ensure_ascii=False, indent=2),
                            encoding="utf-8")


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["auto", "nvidia", "amd", "intel", "apple", "cpu"], default="auto")
    ap.add_argument("--gfx", help="AMD の GPU の型（例: gfx1201）。--backend amd と一緒に使う")
    ap.add_argument("--skip-model", action="store_true", help="モデルを今は取得しない")
    ap.add_argument("--no-shortcut", action="store_true")
    ap.add_argument("--no-desktop", action="store_true", help="デスクトップにはショートカットを作らない")
    ap.add_argument("--force", action="store_true", help="手で作った .venv も作り直す")
    ap.add_argument("--dry-run", action="store_true", help="判定結果と実行内容を表示するだけ")
    return ap.parse_args(argv)


def resolve_plan(args, gpus: list[dict]) -> Plan:
    if IS_MAC:
        detected = choose_plan_mac(platform.machine(), gpus[0]["Name"] if gpus else "")
        if args.gfx or args.backend not in ("auto", "apple", "cpu"):
            raise ValueError("Mac で選べるのは --backend apple か --backend cpu です")
        return detected if args.backend != "cpu" else Plan("cpu", detected.gpu)
    detected = choose_plan(gpus)
    if args.backend == "apple":
        raise ValueError("--backend apple は Mac でだけ選べます")
    if args.backend == "auto":
        if args.gfx:
            raise ValueError("-Gfx は -Backend amd と一緒に指定してください")
        return detected
    gfx = None
    if args.backend == "amd":
        gfx = args.gfx or next((g for g in (amd_gfx(x["Name"]) for x in gpus) if g), None)
        if not gfx or not re.fullmatch(r"gfx[0-9a-f]{3,5}", gfx):
            raise ValueError("AMD の GPU の型が分かりません。-Gfx gfx1102 のように指定してください")
    return Plan(args.backend, detected.gpu, gfx)


def use_utf8_output() -> None:
    """出力が画面ではなくパイプのとき（インストーラの画面から実行したとき）に、順番と文字化けを防ぐ。

    install.ps1 は -I を付けて実行するので PYTHONUTF8 が効かない。ここで同じ指定を反映する。
    """
    if os.environ.get("PYTHONUTF8") == "1":
        for stream in (sys.stdout, sys.stderr):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


def main(argv=None):
    use_utf8_output()
    args = parse_args(argv)
    step("GPU を調べています")
    gpus = detect_gpus()
    for g in gpus:
        print(f"  - {g['Name']}")
    try:
        plan = resolve_plan(args, gpus)
    except ValueError as e:
        fail(str(e))
    print(f"入れる種類: {LABEL[plan.backend]}" + (f" / {plan.gfx}" if plan.gfx else ""))
    if plan.note:
        print(plan.note)
    if plan.backend == "cpu":
        print("注意: CPU では深度の計算がとても遅くなります（1枚に数分かかることがあります）。")
    retry_cpu = "./install.command --backend cpu" if IS_MAC else "install.cmd -Backend cpu"

    uv = os.environ.get("SHADOWDEPTH_UV") or shutil.which("uv") or "uv"
    install_torch = [uv, "pip", "install", "--python", VENV_PYTHON, *torch_args(plan)]
    install_rest = [uv, "pip", "install", "--python", VENV_PYTHON, "-r", ROOT / "requirements.txt"]
    if args.dry_run:
        print("\n実行する内容（--dry-run のため実行しません）:")
        for c in (install_torch, install_rest):
            print("  " + subprocess.list2cmdline([str(x) for x in c]))
        return

    try:
        step("Python の環境を作ります (.venv)")
        prepare_venv(uv, plan, args.force)
        step("PyTorch を入れます（数 GB になることがあります）")
        run(install_torch)
        step("残りのパッケージを入れます")
        run(install_rest)
    except subprocess.CalledProcessError:
        fail("インストールに失敗しました。上のエラーを確認してください。ShadowDepth が起動中なら終了してください。")

    step("GPU で計算できるか確かめます" if plan.backend != "cpu" else "PyTorch を確かめます")
    if not venv_python(SMOKE, TORCH_DEVICE[plan.backend]):
        fail("PyTorch の確認に失敗しました。\n" + (
             "  - macOS を最新にして、もう一度実行してください\n"
             if IS_MAC else
             "  - グラフィックドライバを最新にして、もう一度実行してください\n"
             "  - 「DLL load failed」と出る場合は Microsoft Visual C++ 再頒布可能パッケージを入れてください\n"
             "    https://aka.ms/vs/17/release/vc_redist.x64.exe\n") +
             f"  - GPU を使わずに入れるには: {retry_cpu}")

    if not args.skip_model:
        step("深度推定モデルを取得します")
        if not venv_python(DOWNLOAD, capture=False):  # ダウンロードの進み具合を画面に出す
            fail("深度推定モデルを取得できませんでした。通信を確認して、もう一度実行してください。")
        step("被写体選択モデルを取得します")
        if not venv_python(DOWNLOAD_SAM, capture=False):
            fail("被写体選択モデルを取得できませんでした。通信を確認して、もう一度実行してください。")
        if plan.backend != "cpu":
            step("テスト推論をします")
            if not venv_python(INFERENCE):
                fail(f"テスト推論に失敗しました。{'macOS' if IS_MAC else 'ドライバ'}を最新にするか、{retry_cpu} を試してください。")

    default_settings()
    if IS_WINDOWS and not has_webview2():
        print("\n[注意] 画面の表示に必要な WebView2 ランタイムが見つかりません。次から入れてください:\n"
              "  https://developer.microsoft.com/microsoft-edge/webview2/")
    if not args.no_shortcut:
        step("ショートカットを作ります")
        places = ["--startmenu"] if args.no_desktop else ["--desktop", "--startmenu"]
        run([VENV_PYTHON, ROOT / "shadowdepth" / "make_shortcut.py", *places])

    step("完了しました")
    shortcut = ("Launchpad や Spotlight（~/Applications の ShadowDepth）から起動できます。" if IS_MAC
                else "スタートメニューなどの ShadowDepth から起動できます。")
    print(shortcut if not args.no_shortcut else f'起動: "{VENV_PYTHON}" "{ROOT / "shadowdepth" / "app.py"}"')


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        raise
