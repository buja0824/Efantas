[English](WINDOWS.md) | [한국어](WINDOWS.ko.md) | [日本語](WINDOWS.ja.md)

# Windows 10 / 11 readiness

**Windows 10/11 is not supported yet.** Server porting and native app/installer testing are incomplete. This document describes a development target and preparation steps, not a usable Windows release awaiting only validation. Linux tests and available Windows wheels do not establish Windows support.

Documentation is available in English, Korean and Japanese. The app and installer currently prioritize **English and Korean**. Japanese and Simplified Chinese app interfaces are later work.

## Choose an installation scope

| Choice | Current installer scope | Still required |
|---|---|---|
| App only | App, Qt, shortcuts and uninstall entry | Build, installation and launch on Windows |
| Analyze on another device | App connecting to an Ubuntu/embedded server | Windows HTTP, SSH and capture tests |
| Analyze on this PC | Windows local server is in preparation | Server port, installation contract and inference tests |

Do not claim unprepared server, CUDA or model components are installed, or automatically run Linux installation scripts on Windows. Uninstallation preserves AppData and remote server models/tasks. WSL is separate future work.

## Build requirements

| Component | Requirement or known limit |
|---|---|
| Platform | Windows x64, CPython **3.12 x64** |
| Desktop packages | Locked requirements; PySide6 **6.9.2**, with matching Essentials, Addons and shiboken |
| Installer | Inno Setup **6.3+**, Git and a clean fixed-feature checkout |
| Build path | A neutral path outside both the user home and repository, **including the Python installation** |
| Server lock | `onnx==1.22.0`, `onnxruntime==1.30.0`, `kiwipiepy==0.24.0` |

`C:\EfantasBuild` in the examples is a new neutral build location. Moving only the venv outside the home is insufficient if its base Python is installed under the home. Qt 6.9 lists Windows 10 1809+ and Windows 11 as platform targets; this is not an Efantas validation result. Build Windows bundles on Windows. A renamed Linux executable is not a Windows build; the installer tool checks the PE header for a real x64 executable.

The server environment was reported to include ONNX dependency `ml-dtypes==0.5.4`. Reports of Windows wheels for these packages and additional language analyzers do not establish installation or execution. The readiness tool reads selected server versions from lock files. Kiwi's `cp39-abi3` wheel targets Python 3.12 too; `kiwipiepy-model` data installation is separate. ONNX Runtime needs the Visual C++ runtime: preflight checks DLL loading without silently installing runtimes or GPU drivers. Redistribution notices require separate review.

[Qt platforms](https://doc.qt.io/archives/qt-6.9/supported-platforms.html) · [PyInstaller build model](https://pyinstaller.org/en/stable/operating-mode.html) · [ONNX Runtime installation](https://onnxruntime.ai/docs/install/)

## Inspect readiness before building

Plan only; this works on any OS. Reports omit host/user names, API keys, server addresses and personal paths, and existing reports are not overwritten.

```powershell
python deploy\desktop_preview\packaging\windows_readiness.py plan --mode remote --output windows-plan.json
```

Query metadata for pinned packages only. This records file names and SHA-256 values, without downloading or installing models/wheels.

```powershell
python deploy\desktop_preview\packaging\windows_readiness.py plan --query-index --include-server --output windows-wheel-index.json
```

The recorded OCR query inspected six pins from two OCR requirements files and their Python conditions, including RapidOCR's `--no-deps` policy. Across 18 pins, 17 had Windows CPython 3.12/x64 or universal wheels; `antlr4-python3-runtime==4.9.3` had a source distribution. Only the exact official source file and SHA-256 are exceptions. Changed files, versions or hashes are rejected. This historical metadata query involved **zero downloads/installations**; native source installation and server execution remain untested. Wheel-only readiness and required source builds are reported separately.

[ANTLR official setup](https://github.com/antlr/antlr4/blob/4.9.3/runtime/Python3/setup.py) · [Distribution metadata](https://pypi.org/pypi/antlr4-python3-runtime/4.9.3/json)

After installing desktop dependencies on the actual Windows build host, check OS, Python, x64, exact versions, the VC++ runtime and Qt core imports. Qt checks run in a separate process with a 20-second limit. A ready result means **ready to build**, not installation, GUI, camera or inference approval. `--mode local` currently fails because the server port is incomplete. Linux regression checks use ONNX Runtime 1.30.0 expectations and synthetic wheels; they are not native Windows tests.

```powershell
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_readiness.py check --mode remote --output C:\EfantasBuild\windows-build-host.json
```

## Build the app and installer on Windows

```powershell
py -3.12 -m venv C:\EfantasBuild\venv
& C:\EfantasBuild\venv\Scripts\python.exe -m pip install -r deploy\desktop_preview\packaging\requirements.txt
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_readiness.py check --mode remote --output C:\EfantasBuild\windows-host.json
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\build.py --public --output C:\EfantasBuild\fix-windows-candidate
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_installer.py --public --bundle C:\EfantasBuild\fix-windows-candidate --output C:\EfantasBuild\fix-windows-candidate\installer --iscc 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

Outputs include `dist\EfantasDesktop\EfantasDesktop.exe`, a versioned installer EXE, SHA-256 files and `windows-installer-readiness.json`. The installer reads its version from `build-info.json` and requires the same source commit. Missing icons or Apache-2.0 notices stop the build. Keep the entire `dist\EfantasDesktop` directory together. App installation itself does not require administrator rights. Choose stop/minimize/exit in any running app first.

English and Korean installer messages are supported. The tool checks ISCC plus both language files and directs users to repair the official installation if missing. `Korean.isl` is an official Inno Setup 6.3.0 translation included in the standard setup. [Korean file](https://github.com/jrsoftware/issrc/blob/is-6_3_0/Files/Languages/Korean.isl) · [Setup inclusion](https://github.com/jrsoftware/issrc/blob/is-6_3_0/setup.iss)

**`--public` is a build mode, not publication approval.** It applies strict source export, source fingerprints and personal-path checks on frozen code. Candidates record `native_install_tested=false` and `publication_ready=false`. Keep them internal until the exact Windows Qt/Chromium/FFmpeg/MSVC DLL notices, source provision and independent sensitive-information checks are complete. Ubuntu notice approvals do not approve Windows DLLs. No automatic GitHub upload, Release publication or workflow run occurs. Code signing is not yet applied.

## Installer language and saved settings

On first installation, the English/Korean choice is saved to `%LOCALAPPDATA%\Efantas\DesktopPreview\installer-language.json` with `version: 1` and `language: en` or `ko`. An existing valid `desktop.json.language` takes precedence. Reinstallation preserves the marker; uninstallation keeps language and app settings. Change app language in app settings.

Command-line installs can use `/LANG=english` or `/LANG=korean`. Language selection and initial forwarding are implemented in source, but **native Windows installation and first launch remain untested**. Linux stub compilation is not real Inno compilation or Windows execution. [Language option](https://jrsoftware.org/ishelp/topic_setupcmdline.htm) · [Selection dialog](https://jrsoftware.org/ishelp/topic_setup_showlanguagedialog.htm) · [Previous choice](https://jrsoftware.org/ishelp/topic_setup_usepreviouslanguage.htm)

## Server porting checklist

These are remaining backend contracts, not implemented app features.

1. Add Windows installation branches in `install_pc.sh` / `install_manager.py`: location, readiness reason, launch, status, stop and reboot behavior. Do not call Linux bash/systemd commands unchanged.
2. Provide Windows adapters for `sllm_runtime.py` and `start_llm_server.sh`: both interpretation and a **separate visual instance**, visual model plus `--mmproj`, separate ports, cancellation while preparing, idle reclamation and shutdown cleanup.
3. Replace `os.kill(pid, 0)` with Windows-safe ownership/liveness checks before starting servers. On Windows it can terminate the target rather than query it. Handle process groups, locks and child cleanup without stopping another server's runtime. [Python reference](https://docs.python.org/3.12/library/os.html#os.kill)
4. Report native GPU placement/conversion and CPU/GPU capabilities, required drivers/runtimes/memory and unsupported reasons. Resolve pycuda build dependencies and TensorRT/torch paths in the backend.
5. Specify VC++ runtime checks, Kiwi wheel/data installation and any new analyzer wheel availability, size and failure reasons.
6. Accept Qt camera/screen input through the current ingest contract. Do not require server V4L2/X11 paths from the Windows app.

## Release gate on real PCs

Freeze selected features and English/Korean API contracts first. Build Ubuntu and Windows candidates from the same source commit, then apply porting/bug fixes. Remote Windows app candidates can be tested in parallel; the full app+server Fix requires the local server too.

| Check | Required result | Current status |
|---|---|---|
| Windows 10/11 installation | Fresh install, upgrade, uninstall, reinstall; settings and icons preserved | Not run |
| App flow | Four user modes, English/Korean, image/video, results/evidence, stop/reconnect | Not run |
| Display/input | 1280×720 and 1440×960; 100/150/200%; camera/screen/window, denied permission/disconnection | Not run |
| Connections/paths | HTTP/SSH, spaces/Korean paths, remote inference from a GPU-less app PC | Not run |
| Local server | Install, autostart, stop, reboot, GPU preparation, analysis and recovery | Awaiting server port |
| Publication | Exact Windows notices/source provision, independent sensitive-data checks, source/artifact hashes | Incomplete |

Once connected, a read-only bundle check is available. The port below is an **example** of an existing server.

```powershell
& C:\EfantasBuild\fix-windows-candidate\dist\EfantasDesktop\EfantasDesktop.exe --api-url http://127.0.0.1:8790 --check-bundle C:\EfantasBuild\windows-read-check.json
```

App executable icons use PyInstaller `icon`; installer/uninstaller icons use [SetupIconFile](https://jrsoftware.org/ishelp/topic_setup_setupiconfile.htm) and [UninstallDisplayIcon](https://jrsoftware.org/ishelp/topic_setup_uninstalldisplayicon.htm). Processes and shortcuts share AppUserModelID `com.efantas.desktop`.
