[English](getting-started.md) | [한국어](getting-started.ko.md) | [日本語](getting-started.ja.md)

# 소스로 시작하기

소스 코드에서 터미널 명령으로 Efantas를 실행합니다. GitHub Releases의 파일 하나로 앱을 설치하려면 [설치 파일로 시작하기](install-from-release.ko.md)를 보십시오.

모델을 설치하기 전에 분석할 기기를 선택하십시오. 데스크톱 앱과 분석 서버는 서로 다른 PC에서 실행할 수 있습니다.

## 사용할 환경을 선택하십시오

| 환경 | 준비할 내용 |
|---|---|
| 다른 서버에 연결하는 앱 | 앱과 연결 가능한 분석 서버를 준비하십시오. 앱 PC에는 추론용 GPU가 없어도 됩니다. |
| 이 PC에서 분석 | Ubuntu 24.04, 지원 NVIDIA GPU·드라이버·CUDA 툴킷과 서버 의존성이 필요합니다(Python은 아래 참고). |
| 지원 임베디드 기기 | 서버 연결과 러너·모델이 준비된 기기가 필요합니다. 현재 배포 경로는 NVIDIA Jetson을 지원합니다. |

**Python:** 서버 설치(이 PC에서 분석, Jetson 연결, 엣지 장치 없이)에는 Python 3.11 또는 3.12가 필요합니다. Ubuntu 24.04의 python3(3.12)는 그대로 됩니다. Ubuntu 22.04(3.10)나 python3가 3.13 이상인 시스템에서는 [uv](https://docs.astral.sh/uv/)를 먼저 설치하십시오. 그러면 설치 스크립트가 Python 3.12 환경을 만듭니다. uv가 없으면 아무것도 설치하기 전에 멈춥니다.

**Windows 10/11은 아직 지원하지 않습니다.** 서버 이식과 네이티브 앱·설치기 시험이 끝나지 않았으며, 검증만 남은 지원 버전이 아닙니다. macOS는 현재 지원 대상이 아닙니다. Ubuntu 22.04 컨테이너 검사만으로 데스크톱 재부팅·물리 카메라·화면 캡처 지원을 확인한 것은 아닙니다.

## 시작하기 전에

Ubuntu에서는 다음 시스템 패키지를 먼저 설치하십시오. `git`은 소스를 받을 때, `python3-venv`와 `libxcb-cursor0`(원본 앱의 Qt 창)는 1단계부터 필요하고, 나머지는 2단계의 서버 설치에 필요합니다.

```bash
sudo apt install -y build-essential psmisc python3-venv libxcb-cursor0 python3-pip python3-dev curl git
```

그다음 소스를 받고, 이어지는 명령은 그 폴더(저장소 루트)에서 실행하십시오. 저장소 주소는 저장소 페이지의 **Code** 단추에서 복사하십시오.

```bash
git clone <저장소 주소>
cd Efantas
```

git이 없으면 [Releases](../../../releases)에서 소스 코드 압축 파일을 받아 풀고 그 폴더를 여십시오.

## 1. 데스크톱 앱을 실행하십시오

Ubuntu에서 저장소 루트를 기준으로 실행하십시오. 설치 중 인터넷을 사용할 수 있습니다.

```bash
python3 -m venv .venv-desktop
.venv-desktop/bin/python -m pip install -r deploy/desktop_preview/requirements.txt
.venv-desktop/bin/python deploy/desktop_preview/launch.py
```

Ubuntu에서 소스로 처음 실행하면 앱 메뉴에 **Efantas Desktop** 런처(`~/.local/share/applications/efantas-desktop.desktop`)가 추가되어, 독에 톱니바퀴 대신 Efantas 아이콘이 표시됩니다. 첫 실행에서 톱니바퀴가 그대로 보이면 앱을 다시 실행하십시오. 설치한 앱의 런처는 바꾸지 않습니다. 추가하지 않으려면 `EFANTAS_NO_DESKTOP_ENTRY=1`을 붙여 실행하십시오.

서버가 준비돼 있다면 앱 안에서 연결하십시오. 다음은 로컬 서버 주소를 지정하는 예입니다.

```bash
.venv-desktop/bin/python deploy/desktop_preview/launch.py --api-url http://127.0.0.1:8790
```

앱 실행만으로 서버나 추론 모델이 설치되지는 않습니다.

## 2. 분석 서버를 준비하십시오

설치 옵션을 먼저 확인하십시오. Ubuntu 설치 경로에는 위 ‘시작하기 전에’의 시스템 패키지가 필요합니다.

```bash
bash deploy/install_pc.sh --help
```

한 가지 모드를 선택하십시오. 예시 SSH 주소는 본인의 연결 정보로 바꾸십시오.

```bash
# 이 PC의 NVIDIA GPU로 분석합니다.
bash deploy/install_pc.sh --local

# 지원 임베디드 기기를 연결합니다.
bash deploy/install_pc.sh --jetson user@device.example

# 실제 추론 없이 화면과 샘플 API를 확인합니다.
bash deploy/install_pc.sh --no-edge
```

설치기는 Python 의존성과 사용자 서비스를 준비하고, 모델 몇 개를 받습니다. 요청을 검사하는 언어 분석기, 글자 읽기(OCR) 모델, 얼굴 흐림에 쓰는 얼굴 검출 모델입니다. 감지 모델과 그 엔진은 나중에 앱에서 준비합니다. 다운로드와 저장에 수 GB가 필요할 수 있습니다. 기본 포트가 사용 중이면 `--port` 옵션을 확인하십시오.

## 3. 요청 해석용 LLM을 준비하십시오

자연어 해석은 연결한 서버의 LLM을 사용합니다. 서버의 `LLM_PROVIDER`와 API 인증 정보를 설정하거나, 지원되는 `--local-llm auto` 준비 경로를 사용하십시오. 키는 서버 설정이나 로컬 `.env`에 저장하고 셸 기록에 남기지 마십시오. 변수 형식은 `.env.example`을 참고하십시오.

앱의 **LLM 연결**에서는 채팅 어시스턴트도 설정합니다. 채팅 어시스턴트의 인증 정보와 서버 해석용 설정은 별개입니다. 하나를 선택했다고 다른 연결까지 준비된 것은 아닙니다. `TaskSpec`을 직접 제출하는 경로는 자연어 해석 없이 사용할 수 있습니다.

지원 NVIDIA PC에서 로컬 추론을 준비하려면 설치 명령에 옵션을 붙이십시오.

```bash
bash deploy/install_pc.sh --local --local-llm auto
```

런타임과 모델을 다운로드할 수 있으므로 추천·라이선스·저장 공간·메모리 조건을 먼저 확인하십시오. 지원 임베디드 구성에서는 대신 `--jetson user@device.example --local-llm auto`를 사용하십시오. `--no-edge` 샘플 모드는 로컬 LLM 설치를 건너뜁니다.

샘플 서버의 추가 모델 등록부와 ONNX 보관 사본은 샘플 구성 요소의 자료 폴더 안에 따로 둡니다. 이 PC의 분석 서버에 등록한 모델은 샘플 목록에 나타나지 않습니다. 설치기는 샘플 서비스에 전용 `EFANTAS_EXTRA_MODELS`를 지정하므로 개발 셸의 실제 모델 경로를 상속하지 않습니다. 샘플 자료 폴더를 실제 모델 폴더에 연결하지 마십시오.

구버전 샘플 서비스에 전용 등록부 설정이 없으면 자동으로 재사용하거나 재시작하지 않습니다. 샘플 분석을 마친 뒤 해당 샘플 구성 요소를 제거하고 다시 추가하십시오. 저장 자료는 유지합니다.

## 4. 첫 분석을 완료하십시오

1. 분석 서버를 연결하고 **분석 준비**를 여십시오.
2. 필수 감지기를 준비하십시오. 선택 모델은 목적·크기·라이선스를 확인한 뒤 설치하십시오.
3. **새 분석**에서 사진·영상·지원 실시간 입력을 선택하십시오.
4. 요청을 입력하고 해석·실행 계획을 확인한 뒤 실행하십시오.
5. 진행 상태·결과·근거를 확인하십시오. 실행 성공은 정확도 보장이 아닙니다.

모델을 미리 준비하면 지원 작업을 오프라인으로 실행할 수 있습니다. 검색·다운로드·외부 API·외부 이미지 확인에는 인터넷이 필요합니다. 전체 기능이 오프라인으로 동작하는 것은 아닙니다.

## 선택 언어 분석기

언어 분석기는 요청 문장을 검사하며 앱 화면 언어를 바꾸지 않습니다. 두 번째 요구 파일은 `--no-deps`로 설치하십시오.

```bash
/path/to/server-venv/bin/python -m pip install -r deploy/requirements-pc-lang.txt
/path/to/server-venv/bin/python -m pip install --no-deps -r deploy/requirements-pc-lang-nodeps.txt
```

uv가 만든 서버 venv에는 pip가 없습니다. 같은 인자로 `uv pip install --python /path/to/server-venv/bin/python`을 쓰십시오.

`EFANTAS_SKIP_LANG=1`은 설치기의 해당 단계를 건너뜁니다. 서버의 `EFANTAS_MORPH=off`는 설치된 분석기를 끕니다. 분석기가 없거나 꺼져 있으면 누락된 꾸밈말 검사가 제한되며 서버 자체는 사용할 수 있습니다. 패키지·모델·학습 자료의 조건은 각각 확인하십시오.


[문서 목록](README.ko.md) | [프로젝트 소개](../README.ko.md)
