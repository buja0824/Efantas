[English](build-and-integrity.md) | [한국어](build-and-integrity.ko.md) | [日本語](build-and-integrity.ja.md)

# 원본 무결성과 빌드

공개 빌드에는 검사한 공개 원본을 사용하십시오. 내보낸 뒤 파일을 덧붙이거나 manifest를 직접 고치지 마십시오.

## 받은 원본을 확인하십시오

```bash
python3 deploy/pc_tools/public_source.py verify --exact
```

`PUBLIC_SOURCE.json`은 개발 원본 커밋과 파일 지문을 기록합니다. 새 공개 저장소의 커밋은 다른 식별자이며 원본 커밋 값을 그 값으로 바꾸지 마십시오. 지문 검사는 서명이나 바이트 단위 실행 파일 재현을 보장하지 않습니다.

## 빌드 준비

네이티브 실행기는 Qt/PySide6를 사용합니다. 별도 빌드 환경에 `deploy/desktop_preview/packaging/requirements.txt`를 설치하고 `python3 deploy/desktop_preview/packaging/build.py --help`를 확인하십시오. 네이티브 Windows 빌드는 Windows에서 수행해야 합니다. Linux 산출물의 이름만 EXE로 바꾸지 마십시오.

공개 빌드는 원본 변경을 거절합니다. Linux 빌드는 개인 홈 경로가 없는 중립 Python·라이브러리와 동봉 라이브러리의 확인된 출처/고지가 필요합니다. 원본에 포함된 앱/서버 패키지 감사 기록도 보존하십시오.

서버를 포함하는 Linux 설치기는 앱·서버 패키지 감사를 확인한 묶음이 필요합니다. 개발 원본의 `python3 deploy/desktop_preview/packaging/build.py --require-server-notices`는 빌드 전에 두 감사를 요구합니다. 서버 감사가 빠진 공개 원본에 환경 변수만 추가해서 보완할 수는 없습니다. 필요한 기록을 포함한 새 엄격 내보내기 원본을 사용하십시오.

## 고지와 남은 검토

| 파일 | 용도 |
|---|---|
| `THIRD_PARTY_NOTICES.md` | 제3자 고지입니다. 원문 이용 조건을 임의로 고치지 마십시오. |
| `THIRD_PARTY_PACKAGES.json` | 패키지 판과 조사 환경입니다. `not_examined`에 확인하지 못한 범위를 남깁니다. |
| `LICENSE`, `NOTICE` | 프로젝트 코드의 라이선스·고지입니다. 모델/데이터 조건은 별개입니다. |

해시 일치·고지 파일 존재·패키지 감사 완료만으로 저작권/라이선스 의무 검토가 끝나지는 않습니다. 미해결 동봉 고지는 공개 준비 상태를 false로 유지해야 합니다. 실제 설치 내용과 대상 OS는 별도로 검증하십시오.

## 커밋 시각

새 작업은 작성·반영 시각을 UTC(`+0000`)로 기록하며 메시지에도 ISO8601 UTC 시각을 사용합니다. 과거 커밋 시각을 바꾸기 위해 기존 이력을 다시 쓰지 않습니다.


[문서 목록](README.ko.md) | [프로젝트 소개](../README.ko.md)
