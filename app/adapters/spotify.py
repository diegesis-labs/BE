"""SpotifyProvider 포트의 Spotify 구현과, 설정에서 Spotify 연결의 두 포트를 만드는 곳.

RED: 시그니처만 있다. 구현은 다음 커밋이 채운다.
"""

from collections.abc import Sequence

import httpx

from app.core.config import Settings
from app.core.ports import SpotifyAccessToken, SpotifyProvider, SpotifyTokens, TokenCipher

AUTHORIZATION_ENDPOINT = "https://accounts.spotify.com/authorize"
TOKEN_ENDPOINT = "https://accounts.spotify.com/api/token"
PROFILE_ENDPOINT = "https://api.spotify.com/v1/me"
CALLBACK_PATH = "/api/spotify/callback"
SCOPE = "streaming user-read-email user-read-private user-modify-playback-state"
REQUEST_TIMEOUT_SECONDS = 10.0


class SpotifyWebProvider:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        raise NotImplementedError

    def ensure_configured(self) -> None:
        raise NotImplementedError

    def authorization_url(self, *, state: str) -> str:
        raise NotImplementedError

    async def exchange_code(self, code: str) -> SpotifyTokens:
        raise NotImplementedError

    async def is_registered(self, access_token: str) -> bool:
        raise NotImplementedError

    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken:
        raise NotImplementedError


class UnconfiguredSpotifyProvider:
    def __init__(self, problems: Sequence[str]) -> None:
        raise NotImplementedError

    def ensure_configured(self) -> None:
        raise NotImplementedError

    def authorization_url(self, *, state: str) -> str:
        raise NotImplementedError

    async def exchange_code(self, code: str) -> SpotifyTokens:
        raise NotImplementedError

    async def is_registered(self, access_token: str) -> bool:
        raise NotImplementedError

    async def refresh_access_token(self, refresh_token: str) -> SpotifyAccessToken:
        raise NotImplementedError


class UnconfiguredTokenCipher:
    def __init__(self, problems: Sequence[str]) -> None:
        raise NotImplementedError

    def encrypt(self, plaintext: str) -> str:
        raise NotImplementedError

    def decrypt(self, ciphertext: str) -> str:
        raise NotImplementedError


def spotify_setting_problems(settings: Settings) -> tuple[str, ...]:
    raise NotImplementedError


def spotify_provider_from_settings(settings: Settings) -> SpotifyProvider:
    raise NotImplementedError


def token_cipher_from_settings(settings: Settings) -> TokenCipher:
    raise NotImplementedError
