# Epic 6 코드 리뷰 — 2차

대상 `feat-6-position` · `main...HEAD` (160파일, +37,336/-196) · 커밋 `3178701..c08ea1f` (105커밋. 1차 이후의 처분 커밋은 `41a0724..c08ea1f`의 14개이며, 그 diff는 18파일, +629/-91이다)
리뷰 일시 2026-12-11 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
(diff가 1,000줄을 넘어 기본 배정을 낮추지 않았다. security는 관문, 쿠키, OAuth `state`, 토큰을 건드려서 opus로 올렸고, architecture는 `app/core/ports.py`, `app/main.py`, `app/core/config.py`, `pyproject.toml`을 건드려서 opus로 올렸다.)
근거 문서: `docs/backlog/epic-6/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-019, 027, 029, 033, 052, 054, 055, 057, 064, 068~076) · `docs/API.md`(2절, 4.5, 4.7, 4.11, 4.13절) · `docs/CONFIGURATION.md`(3.4, 3.7절) · `docs/GLOSSARY.md` · `phases/6-position/step*.md` · `phases/6-position/review/review-1.md`, `fix-1.md`

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 2 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 1 | ✅ |
| test coverage | 0 | 0 | 2 | ✅ |
| behavioral | 0 | 0 | 0 | ✅ |
| **합계** | **0** | **0** | **5** | |

판정 기준: critical이 있으면 ❌, major만 있으면 ⚠️, minor 이하면 ✅, 돌지 않은 차원은 `미완`이다.

**phase를 닫아도 되는가**: 가능하다. critical과 major가 없다. 1차의 major 2건(TST-3, TST-2)은 돌연변이를 다시 넣어 닫힌 것을 확인했다. 남은 것은 minor 5건이다. 그 가운데 COR-2는 1차 COR-1의 잔여로, 사용자가 정한 상한 3640의 이유 문장이 지정 곡 후보가 있는 장면에서는 성립하지 않는다는 것이다. 값을 바꿀 일은 아니고, 문서에 그 한계를 적을지는 사람이 정한다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0. 위반 0건(All checks passed) |
| `ruff format --check` | exit 0. 268파일 서식 맞음 |
| `pyright` | exit 0. 오류 0, 경고 0 |
| `pytest` | exit 0. 5,039개 통과, 건너뜀 0, xfail 0 (141.41s). testcontainers의 PostgreSQL로 통합 테스트도 실제로 돌았다. 경고 1건은 starlette TestClient의 httpx 지원 중단 경고로, 이 phase와 무관하다 |

`scripts/check.sh --all` 전체는 2분 32초 걸렸다. 1차의 5,021개에서 처분이 더한 18개만큼 늘었다(fix-1.md의 검증 절과 같다).

sub-agent들이 따로 잰 것도 있다. 모두 임시 worktree나 임시 컨테이너에서 했고, 끝난 뒤 지웠다. 원래 worktree는 바꾸지 않았다(`git status` 깨끗함).

- **1차 항목의 돌연변이 재실행(test-coverage)**: TST-3, TST-2, TST-4의 돌연변이를 다시 넣었다. 셋 다 빨개졌다. RED 커밋 셋(`d834e9c`, `92fdaf0`, `6e2042d`)은 체크아웃해 기대한 이유로 빨간 것을 확인했다. 아래 "이전 라운드 대조"에 수치가 있다.
- **위치 알림과 Spotify 경로의 돌연변이(test-coverage)**: 위치 알림 service 15개 가운데 14개가 빨개졌다. 선곡 기록, 콜백 판단, 토큰 경로, 어댑터의 돌연변이도 모두 빨개졌다. 초록으로 남은 것이 TST-1과 TST-2다.
- **상한 3640과 지정 곡(correctness, behavioral)**: testcontainers의 DB로 `save_candidates`를 직접 불렀고, 실제 저장소 셋으로 `PositionService` 전체 경로도 돌렸다. 결과는 COR-2 상세에 있다.
- **실제 서버(security)**: `python -m app`을 임시 pgvector 컨테이너에 붙여 띄웠다. 그 서버로 관문, 출처 확인, 쿠키, 리디렉션을 확인했고, 출력에 비밀값이 남는지도 봤다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-2 | minor | `docs/CONFIGURATION.md:102`, `app/core/config.py:62-66`, `app/recommendation/service.py:267-287`, `app/recommendation/repository.py:103-107`, `tests/core/test_config.py:826-833` | CONFIGURATION §3.4 | 상한 3640의 이유는 "한 문장 INSERT가 asyncpg 인자 상한에 걸리지 않게"인데, 지정 곡 후보는 k에 세지 않고 같은 문장으로 저장된다. 그래서 k=3640에 지정 곡 후보가 하나라도 있으면 `play`가 500이다(실측) | 값 3640은 그대로 두고, 3.4절의 이유 문장, `config.py` 주석, 테스트 독스트링에 지정 곡 후보와의 합이 3,640을 넘으면 실패한다는 한계를 적는다. 다른 장치를 둘지는 사람이 정한다 | BEH-1(병합), 1차 COR-1 |
| COR-1 | minor | `app/adapters/spotify.py:216`, `app/adapters/spotify.py:172`, `app/spotify/service.py:199-207`, `app/spotify/service.py:164-166` | 없음 (Epic 3 COR-1과 같은 모양) | 어댑터는 `expires_in`이 양의 정수인지, `scope`가 빈 문자열이 아닌지까지만 본다. 그래서 Spotify가 비정상 값을 주면 502나 `?spotify=failed`가 아니라 500이 된다. 토큰 경로에서는 회전된 refresh token을 저장한 뒤에 터지므로, 되돌려지면서 새 값을 잃는다(실측) | 어댑터가 `expires_in`의 상한과, `scope`에 든 U+0000과 짝 없는 서로게이트를 `SpotifyError`로 거른다. `issue_token`은 `expires_at`을 저장보다 먼저 계산한다 | — |

### COR-2 상세

- **1차 COR-1의 잔여다.** 처분은 `le=3640`을 두었다. 그런데 이것으로 닫힌 것은 임베딩 후보만 있는 경우뿐이다. fix-1.md도 "실행으로 확인한 것"과 "새로 발견한 것"에서 같은 사실을 적고 고치지 않았다.
- **실측 1: 저장소만 부른 경우.** correctness와 behavioral 리뷰어가 각각 testcontainers의 DB에서 `save_candidates`를 불렀다. 결과가 같았다.

  | 지정 곡 | 임베딩 | 행 | 인자 | 결과 |
  |---|---|---|---|---|
  | 0 | 3,640 | 3,640 | 32,760 | 성공 |
  | 1 | 3,639 | 3,640 | 32,760 | 성공 |
  | 1 | 3,640 | 3,641 | 32,769 | `InterfaceError: the number of query arguments cannot exceed 32767` |

- **실측 2: service 전체 경로.** correctness 리뷰어가 실제 `BooksRepository`, `MusicRepository`, `RecommendationRepository`로 `PositionService`를 만들었다. 데이터는 현재 버전 구간 3,640개와, 지정 곡이 2개인 장면 `s2`였다.
  - `top_k=3638`이면 성공했다. 2 + 3,638 = 3,640행이다.
  - `top_k=3640`이면 같은 `InterfaceError`가 났고, 기록은 0행이었다. 기록 없이 후보가 나가지는 않으므로 ARCHITECTURE 1절은 어기지 않는다.
- **언급된 곡의 수에도 상한이 없다.** 한 장면의 `mentioned_tracks` 수는 AI_CONTRACT 4.3절에도, `app/admin/validation.py`에도 상한이 없다. 그래서 기본값 k=10에서도 서로 다른 ID의 지정 곡이 3,631개 이상인 장면이면 같은 실패가 난다. 다만 이런 묶음은 비정상이다.
- **같은 추론을 되풀이하는 곳.** `app/core/config.py:64-66`의 주석과 `tests/core/test_config.py:826-833`의 독스트링("그보다 큰 k로 뜬 서버는 위치 알림이 실패하므로")이 3.4절과 같은 추론을 되풀이한다.
- **minor로 둔 이유.** 상한값 3640은 사용자가 정했고, 이 리뷰는 그 값을 다투지 않는다. 결함은 문서가 그 값의 근거로 든 약속이 지정 곡 후보가 있는 장면에서 지켜지지 않는다는 것이다. 발동하려면 운영자가 k를 상한 근처로 두거나 비정상 묶음을 올려야 하고, 실패해도 기록 없는 응답이 나가지 않는다. 그래서 문서와 코드의 불일치로 보았다.
- **해결 방향 (사람 판단).** 셋 가운데 하나다.
  - (A) 문서와 주석에 한계를 적는다.
  - (B) 장면당 지정 곡 후보 수나 저장하는 후보 전체의 수에 상한을 둔다. 계약을 바꾸는 일이다.
  - (C) 저장을 여러 문장으로 나눈다. ADR-071과 TC-6.4.33을 바꾸는 기술 결정이다.

### COR-1 상세

- **실측: 토큰 경로.** `httpx.MockTransport`로 토큰 갱신의 응답을 `{"access_token":"a","expires_in":10**12,"refresh_token":"r2"}`로 주고 `SpotifyService.issue_token`을 불렀다. 호출은 `lock_connection → decrypt → encrypt('r2') → update_refresh_token(enc(r2))`의 순서로 갔고, 그다음 `OverflowError: date value out of range`가 났다.
  - `app/spotify/service.py:199-207`은 `expires_at`을 `update_refresh_token` 뒤에 계산한다.
  - 그래서 예외가 나면 트랜잭션이 되돌려지고, 회전된 새 refresh token도 함께 사라진다.
  - 옛 값이 Spotify에서 `invalid_grant`가 되면, 다음 요청에서 연결이 지워진다.
- **실측: 콜백 경로.** testcontainers의 DB에서 `upsert_connection`의 `scope`에 값을 넣어 봤다.
  - `"streaming\x00x"`를 넣으면 `DBAPIError invalid byte sequence ... 0x00`이 났다.
  - `"streaming\ud800"`을 넣으면 `DBAPIError invalid input for query argument $3: 'streaming\ud800'`이 나서, 값이 예외 문구에 실렸다. scope는 비밀값이 아니다.
  - S6.8은 저장에서 난 데이터베이스의 예외를 500으로 두라고 했다. 그러나 이 값은 Spotify가 준 것이다. S6.6은 "해석할 수 없는 응답은 포트의 예외"라고 정했으므로, 어댑터에서 거르는 편이 계약에 가깝다.
- **minor로 둔 이유.** Spotify가 실제로 이런 값을 줄 가능성은 낮다.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/ARCHITECTURE.md:593`, `docs/backlog/epic-6/E6-position.md:25`, `:71`, `docs/GLOSSARY.md:8` | D-17 | 이 phase가 처음 쓴 구조 개념 "등록표"(`app/core/streaming.py`, 서비스마다 필드 이름과 곡 ID의 형식을 적은 표)가 GLOSSARY에 없다. 그 대신 ARCHITECTURE 8절이 그 자리에서 뜻을 풀어 쓴다 | GLOSSARY "시스템과 관련된 용어"에 "등록표(스트리밍 서비스의)" 항목을 더하고, ARCHITECTURE 8절은 그 항목을 가리키게 한다 | — |

### ARC-1 상세

- **이 phase가 처음 쓴 용어다.** `main`의 ARCHITECTURE.md와 ADR.md에는 "등록표"가 0번 나온다. 지금은 ADR.md에 8번, ARCHITECTURE.md에 1번, E6-position.md에 13번, testcase.md에 7번 나온다. 이 phase는 GLOSSARY.md를 고치지 않았다.
- **GLOSSARY에 올려야 하는 근거.** GLOSSARY는 "포트", "어댑터", "관문", "대역 서버"처럼 이 프로젝트가 이름 붙인 구조 개념을 항목으로 둔다. 그리고 머리말에서 "새 용어가 생기면 다른 문서에 풀이를 적지 말고 이 문서에 추가"하라고 한다.
- **같은 이유로 이번에 같이 확인한 것.** "지정 곡"은 GLOSSARY 27줄에 있다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/spotify/test_router.py:724`, `:805`, `tests/spotify/test_service.py:309` (대상 `app/spotify/service.py:130`, `app/spotify/router.py`의 `finish_connect`) | DEVELOPMENT §3 규칙 7, E6 못 박을 것(Epic 전역) | 취소한 콜백(TC-6.8.4)은 경로 층에도 service 층에도 로그 검사가 없다. 등록되지 않은 계정의 콜백(TC-6.8.7)은 경로 층에 로그 검사가 없다. 그래서 그 갈래에서만 `state`나 쿠키를 로그에 남겨도 초록이다(실측) | 경로 층의 두 테스트를 `traced_callback`으로 바꾸고 `assert_absent(log_texts(caplog), *SECRETS, *run.states)`를 더한다. service의 취소 테스트에도 `state`와 쿠키를 찾는 로그 검사를 더한다 | 1차 TST-3 |
| TST-2 | minor | `tests/recommendation/test_service_play.py:363` (대상 `app/recommendation/service.py:181`) | S6.4 못 박을 것("곡의 쌍 가운데 하나라도 앞에 둔 후보의 쌍과 같으면 뺍니다") | 중복을 빼는 테스트는 "뒤 곡의 쌍이 앞 곡의 둘째 쌍과 겹치는" 방향만 본다. 그래서 들어오는 곡의 첫 쌍만 견주는 구현(`taken.isdisjoint(track.refs[:1])`)도 초록이다(실측) | TC-6.4.27 테스트에 첫 쌍은 새것이고 둘째 쌍이 앞의 것과 겹치는 곡(예: 쌍 (`fake`, `f999`)과 (`spotify`, `ID1`))을 더하고, 그 곡이 빠지는지 단언한다 | — |

### TST-1 상세

- **재현.** test-coverage 리뷰어가 임시 worktree에서 두 가지 돌연변이를 넣었다.
  - (a) service의 취소 갈래(`app/spotify/service.py:130`)의 `logger.info`에 `state`와 `state_cookie`를 더했다. `tests/` 전체 4,946개가 모두 통과했다.
  - (b) `finish_connect`에서 결과가 `denied`나 `not_registered`일 때만 쿼리의 `state`와 쿠키를 `logger.warning`으로 남겼다. `tests/spotify` 176개가 모두 통과했다.
  - 대조: service의 "등록되지 않음" 갈래에 같은 것을 넣으면 `test_service.py::test_spotify_failure_on_callback_logs_the_type_name_only[등록되지 않음]`이 빨개진다. 그러므로 TC-6.8.7은 service 층에서는 덮여 있다. fix-1.md의 "새로 발견한 것"은 service 층에도 없다고 적었는데, 이 부분은 사실과 다르다.
- **minor로 둔 이유.** TC-6.8.19가 나열한 흐름(TC-6.8.3, 5, 6, 9, 12, 13)에는 이 두 흐름이 없다. 그래서 TC를 단 테스트의 가짜 초록이 아니다. 그리고 지금의 구현은 두 갈래에서 이 값들을 남기지 않는다. security 리뷰어가 실제 서버로 확인했다. 다만 지키지 못하는 것이 "반드시 지킬 규칙"이라서, 다음 변경에서 깨져도 알 수 없다.

### TST-2 상세

- **TC가 덮는 것.** TC-6.4.27의 `Song I`는 앞 곡(`Song H`)의 둘째 쌍과 겹치는 경우다. 그래서 앞에 둔 곡의 첫 쌍만 기억하는 돌연변이(`taken.update(track.refs[:1])`)는 3개가 빨개진다. step17.md의 반증 조건도 이 방향을 말한다.
- **덮지 않는 것.** 들어오는 곡의 둘째 이후 쌍이 앞의 것과 겹치는 방향은 픽스처에 없다.
- **영향.** 지금은 등록표에 서비스가 Spotify 하나뿐이라 곡마다 쌍이 하나 이하다. 그래서 운영에는 영향이 없고, 서비스를 더하는 순간부터 드러난다.

### behavioral

결함 없음. behavioral이 올린 BEH-1(CONFIGURATION 3.4절의 이유 문장과 코드의 어긋남)은 같은 결함이므로 COR-2에 합쳤다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 취소와 "등록되지 않음" 콜백의 경로 층(와 service의 취소) 테스트에 `state`·쿠키 로그 검사를 더한다 | TST-1 | 테스트 셋에 `traced_callback`과 `assert_absent` 몇 줄 |
| 2 | 상한 3640의 이유 문장에 지정 곡 후보와의 합이라는 한계를 적거나, 다른 장치를 둘지 사람이 정한다 | COR-2 | 문서 한 문장과 주석, 독스트링 각 한 줄. (B)나 (C)라면 계약이나 ADR이 먼저다 |
| 3 | `issue_token`이 만료 시각을 저장보다 먼저 계산하고, 어댑터가 `expires_in`과 `scope`의 비정상 값을 포트의 예외로 거른다 | COR-1 | 코드 몇 줄과 MockTransport 테스트 몇 개 |
| 4 | 중복 쌍을 빼는 테스트에 반대 방향의 곡 하나를 더한다 | TST-2 | 테스트 한 곳에 곡 하나와 단언 하나 |
| 5 | GLOSSARY에 "등록표" 항목을 더한다 | ARC-1 | 문서 한 줄 |

## 이전 라운드 대조

| 1차 ID | 1차 심각도 | 판정 | 근거 |
|---|---|---|---|
| TST-3 | major | 닫힘 | `finish_connect` 첫머리에서 쿼리의 `state`와 쿠키를 `logger.warning`으로 남기는 돌연변이를 다시 넣었다. `tests/spotify/test_router.py`에서 13개가 빨개졌다(1+10+2). `traced_callback`(`:362`)은 받은 값과 보낸 값을 돌려준다(`:395`). 남은 빈틈은 이 리포트의 TST-1이다 |
| TST-2 | major | 닫힘 | `find_embedding_model_id`에 모듈 수준의 이름→ID 캐시를 넣었다. TC-6.4.12 테스트가 `assert 7 is None`으로 빨개졌다. 호출 열한 번이 각각 한 문장인지도 단언한다(`tests/recommendation/test_repository.py:413`) |
| TST-4 | minor | 닫힘 | `update_refresh_token`에서 사용자 조건을 뺐다. 잠금 테스트는 약 13초에 `wait_for`의 `TimeoutError`로 실패했고, 멈추지 않았다 |
| TST-1 | minor | 닫힘 | 소급하지 않기로 한 처분대로다. 처분 커밋 자체는 RED를 지켰다. `d834e9c`에서 14개, `92fdaf0`에서 3개, `6e2042d`에서 1개가 기대한 이유로 빨갰고, 셋 다 구현 커밋보다 먼저 있다. `.claude/commands/harness.md` 규칙 10의 확장은 DEVELOPMENT 4.1절, 4.2절과 맞는다 |
| ARC-2 | minor | 닫힘 | 상수 넷은 `app/spotify/router.py:57-68`에만 정의되어 있고, `app/`, `tests/`, `scripts/` 어디에도 service의 상수를 참조하는 곳이 없다. 값 테스트 둘은 단언을 글자 그대로 옮겼다. E6 T6.8.2·T6.8.3이 코드와 맞다. 실제 서버의 `Set-Cookie`와 지우는 헤더도 옮기기 전과 같다(security 실측) |
| ARC-3 | minor | 닫힘 | `config.py`의 validator에는 판정 구문이 0개다(AST). 판정은 `app/core/default_embedding_model.py`에 있고, 테스트는 대응하는 위치에 있다 |
| ARC-6 | minor | 닫힘 | testcase.md와 E6-position.md에 수식어 없이 쓴 "세션"이 0줄이다 |
| COR-1 | minor | 미해결 (일부만 닫힘) | `le=3640`은 임베딩 후보만 있는 경우를 닫았다. 지정 곡 후보가 있는 장면에서는 같은 `InterfaceError`가 난다(실측). 이 리포트의 COR-2로 옮겼다 |

처분 기록(`fix-1.md`) 자체에 대해 behavioral 리뷰어가 맞춰 본 것도 있다. 8건 가운데 7건은 커밋, 파일, 테스트 이름까지 주장과 맞았다. 어긋난 것은 COR-1 하나다.

- 74줄의 "지정 곡 2,640개의 여유가 있다"는 상한이 1000이던 때의 계산이다. 지금의 상한 3640에서는 여유가 0이다. 이 줄은 넘길 때의 기록 쪽에 남아 있다.
- 66줄의 "앞의 넷"은 실제로는 다섯 항목이다.
- "새로 발견한 것" 가운데 "TC-6.8.7은 service 층에도 없다"는 사실과 다르다(TST-1 상세).

처분 기록은 고친 세션의 기록이므로, 이 셋은 결함으로 세지 않았다.

## 잘 된 것 (재검증 불필요)

- **처분 커밋의 `app/` diff.** 동작이 바뀐 것은 `le=3640` 하나다.
  - `check_default_embedding_model`은 옮기기 전과 판정과 오류 문구가 글자까지 같다.
  - 옮긴 상수 넷은 값이 같다. OpenAPI 문서와 응답도 바뀌지 않았다.
  - `app/music/repository.py`는 독스트링만 바뀌었다.
- **관문과 출처 확인(실제 서버로 확인).** 관문이 없는 경로는 health, Google 로그인의 셋, docs와 openapi뿐이다.
  - 새 경로 여섯은 모두 `require_user`를 거친다.
  - 허용 목록 밖의 세션으로 connect, callback, position, last-position을 부르면 모두 `403 NOT_ALLOWED`다. 쿠키 없이 깨진 JSON을 보내면 `401`이다.
  - 일반 사용자가 `X-Role: admin`을 붙여 관리자 챕터를 불러도 `403 ADMIN_ONLY`다.
- **다른 사용자의 기록.** 조회와 쓰기에 모두 사용자 조건이 붙는다.
  - `find_scene_id`, `reading_progress`의 저장과 읽기, Spotify 연결의 잠금과 갱신과 삭제가 그렇다.
  - 두 사용자의 연결을 모두 복호화할 수 없게 두고 A로 토큰을 요청하면 A의 행만 지워진다(실측).
- **비밀값과 본문이 새는 길.** 실제 서버의 출력에서 아래 값을 찾았지만 0건이었다.
  - 인가 코드, 쿼리로 보낸 state, state 쿠키 전체와 그 state 부분, 세션 쿠키, client secret, Fernet 키, 암호문, 이메일
  - 콜백은 uvicorn 접근 로그에 쿼리가 떼어진 채로 남는다.
  - 리디렉션의 Location은 `Host`나 `X-Forwarded-Host`를 바꿔도 `FRONTEND_URL`에 고정된다.
  - `git diff main...HEAD`에 실제 비밀값이 없다.
- **ADR-075 경계와 계층(처분 후 전수).** 처분 뒤의 코드에서 처음부터 다시 셌다.
  - 금지된 import가 0건이다. `spotify_track_id`는 등록표, `*schemas.py`, `models.py`에만 있다.
  - service는 기술 이름을 모른다. 포트 47개는 선언뿐이다.
  - `# type: ignore`와 `# noqa`가 0건이고, `pyproject.toml`의 검사 설정이 느슨해지지 않았다.
- **위치 알림의 흐름(behavioral 대조).** API 4.7절과 필드 하나씩 대조했다. 요청 네 필드, `track`의 필드 11개, `keep`의 본문, 400 `detail`의 규칙이 맞다.
  - 장면 선택의 우선순위와 동점 처리, keep 판단, 지정 곡을 맨 앞에 두고 중복을 빼는 것, 설정값 k를 넘기는 것이 계약대로다.
  - 서명이 기록보다 먼저 돌고, 실패하면 기록이 0행이다. 커밋은 응답 전에 일어난다.
- **Spotify 네 경로(API 4.13절 대조).** 쿠키 속성, `Cache-Control: no-store`, 302의 네 값, `access_denied`를 먼저 보는 판단 순서가 맞다.
  - 토큰의 404는 예외가 아니라 응답으로 돌려주므로 삭제가 커밋된다. 502일 때는 연결을 그대로 둔다.
  - 이 동작을 돌연변이로 바꾸면 모두 빨개진다.
- **TC 대조.** testcase.md의 TC 가운데 테스트에 번호가 없는 것은 TC-6.4.37, 6.9.5, 6.9.6, 6.9.7뿐이다. 넷 다 사람이 하는 항목이거나 measure다.
  - 새 테스트에 `skip`, `xfail`, `skipif`가 0개다.
  - 앞 Epic의 테스트에서 지운 단언은 더 강한 단언으로 바뀌었다.

## 이 리뷰가 판정하지 않은 것

- **판정하지 않는 것**: `testcase.md`의 "이 Epic에서 판정하지 않는 것"에 든 항목이다.
  - 곡이 장면에 어울리는지
  - 프론트엔드의 재생 규칙, Premium이 아닌 계정, 자동 재생
  - 싫어요와 `liked`(E7), 사용자별 모델(E8)
  - 트랙 ID가 실제 곡인지
  - 같은 사용자의 위치 알림이 겹칠 때 후보 목록이 둘 생기는 것
  - 토큰의 실제 만료
  - 콘솔 설정 자체
  - 다른 스트리밍 서비스의 인증과 재생
  - 연결 여부 조회 경로, pgvector 어댑터, Embed가 없는 것
- **사람이 보는 것**: `MANUAL.md`의 TC-6.4.37(실제 R2로 위치 알림, 읽은 위치, 서명된 주소로 음원 듣기)과 TC-6.9.4(실제 Spotify 계정으로 연결, 재생, 끊기). PR을 합친 뒤에 보는 TC-6.9.5, TC-6.9.6(measure), TC-6.9.7도 판정하지 않았다. MANUAL의 다섯 항목에는 모두 테스트로 덮을 수 없는 이유가 적혀 있다(test-coverage 확인).
- **응답 시간**: 측정 항목(TC-6.9.6)이므로 재지 않았다.
- **상한값 3640 자체**: 사용자가 정한 값이라 다투지 않았다(COR-2는 그 값의 이유 문장만 다룬다).
- **기각한 sub-agent 지적 1건**(근거 불일치 0, 범위 밖 0, 중복 1):
  - BEH-1(중복): CONFIGURATION 3.4절의 상한 이유와 코드의 어긋남이다. correctness가 1차 COR-1의 대조로 실측한 것과 같은 결함이라 COR-2에 합쳤다.
- **결과를 받은 방식**: 헤드리스 세션이라 sub-agent 다섯을 한 메시지에서 포그라운드로 띄웠다. 결과는 Agent 도구의 반환값으로 받았고, 다섯 차원이 모두 결과를 냈다. security 리뷰어는 서버를 내릴 때 `pkill -f "python -m app"`을 썼다. 다른 차원에서 서버가 끊겼다는 보고는 없었다.

<!-- verdict: critical=0 major=0 minor=5 -->
