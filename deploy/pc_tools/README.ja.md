[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# PC プラットフォームツール

**リクエスト処理、モデルの準備、デプロイ、研究作業**を担当するバックエンドモジュールとコマンドラインツールです。アプリやサーバーを初めて起動する場合は、[プロジェクトガイド](../../README.ja.md)をご確認ください。この文書では詳細な操作とコード構成を説明します。

## コマンドを実行する前に

このディレクトリは **フラットなスクリプト群**で、Python パッケージではありません（`__init__.py` はありません）。サーバーは `model_registry` などのトップレベル名でモジュールを読み込み、ジョブのスクリプトはこのディレクトリを基準にファイルを探します。既存のファイル名と配置を維持してください。リポジトリの相対パスを使うコマンドはルートから実行してください。

```bash
python3 deploy/pc_tools/domains.py --list
python3 deploy/pc_tools/domains.py --self-test
python3 deploy/pc_tools/train_job.py --self-test
```

ドメイン定義とジョブツールの自己診断を確認します。実機のデプロイ検証の代わりにはなりません。

## ファイル構成

| 領域 | 主な入口 | 役割 |
|---|---|---|
| リクエストと共通タスク | `make_query.py`, `compile_query.py`, `domains.py`, `capability_check.py`, `tasks/` | リクエストの解釈、クエリのコンパイル、能力の確認、共通タスクの計画と実行管理 |
| モデルとデプロイ | `model_registry.py`, `model_test.py`, `fetch_deploy.py`, `export_clip.py`, `export_detector.py`, `export_owl.py` | モデルの検索、互換性の確認、変換、転送、TensorRT エンジンのビルド、マニフェストの更新 |
| デバイス制御と MCP | `orchestrator.py`, `promote.py`, `oplog.py`, `attach_aux.py`, `candidate_card.py`, `mcp_server.py` | 実行の調整、操作の記録、確認済み候補の接続、ツールの公開 |
| 研究作業 | `train_job.py`, `collect_pull.py`, `collect_check.py`, `v3_dataset.py`, `v3_score.py`, `v3_replay_eval.py`, `eval_attributes.py` | 収集、レビュー、学習、評価、ジョブ管理。スクリプトのパスは `train_job.SCRIPTS` に集約しています |
| レビュークライアント | `review/review_candidates.py`, `review/review_shot.py`, `review/review_save.py` | ポート `8790` の運用 HTTP サーバーを通じて候補を選び、合成画像とレビュー結果を保存します |
| 公開ソースの検証 | `public_source.py` | ファイルを `PUBLIC_SOURCE.json` と照合します。`verify` は整合性を確認し、`snapshot --out DIR` は記載されたビルド入力だけをコピーします。標準ライブラリだけを使います |
| サービスのインストール | `install_ops_service.sh` | 運用サービスをインストールします |

## モデル、状態、アセット

| ディレクトリ | 保存する内容 |
|---|---|
| `catalog/cards/` | 同梱モデルの情報：出典、ライセンス、確認したリビジョン |
| `registry/{cards,deployments,eval}/` | このインストール環境の登録状態、デバイスのエンジン、評価記録。ローカルで生成し、公開リポジトリからは除外します |
| `assets/` | [出典を記録した](assets/README.ja.md)参照アセット |
| `queries/`, `models/` | Git の対象外となる実行時の生成ファイル |

インストーラーとサーバーの起動処理は `model_registry.py seed` で不足する標準カードだけを登録します。パスは `__file__` を基準に解決するため、ディレクトリの移動でモジュールやデータが見つからなくなる場合があります。

## ツールやシナリオの追加

- サーバーやジョブ管理が読み込む、または実行するモジュールはトップレベルに配置してください。シナリオ定義とクエリ例は [`scenarios/`](../../scenarios/README.ja.md) に配置してください。
- トップレベルのスクリプト、`review/`、内部の `checks/`、`deploy/jetson_active/` で同じベース名を使わないでください。`sys.path` の順序によって別のモジュールが読み込まれる場合があります。`train_job.py --self-test` の名前重複検査を利用してください。
- ドメインに依存しない物体処理は `compile_query.py` と `domains.py` の対象契約で扱います。リクエストに基づく検索は `fetch_deploy.find_candidates` と `model_registry.search_hf` を使います。
- 新しいモデル系統にはレジストリ情報、`fetch_deploy.LAYERS` と変換経路、`deploy/jetson_active/model_adapters.py` のアダプターが必要です。[交通シナリオの過去の結合状況](../../scenarios/urban_street/README.ja.md)をご確認ください。

<details>
<summary>非公開の開発ツールと実機検査の注意事項</summary>

開発リポジトリの `checks/`、`ownership_check.py`、公開エクスポートの実装（`public_export.py`、`public_export.json`、`public_templates/`）は意図的に公開版から除外しています。インストールの依存ファイルが不足しているわけではありません。

内部の `a4_remove_check.py`、`a4_restore_check.py`、`command_contract_check.py` は、**実行すると直ちに実機のマニフェストを変更して復元する検査を開始します。** 引数を解析しないため、`--help` でも実行しないでください。ランナーが待機中の場合だけ実行してください。その他の内部診断には `v3_test_breakdown.py`（`--derived/--labels`）、`aux_shift_report.py`、`soak_report.py`、`test_registry.py` があります。兄弟モジュールが必要な独立検査スクリプトは `sys.path.insert(0, parents[1])` を使います。

</details>
