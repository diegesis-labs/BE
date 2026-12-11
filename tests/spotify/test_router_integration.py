"""Spotify 연결의 경로를 실제 데이터베이스와 실제 Fernet 어댑터로 이은 통합 테스트.

docs/backlog/epic-6/testcase.md의 TC-6.8.12, TC-6.8.13, TC-6.8.14, TC-6.8.21과, TC-6.8.19의 뒤
부분(TC-6.8.12와 TC-6.8.13의 흐름)을 확인한다. 가짜 포트로 본 경로의 동작은
tests/spotify/test_router.py가 본다.

- 데이터베이스는 마이그레이션한 실제 데이터베이스(clean_db)다. 로그인 상태는
  tests/support/recommendation.py의 store_normal_logins로 만든다. 그래서 사용자는 READER_ID와
  OTHER_ID이고 둘 다 허용 목록에 user로 있다.
- TokenCipher는 가짜로 바꾸지 않는다. SPOTIFY_TOKEN_ENCRYPTION_KEY에 테스트가 만든 키를 넣고,
  create_app()이 넣은 token_cipher_from_settings가 실제 Fernet 어댑터를 만들게 둔다. 저장소도 실제
  것이다.
- SpotifyProvider는 TC-6.8.12 ~ TC-6.8.14에서 tests/support/spotify.py의 가짜를
  get_spotify_provider에 끼우고, TC-6.8.21에서는 tests/adapters/test_spotify.py의 fake_spotify로
  httpx.MockTransport를 끼운 실제 어댑터(SpotifyWebProvider)를 끼운다. 네트워크에 닿지 않는다.
- 연결은 실제 저장소로 넣고 커밋한다. 암호문은 테스트의 키로 refresh-1을 암호화한 값이다.
  spotify_connections의 행은 요청과 다른 새 엔진으로 읽는다(tests/spotify/test_repository.py의
  stored_rows). 그래서 커밋되지 않은 변경은 보이지 않는다.
"""

import asyncio
import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.database import create_engine, create_session_factory
from app.core.ports import (
    SpotifyAccessToken,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyProvider,
)
from app.core.spotify import get_spotify_provider
from app.main import create_app
from app.spotify.repository import SpotifyRepository
from tests.adapters.test_spotify import (
    PROFILE_ENDPOINT,
    TOKEN_ENDPOINT,
    fake_spotify,
    form_pairs,
    spotify_env_values,
    use_env,
)
from tests.auth.test_router import set_cookies
from tests.conftest import run_in_new_event_loop
from tests.music.test_repository import LOCK_POLL_SECONDS, lock_waiters
from tests.spotify.test_repository import stored_rows
from tests.support.openapi import mismatches, operation, response_schema
from tests.support.recommendation import OTHER_ID, READER_ID, store_normal_logins
from tests.support.settings import TEST_SPOTIFY_CLIENT_SECRET, TEST_SPOTIFY_FRONTEND_URL
from tests.support.spotify import (
    SPOTIFY_ACCESS_TOKEN,
    SPOTIFY_CODE,
    SPOTIFY_EXPIRES_IN_SECONDS,
    SPOTIFY_GRANTED_SCOPE,
    SPOTIFY_REFRESH_TOKEN,
    SPOTIFY_REFRESHED_ACCESS_TOKEN,
    FakeSpotifyProvider,
)

pytestmark = pytest.mark.integration

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"
STATE_COOKIE = "diegesis_spotify_state"
CONNECT_PATH = "/api/spotify/connect"
CALLBACK_PATH = "/api/spotify/callback"
TOKEN_PATH = "/api/spotify/token"
CONNECTION_PATH = "/api/spotify/connection"
FRONTEND_URL = TEST_SPOTIFY_FRONTEND_URL  # http://127.0.0.1:5173
KEY_SETTING = "SPOTIFY_TOKEN_ENCRYPTION_KEY"

# other가 가진 연결. reader의 연결을 지울 때 이 행이 그대로인지 본다.
OTHER_REFRESH_TOKEN = "other-refresh-1"
OTHER_SCOPE = "streaming"
# TC-6.8.14에서 가짜가 refresh-1에 함께 주는 새 refresh token과, 그 값으로 받는 access token.
NEW_REFRESH_TOKEN = "refresh-2"
NEXT_ACCESS_TOKEN = "access-3"
# 가짜가 던지는 예외의 문구. 응답의 본문과 로그에 실리지 않아야 한다.
SPOTIFY_FAILURE_TEXT = "spotify-failure-text-5a8e"
REVOKED_TEXT = "revoked-text-3b7f"

NOT_CONNECTED_BODY = {
    "code": "SPOTIFY_NOT_CONNECTED",
    "message": "Spotify가 연결되어 있지 않습니다.",
}
BAD_GATEWAY_BODY = {
    "code": "BAD_GATEWAY",
    "message": "바깥 서비스와 통신하지 못했습니다. 잠시 뒤에 다시 시도해 주세요.",
}

ENSURE = ("ensure_configured",)

# 겹친 요청을 기다리는 상한. 풀리지 않는 기다림이 테스트를 멈추지 않고 실패하게 한다.
OVERLAP_TIMEOUT_SECONDS = 30


# --- 준비 -----------------------------------------------------------------------


@dataclass(frozen=True)
class World:
    """데이터베이스의 주소, 테스트의 암호화 키, 두 사람의 로그인 쿠키 값."""

    url: str
    key: str
    reader: str  # READER_ID의 쿠키 값
    other: str  # OTHER_ID의 쿠키 값


@pytest.fixture
def world(clean_db: str, monkeypatch: pytest.MonkeyPatch) -> World:
    """testcase.md의 "정상 상태"의 설정과 두 사람의 로그인 상태."""
    values = spotify_env_values()
    use_env(monkeypatch, values)
    tokens = store_normal_logins(clean_db)
    return World(
        url=clean_db, key=values[KEY_SETTING], reader=tokens["reader"], other=tokens["other"]
    )


def encrypt(key: str, plaintext: str) -> str:
    return Fernet(key.encode("ascii")).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(key: str, ciphertext: str) -> str:
    return Fernet(key.encode("ascii")).decrypt(ciphertext.encode("ascii")).decode("utf-8")


def put_connection(url: str, user_id: UUID, *, refresh_token_encrypted: str, scope: str) -> None:
    """실제 저장소로 그 사용자의 연결을 넣고 커밋한다. 앱과 다른 엔진이다."""

    async def run() -> None:
        engine = create_engine(url)
        try:
            async with create_session_factory(engine)() as session:
                await SpotifyRepository(session).upsert_connection(
                    user_id, refresh_token_encrypted=refresh_token_encrypted, scope=scope
                )
                await session.commit()
        finally:
            await engine.dispose()

    run_in_new_event_loop(run())


def connections(url: str) -> dict[UUID, list[tuple[str, str]]]:
    """사용자 ID → 그 사용자의 (암호문, 권한)의 목록. 요청과 다른 새 엔진으로 읽는다."""

    async def run() -> dict[UUID, list[tuple[str, str]]]:
        engine = create_engine(url)
        try:
            found = await stored_rows(engine)
        finally:
            await engine.dispose()
        return {
            user_id: [(row.refresh_token_encrypted, row.scope) for row in rows]
            for user_id, rows in found.items()
        }

    return run_in_new_event_loop(run())


def make_app(provider: SpotifyProvider) -> FastAPI:
    """provider만 바꾼 앱. TokenCipher와 저장소는 create_app()이 넣은 실제 것이다."""
    app = create_app()
    app.dependency_overrides[get_spotify_provider] = lambda: provider
    return app


def send(
    client: TestClient,
    method: str,
    url: str,
    *,
    token: str,
    state_cookie: str | None = None,
    params: Mapping[str, str] | None = None,
) -> httpx.Response:
    """로그인 쿠키를 붙여 보낸다. GET이 아니면 Origin을 붙인다."""
    client.cookies.clear()
    cookies = [f"{SESSION_COOKIE}={token}"]
    if state_cookie is not None:
        cookies.append(f"{STATE_COOKIE}={state_cookie}")
    headers = {"Cookie": "; ".join(cookies)}
    if method != "GET":
        headers["Origin"] = FRONTEND_URL
    return client.request(method, url, params=dict(params or {}), headers=headers)


def capture_logs(caplog: pytest.LogCaptureFixture) -> None:
    """모든 로거를 DEBUG부터 모은다. 테스트의 클라이언트(httpx)가 남기는 요청 주소는 뺀다."""
    caplog.set_level(logging.WARNING, logger="httpx")
    caplog.set_level(logging.DEBUG)


def assert_absent(texts: list[str], *secrets: str) -> None:
    for secret in secrets:
        assert secret, "빈 문자열은 어디에나 들어 있다"
        for text in texts:
            assert secret not in text, secret


def documented_mismatches(
    document: dict[str, Any], method: str, path: str, response: httpx.Response
) -> list[str]:
    """실제 응답의 본문이 문서에 실린 그 상태 코드의 스키마에 어긋나는 곳."""
    documented = operation(document, method, path)["responses"][str(response.status_code)]
    return mismatches(document, response_schema(document, documented), response.json())


# --- TC-6.8.12 Spotify가 받지 않는 연결과 복호화할 수 없는 연결 ----------------------------------


@dataclass(frozen=True)
class UnusableCase:
    id: str
    # reader의 연결에 넣을 암호문을 테스트의 키로 만든다.
    ciphertext: Callable[[str], str]
    revoked: bool  # 가짜가 "그 연결을 더는 받지 않는다"는 예외를 던지는가
    calls: list[tuple[object, ...]]  # 두 요청에서 가짜가 받는 호출


UNUSABLE_CASES = (
    UnusableCase(
        "spotify-revoked-the-grant",
        lambda key: encrypt(key, SPOTIFY_REFRESH_TOKEN),
        revoked=True,
        # 실제 Fernet 어댑터가 테스트의 키로 복호화한 평문이 Spotify에 간다.
        calls=[ENSURE, ("refresh_access_token", SPOTIFY_REFRESH_TOKEN), ENSURE],
    ),
    UnusableCase(
        "encrypted-with-another-key",
        lambda key: encrypt(Fernet.generate_key().decode("ascii"), SPOTIFY_REFRESH_TOKEN),
        revoked=False,
        calls=[ENSURE, ENSURE],
    ),
)


@pytest.mark.parametrize("case", UNUSABLE_CASES, ids=lambda case: case.id)
def test_unusable_connection_is_deleted_for_good_and_answered_as_not_connected(
    world: World, caplog: pytest.LogCaptureFixture, case: UnusableCase
) -> None:
    """TC-6.8.12. 두 경우 모두 404이고, 응답 뒤에 새 연결로 읽으면 reader의 행이 없다.

    삭제가 커밋되어야 새 연결에서 행이 없다. 토큰 경로가 404를 예외로 던지면 삭제가 되돌려져 행이
    남는다. 다시 요청해도 404이고 other의 행은 그대로다.
    """
    reader_ciphertext = case.ciphertext(world.key)
    other_ciphertext = encrypt(world.key, OTHER_REFRESH_TOKEN)
    put_connection(
        world.url, READER_ID, refresh_token_encrypted=reader_ciphertext, scope=SPOTIFY_GRANTED_SCOPE
    )
    put_connection(world.url, OTHER_ID, refresh_token_encrypted=other_ciphertext, scope=OTHER_SCOPE)
    provider = FakeSpotifyProvider()
    if case.revoked:
        provider.refresh_error = SpotifyGrantRevokedError(REVOKED_TEXT)
    capture_logs(caplog)

    with TestClient(make_app(provider)) as client:
        first = send(client, "POST", TOKEN_PATH, token=world.reader)
        after_first = connections(world.url)
        second = send(client, "POST", TOKEN_PATH, token=world.reader)
        document = client.get(OPENAPI_PATH).json()

    remaining = {OTHER_ID: [(other_ciphertext, OTHER_SCOPE)]}
    for response in (first, second):
        assert response.status_code == 404, response.text
        assert response.json() == NOT_CONNECTED_BODY
        assert documented_mismatches(document, "POST", TOKEN_PATH, response) == []
    assert after_first == remaining
    assert connections(world.url) == remaining
    assert provider.calls == case.calls
    # TC-6.8.19의 뒤 부분. 전제: 서버의 기록을 실제로 모았다(service가 연결을 지운 기록).
    assert "Spotify 연결을 지움" in caplog.text
    assert_absent(
        [caplog.text, first.text, second.text],
        SPOTIFY_REFRESH_TOKEN,
        OTHER_REFRESH_TOKEN,
        reader_ciphertext,
        other_ciphertext,
        world.key,
        TEST_SPOTIFY_CLIENT_SECRET,
    )
    assert REVOKED_TEXT not in first.text


# --- TC-6.8.13 Spotify의 일시적인 실패 -----------------------------------------------------------


def test_other_spotify_failure_is_502_and_keeps_the_connection(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """TC-6.8.13. 502 BAD_GATEWAY이고 본문에 예외의 문구가 없으며, reader의 행이 그대로다."""
    reader_ciphertext = encrypt(world.key, SPOTIFY_REFRESH_TOKEN)
    other_ciphertext = encrypt(world.key, OTHER_REFRESH_TOKEN)
    put_connection(
        world.url, READER_ID, refresh_token_encrypted=reader_ciphertext, scope=SPOTIFY_GRANTED_SCOPE
    )
    put_connection(world.url, OTHER_ID, refresh_token_encrypted=other_ciphertext, scope=OTHER_SCOPE)
    provider = FakeSpotifyProvider()
    provider.refresh_error = SpotifyError(SPOTIFY_FAILURE_TEXT)
    capture_logs(caplog)

    with TestClient(make_app(provider)) as client:
        response = send(client, "POST", TOKEN_PATH, token=world.reader)
        document = client.get(OPENAPI_PATH).json()

    assert response.status_code == 502, response.text
    assert response.json() == BAD_GATEWAY_BODY
    assert SPOTIFY_FAILURE_TEXT not in response.text
    assert documented_mismatches(document, "POST", TOKEN_PATH, response) == []
    assert connections(world.url) == {
        READER_ID: [(reader_ciphertext, SPOTIFY_GRANTED_SCOPE)],
        OTHER_ID: [(other_ciphertext, OTHER_SCOPE)],
    }
    assert provider.calls == [ENSURE, ("refresh_access_token", SPOTIFY_REFRESH_TOKEN)]
    # TC-6.8.19의 뒤 부분. 전제: 서버의 기록을 실제로 모았다(service가 실패를 남긴 기록).
    assert "Spotify 토큰 발급 실패" in caplog.text
    assert_absent(
        [caplog.text, response.text],
        SPOTIFY_REFRESH_TOKEN,
        reader_ciphertext,
        world.key,
        TEST_SPOTIFY_CLIENT_SECRET,
    )


# --- TC-6.8.14 같은 사용자의 겹친 토큰 요청 -----------------------------------------------------


def received_refresh_tokens(provider: FakeSpotifyProvider) -> list[object]:
    """가짜가 토큰 요청에서 받은 refresh token. 받은 순서대로다."""
    return [call[1] for call in provider.calls if call[0] == "refresh_access_token"]


@dataclass(frozen=True)
class Overlap:
    seen_while_first_was_held: list[object]  # 첫 요청을 풀어 주기 직전에 가짜가 받은 것
    first: httpx.Response
    second: httpx.Response


async def overlapping_token_requests(
    app: FastAPI, provider: FakeSpotifyProvider, url: str, token: str
) -> Overlap:
    """첫 요청이 Spotify를 부르는 동안 붙들어 두고 둘째 요청을 보낸 뒤, 첫 요청을 풀어 준다.

    둘째 요청을 보낸 뒤에는 "잠금을 기다리는 연결이 하나 생겼다"와 "가짜가 두 번째로 불렸다"
    가운데 하나가 일어날 때까지 본다. 잠그는 구현에서는 앞의 것이, 잠그지 않는 구현에서는 뒤의
    것이 일어난다. 시간이 지났으니 잠겼으리라고 가정하지 않는다.
    """
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold_the_first(refresh_token: str) -> None:
        if not entered.is_set():
            entered.set()
            await release.wait()

    provider.before_refresh = hold_the_first
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    probe = create_engine(url)
    headers = {"Cookie": f"{SESSION_COOKIE}={token}", "Origin": FRONTEND_URL}
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            async with asyncio.timeout(OVERLAP_TIMEOUT_SECONDS):
                first = asyncio.create_task(client.post(TOKEN_PATH, headers=headers))
                # 첫 요청이 연결을 잠근 채 Spotify를 부르는 중이다.
                await entered.wait()
                second = asyncio.create_task(client.post(TOKEN_PATH, headers=headers))
                while await lock_waiters(probe) < 1 and len(received_refresh_tokens(provider)) < 2:
                    await asyncio.sleep(LOCK_POLL_SECONDS)
                seen = received_refresh_tokens(provider)
                release.set()
                first_response, second_response = await asyncio.gather(first, second)
    finally:
        await probe.dispose()
        # ASGITransport는 앱의 수명 주기를 돌리지 않으므로, 앱이 만든 엔진을 직접 닫는다.
        engine: AsyncEngine | None = getattr(app.state, "db_engine", None)
        if engine is not None:
            await engine.dispose()
    return Overlap(seen_while_first_was_held=seen, first=first_response, second=second_response)


def test_overlapping_token_requests_take_turns_on_the_connection(world: World) -> None:
    """TC-6.8.14. 둘째 요청은 첫 요청이 끝나기 전에 Spotify를 부르지 않고, 첫 요청이 저장한 새
    refresh token으로 부른다."""
    put_connection(
        world.url,
        READER_ID,
        refresh_token_encrypted=encrypt(world.key, SPOTIFY_REFRESH_TOKEN),
        scope=SPOTIFY_GRANTED_SCOPE,
    )
    provider = FakeSpotifyProvider()
    provider.access_by_refresh_token = {
        SPOTIFY_REFRESH_TOKEN: SpotifyAccessToken(
            access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
            expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS,
            refresh_token=NEW_REFRESH_TOKEN,
        ),
        NEW_REFRESH_TOKEN: SpotifyAccessToken(
            access_token=NEXT_ACCESS_TOKEN,
            expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS,
            refresh_token=None,
        ),
    }

    overlap = asyncio.run(
        overlapping_token_requests(make_app(provider), provider, world.url, world.reader)
    )

    assert overlap.seen_while_first_was_held == [SPOTIFY_REFRESH_TOKEN]
    assert received_refresh_tokens(provider) == [SPOTIFY_REFRESH_TOKEN, NEW_REFRESH_TOKEN]
    assert overlap.first.status_code == 200, overlap.first.text
    assert overlap.second.status_code == 200, overlap.second.text
    assert overlap.first.json()["access_token"] == SPOTIFY_REFRESHED_ACCESS_TOKEN
    assert overlap.second.json()["access_token"] == NEXT_ACCESS_TOKEN
    [(ciphertext, scope)] = connections(world.url)[READER_ID]
    assert decrypt(world.key, ciphertext) == NEW_REFRESH_TOKEN
    assert scope == SPOTIFY_GRANTED_SCOPE


# --- TC-6.8.21 실제 어댑터로 처음부터 끝까지 ---------------------------------------------------


def spotify_handler(request: httpx.Request) -> httpx.Response:
    """가짜 Spotify. 코드 교환, 프로필 조회, 토큰 요청에 testcase.md의 "정상 상태"로 응답한다."""
    if str(request.url) == TOKEN_ENDPOINT:
        grant_type = dict(form_pairs(request))["grant_type"]
        if grant_type == "authorization_code":
            return httpx.Response(
                200,
                json={
                    "access_token": SPOTIFY_ACCESS_TOKEN,
                    "refresh_token": SPOTIFY_REFRESH_TOKEN,
                    "scope": SPOTIFY_GRANTED_SCOPE,
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        if grant_type == "refresh_token":
            return httpx.Response(
                200,
                json={
                    "access_token": SPOTIFY_REFRESHED_ACCESS_TOKEN,
                    "expires_in": SPOTIFY_EXPIRES_IN_SECONDS,
                    "scope": SPOTIFY_GRANTED_SCOPE,
                    "token_type": "Bearer",
                },
            )
    if str(request.url) == PROFILE_ENDPOINT:
        return httpx.Response(200, json={"id": "profile-1", "type": "user"})
    return httpx.Response(404)


@pytest.fixture
def real_flow_client(world: World) -> Iterator[tuple[TestClient, list[httpx.Request]]]:
    """MockTransport를 끼운 실제 Spotify 어댑터, 실제 Fernet 어댑터, 실제 저장소의 앱."""
    provider, requests = fake_spotify(spotify_handler)
    with TestClient(make_app(provider), follow_redirects=False) as client:
        yield client, requests


def expires_within(response: httpx.Response, before: datetime, after: datetime) -> bool:
    """expires_at이 요청한 때에서 Spotify가 준 유효 시간(1,800초)만큼 뒤인가. 한 시간이 아니다."""
    found = datetime.fromisoformat(response.json()["expires_at"])
    window = timedelta(seconds=SPOTIFY_EXPIRES_IN_SECONDS)
    return before.replace(microsecond=0) + window <= found <= after + window


def test_whole_flow_with_the_real_adapters_and_store(
    world: World, real_flow_client: tuple[TestClient, list[httpx.Request]]
) -> None:
    """TC-6.8.21. 연결의 시작, 콜백, 토큰 요청 둘, 연결 끊기, 토큰 요청을 차례로 부른다."""
    client, requests = real_flow_client
    document = client.get(OPENAPI_PATH).json()

    started = send(client, "POST", CONNECT_PATH, token=world.reader)
    [cookie] = set_cookies(started, STATE_COOKIE)
    state = cookie.value.partition(".")[0]
    finished = send(
        client,
        "GET",
        CALLBACK_PATH,
        token=world.reader,
        state_cookie=cookie.value,
        params={"code": SPOTIFY_CODE, "state": state},
    )
    after_callback = connections(world.url)
    issued: list[tuple[httpx.Response, datetime, datetime]] = []
    for _ in range(2):
        before = datetime.now(UTC)
        response = send(client, "POST", TOKEN_PATH, token=world.reader)
        issued.append((response, before, datetime.now(UTC)))
    disconnected = send(client, "DELETE", CONNECTION_PATH, token=world.reader)
    after_disconnect = connections(world.url)
    requests_before_last = len(requests)
    last = send(client, "POST", TOKEN_PATH, token=world.reader)

    # 연결의 시작: 동의 화면의 주소에 쿠키의 앞부분과 같은 state가 있다.
    assert started.status_code == 200, started.text
    query = parse_qs(urlsplit(started.json()["authorization_url"]).query)
    assert query["state"] == [state]
    assert documented_mismatches(document, "POST", CONNECT_PATH, started) == []
    # 콜백: 연결했고, Spotify가 준 refresh token을 테스트의 키로 암호화해 Spotify가 준 권한과
    # 저장했다.
    assert finished.status_code == 302, finished.text
    assert finished.headers["location"] == f"{FRONTEND_URL}/?spotify=connected"
    [(ciphertext, scope)] = after_callback[READER_ID]
    assert ciphertext != SPOTIFY_REFRESH_TOKEN
    assert SPOTIFY_REFRESH_TOKEN not in ciphertext
    assert decrypt(world.key, ciphertext) == SPOTIFY_REFRESH_TOKEN
    assert scope == SPOTIFY_GRANTED_SCOPE
    # 토큰 요청 둘: 200이고 만료 시각은 30분쯤 뒤다.
    for response, before, after in issued:
        assert response.status_code == 200, response.text
        assert response.json()["access_token"] == SPOTIFY_REFRESHED_ACCESS_TOKEN
        assert expires_within(response, before, after), response.json()
        assert documented_mismatches(document, "POST", TOKEN_PATH, response) == []
    # 가짜 Spotify가 받은 요청: 코드 교환, 프로필 조회, 토큰 요청 둘. 토큰 요청의 폼에는 평문의
    # refresh token이 있다(암호문을 그대로 보내지 않는다).
    assert [str(request.url) for request in requests] == [
        TOKEN_ENDPOINT,
        PROFILE_ENDPOINT,
        TOKEN_ENDPOINT,
        TOKEN_ENDPOINT,
    ]
    exchange = dict(form_pairs(requests[0]))
    assert (exchange["grant_type"], exchange["code"]) == ("authorization_code", SPOTIFY_CODE)
    for request in requests[2:]:
        assert dict(form_pairs(request)) == {
            "grant_type": "refresh_token",
            "refresh_token": SPOTIFY_REFRESH_TOKEN,
        }
    # 연결 끊기: 204이고 행이 없다. 그 뒤의 토큰 요청은 Spotify를 부르지 않고 404다.
    assert disconnected.status_code == 204, disconnected.text
    assert disconnected.content == b""
    assert after_disconnect == {}
    assert last.status_code == 404, last.text
    assert last.json() == NOT_CONNECTED_BODY
    assert documented_mismatches(document, "POST", TOKEN_PATH, last) == []
    assert len(requests) == requests_before_last
