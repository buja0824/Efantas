[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 영상 작업 공통 계약 v0

이 JSON Schema 2020-12 파일은 앱·MCP 연결부·실행 서비스가 공유하는 **형식의 단일 원본**입니다. 사용자 의도·선택한 계획·실제 실행 기록을 분리하십시오.

**시작 순서:** TaskSpec을 검증하고 실제 서버 능력으로 PlanSpec을 만든 뒤 검토·실행하여 RunRecord/Data/Evidence를 읽으십시오. 지원 기능은 [프로젝트 안내](../../README.ko.md)를 확인하십시오.

합성 예제는 검사 자료이며 실행 완료의 증거가 아닙니다. 결과·모델·기기·시각·지문·`implemented: true`는 가상 서버의 값입니다. 실제 사진·가중치·추론 결과는 포함하지 않습니다.

## 파일과 관련 안내

| 파일 | 역할 |
|---|---|
| [task.schema.json](task.schema.json) | 모델과 무관한 의도·입력·대상 역할·조건·집계·출력 역할 |
| [plan.schema.json](plan.schema.json) | 블록·포트 연결·모델/입력 스냅샷·revision·기기·준비 상태 |
| [run.schema.json](run.schema.json) | 실행 식별·고정 계획·진행/중지/종료 상태·결과 |
| [block.schema.json](block.schema.json) | 포트 유형·파라미터 Schema·모델 필요 여부·구현 여부 |
| [data.schema.json](data.schema.json) | 탐지·속성·OCR 원문·조건 판정·집계 |
| [evidence.schema.json](evidence.schema.json) | 원본 시각/좌표와 서버가 접근할 수 있는 근거 |
| [common.schema.json](common.schema.json) | ID·참조·모델·조건·준비/품질의 재사용 정의 |
| [examples/index.json](examples/index.json) | 합성 예제 21개의 Schema와 설명 |

관련 계약: [로컬 어시스턴트·현재 장면](assistant.ko.md), [되묻기](interpretation.ko.md), [후보 확인](confirmation.ko.md), [언어와 동의](app-language.ko.md).

독립 문서는 `spec_version: "efantas.<종류>/v0"`를 사용하며 별도 `plan_version`은 없습니다. 알 수 없는 버전·필드 오타를 거절하십시오. `common.schema.json`은 재사용 정의이며 전송 문서가 아닙니다. 각 노드의 `params`를 BlockSpec의 `params_schema`로 검증하십시오.

## 의도·객체·3값 조건

- 등록 입력은 `input_id`로 지정하고 TaskSpec에 PC 경로나 인증 정보를 넣지 마십시오. 입력 서비스가 등록·업로드·접근을 처리합니다. v0는 작업당 입력 하나를 표현하며 `image/video/camera/screen`은 서버가 구현한 경우에만 준비 완료입니다.
- 역할 ID(`person`, `car`, `plate`)는 요청 대상이며 프레임 `object_id`·세션 `track_id`와 다릅니다. `output.role_id`는 최종 대상입니다. 번호판 글자로 차량을 찾으면 `car`를 반환하십시오.
- `aggregate.of`는 집계 역할입니다. `aggregate.scope`는 `frame`, `unique_tracks`, `appearances`이며 추적·`action: track`에는 구현된 블록이 필요합니다. 실시간 `frame`은 실행 시작에 가까운 한 장이며 추적 집계가 아닙니다. 능력과 `source.session_frame`을 확인하십시오.
- 새 요청은 `match.semantics: strict`와 명시적 식을 사용합니다. 관측은 문자열 `true/false/unknown`이며 불확실성을 없애는 JSON boolean으로 바꾸지 마십시오.

| 연산 | 결과 |
|---|---|
| `all` | false가 있으면 false, 나머지 중 unknown이 있으면 unknown, 아니면 true입니다. |
| `any` | true가 있으면 true, 나머지 중 unknown이 있으면 unknown, 아니면 false입니다. |
| `not` | true/false를 뒤집고 unknown은 유지합니다. |
| `at_least` | true 수가 k 이상이면 true, true+unknown이 k 미만이면 false, 아니면 unknown입니다. |

기존 요청은 `legacy_min_groups`와 `condition_ids/min_true`를 명시합니다. 엄격 요청을 완화하거나 기존 요청에 엄격 규칙을 몰래 적용하지 마십시오. 논리는 실행기가 계산하고 Schema는 모양만 검사합니다. 최종 식에서 빠진 조건은 `task_semantic_invalid` / `unused_condition`으로 거절합니다.

예제: [사람 수](examples/people.task.json), [7이 포함된 번호판](examples/plate.task.json), [같은 사람의 복합 의상](examples/outfit.task.json), [기존 질의 변환](examples/legacy.task.json).

<details>
<summary><strong>관측·부모 연결·점수</strong></summary>

OCR `status: read`는 글자를 읽었다는 뜻이며 `7` 포함 여부는 후속 predicate가 검사합니다. `unreadable`에는 `text: null`과 이유가 필요하고 unknown으로 전달합니다. 속성의 가림·누락도 unknown과 이유를 유지합니다. 표시용 `reason`과 안정된 `reason_code`를 함께 반환하십시오. 예시는 `plate_not_found`, `ocr_low_confidence`, `format_mismatch`, `occluded`, `region_missing`이며 기존 코드의 뜻을 바꾸지 마십시오.

번호판이 없으면 객체 ID를 만들지 마십시오. 부모 차량에 자식 역할 조건의 unknown과 `plate_not_found`를 기록하십시오. 실제 관측의 `object_ref`는 원래 객체를 유지합니다. 같은 객체·트랙의 사람 속성만 결합하십시오. 번호판에서 조건을 평가한 뒤 명시적 `parent_ref`를 따라 차량에 연결하고 번호판 ID를 차량 ID로 바꾸지 마십시오. 부모가 모호하거나 없으면 unknown과 이유를 유지하십시오.

`score_kind`는 probability/similarity/logit/heuristic을 구분하며 probability만 0~1 범위입니다. 근거 없이 다른 모델 점수를 평균하여 전체 신뢰도로 표시하지 마십시오. 목표가 1위가 아니거나 하한 미달이면 false로 만드는 어댑터 정책에는 문서화한 방식·점수 종류·하한·모델을 기록하십시오.

</details>

## 포트·좌표·집계

연결은 `edges[].from/to: {node_id, port}`입니다. 문자열을 점으로 나누거나 배열 순서로 연결을 추론하지 마십시오. 유형은 `frame`, `objects`, `crops`, `attributes`, `texts`, `predicates`, `count`, `result`입니다.

```text
source.image → detect → objects.deduplicate → aggregate.count → output.answer
     └────────────────────────────────────→ count.frame
     └──────────────────────────────────────────────────────→ output.frame
                           └────────────────────────────────→ output.objects
```

`aggregate.count`에는 **objects와 frame이 모두** 필요합니다. 빈 탐지에도 0개인 프레임을 유지하기 위한 규칙입니다. `complete`는 선택 범위 처리 완료이며 사람을 놓치지 않았다는 뜻이 아닙니다.

영상 경로는 `source.video → track.video → aggregate.count(scope: unique_tracks) → output.answer`입니다. v0의 `source.video.frame`은 영상 범위 정보를 전달하고 추적 결과는 대표 객체·시각을 유지합니다. `frames`로 이름을 바꾸지 마십시오. 스트림과 범위 정보를 분리하려면 버전을 명시적으로 합의해야 합니다.

`unique_tracks`는 같은 입력·실행 세션의 서로 다른 ID 수입니다. 가림·재등장으로 한 개체가 여러 트랙이 될 수 있습니다. `count.track_refs`는 해당 입력·실행에 묶이며 사진 `frame_ref`를 포함하지 않습니다. 근거는 입력·실행 세션·트랙·객체·프레임·시각·좌표가 일치해야 합니다. 목표 FPS가 실제 FPS를 보장하지 않습니다. 블록 진행만 알면 프레임 진행률을 만들지 마십시오.

좌표는 원본 프레임 픽셀 `[x1,y1,x2,y2]`이며 우측·하단 끝은 배타적입니다. x2=width, y2=height는 허용합니다. 반환 전에 원본 좌표로 복원하고 미리보기·크롭 좌표와 섞지 마십시오. 사진은 `frame_index: 0`, `pts_s: 0`, 영상은 원본 시간축 `pts_s`, 카메라·화면은 세션 시각과 가능한 `captured_at`을 유지합니다. 단조 시계와 UTC는 다릅니다.

## 계획·실행 수명

| 불변 조건 | 준수 사항 |
|---|---|
| 입력 스냅샷 | TaskSpec은 등록 입력을 참조하며 PlanSpec은 파일 `sha256` 또는 실시간 `session_id`로 고정합니다. |
| Revision | 이전 `plan_revision` 요청으로 새 판을 실행할 수 없습니다. |
| 지문 | `task_sha256` / `plan_sha256`은 서버가 저장한 불변 UTF-8 JSON의 **원본 바이트** 지문입니다. 응답을 재직렬화하여 만들지 마십시오. 예제는 끝 개행을 포함합니다. |
| 실행 직전 검사 | 파일 지문·실제 모델/어댑터·기기·준비를 다시 검사하십시오. 준비 재계산으로 저장 계획을 바꾸면 새 revision·스냅샷이 필요합니다. |
| 복원 | RunRecord는 계획·입력·서버 인스턴스·기기를 고정하며 재연결한 앱은 서버 기록을 읽습니다. |

```text
queued → preparing → running → succeeded
   └─────────┴─────────┴───→ failed / interrupted
   └─────────┴─────────┴───→ cancelling → cancelled
```

종료 전에는 `finished_at`이 없습니다. `succeeded`에는 완료 결과, `failed/interrupted`에는 원인이 필요합니다. `cancelling`은 요청 처리 중이며 `cancelled`는 확인된 종료입니다. 진행·실패·취소의 부분 결과는 `result.complete: false`입니다. 처리 완료와 품질은 별도입니다.

파일 작업은 앱 종료 뒤에도 계속될 수 있습니다. 앱이 공급하는 캡처 세션이 끝나면 `interrupted`와 `input_lost`로 구분하십시오. 서비스가 상태 전이·중복 명령·원자적 revision 검사·자원 회수를 집행합니다.

## 준비·품질·라이선스

| 상태 | 사용자에게 표시할 내용 |
|---|---|
| `ready` | 실행 준비와 별도의 품질 정보 |
| `needs_setup` | 필요한 모델·의존성·기능과 이유 |
| `needs_clarification` | 추가로 정할 조건 |
| `unsupported` | 지원하지 않는 작업과 대안 |

`ready`와 `quality.confirmed: false, basis: none`은 함께 있을 수 있습니다. ready를 만들기 위해 필수 작업을 제거하지 마십시오. 뜻이 달라지는 대안은 별도 TaskSpec과 사용자 선택이 필요합니다.

모델 기록은 가중치·형식·revision·라이선스 근거를 포함합니다. `allowed/conditional/noncommercial/unknown`은 근거 요약이며 법률 자문이나 모든 용도의 허가가 아닙니다. 알려진 결론에는 원문·카드 URL 등의 근거가 필요합니다. unknown을 허가로 바꾸지 마십시오. 서비스가 사용자 필터와 별도 조건을 적용합니다.

<details>
<summary><strong>보조 v1 API: 시간·캡처·참조·준비</strong></summary>

이 기록은 Data 종류를 추가하거나 `additionalProperties: false`를 완화하지 않습니다. 향후 `Data.segment` / `Data.event`에는 버전·호환 합의가 필요합니다. 아래 축약 경로는 `/api/v1` 아래입니다.

| 영역 | 계약 경계 |
|---|---|
| `GET /runs/{id}/timeline` | `run_id/input_id/session_id`(여기서 session ID는 run ID), `role_id`, 실제 범위·목표/실제 FPS·장면 전환·트랙/구간을 보존하십시오. 캡처의 `input.session_id`와 다릅니다. 원본 좌표와 정확한 근거/트랙/객체/프레임/pts 연결을 확인한 뒤 JPEG를 표시하십시오. |
| 진행 | `type:progress`, 단조 증가 `seq`, 실행에 묶인 `input_id/session_id`, `done`, null 가능한 `total`, samples 단위입니다. 전체가 미상이면 비율·ETA를 만들지 말고 부분 범위·max-sample/session-stalled/stopped 이유를 보존하십시오. |
| 근거 | 서버 `next_cursor`와 `limit <= 100`을 사용하십시오. UI 페이지가 API 페이지를 대신하지 않습니다. 모든 EvidenceRef를 검증하십시오. |
| 캡처 | `POST inputs`는 `from_input`과 `pts_s` 또는 `frame_index`를 받습니다. 동의한 세션은 `from_session` 캡처/클립 또는 `session_id`가 있는 카메라/화면 입력을 사용합니다. 서버 화면/창/영역 좌표는 서버 PC 기준입니다. 앱 공급 `source.from: app`은 앱의 선택 카메라/창과 원본 좌표를 사용하며 광고한 JPEG 수신·제한·OS/display backend를 따릅니다. |
| 선택·참조 | 선택 추적은 예약 `selected` 또는 해석 `selection`을 사용합니다. 예시 비교는 예약 `example`·등록 이미지 ID·선택적 원본 크롭, 식별은 예약 `identity`·익명 등록 인물 ID를 사용합니다. 기존 v0 속성 조건이며 모든 모델의 지원을 뜻하지 않습니다. |
| 시간 집계 | `unique_tracks`는 보통 선택 추적 ID 수, `appearances`는 보이는 구간의 합입니다. 식별 조건의 `same_identity`는 **계획 aggregate 노드 params**에서 일치 조각을 합칩니다. `track_refs.length`는 어느 집계와도 다를 수 있습니다. 실제 고유 개체나 신원의 증명이 아닙니다. |
| 빠른 답 | 입력/문장/서버/전체 견적 지문/명령 ID를 묶고 외부 동의를 요구하십시오. 추적 Data 판정과 분리합니다. 새 서버는 명령별 복구, 옛 서버는 목록/상세 일치를 사용합니다. 불확실한 POST를 자동 반복하지 마십시오. |
| 비공개 식별 | 설정·참조 JPEG에는 loopback과 네이티브 관리자 토큰이 필요합니다. 비공개 이름·출처 메모·JPEG는 어시스턴트 문맥이 아닙니다. |
| 안전 저장 | `face_safe=1`, `X-Efantas-Face-Safe: applied`, 근거/실행 ID 일치, 수신 원본 바이트 SHA-256을 요구하십시오. 증거 누락·무효 또는 `409 face_safe_unavailable`이면 저장을 막고 원본으로 대체하지 마십시오. 검출한 얼굴/머리를 다루며 완전한 익명화를 보장하지 않습니다. |
| 약관·수집 | `GET /identity/terms`의 실제 버전/원문을 사용하십시오. 식별·인터넷 수집·실시간 분석은 별도 동의이며 버전을 만들거나 개정 뒤 몰래 재사용하지 마십시오. 수집은 기본 꺼짐입니다. 비공개 검색·후보 JPEG/URL·수동 얼굴 선택·승인/폐기·감사는 네이티브 관리자 화면이 담당합니다. 제안은 신원 증명·동의가 아닙니다. 후보 상자는 미리보기 좌표이며 광고 수명 뒤 만료됩니다. |

예제 설명은 실시간 봉투 밖 wrapper `example_note`에 둡니다. 바이너리 예제는 `body_kind` / `response_headers`이며 JSON Data가 아닙니다. 미지 실시간 필드는 여전히 거절합니다.

`GET /api/v1/setup`은 필수/선택 항목, `ready/missing/incomplete`, 모델 라이선스/크기/revision과 사용 기능을 제공합니다. ready는 파일 존재입니다. `detector_not_deployed`는 런타임은 있으나 감지기 준비가 필요하며 `device_runtime_missing`은 런타임 폴더 없음입니다. 정확한 `unmeasured`와 `unmeasured(` 접두어는 미측정입니다. `unmeasured(재검증기 없이 판정)` / `unmeasured(judged without the verifier)`도 같습니다. ` (아님)`으로 끝나는 metric 키는 안정된 부정 조건 키입니다. 표시 접미사만 번역하고 키·조건/모델 이름을 바꾸지 마십시오.

`POST /api/v1/setup/prepare`는 명시적 다운로드 동의·명령 ID·예상 서버 인스턴스가 필요합니다. 기기 엔진 준비에는 배포/설정 검토를 유지하십시오. 셸 안내를 자동 실행하지 마십시오. 세션/모델/식별/수집 변경도 명령 ID와 인스턴스를 묶습니다. `GET /api/v1/commands/{id}`는 `started/succeeded/failed/interrupted`를 반환합니다. `404 command_not_found`는 접수 기록 없음이며 interrupted에는 부작용이 남을 수 있습니다. GET으로 복구하고 POST를 자동 재전송하지 마십시오. 비동기 모델 준비에는 비율/취소 계약이 없습니다.

화면 영역 미리보기는 캡처 동의와 클릭 전용 `POST /api/v1/sessions/preview`가 필요합니다. `X-Efantas-Preview`가 원래 미리보기 픽셀을 서버 화면 좌표에 연결합니다. 임시 미리보기를 주기 조회하지 마십시오. 공개 감사는 비공개 검색어/출처를 제외하며 네이티브 관리자 토큰 화면만 표시합니다.

</details>

## 표시 기록과 호환성

`POST /api/v1/plans`, `GET /api/v1/plans/{id}[?revision=N]`은 엄격한 plan 옆에 `data.plan_facts`를 제공합니다. null은 계획 없음입니다. 그 외에는 일치하는 `plan_id`, `plan_revision`, 선택적인 음이 아닌 정수 `excluded_references`를 사용하십시오. 제외 수는 해당 판 생성 때 저장합니다. 0은 제외 없음이며 값 누락은 기록 없음입니다. 현재 참조/설정에서 다시 세지 마십시오. 계획 생성·편집·409 새로고침·실행 복원에서 전달하십시오. 옛 서버에서 전체 필드가 없을 때만 기존 문장 호환을 허용하며 null·무효/판 불일치·개수 누락에 추측을 되살리지 마십시오. 계획 지문·준비·식별 권한은 바뀌지 않습니다.

`plan_facts.excluded_by`는 참조를 제외한 까닭입니다. `collect_enabled`는 인터넷 수집이 꺼졌거나 재동의 전인 경우이며 사진·녹화·실시간 입력에 적용합니다. `collected_realtime_enabled`는 해당 실시간 분석에서 수집 참조를 쓸 수 없는 경우입니다. 이 필드는 **제외한 참조가 있을 때만** 제공합니다. 옛 계획에는 `excluded_references`만 있고 까닭이 없을 수 있습니다. 누락을 그대로 유지하고 중립적인 제외 안내를 표시하십시오. 현재 설정·입력 종류·옛 설명 문장으로 까닭을 추측하지 마십시오. plan 옆의 표시 사실이며 엄격한 PlanSpec의 추가 필드가 아닙니다.

결과 사유, 능력/블록/라이선스 설명, 서버 작성 어시스턴트/준비 오류는 유효한 서버 메타데이터로 읽을 때 번역합니다. 정보가 없거나 무효면 원문을 유지합니다. 코드·truth·개수·점수·하한·근거·원본 바이트/지문을 바꾸지 마십시오. 비공개 번역 메타데이터를 다른 Data 계약으로 소비하지 마십시오. 알려진 코드는 짧은 앱 안내와 모든 역할이 볼 수 있는 이스케이프 원문 상세를 제공하고 미지/코드 없는 사유는 원문을 유지합니다. `attribute: identity`에만 식별 전용 값 이름을 붙이며 신원 증명이 아닙니다.

캡처 동의 비교는 문서화한 표시 문장만 제외하며 실제 동작·자료형·존재·목록 길이 변경은 비교합니다. 어시스턴트 오류 번역은 모델 지시/생성 답이나 비 v1 관리/작업/접근 정책 오류를 번역하지 않습니다. 정확한 경로·견적 연결·잔여 범위는 [언어 계약](app-language.ko.md)을 확인하십시오.

서버는 현재 **v0.4**와 A-1부터 A-7까지 일곱 동의 문구를 제공합니다. 공개 [이용 약관](../../TERMS.ko.md)에 확정한 한국어 전문과 영어 번역을 싣고, 영어 문서에도 한국어 서버 인용을 보존합니다. 제14조에 따라 한국어가 기준 원문이며 일본어는 읽기 안내입니다. 연결한 서버의 실제 동의 문구와 버전을 표시하십시오. 참조 얼굴·특징값과 결과 그림, 앱 PC와 선택한 분석 서버를 구분하십시오. 문서 편집을 동의로 보지 마십시오. 판이 바뀌면 재동의 전까지 해당 기능은 보류되며 저장 의도·자료는 유지합니다. 보존 기간은 계속 적용하고, 꺼 둔 얼굴 흐림은 다시 적용합니다.

| 인물 식별 API 필드 | 앱의 처리 기준 |
|---|---|
| `switches.<name>.stored/effective/pending` | 저장한 뜻·현재 권한·현행판 동의 누락을 구분하십시오. 기존 스위치 필드는 계속 효과가 있는 상태를 뜻합니다. |
| `consented_version`, `blocked_by` | 기록된 동의 판과 효과가 없는 선행 스위치를 표시하십시오. 선행 스위치의 저장된 뜻만으로 허용하지 마십시오. |
| `settings_revision` / `expected_settings_revision` | 판을 불투명한 값으로 취급하십시오. `409 settings_conflict`이면 새로 조회하고 사용자가 다시 결정하도록 하십시오. 덮어쓰지 마십시오. |
| `cleanup_incomplete`, `runs_stopping` | 자료 삭제·실행 정지가 끝났다고 표시하지 마십시오. 남은 정리를 안내하고 실행 종료는 별도로 확인하십시오. |
| `retention_incomplete` | null 또는 마지막 정리의 `persons`·`runs`·`collections`·`check_failed` 개수입니다. 알려진 값은 참거짓을 제외한 음이 아닌 정수로 검사하고, 모르는 키는 무시하십시오. 검사 실패가 있으면 남은 자료가 더 있을 수 있습니다. |
| 오류의 `details.runs_stopping` | 설정 변경·인물 삭제가 실패해도 이미 중지 요청을 보냈을 수 있습니다. 성공·실패 모두 중지를 요청한 건수나 실행 ID를 안내하되 종료 완료로 표현하지 마십시오. |
| `typed_confirms` | 서버가 제공한 언어별 확인 문구를 사용하십시오. 이 필드를 제공하는 서버만 `동의합니다`와 대소문자를 구분하는 `I agree`를 모두 받으며, 옛 서버는 한국어만 받습니다. |
| `collection_removed`, `removal_incomplete` | `collection_removed: false`여도 참조 등록은 성공할 수 있습니다. 등록과 후보·조각 정리를 구분하십시오. |

인물 식별·인터넷 수집을 끄면 꺼짐 상태를 먼저 저장한 뒤 참조·후보를 지웁니다. 추적하는 잔여 자료를 정리하기 전에는 다시 켜지 않습니다. 실시간 사용·사람 자유 문구 조건만 끄는 것은 저장된 참조·지난 결과를 모두 지우는 명령이 아닙니다. 재동의로 선행 스위치가 복구되어도 하위 스위치 자신의 현행판 동의가 유효해야 효과가 돌아옵니다. 옛 서버의 필드 누락은 추가 권한이 아닙니다. Markdown을 읽거나 체크해도 앱 동의로 기록하지 않습니다. 승인된 v0.4 한국어 전문과 영어 번역을 공개 약관 문서에서 제공합니다. 앱은 서버 약관 판·동의 문구와 일치하는 동봉 전문만 읽기 전용으로 엽니다. 전문을 여는 것만으로 동의하지 않습니다.

### 보존 기간과 근거 접근

`retention_incomplete`는 마지막 정리 때 지우지 못한 만료 자료입니다. `persons`는 인물 목록에서도 빼지 못한 수, `runs`는 식별 실행 결과 수, `collections`는 만료 수집 수, `check_failed`는 끝내지 못한 정리 단계 수입니다. 기능을 끈 뒤 남은 조각을 알리는 `cleanup_incomplete`와 구분하십시오. 같은 수집이 양쪽에 나올 수 있으므로 **개수를 합산하지 마십시오**. 옛 서버의 필드 누락을 삭제 완료로 해석하지 마십시오. 정리는 서버 시작·식별 상태 조회·실행 준비 때 보통 10분, 미완료 정리가 있으면 30초 간격을 두고 처리합니다. 별도 만료 타이머가 아니며 진행 중인 실행은 끝난 뒤 정리합니다.

| 경로·기록 | 현재 동작 |
|---|---|
| `GET /api/v1/evidence/{id}` | 실행 기록이 없으면 `404 evidence_not_found`입니다. 앱 요청은 `face_safe`를 생략하거나 `app`으로 앱 화면 규칙을 따릅니다. `outbound`(옛 별칭 `identity`)는 외부 전송 규칙, `1`·`true`·`strict`은 감지한 얼굴·머리 자리를 모두 흐리는 규칙입니다. 계획을 읽지 못하거나 형식이 잘못되면 분류가 꺼져 있어도 항상 모두 흐립니다. |
| `GET /api/v1/runs/{run}/objects/{object}/crop.jpg` | 같은 방식 값을 사용합니다. 흐림이 필요하면 조각 가장자리의 얼굴까지 포함하여 원본 장면 전체를 흐린 뒤 자릅니다. 이제 조각을 무조건 거절하지 않고 지원합니다. 식별 조각은 저장된 실행 당시 설정과 현재 앱 설정 중 더 많이 흐리는 쪽을 따르며, 당시 설정이 없으면 모두 흐립니다. |
| MCP 그림 주소 | 근거의 `uri`·`url`, 개선·기록 안의 중첩 값을 포함한 `crop_uri`·`thumb_url`에 `face_safe=outbound`를 사용합니다. 주소를 해석할 때 쿼리를 유지하십시오. 이 전송 주소로 엄격한 EvidenceRef의 쿼리 없는 URI를 바꾸지 마십시오. 외부 전송 설정에 따라 엄격한 저장과 다른 그림이 나갈 수 있습니다. |
| 만료 수집 | 24시간이 지나면 지우지 못했어도 목록·상세·썸네일·확인에 나오지 않습니다. 상세·접근은 `404 collection_not_found`이며 실제 파일은 남아 정리가 필요할 수 있습니다. |
| 정리 감사 | `retention_purged.unlisted`는 잘못된 실행 목록 항목을 목록에서 뺀 **개수**이며 폴더 삭제 수가 아닙니다. `retention_runs_adopted.runs`는 다시 찾아 실행 목록에 넣은 식별 실행 수입니다. `retention_incomplete`는 새로 남은 자료·단계 오류를 기록하며 매 조회마다 같은 사건을 추가하지 않습니다. |

만료 결과 폴더는 먼저 실행 주소로 접근할 수 없는 이름으로 옮긴 뒤 삭제합니다. 남은 폴더는 다음 정리 대상으로 유지합니다. 계획을 읽을 수 없을 때 외부 근거 접근을 보수적으로 제한하는 것은 실제 식별 실행이었다는 증명이나 미상 자료를 지울 권한이 아닙니다.

### 추가 모델의 라이선스 확인과 예상 장치

`model_library.license_notice.ack.forms`가 광고한 object/list 확인은 고지의 `version`·`target`·실제 표시한 `text`의 UTF-8 SHA-256에 묶습니다. 같은 설치에서 내려받기 전/후 고지가 같은 동의 키를 쓰면 둘 다 목록에 넣습니다. 원문을 공백 정리·HTML 변환한 뒤 해시하지 마십시오. 네이티브는 현재 고지와 다시 대조하며, 광고가 없는 옛 서버에만 참거짓 확인을 사용합니다.

현행 2단계 서버는 라이선스의 참거짓 확인을 거절합니다. 같은 저장소/파일의 새 서버 고지는 예전 검색 카드 고지를 대신하며, 예전 확인을 지우고 카드 고지를 다시 끼우지 마십시오. 같은 키·판·글의 대상 없는 카드 고지는 대상에 묶인 고지로 대체하여 중복 확인을 피하되, 서로 다른 내려받기 전/후 조건은 유지하십시오. 앱은 ONNX와 실행 가능한 `safetensors` 후보 모두의 고지를 표시하고 확인을 묶을 수 있습니다. 현행 서버는 카피레프트·불명 라이선스의 safetensors 후보에도 내려받기 전 고지를 제공하고 묶인 확인을 요구합니다. ONNX와 달리 이 경로에서는 내려받은 파일 안의 라이선스 문구를 추가로 읽지 않습니다. 현행 예제는 `capabilities.current`·`capabilities.current_en`·`identity.terms_current`이며 옛 예제 이름은 보존합니다.

Hugging Face ONNX 등록에서 앱 네이티브 브리지 입력의 `file`을 생략해도 검색 카드의 기본 파일을 알면 앱은 서버에 해당 파일 이름을 명시해 전달합니다. 앱의 요청 작성 규칙이며 서버 API에서 `file`이 필수로 바뀌는 것은 아닙니다. 기본 파일을 모르면 목록의 첫 파일을 임의로 선택하지 마십시오. `onnx.more_files > 0`으로 검색 목록이 일부만 표시된 경우, 유효한 현재 기본 파일이 목록 밖에 있으면 보이는 후보로 추가하십시오. 해당 행의 크기는 검색 카드의 유한한 0 이상 `weights_mb`를 사용합니다. 유지된 다른 사용자 선택이 없을 때만 기본 파일을 선택 상태로 표시합니다.

`400 file_required`의 `details`는 `files`(처음 최대 12개), `more_files`(0 이상 정수), `default_file`(현재 기본 ONNX 파일 또는 `null`)을 제공합니다. 기본 파일이 목록 밖에 있으면 보이는 후보로 추가하되 검색 카드의 크기를 재사용하지 마십시오. 이 응답은 검색 카드보다 우선하며 빈 목록과 기본 파일 없음도 그대로 적용합니다. `files`만 주는 옛 서버의 목록도 우선하므로 빠진 검색 카드의 기본 파일을 다시 추가하지 마십시오. 이후 클래스·고지 응답에서도 현재 목록과 기본 파일을 유지하고, 받아들인 새 검색이나 서버·카드 문맥 변경 때 초기화하십시오. 이전 선택이 현재 보이는 후보에 없으면 직접 다시 선택할 때까지 등록을 차단합니다. 다른 파일의 확인을 재사용하지 마십시오. ONNX가 아닌 후보에서는 이전 ONNX 선택으로 현재 서버 고지의 표시 여부를 결정하지 않습니다.

`POST /api/v1/models/extra`의 `card_id` 설치에서 앱 네이티브는 저장한 후보의 `format`이 정확히 `onnx` 또는 `safetensors`일 때만 `expected_format`으로 전달합니다. 렌더러 입력에서는 이 칸을 받지 않으며, 형식을 모르는 후보는 생략합니다. 서버는 정확히 `onnx` 또는 `safetensors`를 허용하며, 호환성을 위해 생략과 `null`도 허용합니다. 그 밖의 값은 Hub에 연결하기 전에 `400 bad_request`로 거절합니다. 서버 파일(`path`) 등록에서는 무시합니다. 지원 형식을 검사한 다음 형식이 달라졌으면 파일 선택·이용 조건·클래스·내려받기 전에 `409 format_changed`로 거절합니다. 형식을 지정한 요청의 상세는 `{format, revision, expected_format}`이며, 이전 ONNX 파일명 검사의 상세는 `{format, revision}`입니다. 옛 서버는 새 칸을 무시합니다. 같은 형식의 판 변경은 기존 파일·고지 복구 절차를 유지합니다. 비동기 명령 실패도 이 오류를 기록하며 같은 명령 ID의 내용을 바꾸면 충돌하므로 앱은 명시적 요청마다 새 ID를 사용합니다.

`format_changed`에서는 앱 언어의 재검색 안내와 원래 서버 문장·코드·상세를 함께 표시하십시오. 옛 서버에서는 다른 파일의 고지를 현재 설치 요구에 합치지 마십시오. ONNX 고지의 파일은 선택한 ONNX 파일과 같아야 하며, safetensors 고지의 대상 파일은 `model.safetensors`여야 합니다. safetensors 후보에 ONNX 전용 `file_required` 또는 `labels_required`가 와도 새 검색을 안내합니다. 이러한 옛 서버 검사는 다른 형식의 설치가 오류 없이 성공하는 경우까지 감지하지 못합니다. 서버의 `expected_format` 검사가 해당 변경을 차단합니다.

등록한 ONNX의 `execution`은 `device: cuda|cpu|null`, `provider`, `basis: expected|unavailable`입니다. 서버의 실행기 목록으로 계산한 예상이며 모델을 실제로 실행한 증거가 아닙니다. 실제 장치는 실행의 노드 통계 `device`에서 확인하십시오. 없거나 무효인 정보로 CPU/GPU 사용을 단정하지 마십시오. 샘플 서버는 별도 등록부·ONNX 보관 폴더를 사용하므로 로컬 분석 서버의 등록 모델을 공유하지 않습니다.

### 얼굴 흐림 설정과 그림 전송

다섯 분류의 `true`는 **흐림 켜짐**이며 얼굴 공개 허용이 아닙니다. 네 분류는 기본으로 흐리고, 식별 실행에서 찾는 대상만 사람이 확인하도록 기본으로 보입니다.

| `identity.face_blur.categories` 키 | 범위 | 기본값 | 흐림을 끌 때 필요한 동의 |
|---|---|---|---|
| `app_others` | 앱에서 보는 식별 실행 그림의 다른 사람 | 흐림 | `face_unblur`(A-6) |
| `app_target` | 앱에서 보는 식별 실행 그림의 찾는 대상 | 보임 | 없음. `blur_target`과 같은 설정입니다. |
| `app_general` | 앱에서 보는 그 밖의 결과·조각, 기존 알람·녹화 분석·검수 그림 | 흐림 | `face_unblur`(A-6) |
| `out_identity` | 외부 도구로 보내는 식별 실행 그림·조각 | 흐림 | `face_unblur_identity_out`(A-7)과 서버가 제공한 확인 문구 |
| `out_general` | 그 밖의 외부 전송 그림: MCP·빠른 답·외부 비전 확인·개선·기존 자동 보정 | 흐림 | `face_unblur`(A-6) |

`GET /api/v1/identity`는 각 분류의 `blur`(현재 효과)·`stored_blur`(저장한 뜻)·`pending`·`consented_version`·`default`·`consent_key`·`typed`와 별도의 `needs_reconsent`·`detector_ready`를 제공합니다. 자료형과 알려진 분류를 검사하십시오. 옛 서버의 필드 누락으로 규칙이나 동의를 추정하지 마십시오. 흐림을 끈 뜻을 저장했어도 약관 판이 바뀌면 다시 동의할 때까지 실제로 흐립니다. 식별 기능의 재동의와 구분해 표시하십시오.

네이티브 관리 토큰으로 `POST /api/v1/identity/settings`에 바뀐 `face_blur` 분류와 `expected_settings_revision`만 보내십시오. 흐림을 켤 때는 동의가 필요 없고, 끌 때는 표의 동의가 필요합니다. `blur_target`도 보내면 `face_blur.app_target`과 같아야 합니다. 잘못된·빈 분류나 참거짓 이외 값은 `400 bad_request`입니다. 내부 저장 필드 `face_unblur_*`를 직접 보내거나 보류된 흐림 끄기를 조용히 다시 보내지 마십시오. `409 consent_required`는 `consent_key`·판·실제 문구를, A-7은 직접 입력 문구도 제공합니다. MCP는 이 관리 설정을 바꾸지 못합니다.

식별 근거는 실행 때 만든 사본이 현재 앱 규칙을 지킬 때만 그 사본을 보여 주며, 아니면 모두 흐린 사본을 보냅니다. 앱 흐림을 끈 설정은 그 뒤의 식별 실행부터 적용합니다. 다른 그림은 조회 시 현재 설정을 따릅니다. `out_identity: false`이면 찾는 대상이 보일 수 있는 앱 규칙 그림이 나가지만, 실행 당시 더 많이 흐린 설정을 우회하지는 않습니다. 계획 미상은 항상 모두 흐립니다.

그림 응답은 `X-Efantas-Face-Blur: all|partial|none`, `X-Efantas-Face-Blur-Rule`(`app_identity`·`app_general`·`out_identity`·`out_general`·`strict`·`unknown_run`), `Cache-Control: no-store`를 사용합니다. 설정이 바뀌면 같은 주소의 바이트가 달라지므로 이전 그림을 재사용하거나 주소로 현재 흐림을 추정하지 마십시오. 기존 `X-Efantas-Face-Safe: applied`는 모두 흐릴 때만 설정합니다. 안전 근거 저장은 계속 `face_safe=1`과 위의 증명 검사가 필요하며 앱 미리보기 머리로 원본 내보내기를 허용하지 마십시오. 쿼리 `0`·`false`·빈 값은 앱 방식이며 원본 우회가 아닙니다. `original` 등 지원하지 않는 값은 400입니다.

필요한 흐림을 제공하지 못하면 `409 face_safe_unavailable`, `details.reason: models_missing|anonymized_copy_missing|processing_failed`, `original_returned: false`를 반환합니다. 구체적 이유를 표시하고 흐리지 않는 방식으로 재시도하지 마십시오. 기존 그림 경로는 이유를 최상위 필드로 반환합니다. `detector_ready`가 false이면 명시적 다운로드 동의 후 `POST /api/v1/identity/models`에 `{"consent":{"download":true},"only":"detector"}`를 보내 약 0.2 MB의 MIT YuNet 감지 모델을 받도록 안내하십시오. 식별 모델 설치나 식별 켜기를 뜻하지 않습니다.

빠른 답 견적·외부 확인/개선 선택지·사람이 확인하는 선택지는 `face_blur: {applied, note}`를 제공합니다. 승인 전에 안내를 보이십시오. 머리 부위 속성을 읽지 못할 수 있습니다. 외부 흐림 규칙은 견적 ID에 포함되며 지난 견적은 다시 확인해야 합니다. 흐리는 빠른 답은 영상 파일 대신 장면을 보냅니다. 외부 확인·개선은 조각마다 규칙을 다시 확인하며 오류가 나면 그 조각은 보내지 않습니다. 로컬 비전 확인은 서버 내부 처리로 흐리지 않습니다. 기존 자동 보정은 외부 흐림이 켜져 있으면 알람 그림을 보내지 않습니다. 기존 알람·녹화 분석·검수 그림도 같은 앱·외부 전송·엄격한 흐림 방식을 따릅니다.

이 설정은 실시간 카메라·화면 미리보기, 기존 실시간 모니터, 서버 내부 모델 처리, 참조 얼굴·수집 후보·원래 입력 자료를 흐리지 않습니다. 감지한 얼굴과 이용 가능한 사람의 머리 상자가 대상이며 완전한 익명화를 보장하지 않습니다. 분석 서버의 다른 프로그램은 원본 입력이나 앱 규칙 그림에 직접 접근할 수 있습니다. MCP의 외부 전송 주소를 일반적인 파일 접근 통제로 해석하지 마십시오.

## 로컬 검사

```bash
python3 -m pip install -r tests/contracts/requirements.txt
python3 -B -m unittest discover -s tests/contracts -p 'test_*.py' -v
```

의존성이 있으면 설치를 생략하십시오. 모델·서버·외부 API는 호출하지 않습니다. `$id`는 `urn:efantas:contracts:v0:<종류>`입니다. 로컬 파일만 등록하고 미등록 참조를 거절하며 URN을 다운로드 URL로 바꾸지 마십시오. FormatChecker와 `Draft202012Validator.check_schema`로 블록 `params_schema`를 검사하십시오. 적재기는 [test_contracts.py](../../tests/contracts/test_contracts.py)입니다. 런타임도 같은 Schema를 사용하며 Python 타입을 별도 규격으로 만들지 마십시오.

| Schema 검사 | 실행 서비스 추가 검사 |
|---|---|
| 버전·필수/유형/미지 필드·음수 개수·확률 범위 | 역할/조건/노드/포트 ID 중복·참조 존재·집계/출력 역할 뜻 |
| 식 모양·기본 k·미확인 이유·판독 불가 글자 | 순환/단절·필수/중복 포트·유형 호환·BlockSpec 버전/params/모델/구현 |
| 파일 지문/실시간 세션·종료 결과/오류/시간 형태 | k/min_true와 조건 수·빈 필터·식 깊이/노드/본문 크기. 식을 코드로 실행하지 않습니다. |
| 상대 근거 API URI·호스트/쿼리/우회 금지 | 객체/부모/프레임/트랙의 입력/실행/세션 일치·다른 사람 관측 결합 금지 |
| 문서 구조 | 유효한 bbox·실제 시각/해상도·URI/근거/실행 ID·시간순서·전이·불변 지문·중복 명령·권한·기기/자원·복구 한도 |
| 문서 구조 | 등록 입력/근거 접근 권한. 근거를 연결 서버 API로만 해석하고 기기 파일 경로로 열지 않습니다. |

임의 그래프가 Schema를 통과해도 실행 가능하지는 않습니다. 이 검사는 형식/합성 예제 일관성을 확인합니다. HTTP 봉투·명령 요청 Schema는 서비스 계약이며 TaskSpec에 전송 메타데이터를 붙여 우회하지 마십시오. RunRecord `server_instance_id`는 실행 인스턴스에 고정합니다.

참고: [JSON Schema 조건부 검증](https://json-schema.org/understanding-json-schema/reference/conditionals), [로컬 참조 Registry](https://python-jsonschema.readthedocs.io/en/stable/referencing/).
