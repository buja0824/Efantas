[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 시험·참조 자산

모델 변환, 엔진 검사, 공통 작업 시험에 사용하는 파일입니다. 파일을 재배포할 때 출처 정보도 함께 유지하십시오.

| 파일 | 용도 | 출처 |
|---|---|---|
| `ref_street.jpg` | 변환 동등성 확인(`export_detector.py`, `export_clip.py`), `verify_engine --smoke`의 실행용 사본, 사람 수 API 시험에 사용하는 실사 이미지 | Wikimedia Commons. 아래 상세 정보를 확인하십시오 |
| `stanford_cars_classes.json` | 차종 속성 판정의 클래스 이름 목록. 데이터셋 이미지는 포함하지 않습니다 | Stanford Cars 데이터셋의 클래스 이름 |

## `ref_street.jpg` 출처

| 항목 | 기록 |
|---|---|
| 원본 제목 | Traffic and pedestrians on Calle Velásquez near Catedral San Nicolás de Bari in Porlamar, Venezuela |
| 작성자 | Wikimedia Commons 기여자 Wilfredor가 직접 촬영했습니다 |
| 라이선스 | **CC0 1.0 Universal Public Domain Dedication**. 해당 선언의 표시 의무는 없으나 출처를 보존합니다 |
| 받은 날짜 | 2026-10-08 |
| 원본 크기 | 2367×1374 |
| 원본 SHA-1 | `2777f46f3ec67af9d3e71fadebb5e5b541e75564`. Commons 기록과 대조했습니다 |
| 변경 사항 | 1280×743으로 축소했습니다. JPEG 품질은 88입니다 |
| 현재 파일 SHA-256 | `ca5c59e58ab29b8b93d2206dd3d8d42c18abf26b468c446443278670f2ab1dd9` |

[원본 파일과 라이선스 기록](https://commons.wikimedia.org/wiki/File:Traffic_and_pedestrians_on_Calle_Vel%C3%A1squez_near_Catedral_San_Nicol%C3%A1s_de_Bari_in_Porlamar,_Venezuela.jpg)

**내용 확인, 2026-10-08:** 현재 PC의 RT-DETR r18vd 감지기에서 점수 ≥ 0.5로 사람 11명, 승용차 3대, 오토바이 1대를 탐지했습니다. 사람 상자 11개 모두 실제 사람인지 눈으로 확인했습니다. 번호판 `001-098`이 보입니다. 이 기록은 해당 자산의 관찰 결과이며 정확도 벤치마크가 아닙니다.
