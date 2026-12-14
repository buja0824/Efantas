[English](app-language.md) | [한국어](app-language.ko.md) | [日本語](app-language.ja.md)

# App and server languages

**Current app choices: English (`en`) and Korean (`ko`).** Japanese and Simplified Chinese app UI remain planned. Translated Markdown does not enable an app language or certify complete translation.

**When implementing a language change:** update presentation, preserve the current task, and send the selected language with the next request. Never repeat an action solely to obtain another language. See [shared contracts](README.md) and [clarification IDs](interpretation.md).

## What the app translates

Native and renderer code share the language data in `static/desktop/locales/en.js` and `ko.js`. English defines the message IDs; Korean provides translations. Each file wraps a JSON object in a fixed assignment. Native code parses the JSON without evaluating JavaScript; the renderer loads both local files before the `catalog.js` assembler and `locale.js`. Both language files are required in the bundle. This split preserves existing text, metadata, the Korean default and saved language selection. English/Korean keys cover menus, roles, settings, common analysis/results, model preparation, API/local-LLM/MCP connection, capture, terminology help, status, advanced connections/discovery/setup, compatibility/memory, top/bottom controls, role-specific steps, native exit/stop/cancel, existing device search/monitoring/options, model/block controls and diagnostics. Server-LLM key/purpose-model forms and app-authored local-LLM progress are included.

Renderer defaults now use English source text. Korean wording and bilingual search/help aliases remain in the language files. Internal groups, engines, guidance kinds and photo/video types use stable IDs. Stored source status, approval text and legacy server compatibility are separate from translated presentation.

Native Python display copy also uses English fallbacks and the shared language keys. Resolve labels at display time so saved language changes apply without re-importing modules. Internal MCP readiness uses `state_code`, not a translated status. App-authored local-LLM progress declares `message_presentation.source_language`; validators accept explicit `en`/`ko` and treat an absent field as legacy Korean only. Unknown/null source languages, mismatched source/templates/values and external errors remain raw. Approved terms, stored requests and fixed source snapshots are separate from display translation.

English is an AI-assisted draft. Some auxiliary/native screens, registered model/block descriptions, earlier records and server replies can remain Korean. Check the source included in the actual release; a source update is not a new installer or real-model test.

| Text source | Presentation rule |
|---|---|
| App-authored Korean | Use natural product voice: requests such as “선택하세요” or “~해 주세요”, information and status such as “사용합니다”, “~입니다” or a short noun, and confirmation questions such as “종료할까요?” or “~하시겠어요?”. App sentences do not use the ~하십시오 or ~하시겠습니까? endings. Short noun buttons remain valid. Installer and server-install sentences, legal and consent text, and retained protocol text (legacy markers, progress_source) keep their approved fixed wording. “동의합니다” / “확인했습니다” do not by themselves establish consent. |
| User request/examples; model/file/device names; OCR; IDs; paths; API codes | Preserve originals. Do not bulk-replace stored records or model replies. Separate wording from behavior identifiers. |
| Terms, consent, license and server notices | Preserve exact original wording/version, including punctuation; HTML-escape it. Translation approval is a separate process. |
| App status/errors | Use explicit `app_reason_key/app_reason_args` or `app_message_key/app_message_args`. Never infer that untagged Korean prose belongs to an app template. |

Open native connection, server-key/model, exit/stop/cancel and common confirmation forms keep the language with which they opened. Changing language preserves target checks, cancellation/minimize defaults, wait-for-stop behavior, authentication/save/reapply consent and review/execution invalidation rules. Provider IDs, URLs, purpose/provenance/descriptions and server error originals are not stored as translated display names.

App-internal local-LLM progress separates original `message` from optional `message_presentation={key,values,source}`. This is **not** a server API or shared Schema. Translate only allowlisted progress keys after validating value types and their match to the current original. Missing/changed/invalid metadata falls back to original text; errors clear stale progress presentation. Never classify unknown logs by Korean text or turn an error into completion. Native forms use opening language; the app page uses current language. Presentation changes never install, delete, cancel or resend.

## Installer language and precedence

| Situation | Behavior |
|---|---|
| Interactive Linux | Offer English/Korean. Enter uses saved app language → installer seed → system language (Korean for a Korean locale, otherwise English). Empty Enter does not overwrite an existing marker. |
| Automated Linux | `--language ko|en` explicitly sets the initial marker. Without that option, noninteractive output follows system language but does not overwrite the existing app-language default. |
| Windows | Existing English/Korean installer selection seeds the first installation; reinstall preserves an existing seed. Real Windows install/first-run verification remains pending. |

Marker: `installer-language.json`, containing `{"version":1,"language":"ko"}` or `en`. Linux defaults to `${XDG_DATA_HOME:-~/.local/share}/Efantas/DesktopPreview`; Windows to `%LOCALAPPDATA%\Efantas\DesktopPreview`. With `--data-dir`, read only that directory's marker. Ignore invalid, unsupported or oversized markers.

App precedence is **valid `desktop.json.language` → installer seed → system language** (Korean for a Korean locale, otherwise English). Install/reinstall/server additions/uninstall do not modify existing `desktop.json`. An explicit Linux option changes only the seed; saved app language wins. Use app settings for later changes. Uninstall preserves app data and language.

## Change language without changing work

Patch the existing view. Preserve drafts, inputs, runs, open confirmations, roles, folds, permissions, model choices, focus/caret and checked values. After successful settings save, change `Accept-Language` for subsequent native requests; do not restart in-flight ones. Analysis/model language events redraw without interpretation, plan, run, registration, download or consent requests. Previously received server sentences can stay in the old language until the next ordinary read; do not fetch solely for a language switch. Do not regenerate stored summaries.

`Content-Language` and server diagnostics are separate from app language support. `GET /api/v1/languages` returns `data.languages` as a list; capabilities uses `data.languages` as a diagnostic object containing the list. Missing server translations must not block supported app-language selection. `/api/v1` responses include `Vary: Accept-Language`. `Content-Language` reports the selected response language, not the actual language of every sentence. `migrated` means at least one sentence in an area was migrated; `coverage` covers migrated message IDs only. Neither proves complete translation or feature support. Unmigrated text can remain Korean; absent translations use server fallback order.

Branch on `error.code`, retaining messages/details even beyond 500 English characters. Tagged stored-command failures localize on read; old untagged records can remain original. Translatable `error.details` are presentation too. Native `error.server_error` preserves code/message/details; only app `message_key` is relocalized. Keep original model-registration errors separately from app guidance.

Existing device views preserve configuration/run basis, freshness, loaded/inference state, permissions and selected model/job. Language changes never prepare/install/run/calibrate/store feedback. An open confirmation stays in its opening language and consent state; real target/query/config changes use existing guards.

App-created placeholders require explicit tags. `appPresentation` identifies generated event-title origin, empty attributes and report status; `eventText` uses only this evidence and never overwrites original title/attributes/report/conditions. Camera `appNameKey` and job `appRequestMissing` follow the same rule. These are app-internal, not new server/request fields. Untagged names/parameters/reasons remain original even if identical to a known Korean placeholder.

<details>
<summary><strong>Server translation scope: fields and stored records</strong></summary>

Translation retains existing response fields, codes, HTTP status and order. Auxiliary reason/identity fields may be added, but strict v0 documents remain unchanged.

| Area | Translatable presentation |
|---|---|
| Unsupported plans | `readiness.reasons[].message`, `alternatives[]`, including attribute/identity/reference/policy reasons |
| Capabilities/plan edits | `capabilities.plan_edits.allowed.*.meaning` and matching edit errors; `not_expressible.kinds`, `inputs.video.note`, `models[].open_vocabulary.note`, `reading.scripts`, `reading.quality`, `interpretation.note`, `interpretation.fallback.auto` |
| Confirmation/direct answers | `summary`, `policy`, `note`, `derived.count.note`, `blocked.message`; `methods[]` title/reason/effect/transfer/estimate basis/evidence description; `not_accepted[].why` |
| Improvement/quick-answer estimates | Option title/reason/effect/transfer/estimate basis, `policy`, `note`, `privacy` |
| Model search/sources | `why_not`, `export_hint`, `onnx.check`, `label_map_basis`, `license_note`; source/policy/requirements and search-error guidance |
| Command errors | Tagged `error.message` and defined sentences inside `error.details`, including reads and explicit replay of the same failed command; untagged originals remain |
| Stored confirmation | `job.summary`, `job.estimate.basis`, `job.error_detail.message`, `job.stopped_by.message` |
| Stored quick answers | `quick_answer.what_was_sent`, `.estimate.basis`, `.note`, `.error.message`; preserve session labels and model answers |
| Stored improvements | `improvement.summary`, `.estimate.basis`, `.rejected[].why`, `.error.message`, server-authored `.answers[].reason`; preserve model-authored reasons/answers |
| Run failure/recovery | `run.error.message`, `run.node_states[].error.message`, `run.recovery.reason` on GET/list/same-command replay/cancel; untagged originals remain |
| Result summary | `run.result.summary` on GET/list/same-start-command replay/cancel; invalid or absent translation metadata leaves originals |
| Plan/run quality | `needs_setup` reasons/alternatives, `quality.scope`, `quality.metrics` display values, plan `licenses[].obligations[]/evidence[].description`; plan GET/POST, run quality and 409 `plan_not_ready` details |
| Sessions/labels | Server-created session/input names and guidance for GET/list/start/stop/preview/labels/live scope/quick-answer transfers; actual user window/device names stay original |
| Models/setup/notices | Library/ONNX/download/setup guidance/errors, server-authored registered-model descriptions, install/command receipts and `notice.text`; consent keys/notice versions/model references remain original |
| Identity/collection | Policy, settings/reference/limit errors, collection guidance/failures/audit notes; actual terms/consent are separate; match reasons are under result/identity reasons |
| Interpretation | Server-authored `clarification.question/choices[].label`, readiness, warnings, repairs, unexpressed parts and semantic error text; preserve user/model text, Schema/some port diagnostics and legacy `options`; choices use separate IDs |
| Result/identity reasons | `run.result.data.items[].reason`, `.condition_results[].reason`, identity-attribute reasons, timeline `identity.note`, on GET/list/same-start-command replay/cancel |
| Capability descriptions | Operation/session/capture/command/setup/model-library/quick-answer/plan-edit/reading/request-preservation/attribute/identity descriptions; descriptions/limitations for 25 blocks (104 lines); license obligations/evidence. Concept/domain aliases, language self-names and protocol markers stay original. |
| Assistant/preparation errors | `POST /api/v1/assistant/messages` validation/busy/unsupported/model-shape/runtime/setup/status errors; translatable `error.details.problems`; assistant/v1 interpretation local-sLLM503 `error.details.message/action`; `assistant.note` and `assistant.tools.after_tool_result.note` |

Stored-record localization requires valid metadata matching the original text. Korean reads retain the stored Korean original. Metadata is server-private and excluded from the response contract; clients must not read/reconstruct it. User/model content, session labels and untagged external exceptions remain original.

Run failure/summary translation uses presentation copies and private sidecars; original `run.json` bytes/hashes stay fixed. Missing, corrupt, oversized, tampered or mismatched metadata falls back to originals. Keep codes, node IDs, states, retry classification, exception values, OCR/request/condition values, track IDs, unknown reason codes, counts, scores, thresholds, evidence IDs/coordinates, objects and row order. Do not add `summary_parts`; determine counts/completeness/review needs from `data.items`, `result.complete`, `reason_code`. Retranslating `events[].info` at the same sequence is outside run failure/summary translation.

Known reason codes get short current-language app guidance and the same folded judgment details for every role, retaining code and escaped original. Do not decide detail visibility by comparing Korean text. Unknown/uncoded reasons display the original. Identity accuracy limitations and need for human review must remain visible outside folded details. Only `attribute: identity` values `match` / `no match` / `unsure` receive identity labels; other/unknown values and original records stay intact. Labels do not prove identity.

For assistant/preparation errors, preserve JSON paths, tool/Schema names, runtime targets, models, ports, job IDs and original exceptions. Validator-origin English in `details.problems` can remain. Korean/headerless behavior stays original. This does not change fixed model instructions, generated replies, `SllmError.public()` defaults, non-v1 records or stored preparation-job translation; internal preparation metadata is not exposed. Never treat translated `message/action` as executable commands.

The non-v1 `/api/llm/local` list/install/remove routes and migrated shared `/api/device/job`, cancel and command templates for every job kind localize using the requested app language. `Content-Language` names the selected response language, not every field’s actual language. Only metadata matching the stored text is expanded; a sentence embedding an untagged original retains its whole Korean template. Chain, promotion, registration, sample and sLLM clients send the current app language at request time. Stored originals, job records, `runtime.json` and model instructions remain intact; headerless requests keep Korean.

**Remaining scope:** untagged kind-specific lines/rejection reasons in deployment, training and offline jobs; `/api/sllm/*`; stored preparation records, `stage_message` and unmigrated stop/cancel reasons; PC-local printed apply steps and remote request-server switch failures. Preserve installed records, measurements/devices/image sets and interpretation check requests/reasons as data. Non-v1 access-policy403, unapproved terms, fixed sample answers and external/Schema exceptions may stay original. `languages.migrated` does not prove complete translation or feature support.

</details>

<details>
<summary><strong>Quotes, notices and capture: preserve consent identity</strong></summary>

Bind consent to the server's quote ID and execution context, not translated prose.

| App state | Compared identity |
|---|---|
| External confirmation | Existing server/run/plan ID+revision + external method `[quote_id, available]` + `blocked.code` |
| Quick answer | Server instance + `[input_id, text, available, quote_id ?? null]`; unavailable results may have no quote ID |
| Improvement options | Existing server/run/plan/input context + `[run_id, options.map(o => [o.option_id, o.available, o.quote_id])]` |
| Improvement quote error | Exclude only `message`, `details.estimate.basis`, `details.what_is_sent`; retain `code`, `details.quote_id`, costs, calls, provider, model and all other details |

A quote ID binds provider/model/destination/key fingerprint/targets/conditions/call count/cost, excluding translated sentences. Availability and policy blocking are outside the ID and must be compared separately. Prose-only changes preserve consent/direct answers; changed identity or missing quote clears them. An explicit new quote request first clears the previous native quote. These rules never grant automatic consent: actual transfer still needs permissions, consent, explicit start and `expected_quote_id`.

Quick-answer file `input_decode_failed` and image `frame_encode_failed` are `retryable: false`; decoding one live-session frame can be `retryable: true`. Inspect the actual flag even for the same code. It never authorizes automatic retry/transfer/charges; a new attempt follows command recovery, quote and consent requirements.

`improvement.rejected[].reason_code`, `answers[].reason_code` and `.reply` distinguish rejection source and model output; non-JSON model output uses `reply_not_json`. `sessions/sources` field `screen.reason_code` includes `wayland`, `no_display`, `no_xcb`, `pillow_unusable`. Compare codes and real device/window/monitor conditions; changing only display `screen.reason` is not a new source.

Setup `title`, `needed_for`, `note`, `how.note`, `how.command` are server-provided text/commands. Display `note` for every role, operator/API `how.note` (paths, command IDs and flags) for developer/researcher roles. General roles receive app-authored task guidance. Do not guess that this field is a general-language helper. Never translate/execute commands arbitrarily. Only translated descriptions, including `<…>` explanations, must not revoke download consent. Changed model/license/source/actual preparation method requires renewed consent. Language switching never sends preparation/install requests.

For model notices, preserve checks when only versioned `notice.text` and documented candidate presentation paths change while consent key/version and model/reference remain identical. Changes to model/file/source/revision, license value, runnable, availability, unknown fields, notice presence or consent key/version still invalidate conservatively. Unversioned/invalid notices compare text too. Same key/version relies on the server's same-meaning guarantee, not an app guess about changed legal terms. Previously sent command bodies/receipts remain immutable.

When `model_library.license_notice.ack.forms` advertises `object` or `list`, send `{version, target, text_sha256}` under `consent[consent_key]`. Hash the exact displayed raw `notice.text` as UTF-8 SHA-256 without whitespace, punctuation or escaping normalization. Send both pre-download and post-download acknowledgments as a list when they share one consent key. Native code independently checks stored notice versions, targets and hashes. Only older servers without bound forms retain boolean acknowledgments. Translation alone preserves selection for the same version/target; a new request binds the actual displayed notice. Changed file/target/version requires renewed confirmation. Never rewrite or replay a sent command because of translation.

Current phase-2 servers accept bound acknowledgments only; the boolean fallback is solely for older servers without advertised forms. Display notices for runnable ONNX and safetensors candidates. A server-provided replacement notice takes precedence over an obsolete search-card notice for the selected model/file and requires fresh confirmation; do not automatically retry. Keep distinct pre/post-download terms. Pin collection confirmations and definite identity-setting refusal guidance to the language in which the window opened. In public Terms matching, preserve the boundary between points and responsibility notices as well as their order. Raw Task/Plan JSON, including `<pre>` views, is excluded from display-copy normalization.

Live sessions bind `session_id/input_id`, actual source/geometry and limits, not translated names. In sources comparisons, normalize only string values at `camera.also`, `app.how/note/ingest.note`, `storage`. In `capabilities.sessions`, normalize only `app_capture.source.label/mode`, `app_capture.how/ingest`, `how`, string entries in `use[]`, `consent`, `preview`, `storage`. Here `source.mode` is descriptive text, unlike the operational `screen_modes` array. Replace existing strings with empty strings for comparison rather than removing fields; presence/type/list-length changes remain significant. Reconfirm actual devices/windows/regions/features/limits, `app_capture.supported`, `source.from` and unknown changes. Translation-only reads never start capture, transfer or installation.

</details>

## Immutable documents and generated text

`task_sha256` / `plan_sha256` refer to immutable original UTF-8 JSON bytes, not reserialized localized response documents. Experiment notes validate hash format and record the received value; execution confirmation still verifies task/plan IDs, revision and server instance. Localized `data.readiness` must equal `data.plan.readiness` in the same response. Keep TaskSpec request/semantic fields original; rewriting them under the same task ID can invalidate draft/readiness/review comparisons.

Plan presentation uses adjacent `plan_facts: {plan_id, plan_revision, excluded_references?}` without changing originals or `additionalProperties: false`. Store exclusions at revision creation; 0 is none, absent is no recorded fact, never a recount of current references. Carry facts through create/edit, 409 reload and run restore. Use only matching current ID/revision. Only wholly absent `plan_facts` permits old-server prose fallback. Null, invalid shape, mismatch or absent count must not become zero or an old fact.

[Clarification](interpretation.md) uses `version:1`, `choices:true` and valid response IDs before sending `clarification_id/option_id`. `reply` holds user extras, not translated option meaning. Preserve legacy `options: string[]` and free text. Keep answers only for the same question ID and unchanged request/input/reference/selection, never by matching translated prose. Show `interpretation.reply` separately; do not parse stored `task.request` for `추가 설명`. Expired/missing/mismatched context requires an explicit original-request retry, not automatic replay. Inspect `details.errors[].kind` first; only semantic errors have `code`. `details.issues[]` uses `code`; not all issues have `path`.

The chosen policy is **new interpretation summaries, assumptions, questions and choices follow the app's selected language**, sent through `Accept-Language`, not inferred from the request text. `capabilities.interpretation.generated_text_language` is `request` for the real interpreter and `source` for fixed sample rules. Show guidance/details only for these known values; missing/invalid/unknown values do not imply support or change profiles/permissions. `source` does not name a source language.

`request` directs generation; it does not guarantee model compliance. A request keeps its initial language even if the app changes mid-flight. Old model text, sample substitutes and untranslated guidance can remain in their original language. Never regenerate/resend saved text on language change. User text, model/target/attribute IDs, OCR, Schema keys and condition meaning are excluded. Korean/headerless fixed instruction bytes stay unchanged, but deduplication of assumptions can also change Korean output. Use `clarification.origin/reason`, not prose or legacy readiness codes, to distinguish server/model origin; unknown origin remains generic. Summaries cannot establish supported target concepts or readiness.

## Terms and remaining work

Server-authored missing-condition explanations are user-facing sentences in every language, Korean included. The separate rewrite instructions the server sends the model for these explanations, for text-condition values that are not in the request, and for answers that are not one JSON task or clarification are not shown; other check results read the same to the model and to readers. The project owner approved the Korean **v0.4** Terms and their English translation. The server and public full text use that version and all seven consent texts. Korean is the reference under Article 14; Japanese is a reading guide. This approval is not legal review. Display server-provided wording and version; documentation cannot supply consent.

For servers advertising `typed_confirms`, use the confirmation shown in the dialog's opening language: Korean `동의합니다` or English `I agree`. Ignore only leading/trailing whitespace and preserve case. Do not extend the English rule to older servers that do not advertise it. Server-provided `switches` distinguish stored intent, effective state, pending/reconsent and prerequisites; use `settings_revision` for concurrent saves and preserve cleanup/retention leftovers. Never infer permission from a saved checkbox or auto-reconfirm. See the [identity contract](README.md#presentation-records-and-compatibility).

Remaining work includes detailed wording, terminology review, integration and a newly built integrated installer. Morphological language support is distinct from menu translation: install `requirements-pc-lang.txt` and `requirements-pc-lang-nodeps.txt` (the latter with `--no-deps`) for request modifier checks. `EFANTAS_SKIP_LANG=1` skips installation; `EFANTAS_MORPH=off` disables the checker. Neither changes app language. Japanese/Simplified Chinese UI and installer choices follow English/Korean validation.

<details>
<summary><strong>Existing device-search error and recovery codes</strong></summary>

`POST /api/search/preview`: HTTP502 with `code: llm_unreachable` is the server interpreter's connection failure. Keep raw `error` separate from app guidance. Known code/integer-status pairs drive classification; unknown/invalid pairs are generic. Only an absent code on old servers permits legacy prose matching. sLLM503 preparation is separate. Viewing help/details never starts retry/preparation/search.

Preview4xx codes: `bad_request`400, `request_empty`400, `domain_invalid`400, `domain_version_mismatch`409, `llm_profile_invalid`400. The last can refer to interpretation/reporting/server-chat configuration; do not guess its purpose or call it a connection failure. Automatic flow and manual search/restart use the same classification. Even HTTP200 must have valid `ok: true` and no error code before creating a review token. Null/unknown/malformed codes never enable legacy prose fallback. Retain original HTTP/code/full errors in folded detail. Language changes do not resend drafts, consent or commands.

`GET /api/search/aux` uses `candidate.error_code`: `candidate_file_not_found`, `candidate_permission_denied`, `candidate_unapproved`, `candidate_invalid`, `candidate_check_failed`, or null with no error. Known failures get path-free guidance; do not retain raw exceptions/paths in candidate status. Failed state with null/unknown/malformed code gets generic guidance; success contradicting an error code is invalid. Only missing code permits legacy exception-prefix fallback. Display reasons do not establish approval/executability.

`GET /api/state` and state SSE expose `search.message_code`: `runner_crashed_recovering`, `runner_restart_pending`, or null. Update/clear it with message/state changes and emit completion state too. Show recovery only for fresh current-server `status: running` with either known code. Null/unknown/invalid values use generic running state. Only absent field permits old Korean prose fallback; never fill absent fields with previous codes.

Native close/stop state tracks field presence via `status_message_code`; absent differs from null. Disconnected or old-server observations are not recovery evidence. Keep original messages separately. Codes never authorize start/stop/restart/exit or bypass target/receipt checks. After SSE, confirm current state through the existing API refresh.

</details>

## Historical response compatibility

Existing code fields take precedence over historical text. A present field with `null`, an unknown value or a malformed value must not fall back to prose. Only responses without that field use the known legacy rules. Fixed Korean markers and patterns live in the optional `ko.js.legacy` map, outside translatable `messages`; `legacy_text()` and `EfantasLegacyKorean` read them independently of UI language. Keep those values exact, including spaces and regular-expression syntax. Missing rules do not authorize an action or justify a guessed status. This app-internal data adds no server API fields. Candidate approval checks, plan ID/revision checks, original diagnostics and permissions remain in force. Model-role choices, compatibility row replacement and server-info widgets use stable internal IDs rather than labels; saved snapshot shapes remain unchanged.
