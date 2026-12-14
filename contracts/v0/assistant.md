[English](assistant.md) | [한국어](assistant.ko.md) | [日本語](assistant.ja.md)

# Local assistant and current-frame analysis

Connect clients to the local assistant and to single-frame analysis from a live session. These auxiliary HTTP records do not change the strict v0 TaskSpec, PlanSpec, RunRecord, Data or Evidence schemas.

**Start:** inspect `GET /api/v1/capabilities`, verify support and server identity, then let the user choose local chat or analysis. See the [overview](README.md) and [language contract](app-language.md).

## Local assistant

| Step | Client requirement |
|---|---|
| Check support | Read `data.assistant`. Missing or unverifiable contract, instance or support prevents sending local chat. Distinguish `supported`, `ready`, `state`, `starts_on_request`, `target`, `model`; readiness is not accuracy. |
| Send | `POST /api/v1/assistant/messages` accepts Claude Messages-style `system/messages/tools` and requires `expected_server_instance_id`. An explicit local-chat/analysis choice uses the connected server's model without an external key or automatic cloud fallback. |
| Receive | Verify the v1 envelope instance before reading `data` as a Claude-style response. `tool_use` is not execution completion. Read tools expose limited app context; proposals keep existing click, consent and review requirements. |
| Return tool results | If a turn used only `guide_analysis_step` / `propose_app_action`, use `tool_choice: {type: none}`. If any read tool was mixed in, use `auto`. Prevent repeated proposals from consuming the loop limit. |
| Apply limits | Use server `limits`, reduced by the actual model context. Baseline maxima: 65,536 UTF-8 bytes, 24 messages, 20,000 total characters, 1,024 output tokens, one concurrent request. Transport timeout must be at least `limits.client_timeout_s` (baseline 180 seconds). |

History trimming must account for system text and tool-definition overhead, including Korean text. Keep a `tool_use` and its corresponding `tool_result` in the same complete turn. After a 422 context error, remove older complete turns and retry only within a bounded policy. Do not repeatedly resend ordinary failures or uncertain transmissions.

The server stores usage, timing and tool-name metadata, not conversation bodies. App history follows its local profile policy. A user-selected MCP lookup remains separate even when a local server generates the reply.

App cancellation disconnects and ignores late replies. Accepted cancellation does not prove immediate server termination. Preparation-slot cancellation and capability reporting of observed errors still require server-contract confirmation.

## Preserve the request and limitations

Send clarification answers as `reply`; do not replace the original request by appending `추가 설명`. Distinguish `inexpressible_request` (outside the expressible scope), `interpretation_incomplete` (original words not represented as conditions), and ordinary ambiguity.

Keep `interpretation.unexpressed`, `request_part_not_expressed` warnings and plan `quality.scope` near request confirmation, plan review and the final answer. Explicitly removing a condition does not mean that condition was completed. Checks cover known vocabulary and color words, not every relation, color-to-object binding or out-of-vocabulary attribute. Inspect `capabilities.not_expressible` and the [clarification contract](interpretation.md).

## Current frame and printed-text reading

| Block or field | Meaning to preserve |
|---|---|
| `source.session_frame` | One current frame from a consented, active session. Existing image blocks consume `frame`. The default plan rejects frames older than 3 seconds; use the actual plan `max_age_s`. |
| `frame_index`, `pts_s`, `captured_at` | Preserve session frame number, session time and capture timestamp. Do not call it image frame zero or continuously updating output. |
| `e0`, `e1` | Captured original and annotated-box evidence. Display successful-run evidence only; failed/cancelled frames are not current evidence. |
| `detect.text` | Locate text lines in an image/current frame. `objects` are text lines; `ocr.text` reads them. Preserve explicit parents when optional `parents` exists. |
| Text observations | Show per-object `read` / `unreadable`, text, score and reason. Reading without a predicate is valid. Do not call every text child a plate. |
| Ambiguous parent | `detection.parent_ref` can be absent. Preserve `parent_ambiguous` / unknown; never invent a parent. |
| Parent/child conditions | Use the role in `object_ref` to separate parent predicate/attribute judgments from child text judgments. Negative/unknown parents must not appear to disappear. |
| Additional ports | `output.answer`: optional `predicates`, `attributes`; `output.matches`: optional `parents`, `parent_predicates`; `predicate.text`: optional `objects`, `join_by_parent`. Keep v0 types and name-based connections. |

`output.role_id` can be scene `text`, object-attached `text` or vehicle `plate`. When finding the object carrying the text, output the **parent role**. This supports clear printed text; it does not promise stylized-sign/tiny-text reading, semantic interpretation or whole-video OCR. Check scripts and limitations in `capabilities.reading` and plan quality.

## Preparation and language

`person_reid` is optional. Its `model` can directly provide license, size, commercial-use status, provenance and revision without a card lookup. It joins person-track fragments within one video/session; it is not real-name identification or cross-video identity verification.

Use `Accept-Language`, `Content-Language` and `GET /api/v1/languages` for language, direction, translator, review and migration metadata. Send the selected app language explicitly rather than Qt's system language. Server declarations do not prove full translation. The app currently selects English/Korean; Japanese and Simplified Chinese UI are follow-up work. Translated documentation does not enable those UI languages.

The approved **v0.4** Korean Terms and English translation preserve the Korean reference under Article 14; Japanese is a reading guide. Use the connected server's actual consent text/version and advertised `typed_confirms` rather than substituting documentation or inferring consent. Server-authored assistant errors, translatable `error.details.problems`, preparation failures' `error.details.message/action`, and assistant capability notes follow request language. Codes, HTTP status, retry classification, data values, fixed model instructions and generated replies remain separate. Non-v1 local-LLM management, background preparation messages and access-policy 403 responses remain outside this translated scope; see [app-language.md](app-language.md).
