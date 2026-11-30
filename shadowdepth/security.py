"""ローカルサーバーを、この PC で開いた ShadowDepth の画面以外から使えないようにする。

127.0.0.1 で待ち受けるだけでは、利用者が開いた別の Web サイトや、同じ PC の他のプログラム・
ユーザーからの要求を防げない。すべての要求は、処理に入る前にここで次の確認を受ける。

- Host が 127.0.0.1 / localhost の自分のポートであること（DNS リバインディング対策）
- 起動ごとに作るトークンを持っていること。最初に /?token=... を開くと Cookie に移す
- ブラウザが「別のサイトやポートから」と申告する要求ではないこと（Sec-Fetch-Site）
- POST は Origin が自分自身で、本文の長さと形式が想定どおりであること（CSRF 対策）
"""

import hmac
import json
import os
import re
import secrets
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_JSON_BYTES = 4 * 1024 * 1024  # ドロップした大量の写真のパスも収まる大きさ
MAX_IMAGE_BYTES = 256 * 1024 * 1024  # 書き出した PNG
IMAGE_UPLOAD_PATH = "/api/save"


def redact(text: str) -> str:
    """ログにトークンを残さない。"""
    return re.sub(r"token=[^&\s\"']+", "token=***", text)


class LocalServer(ThreadingHTTPServer):
    """127.0.0.1 だけで待ち受け、起動ごとのトークンを持つサーバー。"""

    daemon_threads = True
    # Windows の SO_REUSEADDR は、使用中のポートに別のプロセスが重ねて待ち受けるのを許してしまう
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int, handler: type):
        super().__init__(("127.0.0.1", port), handler)
        self.token = secrets.token_urlsafe(32)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/"

    @property
    def launch_url(self) -> str:
        """画面を開くための URL。トークンを含むので、他人に見せたりログに残したりしない。"""
        return f"{self.url}?token={self.token}"


class GuardedHandler(BaseHTTPRequestHandler):
    """parse_request で確認するので、do_GET などの処理は確認を通った要求でしか呼ばれない。"""

    timeout = 60  # 本文を送ってこない接続を開いたままにしない

    def parse_request(self) -> bool:
        return super().parse_request() and self._allow()

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        # no-referrer にすると POST の Origin が null になるので same-origin にする
        self.send_header("Referrer-Policy", "same-origin")
        super().end_headers()

    # ---------- 確認 ----------
    def _allow(self) -> bool:
        port = self.server.server_port
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self._reject(403, "許可されていないホスト名です")

        url = urllib.parse.urlsplit(self.path)
        if self.command == "GET" and url.path == "/":
            given = urllib.parse.parse_qs(url.query).get("token")
            if given and self._is_token(given[0]):
                return self._start_session()

        if not self._is_token(self._cookie(f"sd_token_{port}")):
            return self._reject(403, "起動時に表示された URL から開いてください（再起動すると URL は変わります）")

        # 同じ 127.0.0.1 の別ポートは Cookie 上は同じサイトなので、same-site も許可しない
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self._reject(403, "別のページからの要求は受け付けません")

        if self.command == "POST":
            return self._allow_post(url.path, hosts[0])
        return True

    def _allow_post(self, path: str, host: str) -> bool:
        if self.headers.get("Origin") != f"http://{host}":
            return self._reject(403, "別のページからの要求は受け付けません")
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(lengths) > 1:
            return self._reject(400, "本文の長さの指定が正しくありません")
        text = lengths[0].strip() if lengths else "0"
        if not re.fullmatch(r"[0-9]{1,12}", text):
            return self._reject(400, "本文の長さの指定が正しくありません")
        image = path in (IMAGE_UPLOAD_PATH, "/api/edit-mask")
        if int(text) > (MAX_IMAGE_BYTES if image else MAX_JSON_BYTES):
            return self._reject(413, "送られたデータが大きすぎます")
        expected = "image/png" if image else "application/json"
        if int(text) and self.headers.get_content_type() != expected:
            return self._reject(415, f"Content-Type は {expected} にしてください")
        return True

    def _is_token(self, value: str) -> bool:
        return hmac.compare_digest(value.encode("utf-8", "replace"), self.server.token.encode())

    def _cookie(self, name: str) -> str:
        # SimpleCookie は、他のアプリの変わった形式の Cookie があると全部読めなくなるので自分で分ける
        for part in self.headers.get("Cookie", "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
        return ""

    # ---------- 応答 ----------
    def _start_session(self) -> bool:
        """トークンを Cookie に移して、トークンの無い URL へ移動させる。"""
        self.send_response(303)
        self.send_header("Set-Cookie", f"sd_token_{self.server.server_port}={self.server.token}; "
                                       "HttpOnly; SameSite=Strict; Path=/")
        self.send_header("Location", "/")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _discard_small_body(self) -> None:
        """未読の本文を残して閉じると Windows では接続がリセットされ、拒否の応答が届かないので読み捨てる。"""
        text = self.headers.get("Content-Length", "").strip()
        if re.fullmatch(r"[0-9]{1,12}", text) and 0 < int(text) <= MAX_JSON_BYTES:
            try:
                self.connection.settimeout(2)
                self.rfile.read(int(text))
            except OSError:
                pass

    def _reject(self, code: int, message: str) -> bool:
        self._discard_small_body()
        body = json.dumps({"error": message}, ensure_ascii=False).encode()
        self.close_connection = True  # 読んでいない本文が次の要求と解釈されないように閉じる
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        return False
