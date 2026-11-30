"""深度推定のコードのテスト。重みはダウンロードせず、小さな乱数のモデルを CPU で動かす。"""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shadowdepth"))
import depth  # noqa: E402

try:
    import torch
except ImportError:
    torch = None

HEAD = {"dim_res_blocks": [32, 16, 16, 8, 8], "res_block_in_norm": "none", "res_block_hidden_norm": "none",
        "resamplers": ["conv_transpose", "conv_transpose", "conv_transpose", "bilinear"]}
TINY_CONFIG = {
    "encoder": {"backbone": "dinov2_vits14", "intermediate_layers": [2, 5, 8, 11], "dim_out": 32},
    "neck": HEAD | {"dim_in": [34, 2, 2, 2, 2], "dim_out": None, "num_res_blocks": [0, 1, 1, 1, 0]},
    "points_head": HEAD | {"dim_in": [32, 16, 16, 8, 8], "dim_out": [None, None, None, None, 3], "num_res_blocks": 0},
    "mask_head": HEAD | {"dim_in": [32, 16, 16, 8, 8], "dim_out": [None, None, None, None, 1], "num_res_blocks": 0},
    "scale_head": {"dims": [384, 8, 1]},
    "remap_output": "exp",
    "num_tokens_range": [64, 100],
}


def fake_torch(cuda=False, xpu=False):
    return SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: cuda),
                           xpu=SimpleNamespace(is_available=lambda: xpu))


class PickDeviceTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("SHADOWDEPTH_DEVICE", None)

    def test_priority(self):
        self.assertEqual(depth.pick_device(fake_torch(cuda=True, xpu=True)), "cuda")  # NVIDIA と AMD
        self.assertEqual(depth.pick_device(fake_torch(xpu=True)), "xpu")  # Intel
        self.assertEqual(depth.pick_device(fake_torch()), "cpu")
        self.assertEqual(depth.pick_device(SimpleNamespace(cuda=fake_torch().cuda)), "cpu")  # xpu の無い torch

    def test_environment_override(self):
        os.environ["SHADOWDEPTH_DEVICE"] = "cpu"
        self.assertEqual(depth.pick_device(fake_torch(cuda=True)), "cpu")


@unittest.skipIf(torch is None, "torch が無い環境")
class TinyModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from moge2.model import MoGeModel

        torch.manual_seed(0)
        cls.model = MoGeModel(**TINY_CONFIG).eval()
        cls.rgb = np.random.default_rng(0).integers(0, 256, (90, 160, 3), dtype=np.uint8)

    def check(self, inverse):
        self.assertEqual(inverse.shape, (90, 160))
        self.assertEqual(inverse.dtype, np.float32)
        self.assertTrue(np.isfinite(inverse).all())
        self.assertTrue((inverse >= 0).all())

    def test_full_precision(self):
        self.check(depth.predict_inverse_depth(self.model, self.rgb))

    def test_half_precision_on_device_without_float32_autocast(self):
        """GPU と同じ半精度の経路を CPU で通す。

        CPU は autocast の中で float32 を指定できないので、GPU の種類に頼る書き方があるとここで失敗する。
        """
        with mock.patch.object(depth, "AMP_DEVICES", ("cpu",)):
            self.check(depth.predict_inverse_depth(self.model, self.rgb))


if __name__ == "__main__":
    unittest.main()
