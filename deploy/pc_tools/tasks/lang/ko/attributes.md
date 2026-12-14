# tasks/attributes.py — Korean words and examples

The Korean words the attribute vocabulary reads live in `attributes.json` next to this file (English parts of mixed word sets in `../en/attributes.json`).
This page gives the glosses and the Korean examples that the code comments used to carry. Changing a word here changes what requests mean — the
word tables are data, the rules stay in the code.

## COLOR

Korean color words → the color name the vocabulary uses. Adjective forms (빨간 "red …"), noun forms (빨강 "red") and the "… color" forms (빨간색) are all listed.

| words | color |
|---|---|
| 빨강 · 빨간 · 빨간색 · 적색 (red, Sino-Korean) | red |
| 주황 · 주황색 | orange |
| 노랑 · 노란 · 노란색 | yellow |
| 초록 · 초록색 · 녹색 (green, Sino-Korean) | green |
| 파랑 · 파란 · 파란색 · 남색 (navy) · 청색 (blue, Sino-Korean) | blue |
| 보라 · 보라색 | purple |
| 분홍 · 분홍색 · 핑크 (pink, loanword) | pink |
| 검정 · 검은 · 검은색 · 까만 · 까만색 | black |
| 흰 · 흰색 · 하얀 · 하얀색 · 흰색의 ("of white color") | white |
| 회색 | gray (also the English spelling `grey`) |
| 갈색 | brown |
| 베이지 · 베이지색 | beige |
| 은색 | silver |
| 금발 (blond hair) | blond (also the English spelling `blonde`) |

## _color (_COLOR_SUFFIX_PATTERN · _COLOR_SUFFIX)

`색` is "color" and `색의` is "of … color". A value not found in COLOR loses that ending (`베이지색의` → `베이지` → beige), and a bare word is
also looked up with `색` added (`회` → `회색` → gray).

## VALUES

| group | Korean words (gloss) → label |
|---|---|
| headwear_style | 비니 (beanie) · 털모자 (wool hat) · 니트 모자 (knit hat) → a knit beanie; 벙거지 (bucket hat) · 챙 모자 (brimmed hat) → a brimmed hat |
| outerwear_material | 가죽 (leather) · 레더 (leather, loanword) → leather; 데님 (denim) · 청 (jeans, "blue") → denim; 패딩 (padded jacket) → puffer; 플리스 · 후리스 (fleece) → fleece |
| headwear | 모자 (hat) · 캡 (cap) → a hat or cap; 헬멧 (helmet) · 안전모 (safety helmet) → a helmet; 없음 (none) → no hat, bare head |
| outerwear | 재킷 · 자켓 (jacket) · 코트 (coat) · 점퍼 (jumper, a casual jacket) → a jacket or coat; 티셔츠 (T-shirt) → a t-shirt; 셔츠 (shirt) → a shirt; 원피스 (one-piece dress) → a dress; 조끼 (vest) · 형광 조끼 (fluorescent vest) · 안전 조끼 (safety vest) → a hi-vis vest |
| eyewear | 안경 (glasses) → wearing glasses; 없음 (none) → not wearing glasses |
| bag | 백팩 (backpack) · 배낭 (rucksack) → carrying a backpack; 핸드백 (handbag) → carrying a handbag; 없음 (none) → carrying nothing |
| gender | 남성 · 남자 (man) → man; 여성 · 여자 (woman) → woman |
| body_type | 세단 (sedan) · 해치백 (hatchback) · 밴 (van) · 승합차 (van, minibus) · 픽업 (pickup) · 트럭 (truck) · 버스 (bus) · 오토바이 (motorcycle) |
| taxi | 택시 (taxi) → a taxi |
| emergency | 경찰차 (police car) · 구급차 (ambulance) · 소방차 (fire truck) |

## KIND_ATTRS

견종 (dog breed) · 품종 (breed, variety) · 종류 (kind) · 차종 (car model) — attribute names that narrow the kind of target.

## _FREE_FALSE · TRUE_WORDS · FALSE_WORDS

- `_FREE_FALSE`: 없음 (none).
- `TRUE_WORDS`: 예 · 네 (yes) · 있음 (present, "there is") · 착용 (wearing) · 착용함 (is wearing).
- `FALSE_WORDS`: 아니오 · 아니요 (no) · 없음 (none) · 미착용 (not wearing) · 안 씀 (not wearing, "does not wear").

## BODY_PARTS

A body part given as the target name is searched like a thing: "얼굴이 몇 개 보여?" (how many faces do you see?).

## generic_resolve

The word split `[a-z\uac00-\ud7a3]+` (written `[a-z가-힣]+` before) keeps runs of a-z and Hangul syllables, so a domain whose labels are Korean is matched word by word
too: with the labels `빨간 지게차` · `노란 지게차` · `멈춘 지게차` (red · yellow · stopped forklift), the value `노란` (yellow) picks the one label that
contains that word, while `지게차` (forklift), a word every label has, picks none.

## choose_domain

`tried` names each domain target tried and, when some conditions do not resolve there, adds the sentence `attributes.choose_domain.failed_conditions`
("(안 되는 조건: …)" — conditions that do not resolve) in the source language. The planner writes the reply from `tried_parts` instead.
