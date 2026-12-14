[English](install-from-release.md) | [한국어](install-from-release.ko.md) | [日本語](install-from-release.ja.md)

# 설치 파일로 시작하기

[GitHub Releases](../../../releases)의 파일 하나로 데스크톱 앱과 공용 분석 도구를 설치한 뒤, 앱에서 분석할 기기를 고르십시오. 소스 코드에서 터미널 명령으로 모두 실행하려면 [소스로 시작하기](getting-started.ko.md)를 보십시오.

## 준비할 것

| 항목 | 조건 |
|---|---|
| 시스템 | x86_64용 Ubuntu Linux, glibc 2.35 이상(Ubuntu 22.04 이상). Windows와 macOS는 아직 지원하지 않습니다. |
| Python | 공용 분석 도구에는 3.11 또는 3.12가 필요합니다. Ubuntu 24.04의 python3(3.12)는 그대로 됩니다. Ubuntu 22.04(3.10)나 python3가 3.13 이상인 시스템에서는 [uv](https://docs.astral.sh/uv/)를 먼저 설치하십시오. |
| 공간과 네트워크 | 인터넷 연결과 약 5.5GB 이상의 빈 공간. 이 PC의 분석 환경과 모델을 준비할 때 더 받습니다. |
| 이 PC에서 분석 | NVIDIA GPU와 드라이버, CUDA 툴킷. 앱만 쓰거나 다른 기기로 분석할 때는 GPU가 필요 없습니다. |

Ubuntu에서는 다음 시스템 패키지를 먼저 설치하십시오. 앱 창에 `libxcb-cursor0`, 공용 도구에 `python3-venv`와 `python3-pip`가 필요하고, 나머지는 이 PC에서 분석할 때 필요합니다.

```bash
sudo apt install -y libxcb-cursor0 python3-venv python3-pip build-essential psmisc python3-dev curl
```

## 1. 설치 파일을 받으십시오

[Releases](../../../releases)를 열고, 원하는 버전에서 파일 두 개를 받으십시오.

- `EfantasDesktop-<버전>-linux-x86_64.run`: 설치 파일
- `EfantasDesktop-<버전>-linux-x86_64.run.sha256`: 확인용 체크섬

Release의 나머지 파일은 앱에 든 라이브러리(Qt · PySide6/shiboken6 · FFmpeg · ICU · Ubuntu 시스템 라이브러리)의 소스로, 라이선스에 따라 함께 올린 것입니다. 설치에는 필요하지 않습니다.

터미널에서 받으려면 Releases 페이지에서 각 파일의 링크를 복사해 `curl -LO <링크>`로 받으십시오.

## 2. 받은 파일을 확인하십시오

받은 폴더에서, 받은 버전을 정하고 확인하십시오.

```bash
VERSION=0.95.0   # 받은 버전
sha256sum -c "EfantasDesktop-$VERSION-linux-x86_64.run.sha256"
```

함께 올린 체크섬과 파일이 같으면 `OK`(한국어 환경에서는 `성공`)가 나옵니다. 체크섬은 게시자 서명이 아닙니다.

## 3. 설치 파일을 실행하십시오

평소 쓰는 사용자 계정으로 실행하십시오. 홈 폴더 아래에 설치합니다.

```bash
bash "EfantasDesktop-$VERSION-linux-x86_64.run"
```

터미널에서 실행하면 설치 파일은 다음 순서로 진행합니다.

1. 언어를 묻습니다: `1` 한국어, `2` English. Enter를 누르면 저장된 앱 언어를, 없으면 시스템 언어를 씁니다(한국어 시스템이면 한국어, 그 밖에는 영어).
2. 설치할 내용을 보여 주고 `설치를 시작하시겠습니까? [Y/n]`를 묻습니다.
3. `~/.local/opt/efantas/releases/<버전>/`에 설치하고 앱 메뉴에 **Efantas Desktop**을 추가합니다.

끝나면 앱 위치(`.../app/EfantasDesktop/EfantasDesktop`)와 관리 스크립트(`.../manage.sh`)를 알려 줍니다. 빠진 시스템 라이브러리를 알리면 `apt`로 설치한 뒤(예: `sudo apt install libpulse0`) 다시 실행하십시오. 설치 파일은 시스템 라이브러리와 드라이버를 바꾸지 않습니다.

| 옵션 | 설치하는 것 |
|---|---|
| 없음 또는 `--integrated` | 앱과 공용 분석 도구(기본). 분석할 기기는 앱에서 고릅니다. |
| `--app-only` | 앱만. 다른 곳에서 이미 실행 중인 분석 서버에 연결할 때 씁니다. |
| `--local` | 고급: 앱과 이 PC의 NVIDIA GPU로 분석하는 서버. |
| `--embedded user@주소` | 고급: 앱과 지원 임베디드 기기(NVIDIA Jetson)를 SSH로 제어하는 서버. |
| `--no-edge` | 고급: 앱과 시험용 서버. 실제 추론 없이 화면을 살펴볼 때 씁니다. |

그 밖의 옵션: `--language ko|en`(설치 파일과 서버의 언어), `--port 번호`(기본은 자동), `--pc-ip 주소`(임베디드 기기가 이 PC에 접속할 주소), `--prefix 경로`(다른 설치 폴더 — 이때 실행 아이콘은 앱 메뉴 대신 그 폴더에 둡니다), `--help`. 스크립트처럼 터미널 없이 설치할 때는 `--integrated` 같은 설치 방식을 지정해야 합니다.

## 4. 분석할 기기를 고르십시오

앱 메뉴에서 **Efantas Desktop**을 열거나, 안내된 경로를 실행하십시오. **기기 연결**에서 다음 중 하나를 고르십시오.

- **이 PC에서 분석**: 이 PC의 분석 환경을 준비합니다. NVIDIA GPU와 드라이버, CUDA가 필요하며 추가로 받는 파일이 있을 수 있습니다.
- **다른 기기에서 분석**: 임베디드 기기(현재 NVIDIA Jetson)나 다른 PC를 준비합니다. 처음 한 번 주소와 로그인 이름을 입력합니다.

이미 실행 중인 분석 서버(예: 소스로 설치한 서버)가 있으면 **고급 연결 설정**에서 그 서버에 연결하십시오. 소스로 설치한 이 PC의 분석 서버(`efantas-ops` 서비스)는 그대로 두며, 설치 파일은 이 PC용 분석 서버를 하나 더 만들지 않습니다.

그다음 **분석 준비**를 열어 아직 준비되지 않은 항목을 마치십시오. 탐지 모델과 자연어 요청을 해석하는 LLM 등이 있습니다([모델과 로컬 LLM](models.ko.md) 참고). **새 분석**에서 사진, 영상, 카메라 또는 화면을 고른 뒤 [소스로 시작하기](getting-started.ko.md)의 4단계(첫 분석)나 [따라 하기](how-to/README.ko.md)를 이어서 보십시오.

## 5. 관리하거나 제거하십시오

```bash
bash ~/.local/opt/efantas/releases/$VERSION/manage.sh     # 구성 추가·확인
bash ~/.local/opt/efantas/releases/$VERSION/uninstall.sh  # 앱, 이 설치의 서버, 또는 둘 다 제거
```

먼저 진행 중인 수색과 배포를 멈추고 앱을 종료하십시오. 모델, 데이터, 키와 다른 설치의 서버는 그대로 남습니다. 서버를 나중에 더하려면 설치 방식을 붙여 설치 파일을 다시 실행하거나 `manage.sh`를 쓰십시오. 버전마다 `releases/<버전>` 폴더에 따로 설치합니다.

[문서 목록](README.ko.md) | [프로젝트 소개](../README.ko.md)
