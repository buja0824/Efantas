[English](getting-started.md) | [한국어](getting-started.ko.md) | [日本語](getting-started.ja.md)

# ソースから始める

ソースコードから、ターミナルのコマンドでEfantasを起動します。GitHub Releasesのファイル1つでアプリをインストールする場合は、[インストーラーで始める](install-from-release.ja.md)を参照してください。

モデルをインストールする前に、分析を実行する機器を選択してください。デスクトップアプリと分析サーバーは、別々のPCで実行できます。

## 利用環境を選択する

| 構成 | 必要なもの |
|---|---|
| 別のサーバーに接続するアプリ | アプリと接続可能な分析サーバーです。アプリ側のPCに推論用GPUは不要です。 |
| このPCで分析 | Ubuntu 24.04、対応NVIDIA GPU、ドライバー、CUDAツールキット、サーバー依存パッケージです（Pythonは下記参照）。 |
| 対応組み込み機器 | サーバー接続と、対応ランナー・モデルを準備した機器です。現在の配備経路はNVIDIA Jetsonに対応します。 |

**Python:** サーバーの設定（このPCで分析、Jetson、エッジデバイスなし）にはPython 3.11または3.12が必要です。Ubuntu 24.04のpython3（3.12）はそのまま使えます。Ubuntu 22.04（3.10）やpython3が3.13以降のシステムでは、先に[uv](https://docs.astral.sh/uv/)をインストールしてください。インストールスクリプトがPython 3.12の環境を作ります。uvがない場合は何もインストールする前に停止します。

**Windows 10/11はまだサポートしていません。** サーバーの移植とネイティブアプリ・インストーラーの試験が未完了で、検証だけを待つ対応版ではありません。macOSは現在の対応対象外です。Ubuntu 22.04コンテナーの検査は、デスクトップの再起動、実カメラ、画面キャプチャーの検証を意味しません。

## 始める前に

Ubuntuでは、次のシステムパッケージを先にインストールしてください。`git` はソースの取得に、`python3-venv` と `libxcb-cursor0`（ソースアプリの Qt ウィンドウ）は手順1から必要で、残りは手順2のサーバーのインストールに必要です。

```bash
sudo apt install -y build-essential psmisc python3-venv libxcb-cursor0 python3-pip python3-dev curl git
```

次にソースを取得し、以降のコマンドはそのフォルダー（リポジトリのルート）で実行してください。リポジトリのアドレスは、リポジトリページの **Code** ボタンからコピーします。

```bash
git clone <リポジトリのアドレス>
cd Efantas
```

gitがない場合は、[Releases](../../../releases)からソースコードのアーカイブをダウンロードして展開し、そのフォルダーを開いてください。

## 1. デスクトップアプリを起動する

Ubuntu上で、リポジトリのルートから実行してください。インストール時にネットワークを利用する場合があります。

```bash
python3 -m venv .venv-desktop
.venv-desktop/bin/python -m pip install -r deploy/desktop_preview/requirements.txt
.venv-desktop/bin/python deploy/desktop_preview/launch.py
```

Ubuntuでソースから初めて起動すると、アプリメニューに **Efantas Desktop** のランチャー(`~/.local/share/applications/efantas-desktop.desktop`)が追加され、Dockに歯車ではなく Efantas のアイコンが表示されます。初回起動で歯車のままの場合は、アプリを再起動してください。インストール済みアプリのランチャーは変更しません。追加しない場合は `EFANTAS_NO_DESKTOP_ENTRY=1` を付けて起動してください。

サーバーが起動済みの場合はアプリ内で接続してください。ローカルの接続先を指定する例です。

```bash
.venv-desktop/bin/python deploy/desktop_preview/launch.py --api-url http://127.0.0.1:8790
```

画面を起動するだけでは、サーバーや推論モデルはインストールされません。

## 2. 分析サーバーを準備する

先にインストーラーのオプションを確認してください。Ubuntuのインストール手順には、上の「始める前に」のシステムパッケージが必要です。

```bash
bash deploy/install_pc.sh --help
```

モードを1つ選択してください。SSHの例示アドレスは、自分の接続情報に置き換えてください。

```bash
# このPCのNVIDIA GPUで分析します。
bash deploy/install_pc.sh --local

# 対応組み込み機器に接続します。
bash deploy/install_pc.sh --jetson user@device.example

# 実際の推論なしで画面とサンプルAPIを確認します。
bash deploy/install_pc.sh --no-edge
```

インストーラーはPython依存パッケージとユーザーサービスを準備し、モデルをいくつか取得します。要求を検査する言語解析器、文字読み取り（OCR）モデル、顔のぼかしに使う顔検出モデルです。検出モデルとそのエンジンは、後でアプリで準備します。数GBの通信量・保存領域が必要になる場合があります。既定のポートが使用中の場合は`--port`を確認してください。

## 3. リクエスト解釈用LLMを準備する

自然言語の解釈には、接続先サーバーのLLMを使用します。サーバーの`LLM_PROVIDER`とAPI認証情報を設定するか、対応する`--local-llm auto`の準備経路を利用してください。キーはサーバー設定またはローカルの`.env`に保存し、シェル履歴には残さないでください。変数の形式は`.env.example`を参照してください。

アプリの**LLM接続**ではチャット支援も設定します。チャット支援の認証情報と、サーバーの解釈用設定は別です。一方を選択しても、他方の準備完了は保証されません。`TaskSpec`を直接提出する経路では自然言語の解釈を省略できます。

対応 NVIDIA PC でローカル推論を準備する場合は、インストールコマンドにオプションを付けてください。

```bash
bash deploy/install_pc.sh --local --local-llm auto
```

ランタイムとモデルをダウンロードする場合があります。推奨内容・ライセンス・空き容量・メモリ条件を先に確認してください。対応する組み込み構成では `--local` を `--jetson user@device.example` に置き換えます。`--no-edge` サンプルモードはローカル LLM の導入を省略します。

サンプルサーバーの追加モデル登録部とONNXコピーは専用コンポーネントのデータフォルダーに置きます。このPCの分析サーバーで登録したモデルはサンプル一覧に出ません。インストーラーは専用 `EFANTAS_EXTRA_MODELS` を指定し、シェルの実モデル経路を継承しません。サンプルデータを実モデルフォルダーへリンクしないでください。

専用登録部の設定がない旧サンプルサービスは自動再利用・再起動しません。サンプル分析を終えてから該当コンポーネントを削除・再追加してください。保存データは保持します。

## 4. 最初の分析を完了する

1. 分析サーバーに接続し、**分析の準備**を開きます。
2. 必須の検出器を準備します。任意のモデルは用途・容量・ライセンスを確認してからインストールしてください。
3. **新しい分析**で画像、動画、対応ライブ入力を選択します。
4. リクエストの解釈と実行計画を確認し、実行を承認します。
5. 進行状況、結果、根拠を確認します。実行成功は精度の保証ではありません。

モデルを事前に用意すると、対応する処理をオフラインで利用できます。検索、取得、外部API、外部画像確認にはネットワークが必要です。全機能がオフラインで動作するわけではありません。

## 任意の言語解析器

解析器はリクエスト文を検査するもので、アプリの表示言語を変更しません。2つ目の要件ファイルは`--no-deps`付きでインストールしてください。

```bash
/path/to/server-venv/bin/python -m pip install -r deploy/requirements-pc-lang.txt
/path/to/server-venv/bin/python -m pip install --no-deps -r deploy/requirements-pc-lang-nodeps.txt
```

uvが作ったサーバーvenvにはpipがありません。同じ引数で `uv pip install --python /path/to/server-venv/bin/python` を使ってください。

`EFANTAS_SKIP_LANG=1`はインストーラーの該当段階を省略します。サーバーの`EFANTAS_MORPH=off`はインストール済み解析器の利用を無効にします。未導入・無効時には修飾語の欠落検査が制限されますが、サーバー自体は利用できます。パッケージ、モデル、学習資料の条件を個別に確認してください。


[文書一覧](README.ja.md) | [プロジェクト紹介](../README.ja.md)
