# Step 21: spotify-ports

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.6의 T6.6.2와 "못 박을 것", S6.7의 T6.7.2와 "못 박을 것", S6.8의 "못 박을 것"(뒤 step의 `service`가 이 포트들을 어떻게 쓰는지)
- `docs/backlog/epic-6/testcase.md` — 문서 머리의 "정상 상태" 가운데 **Spotify** 항목, TC-6.7.5, 그리고 S6.8의 TC-6.8.3, TC-6.8.6, TC-6.8.9 ~ TC-6.8.11, TC-6.8.14(가짜가 어떤 상황을 흉내 낼 수 있어야 하는지)
- `docs/API.md` 4.13절 — 콜백과 토큰 발급의 동작 순서(포트가 돌려줘야 하는 값과 갈라야 하는 실패)
- `docs/ADR.md` — **ADR-029**(core는 기능 폴더를 import하지 않는다), **ADR-073**, **ADR-075**(포트의 이름과 인증의 구조)
- `app/core/ports.py` — `IdentityProvider`, `LoginFailedError`, `ObjectStorage`, `ObjectStorageError`와 독스트링을 쓰는 방식
- `app/core/storage.py`, `tests/core/test_storage.py` — 어댑터를 앱에 넣고 꺼내는 함수와 그 테스트. 이 step의 `app/core/spotify.py`와 그 테스트의 본보기다
- `tests/core/test_ports.py` — 포트의 목록(`test_ports_module_declares_store_ports`), `public_methods`, `ObjectStorage`와 가짜를 확인하는 테스트들
- `tests/support/music.py`의 `FakeObjectStorage`, `tests/support/auth_fakes.py`의 `FakeIdentityProvider`와 `FakeAuthStore` — 가짜를 쓰는 방식(받은 호출의 기록, 테스트가 중간에 바꿀 수 있는 속성)
- `app/core/config.py` — step 20이 더한 `spotify_client_id`, `spotify_client_secret`, `spotify_token_encryption_key`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Spotify 연결이 바깥에 기대하는 포트 셋(`SpotifyProvider`, `TokenCipher`, `SpotifyConnectionStore`)과 그 레코드와 예외, 앞의 두 포트의 구현체를 앱에 넣고 꺼내는 함수, 그리고 이후 step의 테스트가 쓸 가짜 셋을 만든다. 구현체(Spotify 어댑터, Fernet 어댑터, 저장소)는 만들지 않는다.

### `app/core/ports.py`에 더할 것

```python
class SpotifyError(Exception): ...               # Spotify와의 통신이나 응답의 일반 실패
class SpotifyGrantRevokedError(Exception): ...   # Spotify가 그 refresh token을 더는 받지 않는다
class SpotifyNotConfiguredError(Exception): ...  # 설정값이 없거나 맞지 않아 쓸 수 없다
class TokenDecryptError(Exception): ...          # 복호화할 수 없는 값

@dataclass(frozen=True)
class SpotifyTokens:
    access_token: str
    refresh_token: str
    scope: str                    # Spotify가 응답한, 사용자가 동의한 권한(공백으로 나눈 문자열)

@dataclass(frozen=True)
class SpotifyAccessToken:
    access_token: str
    expires_in_seconds: int
    refresh_token: str | None     # Spotify가 새 refresh token을 주었을 때에만. 없으면 None

class SpotifyProvider(Protocol):
    def ensure_configured(self) -> None: ...
    def authorization_url(self, *, state: str) -> str: ...
    async def exchange_code(self, code: str) -> SpotifyTokens: ...
    async def is_registered(self, access_token: str) -> bool: ...
    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken: ...

class TokenCipher(Protocol):
    def encrypt(self, plaintext: str) -> str: ...
    def decrypt(self, ciphertext: str) -> str: ...

@dataclass(frozen=True)
class SpotifyConnection:
    refresh_token_encrypted: str
    scope: str

class SpotifyConnectionStore(Protocol):
    async def lock_connection(self, user_id: UUID) -> SpotifyConnection | None: ...
    async def upsert_connection(self, user_id: UUID, *, refresh_token_encrypted: str, scope: str) -> None: ...
    async def update_refresh_token(self, user_id: UUID, refresh_token_encrypted: str) -> None: ...
    async def delete_connection(self, user_id: UUID) -> None: ...
```

못 박을 것:

- **네 예외는 서로 상속하지 않는다.** 넷 모두 `Exception`을 바로 상속한다. 뒤 step의 `service`가 "그 연결을 더는 받지 않는다"(연결을 지운다)와 "일반 실패"(연결을 그대로 둔다)를 타입으로 가르므로, 한쪽이 다른 쪽의 하위 클래스이면 잡는 순서에 따라 연결이 잘못 지워지거나 남는다.
- **토큰이 레코드의 문자열 표현에 드러나지 않게 한다.** `SpotifyTokens.access_token`, `SpotifyTokens.refresh_token`, `SpotifyAccessToken.access_token`, `SpotifyAccessToken.refresh_token`, `SpotifyConnection.refresh_token_encrypted`는 `field(repr=False)`로 둔다. 레코드가 로그나 예외의 문구에 찍혀도 값이 남지 않게 하기 위해서다(E6 "못 박을 것 (Epic 전역)"의 로그 항목). 필드의 이름, 순서, 타입, 같음의 비교는 위 그대로다.
- **`SpotifyProvider`의 이름과 기능은 Spotify가 하는 일 그대로다.** 서비스의 이름을 받는 매개변수나, 다른 스트리밍 서비스와 함께 쓸 공통 상위 인터페이스(`StreamingProvider` 같은 것)를 두지 않는다(ADR-075).
- **`TokenCipher`는 서비스를 모르는 이름과 시그니처다.** 메서드와 매개변수의 이름에 `spotify`가 들어가지 않는다. 문자열을 받아 문자열을 돌려준다.
- **`SpotifyConnectionStore`가 받고 돌려주는 토큰은 암호문뿐이다.** 기능이 받는 것은 사용자의 ID, 암호문, 권한뿐이고, 평문의 토큰이나 서비스의 이름을 받는 인자가 없다(ADR-073, ADR-075).
- `ports.py`는 선언에 쓰는 표준 라이브러리 모듈만 import한다(`tests/core/test_ports.py`의 `PORTS_ALLOWED_IMPORTS`). 이 step은 그 목록을 넓히지 않는다. 주석과 독스트링에 Spotify의 주소(`accounts.spotify.com`, `api.spotify.com`)를 적지 않는다. 이후 step의 구조 테스트가 `app/` 안에서 그 글자가 든 파일을 어댑터 하나로 고정한다.
- 파일 머리의 독스트링이 포트를 나열하고 있으므로 새 포트 셋을 더한다.

독스트링에 아래의 약속을 적는다. 구현하는 step과 가짜가 이 약속을 근거로 삼는다.

- `SpotifyProvider.ensure_configured`: 쓸 수 있는 상태인지 확인한다. 네트워크에 요청하지 않는다. 쓸 수 있으면 아무 일도 하지 않고, 설정값이 비어 있거나 맞지 않으면 `SpotifyNotConfiguredError`를 던진다. 설정이 맞지 않을 때의 구현체는 나머지 네 기능에서도 같은 예외를 던진다.
- `SpotifyProvider.authorization_url`: `state`를 붙인 Spotify 동의 화면의 주소를 만든다. 네트워크에 요청하지 않으며, 주소에 client secret을 담지 않는다.
- `SpotifyProvider.exchange_code`: 인가 코드를 access token, refresh token, 동의한 권한으로 바꾼다. 셋 가운데 하나라도 응답에 없으면 실패다. 통신의 실패, 오류 응답, 해석할 수 없는 응답은 모두 `SpotifyError`다. 이 기능은 `SpotifyGrantRevokedError`를 던지지 않는다.
- `SpotifyProvider.is_registered`: 그 access token의 계정이 이 앱에 등록되어 있으면 `True`, 등록되어 있지 않으면 `False`다. 그 밖의 응답과 통신의 실패는 `SpotifyError`다. Spotify가 준 프로필의 내용은 돌려주지도 남기지도 않는다.
- `SpotifyProvider.refresh_access_token`: refresh token으로 access token과 유효 시간(초)을 받는다. Spotify가 새 refresh token을 함께 주었으면 `refresh_token`에 담고, 주지 않았으면 `None`이다. 받은 값을 버리지 않고, 없을 때 옛 값을 새 값인 것처럼 담지 않는다. Spotify가 그 refresh token을 더는 받지 않는다고 답하면 `SpotifyGrantRevokedError`, 그 밖의 실패는 `SpotifyError`다.
- 네 예외의 메시지에는 원인만 적는다. access token, refresh token, 인가 코드, client secret, 암호화 키, 암호문, 응답의 본문을 넣지 않는다. `SpotifyNotConfiguredError`의 메시지에는 문제가 된 설정값의 이름만 넣고 값은 넣지 않는다.
- `TokenCipher.encrypt`: 평문을 암호문으로 바꾼다. 암호문은 평문을 담고 있지 않다. `TokenCipher.decrypt`: 암호문을 평문으로 되돌린다. 다른 키로 만든 값이나 깨진 값이면 `TokenDecryptError`를 던진다. 두 기능 모두 동기 함수이고 네트워크에 요청하지 않는다.
- `SpotifyConnectionStore.lock_connection`: 그 사용자의 연결 한 줄을 잠그고 읽는다(`SELECT … FOR UPDATE`). 다른 트랜잭션이 그 줄을 잠그고 있으면 끝날 때까지 기다린 뒤, 그때 저장되어 있는 값을 돌려준다. 연결이 없으면 기다리지 않고 `None`이다. 잠금은 트랜잭션이 끝날 때 풀린다.
- `SpotifyConnectionStore.upsert_connection`: 그 사용자의 연결을 넣거나, 이미 있으면 암호문, 권한, `updated_at`을 바꾼다. `created_at`은 그대로 둔다. 사용자마다 한 줄을 지킨다.
- `SpotifyConnectionStore.update_refresh_token`: 그 사용자의 연결의 암호문과 `updated_at`만 바꾼다. 권한은 그대로 둔다.
- `SpotifyConnectionStore.delete_connection`: 그 사용자의 연결만 지운다. 연결이 없어도 오류를 내지 않는다.
- 저장소의 네 기능은 커밋하지 않는다. 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다.

### `app/core/spotify.py` (새 파일)

```python
SpotifyProviderFactory = Callable[[Settings], SpotifyProvider]
TokenCipherFactory = Callable[[Settings], TokenCipher]

def set_spotify_provider_factory(app: FastAPI, factory: SpotifyProviderFactory) -> None: ...
def get_spotify_provider(request: Request) -> SpotifyProvider: ...   # FastAPI 의존성

def set_token_cipher_factory(app: FastAPI, factory: TokenCipherFactory) -> None: ...
def get_token_cipher(request: Request) -> TokenCipher: ...           # FastAPI 의존성
```

`app/core/storage.py`의 `set_object_storage_factory`, `get_object_storage`와 같은 방식이다.

- 두 `set_…_factory`는 설정을 읽지 않는다. `create_app()`은 `DATABASE_URL` 없이도 불려야 하기 때문이다. 함수를 바꿔 넣으면 앞의 함수로 만들어 담아 둔 객체는 버린다.
- 두 `get_…`은 그 앱에서 처음 불릴 때 `factory(get_settings())`로 한 번 만들어 앱에 담아 두고, 다음부터는 같은 객체를 돌려준다. 처음 요청 여럿이 한꺼번에 와도 한 번만 만든다.
- `SpotifyProvider`와 `TokenCipher`는 **따로** 넣고 따로 담아 둔다. 한쪽의 함수만 넣은 앱에서 다른 쪽을 꺼내면 실패한다.
- 넣어 둔 함수가 없으면 `get_object_storage`가 그럴 때와 같은 방식으로 실패한다(어느 `set_…_factory`를 불러야 하는지 알리는 `RuntimeError`). 조용히 다른 것을 쓰지 않는다.
- 이 파일은 `app/adapters/`와 기능 폴더(`app/spotify/` 포함)를 import하지 않는다. `app`의 모듈은 `app.core`의 것만 import한다.
- `SpotifyConnectionStore`를 넣고 꺼내는 함수는 여기에 두지 않는다. 저장소는 기능 폴더의 의존성 함수가 요청의 세션으로 만든다(ADR-033).

테스트를 먼저 쓴다(`tests/core/test_spotify.py`). `tests/core/test_storage.py`의 케이스를 두 포트 각각에 대해 옮긴다: 넣은 함수가 처음 요청에서 한 번만 불리고 두 요청이 같은 객체를 받는지, 그 요청에서 읽은 설정을 넘기는지, 함수만 넣고 요청이 없으면 불리지 않는지, 설정을 읽을 수 없는 상태에서 `create_app()`과 두 `set_…_factory`가 설정을 읽지 않는지, 서로 다른 두 앱이 서로의 객체를 쓰지 않는지, 새 함수를 넣으면 옛 객체를 버리는지, 한꺼번에 불려도 한 번만 만드는지, 함수가 없는 앱이 `RuntimeError`로 실패하는지, 한쪽만 넣은 앱에서 다른 쪽이 실패하는지, 이 파일이 import하는 모듈(`tests/support/imports.py`의 `imported_modules`).

### 가짜 — `tests/support/spotify.py` (새 파일)

testcase.md 머리 "정상 상태"의 Spotify 값대로 답하는 가짜 셋이다. 네트워크와 데이터베이스에 닿지 않는다.

```python
SPOTIFY_CODE = "code-1"
SPOTIFY_ACCESS_TOKEN = "access-1"            # 코드 교환이 주는 access token
SPOTIFY_REFRESH_TOKEN = "refresh-1"
SPOTIFY_GRANTED_SCOPE = "streaming user-read-email"   # 백엔드가 요청하는 네 권한과 일부러 다르다
SPOTIFY_REFRESHED_ACCESS_TOKEN = "access-2"  # refresh token으로 받는 access token
SPOTIFY_EXPIRES_IN_SECONDS = 1800

def fake_spotify_authorization_url(*, state: str) -> str   # 실제 Spotify의 주소가 아닌 가짜 주소에 state를 붙인 것

class FakeSpotifyProvider:
    def __init__(self, *, calls: list[tuple[object, ...]] | None = None) -> None: ...
    calls: list[tuple[object, ...]]
    # ("ensure_configured",), ("authorization_url", state), ("exchange_code", code),
    # ("is_registered", access_token), ("refresh_access_token", refresh_token)
    configuration_error: SpotifyNotConfiguredError | None      # 기본 None
    tokens_by_code: dict[str, SpotifyTokens]                   # 기본 {"code-1": SpotifyTokens("access-1", "refresh-1", "streaming user-read-email")}
    exchange_error: Exception | None                           # 기본 None
    registered: bool                                           # 기본 True
    registration_error: Exception | None                       # 기본 None
    access_by_refresh_token: dict[str, SpotifyAccessToken]     # 기본 {"refresh-1": SpotifyAccessToken("access-2", 1800, None)}
    refresh_error: Exception | None                            # 기본 None
    before_refresh: Callable[[str], Awaitable[None]] | None    # 기본 None

class FakeTokenCipher:
    def __init__(self, *, calls: list[tuple[object, ...]] | None = None) -> None: ...
    calls: list[tuple[object, ...]]          # ("encrypt", plaintext), ("decrypt", ciphertext)
    configuration_error: SpotifyNotConfiguredError | None      # 기본 None

class FakeSpotifyConnectionStore:
    def __init__(
        self,
        connections: Mapping[UUID, SpotifyConnection] | None = None,
        *,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    connections: dict[UUID, SpotifyConnection]   # 사용자마다 연결 하나. 테스트가 준비하고 들여다본다
    calls: list[tuple[object, ...]]
    # ("lock_connection", user_id), ("upsert_connection", user_id, refresh_token_encrypted, scope),
    # ("update_refresh_token", user_id, refresh_token_encrypted), ("delete_connection", user_id)
    upsert_error: Exception | None               # 기본 None

@dataclass(frozen=True)
class SpotifyFakes:
    provider: FakeSpotifyProvider
    cipher: FakeTokenCipher
    store: FakeSpotifyConnectionStore
    calls: list[tuple[object, ...]]              # 세 가짜가 함께 쓰는 기록

def spotify_fakes(connections: Mapping[UUID, SpotifyConnection] | None = None) -> SpotifyFakes
```

- **기록.** 세 가짜는 불릴 때마다 기능의 이름과 받은 인자를 `calls`에 부른 순서대로 남긴다. 실패를 흉내 낼 때에도 먼저 남긴다. 생성자에 `calls`를 넘기면 그 목록에 남기므로, 세 가짜에 같은 목록을 넘기면 가짜를 넘나드는 호출의 순서(코드 교환 → 등록 확인 → 암호화 → 저장)를 한 목록으로 볼 수 있다. `spotify_fakes`는 그렇게 묶은 "정상 상태"의 세 가짜를 돌려준다. 기능의 이름은 세 가짜에서 서로 겹치지 않는다.
- **`FakeSpotifyProvider`.** 속성은 테스트가 호출 사이에 바꿀 수 있다.
  - `configuration_error`가 있으면 다섯 기능 모두 그것을 던진다(설정이 맞지 않을 때의 구현체를 흉내 낸다).
  - `authorization_url`은 `fake_spotify_authorization_url(state=state)`를 돌려준다.
  - `exchange_code`는 `exchange_error`가 있으면 던지고, 없으면 `tokens_by_code`에서 찾아 돌려준다. 모르는 코드는 `SpotifyError`다.
  - `is_registered`는 `registration_error`가 있으면 던지고, 없으면 `registered`를 돌려준다.
  - `refresh_access_token`은 `before_refresh`가 있으면 받은 refresh token을 넘겨 먼저 기다리고(겹친 요청의 테스트가 첫 요청을 붙들어 두는 자리다), `refresh_error`가 있으면 던지고, 없으면 `access_by_refresh_token`에서 찾아 돌려준다. **모르는 refresh token은 `SpotifyGrantRevokedError`다.** 암호문을 그대로 넘기는 `service`가 가짜 앞에서 통과하지 않게 하기 위해서다.
- **`FakeTokenCipher`.** `encrypt`는 평문을 `enc(<평문>)`으로 바꾼다. `decrypt`는 `enc(…)`의 꼴이면 안의 평문을 돌려주고, 그 꼴이 아니면 `TokenDecryptError`를 던진다. `configuration_error`가 있으면 두 기능 모두 그것을 던진다.
- **`FakeSpotifyConnectionStore`.** `lock_connection`은 그 사용자의 연결이나 `None`을 돌려준다(잠금은 흉내 내지 않는다). `upsert_connection`은 `upsert_error`가 있으면 던지고, 없으면 그 사용자의 연결을 넣거나 통째로 바꾼다. `update_refresh_token`은 그 사용자의 연결의 암호문만 바꾸고 권한은 그대로 두며, 연결이 없으면 아무것도 바꾸지 않는다. `delete_connection`은 그 사용자의 연결만 지우고, 없어도 오류를 내지 않는다. 다른 사용자의 연결은 어느 기능에서도 바뀌지 않는다.
- 가짜도 테스트한다(`tests/support/test_spotify.py`). 위의 동작 하나하나와 기록의 모양, 그리고 `spotify_fakes`의 세 가짜가 한 목록에 순서대로 남기는지를 본다.

### `tests/core/test_ports.py`에 더할 것

이 파일은 앞 Epic의 테스트이지만 포트와 레코드의 모양을 고정한 파일이라 이 Epic이 고칠 수 있다. **기존 단언의 기대값은 바꾸지 않고 더하기만 한다.**

- `test_ports_module_declares_store_ports`의 이름 집합에 `SpotifyProvider`, `TokenCipher`, `SpotifyConnectionStore`를 더한다.
- `SpotifyProvider`의 공개 메서드와 매개변수가 정확히 위의 다섯이다(`public_methods`로 통째로 견준다). `ensure_configured`와 `authorization_url`은 코루틴 함수가 아니고 나머지 셋은 코루틴 함수다. `authorization_url`의 `state`는 이름으로만 받는다.
- `TokenCipher`의 공개 메서드가 정확히 `encrypt(self, plaintext)`와 `decrypt(self, ciphertext)`이고 둘 다 코루틴 함수가 아니다. 메서드와 매개변수의 이름에 `spotify`가 없다.
- **TC-6.7.5(포트 쪽).** `SpotifyConnectionStore`의 공개 메서드와 매개변수가 정확히 `lock_connection(self, user_id)`, `upsert_connection(self, user_id, refresh_token_encrypted, scope)`, `update_refresh_token(self, user_id, refresh_token_encrypted)`, `delete_connection(self, user_id)`이고 넷 다 코루틴 함수다. `upsert_connection`의 `refresh_token_encrypted`와 `scope`는 이름으로만 받는다. 어느 기능에도 `service`, `provider`, `refresh_token`, `plaintext`라는 이름의 매개변수가 없다.
- 네 예외가 각각 `Exception`을 바로 상속하고(`__bases__ == (Exception,)`), 서로의 하위 클래스가 아니다.
- 세 레코드가 `frozen`이고 필드의 이름, 순서, 타입이 위와 같다. 토큰을 담은 레코드의 `repr`에 그 값이 없다.
- 가짜 셋이 각 포트를 구조적으로 만족한다(타입을 적은 대입을 pyright가 확인한다. 기존의 `test_fake_object_storage_satisfies_object_storage_port`와 같은 방식).

## Acceptance Criteria

```bash
uv run pytest tests/core/test_spotify.py tests/core/test_ports.py tests/support/test_spotify.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `SpotifyConnectionStore`의 기능이 서비스의 이름이나 평문의 토큰을 받는 인자를 가져도 초록이면 TC-6.7.5가 틀렸다(매개변수의 이름을 통째로 견주고, 금지한 이름을 따로 본다).
- `SpotifyGrantRevokedError`가 `SpotifyError`를 상속해도, `TokenDecryptError`가 `SpotifyError`를 상속해도 초록이면 틀렸다(네 예외를 둘씩 짝지어 `issubclass`가 거짓인지 본다).
- `SpotifyProvider`에 서비스의 이름을 받는 매개변수나 재생·검색의 기능을 더해도 초록이면 틀렸다(다섯 기능을 통째로 견준다).
- 토큰을 담은 레코드를 `repr`로 찍었을 때 값이 보여도 초록이면 틀렸다.
- `get_spotify_provider`나 `get_token_cipher`가 요청마다 `factory`를 불러도 초록이면 틀렸다(불린 횟수를 센다).
- `set_spotify_provider_factory`나 `set_token_cipher_factory`가 설정을 읽어도 초록이면 틀렸다(설정을 읽을 수 없는 상태에서 `create_app()`과 두 함수를 부르는 테스트가 있어야 한다).
- 두 포트가 담아 두는 자리를 함께 써서, `SpotifyProvider`의 함수만 넣은 앱에서 `get_token_cipher`가 실패하지 않아도 초록이면 틀렸다.
- `FakeTokenCipher.decrypt`가 `enc(…)`의 꼴이 아닌 값을 그대로 돌려줘도 초록이면 가짜의 테스트가 틀렸다.
- `FakeSpotifyProvider.refresh_access_token`이 받은 refresh token과 상관없이 같은 답을 줘도 초록이면 가짜의 테스트가 틀렸다(모르는 값과 `enc(refresh-1)`을 넘겨 `SpotifyGrantRevokedError`를 본다).
- `FakeSpotifyProvider`가 `registered`를 거짓으로 바꿔도 "등록됨"으로 답하거나, 새 refresh token이 없는데 옛 값을 담아 돌려줘도 초록이면 가짜의 테스트가 틀렸다.
- `FakeSpotifyConnectionStore.update_refresh_token`이 권한까지 바꾸거나, `delete_connection`이 다른 사용자의 연결을 지우거나, `upsert_connection`이 한 사용자에게 연결을 둘 두어도 초록이면 가짜의 테스트가 틀렸다(두 사용자의 연결을 함께 두고 본다).
- 가짜가 실패를 흉내 낼 때 호출을 남기지 않아도 초록이면 가짜의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (세 포트의 기능과 시그니처, 세 레코드의 필드, 네 예외의 이름, `app/core/spotify.py`의 네 함수, 가짜 셋의 생성자 인자와 바꿀 수 있는 속성과 `calls`의 모양, `spotify_fakes`와 상수의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/adapters/spotify.py`, `app/adapters/token_cipher.py`, `app/spotify/` 아래의 파일을 만들지 마라. 이유: 이후 step의 일이며, 포트 선언과 구현은 서로 다른 step이다.
- `app/main.py`에서 `set_spotify_provider_factory`와 `set_token_cipher_factory`를 부르지 마라. 이유: 넣을 어댑터가 아직 없다. 어댑터를 만드는 step이 잇는다.
- 다른 스트리밍 서비스와 함께 쓸 공통 포트나 상위 클래스를 만들지 마라. 포트의 기능에 서비스의 이름을 받는 인자를 두지 마라. 이유: 두 서비스의 인증에 공통인 기능이 없고, 인증은 서비스마다 따로 둔다(ADR-075).
- `SpotifyProvider`에 곡을 재생하거나 검색하는 기능, 프로필을 돌려주는 기능을 넣지 마라. 이유: 백엔드는 Spotify의 재생 API와 검색 API를 부르지 않고, 프로필의 내용을 쓰지 않는다(ADR-073).
- `SpotifyConnectionStore`에 access token, 만료 시각, Spotify의 프로필을 다루는 기능이나 연결 여부만 조회하는 기능을 넣지 마라. 이유: 저장하는 것은 암호화한 refresh token과 동의한 권한뿐이고, 읽는 길은 잠그고 읽는 기능 하나다(ADR-073).
- `app/core/spotify.py`에서 `app/adapters/`, `app/spotify/`, `httpx`, `cryptography`를 import하지 마라. 이유: core는 어댑터와 기능 폴더를 모른다(`docs/ARCHITECTURE.md` 8절, ADR-029).
- `app/core/` 아래의 파일에 Spotify의 주소(`accounts.spotify.com`, `api.spotify.com`)를 주석으로도 적지 마라. 이유: 그 주소는 `app/adapters/spotify.py`에만 적는다(E6 S6.6 "못 박을 것").
- `tests/core/test_ports.py`의 기존 단언을 고치거나 지우지 마라. 이유: 앞 Epic의 포트를 지키는 테스트다. 더하기만 한다. 기존 단언의 기대값을 고쳐야 통과한다면 `blocked`로 적고 멈춘다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 가짜의 값은 testcase.md의 `code-1`, `access-1`, `refresh-1`, `access-2`다. 이유: 이 레포는 공개다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
