"""アイコンを作り、ShadowDepth のショートカットを作成する。

Windows では ShadowDepth.lnk、Mac では ShadowDepth.app（ダブルクリックで起動できるアプリ）を作る。

usage: python shadowdepth/make_shortcut.py [--desktop] [--startmenu]
  既定ではプロジェクト直下に作る。指定した場所にも作る
  （--startmenu は Windows ではスタートメニュー、Mac では ~/Applications）。
"""

import argparse
import plistlib
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

APP_DIR = Path(__file__).resolve().parent
PROJECT = APP_DIR.parent
ICON = APP_DIR / "shadowdepth.ico"
ICON_PNG = APP_DIR / "shadowdepth.png"  # Mac の Dock に出すアイコン


def draw_icon():
    s = 512
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    bg = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(bg).rounded_rectangle([16, 16, s - 16, s - 16], 110, fill=(28, 30, 40, 255))
    im.alpha_composite(bg)
    # ぼけた光の玉
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    for (x, y, r, c) in [(150, 150, 70, (255, 214, 140)), (330, 120, 50, (255, 170, 200)),
                         (380, 300, 80, (140, 190, 255)), (140, 360, 45, (200, 255, 210))]:
        g.ellipse([x - r, y - r, x + r, y + r], fill=c + (150,))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(3)))
    # くっきりしたピントリング
    d = ImageDraw.Draw(im)
    d.ellipse([176, 176, 336, 336], outline=(255, 255, 255, 255), width=22)
    d.ellipse([240, 240, 272, 272], fill=(255, 255, 255, 255))
    return im


def make_icon() -> None:
    im = draw_icon()
    im.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def make_lnk(path: Path) -> None:
    # venv の pythonw.exe はコンソール付きの python.exe を呼んでしまうので、元の pythonw.exe を使う
    pyw = Path(getattr(sys, "_base_executable", sys.executable)).with_name("pythonw.exe")
    def quote(value) -> str:  # PowerShell の '...' の中では ' を '' と書く（ユーザー名に ' があっても壊れないように）
        return "'" + str(value).replace("'", "''") + "'"

    arguments = f'"{APP_DIR / "app.py"}"'
    ps = f"""
$s = (New-Object -ComObject WScript.Shell).CreateShortcut({quote(path)})
$s.TargetPath = {quote(pyw)}
$s.Arguments = {quote(arguments)}
$s.WorkingDirectory = {quote(PROJECT)}
$s.IconLocation = {quote(ICON)}
$s.Description = 'ShadowDepth - VRゲームの写真に後からピントを合わせる'
$s.Save()
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    print(f"created {path}")


LAUNCHER = """#!/bin/sh
# ShadowDepth を起動する。フォルダを移動したときは、install.command をもう一度実行する。
exec {python} {app}
"""


def make_app(path: Path) -> None:
    """Mac のアプリ（ShadowDepth.app）を作る。中身は、.venv の Python で app.py を起動するだけ。"""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)
    macos, resources = path / "Contents" / "MacOS", path / "Contents" / "Resources"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)

    launcher = macos / "ShadowDepth"
    # sys.executable は .venv/bin/python。実体にたどらずに使うと、.venv のパッケージが読み込まれる
    launcher.write_text(LAUNCHER.format(python=shlex.quote(sys.executable), app=shlex.quote(str(APP_DIR / "app.py"))),
                        encoding="utf-8")
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    draw_icon().save(resources / "ShadowDepth.icns", format="ICNS")
    with (path / "Contents" / "Info.plist").open("wb") as f:
        plistlib.dump({
            "CFBundleName": "ShadowDepth",
            "CFBundleDisplayName": "ShadowDepth",
            "CFBundleIdentifier": "io.github.crewcastella.shadowdepth",
            "CFBundleExecutable": "ShadowDepth",
            "CFBundleIconFile": "ShadowDepth",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": app_version(),
            "LSApplicationCategoryType": "public.app-category.photography",
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
        }, f)
    # アイコンの表示を更新させる
    path.touch()
    print(f"created {path}")


def app_version() -> str:
    sys.path.insert(0, str(APP_DIR))
    from version import VERSION

    return VERSION


def main_mac(args) -> None:
    make_app(PROJECT / "ShadowDepth.app")
    if args.startmenu:
        folder = Path.home() / "Applications"
        folder.mkdir(exist_ok=True)
        make_app(folder / "ShadowDepth.app")
    if args.desktop:
        make_app(Path.home() / "Desktop" / "ShadowDepth.app")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desktop", action="store_true")
    ap.add_argument("--startmenu", action="store_true")
    args = ap.parse_args()
    if not ICON.exists():
        make_icon()
    if not ICON_PNG.exists():
        draw_icon().save(ICON_PNG)
    if sys.platform == "darwin":
        return main_mac(args)
    make_lnk(PROJECT / "ShadowDepth.lnk")
    for wanted, folder in [(args.desktop, "Desktop"), (args.startmenu, "Programs")]:
        if wanted:
            # OneDrive などで移動されていても正しい場所を使う
            target = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"[Console]::OutputEncoding = [Text.Encoding]::UTF8; [Environment]::GetFolderPath('{folder}')"],
                capture_output=True, encoding="utf-8", check=True).stdout.strip()
            make_lnk(Path(target) / "ShadowDepth.lnk")


if __name__ == "__main__":
    main()
