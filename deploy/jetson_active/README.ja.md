[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 組み込みランタイム：NVIDIA Jetson

Jetson Orin Nano で **モデルベースの検索**と **Model A + Model B の安全パイプライン**を実行するスクリプトです。製品名は Efantas です。このディレクトリ名と TensorRT・GStreamer の実装はハードウェア固有で、すべての組み込み機器への対応を意味しません。

**最初に[プロジェクトのインストール案内](../../README.ja.md)をご確認ください。** 以下は準備済みのデバイス向けの詳細操作です。配置やモデル交換の前に、エンジンファイル、デバイスのパス、ランナーの状態を確認してください。コマンド例では元の韓国語リクエストをそのまま保持しています。

- [配置と検索の開始](#配置と検索の開始)
- [運用とモデル交換](#運用とモデル交換)
- [入力と実行オプション](#入力と実行オプション)
- [安全パイプラインとログチャット](#安全パイプラインとログチャット)
- [エンジンのビルドと問題解決](#エンジンのビルドと問題解決)

以下の性能値は元の案内での観察結果で、現在のすべてのモデル・デバイスの組み合わせを測定したものではありません。

## 配置と検索の開始

コピーとコンパイルのコマンドは **PC** で、推論コマンドはデバイスの `~/projects/Efantas/jetson_alpha/` ディレクトリで実行してください。

```bash
bash deploy/pc_tools/provision_jetson.sh --host <user>@<jetson-ip>
```

プロビジョニングスクリプトは、ランナーのコード、言語ファイル（`lang/`）、セルフテストの入力（`fixtures/ko/`）、`ops/`、`requirements_jetson.txt`、この README、`verify_engine --smoke` 用の参照写真を送り、デバイスで `ops/install_jetson.sh`（準備点検、作業フォルダー、ウォッチドッグ登録）を実行し、デバイスの言語を `lang/device-language` に書きます（このPCのサーバーの言語、または `--language ko|en`）。再実行しても安全です。手でコピーする場合は、少なくとも次の一式を送ってください。

```bash
ssh <user>@<jetson-ip> 'mkdir -p ~/projects/Efantas/jetson_alpha/{lang,fixtures/ko,ops}'
scp deploy/jetson_active/*.py deploy/jetson_active/*.sh deploy/jetson_active/requirements_jetson.txt <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/"
scp deploy/jetson_active/lang/*.json <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/lang/"
scp deploy/jetson_active/fixtures/ko/*.json <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/fixtures/ko/"
scp deploy/jetson_active/ops/* <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/ops/"
ssh <user>@<jetson-ip> 'echo en > ~/projects/Efantas/jetson_alpha/lang/device-language'   # ko または en
```

ランナーは、画面に出すすべての文と sLLM に送るプロンプトを `lang/` から読みます。このフォルダーがないと、足りないファイル名を示すエラーで停止します。ランナーは `lang/device-language` に書かれた言語（`ko` または `en`。ファイルがなければ韓国語）で話し、サーバーはランナーを起動するたびにこのファイルを書き直します。

共通モジュールの `config.py`、`termui.py`、`latency.py`、`clip_matcher.py` も必ず一緒にコピーしてください。以下のファイル構成は従来の配置構成を説明します。

```bash
python deploy/pc_tools/make_query.py --spec scenarios/urban_street/queries/scenario1.json \
    --out query_scenario1_b32.npz
python3 search_inference.py --query query_scenario1_b32.npz --clip clip_b32_img_fp16.engine \
    --source 0 --no-display --verbose
```

PC のコマンドは仕様 JSON を CLIP のテキスト埋め込みへコンパイルします。`query_scenario1_b32.npz` を `scp` でデバイスへ転送してください。`clip_b32_img.onnx` は `convert_trt_python.py` で一度ビルドしてください。記録上の所要時間は約 **100 秒**です。`--clip` を省略すると、モデル交換処理が管理する `deploy_manifest.json` の `attribute_matcher.engine` を使います。

コンパイル → 転送 → 遠隔実行 → イベント → 最終報告 → フィードバックをつなぐには、PC でオーケストレーターを実行してください。

```bash
python deploy/pc_tools/orchestrator.py "노란 머리, 빨간 상의 남성" --source 0
```

自然言語の LLM 仕様と埋め込みを送り、検索を開始します。HTTP の一致イベントを受け取り、上位のレポート（`gpt-5.5` またはローカル）を生成します。Enter で続行し、文章を入力するとクエリを変更して再配置し、`q` で終了します。PC アドレスは `tailscale ip -4` で検出し、`--pc-ip` で指定できます。根拠のサムネイルは `~/efantas_events/` に保存します。

クエリには `edge` ブロック（Channel #1）も含まれます。`scene` は要求された現場で、省略時は「カメラの現場」です。`report_style` はリクエストごとの sLLM 指示です。倉庫設定の `config.SCENE_INFO.location` の代わりに、これらから報告場所とシステムプロンプトを構成します。「報告を短くする」などのフィードバックは検出属性ではなく `report_style` を変更します。

<details>
<summary>ファイル構成</summary>

| ファイル | 役割 |
|---|---|
| `config.py` | パス、閾値、LLM、ポートの集中設定 |
| `termui.py` | 端末の色、ゲージ、警報ボックス |
| `latency.py` | `FpsMeter`、`LatencyTracker` の計測 |
| `rtdetr_detector.py` | TensorRT エンジンの読み込みと推論 |
| `clip_matcher.py` | 汎用 CLIP ゼロショット属性レイヤー（TensorRT） |
| `gstreamer_inference.py` | 安全インスタンス：カメラ → 検出 → 警報 |
| `search_inference.py` | 検索インスタンス：カメラ → 対象検出 → CLIP 属性 → 報告 |
| `llm_alert.py` | ローカル sLLM の報告と JSONL 記録（`kind=alert\|activity\|search`） |
| `safety_chat.py` | 外部・ローカルのバックエンドを選択するログベースの質問 |
| `start_llm_server.sh` | `llama-server` の起動 |
| `convert_trt_python.py` | ONNX を TensorRT エンジンへ変換 |
| `verify_engine.py` | SSH デプロイ検査：参照埋め込みのコサイン同等性と遅延 |
| `device_agent.py` | 2 秒ごとに tegrastats の RAM・CPU・GPU・温度・電力と sLLM・ランナー状態を POST します |
| `deploy_manifest.json` | 配置時に生成する状態：有効なレイヤー、エンジンファイル、モデル ID |
| `step2_convert_trt.sh` | TensorRT 変換の実行スクリプト |
| `requirements_jetson.txt` | この組み込みランタイムの依存関係 |

</details>

## 運用とモデル交換

運用 Web UI は `http://127.0.0.1:8790` で同じ処理の流れを提供します。

```bash
python deploy/ops_web/server.py --source 0
```

| ページ | 用途 |
|---|---|
| `/` | 検索、デバイス、チェーン、日次統計、ライブ画面、ジョブ、最近のイベントを表示します。`/api/home` から取得します |
| `/search` | リクエスト、コンパイル結果、配置状況、サムネイルと報告、フィードバックによる再配置、停止を提供します |
| `/monitor` | ライブ映像とデバイス状態を表示します |
| `/logs` | イベント、同期済みのエッジ sLLM 報告、LLM・CV の判断、チャット履歴を表示します |
| `/device` | レイヤーとデバイスを制御します |
| `/offline` | 録画動画を分析します |
| `/review` | 収集セッションにラベルを付けます |

エッジは `http://<PC Tailscale IP>:8790/event` にイベントを POST し、Web サーバーは `~/efantas_events/ops/` に保存します。`/logs` では保存先ごとに記録を絞り込み、選択した記録について LLM に質問できます（`~/efantas_events/logs/*.jsonl`、`pc_tools/oplog.py`）。共通の閾値、クールダウン、ポート、パスは `config.py` で管理してください。

### モデル交換

以下のコマンドは実際の配置済みモデルを交換します。先に対象デバイスとランナーの状態を確認してください。

```bash
python deploy/pc_tools/fetch_deploy.py "속성 매처를 더 정확한 모델로 바꿔줘"
python deploy/pc_tools/fetch_deploy.py --pick openai/clip-vit-base-patch32
python deploy/pc_tools/fetch_deploy.py --layer detector "차량도 잡는 감지기로"
python deploy/pc_tools/fetch_deploy.py --layer verifier --pick openai/clip-vit-large-patch14
python deploy/pc_tools/fetch_deploy.py --remove-layer verifier
python deploy/pc_tools/fetch_deploy.py --layer detector --card local_training:rtdetr_warehouse_4cls
python deploy/pc_tools/model_registry.py list
```

最初のコマンドは 3 段階のライセンスフィルターのうち `production` だけで HF を検索し、LLM で選択します。ゲートを通した後、ONNX と参照埋め込みの出力、`scp` 転送、デバイス上の TensorRT fp16 ビルド、コサイン同等性と遅延の検査、カードとマニフェストの更新を行います。以降のコマンドは CLIP の指定・ロールバック、検出レイヤー #1 の HF COCO RT-DETR 交換、検証レイヤー #3 の追加、エンジンを残したレイヤー削除、スモーク検証付きローカル学習カードの配置、評価・ライセンスの一覧表示を行います。`--show` でチェーンを確認できます。

ローカルで生成する `pc_tools/registry/deployments/jetson-orin-nano.json` とデバイスの `deploy_manifest.json` が、テキスト埋め込みモデルと推論エンジンを一緒に決めます。これらはインストール環境の状態で、公開版に同梱する個人デバイス記録ではありません。実行中のランナーは次の配置や新しいクエリで交換を反映します。

`detector` レイヤーがある場合、そのエンジン、クラス、`targets`（例：person → `[person]`、vehicle → `[car,truck,bus,…]`）からクエリの `target_type` に合うトリガークラスを選びます。N 段の `chain` はマニフェスト順に実行します（`type: detect|attribute`、`when: always|matched|not_matched`）。最初の属性レイヤーが主マッチャーで、以降は条件付きです。クエリ NPZ は全属性モデルの埋め込みを含みます。`combine.groups_from_layer` があれば指定グループだけを上書きし、なければすべてを上書きします。元の定量根拠は、公開版に含まれない 2026-09-05 の内部属性精度レポートです。

## 入力と実行オプション

<details>
<summary>入力・追跡・レイヤー・収集の詳細を表示</summary>

### 入力、バッチ、録画動画

| オプションまたは契約 | 動作 |
|---|---|
| `--source "0,testvids/cars.mp4" --camera-id "cam1,cam2" --loop` | 1 プロセスがエンジンを共有し、チャネルを順番に処理します。Web のソース欄にも `0, testvids/cars.mp4` を入力できます。イベント、モニター、ログには `[cam]` タグを付けます |
| `--no-sync` | ファイル入力を既定の実時間再生ではなく最大速度で処理します |
| `convert_trt_python --max-batch` | CLIP の動的バッチはマッチャー 1～16、検証器 1～6 です。フレーム内の新しい対象クロップを一括で符号化します。変換契約が変わった場合は `fetch_deploy --rebuild` を実行してください |
| 複合クエリ | 「白い上着の男性が白い SUV に乗る」は `target_type=compound`、`relation`（`inside/near/enter/exit`）、`person.*`・`vehicle.*` 属性へコンパイルします。ランナーがトラック間の関係を判定し、ペア単位で報告します |
| OWLv2 レイヤー | マニフェストの `family: owlvit` は `owl_matcher.OwlMatcher` でクロップとラベル埋め込みを使います。記録上の **146ms/クロップ**を考慮し、`when=matched`、`target_types=person` を使います |
| `--offline OUT_DIR` | バックプレッシャーでフレームを破棄せず最大速度で処理します。動画の `pts` 時刻を使い、`--offline-stride N` の既定値は 2 です。`OUT_DIR/matches.jsonl` とサムネイルを記録し、最後に `summary.json` を出力します。`--wake-url` があれば `offline_done` を 1 回送信します。`/offline` が利用します |
| RTSP | `rtsp://HOST:8554/PATH` は `nvv4l2decoder` を使います。**9/4** の PC mediamtx 送出による実機確認は **13～15 FPS** でした。パケット損失がある場合は `build_gst_pipeline` の `rtspsrc` に `protocols=tcp` を使ってください |
| uint8 エンジン（**9/5、9/6**） | HF RT-DETR は `…_u8_fp16.engine`、`preprocess: rtdetr_hf_u8`、CLIP も `…_u8_fp16.engine` です。入力は uint8 NHWC RGB で、正規化はグラフ内で行います。ランナーは型を確認してリサイズし、従来の float エンジンにも対応します。`EFANTAS_CLIP_INTERP=cubic\|linear\|area` の既定値は cubic です |

### 追跡と報告の制御

| オプション | 意味 |
|---|---|
| `--max-persons` | フレーム当たりの **新規** 判定数の上限です。CLI の既定値は 3、運用 Web は 5 です |
| `--min-person-h` | 判定する最小の高さで、既定値は 80px です |
| `--no-track` | 既定の IoU 追跡と判定キャッシュを無効にします |
| `--rejudge-every 30`、`--track-ttl 15` | 同じトラックは 30 フレームごとに再判定します。キャッシュのラベルは `#トラックID` の細い枠で表示し、トラック当たり 1 回報告します |
| `--report-cooldown` | 秒単位です。CLI の既定値は 20、運用 Web は 15 です |
| `--wake-url` | 一致イベントの POST 先です（Channel #2）。検索報告は `~/safety_alerts.jsonl` にも `kind=search` で追記します |
| `--report-policy JSON` | **9/9** に導入したペア報告の優先順位です。クールダウン内の一致ペアを並べ、最初のペアを報告します。キーは `state_margin`、`recent_match`、`size`、`track_age`、`object_class_order`、`proximity` です。`object_class_order` は相手のクラス順です。`compile_query` の仕様 `report_policy` を優先し、なければ `state_margin > recent_match > size > track_age` を使います。`POST /api/search/policy` または MCP `set_report_policy` で変更できます。`session.json.params.report_policy` に保存し、`trace_replay` で同じ順序を再現します |
| `--riding-aux auto\|on\|off` | 補助グループ `riding` です。クエリ NPZ の `aux_groups.riding` と `aux_riding_emb` があれば、人物トラックの文脈クロップ `c0.5_0.8` → CLIP `p(riding)` → 幾何優先の結合で `near` からライダーを除外します。`off` は幾何だけの動作へ戻します。承認済みの候補だけを `pc_tools/attach_aux.py --npz … --candidate candidate_clip.json --push HOST` で接続してください |

### レイヤー、音声、自動運用

- **レイヤー切替：** `enabled:false` はエンジンを保持してスキップします。`target_types` がクエリと合わなければ無効にし、`base:true` の検出器は常に動きます。PC の `fetch_deploy --enable/--disable/--set-base/--target-types` または `/device` で変更してください。
- **結合：** `combine_policy.py` の `combine.policy` は `replace`（全上書き、既定）、`groups`（`groups_from_layer` だけ、記録時点の設定）、`avg`（グループ確率の加重平均、`weight` は新レイヤーの比率）、`vote`（3 レイヤー以上の多数決）に対応します。`fetch_deploy.py --set-combine verifier avg --weight 0.5` は PC とデバイスのマニフェストを更新し、ランナーの再起動時に反映します。
- **音声：** `--tts` は Piper `~/projects/Efantas/sLLM/tts/ko_KR-kss-medium.onnx` で sLLM 報告を読み上げます。`--tts-device`、`--tts-min-severity` も確認してください。音声ファイルは含まれていません。この kss 音声は CC BY-NC-SA（非商用のみ）のライセンスのため、それ以外の用途ではライセンスが合う Piper 音声を同じパスに置いてください。適応型の省電力オプションは `--idle-fps 2 --boost-s 10` です。
- **自動起動：** `ops/install_cron.sh` を 1 回実行してください。毎分 `ops/efantas_watchdog.sh` が sLLM、デバイスエージェント、最後の検索を再起動します。Web・CLI の開始は `autostart.json` を記録し、停止は削除します。監視スクリプトは `safety_alerts.jsonl` を日付別にローテーションします。記録上、`--max-fps 5` の電力変化は **13.8→7.5W** でした。
- **収集、既定 OFF：** `--collect DIR [--collect-segment NAME] [--collect-no-mask] [--collect-no-emb] [--collect-keyframe-s 3] [--collect-min-track-frames 0]` は `DIR/sessions/<id>/` に trace、クロップ、埋め込み、キーフレーム、セッションを記録します。`pc_tools/collect_pull.py --latest --split …` で回収し、`collect_check.py` で検査し、`trace_replay.py` で再生してください。セッションを正常に閉じるにはランナーへ SIGINT を送ってください。従来の詳細な収集レポートは **2026-09-06** の内部文書で、公開版からは除外します。

</details>

## ライブモニターの転送

`--monitor-url` は注釈付き JPEG を keep-alive リクエストの本文として POST し、指標は `X-Efantas-Stats` に含めます。Web は `/api/monitor/stream.mjpg` で MJPEG を提供します。記録時の設定は原寸幅 **1280px**、品質 **q88**、推論フレームごとの送信です。パイプライン **8 FPS**、受信 **8 FPS**、約 **130KB/フレーム**（約 **1 MB/s**、リンク **10 MB/s**）、遅延 **0.05 秒**でした。`--monitor-width`、`--monitor-quality`、`--monitor-fps` で調整してください。最後の項目は上限で、0 は全フレームです。

自動起動する `device_agent.py` は RAM、CPU、GPU、温度、VDD_IN 電力、sLLM、ランナー状態を **2 秒**ごとに送ります。UI はゲージと FPS・GPU・電力の **10 分間**の推移を表示します。ファイルが終端に達するとモニター状態は `ended` になります。

## 安全パイプラインとログチャット

<details>
<summary>安全コマンドとログチャットの詳細を表示</summary>

独立した安全経路は `rtdetr_warehouse_model_A_fp16.engine`（**Model A、7 クラスの Person 検出器**）と `rtdetr_warehouse_fp16.engine`（**Model B、4 クラスの安全検出器**）を使います。`config.py` はスクリプトを基準にエンジンのパスを解決するため、現実装は作業ディレクトリに依存しません。

### 1. 必要に応じた報告 LLM の起動

警報の文章を生成しなくても検出と記録は続行します。報告が必要な場合にローカルサーバーを起動してください。

```bash
setsid bash start_llm_server.sh > /tmp/llm_server.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:8080/health
```

最初のモデル読み込みには **30 秒～1 分**かかります。報告を利用する前に `/health` を確認してください。

### 2. 推論の実行

以下は順に、USB カメラ 0 の画面なし実行、毎秒の検出・遅延表示、実測 FPS に合わせた動画保存、デモ用の低い危険閾値と短い活動間隔、RTSP 入力の例です。

```bash
python3 gstreamer_inference.py --source 0 --no-display
python3 gstreamer_inference.py --source 0 --no-display --verbose
python3 gstreamer_inference.py --source 0 --no-display --save /tmp/output.mp4
python3 gstreamer_inference.py --source 0 --no-display --verbose \
    --conf-b 0.12 --activity-interval 30
python3 gstreamer_inference.py --source rtsp://<IP>:<PORT>/stream --no-display
```

| フラグ | 意味 |
|---|---|
| `--conf-a` | Model A Person の閾値です。既定値は 0.5 です |
| `--conf-b` | Model B Unsafe の閾値です。既定値は 0.6 で、従来のデモ推奨値は 0.12 です |
| `--activity-interval` | 活動記録の間隔を秒で指定します。既定値は 60、0 で無効です |

各フレームで Model A が人を探します。検出すると緑色の `Worker` ボックスを表示し、Model B を有効にします。`Unsafe_Action` または `Unsafe_Condition` では、スナップショットとバックグラウンドの sLLM 警報を生成し、クールダウンは **15 秒**です。それ以外の検出では LLM を呼ばず、**60 秒**ごとに活動を記録します。人がいなければ Model B をスキップします。

| 出力 | 内容 |
|---|---|
| `~/safety_alerts.jsonl` | 遅延とスナップショットを含む `kind=alert`・`kind=activity` の記録 |
| `~/safety_snapshots/` | 警報時のバウンディングボックスの根拠：`alert_YYYYMMDD_HHMMSS.jpg` |
| `~/latency_report.txt` | セッション終了時の p50・p95 遅延要約を追記します |

```bash
tail -f ~/safety_alerts.jsonl | jq '.llm.alert_text'
```

### 3. 必要に応じたログチャット

推論中に **別の端末**を開いてください。以下は既定の最新 **30 件**、最新 **50 件**、直近 **60 分**、単発の質問、発熱を減らすための終了時の `llama-server` 停止、ローカル専用の実行例です。

```bash
python3 safety_chat.py
python3 safety_chat.py --recent 50
python3 safety_chat.py --minutes 60
python3 safety_chat.py --once "특이사항 있어?"
python3 safety_chat.py --stop-llm
python3 safety_chat.py --local-only
```

質問ごとにログを読み直し、推論が直前に書いたイベントも反映します。`/recent [N]` は LLM を使わず原文を即時表示し、既定値は **10** です。ログへの質問にはログの根拠を使い、一般的な安全・対処の質問には一般的な案内を使います。正確な記録の確認には `/recent` を使ってください。ローカル sLLM の応答は遅い、または長い場合があります。

### 外部・ローカルのバックエンド

`.env` に外部 API キーがあり接続できる場合は外部 API を優先し、それ以外はローカル `llama-server` を使います。セッション中に外部 API が失敗するとローカルへ切り替え、**以降の質問もローカルを維持します。** 接続できない API を毎回再試行しません。

`LLM_API_KEY` は別名 `OPENAI_API_KEY`、`OPENAPI_KEY`、`OPENAI_KEY` に対応します。`LLM_API_URL` の既定値は OpenAI です。`LLM_API_MODEL` でモデルを選びます。以前の文書には `gpt-4o-mini` とありましたが、現在の共通 `config.py` は `DEFAULT_EXT_MODEL = "gpt-6-luna"` を記録しています。gpt-5.x の推論リクエストにも対応します。以前の既定値を必須条件とせず、現在の設定を確認してください。

環境ファイルの探索順は、スクリプトのディレクトリ → プロジェクトのルート → `~/projects/Efantas/[jetson_alpha/]` → `~/.env` です。起動時に外部モデルまたはローカル sLLM のバックエンドを表示します。韓国語の端末表示は `[백엔드] 외부 API (모델명)`、`[백엔드] 로컬 sLLM` です。

</details>

## エンジンのビルドと問題解決

ONNX ファイルをデバイスへ転送してから、エンジンをビルドしてください。

```bash
python3 convert_trt_python.py \
    --onnx rtdetr_warehouse.onnx \
    --output rtdetr_warehouse_fp16.engine
```

記録上のビルド時間は約 **10～20 分**です。`convert_trt_python` は起動時に sLLM の GGUF マッピングを含むページキャッシュを解放します。解放しないと ViT-L の定数領域（**1.2GB**）の確保に失敗する場合があります。

| 症状 | 原因または記録された対処 |
|---|---|
| `_ARRAY_API not found` | NumPy 2.x の問題です。`pip install "numpy<2"` を使ってください |
| エンジン逆シリアル化の OOM / `NvMap error 12` | ページキャッシュが満杯だと、メモリーに余裕が見えても大型 ViT-L エンジンを読み込めない場合があります。起動時に sudo なしで `rtdetr_detector.evict_page_cache` を呼び出して再試行します。失敗が続く場合は `fuser -k 8080/tcp` で sLLM を止めて再試行してください。このコマンドは該当ポートの利用プロセスを終了します |
| `llama-server` のメモリー使用 | `start_llm_server.sh` の `N_PARALLEL=1`、`CTX_SIZE=1536` を維持してください。必要ならポートの利用者を確認後、`fuser -k 8080/tcp` で停止してください |
| カメラの青いランプが点灯しない | GStreamer の caps の不一致です。記録時の設定は MJPG（`image/jpeg`）です |
| `pkill -f llama-server` 後に SSH が切断する | コマンドが自分の遠隔コマンドラインに一致します。従来の運用上の回避策は `fuser -k 8080/tcp` です。先にそのポートが意図した sLLM のものであることを確認してください |

保持した測定値や従来の安全例を、現在の配置モデルに対する新しい検証と解釈しないでください。実行前に現在のマニフェストとデバイスの能力を確認してください。
