<div align="center">

<img src="deploy/ops_web/static/desktop/assets/app-icon.svg" width="84" height="84" alt="Efantas">

<h1>Efantas</h1>

<p><strong>Natural-language image and video analysis: an LLM drafts the plan, you review it, and CV models run it on your own GPU.</strong></p>

<p>
  <a href="README.md"><strong>English</strong></a> ·
  <a href="README.ko.md">한국어</a> ·
  <a href="README.ja.md">日本語</a>
</p>

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-1f3a31?style=flat-square" alt="License: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/status-preview-2d4a3e?style=flat-square" alt="Status: preview">
  <img src="https://img.shields.io/badge/platform-Ubuntu%20%7C%20Jetson-2d4a3e?style=flat-square" alt="Platform: Ubuntu and Jetson">
  <a href="docs/mcp.md"><img src="https://img.shields.io/badge/interface-Desktop%20%2B%20MCP-2d4a3e?style=flat-square" alt="Interface: desktop app and MCP"></a>
</p>

<p>
  <a href="docs/install-from-release.md">Install with the installer</a> ·
  <a href="docs/getting-started.md">Start from source</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="docs/models.md">Models</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p>Official website: <a href="https://efantas.ai">efantas.ai</a> (under construction, currently unavailable)</p>

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/desktop-en-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/desktop-en-light.png">
    <img src="docs/assets/desktop-en-light.png" alt="The Efantas desktop app: the home page of the workbench, connected to an analysis server" width="100%">
  </picture>
</p>

Efantas is an open-source desktop app and MCP toolset for analyzing photos, saved video, cameras and screens from plain-language requests. Describe a task, review its model and processing plan, then inspect the results with their evidence. The app and MCP clients share the same task and run records.

## Demo

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/demo-en-dark.webp">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/demo-en-light.webp">
    <img src="docs/assets/demo-en-light.webp" alt="Recording of the app: choose a street photo, ask how many people are in it, review the interpreted request and the plan, start the analysis, read the count, then see the evidence image with numbered boxes and blurred faces" width="100%">
  </picture>
</p>

*"How many people are in this photo?" becomes a plan you review (a person detector, score at least 0.5), and the answer comes with its evidence image: 11 people, each in a numbered box, faces blurred by the server. The count is model output, and the app labels it "Accuracy not verified".*

*Recorded from Efantas 0.95.0 (English UI) on Ubuntu 24.04 with an NVIDIA RTX 4090; the analysis server runs on the same PC. Every frame is the app's own screen except the last, which shows the evidence image of that run at full size (the app shows it smaller). Photo: Wilfredor, CC0 1.0, Wikimedia Commons, resized ([source details](deploy/pc_tools/assets/README.md)).*

## Why Efantas

- **Review before running.** An LLM, local or through an external API, turns your request into an explicit plan of models and processing blocks. Nothing runs until you have checked the request and started the plan.
- **CV models on your own GPU.** Detection, OCR, attribute checks and tracking run on the analysis server: this Ubuntu PC, another Ubuntu PC, or a connected NVIDIA Jetson. The LLM works on the request, not on every frame. Images are sent to an external service only by optional features that ask for your consent first.
- **Evidence and honest unknowns.** Results link to boxed evidence images and run records. What cannot be decided stays "Unknown" and is left out of counts.
- **One backend for the app and MCP.** The desktop workbench and LLM clients connected over stdio MCP use the same analysis server and run history.

```mermaid
flowchart LR
    U["Plain-language request"] --> L["LLM interprets it<br/>(local or external API)"]
    L --> P["You review the request<br/>and the plan"]
    P --> R["Analysis server<br/>(Ubuntu PC or Jetson)"]
    R --> CV["CV models: detection,<br/>OCR, attributes, tracking"]
    CV --> E["Answer, evidence images,<br/>Unknown results"]
```

## What you can do

| Example request | Processing |
|---|---|
| Count people in a photo | Detection → counting |
| Find vehicles with `7` in the plate | Detection → OCR → text condition |
| Find a person wearing a red cap and a black leather jacket | Detection → attributes on the same person |
| Count distinct dog tracks in a video | Sampling → detection → basic IoU tracking |
| Find a pink tumbler | Open-vocabulary search → color check |

Supported inputs, limits and step-by-step pages: [Analysis scope](docs/features.md) · [How to](docs/how-to/README.md).

## Get started

Choose one of two ways on Ubuntu Linux.

| Way | What it does | Guide |
|---|---|---|
| Release installer | Installs the app and its analysis tools with one file from [GitHub Releases](../../releases) (x86_64). | [Install with the release installer](docs/install-from-release.md) |
| Source code | Runs the app and the analysis server from this repository with terminal commands. | [Start from source](docs/getting-started.md) |

Analysis runs on an analysis server: this PC with an NVIDIA GPU, another Ubuntu PC, or a connected NVIDIA Jetson. Models are prepared in the app; see [Models and local LLMs](docs/models.md).

<details>
<summary><strong>Connect an LLM client over MCP</strong></summary>

Efantas includes a stdio MCP server that uses the same analysis service and run records as the app. Start read-only (`EFANTAS_MCP_WRITE=off`) until you have reviewed what the tools do:

```json
{
  "mcpServers": {
    "efantas": {
      "command": "/path/to/server-venv/bin/python",
      "args": ["/path/to/efantas/deploy/pc_tools/mcp_server.py"],
      "env": {
        "EFANTAS_OPS_URL": "http://127.0.0.1:8790",
        "EFANTAS_MCP_WRITE": "off"
      }
    }
  }
}
```

Permission policies and the tool flow: [MCP connection](docs/mcp.md).

</details>

## Platforms

| Platform | Status | Notes |
|---|---|---|
| Ubuntu 22.04 or later (x86_64) | Preview | The installer and the source both run here. Analysis on this PC needs a supported NVIDIA GPU and driver; an app that connects to another analysis server needs no GPU. |
| NVIDIA Jetson | Preview | Connected as an analysis device and set up with `deploy/pc_tools/provision_jetson.sh`. |
| Windows 10/11 | Not supported yet | Server porting and native app/installer testing remain incomplete. See [Windows preparation](deploy/desktop_preview/packaging/WINDOWS.md). |
| macOS | Not planned | Outside the current support scope. |

Efantas is under active development. Releases also carry the source code of the libraries bundled in the app (Qt, PySide6/shiboken6, FFmpeg, ICU and the Ubuntu system libraries); you do not need those files to install. Installers are also planned for efantas.ai (under construction, currently unavailable).

## Language

The app, the install script (`deploy/install_pc.sh`) and the analysis server start in your system language: Korean on a Korean system, English otherwise. A language you choose is kept.

- Change the app language in **Settings → LLM & app settings → App language → Display language**.
- Choose the server and runner language at install time: `bash deploy/install_pc.sh --language ko|en`.
- What follows the app language, what follows the server language, and what is still Korean only: [Language settings](docs/language.md).

## Before you run

- **Ready or completed does not mean accurate.** Keep "Unknown" results as they are, and check the evidence images before you act on a result.
- **Privacy defaults.** Faces are blurred by default in evidence images and in images sent out. Person identification and internet image collection are off by default; turning them on asks for your agreement in the app.
- **No model weights in this repository.** Models are downloaded from their original sources or registered as ONNX files, under their own licenses. Check model licenses, external transmissions and costs before you run.
- **For environments you control.** Efantas is not a multi-user internet service. Read the [security notes](SECURITY.md) before you open the server to other computers.

Documentation translations do not change the app's current Korean and English interface support.

## Documentation and policies

| Guides | Policies and community |
|---|---|
| [Documentation index](docs/README.md) | [Contributing](CONTRIBUTING.md) |
| [Install with the release installer](docs/install-from-release.md) | [Terms of Use](TERMS.md) |
| [Start from source](docs/getting-started.md) | [Responsible use](RESPONSIBLE_USE.md) |
| [How to](docs/how-to/README.md) | [Security](SECURITY.md) |
| [Models and local LLMs](docs/models.md) | [Apache License 2.0](LICENSE) |
| [MCP connection](docs/mcp.md) | [Third-party notices](THIRD_PARTY_NOTICES.md) |
| [Language settings](docs/language.md) | |
| [Source and builds](docs/build-and-integrity.md) | |
