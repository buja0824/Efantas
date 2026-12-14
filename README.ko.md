<p align="center"><a href="https://efantas.ai"><img src="deploy/ops_web/static/desktop/assets/app-icon.svg" width="88" height="88" alt="Efantas"></a></p>

<h1 align="center">Efantas</h1>

<p align="center"><strong>자연어 기반 사진·영상 분석</strong></p>

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

**[공식 사이트: efantas.ai](https://efantas.ai)** · [시작하기](docs/getting-started.ko.md) · [문서 목록](docs/README.ko.md)

요청을 설명하고 모델·처리 계획을 확인한 뒤 근거와 함께 결과를 살펴보십시오. Efantas는 같은 작업·실행 기록을 사용하는 오픈소스 데스크톱 앱과 MCP 도구입니다.

`Preview` · `Desktop + MCP` · [Apache-2.0](LICENSE)

## 이런 작업에 사용합니다

| 사용 예 | 처리 |
|---|---|
| 사진 속 사람 수 확인 | 탐지 → 집계 |
| 번호판에 7이 있는 차량 찾기 | 탐지 → OCR → 문자열 조건 |
| 복합 의상 조건으로 사람 찾기 | 탐지 → 같은 대상의 속성 |

## 소스로 앱을 실행하십시오

Ubuntu 예시입니다. 실제 추론에는 분석 서버와 준비된 모델이 필요합니다.

```bash
sudo apt install -y python3-venv libxcb-cursor0
python3 -m venv .venv-desktop
.venv-desktop/bin/python -m pip install -r deploy/desktop_preview/requirements.txt
.venv-desktop/bin/python deploy/desktop_preview/launch.py
```

## 다운로드

Efantas는 개발 중이며 이 저장소는 소스를 제공합니다. 0.95.0부터 GitHub Releases에 Ubuntu 설치 파일(x86_64)과 앱에 든 라이브러리(Qt · PySide6/shiboken6 · FFmpeg · ICU · Ubuntu 시스템 라이브러리)의 소스를 함께 올립니다. efantas.ai에서도 설치 파일을 제공할 예정입니다. 다운로드 전에 게시된 OS·버전 안내를 확인하십시오. **Windows 10/11은 아직 지원하지 않습니다.** 서버 이식과 네이티브 앱·설치기 시험이 끝나지 않았습니다. macOS는 현재 지원 대상이 아닙니다.

## 언어

앱, 설치 스크립트(`deploy/install_pc.sh`), 분석 서버는 시스템 언어로 시작합니다. 한국어 시스템이면 한국어, 그 밖에는 영어입니다. 한 번 고른 언어는 그대로 유지됩니다. 설치기에서 고르거나 `bash deploy/install_pc.sh --language ko|en`으로 고르면 서버도 스스로 쓰는 글(로그, 기록, 예전 웹 페이지, 명령줄 도구와 MCP 도구의 결과)을 그 언어로 씁니다. 고르지 않으면 서버는 처음 시작할 때의 시스템 언어를 따르고 그대로 유지합니다(이전 판의 기록이 이미 있는 데이터 폴더는 한국어로 남습니다. 바꾸려면 `--language`로 고르십시오). 앱 언어를 나중에 바꾸려면 왼쪽 막대의 **설정**을 누르고 **LLM·앱 설정**에서 **앱 언어 → 표시 언어**를 바꾸십시오. 앱이 보여 주는 내용은 대부분 앱 언어를 따르고, 예전 서버 기능의 일부 응답(모델 등록과 승격, 배포와 체인 편집, 파일 전송, 카메라 스트림, 기기 수색)은 서버 언어를 따릅니다. 요청은 서버 언어와 상관없이 한국어나 영어로 쓸 수 있습니다. 분석 실행기(Jetson 장치, 또는 이 PC에서 분석할 때 이 PC의 로컬 런타임)는 서버 언어를 따릅니다. 서버가 러너를 시작할 때마다 알려 주고, `deploy/pc_tools/provision_jetson.sh`가 Jetson을 설정할 때도 정합니다(고르려면 `--language ko|en`). 실행기의 언어 모델이 읽고 쓰는 글(실행기가 쓰는 알림 문장, 이벤트와 함께 보내는 위치 낱말과 기본 장소)과, 영어 서버에서 보정 판정과 제안의 사유, 되묻기에 답하면 요청에 덧붙는 글은 아직 한국어입니다. 기본 장면 팩의 이름과 설명은 앱 언어를 따릅니다.

## 실행 전에 확인하십시오

준비·완료 표시는 정확도를 보장하지 않습니다. 모름 결과를 유지하고 모델 라이선스·외부 전송·비용을 확인하십시오. 문서 번역이 앱의 현재 한국어·영어 UI 지원 범위를 바꾸지는 않습니다.

[기여 안내](CONTRIBUTING.ko.md) · [이용 약관](TERMS.ko.md) · [보안](SECURITY.ko.md)
