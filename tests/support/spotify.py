"""Spotify 연결의 테스트가 함께 쓰는 가짜(E6 S6.8).

docs/backlog/epic-6/testcase.md 머리의 "정상 상태"의 Spotify 항목대로 답한다. 네트워크와
데이터베이스에 닿지 않는다.

- FakeSpotifyProvider: SpotifyProvider 포트(app/core/ports.py)의 가짜. 인가 코드 code-1을 access
  token access-1, refresh token refresh-1, 권한 "streaming user-read-email"로 바꾸고, 등록 확인에
  "등록됨"으로 답하며, refresh-1로 토큰을 요청하면 access-2와 유효 시간 1,800초를 주고 새 refresh
  token은 주지 않는다.
- FakeTokenCipher: TokenCipher 포트의 가짜. 평문을 enc(<평문>)으로 바꾸고 되돌린다.
- FakeSpotifyConnectionStore: SpotifyConnectionStore 포트를 만족하는 메모리 저장소.

세 가짜는 불릴 때마다 기능의 이름과 받은 인자를 calls에 부른 순서대로 남긴다. 실패를 흉내 낼
때에도 먼저 남긴다. 생성자에 같은 목록을 넘기면 가짜를 넘나드는 호출의 순서를 한 목록에서 본다.
spotify_fakes가 그렇게 묶은 세 가짜를 돌려준다. 가짜가 지키는 약속은 tests/support/test_spotify.py가
본다.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from urllib.parse import urlencode
from uuid import UUID

from app.core.ports import (
    SpotifyAccessToken,
    SpotifyConnection,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
    SpotifyTokens,
    TokenDecryptError,
)

SPOTIFY_CODE = "code-1"
# 코드 교환이 주는 access token.
SPOTIFY_ACCESS_TOKEN = "access-1"
SPOTIFY_REFRESH_TOKEN = "refresh-1"
# 백엔드가 요청하는 네 권한과 일부러 다르다. 요청한 권한이 아니라 Spotify가 준 권한을 저장하는지
# 가르기 위해서다.
SPOTIFY_GRANTED_SCOPE = "streaming user-read-email"
# refresh token으로 받는 access token.
SPOTIFY_REFRESHED_ACCESS_TOKEN = "access-2"
SPOTIFY_EXPIRES_IN_SECONDS = 1800

# 실제 Spotify의 주소가 아니다. 테스트가 그 주소로 요청할 일이 없게 한다.
FAKE_SPOTIFY_AUTHORIZATION_ENDPOINT = "https://spotify.fake.example/authorize"

_ENCRYPTED_PREFIX = "enc("
_ENCRYPTED_SUFFIX = ")"


def fake_spotify_authorization_url(*, state: str) -> str:
    """FakeSpotifyProvider.authorization_url이 돌려주는 주소. 가짜 주소에 state를 붙인 것이다."""
    return f"{FAKE_SPOTIFY_AUTHORIZATION_ENDPOINT}?{urlencode({'state': state})}"


class FakeSpotifyProvider:
    """SpotifyProvider의 가짜. 속성은 테스트가 호출 사이에 바꿔도 된다.

    - configuration_error: 있으면 다섯 기능 모두 호출을 남긴 뒤 그것을 던진다. 설정이 맞지 않을 때의
      구현체를 흉내 낸다.
    - authorization_url: fake_spotify_authorization_url(state=state)를 돌려준다.
    - exchange_code: exchange_error가 있으면 던지고, 없으면 tokens_by_code에서 찾아 돌려준다. 모르는
      코드는 SpotifyError다.
    - is_registered: registration_error가 있으면 던지고, 없으면 registered를 돌려준다.
    - refresh_access_token: before_refresh가 있으면 받은 refresh token을 넘겨 먼저 기다리고(겹친
      요청의 테스트가 첫 요청을 붙들어 두는 자리), refresh_error가 있으면 던지고, 없으면
      access_by_refresh_token에서 찾아 돌려준다. 모르는 refresh token은 SpotifyGrantRevokedError다.
      암호문을 그대로 넘기는 service가 가짜 앞에서 통과하지 않게 하기 위해서다.
    - calls: ("ensure_configured",), ("authorization_url", state), ("exchange_code", code),
      ("is_registered", access_token), ("refresh_access_token", refresh_token)의 모양이다.

    가짜가 던지는 예외의 메시지에는 받은 코드와 토큰을 넣지 않는다(포트의 약속).
    """

    def __init__(self, *, calls: list[tuple[object, ...]] | None = None) -> None:
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls
        self.configuration_error: SpotifyNotConfiguredError | None = None
        self.tokens_by_code: dict[str, SpotifyTokens] = {
            SPOTIFY_CODE: SpotifyTokens(
                access_token=SPOTIFY_ACCESS_TOKEN,
                refresh_token=SPOTIFY_REFRESH_TOKEN,
                scope=SPOTIFY_GRANTED_SCOPE,
            )
        }
        self.exchange_error: Exception | None = None
        self.registered = True
        self.registration_error: Exception | None = None
        self.access_by_refresh_token: dict[str, SpotifyAccessToken] = {
            SPOTIFY_REFRESH_TOKEN: SpotifyAccessToken(
                access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
                expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS,
                refresh_token=None,
            )
        }
        self.refresh_error: Exception | None = None
        self.before_refresh: Callable[[str], Awaitable[None]] | None = None

    def ensure_configured(self) -> None:
        self._record(("ensure_configured",))

    def authorization_url(self, *, state: str) -> str:
        self._record(("authorization_url", state))
        return fake_spotify_authorization_url(state=state)

    async def exchange_code(self, code: str) -> SpotifyTokens:
        self._record(("exchange_code", code))
        if self.exchange_error is not None:
            raise self.exchange_error
        tokens = self.tokens_by_code.get(code)
        if tokens is None:
            raise SpotifyError("가짜가 모르는 인가 코드다")
        return tokens

    async def is_registered(self, access_token: str) -> bool:
        self._record(("is_registered", access_token))
        if self.registration_error is not None:
            raise self.registration_error
        return self.registered

    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken:
        self._record(("refresh_access_token", refresh_token))
        if self.before_refresh is not None:
            await self.before_refresh(refresh_token)
        if self.refresh_error is not None:
            raise self.refresh_error
        access = self.access_by_refresh_token.get(refresh_token)
        if access is None:
            raise SpotifyGrantRevokedError("가짜가 모르는 refresh token이다")
        return access

    def _record(self, call: tuple[object, ...]) -> None:
        """호출을 남기고, configuration_error가 있으면 던진다."""
        self.calls.append(call)
        if self.configuration_error is not None:
            raise self.configuration_error


class FakeTokenCipher:
    """TokenCipher의 가짜.

    - encrypt: 평문을 enc(<평문>)으로 바꾼다.
    - decrypt: enc(…)의 꼴이면 안의 평문을 돌려주고, 그 꼴이 아니면 TokenDecryptError를 던진다.
      다른 키로 만든 값이나 깨진 값을 흉내 낸다.
    - configuration_error: 있으면 두 기능 모두 호출을 남긴 뒤 그것을 던진다.
    - calls: ("encrypt", plaintext), ("decrypt", ciphertext)의 모양이다.
    """

    def __init__(self, *, calls: list[tuple[object, ...]] | None = None) -> None:
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls
        self.configuration_error: SpotifyNotConfiguredError | None = None

    def encrypt(self, plaintext: str) -> str:
        self._record(("encrypt", plaintext))
        return f"{_ENCRYPTED_PREFIX}{plaintext}{_ENCRYPTED_SUFFIX}"

    def decrypt(self, ciphertext: str) -> str:
        self._record(("decrypt", ciphertext))
        if ciphertext.startswith(_ENCRYPTED_PREFIX) and ciphertext.endswith(_ENCRYPTED_SUFFIX):
            return ciphertext[len(_ENCRYPTED_PREFIX) : -len(_ENCRYPTED_SUFFIX)]
        raise TokenDecryptError("가짜가 만든 암호문의 꼴이 아니다")

    def _record(self, call: tuple[object, ...]) -> None:
        """호출을 남기고, configuration_error가 있으면 던진다."""
        self.calls.append(call)
        if self.configuration_error is not None:
            raise self.configuration_error


class FakeSpotifyConnectionStore:
    """SpotifyConnectionStore를 만족하는 메모리 저장소.

    - connections: 사용자마다 연결 하나. 테스트가 준비하고 들여다본다. 생성자에 넘긴 사전은 복사해
      두므로, 넘긴 쪽의 사전은 바뀌지 않는다.
    - lock_connection: 그 사용자의 연결이나 None을 돌려준다. 잠금은 흉내 내지 않는다.
    - upsert_connection: upsert_error가 있으면 호출을 남긴 뒤 던지고, 없으면 그 사용자의 연결을
      넣거나 통째로 바꾼다.
    - update_refresh_token: 그 사용자의 연결의 암호문만 바꾸고 권한은 그대로 둔다. 연결이 없으면
      아무것도 바꾸지 않는다.
    - delete_connection: 그 사용자의 연결만 지운다. 없어도 오류를 내지 않는다.
    - calls: ("lock_connection", user_id), ("upsert_connection", user_id, refresh_token_encrypted,
      scope), ("update_refresh_token", user_id, refresh_token_encrypted), ("delete_connection",
      user_id)의 모양이다.

    다른 사용자의 연결은 어느 기능에서도 바뀌지 않는다.
    """

    def __init__(
        self,
        connections: Mapping[UUID, SpotifyConnection] | None = None,
        *,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.connections: dict[UUID, SpotifyConnection] = (
            {} if connections is None else dict(connections)
        )
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls
        self.upsert_error: Exception | None = None

    async def lock_connection(self, user_id: UUID) -> SpotifyConnection | None:
        self.calls.append(("lock_connection", user_id))
        return self.connections.get(user_id)

    async def upsert_connection(
        self, user_id: UUID, *, refresh_token_encrypted: str, scope: str
    ) -> None:
        self.calls.append(("upsert_connection", user_id, refresh_token_encrypted, scope))
        if self.upsert_error is not None:
            raise self.upsert_error
        self.connections[user_id] = SpotifyConnection(
            refresh_token_encrypted=refresh_token_encrypted, scope=scope
        )

    async def update_refresh_token(self, user_id: UUID, refresh_token_encrypted: str) -> None:
        self.calls.append(("update_refresh_token", user_id, refresh_token_encrypted))
        current = self.connections.get(user_id)
        if current is not None:
            self.connections[user_id] = replace(
                current, refresh_token_encrypted=refresh_token_encrypted
            )

    async def delete_connection(self, user_id: UUID) -> None:
        self.calls.append(("delete_connection", user_id))
        self.connections.pop(user_id, None)


@dataclass(frozen=True)
class SpotifyFakes:
    """한 기록(calls)을 함께 쓰는 세 가짜."""

    provider: FakeSpotifyProvider
    cipher: FakeTokenCipher
    store: FakeSpotifyConnectionStore
    calls: list[tuple[object, ...]]


def spotify_fakes(connections: Mapping[UUID, SpotifyConnection] | None = None) -> SpotifyFakes:
    """testcase.md의 정상 상태인 세 가짜를 한 기록으로 묶어 돌려준다.

    저장소에는 connections를 담는다.
    """
    calls: list[tuple[object, ...]] = []
    return SpotifyFakes(
        provider=FakeSpotifyProvider(calls=calls),
        cipher=FakeTokenCipher(calls=calls),
        store=FakeSpotifyConnectionStore(connections, calls=calls),
        calls=calls,
    )
