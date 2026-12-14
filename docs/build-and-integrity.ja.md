[English](build-and-integrity.md) | [한국어](build-and-integrity.ko.md) | [日本語](build-and-integrity.ja.md)

# 原本の完全性とビルド

公開ビルドには検査済みの公開原本を使用してください。エクスポート後にファイルを追加したり、manifestを手編集したりしないでください。

## 受け取った原本を検証する

```bash
python3 deploy/pc_tools/public_source.py verify --exact
```

`PUBLIC_SOURCE.json`は開発原本のコミットとファイル指紋を記録します。新しい公開リポジトリのコミットは別の識別子です。記録済みの原本コミットを置き換えないでください。完全性検査は署名でも、実行ファイルのバイト単位の再現保証でもありません。

## ビルドの準備

ネイティブホストはQt/PySide6を使用します。専用のビルド環境に`deploy/desktop_preview/packaging/requirements.txt`を導入し、`python3 deploy/desktop_preview/packaging/build.py --help`を確認してください。ネイティブWindowsビルドはWindowsで行います。Linux成果物をEXEに改名しても利用できません。

公開ビルドは原本の変更を拒否します。Linuxビルドには、個人ホームパスを含まない中立なPython・ライブラリーと、同梱ライブラリーの確認済み出典・通知が必要です。原本に付属するアプリ/サーバーのパッケージ監査記録も保持してください。

サーバーを含むLinuxインストーラーには、アプリとサーバーのパッケージ監査済みバンドルが必要です。開発原本の`python3 deploy/desktop_preview/packaging/build.py --require-server-notices`はビルド前に両監査を要求します。サーバー監査のない公開原本は、環境変数を追加するだけでは補完できません。必要な記録を含む新しい厳格エクスポートを取得してください。

## 通知と残る確認

| ファイル | 用途 |
|---|---|
| `THIRD_PARTY_NOTICES.md` | 第三者の通知です。原文の利用条件を不用意に変更しないでください。 |
| `THIRD_PARTY_PACKAGES.json` | パッケージ版と調査環境です。未確認範囲は`not_examined`に残します。 |
| `LICENSE`、`NOTICE` | プロジェクトコードのライセンス・通知です。モデル/データ条件は別です。 |

ハッシュ一致、通知ファイルの存在、パッケージ監査完了だけでは、著作権・ライセンス義務の確認は完了しません。未解決の同梱通知がある場合、公開準備状態をfalseのまま保持します。実際のインストール内容と対象OSは別途検証してください。

## コミット時刻

新しい作業では作成者・コミッター時刻をUTC(`+0000`)で記録し、メッセージにもISO8601 UTC時刻を使用します。過去の時刻を変更するために既存履歴を書き換えません。


[文書一覧](README.ja.md) | [プロジェクト紹介](../README.ja.md)
