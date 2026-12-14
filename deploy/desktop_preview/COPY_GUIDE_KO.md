# Korean UI writing guide

[English](COPY_GUIDE_KO.md) | [한국어](COPY_GUIDE_KO.ko.md) | [日本語](COPY_GUIDE_KO.ja.md)

Help readers understand the current state and the next button to use. Refine Korean wording first, then translate its meaning. Do not copy another service's wording or tone. `KO` in these filenames identifies the UI language covered by this guide, not the document's reading language.

## Tone and sentences

| Element | Rule and Korean examples |
|---|---|
| App-written sentences | Use natural Korean product voice: `~하세요` or `~해 주세요` for requests, `~합니다`, `~입니다` or a short noun such as `연결됨` or `최근 기록 없음` for information and status, and `~할까요?` or `~하시겠어요?` for confirmation questions. Do not use the stiff `~하십시오`, `~해 주십시오` or `~하시겠습니까?` endings. Put necessary information before welcomes or praise. Installer and server-install sentences, legal terms and retained protocol text keep their approved wording. |
| Headings | Page titles and section titles are nouns or actions, such as `분석 시작`, `분석 준비` or `기능 찾기`, not chatbot questions. |
| Buttons | Name the action: `기기 연결하기`, `실행 계획 만들기`, `수색 중지`. Do not use “start” when the button does not actually execute the task. |
| Status | Keep it short: `연결 중`, `저장 완료`, `정보 없음`. Put the cause and next action directly below when needed. |
| Audience | Keep the same tone for beginners, developers and researchers. Technical definitions and specifications also use `~입니다` or `~합니다`. Preserve technical distinctions without report-like noun lists or literal translation. |
| Sentences | Convey one point per sentence. Explain who does what instead of repeatedly using `수행합니다`, `해당`, `미제공` or `관측`. |
| Punctuation | Do not join sentences with an em dash (U+2014). Use periods, line breaks or parentheses. Use `Efantas \| 워크스페이스` for a title separator. `-` may indicate a missing value in a narrow numeric field. |
| Lists and movement | Use middle dots only for short parallel items. In sentences and labels, write three or more items with commas, such as `사진, 영상, 카메라`. Do not compress a whole sentence into `선택·준비·검토·실행·관측`. Arrows must describe actual order or navigation. |
| Length | Cut long sentences and negations of the obvious, such as saying that a navigation button does not run anything. Never shorten warnings about cost, external sending, privacy or faces, the scope of a deletion, stopping a search versus closing the app, or estimated versus measured memory. |

## Use one name for one meaning

| Purpose | Preferred Korean wording | Meaning to preserve |
|---|---|---|
| Connection settings | 기기 연결 | Distinguish app-to-server connection from server-to-analysis-device connection. |
| Work happening now | 진행 과정 | Distinguish actual execution state from the bottom navigation steps. |
| Comparing settings | 설정 적용 상태 | Show saved state separately from applied-to-execution state. |
| Command submission/tracking | 요청 처리 결과 | Preserve command ID, revision and search generation in developer details. |
| Runtime observations | 실행 상태 확인 | Add the record and observation time when needed. |
| Resource budget | 예상 메모리 | Distinguish measured usage from estimated usage. |
| Frame age | 프레임 경과 시간 | Include the unit and the event from which time is measured. |
| Missing information | 정보 없음 | Do not turn lack of information into “unsupported.” |
| Stopping a search | 수색 중지 | Distinguish stopping a search from shutting down the server or app. Use `수색 종료` for natural completion. |
| Canceling automatic follow-up | 다음 단계 취소 | Explain that work already sent to the server may continue. |

Keep technical terms with established meanings, such as `CV`, `sLLM`, `LLM`, `SSH`, `GPU`, `API`, `어댑터`, `실행 체인` and `파라미터`, and provide terminology help. For beginners, explain the action or role first, for example `영상 분석 모델` or `다른 기기에 연결`. Do not replace API field names or model IDs with Korean labels.

## Meanings that shorter copy must preserve

- Request acceptance is not task completion. Do not display “cancellation complete” when cancellation has only been requested.
- Saving settings is not applying them to execution. Matching start records alone does not prove all models are running correctly.
- `미확인`, `정보 없음`, `지원하지 않음` and `실패` are different states. Do not turn “unverified” into “no problem” or “stopped.”
- A loaded model, GPU memory usage, a recent invocation and the execution location for the current frame are different facts.
- Estimated memory below available RAM does not guarantee deployment success or prevent OOM.
- For app exit, minimize, stop search, cancel next step and cancel deployment, explain separately what will continue.
- Where possible, explain the cause and action together. Example: `서버에 연결할 수 없습니다. 연결 상태를 확인한 뒤 다시 시도하세요.`

## Applying copy and translations

| Area | Required handling |
|---|---|
| Renamed views | Check the left menu, bottom steps, window titles, accessibility names, connection forms and terminology-help aliases together. |
| Text that is not UI copy | Do not replace user requests, server originals, model-card values or LLM answers as UI copy. The server's existing review page keeps its own wording. |
| Tests | Update expected wording when a text change affects it. Keep state, permission and side-effect checks. Do not add tests that only repeat copy. |
| Stable IDs | Do not use view names as routes or state IDs. Keep internal IDs such as `progress`, `start_search` and `unknown`, with separate translation keys. |
| Display keys | App-written progress uses explicit display keys. Do not guess whether text is Korean and translate server errors or logs on that basis. |
| Sentence structure | Manage complete sentences where possible. Use named placeholders; do not concatenate fragments that fix Korean particles or word order. Format dates, numbers, units and plurals per language. |
| Current support | The app and installer prioritize Korean and English. Shared text uses `locales/en.js` and `ko.js`, assembled by `catalog.js`; native forms retain the language they had when opened. Japanese and Simplified Chinese are follow-up work. This does not mean every server sentence or model response is translated. |
| Narrow views | Separate the current action from supporting detail. Reflow paragraphs, buttons and information tables instead of shrinking text. Keep labels paired with values in narrow center panels. Do not truncate and rewrite model IDs, paths or originals. |
| Terms and consent | Follow separate drafting, cross-review and final approval by the project owner. Do not alter actual terms or server consent wording merely to standardize Korean tone. |

Renderer source defaults are English. Keep markup, action IDs, form values and state IDs in code; language files contain display text and search/help aliases. Escape translated text when inserting it into HTML. Do not translate stored source records or source-verification templates as display copy.

Native Python uses the same English fallbacks and language keys. Resolve display labels when they are used; do not freeze the initial language in module constants or default arguments. Keep request, consent, snapshot and legacy protocol values separate from display copy. When comparing a reviewed execution plan, retain its original display language so a language change does not look like a change to the approved commands.

Keep fixed historical response markers in `ko.js.legacy`, outside translated `messages`. They are protocol data, not copy to improve or translate. Read them through `legacy_text()` / `EfantasLegacyKorean`, independently of UI language. Use an existing code field first; only an absent field allows known historical matching. Explicit null, unknown codes and malformed values must not trigger prose fallback. Preserve original diagnostics, approval and permissions. Use stable IDs for options and information rows even when translated labels are identical.
