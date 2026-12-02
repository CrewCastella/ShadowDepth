"""ShadowDepth デスクトップアプリ: ローカルサーバーを裏で起動し、専用ウィンドウで開く。

Windows ではウィンドウに WebView2、Mac では WKWebView を使う。

Windows のショートカットは uv の venv の pythonw.exe ではなく、その元の pythonw.exe を直接起動する
（venv の pythonw.exe は内部で python.exe を呼ぶためコンソール窓が出てしまう）。
venv のパッケージはここで site-packages を追加して読み込む。
Mac では ShadowDepth.app が、venv の python でこのファイルを起動する。

usage: pythonw shadowdepth/app.py   （Mac は python3 shadowdepth/app.py。ログは cache/shadowdepth.log）
"""

import json
import os
import site
import sys
import threading
import traceback
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT = APP_DIR.parent
LOG = PROJECT / "cache" / "shadowdepth.log"

sys.path.insert(0, str(APP_DIR))
import osutil  # noqa: E402

os.environ.setdefault("MIOPEN_FIND_MODE", "FAST")
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

osutil.enable_dpi_awareness()

# 元の pythonw.exe で起動されたときだけ、このフォルダの環境のパッケージを読み込む。
# .venv はインストーラが作る環境。.venv-rocm は手で作った開発環境
if sys.prefix == sys.base_prefix:
    for _name in (".venv", ".venv-rocm"):
        _site = osutil.site_packages(PROJECT / _name)
        if _site.is_dir():
            site.addsitedir(str(_site))  # .pth も処理される
            break

# アプリはコンソール無しで起動されるので、出力は常にログファイルへ
LOG.parent.mkdir(parents=True, exist_ok=True)
sys.stdout = sys.stderr = open(LOG, "a", encoding="utf-8", buffering=1)

INSTALLER = "install.cmd" if osutil.IS_WINDOWS else "install.command"


def _show_error(error: BaseException) -> None:
    osutil.show_error(
        "ShadowDepth", f"ShadowDepth を起動できませんでした。\n\n{error}\n\n詳しくは次のログを見てください:\n{LOG}\n\n"
        f"{INSTALLER} を実行し直すと直ることがあります。")


try:
    import server  # noqa: E402
    import webview  # noqa: E402
    from webview.dom import DOMEventHandler  # noqa: E402
except Exception as e:
    traceback.print_exc()
    _show_error(e)
    raise

IMAGE_TYPES = ("画像ファイル (*.png;*.jpg;*.jpeg;*.heic;*.heif;*.avif)", "すべてのファイル (*.*)")


def _dialog(kind: str):
    fd = getattr(webview, "FileDialog", None)
    if fd is not None:
        return {"open": fd.OPEN, "folder": fd.FOLDER}[kind]
    return {"open": webview.OPEN_DIALOG, "folder": webview.FOLDER_DIALOG}[kind]


class Api:
    """ページの JS から window.pywebview.api.* で呼べるネイティブ機能。"""

    def pick_files(self):
        r = webview.windows[0].create_file_dialog(
            _dialog("open"), directory=str(server.dialog_dir()), allow_multiple=True, file_types=IMAGE_TYPES)
        return list(r) if r else []

    def pick_folder(self, start: str | None = None):
        r = webview.windows[0].create_file_dialog(
            _dialog("folder"), directory=start or str(server.dialog_dir()))
        return r[0] if r else None


def bind_drop(window):
    """ドラッグ&ドロップされたファイルのフルパスをページに渡す。

    ページの JS からはパスが見えないので、pywebview の drop イベント（Python 側）で受け取る。
    """
    def on_drop(e):
        files = e["dataTransfer"].get("files", [])
        if not files:
            return
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        window.evaluate_js(f"openDropped({json.dumps(paths)})")

    window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True)


def name_mac_app() -> None:
    """Mac のメニューバーと Dock の名前が Python にならないようにする。"""
    if not osutil.IS_MAC:
        return
    try:
        import AppKit

        info = AppKit.NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = "ShadowDepth"
    except Exception:  # noqa: BLE001  名前が Python のままになるだけ
        traceback.print_exc()


def main():
    osutil.mark_running()
    name_mac_app()
    srv = server.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"ShadowDepth app: {srv.url}", flush=True)  # トークン入りの URL はログに残さない

    window = webview.create_window("ShadowDepth", srv.launch_url, js_api=Api(), width=1600, height=960,
                                   min_size=(900, 600), background_color="#0F0E17")
    window.events.loaded += lambda: bind_drop(window)
    # private_mode=False でページの localStorage などを次回も残す
    # icon を渡さないと、ウィンドウとタスクバー（Mac では Dock）が Python のアイコンになる
    icon = APP_DIR / ("shadowdepth.ico" if osutil.IS_WINDOWS else "shadowdepth.png")
    webview.start(private_mode=False, storage_path=str(PROJECT / "cache" / "webview"), icon=str(icon))
    srv.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        _show_error(e)
        raise
