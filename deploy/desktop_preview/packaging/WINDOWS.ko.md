[English](WINDOWS.md) | [한국어](WINDOWS.ko.md) | [日本語](WINDOWS.ja.md)

# Windows 10 / 11 준비

**Windows 10/11은 아직 지원하지 않습니다.** 서버 이식과 네이티브 앱·설치기 시험이 끝나지 않았습니다. 이 문서는 개발 목표와 준비 절차를 설명하며, 검증만 남은 사용 가능한 Windows 버전을 뜻하지 않습니다. Linux 시험 통과나 Windows 휠의 존재만으로 Windows 지원을 확인하지 않습니다.

문서는 영어·한국어·일본어로 제공합니다. 앱과 설치기는 **영어·한국어를 우선 지원**합니다. 일본어·중국어 간체 앱 화면은 후속 범위입니다.

## 설치 범위를 선택하십시오

| 선택 | 현재 설치기 범위 | 남은 확인 |
|---|---|---|
| 앱만 설치 | 앱·Qt·바로가기·제거 항목 | Windows 제작·설치·기동 |
| 다른 기기로 분석 | Ubuntu·임베디드 서버에 연결하는 앱 | Windows HTTP·SSH·캡처 |
| 이 PC로 분석 | Windows 로컬 서버 준비 중 | 서버 이식·설치 계약·추론 |

준비하지 않은 서버·CUDA·모델을 설치했다고 표시하거나 Linux 설치 스크립트를 Windows에서 자동 실행하지 마십시오. 앱 제거 시 AppData와 원격 서버의 모델·작업은 보존합니다. WSL은 별도 후속 범위입니다.

## 제작 조건을 확인하십시오

| 구성 | 조건 또는 한계 |
|---|---|
| 플랫폼 | Windows x64, CPython **3.12 x64** |
| 앱 패키지 | 잠금 파일의 고정 버전, PySide6 **6.9.2**와 같은 Essentials·Addons·shiboken |
| 설치기 | Inno Setup **6.3 이상**, Git, 기능을 고정한 깨끗한 체크아웃 |
| 제작 경로 | **Python 본체까지** 사용자 홈과 저장소 밖에 배치 |
| 서버 고정 버전 | `onnx==1.22.0`, `onnxruntime==1.30.0`, `kiwipiepy==0.24.0` |

예시의 `C:\EfantasBuild`는 새로 준비한 일반 제작 경로입니다. Python 본체가 사용자 홈 안에 있으면 venv만 밖으로 옮겨도 공개 제작 검사에서 거부합니다. Qt 6.9의 기반 범위는 Windows 10 1809 이상과 Windows 11이며, Efantas의 실제 통과 범위와는 다릅니다. Windows 묶음은 Windows에서 만드십시오. Linux 파일의 확장자만 바꾸지 마십시오. 설치기 도구는 PE 헤더에서 실제 x64 실행 파일인지 검사합니다.

서버 환경에 ONNX 의존성 `ml-dtypes==0.5.4`가 설치됐다는 보고가 있습니다. 관련 패키지와 언어 분석기의 Windows 휠 확인 보고는 실제 설치·실행 결과가 아닙니다. 준비 도구는 선택한 서버 버전을 잠금 파일에서 읽습니다. Kiwi의 `cp39-abi3` 휠은 Python 3.12에도 해당하며 `kiwipiepy-model` 자료 설치는 별도입니다. ONNX Runtime에는 Visual C++ 런타임이 필요합니다. 사전 점검은 DLL 불러오기를 확인하며 런타임이나 GPU 드라이버를 몰래 설치하지 않습니다. DLL 배포 고지는 별도로 검토하십시오.

[Qt 지원 플랫폼](https://doc.qt.io/archives/qt-6.9/supported-platforms.html) · [PyInstaller 제작 방식](https://pyinstaller.org/en/stable/operating-mode.html) · [ONNX Runtime 설치](https://onnxruntime.ai/docs/install/)

## 제작 전에 준비 상태를 확인하십시오

다음 명령은 어느 OS에서나 계획만 출력합니다. 보고서에는 호스트·사용자 이름, API 키, 서버 주소, 개인 경로를 넣지 않으며 기존 보고서를 덮어쓰지 않습니다.

```powershell
python deploy\desktop_preview\packaging\windows_readiness.py plan --mode remote --output windows-plan.json
```

고정 패키지의 메타데이터만 조회하려면 다음 명령을 사용하십시오. 파일명과 SHA-256을 기록하며 모델·휠을 다운로드하거나 설치하지 않습니다.

```powershell
python deploy\desktop_preview\packaging\windows_readiness.py plan --query-index --include-server --output windows-wheel-index.json
```

기존 OCR 조회는 요구 파일 2개의 고정 6개와 Python 조건, RapidOCR의 `--no-deps` 정책을 확인했습니다. 전체 고정 18개 중 17개는 Windows CPython 3.12/x64 또는 universal 휠이 있었으며 `antlr4-python3-runtime==4.9.3`은 소스 배포였습니다. 공식 소스의 정확한 파일과 SHA-256만 예외로 인정하며 파일·버전·해시가 바뀌면 거부합니다. 이 메타데이터 조회의 **다운로드·설치는 0건**입니다. 실제 Windows 소스 설치·서버 실행은 미확인입니다. 휠 전용 검사와 소스 제작 필요성을 따로 보고합니다.

[ANTLR 공식 setup](https://github.com/antlr/antlr4/blob/4.9.3/runtime/Python3/setup.py) · [배포 메타데이터](https://pypi.org/pypi/antlr4-python3-runtime/4.9.3/json)

실제 Windows 제작 PC에 앱 패키지를 설치한 뒤 OS·Python·x64·정확한 버전·VC++ 런타임·Qt 핵심 모듈을 점검하십시오. Qt 검사는 별도 프로세스에서 최대 20초를 기다립니다. 준비됨은 **제작 준비 완료**이며 설치·GUI·카메라·추론 통과가 아닙니다. `--mode local`은 서버 이식이 미완료여서 실패합니다. Linux 회귀 시험의 ONNX Runtime 1.30.0 기대값과 합성 휠도 Windows 실기 결과가 아닙니다.

```powershell
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_readiness.py check --mode remote --output C:\EfantasBuild\windows-build-host.json
```

## Windows에서 앱과 설치기를 만드십시오

```powershell
py -3.12 -m venv C:\EfantasBuild\venv
& C:\EfantasBuild\venv\Scripts\python.exe -m pip install -r deploy\desktop_preview\packaging\requirements.txt
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_readiness.py check --mode remote --output C:\EfantasBuild\windows-host.json
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\build.py --public --output C:\EfantasBuild\fix-windows-candidate
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_installer.py --public --bundle C:\EfantasBuild\fix-windows-candidate --output C:\EfantasBuild\fix-windows-candidate\installer --iscc 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

결과물은 `dist\EfantasDesktop\EfantasDesktop.exe`, 버전이 들어간 설치 EXE, SHA-256 파일, `windows-installer-readiness.json`입니다. 설치기는 `build-info.json`의 버전과 같은 원본 커밋을 요구하며 아이콘·Apache-2.0 고지가 없으면 제작을 중단합니다. `dist\EfantasDesktop` 폴더 전체를 유지하십시오. 앱 설치 자체에는 관리자 권한이 필요하지 않습니다. 실행 중인 앱의 수색 중지·최소화·종료는 먼저 앱에서 선택하십시오.

설치 안내는 영어·한국어를 제공합니다. 도구는 ISCC와 두 언어 파일을 확인하고 누락 시 공식 설치 복구를 안내합니다. `Korean.isl`은 Inno Setup 6.3.0의 공식 번역이며 기본 설치에 포함됩니다. [한국어 파일](https://github.com/jrsoftware/issrc/blob/is-6_3_0/Files/Languages/Korean.isl) · [설치 포함 규칙](https://github.com/jrsoftware/issrc/blob/is-6_3_0/setup.iss)

**`--public`은 제작 방식이며 게시 승인이 아닙니다.** 엄격한 원본 내보내기·원본 지문·동결 코드의 개인 경로 검사를 적용합니다. 후보에는 `native_install_tested=false`, `publication_ready=false`를 기록합니다. 정확한 Windows Qt·Chromium·FFmpeg·MSVC DLL 고지와 소스 제공, 독립 민감 정보 검사를 마칠 때까지 내부 후보로 보관하십시오. Ubuntu의 고지 승인을 Windows DLL에 복사하지 마십시오. GitHub 업로드·Release 게시·워크플로 실행은 자동으로 하지 않으며 코드 서명도 미적용입니다.

## 설치 언어와 설정을 보존합니다

처음 설치할 때 고른 영어·한국어는 `%LOCALAPPDATA%\Efantas\DesktopPreview\installer-language.json`에 `version: 1`, `language: en` 또는 `ko`로 저장합니다. 유효한 기존 `desktop.json.language`가 있으면 우선합니다. 재설치는 표식을 보존하고 제거기는 언어·앱 설정을 지우지 않습니다. 앱 언어는 앱 설정에서 바꾸십시오.

명령행에서는 `/LANG=english` 또는 `/LANG=korean`을 사용할 수 있습니다. 선택창과 초기 언어 전달은 소스에 구현했으며 **실제 Windows 설치·첫 실행은 미확인**입니다. Linux stub 컴파일은 Inno 실컴파일이나 Windows 실행을 대신하지 않습니다. [언어 옵션](https://jrsoftware.org/ishelp/topic_setupcmdline.htm) · [선택창](https://jrsoftware.org/ishelp/topic_setup_showlanguagedialog.htm) · [기존 선택](https://jrsoftware.org/ishelp/topic_setup_usepreviouslanguage.htm)

## 서버 이식 계약을 마무리하십시오

다음 항목은 남은 백엔드 계약이며 구현된 앱 기능이 아닙니다.

1. `install_pc.sh`·`install_manager.py`에 Windows 설치 위치·준비 사유·기동·조회·중지·재부팅 동작을 제공하십시오. Linux bash·systemd 명령을 그대로 호출하지 마십시오.
2. `sllm_runtime.py`·`start_llm_server.sh`에 해석용과 **별도 그림용 인스턴스**의 Windows 어댑터를 제공하십시오. 그림 모델·`--mmproj`, 포트 분리, 준비 중 취소, 유휴·종료 회수를 포함하십시오.
3. 서버 시작 전에 `os.kill(pid, 0)`을 Windows에 맞는 생존·소유 확인으로 교체하십시오. Windows에서는 조회가 아니라 대상 종료가 될 수 있습니다. 다른 서버의 런타임을 종료하지 않도록 프로세스 그룹·잠금·자식을 정리하십시오. [Python 설명](https://docs.python.org/3.12/library/os.html#os.kill)
4. CPU/GPU별 배치·변환·지원 범위, 드라이버·런타임·메모리·불가 사유를 capability로 제공하십시오. pycuda 제작 의존성과 TensorRT/torch 경로도 서버에서 처리하십시오.
5. VC++ 런타임 확인, Kiwi 휠·자료 설치, 추가 분석기의 휠·크기·설치 실패 사유를 제공하십시오.
6. Qt가 잡은 카메라·화면 입력을 현재 ingest 계약으로 받으십시오. Windows 앱에 서버의 V4L2·X11 경로를 요구하지 마십시오.

## 실제 PC에서 출시 조건을 확인하십시오

선택 기능과 영어·한국어 API 계약을 먼저 고정하십시오. 같은 원본 커밋으로 Ubuntu와 Windows 후보를 만들고 이식·버그 수정을 반영하십시오. 원격 분석 앱 후보는 병행 시험할 수 있으며 전체 앱+서버 Fix에는 로컬 서버도 필요합니다.

| 확인 | 통과 조건 | 현재 |
|---|---|---|
| Windows 10·11 설치 | 새 설치·업데이트·제거·재설치, 설정·아이콘 보존 | 미실행 |
| 앱 동선 | 네 사용자 화면, 영어·한국어, 사진·영상·결과·근거·중지·재접속 | 미실행 |
| 화면·입력 | 1280×720·1440×960, 100/150/200%, 카메라·화면·창, 권한 거부·분리 | 미실행 |
| 연결·경로 | HTTP·SSH, 공백·한글 경로, GPU 없는 앱 PC의 원격 분석 | 미실행 |
| 로컬 서버 | 설치·자동 시작·중지·재부팅·GPU 준비·분석·복구 | 서버 이식 대기 |
| 게시 | 정확한 Windows 고지·소스 제공, 독립 민감 정보 검사, 원본·산출물 해시 | 미완료 |

연결 후 조회 전용 묶음 검사도 할 수 있습니다. 다음 포트는 기존 서버에 연결하는 **예시**입니다.

```powershell
& C:\EfantasBuild\fix-windows-candidate\dist\EfantasDesktop\EfantasDesktop.exe --api-url http://127.0.0.1:8790 --check-bundle C:\EfantasBuild\windows-read-check.json
```

실행 파일 아이콘은 PyInstaller `icon`, 설치·제거 아이콘은 [SetupIconFile](https://jrsoftware.org/ishelp/topic_setup_setupiconfile.htm)과 [UninstallDisplayIcon](https://jrsoftware.org/ishelp/topic_setup_uninstalldisplayicon.htm)을 사용합니다. 프로세스와 바로가기는 AppUserModelID `com.efantas.desktop`을 공유합니다.
