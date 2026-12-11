# Step 27: spotify-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.8 전체(T6.8.3과 "못 박을 것")
- `docs/backlog/epic-6/testcase.md` — 문서 머리("정상 상태"의 **사용자**와 **Spotify** 항목, "본문이 정확히 ~이다"의 뜻), S6.8의 머리말, TC-6.8.2 ~ TC-6.8.21
- `docs/API.md` 2.1절(시각의 형식), 2.2절, 2.3절, 2.4절, 3절, 4.13절 — 네 경로의 요청과 응답의 예시, 동작 순서의 그림 둘
- `docs/ADR.md` — **ADR-027**, **ADR-030**, **ADR-033**(저장소의 구현체를 넣는 곳), **ADR-052**(OpenAPI에 오류를 싣는 방법), **ADR-055**, **ADR-057**(검증이 실패할 수 없는 경로에는 400을 싣지 않는다), **ADR-073**, **ADR-074**, **ADR-075**
- `docs/DECISIONS.md` — **D-67**, **D-69**
- `app/spotify/service.py` — step 26의 `SpotifyService`, `ConnectStart`, `IssuedToken`, `CallbackOutcome`, `SPOTIFY_STATE_COOKIE`, `SPOTIFY_STATE_COOKIE_PATH`, `SPOTIFY_STATE_MAX_AGE_SECONDS`, `SPOTIFY_NOT_CONNECTED`
- `app/spotify/repository.py` — 앞 step의 `SpotifyRepository`, `get_spotify_repository`
- `app/core/spotify.py` — 앞 step의 `get_spotify_provider`, `get_token_cipher`, `set_spotify_provider_factory`, `set_token_cipher_factory`
- `app/adapters/spotify.py`, `app/adapters/token_cipher.py`, `tests/adapters/test_spotify.py` — 앞 step의 `SpotifyWebProvider`, `spotify_provider_from_settings`, `token_cipher_from_settings`, `FernetTokenCipher`와, 어댑터에 `httpx.MockTransport`를 끼우는 방법(이 step의 통합 테스트가 쓴다. `app/spotify/`에서 import하지는 않는다)
- `app/core/cookies.py`의 `set_cookie_header`, `app/core/errors.py`의 `BAD_GATEWAY`, `INTERNAL_ERROR`, `raises`, `ErrorKind.response` — step 25가 준비한 것
- `app/core/gate.py`의 `require_user`, `CurrentUser`, `app/core/database.py`의 `get_db_session`과 `DbSession`, `app/core/schemas.py`의 `UtcDateTime`, `app/core/config.py`의 `cookie_secure`
- `app/auth/router.py` — **본보기다.** `finish_google_login`이 쿼리를 `Request`에서 직접 읽고 `openapi_extra`로 문서에 싣는 방식, 쿠키를 지우는 헤더, `Location`을 `FRONTEND_URL`로만 만드는 방식
- `app/main.py`
- `tests/auth/test_router.py`(`Set-Cookie`를 읽는 방법, `test_openapi_documents_callback_as_redirect_only`), `tests/auth/test_router_integration.py`(`concurrent_callbacks`: `httpx.ASGITransport`로 겹친 요청을 보내고 앱의 엔진을 닫는 방법), `tests/music/test_repository.py`의 `wait_for_lock_waiters`(잠금을 기다리는 연결을 `pg_stat_activity`로 보는 방법)
- `tests/books/test_router.py`, `tests/books/test_router_integration.py` — 가짜를 끼운 경로의 단위 테스트와, 실제 데이터베이스에서 로그인 상태를 만드는 통합 테스트의 본보기
- `tests/test_main_routes.py`, `tests/test_main_openapi.py`, `tests/support/openapi.py`, `tests/support/imports.py`, `tests/support/auth_fakes.py`, `tests/support/spotify.py`
- 위치 알림의 경로 테스트(`tests/recommendation/test_router.py`)와 가짜(`tests/support/recommendation.py`) — TC-6.8.16이 같은 앱으로 위치 알림을 부를 때 쓴다

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Spotify 연결의 네 경로와 응답 형식을 만들어 앱에 등록한다.

| 경로 | service의 기능 | 성공 |
| --- | --- | --- |
| `POST /api/spotify/connect` | `start_connect` | `200`, `{"authorization_url"}` |
| `GET /api/spotify/callback` | `finish_connect` | `302` |
| `POST /api/spotify/token` | `issue_token` | `200`, `{"access_token", "expires_at"}` |
| `DELETE /api/spotify/connection` | `disconnect` | `204`, 본문 없음 |

테스트를 먼저 쓴다. `app/spotify/router.py`는 그 테스트(`tests/spotify/test_router.py`)가 있어야 쓸 수 있다(TDD 가드). `app/spotify/schemas.py`는 선언 파일이라 가드가 통과시킨다.

### `app/spotify/schemas.py` (새 파일)

- 연결의 시작: 정확히 `authorization_url`(문자열).
- 토큰: 정확히 `access_token`(문자열)과 `expires_at`(`app/core/schemas.py`의 `UtcDateTime`).
- 이름은 `Spotify`로 시작하게 지어 다른 폴더의 응답 형식과 겹치지 않게 한다(문서의 스키마 이름에 모듈 경로가 붙으면 안 된다).
- 선언만 한다. 판정하는 함수를 넣지 않는다. 계약에 없는 필드(연결 여부, 권한, refresh token, 만료까지 남은 초)를 더하지 않는다.

### `app/spotify/router.py` (새 파일)

```python
def require_spotify_configured(
    user: Annotated[CurrentUser, Depends(require_user)],
    provider: Annotated[SpotifyProvider, Depends(get_spotify_provider)],
) -> None: ...

router = APIRouter(
    prefix="/api/spotify", tags=["spotify"], dependencies=[Depends(require_spotify_configured)]
)

def get_spotify_service(
    provider: Annotated[SpotifyProvider, Depends(get_spotify_provider)],
    cipher: Annotated[TokenCipher, Depends(get_token_cipher)],
    store: Annotated[SpotifyRepository, Depends(get_spotify_repository)],
) -> SpotifyService: ...
```

**네 경로에 함께 거는 의존성 — `require_spotify_configured`**

- 관문(`require_user`)을 **먼저** 거친 뒤 `provider.ensure_configured()`를 부른다. `SpotifyNotConfiguredError`이면 `500 INTERNAL_ERROR`(API.md 2.3절의 형식)로 끝낸다. 문제가 된 설정값의 **이름**이 로그에 남아야 하고 값은 남으면 안 된다(이름은 설정이 맞지 않을 때의 구현체가 남긴다. 그 구현체가 무엇을 남기는지 `app/adapters/spotify.py`에서 확인한다).
- 이 의존성 **하나를 라우터의 `dependencies`에 걸어** 네 경로가 모두 거치게 한다. 경로마다 따로 적지 않는다. 연결 끊기처럼 `provider`와 `cipher`를 쓰지 않는 경로도 이 의존성에서 끝난다.
- 순서는 출처 확인(앱 전체의 미들웨어) → 관문 → 설정의 확인 → `spotify_connections`를 읽거나 쓰는 일이다. 쿠키가 없는 요청은 설정이 비어 있어도 `500`이 아니라 `401`이고, 설정이 비어 있으면 연결이 없는 사용자의 토큰 요청과 연결 끊기도 `404`와 `204`가 아니라 `500`이며, 콜백도 `302`가 아니라 `500`이다. 이때 저장소를 부르지 않는다.
- 설정의 확인은 네트워크에 요청하지 않는다(`ensure_configured`의 약속이다).
- 그 밖의 경로(책 조회, 위치 알림 등)에는 이 의존성을 걸지 않는다. Spotify의 설정이 비어 있어도 그 경로들은 그대로 동작한다(ADR-073).

**연결의 시작 — `POST /connect`**

- 본문과 매개변수가 없다. `service.start_connect(user.id)`를 부르고, 돌려받은 주소를 고치지 않고 `authorization_url`에 담는다.
- `Set-Cookie`는 `set_cookie_header(SPOTIFY_STATE_COOKIE, start.state_cookie, path=SPOTIFY_STATE_COOKIE_PATH, max_age=SPOTIFY_STATE_MAX_AGE_SECONDS, secure=settings.cookie_secure)`로 만든다. 속성을 이 파일에서 손으로 적지 않는다. 그래서 값은 `{state}.{user_id}`, 속성은 `HttpOnly`, `SameSite=Lax`, `Path=/api/spotify`, `Max-Age=600`이고, `FRONTEND_URL`이 `https`로 시작하면 `Secure`가 붙는다.
- 응답에 `Cache-Control: no-store`를 붙인다.
- 데이터베이스에 쓰지 않는다. 브라우저를 직접 리디렉션하지 않는다(`200`으로 주소를 준다).

**콜백 — `GET /callback`**

- Google 로그인의 `finish_google_login`과 같은 방식이다. **쿼리를 경로 함수의 매개변수로 선언하지 않고 `request.query_params`에서 직접 읽는다.** 문서에는 선택인 쿼리 매개변수 `code`, `state`, `error`를 `openapi_extra`로 싣는다. 이유: 쿼리를 매개변수로 선언하면 일어날 수 없는 `400`이 문서에 다시 실린다(ADR-057). 매개변수 하나의 모양은 `app/auth/router.py`의 `_optional_query_parameter`가 만드는 것과 같다. `app.auth`를 import하지 않고 이 파일에 적는다.
- `status_code=302`, `response_class=RedirectResponse`로 선언한다.
- `service.finish_connect(user_id=user.id, code=..., state=..., error=..., state_cookie=request.cookies.get(SPOTIFY_STATE_COOKIE))`의 결과로 `302`를 응답한다. `Location`은 **`{FRONTEND_URL}/?spotify={결과}`뿐이다.** 결과는 `connected`, `denied`, `not_registered`, `failed` 가운데 하나다. 요청의 `Host`나 쿼리로 주소를 만들지 않고, 실패의 원인, `code`, Spotify가 준 값을 주소에 담지 않는다.
- **어느 결과이든** `Set-Cookie: diegesis_spotify_state=; Max-Age=0; Path=/api/spotify`로 쿠키를 지운다(API.md 4.13절의 예시와 같은 표기, 심을 때와 같은 `Path`).
- 관문을 통과하지 못한 콜백은 `302`가 아니라 `401`이나 `403`이다. `Origin` 헤더가 없어도 된다(`GET`은 출처 확인을 거치지 않는다).
- `service`가 올린 예외(저장에서 난 데이터베이스의 예외 등)를 잡지 않는다. `302 failed`로 감추지 않으며, 공통 에러 처리가 `500 INTERNAL_ERROR`로 응답한다.

**토큰 — `POST /token`**

- 본문과 매개변수가 없다. `service.issue_token(user.id)`를 부른다.
- 값이 오면 `200`으로 `access_token`과 `expires_at`만 담고 `Cache-Control: no-store`를 붙인다.
- **`None`이 오면 `SPOTIFY_NOT_CONNECTED.response()`를 `return`한다. `raise SPOTIFY_NOT_CONNECTED.error()`로 던지지 않는다.** 이유: `service`는 Spotify가 더는 받지 않는 연결과 복호화할 수 없는 연결을 지운 뒤 `None`을 돌려준다. 경로가 예외로 끝나면 요청의 트랜잭션(`get_db_session`)이 되돌려져 그 삭제가 남지 않는다. 응답으로 돌려주면 경로가 정상으로 끝나 삭제가 커밋된다(ADR-073).
- `service`가 던진 `BAD_GATEWAY`는 잡지 않는다. 공통 에러 처리가 `502`로 응답한다.
- 경로 함수에 `@raises(SPOTIFY_NOT_CONNECTED, BAD_GATEWAY)`를 적어 두 오류를 문서에 싣는다.
- 경로 함수가 응답 형식의 값과 오류의 `JSONResponse`를 모두 돌려주므로, `200`의 응답 형식이 문서에 실리도록 선언한다(예: 데코레이터의 `response_model`). 문서의 `200`은 토큰의 응답 형식 하나여야 한다.
- 잠금은 응답하면서 트랜잭션이 끝날 때 풀린다. 경로가 따로 커밋하거나 세션을 닫지 않는다.

**연결 끊기 — `DELETE /connection`**

- 본문과 매개변수가 없다. `service.disconnect(user.id)`를 부르고 `204`를 본문 없이 응답한다. 연결이 없어도 `204`다.

**이 파일 전체에 걸리는 규칙**

- **경로는 요청을 `service`에 넘기고 결과를 응답으로 바꾸기만 한다.** 콜백의 판단, 토큰의 순서, 무엇을 지울지는 `service`가 정한다.
- **문서(OpenAPI).** 네 경로 모두 `401`, `403 NOT_ALLOWED`, `500`이 실린다. `GET`이 아닌 세 경로에는 `403 ORIGIN_MISMATCH`가 더 실린다(앱 전체에 등록되어 있어 저절로 실린다). 토큰 경로에는 `404 SPOTIFY_NOT_CONNECTED`와 `502 BAD_GATEWAY`가 더 실린다. **네 경로 모두 `400`이 없다.** 세 경로는 본문과 매개변수가 없고, 콜백은 선택인 쿼리 매개변수 셋만 문서에 있다.
- **import.** 이 파일은 `app.spotify`의 세 파일, `app.core`의 모듈만 import한다. `app.adapters`, `app.recommendation`, `app.books`, `app.music`, `app.auth`를 import하지 않는다. 저장소는 같은 폴더의 의존성 함수 `get_spotify_repository`로, `provider`와 `cipher`는 공통 층의 `get_spotify_provider`와 `get_token_cipher`로 받는다(ADR-033, ADR-075).
- **새 경로를 공개 경로의 목록에 더하지 않는다.** 콜백도 로그인한 사용자의 경로다.
- **연결 여부만 조회하는 경로를 만들지 않는다.** `/api/spotify/`로 시작하는 경로는 이 넷뿐이다. `GET /api/me`의 응답을 바꾸지 않는다(ADR-073).
- **로그.** 인가 코드, `state`, 쿠키의 값, access token, refresh token, 암호문, 동의 화면의 주소를 로그와 오류 응답의 본문에 남기지 않는다.
- 설정은 요청을 받았을 때 읽는다. 모듈의 import와 `create_app()`은 설정을 읽지 않는다(`tests/test_main.py`).

### `app/main.py`

`app/spotify/router.py`의 `router`를 `spotify_router`라는 이름으로 등록한다. `SpotifyProvider`와 `TokenCipher`를 만드는 함수는 앞 step이 이미 넣어 두었다. 빠져 있으면 `blocked`로 멈춘다.

### 테스트

**`tests/spotify/test_router.py`** — `unit`. 앱은 `create_app()`으로 만든다. 관문이 로그인 상태를 찾는 곳(`get_login_lookup`)에 `FakeAuthStore`를, `get_spotify_provider`, `get_token_cipher`, `get_spotify_repository`에 가짜 셋(`tests/support/spotify.py`)을 `app.dependency_overrides`로 끼운다. 그래서 데이터베이스에 닿지 않는다.

- 설정: `app_env` 위에서 `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 바꾸고 `get_settings.cache_clear()`를 부른다(testcase.md의 "정상 상태"). 상태를 바꾸는 요청에는 `Origin: http://127.0.0.1:5173`을 붙인다. `https`의 경우에는 `FRONTEND_URL`과 `Origin`을 `https://app.example`로 둔다.
- 사용자: 허용 목록에 `user`로 있는 `reader`와 `other`, 로그인한 뒤 허용 목록에서 빠진 사람. 쿠키는 `Cookie` 헤더로 직접 붙인다. `Set-Cookie`는 헤더를 직접 읽어 확인한다(TestClient의 쿠키 저장소로 보지 않는다). 리디렉션은 따라가지 않는다.
- "맞는 쿠키"는 연결을 시작하는 경로가 `reader`에게 준 `diegesis_spotify_state`의 값이고, "맞는 `state`"는 그 앞부분이다.
- 옮기는 케이스: **TC-6.8.2 ~ TC-6.8.11, TC-6.8.15 ~ TC-6.8.20.** testcase.md의 합격 기준을 그대로 단언한다. 특히 다음을 지킨다.
  - TC-6.8.2: 본문의 키를 **정확히** 견준다. `Set-Cookie`의 값과 속성, `Cache-Control`, 두 번의 `state`가 다름, 가짜 `provider`가 받은 `state`와 쿠키의 앞부분이 같음, 가짜 저장소가 불리지 않음을 본다.
  - TC-6.8.3 ~ TC-6.8.7: 응답마다 `Location`과, 쿠키를 지우는 `Set-Cookie`(`Max-Age=0`, `Path=/api/spotify`)를 본다. TC-6.8.5의 경우는 매개변수로 빠짐없이 옮긴다. TC-6.8.6의 셋째 경우(저장이 포트의 예외가 아닌 예외를 던짐)는 `TestClient(app, raise_server_exceptions=False)`로 `500 INTERNAL_ERROR`를 받는다.
  - TC-6.8.8: 관문에서 거절된 콜백에서 세 가짜가 받은 호출이 없다. TC-6.8.3부터 TC-6.8.7까지의 `Location`을 모아, `http://127.0.0.1:5173/?spotify=` 뒤에 네 값 가운데 하나가 붙은 것뿐임을 본다.
  - TC-6.8.9: `service`의 시계를 고정한다(`get_spotify_service`를 덮어써 `now`를 넣거나, 그에 맞는 방법을 쓴다). `expires_at`의 **글자**를 견준다(`YYYY-MM-DDTHH:MM:SSZ`).
  - TC-6.8.11: `404`의 본문이 API.md 2.3절의 형식이고 `code`가 `SPOTIFY_NOT_CONNECTED`다.
  - TC-6.8.16: `provider`와 `cipher`를 가짜로 바꾸지 **않고**, 설정값 셋 가운데 하나씩을 비운 앱 셋과 암호화 키가 `not-a-fernet-key`인 앱을 만든다. 나머지 값은 Client ID `0123456789abcdef0123456789abcdef`, secret `test-secret`, 테스트가 `Fernet.generate_key()`로 만든 키다. 네 경로를 연결이 있는 `reader`와 연결이 없는 `other`로 각각 부르고, 쿠키 없이도 부른다. 저장소만 가짜로 바꿔 불리지 않았음을 본다. 소켓을 여는 함수를 부르면 실패하게 바꾼 채로 돌린다. 같은 앱으로 `GET /api/books`와 지정 곡이 있는 장면(`book_a`의 `s2`)의 위치 알림을 부른다(위치 알림의 경로 테스트가 가짜 포트를 끼우는 방법을 그대로 쓴다. "정상 상태"는 `tests/support/recommendation.py`의 도우미와 상수로 만들고 이 파일에서 다시 만들지 않는다. 책 ID는 그 파일의 상수 `BOOK_A`다. `books.id`가 밑줄을 받지 않아 testcase.md의 `book_a`를 글자 그대로 쓰지 않는다. Spotify 트랙 ID의 예시 `ID1`, `ID2`는 `tests/support/streaming.py`의 상수를 쓴다). `caplog`으로 모은 로그에 문제가 된 설정값의 이름(`SPOTIFY_CLIENT_ID` 등)이 있고 `test-secret`, `not-a-fernet-key`, 만든 키가 없다.
  - TC-6.8.17: 세 경로 × 네 경우. 가짜들이 받은 호출이 없다.
  - TC-6.8.18: 문서의 네 경로를 `tests/support/openapi.py`의 `documented_errors`로 본다. 콜백의 매개변수가 `("code", "query", False)`, `("error", "query", False)`, `("state", "query", False)`다. 문서에서 `/api/spotify/`로 시작하는 경로가 이 넷뿐이고 메서드도 하나씩이다. `MeResponse`의 필드가 `id`, `email`, `display_name`, `role` 그대로다. 실제 오류 응답(`401`, `403`, `404`, `502`, `500`)을 `conforms_to_documented_error`로 문서의 스키마에 대어 본다.
  - TC-6.8.19: TC-6.8.3, 6.8.5, 6.8.6, 6.8.9의 흐름과 `502`의 흐름을 돌리며 로그와 오류 응답의 본문을 모은다. `code-1`, `access-1`, `access-2`, `refresh-1`, `enc(refresh-1)`, 쿠키의 `state`가 없다. 실패한 콜백의 로그에는 실패의 종류가 있다.
  - TC-6.8.20: `app/` 아래의 모든 Python 파일의 import를 `tests/support/imports.py`로 읽는다. `app/core/`, `app/books/`, `app/admin/`, `app/recommendation/`의 파일은 `app.spotify`와 `app.adapters.spotify`를 import하지 않는다. `app/spotify/`의 파일은 `app.recommendation`, `app.books`, `app.music`을 import하지 않는다. 같은 단언을 하는 구조 테스트가 이미 있으면(`tests/core/test_streaming.py` 등) 그 도우미를 쓰고, 이 step이 만든 `router.py`와 `schemas.py`가 그 검사에 드는지 확인한다.

**`tests/spotify/test_router_integration.py`** — `integration`. 마이그레이션한 실제 데이터베이스(`clean_db`)와 **실제 Fernet 어댑터**를 쓴다(`SPOTIFY_TOKEN_ENCRYPTION_KEY`에 테스트가 만든 키를 넣고 `token_cipher_from_settings`가 만들게 둔다. `cipher`를 가짜로 바꾸지 않는다). 세 설정값을 채우고 `FRONTEND_URL`은 `http://127.0.0.1:5173`이다. 로그인 상태는 `tests/books/test_router_integration.py`의 `add_login`과 같은 방식으로 만든다(앞 step이 `tests/support/`에 같은 도우미를 두었으면 그것을 쓴다). 연결은 실제 저장소로 넣고 커밋하며, 암호문은 테스트의 키로 `refresh-1`을 암호화한 값이다. `spotify_connections`의 행은 **요청과 다른 새 연결로** 읽는다.

- **TC-6.8.12**: 가짜 `SpotifyProvider`만 끼운다. (가) 가짜가 `SpotifyGrantRevokedError`를 던지는 경우, (나) `reader`의 암호문을 **다른 키로** 만든 값으로 바꿔 둔 경우. 두 경우 모두 `404 SPOTIFY_NOT_CONNECTED`이고, 응답 뒤에 새 연결로 읽으면 `reader`의 행이 없다. (나)에서는 가짜가 불리지 않는다. 한 번 더 요청해도 `404`다. `other`의 행은 그대로다.
- **TC-6.8.13**: 가짜가 토큰 요청에서 `SpotifyError`를 던진다. `502`이고 `code`가 `BAD_GATEWAY`이며 본문에 예외의 내용이 없다(가짜가 던지는 예외의 문구에 알아볼 수 있는 말을 넣어 두고, 본문에 없음을 본다). `reader`의 행이 그대로다.
- **TC-6.8.14** — 같은 사용자의 토큰 요청 둘을 겹친다. **결정적으로 만든다.**
  - 요청은 `httpx.ASGITransport`와 `httpx.AsyncClient`로 한 이벤트 루프에서 보낸다(`tests/auth/test_router_integration.py`의 `concurrent_callbacks`가 본보기다. `ASGITransport`는 앱의 수명 주기를 돌리지 않으므로 끝나면 앱의 엔진을 직접 닫는다). 전체를 `asyncio.timeout`으로 감싸, 풀리지 않는 기다림이 테스트를 멈추지 않고 실패하게 한다.
  - 가짜 `SpotifyProvider`의 토큰 요청은 받은 refresh token을 순서대로 기록하고, `refresh-1`을 받으면 새 refresh token `refresh-2`를 주며 `refresh-2`를 받으면 새 값을 주지 않는다. **처음 불렸을 때에는 "들어왔다"는 `asyncio.Event`를 켜고, 테스트가 "풀어 준다"는 `asyncio.Event`를 켤 때까지 기다린다.**
  - 순서: 첫 요청을 태스크로 보낸다 → "들어왔다"를 기다린다(첫 요청이 연결을 잠근 채 Spotify를 부르는 중이다) → 둘째 요청을 태스크로 보낸다 → **"데이터베이스에 잠금을 기다리는 연결이 하나 생겼다"와 "가짜가 두 번째로 불렸다" 가운데 하나가 일어날 때까지 짧은 간격으로 본다**(잠금을 기다리는 연결은 `tests/music/test_repository.py`의 `wait_for_lock_waiters`처럼 `pg_stat_activity`를 새 연결로 읽어 센다) → 이 시점에 가짜가 받은 것이 `["refresh-1"]` 하나뿐임을 단언한다 → "풀어 준다"를 켠다 → 두 응답을 받는다.
  - 단언: 둘째 요청은 첫 요청이 끝나기 전에 Spotify를 부르지 않았다. 가짜가 받은 refresh token이 순서대로 `["refresh-1", "refresh-2"]`다. 두 응답 모두 `200`이다. 끝난 뒤 저장된 암호문을 테스트의 키로 복호화하면 `refresh-2`다.
  - `sleep`으로 "충분히 기다렸으니 잠겼을 것"이라고 가정하지 않는다. 잠그지 않는 구현에서는 둘째 요청이 곧바로 가짜를 불러 위의 단언이 빨개져야 한다.
- **TC-6.8.21**: `provider`도 가짜로 바꾸지 않는다. **`httpx.MockTransport`를 끼운 실제 Spotify 어댑터**를 쓴다(`set_spotify_provider_factory`에 그 어댑터를 만드는 함수를 넣거나 `get_spotify_provider`를 덮어쓴다). 가짜 Spotify는 받은 요청을 기록하고, 코드 교환에 access token, refresh token, 권한 `streaming user-read-email`을, 프로필 조회에 `200`을, 토큰 요청에 access token과 유효 시간 `1800`을 응답한다. 차례로 연결의 시작, 받은 쿠키와 `state`를 붙인 콜백, 토큰 요청 둘, 연결 끊기, 토큰 요청을 부른다.
  - 콜백의 `Location`이 `…/?spotify=connected`다. 행의 `refresh_token_encrypted`가 가짜 Spotify가 준 refresh token과 다르고, 테스트의 키로 복호화하면 그 값이다. `scope`가 `streaming user-read-email`이다.
  - 두 토큰 요청이 `200`이고 `expires_at`이 요청한 때에서 30분쯤 뒤다(한 시간이 아니다). 가짜 Spotify가 받은 토큰 요청의 폼에 **평문의** refresh token이 있다.
  - 연결을 끊으면 `204`이고 행이 없으며, 마지막 토큰 요청은 `404 SPOTIFY_NOT_CONNECTED`다.
- 통합 테스트의 실제 응답(`200` 둘, `404`, `502`)을 `tests/support/openapi.py`의 `mismatches`로 문서의 스키마에 대어 본다.
- TC-6.8.19의 뒤 부분: TC-6.8.12와 TC-6.8.13의 흐름에서 모은 로그와 오류 응답의 본문에 평문의 refresh token, 암호문, 테스트의 암호화 키, `test-secret`이 없다.

**고치는 기존 테스트** (E6 "못 박을 것 (Epic 전역)"의 목록에 있는 것만 고친다)

- `tests/test_main_routes.py`
  - `EXPECTED_ROUTES`에 네 경로 `("POST", "/api/spotify/connect")`, `("GET", "/api/spotify/callback")`, `("POST", "/api/spotify/token")`, `("DELETE", "/api/spotify/connection")`을 더한다.
  - **`PUBLIC_ROUTES`는 고치지 않는다.** 그래서 `test_every_non_public_route_requires_login`이 네 경로를 쿠키 없이 불러 `401 NOT_AUTHENTICATED`를 확인한다. 이 테스트는 Spotify의 설정이 비어 있는 설정(`app_env`)으로 돌므로, 설정의 확인이 관문보다 먼저이면 `500`이 되어 여기서 드러난다.
  - `test_origin_check_detector_reports_routes_without_origin_check`가 나열하는 "출처 확인이 없을 때 보고되는 상태를 바꾸는 경로"에 `GET`이 아닌 세 경로를 더하고, 그 상태를 `401`로 기대한다(출처 확인이 없어도 관문에서 막힌다).
- `tests/test_main_openapi.py`
  - `EXPECTED_ERRORS`에 네 경로를 더한다. 연결의 시작과 연결 끊기는 `401 {NOT_AUTHENTICATED}`, `403 {NOT_ALLOWED, ORIGIN_MISMATCH}`, `500 {INTERNAL_ERROR}`이고, 콜백은 `401`, `403 {NOT_ALLOWED}`, `500`이며, 토큰은 연결의 시작의 것에 `404 {SPOTIFY_NOT_CONNECTED}`와 `502 {BAD_GATEWAY}`가 더 있다. 어느 경로에도 `400`이 없다.
- 경로의 목록을 고정한 다른 테스트(`tests/admin/test_tracks_router.py`의 경로 목록)가 새 경로 때문에 빨개지면 그 목록에만 더한다.
- 이 목록에 없는 앞 Epic의 테스트(`tests/auth/`의 테스트 등)의 기대값을 고쳐야 한다면 고치지 말고 `blocked`로 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/spotify/ -v
uv run pytest tests/test_main_routes.py tests/test_main_openapi.py tests/auth/ tests/core/test_streaming.py -v
git diff --exit-code "$(git merge-base main HEAD)" -- tests/auth/     # Epic 1의 테스트가 이 phase를 시작할 때 그대로다
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `state`가 고정된 값이어도, 쿠키에 사용자가 없어도, `Path`가 `/`나 `/api`여도, `http`인데 `Secure`가 붙어도, `Cache-Control`이 없어도, 연결의 시작이 저장소를 불러도 초록이면 TC-6.8.2가 틀렸다.
- 쿠키를 지우지 않아도, 지우는 헤더의 `Path`가 심을 때와 달라도 초록이면 TC-6.8.3이 틀렸다. 콜백이 `Origin` 헤더가 없다고 거절해도 TC-6.8.3이 틀렸다.
- 취소를 `failed`로 보내도 초록이면 TC-6.8.4가 틀렸다.
- 쿠키의 사용자를 보지 않아도, 두 `state`가 모두 비었을 때 같다고 보아도 초록이면 TC-6.8.5가 틀렸다.
- 저장에서 난 예외를 경로가 잡아 `302 failed`로 보내도, Spotify의 실패를 `500`으로 응답해도 초록이면 TC-6.8.6이 틀렸다.
- 등록되지 않은 계정의 연결을 저장해도 초록이면 TC-6.8.7이 틀렸다.
- 콜백에 관문을 걸지 않아도, `Location`에 `code`나 원인(`?spotify=failed&reason=...`)을 담아도, `Location`을 요청의 `Host`로 만들어도 초록이면 TC-6.8.8이 틀렸다.
- `expires_at`을 한 시간 뒤로 고정해도, 초보다 작은 값이나 `+00:00`으로 내도, 본문에 `expires_in`이나 `scope`를 더해도, `Cache-Control`이 없어도 초록이면 TC-6.8.9가 틀렸다.
- 새 refresh token을 저장하지 않아도 초록이면 TC-6.8.10이 틀렸다.
- 연결이 없는데 Spotify를 불러도, `404`의 `code`가 `NOT_FOUND`여도 초록이면 TC-6.8.11이 틀렸다.
- **토큰 경로가 `None`을 받아 `SPOTIFY_NOT_CONNECTED.error()`를 던져도 초록이면 TC-6.8.12가 틀렸다**(응답은 같은 `404`이지만 삭제가 되돌려진다. 요청과 다른 새 연결로 행을 읽어야 드러난다). 복호화 실패를 `500`으로 응답해도 틀렸다. 가짜 `TokenCipher`로 돌려도 초록이면 "다른 키로 만든 값"을 보지 않은 것이다.
- Spotify의 일반 실패에 연결을 지워도, `500`이나 `404`로 응답해도, 예외의 문구가 본문에 실려도 초록이면 TC-6.8.13이 틀렸다.
- **연결을 잠그지 않고 읽어 두 요청이 모두 `refresh-1`을 보내도 초록이면 TC-6.8.14가 틀렸다.** 두 요청을 차례로 보내거나(겹치지 않음), 가짜가 기다리지 않아 첫 요청이 먼저 끝나는 테스트도 틀렸다.
- 연결이 없을 때 `404`를 내도, 다른 사용자의 연결을 지워도, 연결 끊기가 Spotify를 불러도 초록이면 TC-6.8.15가 틀렸다.
- 설정이 비었는데 연결이 없는 사용자의 토큰 요청이 `404`, 연결 끊기가 `204`, 콜백이 `302`여도 초록이면 TC-6.8.16이 틀렸다. 설정의 확인을 경로 하나에서 빠뜨려도, 관문보다 먼저 해서 쿠키 없는 요청이 `500`이 되어도, 설정이 비었다고 책 목록이나 위치 알림이 실패하거나 지정 곡 후보가 빠져도, 로그에 설정값의 값이 남아도 틀렸다.
- 토큰 경로를 `GET`으로 만들어 출처 확인을 거치지 않아도 초록이면 TC-6.8.17이 틀렸다.
- 네 경로 가운데 하나의 문서에 `400`이 실려도(콜백의 쿼리를 매개변수로 선언), 토큰 경로에 `404`나 `502`가 없어도, 경로를 공개 경로의 목록에 더해도, `GET /api/spotify/connection` 같은 조회 경로를 더해도, `MeResponse`에 연결 상태를 담아도 초록이면 TC-6.8.18이 틀렸다.
- 로그에 인가 코드나 토큰을 남겨도 초록이면 TC-6.8.19가 틀렸다.
- `app/recommendation/`이 `app.spotify`를 import하거나 `app/spotify/router.py`가 `app.adapters.spotify`나 `app.recommendation`을 import해도 초록이면 TC-6.8.20이 틀렸다.
- 암호문을 그대로 Spotify에 보내도, 평문을 저장해도, 어댑터가 준 권한 대신 요청한 네 권한을 저장해도, 어댑터가 준 유효 시간(`1800`)을 버리고 한 시간을 써도 초록이면 TC-6.8.21이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (네 경로와 응답 형식의 클래스 이름, 의존성 함수 `require_spotify_configured`와 `get_spotify_service`, 통합 테스트에서 실제 Fernet 어댑터와 `MockTransport`를 끼운 어댑터를 넣는 방법과 도우미의 이름과 위치, `EXPECTED_ROUTES`와 `EXPECTED_ERRORS`에 더한 것, 고친 기존 단언을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 토큰 경로에서 `SPOTIFY_NOT_CONNECTED`를 예외로 던지지 마라. 이유: 요청의 트랜잭션이 되돌려져 끊어진 연결의 삭제가 남지 않는다(ADR-073).
- 새 경로를 `tests/test_main_routes.py`의 `PUBLIC_ROUTES`에 더하지 마라. 이유: 콜백을 포함한 네 경로는 모두 로그인한 사용자의 것이다(E6 "못 박을 것 (Epic 전역)").
- 콜백의 쿼리를 경로 함수의 매개변수로 선언하지 마라. 이유: 일어날 수 없는 `400`이 문서에 실린다(ADR-057).
- 연결 여부만 조회하는 경로를 만들거나 `GET /api/me`의 응답을 바꾸지 마라. 이유: 만들지 않기로 했다(ADR-073).
- PKCE, access token의 저장, Spotify의 재생 API나 검색 API를 부르는 코드를 더하지 마라. 이유: 만들지 않기로 했다(ADR-073).
- `service`의 판단(콜백의 순서, 무엇을 지울지)을 경로에 다시 적지 마라. 이유: 규칙은 `service` 한 곳에 둔다. `service`가 이 step의 요구를 담을 수 없으면 `blocked`로 멈춘다.
- `app/spotify/router.py`에서 `app.adapters`, `app.recommendation`, `app.books`, `app.music`을 import하지 마라. 이유: 어댑터를 아는 곳은 `app/main.py`뿐이고, Spotify 연결은 위치 알림을 알지 못한다(ARCHITECTURE.md 8절, ADR-075).
- 위치 알림의 응답을 사용자의 Spotify 연결 여부에 따라 가르지 마라. 이유: 지정 곡 후보는 모든 사용자에게 똑같이 내준다(ADR-069).
- 쿠키의 속성을 손으로 적지 마라. 이유: 쿠키 헤더를 만드는 함수는 `app/core/cookies.py`의 하나뿐이다(E6 S6.8).
- `tests/auth/`를 비롯해 위의 "고치는 기존 테스트"에 없는 앞 Epic의 테스트를 고치지 마라. 이유: 앞 Epic의 테스트가 그 Epic의 계약을 지키는 유일한 장치다.
- `scripts/hooks/tdd-guard.sh`를 고치지 마라. 이유: 무인 실행은 가드를 고칠 수 없다. 예외가 필요하면 `blocked`로 멈춘다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰, 쿠키의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. Client ID의 예시는 `0123456789abcdef0123456789abcdef`이고, 암호화 키는 테스트가 실행할 때 만든다. 이유: 이 레포는 공개다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "본문이 정확히"를 "필드가 들어 있다"로, 겹친 요청을 차례로 보내는 것으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
