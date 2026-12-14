[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# Shared video-task contracts v0

These JSON Schema 2020-12 files are the **single format source** shared by the app, MCP integration and execution service. Keep the user's intent, selected plan and actual execution record separate.

**Start:** validate a TaskSpec, construct a PlanSpec from the server's actual capabilities, review it, then execute and read RunRecord/Data/Evidence. For supported product features, see the [project guide](../../README.md).

Synthetic examples are fixtures, not proof of execution. Their results, models, devices, times, hashes and `implemented: true` describe a fictional server. They contain no real images, weights or inference results.

## Files and companion guides

| File | Responsibility |
|---|---|
| [task.schema.json](task.schema.json) | Model-independent intent, input, target roles, conditions, aggregation and output role |
| [plan.schema.json](plan.schema.json) | Blocks, port edges, model/input snapshots, revision, device and readiness |
| [run.schema.json](run.schema.json) | Run identity, fixed plan, progress/stop/final states and result |
| [block.schema.json](block.schema.json) | Port types, parameter Schema, model requirement and implementation state |
| [data.schema.json](data.schema.json) | Detections, attributes, OCR text, predicates and counts |
| [evidence.schema.json](evidence.schema.json) | Original time/coordinates and server-accessible evidence |
| [common.schema.json](common.schema.json) | Reusable IDs, references, models, terms, readiness and quality definitions |
| [examples/index.json](examples/index.json) | Schemas and descriptions for 21 synthetic examples |

Companion contracts: [local assistant/current frame](assistant.md), [clarification](interpretation.md), [candidate confirmation](confirmation.md), [language and consent](app-language.md).

Each standalone document uses `spec_version: "efantas.<kind>/v0"`; there is no separate `plan_version`. Reject unknown versions and misspelled fields. `common.schema.json` defines reusable types, not a transmitted document. Validate each node's `params` with its BlockSpec `params_schema`.

## Intent, objects and three-valued conditions

- Identify registered input with `input_id`; never put PC paths or credentials in TaskSpec. The input service handles registration/uploads/access. v0 represents one input per task; `image/video/camera/screen` are ready only when the server implements them.
- Role IDs (`person`, `car`, `plate`) describe requested roles. They differ from frame `object_id` and session `track_id`. `output.role_id` is the requested final object: return `car` when finding a car by plate text.
- `aggregate.of` names the counted role. `aggregate.scope` is `frame`, `unique_tracks` or `appearances`; tracking and `action: track` need implemented blocks. A live `frame` request uses one frame near run start, not a tracking aggregate; verify capabilities and `source.session_frame`.
- New requests use `match.semantics: strict` with explicit expressions. Observations use strings `true/false/unknown`, not JSON booleans that erase uncertainty.

| Operator | Result |
|---|---|
| `all` | false if any false; otherwise unknown if any unknown; otherwise true |
| `any` | true if any true; otherwise unknown if any unknown; otherwise false |
| `not` | Reverse true/false; retain unknown |
| `at_least` | true when true count ≥ k; false when true+unknown < k; otherwise unknown |

Legacy requests explicitly use `legacy_min_groups` and `condition_ids/min_true`. Do not silently relax strict requests or impose strict semantics on legacy ones. The runtime computes logic; Schema only checks its shape. A condition absent from the final expression is rejected as `task_semantic_invalid` / `unused_condition`.

Examples: [people count](examples/people.task.json), [plate containing 7](examples/plate.task.json), [one person's combined outfit](examples/outfit.task.json), [legacy conversion](examples/legacy.task.json).

<details>
<summary><strong>Observations, parent binding and scores</strong></summary>

OCR `status: read` means text was read; a later predicate checks for `7`. `unreadable` requires `text: null` and a reason, producing unknown. Occluded/missing attributes also retain unknown and a reason. Return display `reason` and stable `reason_code`, such as `plate_not_found`, `ocr_low_confidence`, `format_mismatch`, `occluded`, `region_missing`; do not redefine existing codes.

If a plate does not exist, do not invent its object ID. Record unknown for the child-role condition against the parent car with `plate_not_found`. Existing observations retain their original `object_ref`. Combine a person's attributes only for the same object/track. Evaluate plate conditions on the plate, then follow explicit `parent_ref` to the car; never rewrite the plate's ID as the car's. Ambiguous/missing parents retain unknown and a reason.

`score_kind` distinguishes probability/similarity/logit/heuristic; only probability is bounded to 0–1. Never average unrelated model scores into overall confidence without justification. Adapter policies may return false for a target not ranked first or below threshold; record the documented policy, score kind, threshold and model.

</details>

## Ports, coordinates and counts

Edges use `edges[].from/to: {node_id, port}`. Do not split strings on dots or infer connections from array order. Types are `frame`, `objects`, `crops`, `attributes`, `texts`, `predicates`, `count`, `result`.

```text
source.image → detect → objects.deduplicate → aggregate.count → output.answer
     └────────────────────────────────────→ count.frame
     └──────────────────────────────────────────────────────→ output.frame
                           └────────────────────────────────→ output.objects
```

`aggregate.count` needs **objects and frame**, so empty detections still identify the frame with count zero. `complete` means the chosen scope finished, not that no people were missed.

Video uses `source.video → track.video → aggregate.count(scope: unique_tracks) → output.answer`. In v0, `source.video.frame` carries video-range metadata, and tracking results retain representative objects/times. Do not rename the port to `frames`; separating a stream from range metadata needs an explicit version agreement.

`unique_tracks` counts distinct IDs in the same input/run session. Occlusion/re-entry can split one object into several tracks. `count.track_refs` binds to that input/run and excludes image `frame_ref`. Evidence must match input, run session, track, object, frame, time and coordinates. Target FPS is not guaranteed effective FPS. Block-only progress must not become invented frame progress.

Coordinates are original-frame pixels `[x1,y1,x2,y2]`, with exclusive right/bottom edges; x2=width and y2=height are valid. Restore original coordinates before returning; do not mix preview/crop coordinates. Images use `frame_index: 0`, `pts_s: 0`; videos use source-timeline `pts_s`; camera/screen inputs preserve session time and available `captured_at`. Monotonic and UTC times differ.

## Plan and run lifecycle

| Invariant | Required behavior |
|---|---|
| Input snapshot | TaskSpec references registered inputs; PlanSpec fixes file `sha256` or live `session_id`. |
| Revision | A request for an old `plan_revision` cannot execute a new revision. |
| Hashes | `task_sha256` / `plan_sha256` hash the server's immutable UTF-8 JSON **original bytes**. Do not reserialize a response to recreate them. Example hashes include the file's final newline. |
| Preflight | Recheck file hashes, actual models/adapters, device and readiness immediately before execution. Changing a stored plan during readiness recalculation requires a new revision/snapshot. |
| Restoration | RunRecord fixes plan, input, server instance and device; reconnecting apps read server records. |

```text
queued → preparing → running → succeeded
   └─────────┴─────────┴───→ failed / interrupted
   └─────────┴─────────┴───→ cancelling → cancelled
```

Nonterminal records have no `finished_at`. `succeeded` needs a completed result; `failed/interrupted` need an error cause. `cancelling` is a request in progress; `cancelled` is confirmed termination. Any partial result from running, failure or cancellation has `result.complete: false`. Completion and quality remain separate.

File tasks may continue after the app closes. If an app-fed capture session ends, distinguish `interrupted` with `input_lost`. The service enforces transitions, duplicate-command handling, atomic revision checks and resource cleanup.

## Readiness, quality and licenses

| State | Show the user |
|---|---|
| `ready` | Ready to execute; show quality separately |
| `needs_setup` | Missing model, dependency or feature and reason |
| `needs_clarification` | The condition requiring clarification |
| `unsupported` | Unsupported operation and alternatives |

`ready` can coexist with `quality.confirmed: false, basis: none`. Never remove required operations to obtain ready. A meaning-changing alternative requires a separate TaskSpec and user choice.

Model records identify weights, format, revision and license evidence. `allowed/conditional/noncommercial/unknown` summarize evidence, not legal advice or permission for every use. Known conclusions need an original/card URL or equivalent evidence. Unknown is not permission; services enforce user filters and separate conditions.

<details>
<summary><strong>Auxiliary v1 APIs: time, capture, references and preparation</strong></summary>

These records do not add Data kinds or relax `additionalProperties: false`. A future `Data.segment` / `Data.event` needs an explicit version/compatibility agreement. Routes shortened below are under `/api/v1`.

| Area | Contract boundary |
|---|---|
| `GET /runs/{id}/timeline` | Preserve `run_id/input_id/session_id` (session ID here = run ID), `role_id`, actual range, target/effective FPS, cuts and tracks/segments. Capture `input.session_id` is different. Use original coordinates and exact evidence/track/object/frame/pts bindings before displaying JPEGs. |
| Progress | `type:progress`, monotonic `seq`, run-bound `input_id/session_id`, `done`, nullable `total`, units samples. Unknown total has no invented percentage/ETA. Preserve partial scope and max-sample/session-stalled/stopped reasons. |
| Evidence | Use server `next_cursor` and `limit <= 100`; UI pagination does not replace API pagination. Validate every EvidenceRef. |
| Capture | `POST inputs` accepts `from_input` plus `pts_s` or `frame_index`. Consented sessions use `from_session` capture/clip or camera/screen input with `session_id`. Server screen/window/region coordinates belong to the server PC. App-fed `source.from: app` uses the app's selected camera/window and original coordinates; follow advertised JPEG ingest/limits and supported OS/display backends. |
| Selection/reference | Selected tracking uses reserved `selected` or interpretation `selection`. Example matching uses reserved `example`, registered image ID and optional original-image crop. Identity uses reserved `identity` and anonymous registered person ID. These existing v0 attribute conditions do not imply universal model support. |
| Time counts | `unique_tracks` normally counts selected tracker IDs. `appearances` sums visible intervals. Identity-conditioned `same_identity` in the **plan aggregate node's params** merges matching fragments. `track_refs.length` need not equal either count. Neither proves real-world distinctness or identity. |
| Quick answer | Bind input/text/server/full quote hash/command ID, require external-send consent, and keep answers separate from tracked Data truth. New servers support by-command recovery; old ones need list/detail matching. Never automatically repeat uncertain POSTs. |
| Private identity | Settings/reference JPEGs require loopback and native admin-token handling. Private names, source notes and JPEGs are not assistant context. |
| Safe export | Require `face_safe=1`, `X-Efantas-Face-Safe: applied`, matching evidence/run IDs and exact received-byte SHA-256. Missing/invalid proof or `409 face_safe_unavailable` prevents saving, never original fallback. Detected faces/person heads are covered; complete anonymization is not guaranteed. |
| Terms/collection | `GET /identity/terms` supplies actual version/original text. Identity, internet collection and live analysis require separate consent; never invent versions or silently reuse consent after a version change. Collection is off by default. Native admin views handle private search, candidate JPEGs/URLs, manual face choice, approval/discard and audits. Suggestions are not identity proof or consent. Candidate boxes use preview coordinates and candidates expire at the advertised lifetime. |

Fixture commentary belongs to wrapper `example_note`, outside the live envelope. Binary examples use `body_kind` / `response_headers`, not JSON Data. Unknown live fields remain invalid.

`GET /api/v1/setup` lists required/optional items, `ready/missing/incomplete`, model license/size/revisions and available features. Ready means files exist. `detector_not_deployed` means runtime exists but detector preparation is needed; `device_runtime_missing` means the runtime folder is absent. Treat exact `unmeasured` and `unmeasured(` prefixes as unmeasured, including `unmeasured(재검증기 없이 판정)` / `unmeasured(judged without the verifier)`. A metric key ending ` (아님)` is a stable negative-condition key; localize its displayed suffix without changing the key or condition/model names.

`POST /api/v1/setup/prepare` requires explicit download consent, command ID and expected server instance. Device-engine preparation retains deployment/configuration review. Never execute shell hints automatically. Session/model/identity/collection writes also bind command ID and instance. `GET /api/v1/commands/{id}` returns `started/succeeded/failed/interrupted`; `404 command_not_found` is no receipt, whereas interrupted work can leave effects. Recover by GET, never automatic POST replay. Async model preparation has no percentage/cancellation contract.

Screen-region preview requires capture consent and click-only `POST /api/v1/sessions/preview`. `X-Efantas-Preview` maps native preview pixels to server-screen coordinates. Preview is transient, not polled. Public audit omits private queries/sources; only native admin-token views display them.

</details>

## Presentation records and compatibility

`POST /api/v1/plans` and `GET /api/v1/plans/{id}[?revision=N]` return `data.plan_facts` beside the strict plan. Null means no plan. Otherwise require matching `plan_id`, `plan_revision` and optional nonnegative integer `excluded_references`, saved when that revision was created. Zero means none excluded; absent count means no stored fact. Never recompute from current references/settings. Transfer facts across plan create/edit, 409 refresh and run restoration. Only a wholly absent field on old servers permits legacy prose fallback; null, invalid/mismatched facts or absent count must not revive guesses. Facts do not change plan hashes, readiness or identity rights.

`plan_facts.excluded_by` records why references were excluded: `collect_enabled` means internet collection is off or awaiting renewed consent, affecting images and recorded/live video; `collected_realtime_enabled` means collected references cannot be used in that live analysis. The field is present **only when references were excluded**. Old plans may have `excluded_references` without a reason. Preserve that absence and show a neutral exclusion notice; do not infer a cause from current settings, the input type or legacy prose. These are presentation facts beside the plan, not extra strict PlanSpec fields.

Result reasons, capability/block/license descriptions, and server-authored assistant/preparation errors localize at read time with valid server metadata. Invalid/absent metadata preserves original text. Keep codes, truth, counts, scores, thresholds, evidence and original bytes/hashes unchanged. Do not consume private translation metadata as another Data contract. Known codes can select short app guidance with escaped original detail available to every role; unknown/uncoded reasons remain original. Only `attribute: identity` gets identity-specific value labels, never proof of identity.

Capture-consent comparison excludes only the documented presentation strings, not operational/type/presence/list-length changes. Localized assistant errors do not translate model instructions/generated replies or non-v1 management/job/access-policy errors. Exact paths, quote bindings and remaining scope are in the [language contract](app-language.md).

The server currently reports **v0.4** and publishes all seven consent texts A-1 through A-7. The public [Terms of Use](../../TERMS.md) contain the approved full Korean/English text, with the Korean server quotations preserved in the English file. Korean is the reference under Article 14; the Japanese document is a reading guide. Display the connected server's actual consent text and version, distinguish reference faces/features from result images and the app PC from the chosen analysis server, and do not infer consent from document edits. A version change pauses affected features until renewed consent; saved intent/data remain, retention continues, and disabled face blurring applies again.

| Identity API field | Required client behavior |
|---|---|
| `switches.<name>.stored/effective/pending` | Distinguish saved intent, current permission and missing current-version consent. Legacy switch fields still mean effective state. |
| `consented_version`, `blocked_by` | Show the recorded version and unmet parent switches; a saved parent intent is not effective permission. |
| `settings_revision` / `expected_settings_revision` | Treat revisions as opaque. On `409 settings_conflict`, refresh and require a new decision instead of overwriting. |
| `cleanup_incomplete`, `runs_stopping` | Do not claim all data is deleted or runs have stopped. Show remaining cleanup and confirm run termination separately. |
| `retention_incomplete` | Null or last-cleanup counts of `persons`, `runs`, `collections`, and `check_failed`. Validate known values as nonnegative integers, excluding booleans; ignore unknown keys. A failed check means more leftovers may exist. |
| Error `details.runs_stopping` | Settings/person removal can fail after stop requests were sent. Report the requested stops on failure as well as success, using their count or run IDs; they are requests, not confirmed termination. |
| `typed_confirms` | Use the advertised language phrase. Only servers advertising this field support both `동의합니다` and case-sensitive `I agree`; old servers accept the Korean phrase only. |
| `collection_removed`, `removal_incomplete` | Confirmed registration can succeed with `collection_removed: false`; distinguish registration from candidate/fragment cleanup. |

Turning off identity or internet collection saves the off state before reference/candidate deletion; tracked leftovers must be cleaned before reenabling. Turning off only real-time use or person free phrases does not delete all stored references or past results. Renewed consent can restore dependent switches only when their own current-version consent is valid. Missing/old-server fields do not grant additional rights. Markdown reading or check marks are not recorded app consent. The approved v0.4 Korean full text and English translation are available in the public Terms documents. The app opens a bundled full copy read-only only when its version and consent wording match the server. Reading it does not register consent.

### Retention and evidence access

`retention_incomplete` describes overdue data that the last cleanup could not remove: `persons` still in the person index, identification-result `runs`, expired `collections`, and unfinished cleanup steps (`check_failed`). It differs from `cleanup_incomplete`, which tracks fragments after feature removal. The same collection can appear in both; **do not add the counts**. Absent legacy metadata is not proof of successful deletion. Cleanup runs at server start and on identity status/preparation requests, normally after 10 minutes, or after 30 seconds while cleanup is incomplete. It is not an independent expiry timer; active runs wait until they finish.

| Route or record | Current behavior |
|---|---|
| `GET /api/v1/evidence/{id}` | No run record returns `404 evidence_not_found`. App requests omit `face_safe` or use `app` to follow the app-screen policy; `outbound` (legacy alias `identity`) follows the outgoing-image policy; `1`/`true`/`strict` requires all detected faces/head areas blurred. An unreadable or malformed plan always requires all-face blurring, even when a category is disabled. |
| `GET /api/v1/runs/{run}/objects/{object}/crop.jpg` | Uses the same modes. When blurring is required, blur the full source frame before cropping, including faces at the crop boundary. Crops are now supported rather than always rejected. Identification crops use the more protective of the saved run-time and current app settings; missing run-time settings require all-face blurring. |
| MCP image addresses | Evidence `uri` and `url`, and returned `crop_uri`/`thumb_url` values including nested improvement/history records, use `face_safe=outbound`. Preserve the query while resolving addresses. These transport URLs do not replace the query-free URI in strict EvidenceRef records. An outgoing setting can allow a different image from strict export. |
| Expired collection | After 24 hours it is unavailable to lists, detail, thumbnails and confirmation, even if deletion fails. Detail/access returns `404 collection_not_found`; physical files may remain and need cleanup. |
| Cleanup audit | `retention_purged.unlisted` is a count of malformed run-index entries removed from the index, **not deleted directories**. `retention_runs_adopted.runs` counts identification runs recovered into that index. `retention_incomplete` records newly remaining items or failed steps; it is not a new event on every poll. |

Expired result folders are moved out of the addressable run namespace before deletion. Remaining folders stay tracked for another cleanup. An unreadable plan is handled conservatively for external evidence access; it does not prove the run actually performed identification or authorize deleting unknown data.

### Extra-model license acknowledgments and expected execution device

Object/list acknowledgment advertised by `model_library.license_notice.ack.forms` binds the notice `version`, `target` and UTF-8 SHA-256 of its exact displayed `text`. Include both pre-download and post-download notices in a list when they share one consent key. Do not normalize whitespace or HTML before hashing. Native code rechecks the current notice; only older servers without bound forms use booleans.

Current phase-2 servers reject boolean license acknowledgments. A newer server notice supersedes an older search-card notice for that repository/file; clear obsolete confirmation rather than reinsert the card. A bound notice can replace an otherwise identical targetless card notice without a duplicate checkbox, while distinct pre/post-download terms remain separate. The app can display and bind notices for runnable `safetensors` candidates as well as ONNX. Current servers also attach pre-download notices to copyleft/unknown-license safetensors candidates and require their bound acknowledgments before downloading; unlike ONNX, this path does not inspect embedded file-license text after download. Current examples are named `capabilities.current`, `capabilities.current_en` and `identity.terms_current`; preserve historical example names.

For Hugging Face ONNX registration, when input to the native app bridge omits `file` and the search card provides a known default, the app explicitly sends that filename to the server. This is an app serialization rule; the server API still accepts omitted `file`. Without a known default, do not select the first listed file. When `onnx.more_files > 0` indicates a truncated search list, add a valid current default outside that list as a visible choice; its size comes from the search card's finite, nonnegative `weights_mb`. Select the default only when no different user choice is retained.

A `400 file_required` response provides `details.files` (at most the first 12), `more_files` (a nonnegative integer) and `default_file` (the current ONNX filename or `null`). The default may be outside the list; add it as a visible choice, without borrowing its size from the search card. This response supersedes search-card choices, including an explicit empty list or absent default. Older responses with only `files` remain authoritative and do not resurrect an omitted search-card default. Retain the current response's choices/default through subsequent label and notice responses; invalidate them after an accepted new search or a changed server/card context. A retained previous selection outside the current visible choices remains blocked until manual reselection. Do not reuse another file's acknowledgments. For non-ONNX candidates, an old ONNX draft does not determine which current server notices are shown.

For `POST /api/v1/models/extra` with `card_id`, the native app derives `expected_format` only from its stored candidate when that value is exactly `onnx` or `safetensors`; it never accepts this field from renderer input. Candidates without either known format omit the field. The server accepts exactly `onnx` or `safetensors`, as well as omission or `null` for backward compatibility; it rejects every other value with `400 bad_request` before contacting the Hub, and ignores it for server-file (`path`) registration. After checking format support, it rejects a changed format with `409 format_changed` before file selection, license notices, labels or download. Details are `{format, revision, expected_format}` when a format was specified; the legacy ONNX-filename check returns `{format, revision}`. Older servers ignore the new field. Same-format revision changes keep the existing file/notice recovery flow. Async command failures preserve this error in the command receipt; changing a request under the same command ID is a conflict, so the app uses a fresh ID per explicit request.

On `format_changed`, show localized re-search guidance and preserve the original server message, code and details below it. For older servers, do not merge a notice for a different file into the reviewed installation: an ONNX notice must match the selected ONNX filename, and a safetensors notice must target `model.safetensors`. An ONNX-only `file_required` or `labels_required` response to a safetensors candidate also requires a new search. These legacy checks cannot detect a silent successful format change on an old server; the server's `expected_format` check provides that guarantee.

An ONNX model’s `execution` contains `device: cuda|cpu|null`, `provider` and `basis: expected|unavailable`. It is predicted from the server’s provider list, not evidence that a model actually ran. Read the actual device from run node statistics `device`. Missing/invalid metadata cannot establish CPU/GPU use. Sample servers own separate registries/ONNX stores and do not share locally registered analysis models.

### Face-blurring policy and image transport

The five categories use `true` for **blurring on**, not permission to disclose faces. Four categories default to blurred; the target in an identification run defaults to visible for human checking.

| `identity.face_blur.categories` key | Scope | Default | Consent to turn blurring off |
|---|---|---|---|
| `app_others` | Other people in identification-run images shown in the app | Blurred | `face_unblur` (A-6) |
| `app_target` | Target person in identification-run images shown in the app | Visible | None; the same setting as `blur_target` |
| `app_general` | Other result images/crops, legacy alarm, recorded-analysis and review images shown in the app | Blurred | `face_unblur` (A-6) |
| `out_identity` | Identification-run images/crops returned to external tools | Blurred | `face_unblur_identity_out` (A-7) and the advertised typed phrase |
| `out_general` | Other outgoing images: MCP, quick answers, external vision confirmation/improvement and legacy calibration | Blurred | `face_unblur` (A-6) |

`GET /api/v1/identity` returns `blur` (effective), `stored_blur` (saved intent), `pending`, `consented_version`, `default`, `consent_key` and `typed` for each category, plus separate `needs_reconsent` and `detector_ready`. Validate types and known category names; absent legacy fields do not establish a policy or consent. A stored unblur choice becomes effectively blurred after a Terms-version change until renewed consent. Display this separately from identification-feature reconsent.

Use native admin-token `POST /api/v1/identity/settings` with only changed `face_blur` categories and `expected_settings_revision`. Turning blurring on needs no consent; turning it off follows the table. If sending `blur_target` too, it must equal `face_blur.app_target`; invalid/empty categories or non-booleans return `400 bad_request`. Do not send internal `face_unblur_*` storage fields or silently resend pending unblur intent. `409 consent_required` supplies `consent_key`, version and actual text; A-7 also supplies the typed phrase. MCP cannot change this admin setting.

Identification evidence retains the run-time view only while it meets the current app policy; otherwise the server returns an all-face-blurred copy. Disabling app blurring applies to later identification runs. Other images follow current settings when read. `out_identity: false` means the app-policy image may be sent, including a visible target; it does not bypass more protective run-time settings. Unknown plans always require all-face blurring.

Image responses use `X-Efantas-Face-Blur: all|partial|none`, `X-Efantas-Face-Blur-Rule` (`app_identity`, `app_general`, `out_identity`, `out_general`, `strict`, `unknown_run`) and `Cache-Control: no-store`. The same URL can return different bytes after a setting change: do not reuse a prior image or infer the current state from its URL. The legacy `X-Efantas-Face-Safe: applied` is set only for all-face blurring. Strict saved evidence still requires `face_safe=1` and the proof checks above; app preview headers do not authorize an unblurred export. `0`/`false`/empty query values mean app mode, not an original-image bypass; unsupported values, including `original`, return 400.

If required blurring is unavailable, `409 face_safe_unavailable` returns `details.reason: models_missing|anonymized_copy_missing|processing_failed` and `original_returned: false`. Show the specific reason and never retry in an unblurred mode. Legacy image routes report the reason at the top level instead. If `detector_ready` is false, offer an explicitly consented `POST /api/v1/identity/models` with `{"consent":{"download":true},"only":"detector"}` for the approximately 0.2 MB MIT-licensed YuNet detector; this does not install the face-recognition model or enable identification.

Quick-answer quotes, external confirmation/improvement options, and human-review options provide `face_blur: {applied, note}`. Show the note before approval: head-area attributes can become unreadable. Outgoing blur policy is bound into the quote ID; stale quotes must be reviewed again. Blurred quick answers send video frames instead of a video file. External confirmation/improvement checks the policy again for each crop; an error prevents that crop being sent. Local vision confirmation is internal and unblurred. Legacy calibration skips external alarm-image transfer while outgoing blurring is on. Legacy alarm/recorded-analysis/review image routes follow the same app/outgoing/strict modes.

These settings do not blur live camera/screen previews, the legacy live monitor, server-internal model processing, reference faces, collection candidates or the original input. Blurring covers detected faces and available person head boxes, not guaranteed complete anonymization. Other programs on the analysis server can access original inputs or app-policy images directly; MCP's outgoing URLs are not a general file-access boundary.

## Validate locally

```bash
python3 -m pip install -r tests/contracts/requirements.txt
python3 -B -m unittest discover -s tests/contracts -p 'test_*.py' -v
```

Skip installation if dependencies are present. Tests do not call models, servers or external APIs. `$id` uses `urn:efantas:contracts:v0:<kind>`. Register local files only, reject unknown references, never convert URNs into download URLs. Enable FormatChecker and validate block `params_schema` with `Draft202012Validator.check_schema`. The loader is [test_contracts.py](../../tests/contracts/test_contracts.py). Runtimes load the same schemas; Python types are not a second specification.

| Schema validates | Execution service must additionally validate |
|---|---|
| Versions, required/types/unknown fields, nonnegative counts, probability ranges | Unique role/condition/node/port IDs, all references, aggregate/output role semantics |
| Expression shape, basic k range, unknown reasons, unreadable text | Cycles/disconnection, required/duplicate ports, compatible types, BlockSpec version/params/model/implementation |
| File hash vs live session, final result/error/time shape | k/min_true vs condition count, empty filters, expression depth/nodes/body size; never execute expressions as code |
| Relative evidence API URI; no host/query/traversal | Same input/run/session for objects/parents/frames/tracks; no joining different people |
| Document structure | Positive in-bounds bbox, actual times/resolution, URI/evidence/run identity; time ordering, transitions, immutable hashes, duplicate commands, permissions, device/resources, recovery limits |
| Document structure | Registered input/evidence access. Resolve evidence only on the connected server API, never as a device filesystem path |

An arbitrary graph passing Schema is not necessarily executable. These checks establish format/fixture consistency. HTTP envelopes and command-request schemas are service contracts: do not insert transport metadata into TaskSpec to bypass validation. RunRecord `server_instance_id` stays fixed to its execution instance.

References: [JSON Schema conditionals](https://json-schema.org/understanding-json-schema/reference/conditionals), [local reference Registry](https://python-jsonschema.readthedocs.io/en/stable/referencing/).
