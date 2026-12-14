# tasks/morph_ctx.py — Korean words and examples

`morph_ctx.py` tells apart, in a Korean request, the part that says where or when the photo or video was taken (the background, `capture_context`) and the words that narrow the target by a place or a time inside the scene (`scene_narrowing`). It reads the morphemes of the Kiwi analyzer.

The Korean words it compares live in `morph_ctx.json` next to this file. The code reads them once at import (`langdata.load("ko", "morph_ctx")`) and rebuilds each one under the name the rules use: a word class becomes a `set` (`MEDIA_STRICT` = MEDIA minus `media_strict_excludes`, `THING_VERB` = SHOOT plus `thing_verb_adds`, `BODY_ANY` = BODY plus `body_any_adds`), a list that one rule compares becomes a `tuple` in its order, and a string stays a string. Changing a word here changes what requests mean: the words are data, the rules stay in the code.

This page keeps the glosses and the Korean examples that the comments and docstrings of the code used to carry (word for word); the code comments now give their English glosses. There is no English or Japanese data for this module: it reads the tokens of Korean requests only. `CCTV` · `cctv` in MEDIA and DEVICE are the Latin spelling Korean requests use (Kiwi tags it SL), so they stay in the Korean file.

## The module: background and narrowing

- Background: the anchor is a noun pointing at a photo, video or camera — “이 주차장 사진에서” (in this parking-lot photo) · “어제 저녁 주방 영상에서” (in the kitchen video from last evening) · “현관 카메라에” (on the front-door camera) · “지난주에 찍은 건데,” (I took this last week,). Only words attached to that noun count as background.
- Place words without an anchor are not touched — “주방에 사람 있어?” (anyone in the kitchen?) · “마당에 있는 개” (the dog in the yard): the sentence alone cannot tell which it is.
- The interpretation passes the background along with the request as its `Background:` line (the old docstring named the line by its Korean label '배경:').
- Narrowing inside the scene: the position of the target (“문 앞에 있는” that is in front of the door · “선반 위의” on the shelf · “왼쪽 줄에” in the left row) and words that select by time (“처음 10초 동안” during the first 10 seconds · “3시 이후에” after 3 o'clock).

## Word classes

The key in `morph_ctx.json` is the code's name in lower case (the three part lists are named in their headings).

### MEDIA

Nouns pointing at a photo, a video, a screen or a camera — the anchor of the background.

사진 (photo) · 영상 (video) · 동영상 (video clip) · 화면 (screen) · 카메라 (camera) · 캠 (cam) · 펫캠 (pet cam) · 바디캠 (body cam) · 액션캠 (action cam) · 블박 (dashcam, short for 블랙박스) · CCTV (CCTV, in Latin letters) · cctv (the same in lower case) · 씨씨티비 (CCTV, spelled in Hangul) · 녹화본 (recorded copy) · 블랙박스 (dashcam, literally 'black box') · 이미지 (image) · 비디오 (video) · 캡처 (capture, screenshot) · 스크린샷 (screenshot) · 클립 (clip) · 촬영본 (filmed copy) · 녹화 (recording) · 라이브 (live) · 웹캠 (webcam) · 홈캠 (home cam) · 폰캠 (phone cam) · 스냅 (snapshot) · 사진첩 (photo album) · 앨범 (album) · 짤 (pic, slang) · 움짤 (animated pic or GIF, slang) · 풀영상 (full video) · 원본 (original) · 모니터 (monitor) · 중계 (relay broadcast) · 방송 (broadcast) · 스트림 (stream) · 피드 (feed) · 컷 (cut, shot) · 샷 (shot) · 프레임 (frame) · 장면 (scene) · 그림 (picture, drawing) · 파일 (file) · 기록 (record) · 녹화분 (recorded portion) · 촬영분 (filmed portion)

### MEDIA_STRICT (`media_strict_excludes`)

MEDIA without these words: nouns that are a photo, video or camera by themselves. The words left out can also be things in the scene or parts of the footage; they count only with a telling particle.

모니터 (monitor) · 방송 (broadcast) · 그림 (picture, drawing) · 파일 (file) · 기록 (record) · 장면 (scene) · 컷 (cut, shot) · 샷 (shot) · 프레임 (frame) · 원본 (original) · 앨범 (album) · 화면 (screen)

### CAPTURE

Predicate stems (and nouns) of shooting, recording, storing, sending or receiving footage.

찍 (shoot, take a photo) · 찍히 (be shot, be caught on camera) · 촬영하 (film) · 촬영되 (be filmed) · 녹화하 (record) · 녹화되 (be recorded) · 캡처하 (capture) · 캡쳐하 (capture, the other spelling) · 담 (put in, capture in a photo) · 담기 (be captured in) · 남기 (leave, keep a record) · 올리 (upload, post) · 보내 (send) · 받 (receive) · 저장하 (save) · 촬영 (filming) · 녹화 (recording) · 캡처 (capture, screenshot) · 찍어두 (shoot and keep) · 찍어놓 (shoot and keep, the other form) · 따 (take a clip) · 뽑 (pull out, print a photo)

### REQUEST

Predicate stems that ask for something to be done, or whether something is there.

찾 (find) · 세 (count) · 알리 (let know) · 확인하 (check) · 확인 (check, the noun) · 읽 (read) · 보이 (be seen) · 있 (be there) · 없 (not be there) · 나오 (come out, appear) · 계시 (be there, honorific) · 가르치 (teach, tell) · 말하 (say) · 궁금하 (wonder) · 부탁하 (ask a favour) · 부탁 (request, the noun) · 추적하 (track) · 따라가 (follow) · 지켜보 (watch over) · 살피 (look around) · 체크하 (check) · 체크 (check, the noun) · 카운트하 (count) · 카운트 (count, the noun) · 구하 (find, get) · 뽑 (pick out) · 표시하 (mark) · 표시 (mark, the noun) · 보 (see, look) · 되 (become, be done) · 나타나 (appear) · 등장하 (appear, show up) · 지나가 (pass by) · 모르 (not know) · 알 (know) · 주 (give; '…해 주다' is 'do … for me') · 줄 (give, a form of 주) · 드리 (give, humble) · 주시 (give, honorific) · 싶 (want to) · 하 (do)

### ASKW

Question words.

몇 (how many) · 얼마 (how much) · 어디 (where) · 누구 (who) · 뭐 (what) · 무엇 (what) · 어떤 (what kind of) · 무슨 (what) · 어느 (which) · 언제 (when) · 어떻 (how) · 왜 (why) · 얼마나 (how much, how long)

### REL

Position nouns. The list names 주위 twice, as the old literal did (the set keeps it once).

위 (on, above, top) · 앞 (front, in front of) · 옆 (beside, side) · 뒤 (behind, back) · 밑 (under) · 아래 (below, bottom) · 사이 (between) · 근처 (near) · 주변 (around) · 주위 (around) · 곁 (by the side of) · 맞은편 (opposite) · 건너편 (across) · 너머 (beyond) · 안쪽 (inner side) · 바깥쪽 (outer side) · 뒤쪽 (back side) · 앞쪽 (front side) · 옆쪽 (side) · 왼쪽 (left) · 오른쪽 (right) · 좌측 (left side) · 우측 (right side) · 가운데 (middle) · 중앙 (centre) · 구석 (corner) · 모서리 (edge, corner) · 한가운데 (dead centre) · 꼭대기 (top) · 끝 (end, tip) · 가장자리 (edge) · 둘레 (around) · 양옆 (both flanks) · 양쪽 (both sides) · 위쪽 (upper side) · 아래쪽 (lower side) · 밖 (outside) · 바깥 (outside) · 안 (inside, within) · 속 (in, inside) · 내부 (interior) · 외부 (exterior) · 뒷줄 (back row) · 앞줄 (front row) · 뒷쪽 (back side, the other spelling) · 윗줄 (upper row) · 아랫줄 (lower row) · 왼편 (left side) · 오른편 (right side) · 건너 (across) · 앞뒤 (front and back) · 주위 (around) · 부근 (vicinity) · 인근 (vicinity) · 방향 (direction) · 쪽 (side) · 편 (side) · 측 (side) · 칸 (compartment, cell) · 층 (floor, storey) · 줄 (row, line) · 열 (row, column) · 번째 (-th, ordinal) · 차로 (lane) · 차선 (lane) · 구역 (zone) · 통로 (aisle) · 코너 (corner)

### SIDE

Position nouns that name a side or a part of the frame by themselves.

왼쪽 (left) · 오른쪽 (right) · 좌측 (left side) · 우측 (right side) · 가운데 (middle) · 중앙 (centre) · 구석 (corner) · 모서리 (edge, corner) · 한가운데 (dead centre) · 위쪽 (upper side) · 아래쪽 (lower side) · 앞쪽 (front side) · 뒤쪽 (back side) · 뒷쪽 (back side, the other spelling) · 가장자리 (edge) · 끝 (end, tip) · 왼편 (left side) · 오른편 (right side) · 뒷줄 (back row) · 앞줄 (front row) · 윗줄 (upper row) · 아랫줄 (lower row) · 양쪽 (both sides) · 양옆 (both flanks) · 상단 (top part) · 하단 (bottom part) · 좌상단 (top left) · 우상단 (top right) · 좌하단 (bottom left) · 우하단 (bottom right)

### WEAK

A position word only when preceded by a noun, a number or '맨/왼/오른' (the very / left / right).

쪽 (side) · 편 (side) · 측 (side) · 칸 (compartment, cell) · 층 (floor, storey) · 줄 (row, line) · 열 (row, column) · 번째 (-th, ordinal) · 방향 (direction) · 안 (inside, within) · 속 (in, inside) · 밖 (outside) · 끝 (end, tip) · 차로 (lane) · 차선 (lane) · 구역 (zone) · 통로 (aisle) · 코너 (corner)

### INSIDE

'in · inside · within'.

안 (inside, within) · 속 (in, inside) · 내부 (interior) · 내 (within)

### UNIT

Time units.

초 (second) · 분 (minute) · 시간 (hour, time) · 시 (o'clock)

### TMARK

Words after a time that make it a selection.

동안 (during) · 이후 (after) · 이전 (before, previous) · 전 (before) · 후 (after) · 뒤 (after, later) · 이상 (or more) · 이내 (within) · 사이 (between two times) · 만 (after; '10분 만에' is 'after 10 minutes'; as a particle, only) · 부터 (from) · 까지 (until) · 간 (for a span) · 째 (-th; '10분째' is 'for 10 minutes now') · 넘 (exceed) · 지나 (pass) · 경과하 (elapse) · 안 (inside, within) · 내 (within) · 쯤 (about) · 경 (around) · 에 (at, in) · 무렵 (around the time)

### TLEAD

Words before a time that make it a selection.

처음 (beginning, first) · 마지막 (last) · 초반 (early part) · 후반 (latter part) · 첫 (first) · 끝 (end, tip) · 시작 (start) · 직전 (right before) · 직후 (right after) · 최근 (recent) · 지난 (last, past) · 오전 (morning, a.m.) · 오후 (afternoon, p.m.) · 새벽 (dawn) · 밤 (night) · 저녁 (evening) · 아침 (morning) · 낮 (daytime) · 지금 (now)

### DEVICE

Recording devices (they can be mounted 'X 앞/위', in front of / on X). The rest of MEDIA are pictures or screens.

카메라 (camera) · 캠 (cam) · CCTV (CCTV, in Latin letters) · cctv (the same in lower case) · 씨씨티비 (CCTV, spelled in Hangul) · 웹캠 (webcam) · 홈캠 (home cam) · 폰캠 (phone cam) · 펫캠 (pet cam) · 바디캠 (body cam) · 액션캠 (action cam) · 블랙박스 (dashcam, literally 'black box') · 블박 (dashcam, short for 블랙박스)

### SHOOT

Predicates meaning 'to shoot' — their object can only be the footage.

찍 (shoot, take a photo) · 찍히 (be shot, be caught on camera) · 촬영하 (film) · 촬영되 (be filmed) · 녹화하 (record) · 녹화되 (be recorded) · 캡처하 (capture) · 캡쳐하 (capture, the other spelling) · 촬영 (filming) · 녹화 (recording) · 캡처 (capture, screenshot) · 찍어두 (shoot and keep) · 찍어놓 (shoot and keep, the other form)

### THING_VERB (`thing_verb_adds`)

SHOOT and these words: '…ㄴ 것/거/건' (the thing that was …) is a photo/video only after verbs like '찍다' (shoot) · '보내다' (send) (not '담긴 것' (the thing it holds) · '남긴 것' (the thing left) · '뽑은 것' (the thing picked)).

보내 (send) · 받 (receive) · 올리 (upload, post) · 저장하 (save)

### SEQ

Order words — '첫 장면 · 마지막 컷' (first scene · last cut) select a piece of the video (not where/when it was shot).

첫 (first) · 마지막 (last) · 처음 (beginning, first) · 다음 (next) · 이전 (previous) · 끝 (end)

### ON_IN

Contained · placed — 'X 속 사진' (photo in X) · 'X 위 모니터' (monitor on X) are objects placed in the scene.

속 (in) · 안 (inside) · 위 (on) · 밑 (under) · 아래 (under, below)

### COUNTER

Counters for devices and pictures — '카메라 몇 대' (how many cameras) counts the noun itself.

대 (counter for machines and vehicles) · 개 (counter for things) · 장 (counter for sheets and photos) · 편 (counter for films and episodes) · 점 (counter for items and works) · 컷 (counter for cuts and shots)

### COUNT_NOUN

Nouns meaning a number ('모니터의 개수', the number of monitors).

수 (number) · 개수 (count) · 갯수 (count, the other spelling) · 대수 (number of machines or vehicles) · 숫자 (number)

### SHOW_EXTRA

Predicates meaning '(사진 · 영상에) 나온다' (appears in the photo/video) — on top of REQUEST · CAPTURE.

잡히 (be caught on camera) · 비치 (show, be reflected) · 들어오 (come into view) · 포착 (capture, catch) · 감지 (detection) · 등장 (appearance) · 인식 (recognition) · 탐지 (detection) · 검출 (detection)

### PART_NOUN

Units that divide the flow of a video.

장면 (scene) · 컷 (cut, shot) · 샷 (shot) · 프레임 (frame) · 씬 (scene, loanword)

### SEQ_PART

Parts of a timeline/sequence.

처음 (beginning, first) · 마지막 (last) · 끝 (end, tip) · 중간 (middle) · 초반 (early part) · 중반 (middle part) · 후반 (latter part) · 전반 (first half) · 초반부 (early part) · 중반부 (middle part) · 후반부 (latter part) · 전반부 (first half) · 앞부분 (front part) · 뒷부분 (back part) · 끝부분 (end part) · 도입부 (opening) · 막바지 (final stage)

### BOUND

Nouns that mean only before/after.

이후 (after) · 이전 (before, previous) · 직후 (right after) · 직전 (right before)

### CLAUSE_T

Before/after nouns — after a predicate they express time ('문 닫은 뒤에' after the door closed · '끝나기 전에' before it ends).

후 (after) · 뒤 (after) · 전 (before) · 다음 (next, after)

### TOD

Times of day.

자정 (midnight) · 정오 (noon) · 새벽 (dawn) · 아침 (morning) · 오전 (morning, a.m.) · 점심 (lunchtime) · 낮 (daytime) · 오후 (afternoon, p.m.) · 저녁 (evening) · 밤 (night) · 한밤중 (middle of the night) · 심야 (late night) · 야간 (night-time) · 주간 (daytime)

### TIME_HEAD

'time' nouns that head a time phrase: '퇴근 시간에' (at quitting time) · '새벽 시간대에' (in the dawn hours) · '점심 때' (at lunchtime).

시간 (hour, time) · 시간대 (time slot) · 때 (time, when)

### TPOINT

A point or a span in the flow ('1분 15초 지점' the 1 min 15 s point · '30초 구간' the 30-second section).

지점 (point) · 시점 (point in time) · 구간 (section, span)

### POS_EXTRA

Corner synonym · '-가' edge nouns (가, 'edge', as in 창가 by the window) · named seats · the SIDE words REL never listed.

모퉁이 (street corner) · 창가 (by the window) · 길가 (roadside) · 문가 (by the door) · 물가 (waterside) · 강가 (riverside) · 운전석 (driver's seat) · 조수석 (passenger seat) · 상단 (top part) · 하단 (bottom part) · 좌상단 (top left) · 우상단 (top right) · 좌하단 (bottom left) · 우하단 (bottom right)

### DIR_STEM

Direction stems that a 'side' syllable (쪽 · 편 · 측) can follow in _derived.

위 (up) · 윗 (upper) · 아래 (down) · 아랫 (lower) · 앞 (front) · 뒤 (back) · 뒷 (back) · 옆 (side) · 안 (inside) · 바깥 (outside) · 왼 (left) · 오른 (right) · 건너 (across) · 맞은 (facing, as in 맞은편 'opposite') · 양 (both) · 좌 (left) · 우 (right)

### LATERAL

Left · right · both sides.

왼쪽 (left) · 오른쪽 (right) · 양쪽 (both sides) · 좌측 (left side) · 우측 (right side) · 왼편 (left side) · 오른편 (right side)

### BODY

Paired body parts ('왼쪽 팔에 깁스한', with a cast on the left arm, is not a position in the scene).

팔 (arm) · 다리 (leg) · 손 (hand) · 발 (foot) · 눈 (eye) · 귀 (ear) · 어깨 (shoulder) · 무릎 (knee) · 손목 (wrist) · 발목 (ankle) · 뺨 (cheek) · 볼 (cheek) · 가슴 (chest) · 옆구리 (flank) · 허벅지 (thigh) · 팔꿈치 (elbow) · 손가락 (finger) · 발가락 (toe)

### BODY_ANY (`body_any_adds`)

BODY and these words: body parts — '위 · 뒤 · 옆' (on · behind · beside) of them describe the outfit or posture of the target itself.

머리 (head, hair) · 목 (neck) · 허리 (waist) · 얼굴 (face) · 배 (belly) · 이마 (forehead) · 입 (mouth) · 코 (nose) · 턱 (chin) · 엉덩이 (buttocks) · 등허리 (lower back) · 뒷목 (nape) · 손등 (back of the hand) · 발등 (top of the foot) · 정수리 (crown of the head) · 몸 (body)

### TIERED

Things counted in floors/decks ('3층 건물' a 3-storey building · '2층 버스' a double-decker bus).

건물 (building) · 빌딩 (building, loanword) · 주택 (house) · 집 (house, home) · 버스 (bus) · 침대 (bed) · 케이크 (cake) · 탑 (tower)

### ATTACH

Predicates meaning 'attached to' — the camera in '카메라에 달린 렌즈' (the lens on the camera) is the object itself.

붙 (stick to) · 달리 (hang, be attached) · 걸리 (hang on) · 묻 (be stained with) · 꽂히 (be stuck in) · 끼 (be fitted, be wedged) · 매달리 (dangle) · 씌우 (cover) · 얹히 (be placed on) · 감기 (be wound around)

### EXISTV

Predicates of being there or appearing.

있 (be there) · 없 (not be there) · 보이 (be seen) · 나오 (come out, appear) · 나타나 (appear) · 지나가 (pass by) · 등장하 (appear, show up)

## Words single rules compare

Each one below is a module-level name loaded from `morph_ctx.json` (key: the name in lower case).

| name | used in | words |
|---|---|---|
| DIR_SUFFIX | `_derived` | 쪽편측 (the syllables 쪽 · 편 · 측, all 'side') — string; one character is looked up in it |
| FLOOR | `_derived` · `scene_narrowing` | 층 (floor, storey) — string |
| FLOOR_STEM | `_derived` | 위 (up) · 윗 (upper) · 아래 (down) · 아랫 (lower) · 꼭대기 (top) — tuple |
| SEAT_LEAD | `_derived` | 앞뒷옆윗 (the syllables 앞 · 뒷 · 옆 · 윗: front · back · side · upper) — string; one character is looked up in it |
| SEAT_LEAD_LOWER | `_derived` | 아랫 (lower) — string; compared with the first two characters |
| SEAT_TAIL | `_derived` | 좌석 (seat) · 자리 (place, seat) · 줄 (row, line) · 칸 (compartment, cell) — tuple |
| CUT_EC | `_segments` | 데 (the end of the connective ending '…ㄴ데', '…, and / but') · 데요 (its polite form) — tuple |
| THING | `_is_media` · `_scene_object` · `_intro` | 것 (thing) · 거 (thing, colloquial) · 건 (thing as topic, contracted from 것은) — tuple |
| THING_NNG | `_is_media` | 건 (thing as topic, contracted from 것은) — string; the contracted 'thing' when the analyzer tags it as a common noun |
| ORDINAL | `_scene_object` · `scene_narrowing` | 째 (-th, the ordinal suffix of 번째) — string |
| CHAIN_NOUN | `_chain_end` | 속 (in, inside) · 안 (inside, within) · 내 (within) · 상 (on; '화면 상' is 'on the screen') · 기준 (basis; '영상 기준' is 'going by the video') · 실시간 (real-time, live) · 쪽 (side) · 번 (number; '2번' is 'no. 2') · 호 (number; '3호' is 'no. 3') · 한 (one) · 장 (sheet, a counter) · 개 (piece, a counter) — tuple |
| MEDIA_TAIL | `_chain_end` | 본 (copy, as in 녹화본) · 분 (portion, as in 촬영분) · 물 (material, as in 영상물) — tuple |
| OWNER_NP | `_walk_back` | 우리 (we, our) · 저희 (we, our, humble) · 이거 (this thing) · 이것 (this thing) · 그거 (that thing) · 저거 (that thing over there) · 여기 (here) · 내 (my) · 제 (my, humble) — tuple |
| WHEN_MAG | `_walk_back` | 어제 (yesterday) · 오늘 (today) · 그저께 (the day before yesterday) · 방금 (just now) · 아까 (a while ago) · 지금 (now) · 어젯밤 (last night) · 오늘밤 (tonight) — tuple |
| MUTE_NOUN | `_says_something` | 속 (in, inside) · 안 (inside, within) · 내 (within) · 상 (on; '화면 상' is 'on the screen') · 기준 (basis; '영상 기준' is 'going by the video') · 실시간 (real-time, live) · 쪽 (side) · 번 (number; '2번' is 'no. 2') · 호 (number; '3호' is 'no. 3') · 장 (sheet, a counter) · 개 (piece, a counter) — tuple; CHAIN_NOUN without 한 |
| SAYS_WHEN_MAG | `_says_something` | 어제 (yesterday) · 오늘 (today) · 그저께 (the day before yesterday) · 방금 (just now) · 아까 (a while ago) · 어젯밤 (last night) · 오늘밤 (tonight) — tuple; WHEN_MAG without 지금 |
| DEMONSTRATIVE | `_intro` · `scene_narrowing` | 이 (this) · 그 (that) · 저 (that over there) — tuple |
| TOPIC | `_intro` | 은 (topic particle after a consonant) · 는 (topic particle after a vowel) · ㄴ (contracted topic particle, compatibility jamo U+3134) · ᆫ (contracted topic particle, conjoining jamo U+11AB) — tuple; the contracted topic particle in its two code points |
| LIGHT_VERB | `_has_request` | 하 (do) · 되 (become, be done) · 주 (give, the auxiliary 'do … for me') · 보 (try, the auxiliary) — tuple |
| SHOT_VERB | `capture_context` | 찍 (shoot, take a photo) · 촬영하 (film) · 녹화하 (record) · 캡처하 (capture) · 캡쳐하 (capture, the other spelling) — tuple |
| HOW_MANY | `capture_context` · `scene_narrowing` | 몇 (how many) — string |
| LOC_NOUN | `capture_context` | 속 (in, inside) · 안 (inside, within) · 내 (within) · 상 (on; '화면 상' is 'on the screen') · 기준 (basis; '영상 기준' is 'going by the video') — tuple |
| IN_NOUN | `capture_context` | 속 (in, inside) · 안 (inside, within) · 내 (within) — tuple |
| MONITOR | `capture_context` | 모니터 (monitor) — string |
| LOC_JKB | `capture_context` | 에서 (in, at, from) · 에 (at, in) · 에서는 (in …, as topic) · 에는 (at …, as topic) · 으로 (to, by, after a consonant) · 로 (to, by) · 에도 (at … too) · 에선 (in …, contracted topic) · 엔 (at …, contracted topic) · 에서도 (in … too) · 상에서 (on …; '화면 상에서' is 'on the screen') · 상에 (on …) · 속에 (in …) · 안에 (inside …) — tuple |
| FROM_JKB | `capture_context` | 에서 (in, at, from) — string; looked up as a part of the particle |
| FROM_JKB_SHORT | `capture_context` | 에선 (in …, contracted topic) — string |
| AT_JKB | `capture_context` | 에 (at, in) · 에는 (at …, as topic) · 엔 (at …, contracted topic) · 에도 (at … too) — tuple |
| TOPIC_ALSO | `capture_context` | 은 (topic particle after a consonant) · 는 (topic particle after a vowel) · ㄴ (contracted topic particle, compatibility jamo U+3134) · 도 (also, too) — tuple |
| WHERE | `capture_context` | 어디 (where) — string |
| COPULA_JX | `capture_context` | 이야 (it is, after a consonant) · 야 (it is) · 이요 (it is, polite) — tuple |
| WATCH_VERB | `capture_context` | 보 (watch) · 돌려보 (replay) · 확인하 (check) · 살펴보 (look over) · 틀 (play a video) — tuple |
| CUT_EC_TAIL | `capture_context` | 데 (the end of the connective ending '…ㄴ데', '…, and / but') — string |
| WATCH_VERB_BARE | `capture_context` | 보 (watch) · 돌려보 (replay) · 살펴보 (look over) · 틀 (play a video) — tuple; WATCH_VERB without 확인하 |
| WATCH_EC | `capture_context` | 면 (if) · 니 (since, when) · 니까 (because) · 았더니 (when I did) · ㄴ데 (…, and / but) · 는데 (…, and / but) — tuple |
| ADD_TAIL | `scene_narrowing.add` | 에 (at, in) · 에서 (in, at, from) · 의 (of) · 으로 (to, by, after a consonant) · 로 (to, by) · 쪽 (side) · 간 (for a span) · 째 (-th, the ordinal suffix of 번째) · 에만 (only at) · 에서만 (only in) — tuple |
| GI_ETN | `scene_narrowing` | 기 ('-ing', the nominal ending) — string |
| BEFORE | `scene_narrowing` | 전 (before) — string |
| AGO_MAG | `scene_narrowing` | 방금 (just) · 조금 (a little) · 좀 (a bit) · 얼마 (not long; '얼마 전' is 'not long ago') · 한참 (a long while) — tuple |
| ABOUT | `scene_narrowing` | 쯤 (about) — string |
| SEQ_JKB | `scene_narrowing` | 에 (at, in) · 에서 (in, at, from) · 에만 (only at) · 에서만 (only in) · 에는 (at …, as topic) · 엔 (at …, contracted topic) · 에도 (at … too) — tuple |
| TO_JKB | `scene_narrowing` | 으로 (to, by, after a consonant) · 로 (to, by) — tuple |
| RANGE_JX | `scene_narrowing` | 부터 (from) · 까지 (until) · 만 (only) — tuple |
| START_END | `scene_narrowing` | 처음 (beginning, first) · 끝 (end, tip) — tuple |
| PART_LEAD | `scene_narrowing` | 앞 (front) · 뒤 (back) · 뒷 (back) · 끝 (end) · 첫 (first) · 윗 (upper) · 아랫 (lower) · 위 (top) · 아래 (bottom) · 가운데 (middle) · 시작 (start) — tuple |
| PART | `scene_narrowing` | 부분 (part) — string |
| PART_JKB | `scene_narrowing` | 에 (at, in) · 에서 (in, at, from) · 에만 (only at) · 에서만 (only in) · 에는 (at …, as topic) — tuple |
| FROM_UNTIL | `scene_narrowing` | 부터 (from) · 까지 (until) — tuple |
| TOD_JKB | `scene_narrowing` | 에 (at, in) · 에는 (at …, as topic) · 에만 (only at) · 엔 (at …, contracted topic) — tuple |
| TIME_HEAD_J | `scene_narrowing` | 에 (at, in) · 에는 (at …, as topic) · 에만 (only at) · 엔 (at …, contracted topic) · 부터 (from) · 까지 (until) — tuple; TOD_JKB and 부터 · 까지 |
| TIMES | `scene_narrowing` | 번 (time, times, number) — string |
| DISTANCE | `scene_narrowing` | 가까이 (near) · 멀리 (far) — tuple |
| DISTANCE_VERB | `scene_narrowing` | 있 (be there) · 보이 (be seen) · 서 (stand) · 떨어지 (be apart) — tuple |
| MIDDLE | `scene_narrowing` | 중간 (middle) — string |
| RIGHT_THERE | `scene_narrowing` | 바로 (right; '바로 밑' is 'right under') — string |
| LEAD_WORD | `scene_narrowing` | 맨 (the very; '맨 아래' is 'the very bottom') · 제일 (most) · 가장 (most) · 왼 (left) · 오른 (right) · 첫 (first) · 양 (both) · 바로 (right; '바로 밑' is 'right under') — tuple |
| HERE_NP | `scene_narrowing` | 여기 (here) · 거기 (there) · 저기 (over there) · 어디 (where) — tuple |
| BETWEEN | `scene_narrowing` | 사이 (between) · 가운데 (middle) · 중앙 (centre) — tuple |
| FRONT | `scene_narrowing` | 앞 (front) — string |
| TEAM | `scene_narrowing` | 편 (side, a team) · 측 (side, a party) — tuple |
| PLURAL | `scene_narrowing` | 들 (plural suffix '-s') — string |
| AMONG | `scene_narrowing` | 가운데 (among, middle) — string |
| END | `scene_narrowing` | 끝 (end, tip) — string |
| UNTIL | `scene_narrowing` | 까지 (until) — string |
| BOTH_SIDES | `scene_narrowing` | 양쪽 (both sides) · 양옆 (both flanks) · 앞뒤 (front and back) — tuple |
| ALL_MAG | `scene_narrowing` | 다 (all) · 모두 (all) · 전부 (all) — tuple |
| AT_OR_IN | `scene_narrowing` | 에 (at, in) · 에서 (in, at, from) — tuple |
| AT | `scene_narrowing` | 에 (at, in) — string |
| NAMED_LEAD | `scene_narrowing` | 맨 (the very; '맨 아래' is 'the very bottom') · 왼 (left) · 오른 (right) · 첫 (first) · 양 (both) · 이 (this) · 그 (that) · 저 (that over there) — tuple |
| FEW_MM | `scene_narrowing` | 한 (one) · 두 (two) · 세 (three) · 네 (four) · 반 (half) — tuple |
| HALF | `scene_narrowing` | 반 (half) — string |
| NOW | `scene_narrowing` | 지금 (now) — string |
| DURING | `scene_narrowing` | 동안 (during) · 간 (for a span) — tuple |
| HOUR | `scene_narrowing` | 시 (o'clock) — string |
| SINCE | `scene_narrowing` | 부터 (from) · 이후 (after) · 지난 (last, past) · 최근 (recent) — tuple |
| WITHIN | `scene_narrowing` | 안 (inside, within) · 후 (after) · 뒤 (later) · 내 (within) · 에 (at) — tuple |
| PRESENCE_VERB | `scene_narrowing` | 있 (be there) · 없 (not be there) · 보이 (be seen) · 나오 (come out, appear) · 나타나 (appear) · 지나가 (pass by) · 등장하 (appear, show up) · 되 (become, be done) · 하 (do) — tuple |

## Functions

The Korean examples behind each rule, as the comments and docstrings had them, with their English glosses.

### _derived

Built position words Kiwi gives as one noun:

- a direction stem + '쪽/편/측' (side): '윗쪽' (upper side) · '뒤편' (back side);
- '위/아래' (up/down) + '층' (floor): 위층 (upper floor) · 아랫층 (lower floor) · 꼭대기층 (top floor);
- '앞/뒷/옆/윗/아랫' (front/back/side/upper/lower) + '좌석/자리/줄/칸' (seat/place/row/compartment): '뒷좌석' (back seat) · '앞자리' (front seat).

### _adn

A predicate in adnominal form: '있는' (that is) · '서 있는' (that is standing) · '주차된' (parked). A noun + a verb/adjective suffix is one stem:
'말하' (to say: 말 + 하) · '주차되' (to be parked: 주차 + 되) · '촬영되' (to be filmed: 촬영 + 되).

### _segments

A clause ends after a final ending · a period · a comma · '~ㄴ데/~는데' — the connective endings "…, and / but" that give the background before the
request (CUT_EC holds how they end: 데 · 데요).

### _is_media

The bound noun 것/거/건 (thing) after a THING_VERB in adnominal form is the footage: '찍은 건데' (it is the one (I) shot, and …) · '찍은 거야' (it is the
one (I) shot).

### _scene_object

The media noun is a thing in the scene or a selected part of the footage, not the footage:

- (B) an order word before it: '첫 장면' (first scene) · '마지막 컷' (last cut) · '100번째 프레임' (100th frame);
- (D) a side word or 'X 속/안/위/밑/아래' (in/inside/on/under/below X) before a picture/display: '왼쪽 모니터' (left monitor) · '액자 속 사진' (photo in a frame) ·
  '책상 위 모니터' (monitor on the desk);
- (A) a display/ambiguous noun owned by another thing: 'TV 화면' (TV screen) · '노트북 화면' (laptop screen) · '모니터 화면' (monitor screen) · '달력 그림'
  (calendar picture).

### _chain_end

- Nouns that continue the anchor: '카메라 실시간 화면' (camera live screen) · '사진 속' (in the photo) · '영상 기준' (by the video) · '카메라 2번' (camera no. 2).
- '녹화본' (recorded copy) · '촬영분' (filmed portion) · '영상물' (video material) read as two nouns.

### _walk_back

- 'our/this' are the pronouns of OWNER_NP (우리 · 저희 · 이거 · 이것 · 그거 · 저거 · 여기 · 내 · 제), the time adverbs those of WHEN_MAG.
- '… 찍은 사진' (the photo (I) took …) · '… 찍힌 영상' (the video shot …) — if the word for shooting is in a modifying clause, the whole clause.
- '가서 찍은' (went and shot) · '들러서 찍었던' (stopped by and shot).

### _says_something

A span with nothing but the anchor tells the interpreter nothing: '카메라에' (on the camera) · '이 사진은' (this photo, as topic) · '화면을' (the screen, as
object).

### _subject_noun

A common noun marked as subject: '직원이' (the employee, as subject) · '빨간 모자 쓴 사람이' (the person in a red cap, as subject).

### _intro

- After the anchor come only the copula, particles, endings, plain nouns under a topic ('이 영상은 휴게소야', this video is a rest stop), or a
  capture/transfer verb in final form ('영상 보내요', sending the video).
- The anchor sits inside a description of something in the scene: '카메라 든 사람,' (the person holding a camera,) · '화면이 깨진 휴대폰,' (a phone with a
  cracked screen,) · '사진 찍는 사람 포함.' (including the person taking photos.).
- When '녹화본' (recorded copy) is read as '녹화' (recording) + '본' (copy) — a one-syllable noun written attached to the anchor is part of that word.
- '이 사진 어린이집 교실인데' (this photo, a daycare classroom, …) · '이 영상은 휴게소야' (this video is a rest stop) — not '카메라 가방인데' (it is a camera
  bag, …).
- '빨간 모자 쓴 사람이 사진 찍고,' (a person in a red cap takes a photo, …) · '직원이 사진 찍었어.' (the employee took a photo.).
- '이건 사진이야.' (this is a photo.) · '저건 카메라야.' (that is a camera.) — says neither where nor when.

### _has_request

An adnominal form is a modifier: '보이는 사진' (the photo that shows …).

### capture_context

- Without an anchor noun: '방금 베란다에서 찍었어. 화분 몇 개 보이니?' (I just shot this on the balcony. How many flowerpots can you see?) — not '직원이 바코드를 찍었어.'
  (the employee scanned the barcode.).
- A clause introducing the photo/video: '우리 집 거실 사진이야.' (it is a photo of our living room.) · '지난주에 찍은 건데,' (I took it last week,).
- '중계 카메라 몇 대 보여?' (how many broadcast cameras can you see?) · '카메라는 몇 대야?' (how many cameras are there?) — that noun is what is being counted.
- '사진 속 검은 차' (the black car in the photo) · '영상 기준 …' (going by the video …).
- '카메라 안에 메모리카드' (the memory card in the camera) — inside the device (not inside the photo).
- Forms that point at the photo/video even with the anchor alone: '사진에서' (in the photo, with the place particle 에서) · '사진 속' (inside the photo).
- '카메라에 붙은 스티커' (the sticker stuck on the camera) · '모니터에 뜬 글자' (the letters shown on the monitor) · '그림에 낙서하는 아이' (the child doodling on
  the picture) — the anchor is that verb's place.
- '이 영상은 … ' (this video, as topic, …) — but not '카메라는 어디 있어?' (where is the camera?).
- '급식실 사진의 식판' (the trays in the cafeteria photo) — but not '모니터의 개수' (the number of monitors).
- '급식실 사진이야 식판 세줘' (it is a cafeteria photo, count the trays) — the analyzer read '이야' (it is) as a particle.
- '영상을 보면 …' (if you watch the video …) — not '카메라를 보고 있는 사람' (the person looking at the camera) · '영상을 틀어 놓은 태블릿' (the tablet playing a
  video).
- '야적장 영상 보면 …' (if you watch the storage-yard video …) — '영상을 보면' (if you watch the video) with the particle left out.
- Forms with the particle left out: '목장 2번 카메라 양 숫자' (ranch camera no. 2, number of sheep) · '지하 2층 주차장 CCTV 흰색 차 몇 대?' (basement level 2
  parking CCTV, how many white cars?).
- End of a clause: '지하주차장 B1 영상, …' (underground parking B1 video, …).
- '빨간 옷 입은 사람을 | 어제 찍은 영상에서 찾아줘' (find the person in red clothes | in the video shot yesterday) — '사람을' (the person, as object) is the
  target to find, not what was shot.
- The anchor stands alone and the form is ambiguous: '카메라에' (on the camera) · '화면을' (the screen, as object) · '사진은' (the photo, as topic) · '카메라 (가방)'
  (camera (bag)) · '모니터의' (of the monitor).

### scene_narrowing

- ⓐ clock notation: '1:30부터 2:00까지' (from 1:30 to 2:00) · '00:15~00:45 구간에' (in the 00:15~00:45 section) — only when followed by a word pointing at
  time, not '16:9 화면' (a 16:9 screen).
- ⓑ a piece of the video by order: '첫 장면에서' (in the first scene) · '마지막 컷에' (in the last cut) · '100번째 프레임에' (in the 100th frame).
- ⓒ nouns that mean only before/after: '자정 이후에' (after midnight) · '퇴근 시간 이후에' (after quitting time) · '끝나기 직전에' (right before it ends) · '문 닫은 이후로'
  (since the door closed). ⓔ leaves '중반 이후로' (after the middle part) to ⓒ.
- ⓓ '뒤 · 후 · 전 · 다음' (after · later · before · next) after a predicate: '불 꺼진 뒤에' (after the lights went out) · '끝나기 전에' (before it ends) ·
  '지나간 다음에' (after it passed) / '방금 전에' (just before).
- ⓔ a part of the flow: '초반에' (early on) · '후반부에만' (only in the latter part) · '마지막에 나온' (that appeared at the end) · '중간쯤에' (around the middle)
  · '앞부분에' (in the front part); '끝까지' (until the end) · '처음부터' (from the beginning) are not selecting words. '마지막으로 들어온 사람' (the person who
  came in last) selects — not '마지막으로 확인해줘' (check it one last time). '앞 부분에 잠깐 나온' (that briefly appeared in the front part) — if a number
  follows, ② catches it as '앞부분 30초에' (at 30 s of the front part).
- ⓕ times of day: '자정부터' (from midnight) · '오전에 온' (that came in the morning) · '밤에 들어온' (that came in at night) · '새벽 시간대에' (in the dawn hours)
  · '퇴근 시간에 나간' (that left at quitting time) — not '밤에 찍은' (shot at night), which says when it was shot.
- ⓖ by order: '두 번째 차' (the second car) · '첫 번째 사람' (the first person) · '세 번째 줄에' (in the third row).
- ⓗ distance: '가까이 있는 차' (the car close by) · '멀리 있는 사람' (the person far away).
- ① position: '문 앞' (in front of the door) · '선반 위의' (on the shelf) · '책상 위' (on the desk) · '울타리 안에 있는' (that is inside the fence) · '왼쪽에 있는'
  (that is on the left) · '맨 아래 선반에 놓인' (placed on the very bottom shelf). The cases it keeps or leaves alone, in the order of the checks:
  - '엘리베이터 앞 카메라' (the camera in front of the elevator) — it is the name of the camera ('액자 속 사진', the photo in a frame, is an object in the scene);
  - '신호등 바로 밑에' (right under the traffic light);
  - '누구 옆에 서 있어?' (who is standing next to …?) · '뭐 위에 있어?' (what is it on?) — questions asking for a position;
  - '그 옆에' (next to it) · '저 뒤에 있는' (that is back there);
  - '사진 속' (in the photo) · '화면 안' (inside the screen) — not narrowing words ('TV 화면 속' in the TV screen · '카메라 앞' in front of the camera · '영상 끝에'
    at the end of the video are narrowing words);
  - '카메라 앞에 사람 있어?' (is anyone in front of the camera?) — asks whether someone is on screen ('카메라 앞에 서 있는 사람' the person standing in front of
    the camera · '카메라 앞을 지나간 사람' the person who passed in front of the camera are kept as narrowing words);
  - '머리 뒤로 묶은' (tied back behind the head) · '어깨 위에 가방 멘' (with a bag on the shoulder) — the outfit or posture of the target itself (goes to a
    free-phrase condition);
  - '우리 편' (our side);
  - '사람들 가운데' (among the people) — meaning 'among them';
  - '끝까지' (until the end) is the end of a range;
  - '칼 끝이' (the tip of the knife) · '가장자리가' (the edge) · '문 앞이' (the front of the door), as subjects — they name that part, not a position;
  - '왼쪽 팔에 깁스한' (with a cast on the left arm);
  - '왼쪽 깜빡이 켠 차' (the car with the left blinker on) · '오른쪽 문을 연 차' (the car with the right door open) — which side part of the target it is;
  - '3층 건물' (a 3-storey building) · '2층 버스' (a double-decker bus);
  - '앞에 있는 차' (the car in front) · '옆에 앉은 사람' (the person sitting next to …) are kept ('옆에 사람 있어?' is anyone next to …? · '앞에 말한 차' the car
    mentioned before are left alone);
  - '앞에' (in front) · '옆에' (beside) used alone select nothing;
  - '가게 안에 손님 몇 명이야?' (how many customers are in the shop?) — it may be the whole scene; if the place of capture was stated separately, it is a
    position inside it;
  - '맨 아래 선반에' (on the very bottom shelf) · '왼쪽 줄에' (in the left row) — the phrase takes the following noun along.
- ② by time: '처음 10초 동안' (during the first 10 seconds) · '3시 이후에' (after 3 o'clock) · '5분 넘게' (for over 5 minutes) · '마지막 1분에' (in the last
  minute):
  - '몇 시에 나갔어?' (what time did it leave?) asks for a time;
  - '3시 30분' (3:30, written as hour + minute) · '두 시 반' (half past two);
  - '1분 15초 지점에' (at the 1 min 15 s point) · '30초 구간에서' (in the 30-second section);
  - with another noun in between it is not a time: '10분 거리에' (10 minutes away) · '3시 방향에' (in the 3 o'clock direction) · '5분 대기조' (the 5-minute
    standby team);
  - so the phrase does not start in the middle of a word: '시작하|고 30초 뒤에' (30 seconds after it star|ts);
  - a bare '10분' (10 minutes) · '3시' (3 o'clock) may be the time of capture;
  - '1분 동안 몇 명 지나갔어?' (how many people passed in 1 minute?) · '30초간 지켜보면서' (while watching for 30 seconds) — they say how long to watch; only
    when modifying the target ('5분 동안 서 있던 사람', the person who stood for 5 minutes) are they selecting words;
  - '10분에 한 번씩' (once every 10 minutes) — how often to report;
  - '5분 안에 알려줘' (tell me within 5 minutes) · '10초 후에 다시 세줘' (count again after 10 seconds) — when to answer, not which targets.

### scene_narrowing.add

- The phrase runs up to a directly following modifying predicate: '…에 있는' (that is at …) · '…에 놓인' (placed at …) · '… 동안 지나간' (that passed during …).
- If the noun that clause modifies is a photo/video, it is not the position of the target: '타워크레인 위에서 내려다본 현장 사진' (the site photo looking down
  from the top of the tower crane).

### scene_narrowing.clause_start

The start of the verb clause that ends just before the word: '문 닫은 | 뒤' (the door closed | after) · '끝나기 | 직전' (it ends | right before).
