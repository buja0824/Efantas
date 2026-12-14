<div align="center">

<img src="deploy/ops_web/static/desktop/assets/app-icon.svg" width="84" height="84" alt="Efantas">

<h1>Efantas</h1>

<p><strong>자연어로 요청하는 사진·영상 분석. LLM이 계획을 세우고, 사용자가 확인하고, CV 모델이 내 GPU에서 실행합니다.</strong></p>

<p>
  <a href="README.md">English</a> ·
  <a href="README.ko.md"><strong>한국어</strong></a> ·
  <a href="README.ja.md">日本語</a>
</p>

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-1f3a31?style=flat-square" alt="라이선스: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/status-preview-2d4a3e?style=flat-square" alt="상태: Preview">
  <img src="https://img.shields.io/badge/platform-Ubuntu%20%7C%20Jetson-2d4a3e?style=flat-square" alt="지원 환경: Ubuntu, Jetson">
  <a href="docs/mcp.ko.md"><img src="https://img.shields.io/badge/interface-Desktop%20%2B%20MCP-2d4a3e?style=flat-square" alt="사용 방식: 데스크톱 앱과 MCP"></a>
</p>

<p>
  <a href="docs/install-from-release.ko.md">설치 파일로 시작하기</a> ·
  <a href="docs/getting-started.ko.md">소스로 시작하기</a> ·
  <a href="docs/README.ko.md">문서 목록</a> ·
  <a href="docs/models.ko.md">모델 안내</a> ·
  <a href="CONTRIBUTING.ko.md">기여 안내</a>
</p>

<p>공식 사이트: <a href="https://efantas.ai">efantas.ai</a> (작업 중, 현재 접속 불가)</p>

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/desktop-ko-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/desktop-ko-light.png">
    <img src="docs/assets/desktop-ko-light.png" alt="Efantas 데스크톱 앱: 분석 서버에 연결된 워크벤치의 홈 화면" width="100%">
  </picture>
</p>

Efantas는 자연어 요청으로 사진, 저장한 영상, 카메라, 화면을 분석하는 오픈소스 데스크톱 앱이자 MCP 도구입니다. 할 일을 적고, 모델과 처리 계획을 확인한 뒤, 근거와 함께 결과를 살펴보세요. 앱과 MCP 클라이언트는 같은 작업 기록과 실행 기록을 사용합니다.

## 데모

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/demo-ko-dark.webp">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/demo-ko-light.webp">
    <img src="docs/assets/demo-ko-light.webp" alt="앱 녹화: 거리 사진을 고르고, 사람이 몇 명인지 묻고, 해석된 요청과 계획을 확인한 뒤 분석을 시작하고, 집계 결과와 번호 상자가 그려지고 얼굴이 흐려진 근거 그림을 봅니다" width="100%">
  </picture>
</p>

*"이 사진에 사람이 몇 명 있어?"라는 요청은 사용자가 확인하는 계획(사람 탐지기, 점수 0.5 이상)이 되고, 답은 근거 그림과 함께 나옵니다. 사람 11명에 번호 상자가 그려지고, 얼굴은 서버가 흐리게 처리했습니다. 이 수는 모델이 낸 값이며, 앱도 '정확도 확인 안 됨'으로 표시합니다.*

*Efantas 0.95.0(한국어 화면)을 Ubuntu 24.04와 NVIDIA RTX 4090에서 녹화했습니다. 분석 서버도 같은 PC에서 실행했습니다. 마지막 장면만 앱 화면이 아니라, 그 실행의 근거 그림을 원래 크기로 보여 줍니다(앱에서는 더 작게 보입니다). 사진: Wilfredor, CC0 1.0, Wikimedia Commons, 크기 줄임([출처 정보](deploy/pc_tools/assets/README.ko.md)).*

## Efantas의 특징

- **실행 전에 계획을 확인합니다.** 로컬 LLM이나 외부 API의 LLM이 요청을 모델과 처리 블록으로 이루어진 실행 계획으로 정리합니다. 요청을 확인하고 계획을 시작하기 전에는 아무것도 실행하지 않습니다.
- **CV 모델은 내 GPU에서 실행합니다.** 탐지, OCR, 속성 확인, 추적은 분석 서버에서 실행합니다. 분석 서버는 이 Ubuntu PC, 다른 Ubuntu PC, 연결한 NVIDIA Jetson 중 하나입니다. LLM은 프레임마다 쓰지 않고 요청을 다룹니다. 사진과 영상은 먼저 동의를 묻는 선택 기능에서만 외부 서비스로 보냅니다.
- **근거를 보여 주고, 판단할 수 없는 것은 모름으로 남깁니다.** 결과는 상자가 그려진 근거 그림과 실행 기록으로 이어집니다. 판단할 수 없는 대상은 `모름`으로 남기고 개수에 넣지 않습니다.
- **앱과 MCP가 같은 서버를 사용합니다.** 데스크톱 앱과 stdio MCP로 연결한 LLM 클라이언트가 같은 분석 서버와 실행 기록을 사용합니다.

```mermaid
flowchart LR
    U["자연어 요청"] --> L["LLM이 요청을 해석<br/>(로컬 또는 외부 API)"]
    L --> P["사용자가 요청과<br/>계획을 확인"]
    P --> R["분석 서버<br/>(Ubuntu PC 또는 Jetson)"]
    R --> CV["CV 모델: 탐지,<br/>OCR, 속성, 추적"]
    CV --> E["답, 근거 그림,<br/>모름 결과"]
```

## 할 수 있는 일

| 요청 예 | 처리 |
|---|---|
| 사진 속 사람 수 세기 | 탐지 → 집계 |
| 번호판에 `7`이 들어간 차량 찾기 | 탐지 → OCR → 문자 조건 |
| 빨간 비니와 검정 가죽 재킷을 입은 사람 찾기 | 탐지 → 같은 사람의 속성 |
| 영상에서 서로 다른 개 추적 수 세기 | 샘플링 → 탐지 → 기본 IoU 추적 |
| 핑크색 텀블러 찾기 | 개방 어휘 검색 → 색 확인 |

지원하는 입력과 한계, 단계별 사용법은 [분석 범위](docs/features.ko.md)와 [따라 하기](docs/how-to/README.ko.md)에서 확인하세요.

## 시작 방법

Ubuntu Linux에서 두 가지 방법 중 하나를 고르세요.

| 방법 | 내용 | 안내 |
|---|---|---|
| 설치 파일 | [GitHub Releases](../../releases)의 파일 하나로 앱과 분석 도구를 설치합니다(x86_64). | [설치 파일로 시작하기](docs/install-from-release.ko.md) |
| 소스 코드 | 이 저장소의 소스에서 터미널 명령으로 앱과 분석 서버를 실행합니다. | [소스로 시작하기](docs/getting-started.ko.md) |

분석은 분석 서버에서 실행합니다. NVIDIA GPU가 있는 이 PC, 다른 Ubuntu PC, 연결한 NVIDIA Jetson 중 하나를 쓸 수 있습니다. 모델은 앱에서 준비합니다. 자세한 내용은 [모델과 로컬 LLM](docs/models.ko.md)을 참고하세요.

<details>
<summary><strong>MCP로 LLM 클라이언트 연결하기</strong></summary>

Efantas에는 앱과 같은 분석 서비스와 실행 기록을 사용하는 stdio MCP 서버가 들어 있습니다. 도구가 하는 일을 확인하기 전에는 읽기 전용(`EFANTAS_MCP_WRITE=off`)으로 시작하세요.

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

권한 정책과 도구 흐름은 [MCP 연결](docs/mcp.ko.md)을 참고하세요.

</details>

## 지원 환경

| 플랫폼 | 상태 | 참고 |
|---|---|---|
| Ubuntu 22.04 이상 (x86_64) | Preview | 설치 파일과 소스 모두 실행할 수 있습니다. 이 PC에서 분석하려면 지원하는 NVIDIA GPU와 드라이버가 필요합니다. 다른 분석 서버에 연결해 쓰는 앱에는 GPU가 필요 없습니다. |
| NVIDIA Jetson | Preview | 분석 기기로 연결하고 `deploy/pc_tools/provision_jetson.sh`로 설정합니다. |
| Windows 10/11 | 아직 지원하지 않음 | 서버 이식과 네이티브 앱·설치기 시험이 끝나지 않았습니다. [Windows 준비](deploy/desktop_preview/packaging/WINDOWS.ko.md)를 참고하세요. |
| macOS | 계획 없음 | 현재 지원 대상이 아닙니다. |

Efantas는 개발 중입니다. Release에는 앱에 든 라이브러리(Qt, PySide6/shiboken6, FFmpeg, ICU, Ubuntu 시스템 라이브러리)의 소스도 함께 올리며, 설치에는 필요하지 않습니다. efantas.ai(작업 중, 현재 접속 불가)에서도 설치 파일을 제공할 예정입니다.

## 언어

앱, 설치 스크립트(`deploy/install_pc.sh`), 분석 서버는 시스템 언어로 시작합니다. 한국어 시스템이면 한국어, 그 밖에는 영어입니다. 한 번 고른 언어는 그대로 유지됩니다.

- 앱 언어는 **설정 → LLM·앱 설정 → 앱 언어 → 표시 언어**에서 바꾸세요.
- 서버와 실행기의 언어는 설치할 때 고르세요: `bash deploy/install_pc.sh --language ko|en`
- 앱 언어를 따르는 것, 서버 언어를 따르는 것, 아직 한국어로만 나오는 것은 [언어 설정](docs/language.ko.md)에 정리했습니다.

## 실행 전 확인

- **준비 완료나 처리 완료 표시가 정확도를 보장하지는 않습니다.** `모름` 결과는 그대로 두고, 결과에 따라 행동하기 전에 근거 그림을 직접 확인하세요.
- **개인정보 기본값.** 근거 그림과 외부로 보내는 그림의 얼굴은 기본으로 흐리게 처리합니다. 인물 식별과 인터넷 사진 수집은 기본으로 꺼져 있으며, 켤 때 앱에서 동의를 받습니다.
- **이 저장소에는 모델 가중치가 없습니다.** 모델은 원래 출처에서 내려받거나 ONNX 파일로 등록하며, 각 모델의 라이선스를 따릅니다. 실행 전에 모델 라이선스, 외부 전송, 비용을 확인하세요.
- **직접 관리하는 환경에서 사용하세요.** Efantas는 여러 사용자가 함께 쓰는 인터넷 서비스가 아닙니다. 서버를 다른 컴퓨터에 열기 전에 [보안 안내](SECURITY.ko.md)를 읽어 주세요.

문서 번역이 앱의 현재 한국어·영어 UI 지원 범위를 바꾸지는 않습니다.

## 문서와 정책

| 문서 | 정책과 참여 |
|---|---|
| [문서 목록](docs/README.ko.md) | [기여 안내](CONTRIBUTING.ko.md) |
| [설치 파일로 시작하기](docs/install-from-release.ko.md) | [이용 약관](TERMS.ko.md) |
| [소스로 시작하기](docs/getting-started.ko.md) | [책임 있는 사용](RESPONSIBLE_USE.ko.md) |
| [따라 하기](docs/how-to/README.ko.md) | [보안](SECURITY.ko.md) |
| [모델과 로컬 LLM](docs/models.ko.md) | [Apache License 2.0](LICENSE) |
| [MCP 연결](docs/mcp.ko.md) | [제3자 고지](THIRD_PARTY_NOTICES.md) |
| [언어 설정](docs/language.ko.md) | |
| [원본과 빌드](docs/build-and-integrity.ko.md) | |
