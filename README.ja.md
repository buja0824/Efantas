<p align="center"><a href="https://efantas.ai"><img src="deploy/ops_web/static/desktop/assets/app-icon.svg" width="88" height="88" alt="Efantas"></a></p>

<h1 align="center">Efantas</h1>

<p align="center"><strong>自然言語による画像・動画分析</strong></p>

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

**[公式サイト: efantas.ai](https://efantas.ai)** · [使い始める](docs/getting-started.ja.md) · [文書一覧](docs/README.ja.md)

タスクを説明し、モデル・処理計画を確認して、根拠とともに結果を確認してください。Efantasは同じタスク・実行記録を利用するオープンソースのデスクトップアプリとMCPツールです。

`Preview` · `Desktop + MCP` · [Apache-2.0](LICENSE)

## できること

| 使用例 | 処理 |
|---|---|
| 画像の人数を確認する | 検出 → 集計 |
| ナンバーに7を含む車を探す | 検出 → OCR → 文字条件 |
| 複数の服装条件に合う人を探す | 検出 → 同一対象の属性 |

## ソースからアプリを起動する

Ubuntuの例です。実際の推論には分析サーバーと準備済みモデルが必要です。

```bash
sudo apt install -y python3-venv libxcb-cursor0
python3 -m venv .venv-desktop
.venv-desktop/bin/python -m pip install -r deploy/desktop_preview/requirements.txt
.venv-desktop/bin/python deploy/desktop_preview/launch.py
```

## ダウンロード

Efantasは開発中で、このリポジトリはソースを提供します。0.95.0からは、GitHub ReleasesにUbuntu用インストーラー(x86_64)と、アプリに同梱したライブラリ(Qt、PySide6/shiboken6、FFmpeg、ICU、Ubuntuのシステムライブラリ)のソースも添付します。efantas.aiでもインストーラーを提供する予定です。ダウンロード前に公開されたOS・版の案内を確認してください。**Windows 10/11はまだサポートしていません。** サーバーの移植とネイティブアプリ・インストーラーの試験が未完了です。macOSは現在の対応対象外です。

## 言語

アプリ、インストールスクリプト（`deploy/install_pc.sh`）と分析サーバーはシステムの言語で起動します。韓国語のシステムでは韓国語、それ以外は英語です。アプリの表示は韓国語と英語のみです。一度選んだ言語はそのまま保たれます。インストーラーで選ぶか `bash deploy/install_pc.sh --language ko|en` で選ぶと、サーバーも自ら書く文（ログ、記録、以前のWebページ、コマンドラインツールとMCPツールの結果）をその言語で書きます。選ばない場合、サーバーは最初に起動したときのシステムの言語に従い、それを保ちます（以前の版の記録がすでにあるデータフォルダーは韓国語のままです。変えるには `--language` で選んでください）。アプリの言語を後で切り替えるには、左側のバーの **Settings**（韓国語表示では「설정」）を押し、**LLM & app settings**（「LLM·앱 설정」）で **App language → Display language**（「앱 언어 → 표시 언어」）を切り替えてください。アプリが表示する内容の多くはアプリの言語に従い、以前のサーバー機能の一部の応答（モデルの登録と昇格、配備とチェーン編集、ファイル転送、カメラストリーム、デバイスでの捜索）はサーバーの言語に従います。依頼はどちらのサーバーでも韓国語か英語で書けます。分析ランナー（Jetsonデバイス、またはこのPCで分析するときのこのPCのローカルランタイム）はサーバーの言語に従います。サーバーがランナーを起動するたびに伝え、`deploy/pc_tools/provision_jetson.sh` がJetsonを設定するときにも設定します（選ぶには `--language ko|en`）。ランナー自身の言語モデルが読み書きする文（ランナーが書く通知文、イベントと一緒に送る位置の語と既定の場所）と、英語のサーバーでの較正の判定と提案の理由、確認の質問に答えたときに依頼に加わる文は、今のところ韓国語のままです。組み込みのシナリオパックの名前と説明はアプリの言語に従います。

## 実行前に確認する

準備・完了表示は精度の保証ではありません。不明結果を保持し、モデルライセンス、外部送信、費用を確認してください。文書翻訳は、アプリの現在の韓国語・英語UI対応範囲を変更しません。

[貢献案内](CONTRIBUTING.ja.md) · [利用規約の読み方](TERMS.ja.md) · [セキュリティ](SECURITY.ja.md)
