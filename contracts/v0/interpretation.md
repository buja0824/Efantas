[English](interpretation.md) | [한국어](interpretation.ko.md) | [日本語](interpretation.ja.md)

# Interpretation and clarification auxiliary contract

**Start:** inspect the clarification capability before sending a saved question or choice ID. These fields belong to `/api/v1` response data and interpretation request bodies. They do not extend the strict v0 TaskSpec, PlanSpec, RunRecord or Data schemas, and must not change stored document hashes.

See the [overview](README.md) for strict schemas and shared invariants.

## Capability and compatibility

`GET /api/v1/capabilities` provides `data.interpretation.clarification`:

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

Only integer `version: 1` with boolean `choices: true` permits ID replies. The response must also contain a valid clarification ID and choices. A missing, malformed or unsupported declaration, or a response without saved IDs, uses the existing `options: string[]` and free-text `reply` path. Neither the capability nor a suggested choice grants execution consent or triggers another request.

## Clarification response

An interpretation `POST /api/v1/tasks` returning HTTP 200 may contain:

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

This is an illustrative fragment, not a full response example or a valid command by itself. ID format is `clar_` followed by 24 lowercase hexadecimal characters, and `opt_` followed by 12. No trailing newline is allowed. If the server cannot store the clarification, both `clarification_id` and `choices` are omitted despite the capability declaration.

`question` and `choices[].label` follow the request language when server-authored. Model-authored text retains its generation language. Legacy `options` retain their original meanings/text, including Korean server options, so an old client can still send an option as `reply`. Empty and duplicate options are removed from `choices`; therefore never pair `options` and `choices` by array position. Use `option_id` for choice identity and escape labels when displaying them.

`origin` and `reason` distinguish a server scope question from a model question. Existing `readiness.reasons[].code` values remain compatible: server `unused_role` can still have `inexpressible_request`. Do not infer the origin by matching prose or this readiness code. Missing/unknown origins remain generic.

## Answer request and context

Send the **original** `text`, `input_id`, `selection`, `example`, and `identity` context again. Add the current `clarification_id`, selected `option_id`, and optional user-written extra `reply`. Do not send the translated label as the meaning of a selected option. Without an option ID, `clarification_id` plus nonempty `reply` is a free answer.

The server binds the clarification to trimmed original text, input ID, selection, example and identity (empty string and absent identity are equivalent). The selected `llm` profile is not part of this context and may be changed. A second clarification still uses the original request and the second clarification's IDs; previous answers are not accumulated automatically.

The server attaches the stored original option meaning to the interpreter input, followed by user extra text. Echoing either the original option or its translated label as `reply` does not add the same answer twice. User extras and the attached meaning have the server's 500-character rules; a long selected option without extra text retains the legacy truncation behavior. The app does not reconstruct meaning from a displayed label.

IDs use original question/option meanings and context, not translated text or visible order. The same saved server question may retain its IDs across languages; a fresh model response to the same request may produce a different question/ID or a complete task. A different ID is a new question. Retain selected option/user extra only for the same valid ID and unchanged input/request/reference/selection context. A presentation-only refresh must not grant new consent. Explicitly submitting a new request still revokes prior execution approval through the existing flow.

## Successful interpretation

HTTP 201 includes `interpretation.reply: {text, clarification_id?, option_id?, label?}` when an answer was attached. `text` is the actual attached answer after whitespace/length handling; `label` is the selected option's current-language label. Legacy replies also receive `{text}`. Display this record separately from the unchanged `task.request`; do not parse or translate the `추가 설명` marker in that stored request.

## Errors before interpretation

| HTTP | Code | Client behavior |
|---|---|---|
| 400 | `clarification_id_required` | Option ID without clarification ID; client defect, do not retry automatically |
| 400 | `clarification_id_invalid`, `option_id_invalid` | Reject malformed IDs; do not repair IDs from labels |
| 400 | `clarification_answer_required` | Ask the user to select an option or enter an answer |
| 404 | `clarification_not_found` | Discard stale answer binding; offer explicit re-interpretation of original request without IDs |
| 409 | `clarification_expired`, `clarification_mismatch` | Same explicit original-request path; never automatically replay |
| 400 | `clarification_option_not_found` | Show the response's choices again |
| 400 | `reply_too_long` | Ask the user to shorten extra text |

The server validates input before clarification IDs: a missing input is still HTTP 404 `input_not_found`. Expired records can be cleaned before lookup and then return `clarification_not_found`; both missing and expired require the same explicit recovery. TTL enforcement belongs to the server, not a guessed client timestamp. Local invalid/stale context must not cause an ID request.

## Interpretation diagnostics and language

Server warnings, repairs, readiness messages and server-authored unexpressed parts follow the request language. Raw user/model content, schema diagnostics, node/port/type names and stored semantic fields are not rewritten by the app. For `details.errors[]`, inspect `kind` first: `json`, `shape`, `schema`, `semantic`; only semantic entries have `code`. Schema entries may carry `path` and retain validator-origin English. For `details.issues[]`, use `code`; graph-wide issues need not have `path`, and `bad_params`/port diagnostics can retain original text. Do not classify errors from message language.

Generated-text policy, original hashes and remaining translation scope are defined in [app-language.md](app-language.md). Clarification is not an analysis execution, and none of these fields waive model readiness, plan review, external-send consent or command-receipt checks.
