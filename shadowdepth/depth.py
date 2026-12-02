"""MoGe-2 ViT-L で写真の逆深度を推定する。

モデルの読み込みと後処理は MoGe の MoGeModel.from_pretrained / infer を、深度だけを返す形に
書き直したもの（MIT License, Copyright (c) Microsoft Corporation. moge2/LICENSE を参照）。
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

# 半精度で計算する GPU の種類。cuda は NVIDIA と AMD (ROCm)、xpu は Intel。
# Mac (mps) は入れていない。半精度にすると CPU の結果から外れ、速くもならなかった（乱数の小さなモデルでの比較）
AMP_DEVICES = ("cuda", "xpu")

REPO = "Ruicheng/moge-2-vitl-normal"
FILENAME = "model.pt"
# 重みが差し替わっても結果とキャッシュが変わらないように、取得する版を固定する
REVISION = "cb0e8bbd6b1e243589717c78e750b1ba4c093acf"
DOWNLOAD_SIZE = "約1.3GB"


def is_downloaded() -> bool:
    from huggingface_hub import try_to_load_from_cache

    return isinstance(try_to_load_from_cache(REPO, FILENAME, revision=REVISION), str)


def pick_device(torch) -> str:
    """使うデバイス。環境変数 SHADOWDEPTH_DEVICE (cuda / xpu / mps / cpu) で指定もできる。"""
    forced = os.environ.get("SHADOWDEPTH_DEVICE")
    if forced:
        return forced
    if torch.cuda.is_available():
        return "cuda"
    if hasattr(torch, "xpu") and torch.xpu.is_available():
        return "xpu"
    mps = getattr(getattr(torch, "backends", None), "mps", None)
    if mps is not None and mps.is_available():  # Apple Silicon の Mac
        return "mps"
    return "cpu"


def load_model():
    """重みを（無ければダウンロードして）読み込み、使えるなら GPU に載せて返す。"""
    import torch
    from huggingface_hub import hf_hub_download

    from moge2.model import MoGeModel

    path = hf_hub_download(REPO, FILENAME, revision=REVISION)
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    model = MoGeModel(**checkpoint["model_config"])
    # strict=False だと重みが欠けても乱数のまま動いてしまうので、欠けや余りはエラーにする
    model.load_state_dict(checkpoint["model"])
    device = pick_device(torch)
    print(f"[model] device: {device}", flush=True)
    return model.to(device).eval()


def open_photo(path: Path) -> Image.Image:
    """EXIF の向きを反映し、元ファイルから切り離した画像を返す。"""
    with Image.open(path) as source:
        return ImageOps.exif_transpose(source)


def open_rgb(path: Path) -> Image.Image:
    """EXIF の向きと 16bit PNG の階調を反映した RGB 画像を返す。"""
    im = open_photo(path)
    if im.mode.startswith("I;16"):
        im = Image.fromarray((np.array(im) >> 8).astype(np.uint8))
    return im.convert("RGB")


def load_rgb(path: Path) -> np.ndarray:
    """EXIF の向きを反映した RGB の (H, W, 3) uint8 配列を返す。"""
    return np.array(open_rgb(path))


def predict_inverse_depth(model, rgb: np.ndarray) -> np.ndarray:
    """原寸の逆深度 (1/m) を float32 で返す。空など深度が無い所は 0。"""
    import torch

    from moge2.geometry import recover_focal_shift

    device = next(model.parameters()).device
    image = torch.from_numpy(rgb).permute(2, 0, 1).unsqueeze(0).to(device).float() / 255
    num_tokens = model.num_tokens_range[1]  # 一番細かい設定
    with torch.inference_mode():
        with torch.autocast(device_type=device.type, dtype=torch.float16, enabled=device.type in AMP_DEVICES):
            out = model(image, num_tokens=num_tokens)
        # ここからは autocast の外なので、float32 に直せばそのまま float32 で計算される
        points = out["points"].float()
        mask = out["mask"].float() > 0.5
        _, shift = recover_focal_shift(points, mask)
        depth = points[..., 2] + shift[..., None, None]
        mask &= depth > 0
        depth = depth * out["metric_scale"].float()[:, None, None]
        inverse = torch.where(mask, 1 / depth, 0.0)
    return inverse[0].cpu().numpy()


# ---------- 使える深度モデルの一覧 ----------
@dataclass(frozen=True)
class Model:
    """アプリが使う深度モデル 1 つ分。ここに登録したものが画面で選べる。"""

    key: str  # API と画面で使う名前
    label: str  # モデル選択の表示
    badge: str  # 写真一覧の「計算済み」表示
    cache_dir: str  # cache/depth/ の下のフォルダ名（モデルや版が変わったら変える）
    size: str  # 初回ダウンロードの大きさ（表示用）
    is_downloaded: Callable[[], bool]
    load: Callable[[], Any]  # モデルを読み込んで返す（predict に渡される）
    predict: Callable[[Any, Path], np.ndarray]  # 写真のパス -> 逆深度 (1/m, 無限遠は 0) float32 (H, W)


MODELS: dict[str, Model] = {
    "moge2": Model(
        key="moge2", label="MoGe-2", badge="MoGe", cache_dir=f"moge2-l-{REVISION[:8]}", size=DOWNLOAD_SIZE,
        is_downloaded=is_downloaded, load=load_model,
        predict=lambda model, path: predict_inverse_depth(model, load_rgb(path)),
    ),
}


def _register_local() -> None:
    """公開していない追加モデル（local_models.py）があれば、一覧の先頭に加える。"""
    try:
        import local_models
    except ModuleNotFoundError as e:
        if e.name != "local_models":
            raise
        return
    extra = local_models.register(Model)
    rest = {k: v for k, v in MODELS.items() if k not in extra}
    MODELS.clear()
    MODELS.update(extra)
    MODELS.update(rest)


_register_local()
