[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 都市交通のシナリオ

定義は `../urban_street.json`、リクエストと仕様の例は `queries/` にあります。データセット、ラベル、ジョブはリポジトリ外の `$EFANTAS_HOME/datasets/riding/v1` と `$EFANTAS_HOME/jobs` に保存します。

歩行者、車両、`riding` を扱う参照シナリオです。クエリのコンパイル、レジストリと配置、ジョブ管理、昇格、監視の実装に使いました。

## 過去のコード結合状況

**記録日は 2026-09-15 です。** ディレクトリ再編時に見つかったシナリオ固有のリテラルを記録した移行チェックリストです。全項目が現在も残っているという意味ではありません。当時の再編ではファイルを移動しただけで、これらの結合は削除していません。作業を決める前に現コードを確認してください。当時の `train_job.py` のデータセットパスには CLI の上書き引数がありませんでした。

| ファイル | 記録した識別子 | 結合内容 | 提案したパック境界 |
|---|---|---|---|
| `deploy/pc_tools/train_job.py` | `DATASET = HOME/"datasets"/"riding"/"v1"`; `target_state=riding`; `rider/not_riding/near` | データセットのパスと状態・関係名 | `dataset`, `aux.state`, `relations[].name` |
| `deploy/pc_tools/v3_dataset.py` | `TRAIN_LABELS` (`rider/not_riding`) | ラベル語彙 | パックの正解スキーマ |
| `deploy/pc_tools/v3_score.py` | `PROMPT_SETS`; `riding_head.npz` | プロンプトと出力ファイル名 | `aux.prompts`, `aux_<state>_head.npz` |
| `deploy/pc_tools/v3_replay_eval.py` | `near` | ライダー・歩行者の指標名 | 関係の再現率と除外状態の報告数を示す中立的な指標 |
| `deploy/pc_tools/checks/aux_shift_report.py` | `p(riding)` | 状態名。公開版から除外する内部ツールです | `aux.state` |
| `deploy/pc_tools/review/{review_candidates,review_shot,review_save}.py` | `DS, VER = "riding", "v1"`; `pedestrian/rider/near` | データセット ID とレビューのモード | 引数とパックの正解スキーマ |
| `deploy/pc_tools/capability_check.py` | `riding` | 補助グループのタグ | `aux.name` |
| `deploy/pc_tools/compile_query.py` | `VOCABS` (`person/vehicle`); `RELATIONS`; `"near"` | 対象・関係の語彙と既定の関係 `near` です。一部は既に `domains.load` で読み込みます | `domains.py` の定義 |
| `deploy/pc_tools/fetch_deploy.py` | `TARGET_CLASS_MAP` | 対象と検出クラスの対応 | `targets[].detector_classes` |
| `deploy/pc_tools/promote.py` | `rider_fp_ratio` | 監視指標の名前 | ドメインに依存しない指標名 |
| `deploy/pc_tools/attach_aux.py` | `riding_emb`; `--group` | ヘッド配列の名前。グループは既に引数です | グループごとのヘッドキー |
| `deploy/pc_tools/mcp_server.py` | `riding` | 補助ツールの説明 | パックから読み取る説明 |
| `deploy/pc_tools/install_ops_service.sh` | `--aux-candidate`; `datasets/riding/v1/...` | 既定パス | 必須のパス引数 |
| `deploy/ops_web/server.py` | `--riding-aux` | フラグ名 | `--aux <group>` |
| `deploy/ops_web/review_api.py` | `rider/not_riding` | ラベル語彙 | パックの正解スキーマ |
| `deploy/jetson_active/search_inference.py` | `"person"` | 人物トリガーの前提 3 か所。一部はマニフェストへ移行済みです | `detector.targets` |
| `deploy/jetson_active/relations.py` | `riding()`; `relations.riding` | 二輪車クラスの幾何判定です。実装名は既に登録されています | パックのパラメーターを使い、登録済みの `impl` 名は維持します |

## 正解スキーマ

| 記録 | ラベルとメタデータ |
|---|---|
| 人物 | `rider`, `not_riding`, `unknown`, `invalid_detection` |
| 人物タグ | `identity_mixed`, `out_of_scope`, `context_insufficient` |
| 視認性 | `visible`, `low_res` |
| ペアの関係 | `near`, `not_near`, `unknown` |
| 根拠の時刻 | `evidence_pts` |

2026-09-14 の規約に従い、単一時点の観察には `span_pts` ではなく `evidence_pts` を使ってください。ドメインに依存しない研究作業を実現するには、ファイル名を変更するだけでなく、シナリオの語彙をパックデータへ移す必要があります。
