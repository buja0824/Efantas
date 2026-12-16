[English](install-from-release.md) | [한국어](install-from-release.ko.md) | [日本語](install-from-release.ja.md)

# インストーラーで始める

[GitHub Releases](../../../releases)のファイル1つで、デスクトップアプリと共用の分析ツールをインストールし、分析する機器をアプリで選びます。ソースコードからターミナルのコマンドですべて起動する場合は、[ソースから始める](getting-started.ja.md)を参照してください。

アプリの表示言語は現在韓国語と英語です。日本語のシステムでは英語で表示されるため、この文書では画面の英語表記を太字で示し、括弧内に意味を添えます。

## 必要なもの

| 項目 | 条件 |
|---|---|
| システム | x86_64版のUbuntu Linux、glibc 2.35以降（Ubuntu 22.04以降）。WindowsとmacOSはまだサポートしていません。 |
| Python | 共用の分析ツールには3.11または3.12が必要です。Ubuntu 24.04のpython3（3.12）はそのまま使えます。Ubuntu 22.04（3.10）やpython3が3.13以降のシステムでは、先に[uv](https://docs.astral.sh/uv/)をインストールしてください。 |
| 容量とネットワーク | インターネット接続と約5.5GB以上の空き容量。このPCの分析環境やモデルを準備するときに、さらにダウンロードします。 |
| このPCで分析 | NVIDIA GPUとドライバー、CUDAツールキット。アプリだけを使う場合や、別の機器で分析する場合はGPUは不要です。 |

Ubuntuでは、次のシステムパッケージを先にインストールしてください。アプリのウィンドウに `libxcb-cursor0`、共用ツールに `python3-venv` と `python3-pip` が必要で、残りはこのPCで分析する場合に必要です。

```bash
sudo apt install -y libxcb-cursor0 python3-venv python3-pip build-essential psmisc python3-dev curl
```

## 1. インストーラーをダウンロードする

[Releases](../../../releases)を開き、使う版のファイルを2つダウンロードします。

- `EfantasDesktop-<版>-linux-x86_64.run`: インストーラー
- `EfantasDesktop-<版>-linux-x86_64.run.sha256`: 確認用のチェックサム

Releaseのほかのファイルは、アプリに同梱したライブラリ（Qt、PySide6/shiboken6、FFmpeg、ICU、Ubuntuのシステムライブラリ）のソースで、ライセンスに従って添付しています。インストールには不要です。

ターミナルからダウンロードする場合は、Releasesページで各ファイルのリンクをコピーし、`curl -LO <リンク>` で取得します。

## 2. ファイルを確認する

ダウンロードしたフォルダーで、取得した版を指定して確認します。

```bash
VERSION=0.96.0   # 取得した版
sha256sum -c "EfantasDesktop-$VERSION-linux-x86_64.run.sha256"
```

一緒に公開したチェックサムと一致すると `OK` が表示されます（システムの言語によっては訳語で表示されます）。チェックサムは公開者の署名ではありません。

## 3. インストーラーを実行する

普段使うユーザーで実行してください。ホームフォルダーの下にインストールします。

```bash
bash "EfantasDesktop-$VERSION-linux-x86_64.run"
```

ターミナルで実行すると、インストーラーは次の順に進みます。

1. 言語を尋ねます: `1` 韓国語、`2` English。Enterを押すと、保存済みのアプリの言語、なければシステムの言語を使います（韓国語のシステムなら韓国語、それ以外は英語）。
2. インストールする内容を表示し、`Start installation? [Y/n]` と尋ねます。
3. `~/.local/opt/efantas/releases/<版>/` にインストールし、アプリメニューに **Efantas Desktop** を追加します。

終わると、アプリの場所（`.../app/EfantasDesktop/EfantasDesktop`）と管理スクリプト（`.../manage.sh`）を表示します。不足しているシステムライブラリが表示された場合は、`apt` でインストールしてから（例: `sudo apt install libpulse0`）もう一度実行してください。インストーラーはシステムライブラリやドライバーを変更しません。

| オプション | インストールするもの |
|---|---|
| なし、または `--integrated` | アプリと共用の分析ツール（既定）。分析する機器はアプリで選びます。 |
| `--app-only` | アプリだけ。別の場所ですでに動いている分析サーバーに接続する場合に使います。 |
| `--local` | 上級: アプリと、このPCのNVIDIA GPUで分析するサーバー。 |
| `--embedded user@アドレス` | 上級: アプリと、対応組み込み機器（NVIDIA Jetson）をSSHで制御するサーバー。 |
| `--no-edge` | 上級: アプリと試用サーバー。実際の推論なしで画面を確認する場合に使います。 |

ほかのオプション: `--language ko|en`（インストーラーとサーバーの言語）、`--port 番号`（既定は自動）、`--pc-ip アドレス`（組み込み機器がこのPCに接続するアドレス）、`--prefix パス`（別のインストール先。この場合、起動用のエントリーはアプリメニューではなくそのフォルダーに置きます）、`--help`。スクリプトなどターミナルなしでインストールする場合は、`--integrated` などのインストール方法を指定する必要があります。

## 4. 分析する機器を選ぶ

アプリメニューから **Efantas Desktop** を開くか、表示されたパスを実行します。**Device connection**（機器の接続）で次のどちらかを選びます。

- **Analyze on this PC**（このPCで分析）: このPCの分析環境を準備します。NVIDIA GPUとドライバー、CUDAが必要で、追加のダウンロードが発生する場合があります。
- **Analyze on another device**（別の機器で分析）: 組み込み機器（現在はNVIDIA Jetson）や別のPCを準備します。最初に一度、アドレスとログイン名を入力します。

すでに分析サーバーが動いている場合（例: ソースからインストールしたサーバー）は、**Advanced connection settings**（詳細な接続設定）でそのサーバーに接続してください。ソースからインストールしたこのPCの分析サーバー（`efantas-ops` サービス）はそのまま残し、インストーラーがこのPC用の分析サーバーをもう1つ作ることはありません。

次に **Preparation**（分析の準備）を開き、まだ準備できていない項目を済ませます。検出モデルや、自然言語のリクエストを解釈するLLMなどです（[モデルとローカルLLM](models.ja.md)を参照）。**New analysis**（新しい分析）で画像、動画、カメラ、画面のいずれかを選び、[ソースから始める](getting-started.ja.md)の手順4（最初の分析）や[使い方](how-to/README.ja.md)に進んでください。

## 5. 管理・削除する

```bash
bash ~/.local/opt/efantas/releases/$VERSION/manage.sh     # 構成の追加・確認
bash ~/.local/opt/efantas/releases/$VERSION/uninstall.sh  # アプリ、このインストールのサーバー、または両方を削除
```

先に進行中の捜索と配備を止め、アプリを終了してください。モデル、データ、キー、ほかのインストールのサーバーは残ります。あとでサーバーを追加するには、インストール方法を付けてインストーラーをもう一度実行するか、`manage.sh` を使います。版ごとに `releases/<版>` フォルダーへ別々にインストールします。

[文書一覧](README.ja.md) | [プロジェクト紹介](../README.ja.md)
