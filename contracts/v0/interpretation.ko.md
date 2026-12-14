[English](interpretation.md) | [한국어](interpretation.ko.md) | [日本語](interpretation.ja.md)

# 해석과 되묻기 보조 계약

**시작 순서:** 저장된 질문·선택지 ID를 보내기 전에 되묻기 능력을 확인하십시오. 이 필드는 `/api/v1` 응답 자료와 해석 요청 본문에 속합니다. 엄격한 v0 TaskSpec·PlanSpec·RunRecord·Data Schema를 확장하지 않으며 저장 문서 지문을 변경해서는 안 됩니다. 공통 불변 규칙은 [계약 개요](README.ko.md)를 확인하십시오.

## 능력과 호환성

`GET /api/v1/capabilities`는 `data.interpretation.clarification`을 제공합니다.

```json
{
  "version": 1,
  "choices": true,
  "request_fields": ["clarification_id", "option_id", "reply"],
  "ttl_s": 86400,
  "reply_max_chars": 500,
  "follow_up_marker": "추가 설명",
  "origin_values": ["server", "model"],
  "reason_values": {
    "server": ["unused_role", "interpretation_incomplete"],
    "model": ["ambiguous_request", "inexpressible_request"]
  },
  "errors": [
    "clarification_id_required", "clarification_id_invalid", "option_id_invalid",
    "clarification_answer_required", "clarification_not_found", "clarification_expired",
    "clarification_mismatch", "clarification_option_not_found", "reply_too_long"
  ]
}
```

정수 `version: 1`과 boolean `choices: true`일 때만 ID 답변을 허용합니다. 응답에도 유효한 질문 ID와 선택지가 있어야 합니다. 선언이 없거나 잘못됐거나 지원하지 않는 경우, 또는 응답에 저장 ID가 없으면 기존 `options: string[]`와 자유 문장 `reply` 경로를 사용하십시오. 능력 선언이나 제안 선택지가 실행 동의를 부여하거나 다음 요청을 시작하지는 않습니다.

## 되묻기 응답

해석 요청 `POST /api/v1/tasks`의 HTTP 200 응답에는 다음 내용이 포함될 수 있습니다.

```json
{
  "clarification": {
    "question": "Continue without this condition, or rewrite the request?",
    "options": ["조건 없이 진행"],
    "origin": "server",
    "reason": "interpretation_incomplete",
    "clarification_id": "clar_0123456789abcdef01234567",
    "choices": [{"option_id": "opt_0123456789ab", "label": "Continue without the condition"}]
  }
}
```

설명용 일부 자료이며 전체 응답 예제나 단독으로 유효한 명령이 아닙니다. ID는 `clar_` 뒤 소문자 16진수 24자, `opt_` 뒤 소문자 16진수 12자입니다. 끝 개행은 허용하지 않습니다. 서버가 질문을 저장하지 못하면 능력 선언이 있어도 `clarification_id`와 `choices`를 모두 생략합니다.

`question`과 `choices[].label`은 서버가 작성했으면 요청 언어를 따릅니다. 모델이 작성한 글은 생성 언어를 유지합니다. 구형 클라이언트가 선택지를 `reply`로 보낼 수 있도록 legacy `options`는 한국어 서버 선택지 등을 포함한 원래 뜻·글을 유지합니다. 비어 있거나 중복된 선택지는 `choices`에서 제거하므로 두 배열을 위치로 연결하지 마십시오. `option_id`로 식별하고 표시 이름을 이스케이프하십시오.

`origin`과 `reason`은 서버의 범위 질문과 모델 질문을 구분합니다. 기존 `readiness.reasons[].code`는 호환성을 유지하므로 서버 `unused_role`에도 `inexpressible_request`가 있을 수 있습니다. 글이나 이 readiness 코드로 출처를 추측하지 마십시오. 없거나 알 수 없는 출처는 일반 안내로 유지하십시오.

## 답변 요청과 문맥

**원래** `text`, `input_id`, `selection`, `example`, `identity` 문맥을 다시 보내십시오. 현재 `clarification_id`, 선택한 `option_id`, 선택적인 사용자 추가 `reply`를 더하십시오. 번역된 표시 이름을 선택지의 뜻으로 보내지 마십시오. 선택지 ID가 없다면 `clarification_id`와 비어 있지 않은 `reply`가 자유 답변입니다.

서버는 앞뒤 공백을 정리한 원문·입력 ID·selection·example·identity에 질문을 묶습니다. 빈 문자열 identity와 생략한 identity는 같습니다. 선택한 `llm` 프로필은 이 문맥에 포함되지 않으므로 바꿀 수 있습니다. 두 번째 질문에도 원래 요청과 두 번째 질문의 ID를 사용하십시오. 이전 답은 자동 누적되지 않습니다.

서버는 저장한 원래 선택지 뜻을 해석 입력에 붙이고 그 뒤에 사용자 추가 글을 붙입니다. 원래 선택지나 번역 이름을 `reply`로 되풀이해도 같은 답을 두 번 넣지 않습니다. 추가 글과 결합한 뜻에는 서버의 500자 규칙이 적용됩니다. 추가 글 없는 긴 선택지에는 기존 잘라내기 규칙을 유지합니다. 앱은 표시 이름에서 뜻을 재구성하지 않습니다.

ID는 번역 글이나 표시 순서가 아니라 원래 질문·선택지의 뜻과 문맥을 사용합니다. 저장된 같은 서버 질문은 언어가 바뀌어도 ID를 유지할 수 있습니다. 같은 요청에 대한 새 모델 응답은 다른 질문·ID나 완성 작업을 만들 수 있습니다. 다른 ID는 새 질문입니다. 같은 유효 ID이며 입력·요청·참조·선택 문맥이 같을 때만 선택과 추가 글을 유지하십시오. 표시 전용 새로고침은 새 동의를 부여하지 않습니다. 명시적 새 요청 제출은 기존 절차에 따라 이전 실행 승인을 해제합니다.

## 해석 성공

답이 붙었다면 HTTP 201 응답에 `interpretation.reply: {text, clarification_id?, option_id?, label?}`가 있습니다. `text`는 공백·길이 처리 뒤 실제로 붙인 답이며 `label`은 현재 언어의 선택지 이름입니다. legacy 답에도 `{text}`가 있습니다. 이 기록은 변경하지 않은 `task.request`와 분리해 표시하십시오. 저장 요청의 `추가 설명` 표지를 파싱하거나 번역하지 마십시오.

## 해석 전 오류

| HTTP | 코드 | 클라이언트 동작 |
|---|---|---|
| 400 | `clarification_id_required` | 질문 ID 없이 선택지 ID를 보낸 클라이언트 결함입니다. 자동 재시도하지 마십시오. |
| 400 | `clarification_id_invalid`, `option_id_invalid` | 잘못된 ID를 거절하십시오. 표시 이름에서 ID를 복원하지 마십시오. |
| 400 | `clarification_answer_required` | 선택지를 고르거나 답을 입력하도록 안내하십시오. |
| 404 | `clarification_not_found` | 오래된 답 연결을 버리고 ID 없이 원래 요청을 명시적으로 다시 해석하도록 안내하십시오. |
| 409 | `clarification_expired`, `clarification_mismatch` | 같은 명시적 원문 재해석 경로를 제공하십시오. 자동 재전송하지 마십시오. |
| 400 | `clarification_option_not_found` | 응답의 선택지를 다시 표시하십시오. |
| 400 | `reply_too_long` | 추가 글을 줄이도록 안내하십시오. |

서버는 질문 ID보다 입력을 먼저 검사합니다. 입력이 없으면 HTTP 404 `input_not_found`입니다. 만료 기록이 조회 전에 정리되면 `clarification_not_found`가 될 수 있습니다. 기록 없음과 만료에는 같은 명시적 복구를 제공하십시오. TTL 집행은 서버 담당이며 클라이언트 시각으로 추측하지 마십시오. 로컬에서 무효·오래된 문맥으로 ID 요청을 보내지 마십시오.

## 해석 진단과 언어

서버 경고·repairs·준비 문구·서버 작성 미표현 부분은 요청 언어를 따릅니다. 사용자·모델 원문, Schema 진단, 노드·포트·유형 이름과 저장 의미 필드를 앱에서 다시 쓰지 마십시오. `details.errors[]`는 `kind`를 먼저 확인하십시오. 값은 `json`, `shape`, `schema`, `semantic`이며 semantic에만 `code`가 있습니다. Schema 항목에는 `path`와 검사기의 영어 원문이 남을 수 있습니다. `details.issues[]`는 `code`를 사용하며 그래프 전체 문제에는 `path`가 없을 수 있습니다. `bad_params`·포트 진단도 원문이 남을 수 있습니다. 문장 언어로 오류를 분류하지 마십시오.

생성 언어 정책·원본 지문·남은 번역 범위는 [앱 언어](app-language.ko.md)에 정의합니다. 되묻기는 분석 실행이 아닙니다. 이 필드가 모델 준비·계획 검토·외부 전송 동의·명령 접수 확인을 면제하지 않습니다.
