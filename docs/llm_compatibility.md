[English](llm_compatibility.md) | [한국어](llm_compatibility.ko.md) | [日本語](llm_compatibility.ja.md)

# Tested LLM compatibility

These are **recorded Efantas checks**, not a general model leaderboard. The source of record is `deploy/pc_tools/llm_verified.json`, written by `llm_verify.py`. Model availability, prices, revisions, and settings may change after the listed test dates.

**Record snapshot:** last measurement update **2026-10-12**, covering **20 cloud configurations and 15 local models**. The public tables were checked against the generated internal table and saved JSON on **2026-10-23**; this documentation update did not make new model/API calls.

## Read the results

| Rating | Meaning |
|---|---|
| Verified | Interpretation score of at least 14/15, with every compatibility check passing |
| Usable (partial failures) | Can be used, but some checks failed |
| Not recommended | Insufficient results for this application's tested tasks |
| Failed (connection/format) | Connection or response-format failure |

Interpretation uses 15 natural-language task requests through `tasks/eval_interpret.py`. Compatibility uses the operational `llm_compat.py` paths for query compilation, alarm reports, log chat, periodic summaries, and model selection; local models also run the on-device alert check. Revisions/settings can change results by 1–2 requests for the same model.

## Configure a provider

Set `.env` `LLM_PROVIDER` to `openai`, `gemini`, or `anthropic`. When no model variable is supplied, the recorded defaults are `gpt-6-luna`, `gemini-3.8-flash`, and `claude-haiku-5-5`, respectively. All three use the OpenAI-compatible Chat Completions request path; `llm_router.adapt_body` handles provider differences.

## Cloud API results

All costs below are **historical estimates per interpretation request**, not current price quotes. “Mean” is the average interpretation time. Expand the table to compare the recorded checks.

<details>
<summary>Show cloud API measurements</summary>

| Provider | Model | Setting | Interpretation (15) | Mean | Compatibility | Cost/request | Rating | Test date |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| anthropic | `claude-haiku-5-5` | - | 15/15 | 3.4s | 13/13 | $0.00149 | Verified | 2026-10-12 |
| anthropic | `claude-opus-5-5` | - | 15/15 | 4.0s | 13/13 | $0.02039 | Verified | 2026-10-09 |
| anthropic | `claude-sonnet-4-6` | - | 15/15 | 5.2s | 13/13 | $0.01430 | Verified | 2026-10-09 |
| anthropic | `claude-sonnet-5-5` | - | 15/15 | 2.6s | 13/13 | $0.00978 | Verified | 2026-10-09 |
| gemini | `gemini-3.1-pro-preview` | reasoning low | 15/15 | 5.8s | 13/13 | $0.01073 | Verified | 2026-10-09 |
| gemini | `gemini-3.5-flash` | reasoning low | 15/15 | 2.0s | 13/13 | $0.00582 | Verified | 2026-10-09 |
| gemini | `gemini-3.6-flash` | reasoning low | 15/15 | 2.1s | 13/13 | $0.00551 | Verified | 2026-10-12 |
| gemini | `gemini-3.7-flash` | reasoning low | 15/15 | 3.0s | 13/13 | $0.00242 | Verified | 2026-10-09 |
| gemini | `gemini-3.8-flash` | reasoning low | 15/15 | 3.1s | 13/13 | $0.00246 | Verified | 2026-10-09 |
| gemini | `gemini-3.8-flash` | reasoning none | 15/15 | 3.2s | 13/13 | $0.00254 | Verified | 2026-10-09 |
| openai | `gpt-5.4-mini` | - | 15/15 | 1.3s | 13/13 | $0.00117 | Verified | 2026-10-09 |
| openai | `gpt-5.5` | - | 15/15 | 3.6s | 13/13 | $0.01104 | Verified | 2026-10-09 |
| openai | `gpt-5.6-luna` | - | 15/15 | 3.3s | 13/13 | $0.00049 | Verified | 2026-10-12 |
| openai | `gpt-6-luna` | - | 15/15 | 2.9s | 13/13 | $0.00019 | Verified | 2026-10-12 |
| gemini | `gemini-3.1-flash-lite` | reasoning low | 14/15 | 2.1s | 13/13 | $0.00125 | Verified | 2026-10-09 |
| gemini | `gemini-3.5-flash-lite` | reasoning low | 14/15 | 1.6s | 13/13 | $0.00154 | Verified | 2026-10-12 |
| gemini | `gemini-3-flash-preview` | reasoning low | 15/15 | 2.3s | 12/13 (summary 0/1) | $0.00194 | Usable (partial failures) | 2026-10-09 |
| openai | `gpt-5-mini` | - | 14/15 | 5.1s | 12/13 (report 2/3) | $0.00158 | Usable (partial failures) | 2026-10-09 |
| openai | `gpt-5.4-nano` | - | 13/15 | 1.8s | 13/13 | $0.00040 | Usable (partial failures) | 2026-10-09 |
| gemini | `gemini-2.5-flash` | reasoning low | 0/15 | 0.4s | 0/13 (query_compile 0/5, report 0/3, server_chat 0/2, summary 0/1, model_pick 0/2) — HTTPError: HTTP 404: This model models/gemini-2.5-flash is no longer available to new user | $0.00000 | Failed (connection/format) | 2026-10-09 |

</details>

## Local models (llama.cpp)

<details>
<summary>Show local measurements</summary>

| Model | File | License | Interpretation (15) | Mean | Compatibility | Speed | GPU memory | Rating | Test date |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Gemma 4 12B (QAT) | `google/gemma-4-12B-it-qat-q4_0-gguf` | apache-2.0 | 15/15 | 2.8s | 14/14 | 92.2 tok/s | 7.7GB | Verified | 2026-10-09 |
| Ministral 3 14B | `mistralai/Ministral-3-14B-Instruct-2512-GGUF` | apache-2.0 | 15/15 | 3.2s | 14/14 | 88.8 tok/s | 9.2GB | Verified | 2026-10-09 |
| Qwen3 14B | `Qwen/Qwen3-14B-GGUF` | apache-2.0 | 15/15 | 2.3s | 14/14 | 84.3 tok/s | 9.8GB | Verified | 2026-10-09 |
| Qwen3.5 9B | `unsloth/Qwen3.5-9B-GGUF` | apache-2.0 | 15/15 | 1.4s | 14/14 | 129.6 tok/s | 5.6GB | Verified | 2026-10-09 |
| Qwen3.6 35B-A3B | `ggml-org/Qwen3.6-35B-A3B-GGUF` | apache-2.0 | 15/15 | 1.4s | 14/14 | 165.7 tok/s | 19.6GB | Verified | 2026-10-09 |
| Qwen3.8 27B | `ggml-org/Qwen3.8-27B-GGUF` | apache-2.0 | 15/15 | 7.1s | 14/14 | 39.0 tok/s | 18.2GB | Verified | 2026-10-09 |
| Gemma 4 26B-A4B | `ggml-org/gemma-4-26B-A4B-it-GGUF` | apache-2.0 | 14/15 | 1.5s | 14/14 | 176.7 tok/s | 14.7GB | Verified | 2026-10-09 |
| Ministral 3 8B | `mistralai/Ministral-3-8B-Instruct-2512-GGUF` | apache-2.0 | 14/15 | 2.0s | 14/14 | 140.4 tok/s | 6.2GB | Verified | 2026-10-09 |
| gpt-oss 20b | `ggml-org/gpt-oss-20b-GGUF` | apache-2.0 | 14/15 | 0.9s | 14/14 | 230.0 tok/s | 11.5GB | Verified | 2026-10-09 |
| Gemma 4 E4B (QAT) | `google/gemma-4-E4B-it-qat-q4_0-gguf` | apache-2.0 | 15/15 | 1.8s | 13/14 (query_compile 4/5) | 181.1 tok/s | 3.4GB | Usable (partial failures) | 2026-10-09 |
| Qwen3 8B | `Qwen/Qwen3-8B-GGUF` | apache-2.0 | 14/15 | 1.3s | 13/14 (query_compile 4/5) | 158.1 tok/s | 6.0GB | Usable (partial failures) | 2026-10-09 |
| Qwen2.5 7B Instruct | `Qwen/Qwen2.5-7B-Instruct-GGUF` | apache-2.0 | 13/15 | 1.1s | 12/14 (query_compile 3/5) | 162.7 tok/s | 5.1GB | Usable (partial failures) | 2026-10-09 |
| Qwen3.5 4B | `unsloth/Qwen3.5-4B-GGUF` | apache-2.0 | 11/15 | 1.4s | 12/14 (report 2/3, summary 0/1) | 209.0 tok/s | 3.4GB | Not recommended | 2026-10-09 |
| Qwen3 4B | `Qwen/Qwen3-4B-GGUF` | apache-2.0 | 9/15 | 1.6s | 12/14 (query_compile 4/5, summary 0/1) | 240.3 tok/s | 4.0GB | Not recommended | 2026-10-09 |
| Qwen2.5 1.5B Instruct | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` | apache-2.0 | 7/15 | 0.9s | 8/14 (query_compile 1/5, server_chat 1/2, model_pick 1/2) | 445.4 tok/s | 1.6GB | Not recommended | 2026-10-09 |

</details>

## Measurement context

- Costs use public unit prices multiplied by response token counts: **2026-10-09 prices**, except the two luna models, which use **2026-10-12** prices.
- Local measurements: **RTX 4090**, **llama.cpp b11499**, **ctx 8192**. GPU memory and token speeds are measurements for this setup, not minimum hardware requirements.
- Cost/request was measured while running 15 requests consecutively. OpenAI may price repeated instruction input as cached tokens (`cached_tokens` in the response), so isolated requests can cost more. For `gpt-6-luna`, the uncached estimate is about **$0.0008 per request**, using measured token counts from **2026-10-12**.

The tables retain the original model IDs, scores, timing, memory, cost estimates, dates, and recorded error text. A successful check does not guarantee task accuracy on other inputs.
