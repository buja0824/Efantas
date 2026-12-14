[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# Embedded runtime: NVIDIA Jetson

Runtime scripts for **model-based search** and the **Model A + Model B safety pipeline** on Jetson Orin Nano. The product is Efantas; this directory name and TensorRT/GStreamer implementation remain hardware-specific. It does not claim compatibility with every embedded device.

**Start with the [project installation guide](../../README.md).** The commands below are advanced operations for an already prepared device. Check engine files, device paths, and runner state before deployment or replacement. Existing Korean request strings are retained verbatim in command examples.

- [Deploy and start search](#deploy-and-start-search)
- [Operations and model replacement](#operations-and-model-replacement)
- [Input and runtime options](#input-and-runtime-options)
- [Safety pipeline and log chat](#safety-pipeline-and-log-chat)
- [Build and troubleshoot](#build-and-troubleshoot)

Performance numbers below are observations from the original guide, not a benchmark of every current model/device combination.

## Deploy and start search

Run the copy/compile commands on the **PC**, then run the inference command inside the device's `~/projects/Efantas/jetson_alpha/` directory.

```bash
bash deploy/pc_tools/provision_jetson.sh --host <user>@<jetson-ip>
```

The provisioning script sends the runner code, its language files (`lang/`), the self-test inputs (`fixtures/ko/`), `ops/`, `requirements_jetson.txt`, this README and the reference photo for `verify_engine --smoke`, then runs `ops/install_jetson.sh` on the device (readiness check, working folders, watchdog registration) and writes the device language to `lang/device-language` (this PC's server language, or `--language ko|en`); it is safe to run again. To copy by hand, send at least this set:

```bash
ssh <user>@<jetson-ip> 'mkdir -p ~/projects/Efantas/jetson_alpha/{lang,fixtures/ko,ops}'
scp deploy/jetson_active/*.py deploy/jetson_active/*.sh deploy/jetson_active/requirements_jetson.txt <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/"
scp deploy/jetson_active/lang/*.json <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/lang/"
scp deploy/jetson_active/fixtures/ko/*.json <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/fixtures/ko/"
scp deploy/jetson_active/ops/* <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/ops/"
ssh <user>@<jetson-ip> 'echo en > ~/projects/Efantas/jetson_alpha/lang/device-language'   # ko or en
```

The runner reads every sentence it prints, and the prompts it sends to the sLLM, from `lang/`; without that folder it stops with an error that names the missing file. It speaks the language named in `lang/device-language` (`ko` or `en`; Korean when the file is missing), and the server writes that file again each time it starts the runner.

Copy shared `config.py`, `termui.py`, `latency.py`, and `clip_matcher.py` along with the runtime; they are required modules. The file map below describes the original deployed set.

```bash
python deploy/pc_tools/make_query.py --spec scenarios/urban_street/queries/scenario1.json \
    --out query_scenario1_b32.npz
python3 search_inference.py --query query_scenario1_b32.npz --clip clip_b32_img_fp16.engine \
    --source 0 --no-display --verbose
```

The PC command compiles a specification JSON into CLIP text embeddings. Transfer `query_scenario1_b32.npz` to the device with `scp`. Build `clip_b32_img.onnx` once with `convert_trt_python.py` (recorded duration: about **100 seconds**). Omitting `--clip` uses `attribute_matcher.engine` from `deploy_manifest.json`, maintained by model replacement.

For the full compile → transfer → remote execution → event → final report → feedback loop, run the orchestrator on the PC:

```bash
python deploy/pc_tools/orchestrator.py "노란 머리, 빨간 상의 남성" --source 0
```

It sends the natural-language LLM specification and embeddings, starts search, receives HTTP match events, and creates an upper-level report (`gpt-5.5` or local). Press Enter to continue, enter a sentence to modify/redeploy the query, or enter `q` to exit. The PC address is detected with `tailscale ip -4`; override it with `--pc-ip`. Evidence thumbnails are stored in `~/efantas_events/`.

The query also carries an `edge` block (Channel #1): `scene` is the requested location, or “camera site” when omitted; `report_style` is the request-specific sLLM instruction. These build the report location/system prompt instead of the warehouse value `config.SCENE_INFO.location`. Feedback such as “make the report shorter” changes `report_style`, not detection attributes.

<details>
<summary>File map</summary>

| File | Role |
|---|---|
| `config.py` | Central paths, thresholds, LLM settings, and ports |
| `termui.py` | Terminal colors, gauges, and alert boxes |
| `latency.py` | `FpsMeter`, `LatencyTracker` measurements |
| `rtdetr_detector.py` | TensorRT engine loading and inference |
| `clip_matcher.py` | General CLIP zero-shot attribute layer (TensorRT) |
| `gstreamer_inference.py` | Safety instance: camera → detection → alerts |
| `search_inference.py` | Search instance: camera → target detection → CLIP attributes → reports |
| `llm_alert.py` | Local sLLM reporting and JSONL (`kind=alert\|activity\|search`) |
| `safety_chat.py` | Log-grounded questions with external/local backend selection |
| `start_llm_server.sh` | Start `llama-server` |
| `convert_trt_python.py` | Convert ONNX to a TensorRT engine |
| `verify_engine.py` | SSH deployment check: reference-embedding cosine equivalence and latency |
| `device_agent.py` | POST tegrastats RAM/CPU/GPU/temperature/power and sLLM/runner state every 2 seconds |
| `deploy_manifest.json` | Generated deployment state: active layers, engine files, and model IDs |
| `step2_convert_trt.sh` | TensorRT conversion wrapper |
| `requirements_jetson.txt` | Dependencies for this embedded runtime |

</details>

## Operations and model replacement

The operations web UI runs the same loop at `http://127.0.0.1:8790`:

```bash
python deploy/ops_web/server.py --source 0
```

| Page | Purpose |
|---|---|
| `/` | Home dashboard: search, device, chain, daily statistics, live view, jobs, recent events; data from `/api/home` |
| `/search` | Request, compile result, deployment progress, thumbnails/reports, feedback/redeploy, stop |
| `/monitor` | Live images and device state |
| `/logs` | Events, synchronized edge sLLM reports, LLM/CV decisions, and chat history |
| `/device` | Layer and device control |
| `/offline` | Recorded-video analysis |
| `/review` | Label collected sessions |

The edge POSTs events to `http://<PC Tailscale IP>:8790/event`; the web server retains them in `~/efantas_events/ops/`. `/logs` filters stores and lets you ask an LLM about selected records (`~/efantas_events/logs/*.jsonl`, `pc_tools/oplog.py`). Use `config.py` for shared thresholds, cooldowns, ports, and paths.

### Model replacement

The following commands replace real deployed models. Confirm the target device and runner state first.

```bash
python deploy/pc_tools/fetch_deploy.py "속성 매처를 더 정확한 모델로 바꿔줘"
python deploy/pc_tools/fetch_deploy.py --pick openai/clip-vit-base-patch32
python deploy/pc_tools/fetch_deploy.py --layer detector "차량도 잡는 감지기로"
python deploy/pc_tools/fetch_deploy.py --layer verifier --pick openai/clip-vit-large-patch14
python deploy/pc_tools/fetch_deploy.py --remove-layer verifier
python deploy/pc_tools/fetch_deploy.py --layer detector --card local_training:rtdetr_warehouse_4cls
python deploy/pc_tools/model_registry.py list
```

The first command searches HF with a three-level license filter (`production` only), asks the LLM to select, applies gates, exports ONNX plus reference embeddings, transfers with `scp`, builds TensorRT fp16 on the device, checks cosine equivalence/latency, and updates cards/manifests. The remaining commands select/roll back a CLIP model, replace detector layer #1 with an HF COCO RT-DETR, add verifier layer #3, remove a layer while retaining its engine, deploy a local-training card with smoke verification, and list ratings/licenses. `--show` displays the chain.

The locally generated `pc_tools/registry/deployments/jetson-orin-nano.json` and device `deploy_manifest.json` determine both text-embedding models and inference engines. They are installation state, not bundled public device records. A running runner adopts replacements on the next deployment/new query.

With a `detector` layer, its engine, classes, and `targets` (for example, person → `[person]`, vehicle → `[car,truck,bus,…]`) choose trigger classes from the query's `target_type`. The N-layer `chain` runs in manifest order (`type: detect|attribute`, `when: always|matched|not_matched`). The first attribute layer is the main matcher; subsequent layers are conditional. Query NPZ files contain embeddings for every attribute model. `combine.groups_from_layer` replaces only named groups and retains the rest; without it, all groups are replaced. The original quantitative reference was an internal 2026-09-05 attribute-accuracy report, not included in the public export.

## Input and runtime options

<details>
<summary>Show input, tracking, layer, and collection details</summary>

### Inputs, batching, and recorded video

| Option or contract | Behavior |
|---|---|
| `--source "0,testvids/cars.mp4" --camera-id "cam1,cam2" --loop` | One process visits channels round-robin, sharing engines. The web source field also accepts `0, testvids/cars.mp4`; events, monitor, and logs use `[cam]` tags |
| `--no-sync` | Run file inputs at maximum speed instead of the default real-time playback |
| `convert_trt_python --max-batch` | Dynamic CLIP batches: matcher 1–16, verifier 1–6. Encode all new target crops in a frame together; rerun `fetch_deploy --rebuild` if the export contract changes |
| Compound query | “A man in a white top enters a white SUV” compiles to `target_type=compound`, `relation` (`inside/near/enter/exit`), and `person.*`/`vehicle.*` attributes. The runner judges track relations and reports pairs |
| OWLv2 layer | Manifest `family: owlvit` uses `owl_matcher.OwlMatcher` with crops and label embeddings. Recorded **146ms/crop** motivates `when=matched`, `target_types=person` |
| `--offline OUT_DIR` | Maximum speed, no frame discard through backpressure, video `pts` time; `--offline-stride N` defaults to 2. Write `OUT_DIR/matches.jsonl` and thumbnails, then `summary.json`; with `--wake-url`, send one `offline_done`. Used by `/offline` |
| RTSP | `rtsp://HOST:8554/PATH` uses `nvv4l2decoder`. Hardware check on **9/4** with PC mediamtx: **13–15 FPS**. If packets are lost, use `protocols=tcp` on `rtspsrc` in `build_gst_pipeline` |
| uint8 engines (**9/5, 9/6**) | HF RT-DETR `…_u8_fp16.engine`, `preprocess: rtdetr_hf_u8`; CLIP `…_u8_fp16.engine`. Input is uint8 NHWC RGB, with graph-side normalization. The runner inspects dtype and resizes; legacy float engines still work. `EFANTAS_CLIP_INTERP=cubic\|linear\|area`, default cubic |

### Tracking and report controls

| Option | Meaning |
|---|---|
| `--max-persons` | Maximum **new** judgments per frame: CLI default 3, operations web 5 |
| `--min-person-h` | Minimum judgment height: default 80px |
| `--no-track` | Disable default IoU tracking/judgment caching |
| `--rejudge-every 30`, `--track-ttl 15` | Rejudge the same track every 30 frames; cached labels use thin boxes with `#trackID`; one report per track |
| `--report-cooldown` | Seconds: CLI default 20, operations web 15 |
| `--wake-url` | Match-event POST target (Channel #2); search reports also append to `~/safety_alerts.jsonl` as `kind=search` |
| `--report-policy JSON` | Pair-report priority, introduced **9/9**. Within the cooldown, sort matching pairs and report the first. Keys: `state_margin`, `recent_match`, `size`, `track_age`, `object_class_order`, `proximity`. `object_class_order` orders partner classes. Use specification `report_policy` from `compile_query`, otherwise `state_margin > recent_match > size > track_age`. Update via `POST /api/search/policy` or MCP `set_report_policy`. Stored in `session.json.params.report_policy` for equivalent `trace_replay` ordering |
| `--riding-aux auto\|on\|off` | Auxiliary group `riding`: query NPZ `aux_groups.riding` plus `aux_riding_emb` enables person-track context crop `c0.5_0.8` → CLIP `p(riding)` → geometry-first combination, excluding riders from `near`. `off` restores geometry-only behavior. Attach approved candidates with `pc_tools/attach_aux.py --npz … --candidate candidate_clip.json --push HOST` |

### Layers, reporting, and unattended operation

- **Layer switches:** skip `enabled:false` while retaining engines; disable layers when `target_types` does not match the query; a `base:true` detector always runs. Change with PC `fetch_deploy --enable/--disable/--set-base/--target-types` or `/device`.
- **Combination:** `combine_policy.py` supports `combine.policy` `replace` (replace everything, default), `groups` (only `groups_from_layer`, current recorded setup), `avg` (weighted group probabilities, `weight` is the new layer share), and `vote` (majority, 3 or more layers). `fetch_deploy.py --set-combine verifier avg --weight 0.5` updates PC/device manifests and applies on runner restart.
- **Speech:** `--tts` uses Piper `~/projects/Efantas/sLLM/tts/ko_KR-kss-medium.onnx` to speak sLLM reports; also see `--tts-device`, `--tts-min-severity`. The voice file is not included: that kss voice is licensed CC BY-NC-SA (non-commercial use only), so for any other use put a Piper voice whose license fits at that path. Adaptive lower-power options: `--idle-fps 2 --boost-s 10`.
- **Autostart:** run `ops/install_cron.sh` once. Every minute `ops/efantas_watchdog.sh` restarts the sLLM, device agent, and last search. Web/CLI start writes `autostart.json`; stop removes it. The watchdog rotates `safety_alerts.jsonl` by date. Recorded `--max-fps 5` reduced power **13.8→7.5W**.
- **Collection, default OFF:** `--collect DIR [--collect-segment NAME] [--collect-no-mask] [--collect-no-emb] [--collect-keyframe-s 3] [--collect-min-track-frames 0]` writes `DIR/sessions/<id>/` (trace, crops, embeddings, keyframes, session). Retrieve with `pc_tools/collect_pull.py --latest --split …`, inspect with `collect_check.py`, replay with `trace_replay.py`. Stop the runner with SIGINT so the session closes cleanly. The original detailed collection report is internal, dated **2026-09-06**, and omitted from the public export.

</details>

## Live monitor transport

`--monitor-url` POSTs annotated JPEG frames as raw request bodies with keep-alive; `X-Efantas-Stats` carries metrics. The web serves MJPEG at `/api/monitor/stream.mjpg`. The recorded setting uses original-width **1280px**, quality **q88**, at every inference frame: pipeline **8 FPS**, receive **8 FPS**, approximately **130KB/frame** (≈**1 MB/s**, link **10 MB/s**), **0.05s** latency. Tune `--monitor-width`, `--monitor-quality`, and `--monitor-fps` (cap; 0 means every frame).

The automatically started `device_agent.py` sends RAM, CPU, GPU, temperature, VDD_IN power, sLLM, and runner status every **2 seconds**. The UI shows gauges and **10-minute** FPS/GPU/power trends. File end-of-stream changes the monitor status to `ended`.

## Safety pipeline and log chat

<details>
<summary>Show safety commands and log-chat details</summary>

This separate safety route uses `rtdetr_warehouse_model_A_fp16.engine` (**Model A, 7-class Person detector**) and `rtdetr_warehouse_fp16.engine` (**Model B, 4-class safety detector**). `config.py` resolves engine paths relative to the scripts, so the current implementation does not depend on the working directory.

### 1. Optional report LLM

Detection and logging continue without generated alarm sentences. Start the local server when reports are needed:

```bash
setsid bash start_llm_server.sh > /tmp/llm_server.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:8080/health
```

Initial model loading takes **30 seconds–1 minute**. Check `/health` before relying on reports.

### 2. Inference

The examples, in order, run headlessly from USB camera 0, add per-second detection/latency output, save video at measured FPS, demonstrate a lower unsafe threshold and shorter activity interval, and accept RTSP input.

```bash
python3 gstreamer_inference.py --source 0 --no-display
python3 gstreamer_inference.py --source 0 --no-display --verbose
python3 gstreamer_inference.py --source 0 --no-display --save /tmp/output.mp4
python3 gstreamer_inference.py --source 0 --no-display --verbose \
    --conf-b 0.12 --activity-interval 30
python3 gstreamer_inference.py --source rtsp://<IP>:<PORT>/stream --no-display
```

| Flag | Meaning |
|---|---|
| `--conf-a` | Model A Person threshold; default 0.5 |
| `--conf-b` | Model B Unsafe threshold; default 0.6. The original demo recommendation was 0.12 |
| `--activity-interval` | Activity-log interval in seconds; default 60, 0 disables it |

Per frame, Model A searches for people. A detection is displayed as a green `Worker` box and activates Model B. `Unsafe_Action` or `Unsafe_Condition` produces a snapshot and background sLLM alarm with a **15-second** cooldown. Other detections produce activity records every **60 seconds**, without an LLM call. If no person is detected, Model B is skipped.

| Output | Content |
|---|---|
| `~/safety_alerts.jsonl` | `kind=alert` / `kind=activity` records including latency and snapshot |
| `~/safety_snapshots/` | Bounding-box evidence at alert time: `alert_YYYYMMDD_HHMMSS.jpg` |
| `~/latency_report.txt` | Appended session-end p50/p95 latency summaries |

```bash
tail -f ~/safety_alerts.jsonl | jq '.llm.alert_text'
```

### 3. Optional log chat

Open **another terminal** while inference runs. The examples use the default latest **30** events, latest **50**, last **60** minutes, a one-off question, stopping `llama-server` on exit to reduce heat, and local-only operation:

```bash
python3 safety_chat.py
python3 safety_chat.py --recent 50
python3 safety_chat.py --minutes 60
python3 safety_chat.py --once "특이사항 있어?"
python3 safety_chat.py --stop-llm
python3 safety_chat.py --local-only
```

Each question rereads the log, including events just written by inference. `/recent [N]` shows raw records immediately without an LLM; default **10**. Log questions use log evidence; general safety/response questions use general guidance. Prefer `/recent` when checking exact records; local sLLM answers may be slow and verbose.

### External/local backend

With an external API key in `.env` and an available connection, chat prefers the external API; otherwise it uses local `llama-server`. If the external API fails mid-session, it falls back locally and **keeps later questions local** instead of repeatedly retrying the unavailable API.

`LLM_API_KEY` accepts aliases `OPENAI_API_KEY`, `OPENAPI_KEY`, `OPENAI_KEY`. `LLM_API_URL` defaults to OpenAI. `LLM_API_MODEL` selects the model; the earlier guide stated `gpt-4o-mini`, while the current shared `config.py` records `DEFAULT_EXT_MODEL = "gpt-6-luna"`. The backend also supports gpt-5.x reasoning requests. Check the current configuration rather than treating the earlier default as a requirement.

Environment lookup order: script directory → project root → `~/projects/Efantas/[jetson_alpha/]` → `~/.env`. At startup the backend banner identifies the external model or local sLLM; the Korean terminal labels are `[백엔드] 외부 API (모델명)` and `[백엔드] 로컬 sLLM`.

</details>

## Build and troubleshoot

Transfer the ONNX file to the device, then build the engine:

```bash
python3 convert_trt_python.py \
    --onnx rtdetr_warehouse.onnx \
    --output rtdetr_warehouse_fp16.engine
```

Recorded build time is about **10–20 minutes**. `convert_trt_python` evicts page cache at startup, including sLLM GGUF mappings; without this, allocation of the ViT-L constant region (**1.2GB**) can fail.

| Symptom | Cause or recorded remedy |
|---|---|
| `_ARRAY_API not found` | NumPy 2.x; use `pip install "numpy<2"` |
| Engine deserialization OOM / `NvMap error 12` | Large ViT-L engines may fail despite apparently available memory when page cache is full. Startup calls `rtdetr_detector.evict_page_cache` without sudo and retries. If still failing, stop the sLLM with `fuser -k 8080/tcp`, then retry; this command kills the process listening on that port |
| Memory occupied by `llama-server` | Keep `N_PARALLEL=1` and `CTX_SIZE=1536` in `start_llm_server.sh`; stop it if necessary with `fuser -k 8080/tcp` after confirming the listener |
| Camera blue light does not turn on | GStreamer caps mismatch; the recorded configuration uses MJPG (`image/jpeg`) |
| SSH closes after `pkill -f llama-server` | The command matches its own remote command line. The original operational workaround is `fuser -k 8080/tcp`, after confirming that the port belongs to the intended sLLM |

Do not treat retained measurements or legacy safety examples as a new validation of a deployed model. Inspect the current manifest and device capabilities before running them.
