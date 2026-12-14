"""Spotify 연결의 네 경로(app/spotify/router.py)의 단위 테스트.

docs/backlog/epic-6/testcase.md의 TC-6.8.2 ~ TC-6.8.11, TC-6.8.15 ~ TC-6.8.20을 확인한다. 계약은
docs/API.md 2.2절 ~ 2.4절과 4.13절이고, 결정은 ADR-027, ADR-052, ADR-057, ADR-073, ADR-075에 있다.
실제 데이터베이스, 실제 Fernet 어댑터, 실제 Spotify 어댑터로 이은 동작(TC-6.8.12 ~ TC-6.8.14,
TC-6.8.21)은 tests/spotify/test_router_integration.py가 본다.

- 앱은 create_app()으로 만든다. 관문이 로그인 상태를 찾는 곳(get_login_lookup)에 FakeAuthStore를,
  get_spotify_provider, get_token_cipher, get_spotify_repository에 tests/support/spotify.py의 가짜
  셋을 app.dependency_overrides로 끼운다. 그래서 데이터베이스와 네트워크에 닿지 않는다. 가짜 셋은
  한 기록(fakes.calls)을 함께 쓰므로, 가짜를 넘나드는 호출의 순서를 목록 하나로 견준다.
- 설정은 testcase.md의 "정상 상태"다. app_env 위에서 FRONTEND_URL을 http://127.0.0.1:5173으로 두고
  Spotify의 세 값을 채운다. 암호화 키는 테스트가 그때 만든다.
- 네 경로는 관문을 지난 뒤 provider.ensure_configured()로 설정을 확인한다. 이 확인은 Spotify에
  요청하지 않는 기능이다. 그래서 관문을 지난 요청의 기록은 언제나 ("ensure_configured",)로 시작하고,
  testcase.md의 "가짜 SpotifyProvider가 불리지 않는다"는 그 뒤에 provider의 다른 기능이 없다는
  뜻으로 견준다. 관문에서 거절된 요청의 기록은 비어 있다.
- 쿠키는 Cookie 헤더로 직접 붙이고, Set-Cookie는 헤더를 직접 읽는다(TestClient의 쿠키 저장소로 보지
  않는다). 리디렉션은 따라가지 않는다. 상태를 바꾸는 요청에는 Origin을 붙이고, 콜백(GET)에는 붙이지
  않는다.
- "맞는 쿠키"는 연결을 시작하는 경로가 준 diegesis_spotify_state의 값이고, "맞는 state"는 그
  앞부분이다. 콜백의 케이스는 표(DENIED_CASES, FAILED_CASES, PROVIDER_FAILURES)로 두고, 케이스마다의
  테스트와 모든 Location을 모으는 테스트(TC-6.8.8)가 같은 표를 쓴다.
"""

import ast
import logging
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.books.repository import get_books_repository
from app.books.router import get_book_read_service
from app.books.service import BookReadService
from app.core import security
from app.core.gate import get_login_lookup
from app.core.ports import SpotifyAccessToken, SpotifyConnection, SpotifyError
from app.core.spotify import get_spotify_provider, get_token_cipher
from app.core.storage import get_object_storage
from app.main import create_app
from app.music.repository import get_music_repository
from app.playback.repository import get_playback_repository
from app.recommendation.repository import get_recommendation_repository
from app.spotify import router as spotify_router
from app.spotify.repository import get_spotify_repository
from app.spotify.router import get_spotify_service
from app.spotify.service import SpotifyService
from tests.adapters.test_spotify import refuse_network, spotify_env_values, use_env
from tests.auth.test_router import set_cookies
from tests.books.test_router import assert_error, outline_of
from tests.core.test_streaming import forbidden_imports, is_within, ruled_modules
from tests.support.auth_fakes import FakeAuthStore
from tests.support.books import FakeBookReader
from tests.support.imports import imported_modules
from tests.support.music import FakeObjectStorage
from tests.support.openapi import (
    conforms_to_documented_error,
    documented_errors,
    mismatches,
    operation,
    resolve,
    response_schema,
)
from tests.support.playback import FakeReactionStateReader
from tests.support.reading_progress import FakeReadingProgressStore, book_with_chapters
from tests.support.recommendation import BOOK_A, M4, normal_fakes
from tests.support.settings import (
    TEST_SPOTIFY_CLIENT_ID,
    TEST_SPOTIFY_CLIENT_SECRET,
    TEST_SPOTIFY_FRONTEND_URL,
)
from tests.support.spotify import (
    SPOTIFY_ACCESS_TOKEN,
    SPOTIFY_CODE,
    SPOTIFY_EXPIRES_IN_SECONDS,
    SPOTIFY_GRANTED_SCOPE,
    SPOTIFY_REFRESH_TOKEN,
    SPOTIFY_REFRESHED_ACCESS_TOKEN,
    SpotifyFakes,
    fake_spotify_authorization_url,
    spotify_fakes,
)
from tests.support.streaming import ID1, ID2
from tests.test_main_routes import PUBLIC_ROUTES

pytestmark = pytest.mark.usefixtures("spotify_env")

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "app"
SPOTIFY_DIR = APP_DIR / "spotify"
ROUTER_PATH = SPOTIFY_DIR / "router.py"

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

# 네 경로. 문서에 실린 모양과 부르는 주소가 같다.
CONNECT_PATH = "/api/spotify/connect"
CALLBACK_PATH = "/api/spotify/callback"
TOKEN_PATH = "/api/spotify/token"
CONNECTION_PATH = "/api/spotify/connection"
# GET이 아닌 세 경로(출처 확인을 거친다).
STATE_CHANGING_ROUTES = (
    ("POST", CONNECT_PATH),
    ("POST", TOKEN_PATH),
    ("DELETE", CONNECTION_PATH),
)

FRONTEND_URL = TEST_SPOTIFY_FRONTEND_URL  # http://127.0.0.1:5173
HTTPS_FRONTEND_URL = "https://app.example"
EVIL_ORIGIN = "https://evil.example"

# 연결을 시작한 브라우저와 사용자를 콜백에서 확인하는 쿠키(API.md 4.13절). 구현의 상수를 가져오지
# 않고 계약의 글자를 그대로 적는다.
STATE_COOKIE = "diegesis_spotify_state"
STATE_COOKIE_PATH = "/api/spotify"
# 콜백의 302가 쿠키를 지우는 헤더. API.md 4.13절의 예시와 글자까지 같다.
DELETED_STATE_COOKIE = "diegesis_spotify_state=; Max-Age=0; Path=/api/spotify"
# secrets.token_urlsafe(32)의 꼴. 43자의 base64url 문자열이다.
STATE_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
OUTCOMES = ("connected", "denied", "not_registered", "failed")

READER_EMAIL = "reader@example.com"
OTHER_EMAIL = "other@example.com"
# 로그인한 뒤에 허용 목록에서 빠진 사람.
LEFT_EMAIL = "left@example.com"
# 쿠키 값은 서로 다르고 다른 문자열과 겹치지 않게 둔다.
READER_TOKEN = "spotifyRouterReaderToken4d2c"
OTHER_TOKEN = "spotifyRouterOtherToken8b1e"
LEFT_TOKEN = "spotifyRouterLeftToken6f3a"

# 가짜 TokenCipher가 refresh-1을 암호화한 값.
ENCRYPTED_REFRESH_TOKEN = f"enc({SPOTIFY_REFRESH_TOKEN})"
# testcase.md의 (enc(old), scope-old).
OLD_CONNECTION = SpotifyConnection(refresh_token_encrypted="enc(old)", scope="scope-old")
# 맞는 콜백이 저장하는 연결이자, 토큰의 케이스에서 reader가 가진 연결.
READER_CONNECTION = SpotifyConnection(
    refresh_token_encrypted=ENCRYPTED_REFRESH_TOKEN, scope=SPOTIFY_GRANTED_SCOPE
)
OTHER_CONNECTION = SpotifyConnection(
    refresh_token_encrypted="enc(other-refresh)", scope="streaming"
)

# 가짜들이 받는 호출.
ENSURE = ("ensure_configured",)
EXCHANGE = ("exchange_code", SPOTIFY_CODE)
REGISTRATION = ("is_registered", SPOTIFY_ACCESS_TOKEN)
ENCRYPT = ("encrypt", SPOTIFY_REFRESH_TOKEN)
DECRYPT = ("decrypt", ENCRYPTED_REFRESH_TOKEN)
REFRESH = ("refresh_access_token", SPOTIFY_REFRESH_TOKEN)

# 토큰의 케이스에서 고정하는 지금 시각. 1,800초 뒤는 08:28:07.654321이며, 응답은 초보다 작은 값을
# 버리고 Z로 끝난다(ADR-055).
RECEIVED_AT = datetime(2026, 12, 8, 7, 58, 7, 654321, tzinfo=UTC)
UTC_SECONDS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

INTERNAL_ERROR_BODY = {
    "code": "INTERNAL_ERROR",
    "message": "서버에서 예상하지 못한 문제가 생겼습니다.",
}
NOT_CONNECTED_BODY = {
    "code": "SPOTIFY_NOT_CONNECTED",
    "message": "Spotify가 연결되어 있지 않습니다.",
}
BAD_GATEWAY_BODY = {
    "code": "BAD_GATEWAY",
    "message": "바깥 서비스와 통신하지 못했습니다. 잠시 뒤에 다시 시도해 주세요.",
}

# 가짜가 던지는 일반 실패와 저장의 실패의 문구. 응답의 본문과 Location에 실리지 않아야 한다.
SPOTIFY_FAILURE_TEXT = "spotify-failure-text-7c1d"
STORE_FAILURE_TEXT = "store-failure-text-2e9b"

# 경로만 쓰는 이름. 오류 SPOTIFY_NOT_CONNECTED를 내는 곳도, state 쿠키를 심고 지우는 곳도 경로다.
ROUTER_OWNED_NAMES = (
    "SPOTIFY_NOT_CONNECTED",
    "SPOTIFY_STATE_COOKIE",
    "SPOTIFY_STATE_COOKIE_PATH",
    "SPOTIFY_STATE_MAX_AGE_SECONDS",
)

# 경로 파일이 import해도 되는 app/의 모듈(ARCHITECTURE.md 8절, ADR-033, ADR-075).
ALLOWED_ROUTER_MODULES = (
    "app.core",
    "app.spotify.repository",
    "app.spotify.schemas",
    "app.spotify.service",
)
# app/spotify/의 파일이 import하면 안 되는 패키지(TC-6.8.20).
SPOTIFY_FORBIDDEN_IMPORTS = ("app.recommendation", "app.books", "app.music")


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def spotify_env(app_env: None, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """testcase.md의 "정상 상태"의 설정. 세 값이 채워져 있고 FRONTEND_URL은 127.0.0.1이다."""
    values = spotify_env_values()
    use_env(monkeypatch, values)
    return values


@dataclass(frozen=True)
class People:
    """로그인한 사람들의 저장소와 두 사람의 ID."""

    store: FakeAuthStore
    reader: UUID  # READER_TOKEN의 사람
    other: UUID  # OTHER_TOKEN의 사람


@pytest.fixture
def people() -> People:
    """허용 목록에 user로 있는 reader와 other, 로그인한 뒤에 허용 목록에서 빠진 사람."""
    store = FakeAuthStore()
    expires_at = datetime.now(UTC) + timedelta(days=1)
    ids: dict[str, UUID] = {}
    for email, allowed, token in (
        (READER_EMAIL, True, READER_TOKEN),
        (OTHER_EMAIL, True, OTHER_TOKEN),
        (LEFT_EMAIL, False, LEFT_TOKEN),
    ):
        # 허용 목록에 먼저 넣는다. 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태는 거절된다.
        if allowed:
            store.allow(email, "user")
        user = store.put_user(email, google_sub=f"sub-{email}")
        store.put_login_session(security.hash_token(token), user.id, expires_at)
        ids[email] = user.id
    return People(store=store, reader=ids[READER_EMAIL], other=ids[OTHER_EMAIL])


def make_app(people: People, fakes: SpotifyFakes) -> FastAPI:
    """관문의 저장소와 Spotify 연결의 세 포트를 가짜로 끼운 앱."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_spotify_provider] = lambda: fakes.provider
    app.dependency_overrides[get_token_cipher] = lambda: fakes.cipher
    app.dependency_overrides[get_spotify_repository] = lambda: fakes.store
    return app


@pytest.fixture
def fakes() -> SpotifyFakes:
    """연결이 하나도 없는 세 가짜. 테스트가 fakes.store.connections에 연결을 넣어 두기도 한다."""
    return spotify_fakes()


@pytest.fixture
def client(people: People, fakes: SpotifyFakes) -> Iterator[TestClient]:
    with TestClient(make_app(people, fakes), follow_redirects=False) as test_client:
        yield test_client


def send(
    client: TestClient,
    method: str,
    url: str,
    *,
    token: str | None = READER_TOKEN,
    origin: str | None = FRONTEND_URL,
    state_cookie: str | None = None,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    """요청 하나를 보낸다. token, origin, state_cookie가 None이면 그 쿠키나 헤더를 빼고 보낸다."""
    client.cookies.clear()
    cookies: list[str] = []
    if state_cookie is not None:
        cookies.append(f"{STATE_COOKIE}={state_cookie}")
    if token is not None:
        cookies.append(f"{SESSION_COOKIE}={token}")
    sent: dict[str, str] = dict(headers or {})
    if cookies:
        sent["Cookie"] = "; ".join(cookies)
    if origin is not None:
        sent["Origin"] = origin
    return client.request(method, url, params=dict(params or {}), headers=sent)


@dataclass(frozen=True)
class Started:
    """연결을 시작한 결과. state는 쿠키의 앞부분이다."""

    state: str
    cookie: str  # diegesis_spotify_state의 값 "{state}.{user_id}"


def start(client: TestClient, *, token: str = READER_TOKEN, origin: str = FRONTEND_URL) -> Started:
    """연결을 시작하고, 받은 diegesis_spotify_state의 값과 그 앞부분을 돌려준다."""
    response = send(client, "POST", CONNECT_PATH, token=token, origin=origin)
    assert response.status_code == 200, response.text
    [cookie] = set_cookies(response, STATE_COOKIE)
    state, separator, _ = cookie.value.partition(".")
    assert separator, cookie.value
    return Started(state=state, cookie=cookie.value)


def callback(
    client: TestClient,
    query: Mapping[str, str],
    *,
    state_cookie: str | None,
    token: str | None = READER_TOKEN,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    """콜백을 부른다. Spotify가 돌려보내는 화면 이동이므로 Origin을 붙이지 않는다."""
    return send(
        client,
        "GET",
        CALLBACK_PATH,
        token=token,
        origin=None,
        state_cookie=state_cookie,
        params=query,
        headers=headers,
    )


def assert_callback(
    response: httpx.Response, outcome: str, *, frontend_url: str = FRONTEND_URL
) -> None:
    """302이고 Location이 {FRONTEND_URL}/?spotify={outcome}이며, 쿠키를 지우는 Set-Cookie 하나다."""
    assert response.status_code == 302, response.text
    assert response.headers["location"] == f"{frontend_url}/?spotify={outcome}"
    assert response.headers.get_list("set-cookie") == [DELETED_STATE_COOKIE]


def one_letter_off(value: str) -> str:
    """value의 마지막 글자 하나만 다른 값."""
    return value[:-1] + ("B" if value[-1] == "A" else "A")


# 콜백의 쿼리와 diegesis_spotify_state의 값을 연결을 시작한 결과와 사람들로 만든다.
CallbackCase = Callable[[Started, People], tuple[dict[str, str], str | None]]


def matching(started: Started, people: People) -> tuple[dict[str, str], str | None]:
    """맞는 쿠키, 맞는 state, code=code-1."""
    return {"code": SPOTIFY_CODE, "state": started.state}, started.cookie


@dataclass(frozen=True)
class CallbackRun:
    """콜백 하나를 부른 결과와, 그 콜백에서 로그에 남으면 안 되는 값."""

    response: httpx.Response
    fakes: SpotifyFakes
    # 연결을 시작할 때 받은 state와 diegesis_spotify_state의 값, 그리고 콜백에 실제로 보낸 쿼리의
    # state와 쿠키의 값이다. 케이스에 따라 보낸 값이 받은 값과 다르므로 넷을 모두 담는다. 빈 값은
    # 어디에나 들어 있으므로 뺀다.
    states: tuple[str, ...]


def traced_callback(
    people: People,
    case: CallbackCase,
    *,
    connections: Mapping[UUID, SpotifyConnection] | None = None,
    arrange: Callable[[SpotifyFakes], None] | None = None,
    caller: str = READER_TOKEN,
    raise_server_exceptions: bool = True,
) -> CallbackRun:
    """새 가짜와 앱에서 caller로 연결을 시작한 뒤 case의 콜백을 부른다.

    연결을 시작할 때의 호출은 지우므로, 돌려주는 가짜의 기록은 콜백의 것뿐이다. arrange는 연결을
    시작한 뒤, 콜백 전에 가짜를 바꾼다.

    states는 TC-6.8.19가 로그에서 찾는 값이다. 콜백 경로가 받은 state와 쿠키를 로그에 남겼는지는 그
    콜백에 쓴 값으로만 볼 수 있다. 다른 클라이언트에서 시작한 연결의 값으로는 볼 수 없다(1차 리뷰
    TST-3).
    """
    fakes = spotify_fakes(connections)
    app = make_app(people, fakes)
    with TestClient(
        app, follow_redirects=False, raise_server_exceptions=raise_server_exceptions
    ) as client:
        started = start(client, token=caller)
        fakes.calls.clear()
        if arrange is not None:
            arrange(fakes)
        query, state_cookie = case(started, people)
        response = callback(client, query, state_cookie=state_cookie, token=caller)
    # 전제: 연결을 시작할 때 받은 두 값은 비어 있지 않다. 비어 있으면 로그에서 찾을 값이 없다.
    assert started.state and started.cookie
    sent = (started.state, started.cookie, query.get("state", ""), state_cookie or "")
    # 같은 값은 한 번만 담는다(맞는 콜백은 받은 값을 그대로 보낸다).
    states = tuple(dict.fromkeys(value for value in sent if value))
    return CallbackRun(response=response, fakes=fakes, states=states)


def run_callback(
    people: People,
    case: CallbackCase,
    *,
    connections: Mapping[UUID, SpotifyConnection] | None = None,
    arrange: Callable[[SpotifyFakes], None] | None = None,
    caller: str = READER_TOKEN,
    raise_server_exceptions: bool = True,
) -> tuple[httpx.Response, SpotifyFakes]:
    """traced_callback의 응답과 가짜만 돌려준다. 로그를 보지 않는 테스트가 쓴다."""
    run = traced_callback(
        people,
        case,
        connections=connections,
        arrange=arrange,
        caller=caller,
        raise_server_exceptions=raise_server_exceptions,
    )
    return run.response, run.fakes


@dataclass(frozen=True)
class DeniedCase:
    id: str
    make: CallbackCase


# TC-6.8.4. error=access_denied는 다른 것을 보기 전에 denied다.
DENIED_CASES = (
    DeniedCase(
        "matching-cookie-and-state",
        lambda s, p: ({"error": "access_denied", "state": s.state}, s.cookie),
    ),
    DeniedCase("no-cookie", lambda s, p: ({"error": "access_denied", "state": s.state}, None)),
    DeniedCase(
        "other-state",
        lambda s, p: ({"error": "access_denied", "state": one_letter_off(s.state)}, s.cookie),
    ),
)


@dataclass(frozen=True)
class FailedCase:
    id: str
    make: CallbackCase
    cause: str  # 그 실패의 로그에 있어야 하는 실패의 종류


# TC-6.8.5. code=code-1인 콜백의 조건을 하나씩 바꾼 것과, code가 없는 맞는 콜백.
FAILED_CASES = (
    FailedCase(
        "error-server_error",
        lambda s, p: (
            {"error": "server_error", "code": SPOTIFY_CODE, "state": s.state},
            s.cookie,
        ),
        "error 쿼리",
    ),
    FailedCase("no-cookie", lambda s, p: ({"code": SPOTIFY_CODE, "state": s.state}, None), "쿠키"),
    FailedCase(
        "cookie-of-one-part",
        lambda s, p: ({"code": SPOTIFY_CODE, "state": s.state}, s.state),
        "두 부분",
    ),
    FailedCase(
        "cookie-of-three-parts",
        lambda s, p: ({"code": SPOTIFY_CODE, "state": s.state}, f"{s.cookie}.extra"),
        "두 부분",
    ),
    FailedCase("query-state-missing", lambda s, p: ({"code": SPOTIFY_CODE}, s.cookie), "state가"),
    FailedCase(
        "query-state-empty",
        lambda s, p: ({"code": SPOTIFY_CODE, "state": ""}, s.cookie),
        "state가",
    ),
    FailedCase(
        "both-states-empty",
        lambda s, p: ({"code": SPOTIFY_CODE, "state": ""}, f".{p.reader}"),
        "state가",
    ),
    FailedCase(
        "state-one-letter-off",
        lambda s, p: ({"code": SPOTIFY_CODE, "state": one_letter_off(s.state)}, s.cookie),
        "state가",
    ),
    FailedCase(
        "cookie-of-the-other-user",
        lambda s, p: ({"code": SPOTIFY_CODE, "state": s.state}, f"{s.state}.{p.other}"),
        "사용자",
    ),
    FailedCase("no-code", lambda s, p: ({"state": s.state}, s.cookie), "code가"),
)


def exchange_fails(fakes: SpotifyFakes) -> None:
    fakes.provider.exchange_error = SpotifyError(SPOTIFY_FAILURE_TEXT)


def registration_fails(fakes: SpotifyFakes) -> None:
    fakes.provider.registration_error = SpotifyError(SPOTIFY_FAILURE_TEXT)


def not_registered(fakes: SpotifyFakes) -> None:
    fakes.provider.registered = False


@dataclass(frozen=True)
class ProviderFailure:
    id: str
    arrange: Callable[[SpotifyFakes], None]
    calls: Sequence[tuple[object, ...]]  # 콜백에서 가짜들이 받는 호출
    cause: str


# TC-6.8.6. Spotify가 일반 실패 예외를 던지는 두 단계.
PROVIDER_FAILURES = (
    ProviderFailure("exchange", exchange_fails, (ENSURE, EXCHANGE), "토큰으로 바꾸지 못함"),
    ProviderFailure(
        "registration",
        registration_fails,
        (ENSURE, EXCHANGE, REGISTRATION),
        "등록된 계정인지 확인하지 못함",
    ),
)


def capture_logs(caplog: pytest.LogCaptureFixture) -> None:
    """모든 로거를 DEBUG부터 모은다. 테스트의 클라이언트(httpx)가 남기는 요청 주소는 뺀다.

    httpx를 먼저 올리고 전체를 나중에 DEBUG로 둔다. 순서가 바뀌면 caplog의 처리기가 WARNING이 되어
    서버의 INFO 기록이 버려진다(tests/auth/test_router.py의 capture_server_logs).
    """
    caplog.set_level(logging.WARNING, logger="httpx")
    caplog.set_level(logging.DEBUG)
    assert caplog.handler.level == logging.DEBUG


def log_texts(caplog: pytest.LogCaptureFixture) -> list[str]:
    """서식을 거친 기록과 예외의 추적까지 모은 글."""
    return [caplog.text, *(record.getMessage() for record in caplog.records)]


def assert_absent(texts: Sequence[str], *secrets: str) -> None:
    for secret in secrets:
        assert secret, "빈 문자열은 어디에나 들어 있다"
        for text in texts:
            assert secret not in text, secret


# testcase.md의 TC-6.8.19가 로그와 오류 응답의 본문에서 찾는 값.
SECRETS = (
    SPOTIFY_CODE,
    SPOTIFY_ACCESS_TOKEN,
    SPOTIFY_REFRESHED_ACCESS_TOKEN,
    SPOTIFY_REFRESH_TOKEN,
    ENCRYPTED_REFRESH_TOKEN,
)


# --- 상수와 오류의 자리 --------------------------------------------------------------------


def module_level_names(path: Path) -> set[str]:
    """파일이 모듈 수준에서 값을 매겨 정의한 이름. import로 들여온 이름은 세지 않는다."""
    names: set[str] = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def test_state_cookie_constants_are_the_contract_values() -> None:
    # 경로가 쿠키를 심고 지울 때 쓰는 값이다(docs/API.md 4.13절).
    assert spotify_router.SPOTIFY_STATE_COOKIE == "diegesis_spotify_state"
    assert spotify_router.SPOTIFY_STATE_COOKIE_PATH == "/api/spotify"
    assert spotify_router.SPOTIFY_STATE_MAX_AGE_SECONDS == 600


def test_spotify_not_connected_is_the_contract_error() -> None:
    # docs/API.md 2.3절의 표: 404 SPOTIFY_NOT_CONNECTED.
    not_connected = spotify_router.SPOTIFY_NOT_CONNECTED
    assert not_connected.status_code == 404
    assert not_connected.code == "SPOTIFY_NOT_CONNECTED"
    assert not_connected.when == "Spotify를 연결하지 않은 사용자가 Spotify의 토큰을 요청했을 때"
    assert re.search(r"[가-힣]", not_connected.message)
    assert not_connected.detail_items is None


def test_the_error_and_the_cookie_constants_are_defined_where_they_are_used() -> None:
    """오류와 쿠키의 상수는 그것을 쓰는 경로 파일에 정의한다(docs/ARCHITECTURE.md 8절).

    기능 코드가 직접 내는 오류는 그 오류를 내는 모듈에 ErrorKind로 둔다. SPOTIFY_NOT_CONNECTED를
    응답으로 내는 곳은 경로이고, service는 연결이 없음을 None으로만 알린다. state 쿠키의 이름, 경로,
    수명도 Set-Cookie를 만드는 경로만 쓴다. service에 정의해 두고 경로가 가져다 쓰면 이름은 경로
    모듈에도 보이므로, 값을 매긴 자리를 파일에서 직접 본다(1차 리뷰 ARC-2).
    """
    in_router = module_level_names(ROUTER_PATH)
    in_service = module_level_names(SPOTIFY_DIR / "service.py")
    # 전제: 두 파일의 모듈 수준 이름을 실제로 읽었다.
    assert {"router", "NO_STORE"} <= in_router
    assert "STATE_COOKIE_SEPARATOR" in in_service

    assert sorted(set(ROUTER_OWNED_NAMES) - in_router) == []
    assert sorted(set(ROUTER_OWNED_NAMES) & in_service) == []


# --- TC-6.8.2 연결의 시작 ------------------------------------------------------------


def test_connect_returns_the_provider_url_and_plants_the_state_cookie(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """TC-6.8.2. 두 번의 state가 서로 다르고, 가짜 provider가 받은 state가 쿠키의 앞부분이다."""
    responses = [send(client, "POST", CONNECT_PATH) for _ in range(2)]

    states: list[str] = []
    for response in responses:
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert len(response.headers.get_list("set-cookie")) == 1
        [cookie] = set_cookies(response, STATE_COOKIE)
        state, separator, user = cookie.value.partition(".")
        assert separator == "."
        assert STATE_PATTERN.fullmatch(state), state
        assert user == str(people.reader)
        assert sorted(cookie.attributes) == sorted(
            ["HttpOnly", "SameSite=Lax", f"Path={STATE_COOKIE_PATH}", "Max-Age=600"]
        )
        # 본문은 정확히 authorization_url 하나이고, 가짜가 준 주소를 고치지 않은 것이다.
        assert response.json() == {"authorization_url": fake_spotify_authorization_url(state=state)}
        states.append(state)
    assert states[0] != states[1]
    # 저장소와 TokenCipher는 불리지 않는다. 데이터베이스에 쓰지 않는다.
    assert fakes.calls == [
        ENSURE,
        ("authorization_url", states[0]),
        ENSURE,
        ("authorization_url", states[1]),
    ]


def test_state_comes_from_security_new_token(
    client: TestClient, fakes: SpotifyFakes, people: People, monkeypatch: pytest.MonkeyPatch
) -> None:
    """state는 app/core/security.py의 new_token으로 만든다(ADR-027)."""
    monkeypatch.setattr(security, "new_token", lambda: "x" * 43)

    response = send(client, "POST", CONNECT_PATH)

    assert response.status_code == 200, response.text
    [cookie] = set_cookies(response, STATE_COOKIE)
    assert cookie.value == f"{'x' * 43}.{people.reader}"


def test_connect_and_callback_over_https(
    monkeypatch: pytest.MonkeyPatch, people: People, fakes: SpotifyFakes
) -> None:
    """TC-6.8.2. FRONTEND_URL이 https이면 쿠키에 Secure가 붙고, 콜백도 그 주소로 보낸다."""
    use_env(monkeypatch, {"FRONTEND_URL": HTTPS_FRONTEND_URL})

    with TestClient(make_app(people, fakes), follow_redirects=False) as client:
        response = send(client, "POST", CONNECT_PATH, origin=HTTPS_FRONTEND_URL)
        [cookie] = set_cookies(response, STATE_COOKIE)
        state = cookie.value.partition(".")[0]
        finished = callback(
            client, {"code": SPOTIFY_CODE, "state": state}, state_cookie=cookie.value
        )

    assert response.status_code == 200, response.text
    assert sorted(cookie.attributes) == sorted(
        ["HttpOnly", "SameSite=Lax", f"Path={STATE_COOKIE_PATH}", "Max-Age=600", "Secure"]
    )
    assert_callback(finished, "connected", frontend_url=HTTPS_FRONTEND_URL)


# --- TC-6.8.3 맞는 콜백 ---------------------------------------------------------------


@pytest.mark.parametrize(
    "before",
    [pytest.param(None, id="no-connection"), pytest.param(OLD_CONNECTION, id="old-connection")],
)
def test_matching_callback_connects_and_deletes_the_state_cookie(
    people: People, before: SpotifyConnection | None
) -> None:
    """TC-6.8.3. 교환, 등록 확인, 암호화, 저장의 순서이고, Spotify가 준 권한을 저장한다."""
    connections = {} if before is None else {people.reader: before}

    response, fakes = run_callback(people, matching, connections=connections)

    assert_callback(response, "connected")
    assert fakes.calls == [
        ENSURE,
        EXCHANGE,
        REGISTRATION,
        ENCRYPT,
        ("upsert_connection", people.reader, ENCRYPTED_REFRESH_TOKEN, SPOTIFY_GRANTED_SCOPE),
    ]
    assert fakes.store.connections == {people.reader: READER_CONNECTION}
    stored = fakes.store.connections[people.reader]
    assert SPOTIFY_ACCESS_TOKEN not in (stored.refresh_token_encrypted, stored.scope)
    assert stored.refresh_token_encrypted != SPOTIFY_REFRESH_TOKEN


def test_callback_location_ignores_the_request_host(client: TestClient) -> None:
    """Location은 FRONTEND_URL로만 만든다. 요청의 Host로 만들지 않는다."""
    started = start(client)

    response = callback(
        client,
        {"code": SPOTIFY_CODE, "state": started.state},
        state_cookie=started.cookie,
        headers={"Host": "evil.example"},
    )

    assert_callback(response, "connected")


# --- TC-6.8.4 취소 --------------------------------------------------------------------


@pytest.mark.parametrize("case", DENIED_CASES, ids=lambda case: case.id)
def test_access_denied_is_denied_before_anything_else(
    caplog: pytest.LogCaptureFixture, people: People, case: DeniedCase
) -> None:
    """TC-6.8.4. 쿠키가 없거나 state가 달라도 취소는 denied이고 Spotify와 저장소를 안 부른다.

    로그에는 그 콜백이 받은 state와 쿠키가 없다. 반드시 지킬 규칙(쿠키 값을 로그에 남기지 않는다)은
    취소의 갈래에도 걸린다(2차 리뷰 TST-1).
    """
    capture_logs(caplog)

    run = traced_callback(people, case.make, connections={people.reader: OLD_CONNECTION})

    assert_callback(run.response, "denied")
    assert run.fakes.calls == [ENSURE]
    assert run.fakes.store.connections == {people.reader: OLD_CONNECTION}
    assert_absent(log_texts(caplog), *SECRETS, *run.states)


# --- TC-6.8.5 Spotify에 요청하기 전의 실패 ------------------------------------------------


@pytest.mark.parametrize("case", FAILED_CASES, ids=lambda case: case.id)
def test_callback_fails_without_calling_spotify(people: People, case: FailedCase) -> None:
    """TC-6.8.5. 코드 교환과 저장이 불리지 않고 전의 연결이 그대로다."""
    response, fakes = run_callback(people, case.make, connections={people.reader: OLD_CONNECTION})

    assert_callback(response, "failed")
    assert fakes.calls == [ENSURE]
    assert fakes.store.connections == {people.reader: OLD_CONNECTION}


# --- TC-6.8.6 Spotify의 실패와 저장의 실패 --------------------------------------------------


@pytest.mark.parametrize("failure", PROVIDER_FAILURES, ids=lambda failure: failure.id)
def test_spotify_failure_in_callback_is_failed_and_keeps_the_old_connection(
    people: People, failure: ProviderFailure
) -> None:
    """TC-6.8.6. 교환이나 등록 확인이 실패하면 failed이고, 저장이 불리지 않는다."""
    response, fakes = run_callback(
        people,
        matching,
        connections={people.reader: OLD_CONNECTION},
        arrange=failure.arrange,
    )

    assert_callback(response, "failed")
    assert fakes.calls == list(failure.calls)
    assert fakes.store.connections == {people.reader: OLD_CONNECTION}


def store_fails(fakes: SpotifyFakes) -> None:
    # 포트의 예외가 아닌 예외. 데이터베이스의 실패를 흉내 낸다.
    fakes.store.upsert_error = RuntimeError(STORE_FAILURE_TEXT)


def test_store_failure_in_callback_is_500_not_a_failed_redirect(people: People) -> None:
    """TC-6.8.6. 저장에서 난 예외를 경로가 잡지 않는다. 302 failed가 아니라 500이다."""
    response, fakes = run_callback(
        people,
        matching,
        connections={people.reader: OLD_CONNECTION},
        arrange=store_fails,
        raise_server_exceptions=False,
    )

    assert response.status_code == 500, response.text
    assert response.json() == INTERNAL_ERROR_BODY
    assert "location" not in response.headers
    assert fakes.calls == [
        ENSURE,
        EXCHANGE,
        REGISTRATION,
        ENCRYPT,
        ("upsert_connection", people.reader, ENCRYPTED_REFRESH_TOKEN, SPOTIFY_GRANTED_SCOPE),
    ]
    assert fakes.store.connections == {people.reader: OLD_CONNECTION}


# --- TC-6.8.7 등록되지 않은 계정 -------------------------------------------------------------


@pytest.mark.parametrize(
    "caller",
    [
        pytest.param(READER_TOKEN, id="reader-with-old-connection"),
        pytest.param(OTHER_TOKEN, id="other-without-connection"),
    ],
)
def test_unregistered_account_is_not_stored(
    caplog: pytest.LogCaptureFixture, people: People, caller: str
) -> None:
    """TC-6.8.7. 암호화와 저장이 불리지 않고, reader의 전의 연결도 other의 "없음"도 그대로다.

    로그에는 그 콜백이 받은 state와 쿠키가 없다(2차 리뷰 TST-1).
    """
    capture_logs(caplog)

    run = traced_callback(
        people,
        matching,
        connections={people.reader: OLD_CONNECTION},
        arrange=not_registered,
        caller=caller,
    )

    assert_callback(run.response, "not_registered")
    assert run.fakes.calls == [ENSURE, EXCHANGE, REGISTRATION]
    assert run.fakes.store.connections == {people.reader: OLD_CONNECTION}
    assert_absent(log_texts(caplog), *SECRETS, *run.states)


# --- TC-6.8.8 콜백의 관문과 Location --------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "status", "code"),
    [
        pytest.param(None, 401, "NOT_AUTHENTICATED", id="no-login-cookie"),
        pytest.param(LEFT_TOKEN, 403, "NOT_ALLOWED", id="left-the-allowlist"),
    ],
)
def test_callback_rejected_by_the_gate_is_not_a_redirect(
    client: TestClient, fakes: SpotifyFakes, token: str | None, status: int, code: str
) -> None:
    """TC-6.8.8. 맞는 쿼리여도 관문을 지나지 못하면 302가 아니고, 가짜들이 불리지 않는다."""
    started = start(client)
    fakes.calls.clear()

    response = callback(
        client,
        {"code": SPOTIFY_CODE, "state": started.state},
        state_cookie=started.cookie,
        token=token,
    )

    assert_error(response, status, code)
    assert "location" not in response.headers
    assert response.headers.get_list("set-cookie") == []
    assert fakes.calls == []


def every_callback_response(people: People) -> list[httpx.Response]:
    """TC-6.8.3부터 TC-6.8.7까지의 모든 콜백을 부른 응답."""
    responses: list[httpx.Response] = []
    for connections in ({}, {people.reader: OLD_CONNECTION}):
        responses.append(run_callback(people, matching, connections=connections)[0])
    for case in DENIED_CASES:
        responses.append(run_callback(people, case.make)[0])
    for case in FAILED_CASES:
        responses.append(run_callback(people, case.make)[0])
    for failure in PROVIDER_FAILURES:
        responses.append(run_callback(people, matching, arrange=failure.arrange)[0])
    for caller in (READER_TOKEN, OTHER_TOKEN):
        responses.append(
            run_callback(
                people,
                matching,
                connections={people.reader: OLD_CONNECTION},
                arrange=not_registered,
                caller=caller,
            )[0]
        )
    return responses


def test_every_callback_location_is_the_frontend_url_with_one_outcome(people: People) -> None:
    """TC-6.8.8. Location은 FRONTEND_URL 뒤에 /?spotify=와 네 값 가운데 하나를 붙인 것뿐이다."""
    locations = [response.headers["location"] for response in every_callback_response(people)]

    pattern = re.compile(
        r"http://127\.0\.0\.1:5173/\?spotify=(connected|denied|not_registered|failed)"
    )
    assert [location for location in locations if not pattern.fullmatch(location)] == []
    # 네 결과가 모두 나왔다. 하나라도 빠지면 그 결과의 주소를 보지 않은 것이다.
    assert {location.rpartition("=")[2] for location in locations} == set(OUTCOMES)
    assert_absent(
        locations,
        *SECRETS,
        SPOTIFY_FAILURE_TEXT,
        "reason",
        "error",
    )


# --- TC-6.8.9 ~ TC-6.8.11 토큰 -----------------------------------------------------------


def test_token_returns_exactly_the_access_token_and_its_expiry(
    people: People, fakes: SpotifyFakes
) -> None:
    """TC-6.8.9. 잠그고 읽기, 복호화, 토큰 요청의 순서이고, 만료 시각은 받은 때 + 1,800초다."""
    fakes.store.connections[people.reader] = READER_CONNECTION
    app = make_app(people, fakes)
    app.dependency_overrides[get_spotify_service] = lambda: SpotifyService(
        provider=fakes.provider, cipher=fakes.cipher, store=fakes.store, now=lambda: RECEIVED_AT
    )

    with TestClient(app) as client:
        response = send(client, "POST", TOKEN_PATH)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "access_token": "access-2",
        "expires_at": "2026-12-08T08:28:07Z",
    }
    assert response.headers["cache-control"] == "no-store"
    assert fakes.calls == [ENSURE, ("lock_connection", people.reader), DECRYPT, REFRESH]
    assert fakes.store.connections == {people.reader: READER_CONNECTION}


def test_token_expiry_counts_from_now_with_the_service_the_route_builds(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """경로가 만든 service는 지금 시각에 Spotify가 준 유효 시간(1,800초)을 더한다. 한 시간이
    아니다.
    """
    fakes.store.connections[people.reader] = READER_CONNECTION
    before = datetime.now(UTC).replace(microsecond=0)

    response = send(client, "POST", TOKEN_PATH)

    after = datetime.now(UTC)
    assert response.status_code == 200, response.text
    expires_at = response.json()["expires_at"]
    assert UTC_SECONDS.fullmatch(expires_at), expires_at
    found = datetime.fromisoformat(expires_at)
    window = timedelta(seconds=SPOTIFY_EXPIRES_IN_SECONDS)
    assert before + window <= found <= after + window


def test_new_refresh_token_is_stored_and_used_next_time(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """TC-6.8.10. 새 refresh token을 암호화해 저장하고, 권한은 그대로이며, 다음 요청이 그 값을
    쓴다."""
    fakes.store.connections[people.reader] = READER_CONNECTION
    fakes.provider.access_by_refresh_token[SPOTIFY_REFRESH_TOKEN] = SpotifyAccessToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
        expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS,
        refresh_token="refresh-2",
    )
    fakes.provider.access_by_refresh_token["refresh-2"] = SpotifyAccessToken(
        access_token="access-3", expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS, refresh_token=None
    )

    first = send(client, "POST", TOKEN_PATH)

    assert first.status_code == 200, first.text
    assert first.json()["access_token"] == SPOTIFY_REFRESHED_ACCESS_TOKEN
    assert fakes.store.connections == {
        people.reader: SpotifyConnection(
            refresh_token_encrypted="enc(refresh-2)", scope=SPOTIFY_GRANTED_SCOPE
        )
    }
    assert fakes.calls == [
        ENSURE,
        ("lock_connection", people.reader),
        DECRYPT,
        REFRESH,
        ("encrypt", "refresh-2"),
        ("update_refresh_token", people.reader, "enc(refresh-2)"),
    ]
    fakes.calls.clear()

    second = send(client, "POST", TOKEN_PATH)

    assert second.status_code == 200, second.text
    assert second.json()["access_token"] == "access-3"
    assert fakes.calls == [
        ENSURE,
        ("lock_connection", people.reader),
        ("decrypt", "enc(refresh-2)"),
        ("refresh_access_token", "refresh-2"),
    ]


def test_token_without_connection_is_spotify_not_connected(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """TC-6.8.11. 연결이 없으면 Spotify와 TokenCipher를 부르지 않고 404 SPOTIFY_NOT_CONNECTED다."""
    fakes.store.connections[people.reader] = READER_CONNECTION

    response = send(client, "POST", TOKEN_PATH, token=OTHER_TOKEN)

    assert response.status_code == 404, response.text
    assert response.json() == NOT_CONNECTED_BODY
    assert "cache-control" not in response.headers
    assert fakes.calls == [ENSURE, ("lock_connection", people.other)]
    assert fakes.store.connections == {people.reader: READER_CONNECTION}


def test_revoked_connection_is_deleted_and_answered_as_not_connected(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """Spotify가 그 연결을 더는 받지 않으면 연결을 지우고 404 SPOTIFY_NOT_CONNECTED를 응답한다.

    삭제가 실제로 커밋되는지는 통합 테스트(TC-6.8.12)가 본다.
    """
    fakes.store.connections.update(
        {people.reader: READER_CONNECTION, people.other: OTHER_CONNECTION}
    )
    # 가짜는 모르는 refresh token에 SpotifyGrantRevokedError를 던진다.
    fakes.provider.access_by_refresh_token.clear()

    response = send(client, "POST", TOKEN_PATH)

    assert response.status_code == 404, response.text
    assert response.json() == NOT_CONNECTED_BODY
    assert fakes.calls == [
        ENSURE,
        ("lock_connection", people.reader),
        DECRYPT,
        REFRESH,
        ("delete_connection", people.reader),
    ]
    assert fakes.store.connections == {people.other: OTHER_CONNECTION}


def test_other_spotify_failure_is_502_and_keeps_the_connection(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """Spotify의 그 밖의 실패는 502 BAD_GATEWAY이고, 예외의 문구가 본문에 없으며 연결이 그대로다."""
    fakes.store.connections[people.reader] = READER_CONNECTION
    fakes.provider.refresh_error = SpotifyError(SPOTIFY_FAILURE_TEXT)

    response = send(client, "POST", TOKEN_PATH)

    assert response.status_code == 502, response.text
    assert response.json() == BAD_GATEWAY_BODY
    assert SPOTIFY_FAILURE_TEXT not in response.text
    assert fakes.calls == [ENSURE, ("lock_connection", people.reader), DECRYPT, REFRESH]
    assert fakes.store.connections == {people.reader: READER_CONNECTION}


# --- TC-6.8.15 연결 끊기 -------------------------------------------------------------------


def test_disconnect_deletes_only_the_callers_connection_and_is_204_twice(
    client: TestClient, fakes: SpotifyFakes, people: People
) -> None:
    """TC-6.8.15. 두 번 모두 204이고 본문이 없다. other의 연결은 그대로이고 Spotify에 요청하지
    않는다."""
    fakes.store.connections.update(
        {people.reader: READER_CONNECTION, people.other: OTHER_CONNECTION}
    )

    responses = [send(client, "DELETE", CONNECTION_PATH) for _ in range(2)]

    for response in responses:
        assert response.status_code == 204, response.text
        assert response.content == b""
    assert fakes.store.connections == {people.other: OTHER_CONNECTION}
    assert fakes.calls == [
        ENSURE,
        ("delete_connection", people.reader),
        ENSURE,
        ("delete_connection", people.reader),
    ]


# --- TC-6.8.16 설정이 맞지 않을 때 -------------------------------------------------------------


@dataclass(frozen=True)
class BrokenSettings:
    id: str
    changes: Mapping[str, str]
    problem: str  # 로그에 남아야 하는 설정값의 이름


BROKEN_SETTINGS = (
    BrokenSettings("no-client-id", {"SPOTIFY_CLIENT_ID": ""}, "SPOTIFY_CLIENT_ID"),
    BrokenSettings("no-client-secret", {"SPOTIFY_CLIENT_SECRET": ""}, "SPOTIFY_CLIENT_SECRET"),
    BrokenSettings(
        "no-encryption-key", {"SPOTIFY_TOKEN_ENCRYPTION_KEY": ""}, "SPOTIFY_TOKEN_ENCRYPTION_KEY"
    ),
    BrokenSettings(
        "not-a-fernet-key",
        {"SPOTIFY_TOKEN_ENCRYPTION_KEY": "not-a-fernet-key"},
        "SPOTIFY_TOKEN_ENCRYPTION_KEY",
    ),
)

# 설정이 맞지 않을 때 콜백에 붙이는 쿼리와 쿠키. 연결의 시작이 500이므로 state를 받을 수 없다.
FABRICATED_STATE = "s" * 43


def position_body() -> bytes:
    """book_a의 s2(지정 곡 Song A와 Song C가 있는 장면)가 걸친 (30, 40)의 위치 알림."""
    return (
        b'{"chapter_no": 1, "first_sentence_idx": 30, "last_sentence_idx": 40, '
        b'"current_recommendation_id": null}'
    )


@pytest.mark.parametrize("broken", BROKEN_SETTINGS, ids=lambda broken: broken.id)
def test_broken_spotify_settings_fail_the_four_routes_after_the_gate_only(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    people: People,
    spotify_env: dict[str, str],
    broken: BrokenSettings,
) -> None:
    """TC-6.8.16. 네 경로는 관문 뒤, 저장소를 부르기 전에 500이다. 그 밖의 경로는 그대로 동작한다.

    provider와 cipher는 가짜로 바꾸지 않는다. create_app()이 넣은 함수가 설정으로 만든 구현체를
    쓴다. 저장소만 가짜로 바꿔 불리지 않았음을 본다. 위치 알림은 그 경로의 테스트처럼 가짜 포트를
    끼운다.
    """
    use_env(monkeypatch, {**broken.changes, "DEFAULT_EMBEDDING_MODEL": M4})
    attempts = refuse_network(monkeypatch)
    capture_logs(caplog)
    fakes = spotify_fakes({people.reader: READER_CONNECTION})
    position = normal_fakes()
    storage = FakeObjectStorage()
    reader = FakeBookReader(books=(outline_of(book_with_chapters(BOOK_A, [(0, 99)]), 2),))
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_spotify_repository] = lambda: fakes.store
    app.dependency_overrides[get_book_read_service] = lambda: BookReadService(
        reader, FakeReadingProgressStore()
    )
    app.dependency_overrides[get_books_repository] = lambda: position.scenes
    app.dependency_overrides[get_music_repository] = lambda: position.search
    app.dependency_overrides[get_recommendation_repository] = lambda: position.store
    app.dependency_overrides[get_object_storage] = lambda: storage
    app.dependency_overrides[get_playback_repository] = lambda: FakeReactionStateReader()

    def call(client: TestClient, route: str, token: str | None, user: UUID) -> httpx.Response:
        if route == CALLBACK_PATH:
            return callback(
                client,
                {"code": SPOTIFY_CODE, "state": FABRICATED_STATE},
                state_cookie=f"{FABRICATED_STATE}.{user}",
                token=token,
            )
        method = "DELETE" if route == CONNECTION_PATH else "POST"
        return send(client, method, route, token=token)

    routes = (CONNECT_PATH, CALLBACK_PATH, TOKEN_PATH, CONNECTION_PATH)
    with TestClient(app, follow_redirects=False) as client:
        failed = {
            (route, token): call(client, route, token, user)
            for route in routes
            for token, user in ((READER_TOKEN, people.reader), (OTHER_TOKEN, people.other))
        }
        anonymous = {route: call(client, route, None, people.reader) for route in routes}
        books = send(client, "GET", "/api/books", origin=None)
        notified = client.post(
            f"/api/books/{BOOK_A}/position",
            content=position_body(),
            headers={
                "Content-Type": "application/json",
                "Cookie": f"{SESSION_COOKIE}={READER_TOKEN}",
                "Origin": FRONTEND_URL,
            },
        )

    for key, response in failed.items():
        assert response.status_code == 500, (key, response.text)
        assert response.json() == INTERNAL_ERROR_BODY, key
        assert "location" not in response.headers, key
    for route, response in anonymous.items():
        assert_error(response, 401, "NOT_AUTHENTICATED")
        assert response.headers.get_list("set-cookie") == [], route
    # 연결이 있는 reader도 없는 other도 spotify_connections를 읽거나 쓰는 호출이 없다.
    assert fakes.calls == []
    assert fakes.store.connections == {people.reader: READER_CONNECTION}
    assert attempts == []
    # 로그에는 문제가 된 설정값의 이름이 있고 값은 없다.
    texts = log_texts(caplog)
    assert broken.problem in caplog.text
    assert_absent(
        texts,
        TEST_SPOTIFY_CLIENT_ID,
        TEST_SPOTIFY_CLIENT_SECRET,
        "not-a-fernet-key",
        spotify_env["SPOTIFY_TOKEN_ENCRYPTION_KEY"],
    )
    # 그 밖의 경로는 Spotify의 설정과 관계없이 동작하고, 지정 곡 후보도 그대로 나온다(ADR-069).
    assert books.status_code == 200, books.text
    assert [book["id"] for book in books.json()["books"]] == [BOOK_A]
    assert notified.status_code == 200, notified.text
    candidates = notified.json()["candidates"]
    assert [
        (c["selection_reason"], c["track"]["title"], c["track"]["spotify_track_id"])
        for c in candidates[:2]
    ] == [("designated", "Song A", ID1), ("designated", "Song C", ID2)]
    assert [c["selection_reason"] for c in candidates[2:]] == ["embedding"] * 3


# --- TC-6.8.17 관문과 출처 확인 ---------------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), STATE_CHANGING_ROUTES)
@pytest.mark.parametrize(
    ("token", "origin", "status", "code"),
    [
        pytest.param(None, FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="no-cookie"),
        pytest.param(LEFT_TOKEN, FRONTEND_URL, 403, "NOT_ALLOWED", id="left-the-allowlist"),
        pytest.param(READER_TOKEN, None, 403, "ORIGIN_MISMATCH", id="no-origin"),
        pytest.param(READER_TOKEN, EVIL_ORIGIN, 403, "ORIGIN_MISMATCH", id="evil-origin"),
    ],
)
def test_state_changing_routes_pass_the_origin_check_and_the_gate_first(
    client: TestClient,
    fakes: SpotifyFakes,
    people: People,
    method: str,
    path: str,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-6.8.17. 거절된 요청은 가짜를 하나도 부르지 않고 쿠키를 심지 않는다."""
    fakes.store.connections[people.reader] = READER_CONNECTION

    response = send(client, method, path, token=token, origin=origin)

    assert_error(response, status, code)
    assert response.headers.get_list("set-cookie") == []
    assert fakes.calls == []
    assert fakes.store.connections == {people.reader: READER_CONNECTION}


# --- TC-6.8.18 문서 -----------------------------------------------------------------------

USER_GATE_ERRORS = {401: {"NOT_AUTHENTICATED"}, 403: {"NOT_ALLOWED"}, 500: {"INTERNAL_ERROR"}}
STATE_CHANGING_ERRORS = {**USER_GATE_ERRORS, 403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"}}
EXPECTED_ERRORS: dict[tuple[str, str], dict[int, set[str]]] = {
    ("POST", CONNECT_PATH): STATE_CHANGING_ERRORS,
    ("GET", CALLBACK_PATH): USER_GATE_ERRORS,
    ("POST", TOKEN_PATH): {
        **STATE_CHANGING_ERRORS,
        404: {"SPOTIFY_NOT_CONNECTED"},
        502: {"BAD_GATEWAY"},
    },
    ("DELETE", CONNECTION_PATH): STATE_CHANGING_ERRORS,
}
EXPECTED_RESPONSES = {
    ("POST", CONNECT_PATH): {"200", "401", "403", "500"},
    ("GET", CALLBACK_PATH): {"302", "401", "403", "500"},
    ("POST", TOKEN_PATH): {"200", "401", "403", "404", "500", "502"},
    ("DELETE", CONNECTION_PATH): {"204", "401", "403", "500"},
}


@pytest.fixture
def document(client: TestClient) -> dict[str, Any]:
    return client.get(OPENAPI_PATH).json()


@pytest.mark.parametrize(("method", "path"), sorted(EXPECTED_ERRORS))
def test_each_route_documents_exactly_its_errors_and_no_400(
    document: dict[str, Any], method: str, path: str
) -> None:
    """TC-6.8.18. 네 경로 모두 401, 403, 500이 있고 400이 없다. 토큰 경로에는 404와 502가 더
    있다."""
    assert documented_errors(document, method, path) == EXPECTED_ERRORS[(method, path)]
    assert set(operation(document, method, path)["responses"]) == EXPECTED_RESPONSES[(method, path)]


def test_spotify_paths_are_exactly_the_four_routes_with_one_method_each(
    document: dict[str, Any],
) -> None:
    """TC-6.8.18. 연결 여부를 조회하는 경로는 없다(ADR-073)."""
    found = {
        path: set(methods)
        for path, methods in document["paths"].items()
        if path.startswith("/api/spotify/")
    }

    assert found == {
        CONNECT_PATH: {"post"},
        CALLBACK_PATH: {"get"},
        TOKEN_PATH: {"post"},
        CONNECTION_PATH: {"delete"},
    }


def test_callback_documents_three_optional_query_parameters(document: dict[str, Any]) -> None:
    """TC-6.8.18. 쿼리를 경로 함수의 매개변수로 선언하지 않고 문서에 선택인 매개변수로 싣는다."""
    parameters = operation(document, "GET", CALLBACK_PATH)["parameters"]

    assert sorted(
        (parameter["name"], parameter["in"], parameter["required"]) for parameter in parameters
    ) == [("code", "query", False), ("error", "query", False), ("state", "query", False)]
    assert all(parameter["schema"] == {"type": "string"} for parameter in parameters)


def test_routes_without_body_or_parameters_document_none(document: dict[str, Any]) -> None:
    """세 경로는 본문과 매개변수가 없다."""
    for method, path in STATE_CHANGING_ROUTES:
        found = operation(document, method, path)
        assert "requestBody" not in found, path
        assert found.get("parameters", []) == [], path


def test_ok_bodies_are_documented_with_exactly_the_contract_fields(
    document: dict[str, Any],
) -> None:
    """연결의 시작은 authorization_url, 토큰은 access_token과 date-time인 expires_at뿐이다."""
    connect = operation(document, "POST", CONNECT_PATH)["responses"]["200"]
    token = operation(document, "POST", TOKEN_PATH)["responses"]["200"]
    connect_schema = response_schema(document, connect)
    token_schema = response_schema(document, token)

    assert connect_schema == {"$ref": "#/components/schemas/SpotifyConnectResponse"}
    assert token_schema == {"$ref": "#/components/schemas/SpotifyTokenResponse"}
    connect_component = resolve(document, connect_schema)
    token_component = resolve(document, token_schema)
    assert set(connect_component["properties"]) == {"authorization_url"}
    assert set(connect_component["required"]) == {"authorization_url"}
    assert connect_component["properties"]["authorization_url"]["type"] == "string"
    assert set(token_component["properties"]) == {"access_token", "expires_at"}
    assert set(token_component["required"]) == {"access_token", "expires_at"}
    assert token_component["properties"]["access_token"]["type"] == "string"
    expires_at = token_component["properties"]["expires_at"]
    assert (expires_at["type"], expires_at["format"]) == ("string", "date-time")
    # 연결 끊기의 204와 콜백의 302에는 본문이 없다.
    assert "content" not in operation(document, "DELETE", CONNECTION_PATH)["responses"]["204"]
    assert "content" not in operation(document, "GET", CALLBACK_PATH)["responses"]["302"]
    assert not [name for name in document["components"]["schemas"] if name.startswith("app__")]


def test_routes_are_not_public_and_me_is_unchanged(document: dict[str, Any]) -> None:
    """TC-6.8.18. 네 경로는 공개 경로가 아니고, GET /api/me의 응답 형식은 Epic 1 그대로다."""
    for key in EXPECTED_ERRORS:
        assert key not in PUBLIC_ROUTES
    me = operation(document, "GET", "/api/me")["responses"]["200"]
    assert response_schema(document, me) == {"$ref": "#/components/schemas/MeResponse"}
    me_schema = document["components"]["schemas"]["MeResponse"]
    assert set(me_schema["properties"]) == {"id", "email", "display_name", "role"}


def test_actual_responses_match_the_document(
    client: TestClient, fakes: SpotifyFakes, people: People, document: dict[str, Any]
) -> None:
    """TC-6.8.18. 실제 오류 응답(401, 403, 404, 502, 500)과 두 200이 문서의 스키마에 맞는다."""
    fakes.store.connections[people.reader] = READER_CONNECTION
    connected = send(client, "POST", CONNECT_PATH)
    issued = send(client, "POST", TOKEN_PATH)
    errors: list[tuple[str, str, httpx.Response]] = [
        ("POST", TOKEN_PATH, send(client, "POST", TOKEN_PATH, token=None)),
        ("GET", CALLBACK_PATH, callback(client, {}, state_cookie=None, token=LEFT_TOKEN)),
        ("POST", CONNECT_PATH, send(client, "POST", CONNECT_PATH, origin=EVIL_ORIGIN)),
        ("DELETE", CONNECTION_PATH, send(client, "DELETE", CONNECTION_PATH, origin=None)),
        ("POST", TOKEN_PATH, send(client, "POST", TOKEN_PATH, token=OTHER_TOKEN)),
    ]
    fakes.provider.refresh_error = SpotifyError(SPOTIFY_FAILURE_TEXT)
    errors.append(("POST", TOKEN_PATH, send(client, "POST", TOKEN_PATH)))
    stored, _ = run_callback(people, matching, arrange=store_fails, raise_server_exceptions=False)
    errors.append(("GET", CALLBACK_PATH, stored))

    assert [response.status_code for _, _, response in errors] == [
        401,
        403,
        403,
        403,
        404,
        502,
        500,
    ]
    for method, path, response in errors:
        found = conforms_to_documented_error(
            document, method, path, response.status_code, response.json()
        )
        assert found == [], (method, path, found)
    for path, response in ((CONNECT_PATH, connected), (TOKEN_PATH, issued)):
        assert response.status_code == 200, response.text
        schema = response_schema(document, operation(document, "POST", path)["responses"]["200"])
        assert mismatches(document, schema, response.json()) == [], path


# --- TC-6.8.19 로그와 오류 응답에 비밀값이 없다 ------------------------------------------------


def test_success_and_error_flows_log_no_secrets(
    caplog: pytest.LogCaptureFixture, people: People, spotify_env: dict[str, str]
) -> None:
    """TC-6.8.19. 맞는 콜백, 토큰, 502, 404, 저장의 500을 돌린 로그와 오류 응답의 본문."""
    capture_logs(caplog)
    connected = traced_callback(people, matching)
    callback_response = connected.response
    fakes = spotify_fakes({people.reader: READER_CONNECTION})
    with TestClient(make_app(people, fakes)) as client:
        started = start(client)
        issued = send(client, "POST", TOKEN_PATH)
        not_connected = send(client, "POST", TOKEN_PATH, token=OTHER_TOKEN)
        fakes.provider.refresh_error = SpotifyError(SPOTIFY_FAILURE_TEXT)
        bad_gateway = send(client, "POST", TOKEN_PATH)
    store_failed = traced_callback(
        people, matching, arrange=store_fails, raise_server_exceptions=False
    )
    stored = store_failed.response

    assert_callback(callback_response, "connected")
    assert [issued.status_code, not_connected.status_code, bad_gateway.status_code] == [
        200,
        404,
        502,
    ]
    assert stored.status_code == 500, stored.text
    error_bodies = [response.text for response in (not_connected, bad_gateway, stored)]
    assert_absent(
        [*log_texts(caplog), *error_bodies],
        *SECRETS,
        started.state,
        started.cookie,
        # 두 콜백이 받은 state와 쿠키. 콜백 경로가 이 값을 로그에 남기면 여기서 드러난다.
        *connected.states,
        *store_failed.states,
        TEST_SPOTIFY_CLIENT_SECRET,
        spotify_env["SPOTIFY_TOKEN_ENCRYPTION_KEY"],
    )
    assert_absent(error_bodies, SPOTIFY_FAILURE_TEXT, STORE_FAILURE_TEXT)


@pytest.mark.parametrize("case", FAILED_CASES, ids=lambda case: case.id)
def test_failed_callback_logs_the_kind_of_failure_without_secrets(
    caplog: pytest.LogCaptureFixture, people: People, case: FailedCase
) -> None:
    """TC-6.8.19. 실패한 콜백의 로그에는 실패의 종류와 사용자의 ID가 있고, 비밀값이 없다."""
    capture_logs(caplog)

    run = traced_callback(people, case.make)

    assert_callback(run.response, "failed")
    messages = [record.getMessage() for record in caplog.records if record.name.startswith("app.")]
    assert any(
        "실패" in message and case.cause in message and str(people.reader) in message
        for message in messages
    ), messages
    assert_absent(log_texts(caplog), *SECRETS, *run.states)


@pytest.mark.parametrize("failure", PROVIDER_FAILURES, ids=lambda failure: failure.id)
def test_spotify_failure_in_callback_logs_the_kind_without_the_exception_text(
    caplog: pytest.LogCaptureFixture, people: People, failure: ProviderFailure
) -> None:
    """TC-6.8.19. Spotify의 실패를 failed로 보낸 콜백의 로그."""
    capture_logs(caplog)

    run = traced_callback(people, matching, arrange=failure.arrange)

    assert_callback(run.response, "failed")
    assert failure.cause in caplog.text
    assert_absent(log_texts(caplog), *SECRETS, *run.states, SPOTIFY_FAILURE_TEXT)


# --- TC-6.8.20 의존의 방향 -----------------------------------------------------------------


def test_spotify_folder_and_the_middle_do_not_import_each_other() -> None:
    """TC-6.8.20. 가운데(core, books, admin, recommendation)는 Spotify 모듈을, app/spotify/는
    위치 알림, 책, 음악을 import하지 않는다.

    tests/core/test_streaming.py의 구조 검사를 쓰고, 이 step이 만든 두 파일이 그 검사에 드는지 본다.
    그 검사의 규칙에 없는 app/spotify/ → app.books, app.music은 여기서 더 본다.
    """
    scanned = ruled_modules(APP_DIR)

    assert {
        "spotify/router.py",
        "spotify/schemas.py",
        "spotify/service.py",
        "spotify/repository.py",
        "recommendation/router.py",
        "core/spotify.py",
    } <= set(scanned)
    assert forbidden_imports(APP_DIR) == {}
    spotify_files = sorted(SPOTIFY_DIR.rglob("*.py"))
    assert ROUTER_PATH in spotify_files
    for path in spotify_files:
        crossing = sorted(
            name
            for name in imported_modules(path)
            if any(is_within(name, package) for package in SPOTIFY_FORBIDDEN_IMPORTS)
        )
        assert crossing == [], path


def test_spotify_service_imports_only_the_standard_library_and_the_core() -> None:
    """TC-6.8.20. app/spotify/service.py가 import하는 것은 표준 라이브러리와 app/core/뿐이다."""
    imported = imported_modules(SPOTIFY_DIR / "service.py")

    outside = sorted(
        name
        for name in imported
        if not is_within(name, "app.core") and name.split(".")[0] not in sys.stdlib_module_names
    )
    assert outside == []


def test_router_imports_only_the_spotify_folder_and_the_core() -> None:
    """경로는 같은 폴더의 셋과 공통 층만 import한다. 어댑터, 위치 알림, 책, 음악, 로그인은
    모른다."""
    imported = imported_modules(ROUTER_PATH)
    app_modules = {name for name in imported if is_within(name, "app")}

    # 전제: 실제로 같은 폴더의 셋과 공통 층의 두 포트를 가져온다.
    assert {
        "app.spotify.repository",
        "app.spotify.schemas",
        "app.spotify.service",
        "app.core.spotify",
    } <= app_modules
    outside = sorted(
        name
        for name in app_modules
        if not any(is_within(name, allowed) for allowed in ALLOWED_ROUTER_MODULES)
    )
    assert outside == []
    for forbidden in ("app.adapters", "app.recommendation", "app.books", "app.music", "app.auth"):
        assert not [name for name in imported if is_within(name, forbidden)], forbidden
