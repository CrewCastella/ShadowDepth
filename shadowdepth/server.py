"""ShadowDepth: 写真に後からピントを合わせるローカルサーバー。

深度推定は MoGe-2 ViT-L（depth.py に登録されたモデル）。結果は cache/ に保存し、
ボケ処理とレタッチはブラウザ側（WebGL）でリアルタイムに行う。

読み込む写真は「選んだファイル」か「選んだフォルダの中身」。どちらもセッション中の一覧
（_photos）に登録され、登録済みの写真だけが API から読める。
API を使えるのは、起動時の URL で開いた画面だけ（security.py）。

usage: python shadowdepth/server.py [--port 8765] [--photos <フォルダ>]
"""

import os

# AMD (ROCm) の MIOpen は初回に畳み込みの総当たり計測をして非常に遅いので FAST を既定にする。
os.environ.setdefault("MIOPEN_FIND_MODE", "FAST")

import argparse
import hashlib
import json
import subprocess
import threading
import time
import traceback
import urllib.parse
from pathlib import Path

import numpy as np
from PIL import Image

import depth
import security

APP_DIR = Path(__file__).resolve().parent
PROJECT = APP_DIR.parent
CACHE = PROJECT / "cache"
SETTINGS = CACHE / "settings.json"
EXTS = {".png", ".jpg", ".jpeg"}
VRCHAT_DIR = Path.home() / "Pictures" / "VRChat"

_gpu_lock = threading.Lock()
_state_lock = threading.Lock()
_models: dict = {}  # key -> 読み込み済みのモデル
_photos: dict[str, Path] = {}  # id -> path（表示順）
_source: dict = {"mode": "files", "folder": None}


# ---------- 設定 ----------
def _load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_settings(**kw) -> None:
    s = _load_settings() | kw
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def out_dir() -> Path:
    return Path(_load_settings().get("out_dir") or (PROJECT / "out" / "refocus"))


def set_out_dir(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    _save_settings(out_dir=str(p))
    return p


def dialog_dir() -> Path:
    """ファイル選択ダイアログの初期フォルダ（前回開いた場所、無ければ VRChat の写真フォルダ）。"""
    d = _load_settings().get("last_dir")
    for c in (d, VRCHAT_DIR, Path.home() / "Pictures"):
        if c and Path(c).is_dir():
            return Path(c)
    return Path.home()


# ---------- 写真一覧 ----------
def _pid(p: Path) -> str:
    return hashlib.sha1(str(p).lower().encode()).hexdigest()[:16]


def _cache_key(p: Path) -> str:
    st = p.stat()
    return hashlib.sha1(f"{str(p).lower()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:20]


def _is_photo(p: Path) -> bool:
    return p.suffix.lower() in EXTS and p.is_file()


def open_folder(folder: str) -> None:
    root = Path(folder).resolve()
    if not root.is_dir():
        raise FileNotFoundError(folder)
    files = [p for p in root.rglob("*") if _is_photo(p)]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    with _state_lock:
        _photos.clear()
        _photos.update({_pid(p): p for p in files})
        _source.update(mode="folder", folder=str(root))
    _save_settings(last_dir=str(root))


def add_photos(paths: list[str]) -> str | None:
    """選んだ・ドロップしたファイルやフォルダの写真を、今の一覧の後ろに追加する。

    戻り値は画面で選ぶ写真の id（追加した先頭。すべて一覧にあれば、その先頭）。写真が無ければ None。
    """
    items = [Path(x).resolve() for x in paths]
    files = [p for x in items for p in (x.rglob("*") if x.is_dir() else [x]) if _is_photo(p)]
    if not files:
        return None
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    found = {_pid(p): p for p in files}
    folder = items[0] if len(items) == 1 and items[0].is_dir() else None
    with _state_lock:
        added = [pid for pid in found if pid not in _photos]
        if not _photos and folder:
            _source.update(mode="folder", folder=str(folder))
        elif added:
            _source.update(mode="files", folder=None)
        _photos.update({pid: found[pid] for pid in added})
    _save_settings(last_dir=str(folder or files[0].parent))
    return added[0] if added else next(iter(found))


def remove_photo(pid: str) -> None:
    """写真を一覧から外す。ファイルは削除しない。"""
    with _state_lock:
        _photos.pop(pid, None)
        if not _photos:
            _source.update(mode="files", folder=None)


def state() -> dict:
    with _state_lock:
        items = list(_photos.items())
        src = dict(_source)
    return {
        "source": src,
        "out_dir": str(out_dir()),
        "models": [{"key": m.key, "label": m.label, "badge": m.badge, "size": m.size,
                    "downloaded": m.is_downloaded()} for m in depth.MODELS.values()],
        "photos": [
            {"id": pid, "name": p.name, "path": str(p),
             # 一覧に残っている間にファイルが消されても、一覧の操作は続けられるようにする
             "cached": {k: p.is_file() and depth_cache_path(p, k).exists() for k in depth.MODELS}}
            for pid, p in items
        ],
    }


def resolve_photo(pid: str) -> Path:
    with _state_lock:
        p = _photos.get(pid)
    if p is None or not p.is_file():
        raise FileNotFoundError(pid)
    return p


# ---------- 深度・サムネイル ----------
def depth_cache_path(path: Path, key: str) -> Path:
    return CACHE / "depth" / depth.MODELS[key].cache_dir / f"{_cache_key(path)}.npy"


def get_model(key: str):
    if key not in _models:
        t0 = time.perf_counter()
        _models[key] = depth.MODELS[key].load()
        print(f"[model] {key} loaded in {time.perf_counter() - t0:.1f}s", flush=True)
    return _models[key]


def compute_inverse_depth(path: Path, key: str) -> np.ndarray:
    """逆深度 (1/m, 無限遠は 0) を float16 で返す。キャッシュがあればそれを使う。"""
    cache = depth_cache_path(path, key)
    if cache.exists():
        return np.load(cache)
    with _gpu_lock:
        if cache.exists():
            return np.load(cache)
        model = get_model(key)
        t0 = time.perf_counter()
        inv = depth.MODELS[key].predict(model, path).astype(np.float16)
        print(f"[depth] {key} {path.name} {time.perf_counter() - t0:.1f}s", flush=True)
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp.npy")
        np.save(tmp, inv)
        tmp.replace(cache)
        return inv


def thumbnail(path: Path) -> Path:
    t = CACHE / "thumbs" / f"{_cache_key(path)}.jpg"
    if not t.exists():
        t.parent.mkdir(parents=True, exist_ok=True)
        im = Image.open(path).convert("RGB")
        im.thumbnail((360, 360))
        im.save(t, quality=82)
    return t


# ---------- HTTP ----------
class Handler(security.GuardedHandler):
    def log_message(self, fmt, *args):  # noqa: D102
        if "/api/thumb" not in getattr(self, "path", ""):
            print("[http] " + security.redact(fmt % args), flush=True)

    def _send(self, code: int, body: bytes, ctype: str, headers: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def _file(self, path: Path, ctype: str, cache: bool = True):
        self._send(200, path.read_bytes(), ctype,
                   {"Cache-Control": "max-age=86400" if cache else "no-store"})

    def _body_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):  # noqa: D102
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                return self._file(APP_DIR / "static" / "index.html", "text/html; charset=utf-8", False)
            if url.path in ("/retouch.js", "/crop.js", "/history.js"):
                return self._file(APP_DIR / "static" / url.path[1:], "text/javascript; charset=utf-8", False)
            if url.path == "/favicon.ico":
                return self._file(APP_DIR / "shadowdepth.ico", "image/x-icon")
            if url.path == "/api/state":
                return self._json(state())
            if url.path == "/api/thumb":
                return self._file(thumbnail(resolve_photo(q["id"])), "image/jpeg")
            if url.path == "/api/image":
                p = resolve_photo(q["id"])
                ctype = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
                return self._file(p, ctype)
            if url.path == "/api/depth":
                key = q.get("model") or next(iter(depth.MODELS))
                if key not in depth.MODELS:
                    return self._json({"error": "unknown model"}, 400)
                inv = compute_inverse_depth(resolve_photo(q["id"]), key)
                h, w = inv.shape
                return self._send(200, inv.astype("<f2").tobytes(), "application/octet-stream",
                                  {"X-Width": str(w), "X-Height": str(h), "Cache-Control": "no-store"})
            return self._json({"error": "not found"}, 404)
        except FileNotFoundError:
            return self._json({"error": "photo not found"}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    def do_POST(self):  # noqa: D102
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path == "/api/add-photos":
                selected = add_photos(self._body_json().get("paths", []))
                if selected is None:
                    return self._json({"error": "PNG / JPG の写真が見つかりません"}, 400)
                return self._json(state() | {"selected": selected})
            if url.path == "/api/remove-photo":
                remove_photo(self._body_json()["id"])
                return self._json(state())
            if url.path == "/api/open-folder":
                open_folder(self._body_json()["path"])
                return self._json(state())
            if url.path == "/api/out-dir":
                set_out_dir(self._body_json()["path"])
                return self._json(state())
            if url.path == "/api/segment":
                import segmentation
                body = self._body_json()
                points = [(float(x), float(y)) for x, y in body["points"]]
                key = body.get("model") or next(iter(depth.MODELS))
                inside = all(0 <= x <= 1 and 0 <= y <= 1 for x, y in points)
                if not (3 <= len(points) <= 2000 and inside) or key not in depth.MODELS:
                    return self._json({"error": "invalid selection"}, 400)
                path = resolve_photo(body["id"])
                inv = compute_inverse_depth(path, key)
                with _gpu_lock:
                    mask = segmentation.segment(path, inv, points)
                return self._send(200, mask, "image/png", {"Cache-Control": "no-store"})
            if url.path == "/api/save":
                src = resolve_photo(q["id"])
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if not body.startswith(b"\x89PNG\r\n\x1a\n"):
                    return self._json({"error": "PNG ではないデータは保存できません"}, 400)
                out = out_dir()
                out.mkdir(parents=True, exist_ok=True)
                dst = out / f"{src.stem}_shadowdepth.png"
                i = 2
                while dst.exists():
                    dst = out / f"{src.stem}_shadowdepth{i}.png"
                    i += 1
                dst.write_bytes(body)
                print(f"[save] {dst}", flush=True)
                return self._json({"path": str(dst)})
            if url.path == "/api/reveal":
                # 最後に保存したファイルをエクスプローラーで選択表示（無ければ保存フォルダを開く）
                out = out_dir()
                out.mkdir(parents=True, exist_ok=True)
                target = Path(q["path"]) if "path" in q else None
                if target and target.exists() and target.resolve().parent == out.resolve():
                    subprocess.Popen(["explorer", "/select,", str(target.resolve())])
                else:
                    os.startfile(out)
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except FileNotFoundError as e:
            return self._json({"error": f"見つかりません: {e}"}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)


def make_server(port: int = 0, photos: Path | None = None) -> security.LocalServer:
    """サーバーを作る（port=0 なら空きポートを OS に選ばせる）。serve_forever は呼び出し側で。

    画面は返り値の launch_url で開く。
    """
    if photos is not None:
        open_folder(str(photos))
    return security.LocalServer(port, Handler)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--photos", type=Path, default=None, help="起動時に開くフォルダ")
    args = ap.parse_args()
    srv = make_server(args.port, args.photos)
    print(f"ShadowDepth: ブラウザで次の URL を開いてください（この URL は他の人に見せないでください）\n"
          f"{srv.launch_url}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
