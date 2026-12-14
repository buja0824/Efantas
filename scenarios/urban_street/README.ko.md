[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 도시 교통 시나리오

정의는 `../urban_street.json`, 요청과 명세 예시는 `queries/`에 있습니다. 데이터셋, 라벨, 작업은 저장소 밖의 `$EFANTAS_HOME/datasets/riding/v1`과 `$EFANTAS_HOME/jobs`에 저장합니다.

보행자, 차량, `riding`을 다루는 참조 시나리오입니다. 질의 컴파일, 레지스트리와 배포, 작업 관리, 승격, 감시를 만드는 데 사용했습니다.

## 과거 코드 결합 현황

**기록 기준일은 2026-09-15입니다.** 디렉터리 재편 당시 발견한 시나리오 리터럴을 기록한 이전 과제 목록입니다. 모든 항목이 현재도 남아 있다는 뜻이 아닙니다. 당시 재편은 파일 배치만 바꿨으며 아래 결합을 제거하지 않았습니다. 작업을 정하기 전에 현재 코드를 확인하십시오. 당시 `train_job.py`의 데이터셋 경로에는 CLI 재정의 인자가 없었습니다.

| 파일 | 기록한 식별자 | 결합 내용 | 제안한 팩 경계 |
|---|---|---|---|
| `deploy/pc_tools/train_job.py` | `DATASET = HOME/"datasets"/"riding"/"v1"`; `target_state=riding`; `rider/not_riding/near` | 데이터셋 경로와 상태·관계 이름 | `dataset`, `aux.state`, `relations[].name` |
| `deploy/pc_tools/v3_dataset.py` | `TRAIN_LABELS` (`rider/not_riding`) | 라벨 어휘 | 팩의 정답 스키마 |
| `deploy/pc_tools/v3_score.py` | `PROMPT_SETS`; `riding_head.npz` | 프롬프트와 출력 파일 이름 | `aux.prompts`, `aux_<state>_head.npz` |
| `deploy/pc_tools/v3_replay_eval.py` | `near` | 라이더·보행자 지표 이름 | 관계 재현율과 제외 상태 보고 수의 중립 지표 |
| `deploy/pc_tools/checks/aux_shift_report.py` | `p(riding)` | 상태 이름. 공개본에서 제외하는 내부 도구입니다 | `aux.state` |
| `deploy/pc_tools/review/{review_candidates,review_shot,review_save}.py` | `DS, VER = "riding", "v1"`; `pedestrian/rider/near` | 데이터셋 ID와 판독 모드 | 인자와 팩 정답 스키마 |
| `deploy/pc_tools/capability_check.py` | `riding` | 보조 그룹 태그 | `aux.name` |
| `deploy/pc_tools/compile_query.py` | `VOCABS` (`person/vehicle`); `RELATIONS`; `"near"` | 대상·관계 어휘와 기본 관계 `near`입니다. 일부는 이미 `domains.load`로 읽습니다 | `domains.py` 정의 |
| `deploy/pc_tools/fetch_deploy.py` | `TARGET_CLASS_MAP` | 대상과 감지 클래스의 매핑 | `targets[].detector_classes` |
| `deploy/pc_tools/promote.py` | `rider_fp_ratio` | 감시 지표 이름 | 중립적인 지표 이름 |
| `deploy/pc_tools/attach_aux.py` | `riding_emb`; `--group` | 헤드 배열 이름. 그룹은 이미 인자입니다 | 그룹별 헤드 키 |
| `deploy/pc_tools/mcp_server.py` | `riding` | 보조 도구 설명 | 팩에서 읽는 설명 |
| `deploy/pc_tools/install_ops_service.sh` | `--aux-candidate`; `datasets/riding/v1/...` | 기본 경로 | 필수 경로 인자 |
| `deploy/ops_web/server.py` | `--riding-aux` | 플래그 이름 | `--aux <group>` |
| `deploy/ops_web/review_api.py` | `rider/not_riding` | 라벨 어휘 | 팩 정답 스키마 |
| `deploy/jetson_active/search_inference.py` | `"person"` | 사람 트리거 가정 3곳. 일부는 매니페스트로 옮겼습니다 | `detector.targets` |
| `deploy/jetson_active/relations.py` | `riding()`; `relations.riding` | 이륜차 클래스 기하입니다. 구현 이름은 이미 등록했습니다 | 팩의 파라미터를 사용하고 등록된 `impl` 이름은 유지합니다 |

## 정답 스키마

| 기록 | 라벨과 메타데이터 |
|---|---|
| 사람 | `rider`, `not_riding`, `unknown`, `invalid_detection` |
| 사람 태그 | `identity_mixed`, `out_of_scope`, `context_insufficient` |
| 가시성 | `visible`, `low_res` |
| 쌍 관계 | `near`, `not_near`, `unknown` |
| 근거 시각 | `evidence_pts` |

2026-09-14 규약에 따라 한 순간의 관찰에는 `span_pts` 대신 `evidence_pts`를 쓰십시오. 도메인에 독립적인 연구 작업을 만들려면 파일 이름만 바꾸는 대신 시나리오 어휘를 팩 데이터로 옮기십시오.
