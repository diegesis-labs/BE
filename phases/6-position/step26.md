# Step 26: spotify-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.8 전체(T6.8.2와 "못 박을 것")
- `docs/backlog/epic-6/testcase.md` — 문서 머리("정상 상태"의 **Spotify** 항목), S6.8의 머리말("맞는 쿠키", "맞는 `state`"), TC-6.8.2 ~ TC-6.8.7, TC-6.8.9 ~ TC-6.8.13, TC-6.8.15, TC-6.8.19, TC-6.8.20
- `docs/API.md` 2.3절(`SPOTIFY_NOT_CONNECTED`), 4.13절 — **콜백과 토큰 경로의 "동작 순서" 그림 두 개가 이 step의 기준이다.**
- `docs/ADR.md` — **ADR-027**(`state`를 만들고 견주는 방법), **ADR-055**(응답의 시각), **ADR-073**(전체. 특히 "끊어진 연결", "동시 요청", "Spotify 쪽의 다른 실패"), **ADR-075**
- `app/core/ports.py` — 앞 step이 선언한 `SpotifyProvider`, `TokenCipher`, `SpotifyConnectionStore`, `SpotifyTokens`, `SpotifyAccessToken`, `SpotifyConnection`, 예외 `SpotifyError`, `SpotifyGrantRevokedError`, `SpotifyNotConfiguredError`, `TokenDecryptError`
- `app/core/security.py` — `new_token`, `secure_equals`(모듈을 거쳐 부르는 이유가 독스트링에 있다)
- `app/core/errors.py` — `ErrorKind`, step 25가 더한 `BAD_GATEWAY`
- `app/core/database.py` — **`get_db_session`을 읽는다.** 경로가 예외로 끝나면 되돌리고, 정상으로 끝나면 커밋한다.
- `app/auth/service.py` — **본보기다. 전체를 읽는다.** `start_login`, `_verified_identity`(쿠키를 나누고 `state`를 견주는 순서, 로그에 남기는 것)
- `tests/auth/test_service.py` — 가짜 포트를 끼운 service 테스트의 본보기
- `tests/support/spotify.py`, `tests/support/test_spotify.py` — 앞 step이 만든 가짜 `FakeSpotifyProvider`, `FakeTokenCipher`, `FakeSpotifyConnectionStore`
- `app/spotify/repository.py` — 앞 step이 만든 저장소(포트의 구현이 무엇을 하는지 본다. 이 step에서 import하지는 않는다)
- `tests/support/imports.py` — 파일의 import를 AST로 읽는 도우미

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Spotify 연결의 `service`를 만든다. 연결을 시작하고, 콜백의 결과를 판단해 연결을 저장하고, 재생에 쓸 토큰을 내주고, 연결을 끊는다. 경로, 응답 형식, 쿠키 헤더, OpenAPI는 다음 step의 일이다. 이 step은 `app/spotify/router.py`를 만들지 않는다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트(`tests/spotify/test_service.py`)를 먼저 쓴다. import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 `app/spotify/service.py`를 함께 둔다(상수와 레코드의 선언은 들어가도 된다).
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(6-position): RED — Spotify 연결의 service`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/spotify/service.py` (새 파일)

```python
SPOTIFY_STATE_COOKIE = "diegesis_spotify_state"
SPOTIFY_STATE_COOKIE_PATH = "/api/spotify"
SPOTIFY_STATE_MAX_AGE_SECONDS = 600
SPOTIFY_NOT_CONNECTED = ErrorKind(404, "SPOTIFY_NOT_CONNECTED", "<사람이 읽는 문장>", when="<언제 나가는지>")

@dataclass(frozen=True)
class ConnectStart:
    authorization_url: str
    state_cookie: str            # "{state}.{user_id}"

CallbackOutcome = Literal["connected", "denied", "not_registered", "failed"]

@dataclass(frozen=True)
class IssuedToken:
    access_token: str
    expires_at: datetime         # 시간대가 UTC인 시각

class SpotifyService:
    def __init__(
        self,
        *,
        provider: SpotifyProvider,
        cipher: TokenCipher,
        store: SpotifyConnectionStore,
        now: Callable[[], datetime] = ...,   # 기본값은 시간대가 UTC인 지금 시각
    ) -> None: ...

    def start_connect(self, user_id: UUID) -> ConnectStart: ...

    async def finish_connect(
        self,
        *,
        user_id: UUID,              # 관문을 통과한, 지금 로그인한 사용자
        code: str | None,           # 쿼리의 code
        state: str | None,          # 쿼리의 state
        error: str | None,          # 쿼리의 error
        state_cookie: str | None,   # diegesis_spotify_state 쿠키
    ) -> CallbackOutcome: ...

    async def issue_token(self, user_id: UUID) -> IssuedToken | None: ...

    async def disconnect(self, user_id: UUID) -> None: ...
```

세 상수(쿠키의 이름, 경로, 수명)와 `SPOTIFY_NOT_CONNECTED`는 다음 step의 경로가 가져다 쓴다. `SPOTIFY_NOT_CONNECTED`의 `when`은 API.md 2.3절의 표에 적힌 뜻(Spotify를 연결하지 않은 사용자가 Spotify의 토큰을 요청했을 때)이다.

**연결의 시작 — `start_connect`**

- `state`는 `security.new_token()`으로 만든다. `from app.core import security`로 모듈을 가져와 `security.new_token()`으로 부른다(이름을 직접 import하지 않는다. 이유는 그 함수의 독스트링에 있다). `secrets`, `random`, `uuid`로 만들지 않는다.
- `provider.authorization_url(state=state)`가 준 주소를 고치지 않고 돌려준다.
- `state_cookie`는 `{state}.{user_id}`다. `user_id`는 UUID의 표준 표기(`str(user_id)`)다.
- **데이터베이스에 쓰지 않는다.** `store`와 `cipher`를 부르지 않는다.

**콜백 — `finish_connect`.** 판단의 순서는 API.md 4.13절의 그림과 같고, 순서가 곧 규칙이다.

1. `error`가 `access_denied`이면 **다른 것을 보기 전에** `"denied"`다. 쿠키가 없거나 `state`가 달라도 `denied`다.
2. 그 밖의 `error`가 있으면 `"failed"`다.
3. `state_cookie`가 없거나, `.`으로 나눴을 때 정확히 두 부분이 아니면 `"failed"`다.
4. 쿠키의 `state` 부분과 쿼리의 `state`를 `security.secure_equals`로 견준다. 어느 한쪽이 비어 있으면 맞지 않는 것이다(두 값이 모두 빈 문자열이어도 맞지 않는다). 맞지 않으면 `"failed"`다. `==`로 견주지 않는다.
5. 쿠키의 사용자 부분이 `user_id`와 다르면 `"failed"`다.
6. `code`가 없거나 비어 있으면 `"failed"`다.
7. 여기까지는 **`provider`, `cipher`, `store`를 부르지 않는다.**
8. `provider.exchange_code(code)` → `provider.is_registered(tokens.access_token)` → `cipher.encrypt(tokens.refresh_token)` → `store.upsert_connection(user_id, refresh_token_encrypted=..., scope=tokens.scope)`의 순서로 하고 `"connected"`다.
   - 교환이나 등록 확인에서 `provider`가 포트의 예외 `SpotifyError`(또는 `SpotifyGrantRevokedError`)를 던지면 `"failed"`다. 암호화와 저장을 부르지 않으며, 그 사용자에게 전에 저장한 연결을 지우거나 바꾸지 않는다.
   - 등록 확인이 "등록되지 않음"이면 `"not_registered"`다. 암호화와 저장을 부르지 않으며, 전의 연결은 그대로다.
   - **저장하는 권한은 `provider`가 돌려준 `scope` 그대로다.** 백엔드가 요청한 네 권한을 적지 않는다.
   - **저장하는 것은 암호문과 권한뿐이다.** access token과 평문의 refresh token을 `store`에 넘기지 않는다.
   - 연결이 이미 있어도 저장을 건너뛰지 않는다. `upsert_connection`이 새 값으로 바꾼다.
   - **`failed`로 바꾸는 것은 `provider`가 던진 위의 두 예외뿐이다.** `SpotifyNotConfiguredError`, `cipher`의 예외, `store`가 던진 예외(데이터베이스의 실패)는 잡지 않고 그대로 올린다. 공통 에러 처리가 `500 INTERNAL_ERROR`로 응답한다. `except Exception`으로 뭉뚱그려 잡지 않는다.

**토큰 — `issue_token`.** 순서는 API.md 4.13절의 토큰 경로의 그림과 같다.

1. `store.lock_connection(user_id)`로 연결을 **잠그고** 읽는다. 없으면 `None`을 돌려주고 `provider`와 `cipher`를 부르지 않는다.
2. `cipher.decrypt(...)`로 refresh token을 꺼낸다. `TokenDecryptError`이면 `store.delete_connection(user_id)`로 연결을 지우고 `None`을 돌려준다. `provider`를 부르지 않는다.
3. `provider.refresh_access_token(<평문의 refresh token>)`을 부른다. 암호문을 그대로 넘기지 않는다.
   - `SpotifyGrantRevokedError`이면 연결을 지우고 `None`을 돌려준다.
   - `SpotifyError`이면 `BAD_GATEWAY.error()`를 던진다. 연결을 지우거나 바꾸지 않는다.
4. 응답에 새 refresh token이 있으면(`refresh_token`이 `None`이 아니면) `cipher.encrypt`로 암호화해 `store.update_refresh_token(user_id, ...)`로 저장한 **뒤에** 돌려준다. 없으면 `store`의 바꾸는 기능을 하나도 부르지 않는다.
5. `expires_at`은 **Spotify의 응답을 받은 뒤에 읽은** `now()`에 `expires_in_seconds`를 더한 값이다. 유효 시간을 한 시간으로 고정하지 않는다.

- **`None`은 "연결이 없다"는 뜻이다.** 원래 없었던 경우와 이 요청에서 지운 경우가 모두 `None`이다. 이것을 예외(`SPOTIFY_NOT_CONNECTED.error()`)로 알리지 않는다. 이유: 요청의 트랜잭션(`app/core/database.py`의 `get_db_session`)은 경로가 예외로 끝나면 `rollback`하므로, 예외를 던지면 방금 한 삭제가 되돌려져 다음 요청이 같은 연결을 다시 읽고 같은 실패를 되풀이한다. 다음 step의 경로가 `None`을 받아 `404 SPOTIFY_NOT_CONNECTED`를 **응답으로 돌려주고**, 그때 삭제가 커밋된다(ADR-073).
- `BAD_GATEWAY`는 예외로 던진다. 이때에는 쓴 것이 없으므로 되돌려져도 잃는 것이 없다.
- access token을 `store`에 넘기지도, service 객체에 담아 두지도 않는다. 부를 때마다 Spotify에서 새로 받는다.

**연결 끊기 — `disconnect`**

- `store.delete_connection(user_id)`를 부른다. 연결이 없어도 오류 없이 끝난다(저장소의 약속이다). `provider`와 `cipher`를 부르지 않는다.

**이 파일 전체에 걸리는 규칙**

- **의존 방향.** `app/`에서는 `app/core/`만 import한다(`app.core.ports`, `app.core.security`, `app.core.errors`). FastAPI, SQLAlchemy, httpx, `cryptography`, `app/adapters/`, 이 폴더의 `repository`와 `models`, `app/recommendation/`, `app/books/`, `app/music/`을 import하지 않는다. 위치 알림과 선곡 기록을 읽지 않는다(ADR-075).
- **저장소는 커밋하지 않고, service도 커밋하거나 트랜잭션을 열지 않는다.** 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다.
- **설정을 읽지 않는다.** 설정값이 맞는지는 다음 step의 의존성이 `provider.ensure_configured()`로 확인한다. 이 service는 `ensure_configured`를 부르지 않는다.
- **로그.** 실패한 콜백과 지운 연결은 실패의 종류(어느 단계에서 왜)와 `user_id`를 로그에 남긴다. `code`, `state`, 쿠키의 값, access token, refresh token, 암호문은 남기지 않는다. 포트의 예외는 타입의 이름까지만 남기고 문구(`str(exc)`)는 남기지 않는다. 주소(`authorization_url`)도 남기지 않는다(`state`가 들어 있다).
- **service에 상태를 담아 두지 않는다.** 연결은 부를 때마다 `store`에서 읽는다.
- `SpotifyProvider`의 이름과 기능을 그대로 쓴다. 다른 스트리밍 서비스를 위한 매개변수나 공통 상위 클래스를 두지 않는다(ADR-075).

### 테스트 — `tests/spotify/test_service.py`

`unit` 테스트다. 가짜 `FakeSpotifyProvider`, `FakeTokenCipher`, `FakeSpotifyConnectionStore`(`tests/support/spotify.py`)를 끼우고 `service`의 기능을 직접 부른다. testcase.md의 이 케이스들은 경로를 부르는 것으로 적혀 있는데, 이 step은 그 케이스가 보는 **판단**을 service 수준에서 단언한다. `302`와 `Location`, `Set-Cookie`, 상태 코드 같은 경로 수준의 단언은 다음 step이 한다.

- 가짜는 testcase.md "정상 상태"의 값대로 답한다(`code-1` → `access-1`, `refresh-1`, 권한 `streaming user-read-email`; `refresh-1` → `access-2`, 1,800초, 새 refresh token 없음; `enc(<평문>)`).
- **세 가짜가 받은 호출을 한 목록에서 순서대로 볼 수 있어야 한다**(교환 → 등록 확인 → 암호화 → 저장). 앞 step의 가짜가 그것을 주지 않거나, 아래에 필요한 손잡이(교환이나 등록 확인이나 토큰 요청에서 던질 예외, "등록되지 않음", 새 refresh token, 저장에서 던질 예외)가 없으면 `tests/support/spotify.py`를 넓히고 그 약속의 테스트를 `tests/support/test_spotify.py`에 더한다. 가짜의 기존 약속은 바꾸지 않는다.
- 사용자는 `reader`와 `other` 두 UUID다. "맞는 쿠키"는 `start_connect(reader)`가 돌려준 `state_cookie`이고, "맞는 `state`"는 그 앞부분이다.

옮기는 케이스:

- **TC-6.8.2의 service 쪽** (`start_connect`): `state_cookie`가 `{state}.{reader}`이고, 가짜 `provider`가 받은 `state`가 그 앞부분과 같다. `state`는 43자의 base64url 문자열이다. 두 번 부르면 `state`가 서로 다르다. `app.core.security.new_token`을 정해 둔 값을 내는 가짜로 바꾸면 `state`가 그 값이다. `store`와 `cipher`가 받은 호출이 없다.
- **TC-6.8.3**: 연결이 없는 상태와 (`enc(old)`, `scope-old`)가 있는 상태에서 각각 `"connected"`. 호출의 순서가 교환(`code-1`), 등록 확인(`access-1`), 암호화(`refresh-1`), 저장(`reader`, `enc(refresh-1)`, `streaming user-read-email`)이다. 끝난 뒤 `reader`의 연결은 (`enc(refresh-1)`, `streaming user-read-email`) 하나다. 가짜 `store`가 받은 모든 인자에 `access-1`과 평문 `refresh-1`이 없다.
- **TC-6.8.4**: `error="access_denied"`에 맞는 쿠키와 `state`가 있는 경우, 쿠키가 없는 경우, `state`가 다른 경우 모두 `"denied"`. `provider`와 `store`가 받은 호출이 없다.
- **TC-6.8.5**: testcase.md에 적힌 경우를 매개변수로 **빠짐없이** 옮긴다(`error=server_error`, 쿠키 없음, 점이 없는 한 부분, 세 부분, 쿼리의 `state` 없음, 빈 값, 쿠키와 쿼리의 `state`가 모두 빈 값, 한 글자 다른 `state`, 쿠키의 사용자가 `other`, 맞는 쿠키와 `state`에 `code` 없음). 모두 `"failed"`이고 교환과 저장이 불리지 않는다.
- **TC-6.8.6**: (`enc(old)`, `scope-old`)가 있는 상태에서 교환이 `SpotifyError`를 던지는 경우와 등록 확인이 `SpotifyError`를 던지는 경우 모두 `"failed"`이고, 저장이 불리지 않으며 전의 연결이 그대로다. 저장이 포트의 예외가 아닌 예외(예: `RuntimeError`)를 던지면 `finish_connect`가 **그 예외를 그대로 올린다**(`"failed"`를 돌려주지 않는다).
- **TC-6.8.7**: 등록 확인이 "등록되지 않음"이면 `"not_registered"`. 암호화와 저장이 불리지 않는다. 전의 연결은 (`enc(old)`, `scope-old`) 그대로이고, 연결이 없던 사용자에게는 여전히 없다.
- **TC-6.8.9**: `now`를 테스트의 시계로 넣는다. 돌려준 값이 `IssuedToken("access-2", <시계의 시각 + 1,800초>)`이고 `expires_at`의 시간대가 UTC다. 호출의 순서가 잠그고 읽기(`reader`), 복호화, 토큰 요청(`refresh-1`)이다. `store`의 넣거나 바꾸거나 지우는 기능이 불리지 않고 저장된 값이 그대로다. **가짜 `provider`의 토큰 요청이 불릴 때 시계가 몇 초 흐르게 해서**(가짜를 감싸거나 물려받는다), `expires_at`이 요청하기 전의 시각이 아니라 응답을 받은 뒤의 시각에서 계산됐는지 본다.
- **TC-6.8.10**: 가짜가 새 refresh token `refresh-2`를 함께 주면, 저장된 암호문이 `enc(refresh-2)`로 바뀌고 권한은 그대로다. 한 번 더 부르면 가짜가 받은 refresh token이 `refresh-2`다.
- **TC-6.8.11**: 연결이 없는 사용자는 `None`. `provider`와 `cipher`가 받은 호출이 없다.
- **TC-6.8.12의 판단**: 토큰 요청이 `SpotifyGrantRevokedError`를 던지면 `None`이고 `reader`의 연결이 지워져 있다. 가짜 `cipher`의 복호화가 `TokenDecryptError`를 던지면 `None`이고 연결이 지워져 있으며 `provider`가 불리지 않는다. 두 경우 모두 `other`의 연결은 그대로이고, **예외가 올라오지 않는다.**
- **TC-6.8.13의 판단**: 토큰 요청이 `SpotifyError`를 던지면 `AppError`가 올라오고 그 상태가 `502`, `code`가 `BAD_GATEWAY`다. 연결을 지우거나 바꾸는 호출이 없다.
- **TC-6.8.15**: `reader`와 `other`에게 연결이 있을 때 `disconnect(reader)`를 두 번 부른다. 두 번 모두 예외가 없고, `reader`의 연결이 없으며 `other`의 연결이 그대로다. `provider`가 받은 호출이 없다.
- **TC-6.8.19의 service 쪽**: 위의 TC-6.8.3, 6.8.5, 6.8.6, 6.8.9와 지우는 두 경우, `BAD_GATEWAY`의 경우를 돌리며 `caplog`으로 로그를 모은다. 로그에 `code-1`, `access-1`, `access-2`, `refresh-1`, `enc(refresh-1)`, 쿠키의 `state`가 없다. 실패한 콜백의 로그에는 실패의 종류를 알리는 말이 있다. 가짜가 던지는 예외의 문구에 `access-1`을 넣어 두어, 예외의 문구를 로그에 남기는 구현이 드러나게 한다.
- **TC-6.8.20의 service 쪽**: `app/spotify/service.py`가 import하는 모듈이 표준 라이브러리와 `app.core`의 것뿐임을 AST로 본다(`tests/support/imports.py`).

## Acceptance Criteria

```bash
uv run pytest tests/spotify/test_service.py tests/support/test_spotify.py -v
git log --oneline | grep "test(6-position): RED — Spotify 연결의 service"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `state`를 고정된 값이나 `uuid4()`로 만들어도, 쿠키에 사용자를 담지 않아도 초록이면 TC-6.8.2가 틀렸다.
- 등록을 확인하기 전에 저장해도 초록이면 TC-6.8.3이 틀렸다(세 가짜의 호출을 한 목록에서 순서로 견준다).
- 평문의 refresh token을 저장해도, `provider`가 준 권한(`streaming user-read-email`)이 아니라 요청한 네 권한을 저장해도, 연결이 이미 있다고 저장을 건너뛰어도 초록이면 TC-6.8.3이 틀렸다.
- `access_denied`를 쿠키와 `state`를 확인한 뒤에 보아, 쿠키가 없는 취소를 `"failed"`로 내도 초록이면 TC-6.8.4가 틀렸다.
- 쿠키의 사용자를 보지 않아도, `state`를 `==`로 견줘 두 값이 모두 빈 문자열일 때 통과시켜도, 세 부분인 쿠키의 앞 두 부분만 읽어 통과시켜도 초록이면 TC-6.8.5가 틀렸다.
- `code`가 없는데 교환을 불러도 초록이면 TC-6.8.5가 틀렸다.
- Spotify의 실패에 전의 연결을 지워도, `except Exception`으로 저장의 예외까지 `"failed"`로 바꿔도 초록이면 TC-6.8.6이 틀렸다.
- 등록되지 않은 계정의 연결을 저장해도, 전의 연결을 지워도 초록이면 TC-6.8.7이 틀렸다.
- 암호문을 그대로 `provider`에 넘겨도, 유효 시간을 3,600초로 고정해도, `now()`를 Spotify를 부르기 전에 읽어도, access token을 `store`에 넘겨도 초록이면 TC-6.8.9가 틀렸다.
- 새 refresh token을 저장하지 않아도, 평문으로 저장해도 초록이면 TC-6.8.10이 틀렸다. 새 값이 없을 때에도 `update_refresh_token`을 불러도 초록이면 TC-6.8.9가 틀렸다.
- 연결이 없는데 `provider`를 불러도 초록이면 TC-6.8.11이 틀렸다.
- 끊어진 연결을 지우지 않고 `None`만 돌려줘도, 지운 뒤 `SPOTIFY_NOT_CONNECTED.error()`를 던져도, 복호화 실패를 그대로 올려도 초록이면 TC-6.8.12의 판단이 틀렸다.
- `SpotifyError`에 연결을 지워도, `None`을 돌려줘도 초록이면 TC-6.8.13의 판단이 틀렸다. `SpotifyGrantRevokedError`와 `SpotifyError`를 한 `except`로 묶어 같은 결과를 내면 두 케이스 가운데 하나가 빨개져야 한다.
- `disconnect`가 `other`의 연결까지 지워도, 연결이 없을 때 예외를 던져도 초록이면 TC-6.8.15가 틀렸다.
- 로그에 `code`나 토큰이나 예외의 문구를 남겨도 초록이면 TC-6.8.19가 틀렸다.
- `service.py`가 `app.spotify.repository`나 `app.adapters.spotify`나 `fastapi`를 import해도 초록이면 TC-6.8.20이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? (`service`가 포트에만 기대는가)
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`SpotifyService`의 생성자 인자와 네 기능의 시그니처, `ConnectStart`와 `IssuedToken`의 필드, 상수 넷의 이름, `issue_token`이 `None`을 돌려주는 경우와 `BAD_GATEWAY`를 던지는 경우, `tests/support/spotify.py`에 더한 손잡이와 호출을 순서대로 보는 방법을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 경로(`app/spotify/router.py`), 응답 형식(`schemas.py`), `app/main.py`의 등록, OpenAPI를 이 step에서 만들지 마라. 이유: 다음 step의 일이다.
- 연결을 지운 뒤 예외를 던지지 마라. 이유: 요청의 트랜잭션이 되돌려져 삭제가 남지 않는다(ADR-073).
- `service`에서 `app.spotify.repository`, `app.spotify.models`, `app.adapters`, `sqlalchemy`, `fastapi`, `httpx`, `cryptography`를 import하지 마라. 이유: `service`는 포트에만 기댄다(ARCHITECTURE.md 8절, ADR-075).
- `app.recommendation`, `app.books`, `app.music`을 import하지 마라. 이유: Spotify 연결은 위치 알림과 선곡 기록을 알지 못한다(ADR-075).
- access token이나 Spotify의 프로필을 저장하지 마라. 이유: 저장하는 것은 암호화한 refresh token과 동의한 권한뿐이다(ADR-073).
- `state`를 `==`로 견주거나 `secrets`를 이 파일에서 직접 import하지 마라. 이유: 임의의 값과 비교는 `app/core/security.py`의 함수로만 한다(ADR-027).
- 포트(`app/core/ports.py`)의 선언과 저장소(`app/spotify/repository.py`)를 고치지 마라. 이유: 앞 step이 확정했다. 포트가 이 step의 규칙을 담을 수 없으면 `blocked`로 멈춘다.
- PKCE, 연결 여부만 조회하는 기능, Spotify의 재생 API를 부르는 기능을 더하지 마라. 이유: 만들지 않기로 했다(ADR-073).
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 테스트의 값은 testcase.md의 `code-1`, `access-1`, `refresh-1` 같은 가짜 값만 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 호출의 순서를 "불렸다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
