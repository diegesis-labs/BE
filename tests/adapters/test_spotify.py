"""Spotify 어댑터의 테스트 (TC-6.6.2 ~ TC-6.6.7, ADR-028, ADR-073, ADR-074, ADR-075).

Spotify나 다른 네트워크에 요청하지 않는다. 어댑터는 `httpx.MockTransport`를 넣어 만들며, 아래의
가짜 Spotify(fake_spotify)는 받은 요청을 순서대로 기록하고 정해 둔 응답을 돌려준다. 어댑터는
Client ID `0123456789abcdef0123456789abcdef`, secret `test-secret`, FRONTEND_URL
`http://127.0.0.1:5173`으로 만든다(tests/support/settings.py, testcase.md S6.6의 머리말).

- 주소, 권한, 제한 시간은 어댑터의 상수를 읽지 않고 글자로 적는다. 상수가 바뀌면 테스트가 실패해야
  한다. 동의 화면의 주소는 docs/API.md 4.13절의 예시와 글자까지 견준다.
- "일반 실패"는 타입이 정확히 SpotifyError인 것이다. isinstance로 보지 않는다. 연결을 지우는 것이
  SpotifyGrantRevokedError와의 구별에 달려 있기 때문이다(S6.8).
- 비밀이 새는지 볼 때에는 다른 글자와 헷갈리지 않는 고유한 표식을 토큰과 응답의 본문에 넣는다.

설정에서 구현체를 만드는 케이스(TC-6.6.9)는 test_spotify_settings.py에 있다. 그 파일은 이 파일의
refuse_network, spotify_env_values, use_env를 쓴다.
"""

import base64
import json
import logging
import re
import socket
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet

from app.adapters import spotify
from app.adapters.spotify import SpotifyWebProvider, spotify_provider_from_settings
from app.core.config import get_settings
from app.core.ports import (
    SpotifyAccessToken,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyProvider,
    SpotifyTokens,
)
from tests.adapters.test_google import exception_texts
from tests.support.imports import imported_modules
from tests.support.settings import (
    TEST_SPOTIFY_CLIENT_ID,
    TEST_SPOTIFY_CLIENT_SECRET,
    TEST_SPOTIFY_FRONTEND_URL,
)

Handler = Callable[[httpx.Request], httpx.Response]

REPO_ROOT = Path(__file__).resolve().parents[2]
ADAPTER_PATH = REPO_ROOT / "app" / "adapters" / "spotify.py"
API_DOC = REPO_ROOT / "docs" / "API.md"

AUTHORIZATION_ENDPOINT = "https://accounts.spotify.com/authorize"
TOKEN_ENDPOINT = "https://accounts.spotify.com/api/token"
PROFILE_ENDPOINT = "https://api.spotify.com/v1/me"
# FRONTEND_URL이 http://127.0.0.1:5173일 때의 돌아올 주소(ADR-074).
CALLBACK_URL = "http://127.0.0.1:5173/api/spotify/callback"
REQUESTED_SCOPES = [
    "streaming",
    "user-read-email",
    "user-read-private",
    "user-modify-playback-state",
]
# 가짜 Spotify가 응답하는 동의한 권한. 요청한 네 권한과 일부러 다르게 둔다(testcase.md 정상 상태).
GRANTED_SCOPE = "streaming user-read-email"
# 연결, 읽기, 쓰기, 연결 풀 대기에 모두 10초(ADR-073). httpx의 기본값은 5초다.
TIMEOUT = {"connect": 10.0, "read": 10.0, "write": 10.0, "pool": 10.0}
STATE = "abc"
CODE = "code-1"
# Client ID와 secret을 `:`로 이어 base64로 적은 값. 어댑터와 따로 계산한다.
BASIC_CREDENTIALS = base64.b64encode(
    f"{TEST_SPOTIFY_CLIENT_ID}:{TEST_SPOTIFY_CLIENT_SECRET}".encode("ascii")
).decode("ascii")
BASIC_AUTHORIZATION = f"Basic {BASIC_CREDENTIALS}"

# 예외와 로그에 들어가면 안 되는 값의 표식. 다른 글자와 헷갈리지 않도록 고유한 값을 쓴다.
CODE_MARKER = "authorization-code-marker"
ACCESS_TOKEN_MARKER = "access-token-marker"
REFRESH_TOKEN_MARKER = "refresh-token-marker"
NEW_REFRESH_TOKEN_MARKER = "new-refresh-token-marker"
PROFILE_MARKER = "profile-marker"
SECRETS = (
    TEST_SPOTIFY_CLIENT_SECRET,
    BASIC_CREDENTIALS,
    CODE,
    CODE_MARKER,
    ACCESS_TOKEN_MARKER,
    REFRESH_TOKEN_MARKER,
    NEW_REFRESH_TOKEN_MARKER,
    PROFILE_MARKER,
)

# 코드 교환의 정상 응답(TC-6.6.3).
EXCHANGE_BODY: dict[str, object] = {
    "access_token": "at",
    "refresh_token": "rt",
    "scope": GRANTED_SCOPE,
    "expires_in": 3600,
    "token_type": "Bearer",
}
# 같은 모양에 토큰 대신 표식을 넣은 응답. 실패한 응답의 본문이 예외로 새는지 볼 때 쓴다.
MARKED_EXCHANGE_BODY: dict[str, object] = {
    **EXCHANGE_BODY,
    "access_token": ACCESS_TOKEN_MARKER,
    "refresh_token": NEW_REFRESH_TOKEN_MARKER,
}
MARKED_REFRESH_BODY: dict[str, object] = {
    "access_token": ACCESS_TOKEN_MARKER,
    "expires_in": 3600,
    "scope": "streaming",
    "refresh_token": NEW_REFRESH_TOKEN_MARKER,
}
PROFILE_BODY: dict[str, object] = {
    "id": PROFILE_MARKER,
    "display_name": PROFILE_MARKER,
    "type": "user",
    "uri": f"spotify:user:{PROFILE_MARKER}",
}

ADAPTER_LOGGER = "app.adapters.spotify"

# 어댑터가 받는 가장 긴 유효 시간(1년). access token은 한 시간쯤 유효하며(docs/API.md 4.13절),
# 이보다 긴 값은 해석할 수 없는 응답이다. 상한이 없으면 service가 만료 시각을 계산하다 날짜의
# 범위를 넘는다(2차 리뷰 COR-1).
ONE_YEAR_SECONDS = 365 * 24 * 60 * 60


# --- 도우미: 가짜 Spotify, 네트워크 막기, 설정 ----------------------------------------------


def fake_spotify(handler: Handler) -> tuple[SpotifyWebProvider, list[httpx.Request]]:
    """httpx.MockTransport로 흉내 낸 Spotify에 붙은 어댑터와, 그 가짜가 받은 요청의 목록.

    가짜는 요청을 받은 순서대로 목록에 남긴 뒤 handler가 정한 응답을 돌려준다. handler가 httpx의
    예외를 던지면 그 예외가 어댑터에 간다.
    """
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    provider = SpotifyWebProvider(
        client_id=TEST_SPOTIFY_CLIENT_ID,
        client_secret=TEST_SPOTIFY_CLIENT_SECRET,
        redirect_uri=CALLBACK_URL,
        transport=httpx.MockTransport(record),
    )
    return provider, requests


def respond(status: int, **kwargs: Any) -> Handler:
    """요청마다 그 상태 코드와 본문의 새 응답을 돌려주는 가짜."""

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, **kwargs)

    return handle


def fail_with(error_type: type[httpx.TransportError]) -> Handler:
    """통신의 실패(연결 오류, 시간 초과)를 흉내 내는 가짜."""

    def handle(request: httpx.Request) -> httpx.Response:
        raise error_type("simulated transport failure", request=request)

    return handle


def redirect_once(endpoint: str, success: Handler) -> Handler:
    """endpoint로 온 요청에는 다른 호스트로 가라는 302를, 그 밖의 요청에는 success의 응답을 준다.

    어댑터가 리디렉션을 따라가면 둘째 요청이 성공해 버리므로, 따라가는 구현이 드러난다.
    """

    def handle(request: httpx.Request) -> httpx.Response:
        if str(request.url) == endpoint:
            return httpx.Response(302, headers={"location": "https://evil.example/elsewhere"})
        return success(request)

    return handle


def form_pairs(request: httpx.Request) -> list[tuple[str, str]]:
    """폼 본문의 쌍. 같은 이름이 두 번 나와도 모두 남는다."""
    return parse_qsl(request.content.decode("ascii"), keep_blank_values=True, strict_parsing=True)


def assert_no_secret(error: BaseException, *extra: str) -> None:
    """예외와 그 원인들(__cause__, __context__)의 문구에 비밀이 없다."""
    texts = exception_texts(error)
    for secret in (*SECRETS, *extra):
        for text in texts:
            assert secret not in text, (secret, text)


def refuse_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """소켓을 열거나 이름을 찾는 함수를 부르면 그 이름을 남기고 실패하게 한다.

    남긴 이름의 목록을 돌려준다. tests/adapters/test_storage.py의 socket_attempts와 같은 방식이며,
    test_spotify_settings.py도 쓰도록 fixture가 아니라 함수로 둔다.
    """
    attempts: list[str] = []

    def refuse(name: str) -> Any:
        def refused(*args: object, **kwargs: object) -> None:
            attempts.append(name)
            raise AssertionError(f"네트워크에 닿으려 했다: {name}")

        return refused

    monkeypatch.setattr(socket.socket, "connect", refuse("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse("socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", refuse("socket.create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", refuse("socket.getaddrinfo"))
    return attempts


def spotify_env_values() -> dict[str, str]:
    """Spotify의 세 값이 모두 맞는 환경변수. 암호화 키는 부를 때마다 새로 만든다.

    이 레포는 공개이므로 키의 글자를 파일에 적지 않는다.
    """
    return {
        "FRONTEND_URL": TEST_SPOTIFY_FRONTEND_URL,
        "SPOTIFY_CLIENT_ID": TEST_SPOTIFY_CLIENT_ID,
        "SPOTIFY_CLIENT_SECRET": TEST_SPOTIFY_CLIENT_SECRET,
        "SPOTIFY_TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
    }


def use_env(monkeypatch: pytest.MonkeyPatch, values: Mapping[str, str]) -> None:
    """app_env 위에 환경변수를 넣고, 다음 get_settings()가 그 값을 읽게 한다."""
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()


def documented_authorization_url() -> str:
    """docs/API.md 4.13절의 `authorization_url` 예시. `{state}`가 들어 있다."""
    found = re.findall(r'"authorization_url": "([^"]+)"', API_DOC.read_text(encoding="utf-8"))
    assert len(found) == 1, found
    assert found[0].count("{state}") == 1, found[0]
    return found[0]


# --- 포트와 의존 ---------------------------------------------------------------------


def test_spotify_web_provider_satisfies_the_port() -> None:
    # 타입 검사(pyright)가 SpotifyProvider의 모양과 다른 메서드를 잡는다.
    provider: SpotifyProvider = SpotifyWebProvider(
        client_id=TEST_SPOTIFY_CLIENT_ID,
        client_secret=TEST_SPOTIFY_CLIENT_SECRET,
        redirect_uri=CALLBACK_URL,
    )

    assert isinstance(provider, SpotifyWebProvider)


def test_adapter_imports_neither_cryptography_nor_the_feature_folders() -> None:
    """Fernet은 app/adapters/token_cipher.py를 거쳐서만 쓰고(E6 S6.6), app/spotify/와
    app/recommendation/을 가져오지 않는다(ADR-075)."""
    modules = imported_modules(ADAPTER_PATH)
    # 전제: 실제 어댑터의 import를 읽었다.
    assert "httpx" in modules
    assert "app.adapters.token_cipher" in modules

    forbidden = ("cryptography", "app.spotify", "app.recommendation")
    assert [
        name
        for name in modules
        if any(name == package or name.startswith(f"{package}.") for package in forbidden)
    ] == []


# --- TC-6.6.2 동의 화면의 주소 ------------------------------------------------------------


async def test_network_guard_catches_a_real_httpx_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """전제: httpx의 실제 전송이 소켓에 닿으려 하면 refuse_network가 그것을 잡는다.

    이 전제가 없으면, 주소를 만들면서 네트워크에 요청하는 틀린 구현도 아래 테스트를 통과한다. 이
    컴퓨터의 닫힌 포트로만 보낸다.
    """
    attempts = refuse_network(monkeypatch)

    with pytest.raises((httpx.HTTPError, AssertionError, ExceptionGroup)):
        async with httpx.AsyncClient() as client:
            await client.get("http://127.0.0.1:9/")

    assert attempts != []


def test_authorization_url_is_the_documented_url_and_touches_no_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-6.6.2: 매개변수는 정해진 여섯 개뿐이고, 주소 전체가 API.md의 예시와 글자까지 같다."""
    attempts = refuse_network(monkeypatch)
    provider = SpotifyWebProvider(
        client_id=TEST_SPOTIFY_CLIENT_ID,
        client_secret=TEST_SPOTIFY_CLIENT_SECRET,
        redirect_uri=CALLBACK_URL,
    )

    provider.ensure_configured()
    url = provider.authorization_url(state=STATE)

    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == AUTHORIZATION_ENDPOINT
    assert parts.fragment == ""
    pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
    # 같은 이름이 두 번 나오면 dict로 바꿀 때 하나가 사라지므로 쌍의 목록을 통째로 견준다.
    assert pairs == [
        ("client_id", TEST_SPOTIFY_CLIENT_ID),
        ("response_type", "code"),
        ("redirect_uri", CALLBACK_URL),
        ("scope", " ".join(REQUESTED_SCOPES)),
        ("state", STATE),
        ("show_dialog", "true"),
    ]
    assert dict(pairs)["scope"].split(" ") == REQUESTED_SCOPES
    assert url == documented_authorization_url().replace("{state}", STATE)
    assert TEST_SPOTIFY_CLIENT_SECRET not in url
    assert TEST_SPOTIFY_CLIENT_SECRET not in unquote(url)
    # PKCE를 쓰지 않는다(ADR-073).
    assert "code_challenge" not in url
    assert attempts == []


@pytest.mark.parametrize(
    ("frontend_url", "callback_url"),
    [
        (TEST_SPOTIFY_FRONTEND_URL, CALLBACK_URL),
        ("https://app.example", "https://app.example/api/spotify/callback"),
    ],
)
def test_redirect_uri_made_from_settings_is_frontend_url_plus_callback_path(
    app_env: None,
    monkeypatch: pytest.MonkeyPatch,
    frontend_url: str,
    callback_url: str,
) -> None:
    """TC-6.6.2: 설정에서 만든 어댑터의 돌아올 주소는 FRONTEND_URL 뒤에 콜백 경로를 붙인 값이다."""
    use_env(monkeypatch, {**spotify_env_values(), "FRONTEND_URL": frontend_url})
    attempts = refuse_network(monkeypatch)

    provider = spotify_provider_from_settings(get_settings())
    provider.ensure_configured()
    url = provider.authorization_url(state=STATE)

    assert isinstance(provider, SpotifyWebProvider)
    assert dict(parse_qsl(urlsplit(url).query))["redirect_uri"] == callback_url
    assert attempts == []


# --- TC-6.6.3 코드 교환의 요청 --------------------------------------------------------------


async def test_code_exchange_posts_the_form_with_basic_authorization() -> None:
    """TC-6.6.3: 폼의 쌍은 정확히 셋이고, Client ID와 secret은 Basic 헤더로만 보낸다."""
    provider, requests = fake_spotify(respond(200, json=EXCHANGE_BODY))
    authorization_redirect_uri = dict(
        parse_qsl(urlsplit(provider.authorization_url(state=STATE)).query)
    )["redirect_uri"]

    tokens = await provider.exchange_code(CODE)

    assert tokens == SpotifyTokens(
        access_token="at", refresh_token="rt", scope="streaming user-read-email"
    )
    # 돌려준 권한은 Spotify가 응답한 값이다. 요청한 네 권한이 아니다.
    assert tokens.scope.split(" ") != REQUESTED_SCOPES
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    # 쿼리가 붙지 않은 주소와 정확히 같다. 코드나 secret을 주소에 담으면 실패한다.
    assert str(request.url) == TOKEN_ENDPOINT
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.headers["authorization"] == BASIC_AUTHORIZATION
    assert base64.b64decode(request.headers["authorization"].removeprefix("Basic ")) == (
        b"0123456789abcdef0123456789abcdef:test-secret"
    )
    pairs = form_pairs(request)
    assert len(pairs) == 3, pairs
    assert dict(pairs) == {
        "grant_type": "authorization_code",
        "code": CODE,
        "redirect_uri": CALLBACK_URL,
    }
    assert dict(pairs)["redirect_uri"] == authorization_redirect_uri
    body = request.content.decode("ascii")
    assert TEST_SPOTIFY_CLIENT_SECRET not in body
    assert TEST_SPOTIFY_CLIENT_ID not in body
    assert "code_verifier" not in body
    assert request.extensions["timeout"] == TIMEOUT


# --- TC-6.6.4 코드 교환의 실패 --------------------------------------------------------------


def exchange_body_without(name: str) -> dict[str, object]:
    return {key: value for key, value in MARKED_EXCHANGE_BODY.items() if key != name}


EXCHANGE_FAILURES = [
    pytest.param(
        respond(
            400,
            json={
                "error": "invalid_grant",
                "error_description": f"Invalid authorization code {ACCESS_TOKEN_MARKER}",
            },
        ),
        id="400-invalid-grant",
    ),
    # 본문에 토큰이 다 있어도 200이 아니면 실패다. 상태 코드를 보지 않으면 통과해 버린다.
    pytest.param(respond(400, json=MARKED_EXCHANGE_BODY), id="400-with-tokens"),
    pytest.param(respond(500, text=f"<html>{ACCESS_TOKEN_MARKER}</html>"), id="500"),
    pytest.param(fail_with(httpx.ConnectError), id="connect-error"),
    pytest.param(fail_with(httpx.ReadTimeout), id="read-timeout"),
    pytest.param(fail_with(httpx.ConnectTimeout), id="connect-timeout"),
    pytest.param(respond(200, text=f"<html>{ACCESS_TOKEN_MARKER}</html>"), id="200-not-json"),
    pytest.param(respond(200, content=b""), id="200-empty"),
    pytest.param(
        respond(200, content=b"\xff\xfe" + ACCESS_TOKEN_MARKER.encode()), id="200-not-utf8"
    ),
    pytest.param(respond(200, json=[MARKED_EXCHANGE_BODY]), id="200-json-array"),
    pytest.param(
        respond(200, json=exchange_body_without("refresh_token")), id="200-without-refresh-token"
    ),
    pytest.param(respond(200, json=exchange_body_without("scope")), id="200-without-scope"),
    pytest.param(
        respond(200, json=exchange_body_without("access_token")), id="200-without-access-token"
    ),
    pytest.param(
        respond(200, json={**MARKED_EXCHANGE_BODY, "refresh_token": ""}),
        id="200-empty-refresh-token",
    ),
    pytest.param(
        respond(200, json={**MARKED_EXCHANGE_BODY, "refresh_token": None}),
        id="200-null-refresh-token",
    ),
    pytest.param(
        respond(200, json={**MARKED_EXCHANGE_BODY, "access_token": 12345}),
        id="200-number-access-token",
    ),
    pytest.param(respond(200, json={**MARKED_EXCHANGE_BODY, "scope": ""}), id="200-empty-scope"),
    # 데이터베이스가 담을 수 없는 글자(U+0000, 짝이 없는 서로게이트)가 든 권한은 해석할 수 없는
    # 응답이다. 그대로 넘기면 저장할 때 데이터베이스의 오류가 되어 failed가 아니라 500이다(2차 리뷰
    # COR-1). 짝이 없는 서로게이트는 UTF-8로 적을 수 없으므로 JSON의 이스케이프로 보낸다.
    pytest.param(
        respond(
            200, content=json.dumps({**MARKED_EXCHANGE_BODY, "scope": "streaming\x00x"}).encode()
        ),
        id="200-scope-with-nul",
    ),
    pytest.param(
        respond(
            200, content=json.dumps({**MARKED_EXCHANGE_BODY, "scope": "streaming\ud800"}).encode()
        ),
        id="200-scope-with-lone-surrogate",
    ),
    # 짝이 없는 서로게이트가 든 토큰은 UTF-8로 적을 수 없으므로 해석할 수 없는 응답이다. 그대로
    # 넘기면 refresh token은 암호화할 때, access token은 헤더나 응답의 본문으로 적을 때 인코딩
    # 오류가 나서 콜백이 failed가 아니라 500이 된다.
    pytest.param(
        respond(
            200,
            content=json.dumps(
                {**MARKED_EXCHANGE_BODY, "access_token": f"{ACCESS_TOKEN_MARKER}\ud800"}
            ).encode(),
        ),
        id="200-access-token-with-lone-surrogate",
    ),
    pytest.param(
        respond(
            200,
            content=json.dumps(
                {**MARKED_EXCHANGE_BODY, "refresh_token": f"{NEW_REFRESH_TOKEN_MARKER}\ud800"}
            ).encode(),
        ),
        id="200-refresh-token-with-lone-surrogate",
    ),
    pytest.param(redirect_once(TOKEN_ENDPOINT, respond(200, json=MARKED_EXCHANGE_BODY)), id="302"),
]


@pytest.mark.parametrize("handler", EXCHANGE_FAILURES)
async def test_failed_code_exchange_raises_only_the_general_error(handler: Handler) -> None:
    """TC-6.6.4: 어느 실패든 타입이 정확히 SpotifyError이고, 다시 보내거나 따라가지 않는다.

    코드 교환은 SpotifyGrantRevokedError를 던지지 않는다. httpx의 예외도 그대로 나가지 않는다.
    """
    provider, requests = fake_spotify(handler)

    with pytest.raises((SpotifyError, SpotifyGrantRevokedError, httpx.HTTPError)) as caught:
        await provider.exchange_code(CODE)

    assert type(caught.value) is SpotifyError
    assert [str(request.url) for request in requests] == [TOKEN_ENDPOINT]
    assert_no_secret(caught.value)


# --- TC-6.6.5 등록 확인 -------------------------------------------------------------------


async def test_registration_check_sends_one_get_with_the_bearer_token() -> None:
    """TC-6.6.5: 프로필의 주소에 GET을 한 번 보내고 access token을 Bearer 헤더로 붙인다."""
    provider, requests = fake_spotify(respond(200, json=PROFILE_BODY))

    registered = await provider.is_registered("at")

    assert registered is True
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "GET"
    assert str(request.url) == PROFILE_ENDPOINT
    assert request.headers["authorization"] == "Bearer at"
    assert request.content == b""
    assert request.extensions["timeout"] == TIMEOUT


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        pytest.param(200, PROFILE_BODY, True, id="200"),
        pytest.param(
            403,
            {"error": {"status": 403, "message": f"not registered {PROFILE_MARKER}"}},
            False,
            id="403",
        ),
    ],
)
async def test_registration_is_true_for_200_and_false_for_403(
    status: int, body: dict[str, object], expected: bool
) -> None:
    """TC-6.6.5: 돌려준 값은 불리언 그 자체이며 프로필의 내용이 없다."""
    provider, _ = fake_spotify(respond(status, json=body))

    registered = await provider.is_registered("at")

    assert registered is expected


@pytest.mark.parametrize(
    "handler",
    [
        pytest.param(respond(401, json={"error": {"status": 401}}), id="401"),
        pytest.param(respond(429, headers={"retry-after": "3"}), id="429"),
        pytest.param(respond(500, text=f"<html>{PROFILE_MARKER}</html>"), id="500"),
        pytest.param(respond(404, json=PROFILE_BODY), id="404"),
        # 200이 아닌 2xx도 "등록됨"이 아니다.
        pytest.param(respond(204), id="204"),
        pytest.param(fail_with(httpx.ConnectError), id="connect-error"),
        pytest.param(fail_with(httpx.ReadTimeout), id="read-timeout"),
        pytest.param(redirect_once(PROFILE_ENDPOINT, respond(200, json=PROFILE_BODY)), id="302"),
    ],
)
async def test_registration_check_failure_raises_only_the_general_error(handler: Handler) -> None:
    """TC-6.6.5: 200과 403이 아닌 응답과 통신의 실패는 "등록되지 않음"이 아니라 일반 실패다."""
    provider, requests = fake_spotify(handler)

    with pytest.raises((SpotifyError, SpotifyGrantRevokedError, httpx.HTTPError)) as caught:
        await provider.is_registered(ACCESS_TOKEN_MARKER)

    assert type(caught.value) is SpotifyError
    assert [str(request.url) for request in requests] == [PROFILE_ENDPOINT]
    assert_no_secret(caught.value)


async def test_access_token_that_cannot_be_a_header_is_a_general_error() -> None:
    """헤더에 담을 수 없는 access token이면 요청하지 않고 일반 실패다.

    httpx는 ASCII가 아닌 헤더 값에서 그 값을 담은 UnicodeEncodeError를 낸다. 그 예외가 그대로
    나가거나 원인으로 이어지면 토큰이 문구에 남는다.
    """
    provider, requests = fake_spotify(respond(200, json=PROFILE_BODY))

    with pytest.raises((SpotifyError, SpotifyGrantRevokedError, ValueError)) as caught:
        await provider.is_registered(f"토큰-{ACCESS_TOKEN_MARKER}")

    assert type(caught.value) is SpotifyError
    assert requests == []
    assert_no_secret(caught.value)


# --- TC-6.6.6 refresh token으로 토큰을 받기 -----------------------------------------------------


async def test_refresh_posts_the_form_with_basic_authorization() -> None:
    """TC-6.6.6: 폼의 쌍은 정확히 둘이고, Client ID와 secret은 Basic 헤더로만 보낸다."""
    provider, requests = fake_spotify(
        respond(200, json={"access_token": "at2", "expires_in": 3600, "scope": "streaming"})
    )

    await provider.refresh_access_token("rt")

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == TOKEN_ENDPOINT
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.headers["authorization"] == BASIC_AUTHORIZATION
    pairs = form_pairs(request)
    assert len(pairs) == 2, pairs
    assert dict(pairs) == {"grant_type": "refresh_token", "refresh_token": "rt"}
    body = request.content.decode("ascii")
    assert TEST_SPOTIFY_CLIENT_SECRET not in body
    assert TEST_SPOTIFY_CLIENT_ID not in body
    assert request.extensions["timeout"] == TIMEOUT


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            {"access_token": "at2", "expires_in": 3600, "scope": "streaming"},
            SpotifyAccessToken(access_token="at2", expires_in_seconds=3600, refresh_token=None),
            id="without-new-refresh-token",
        ),
        pytest.param(
            {
                "access_token": "at2",
                "expires_in": 3600,
                "scope": "streaming",
                "refresh_token": "rt2",
            },
            SpotifyAccessToken(access_token="at2", expires_in_seconds=3600, refresh_token="rt2"),
            id="with-new-refresh-token",
        ),
        pytest.param(
            {"access_token": "at2", "expires_in": 1800, "scope": "streaming"},
            SpotifyAccessToken(access_token="at2", expires_in_seconds=1800, refresh_token=None),
            id="1800-without-new-refresh-token",
        ),
        pytest.param(
            {"access_token": "at2", "expires_in": 1800, "refresh_token": "rt2"},
            SpotifyAccessToken(access_token="at2", expires_in_seconds=1800, refresh_token="rt2"),
            id="1800-with-new-refresh-token",
        ),
        # 비어 있지 않은 문자열이 아니면 새 refresh token이 없는 것이다.
        pytest.param(
            {"access_token": "at2", "expires_in": 3600, "refresh_token": ""},
            SpotifyAccessToken(access_token="at2", expires_in_seconds=3600, refresh_token=None),
            id="empty-new-refresh-token",
        ),
        pytest.param(
            {"access_token": "at2", "expires_in": 3600, "refresh_token": None},
            SpotifyAccessToken(access_token="at2", expires_in_seconds=3600, refresh_token=None),
            id="null-new-refresh-token",
        ),
        # 받는 가장 긴 유효 시간이다. 1초 더 길면 실패다(TC-6.6.7의 표).
        pytest.param(
            {"access_token": "at2", "expires_in": ONE_YEAR_SECONDS},
            SpotifyAccessToken(
                access_token="at2", expires_in_seconds=ONE_YEAR_SECONDS, refresh_token=None
            ),
            id="a-year-is-the-longest-lifetime",
        ),
    ],
)
async def test_refresh_returns_a_new_refresh_token_only_when_spotify_gives_one(
    body: dict[str, object], expected: SpotifyAccessToken
) -> None:
    """TC-6.6.6: 받은 새 값은 버리지 않고, 없을 때 보낸 옛 값(rt)을 새 값인 것처럼 담지 않는다."""
    provider, _ = fake_spotify(respond(200, json=body))

    access = await provider.refresh_access_token("rt")

    # 같음의 비교에는 토큰도 든다(app/core/ports.py의 SpotifyAccessToken).
    assert access == expected
    assert access.refresh_token != "rt"


# --- TC-6.6.7 끊어진 연결과 일반 실패 ---------------------------------------------------------

REFRESH_FAILURES = [
    pytest.param(
        respond(400, json={"error": "invalid_grant", "error_description": "Invalid refresh token"}),
        SpotifyGrantRevokedError,
        id="400-invalid-grant",
    ),
    pytest.param(
        respond(400, json={"error": "invalid_client", "error_description": "Invalid client"}),
        SpotifyError,
        id="400-invalid-client",
    ),
    # 본문에 그 글자가 있어도 JSON이 아니면 끊어진 연결로 보지 않는다.
    pytest.param(respond(400, text="invalid_grant"), SpotifyError, id="400-not-json"),
    pytest.param(respond(400, json=["invalid_grant"]), SpotifyError, id="400-json-array"),
    pytest.param(
        respond(400, json={"error": "invalid_grant "}), SpotifyError, id="400-error-with-space"
    ),
    pytest.param(
        respond(400, json={"error": ["invalid_grant"]}), SpotifyError, id="400-error-list"
    ),
    pytest.param(
        respond(400, json={"error_description": "invalid_grant"}),
        SpotifyError,
        id="400-without-error",
    ),
    pytest.param(respond(401, json={"error": "invalid_client"}), SpotifyError, id="401"),
    pytest.param(respond(500, text=f"<html>{ACCESS_TOKEN_MARKER}</html>"), SpotifyError, id="500"),
    pytest.param(respond(503, text="Service Unavailable"), SpotifyError, id="503"),
    pytest.param(fail_with(httpx.ConnectError), SpotifyError, id="connect-error"),
    pytest.param(fail_with(httpx.ReadTimeout), SpotifyError, id="read-timeout"),
    pytest.param(fail_with(httpx.ConnectTimeout), SpotifyError, id="connect-timeout"),
    pytest.param(
        respond(200, json={k: v for k, v in MARKED_REFRESH_BODY.items() if k != "access_token"}),
        SpotifyError,
        id="200-without-access-token",
    ),
    pytest.param(
        respond(200, json={k: v for k, v in MARKED_REFRESH_BODY.items() if k != "expires_in"}),
        SpotifyError,
        id="200-without-expires-in",
    ),
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "access_token": ""}),
        SpotifyError,
        id="200-empty-access-token",
    ),
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": "3600"}),
        SpotifyError,
        id="200-string-expires-in",
    ),
    # 불리언은 정수로 보지 않는다. JSON의 true는 파이썬에서 int의 하위 클래스인 True다.
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": True}),
        SpotifyError,
        id="200-boolean-expires-in",
    ),
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": 0}),
        SpotifyError,
        id="200-zero-expires-in",
    ),
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": -1}),
        SpotifyError,
        id="200-negative-expires-in",
    ),
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": 3600.5}),
        SpotifyError,
        id="200-float-expires-in",
    ),
    # 1년보다 긴 유효 시간은 해석할 수 없는 응답이다. 10**12초를 그대로 넘기면 service가 만료 시각을
    # 계산하다 OverflowError로 500이 된다(2차 리뷰 COR-1).
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": ONE_YEAR_SECONDS + 1}),
        SpotifyError,
        id="200-expires-in-over-a-year",
    ),
    pytest.param(
        respond(200, json={**MARKED_REFRESH_BODY, "expires_in": 10**12}),
        SpotifyError,
        id="200-expires-in-beyond-the-date-range",
    ),
    # 짝이 없는 서로게이트가 든 토큰은 UTF-8로 적을 수 없으므로 해석할 수 없는 응답이다. 그대로
    # 넘기면 access token은 응답의 본문으로 적을 때, 새 refresh token은 암호화할 때 인코딩 오류가
    # 나서 토큰 경로가 502가 아니라 500이 된다. 새 refresh token은 빈 값이나 null과 달리 "없는
    # 것"으로 보지 않는다. Spotify가 값을 주었는데 쓸 수 없는 것이기 때문이다.
    pytest.param(
        respond(
            200,
            content=json.dumps(
                {**MARKED_REFRESH_BODY, "access_token": f"{ACCESS_TOKEN_MARKER}\ud800"}
            ).encode(),
        ),
        SpotifyError,
        id="200-access-token-with-lone-surrogate",
    ),
    pytest.param(
        respond(
            200,
            content=json.dumps(
                {**MARKED_REFRESH_BODY, "refresh_token": f"{NEW_REFRESH_TOKEN_MARKER}\ud800"}
            ).encode(),
        ),
        SpotifyError,
        id="200-new-refresh-token-with-lone-surrogate",
    ),
    pytest.param(
        respond(200, text=f"<html>{ACCESS_TOKEN_MARKER}</html>"), SpotifyError, id="200-not-json"
    ),
    # 200의 본문에 그 오류가 있어도 끊어진 연결로 보지 않는다. 200이 아닌 응답만 본다.
    pytest.param(
        respond(200, json={"error": "invalid_grant"}), SpotifyError, id="200-invalid-grant"
    ),
    pytest.param(
        redirect_once(TOKEN_ENDPOINT, respond(200, json=MARKED_REFRESH_BODY)),
        SpotifyError,
        id="302",
    ),
]


@pytest.mark.parametrize(("handler", "expected"), REFRESH_FAILURES)
async def test_refresh_failure_is_revoked_only_for_invalid_grant(
    handler: Handler, expected: type[Exception]
) -> None:
    """TC-6.6.7: 200이 아닌 응답의 JSON 본문에서 error가 정확히 invalid_grant이면 끊어진 연결이다.

    두 예외는 서로 다른 타입이고, 타입을 정확히 견준다. 보낸 refresh token은 고유한 표식이며 예외와
    그 원인들의 문구에 없다.
    """
    # 전제: 두 예외는 어느 쪽도 다른 쪽의 하위 클래스가 아니다. 하위 클래스이면 아래의 정확한
    # 견주기 말고도 isinstance로 섞일 수 있다.
    assert not issubclass(SpotifyGrantRevokedError, SpotifyError)
    assert not issubclass(SpotifyError, SpotifyGrantRevokedError)
    provider, requests = fake_spotify(handler)

    with pytest.raises((SpotifyError, SpotifyGrantRevokedError, httpx.HTTPError)) as caught:
        await provider.refresh_access_token(REFRESH_TOKEN_MARKER)

    assert type(caught.value) is expected
    assert [str(request.url) for request in requests] == [TOKEN_ENDPOINT]
    assert_no_secret(caught.value)


# --- 세 요청의 제한 시간, 담아 두지 않는 클라이언트, 보낼 수 없는 secret -----------------------


def route(request: httpx.Request) -> httpx.Response:
    """세 요청 모두에 정상 응답을 주는 가짜. 토큰의 주소는 폼의 grant_type으로 가른다."""
    if str(request.url) == PROFILE_ENDPOINT:
        return httpx.Response(200, json=PROFILE_BODY)
    grant_type = dict(form_pairs(request)).get("grant_type")
    if grant_type == "authorization_code":
        return httpx.Response(200, json=MARKED_EXCHANGE_BODY)
    return httpx.Response(200, json=MARKED_REFRESH_BODY)


async def call_everything(provider: SpotifyWebProvider) -> None:
    """어댑터의 세 요청을 차례로 보낸다. 넘기는 값은 모두 표식이다."""
    await provider.exchange_code(CODE_MARKER)
    await provider.is_registered(ACCESS_TOKEN_MARKER)
    await provider.refresh_access_token(REFRESH_TOKEN_MARKER)


async def test_every_request_has_a_ten_second_timeout() -> None:
    provider, requests = fake_spotify(route)

    await call_everything(provider)

    assert spotify.REQUEST_TIMEOUT_SECONDS == 10.0
    assert [(request.method, str(request.url)) for request in requests] == [
        ("POST", TOKEN_ENDPOINT),
        ("GET", PROFILE_ENDPOINT),
        ("POST", TOKEN_ENDPOINT),
    ]
    assert [request.extensions["timeout"] for request in requests] == [TIMEOUT] * 3


async def test_adapter_does_not_keep_an_http_client() -> None:
    """요청들이 함께 쓰는 객체이므로(app/core/spotify.py) 클라이언트를 담아 두지 않는다."""
    provider, _ = fake_spotify(route)

    await call_everything(provider)

    assert [
        value for value in vars(provider).values() if isinstance(value, httpx.AsyncClient)
    ] == []


async def test_unencodable_client_secret_is_a_general_error_without_the_secret() -> None:
    """UTF-8로 바꿀 수 없는 secret(짝이 없는 서로게이트)이면 요청하지 않고 일반 실패다.

    UnicodeEncodeError는 그 값을 담고 있으므로, 그대로 나가거나 원인으로 이어지면 안 된다.
    """
    secret = f"bad\ud800{TEST_SPOTIFY_CLIENT_SECRET}"
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return route(request)

    provider = SpotifyWebProvider(
        client_id=TEST_SPOTIFY_CLIENT_ID,
        client_secret=secret,
        redirect_uri=CALLBACK_URL,
        transport=httpx.MockTransport(record),
    )

    for call in (
        lambda: provider.exchange_code(CODE),
        lambda: provider.refresh_access_token(REFRESH_TOKEN_MARKER),
    ):
        with pytest.raises((SpotifyError, SpotifyGrantRevokedError, ValueError)) as caught:
            await call()
        assert type(caught.value) is SpotifyError
        assert_no_secret(caught.value, secret)
    assert requests == []


# --- 어댑터 자신의 로그 ----------------------------------------------------------------
#
# 예외만이 아니라, 어댑터가 남기는 로그에도 코드, 토큰, secret, 응답의 본문이 없어야 한다(E6 "못
# 박을 것"). 서버에서 LOG_LEVEL이 걸리는 것은 `app` 로거와 그 아래이므로(app/core/log_config.py),
# 그 로거를 DEBUG로 모은다.


def start_capturing_app_debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    # 이 캡처가 어댑터 로거의 DEBUG를 받는지 먼저 확인한다. 받지 못하면 아래의 확인이 비어 버린다.
    logging.getLogger(ADAPTER_LOGGER).debug("canary-adapter-debug")
    assert "canary-adapter-debug" in caplog.text


def assert_no_secret_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    texts = [caplog.text, *(record.getMessage() for record in caplog.records)]
    for secret in SECRETS:
        for text in texts:
            assert secret not in text, (secret, text)


async def test_successful_requests_log_no_secret(caplog: pytest.LogCaptureFixture) -> None:
    provider, _ = fake_spotify(route)
    start_capturing_app_debug_logs(caplog)

    tokens = await provider.exchange_code(CODE_MARKER)
    registered = await provider.is_registered(ACCESS_TOKEN_MARKER)
    access = await provider.refresh_access_token(REFRESH_TOKEN_MARKER)

    assert tokens.refresh_token == NEW_REFRESH_TOKEN_MARKER
    assert registered is True
    assert access.refresh_token == NEW_REFRESH_TOKEN_MARKER
    assert_no_secret_in_logs(caplog)


@pytest.mark.parametrize(
    "handler",
    [
        pytest.param(
            respond(400, json={"error": "invalid_grant", "error_description": ACCESS_TOKEN_MARKER}),
            id="400-invalid-grant",
        ),
        pytest.param(respond(500, text=f"<html>{ACCESS_TOKEN_MARKER}</html>"), id="500"),
        pytest.param(respond(401, text=f"<html>{ACCESS_TOKEN_MARKER}</html>"), id="401"),
        pytest.param(fail_with(httpx.ConnectError), id="connect-error"),
    ],
)
async def test_failed_requests_log_no_secret(
    caplog: pytest.LogCaptureFixture, handler: Handler
) -> None:
    provider, _ = fake_spotify(handler)
    start_capturing_app_debug_logs(caplog)

    for call in (
        lambda: provider.exchange_code(CODE_MARKER),
        lambda: provider.is_registered(ACCESS_TOKEN_MARKER),
        lambda: provider.refresh_access_token(REFRESH_TOKEN_MARKER),
    ):
        with pytest.raises((SpotifyError, SpotifyGrantRevokedError)):
            await call()

    assert_no_secret_in_logs(caplog)
