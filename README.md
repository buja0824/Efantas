<p align="center"><a href="https://efantas.ai"><img src="deploy/ops_web/static/desktop/assets/app-icon.svg" width="88" height="88" alt="Efantas"></a></p>

<h1 align="center">Efantas</h1>

<p align="center"><strong>Natural-language image and video analysis</strong></p>

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

**[Official website: efantas.ai](https://efantas.ai)** · [Install with the installer](docs/install-from-release.md) · [Start from source](docs/getting-started.md) · [Documentation](docs/README.md)

Describe a task, review its model/processing plan, and inspect results with evidence. Efantas is an open-source desktop app and MCP toolset built around shared task and run records.

`Preview` · `Desktop + MCP` · [Apache-2.0](LICENSE)

## What you can do

| Example | Processing |
|---|---|
| Count people in an image | Detection → counting |
| Find vehicles with 7 in the plate | Detection → OCR → text condition |
| Find a person matching several clothing conditions | Detection → attributes on the same object |

## Get started

Choose one of two ways on Ubuntu Linux.

| Way | What it does | Guide |
|---|---|---|
| Release installer | Installs the app and its analysis tools with one file from [GitHub Releases](../../releases) (x86_64). | [Install with the release installer](docs/install-from-release.md) |
| Source code | Runs the app and the analysis server from this repository with terminal commands. | [Start from source](docs/getting-started.md) |

Efantas is under active development. Releases also carry the source code of the libraries bundled in the app (Qt, PySide6/shiboken6, FFmpeg, ICU and the Ubuntu system libraries); you do not need those files to install. Installers are also planned for efantas.ai. **Windows 10/11 is not supported yet**: server porting and native app/installer testing remain incomplete. macOS is outside the current support scope.

## Language

The app, the install script (`deploy/install_pc.sh`) and the analysis server start in your system language: Korean on a Korean system, English otherwise. A language you choose is kept. Choose it in the installer or with `bash deploy/install_pc.sh --language ko|en`, and the server also writes its own texts in that language (logs, records, the older web pages, the results of command-line tools and MCP tools); without a choice the server takes the system language when it first starts and keeps it (a data root that already holds records from an earlier version stays Korean; choose with `--language` to change it). To change the app's language later, click **Settings** in the left bar, open **LLM & app settings** and change **App language → Display language** (in Korean: **설정 → LLM·앱 설정 → 앱 언어 → 표시 언어**). Most of what the app shows follows the app's language; the replies of some older server functions (model registration and promotion, deployment and chain edits, file transfer, camera streams, device search) follow the server's language. Requests can be written in Korean or English on either server. The analysis runner (the Jetson device, or this PC's local runtime when you analyze on this PC) speaks the server's language: the server tells it each time it starts the runner, and `deploy/pc_tools/provision_jetson.sh` sets it when it sets up a Jetson (`--language ko|en` to choose). Still in Korean for now: what the runner's own language model reads and writes (the alert texts it writes, and the position words and default location sent with its events), and on an English server the reasons of the calibration judge and its proposals, and the text a clarification answer adds to a request. The built-in scenario packs show their names and descriptions in the app language.

## Before you run

Ready or completed does not mean accurate. Preserve unknown results, review model licenses and confirm external transmissions or costs. Documentation translations do not change the app’s current Korean/English interface support.

[Contributing](CONTRIBUTING.md) · [Terms of Use](TERMS.md) · [Security](SECURITY.md)
