"""Spotify 연결 점검 스크립트 (RED 단계의 자리표시. 몸통은 다음 커밋에서 쓴다)."""

import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.login_check import (
    DOTENV_PATH,
    CheckSettings,
    Exchange,
    FrontendStandIn,
    port_in_use,
)

__all__ = ["DOTENV_PATH", "port_in_use"]

SPOTIFY_FRONTEND_URL = "http://127.0.0.1:5173"
CONNECT_PATH = "/api/spotify/connect"
TOKEN_PATH = "/api/spotify/token"
CONNECTION_PATH = "/api/spotify/connection"
SDK_URL = "https://sdk.scdn.co/spotify-player.js"
PLAY_URL = "https://api.spotify.com/v1/me/player/play"
RESULT_QUERY = "spotify"
RESULT_ELEMENT_ID = "spotify-result"
NO_RESULT = "없음"


@dataclass(frozen=True)
class DesignatedTrack:
    title: str
    artist: str | None
    spotify_track_id: str


def designated_tracks() -> tuple[DesignatedTrack, ...]:
    raise NotImplementedError


def spotify_check_settings(environ: Mapping[str, str], dotenv: Mapping[str, str]) -> CheckSettings:
    raise NotImplementedError


def check_page(address: str) -> str:
    raise NotImplementedError


def exchange_line(exchange: Exchange) -> str:
    raise NotImplementedError


def make_stand_in(
    settings: CheckSettings,
    *,
    listen_port: int | None = None,
    report: Callable[[str], None] = print,
) -> FrontendStandIn:
    raise NotImplementedError


def wait_for_interrupt() -> None:
    raise NotImplementedError


def main(argv: Sequence[str] | None = None) -> int:
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
