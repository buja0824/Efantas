[English](assistant.md) | [한국어](assistant.ko.md) | [日本語](assistant.ja.md)

# 로컬 어시스턴트와 현재 장면 분석

로컬 어시스턴트를 연결하거나 실시간 세션의 한 장면을 분석할 때 이 계약을 사용하십시오. 이 HTTP 보조 기록은 엄격한 v0 TaskSpec·PlanSpec·RunRecord·Data·Evidence Schema를 변경하지 않습니다.

**시작 순서:** `GET /api/v1/capabilities`에서 지원 범위와 서버 식별을 확인한 뒤 사용자가 로컬 채팅 또는 분석을 선택하도록 하십시오. [계약 개요](README.ko.md)와 [언어 계약](app-language.ko.md)도 확인하십시오.

## 로컬 어시스턴트

| 단계 | 클라이언트 준수 사항 |
|---|---|
| 지원 확인 | `data.assistant`를 읽으십시오. 계약·인스턴스·지원 여부를 확인할 수 없으면 로컬 대화를 보내지 마십시오. `supported`, `ready`, `state`, `starts_on_request`, `target`, `model`을 구분하십시오. 준비 상태는 정확도가 아닙니다. |
| 전송 | `POST /api/v1/assistant/messages`는 Claude Messages 형태의 `system/messages/tools`와 필수 `expected_server_instance_id`를 받습니다. 명시적 로컬 채팅·분석 선택은 연결 서버의 모델을 사용하며 외부 키나 클라우드 자동 전환을 사용하지 않습니다. |
| 수신 | v1 봉투의 인스턴스를 확인한 뒤 `data`를 Claude 응답으로 읽으십시오. `tool_use`는 실행 완료가 아닙니다. 읽기 도구에는 제한된 앱 문맥만 제공하고 제안에는 기존 클릭·동의·검토 절차를 적용하십시오. |
| 도구 결과 반환 | 한 차례에서 `guide_analysis_step` / `propose_app_action`만 사용했다면 `tool_choice: {type: none}`을 사용하십시오. 읽기 도구가 섞였으면 `auto`를 사용하십시오. 같은 제안 반복으로 회전 상한을 소모하지 마십시오. |
| 제한 적용 | 서버 `limits`와 실제 모델 문맥의 더 작은 제한을 사용하십시오. 기본 상한은 UTF-8 65,536바이트·24메시지·전체 20,000자·출력 1,024토큰이며 동시 요청은 하나입니다. 전송 제한은 `limits.client_timeout_s` 이상이어야 합니다. 기본값은 180초입니다. |

한국어를 포함한 이력 축소에는 시스템 글과 도구 정의의 고정 비용을 고려하십시오. `tool_use`와 대응 `tool_result`를 같은 완전한 차례에 보존하십시오. 422 문맥 오류에는 오래된 완전한 차례를 덜고 제한적으로 재시도하십시오. 일반 실패나 전송 여부가 불확실한 요청을 반복하지 마십시오.

서버는 대화 본문 대신 사용량·시간·도구 이름 메타데이터를 저장합니다. 앱 이력은 로컬 프로필 정책을 따릅니다. 로컬 서버가 답해도 사용자가 선택한 MCP 조회는 별도입니다.

앱 취소는 연결을 끊고 늦은 응답을 무시합니다. 취소 접수가 서버의 즉시 종료를 증명하지는 않습니다. 준비 슬롯 취소와 관측 오류의 능력 표시는 서버 계약 확인이 더 필요합니다.

## 요청 원문과 한계 보존

되묻기 답은 `reply`로 보내십시오. 원문에 `추가 설명`을 붙여 대체 요청을 만들지 마십시오. `inexpressible_request`는 현재 표현 범위 밖, `interpretation_incomplete`는 원문 낱말의 조건 누락이며 일반 모호함과 구분하십시오.

`interpretation.unexpressed`, `request_part_not_expressed` 경고, 계획 `quality.scope`를 요청 확인·계획 검토·최종 답 가까이에 표시하십시오. 조건을 명시적으로 제거했어도 그 조건을 완료했다고 안내하지 마십시오. 검사는 알려진 어휘와 색 낱말을 다루며 모든 관계·색의 대상 연결·어휘 밖 속성을 보장하지 않습니다. `capabilities.not_expressible`과 [되묻기 계약](interpretation.ko.md)을 확인하십시오.

## 현재 장면과 인쇄 글자 읽기

| 블록·필드 | 보존할 의미 |
|---|---|
| `source.session_frame` | 동의하고 켠 세션의 현재 장면 한 장입니다. 기존 사진 블록이 `frame`을 받습니다. 기본 계획은 3초보다 오래된 프레임을 거절합니다. 실제 계획의 `max_age_s`를 사용하십시오. |
| `frame_index`, `pts_s`, `captured_at` | 세션 프레임 번호·세션 시간·촬영 시각을 보존하십시오. 사진의 0번 프레임이나 계속 갱신되는 결과로 표시하지 마십시오. |
| `e0`, `e1` | 촬영 원본과 상자 표시 근거입니다. 성공한 실행의 근거만 표시하십시오. 실패·취소한 프레임은 현재 근거가 아닙니다. |
| `detect.text` | 사진·현재 장면의 글자 줄을 찾습니다. `objects`는 글자 줄이며 `ocr.text`가 읽습니다. 선택 입력 `parents`가 있으면 명시적 부모를 보존하십시오. |
| 글자 관측 | 객체별 `read` / `unreadable`, 문자열·점수·이유를 표시하십시오. predicate 없는 읽기도 결과입니다. 모든 자식 글자를 번호판이라 부르지 마십시오. |
| 부모 모호함 | `detection.parent_ref`가 없을 수 있습니다. 부모를 만들지 말고 `parent_ambiguous` / unknown을 보존하십시오. |
| 부모·자식 조건 | `object_ref`의 역할에 따라 부모 predicate/attribute와 자식 글자 판정을 구분하십시오. 아님·모름인 부모가 사라진 것처럼 표시하지 마십시오. |
| 추가 포트 | `output.answer`: 선택 `predicates`, `attributes`; `output.matches`: 선택 `parents`, `parent_predicates`; `predicate.text`: 선택 `objects`, `join_by_parent`입니다. v0 유형과 이름 기반 연결을 유지하십시오. |

`output.role_id`는 장면의 `text`, 물건에 붙은 `text`, 차량의 `plate`일 수 있습니다. 글자가 적힌 물건을 찾으면 **부모 역할**을 출력하십시오. 또렷한 인쇄 글자를 지원하며 꾸민 간판·작은 글자·뜻 풀이·영상 전체 OCR을 보장하지 않습니다. 지원 문자와 한계는 `capabilities.reading`과 계획 품질을 확인하십시오.

## 준비와 언어

`person_reid`는 선택 항목입니다. `model`이 카드 조회 없이 라이선스·크기·상업 이용 상태·출처·revision을 직접 제공할 수 있습니다. 같은 영상·세션에서 사람 트랙 조각을 잇는 기능이며 실명 식별·영상 간 신원 확인이 아닙니다.

`Accept-Language`, `Content-Language`, `GET /api/v1/languages`에서 언어·방향·번역자·검수·이관 정보를 사용하십시오. Qt 시스템 언어 대신 선택한 앱 언어를 명시하십시오. 서버 선언은 전체 번역 완료를 뜻하지 않습니다. 현재 앱 선택은 영어·한국어이며 일본어·중국어 간체 UI는 후속입니다. 문서 번역으로 해당 UI 언어가 켜지지는 않습니다.

확정한 **v0.4** 한국어 약관과 영어 번역은 제14조에 따라 한국어를 기준 원문으로 둡니다. 일본어는 읽기 안내입니다. 문서로 동의를 대신하거나 추정하지 말고 연결한 서버의 실제 문구·버전과 제공된 `typed_confirms`를 사용하십시오. 서버 작성 어시스턴트 오류, 번역 대상 `error.details.problems`, 준비 실패의 `error.details.message/action`, 어시스턴트 능력 메모는 요청 언어를 따릅니다. 코드·HTTP 상태·재시도 분류·자료 값·고정 모델 지시문·생성 답변은 별도입니다. 비 v1 로컬 LLM 관리·백그라운드 준비 문구·접근 정책 403 응답은 이 번역 범위 밖입니다. [앱 언어](app-language.ko.md)를 확인하십시오.
