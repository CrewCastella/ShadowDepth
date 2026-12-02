"""OS ごとの違い（Windows と macOS）をまとめる。"""

import os
import subprocess
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def site_packages(venv: Path) -> Path:
    """venv のパッケージのフォルダ。"""
    if IS_WINDOWS:
        return venv / "Lib" / "site-packages"
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    return venv / "lib" / version / "site-packages"


def open_target(target: str | Path) -> None:
    """ファイル・フォルダ・URL を、OS の既定のアプリで開く。"""
    if IS_WINDOWS:
        os.startfile(target)
    elif IS_MAC:
        subprocess.Popen(["open", "--", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def reveal_file(path: Path) -> None:
    """ファイルを、エクスプローラー（Windows）か Finder（Mac）で選択して表示する。"""
    if IS_WINDOWS:
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif IS_MAC:
        subprocess.Popen(["open", "-R", "--", str(path)])
    else:
        open_target(path.parent)


def enable_dpi_awareness() -> None:
    """Windows の高 DPI（125%/150% 表示）で、窓と中身の倍率がずれて画面が切れるのを防ぐ。"""
    if not IS_WINDOWS:
        return
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Aware
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def mark_running() -> None:
    """Windows のインストーラが「起動中」と分かるための目印（プロセスが終わると自動で消える）。"""
    if IS_WINDOWS:
        import ctypes

        ctypes.windll.kernel32.CreateMutexW(None, False, "ShadowDepthAppMutex")


def show_error(title: str, message: str) -> None:
    """コンソールが無いので、起動できないときは画面で知らせる。"""
    try:
        if IS_WINDOWS:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
        elif IS_MAC:
            script = ("on run argv\n"
                      "display dialog (item 2 of argv) with title (item 1 of argv) buttons {\"OK\"} "
                      "default button 1 with icon stop\n"
                      "end run")
            subprocess.run(["osascript", "-e", script, title, message], check=False, timeout=600)
    except Exception:  # noqa: BLE001  通知できなくても、元のエラーはログに残っている
        pass
