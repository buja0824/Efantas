# Korean examples — `tasks/morph.py`

The comments and docstrings of `deploy/pc_tools/tasks/morph.py` are English.
The Korean requests, words and glosses they used to quote are kept here, under the constant or function they explain.
The stems, forms and word lists the code reads are in `morph.json` next to this file. Kiwi tags (NNG, ETM, JKS …) are the
Sejong tag set that kiwipiepy uses.

`KIWI_OFF_ERROR` (`RuntimeError: EFANTAS_MORPH=off 로 꺼 두었습니다`, 'turned off
with EFANTAS_MORPH=off') — the capability list recognizes exactly this text and renders it in the request language (coupling
`server.morph_disabled` in the list of texts other code compares).

## Module docstring

- Why: the interpreting LLM sometimes counts all cars instead of writing `주차된` (parked) in `주차된 차가 몇 대야?` (how many parked cars?) as a condition.
- At first word shapes were used (a word ending in the final consonant (받침) ㄴ is a modifying form) and word lists, but that leaked both ways:
  it took nouns (`사진` photo · `동안` during) · adverbs (`일단` first) · `-면` (if) · contracted pronouns (`이건` this) for modifiers,
  and missed words written together (`주차된차` parked-car) and stacked modifiers (`넘어진 빨간 자전거` fallen red bicycle).
- The rule: what comes right before the target name is a predicate ending in an adnominal ending (관형형 어미, ETM).
- Remaining false alarms are in sentences written to break it: `화면에 뜬 사람` (a person shown on screen) · `10명 넘는 사람` (more than 10 people).
- Remaining limits: modification by nouns (`줄무늬 고양이` striped cat · `불법 주차 차량` illegally parked vehicle), conditions stated as predicates
  (`차가 몇 대 주차돼 있어?` how many cars are parked?), short sentences the analyzer misreads (`달리는` (running) in `달리는 다른 차도` read as an adverb).

## The word sets

- `COLOR_NOUNS`: nouns naming colors (`흰색` white · `빨강` red …) — colors are checked by the attribute vocabulary check.
- `EXIST`: stems that mean `있다 · 보인다 · 찍혔다 · 지나간다` (is there · is seen · was captured · passes by).
- `MOVING`: still mean being there even with `-고 있는` (-ing) attached.
- `TRANS`: with an object they are actions (`휴대폰 보는` looking at a phone · `사진 찍는` taking photos), without one
  `아까 본 · 내가 찍은` (seen earlier · that I took).
- `PAST_REF`: `네가 인식한 사람` (the person you recognized) · `아까 말한 차` (the car mentioned earlier) — referring words only in the past form (-ㄴ) without an object.
- `HERE_AUX`: `나와 있는` · `찍혀 있는` · `들어 있는` (shown · captured · contained) — mean being there.
- `DESC_MM`: determiners (`관형사`, MM) that modify the target.
- `COUNT_NOUN`: `주차된 차 대수` (number of parked cars) — even with these after it, the modifier belongs to the target.
- `NAME_TAIL`: written attached to the target name it is still that target — `주차된 차중에` (among parked cars) · `쓰러진 사람옆에` (next to the fallen person).
- `ASK_STEM`: predicates of sentences asking about the target (`… 있어?` is there · `… 보여?` can you see).
- `MEDIUM`: nouns for the photo · video · screen and the places of the footage (`사진` photo · `영상` video · `화면` screen · `여기` here …);
  `TV` · `tv` · `CCTV` · `cctv` are the Latin spellings Korean requests use (Kiwi tags them SL), so they stay in the Korean file.

## The single forms the rules compare with (`morph.json`)

| name | Korean | what it is |
|---|---|---|
| `CAMERA_WORDS` | `캠 · 홈캠 · 펫캠 · 웹캠 · 바디캠 · 액션캠 · 블박` | camera names added to the analyzer's dictionary (cam · home cam · pet cam · webcam · body cam · action cam · dashcam) |
| `NEG_ADV` | `안 · 못` | the adverbs 'not' · 'cannot' (MAG) |
| `TOPIC_PARTICLE` | `는` | the topic (auxiliary) particle (JX, 보조사) |
| `DEFAULT_LINK` | `어` | the connective ending recorded where the analyzer gave none |
| `BE_STEM` | `있` | the stem of `있다` (to be there); also the auxiliary of `-어 있다` · `-고 있다` |
| `MOTION_AUX` | `가 · 오 · 다니` | go · come · go around after another verb with `-고` |
| `LIGHT_VERBS` | `하 · 되` | the stems of `하다` (to do) · `되다` (to become) attached to a noun |
| `INDEFINITE` | `ᆫ가` | the ending of `뭔가` · `누군가` (something · someone) |
| `ADVERBIAL_LINK` | `게` | the connective ending that does not close the clause |
| `SUBJECT_PASS` | `많 · 같 · 다르` | many · same · different — take their own subject |
| `NOUN_PASS` | `많 · 같` | many · same — take a bare noun before them |
| `PAST_ADNOMINAL` | `ᆫ · 은` | the past adnominal ending |
| `EO_LINKS` | `어 · 아 · 여` | the connective endings -eo · -a · -yeo |
| `PROGRESSIVE_LINK` | `고` | the connective ending -go |
| `BE_STEMS` | `있 · 없` | the stems of `있다` · `없다` |
| `SUFFIX_JEOK` | `적` | the suffix -jeok (-ic) |
| `COLOR_WORDS` | `색 · 색깔 · 색상` | the nouns for 'color' |
| `PRESENT_ADNOMINAL` | `는` | the present adnominal ending (ETM) |
| `AUX_JI` | `지` | the auxiliary `지다` (to become · passive) |
| `SEEN_STEM` | `보이` | the stem of `보이다` (to be seen · to look) |
| `LIKE_PARTICLE` | `처럼` | the particle 'like' |
| `GO_COME` | `가 · 오 · 나오` | the stems of go · come · come out |
| `FROM_TOWARD` | `에서 · 으로 · 로` | the particles 'from' · 'toward' |
| `HOW_MANY` | `몇` | how many |
| `WHO` | `누구` | who |
| `HAN` | `한` | the numeral 'one' or the adnominal form of `하다` |

## _kiwi

- Camera names the analyzer does not know: it reads `캠` (cam) as an inflection of `캐다` (to dig). They serve as anchors when telling the background apart.

## _did

- `한` is not the number (one) but the adnominal form of `하다` (to do · to wear): `목줄을 한 개` (a dog wearing a leash) · `마스크를 안 한 사람` (a person not wearing a mask).
- Checked only when a noun with an object particle (목적격 조사, JKO) comes before — without the particle (`여자 한 사람` one woman) it cannot be told whether it is a number.

## _repair_topic

- The analyzer reads the predicate of `우는 아이` (a crying child) · `노는 아이들` (children playing) as noun + `는` (auxiliary particle, 보조사).
- Only stems with the final consonant (받침) ㄹ (`울` · `놀` · `졸` · `밀` — cry · play · doze · push); without that restriction it turns
  `해는 사람 뒤에` (the sun is behind the person) · `뒤는 차 없어?` (no car behind?) into predicates.
- A target name · a noun for the photo is left alone: `개는 사람 옆에` (the dog is next to the person).

## _clause

- counted: `수 · 대수` (number · count) follows the target name. asked_what: `이야 · 야` (is it) follows the target name (`뭐 하는 사람이야?` what is that person doing?).
- Tense · honorific endings are skipped: `주차했던` · `넘어졌던` · `쓰신` (had parked · had fallen · wore, honorific).
- aux holds (auxiliary predicate `보조 용언`, connective ending `이음 어미`) pairs, nearest to the ending first.
- A form missing the connective ending: `주차되있는` (misspelled parked); the analyzer may read it as `되/VV 있/VV`.
- `데리고 가는` · `들고 오는` (taking along · bringing) — the earlier predicate is the main predicate.
- The analyzer reads the attached `주차+되` as `되/VV`; noun + verb stem: `주차+되` · `정확+하`.
- Questions about the target, not modifiers: `뭐 하는 사람이야?` (what is that person doing?) · `어떻게 생긴 차야?` (what does the car look like?);
  `뭔가` · `누군가` (something · someone) are not questions.
- `짐이 많은` · `색이 같은` (with a lot of luggage · of the same color); `나이 많은` · `장난감 같은` (old · toy-like).
- `감지한 차량` · `아까 말한 차` (the detected vehicle · the car mentioned earlier) are not modifiers;
  `말하는 사람` (a speaking person) · `차를 촬영한 사람` (the person who filmed the car) stay modifiers.
- `번호판이 없는` · `짐이 있는` · `빨간색이 아닌` (without a plate · with luggage · not red).
- `혼자 있는` · `주인 없는` (alone · ownerless) — not the `수` · `적` of `볼 수 있는` (can see) · `본 적 있는` (have seen).
- `같이 있는` · `가만히 있는` (together · standing still).
- Not modifiers: `사진에 있는` · `여기 있는` · `지금 있는` (in the photo · here · present now).
- `대략적인 사람 수` · `전체적인 차량 수` (the approximate number of people · the overall number of vehicles) — they modify `수` (number).
- `주차 중인` · `이국적인` (being parked · exotic); the phrase starts from the noun before, not just `인`: `주차 중인`.
- `흰색인 차` · `무슨 색인 차` (a car that is white · a car of what color) — colors are checked by another check.
- `TV 보는` · `사진 찍는` (watching TV · taking photos — an action happening now); `휴대폰 보는` · `사진을 찍는` (looking at a phone · taking a photo).
- `가고 있는` · `보고 있는` (going · looking).
- `가 버린` · `찾아 준` (gone away · found for someone) — with another auxiliary predicate attached it does not mean being there.
- The predicate has its own subject: `얼굴이 보이는` · `번호판이 보이는` · `물이 담긴` · `금이 간` (face visible · plate visible · filled with water · cracked).
- `화나 보이는` · `피곤해 보이는` (looking angry · looking tired); `경찰처럼 보이는` (looking like police).
- Places other than the photo · video · screen: `건물에서 나오는` · `왼쪽으로 가는` (coming out of a building · going left).
- Not modifiers: `화면에 보이는` · `카메라에 잡힌` · `아까 본` · `보여지는` (seen on screen · caught on camera · seen earlier · being shown);
  `사진에 나와 있는` · `상자에 들어 있는` (shown in the photo · inside a box).

## ko_noun_modifiers

- single_target: the model wrote `남자` (man) as person, so the name is not in the request — the modified noun is taken as the target.
- context_nouns: nouns referring to the photo · place · time (`사진` · `화면` · `여기` (photo · screen · here) …).
- Morphemes overlapping on one character (`차+어` → `차`): the first one is the head of the word.
- A zero-length morpheme (the `이` of `고양이야`, it is a cat) does not overwrite the end of the name.
- One word ending in a name of two or more characters: `길고양이` · `경찰차량` (stray cat · police vehicle).
- The `개` (dog / counter) in `공을 한 개` (one ball) is a counter word.
- The asked-about name: `직원은 몇 명` (how many staff) · `택시 몇 대` (how many taxis).
- Noun groups written with spaces, judged by the last noun: `주말 사진` (weekend photo) · `주차 자리` (parking spot).
- `지난 주말 [사진]인데` · `지난 달 [영상]에서` (a [photo] from last weekend · in a [video] from last month).
- A place, not a target: `넓은 주차장[에]` · `큰 건물[의]` · `높은 선반 [위]` (in a wide parking lot · of a big building · on a high shelf).
- Clauses stating the background: `흐린 날[인데]` · `어두운 밤[이라]` (on a cloudy day · as it is a dark night).
- `좋은 아침[!] 손님 몇 명 …` (good morning! how many guests …) · `빠른 답변 부탁[해]` (a quick answer please).
- `큰 소리 [났는데]` · `큰 가방 [든]` (there was a loud noise · carrying a big bag).
- A separate asked-about name exists: `주차된 차가 많은데 [직원은 몇 명]` (many parked cars, but how many staff).
- Non-noun uses: `공을 [차]는` (kicking a ball); after an adnominal form it is taken as a noun (the analyzer reads `문 열린 차 있어`
  (is there a car with its door open) as `차다` (to kick)).
- The front part of another word: `차량용` · `개집` (for vehicles · doghouse).
- `…사람이야?` · `…차야?` (is it a … person? · … car?) — after a vowel `이` has zero length, so it overlaps the end of the name.
- Stacked modifiers to the left: `주차된 낡은 트럭` (a parked old truck) · `넘어진 빨간 자전거` (a fallen red bicycle).
- `주차된 [모든] 차` · `쓰러진 [한] 사람` (all parked cars · one fallen person); `주차된 [흰색] 차` (a parked white car);
  `주차된 [소형]차` (a parked compact car — a compound noun written together); `쓰러진 [우리] 강아지` (our puppy that fell);
  `주차된 [내] 차` (my parked car); `넘어진 [두 명의] 사람` (two people who fell).
