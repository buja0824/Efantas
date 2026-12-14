[English](install-from-release.md) | [한국어](install-from-release.ko.md) | [日本語](install-from-release.ja.md)

# Install with the release installer

Install the desktop app and its shared analysis tools from one file on [GitHub Releases](../../../releases), then choose where to analyze inside the app. To run everything from the source code with terminal commands instead, see [Start from source](getting-started.md).

## What you need

| Item | Requirement |
|---|---|
| System | Ubuntu Linux on x86_64 with glibc 2.35 or newer (Ubuntu 22.04 or later). Windows and macOS are not supported yet. |
| Python | 3.11 or 3.12 for the shared analysis tools. Ubuntu 24.04's python3 (3.12) works as is. On Ubuntu 22.04 (3.10), or where python3 is 3.13 or newer, install [uv](https://docs.astral.sh/uv/) first. |
| Space and network | Internet access and about 5.5 GB or more free space. Preparing analysis on this PC and models downloads more later. |
| Analysis on this PC | An NVIDIA GPU with its driver and the CUDA toolkit. The app alone, or an app that uses another device, needs no GPU. |

On Ubuntu, install these system packages first. The app window needs `libxcb-cursor0`, the shared tools need `python3-venv` and `python3-pip`, and analysis on this PC needs the rest.

```bash
sudo apt install -y libxcb-cursor0 python3-venv python3-pip build-essential psmisc python3-dev curl
```

## 1. Download the installer

Open [Releases](../../../releases) and download two files of the version you want:

- `EfantasDesktop-<version>-linux-x86_64.run`: the installer
- `EfantasDesktop-<version>-linux-x86_64.run.sha256`: its checksum

The other files of a release are the source code of the libraries bundled in the app (Qt, PySide6/shiboken6, FFmpeg, ICU and the Ubuntu system libraries), published for their licenses. You do not need them to install.

To download from a terminal instead, copy each file's link on the Releases page and run `curl -LO <link>`.

## 2. Check the file

In the download folder, set the version you downloaded and check the file:

```bash
VERSION=0.95.0   # the version you downloaded
sha256sum -c "EfantasDesktop-$VERSION-linux-x86_64.run.sha256"
```

It prints `OK` when the file matches the checksum published with it. A checksum is not a publisher signature.

## 3. Run the installer

Run it as your usual user. It installs under your home folder.

```bash
bash "EfantasDesktop-$VERSION-linux-x86_64.run"
```

On a terminal the installer:

1. asks for its language: `1` Korean, `2` English. Enter keeps your saved app language, or else the system language (Korean on a Korean system, English otherwise);
2. shows what it will install and asks `Start installation? [Y/n]`;
3. installs into `~/.local/opt/efantas/releases/<version>/` and adds **Efantas Desktop** to the app menu.

At the end it prints where the app is (`.../app/EfantasDesktop/EfantasDesktop`) and the management script (`.../manage.sh`). If it lists missing system libraries, install them with `apt` (for example `sudo apt install libpulse0`) and run it again. The installer does not change system libraries or drivers.

| Option | What it installs |
|---|---|
| none, or `--integrated` | The app and the shared analysis tools (default). Choose the analysis device in the app. |
| `--app-only` | The app only, to connect to an analysis server that already runs elsewhere. |
| `--local` | Advanced: the app and an analysis server for this PC's NVIDIA GPU. |
| `--embedded user@address` | Advanced: the app and a server that controls a supported embedded device (NVIDIA Jetson) over SSH. |
| `--no-edge` | Advanced: the app and a sample server, to try the interface without real inference. |

Other options: `--language ko|en` (installer and server language), `--port NUMBER` (automatic by default), `--pc-ip ADDRESS` (this PC's address for an embedded device to reach), `--prefix PATH` (another install folder; the launcher then stays in that folder instead of the app menu) and `--help`. An install without a terminal, such as from a script, needs a mode such as `--integrated`.

## 4. Choose where to analyze

Open **Efantas Desktop** from the app menu, or run the printed path. In **Device connection**:

- **Analyze on this PC** prepares this PC for analysis. It needs an NVIDIA GPU, its driver and CUDA, and may download more.
- **Analyze on another device** prepares an embedded device (currently NVIDIA Jetson) or another PC. Enter its address and login name once.

If an analysis server already runs, for example one started from the source code, connect to it in **Advanced connection settings**. A local analysis server installed from the source code (the `efantas-ops` service) is left unchanged, and the installer does not create a second one for this PC.

Then open **Preparation** and complete the items that are not ready, such as the detection models and the LLM that interprets plain-language requests (see [Models and local LLMs](models.md)). Open **New analysis**, choose a photo, video, camera or screen, and continue with [Complete a first task](getting-started.md#4-complete-a-first-task) or the [step-by-step guides](how-to/README.md).

## 5. Manage or remove

```bash
bash ~/.local/opt/efantas/releases/$VERSION/manage.sh     # add or check components
bash ~/.local/opt/efantas/releases/$VERSION/uninstall.sh  # remove the app, this installation's servers, or both
```

Stop searches and deployments and close the app first. Models, data, keys and the servers of other installations are kept. To add a server later, run the installer again with its mode, or use `manage.sh`. Each version installs into its own `releases/<version>` folder.

[Documentation](README.md) | [Project home](../README.md)
