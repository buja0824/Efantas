<div align="center">

<img src="deploy/ops_web/static/desktop/assets/app-icon.svg" width="84" height="84" alt="Efantas">

<h1>Efantas</h1>

<p><strong>自然言語による画像・動画分析。LLMが計画を立て、ユーザーが確認し、CVモデルが自分のGPUで実行します。</strong></p>

<p>
  <a href="README.md">English</a> ·
  <a href="README.ko.md">한국어</a> ·
  <a href="README.ja.md"><strong>日本語</strong></a>
</p>

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-1f3a31?style=flat-square" alt="ライセンス: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/status-preview-2d4a3e?style=flat-square" alt="状態: Preview">
  <img src="https://img.shields.io/badge/platform-Ubuntu%20%7C%20Jetson-2d4a3e?style=flat-square" alt="対応環境: Ubuntu、Jetson">
  <a href="docs/mcp.ja.md"><img src="https://img.shields.io/badge/interface-Desktop%20%2B%20MCP-2d4a3e?style=flat-square" alt="使い方: デスクトップアプリとMCP"></a>
</p>

<p>
  <a href="docs/install-from-release.ja.md">インストーラーで始める</a> ·
  <a href="docs/getting-started.ja.md">ソースから始める</a> ·
  <a href="docs/README.ja.md">文書一覧</a> ·
  <a href="docs/models.ja.md">モデル</a> ·
  <a href="CONTRIBUTING.ja.md">貢献案内</a>
</p>

<p>公式サイト: <a href="https://efantas.ai">efantas.ai</a>（準備中、現在アクセスできません）</p>

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/desktop-en-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/desktop-en-light.png">
    <img src="docs/assets/desktop-en-light.png" alt="Efantasデスクトップアプリ: 分析サーバーに接続したワークベンチのホーム画面（英語表示）" width="100%">
  </picture>
</p>

Efantasは、自然言語のリクエストで画像、保存した動画、カメラ、画面を分析するオープンソースのデスクトップアプリとMCPツールです。タスクを書き、モデルと処理計画を確認してから、根拠とともに結果を確認してください。アプリとMCPクライアントは同じタスク記録と実行記録を使います。

アプリの表示言語は現在韓国語と英語です。日本語のシステムでは英語で表示されるため、画像と説明は英語表示のものです。

## デモ

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/demo-en-dark.webp">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/demo-en-light.webp">
    <img src="docs/assets/demo-en-light.webp" alt="アプリの録画: 街の写真を選び、写っている人数を尋ね、解釈されたリクエストと計画を確認して分析を始め、集計結果と、番号付きの枠とぼかした顔の根拠画像を見ます" width="100%">
  </picture>
</p>

*「How many people are in this photo?」というリクエストは、ユーザーが確認する計画（人物検出器、スコア0.5以上）になり、答えは根拠画像とともに返ります。11人にそれぞれ番号付きの枠が描かれ、顔はサーバーがぼかしています。この数はモデルの出力で、アプリも「Accuracy not verified」（精度未確認）と表示します。*

*Efantas 0.95.0（英語表示）をUbuntu 24.04とNVIDIA RTX 4090で録画しました。分析サーバーも同じPCで実行しています。最後の場面だけはアプリの画面ではなく、その実行の根拠画像を元の大きさで表示しています（アプリではより小さく表示されます）。写真: Wilfredor、CC0 1.0、Wikimedia Commons、縮小（[出典の詳細](deploy/pc_tools/assets/README.ja.md)）。*

## Efantasの特徴

- **実行前に計画を確認します。** ローカルのLLMまたは外部APIのLLMが、リクエストをモデルと処理ブロックからなる実行計画にまとめます。リクエストを確認して計画を開始するまで、何も実行しません。
- **CVモデルは自分のGPUで実行します。** 検出、OCR、属性確認、追跡は分析サーバーで実行します。分析サーバーはこのUbuntu PC、別のUbuntu PC、接続したNVIDIA Jetsonのいずれかです。LLMはフレームごとではなくリクエストを扱います。画像や動画を外部サービスへ送るのは、先に同意を求めるオプション機能だけです。
- **根拠を示し、判断できないものは不明のまま残します。** 結果は枠を描いた根拠画像と実行記録につながります。判断できない対象は「不明」として残し、数には含めません。
- **アプリとMCPは同じサーバーを使います。** デスクトップアプリと、stdio MCPで接続したLLMクライアントが同じ分析サーバーと実行記録を使います。

```mermaid
flowchart LR
    U["自然言語のリクエスト"] --> L["LLMが解釈<br/>（ローカルまたは外部API）"]
    L --> P["ユーザーがリクエストと<br/>計画を確認"]
    P --> R["分析サーバー<br/>（Ubuntu PCまたはJetson）"]
    R --> CV["CVモデル: 検出、<br/>OCR、属性、追跡"]
    CV --> E["答え、根拠画像、<br/>不明の結果"]
```

## できること

| リクエストの例 | 処理 |
|---|---|
| 画像の人数を数える | 検出 → 集計 |
| ナンバーに`7`を含む車を探す | 検出 → OCR → 文字条件 |
| 赤いビーニーと黒い革ジャケットの人を探す | 検出 → 同じ人物の属性 |
| 動画の異なる犬トラック数を数える | サンプリング → 検出 → 基本IoU追跡 |
| ピンクのタンブラーを探す | オープン語彙検索 → 色確認 |

対応する入力と制限、手順ごとの使い方は[分析範囲](docs/features.ja.md)と[使い方](docs/how-to/README.ja.md)を確認してください。

## 始め方

Ubuntu Linuxで、次の2つの方法から選んでください。

| 方法 | 内容 | 案内 |
|---|---|---|
| インストーラー | [GitHub Releases](../../releases)のファイル1つで、アプリと分析ツールをインストールします(x86_64)。 | [インストーラーで始める](docs/install-from-release.ja.md) |
| ソースコード | このリポジトリのソースから、ターミナルのコマンドでアプリと分析サーバーを起動します。 | [ソースから始める](docs/getting-started.ja.md) |

分析は分析サーバーで実行します。NVIDIA GPUのあるこのPC、別のUbuntu PC、接続したNVIDIA Jetsonのいずれかを使えます。モデルはアプリで準備します。詳しくは[モデルとローカルLLM](docs/models.ja.md)を参照してください。

<details>
<summary><strong>MCPでLLMクライアントを接続する</strong></summary>

Efantasには、アプリと同じ分析サービスと実行記録を使うstdio MCPサーバーが含まれています。ツールの動作を確認するまでは、読み取り専用（`EFANTAS_MCP_WRITE=off`）で始めてください。

```json
{
  "mcpServers": {
    "efantas": {
      "command": "/path/to/server-venv/bin/python",
      "args": ["/path/to/efantas/deploy/pc_tools/mcp_server.py"],
      "env": {
        "EFANTAS_OPS_URL": "http://127.0.0.1:8790",
        "EFANTAS_MCP_WRITE": "off"
      }
    }
  }
}
```

権限ポリシーとツールの流れは[MCP接続](docs/mcp.ja.md)を参照してください。

</details>

## 対応環境

| プラットフォーム | 状態 | 備考 |
|---|---|---|
| Ubuntu 22.04以降 (x86_64) | Preview | インストーラーとソースのどちらでも動作します。このPCで分析するには、対応するNVIDIA GPUとドライバーが必要です。別の分析サーバーに接続して使うアプリにはGPUは不要です。 |
| NVIDIA Jetson | Preview | 分析デバイスとして接続し、`deploy/pc_tools/provision_jetson.sh`で設定します。 |
| Windows 10/11 | まだ未対応 | サーバーの移植とネイティブアプリ・インストーラーの試験が未完了です。[Windowsの準備](deploy/desktop_preview/packaging/WINDOWS.ja.md)を参照してください。 |
| macOS | 予定なし | 現在の対応対象外です。 |

Efantasは開発中です。Releasesには、アプリに同梱したライブラリ(Qt、PySide6/shiboken6、FFmpeg、ICU、Ubuntuのシステムライブラリ)のソースも添付します。インストールには不要です。efantas.ai（準備中、現在アクセスできません）でもインストーラーを提供する予定です。

## 言語

アプリ、インストールスクリプト（`deploy/install_pc.sh`）と分析サーバーはシステムの言語で起動します。韓国語のシステムでは韓国語、それ以外は英語です。一度選んだ言語はそのまま保たれます。

- アプリの言語は **Settings → LLM & app settings → App language → Display language**（韓国語表示では「설정 → LLM·앱 설정 → 앱 언어 → 표시 언어」）で切り替えます。
- サーバーとランナーの言語はインストール時に選びます: `bash deploy/install_pc.sh --language ko|en`
- アプリの言語に従うもの、サーバーの言語に従うもの、今のところ韓国語のままのものは[言語設定](docs/language.ja.md)にまとめています。

## 実行前に確認する

- **準備完了や処理完了の表示は精度の保証ではありません。** 「不明」の結果はそのまま残し、結果に基づいて行動する前に根拠画像を確認してください。
- **プライバシーの既定値。** 根拠画像と外部へ送る画像の顔は既定でぼかします。人物の識別とインターネット画像の収集は既定でオフで、オンにするときはアプリで同意を求めます。
- **このリポジトリにモデルの重みは含まれません。** モデルは元の配布元からダウンロードするか、ONNXファイルとして登録し、それぞれのライセンスに従います。実行前にモデルのライセンス、外部送信、費用を確認してください。
- **自分で管理する環境で使ってください。** Efantasは複数のユーザーが使うインターネットサービスではありません。サーバーを他のコンピューターに公開する前に[セキュリティ](SECURITY.ja.md)を読んでください。

文書翻訳は、アプリの現在の韓国語・英語UI対応範囲を変更しません。

## 文書とポリシー

| 文書 | ポリシーと参加 |
|---|---|
| [文書一覧](docs/README.ja.md) | [貢献案内](CONTRIBUTING.ja.md) |
| [インストーラーで始める](docs/install-from-release.ja.md) | [利用規約の読み方](TERMS.ja.md) |
| [ソースから始める](docs/getting-started.ja.md) | [責任ある利用](RESPONSIBLE_USE.ja.md) |
| [使い方](docs/how-to/README.ja.md) | [セキュリティ](SECURITY.ja.md) |
| [モデルとローカルLLM](docs/models.ja.md) | [Apache License 2.0](LICENSE) |
| [MCP接続](docs/mcp.ja.md) | [第三者通知](THIRD_PARTY_NOTICES.md) |
| [言語設定](docs/language.ja.md) | |
| [ソースとビルド](docs/build-and-integrity.ja.md) | |
