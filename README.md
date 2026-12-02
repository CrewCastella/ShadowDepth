# ShadowDepth

撮影した写真に、あとからピントを合わせ直してボケを付け、奥行きを使ったレタッチもできる Windows / Mac アプリです。VRゲームの写真を想定しています。

- ボケ: 好きな所にピントを合わせ直し、背景を丸ボケにします。
- 奥行きレタッチ: 背景だけの明るさ・鮮やかさ・色味、奥の影づけとかすみ、手前は暖色・奥は寒色の色分けができます。
- 基本調整と自動レタッチ: 明るさ・コントラスト・色温度などを調整できます。自動レタッチは、写真に合わせて値を決めます。

## 動作環境

- Windows 11、または macOS 12 以降（Apple Silicon の Mac。Intel の Mac は非対応）
- GPU 搭載モデルを推奨
- 8GB 以上の空き容量を推奨

> [!WARNING]
> **NVIDIA（CUDA）と Intel Arc は検証していません。**

| GPU | 動作確認 |
|---|---|
| AMD RADEON RX 9070 XT | 確認済み |
| AMD RADEON RX 9070 / 9060 / 7900 / 7800 / 7700 シリーズ（上記以外）、AI PRO R9700 など | 未確認 |
| Mac（Apple Silicon） | M5 で、インストールから深度の計算と被写体選択まで確認済み。ほかのチップは未確認 |
| NVIDIA、Intel Arc | **未検証** |
| 上記以外、GPU なし | CPU で処理します。非常に遅くなります |

## インストール（Windows）

**Releases** から `ShadowDepth-Setup-x.y.z.exe` をダウンロードし、ダブルクリックします。

「Windows によって PC が保護されました」と表示された場合は、入手元がこのリポジトリであることを確認し、「詳細情報」→「実行」を選びます。

途中で失敗した場合は、画面の「再試行」を押します。画面を閉じた場合は、スタートメニューの「ShadowDepth の再セットアップ」を実行すると直る場合があります。

### ソースからインストール

exe を実行できない場合は、この方法でインストールします。

1. このリポジトリの **Code → Download ZIP** からダウンロードして展開します。
2. 展開したフォルダの **`install.cmd`** をダブルクリックします。

インストール先はそのフォルダの中です。フォルダを移動した場合は、`install.cmd` をもう一度実行します。

## インストール（Mac）

1. このリポジトリの **Code → Download ZIP** からダウンロードして展開します。
2. 展開したフォルダの **`install.command`** を右クリックし、「開く」→「開く」を選びます。

インストール先はそのフォルダの中です。終わると、`~/Applications` とデスクトップに **ShadowDepth** ができるので、そこから起動します。フォルダを移動した場合は、`install.command` をもう一度実行します。

## 使い方

1. ショートカットから起動します。
2. 「写真を開く」か「フォルダごと開く」で写真（PNG / JPG / HEIC / HEIF / AVIF）を選びます。ドラッグ&ドロップもできます。
3. ピントを合わせたい所をクリックし、「ボケ」と「光のボケ」を調整します。
4. 「エディット」の右パネルでレタッチします。スライダーはダブルクリックで初期値に戻ります。
5. 「保存」で書き出します。保存先は左の一覧の下で変えられます。

元の写真ファイルは変更されません。編集状態は写真ごとに自動保存されます。

| 操作 | 方法 |
|---|---|
| 元に戻す / やり直す | Ctrl+Z / Ctrl+Y（Mac は ⌘Z / ⌘Y） |
| 元の写真と比べる | 目のボタンかスペースキーを押している間 |
| トリミング | 「トリミング」（C） |
| 一部だけを調整する | 「レイヤー」の「AIで被写体を選択」か「手塗り」 |
| 拡大・縮小 / 表示位置の移動 | Ctrl+ホイール / 中ボタンのドラッグ（Mac は ⌘+スクロール / 拡大中の二本指スクロール） |

AI の選択結果と深度の推定には誤りがあります。細い髪などの境界は、手動で修正が必要になることがあります。

## うまく動かないとき

- 「PyTorch の確認に失敗しました」: グラフィックドライバを最新にします。
- 「DLL load failed」: [Microsoft Visual C++ 再頒布可能パッケージ](https://aka.ms/vs/17/release/vc_redist.x64.exe) をインストールします。
- 画面が出ない（Windows）: [WebView2 ランタイム](https://developer.microsoft.com/microsoft-edge/webview2/) を確認します。
- 「開けません」と表示される（Mac）: `install.command` を右クリックして「開く」を選びます。

不具合を報告するときは、`cache` フォルダの `setup.log` と `shadowdepth.log` を添えます。exe でインストールした場合、`cache` は `%LOCALAPPDATA%\Programs\ShadowDepth\cache` にあります。ログにはファイルのパスが入り、ユーザー名を含む場合があります。公開する前に確認が必要です。

## アンインストール

- **exe でインストールした場合:** Windows の「設定」→「アプリ」→「インストールされているアプリ」から ShadowDepth を削除します。編集内容、設定、キャッシュも削除されます。保存先の画像（初期設定ではピクチャの `ShadowDepth`）は残ります。
- **ソースからインストールした場合:** アプリのフォルダと、デスクトップとスタートメニューのショートカットを削除します。Mac では、アプリのフォルダと、`~/Applications` とデスクトップの ShadowDepth を削除します。保存先をフォルダの中にしている場合、書き出した画像も削除されます。

次のものは、どちらの方法でも残ります。

- モデル: `%USERPROFILE%\.cache\huggingface\hub\models--Ruicheng--moge-2-vitl-normal`（Mac は `~/.cache/huggingface/hub/` の同名のフォルダ）。約 1.3GB です。不要なら削除します。
- uv、uv が入れた Python、uv のダウンロードキャッシュ。ほかのツールでも使われます。キャッシュは `uv cache clean` で削除できます。

## 質問があるとき

ここに書かれていないことは、[AGENTS.md](AGENTS.md) を AI に渡して質問してください。

## ライセンス

[MIT License](LICENSE) です。第三者のコード・データには、それぞれの条件が適用されます。

- [MoGe](https://github.com/microsoft/MoGe)（MIT, Microsoft）と [DINOv2](https://github.com/facebookresearch/dinov2)（Apache-2.0, Meta）。詳しくは [NOTICE](shadowdepth/moge2/NOTICE.md) を参照してください。
- Turbo カラーマップの多項式近似（Apache-2.0, Copyright 2019 Google LLC）。
- 深度推定モデル [MoGe-2 ViT-L](https://huggingface.co/Ruicheng/moge-2-vitl-normal) はインストール時に取得します。商用利用などでは、モデルの利用条件を確認してください。
