[English](getting-started.md) | [한국어](getting-started.ko.md) | [日本語](getting-started.ja.md)

# Start from source

Run Efantas from its source code with terminal commands. To install the app with one file from GitHub Releases instead, see [Install with the release installer](install-from-release.md).

Choose where analysis will run before installing models. The desktop interface and analysis server can run on different computers.

## Choose your setup

| Setup | Requirements |
|---|---|
| Desktop connected to another server | The app and a reachable, supported analysis server. The app computer does not need an inference GPU. |
| Analysis on this PC | Ubuntu 24.04, a supported NVIDIA GPU, driver, CUDA toolkit and server dependencies (Python: see below). |
| Supported embedded device | A server connection and a device with the supported runner and prepared models. Current deployment targets NVIDIA Jetson. |

**Python:** every server setup (analysis on this PC, a Jetson, or no edge device) needs Python 3.11 or 3.12. Ubuntu 24.04's python3 (3.12) works as is. On Ubuntu 22.04 (3.10), or where python3 is 3.13 or newer, install [uv](https://docs.astral.sh/uv/) first: the install script then creates a Python 3.12 environment. Without uv it stops before installing anything.

**Windows 10/11 is not supported yet.** Server porting and native app/installer testing remain incomplete; this is not a supported Windows release awaiting only validation. macOS is outside the current support scope. Ubuntu 22.04 container checks do not establish desktop reboot, physical camera or screen-capture support.

## Before you start

On Ubuntu, install these system packages first. `git` gets the source code, step 1 needs `python3-venv` and `libxcb-cursor0` (the source app's Qt window), and the server installer in step 2 needs the rest.

```bash
sudo apt install -y build-essential psmisc python3-venv libxcb-cursor0 python3-pip python3-dev curl git
```

Then get the source code and run the remaining commands from its folder, the repository root. Copy the repository URL from the **Code** button on the repository page:

```bash
git clone <repository URL>
cd Efantas
```

Without git, download a release's source code archive from [Releases](../../../releases), unpack it and open its folder.

## 1. Run the desktop app

Run these commands from the repository root on Ubuntu. Installation may use the network.

```bash
python3 -m venv .venv-desktop
.venv-desktop/bin/python -m pip install -r deploy/desktop_preview/requirements.txt
.venv-desktop/bin/python deploy/desktop_preview/launch.py
```

On Ubuntu, the first start from source adds an **Efantas Desktop** launcher to the app menu (`~/.local/share/applications/efantas-desktop.desktop`), so the dock shows the Efantas icon instead of a gear. If the gear still shows on that first start, restart the app. An installed app's launcher is left unchanged. To skip this, start with `EFANTAS_NO_DESKTOP_ENTRY=1`.

If a server is already running, connect inside the app. To specify an example local address:

```bash
.venv-desktop/bin/python deploy/desktop_preview/launch.py --api-url http://127.0.0.1:8790
```

Starting the interface does not install the server or inference models.

## 2. Prepare an analysis server

Inspect installer options first. The Ubuntu installation path needs the system packages from “Before you start” above.

```bash
bash deploy/install_pc.sh --help
```

Choose one mode. Replace the example SSH address with your own connection details.

```bash
# Analyze on this PC's NVIDIA GPU.
bash deploy/install_pc.sh --local

# Connect a supported embedded device.
bash deploy/install_pc.sh --jetson user@device.example

# Inspect the interface and sample API without real inference.
bash deploy/install_pc.sh --no-edge
```

The installer prepares Python dependencies and a user service, and downloads a few models: the language analyzers that check requests, the text-reading (OCR) models and the face detector used for blurring. Detection models and their engines are prepared later, in the app. Expect potentially several GB of downloads and storage. If the default port is occupied, inspect the `--port` option.

## 3. Prepare the request interpreter

Natural-language interpretation uses the connected server's LLM. Configure its `LLM_PROVIDER` and API credentials, or use the supported `--local-llm auto` preparation path. Store secrets through server settings or a local `.env`; do not put keys into shell history. `.env.example` documents variable formats.

The app's **LLM connection** also configures its chat helper. Chat-helper credentials and the server's interpreter are separate settings. Selecting one does not prove the other is ready. Direct `TaskSpec` submission can work without natural-language interpretation.

For local inference on a supported NVIDIA PC, include the option in the installer command:

```bash
bash deploy/install_pc.sh --local --local-llm auto
```

This can download a runtime and a model; inspect the recommendation, license, disk space and memory requirements first. For the supported embedded setup, replace `--local` with `--jetson user@device.example`. `--no-edge` sample mode skips local LLM installation.

The sample server keeps its extra-model registry and ONNX copies inside its own component data folder. Models registered on the local analysis server do not appear in the sample list. The installer sets a sample-only `EFANTAS_EXTRA_MODELS` path rather than inheriting a production registry from the shell. Do not link sample data to the production model folder.

An older sample service without its dedicated registry setting is not reused or restarted automatically. Finish sample analysis, then remove and re-add that sample component. Stored data is preserved.

## 4. Complete a first task

1. Connect the analysis server and open **Preparation**.
2. Prepare the required detector. Install optional models only after reviewing purpose, size and license.
3. Open **New analysis** and select an image, video or supported live input.
4. Enter the request, inspect the interpretation and execution plan, then confirm execution.
5. Inspect progress, results and evidence. A successful run does not establish accuracy.

Predownloaded local models can support offline tasks. Search, downloads, external APIs and external image checks need the network. Not every feature works offline.

## Optional language analyzers

These analyzers inspect request wording; they do not change the app's interface language. Install the second requirements file with `--no-deps`.

```bash
/path/to/server-venv/bin/python -m pip install -r deploy/requirements-pc-lang.txt
/path/to/server-venv/bin/python -m pip install --no-deps -r deploy/requirements-pc-lang-nodeps.txt
```

If uv created the server venv, it has no pip: use `uv pip install --python /path/to/server-venv/bin/python` with the same arguments.

`EFANTAS_SKIP_LANG=1` skips that installer stage. Server setting `EFANTAS_MORPH=off` disables installed analyzers. Missing or disabled analyzers limit checks for omitted modifiers; the server can still run. Review package, model and training-data conditions separately.


[Documentation](README.md) | [Project home](../README.md)
