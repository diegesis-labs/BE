"""Spotify 연결의 시작, 콜백의 판단, 재생용 토큰의 발급, 연결 끊기의 규칙(E6 S6.8 T6.8.2).

콜백과 토큰 발급의 순서는 docs/API.md 4.13절의 동작 순서이며, 순서가 곧 규칙이다.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from app.core.errors import ErrorKind
from app.core.ports import SpotifyConnectionStore, SpotifyProvider, TokenCipher

SPOTIFY_STATE_COOKIE = "diegesis_spotify_state"
SPOTIFY_STATE_COOKIE_PATH = "/api/spotify"
SPOTIFY_STATE_MAX_AGE_SECONDS = 600
SPOTIFY_NOT_CONNECTED = ErrorKind(
    404,
    "SPOTIFY_NOT_CONNECTED",
    "Spotify가 연결되어 있지 않습니다.",
    when="Spotify를 연결하지 않은 사용자가 Spotify의 토큰을 요청했을 때",
)


@dataclass(frozen=True)
class ConnectStart:
    authorization_url: str = field(repr=False)
    state_cookie: str = field(repr=False)  # "{state}.{user_id}"


CallbackOutcome = Literal["connected", "denied", "not_registered", "failed"]


@dataclass(frozen=True)
class IssuedToken:
    access_token: str = field(repr=False)
    expires_at: datetime  # 시간대가 UTC인 시각


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SpotifyService:
    def __init__(
        self,
        *,
        provider: SpotifyProvider,
        cipher: TokenCipher,
        store: SpotifyConnectionStore,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._provider = provider
        self._cipher = cipher
        self._store = store
        self._now = now

    def start_connect(self, user_id: UUID) -> ConnectStart:
        raise NotImplementedError

    async def finish_connect(
        self,
        *,
        user_id: UUID,
        code: str | None,
        state: str | None,
        error: str | None,
        state_cookie: str | None,
    ) -> CallbackOutcome:
        raise NotImplementedError

    async def issue_token(self, user_id: UUID) -> IssuedToken | None:
        raise NotImplementedError

    async def disconnect(self, user_id: UUID) -> None:
        raise NotImplementedError
