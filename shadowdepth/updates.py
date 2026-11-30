"""GitHub の最新リリースを調べて、今より新しい版があるかを返す。

送るのは、公開されているリリース情報の取得要求だけ（写真や設定は送らない）。
通信できない・リリースがまだ無いなど、調べられないときは「更新なし」と同じ扱いにする。
"""

import json
import re
import urllib.error
import urllib.request

from version import REPO, VERSION

# 下書きとプレリリースは、この API には出てこない
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_PAGE = f"https://github.com/{REPO}/releases/tag/"
TIMEOUT = 5
MAX_RESPONSE_BYTES = 1024 * 1024


def parse_version(text: str) -> tuple[int, int, int] | None:
    """"0.2.0" や "v0.2.0" を比べられる形にする。ほかの形は None。"""
    m = re.fullmatch(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", text)
    return tuple(map(int, m.groups())) if m else None


def _fetch_latest() -> bytes:
    request = urllib.request.Request(LATEST_URL, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "ShadowDepth"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read(MAX_RESPONSE_BYTES)


def check_for_update() -> dict | None:
    """新しい版があれば {"version": "0.2.0", "url": リリースのページ}、無ければ None。"""
    try:
        release = json.loads(_fetch_latest())
        tag = release["tag_name"]
        latest = parse_version(tag)
    except urllib.error.HTTPError as e:
        if e.code != 404:  # 404 はリリースがまだ無いとき
            print(f"[update] 確認できませんでした: HTTP {e.code}", flush=True)
        return None
    except Exception as e:  # noqa: BLE001  確認の失敗でアプリの利用を妨げない
        print(f"[update] 確認できませんでした: {e}", flush=True)
        return None
    if latest is None or latest <= parse_version(VERSION):
        return None
    # 開くページは、応答の中の URL を使わず、確かめたタグ名から組み立てる
    return {"version": ".".join(map(str, latest)), "url": RELEASE_PAGE + tag}
