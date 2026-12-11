# Step 23: spotify-adapter

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.6 전체(T6.6.3, T6.6.5와 "못 박을 것")
- `docs/backlog/epic-6/testcase.md` — 문서 머리, S6.6의 머리말(어댑터를 만드는 값), TC-6.6.2 ~ TC-6.6.7, TC-6.6.9, TC-6.6.10
- `docs/API.md` 4.13절 — `POST /api/spotify/connect`의 `authorization_url` 예시와 설명, 콜백과 토큰 발급의 동작 순서
- `docs/ADR.md` — **ADR-028**(바깥과 httpx로 직접 통신한다), **ADR-073**(맥락의 "Spotify의 문서에서 확인한 조건"과 확인한 것의 표, 결정), **ADR-074**(돌아올 주소), **ADR-075**
- `app/core/ports.py`의 `SpotifyProvider`, `SpotifyTokens`, `SpotifyAccessToken`, `SpotifyError`, `SpotifyGrantRevokedError`, `SpotifyNotConfiguredError`, `TokenCipher` — step 21이 선언했다. 독스트링의 약속을 읽는다
- `app/core/spotify.py` — step 21의 `set_spotify_provider_factory`, `get_spotify_provider`, `set_token_cipher_factory`, `get_token_cipher`
- `app/core/config.py` — step 20이 더한 `spotify_client_id`, `spotify_client_secret`, `spotify_token_encryption_key`
- `app/adapters/token_cipher.py` — step 22의 `is_fernet_key`, `FernetTokenCipher`
- `app/adapters/google.py`, `tests/adapters/test_google.py` — httpx 어댑터의 본보기. 요청마다 클라이언트를 만드는 방식, 제한 시간과 리디렉션, 실패를 포트의 예외로 바꾸는 방식, `httpx.MockTransport`, `exception_texts`, 제한 시간과 리디렉션과 로그의 테스트
- `app/adapters/storage.py`의 `UnconfiguredObjectStorage`와 `object_storage_from_settings`, `tests/adapters/test_storage.py`의 `socket_attempts` — 설정이 없을 때의 구현체와, 네트워크에 닿지 않는다는 것을 보는 방식
- `app/main.py`, `tests/test_main.py` — 어댑터를 앱에 잇는 방식과 그 테스트(`test_app_without_r2_values_serves_health_check`, `test_created_app_makes_object_storage_from_settings`)
- `tests/infra/test_dependencies.py` — step 22가 더한 `cryptography`의 테스트, `test_storage_adapter_has_no_bucket_write_call`(파일의 내용을 읽어 글자를 찾는 방식)
- `tests/support/settings.py` — step 20이 더한 `TEST_SPOTIFY_CLIENT_ID`, `TEST_SPOTIFY_CLIENT_SECRET`, `TEST_SPOTIFY_FRONTEND_URL`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

httpx로 Spotify와 통신하는 어댑터, 설정이 맞지 않을 때 부를 때마다 실패하는 구현체 둘, 설정에서 두 포트의 구현체를 만드는 함수를 만들고 앱에 잇는다. **Spotify의 주소와 요청의 모양은 아래에 적은 것만 쓴다.** 적혀 있지 않은 Spotify API의 세부(다른 엔드포인트, 다른 매개변수, 응답의 다른 필드)를 더하지 않는다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다. import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 `app/adapters/spotify.py`를 함께 둔다. `app/main.py`는 아직 고치지 않는다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(6-position): RED — Spotify 어댑터`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/adapters/spotify.py` (새 파일)

```python
AUTHORIZATION_ENDPOINT = "https://accounts.spotify.com/authorize"
TOKEN_ENDPOINT = "https://accounts.spotify.com/api/token"
PROFILE_ENDPOINT = "https://api.spotify.com/v1/me"
CALLBACK_PATH = "/api/spotify/callback"
SCOPE = "streaming user-read-email user-read-private user-modify-playback-state"
REQUEST_TIMEOUT_SECONDS = 10.0

class SpotifyWebProvider:            # SpotifyProvider 포트를 구조적으로 만족한다
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        transport: httpx.AsyncBaseTransport | None = None,   # 테스트가 httpx.MockTransport를 넣는 자리
    ) -> None: ...
    def ensure_configured(self) -> None: ...
    def authorization_url(self, *, state: str) -> str: ...
    async def exchange_code(self, code: str) -> SpotifyTokens: ...
    async def is_registered(self, access_token: str) -> bool: ...
    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken: ...

class UnconfiguredSpotifyProvider:   # SpotifyProvider를 구조적으로 만족한다. 다섯 기능 모두 SpotifyNotConfiguredError
    def __init__(self, problems: Sequence[str]) -> None: ...   # 문제가 된 설정값의 이름

class UnconfiguredTokenCipher:       # TokenCipher를 구조적으로 만족한다. 두 기능 모두 SpotifyNotConfiguredError
    def __init__(self, problems: Sequence[str]) -> None: ...

def spotify_setting_problems(settings: Settings) -> tuple[str, ...]: ...
def spotify_provider_from_settings(settings: Settings) -> SpotifyProvider: ...
def token_cipher_from_settings(settings: Settings) -> TokenCipher: ...
```

못 박을 것 — 어댑터(`SpotifyWebProvider`):

- **부르는 주소는 셋뿐이다.** 동의 화면의 주소(`AUTHORIZATION_ENDPOINT`, 요청하지 않고 만들기만 한다), 토큰의 주소(`TOKEN_ENDPOINT`), 프로필의 주소(`PROFILE_ENDPOINT`). 세 주소는 코드의 상수이며 설정값이나 요청에서 받지 않는다. Spotify의 재생 API(`/v1/me/player…`)와 검색 API(`/v1/search`)를 부르지 않고, 그 글자를 이 파일에 적지 않는다.
- **`ensure_configured`는 아무 일도 하지 않는다.** 네트워크에 요청하지 않는다.
- **동의 화면의 주소.** `AUTHORIZATION_ENDPOINT` 뒤에 쿼리로 `client_id`, `response_type=code`, `redirect_uri`, `scope`, `state`, `show_dialog=true`를 이 순서로 붙인다. 매개변수는 이 여섯뿐이다. `scope`는 `SCOPE`의 네 권한을 공백으로 나눈 값이다. 인코딩은 `docs/API.md` 4.13절의 예시와 같다(공백은 `%20`, `:`와 `/`도 인코딩한다. Google 어댑터의 `urlencode(params, quote_via=quote)`와 같은 방식이다). 주소를 만들 때 네트워크에 요청하지 않으며, 주소에 client secret을 담지 않는다. PKCE의 매개변수(`code_challenge` 등)를 붙이지 않는다.
- **돌아올 주소.** `redirect_uri`는 생성자가 받은 값이고, 설정에서 만들 때에는 `FRONTEND_URL` 뒤에 `CALLBACK_PATH`를 붙인 값이다. 요청의 Host로 만들지 않는다(ADR-074).
- **토큰을 받는 두 요청.** `TOKEN_ENDPOINT`에 `POST`로, 본문은 폼(`application/x-www-form-urlencoded`)이다. Client ID와 secret은 `Authorization: Basic <base64("Client ID:secret")>` 헤더로 보내고 **본문에 담지 않는다.**
  - 코드 교환의 폼은 `grant_type=authorization_code`, `code`, `redirect_uri` 셋뿐이다. `redirect_uri`는 동의 화면의 주소에 쓴 값과 같다. `code_verifier`가 없다.
  - refresh token으로 받는 요청의 폼은 `grant_type=refresh_token`, `refresh_token` 둘뿐이다.
- **코드 교환의 응답.** `200`이고 본문이 JSON 객체이며 `access_token`, `refresh_token`, `scope`가 모두 비어 있지 않은 문자열일 때에만 `SpotifyTokens`를 돌려준다. `scope`는 Spotify가 응답한 값 그대로다(요청한 `SCOPE`가 아니다). 셋 가운데 하나라도 없으면, 그리고 `200`이 아닌 응답(`400`과 `{"error": "invalid_grant"}`를 포함한다), 통신의 실패, 해석할 수 없는 본문은 모두 `SpotifyError`다. **코드 교환은 `SpotifyGrantRevokedError`를 던지지 않는다.**
- **등록 확인.** `PROFILE_ENDPOINT`에 `GET`을 한 번 보내고 `Authorization: Bearer <access token>` 헤더를 붙인다. `200`이면 `True`, `403`이면 `False`다. 그 밖의 상태 코드(`401`, `429`, `500` 등)와 통신의 실패는 `SpotifyError`다. 응답의 본문은 읽어 쓰지 않고, 돌려주지도 로그에 남기지도 않는다.
- **refresh token으로 받는 응답.** `200`이고 본문이 JSON 객체이며 `access_token`이 비어 있지 않은 문자열이고 `expires_in`이 0보다 큰 정수(불리언은 정수로 보지 않는다)일 때에만 `SpotifyAccessToken`을 돌려준다. 응답에 비어 있지 않은 문자열인 `refresh_token`이 있으면 그것을 담고, 없으면 `None`이다. 받은 새 값을 버리지 않으며, 없을 때 보낸 옛 값을 새 값인 것처럼 담지 않는다.
- **끊어진 연결과 일반 실패를 가른다.** refresh token으로 받는 요청에서 `200`이 아닌 응답의 본문이 JSON 객체이고 그 `error`가 정확히 `invalid_grant`일 때에만 `SpotifyGrantRevokedError`를 던진다. **상태 코드만 보고 가르지 않는다.** `400`과 `{"error": "invalid_client"}`, `400`과 JSON이 아닌 본문, `401`, `500`, `503`, 통신의 실패, 시간 초과, `access_token`이나 `expires_in`이 없는 `200`은 모두 `SpotifyError`다. 뒤 step의 `service`가 앞의 예외에서만 저장된 연결을 지우므로, 일시적인 실패를 앞의 예외로 내면 사용자의 연결이 지워진다.
- **제한 시간과 리디렉션.** Spotify에 보내는 세 요청 모두 연결, 읽기, 쓰기, 연결 풀 대기에 `REQUEST_TIMEOUT_SECONDS`(10초)를 걸고, 리디렉션을 따라가지 않는다(`follow_redirects=False`). `302` 같은 리디렉션 응답은 실패로 다룬다.
- **httpx의 예외를 그대로 올리지 않는다.** 시간 초과, 연결 실패, 그 밖의 `httpx.HTTPError`는 포트의 예외로 바꾼다.
- **비밀을 남기지 않는다.** 포트의 예외와 그 원인(`__cause__`, `__context__`)의 문구, 그리고 이 파일이 남기는 로그에 인가 코드, access token, refresh token, client secret, `Authorization` 헤더의 값, 응답의 본문을 넣지 않는다. 문구에는 원인(어느 요청이 어느 상태 코드로 실패했는지, 예외의 종류)만 적는다. JSON이나 바이트를 풀다 난 예외가 그 내용을 담은 채 원인으로 이어지지 않게 한다(Google 어댑터의 `_loads_json_object`가 하는 방식).
- **클라이언트를 담아 두지 않는다.** 이 어댑터의 객체는 앱마다 하나를 만들어 요청들이 함께 쓴다(`app/core/spotify.py`). 그래서 `httpx.AsyncClient`를 객체에 담아 두지 않고 요청마다 만들어 닫는다. Google 어댑터와 같다.
- `SpotifyProvider`의 이름과 기능은 Spotify가 하는 일 그대로다. 다른 서비스를 위한 매개변수나 공통 상위 클래스를 두지 않는다(ADR-075).

못 박을 것 — 설정에서 만들기:

- **`spotify_setting_problems`**는 문제가 된 설정값의 이름을 `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`의 순서로 돌려준다. 문제는 두 가지다. 값이 비어 있는 것(세 값 모두에 해당), 그리고 암호화 키가 비어 있지는 않지만 Fernet의 키가 아닌 것(step 22의 `is_fernet_key`로 가른다). 문제가 없으면 빈 튜플이다. 돌려주는 것은 이름뿐이고 값은 없다.
- **세 값을 함께 보고 정한다.** `spotify_provider_from_settings`와 `token_cipher_from_settings`는 둘 다 `spotify_setting_problems`가 비어 있지 않으면 "설정이 맞지 않을 때의 구현체"(`UnconfiguredSpotifyProvider`, `UnconfiguredTokenCipher`)를 돌려준다. 그래서 암호화 키만 틀려도 `SpotifyProvider`가 그 구현체이고, Client ID만 비어도 `TokenCipher`가 그 구현체다. 문제가 없으면 `SpotifyWebProvider`(돌아올 주소는 `settings.frontend_url + CALLBACK_PATH`)와 `FernetTokenCipher`를 돌려준다.
- **만드는 일은 실패하지 않는다.** 두 함수는 설정이 어떻든 예외를 던지지 않는다. 값이 비어 있거나 키의 형식이 틀려도 서버는 시작하고, Spotify 연결을 쓰는 기능만 실패해야 한다(ADR-073).
- **설정이 맞지 않을 때의 구현체**는 어느 기능을 부르든(`ensure_configured`와 `authorization_url`을 포함한 다섯 기능, `encrypt`와 `decrypt`) 같은 예외 `SpotifyNotConfiguredError`를 던지고, 부를 때마다 문제가 된 설정값의 **이름**을 로그에 남긴다(`UnconfiguredObjectStorage`와 같은 방식). 값은 로그에도 예외의 문구에도 남기지 않는다. 네트워크에 요청하지 않는다.
- 이 파일은 `cryptography`를 import하지 않는다. Fernet은 `app/adapters/token_cipher.py`를 거쳐서만 쓴다. `app/` 안에서 Spotify의 주소(`accounts.spotify.com`, `api.spotify.com`)가 적힌 파일은 이 파일뿐이다.
- 이 파일은 `app/spotify/`, `app/recommendation/`을 import하지 않는다.

### `app/main.py`

`create_app()`에서 `set_spotify_provider_factory(app, spotify_provider_from_settings)`와 `set_token_cipher_factory(app, token_cipher_from_settings)`를 부른다. `create_app()`은 지금처럼 설정을 읽지 않는다. 음원 저장소를 잇는 줄과 같은 방식으로 왜 잇는지를 주석으로 적는다. 라우터는 등록하지 않는다(Spotify 연결의 경로는 이후 step이 만든다).

### 테스트

테스트는 `httpx.MockTransport`로 받은 요청을 기록하고 정해 둔 응답을 돌려준다. Spotify에 요청하지 않는다. 어댑터는 Client ID `0123456789abcdef0123456789abcdef`, secret `test-secret`, `FRONTEND_URL` `http://127.0.0.1:5173`으로 만든다(`tests/support/settings.py`의 상수). 설정이 필요한 테스트는 `app_env` 위에 환경변수를 넣어 `get_settings()`로 만든다. Fernet의 키는 테스트가 그때 만들고 글자를 파일에 적지 않는다.

- `tests/adapters/test_spotify.py`(길어지면 `test_spotify_<주제>.py`로 나눈다) — TC-6.6.2 ~ TC-6.6.7, TC-6.6.9.
  - **TC-6.6.2.** 소켓을 열거나 이름을 찾는 함수를 부르면 실패하는 것으로 바꾼 뒤(`socket_attempts`와 같은 방식) `ensure_configured()`를 부르고 `state`가 `abc`인 주소를 만든다. 예외가 없고, 스킴과 호스트와 경로가 `https://accounts.spotify.com/authorize`이며, 쿼리의 쌍이 정확히 여섯이고 값이 위와 같다(`redirect_uri`는 `http://127.0.0.1:5173/api/spotify/callback`). 주소 전체가 `docs/API.md` 4.13절의 예시에서 `{state}`를 `abc`로 바꾼 것과 글자까지 같다. 주소에 `test-secret`이 없고, 막아 둔 함수가 불리지 않았다. `FRONTEND_URL`을 `https://app.example`로 바꿔 설정에서 만들면 `redirect_uri`가 `https://app.example/api/spotify/callback`이다.
  - **TC-6.6.3.** 가짜 Spotify가 `{"access_token": "at", "refresh_token": "rt", "scope": "streaming user-read-email", "expires_in": 3600, "token_type": "Bearer"}`를 응답할 때 `code-1`을 교환한다. 요청은 하나이고 `POST`이며 주소가 쿼리 없이 `TOKEN_ENDPOINT`와 같다. 폼의 쌍이 정확히 셋이고, `redirect_uri`가 같은 어댑터가 만든 동의 화면 주소의 `redirect_uri`와 같다. `Authorization`이 `Basic` 뒤에 `Client ID:secret`을 base64로 적은 값이다(테스트가 그 값을 따로 계산한다). 본문에 `test-secret`과 `code_verifier`가 없다. 돌려준 값이 `SpotifyTokens("at", "rt", "streaming user-read-email")`이다. 요청의 제한 시간이 네 단계 모두 10초이고(`request.extensions["timeout"]`), 리디렉션을 따라가지 않는다.
  - **TC-6.6.4.** 코드 교환에서 가짜 Spotify가 `400`과 `{"error": "invalid_grant"}`, `500`, 연결 오류, 시간 초과, JSON이 아닌 `200`, `refresh_token`이 없는 `200`, `scope`가 없는 `200`, `access_token`이 없는 `200`, `302`를 각각 응답한다. 모든 경우 밖으로 나온 예외의 타입이 정확히 `SpotifyError`다(httpx의 예외도 `SpotifyGrantRevokedError`도 아니다). 예외와 그 원인들의 문구에 `code-1`과 `test-secret`이 없고, 가짜가 본문에 넣어 둔 토큰의 표식도 없다. `302`의 `Location`으로 가는 둘째 요청이 없다.
  - **TC-6.6.5.** access token `at`으로 등록을 확인한다. 요청이 `GET https://api.spotify.com/v1/me`이고 `Authorization`이 `Bearer at`이다. 가짜가 `200`과 프로필을 응답하면 `True`, `403`이면 `False`이고(돌려준 값은 불리언 그 자체다), `401`, `429`, `500`, 연결 오류, 시간 초과는 `SpotifyError`다. 제한 시간과 리디렉션도 본다.
  - **TC-6.6.6.** refresh token `rt`로 토큰을 받는다. 요청이 `POST`이고 주소가 `TOKEN_ENDPOINT`이며 폼의 쌍이 정확히 `grant_type=refresh_token`과 `refresh_token=rt` 둘이고 `Authorization`이 `Basic` 값이다. 가짜가 `{"access_token": "at2", "expires_in": 3600, "scope": "streaming"}`을 응답하면 `SpotifyAccessToken("at2", 3600, None)`이고, 거기에 `"refresh_token": "rt2"`가 더 있으면 `refresh_token`이 `rt2`다. 유효 시간을 `3600`이 아닌 값(`1800`)으로도 본다.
  - **TC-6.6.7.** refresh token으로 받을 때 가짜가 `400`과 `{"error": "invalid_grant"}`, `400`과 `{"error": "invalid_client"}`, `400`과 JSON이 아닌 본문, `401`, `500`, `503`, 연결 오류, 시간 초과, `access_token`이 없는 `200`, `expires_in`이 없는 `200`을 각각 응답한다. 첫 경우만 `SpotifyGrantRevokedError`이고 나머지는 타입이 정확히 `SpotifyError`다. 이 케이스에서는 보낸 refresh token을 다른 글자와 헷갈리지 않는 고유한 표식(`refresh-token-marker` 같은 값)으로 두고, 예외와 그 원인들의 문구에 그 표식이 없는지 본다.
  - **TC-6.6.9.** 세 값 가운데 하나씩을 비운 설정 셋, 셋을 모두 비운 설정, 암호화 키가 `not-a-fernet-key`인 설정으로 각각 `spotify_setting_problems`, `spotify_provider_from_settings`, `token_cipher_from_settings`를 부른다. 다섯 경우 모두 두 함수가 예외 없이 구현체를 돌려주고, `SpotifyProvider`의 다섯 기능과 `TokenCipher`의 두 기능이 모두 `SpotifyNotConfiguredError`를 던진다. 암호화 키만 틀린 경우에도 `SpotifyProvider`가 그 예외를 던지고, Client ID만 빈 경우에도 `TokenCipher`가 그 예외를 던진다. `app` 로거의 로그를 모아, 문제가 된 설정값의 이름이 있고(문제가 되지 않은 이름은 없고) 값(`test-secret`, `not-a-fernet-key`)이 없는지 본다. 예외의 문구에도 값이 없다. 세 값이 모두 맞는 설정에서는 `SpotifyWebProvider`와 `FernetTokenCipher`가 나오고 `ensure_configured()`가 예외 없이 끝난다.
  - 그 밖에: `SpotifyWebProvider`, `UnconfiguredSpotifyProvider`가 `SpotifyProvider`를, `UnconfiguredTokenCipher`가 `TokenCipher`를 구조적으로 만족한다(타입을 적은 대입). 성공한 요청과 실패한 요청 뒤에 `app` 로거의 로그에 토큰, 코드, secret이 없다(Google 어댑터의 로그 테스트와 같은 방식).
- `tests/test_main.py` — TC-6.6.9의 앱 쪽. **기존 테스트는 고치지 않고 더하기만 한다.** 위의 다섯 설정으로 각각 `create_app()`을 만들어 `GET /api/health`가 `200`인지 보고, 그 앱에서 `get_spotify_provider`와 `get_token_cipher`로 꺼낸 것이 "설정이 맞지 않을 때의 구현체"인지 본다. 세 값이 모두 맞는 설정의 앱에서는 `SpotifyWebProvider`와 `FernetTokenCipher`가 나온다. 설정을 읽을 수 없는 상태에서 `create_app()`이 그대로 불리는지는 기존 테스트가 본다.
- `tests/infra/test_dependencies.py` — TC-6.6.10의 주소 쪽. 더하기만 한다.
  - `app/` 아래의 모든 Python 파일의 내용에서 `accounts.spotify.com`이나 `api.spotify.com`이 든 파일의 집합이 `app/adapters/spotify.py` 하나와 **같다**(주석과 독스트링도 센다).
  - 그 파일에 `/v1/me/player`와 `/v1/search`가 없다. 전제로, 그 파일에 세 주소가 실제로 들어 있는지 먼저 본다(비어 있거나 다른 파일이면 언제나 초록이 되기 때문이다).
  - step 22가 더한 "`cryptography`를 import하는 파일은 `app/adapters/token_cipher.py`뿐"의 테스트가 이 step 뒤에도 통과한다.

## Acceptance Criteria

```bash
uv run pytest tests/adapters/ tests/test_main.py tests/infra/test_dependencies.py tests/core/test_spotify.py -v
git log --oneline | grep "test(6-position): RED — Spotify 어댑터"
scripts/compose-smoke.sh    # 서버가 Spotify 어댑터와 cryptography를 import한다. Spotify의 값 없이도 서버가 떠야 한다.
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 권한 넷 가운데 하나를 빼거나, `show_dialog`를 빼거나, 돌아올 주소를 `FRONTEND_URL`이 아닌 값(고정한 주소, 요청의 Host)으로 만들어도 초록이면 TC-6.6.2가 틀렸다(`FRONTEND_URL`을 바꾼 경우를 함께 본다).
- 주소를 만들면서 네트워크에 닿거나, 주소에 secret을 담아도 초록이면 TC-6.6.2가 틀렸다.
- 코드 교환에서 `redirect_uri`를 빼거나, 제한 시간을 두지 않거나(httpx의 기본값 5초를 포함한다), Client ID와 secret을 본문에 담거나, `code_verifier`를 보내도 초록이면 TC-6.6.3이 틀렸다(폼의 쌍을 통째로 견준다).
- `refresh_token`이 없는 응답을 성공으로 돌려주거나, 요청한 권한을 Spotify가 응답한 권한 대신 돌려줘도 초록이면 TC-6.6.3과 TC-6.6.4가 틀렸다(가짜가 응답하는 권한은 요청한 네 권한과 다르다).
- 코드 교환의 실패가 httpx의 예외로 그대로 나가거나, `302`를 따라가도 초록이면 TC-6.6.4가 틀렸다.
- `403`을 일반 실패로 묶거나, `401`이나 `500`을 "등록되지 않음"으로 답하거나, `200`이 아니면 모두 `False`로 답해도 초록이면 TC-6.6.5가 틀렸다.
- 새 refresh token을 버리거나, 없을 때 보낸 옛 값(`rt`)을 새 값인 것처럼 돌려주거나, 유효 시간을 `3600`으로 고정해도 초록이면 TC-6.6.6이 틀렸다.
- `400`이면 모두 받지 않는 연결로 보거나, 통신의 실패나 `5xx`를 받지 않는 연결로 보거나, `invalid_grant`를 일반 실패로 묶어도 초록이면 TC-6.6.7이 틀렸다(`400`과 `invalid_client`, `400`과 JSON이 아닌 본문이 일반 실패여야 한다).
- `SpotifyGrantRevokedError`를 `SpotifyError`의 하위 클래스처럼 다뤄 "일반 실패"의 단언이 `isinstance`로 통과해도 초록이면 TC-6.6.7이 틀렸다(타입을 정확히 견준다).
- 값이 비어 있다고 `…_from_settings`나 `create_app()`이나 헬스체크가 실패해도 초록이면 TC-6.6.9가 틀렸다.
- 암호화 키만 틀렸을 때 `TokenCipher`만 실패하고 `SpotifyProvider`는 동작해도(한 포트만 실패해도) 초록이면 TC-6.6.9가 틀렸다.
- 설정이 맞지 않을 때의 구현체가 `ensure_configured`에서만 실패하고 다른 기능은 동작해도, 로그에 설정값의 값을 남겨도, 이름을 남기지 않아도 초록이면 TC-6.6.9가 틀렸다.
- `app/core/`나 `app/spotify/`의 파일이 Spotify의 주소를 알거나, 어댑터가 재생 API나 검색 API의 주소를 가져도 초록이면 TC-6.6.10이 틀렸다(파일의 집합을 같음으로 견준다).

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. `scripts/compose-smoke.sh`는 Docker가 필요하고 이미지를 빌드하느라 몇 분이 걸린다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`SpotifyWebProvider`의 생성자 인자, 두 `Unconfigured…` 클래스의 이름, `spotify_setting_problems`와 두 `…_from_settings`의 시그니처, `app/main.py`에 이은 줄, 테스트가 가짜 Spotify를 만드는 도우미가 있는 곳, `tests/test_main.py`와 `tests/infra/test_dependencies.py`에 더한 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 위에 적지 않은 Spotify의 엔드포인트, 매개변수, 응답의 필드를 쓰지 마라. Spotify의 재생 API와 검색 API를 부르지 마라. 이유: 백엔드가 Spotify에 하는 일은 동의 화면의 주소 만들기, 코드 교환, 등록 확인, 토큰 받기 넷뿐이다(ADR-073). 확인하지 않은 세부를 지어내면 실제 Spotify에서 어긋난다.
- PKCE를 쓰지 마라. 이유: secret과 함께 쓰는 흐름을 검증하지 않았다(ADR-073).
- access token이나 Spotify의 프로필을 담아 두거나 캐시하지 마라. 이유: 저장하는 것은 암호화한 refresh token뿐이고, 프로필의 내용은 쓰지 않는다(ADR-073).
- `authlib`, `spotipy` 같은 OAuth나 Spotify의 라이브러리를 의존성에 넣지 마라. `pyproject.toml`과 `uv.lock`을 고치지 마라. 이유: 바깥과는 httpx로 직접 통신한다(ADR-028).
- 이 파일에서 `cryptography`를 import하지 마라. 이유: `cryptography`를 아는 곳은 `app/adapters/token_cipher.py`뿐이다(E6 S6.6 "못 박을 것").
- `app/adapters/token_cipher.py`에 Spotify의 설정값이나 "설정이 맞지 않을 때의 구현체"를 옮기지 마라. 이유: 그 파일은 서비스를 모르는 도구다(ADR-075).
- 설정값이 비어 있거나 키의 형식이 틀렸다고 앱을 만들거나 띄울 때 실패하게 만들지 마라. 이유: Spotify 연결의 경로만 실패해야 한다(ADR-073).
- `app/spotify/` 아래의 파일, Spotify 연결의 경로, `service`를 만들지 마라. `app/main.py`에 라우터를 등록하지 마라. 이유: 이후 step의 일이다.
- `tests/test_main.py`, `tests/infra/test_dependencies.py`의 기존 단언을 고치거나 지우지 마라. 이유: 앞 Epic의 테스트다. 더하기만 한다. 기존 단언의 기대값을 고쳐야 통과한다면 `blocked`로 적고 멈춘다.
- 인가 코드, 토큰, client secret, 응답의 본문을 로그와 예외의 문구에 남기지 마라. 이유: 로그를 볼 수 있는 사람이 사용자의 Spotify 계정에 접근할 수 있게 되면 안 된다.
- `.env`, `.env.local`, `.env.prod`를 만들거나 읽지 마라. 이유: 사람의 파일이며 비밀값이 들어 있다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. Client ID의 예시에는 `0123456789abcdef0123456789abcdef`를, secret에는 `test-secret`을 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 실제 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
