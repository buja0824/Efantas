[English](llm_compatibility.md) | [한국어](llm_compatibility.ko.md) | [日本語](llm_compatibility.ja.md)

# LLM 호환성 시험 기록

이 문서는 **Efantas에서 실제로 실행한 검사 기록**입니다. 일반적인 모델 성능 순위가 아닙니다. 원본은 `llm_verify.py`가 기록한 `deploy/pc_tools/llm_verified.json`입니다. 표의 확인일 이후 모델 제공 여부, 가격, 리비전, 설정이 바뀔 수 있습니다.

**기록 기준:** 마지막 측정 갱신은 **2026-10-12**이며 **외부 API 설정 20개·로컬 모델 15개**를 포함합니다. **2026-10-23**에 공개 표를 내부 생성 표·저장된 JSON과 대조했습니다. 이번 문서 갱신에서 모델·API를 새로 호출하지 않았습니다.

## 결과를 읽는 방법

| 등급 | 의미 |
|---|---|
| 호환 확인 | 해석 14/15 이상이며 모든 호환 검사를 통과했습니다 |
| 쓸 수 있음(일부 실패) | 사용할 수 있으나 일부 검사에 실패했습니다 |
| 권하지 않음 | 이 앱의 시험 작업에 충분한 결과를 얻지 못했습니다 |
| 실패(연결·형식) | 연결 또는 응답 형식에 문제가 있었습니다 |

해석 검사는 `tasks/eval_interpret.py`로 자연어 작업 요청 15문장을 시험합니다. 호환 검사는 실제 운영의 `llm_compat.py` 경로로 질의 컴파일, 알람 보고, 로그 대화, 주기 종합, 모델 선택을 확인합니다. 로컬 모델은 기기 내 경보 검사도 수행합니다. 같은 모델도 리비전과 설정에 따라 1~2문장의 결과가 달라질 수 있습니다.

## 제공업체를 설정하십시오

`.env`의 `LLM_PROVIDER`를 `openai`, `gemini`, `anthropic` 중 하나로 설정하십시오. 모델 변수가 없을 때의 기록된 기본값은 각각 `gpt-6-luna`, `gemini-3.8-flash`, `claude-haiku-5-5`입니다. 세 업체 모두 OpenAI 호환 Chat Completions 요청 경로를 사용하며 `llm_router.adapt_body`가 업체별 차이를 처리합니다.

## 외부 API 결과

비용은 **기록 당시의 해석 1건 추정치**입니다. 현재 가격 안내가 아닙니다. 평균은 해석 평균 시간입니다. 아래 표를 펼쳐 검사 기록을 비교하십시오.

<details>
<summary>외부 API 측정표 펼치기</summary>

| 업체 | 모델 | 설정 | 해석(15) | 평균 | 호환 | 해석 1건 비용 | 등급 | 확인일 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| anthropic | `claude-haiku-5-5` | - | 15/15 | 3.4s | 13/13 | $0.00149 | 호환 확인 | 2026-10-12 |
| anthropic | `claude-opus-5-5` | - | 15/15 | 4.0s | 13/13 | $0.02039 | 호환 확인 | 2026-10-09 |
| anthropic | `claude-sonnet-4-6` | - | 15/15 | 5.2s | 13/13 | $0.01430 | 호환 확인 | 2026-10-09 |
| anthropic | `claude-sonnet-5-5` | - | 15/15 | 2.6s | 13/13 | $0.00978 | 호환 확인 | 2026-10-09 |
| gemini | `gemini-3.1-pro-preview` | 추론 low | 15/15 | 5.8s | 13/13 | $0.01073 | 호환 확인 | 2026-10-09 |
| gemini | `gemini-3.5-flash` | 추론 low | 15/15 | 2.0s | 13/13 | $0.00582 | 호환 확인 | 2026-10-09 |
| gemini | `gemini-3.6-flash` | 추론 low | 15/15 | 2.1s | 13/13 | $0.00551 | 호환 확인 | 2026-10-12 |
| gemini | `gemini-3.7-flash` | 추론 low | 15/15 | 3.0s | 13/13 | $0.00242 | 호환 확인 | 2026-10-09 |
| gemini | `gemini-3.8-flash` | 추론 low | 15/15 | 3.1s | 13/13 | $0.00246 | 호환 확인 | 2026-10-09 |
| gemini | `gemini-3.8-flash` | 추론 none | 15/15 | 3.2s | 13/13 | $0.00254 | 호환 확인 | 2026-10-09 |
| openai | `gpt-5.4-mini` | - | 15/15 | 1.3s | 13/13 | $0.00117 | 호환 확인 | 2026-10-09 |
| openai | `gpt-5.5` | - | 15/15 | 3.6s | 13/13 | $0.01104 | 호환 확인 | 2026-10-09 |
| openai | `gpt-5.6-luna` | - | 15/15 | 3.3s | 13/13 | $0.00049 | 호환 확인 | 2026-10-12 |
| openai | `gpt-6-luna` | - | 15/15 | 2.9s | 13/13 | $0.00019 | 호환 확인 | 2026-10-12 |
| gemini | `gemini-3.1-flash-lite` | 추론 low | 14/15 | 2.1s | 13/13 | $0.00125 | 호환 확인 | 2026-10-09 |
| gemini | `gemini-3.5-flash-lite` | 추론 low | 14/15 | 1.6s | 13/13 | $0.00154 | 호환 확인 | 2026-10-12 |
| gemini | `gemini-3-flash-preview` | 추론 low | 15/15 | 2.3s | 12/13 (summary 0/1) | $0.00194 | 쓸 수 있음(일부 실패) | 2026-10-09 |
| openai | `gpt-5-mini` | - | 14/15 | 5.1s | 12/13 (report 2/3) | $0.00158 | 쓸 수 있음(일부 실패) | 2026-10-09 |
| openai | `gpt-5.4-nano` | - | 13/15 | 1.8s | 13/13 | $0.00040 | 쓸 수 있음(일부 실패) | 2026-10-09 |
| gemini | `gemini-2.5-flash` | 추론 low | 0/15 | 0.4s | 0/13 (query_compile 0/5, report 0/3, server_chat 0/2, summary 0/1, model_pick 0/2) — HTTPError: HTTP 404: This model models/gemini-2.5-flash is no longer available to new user | $0.00000 | 실패(연결·형식) | 2026-10-09 |

</details>

## 로컬 모델(llama.cpp)

<details>
<summary>로컬 측정표 펼치기</summary>

| 모델 | 파일 | 라이선스 | 해석(15) | 평균 | 호환 | 속도 | GPU 메모리 | 등급 | 확인일 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Gemma 4 12B (QAT) | `google/gemma-4-12B-it-qat-q4_0-gguf` | apache-2.0 | 15/15 | 2.8s | 14/14 | 92.2 tok/s | 7.7GB | 호환 확인 | 2026-10-09 |
| Ministral 3 14B | `mistralai/Ministral-3-14B-Instruct-2512-GGUF` | apache-2.0 | 15/15 | 3.2s | 14/14 | 88.8 tok/s | 9.2GB | 호환 확인 | 2026-10-09 |
| Qwen3 14B | `Qwen/Qwen3-14B-GGUF` | apache-2.0 | 15/15 | 2.3s | 14/14 | 84.3 tok/s | 9.8GB | 호환 확인 | 2026-10-09 |
| Qwen3.5 9B | `unsloth/Qwen3.5-9B-GGUF` | apache-2.0 | 15/15 | 1.4s | 14/14 | 129.6 tok/s | 5.6GB | 호환 확인 | 2026-10-09 |
| Qwen3.6 35B-A3B | `ggml-org/Qwen3.6-35B-A3B-GGUF` | apache-2.0 | 15/15 | 1.4s | 14/14 | 165.7 tok/s | 19.6GB | 호환 확인 | 2026-10-09 |
| Qwen3.8 27B | `ggml-org/Qwen3.8-27B-GGUF` | apache-2.0 | 15/15 | 7.1s | 14/14 | 39.0 tok/s | 18.2GB | 호환 확인 | 2026-10-09 |
| Gemma 4 26B-A4B | `ggml-org/gemma-4-26B-A4B-it-GGUF` | apache-2.0 | 14/15 | 1.5s | 14/14 | 176.7 tok/s | 14.7GB | 호환 확인 | 2026-10-09 |
| Ministral 3 8B | `mistralai/Ministral-3-8B-Instruct-2512-GGUF` | apache-2.0 | 14/15 | 2.0s | 14/14 | 140.4 tok/s | 6.2GB | 호환 확인 | 2026-10-09 |
| gpt-oss 20b | `ggml-org/gpt-oss-20b-GGUF` | apache-2.0 | 14/15 | 0.9s | 14/14 | 230.0 tok/s | 11.5GB | 호환 확인 | 2026-10-09 |
| Gemma 4 E4B (QAT) | `google/gemma-4-E4B-it-qat-q4_0-gguf` | apache-2.0 | 15/15 | 1.8s | 13/14 (query_compile 4/5) | 181.1 tok/s | 3.4GB | 쓸 수 있음(일부 실패) | 2026-10-09 |
| Qwen3 8B | `Qwen/Qwen3-8B-GGUF` | apache-2.0 | 14/15 | 1.3s | 13/14 (query_compile 4/5) | 158.1 tok/s | 6.0GB | 쓸 수 있음(일부 실패) | 2026-10-09 |
| Qwen2.5 7B Instruct | `Qwen/Qwen2.5-7B-Instruct-GGUF` | apache-2.0 | 13/15 | 1.1s | 12/14 (query_compile 3/5) | 162.7 tok/s | 5.1GB | 쓸 수 있음(일부 실패) | 2026-10-09 |
| Qwen3.5 4B | `unsloth/Qwen3.5-4B-GGUF` | apache-2.0 | 11/15 | 1.4s | 12/14 (report 2/3, summary 0/1) | 209.0 tok/s | 3.4GB | 권하지 않음 | 2026-10-09 |
| Qwen3 4B | `Qwen/Qwen3-4B-GGUF` | apache-2.0 | 9/15 | 1.6s | 12/14 (query_compile 4/5, summary 0/1) | 240.3 tok/s | 4.0GB | 권하지 않음 | 2026-10-09 |
| Qwen2.5 1.5B Instruct | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` | apache-2.0 | 7/15 | 0.9s | 8/14 (query_compile 1/5, server_chat 1/2, model_pick 1/2) | 445.4 tok/s | 1.6GB | 권하지 않음 | 2026-10-09 |

</details>

## 측정 조건

- 비용은 공개 단가와 응답 토큰 수를 곱한 추정치입니다. **2026-10-09 단가**를 사용했으며 luna 모델 두 개는 **2026-10-12 단가**를 사용했습니다.
- 로컬 측정 장치는 **RTX 4090**, **llama.cpp b11499**, **ctx 8192**입니다. GPU 메모리와 토큰 속도는 해당 환경의 측정값이며 최소 하드웨어 요구사항이 아닙니다.
- 해석 1건 비용은 15문장을 연속 실행한 값입니다. OpenAI는 반복된 안내문 입력에 캐시 단가를 적용할 수 있습니다(응답의 `cached_tokens`). 따라서 개별 요청을 간헐적으로 보내면 비용이 더 높을 수 있습니다. `gpt-6-luna`의 캐시 미적용 추정치는 **2026-10-12** 실측 토큰 수 기준 건당 약 **$0.0008**입니다.

표의 모델 ID, 점수, 시간, 메모리, 비용 추정치, 날짜, 오류 원문은 기존 기록을 유지합니다. 검사 통과가 다른 입력에서의 작업 정확도를 보장하지 않습니다.
