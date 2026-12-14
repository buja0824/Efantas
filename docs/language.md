[English](language.md) | [한국어](language.ko.md) | [日本語](language.ja.md)

# Language settings

The desktop app, the install script (`deploy/install_pc.sh`) and the analysis server start in your system language: Korean on a Korean system, English otherwise. A language you choose is kept.

## Choose a language at setup

- **Installer or install script.** Choose the language in the installer, or run `bash deploy/install_pc.sh --language ko|en`. The server then also writes its own texts in that language: logs, records, the older web pages, and the results of command-line tools and MCP tools.
- **Without a choice.** The server takes the system language when it first starts and keeps it. A data root that already holds records from an earlier version stays Korean; choose with `--language` to change it.
- **Jetson.** `deploy/pc_tools/provision_jetson.sh` sets the language when it sets up a Jetson (`--language ko|en` to choose).

## Change the app language later

1. Click **Settings** in the left bar.
2. Open **LLM & app settings**.
3. Change **App language → Display language**.

In the Korean interface these are **설정 → LLM·앱 설정 → 앱 언어 → 표시 언어**.

## What follows which language

| Part | Language |
|---|---|
| Most of what the app shows | The app language (English or Korean) |
| Names and descriptions of the built-in scenario packs | The app language |
| Your analysis requests | Korean or English, on either server |
| The server's own texts: logs, records, the older web pages, results of command-line tools and MCP tools | The server language |
| Replies of some older server functions: model registration and promotion, deployment and chain edits, file transfer, camera streams, device search | The server language |
| The analysis runner: the Jetson device, or this PC's local runtime when you analyze on this PC | The server language. The server tells the runner each time it starts it. |

## Still in Korean for now

- What the runner's own language model reads and writes: the alert texts it writes, and the position words and default location sent with its events.
- On an English server: the reasons of the calibration judge and its proposals, and the text a clarification answer adds to a request.

Documentation is available in English, Korean and Japanese. Documentation translations do not change the app's current Korean and English interface support.

[Documentation](README.md) | [Project home](../README.md)
