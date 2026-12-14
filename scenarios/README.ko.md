[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# 시나리오 팩

시나리오 팩은 **사용자가 제공하는 입력 데이터**입니다. 별도의 애플리케이션 코드가 아닙니다. 요청 → 모델 선택 → 레이어 배치 → 실행 → 보고 과정에 필요한 대상, 속성, 영역, 관계, 보조 상태를 정의합니다.

## 먼저 확인하십시오

```bash
python3 deploy/pc_tools/domains.py --list
python3 deploy/pc_tools/domains.py --self-test
```

저장소 루트에서 실행하십시오. `deploy/pc_tools/domains.py`의 `DOMAIN_DIR`이 이 폴더를 가리킵니다.

## 팩 구성

| 경로 | 의미 |
|---|---|
| `scenarios/<name>.json` | 현재 사용하는 평탄 도메인 정의 |
| `scenarios/<name>/domain.json` | 로더가 지원하는 중첩 정의. 같은 이름의 평탄 정의가 있으면 평탄 정의를 우선합니다 |
| `scenarios/<name>/queries/` | 요청과 명세 예시 |
| `scenarios/<name>/README.md` | 팩별 사용 안내와 한계 |

2026-09-15 재편에서 기존 `deploy/pc_tools/domains/` 정의와 `query_spec_*.json` 예시를 이곳으로 옮겼습니다. 현재는 평탄 정의와 예시 폴더가 함께 있습니다. 정의를 `domain.json`으로 옮기기 전에 데스크톱 샘플 픽스처를 포함한 사용처가 평탄 `*.json`뿐 아니라 `*/domain.json`도 복사하는지 확인하십시오.

## 포함된 팩

| 팩 | 정의 | 예시와 범위 |
|---|---|---|
| [도시 교통](urban_street/README.ko.md) | `urban_street.json` | 보행자, 차량, `riding`. `queries/{scenario1,llm_hivis_example,test_green}.json` 예시를 제공합니다 |
| 창고 예시 | `warehouse_demo.json` | 도메인 로더 확인용 예시입니다 |
| [차량 번호판](license_plate/README.ko.md) | `license_plate.json` | 2026-09-16 도입한 물체 감지 팩입니다. 최초의 감지 전용 경로에는 OCR이 없습니다 |
| [포트홀](pothole/README.ko.md) | 정의 파일 없음 | 과거 탐색 결과와 통합 과제를 기록합니다. 바로 실행할 수 있는 팩이 아닙니다 |

팩 문서는 해당 실행 경로와 기록 당시의 결과를 설명합니다. 현재 공통 작업 서버가 제공하는 능력 정보를 대신하지 않습니다.

## 작성 규칙

- 사람이나 차량처럼 속성 그룹으로 판정하면 `kind: attributed`를 쓰십시오. 번호판처럼 감지만으로 대상이 되면 `kind: object`를 쓰십시오. 물체 대상은 `groups: {}`와 `regions: {"full": 1.0}`을 사용합니다.
- 이 폴더에 Python 파일을 추가하지 마십시오. 재사용 알고리즘은 `deploy/pc_tools` 또는 `deploy/jetson_active`에 도메인 중립 이름으로 구현한 뒤 팩 데이터에서 참조하십시오.
- `impl`은 `domains.py`의 `RELATION_IMPLS` 또는 `AUX_IMPLS`에 등록한 구현 이름입니다. 새 알고리즘은 먼저 구현하고 이름을 등록하십시오.
- id(팩, 대상, 관계, 보조 묶음)는 200자 이하의 글이고, 팩 id는 파일 전체에서 한 번만 나옵니다(다른 팩의 id를 그대로 둔 사본은 빠집니다). 설명은 4,000자 이하의 글, 표시 이름은 200자 이하, `label_ko`는 글, `exclude_aux`는 보조 묶음 이름의 목록이나 객체입니다. 규칙을 어기거나 목록에 나가는 요약이 32단계보다 깊거나 1 MiB보다 큰 팩은 사유와 함께 목록에서 빠지고, 다른 팩은 그대로 남습니다.

## 언어 오버레이

팩 파일은 영어로 씁니다. 서버 언어의 낱말(표시 이름, 요청 해석이 맞춰 보는 `aliases`와 `request_keywords`, 설명, 메모, 보고 지침, 예시 요청)은 `deploy/pc_tools/tasks/lang/<언어>/domains/` 아래의 언어 데이터에 있고, 파일이 이 폴더에서 갖는 경로를 그대로 씁니다(`urban_street.json` → `domains/urban_street.json`, `urban_street/queries/scenario1.json` → `domains/urban_street/queries/scenario1.json`). `deploy/pc_tools/domains.py`는 이 폴더의 파일을 읽을 때마다 서버 언어(이번 릴리스에서는 한국어)의 오버레이를 합칩니다. `make_query.py --spec`도 질의 예시를 같은 방식으로 읽습니다.

합치는 규칙(`domains.merge`):

- 두 객체는 키별로 합칩니다. 팩의 키는 자리를 지키고 오버레이의 값을 받습니다. 두 값이 모두 객체이면 같은 방식으로 합칩니다.
- 오버레이에만 있는 키는 값이 문자열일 때만 받습니다. 팩에 자리가 없는 서버 언어의 이름입니다. 이 키는 오버레이의 순서대로 팩의 키 앞에 놓이므로 `display_name`은 이전처럼 `{"ko": …, "en": …}` 순서입니다. 오버레이에만 있는 그 밖의 부분(지우거나 이름을 바꾼 대상·그룹·관계의 낱말처럼, 팩에 더는 자리가 없는 객체나 목록)은 빼므로 팩을 깨뜨리지 않습니다.
- 오버레이의 목록은 팩의 목록을 통째로 바꿉니다(`requests` 같은 번역). 다만 목록에 `"$pack"` 항목이 있으면 그 자리에 팩의 항목이 팩의 순서대로 들어갑니다. 낱말 목록(`aliases`, `request_keywords`)이 이 방식을 씁니다. 그래서 오버레이에는 한국어 낱말만 두며, 팩에서 영어 낱말을 더하거나 빼면 그대로 반영됩니다.
- 문자열, 숫자, true/false, null 은 팩의 값도 그런 값일 때 그 값을 바꿉니다. 종류가 다르면(목록 자리에 객체, 문자열 자리에 목록) 팩의 값을 그대로 둡니다.
- 오버레이는 키를 지울 수 없습니다. 검증은 합친 팩에 대해 합니다.
- 오버레이는 팩과 마찬가지로 파일을 읽을 때마다 새로 읽으므로, 고치면 재시작 없이 반영됩니다. 깨진 오버레이는 깨진 팩 파일처럼 그 팩만 사유와 함께 목록에서 뺍니다.
- 사용자 폴더(`$EFANTAS_HOME/domains`)의 팩에는 오버레이가 없으며 쓴 그대로 읽습니다. 오버레이 파일이 없는 팩도 그대로 읽습니다.
- 서버 언어의 오버레이는 통째로 합칩니다. 함께 실린 다른 언어는 낱말만 줍니다. 표시 이름과 낱말 목록 `aliases` · `request_keywords`(`domains.words_only`)입니다. 그래서 영어 서버에서도 한국어 요청을 알아듣고, 합친 낱말과 속성 설정 지문이 어느 서버에서나 같습니다. 설명 · 메모 · 보고 지침 · 예시 요청은 서버 언어를 따릅니다.

목록 API(`/api/domains`)는 합친 낱말을 보여 주고, 오버레이가 있는 팩이면 다른 언어의 설명도 `source`로 함께 보냅니다(`language`, `description`, 그리고 id별 `relations`·`aux_groups` 설명; `domains.list_entry`). 한국어 서버에서는 팩 자체의 영어 낱말, 영어 서버에서는 한국어 낱말입니다. 앱 언어가 `source.language`와 같으면 앱은 여기서 팩 설명을 보여 줍니다. 관계와 보조 그룹의 설명을 보여 주는 화면은 아직 없습니다. 이름에는 이런 칸이 필요 없습니다. `display_name`에 모든 언어가 이미 들어 있습니다.

제공 팩을 고칠 때는 영어 값(`display_name.en`, 영어 `description`, 영어 별칭과 키워드)을 팩에 두고 한국어 낱말은 오버레이에 두십시오. 항목이 모두 한국어인 목록은 키의 자리를 지키도록 팩에 빈 목록으로 남깁니다. 대상·그룹·관계를 지우거나 이름을 바꿀 때, 또는 한국어 글이 딸린 영어 글을 고칠 때는 오버레이도 함께 고치십시오. `python3 deploy/pc_tools/domains.py --self-test`(`deploy/pc_tools/test_domains.py`가 돌립니다)는 제공 팩마다 한글이 없는지, 혼자서도 검증을 통과하는지, 오버레이가 있는지, id가 파일 이름(또는 폴더 이름)과 같은지, 오버레이에 설명이 있는 자리마다 팩에 영어 설명이 있는지, 그리고 오버레이가 팩에 맞는지(`domains.overlay_drift`: 팩에 자리가 없는 부분, 종류가 다른 부분, 팩의 목록에서 되풀이한 영어 낱말이 없는지) 확인합니다.
