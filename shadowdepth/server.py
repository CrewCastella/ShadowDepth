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
# Mac (MPS) で未対応の演算に当たっても止まらず、その部分だけ CPU で計算する。
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import argparse
import hashlib
import io
import json
import re
import tempfile
import threading
import time
import traceback
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

import numpy as np

import depth
import osutil
import security
import updates
from version import VERSION

APP_DIR = Path(__file__).resolve().parent
PROJECT = APP_DIR.parent
CACHE = PROJECT / "cache"
SETTINGS = CACHE / "settings.json"
PNG_CONVERSION_EXTS = {".heic", ".heif", ".avif"}
PNG_EXTS = {".png"} | PNG_CONVERSION_EXTS
EXTS = {".jpg", ".jpeg"} | PNG_EXTS
MAX_PHOTOS = 5000
MAX_IMAGE_CACHE_BYTES = 4 * 1024 ** 3
VRCHAT_DIR = Path.home() / "Pictures" / "VRChat"

_gpu_lock = threading.Lock()
_depth_request_lock = threading.Lock()
_depth_generation = 0
_state_lock = threading.Lock()
_settings_lock = threading.Lock()
_edit_lock = threading.Lock()
_image_cache_lock = threading.Lock()
_models: dict = {}  # key -> 読み込み済みのモデル
_photos: dict[str, Path] = {}  # id -> path（表示順）
_source: dict = {"mode": "files", "folder": None}
_update: dict | None = None  # 直近の確認で見つかった新しい版


# ---------- 設定 ----------
def _load_settings() -> dict:
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_settings(**kw) -> None:
    with _settings_lock:
        write_atomic(SETTINGS, json.dumps(_load_settings() | kw, ensure_ascii=False).encode("utf-8"))


def replace_with_retry(tmp: Path, path: Path) -> None:
    # Windows では他のプロセスが短時間開いていると置き換えられない。
    for attempt in range(11):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 10:
                raise
            time.sleep(0.1)


@contextmanager
def atomic_output(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
    try:
        with tmp.open("wb") as stream:
            yield stream
        replace_with_retry(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_atomic(path: Path, data: bytes) -> None:
    with atomic_output(path) as stream:
        stream.write(data)


def project_path(pid: str) -> Path:
    return CACHE / "edits" / f"{_cache_key(resolve_photo(pid))}.json"


def edit_mask_path(project: Path, mask_id: str) -> Path:
    if not re.fullmatch(r"(?:[0-9]{1,16}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", mask_id):
        raise ValueError("範囲 ID が正しくありません")
    return project.with_suffix("") / f"{mask_id}.png"


def save_edit(project: Path, payload: dict) -> None:
    if not isinstance(payload, dict) or payload.get("version") != 2:
        raise ValueError("編集データの形式が正しくありません")
    try:
        masks = {edit_mask_path(project, str(layer["maskId"]))
                 for entry in payload["entries"] for layer in entry["state"]["layers"]}
    except (KeyError, TypeError) as e:
        raise ValueError("編集データの形式が正しくありません") from e
    with _edit_lock:
        if any(not mask.is_file() for mask in masks):
            raise ValueError("編集データの範囲が見つかりません")
        write_atomic(project, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        for mask in project.with_suffix("").glob("*.png"):
            if mask not in masks:
                try:
                    mask.unlink(missing_ok=True)
                except OSError:
                    pass  # 読み込み中のファイルは次の保存で削除する


def out_dir() -> Path:
    return Path(_load_settings().get("out_dir") or (PROJECT / "out" / "refocus"))


def set_out_dir(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    validate_output_dir(p)
    p.mkdir(parents=True, exist_ok=True)
    _save_settings(out_dir=str(p))
    return p


def validate_output_dir(p: Path) -> None:
    for managed in ("cache", "shadowdepth", "installer", ".venv"):
        if p.is_relative_to((PROJECT / managed).resolve()):
            raise ValueError("アプリの管理フォルダ以外を保存先にしてください")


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


def collect_photos(paths: list[Path]) -> list[Path]:
    found = {}
    for path in paths:
        for photo in path.rglob("*") if path.is_dir() else [path]:
            if _is_photo(photo):
                found[_pid(photo)] = photo
                if len(found) > MAX_PHOTOS:
                    raise ValueError(f"写真は一覧に {MAX_PHOTOS} 枚まで追加できます")
    return sorted(found.values(), key=lambda photo: photo.stat().st_mtime, reverse=True)


def open_folder(folder: str) -> None:
    root = Path(folder).resolve()
    if not root.is_dir():
        raise FileNotFoundError(folder)
    files = collect_photos([root])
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
    files = collect_photos(items)
    if not files:
        return None
    found = {_pid(p): p for p in files}
    folder = items[0] if len(items) == 1 and items[0].is_dir() else None
    with _state_lock:
        added = [pid for pid in found if pid not in _photos]
        if len(_photos) + len(added) > MAX_PHOTOS:
            raise ValueError(f"写真は一覧に {MAX_PHOTOS} 枚まで追加できます")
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
        "theme": _load_settings().get("theme", "system"),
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


def check_update() -> dict:
    global _update
    _update = updates.check_for_update()
    return {"current": VERSION, "latest": _update and _update["version"]}


def resolve_photo(pid: str) -> Path:
    with _state_lock:
        p = _photos.get(pid)
    if p is None or not p.is_file():
        raise FileNotFoundError(pid)
    return p


# ---------- 深度・サムネイル ----------
def touch_cache(path: Path) -> None:
    try:
        os.utime(path, None)
    except OSError:
        pass


def trim_image_cache(keep: Path) -> None:
    """キャッシュを書いたとき、深度とサムネイルを最終利用の古い順に削る。"""
    candidates = []
    total = 0
    for directory, pattern in (("depth", "*.npy"), ("thumbs", "*.jpg")):
        for path in (CACHE / directory).rglob(pattern):
            try:
                st = path.stat()
            except OSError:
                continue
            total += st.st_size
            if path != keep:
                candidates.append((st.st_mtime_ns, st.st_size, path))
    for _, size, path in sorted(candidates):
        if total <= MAX_IMAGE_CACHE_BYTES:
            break
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue
        total -= size


def depth_cache_path(path: Path, key: str) -> Path:
    return CACHE / "depth" / depth.MODELS[key].cache_dir / f"{_cache_key(path)}.npy"


def get_model(key: str):
    if key not in _models:
        t0 = time.perf_counter()
        _models[key] = depth.MODELS[key].load()
        print(f"[model] {key} loaded in {time.perf_counter() - t0:.1f}s", flush=True)
    return _models[key]


class SupersededDepth(Exception):
    """GPU を待っている間に新しい表示用の深度要求が届いた。"""


def register_depth_request() -> int:
    global _depth_generation
    with _depth_request_lock:
        _depth_generation += 1
        return _depth_generation


def compute_inverse_depth(path: Path, key: str, generation: int | None = None) -> np.ndarray:
    """逆深度 (1/m, 無限遠は 0) を float16 で返す。キャッシュがあればそれを使う。"""
    cache = depth_cache_path(path, key)
    with _gpu_lock:
        with _depth_request_lock:
            if generation is not None and generation != _depth_generation:
                raise SupersededDepth
        with _image_cache_lock:
            if cache.exists():
                try:
                    inv = np.load(cache)
                except (OSError, ValueError, EOFError):
                    pass  # 壊れたキャッシュは再計算した結果で置き換える
                else:
                    touch_cache(cache)
                    return inv
        model = get_model(key)
        t0 = time.perf_counter()
        inv = depth.MODELS[key].predict(model, path).astype(np.float16)
        print(f"[depth] {key} {path.name} {time.perf_counter() - t0:.1f}s", flush=True)
        with _image_cache_lock:
            with atomic_output(cache) as stream:
                np.save(stream, inv)
            trim_image_cache(cache)
        return inv


def thumbnail(path: Path) -> Path:
    t = CACHE / "thumbs" / f"{_cache_key(path)}-rgb.jpg"
    if not t.exists():
        im = depth.open_rgb(path)
        im.thumbnail((360, 360))
        with io.BytesIO() as buffer:
            im.save(buffer, format="JPEG", quality=82)
            write_atomic(t, buffer.getvalue())
        trim_image_cache(t)
    else:
        touch_cache(t)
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

    def _image(self, path: Path, ctype: str, etag: str, *, thumbnail_path: bool = False):
        headers = {"Cache-Control": "no-cache", "ETag": f'"{etag}"'}
        if self.headers.get("If-None-Match") == headers["ETag"]:
            if thumbnail_path:
                with _image_cache_lock:
                    touch_cache(CACHE / "thumbs" / f"{etag}.jpg")
            self.send_response(304)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            return
        if thumbnail_path:
            with _image_cache_lock:
                body = thumbnail(path).read_bytes()
        elif path.suffix.lower() in PNG_CONVERSION_EXTS:
            with depth.open_photo(path) as im, io.BytesIO() as buffer:
                im.save(buffer, format="PNG")
                body = buffer.getvalue()
        else:
            body = path.read_bytes()
        self._send(200, body, ctype, headers)

    def _body_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("JSON オブジェクトを送ってください")
        return body

    def do_GET(self):  # noqa: D102
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                return self._file(APP_DIR / "static" / "index.html", "text/html; charset=utf-8", False)
            if url.path in ("/retouch.js", "/crop.js", "/history.js", "/edit-storage.js"):
                return self._file(APP_DIR / "static" / url.path[1:], "text/javascript; charset=utf-8", False)
            if url.path == "/favicon.ico":
                return self._file(APP_DIR / "shadowdepth.ico", "image/x-icon")
            if url.path == "/api/state":
                return self._json(state())
            if url.path == "/api/update":
                return self._json(check_update())
            if url.path == "/api/edit":
                path = project_path(q["id"])
                return self._json(json.loads(path.read_bytes()) if path.exists() else None)
            if url.path == "/api/edit-mask":
                return self._file(edit_mask_path(project_path(q["id"]), q["mask"]), "image/png", False)
            if url.path == "/api/thumb":
                p = resolve_photo(q["id"])
                return self._image(p, "image/jpeg", f"{_cache_key(p)}-rgb", thumbnail_path=True)
            if url.path == "/api/image":
                p = resolve_photo(q["id"])
                ctype = "image/png" if p.suffix.lower() in PNG_EXTS else "image/jpeg"
                return self._image(p, ctype, _cache_key(p))
            if url.path == "/api/depth":
                key = q.get("model") or next(iter(depth.MODELS))
                if key not in depth.MODELS:
                    return self._json({"error": "unknown model"}, 400)
                path = resolve_photo(q["id"])
                inv = compute_inverse_depth(path, key, register_depth_request())
                h, w = inv.shape
                return self._send(200, inv.astype("<f2").tobytes(), "application/octet-stream",
                                  {"X-Width": str(w), "X-Height": str(h), "Cache-Control": "no-store"})
            return self._json({"error": "not found"}, 404)
        except SupersededDepth:
            try:
                return self._json({"error": "新しい深度要求を優先しました"}, 409)
            except ConnectionError:
                return
        except ConnectionError:
            return  # 写真の切り替えでブラウザが接続を閉じた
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
                    return self._json({"error": "PNG / JPG / HEIC / HEIF / AVIF の写真が見つかりません"}, 400)
                return self._json(state() | {"selected": selected})
            if url.path == "/api/remove-photo":
                remove_photo(self._body_json()["id"])
                return self._json(state())
            if url.path == "/api/open-folder":
                open_folder(self._body_json()["path"])
                return self._json(state())
            if url.path == "/api/theme":
                theme = self._body_json().get("theme")
                if theme not in ("system", "light", "dark"):
                    return self._json({"error": "テーマが正しくありません"}, 400)
                _save_settings(theme=theme)
                return self._json({"ok": True})
            if url.path == "/api/edit":
                payload = self._body_json()
                save_edit(project_path(q["id"]), payload)
                return self._json({"ok": True})
            if url.path == "/api/edit-mask":
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                mask = edit_mask_path(project_path(q["id"]), q["mask"])
                if not body.startswith(b"\x89PNG\r\n\x1a\n"):
                    return self._json({"error": "範囲の PNG が正しくありません"}, 400)
                with _edit_lock:
                    if not mask.exists():
                        write_atomic(mask, body)
                return self._json({"ok": True})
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
                if "Content-Length" not in self.headers:
                    return self._json({"error": "本文の長さを指定してください"}, 400)
                src = resolve_photo(q["id"])
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if not body.startswith(b"\x89PNG\r\n\x1a\n"):
                    return self._json({"error": "PNG ではないデータは保存できません"}, 400)
                out = out_dir().resolve()
                validate_output_dir(out)
                out.mkdir(parents=True, exist_ok=True)
                i = 1
                while True:
                    suffix = str(i) if i > 1 else ""
                    dst = out / f"{src.stem}_shadowdepth{suffix}.png"
                    try:
                        stream = dst.open("xb")
                    except FileExistsError:
                        i += 1
                        continue
                    try:
                        with stream:
                            stream.write(body)
                    except OSError:
                        dst.unlink(missing_ok=True)
                        raise
                    break
                print(f"[save] {dst}", flush=True)
                return self._json({"path": str(dst)})
            if url.path == "/api/open-release":
                # 画面から URL は受け取らず、サーバーが確認したページだけを既定のブラウザで開く
                if _update is None:
                    return self._json({"error": "新しい版は見つかっていません"}, 404)
                osutil.open_target(_update["url"])
                return self._json({"ok": True})
            if url.path == "/api/reveal":
                # 最後に保存したファイルをエクスプローラー（Mac では Finder）で選択表示（無ければ保存フォルダを開く）
                out = out_dir()
                out.mkdir(parents=True, exist_ok=True)
                target = Path(q["path"]) if "path" in q else None
                if target and target.exists() and target.resolve().parent == out.resolve():
                    osutil.reveal_file(target.resolve())
                else:
                    osutil.open_target(out)
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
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
