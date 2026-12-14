[English](confirmation.md) | [한국어](confirmation.ko.md) | [日本語](confirmation.ja.md)

# Confirm free-text candidates

`attribute.phrase` CLIP scores rank candidates; they do not confirm matches. Keep **candidate count, unconfirmed count and confirmation results** separate. Preserve the original Run/evidence and show `confirmation.derived` as a separate result. `derived.count.value: null` does not establish an appearance count.

**Start:** query the run's confirmation record, inspect available methods, then ask the user to choose. See the [overview](README.md) and [language/consent rules](app-language.md).

## Read and explicitly request confirmation

`GET /api/v1/runs/{run_id}/confirmation` supplies `conditions`, `targets`, `counts`, `derived`, `methods` and `job`. Verify the server instance (SID) and run. Fetch crops only for advertised objects, frames, bounding boxes and allowed URIs.

| Method | Required handling |
|---|---|
| `user` | Send the user's true/false/defer choice through the native administrator path. Never expose the admin token to the renderer, MCP or configuration files. |
| `local_vlm` | Use a separate vision runtime with no external transfer. No external-send quote/consent is needed, but the user must choose model execution. |
| `external_vlm` | Review model, estimated cost, and images/text to send. Include `consent.external_send: true` and the reviewed `expected_quote_id`. A changed quote requires new review. |
| `cancel` | Distinguish a cancellation request from final `cancelled` status. |

Writes retain existing app permissions and operation guards. Compare SID, run, method and `command_id` across requests, responses and recovery records. On a lost response or restart, recover with GET, never automatic POST replay. An explicitly reconfirmed command still uses its existing server receipt. Server changes and 409 conflicts are not success.

A model's `no` is a hint, not an immediate false judgment. `unsure` stays unconfirmed; do not ask the same model again about an already checked candidate. Distinguish a user's explicit false from a model's no, and retain uncertainty left in the original processing scope.

## Person settings and vision-model preparation

Person free-text confirmation is off by default and requires separate consent using the server's A-5 wording, version and confirmation phrase. It does not automatically confirm face-identity conditions. The operational switch was not enabled in the app test; adding this clause to public terms remains pending user review.

Vision-model installation is a separate request:

```json
{"vision": true, "apply": false, "check": false}
```

Send it to `POST /api/llm/local/install` after rechecking vision support, file, size, installation state and user consent. Require receipt `applied: null` so the request-interpretation model remains unchanged. `installed.mmproj_error` means partial preparation. Reuse of an existing model body and actual download/runtime management belong to the server.

## Runtime boundary

Interpretation on **8080** and vision on **8081** are separate runtimes. Vision input requires `--mmproj`. The Qwen3.5-9B observation of about **7GB additional memory** applies only to that device and sample; it is not a device-compatibility or current-image accuracy guarantee.
