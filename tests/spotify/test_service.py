"""Spotify 연결의 service(app/spotify/service.py)의 단위 테스트.

docs/backlog/epic-6/testcase.md의 S6.8 가운데 service가 정하는 판단(콜백의 결과, 가짜 포트가 받은
호출과 그 순서, 저장된 연결의 변화, 토큰 발급의 결과, 로그)을 service를 직접 불러 확인한다.
`302`와 `Location`, `Set-Cookie`, 상태 코드 같은 경로의 단언은 경로의 테스트가 HTTP로 확인한다.
판단의 순서는 docs/API.md 4.13절의 콜백과 토큰 경로의 동작 순서이며, 결정의 이유는 ADR-027,
ADR-073, ADR-075에 있다.

가짜 SpotifyProvider, TokenCipher, SpotifyConnectionStore(tests/support/spotify.py)를 한 기록
(fakes.calls)으로 묶어 끼우므로, 세 가짜를 넘나드는 호출의 순서를 한 목록에서 견준다. 가짜는
testcase.md 머리의 "정상 상태"의 Spotify 항목대로 답한다. "맞는 쿠키"는 start_connect(READER)가
돌려준 state_cookie이고, "맞는 state"는 그 앞부분이다.
"""

import inspect
import logging
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from app.core import security
from app.core.errors import BAD_GATEWAY, AppError
from app.core.ports import (
    SpotifyAccessToken,
    SpotifyConnection,
    SpotifyError,
    SpotifyGrantRevokedError,
    SpotifyNotConfiguredError,
)
from app.spotify.service import (
    CallbackOutcome,
    ConnectStart,
    IssuedToken,
    SpotifyService,
)
from tests.support.imports import imported_modules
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

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = REPO_ROOT / "app" / "spotify" / "service.py"
SERVICE_LOGGER = "app.spotify.service"

READER = UUID("00000000-0000-4000-8000-0000000000b1")
OTHER = UUID("00000000-0000-4000-8000-0000000000b2")

# 백엔드가 Spotify에 요청하는 네 권한(ADR-073). 가짜가 주는 권한(SPOTIFY_GRANTED_SCOPE)은 일부러
# 이것과 다르다. 요청한 권한을 저장하는 구현을 가르기 위해서다.
REQUESTED_SCOPE = "streaming user-read-email user-read-private user-modify-playback-state"

# testcase.md의 (enc(old), scope-old). reader에게 전에 저장된 연결이다.
OLD_CONNECTION = SpotifyConnection(refresh_token_encrypted="enc(old)", scope="scope-old")
# 토큰을 받을 수 있는 reader의 연결. 가짜가 복호화하면 refresh-1이다.
READER_CONNECTION = SpotifyConnection(
    refresh_token_encrypted=f"enc({SPOTIFY_REFRESH_TOKEN})", scope=SPOTIFY_GRANTED_SCOPE
)
# 어느 기능에서도 바뀌면 안 되는 other의 연결.
OTHER_CONNECTION = SpotifyConnection(refresh_token_encrypted="enc(refresh-other)", scope="scope-9")
# 가짜 TokenCipher가 만든 꼴이 아닌 암호문. 다른 키로 만든 값을 흉내 낸다.
FOREIGN_CIPHERTEXT = "gAAAAA-made-with-another-key"

NEW_REFRESH_TOKEN = "refresh-2"

# 테스트의 시계가 처음 가리키는 시각과, 가짜가 토큰 요청에 답하는 동안 흐르는 시간.
CLOCK_START = datetime(2026, 12, 8, 7, 58, 7, tzinfo=UTC)
SPOTIFY_ROUND_TRIP = timedelta(seconds=7)

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")

# 가짜가 던지는 예외의 문구. access token을 일부러 넣어 둔다. 예외의 문구를 로그에 남기는 구현이
# 로그의 검사에서 드러나게 하기 위해서다(TC-6.8.19).
LEAKY_MESSAGE = f"가짜 원인 문구 {SPOTIFY_ACCESS_TOKEN}"

# 저장소의 기능 이름. 저장소가 받은 인자를 모을 때 쓴다.
STORE_FUNCTIONS = frozenset(
    {"lock_connection", "upsert_connection", "update_refresh_token", "delete_connection"}
)


class Clock:
    """테스트의 시계. now()가 가리키는 시각은 advance로만 흐른다."""

    def __init__(self, start: datetime = CLOCK_START) -> None:
        self.current = start

    def now(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


def make_service(fakes: SpotifyFakes, clock: Clock | None = None) -> SpotifyService:
    if clock is None:
        return SpotifyService(provider=fakes.provider, cipher=fakes.cipher, store=fakes.store)
    return SpotifyService(
        provider=fakes.provider, cipher=fakes.cipher, store=fakes.store, now=clock.now
    )


@dataclass(frozen=True)
class Started:
    """start_connect(READER)가 준 맞는 쿠키와 맞는 state."""

    state: str
    cookie: str


def start(service: SpotifyService, fakes: SpotifyFakes) -> Started:
    """reader로 연결을 시작하고, 그 호출의 기록을 지운다. 뒤의 단언은 콜백의 호출만 본다."""
    started = service.start_connect(READER)
    state = started.state_cookie.split(".")[0]
    fakes.calls.clear()
    return Started(state=state, cookie=started.state_cookie)


async def callback(service: SpotifyService, **overrides: Any) -> CallbackOutcome:
    """reader의 콜백을 부른다. overrides에 없는 인자는 None이다."""
    arguments: dict[str, Any] = {
        "user_id": READER,
        "code": None,
        "state": None,
        "error": None,
        "state_cookie": None,
    }
    arguments.update(overrides)
    return await service.finish_connect(**arguments)


async def matching_callback(service: SpotifyService, fakes: SpotifyFakes) -> CallbackOutcome:
    """맞는 쿠키, 맞는 state, code-1인 콜백."""
    started = start(service, fakes)
    return await callback(
        service, code=SPOTIFY_CODE, state=started.state, state_cookie=started.cookie
    )


def store_arguments(fakes: SpotifyFakes) -> list[object]:
    """가짜 저장소가 받은 모든 인자."""
    return [argument for call in fakes.calls if call[0] in STORE_FUNCTIONS for argument in call[1:]]


EXCHANGE = ("exchange_code", SPOTIFY_CODE)
REGISTRATION = ("is_registered", SPOTIFY_ACCESS_TOKEN)
ENCRYPT = ("encrypt", SPOTIFY_REFRESH_TOKEN)
UPSERT = ("upsert_connection", READER, f"enc({SPOTIFY_REFRESH_TOKEN})", SPOTIFY_GRANTED_SCOPE)
LOCK = ("lock_connection", READER)
DECRYPT = ("decrypt", f"enc({SPOTIFY_REFRESH_TOKEN})")
REFRESH = ("refresh_access_token", SPOTIFY_REFRESH_TOKEN)
DELETE = ("delete_connection", READER)


# --- 상수와 모양 ----------------------------------------------------------------------------------


def test_records_have_the_declared_fields() -> None:
    assert [field.name for field in fields(ConnectStart)] == ["authorization_url", "state_cookie"]
    assert [field.name for field in fields(IssuedToken)] == ["access_token", "expires_at"]


def test_access_token_is_not_in_the_repr_of_issued_token() -> None:
    # 결과가 로그나 예외의 문구에 찍혀도 토큰이 남지 않게 한다(E6 못 박을 것).
    issued = IssuedToken(access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN, expires_at=CLOCK_START)
    assert SPOTIFY_REFRESHED_ACCESS_TOKEN not in repr(issued)
    assert issued != IssuedToken(access_token="access-other", expires_at=CLOCK_START)


def test_constructor_takes_three_ports_and_a_clock_by_keyword() -> None:
    parameters = inspect.signature(SpotifyService.__init__).parameters
    assert list(parameters) == ["self", "provider", "cipher", "store", "now"]
    assert all(
        parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
        for name in ("provider", "cipher", "store", "now")
    )
    assert parameters["now"].default is not inspect.Parameter.empty


def test_method_signatures() -> None:
    assert list(inspect.signature(SpotifyService.start_connect).parameters) == ["self", "user_id"]
    finish = inspect.signature(SpotifyService.finish_connect).parameters
    assert list(finish) == ["self", "user_id", "code", "state", "error", "state_cookie"]
    assert all(
        parameter.kind is inspect.Parameter.KEYWORD_ONLY
        for name, parameter in finish.items()
        if name != "self"
    )
    assert list(inspect.signature(SpotifyService.issue_token).parameters) == ["self", "user_id"]
    assert list(inspect.signature(SpotifyService.disconnect).parameters) == ["self", "user_id"]
    for name in ("finish_connect", "issue_token", "disconnect"):
        assert inspect.iscoroutinefunction(getattr(SpotifyService, name)), name
    assert not inspect.iscoroutinefunction(SpotifyService.start_connect)


# --- TC-6.8.2 연결의 시작 -------------------------------------------------------------------------


def test_start_connect_cookie_is_state_dot_user_and_the_provider_got_that_state() -> None:
    fakes = spotify_fakes({OTHER: OTHER_CONNECTION})
    service = make_service(fakes)

    started = service.start_connect(READER)

    parts = started.state_cookie.split(".")
    assert len(parts) == 2, started.state_cookie
    state, user = parts
    assert TOKEN_PATTERN.fullmatch(state), state
    assert user == str(READER)
    # 가짜 SpotifyProvider가 받은 state가 쿠키의 앞부분이고, 주소는 가짜가 준 것 그대로다.
    # 저장소와 TokenCipher는 같은 기록을 쓰므로, 기록이 이 한 줄이면 둘은 불리지 않았다.
    assert fakes.calls == [("authorization_url", state)]
    assert started.authorization_url == fake_spotify_authorization_url(state=state)
    assert fakes.store.connections == {OTHER: OTHER_CONNECTION}


def test_start_connect_makes_a_new_state_every_time() -> None:
    fakes = spotify_fakes()
    service = make_service(fakes)

    first = service.start_connect(READER).state_cookie.split(".")[0]
    second = service.start_connect(READER).state_cookie.split(".")[0]

    assert first != second
    assert fakes.calls == [("authorization_url", first), ("authorization_url", second)]


def test_start_connect_state_comes_from_security_new_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # service는 security.new_token()을 모듈을 거쳐 부른다. 바꿔 끼운 가짜가 낸 값이 state다.
    fixed = "fixedStateFromNewToken0123456789abcdefABCDE"
    monkeypatch.setattr(security, "new_token", lambda: fixed)
    fakes = spotify_fakes()

    started = make_service(fakes).start_connect(OTHER)

    assert started.state_cookie == f"{fixed}.{OTHER}"
    assert fakes.calls == [("authorization_url", fixed)]


# --- TC-6.8.3 연결의 저장 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "initial",
    [
        pytest.param({OTHER: OTHER_CONNECTION}, id="연결이 없음"),
        pytest.param({READER: OLD_CONNECTION, OTHER: OTHER_CONNECTION}, id="옛 연결이 있음"),
    ],
)
async def test_matching_callback_exchanges_checks_encrypts_then_saves(
    initial: Mapping[UUID, SpotifyConnection],
) -> None:
    fakes = spotify_fakes(initial)
    service = make_service(fakes)

    outcome = await matching_callback(service, fakes)

    assert outcome == "connected"
    # 순서가 곧 규칙이다. 저장하는 권한은 가짜가 준 권한이고, 저장하는 토큰은 암호문이다.
    assert fakes.calls == [EXCHANGE, REGISTRATION, ENCRYPT, UPSERT]
    assert fakes.store.connections == {
        READER: SpotifyConnection(
            refresh_token_encrypted=f"enc({SPOTIFY_REFRESH_TOKEN})", scope=SPOTIFY_GRANTED_SCOPE
        ),
        OTHER: OTHER_CONNECTION,
    }
    assert fakes.store.connections[READER].scope != REQUESTED_SCOPE
    arguments = store_arguments(fakes)
    assert SPOTIFY_ACCESS_TOKEN not in arguments
    assert SPOTIFY_REFRESH_TOKEN not in arguments
    assert not any(SPOTIFY_ACCESS_TOKEN in str(argument) for argument in arguments)


# --- TC-6.8.4 취소 ------------------------------------------------------------------------------

CallbackArguments = Callable[[Started], dict[str, Any]]


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(
            lambda started: {"state": started.state, "state_cookie": started.cookie},
            id="맞는 쿠키와 state",
        ),
        pytest.param(lambda started: {"state": started.state}, id="쿠키 없음"),
        pytest.param(
            lambda started: {"state": "otherState", "state_cookie": started.cookie},
            id="다른 state",
        ),
    ],
)
async def test_access_denied_is_denied_before_anything_else(
    caplog: pytest.LogCaptureFixture, arguments: CallbackArguments
) -> None:
    """취소는 다른 것을 보기 전에 denied다. 로그에는 받은 state와 쿠키가 없다(2차 리뷰 TST-1)."""
    fakes = spotify_fakes({READER: OLD_CONNECTION})
    service = make_service(fakes)
    started = start(service, fakes)
    sent = arguments(started)
    caplog.set_level(logging.DEBUG)

    outcome = await callback(service, error="access_denied", **sent)

    assert outcome == "denied"
    assert fakes.calls == []
    assert fakes.store.connections == {READER: OLD_CONNECTION}
    # 연결을 시작할 때 받은 두 값과, 콜백에 실제로 보낸 값(케이스에 따라 다른 state)을 모두 찾는다.
    assert_no_secrets_logged(caplog, started.state, started.cookie, *sent.values())


# --- TC-6.8.5 Spotify에 요청하지 않는 실패 -------------------------------------------------------


def _one_letter_off(state: str) -> str:
    return state[:-1] + ("A" if state[-1] != "A" else "B")


FAILED_WITHOUT_EXCHANGE: list[Any] = [
    pytest.param(
        lambda s: {
            "error": "server_error",
            "code": SPOTIFY_CODE,
            "state": s.state,
            "state_cookie": s.cookie,
        },
        "error",
        id="error=server_error",
    ),
    pytest.param(lambda s: {"code": SPOTIFY_CODE, "state": s.state}, "쿠키", id="쿠키 없음"),
    pytest.param(
        lambda s: {"code": SPOTIFY_CODE, "state": s.state, "state_cookie": s.state},
        "쿠키",
        id="점이 없는 한 부분의 쿠키",
    ),
    pytest.param(
        lambda s: {"code": SPOTIFY_CODE, "state": s.state, "state_cookie": f"{s.cookie}.extra"},
        "쿠키",
        id="세 부분의 쿠키(앞 두 부분은 맞음)",
    ),
    pytest.param(
        lambda s: {"code": SPOTIFY_CODE, "state_cookie": s.cookie}, "state", id="쿼리의 state 없음"
    ),
    pytest.param(
        lambda s: {"code": SPOTIFY_CODE, "state": "", "state_cookie": s.cookie},
        "state",
        id="쿼리의 state가 빈 값",
    ),
    pytest.param(
        lambda s: {"code": SPOTIFY_CODE, "state": "", "state_cookie": f".{READER}"},
        "state",
        id="쿠키와 쿼리의 state가 모두 빈 값",
    ),
    pytest.param(
        lambda s: {
            "code": SPOTIFY_CODE,
            "state": _one_letter_off(s.state),
            "state_cookie": s.cookie,
        },
        "state",
        id="한 글자 다른 state",
    ),
    pytest.param(
        lambda s: {"code": SPOTIFY_CODE, "state": s.state, "state_cookie": f"{s.state}.{OTHER}"},
        "사용자",
        id="쿠키의 사용자가 other",
    ),
    pytest.param(lambda s: {"state": s.state, "state_cookie": s.cookie}, "code", id="code 없음"),
    pytest.param(
        lambda s: {"code": "", "state": s.state, "state_cookie": s.cookie},
        "code",
        id="code가 빈 값",
    ),
]


@pytest.mark.parametrize(("arguments", "cause"), FAILED_WITHOUT_EXCHANGE)
async def test_callback_fails_without_calling_spotify(
    arguments: CallbackArguments, cause: str
) -> None:
    fakes = spotify_fakes({READER: OLD_CONNECTION})
    service = make_service(fakes)
    started = start(service, fakes)

    outcome = await callback(service, **arguments(started))

    assert outcome == "failed"
    # 교환, 등록 확인, 암호화, 저장 가운데 무엇도 불리지 않았다.
    assert fakes.calls == []
    assert fakes.store.connections == {READER: OLD_CONNECTION}


async def test_cookie_of_the_other_user_still_works_for_that_user() -> None:
    # 전제: 쿠키의 사용자를 보는 실패는 쿠키 자체가 깨져서가 아니다. other가 시작한 쿠키는 other의
    # 콜백에서 연결된다.
    fakes = spotify_fakes()
    service = make_service(fakes)
    started = service.start_connect(OTHER)
    state = started.state_cookie.split(".")[0]

    outcome = await callback(
        service, user_id=OTHER, code=SPOTIFY_CODE, state=state, state_cookie=started.state_cookie
    )

    assert outcome == "connected"
    assert set(fakes.store.connections) == {OTHER}


# --- TC-6.8.6 Spotify의 실패와 그 밖의 예외 -------------------------------------------------------


@pytest.mark.parametrize(
    ("break_provider", "expected_calls"),
    [
        pytest.param(
            lambda fakes: setattr(fakes.provider, "exchange_error", SpotifyError(LEAKY_MESSAGE)),
            [EXCHANGE],
            id="교환이 SpotifyError",
        ),
        pytest.param(
            lambda fakes: setattr(
                fakes.provider, "exchange_error", SpotifyGrantRevokedError(LEAKY_MESSAGE)
            ),
            [EXCHANGE],
            id="교환이 SpotifyGrantRevokedError",
        ),
        pytest.param(
            lambda fakes: setattr(
                fakes.provider, "registration_error", SpotifyError(LEAKY_MESSAGE)
            ),
            [EXCHANGE, REGISTRATION],
            id="등록 확인이 SpotifyError",
        ),
    ],
)
async def test_spotify_failure_is_failed_and_keeps_the_old_connection(
    break_provider: Callable[[SpotifyFakes], None], expected_calls: list[tuple[object, ...]]
) -> None:
    fakes = spotify_fakes({READER: OLD_CONNECTION, OTHER: OTHER_CONNECTION})
    break_provider(fakes)
    service = make_service(fakes)

    outcome = await matching_callback(service, fakes)

    assert outcome == "failed"
    assert fakes.calls == expected_calls
    assert fakes.store.connections == {READER: OLD_CONNECTION, OTHER: OTHER_CONNECTION}


async def test_store_failure_is_raised_as_it_is() -> None:
    # 데이터베이스의 실패는 failed로 감추지 않는다. 공통 에러 처리가 500으로 응답한다.
    fakes = spotify_fakes({READER: OLD_CONNECTION})
    failure = RuntimeError("데이터베이스에 쓰지 못함")
    fakes.store.upsert_error = failure
    service = make_service(fakes)

    with pytest.raises(RuntimeError) as raised:
        await matching_callback(service, fakes)

    assert raised.value is failure
    assert fakes.calls == [EXCHANGE, REGISTRATION, ENCRYPT, UPSERT]


async def test_provider_configuration_error_is_raised_as_it_is() -> None:
    fakes = spotify_fakes({READER: OLD_CONNECTION})
    service = make_service(fakes)
    started = start(service, fakes)
    failure = SpotifyNotConfiguredError("SPOTIFY_CLIENT_ID")
    fakes.provider.configuration_error = failure

    with pytest.raises(SpotifyNotConfiguredError) as raised:
        await callback(service, code=SPOTIFY_CODE, state=started.state, state_cookie=started.cookie)

    assert raised.value is failure
    assert fakes.calls == [EXCHANGE]
    assert fakes.store.connections == {READER: OLD_CONNECTION}


async def test_cipher_error_is_raised_as_it_is() -> None:
    fakes = spotify_fakes({READER: OLD_CONNECTION})
    failure = SpotifyNotConfiguredError("SPOTIFY_TOKEN_ENCRYPTION_KEY")
    fakes.cipher.configuration_error = failure
    service = make_service(fakes)

    with pytest.raises(SpotifyNotConfiguredError) as raised:
        await matching_callback(service, fakes)

    assert raised.value is failure
    assert fakes.calls == [EXCHANGE, REGISTRATION, ENCRYPT]
    assert fakes.store.connections == {READER: OLD_CONNECTION}


# --- TC-6.8.7 등록되지 않은 계정 -----------------------------------------------------------------


@pytest.mark.parametrize(
    "initial",
    [
        pytest.param({READER: OLD_CONNECTION, OTHER: OTHER_CONNECTION}, id="옛 연결이 있음"),
        pytest.param({OTHER: OTHER_CONNECTION}, id="연결이 없음"),
    ],
)
async def test_unregistered_account_is_not_saved(
    initial: Mapping[UUID, SpotifyConnection],
) -> None:
    fakes = spotify_fakes(initial)
    fakes.provider.registered = False
    service = make_service(fakes)

    outcome = await matching_callback(service, fakes)

    assert outcome == "not_registered"
    assert fakes.calls == [EXCHANGE, REGISTRATION]
    assert fakes.store.connections == dict(initial)


# --- TC-6.8.9, TC-6.8.10 토큰 발급 ---------------------------------------------------------------


def advance_during_refresh(fakes: SpotifyFakes, clock: Clock) -> None:
    """가짜 SpotifyProvider가 토큰 요청에 답하는 동안 시계를 SPOTIFY_ROUND_TRIP만큼 흐르게 한다."""

    async def hold(_refresh_token: str) -> None:
        clock.advance(SPOTIFY_ROUND_TRIP)

    fakes.provider.before_refresh = hold


async def test_issue_token_locks_decrypts_refreshes_and_returns_the_new_access_token() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    clock = Clock()
    advance_during_refresh(fakes, clock)
    service = make_service(fakes, clock)

    issued = await service.issue_token(READER)

    # 만료 시각은 응답을 받은 뒤의 시각에 가짜가 준 유효 시간(1,800초)을 더한 값이다.
    assert issued == IssuedToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
        expires_at=CLOCK_START + SPOTIFY_ROUND_TRIP + timedelta(seconds=SPOTIFY_EXPIRES_IN_SECONDS),
    )
    assert issued is not None
    assert issued.expires_at.utcoffset() == timedelta(0)
    # 잠그고 읽고, 복호화하고, 평문의 refresh token으로 요청했다. 저장소의 넣거나 바꾸거나 지우는
    # 기능은 불리지 않았다.
    assert fakes.calls == [LOCK, DECRYPT, REFRESH]
    assert fakes.store.connections == {READER: READER_CONNECTION, OTHER: OTHER_CONNECTION}


async def test_issue_token_with_the_default_clock_is_in_utc() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})
    service = make_service(fakes)
    before = datetime.now(UTC)

    issued = await service.issue_token(READER)

    after = datetime.now(UTC)
    assert issued is not None
    assert issued.expires_at.tzinfo is not None
    assert issued.expires_at.utcoffset() == timedelta(0)
    lifetime = timedelta(seconds=SPOTIFY_EXPIRES_IN_SECONDS)
    assert before + lifetime <= issued.expires_at <= after + lifetime


async def test_issue_token_uses_the_lifetime_spotify_gave() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})
    fakes.provider.access_by_refresh_token[SPOTIFY_REFRESH_TOKEN] = SpotifyAccessToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN, expires_in_seconds=60, refresh_token=None
    )
    clock = Clock()
    service = make_service(fakes, clock)

    issued = await service.issue_token(READER)

    assert issued == IssuedToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN, expires_at=CLOCK_START + timedelta(seconds=60)
    )


async def test_new_refresh_token_is_encrypted_and_saved_before_returning() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    fakes.provider.access_by_refresh_token[SPOTIFY_REFRESH_TOKEN] = SpotifyAccessToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
        expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS,
        refresh_token=NEW_REFRESH_TOKEN,
    )
    fakes.provider.access_by_refresh_token[NEW_REFRESH_TOKEN] = SpotifyAccessToken(
        access_token="access-3", expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS, refresh_token=None
    )
    clock = Clock()
    service = make_service(fakes, clock)

    first = await service.issue_token(READER)

    assert first is not None
    assert first.access_token == SPOTIFY_REFRESHED_ACCESS_TOKEN
    assert fakes.calls == [
        LOCK,
        DECRYPT,
        REFRESH,
        ("encrypt", NEW_REFRESH_TOKEN),
        ("update_refresh_token", READER, f"enc({NEW_REFRESH_TOKEN})"),
    ]
    # 권한은 그대로다.
    assert fakes.store.connections == {
        READER: SpotifyConnection(
            refresh_token_encrypted=f"enc({NEW_REFRESH_TOKEN})", scope=SPOTIFY_GRANTED_SCOPE
        ),
        OTHER: OTHER_CONNECTION,
    }

    fakes.calls.clear()
    second = await service.issue_token(READER)

    # 둘째 요청은 저장소에서 새로 읽은 refresh-2로 요청하고, access token을 담아 두지 않는다.
    assert second == IssuedToken(
        access_token="access-3",
        expires_at=CLOCK_START + timedelta(seconds=SPOTIFY_EXPIRES_IN_SECONDS),
    )
    assert fakes.calls == [
        LOCK,
        ("decrypt", f"enc({NEW_REFRESH_TOKEN})"),
        ("refresh_access_token", NEW_REFRESH_TOKEN),
    ]


async def test_expiry_is_computed_before_the_new_refresh_token_is_saved() -> None:
    """만료 시각을 계산할 수 없으면 새 refresh token을 암호화하거나 저장하기 전에 실패한다.

    어댑터는 이런 유효 시간을 SpotifyError로 거른다(tests/adapters/test_spotify.py). service도 쓰기
    전에 계산할 것을 먼저 계산한다. 저장한 뒤에 실패하면 요청의 트랜잭션이 되돌려지면서 방금 쓴 값이
    사라진다(2차 리뷰 COR-1).
    """
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    fakes.provider.access_by_refresh_token[SPOTIFY_REFRESH_TOKEN] = SpotifyAccessToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
        # 2026년에 더하면 9999년을 넘는다.
        expires_in_seconds=10**12,
        refresh_token=NEW_REFRESH_TOKEN,
    )
    service = make_service(fakes, Clock())

    with pytest.raises(OverflowError):
        await service.issue_token(READER)

    assert fakes.calls == [LOCK, DECRYPT, REFRESH]
    assert fakes.store.connections == {READER: READER_CONNECTION, OTHER: OTHER_CONNECTION}


# --- TC-6.8.11 연결이 없는 사용자 ----------------------------------------------------------------


async def test_issue_token_without_connection_is_none_without_calling_spotify() -> None:
    fakes = spotify_fakes({OTHER: OTHER_CONNECTION})
    service = make_service(fakes)

    issued = await service.issue_token(READER)

    assert issued is None
    assert fakes.calls == [LOCK]
    assert fakes.store.connections == {OTHER: OTHER_CONNECTION}


# --- TC-6.8.12의 판단 끊어진 연결 ----------------------------------------------------------------


async def test_revoked_grant_deletes_the_connection_and_returns_none() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    fakes.provider.refresh_error = SpotifyGrantRevokedError(LEAKY_MESSAGE)
    service = make_service(fakes)

    issued = await service.issue_token(READER)

    # 예외로 알리지 않는다. 예외를 던지면 요청의 트랜잭션이 되돌려져 삭제가 남지 않는다(ADR-073).
    assert issued is None
    assert fakes.calls == [LOCK, DECRYPT, REFRESH, DELETE]
    assert fakes.store.connections == {OTHER: OTHER_CONNECTION}


async def test_undecryptable_connection_is_deleted_without_calling_spotify() -> None:
    fakes = spotify_fakes(
        {
            READER: SpotifyConnection(refresh_token_encrypted=FOREIGN_CIPHERTEXT, scope="scope-x"),
            OTHER: OTHER_CONNECTION,
        }
    )
    service = make_service(fakes)

    issued = await service.issue_token(READER)

    assert issued is None
    assert fakes.calls == [LOCK, ("decrypt", FOREIGN_CIPHERTEXT), DELETE]
    assert fakes.store.connections == {OTHER: OTHER_CONNECTION}


async def test_deleted_connection_stays_none_on_the_next_request() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    fakes.provider.refresh_error = SpotifyGrantRevokedError(LEAKY_MESSAGE)
    service = make_service(fakes)
    await service.issue_token(READER)
    fakes.calls.clear()

    assert await service.issue_token(READER) is None
    assert fakes.calls == [LOCK]


# --- TC-6.8.13의 판단 Spotify의 그 밖의 실패 -----------------------------------------------------


async def test_other_spotify_failure_is_bad_gateway_and_keeps_the_connection() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    failure = SpotifyError(LEAKY_MESSAGE)
    fakes.provider.refresh_error = failure
    service = make_service(fakes)

    with pytest.raises(AppError) as raised:
        await service.issue_token(READER)

    error = raised.value
    assert error.status_code == 502
    assert error.code == BAD_GATEWAY.code == "BAD_GATEWAY"
    assert error.message == BAD_GATEWAY.message
    assert error.detail is None
    assert LEAKY_MESSAGE not in str(error)
    # 원인을 잇지 않는다. 포트의 예외가 오류 처리기나 로그로 따라가지 않게 한다.
    assert error.__cause__ is None
    assert error.__context__ is None
    assert fakes.calls == [LOCK, DECRYPT, REFRESH]
    assert fakes.store.connections == {READER: READER_CONNECTION, OTHER: OTHER_CONNECTION}


async def test_cipher_failure_while_issuing_is_raised_as_it_is() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})
    failure = SpotifyNotConfiguredError("SPOTIFY_TOKEN_ENCRYPTION_KEY")
    fakes.cipher.configuration_error = failure
    service = make_service(fakes)

    with pytest.raises(SpotifyNotConfiguredError) as raised:
        await service.issue_token(READER)

    assert raised.value is failure
    assert fakes.calls == [LOCK, DECRYPT]
    assert fakes.store.connections == {READER: READER_CONNECTION}


# --- TC-6.8.15 연결 끊기 -------------------------------------------------------------------------


async def test_disconnect_deletes_only_that_user_and_ends_quietly_twice() -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION, OTHER: OTHER_CONNECTION})
    service = make_service(fakes)

    await service.disconnect(READER)
    await service.disconnect(READER)

    assert fakes.store.connections == {OTHER: OTHER_CONNECTION}
    assert fakes.calls == [DELETE, DELETE]


# --- TC-6.8.19 로그 ------------------------------------------------------------------------------


def service_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == SERVICE_LOGGER]


def assert_no_secrets_logged(caplog: pytest.LogCaptureFixture, *extra: str) -> None:
    secrets = (
        SPOTIFY_CODE,
        SPOTIFY_ACCESS_TOKEN,
        SPOTIFY_REFRESHED_ACCESS_TOKEN,
        SPOTIFY_REFRESH_TOKEN,
        f"enc({SPOTIFY_REFRESH_TOKEN})",
        NEW_REFRESH_TOKEN,
        FOREIGN_CIPHERTEXT,
        LEAKY_MESSAGE,
        *extra,
    )
    texts = [caplog.text, *(record.getMessage() for record in caplog.records)]
    for secret in secrets:
        for text in texts:
            assert secret not in text, (secret, text)


async def test_success_flows_do_not_log_tokens(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    fakes = spotify_fakes()
    service = make_service(fakes)
    started = service.start_connect(READER)
    state = started.state_cookie.split(".")[0]

    assert (
        await callback(service, code=SPOTIFY_CODE, state=state, state_cookie=started.state_cookie)
        == "connected"
    )
    fakes.provider.access_by_refresh_token[SPOTIFY_REFRESH_TOKEN] = SpotifyAccessToken(
        access_token=SPOTIFY_REFRESHED_ACCESS_TOKEN,
        expires_in_seconds=SPOTIFY_EXPIRES_IN_SECONDS,
        refresh_token=NEW_REFRESH_TOKEN,
    )
    assert await service.issue_token(READER) is not None
    await service.disconnect(READER)

    assert_no_secrets_logged(caplog, state, started.state_cookie, started.authorization_url)


@pytest.mark.parametrize(("arguments", "cause"), FAILED_WITHOUT_EXCHANGE)
async def test_failed_callback_logs_the_kind_and_user_without_secrets(
    caplog: pytest.LogCaptureFixture, arguments: CallbackArguments, cause: str
) -> None:
    fakes = spotify_fakes()
    service = make_service(fakes)
    started = start(service, fakes)
    caplog.set_level(logging.DEBUG)

    assert await callback(service, **arguments(started)) == "failed"

    messages = [record.getMessage() for record in service_records(caplog)]
    # 실패의 종류(어느 단계에서 왜)와 사용자의 ID가 한 줄에 있다.
    assert any(cause in message and str(READER) in message for message in messages), messages
    assert_no_secrets_logged(caplog, started.state, started.cookie, _one_letter_off(started.state))


@pytest.mark.parametrize(
    ("break_provider", "cause"),
    [
        pytest.param(
            lambda fakes: setattr(fakes.provider, "exchange_error", SpotifyError(LEAKY_MESSAGE)),
            "SpotifyError",
            id="교환",
        ),
        pytest.param(
            lambda fakes: setattr(
                fakes.provider, "registration_error", SpotifyError(LEAKY_MESSAGE)
            ),
            "SpotifyError",
            id="등록 확인",
        ),
        pytest.param(
            lambda fakes: setattr(fakes.provider, "registered", False), "등록", id="등록되지 않음"
        ),
    ],
)
async def test_spotify_failure_on_callback_logs_the_type_name_only(
    caplog: pytest.LogCaptureFixture, break_provider: Callable[[SpotifyFakes], None], cause: str
) -> None:
    fakes = spotify_fakes()
    break_provider(fakes)
    service = make_service(fakes)
    started = start(service, fakes)
    caplog.set_level(logging.DEBUG)

    await callback(service, code=SPOTIFY_CODE, state=started.state, state_cookie=started.cookie)

    messages = [record.getMessage() for record in service_records(caplog)]
    assert any(cause in message and str(READER) in message for message in messages), messages
    assert_no_secrets_logged(caplog, started.state, started.cookie)


@pytest.mark.parametrize(
    "arrange",
    [
        pytest.param(
            lambda fakes: setattr(
                fakes.provider, "refresh_error", SpotifyGrantRevokedError(LEAKY_MESSAGE)
            ),
            id="끊어진 연결",
        ),
        pytest.param(
            lambda fakes: fakes.store.connections.__setitem__(
                READER, SpotifyConnection(refresh_token_encrypted=FOREIGN_CIPHERTEXT, scope="s")
            ),
            id="복호화할 수 없음",
        ),
    ],
)
async def test_deleted_connection_is_logged_with_the_user(
    caplog: pytest.LogCaptureFixture, arrange: Callable[[SpotifyFakes], None]
) -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})
    arrange(fakes)
    service = make_service(fakes)
    caplog.set_level(logging.DEBUG)

    assert await service.issue_token(READER) is None

    messages = [record.getMessage() for record in service_records(caplog)]
    assert any("지움" in message and str(READER) in message for message in messages), messages
    assert_no_secrets_logged(caplog)


async def test_bad_gateway_is_logged_with_the_type_name_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fakes = spotify_fakes({READER: READER_CONNECTION})
    fakes.provider.refresh_error = SpotifyError(LEAKY_MESSAGE)
    service = make_service(fakes)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(AppError):
        await service.issue_token(READER)

    messages = [record.getMessage() for record in service_records(caplog)]
    assert any("SpotifyError" in message and str(READER) in message for message in messages), (
        messages
    )
    assert_no_secrets_logged(caplog)


# --- TC-6.8.20의 service 쪽 의존 -----------------------------------------------------------------


def test_service_imports_only_the_standard_library_and_app_core() -> None:
    """service.py가 import하는 것은 표준 라이브러리와 app.core뿐이다(ADR-075, ARCHITECTURE.md 8절).

    FastAPI, SQLAlchemy, httpx, cryptography, app/adapters/, 이 폴더의 repository와 models,
    app/recommendation/, app/books/, app/music/을 import하지 않는다.
    """
    modules = imported_modules(SERVICE_PATH)
    # 전제: 도우미가 import를 찾는다. 포트와 security를 가져오지 못하면 service를 만들 수 없다.
    assert "app.core.ports" in modules
    assert "app.core.security" in modules

    top_level = {name.split(".")[0] for name in modules}
    assert top_level - sys.stdlib_module_names - {"app"} == set(), top_level
    app_modules = {name for name in modules if name == "app" or name.startswith("app.")}
    assert all(name == "app.core" or name.startswith("app.core.") for name in app_modules), (
        app_modules
    )
    for forbidden in (
        "app.spotify.repository",
        "app.spotify.models",
        "app.adapters.spotify",
        "app.adapters.token_cipher",
        "fastapi",
        "sqlalchemy",
        "httpx",
        "cryptography",
    ):
        assert not any(name == forbidden or name.startswith(f"{forbidden}.") for name in modules), (
            forbidden
        )


def test_service_makes_and_compares_state_only_with_app_core_security() -> None:
    # 임의의 값과 그 비교는 app/core/security.py의 함수로만 한다(ADR-027). 이름을 직접 가져오지 않고
    # 모듈을 거쳐 부른다.
    modules = imported_modules(SERVICE_PATH)
    for forbidden in ("secrets", "random", "hmac", "uuid.uuid4"):
        assert forbidden not in modules, forbidden
    assert "app.core.security.new_token" not in modules
    assert "app.core.security.secure_equals" not in modules
    source = SERVICE_PATH.read_text(encoding="utf-8")
    assert "security.new_token()" in source
    assert "security.secure_equals(" in source
