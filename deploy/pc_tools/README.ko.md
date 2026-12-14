[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# PC 플랫폼 도구

**요청 처리, 모델 준비, 배포, 연구 작업**을 담당하는 백엔드 모듈과 명령줄 도구입니다. 앱이나 서버를 처음 실행하려면 [프로젝트 안내](../../README.ko.md)를 확인하십시오. 이 문서는 고급 작업과 코드 구성을 설명합니다.

## 명령 실행 전 확인하십시오

이 디렉터리는 **평탄한 스크립트 묶음**이며 Python 패키지가 아닙니다(`__init__.py` 없음). 서버는 `model_registry` 같은 최상위 이름으로 모듈을 가져오고, 작업 스크립트는 현재 디렉터리를 기준으로 파일을 찾습니다. 기존 파일의 이름과 위치를 유지하십시오. 저장소 상대 경로를 쓰는 명령은 저장소 루트에서 실행하십시오.

```bash
python3 deploy/pc_tools/domains.py --list
python3 deploy/pc_tools/domains.py --self-test
python3 deploy/pc_tools/train_job.py --self-test
```

도메인 정의와 작업 도구의 자체 검사를 확인합니다. 실제 기기의 배포 검증을 대신하지 않습니다.

## 파일 구성

| 영역 | 주요 진입점 | 역할 |
|---|---|---|
| 요청과 공통 작업 | `make_query.py`, `compile_query.py`, `domains.py`, `capability_check.py`, `tasks/` | 요청 해석, 질의 컴파일, 능력 확인, 공통 작업의 계획과 실행 관리 |
| 모델과 배포 | `model_registry.py`, `model_test.py`, `fetch_deploy.py`, `export_clip.py`, `export_detector.py`, `export_owl.py` | 모델 탐색, 호환성 확인, 변환, 전송, TensorRT 엔진 빌드, 매니페스트 갱신 |
| 기기 제어와 MCP | `orchestrator.py`, `promote.py`, `oplog.py`, `attach_aux.py`, `candidate_card.py`, `mcp_server.py` | 실행 조율, 작업 기록, 검토한 후보 연결, 도구 제공 |
| 연구 작업 | `train_job.py`, `collect_pull.py`, `collect_check.py`, `v3_dataset.py`, `v3_score.py`, `v3_replay_eval.py`, `eval_attributes.py` | 수집, 검수, 학습, 평가, 작업 관리. 스크립트 경로는 `train_job.SCRIPTS`에서 관리합니다 |
| 검수 클라이언트 | `review/review_candidates.py`, `review/review_shot.py`, `review/review_save.py` | 포트 `8790`의 운영 HTTP 서버를 통해 후보를 선별하고 합성 이미지와 검수 결과를 저장합니다 |
| 공개 원본 확인 | `public_source.py` | `PUBLIC_SOURCE.json`과 파일을 대조합니다. `verify`는 무결성을 확인하고, `snapshot --out DIR`은 명시된 빌드 입력만 복사합니다. 표준 라이브러리만 사용합니다 |
| 서비스 설치 | `install_ops_service.sh` | 운영 서비스를 설치합니다 |

## 모델, 상태, 자산

| 디렉터리 | 저장하는 내용 |
|---|---|
| `catalog/cards/` | 함께 제공하는 모델 정보: 출처, 라이선스, 확인한 리비전 |
| `registry/{cards,deployments,eval}/` | 현재 설치의 등록 상태, 기기 엔진, 평가 기록. 로컬에서 생성하며 공개 저장소에서는 제외합니다 |
| `assets/` | [출처 안내](assets/README.ko.md)가 있는 참조 자산 |
| `queries/`, `models/` | Git에서 제외하는 실행 중 생성 파일 |

설치기와 서버 시작 과정은 `model_registry.py seed`로 누락된 기본 카드만 등록합니다. 경로는 `__file__` 기준으로 찾으므로 디렉터리를 옮기면 모듈이나 데이터를 찾지 못할 수 있습니다.

## 도구나 시나리오를 추가하십시오

- 서버나 작업 관리자가 가져오거나 실행하는 모듈은 최상위에 두십시오. 시나리오 정의와 질의 예시는 [`scenarios/`](../../scenarios/README.ko.md)에 두십시오.
- 최상위 스크립트, `review/`, 내부 `checks/`, `deploy/jetson_active/` 사이에서 파일 기본 이름을 중복하지 마십시오. `sys.path` 순서 때문에 다른 모듈이 불릴 수 있습니다. `train_job.py --self-test`의 이름 중복 검사로 확인하십시오.
- 도메인에 종속되지 않는 물체 처리는 `compile_query.py`와 `domains.py`의 대상 계약에서 다룹니다. 요청 기반 탐색은 `fetch_deploy.find_candidates`와 `model_registry.search_hf`를 사용합니다.
- 새 모델 계열에는 레지스트리 정보, `fetch_deploy.LAYERS`와 변환 경로, `deploy/jetson_active/model_adapters.py`의 어댑터가 필요합니다. [교통 시나리오의 과거 결합 현황](../../scenarios/urban_street/README.ko.md)을 확인하십시오.

<details>
<summary>비공개 개발 도구와 실제 기기 검사 주의사항</summary>

개발 저장소의 `checks/`, `ownership_check.py`, 공개 내보내기 구현(`public_export.py`, `public_export.json`, `public_templates/`)은 공개본에서 의도적으로 제외합니다. 설치 의존성이 누락된 것이 아닙니다.

내부 `a4_remove_check.py`, `a4_restore_check.py`, `command_contract_check.py`는 **실행 즉시 실제 기기의 매니페스트를 변경한 뒤 복원하는 검사를 시작합니다.** 인자를 처리하지 않으므로 `--help`로도 실행하지 마십시오. 러너가 유휴 상태일 때만 실행하십시오. 다른 내부 진단 도구로는 `v3_test_breakdown.py`(`--derived/--labels`), `aux_shift_report.py`, `soak_report.py`, `test_registry.py`가 있습니다. 형제 모듈이 필요한 독립 검사 스크립트는 `sys.path.insert(0, parents[1])`를 사용합니다.

</details>
