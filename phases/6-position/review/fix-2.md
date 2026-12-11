# 6-position 리뷰 처분 — 2차

> `review-2.md`의 결함 5건(critical 0 · major 0 · minor 5)에 대한 처분. 2026-12-11.
> 고친 것 4건, 기각 1건, 사람 판단 필요 0건. 무인 처분은 COR-2를 사람 판단 필요로 넘겼고, 사용자가 같은 날 그대로 두기로 정해 "기각했다"로 옮겼다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-1 | minor | 어댑터가 1년을 넘는 `expires_in`과, U+0000이나 짝이 없는 서로게이트가 든 `scope`를 `SpotifyError`로 거른다. `issue_token`은 만료 시각을 새 refresh token의 암호화와 저장보다 먼저 계산한다. 재현은 `tests/adapters/test_spotify.py`의 케이스 넷과 `tests/spotify/test_service.py::test_expiry_is_computed_before_the_new_refresh_token_is_saved` | `6e3d60c` `d3621a6` |
| TST-1 | minor | 경로 층의 취소(TC-6.8.4)와 등록되지 않은 계정(TC-6.8.7) 테스트를 `traced_callback`으로 바꾸고 `assert_absent(log_texts(caplog), *SECRETS, *run.states)`를 더했다. service의 취소 테스트도 받은 값과 보낸 값을 로그에서 찾는다. 구현은 그대로이며 돌연변이로 반증했다 | `8691ede` |
| TST-2 | minor | TC-6.4.27의 두 테스트(순수 함수, service)에 첫 쌍은 새것이고 둘째 쌍이 Song H와 겹치는 `Song J`를 더하고, 빠지는지 단언한다. testcase.md의 TC-6.4.27도 같은 입력과 반증 조건으로 맞췄다. 구현은 그대로이며 돌연변이로 반증했다 | `8691ede` `96a1d95` |
| ARC-1 | minor | GLOSSARY "시스템과 관련된 용어"에 "등록표(스트리밍 서비스의)"를 두고, ARCHITECTURE 8절의 "등록표"가 그 항목을 링크한다 | `96a1d95` |

### COR-1 상세

- 리포트의 진술대로였다. `refresh_access_token`은 `expires_in`이 양의 정수인지만 봤고(`_positive_integer`), `exchange_code`는 `scope`가 빈 문자열이 아닌지만 봤다. `issue_token`은 `update_refresh_token` 뒤에 `received_at + timedelta(...)`를 계산했다.
- **어댑터** (`app/adapters/spotify.py`).
  - `expires_in`은 `_lifetime_seconds`(`:124`)로 읽는다. 0보다 크고 `_MAX_EXPIRES_IN_SECONDS`(`:73`, 1년) 이하인 정수만 받는다. E6 S6.6이 "해석할 수 없는 응답은 포트의 예외"라고 정했으므로 상한은 그 안의 구현 세부로 두었다.
  - 상한을 1년으로 잡은 이유: access token은 한 시간쯤 유효하다(API.md 4.13절). 하루처럼 빠듯하게 잡으면 Spotify가 유효 시간을 늘렸을 때 모든 토큰 요청이 502가 된다. 1년이면 9998년까지는 만료 시각이 날짜의 범위를 넘지 않는다.
  - `scope`는 `_storable_text`(`:116`)로 읽는다. 비어 있지 않고 `[\x00\ud800-\udfff]`가 없는 문자열만 받는다. 같은 정규식은 이미 `app/recommendation/repository.py:57`, `app/books/repository.py:127` 등에 있다. 짝을 이룬 서로게이트(이모지)는 `json.loads`가 한 글자로 합치므로 걸리지 않는다.
  - 예외의 문구에는 값을 넣지 않는다. 문구는 "…에 쓸 수 있는 scope이(가) 없음", "…0보다 크고 1년 이하인 정수인 expires_in이 없음"이다.
- **service** (`app/spotify/service.py:200`). `IssuedToken`을 먼저 만들고, 그 뒤에 새 refresh token을 암호화해 저장한다. 계산과 저장의 결과는 바뀌지 않는다(TC-6.8.9, 6.8.10 테스트 그대로 초록).
- **리포트와 다른 점 하나.** 리포트는 고치면 "회전된 새 값을 잃지 않는다"고 읽힐 수 있다. 하지만 어댑터가 응답을 거르면 그 응답에 든 새 refresh token도 함께 버려진다. 고친 결과는 "500이 아니라 계약대로 502이고, 연결을 바꾸지 않는다"(E6 S6.8)이다. 옛 값이 Spotify에서 `invalid_grant`가 되면 다음 요청에서 연결이 지워진다. 이것은 Spotify가 해석할 수 없는 응답을 준 경우의 동작으로 남는다.

### TST-1 상세

- 리포트의 진술대로였다. 경로 층의 두 테스트는 `run_callback`을 쓰고 로그를 보지 않았고, service의 취소 테스트도 로그를 보지 않았다.
- 리포트가 짚은 대로, fix-1.md의 "TC-6.8.7은 service 층에도 없다"는 틀렸다. service 층은 `test_spotify_failure_on_callback_logs_the_type_name_only[등록되지 않음]`이 덮는다. 그래서 service 쪽에는 취소 테스트만 더했다.
- service의 취소 테스트가 찾는 값은 넷이다. 연결을 시작할 때 받은 `state`와 쿠키, 그리고 그 케이스가 콜백에 보낸 값(`otherState` 포함)이다.
- 지운 단언은 없다. 경로 층의 두 테스트는 `run_callback`이 돌려주던 응답과 가짜를 `run.response`와 `run.fakes`로 그대로 본다.

### TST-2 상세

- 리포트의 진술대로였다. TC-6.4.27의 `Song I`는 "들어오는 곡의 쌍이 앞 곡의 둘째 쌍과 겹치는" 방향만 본다.
- `Song J`(쌍 (`fake`, `f999`)와 (`spotify`, `ID1`))를 두 테스트에 더했다. service 테스트의 픽스처 이름은 곡이 다섯이 되어 `FGHI`에서 `FGHIJ`로 바꿨다.
- testcase.md를 고친 이유는 테스트가 TC-6.4.27의 입력을 그대로 옮긴다고 적고 있어서다. 입력이 어긋나면 다음 리뷰의 TC 대조가 맞지 않는다. testcase.md는 결정을 맡은 문서가 아니고, 바꾼 것은 S6.4의 못 박을 것("곡의 쌍 가운데 하나라도 … 같으면 뺍니다")을 반증하는 입력 하나다.

### ARC-1 상세

- 리포트의 진술대로였다. GLOSSARY에 "등록표"가 없었다.
- GLOSSARY 항목에는 뜻만 적었다. 무엇을 적은 표인지, 지금 무엇이 있는지, 코드의 어디에 있는지, 그리고 헷갈릴 수 있는 "허용 목록", "라이선스 목록"과 다르다는 것이다. 코드가 그 표를 어떻게 쓰는지는 ARCHITECTURE 8절이 맡으므로 GLOSSARY는 그 절을 링크한다. Spotify 트랙 ID의 형식은 이미 GLOSSARY의 "Spotify 트랙 ID" 항목에 있어서 되풀이하지 않았다.
- ARCHITECTURE 8절은 규칙 문장("한 번만 적으며 … 이 표로 쌍과 필드를 서로 바꿉니다")을 그대로 두고 "등록표"에 링크만 걸었다. 규칙은 바뀌지 않는다.
- E6-position.md와 testcase.md의 "등록표"는 그대로 두었다. 용어의 뜻은 GLOSSARY가 맡기 때문이다.

## 기각했다

| ID | 심각도 | 근거 |
|---|---|---|
| COR-2 | minor | 리포트의 진술은 맞다. 사용자가 2026-12-11에 그대로 두기로 정했다(대화형 세션의 질문 창에서 고른 답). 상한 3640과 CONFIGURATION 3.4절의 문장은 바꾸지 않는다. k를 상한 근처로 둘 일이 없어 실제 영향이 없다고 봤다 |

## 사람 판단 필요

없음. 아래의 표와 상세는 무인 처분이 COR-2를 넘길 때의 기록이다. 사용자가 A, B, C 가운데 어느 것도 고르지 않고 그대로 두기로 정했다.

| ID | 심각도 | 무엇을 정해야 하는가 | 선택지 |
|---|---|---|---|
| COR-2 | minor | CONFIGURATION 3.4절은 상한 3640의 이유를 "한 문장 INSERT가 asyncpg 인자 상한에 걸리지 않게"로 적는다. 그런데 지정 곡 후보는 k에 세지 않고 같은 문장으로 저장된다. 그래서 k=3640인 장면에 지정 곡이 하나라도 있으면 `play`가 500이다. 고치려면 결정을 맡은 문서를 고치거나 계약, ADR을 바꿔야 한다 | A: 한계만 적는다 / B: 지정 곡 수나 후보 전체에 상한을 둔다 / C: 저장을 여러 문장으로 나눈다 (아래 상세) |

### COR-2 상세

- **무엇이 어긋나 있는가.** 리포트의 진술과 실측대로다. 한 행의 인자는 9개이고, 한 문장에 넣을 수 있는 행은 3,640개까지다. 넘는 기준은 k가 아니라 "지정 곡 후보 + 임베딩 후보"의 합이다. 장면의 `mentioned_tracks` 수에는 상한이 없다(AI_CONTRACT 4.3절, `app/admin/validation.py`). 그래서 기본값 k=10에서도 서로 다른 ID의 지정 곡이 3,631개 이상인 비정상 묶음이면 같은 실패가 난다. 실패해도 기록 없는 응답은 나가지 않는다.
- **무인 처분이 고치지 않은 이유.** 셋 다 결정을 맡은 문서(CONFIGURATION.md, AI_CONTRACT.md, ADR.md)를 고쳐야 한다. 그리고 리포트도 "다른 장치를 둘지는 사람이 정한다"고 넘겼다. 이유 문장을 되풀이하는 `app/core/config.py:62-65`의 주석과 `tests/core/test_config.py:826-833`의 독스트링도 3.4절에 맞춰 둘 것이므로 함께 두었다.
- **A(권장): 문서와 주석에 한계를 적는다.** CONFIGURATION 3.4절의 이유 문장에 "지정 곡 후보와 임베딩 후보를 더한 수가 3,640을 넘으면 위치 알림이 `500 INTERNAL_ERROR`로 실패한다"를 더한다. `config.py`의 주석과 `test_config.py`의 독스트링("그보다 큰 k로 뜬 서버는 위치 알림이 실패하므로")도 같은 한계로 고친다. 코드와 값은 그대로다. 무엇이 바뀌는가: 문서가 실제 동작과 맞게 된다. 발동하려면 운영자가 k를 상한 근처로 두거나 비정상 묶음을 올려야 한다.
- **B: 상한을 계약으로 둔다.** 예를 들어 AI_CONTRACT 4.3절에 장면당 `mentioned_tracks`의 최대 수(예: 10)를 두고 적재에서 거른다. 그리고 `RECOMMENDATION_TOP_K`의 상한을 3640에서 그 수를 뺀 값으로 낮춘다. 무엇이 바뀌는가: AI 레포와의 계약(D-51 절차)과 CONFIGURATION 3.4절, 적재 검증과 그 테스트가 바뀐다. 사용자가 정한 3640도 바뀐다.
- **C: 저장을 여러 문장으로 나눈다.** 묶음 적재의 `_ROWS_PER_STATEMENT`처럼 행을 나눠 넣는다. 무엇이 바뀌는가: ADR-071의 한 문장 `INSERT`와 TC-6.4.33("`play`가 보내는 문장의 수는 후보의 수와 상관없다")을 바꾸는 기술 결정이다. ADR을 먼저 고쳐야 하고, `candidate_list_id`를 문장 사이에 넘기는 방법도 정해야 한다. 이 경우 상한 3640의 이유 자체가 사라진다.

## 커밋

`6e3d60c` RED(COR-1) · `d3621a6` 코드(COR-1) · `8691ede` 테스트(TST-1 · TST-2) · `96a1d95` 문서(ARC-1 · TST-2)

- RED 커밋 `6e3d60c`에서는 5개가 기대한 이유로 빨갰다. 어댑터의 넷(`200-scope-with-nul`, `200-scope-with-lone-surrogate`, `200-expires-in-over-a-year`, `200-expires-in-beyond-the-date-range`)은 `DID NOT RAISE any of (SpotifyError, …)`로 빨갰다. service의 하나는 `fakes.calls`에 `('encrypt', 'refresh-2')`와 `update_refresh_token`이 더 있어서 빨갰다. 받는 가장 긴 값을 확인하는 `a-year-is-the-longest-lifetime`은 RED 커밋에서도 초록이다. 고치기 전에도 받던 값이기 때문이다.
- 테스트 커밋 `8691ede`는 고치기 전의 코드에서도 초록이다. 구현이 맞고 테스트가 약한 결함이라 RED가 없으며, 아래의 돌연변이 반증이 증거다.
- 전례: 이번 라운드는 minor뿐이라 `.claude/skills/phase-review/references/dimensions.md`에 더하지 않았다.

## 검증

`scripts/check.sh --all`을 마지막 문서 커밋(`96a1d95`) 뒤에 돌렸다. 3분 12초 걸렸다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — All checks passed |
| `ruff format --check` | exit 0 — 268파일 서식 맞음 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 5,045개 통과 (처분 전 5,039개). testcontainers로 띄운 PostgreSQL의 통합 테스트를 포함한다. 181.98초. 경고 1건은 starlette TestClient의 httpx 지원 중단 경고로, 리포트의 실측과 같다 |

늘어난 6개는 COR-1의 것이다. 어댑터에서 실패 케이스 넷(scope 둘, expires_in 둘)과 받는 가장 긴 값 하나, service에서 저장 순서 하나다. TST-1과 TST-2는 기존 테스트에 단언과 입력을 더해서 수가 늘지 않는다.

- 돌연변이 반증 (모두 `app/`에 넣어 본 뒤 `git restore`로 되돌렸고, 매번 `git diff --stat -- app/`가 비어 있는 것을 확인했다):
  - TST-1 (a): `app/spotify/service.py`의 취소 갈래 `logger.info`에 `state`와 `state_cookie`를 더했다. `tests/spotify` 177개 가운데 6개가 빨갰다. 경로 층의 취소 테스트 3개와 service의 취소 테스트 3개다. 리포트에 따르면 고치기 전에는 `tests/` 전체가 통과했다.
  - TST-1 (b): `finish_connect`에서 결과가 `denied`나 `not_registered`일 때만 쿼리의 `state`와 쿠키를 `logger.warning`으로 남겼다. `tests/spotify` 177개 가운데 5개가 빨갰다. 경로 층의 취소 테스트 3개와 등록되지 않은 계정 테스트 2개다. 리포트에 따르면 고치기 전에는 176개가 모두 통과했다.
  - TST-2: `designated_tracks`의 견주기를 `taken.isdisjoint(track.refs[:1])`로 바꿨다. `tests/recommendation` 296개 가운데 3개가 빨갰다. 순수 함수 테스트 1개와 service 테스트의 두 매개변수다. 같은 돌연변이에서 고치기 전의 `test_service_play.py`(`git show HEAD:`로 꺼낸 임시 사본)는 39개가 모두 초록이었다.
- 실행으로 확인한 것:
  - COR-1: 실제 `SpotifyWebProvider`에 `httpx.MockTransport`를 끼우고, 가짜 TokenCipher와 저장소(`tests/support/spotify.py`)로 `SpotifyService`를 만들었다.
    - 토큰 갱신이 `{"access_token":"a","expires_in":10**12,"refresh_token":"r2"}`를 주면 `issue_token`이 `502 BAD_GATEWAY`를 던졌다. 호출은 `lock_connection`, `decrypt`까지였고 저장된 연결은 그대로였다.
    - 코드 교환의 `scope`가 `"streaming\x00x"`와 `"streaming\ud800"`이면 `finish_connect`가 `failed`였고 `upsert_connection`은 불리지 않았다.
    - 데이터베이스에 그 값을 실제로 넣어 보지는 않았다. 리뷰어가 실측한 `DBAPIError`가 이제는 일어나지 않는다는 것은 저장소까지 가지 않는 것으로 확인했다.

## 새로 발견한 것

- **(처분 뒤에 고쳤다. 아래 "처분 뒤에 고친 것")** **refresh token과 access token에도 같은 모양의 빈틈이 있다(돌려 보지는 않았다).** 어댑터는 `refresh_token`과 `access_token`을 `_nonempty_text`로만 읽는다(`app/adapters/spotify.py:189-190`, `:233`, `:243`). 그래서 Spotify가 짝이 없는 서로게이트가 든 refresh token을 주면 `FernetTokenCipher.encrypt`가 `ValueError`를 던진다(`app/adapters/token_cipher.py:77`). service는 이 예외를 잡지 않으므로, 콜백과 토큰 경로 모두 failed나 502가 아니라 500이 된다(`app/spotify/service.py:164`, `:207`). access token에 그런 글자가 있으면 토큰 경로의 JSON 응답을 UTF-8로 만들 때 실패할 것으로 보인다. 리포트에 없어서 고치지 않았다. COR-1과 같은 방법(어댑터의 `_storable_text`나 UTF-8 검사)으로 닫을 수 있다.
- **로그 문구가 실패의 종류와 맞지 않는다.** 토큰 경로에서 `SpotifyError`를 받으면 service는 언제나 "Spotify와 통신하지 못함"으로 남긴다(`app/spotify/service.py:270`). 응답을 해석하지 못한 경우(이번의 1년 상한 포함)도 같은 문구다. 처분 전부터 그랬고 고치지 않았다.
- fix-1.md의 COR-1 상세 74줄("지정 곡 2,640개의 여유")과 66줄("앞의 넷")은 리포트가 짚은 대로 사실과 다르다. 처분 기록은 그때의 기록이므로 고치지 않았다. 지금의 사실은 이 문서의 COR-2 상세에 있다.

## 처분 뒤에 고친 것

"새로 발견한 것"의 첫 항목(깨진 글자가 든 토큰)을 사용자가 지금 고치기로 정했고, 대화형 세션이 RED를 먼저 쓰고 고쳤다. 리포트에 없던 것이라 위의 처분 수에는 세지 않는다. **사용자가 3차 리뷰를 돌리지 않기로 정했으므로, 아래 두 커밋은 리뷰를 받지 않았다.**

- **RED `2ee218f`.** `tests/adapters/test_spotify.py`의 `EXCHANGE_FAILURES`에 둘(`200-access-token-with-lone-surrogate`, `200-refresh-token-with-lone-surrogate`), `REFRESH_FAILURES`에 둘(`200-access-token-with-lone-surrogate`, `200-new-refresh-token-with-lone-surrogate`)을 더했다. 넷 모두 `DID NOT RAISE any of (SpotifyError, …)`로 빨갰다.
- **수정 `39fbf1b`.** `app/adapters/spotify.py`에 `_encodable_text`(비어 있지 않고 UTF-8로 바꿀 수 있는 문자열)를 두고, 코드 교환의 `access_token`과 `refresh_token`, 토큰 갱신의 `access_token`을 그것으로 읽는다. 토큰 갱신의 새 `refresh_token`은 빈 값이나 문자열이 아닌 값이면 전처럼 "없음"이고, 값이 있는데 UTF-8로 바꿀 수 없으면 `SpotifyError`다. 그 결과 토큰 경로는 `502 BAD_GATEWAY`, 콜백은 `failed`가 된다(E6 S6.6의 "해석할 수 없는 응답은 포트의 예외").
- **실행으로 확인한 것.** 실제 `SpotifyWebProvider`(`httpx.MockTransport`), 실제 `FernetTokenCipher`, 가짜 저장소로 `SpotifyService.issue_token`을 돌렸다.
  - 고치기 전의 어댑터: 깨진 access token은 그대로 발급되어 응답의 JSON을 UTF-8로 적을 때 `UnicodeEncodeError`였고, 깨진 새 refresh token은 암호화에서 `ValueError`가 잡히지 않았다. 둘 다 500이 되는 길이다.
  - 고친 뒤: 둘 다 `502 BAD_GATEWAY`이고 저장소 호출은 `lock_connection`뿐이었다(연결을 바꾸지 않는다).
  - 콜백 경로(`finish_connect`)는 따로 돌려 보지 않았다. 코드 교환이 `SpotifyError`를 던지면 `failed`가 되는 것은 기존 테스트(TC-6.8.6)가 본다.
- **검증.** `39fbf1b` 뒤에 `scripts/check.sh --all`: ruff check, ruff format --check, pyright가 exit 0이고 pytest는 5,049개 통과다(202.90초. 처분 직후 5,045개에 4개가 늘었다).
- U+0000이 든 토큰은 거르지 않는다. 암호화와 JSON 응답이 모두 그 글자를 담을 수 있어 500이 되지 않기 때문이다.

<!-- disposition: fixed=4 rejected=1 needs-human=0 -->
