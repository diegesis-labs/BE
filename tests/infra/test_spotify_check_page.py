"""`scripts/spotify_check.py`의 점검 화면과 재생할 곡의 테스트 (TC-6.9.2, E6 S6.9).

점검 화면(`check_page`)은 사람이 위에서 아래로 버튼을 누르는 HTML이다. 사람이 하는 일의 순서는
phases/6-position/MANUAL.md의 "Spotify 연결과 지정 곡 재생 (TC-6.9.4)"에 있고, 화면이 부르는 경로와
재생하는 방법의 기준은 docs/API.md 4.2절과 4.13절이다. 실제 계정이 필요한 것(동의 화면, 재생, 들리는
곡)은 사람이 MANUAL 점검으로 본다. 이 파일이 보는 것은 Spotify 없이 HTML만으로 볼 수 있는 부분이다.

- 화면이 부르는 경로와 재생 요청의 모양(API.md 4.13절의 "프론트엔드가 지정 곡을 재생하는 방법")
- 재생할 곡이 예시 책 묶음(`scripts/make_sample_bundles.py`의 `MENTIONED_TRACKS`)의 Spotify
  트랙 ID를 따른다는 것. 그 ID를 이 파일에 다시 적지 않는다(D-68).
- 콜백이 돌려보낸 `spotify` 쿼리의 값을 따로 보여 주는 것과, 돌아온 값에 따라 버튼이 사라지지
  않는 것
- 주소를 이스케이프하는 것과, 토큰과 쿠키를 화면, 저장소, 콘솔에 두지 않는 것
"""

import html
import re
from html.parser import HTMLParser

import pytest

from scripts import make_sample_bundles
from scripts.make_sample_bundles import Track
from scripts.spotify_check import (
    NO_RESULT,
    DesignatedTrack,
    check_page,
    designated_tracks,
)
from tests.support.streaming import ID1, ID2

SPOTIFY_TRACK_ID = re.compile(r"^[0-9A-Za-z]{22}$")
RESULTS = ("connected", "denied", "not_registered", "failed")
# 사람이 누르는 버튼. 순서는 MANUAL.md의 순서와 API.md 4.13절을 따른다.
BUTTON_IDS = ("login", "connect", "token", "device", "disconnect")


class Elements(HTMLParser):
    """HTML에서 `id`가 붙은 요소의 글자와 `button` 요소의 속성을 모은다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.texts: dict[str, str] = {}
        self.buttons: list[dict[str, str | None]] = []
        self._open: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "button":
            self.buttons.append(values)
        element_id = values.get("id")
        if element_id is not None:
            self.texts.setdefault(element_id, "")
        self._open.append((tag, element_id))

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index][0] == tag:
                del self._open[index:]
                return

    def handle_data(self, data: str) -> None:
        for _, element_id in self._open:
            if element_id is not None:
                self.texts[element_id] += data


def parse(page: str) -> Elements:
    parser = Elements()
    parser.feed(page)
    parser.close()
    return parser


def result_text(address: str) -> str:
    """`id`가 `spotify-result`인 요소의 글자."""
    return parse(check_page(address)).texts["spotify-result"]


def expected_tracks() -> tuple[DesignatedTrack, ...]:
    """예시 책 묶음에서 Spotify 트랙 ID가 있는 곡을 적힌 순서대로."""
    return tuple(
        DesignatedTrack(track.title, track.artist, track.spotify_track_id)
        for scene in make_sample_bundles.MENTIONED_TRACKS
        for track in scene
        if track.spotify_track_id is not None
    )


class TestDesignatedTracks:
    """재생할 곡은 예시 책 묶음에 넣은 Spotify 트랙 ID의 곡이다(D-68)."""

    def test_tracks_are_the_sample_bundle_tracks_with_an_id(self) -> None:
        tracks = designated_tracks()

        assert tracks == expected_tracks()
        assert [track.title for track in tracks] == ["Gymnopédies: No. 1", "Clair de lune"]
        assert [track.artist for track in tracks] == ["Erik Satie", "Claude Debussy"]
        assert "Arirang" not in [track.title for track in tracks]
        for track in tracks:
            assert SPOTIFY_TRACK_ID.match(track.spotify_track_id), track
        assert len({track.spotify_track_id for track in tracks}) == 2

    def test_tracks_follow_the_sample_bundle(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # 예시 책 묶음의 값을 바꾸면 재생할 곡과 화면이 따라 바뀐다. 옛 값을 적어 둔 곳이 없다.
        before = designated_tracks()
        monkeypatch.setattr(
            make_sample_bundles,
            "MENTIONED_TRACKS",
            (
                (Track(title="Song A", artist="Artist A", spotify_track_id=ID1),),
                (
                    Track(title="Song B", artist=None),
                    Track(title="Song C", artist=None, spotify_track_id=ID2),
                ),
            ),
        )

        tracks = designated_tracks()
        page = check_page("/")

        assert tracks == (
            DesignatedTrack("Song A", "Artist A", ID1),
            DesignatedTrack("Song C", None, ID2),
        )
        assert ID1 in page
        assert ID2 in page
        assert "Song A" in page
        assert "Song C" in page
        assert "Song B" not in page
        for track in before:
            assert track.spotify_track_id not in page
            assert track.title not in page


class TestPage:
    """점검 화면이 부르는 경로와 재생하는 방법은 API.md 4.2절과 4.13절 그대로다."""

    def test_page_calls_the_documented_paths_and_plays_with_the_sdk(self) -> None:
        page = check_page("/")

        for needle in (
            "/api/auth/google/login",
            "/api/spotify/connect",
            "/api/spotify/token",
            "/api/spotify/connection",
            "https://sdk.scdn.co/spotify-player.js",
            "https://api.spotify.com/v1/me/player/play",
            "spotify:track:",
            "position_ms",
        ):
            assert needle in page, needle

    def test_play_request_carries_device_token_uri_and_start(self) -> None:
        page = check_page("/")

        # 재생 요청: PUT .../v1/me/player/play?device_id={device_id}, Bearer 토큰, 처음부터.
        assert "https://api.spotify.com/v1/me/player/play?device_id=" in page
        assert "'PUT'" in page
        assert "Bearer " in page
        assert "uris: [`spotify:track:${" in page
        assert "position_ms: 0" in page
        # 재생 기기는 SDK의 Spotify.Player이고, 토큰은 getOAuthToken 콜백으로 넘긴다.
        assert "new Spotify.Player(" in page
        assert "getOAuthToken" in page
        assert "'ready'" in page
        assert "device_id" in page
        for event in ("not_ready", "account_error", "player_state_changed"):
            assert f"'{event}'" in page, event

    def test_api_requests_are_relative_with_cookies(self) -> None:
        page = check_page("/")

        assert "credentials: 'include'" in page
        assert "window.location.href" in page
        assert "authorization_url" in page
        assert "http://" not in page.replace("http://www.w3.org", "")

    def test_each_designated_track_has_its_id_and_title(self) -> None:
        page = check_page("/")

        tracks = expected_tracks()
        assert tracks
        for track in tracks:
            assert track.spotify_track_id in page
            assert html.escape(track.title) in page
            if track.artist is not None:
                assert html.escape(track.artist) in page
        assert "Arirang" not in page

    def test_page_reads_the_error_code(self) -> None:
        page = check_page("/")

        # 응답의 본문을 JSON으로 읽고, 그 본문의 code를 상태 코드 옆에 둔다(API.md 2.3절).
        assert "body = await response.json();" in page
        [line] = [line for line in page.splitlines() if "body.code" in line]
        assert "!response.ok" in line
        assert "${body.code}" in line
        [shown] = [
            line for line in page.splitlines() if "log(`${method} ${path} → ${response" in line
        ]
        assert shown.strip() == "log(`${method} ${path} → ${response.status}${code}`);"

    @pytest.mark.parametrize("result", RESULTS)
    def test_spotify_query_is_shown_in_its_own_element(self, result: str) -> None:
        assert result_text(f"/?spotify={result}") == result

    def test_no_spotify_query_shows_none(self) -> None:
        text = result_text("/")

        assert text == NO_RESULT
        for result in RESULTS:
            assert result not in text

    def test_unknown_spotify_value_is_shown_escaped(self) -> None:
        page = check_page("/?spotify=bogus<b>x")

        assert result_text("/?spotify=bogus<b>x") == "bogus<b>x"
        assert "<b>x" not in page

    def test_address_is_shown_and_escaped(self) -> None:
        page = check_page("/?spotify=denied&q=<i>")

        assert parse(page).texts["address"] == "/?spotify=denied&q=<i>"
        assert "<i>" not in page

    def test_query_text_is_not_read_as_tags(self) -> None:
        page = check_page('/?spotify="><script>alert(1)</script>')

        assert "<script>alert(1)</script>" not in page
        assert result_text('/?spotify="><script>alert(1)</script>') == (
            '"><script>alert(1)</script>'
        )

    def test_buttons_are_always_there_and_never_disabled(self) -> None:
        pages = {
            address: parse(check_page(address)).buttons
            for address in ("/", *(f"/?spotify={result}" for result in RESULTS))
        }

        ids = [button.get("id") for button in pages["/"]]
        for button_id in BUTTON_IDS:
            assert button_id in ids, button_id
        # 돌아온 값에 따라 버튼이 사라지거나 바뀌지 않는다.
        for address, buttons in pages.items():
            assert buttons == pages["/"], address
        # 어느 버튼도 막아 두지 않으며, 스크립트도 버튼을 막지 않는다.
        for button in pages["/"]:
            assert "disabled" not in button
        assert "disabled" not in check_page("/?spotify=denied")

    def test_each_designated_track_has_a_play_button(self) -> None:
        buttons = parse(check_page("/")).buttons

        play_ids = [
            button.get("data-track-id") for button in buttons if button.get("data-track-id")
        ]
        assert play_ids == [track.spotify_track_id for track in expected_tracks()]

    @pytest.mark.parametrize(
        "forbidden",
        [
            "localStorage",
            "sessionStorage",
            "console.",
            "document.cookie",
            "iframe",
            "open.spotify.com/embed",
        ],
    )
    def test_page_keeps_tokens_out_of_storage_console_and_embeds(self, forbidden: str) -> None:
        for address in ("/", "/?spotify=connected"):
            assert forbidden not in check_page(address)

    def test_page_never_writes_the_token_or_the_consent_url_as_text(self) -> None:
        # 화면에 글자를 쓰는 자리(textContent, log)에 access token과 동의 화면의 주소가 없다. 그
        # 둘은 스크립트의 변수와 화면을 옮기는 자리(window.location.href)에만 쓰인다.
        page = check_page("/")
        lines = page.splitlines()

        assert "innerHTML" not in page
        assert "outerHTML" not in page
        assert "document.write" not in page
        writing = [line for line in lines if "textContent" in line or "log(" in line]
        assert writing
        for line in writing:
            for name in ("accessToken", "access_token", "authorization_url", "${token}", "body)"):
                assert name not in line, line
        consent = [line.strip() for line in lines if "authorization_url" in line]
        assert consent == [
            "if (result && result.ok && body && typeof body.authorization_url === 'string') {",
            "window.location.href = body.authorization_url;",
        ]

    def test_page_shows_browser_time_next_to_the_expiry(self) -> None:
        elements = parse(check_page("/")).texts

        for element_id in ("expires-at", "browser-now", "device-status", "player-state"):
            assert element_id in elements, element_id
        assert "toISOString()" in check_page("/")
