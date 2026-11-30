# ShadowDepth

撮影した写真に、あとからピントを合わせ直してボケを付け、奥行き（深度）を使ったレタッチもできる
Windows アプリです。VRChat の写真を想定しています。

- ボケ: 好きな所にピントを合わせ直し、背景を丸ボケにします。
- 奥行きレタッチ: 背景だけの明るさ・鮮やかさ・色味、奥の影づけとかすみ、手前は暖色・奥は寒色の色分けができます。
- 基本調整と自動レタッチ: 明るさ・コントラスト・色温度などの調整と、写真を解析して値を決める自動レタッチがあります。

深度の推定は [MoGe-2 ViT-L](https://huggingface.co/Ruicheng/moge-2-vitl-normal) を使い、すべて自分の PC で
処理します。写真を外部に送ることはありません（通信するのは、インストールとモデルの取得のときです）。

> VRChat 社とは関係のない非公式のツールです。

## 動作環境

- Windows 11（Windows 10 は未確認）
- GPU を推奨

| GPU | インストーラが入れるもの | 動作確認 |
|---|---|---|
| NVIDIA | CUDA 版 PyTorch（ドライバの版に合わせて自動選択） | 未確認 |
| AMD Radeon RX 9070 / 9060 シリーズ、AI PRO R9700 など | ROCm 版 PyTorch 2.15 (ROCm 10.2.0) | RX 9070 XT で、インストールから保存まで確認済み。ほかの型番は未確認 |
| AMD Radeon RX 7900 / 7800 / 7700 シリーズ | 同上 | 未確認 |
| Intel Arc | XPU 版 PyTorch | 未確認 |
| 上記以外、GPU なし | CPU 版 PyTorch | とても遅い（開発機の CPU 処理では 1 枚に約 5 分。CPU 版 PyTorch での速度は未確認） |

ほかの Radeon は自動では CPU 版になります。ROCm を試す場合は、下の「インストーラのオプション」を参照してください。

Radeon RX 9070 XT の場合、ダウンロードは PyTorch が約 1.7GB とモデルが約 1.3GB、インストール後の容量は
環境（`.venv`）が約 4.4GB とモデルが約 1.3GB です。作業分を含めて **8GB 以上**の空きをおすすめします。
ほかの GPU では大きさが変わります。

## インストール

**Releases** から `ShadowDepth-Setup-x.y.z.exe` をダウンロードして、ダブルクリックします。管理者権限は不要で、
`%LOCALAPPDATA%\Programs\ShadowDepth` に入ります。

exe は署名していないため、「Windows によって PC が保護されました」と表示されることがあります。
入手元がこのリポジトリであることを確かめてから、「詳細情報」→「実行」を選んでください。
Windows の「スマート アプリ コントロール」が有効な PC では、実行できないことがあります。
その場合は、下の「ソースからインストール」を使ってください。

アプリのファイルを置いたあと、黒いウィンドウが開いて次のことをまとめて行います。

- [uv](https://docs.astral.sh/uv/) が無ければインストールし、Python 3.12 を用意する
- GPU を調べて、合った PyTorch と必要なパッケージをフォルダ内の `.venv` に入れる
- 深度推定のモデルを取得し、GPU で実際に動くか確かめる
- デスクトップとスタートメニューにショートカットを作る

途中で失敗したときは、原因を直してからスタートメニューの「ShadowDepth の再セットアップ」を実行します。
新しい版にするときは、新しい exe をそのまま実行します（設定と深度のキャッシュは残ります）。

### ソースからインストール

1. このリポジトリの **Code → Download ZIP** からダウンロードして展開します（`git clone` でも構いません）。
2. 展開したフォルダの **`install.cmd`** をダブルクリックします。

そのフォルダの中にインストールします。あとでフォルダを移動した場合は、`install.cmd` をもう一度実行してください。

<!-- 公開して下のコマンドが動くことを確かめたら、このコメントを外す
ダウンロードせずに PowerShell から入れる場合（`%LOCALAPPDATA%\ShadowDepth` に入ります）:

```powershell
irm https://raw.githubusercontent.com/CrewCastella/ShadowDepth/main/install.ps1 | iex
```
-->

### インストーラのオプション

```powershell
.\install.cmd -DryRun
```

| オプション | 内容 |
|---|---|
| `-DryRun` | GPU の判定結果と実行内容を表示するだけ（uv と Python は用意します） |
| `-Backend nvidia` / `amd` / `intel` / `cpu` | 自動判定を使わずに指定する |
| `-Backend amd -Gfx gfx1102` | AMD の GPU の型を指定して ROCm を試す |
| `-SkipModel` | モデルを今は取得しない（初回の利用時に取得） |
| `-NoShortcut` | ショートカットを作らない |
| `-Force` | 手で作った `.venv` も作り直す |

## 使い方

1. ショートカットから起動します。
2. 「写真を開く」か「フォルダ」で写真（PNG / JPG）を選びます。ドラッグ&ドロップもできます。
3. ピントを合わせたい所をクリックし、「ボケ」と「光のボケ」を調整します。
4. 右のパネルでレタッチします（下の「レタッチ」を参照）。
5. 「保存」で書き出します。保存先は画面上部で変えられます。保存した画像の末尾には `_shadowdepth` が付きます。

深度の計算結果は `cache` フォルダに保存され、同じ写真は次からすぐに開きます（1 枚あたり、
4K の写真で約 16MB）。容量が気になる場合は、アプリを終了してから `cache\depth` を削除してください。

### レタッチ

右のパネルのスライダーは、ダブルクリックで初期値に戻ります。元の写真ファイルは変わらず、
「保存」で書き出した画像にだけ反映されます。値は写真ごとに、アプリを開いている間だけ覚えています。

- **奥行きレタッチ**: ピントを合わせた位置を基準に、奥の部分を「背景」として扱います。
  「背景の境界」で、どこから奥を背景とするかを決めます。「背景の明るさ・鮮やかさ・色味」は背景だけに、
  「奥の影づけ」「奥のかすみ」「手前暖色／奥寒色」は奥にいくほど強くかかります。
  ピントの位置を変えると、背景の範囲も変わります。
- **基本調整**: 明るさ、コントラスト、鮮やかさ、色温度、ハイライト、シャドウ、周辺減光。
- **自動レタッチ**: 写真の明るさ・色と、深度で分けた被写体・背景の違いを調べて、スライダーの値を決めます。
  何を変えたかが一覧で出るので、あとから手で直せます。新しい AI モデルは使いません。
- **リセット**: レタッチだけを初期状態に戻します（ボケはそのままです）。
- **押している間 元の写真を表示**（スペースキーでも）: ボケもレタッチも無い元の写真を見比べられます。

### 苦手なもの

- 空中に浮いた細い線（VR ペンの絵など）を、後ろのキャラクターと同じ距離として扱うことがあります。
- 空に浮かぶ小さな物の距離を、空と区別できないことがあります。
- 深度が実際の輪郭とずれている所（髪の毛の細い部分など）では、背景だけにかけたレタッチが
  被写体の縁に少しはみ出すことがあります。深度が苦手な写真では、奥行きレタッチもその影響を受けます。

### ブラウザで使う

```powershell
.\.venv\Scripts\python.exe shadowdepth\server.py
```

表示される `?token=...` 付きの URL を開いてください。URL は起動のたびに変わります。ほかの人には
見せないでください。この方式では、写真はパスを入力して開きます。

## うまく動かないとき

- インストールの記録は `cache\setup.log`、アプリのログは `cache\shadowdepth.log` にあります
  （exe で入れた場合は `%LOCALAPPDATA%\Programs\ShadowDepth\cache`）。不具合の報告には、これらを添えてください。
  ログにはファイルのパス（ユーザー名を含むことがあります）が入るので、公開する前に確認してください。
- 「PyTorch の確認に失敗しました」: グラフィックドライバを最新にしてください。
- 「DLL load failed」: [Microsoft Visual C++ 再頒布可能パッケージ](https://aka.ms/vs/17/release/vc_redist.x64.exe) を入れてください。
- 画面が出ない: [WebView2 ランタイム](https://developer.microsoft.com/microsoft-edge/webview2/) を確認してください。
- GPU でどうしても動かない: `.\install.cmd -Backend cpu`（とても遅くなります）。
- 一時的に使うデバイスを変える: 環境変数 `SHADOWDEPTH_DEVICE`（`cuda` / `xpu` / `cpu`）。

## アンインストール

**exe で入れた場合:** Windows の「設定」→「アプリ」→「インストールされているアプリ」から ShadowDepth を
削除します。設定と深度のキャッシュも消えます。保存先の画像（初期設定ではピクチャの `ShadowDepth`）は残ります。

**ソースから入れた場合:** アプリのフォルダと、デスクトップとスタートメニューのショートカットを削除します
（保存先をフォルダの中にしていると、書き出した画像も消えます）。

次のものは、どちらの方法でも残ります。

- モデル: `%USERPROFILE%\.cache\huggingface\hub\models--Ruicheng--moge-2-vitl-normal`（約 1.3GB。不要なら削除）
- uv、uv が入れた Python、uv のダウンロードキャッシュ（ほかのツールでも使われます。
  キャッシュは `uv cache clean` で消せます）

## 開発

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

テストはモデルの重みを取得せず、GPU も使いません。レタッチの計算（`shadowdepth/static/retouch.js`）の
テストには Node.js を使います（`node tests/retouch_test.js` でも実行できます。Node.js が無ければ飛ばされます）。

配布用の exe は [NSIS 3](https://nsis.sourceforge.io/) で作ります（`dist` フォルダに出力されます）。

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 0.1.0
```

## ライセンス

ShadowDepth は MIT License で公開しています。全文は [LICENSE](LICENSE) を参照してください。

次の第三者のコード・データには、このライセンスではなく、それぞれの条件が適用されます。
`shadowdepth/depth.py` のうち MoGe の処理を元にした部分は、MoGe の MIT License の対象です。

## 利用しているものとライセンス

- [MoGe](https://github.com/microsoft/MoGe)（MIT, Microsoft）の推論コードの一部と、同梱の
  [DINOv2](https://github.com/facebookresearch/dinov2)（Apache-2.0, Meta）を `shadowdepth/moge2/` に
  取り込んでいます。詳しくは [NOTICE](shadowdepth/moge2/NOTICE.md) を参照してください。
- モデルの重みはこのリポジトリに含めず、インストール時に Hugging Face から取得します。
  [モデルページ](https://huggingface.co/Ruicheng/moge-2-vitl-normal)のライセンス表記は `mit` です。
  ただし MoGe の README のライセンス欄はコードについてだけで、重みの条件を尋ねる
  [Issue #98](https://github.com/microsoft/MoGe/issues/98) は 2026-11-30 の確認時点で未回答でした。
  商用利用などでは、ご自身で条件を確認してください。
- 深度の色分けに使う Turbo カラーマップの多項式近似は Apache-2.0（Copyright 2019 Google LLC）です。
