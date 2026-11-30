# このフォルダの出典とライセンス

元のコード: [microsoft/MoGe](https://github.com/microsoft/MoGe) コミット `74fbce0`
（ライセンス全文は同じフォルダの `LICENSE`）

| ファイル | 内容 | ライセンス |
|---|---|---|
| `dinov2/` | DINOv2（MoGe に同梱されていたもの）。変更せずにコピー。読み込まれない `utils/` は除外 | Apache-2.0, Copyright (c) Meta Platforms, Inc. |
| `model.py` | `moge/model/v2.py` のうち、ネットワーク定義と `forward()` だけを残した | MIT, Copyright (c) Microsoft Corporation |
| `encoder.py` | 学習用の処理を削除 | MIT（同上） |
| `conv_stack.py` | 学習用の処理を削除。出力を float32 で計算する部分を、どの GPU でも動く書き方に変更 | MIT（同上） |
| `mlp.py` | 変更なし | MIT（同上） |
| `geometry.py` | `geometry_torch.py` と `geometry_numpy.py` から関数を4つ抜き出した | MIT（同上） |

`__init__.py` と、このフォルダの外の `../depth.py`（モデルの読み込みと後処理。
`MoGeModel.from_pretrained` と `infer` を元にしている）は ShadowDepth 側で書いたもの。

## モデルの重み

重みはこのリポジトリに含めず、初回の実行時に Hugging Face の
[Ruicheng/moge-2-vitl-normal](https://huggingface.co/Ruicheng/moge-2-vitl-normal) から取得する。
モデルページのライセンス表記は `mit`。
