[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 動画タスク共通契約 v0

これらの JSON Schema 2020-12 ファイルは、アプリ、MCP 連携、実行サービスが共有する**形式の単一原本**です。ユーザーの意図、選択した計画、実際の実行記録を分離してください。

**開始手順:** TaskSpec を検証し、実サーバーの capability から PlanSpec を作成し、確認・実行して RunRecord/Data/Evidence を読みます。対応機能は[プロジェクト案内](../../README.ja.md)を参照してください。

合成例は検査用であり、実行完了の証拠ではありません。結果、モデル、機器、時刻、ハッシュ、`implemented: true` は架空のサーバーを表します。実際の画像、重み、推論結果は含みません。

## ファイルと関連ガイド

| ファイル | 役割 |
|---|---|
| [task.schema.json](task.schema.json) | モデルに依存しない意図、入力、対象役割、条件、集計、出力役割 |
| [plan.schema.json](plan.schema.json) | ブロック、ポート接続、モデル/入力スナップショット、revision、機器、準備状態 |
| [run.schema.json](run.schema.json) | 実行識別、固定計画、進行/停止/終了状態、結果 |
| [block.schema.json](block.schema.json) | ポート型、パラメーター Schema、モデル要否、実装状態 |
| [data.schema.json](data.schema.json) | 検出、属性、OCR 原文、条件判定、集計 |
| [evidence.schema.json](evidence.schema.json) | 元の時刻/座標、サーバーから取得可能な根拠 |
| [common.schema.json](common.schema.json) | ID、参照、モデル、条件、準備/品質の再利用定義 |
| [examples/index.json](examples/index.json) | 21件の合成例の Schema と説明 |

関連契約: [ローカルアシスタント・現在フレーム](assistant.ja.md)、[確認質問](interpretation.ja.md)、[候補確認](confirmation.ja.md)、[言語と同意](app-language.ja.md)。

独立文書は `spec_version: "efantas.<kind>/v0"` を使用し、別の `plan_version` はありません。未知バージョンやフィールドの誤記は拒否します。`common.schema.json` は再利用定義であり、送信文書ではありません。各ノードの `params` を BlockSpec の `params_schema` で検証してください。

## 意図・オブジェクト・3値条件

- 登録済み入力は `input_id` で指定し、TaskSpec に PC パスや認証情報を入れないでください。登録、アップロード、アクセスは入力サービスが担当します。v0 はタスクごとに入力1件です。`image/video/camera/screen` はサーバーで実装されている場合のみ準備完了です。
- 役割 ID (`person`、`car`、`plate`) は要求上の対象で、フレームの `object_id` やセッションの `track_id` と異なります。`output.role_id` は最終対象です。ナンバープレートの文字で車を探す場合は `car` を返します。
- `aggregate.of` は集計する役割です。`aggregate.scope` は `frame`、`unique_tracks`、`appearances` で、追跡と `action: track` には実装済みブロックが必要です。ライブの `frame` は開始時点付近の1枚であり、追跡集計ではありません。capability と `source.session_frame` を確認してください。
- 新規要求は `match.semantics: strict` と明示式を使用します。観測は文字列の `true/false/unknown` です。不確実性を消す JSON boolean に変換しないでください。

| 演算 | 結果 |
|---|---|
| `all` | false があれば false、それ以外で unknown があれば unknown、残りは true |
| `any` | true があれば true、それ以外で unknown があれば unknown、残りは false |
| `not` | true/false を反転し、unknown は保持 |
| `at_least` | true 数が k 以上なら true、true+unknown が k 未満なら false、残りは unknown |

既存要求は `legacy_min_groups` と `condition_ids/min_true` を明示します。厳密な要求を緩和したり、既存要求に厳密規則を黙って適用しないでください。論理計算はランタイムが行い、Schema は形だけを検査します。最終式にない条件は `task_semantic_invalid` / `unused_condition` で拒否します。

例: [人数](examples/people.task.json)、[7を含むナンバープレート](examples/plate.task.json)、[同じ人物の複合服装](examples/outfit.task.json)、[既存クエリ変換](examples/legacy.task.json)。

<details>
<summary><strong>観測・親との接続・スコア</strong></summary>

OCR の `status: read` は文字を読んだという意味で、`7` の有無は後続の predicate が判定します。`unreadable` には `text: null` と理由が必要で、unknown になります。遮蔽・欠落した属性も unknown と理由を保持します。表示用 `reason` と安定した `reason_code` を返してください。例は `plate_not_found`、`ocr_low_confidence`、`format_mismatch`、`occluded`、`region_missing` です。既存コードの意味を変更しないでください。

プレートがなければオブジェクト ID を作らず、親の車に子役割条件の unknown と `plate_not_found` を記録します。実際の観測は元の `object_ref` を維持します。同じオブジェクト・トラックの人物属性だけを結合してください。プレートで条件を評価してから明示的 `parent_ref` で車に結び付け、プレート ID を車の ID に書き換えないでください。親が曖昧・欠落なら unknown と理由を保持します。

`score_kind` は probability/similarity/logit/heuristic を区別し、0–1 に制限されるのは probability だけです。根拠なく異なるモデルのスコアを平均して総合信頼度にしないでください。対象が1位でない場合や閾値未満を false にするアダプター方針には、文書化した方法、スコア種別、閾値、モデルを記録します。

</details>

## ポート・座標・集計

接続は `edges[].from/to: {node_id, port}` です。文字列をドットで分割したり、配列順から接続を推測しないでください。型は `frame`、`objects`、`crops`、`attributes`、`texts`、`predicates`、`count`、`result` です。

```text
source.image → detect → objects.deduplicate → aggregate.count → output.answer
     └────────────────────────────────────→ count.frame
     └──────────────────────────────────────────────────────→ output.frame
                           └────────────────────────────────→ output.objects
```

`aggregate.count` には **objects と frame の両方**が必要です。空の検出でも0件のフレームを特定するためです。`complete` は選択範囲の処理完了であり、人物を見逃していないという意味ではありません。

動画経路は `source.video → track.video → aggregate.count(scope: unique_tracks) → output.answer` です。v0 の `source.video.frame` は動画範囲情報を渡し、追跡結果は代表オブジェクトと時刻を保持します。`frames` に改名しないでください。ストリームと範囲情報の分離には明示的なバージョン合意が必要です。

`unique_tracks` は同じ入力・実行セッション内の異なる ID 数です。遮蔽・再登場で1個体が複数トラックに分かれます。`count.track_refs` は当該入力・実行に結び付き、画像用の `frame_ref` を含みません。根拠の入力、実行セッション、トラック、オブジェクト、フレーム、時刻、座標は一致が必要です。目標 FPS は実効 FPS を保証しません。ブロック進行しか分からない場合、フレーム進行率を作らないでください。

座標は元フレームのピクセル `[x1,y1,x2,y2]` で、右端・下端は含みません。x2=width、y2=height は有効です。返却前に元座標へ戻し、プレビュー・クロップ座標と混在させないでください。画像は `frame_index: 0`、`pts_s: 0`、動画は元の時間軸の `pts_s`、カメラ・画面はセッション時刻と可能な `captured_at` を保持します。単調時計と UTC は異なります。

## 計画と実行のライフサイクル

| 不変条件 | 必要な動作 |
|---|---|
| 入力スナップショット | TaskSpec は登録入力を参照し、PlanSpec はファイル `sha256` またはライブ `session_id` を固定します。 |
| Revision | 古い `plan_revision` の要求で新しい版を実行できません。 |
| ハッシュ | `task_sha256` / `plan_sha256` はサーバー保存済み不変 UTF-8 JSON の**元バイト**のハッシュです。応答の再シリアル化で作らないでください。例では末尾改行も含みます。 |
| 実行直前検査 | ファイルハッシュ、実モデル/アダプター、機器、準備を再確認します。準備の再計算で保存計画を変えるなら、新 revision・スナップショットが必要です。 |
| 復元 | RunRecord は計画、入力、サーバーインスタンス、機器を固定し、再接続したアプリはサーバー記録を読みます。 |

```text
queued → preparing → running → succeeded
   └─────────┴─────────┴───→ failed / interrupted
   └─────────┴─────────┴───→ cancelling → cancelled
```

終了前に `finished_at` はありません。`succeeded` には完了結果、`failed/interrupted` には原因が必要です。`cancelling` は要求処理中、`cancelled` は確認済み終了です。進行中・失敗・キャンセルの部分結果は `result.complete: false` です。処理完了と品質は別です。

ファイル処理はアプリ終了後も継続できます。アプリ供給のキャプチャセッション終了は `interrupted` と `input_lost` で区別します。状態遷移、重複コマンド、原子的 revision 検査、リソース回収はサービスが実施します。

## 準備・品質・ライセンス

| 状態 | 表示内容 |
|---|---|
| `ready` | 実行準備完了。品質情報は別に表示 |
| `needs_setup` | 必要なモデル、依存関係、機能と理由 |
| `needs_clarification` | 追加で決める条件 |
| `unsupported` | 未対応操作と代替案 |

`ready` と `quality.confirmed: false, basis: none` は共存できます。ready を得るために必須処理を除かないでください。意味が変わる代替案には別 TaskSpec とユーザー選択が必要です。

モデル記録は重み、形式、revision、ライセンス根拠を含みます。`allowed/conditional/noncommercial/unknown` は根拠の要約で、法的助言や全用途の許可ではありません。既知の結論には原文・カード URL 等の根拠が必要です。unknown を許可扱いせず、サービスでユーザーフィルターと別条件を適用します。

<details>
<summary><strong>補助 v1 API: 時間・キャプチャ・参照・準備</strong></summary>

これらは Data 種別を追加せず、`additionalProperties: false` を緩和しません。将来の `Data.segment` / `Data.event` にはバージョン・互換性の合意が必要です。以下の短縮経路は `/api/v1` 以下です。

| 領域 | 契約の境界 |
|---|---|
| `GET /runs/{id}/timeline` | `run_id/input_id/session_id` (ここでは session ID = run ID)、`role_id`、実範囲、目標/実効 FPS、シーン切替、トラック/区間を保持します。キャプチャの `input.session_id` とは異なります。元座標と正確な根拠/トラック/オブジェクト/フレーム/pts の結合を確認して JPEG を表示します。 |
| 進行 | `type:progress`、単調増加 `seq`、実行に結び付いた `input_id/session_id`、`done`、null 可の `total`、単位 samples。全量不明なら割合・ETA を作らず、部分範囲と max-sample/session-stalled/stopped の理由を保持します。 |
| 根拠 | サーバーの `next_cursor` と `limit <= 100` を使います。UI ページは API ページの代用ではありません。各 EvidenceRef を検証してください。 |
| キャプチャ | `POST inputs` は `from_input` と `pts_s` または `frame_index` を受け取ります。同意済みセッションでは `from_session` のキャプチャ/クリップ、または `session_id` のあるカメラ/画面入力を使います。サーバー画面/窓/領域の座標はサーバー PC 基準です。アプリ供給 `source.from: app` はアプリの選択カメラ/窓と元座標を使用し、公開された JPEG 受信、制限、OS/display backend に従います。 |
| 選択・参照 | 選択追跡は予約 `selected` または解釈の `selection` を使います。例比較は予約 `example`、登録画像 ID、任意の原画像クロップ、識別は予約 `identity` と匿名登録人物 ID を使用します。既存 v0 属性条件であり、全モデルの対応を意味しません。 |
| 時間集計 | `unique_tracks` は通常選択トラッカー ID 数、`appearances` は可視区間の合計です。識別条件の `same_identity` は**計画 aggregate ノードの params** で一致断片を結合します。`track_refs.length` はどちらの集計とも異なり得ます。実世界の固有個体や本人の証明ではありません。 |
| クイック回答 | 入力/文/サーバー/見積もり全体ハッシュ/コマンド ID を結び、外部送信同意を要求し、追跡 Data の真偽と分けます。新サーバーはコマンド別復旧、旧サーバーは一覧/詳細一致を使います。不確実な POST を自動反復しないでください。 |
| 非公開識別 | 設定・参照 JPEG には loopback とネイティブ管理者トークンが必要です。非公開名、出典メモ、JPEG はアシスタント文脈ではありません。 |
| 安全な保存 | `face_safe=1`、`X-Efantas-Face-Safe: applied`、根拠/実行 ID の一致、受信した元バイトの SHA-256 が必要です。証明欠落・不正や `409 face_safe_unavailable` では保存を拒否し、原画像に代替しません。検出した顔/頭部が対象で、完全な匿名化は保証しません。 |
| 規約・収集 | `GET /identity/terms` の実バージョン・原文を使います。識別、インターネット収集、ライブ分析は別同意で、バージョンの捏造や改訂後の無断再利用は禁止です。収集は既定オフです。非公開検索、候補 JPEG/URL、手動顔選択、承認/破棄、監査はネイティブ管理画面で扱います。提案は本人証明や同意ではありません。候補枠はプレビュー座標で、公開された寿命で期限切れになります。 |

例の説明はライブエンベロープの外側の wrapper `example_note` に置きます。バイナリ例は `body_kind` / `response_headers` を使い、JSON Data ではありません。未知のライブフィールドは引き続き拒否します。

`GET /api/v1/setup` は必須/任意項目、`ready/missing/incomplete`、モデルのライセンス/サイズ/revision、利用機能を示します。ready はファイルの存在です。`detector_not_deployed` はランタイムがあり検出器準備が必要、`device_runtime_missing` はランタイムフォルダーの欠落です。厳密な `unmeasured` と `unmeasured(` 接頭辞は未測定で、`unmeasured(재검증기 없이 판정)` / `unmeasured(judged without the verifier)` も同様です。末尾 ` (아님)` の metric キーは安定した否定条件キーです。表示接尾辞だけを翻訳し、キーや条件/モデル名を変えないでください。

`POST /api/v1/setup/prepare` には明示的ダウンロード同意、コマンド ID、期待サーバーインスタンスが必要です。機器エンジン準備には配備/設定確認を維持し、シェル案内を自動実行しないでください。セッション/モデル/識別/収集の書込みもコマンド ID とインスタンスに結びます。`GET /api/v1/commands/{id}` は `started/succeeded/failed/interrupted` を返します。`404 command_not_found` は受付記録なしですが、interrupted は作用が残り得ます。GET で復旧し、POST を自動再送しないでください。非同期モデル準備には割合/キャンセル契約がありません。

画面領域プレビューにはキャプチャ同意とクリック専用の `POST /api/v1/sessions/preview` が必要です。`X-Efantas-Preview` は元のプレビューピクセルをサーバー画面座標へ対応付けます。一時プレビューを定期照会しないでください。公開監査は非公開検索語/出典を省略し、ネイティブ管理者トークン画面だけで表示します。

</details>

## 表示記録と互換性

`POST /api/v1/plans`、`GET /api/v1/plans/{id}[?revision=N]` は厳密な plan の隣に `data.plan_facts` を返します。null は計画なしです。それ以外は一致する `plan_id`、`plan_revision`、任意の非負整数 `excluded_references` を使用します。除外数は当該版の作成時に保存し、0 は除外なし、値なしは保存事実なしです。現在の参照/設定で再計算しません。計画作成・編集、409更新、実行復元で引き継ぎます。旧サーバーでフィールド全体が欠落する場合だけ従来文面の互換処理を許可し、null、不正/版不一致、数欠落で推測を復活させないでください。計画ハッシュ、準備、識別権限は変わりません。

`plan_facts.excluded_by` は参照を除外した理由です。`collect_enabled` はインターネット収集がオフ、または再同意前で、画像・録画・ライブ入力に適用します。`collected_realtime_enabled` は、そのライブ解析で収集参照を使えない場合です。このフィールドは **除外した参照がある場合だけ**返します。旧計画では `excluded_references` だけで理由がない場合があります。欠落を保持して中立的な除外案内を表示し、現在の設定、入力種別、旧説明文から理由を推測しないでください。plan の隣にある表示用の事実であり、厳密な PlanSpec の追加フィールドではありません。

結果理由、capability/ブロック/ライセンス説明、サーバー作成アシスタント/準備エラーは有効なサーバーメタデータで読取り時に翻訳します。情報がない・不正なら原文を維持します。コード、truth、数、スコア、閾値、根拠、元バイト/ハッシュを変えないでください。非公開翻訳メタデータを別の Data 契約として消費しません。既知コードには短いアプリ案内と全役割で参照できるエスケープ済み原文詳細を提供し、未知/コードなしの理由は原文です。`attribute: identity` だけに識別用の値名を付け、本人証明とはしません。

キャプチャ同意比較は文書化された表示文だけを除き、実動作、型、存在、一覧長の変更は比較します。アシスタントエラー翻訳はモデル指示/生成回答や非 v1 管理/ジョブ/アクセス方針エラーを翻訳しません。正確な経路、見積もりの結合、残る範囲は[言語契約](app-language.ja.md)を確認してください。

サーバーは現在 **v0.4** と A-1 から A-7 までの7種類の同意文を提供します。公開[規約ガイド](../../TERMS.ja.md)から、承認済みの韓国語全文と英語訳を参照できます。英語文書にも韓国語サーバー原文を保持します。第14条により韓国語が基準原文で、日本語は読み方ガイドです。接続先サーバーの実際の同意文と版を表示し、参照顔・特徴値と結果画像、アプリ PC と選択した解析サーバーを区別してください。文書の編集を同意と見なさないでください。版の変更後は再同意まで対象機能が保留になり、設定・資料と保管期間は維持され、無効にしていた顔ぼかしは再び適用されます。

| 人物識別 API フィールド | クライアントの処理 |
|---|---|
| `switches.<name>.stored/effective/pending` | 保存した意思、現在の許可、現行版への同意欠落を区別してください。従来のスイッチ値は有効状態のままです。 |
| `consented_version`, `blocked_by` | 記録された同意版と無効な親スイッチを表示してください。保存済みの親の意思だけでは許可しません。 |
| `settings_revision` / `expected_settings_revision` | 不透明な値として扱ってください。`409 settings_conflict` では再照会し、上書きせずに利用者の再判断を求めてください。 |
| `cleanup_incomplete`, `runs_stopping` | 削除・実行停止の完了と表示しないでください。残る削除を案内し、実行終了は別に確認してください。 |
| `retention_incomplete` | null または前回の整理時点の `persons`・`runs`・`collections`・`check_failed` の数です。既知の値は真偽値を除く非負整数として検証し、未知のキーは無視してください。検査失敗時は残存データがさらにある可能性があります。 |
| エラーの `details.runs_stopping` | 設定変更・人物削除が失敗しても停止要求が送られた場合があります。成功・失敗の両方で停止を要求した件数または実行 ID を案内し、停止完了とは表現しないでください。 |
| `typed_confirms` | サーバーが示す言語別確認文を使用してください。このフィールドがあるサーバーだけが `동의합니다` と大文字小文字を区別する `I agree` の両方を受け付け、旧サーバーは韓国語のみです。 |
| `collection_removed`, `removal_incomplete` | `collection_removed: false` でも参照登録は成功する場合があります。登録と候補・断片の削除を区別してください。 |

人物識別・インターネット収集の無効化はオフ状態を先に保存してから参照・候補を削除し、追跡される残存データの削除前には再有効化しません。ライブ使用・人物の自由文条件だけの無効化は、保存済み参照・過去の結果をすべて削除する命令ではありません。再同意で親が復帰しても、子自身の現行版への同意が有効な場合だけ効果が戻ります。旧サーバーの欠落フィールドは追加の権限ではありません。Markdown の閲覧・チェックはアプリの同意として記録されません。承認済み v0.4 の韓国語全文・英訳を公開規約文書で提供します。日本語文書は読み方ガイドです。アプリはサーバーの版・同意文と一致する同梱全文だけを読取り専用で開き、閲覧だけでは同意を記録しません。

### 保存期間と根拠へのアクセス

`retention_incomplete` は前回の整理で削除できなかった期限切れデータです。`persons` は人物一覧からも除けなかった数、`runs` は識別実行結果の数、`collections` は期限切れ収集の数、`check_failed` は終了できなかった整理段階の数です。機能を無効にした後の断片を示す `cleanup_incomplete` と区別してください。同じ収集が両方に出る場合があるため、**数を合算しないでください**。旧サーバーで値がないことを削除完了と解釈しないでください。整理はサーバー起動、識別状態照会、実行準備時に通常10分、未完了の整理があれば30秒の間隔を置いて処理します。独立した期限タイマーではなく、進行中の実行は終了後に整理します。

| 経路・記録 | 現在の動作 |
|---|---|
| `GET /api/v1/evidence/{id}` | 実行記録がなければ `404 evidence_not_found` です。アプリは `face_safe` を省略するか `app` を指定して画面の規則に従います。`outbound` (旧別名 `identity`) は外部送信、`1`・`true`・`strict` は検出した顔・頭部をすべてぼかす規則です。計画を読めない・形式が不正な実行は、分類がオフでも常にすべてぼかします。 |
| `GET /api/v1/runs/{run}/objects/{object}/crop.jpg` | 同じモードを使います。必要な場合は境界の顔も含めて元フレーム全体をぼかしてから切り出します。クロップは一律拒否ではなく対応済みです。識別クロップは保存された実行時と現在の画面設定のうち、より多くぼかす方に従い、実行時設定が不明ならすべてぼかします。 |
| MCP の画像アドレス | 根拠の `uri`・`url` と、改善・履歴内の入れ子を含む `crop_uri`・`thumb_url` に `face_safe=outbound` を使います。解決時もクエリーを保持してください。この転送 URL で厳密な EvidenceRef のクエリーなし URI を置き換えないでください。外部送信設定によっては厳密保存と異なる画像が送られます。 |
| 期限切れ収集 | 24時間経過後は削除できなくても一覧・詳細・サムネイル・確認に出しません。詳細・アクセスは `404 collection_not_found` ですが、ファイルが残り整理が必要な場合があります。 |
| 整理の監査 | `retention_purged.unlisted` は不正な実行一覧項目を一覧から除いた**数**で、削除したフォルダー数ではありません。`retention_runs_adopted.runs` は再発見して一覧に追加した識別実行の数です。`retention_incomplete` は新しい残存データ・段階エラーを記録し、照会のたびに同じ事象を追加しません。 |

期限切れ結果フォルダーは実行アドレスでアクセスできない名前へ移動してから削除します。残ったフォルダーは次の整理対象として保持します。計画を読めない際の外部根拠アクセス制限は、実際に識別を行った証明でも、不明なデータを削除する許可でもありません。

### 追加モデルのライセンス確認と実行機器の予測

`model_library.license_notice.ack.forms` が広告するobject/list確認は、告知の `version`・`target`・実表示 `text` のUTF-8 SHA-256に結びます。同じキーの取得前後の告知は両方を一覧に含め、空白整理・HTML変換の後でハッシュしないでください。ネイティブも現在告知と再照合し、対応形式を持たない旧サーバーだけが真偽値を使います。

現行の第2段階サーバーは真偽値のライセンス確認を拒否します。同じリポジトリ/ファイルの新しいサーバー告知を古い検索カードより優先し、古い確認を破棄してください。同じキー・版・本文の対象なし告知は対象付き告知で置き換え、異なる取得前後の条件は両方残します。アプリはONNXに加え、実行可能な `safetensors` 候補の告知も表示・確認できます。現行サーバーはコピーレフト・不明ライセンスのsafetensors候補にも取得前の告知を付け、取得前に結び付いた確認を要求します。ONNXとは異なり、この経路では取得後のファイル内ライセンス文を追加検査しません。現行例は `capabilities.current`・`capabilities.current_en`・`identity.terms_current` で、旧例の名前は保持します。

Hugging Face ONNX の登録でネイティブのアプリブリッジへの入力が `file` を省略していても、検索カードの既定ファイルが分かる場合、アプリはその名前をサーバーへ明示して送信します。これはアプリの送信規則であり、サーバーAPIの `file` が必須になるわけではありません。既定ファイルが不明なら一覧の先頭を自動で選ばないでください。`onnx.more_files > 0` により検索一覧が一部だけの場合、一覧外の有効な現在の既定ファイルも表示します。その行のサイズには、検索カードの有限かつ0以上の `weights_mb` を使います。別のユーザー選択が保持されていない場合だけ既定ファイルを選択状態にします。

`400 file_required` の `details` は `files`（先頭の最大12件）、`more_files`（0以上の整数）、`default_file`（現在の既定ONNXファイルまたは `null`）を返します。一覧外の既定ファイルも表示しますが、そのサイズに検索カードの値を流用しないでください。この応答は空の一覧や既定ファイルなしも含めて検索カードより優先します。`files` だけを返す旧サーバーでも、一覧にない検索カードの既定ファイルを追加し直さないでください。後続のクラス・告知応答でも現在の一覧と既定ファイルを保持し、受理された新しい検索やサーバー・カードの文脈変更で初期化します。以前の選択が現在の表示候補にない場合、手動で再選択するまで登録を止めます。別ファイルの確認を再利用しないでください。ONNX以外の候補では、以前のONNX選択で現在のサーバー告知の表示を決めません。

`POST /api/v1/models/extra` の `card_id` 登録では、ネイティブが保存した候補の `format` が正確に `onnx` または `safetensors` の場合だけ `expected_format` を送信します。レンダラーからこのフィールドは受け付けず、既知の形式がない候補では省略します。サーバーは正確に `onnx` または `safetensors` を受け付け、互換性のため省略と `null` も許可します。それ以外はHubへ接続する前に `400 bad_request` で拒否します。サーバーファイル（`path`）の登録では無視します。形式のサポートを確認した後、形式が変わっていればファイル選択・利用条件・クラス・ダウンロードより前に `409 format_changed` で拒否します。形式を指定した場合の詳細は `{format, revision, expected_format}`、従来のONNXファイル名検査では `{format, revision}` です。旧サーバーは新フィールドを無視します。同じ形式での版変更は既存のファイル・告知の回復手順を維持します。非同期コマンドもこのエラーを記録し、同じコマンドIDの内容を変えると競合するため、アプリは明示的な要求ごとに新しいIDを使います。

`format_changed` ではアプリの言語による再検索案内と元のサーバーの文・コード・詳細を併記してください。旧サーバーでは別ファイルの告知を現在の登録条件に混ぜないでください。ONNX告知のファイルは選択したONNXファイルと一致し、safetensors告知の対象ファイルは `model.safetensors` である必要があります。safetensors候補にONNX専用の `file_required` または `labels_required` が返された場合も新しい検索を案内します。この旧サーバー向け検査では、異なる形式での登録がエラーなく成功する場合まで検出できません。その変更はサーバーの `expected_format` 検査で防ぎます。

ONNXの `execution` は `device: cuda|cpu|null`・`provider`・`basis: expected|unavailable` です。サーバーの実行プロバイダー一覧からの予測で、実際にモデルを実行した証拠ではありません。実機器は実行ノード統計の `device` で確認し、欠落・不正な情報からCPU/GPU使用を断定しないでください。サンプルサーバーは専用登録部・ONNX保管を使い、ローカル分析モデルと共有しません。

### 顔ぼかしの設定と画像転送

五つの分類の `true` は**ぼかしオン**で、顔の公開許可ではありません。四分類は既定でぼかし、識別実行の対象だけは人が確認できるよう既定で表示します。

| `identity.face_blur.categories` キー | 範囲 | 既定 | ぼかし解除に必要な同意 |
|---|---|---|---|
| `app_others` | アプリで見る識別実行画像の対象以外の人 | ぼかす | `face_unblur` (A-6) |
| `app_target` | アプリで見る識別実行画像の対象 | 表示 | 不要。`blur_target` と同じ設定です。 |
| `app_general` | アプリで見るその他の結果・クロップ、旧アラーム・録画解析・レビュー画像 | ぼかす | `face_unblur` (A-6) |
| `out_identity` | 外部ツールへ渡す識別実行画像・クロップ | ぼかす | `face_unblur_identity_out` (A-7) と提示された入力文 |
| `out_general` | その他の外部送信画像: MCP・クイック回答・外部ビジョン確認/改善・旧自動補正 | ぼかす | `face_unblur` (A-6) |

`GET /api/v1/identity` は各分類の `blur` (現在の効果)・`stored_blur` (保存した意思)・`pending`・`consented_version`・`default`・`consent_key`・`typed` と、別の `needs_reconsent`・`detector_ready` を返します。型と既知の分類名を検証し、旧サーバーの欠落から規則や同意を推測しないでください。保存した解除設定も規約改訂後は再同意まで実際にぼかします。識別機能の再同意とは分けて表示してください。

ネイティブ管理者トークン付き `POST /api/v1/identity/settings` には変更した `face_blur` 分類と `expected_settings_revision` だけを送ります。ぼかしオンは同意不要で、解除は表の同意が必要です。`blur_target` も送る場合は `face_blur.app_target` と一致させてください。不正・空の分類や真偽値以外は `400 bad_request` です。内部保存フィールド `face_unblur_*` の直接送信や、保留された解除設定の無断再送をしないでください。`409 consent_required` は `consent_key`・版・実際の文、A-7 は入力文も返します。MCP はこの管理設定を変更できません。

識別根拠は実行時の表示コピーが現在の画面規則を満たす場合だけ使い、満たさなければすべてぼかしたコピーを返します。画面のぼかし解除は後続の識別実行から適用されます。他の画像は照会時の設定に従います。`out_identity: false` は対象が見える場合のある画面規則画像の送信を意味しますが、実行時のより保護的な設定を回避しません。計画不明は常にすべてぼかします。

画像応答は `X-Efantas-Face-Blur: all|partial|none`、`X-Efantas-Face-Blur-Rule` (`app_identity`・`app_general`・`out_identity`・`out_general`・`strict`・`unknown_run`)、`Cache-Control: no-store` を使います。設定変更で同じ URL のバイトが変わるため、前の画像を再利用したり URL から現在の状態を推測しないでください。旧 `X-Efantas-Face-Safe: applied` は全ぼかし時だけです。安全な根拠保存には引き続き `face_safe=1` と上記の証明検証が必要で、画面プレビューのヘッダーは原画像の出力許可ではありません。`0`・`false`・空の値は画面モードで、原画像への迂回ではありません。`original` など未対応値は400です。

必要なぼかしを提供できないときは `409 face_safe_unavailable`、`details.reason: models_missing|anonymized_copy_missing|processing_failed`、`original_returned: false` を返します。具体的な理由を表示し、ぼかしなしのモードで再試行しないでください。旧画像経路では理由がトップレベルにあります。`detector_ready` が false なら、明示的ダウンロード同意付き `POST /api/v1/identity/models` に `{"consent":{"download":true},"only":"detector"}` を送り、約0.2 MB の MIT YuNet 検出モデルを取得する選択肢を示してください。識別モデルの導入や識別の有効化ではありません。

クイック回答の見積もり、外部確認/改善と手動確認の選択肢は `face_blur: {applied, note}` を返します。頭部属性が読めなくなる可能性の説明を承認前に表示してください。外部送信のぼかし規則は見積もり ID に含まれ、古い見積もりは再確認が必要です。ぼかすクイック回答は動画ファイルの代わりにフレームを送ります。外部確認/改善はクロップごとに規則を再確認し、エラーならそのクロップを送りません。ローカルビジョン確認は内部処理なのでぼかしません。旧自動補正は外部ぼかしオンならアラーム画像を送りません。旧アラーム・録画解析・レビュー画像も同じ画面・外部・厳密モードに従います。

ライブカメラ/画面プレビュー、旧ライブモニター、サーバー内部のモデル処理、参照顔・収集候補・元の入力はぼかしません。対象は検出した顔と利用可能な人の頭部ボックスで、完全な匿名化ではありません。解析サーバー上の他のプログラムは元入力や画面規則画像に直接アクセスできます。MCP の外部送信 URL は一般的なファイルアクセス境界ではありません。

## ローカル検査

```bash
python3 -m pip install -r tests/contracts/requirements.txt
python3 -B -m unittest discover -s tests/contracts -p 'test_*.py' -v
```

依存関係があればインストールを省略してください。モデル、サーバー、外部 API は呼び出しません。`$id` は `urn:efantas:contracts:v0:<kind>` です。ローカルファイルだけを登録し、未登録参照を拒否し、URN をダウンロード URL に変換しません。FormatChecker と `Draft202012Validator.check_schema` でブロックの `params_schema` を検査します。ローダーは [test_contracts.py](../../tests/contracts/test_contracts.py) です。ランタイムも同じ Schema を使い、Python 型を別規格にしないでください。

| Schema の検査 | 実行サービスの追加検査 |
|---|---|
| バージョン、必須/型/未知フィールド、負の個数、確率範囲 | 役割/条件/ノード/ポート ID の重複、参照の存在、集計/出力役割の意味 |
| 式の形、基本 k、不明理由、判読不可文字 | 循環/切断、必須/重複ポート、型互換、BlockSpec の版/params/モデル/実装 |
| ファイルハッシュ/ライブセッション、終了結果/エラー/時刻の形 | k/min_true と条件数、空フィルター、式の深さ/ノード/本文サイズ。式をコードとして実行しません。 |
| 相対根拠 API URI、ホスト/クエリ/迂回禁止 | オブジェクト/親/フレーム/トラックの入力/実行/セッション一致、別人の観測結合禁止 |
| 文書構造 | 正の範囲内 bbox、実時刻/解像度、URI/根拠/実行 ID、時系列、遷移、不変ハッシュ、重複コマンド、権限、機器/リソース、復旧制限 |
| 文書構造 | 登録入力/根拠のアクセス権。根拠は接続先サーバー API だけで解決し、機器のファイルパスとして開きません。 |

任意のグラフが Schema を通っても実行可能とは限りません。この検査は形式/合成例の整合性を確認します。HTTP エンベロープとコマンド要求 Schema はサービス契約です。TaskSpec に通信メタデータを加えて検証を迂回しないでください。RunRecord の `server_instance_id` は実行インスタンスに固定します。

参考: [JSON Schema 条件検証](https://json-schema.org/understanding-json-schema/reference/conditionals)、[ローカル参照 Registry](https://python-jsonschema.readthedocs.io/en/stable/referencing/)。
