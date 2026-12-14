[English](models.md) | [한국어](models.ko.md) | [日本語](models.ja.md)

# Models and local LLMs

Choose models for the connected analysis server. A model found in a catalog is not automatically compatible, installed or licensed for your purpose.

## Model roles

| Role | Preparation |
|---|---|
| CV detector / attribute block | Inspect the execution plan's model, runtime, revision and readiness. |
| Server request-interpreting LLM | Configure the server's external API or supported local llama-server model. |
| App chat helper | Select an external profile or the supported connected server's local helper in LLM connection. |
| Optional image verifier | Review its separate model, resources and any external transmission before use. |

Predownload local models and prepare their runner to support offline tasks. Network search or external services still require internet access.

## Search and licenses

HF candidates may support explicit installation/registration. Kaggle and Roboflow candidates are search results, not a general dataset-training pipeline. A search result does not establish execution support or commercial-use permission.

Inspect source, license text and revision. `unknown` is not permission. Default-card `checked_revision` is the version inspected; `revision` is the version actually obtained by this server. Recheck conditions when they differ. Model files, datasets and third-party services keep their separate terms.

When a supported ONNX or Transformers/safetensors candidate provides a license notice, read the original and check its separate confirmation before installation. Current servers bind that confirmation to the notice version, model/file and exact displayed text. If the repository changes after search, review the new server notice before explicitly trying again; the app does not repeat installation automatically.

## Add an existing detector

Supported additional detectors include a limited YOLO-shaped single-file ONNX path alongside existing Transformers/safetensors adapters. The registration check does not accept every ONNX architecture.

In the model library, select an ONNX candidate or use the **connected server PC's** absolute file path. `~` refers to that server user's home. This does not upload an app-PC model to a remote server. Supply required labels or label mappings and review any original license notice.

The server checks a stored copy, records file/class fingerprints in the plan, and verifies changes before execution. ONNX file details show the expected execution device from the server's available providers. This is an estimate; check the run's node statistics for the actual device. Missing device information does not establish CPU compatibility. Removing a registration deletes its stored copy, not your original file.

`.pt` files are not opened or converted by the app. Export instructions are informational commands for an external tool, not automatically executed actions. A later notice discovered inside a download requires a separate review before registration.

## Downloads and resource estimates

Supported downloads show actual stages, bytes and available totals. Unknown totals do not become invented percentages. Cancellation removes the current partial download; restarting begins again. Default-detector deployment has its own device job and cancellation path.

Memory estimates are planning allowances, not measured per-model peaks or OOM protection. Include other running tasks and possible build/model-switch overhead. Readiness says files are available; it is not accuracy evidence.


[Documentation](README.md) | [Project home](../README.md)
