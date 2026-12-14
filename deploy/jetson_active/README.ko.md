[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 임베디드 실행기: NVIDIA Jetson

Jetson Orin Nano에서 **모델 기반 수색**과 **Model A + Model B 안전 파이프라인**을 실행하는 스크립트입니다. 제품명은 Efantas입니다. 현재 디렉터리 이름과 TensorRT·GStreamer 구현은 하드웨어에 종속되며 모든 임베디드 기기를 지원한다는 뜻이 아닙니다.

**먼저 [프로젝트 설치 안내](../../README.ko.md)를 확인하십시오.** 아래 명령은 준비를 마친 기기를 위한 고급 작업입니다. 배포나 모델 교체 전에 엔진 파일, 기기 경로, 러너 상태를 확인하십시오. 명령 예시의 기존 한국어 요청은 그대로 유지합니다.

- [배포하고 수색을 시작하십시오](#배포하고-수색을-시작하십시오)
- [운영과 모델 교체](#운영과-모델-교체)
- [입력과 실행 옵션](#입력과-실행-옵션)
- [안전 파이프라인과 로그 대화](#안전-파이프라인과-로그-대화)
- [엔진 빌드와 문제 해결](#엔진-빌드와-문제-해결)

아래 성능 수치는 기존 안내의 관찰 결과입니다. 현재 모든 모델·기기 조합의 벤치마크가 아닙니다.

## 배포하고 수색을 시작하십시오

복사와 컴파일 명령은 **PC에서**, 추론 명령은 기기의 `~/projects/Efantas/jetson_alpha/` 디렉터리에서 실행하십시오.

```bash
bash deploy/pc_tools/provision_jetson.sh --host <user>@<jetson-ip>
```

프로비저닝 스크립트는 러너 코드, 언어 파일(`lang/`), 자체 시험 입력(`fixtures/ko/`), `ops/`, `requirements_jetson.txt`, 이 README, `verify_engine --smoke`용 참조 사진을 보낸 뒤 기기에서 `ops/install_jetson.sh`(준비 점검, 작업 폴더, 감시자 등록)를 실행하고, 기기 언어를 `lang/device-language`에 씁니다(이 PC 서버의 언어, 또는 `--language ko|en`). 다시 실행해도 안전합니다. 손으로 복사할 때는 적어도 다음 묶음을 보내십시오.

```bash
ssh <user>@<jetson-ip> 'mkdir -p ~/projects/Efantas/jetson_alpha/{lang,fixtures/ko,ops}'
scp deploy/jetson_active/*.py deploy/jetson_active/*.sh deploy/jetson_active/requirements_jetson.txt <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/"
scp deploy/jetson_active/lang/*.json <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/lang/"
scp deploy/jetson_active/fixtures/ko/*.json <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/fixtures/ko/"
scp deploy/jetson_active/ops/* <user>@<jetson-ip>:"~/projects/Efantas/jetson_alpha/ops/"
ssh <user>@<jetson-ip> 'echo en > ~/projects/Efantas/jetson_alpha/lang/device-language'   # ko 또는 en
```

러너는 화면에 내는 모든 문장과 sLLM에 보내는 안내문을 `lang/`에서 읽습니다. 이 폴더가 없으면 빠진 파일 이름을 적은 오류를 내고 멈춥니다. 러너는 `lang/device-language`에 적힌 언어(`ko` 또는 `en`, 파일이 없으면 한국어)로 말하고, 서버는 러너를 시작할 때마다 이 파일을 다시 씁니다.

공통 모듈인 `config.py`, `termui.py`, `latency.py`, `clip_matcher.py`도 반드시 함께 복사하십시오. 아래 파일 구성은 기존 배포 구성을 설명합니다.

```bash
python deploy/pc_tools/make_query.py --spec scenarios/urban_street/queries/scenario1.json \
    --out query_scenario1_b32.npz
python3 search_inference.py --query query_scenario1_b32.npz --clip clip_b32_img_fp16.engine \
    --source 0 --no-display --verbose
```

PC 명령은 명세 JSON을 CLIP 텍스트 임베딩으로 컴파일합니다. `query_scenario1_b32.npz`를 `scp`로 기기에 전송하십시오. `clip_b32_img.onnx`는 `convert_trt_python.py`로 한 번 빌드하십시오. 기록된 소요 시간은 약 **100초**입니다. `--clip`을 생략하면 모델 교체 과정이 관리하는 `deploy_manifest.json`의 `attribute_matcher.engine`을 사용합니다.

컴파일 → 전송 → 원격 실행 → 이벤트 → 최종 보고 → 피드백을 연결하려면 PC에서 오케스트레이터를 실행하십시오.

```bash
python deploy/pc_tools/orchestrator.py "노란 머리, 빨간 상의 남성" --source 0
```

자연어 LLM 명세와 임베딩을 전송하고 수색을 시작합니다. HTTP 일치 이벤트를 받은 뒤 상위 보고(`gpt-5.5` 또는 로컬)를 생성합니다. Enter를 누르면 계속하고, 문장을 입력하면 질의를 수정해 재배포하며, `q`를 입력하면 종료합니다. PC 주소는 `tailscale ip -4`로 찾으며 `--pc-ip`로 지정할 수 있습니다. 근거 썸네일은 `~/efantas_events/`에 저장합니다.

질의에는 `edge` 블록도 포함합니다(Channel #1). `scene`은 요청에 적힌 현장이며, 생략하면 “카메라 현장”입니다. `report_style`은 요청별 sLLM 지침입니다. 창고 설정인 `config.SCENE_INFO.location` 대신 이 값으로 보고 위치와 시스템 프롬프트를 구성합니다. “보고를 더 짧게” 같은 피드백은 탐지 속성 대신 `report_style`을 바꿉니다.

<details>
<summary>파일 구성</summary>

| 파일 | 역할 |
|---|---|
| `config.py` | 경로, 임계값, LLM, 포트의 중앙 설정 |
| `termui.py` | 터미널 색상, 게이지, 경보 상자 |
| `latency.py` | `FpsMeter`, `LatencyTracker` 계측 |
| `rtdetr_detector.py` | TensorRT 엔진 적재와 추론 |
| `clip_matcher.py` | 범용 CLIP 제로샷 속성 레이어(TensorRT) |
| `gstreamer_inference.py` | 안전 인스턴스: 카메라 → 감지 → 경보 |
| `search_inference.py` | 수색 인스턴스: 카메라 → 대상 감지 → CLIP 속성 → 보고 |
| `llm_alert.py` | 로컬 sLLM 보고와 JSONL 기록(`kind=alert\|activity\|search`) |
| `safety_chat.py` | 외부·로컬 백엔드를 선택하는 로그 기반 질의 |
| `start_llm_server.sh` | `llama-server` 시작 |
| `convert_trt_python.py` | ONNX를 TensorRT 엔진으로 변환 |
| `verify_engine.py` | SSH 배포 검사: 참조 임베딩 코사인 동등성과 지연 |
| `device_agent.py` | 2초마다 tegrastats RAM·CPU·GPU·온도·전력과 sLLM·러너 상태를 POST합니다 |
| `deploy_manifest.json` | 배포 시 생성하는 상태: 활성 레이어, 엔진 파일, 모델 ID |
| `step2_convert_trt.sh` | TensorRT 변환 실행 스크립트 |
| `requirements_jetson.txt` | 이 임베디드 실행기의 의존성 |

</details>

## 운영과 모델 교체

운영 웹은 `http://127.0.0.1:8790`에서 같은 작업 흐름을 제공합니다.

```bash
python deploy/ops_web/server.py --source 0
```

| 페이지 | 용도 |
|---|---|
| `/` | 수색, 기기, 체인, 일일 통계, 실시간 화면, 작업, 최근 이벤트를 보여줍니다. `/api/home`에서 읽습니다 |
| `/search` | 요청, 컴파일 결과, 배포 진행, 썸네일과 보고, 피드백 재배포, 정지를 제공합니다 |
| `/monitor` | 실시간 영상과 기기 상태를 보여줍니다 |
| `/logs` | 이벤트, 동기화한 엣지 sLLM 보고, LLM·CV 판단, 대화 기록을 보여줍니다 |
| `/device` | 레이어와 기기를 제어합니다 |
| `/offline` | 녹화 영상을 분석합니다 |
| `/review` | 수집 세션을 라벨링합니다 |

엣지는 `http://<PC Tailscale IP>:8790/event`로 이벤트를 POST합니다. 웹 서버는 `~/efantas_events/ops/`에 보존합니다. `/logs`에서 저장소별 기록을 걸러 보고 선택한 기록에 대해 LLM에 질문할 수 있습니다(`~/efantas_events/logs/*.jsonl`, `pc_tools/oplog.py`). 공통 임계값, 쿨다운, 포트, 경로는 `config.py`에서 관리하십시오.

### 모델을 교체하십시오

아래 명령은 실제 배포 모델을 교체합니다. 먼저 대상 기기와 러너 상태를 확인하십시오.

```bash
python deploy/pc_tools/fetch_deploy.py "속성 매처를 더 정확한 모델로 바꿔줘"
python deploy/pc_tools/fetch_deploy.py --pick openai/clip-vit-base-patch32
python deploy/pc_tools/fetch_deploy.py --layer detector "차량도 잡는 감지기로"
python deploy/pc_tools/fetch_deploy.py --layer verifier --pick openai/clip-vit-large-patch14
python deploy/pc_tools/fetch_deploy.py --remove-layer verifier
python deploy/pc_tools/fetch_deploy.py --layer detector --card local_training:rtdetr_warehouse_4cls
python deploy/pc_tools/model_registry.py list
```

첫 명령은 HF를 라이선스 3등급 중 `production`만 대상으로 탐색하고 LLM으로 선택합니다. 게이트를 거친 뒤 ONNX와 참조 임베딩 변환, `scp` 전송, 기기 TensorRT fp16 빌드, 코사인 동등성과 지연 검사, 카드와 매니페스트 갱신을 수행합니다. 나머지 명령은 CLIP 직접 선택·롤백, 감지 레이어 #1의 HF COCO RT-DETR 교체, 검증 레이어 #3 추가, 엔진을 보존한 레이어 제거, 스모크 검증을 포함한 로컬 학습 카드 배포, 등급·라이선스 목록 조회를 수행합니다. `--show`로 체인을 확인하십시오.

로컬에서 생성한 `pc_tools/registry/deployments/jetson-orin-nano.json`과 기기의 `deploy_manifest.json`이 텍스트 임베딩 모델과 추론 엔진을 함께 결정합니다. 설치 상태이며 공개본에 포함한 개인 기기 기록이 아닙니다. 실행 중인 러너는 다음 배포나 새 질의에서 교체를 반영합니다.

`detector` 레이어가 있으면 해당 엔진, 클래스, `targets`(예: person → `[person]`, vehicle → `[car,truck,bus,…]`)에서 질의의 `target_type`에 맞는 트리거 클래스를 선택합니다. N단 `chain`은 매니페스트 순서대로 실행합니다(`type: detect|attribute`, `when: always|matched|not_matched`). 첫 속성 레이어가 주 매처이고 이후 레이어는 조건부입니다. 질의 NPZ에는 모든 속성 모델의 임베딩을 넣습니다. `combine.groups_from_layer`가 있으면 지정 그룹만 덮어쓰고 나머지를 유지하며, 없으면 모두 덮어씁니다. 기존 정량 근거는 공개본에서 제외하는 2026-09-05 내부 속성 정확도 보고서입니다.

## 입력과 실행 옵션

<details>
<summary>입력·추적·레이어·수집 상세 펼치기</summary>

### 입력, 배치, 녹화 영상

| 옵션 또는 계약 | 동작 |
|---|---|
| `--source "0,testvids/cars.mp4" --camera-id "cam1,cam2" --loop` | 한 프로세스가 엔진을 공유하며 채널을 순서대로 처리합니다. 웹 소스에도 `0, testvids/cars.mp4`를 입력할 수 있습니다. 이벤트, 모니터, 로그에 `[cam]` 태그를 붙입니다 |
| `--no-sync` | 파일 입력을 기본 실시간 재생 대신 최대 속도로 처리합니다 |
| `convert_trt_python --max-batch` | CLIP 동적 배치는 매처 1~16, 검증기 1~6입니다. 프레임의 새 대상 크롭을 함께 인코딩합니다. 변환 계약이 바뀌면 `fetch_deploy --rebuild`를 실행하십시오 |
| 결합 질의 | “흰 상의 남성이 흰 SUV에 타면”은 `target_type=compound`, `relation`(`inside/near/enter/exit`), `person.*`·`vehicle.*` 속성으로 컴파일합니다. 러너가 트랙 관계를 판정해 쌍으로 보고합니다 |
| OWLv2 레이어 | 매니페스트 `family: owlvit`이면 `owl_matcher.OwlMatcher`가 크롭과 라벨 임베딩을 사용합니다. 기록된 **146ms/크롭**을 고려해 `when=matched`, `target_types=person`을 사용합니다 |
| `--offline OUT_DIR` | 역압으로 프레임을 버리지 않고 최대 속도로 처리합니다. 영상 `pts` 시각을 사용하며 `--offline-stride N`의 기본값은 2입니다. `OUT_DIR/matches.jsonl`과 썸네일을 기록하고 마지막에 `summary.json`을 만듭니다. `--wake-url`이 있으면 `offline_done`을 한 번 전송합니다. `/offline`에서 사용합니다 |
| RTSP | `rtsp://HOST:8554/PATH`는 `nvv4l2decoder`를 사용합니다. **9/4** PC mediamtx 송출의 실제 기기 확인값은 **13~15 FPS**입니다. 패킷이 손실되면 `build_gst_pipeline`의 `rtspsrc`에 `protocols=tcp`를 사용하십시오 |
| uint8 엔진(**9/5, 9/6**) | HF RT-DETR은 `…_u8_fp16.engine`, `preprocess: rtdetr_hf_u8`이며 CLIP도 `…_u8_fp16.engine`입니다. 입력은 uint8 NHWC RGB이고 정규화는 그래프 안에서 수행합니다. 러너가 자료형을 확인해 크기를 조정하며 기존 float 엔진도 동작합니다. `EFANTAS_CLIP_INTERP=cubic\|linear\|area`의 기본값은 cubic입니다 |

### 추적과 보고 제어

| 옵션 | 의미 |
|---|---|
| `--max-persons` | 프레임당 **신규** 판정 상한입니다. CLI 기본값은 3, 운영 웹은 5입니다 |
| `--min-person-h` | 판정 최소 높이의 기본값은 80px입니다 |
| `--no-track` | 기본 IoU 추적과 판정 캐시를 끕니다 |
| `--rejudge-every 30`, `--track-ttl 15` | 같은 트랙은 30프레임마다 다시 판정합니다. 캐시 라벨은 `#트랙ID`의 얇은 상자로 표시하며 트랙당 한 번 보고합니다 |
| `--report-cooldown` | 초 단위입니다. CLI 기본값은 20, 운영 웹은 15입니다 |
| `--wake-url` | 일치 이벤트 POST 대상입니다(Channel #2). 수색 보고는 `~/safety_alerts.jsonl`에도 `kind=search`로 추가합니다 |
| `--report-policy JSON` | **9/9** 도입한 쌍 보고 우선순위입니다. 쿨다운 내 일치 쌍을 정렬해 첫 쌍을 보고합니다. 키는 `state_margin`, `recent_match`, `size`, `track_age`, `object_class_order`, `proximity`입니다. `object_class_order`는 상대 클래스 순서입니다. `compile_query`의 명세 `report_policy`를 우선하고 없으면 `state_margin > recent_match > size > track_age`를 사용합니다. `POST /api/search/policy` 또는 MCP `set_report_policy`로 바꾸십시오. `session.json.params.report_policy`에 보존해 `trace_replay`에서 같은 순서를 재현합니다 |
| `--riding-aux auto\|on\|off` | 보조 그룹 `riding`입니다. 질의 NPZ에 `aux_groups.riding`과 `aux_riding_emb`가 있으면 사람 트랙의 문맥 크롭 `c0.5_0.8` → CLIP `p(riding)` → 기하 우선 결합으로 `near` 대상에서 라이더를 제외합니다. `off`는 기하 전용으로 복원합니다. 승인한 후보만 `pc_tools/attach_aux.py --npz … --candidate candidate_clip.json --push HOST`로 연결하십시오 |

### 레이어, 음성, 자동 운영

- **레이어 전환:** `enabled:false`는 엔진을 보존하고 건너뜁니다. `target_types`가 질의와 맞지 않으면 비활성화하며 `base:true` 감지기는 항상 실행합니다. PC의 `fetch_deploy --enable/--disable/--set-base/--target-types` 또는 `/device`에서 바꾸십시오.
- **결합:** `combine_policy.py`는 `combine.policy`로 `replace`(전체 덮어쓰기, 기본), `groups`(`groups_from_layer`만 반영, 기록 당시 설정), `avg`(그룹 확률 가중 평균, `weight`는 새 레이어 비중), `vote`(3개 이상 레이어의 다수결)를 지원합니다. `fetch_deploy.py --set-combine verifier avg --weight 0.5`는 PC와 기기 매니페스트를 갱신하며 러너 재시작 때 적용합니다.
- **음성:** `--tts`는 Piper `~/projects/Efantas/sLLM/tts/ko_KR-kss-medium.onnx`로 sLLM 보고를 읽습니다. `--tts-device`, `--tts-min-severity`도 확인하십시오. 음성 파일은 포함되지 않습니다. 이 kss 음성은 CC BY-NC-SA(비상업 용도만) 라이선스이므로, 그 밖의 용도에는 라이선스가 맞는 Piper 음성을 같은 경로에 두십시오. 적응형 저전력 옵션은 `--idle-fps 2 --boost-s 10`입니다.
- **자동 시작:** `ops/install_cron.sh`를 한 번 실행하십시오. 매분 `ops/efantas_watchdog.sh`가 sLLM, 기기 에이전트, 마지막 수색을 다시 시작합니다. 웹·CLI의 시작은 `autostart.json`을 기록하고 정지는 삭제합니다. 감시자는 `safety_alerts.jsonl`을 날짜별로 나눕니다. 기록된 `--max-fps 5`의 전력 변화는 **13.8→7.5W**입니다.
- **수집, 기본 OFF:** `--collect DIR [--collect-segment NAME] [--collect-no-mask] [--collect-no-emb] [--collect-keyframe-s 3] [--collect-min-track-frames 0]`는 `DIR/sessions/<id>/`에 trace, 크롭, 임베딩, 키프레임, 세션을 기록합니다. `pc_tools/collect_pull.py --latest --split …`로 회수하고 `collect_check.py`로 검사하며 `trace_replay.py`로 재생하십시오. 세션을 정상 종료하려면 러너에 SIGINT를 보내십시오. 기존 상세 수집 보고서는 **2026-09-06** 내부 문서이며 공개본에서 제외합니다.

</details>

## 실시간 모니터 전송

`--monitor-url`은 주석을 그린 JPEG를 keep-alive 요청의 본문으로 POST합니다. 수치는 `X-Efantas-Stats`에 넣으며 웹은 `/api/monitor/stream.mjpg`로 MJPEG를 제공합니다. 기록된 설정은 원본 너비 **1280px**, 품질 **q88**, 추론 프레임마다 전송입니다. 파이프라인 **8 FPS**, 수신 **8 FPS**, 프레임 약 **130KB**(약 **1 MB/s**, 링크 **10 MB/s**), 지연 **0.05초**였습니다. `--monitor-width`, `--monitor-quality`, `--monitor-fps`로 조정하십시오. 마지막 옵션은 상한이며 0이면 모든 프레임입니다.

자동으로 시작하는 `device_agent.py`는 RAM, CPU, GPU, 온도, VDD_IN 전력, sLLM, 러너 상태를 **2초**마다 보냅니다. 화면에 게이지와 FPS·GPU·전력의 **10분** 추이를 보여줍니다. 파일의 끝에 도달하면 모니터 상태를 `ended`로 바꿉니다.

## 안전 파이프라인과 로그 대화

<details>
<summary>안전 명령과 로그 대화 상세 펼치기</summary>

별도의 안전 경로는 `rtdetr_warehouse_model_A_fp16.engine`(**Model A, 7클래스 Person 감지기**)와 `rtdetr_warehouse_fp16.engine`(**Model B, 4클래스 안전 감지기**)를 사용합니다. `config.py`가 스크립트 기준으로 엔진 경로를 찾으므로 현재 구현은 작업 디렉터리에 의존하지 않습니다.

### 1. 보고 LLM을 선택적으로 시작하십시오

경보 문장을 생성하지 않아도 감지와 기록은 계속됩니다. 보고가 필요하면 로컬 서버를 시작하십시오.

```bash
setsid bash start_llm_server.sh > /tmp/llm_server.log 2>&1 < /dev/null &
curl -s http://127.0.0.1:8080/health
```

최초 모델 적재는 **30초~1분**이 걸립니다. 보고를 사용하기 전에 `/health`를 확인하십시오.

### 2. 추론을 실행하십시오

아래 예시는 순서대로 USB 카메라 0의 화면 없는 실행, 초당 감지·지연 출력, 측정 FPS에 맞춘 영상 저장, 데모용 낮은 위험 임계값과 짧은 활동 간격, RTSP 입력입니다.

```bash
python3 gstreamer_inference.py --source 0 --no-display
python3 gstreamer_inference.py --source 0 --no-display --verbose
python3 gstreamer_inference.py --source 0 --no-display --save /tmp/output.mp4
python3 gstreamer_inference.py --source 0 --no-display --verbose \
    --conf-b 0.12 --activity-interval 30
python3 gstreamer_inference.py --source rtsp://<IP>:<PORT>/stream --no-display
```

| 플래그 | 의미 |
|---|---|
| `--conf-a` | Model A Person 임계값입니다. 기본값은 0.5입니다 |
| `--conf-b` | Model B Unsafe 임계값입니다. 기본값은 0.6이며 기존 데모 권장값은 0.12입니다 |
| `--activity-interval` | 활동 기록 간격의 초 단위 값입니다. 기본값은 60이며 0이면 끕니다 |

매 프레임 Model A가 사람을 찾습니다. 탐지하면 초록색 `Worker` 상자를 표시하고 Model B를 활성화합니다. `Unsafe_Action` 또는 `Unsafe_Condition`이면 스냅샷과 백그라운드 sLLM 경보를 생성하며 쿨다운은 **15초**입니다. 다른 탐지는 LLM 호출 없이 **60초**마다 활동을 기록합니다. 사람이 없으면 Model B를 건너뜁니다.

| 산출물 | 내용 |
|---|---|
| `~/safety_alerts.jsonl` | 지연과 스냅샷을 포함한 `kind=alert`·`kind=activity` 기록 |
| `~/safety_snapshots/` | 경보 순간의 바운딩박스 근거: `alert_YYYYMMDD_HHMMSS.jpg` |
| `~/latency_report.txt` | 세션 종료 시 p50·p95 지연 요약을 누적합니다 |

```bash
tail -f ~/safety_alerts.jsonl | jq '.llm.alert_text'
```

### 3. 로그 대화를 선택적으로 사용하십시오

추론 중 **다른 터미널**을 여십시오. 아래 예시는 기본 최근 **30건**, 최근 **50건**, 최근 **60분**, 한 번의 질문, 발열을 줄이기 위한 종료 시 `llama-server` 중지, 로컬 전용 실행입니다.

```bash
python3 safety_chat.py
python3 safety_chat.py --recent 50
python3 safety_chat.py --minutes 60
python3 safety_chat.py --once "특이사항 있어?"
python3 safety_chat.py --stop-llm
python3 safety_chat.py --local-only
```

질문마다 로그를 다시 읽어 방금 기록한 추론 이벤트도 반영합니다. `/recent [N]`은 LLM 없이 원문을 즉시 보여주며 기본값은 **10**입니다. 로그 질문은 로그 근거를 사용하고 일반적인 안전·대처 질문은 일반 지침을 사용합니다. 정확한 기록을 확인하려면 `/recent`를 쓰십시오. 로컬 sLLM 답변은 느리거나 길 수 있습니다.

### 외부·로컬 백엔드

`.env`에 외부 API 키가 있고 연결할 수 있으면 외부 API를 우선하며, 그렇지 않으면 로컬 `llama-server`를 사용합니다. 세션 도중 외부 API가 실패하면 로컬로 전환하고 **이후 질문도 로컬을 유지합니다.** 연결되지 않는 API를 반복해서 재시도하지 않습니다.

`LLM_API_KEY`는 `OPENAI_API_KEY`, `OPENAPI_KEY`, `OPENAI_KEY` 별칭을 인식합니다. `LLM_API_URL`의 기본값은 OpenAI입니다. `LLM_API_MODEL`로 모델을 선택하십시오. 이전 문서는 `gpt-4o-mini`를 기본값으로 적었으나 현재 공통 `config.py`는 `DEFAULT_EXT_MODEL = "gpt-6-luna"`를 기록합니다. gpt-5.x 추론형 요청도 지원합니다. 이전 기본값을 요구사항으로 해석하지 말고 현재 설정을 확인하십시오.

환경 탐색 순서는 스크립트 디렉터리 → 프로젝트 루트 → `~/projects/Efantas/[jetson_alpha/]` → `~/.env`입니다. 시작할 때 `[백엔드] 외부 API (모델명)` 또는 `[백엔드] 로컬 sLLM`으로 백엔드를 표시합니다.

</details>

## 엔진 빌드와 문제 해결

ONNX 파일을 기기에 전송한 뒤 엔진을 빌드하십시오.

```bash
python3 convert_trt_python.py \
    --onnx rtdetr_warehouse.onnx \
    --output rtdetr_warehouse_fp16.engine
```

기록된 빌드 시간은 약 **10~20분**입니다. `convert_trt_python`은 시작할 때 sLLM GGUF 매핑을 포함한 페이지 캐시를 비웁니다. 비우지 않으면 ViT-L 상수 영역(**1.2GB**) 할당에 실패할 수 있습니다.

| 증상 | 원인 또는 기록된 조치 |
|---|---|
| `_ARRAY_API not found` | NumPy 2.x 문제입니다. `pip install "numpy<2"`를 사용하십시오 |
| 엔진 역직렬화 OOM / `NvMap error 12` | 페이지 캐시가 차면 메모리가 남아 보여도 큰 ViT-L 엔진을 적재하지 못할 수 있습니다. 시작 시 sudo 없이 `rtdetr_detector.evict_page_cache`를 호출하고 다시 시도합니다. 계속 실패하면 `fuser -k 8080/tcp`로 sLLM을 중지한 뒤 재시도하십시오. 이 명령은 해당 포트를 사용하는 프로세스를 종료합니다 |
| `llama-server`의 메모리 점유 | `start_llm_server.sh`의 `N_PARALLEL=1`, `CTX_SIZE=1536`을 유지하십시오. 필요하면 포트 사용자를 확인한 뒤 `fuser -k 8080/tcp`로 중지하십시오 |
| 카메라 파란불이 켜지지 않음 | GStreamer caps 불일치입니다. 기록된 설정은 MJPG(`image/jpeg`)를 사용합니다 |
| `pkill -f llama-server` 후 SSH가 끊김 | 명령이 원격 명령줄 자신과 일치합니다. 기존 운영 우회는 `fuser -k 8080/tcp`입니다. 포트가 의도한 sLLM 소유인지 먼저 확인하십시오 |

보존한 측정값이나 기존 안전 예시를 현재 배포 모델의 새 검증으로 해석하지 마십시오. 실행 전에 현재 매니페스트와 기기 능력을 확인하십시오.
