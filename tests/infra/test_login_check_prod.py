"""`scripts/login_check.py`의 운영 모드(`--prod`)의 설정, 판정, 안내의 테스트 (E2 S2.4, T2.4.1).

운영 모드는 이 컴퓨터의 대역 서버를 운영의 백엔드 앞에 세우고, Neon을 읽기 전용으로 읽어 Epic 1과
같은 표로 판정한다(ADR-035). Epic 1의 표와 다른 것은 두 쿠키에 `Secure`가 붙어야 한다는 것과,
로그인 상태의 수명이 `.env.prod`의 값이라는 것이다(docs/backlog/epic-2/testcase.md의 "운영 로그인
점검의 테이블 상태").

- TC-2.4.1: 운영 모드의 설정은 `--env-file`의 값과 `--backend-url`만으로 정하며, 환경변수를 보지
  않는다. `https://localhost:포트`의 `FRONTEND_URL`과 https의 백엔드만 받는다. 데이터베이스에는
  `ssl=require`를 asyncpg가 알아듣는 `sslmode=require`로 바꿔 TLS를 켜고 읽기 전용으로 접속한다.
  로컬 모드의 설정은 Epic 1과 같다.
- TC-2.4.2: 로그인 후의 판정은 모드에 따라 `diegesis_session`과, 로그인 시작이 심은
  `diegesis_oauth_state`의 `Secure`를 본다. 점검을 진행하는 층은 설정의 모드와 수명, 대역 서버가 본
  로그인 시작의 `Set-Cookie`를 판정에 넘긴다.
- TC-2.4.4: 운영 모드의 설정 줄, 점검 전 확인의 출력, 데이터베이스에 닿지 못했을 때의 출력에
  `DATABASE_URL`의 사용자 이름과 비밀번호가 없다. 고치는 방법은 compose가 아니라 운영의 방법을
  안내한다.

Epic 1의 테스트 파일(`test_login_check*.py`)은 단언을 바꾸지 않고 그대로 통과해야 하므로(S2.4의
"못 박을 것"), 운영 모드의 테스트는 이 파일에만 둔다. 네트워크, 데이터베이스, 대역 서버에 닿는
함수는 monkeypatch로 가짜로 바꾸며, 이 파일의 어떤 테스트도 운영의 백엔드나 Neon에 닿지 않는다.
"""

import asyncio
import hashlib
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import asyncpg
import pytest

from scripts import login_check, prod_env
from scripts.login_check import (
    CALLBACK_PATH,
    HEALTH_PATH,
    LOGIN_PATH,
    LOGOUT_PATH,
    ME_PATH,
    NEON_SQL_EDITOR,
    PROD_ENV_SYNC,
    PROD_SERVICE,
    SESSION_COOKIE,
    STATE_COOKIE,
    STEP_LOG_IN,
    STEP_LOG_OUT,
    STEP_ME,
    STEP_OPEN,
    AllowedRow,
    Args,
    BrowserState,
    BrowserWatch,
    CheckSettings,
    CookieState,
    DbState,
    Exchange,
    PrecheckProblem,
    ProdArgs,
    SessionRow,
    SetCookie,
    Snapshot,
    UserRow,
    connect_read_only,
    judge_allowed_after_login,
    main,
    parse_args,
    parse_cookie_header,
    parse_set_cookie,
    resolve_prod_settings,
    resolve_settings,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

A = "reader-a@example.com"
B = "outsider-b@example.com"
ARGV = ["--allowed-email", A, "--denied-email", B]

PROD_FRONTEND = "https://localhost:5173"
PROD_BACKEND = "https://be.example.run.app"
LOCAL_FRONTEND = "http://localhost:5173"

# 출력에서 찾기 쉬운 가짜 자격 증명. 어느 출력에도 나오면 안 된다(TC-2.4.4).
DB_USER = "neon-owner-q7w2"
DB_PASSWORD = "s3cr3t-db-password"
DB_HOST = "ep-quiet-dawn-a1b2c3.ap-southeast-1.aws.neon.tech"
PROD_DATABASE = f"postgresql+asyncpg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb?ssl=require"
GOOGLE_SECRET = "google-client-secret-marker"
SECRETS = (DB_USER, DB_PASSWORD, GOOGLE_SECRET)

# Epic 1의 기본값(336시간)과 다른 수명. 판정과 출력이 `.env.prod`의 값을 쓰는지 본다.
PROD_TTL = timedelta(hours=720)
DEFAULT_TTL = timedelta(hours=336)

PROD_DOTENV = {
    "FRONTEND_URL": PROD_FRONTEND,
    "DATABASE_URL": PROD_DATABASE,
    "GOOGLE_CLIENT_ID": "1234567890-prod.apps.googleusercontent.com",
    "GOOGLE_CLIENT_SECRET": GOOGLE_SECRET,
    "LOGIN_SESSION_TTL_HOURS": "720",
}

PROD_SETTINGS = CheckSettings(
    frontend_url=PROD_FRONTEND,
    backend_url=PROD_BACKEND,
    database_url=PROD_DATABASE,
    database_label=DB_HOST,
    session_ttl=PROD_TTL,
    prod=True,
)


def dotenv_with(**changes: str | None) -> dict[str, str]:
    """PROD_DOTENV에서 몇 값을 바꾼 것. None을 주면 그 키를 뺀다."""
    values = dict(PROD_DOTENV)
    for name, value in changes.items():
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value
    return values


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# --- TC-2.4.1: 운영 모드의 설정 ----------------------------------------------------------------


class TestResolveProdSettings:
    """TC-2.4.1. `https://localhost:포트`와 https의 백엔드만 받는다.

    나머지는 키의 이름과 함께 거절한다.
    """

    def test_accepts_https_localhost_and_https_backend(self) -> None:
        settings = resolve_prod_settings(PROD_DOTENV, backend_url=PROD_BACKEND)

        assert settings == PROD_SETTINGS
        # 대역 서버는 FRONTEND_URL의 호스트와 포트에서 받는다.
        assert (settings.frontend_host, settings.frontend_port) == ("localhost", 5173)

    def test_accepts_loopback_address_and_backend_with_port(self) -> None:
        settings = resolve_prod_settings(
            dotenv_with(FRONTEND_URL="https://127.0.0.1:5174"),
            backend_url="https://be.example.run.app:8443",
        )

        assert settings.frontend_url == "https://127.0.0.1:5174"
        assert settings.backend_url == "https://be.example.run.app:8443"
        assert settings.prod is True

    def test_session_ttl_is_the_value_of_the_file(self) -> None:
        settings = resolve_prod_settings(
            dotenv_with(LOGIN_SESSION_TTL_HOURS="24"), backend_url=PROD_BACKEND
        )

        assert settings.session_ttl == timedelta(hours=24)

    def test_session_ttl_defaults_to_336_hours(self) -> None:
        settings = resolve_prod_settings(
            dotenv_with(LOGIN_SESSION_TTL_HOURS=None), backend_url=PROD_BACKEND
        )

        assert settings.session_ttl == DEFAULT_TTL

    @pytest.mark.parametrize(
        "frontend_url",
        [
            # 운영 모드가 http의 FRONTEND_URL을 받으면 Secure를 확인할 수 없다(반증 조건).
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            # 대역 서버는 이 컴퓨터에서 받으므로 localhost나 127.0.0.1이어야 한다.
            "https://diegesis.example",
            "https://diegesis.example:5173",
            # 포트를 반드시 적는다. 기본 포트는 브라우저가 Origin에 적지 않으므로 쓰지 않는다.
            "https://localhost",
            "https://localhost:443",
            "https://localhost:0",
            "https://localhost:eighty",
            # 경로, 쿼리, 프래그먼트, 사용자 정보가 붙으면 서버의 출처 확인과 맞지 않는다.
            "https://localhost:5173/",
            "https://localhost:5173/app",
            "https://localhost:5173?next=/",
            "https://localhost:5173#top",
            "https://reader@localhost:5173",
            "https://LOCALHOST:5173",
            "",
            None,
        ],
    )
    def test_rejects_frontend_url(self, frontend_url: str | None) -> None:
        with pytest.raises(ValueError, match="FRONTEND_URL"):
            resolve_prod_settings(dotenv_with(FRONTEND_URL=frontend_url), backend_url=PROD_BACKEND)

    @pytest.mark.parametrize(
        "backend_url",
        [
            "http://be.example.run.app",
            "https://be.example.run.app/api",
            "https://be.example.run.app/",
            "https://be.example.run.app?x=1",
            "https://be.example.run.app#x",
            "https://user:pw@be.example.run.app",
            "https://be.example.run.app:eighty",
            "https://",
            "be.example.run.app",
            "",
        ],
    )
    def test_rejects_backend_url(self, backend_url: str) -> None:
        with pytest.raises(ValueError, match="--backend-url"):
            resolve_prod_settings(PROD_DOTENV, backend_url=backend_url)

    @pytest.mark.parametrize(
        "database_url",
        [
            None,
            "",
            f"mysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb",
            f"postgres://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb",
            f"postgresql+psycopg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb",
            f"postgresql+asyncpg://{DB_USER}:{DB_PASSWORD}@/neondb?ssl=require",
        ],
    )
    def test_rejects_database_url_without_showing_it(self, database_url: str | None) -> None:
        with pytest.raises(ValueError, match="DATABASE_URL") as excinfo:
            resolve_prod_settings(dotenv_with(DATABASE_URL=database_url), backend_url=PROD_BACKEND)

        message = str(excinfo.value)
        assert DB_USER not in message
        assert DB_PASSWORD not in message

    @pytest.mark.parametrize("hours", ["0", "-1", "abc", "", "1.5", "²", " "])
    def test_rejects_session_ttl(self, hours: str) -> None:
        with pytest.raises(ValueError, match="LOGIN_SESSION_TTL_HOURS"):
            resolve_prod_settings(
                dotenv_with(LOGIN_SESSION_TTL_HOURS=hours), backend_url=PROD_BACKEND
            )

    def test_environment_does_not_change_the_result(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # 로컬의 셸에 남은 값이 운영의 값을 덮으면, 운영의 서버와 다른 주소에 대역 서버가 뜬다.
        monkeypatch.setenv("FRONTEND_URL", LOCAL_FRONTEND)
        monkeypatch.setenv("DATABASE_URL", "postgresql://diegesis:diegesis@localhost:5432/diegesis")
        monkeypatch.setenv("LOGIN_SESSION_TTL_HOURS", "1")

        assert resolve_prod_settings(PROD_DOTENV, backend_url=PROD_BACKEND) == PROD_SETTINGS
        # 파일에 없는 값을 환경변수에서 채우지도 않는다.
        without_ttl = resolve_prod_settings(
            dotenv_with(LOGIN_SESSION_TTL_HOURS=None), backend_url=PROD_BACKEND
        )
        assert without_ttl.session_ttl == DEFAULT_TTL

    def test_environment_does_not_fill_a_missing_frontend_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FRONTEND_URL", PROD_FRONTEND)

        with pytest.raises(ValueError, match="FRONTEND_URL"):
            resolve_prod_settings(dotenv_with(FRONTEND_URL=None), backend_url=PROD_BACKEND)


class TestLocalSettingsStayAsInEpic1:
    """TC-2.4.1. 로컬 모드의 설정은 Epic 1과 같다."""

    def test_defaults(self) -> None:
        settings = resolve_settings({}, {})

        assert settings.frontend_url == "http://localhost:5173"
        assert settings.backend_url == "http://localhost:8080"
        assert settings.database_url == "postgresql://diegesis:diegesis@localhost:5432/diegesis"
        assert settings.database_label == "localhost:5432"
        assert settings.session_ttl == DEFAULT_TTL
        assert settings.prod is False

    def test_values_of_env_local(self) -> None:
        dotenv = {"FRONTEND_URL": "http://127.0.0.1:3000", "API_PORT": "8081", "DB_PORT": "5433"}

        settings = resolve_settings({}, dotenv)

        assert settings == CheckSettings(
            frontend_url="http://127.0.0.1:3000",
            backend_url="http://localhost:8081",
            database_url="postgresql://diegesis:diegesis@localhost:5433/diegesis",
            database_label="localhost:5433",
            session_ttl=DEFAULT_TTL,
            prod=False,
        )

    def test_local_mode_still_rejects_https_frontend_url(self) -> None:
        with pytest.raises(ValueError):
            resolve_settings({}, {"FRONTEND_URL": PROD_FRONTEND})

    def test_repr_of_settings_has_no_database_url(self) -> None:
        # 설정이 예외나 테스트의 실패 메시지에 찍혀도 운영의 자격 증명이 드러나지 않는다.
        text = repr(PROD_SETTINGS)

        assert DB_PASSWORD not in text
        assert DB_USER not in text


@dataclass
class ConnectCall:
    dsn: str
    kwargs: dict[str, object]


@pytest.fixture
def connect_calls(monkeypatch: pytest.MonkeyPatch) -> list[ConnectCall]:
    """asyncpg.connect를 가짜로 바꿔, 받은 DSN과 인자를 기록한다. 어디에도 접속하지 않는다."""
    calls: list[ConnectCall] = []

    async def fake_connect(dsn: str, **kwargs: object) -> object:
        calls.append(ConnectCall(dsn, kwargs))
        return object()

    monkeypatch.setattr(asyncpg, "connect", fake_connect)
    return calls


READ_ONLY = {"default_transaction_read_only": "on"}


class TestConnectReadOnly:
    """TC-2.4.1. 운영의 DATABASE_URL로 TLS를 켜고, 읽기 전용 트랜잭션으로만 접속한다.

    asyncpg는 주소의 `ssl`을 TLS 설정이 아니라 서버 설정으로 넘긴다. 그래서 `ssl=require`를 그대로
    넘기면 TLS를 강제하지 않고, 서버에 `ssl`이라는 설정을 보낸다.
    """

    async def test_ssl_require_becomes_sslmode_require(
        self, connect_calls: list[ConnectCall]
    ) -> None:
        await connect_read_only(PROD_DATABASE)

        (call,) = connect_calls
        assert call.dsn == f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb?sslmode=require"
        assert call.kwargs["server_settings"] == READ_ONLY

    async def test_other_parameters_are_kept(self, connect_calls: list[ConnectCall]) -> None:
        await connect_read_only(PROD_DATABASE + "&application_name=login-check")

        (call,) = connect_calls
        parts = urlsplit(call.dsn)
        assert (parts.scheme, parts.netloc, parts.path) == (
            "postgresql",
            f"{DB_USER}:{DB_PASSWORD}@{DB_HOST}",
            "/neondb",
        )
        assert parse_qs(parts.query) == {
            "sslmode": ["require"],
            "application_name": ["login-check"],
        }
        assert call.kwargs["server_settings"] == READ_ONLY

    async def test_prod_settings_connect_with_tls(self, connect_calls: list[ConnectCall]) -> None:
        settings = resolve_prod_settings(PROD_DOTENV, backend_url=PROD_BACKEND)

        await connect_read_only(settings.database_url)

        (call,) = connect_calls
        assert parse_qs(urlsplit(call.dsn).query) == {"sslmode": ["require"]}
        assert call.kwargs["server_settings"] == READ_ONLY

    async def test_local_address_is_passed_as_before(
        self, connect_calls: list[ConnectCall]
    ) -> None:
        local = resolve_settings({}, {}).database_url

        await connect_read_only(local)

        (call,) = connect_calls
        assert call.dsn == local
        assert call.kwargs["server_settings"] == READ_ONLY


# --- TC-2.4.2: 두 쿠키의 Secure --------------------------------------------------------------

LOGIN_AT = datetime(2026, 11, 27, 7, 0, 0, tzinfo=UTC)
CREATED_AT = LOGIN_AT - timedelta(seconds=2)
USER_ID = uuid.UUID("5d0e2b7a-1c3f-4e8a-9b6d-2f7c8a9e0b13")
COOKIE_SHA = sha("prod-session-cookie-marker")

ALLOWED_A = AllowedRow(email=A, role="user", created_at=LOGIN_AT - timedelta(days=1))
USER_A = UserRow(
    id=USER_ID, email=A, google_sub="109876543210", display_name="독자 A", created_at=CREATED_AT
)


def session_cookie(*, secure: bool) -> CookieState:
    return CookieState(
        name=SESSION_COOKIE,
        path="/",
        http_only=True,
        secure=secure,
        same_site="Lax",
        value_sha256=COOKIE_SHA,
    )


def state_set_cookie(*, secure: bool) -> SetCookie:
    """로그인 시작이 diegesis_oauth_state를 심는 Set-Cookie."""
    header = f"{STATE_COOKIE}=stateMarker.n.v; HttpOnly; SameSite=Lax; Path=/api/auth/google"
    return parse_set_cookie(header + "; Max-Age=600" + ("; Secure" if secure else ""))


def snapshots(
    frontend: str, *, session_secure: bool, expires_after: timedelta
) -> tuple[Snapshot, Snapshot]:
    """표 그대로의 로그인 전과 로그인 후. 로그인 후의 쿠키의 Secure와 만료 시각만 바꿀 수 있다."""
    before = Snapshot(
        db=DbState(allowed=(ALLOWED_A,), users=(), sessions=(), session_total=0),
        browser=BrowserState(url=f"{frontend}/", cookies=()),
    )
    session = SessionRow(
        token_hash=COOKIE_SHA,
        user_id=USER_ID,
        user_email=A,
        expires_at=CREATED_AT + expires_after,
        created_at=CREATED_AT,
    )
    after = Snapshot(
        db=DbState(allowed=(ALLOWED_A,), users=(USER_A,), sessions=(session,), session_total=1),
        browser=BrowserState(url=f"{frontend}/", cookies=(session_cookie(secure=session_secure),)),
    )
    return before, after


def judge_after_login(
    *,
    prod: bool,
    session_secure: bool,
    state: SetCookie | None,
    ttl: timedelta = PROD_TTL,
    expires_after: timedelta = PROD_TTL,
) -> list[str]:
    frontend = PROD_FRONTEND if prod else LOCAL_FRONTEND
    before, after = snapshots(frontend, session_secure=session_secure, expires_after=expires_after)
    return judge_allowed_after_login(
        after,
        before=before,
        email=A,
        login_at=LOGIN_AT,
        frontend_url=frontend,
        prod=prod,
        session_ttl=ttl,
        state_cookie=state,
    )


def assert_reports_one(mismatches: list[str], *words: str) -> None:
    assert len(mismatches) == 1, mismatches
    assert mismatches[0].startswith("브라우저: "), mismatches
    for word in words:
        assert word in mismatches[0], mismatches


class TestSecureOfCookiesAfterLogin:
    """TC-2.4.2. 운영 모드는 Secure가 없는 쿠키를, 로컬 모드는 Secure가 있는 쿠키를 보고한다.

    모드를 보지 않고 판정하면(언제나 Secure를 요구하거나 언제나 받아들이면) 네 조합 가운데 둘이
    틀린다.
    """

    @pytest.mark.parametrize(
        ("prod", "session_secure", "reported"),
        [(True, True, False), (True, False, True), (False, True, True), (False, False, False)],
    )
    def test_session_cookie(self, prod: bool, session_secure: bool, reported: bool) -> None:
        # 로그인 시작의 Set-Cookie는 그 모드에 맞게 두어, diegesis_session만 보고되게 한다.
        mismatches = judge_after_login(
            prod=prod, session_secure=session_secure, state=state_set_cookie(secure=prod)
        )

        if reported:
            assert_reports_one(mismatches, SESSION_COOKIE, "Secure")
        else:
            assert mismatches == []

    @pytest.mark.parametrize(
        ("prod", "state_secure", "reported"),
        [(True, True, False), (True, False, True), (False, True, True), (False, False, False)],
    )
    def test_state_cookie_planted_by_login_start(
        self, prod: bool, state_secure: bool, reported: bool
    ) -> None:
        mismatches = judge_after_login(
            prod=prod, session_secure=prod, state=state_set_cookie(secure=state_secure)
        )

        if reported:
            assert_reports_one(mismatches, STATE_COOKIE, "Secure", LOGIN_PATH)
        else:
            assert mismatches == []

    def test_prod_mode_reports_when_login_start_planted_no_state_cookie(self) -> None:
        mismatches = judge_after_login(prod=True, session_secure=True, state=None)

        assert_reports_one(mismatches, STATE_COOKIE, LOGIN_PATH)

    def test_local_mode_does_not_report_when_it_saw_no_state_cookie(self) -> None:
        assert judge_after_login(prod=False, session_secure=False, state=None) == []

    def test_expires_at_is_judged_with_the_ttl_of_settings(self) -> None:
        state = state_set_cookie(secure=True)
        assert judge_after_login(prod=True, session_secure=True, state=state) == []

        # 서버가 기본값(336시간)으로 만든 행은 `.env.prod`의 수명(720시간)과 다르다.
        mismatches = judge_after_login(
            prod=True, session_secure=True, state=state, expires_after=DEFAULT_TTL
        )

        assert len(mismatches) == 1, mismatches
        assert mismatches[0].startswith("login_sessions: expires_at"), mismatches
        assert "720시간" in mismatches[0]
        assert "336시간" not in mismatches[0]


T0 = datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC)
TOKEN = "prodSessionTokenMarker5Z"
STATE = "prodStateCookieMarker.n.v"


def state_header(*, secure: bool = True, max_age: int = 600, path: str = "/api/auth/google") -> str:
    header = f"{STATE_COOKIE}={STATE}; HttpOnly; SameSite=Lax; Path={path}; Max-Age={max_age}"
    return header + ("; Secure" if secure else "")


def exchange(
    target: str,
    *,
    at: datetime = T0,
    method: str = "GET",
    navigation: bool = False,
    sent: str | None = None,
    status: int = 200,
    set_cookies: tuple[str, ...] = (),
    body: dict[str, object] | None = None,
) -> Exchange:
    return Exchange(
        at=at,
        method=method,
        target=target,
        navigation=navigation,
        sent=parse_cookie_header(sent),
        status=status,
        set_cookies=tuple(parse_set_cookie(header) for header in set_cookies),
        body=body,
    )


class TestBrowserWatchSeesTheStateCookieOfLoginStart:
    """TC-2.4.2. 판정에 넘기는 것은 이 점검에서 로그인 시작의 응답이 그 쿠키를 심은 Set-Cookie다."""

    def test_keeps_the_set_cookie_planted_by_login_start(self) -> None:
        watch = BrowserWatch(PROD_FRONTEND)
        watch.observe(exchange("/", navigation=True))
        watch.observe(
            exchange(LOGIN_PATH, navigation=True, status=302, set_cookies=(state_header(),))
        )
        # 로그인 결과 처리가 그 쿠키를 지워도, 심은 Set-Cookie는 그대로 판정에 넘긴다.
        delete = f"{STATE_COOKIE}=; HttpOnly; SameSite=Lax; Path=/api/auth/google; Max-Age=0"
        watch.observe(
            exchange(
                CALLBACK_PATH,
                navigation=True,
                sent=f"{STATE_COOKIE}={STATE}",
                status=302,
                set_cookies=(delete + "; Secure",),
            )
        )

        assert watch.login_state_cookie == parse_set_cookie(state_header())

    def test_nothing_before_login_start(self) -> None:
        watch = BrowserWatch(PROD_FRONTEND)
        watch.observe(exchange("/", navigation=True))
        watch.observe(exchange(ME_PATH, status=401))

        assert watch.login_state_cookie is None

    @pytest.mark.parametrize(
        "header",
        [
            # 지우는 Set-Cookie는 심은 것이 아니다.
            state_header(max_age=0),
            f"{STATE_COOKIE}=; Path=/api/auth/google; Expires=Thu, 01 Jan 1970 00:00:00 GMT",
            # 다른 쿠키다.
            f"{SESSION_COOKIE}={TOKEN}; HttpOnly; SameSite=Lax; Path=/; Max-Age=600; Secure",
        ],
    )
    def test_ignores_set_cookies_that_do_not_plant_it(self, header: str) -> None:
        watch = BrowserWatch(PROD_FRONTEND)
        watch.observe(exchange(LOGIN_PATH, navigation=True, status=302, set_cookies=(header,)))

        assert watch.login_state_cookie is None

    def test_ignores_responses_other_than_login_start(self) -> None:
        watch = BrowserWatch(PROD_FRONTEND)
        watch.observe(exchange(ME_PATH, status=200, set_cookies=(state_header(),)))
        watch.observe(
            exchange(CALLBACK_PATH, navigation=True, status=302, set_cookies=(state_header(),))
        )

        assert watch.login_state_cookie is None

    def test_the_last_login_start_wins(self) -> None:
        # 사람이 [Google로 로그인]을 두 번 누르면, 브라우저는 나중의 쿠키로 결과 처리에 간다.
        watch = BrowserWatch(PROD_FRONTEND)
        first = state_header(secure=True)
        second = state_header(secure=False)
        for header in (first, second):
            watch.observe(exchange(LOGIN_PATH, navigation=True, status=302, set_cookies=(header,)))

        assert watch.login_state_cookie == parse_set_cookie(second)


@dataclass
class ProdServer:
    """점검 1을 안내대로 따라 하는 사람과, 운영의 서버와 Neon을 흉내 낸다.

    사람이 안내를 받으면 그 일이 만든 요청과 응답을 대역 서버의 기록으로 큐에 넣고, 서버는 표대로
    테이블을 바꾼다. faults에 이름을 넣으면 그 자리에서만 표와 다르게 움직인다.
    """

    faults: set[str] = field(default_factory=set)
    exchanges: asyncio.Queue[Exchange] = field(default_factory=asyncio.Queue)
    now: datetime = T0
    users: tuple[UserRow, ...] = ()
    sessions: tuple[SessionRow, ...] = ()
    reads: list[str] = field(default_factory=list)

    def _put(
        self,
        target: str,
        *,
        method: str = "GET",
        navigation: bool = False,
        sent: str | None = None,
        status: int = 200,
        set_cookies: tuple[str, ...] = (),
        body: dict[str, object] | None = None,
    ) -> None:
        """브라우저가 요청 하나를 보내고 응답을 받는다. 대역 서버가 그것을 기록한다."""
        self.now += timedelta(seconds=1)
        self.exchanges.put_nowait(
            exchange(
                target,
                at=self.now,
                method=method,
                navigation=navigation,
                sent=sent,
                status=status,
                set_cookies=set_cookies,
                body=body,
            )
        )

    def ask(self, step: str, message: str) -> None:
        self.now += timedelta(minutes=3)
        session = f"{SESSION_COOKIE}={TOKEN}"
        if step == STEP_OPEN:
            self._put("/", navigation=True)
            self._put(ME_PATH, status=401, body={"code": "NOT_AUTHENTICATED"})
        elif step == STEP_LOG_IN:
            secure_state = "state_without_secure" not in self.faults
            self._put(
                LOGIN_PATH,
                navigation=True,
                status=302,
                set_cookies=(state_header(secure=secure_state),),
            )
            self.now += timedelta(minutes=2)
            self._log_in()
            secure = "" if "session_without_secure" in self.faults else "; Secure"
            max_age = int(PROD_TTL.total_seconds())
            self._put(
                CALLBACK_PATH,
                navigation=True,
                sent=f"{STATE_COOKIE}={STATE}",
                status=302,
                set_cookies=(
                    f"{session}; HttpOnly; SameSite=Lax; Path=/; Max-Age={max_age}{secure}",
                    state_header(max_age=0),
                ),
            )
            self._put("/", navigation=True, sent=session)
        elif step == STEP_ME:
            body: dict[str, object] = {"id": str(USER_ID), "email": A, "display_name": "독자 A"}
            self._put(ME_PATH, sent=session, status=200, body={**body, "role": "user"})
        elif step == STEP_LOG_OUT:
            self.sessions = ()
            delete = f"{SESSION_COOKIE}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0; Secure"
            self._put(LOGOUT_PATH, method="POST", sent=session, status=204, set_cookies=(delete,))
            self._put(ME_PATH, status=401, body={"code": "NOT_AUTHENTICATED"})
        else:
            raise AssertionError(f"점검 1에 없는 안내: {step}")

    def _log_in(self) -> None:
        # 결과 처리의 요청이 대역 서버에 기록되는 시각에 서버가 행을 만든다.
        created = self.now + timedelta(seconds=1)
        ttl = DEFAULT_TTL if "server_uses_default_ttl" in self.faults else PROD_TTL
        self.users = (replace(USER_A, created_at=created),)
        self.sessions = (SessionRow(sha(TOKEN), USER_ID, A, created + ttl, created),)

    async def read_state(self, database_url: str, *, emails: tuple[str, ...]) -> DbState:
        self.reads.append(database_url)
        return DbState(
            allowed=(ALLOWED_A,),
            users=self.users,
            sessions=self.sessions,
            session_total=len(self.sessions),
        )


@pytest.fixture
def prod_server(monkeypatch: pytest.MonkeyPatch) -> ProdServer:
    server = ProdServer()

    async def no_database(database_url: str) -> asyncpg.Connection:
        raise AssertionError("가짜를 거치지 않고 데이터베이스에 연결하려 했다")

    monkeypatch.setattr(login_check, "read_state", server.read_state)
    monkeypatch.setattr(login_check, "_ask", server.ask)
    monkeypatch.setattr(login_check, "connect_read_only", no_database)
    # 층이 기다리는 요청을 알아보지 못하게 고장 나면 5분씩 멈추지 않고 이 시간 뒤에 끝난다.
    monkeypatch.setattr(login_check, "LOGIN_WAIT_SECONDS", 2)
    return server


class TestCheckAllowedPassesModeAndTtlToTheJudge:
    """TC-2.4.2. 점검 1을 진행하는 층은 설정의 모드와 수명, 로그인 시작의 Set-Cookie를 판정에
    넘긴다.

    판정 함수의 새 인자는 기본값이 로컬 모드이므로, 층이 넘기지 않으면 운영 모드에서 표대로 움직인
    서버를 표와 다르다고 보고하거나, 표와 다른 서버를 놓친다.
    """

    @pytest.mark.parametrize(
        ("fault", "words"),
        [
            (None, ()),
            ("state_without_secure", (STATE_COOKIE, "Secure")),
            ("session_without_secure", (SESSION_COOKIE, "Secure")),
            ("server_uses_default_ttl", ("expires_at", "720시간")),
        ],
    )
    async def test_only_the_fault_is_reported_after_login(
        self, prod_server: ProdServer, fault: str | None, words: tuple[str, ...]
    ) -> None:
        if fault is not None:
            prod_server.faults.add(fault)
        found: list[str] = []

        await login_check._check_allowed(
            prod_server.exchanges, PROD_SETTINGS, Args(allowed_email=A, denied_email=B), found
        )

        assert prod_server.reads == [PROD_DATABASE] * 4
        if fault is None:
            assert found == []
        else:
            assert len(found) == 1, found
            assert found[0].startswith("[점검 1 · 로그인 후] "), found
            for word in words:
                assert word in found[0], found


# --- 명령의 인자 -------------------------------------------------------------------------------


class TestArguments:
    def test_prod_reads_env_prod_at_repo_root_by_default(self) -> None:
        args = parse_args([*ARGV, "--prod", "--backend-url", PROD_BACKEND])

        assert login_check.PROD_DOTENV_PATH == REPO_ROOT / ".env.prod"
        assert args == Args(
            allowed_email=A,
            denied_email=B,
            prod=ProdArgs(env_file=REPO_ROOT / ".env.prod", backend_url=PROD_BACKEND),
        )

    def test_prod_with_env_file(self, tmp_path: Path) -> None:
        path = tmp_path / "prod.env"

        args = parse_args([*ARGV, "--prod", "--env-file", str(path), "--backend-url", PROD_BACKEND])

        assert args.prod == ProdArgs(env_file=path, backend_url=PROD_BACKEND)

    def test_local_mode_has_no_prod_values(self) -> None:
        assert parse_args(ARGV) == Args(allowed_email=A, denied_email=B)

    @pytest.mark.parametrize(
        "extra",
        [
            ["--env-file", ".env.prod"],
            ["--backend-url", PROD_BACKEND],
            ["--env-file", ".env.prod", "--backend-url", PROD_BACKEND],
            # 운영 모드에는 백엔드의 주소가 반드시 필요하다.
            ["--prod"],
            ["--prod", "--env-file", ".env.prod"],
        ],
    )
    def test_rejects(self, extra: list[str]) -> None:
        with pytest.raises(SystemExit) as excinfo:
            parse_args([*ARGV, *extra])

        assert excinfo.value.code == 2

    def test_help_describes_the_prod_mode(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as excinfo:
            parse_args(["--help"])

        assert excinfo.value.code == 0
        help_text = capsys.readouterr().out
        for option in ("--prod", "--env-file", "--backend-url"):
            assert option in help_text
        assert "ADR-035" in help_text

    def test_service_name_is_that_of_prod_env(self) -> None:
        assert PROD_SERVICE == prod_env.SERVICE


# --- TC-2.4.4: 운영 모드의 출력 --------------------------------------------------------------


def google_location(**params: str) -> str:
    """`GET /api/auth/google/login`이 돌려주는 Location. 기본값은 확인을 모두 통과하는 꼴이다."""
    query = {
        "client_id": PROD_DOTENV["GOOGLE_CLIENT_ID"],
        "redirect_uri": PROD_FRONTEND + CALLBACK_PATH,
        "response_type": "code",
        "scope": "openid email profile",
        "state": "s",
        "nonce": "n",
        "code_challenge": "c",
        "code_challenge_method": "S256",
        **params,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(query)


HttpReply = tuple[int, str | None] | None


@dataclass
class Fakes:
    """가짜 함수가 돌려줄 것과, 가짜 함수가 불린 인자의 기록. 기본값은 모든 확인을 통과한다."""

    health: HttpReply = (200, None)
    login: HttpReply = (302, google_location())
    precheck_result: list[PrecheckProblem] = field(default_factory=list)
    precheck_error: Exception | None = None
    port_busy: bool = False

    http_calls: list[tuple[str, str]] = field(default_factory=list)
    precheck_calls: list[tuple[str, str, str]] = field(default_factory=list)
    port_calls: list[tuple[str, int]] = field(default_factory=list)
    run_calls: list[tuple[CheckSettings, Args]] = field(default_factory=list)


@pytest.fixture
def env_prod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """운영 모드가 읽을 `.env.prod`.

    로컬의 `.env.local`과 셸의 환경변수에는 로컬의 값을 둔다. 운영 모드가 그것을 읽으면 설정 줄과
    각 확인에 로컬의 값이 나온다.
    """
    path = tmp_path / ".env.prod"
    path.write_text("".join(f"{k}={v}\n" for k, v in PROD_DOTENV.items()), encoding="utf-8")
    env_local = tmp_path / ".env.local"
    env_local.write_text(f"FRONTEND_URL={LOCAL_FRONTEND}\nAPI_PORT=18080\n", encoding="utf-8")
    monkeypatch.setattr(login_check, "DOTENV_PATH", env_local)
    monkeypatch.setenv("FRONTEND_URL", LOCAL_FRONTEND)
    monkeypatch.setenv("DATABASE_URL", "postgresql://diegesis:diegesis@localhost:5432/diegesis")
    return path


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch, env_prod: Path) -> Fakes:
    fakes = Fakes()

    def fake_http_get(backend_url: str, path: str) -> HttpReply:
        fakes.http_calls.append((backend_url, path))
        if path == HEALTH_PATH:
            return fakes.health
        if path == LOGIN_PATH:
            return fakes.login
        raise AssertionError(f"점검을 시작하기 전의 확인이 모르는 경로를 불렀다: {path}")

    async def fake_precheck(
        database_url: str, *, allowed_email: str, denied_email: str
    ) -> list[PrecheckProblem]:
        fakes.precheck_calls.append((database_url, allowed_email, denied_email))
        if fakes.precheck_error is not None:
            raise fakes.precheck_error
        return list(fakes.precheck_result)

    def fake_port_in_use(host: str, port: int) -> bool:
        fakes.port_calls.append((host, port))
        return fakes.port_busy

    async def fake_run_checks(settings: CheckSettings, args: Args) -> list[str]:
        fakes.run_calls.append((settings, args))
        return []

    async def no_database(database_url: str) -> asyncpg.Connection:
        raise AssertionError("가짜를 거치지 않고 데이터베이스에 연결하려 했다")

    monkeypatch.setattr(login_check, "_http_get", fake_http_get)
    monkeypatch.setattr(login_check, "precheck", fake_precheck)
    monkeypatch.setattr(login_check, "port_in_use", fake_port_in_use)
    monkeypatch.setattr(login_check, "run_checks", fake_run_checks)
    monkeypatch.setattr(login_check, "connect_read_only", no_database)
    return fakes


def prod_argv(env_file: Path) -> list[str]:
    return [*ARGV, "--prod", "--env-file", str(env_file), "--backend-url", PROD_BACKEND]


def assert_no_credentials(*outputs: str) -> None:
    for output in outputs:
        for secret in SECRETS:
            assert secret not in output, f"출력에 자격 증명({secret})이 나왔다:\n{output}"
        assert PROD_DATABASE not in output


A_NOT_ALLOWED = PrecheckProblem(
    problem=f"계정 A({A})가 허용 목록에 없다. user로 있어야 한다.",
    fix_sql=(
        "INSERT INTO allowed_emails (email, role)\n"
        f"VALUES (lower('{A}'), 'user')\n"
        "ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role;"
    ),
)

COMPOSE_WORDS = ("docker compose", "psql", ".env.local")


class TestProdOutputHasNoCredentials:
    """TC-2.4.4. 설정 줄, 점검 전 확인, 데이터베이스에 닿지 못했을 때의 출력에 자격 증명이 없다."""

    def test_settings_line_shows_hosts_and_ttl_only(
        self, fakes: Fakes, env_prod: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(prod_argv(env_prod))

        out, err = capsys.readouterr()
        assert code == 0, err
        (line,) = [line for line in out.splitlines() if "FRONTEND_URL=" in line]
        assert PROD_FRONTEND in line
        assert PROD_BACKEND in line
        assert DB_HOST in line
        assert "720시간" in line
        assert_no_credentials(out, err)
        # 설정은 `.env.prod`와 `--backend-url`에서 정했고, 각 확인과 점검에 그대로 쓰였다.
        assert fakes.run_calls == [
            (
                PROD_SETTINGS,
                Args(
                    allowed_email=A,
                    denied_email=B,
                    prod=ProdArgs(env_file=env_prod, backend_url=PROD_BACKEND),
                ),
            )
        ]
        assert fakes.http_calls == [(PROD_BACKEND, HEALTH_PATH), (PROD_BACKEND, LOGIN_PATH)]
        assert fakes.precheck_calls == [(PROD_DATABASE, A, B)]
        assert fakes.port_calls == [("localhost", 5173)]

    def test_preflight_problems_show_prod_fixes(
        self, fakes: Fakes, env_prod: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.login = (
            302,
            google_location(client_id="", redirect_uri=PROD_BACKEND + CALLBACK_PATH),
        )
        fakes.precheck_result = [A_NOT_ALLOWED]
        fakes.port_busy = True

        code = main(prod_argv(env_prod))

        out, err = capsys.readouterr()
        assert code == 3
        assert fakes.run_calls == []
        assert_no_credentials(out, err)
        # redirect_uri와 client_id는 `.env.prod`를 고쳐 prod_env로 반영한다.
        assert err.count(PROD_ENV_SYNC) == 2, err
        assert ".env.prod의 FRONTEND_URL" in err
        assert ".env.prod에 GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET" in err
        # 상태를 맞추는 SQL은 Neon 콘솔에서 사람이 실행한다. 스크립트는 보여 주기만 한다.
        assert NEON_SQL_EDITOR in err
        assert "스크립트는 실행하지 않는다." in err
        for line in A_NOT_ALLOWED.fix_sql.splitlines():
            assert line in err
        for word in COMPOSE_WORDS:
            assert word not in err, err

    def test_server_unreachable_points_to_cloud_run(
        self, fakes: Fakes, env_prod: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.health = None

        code = main(prod_argv(env_prod))

        out, err = capsys.readouterr()
        assert code == 3
        assert f"백엔드({PROD_BACKEND})의 GET {HEALTH_PATH}가 200이 아니다(닿지 못함)." in err
        assert "--backend-url" in err
        assert PROD_SERVICE in err
        assert "README" in err
        for word in COMPOSE_WORDS:
            assert word not in err, err
        assert_no_credentials(out, err)

    def test_login_not_redirecting_points_to_cloud_run(
        self, fakes: Fakes, env_prod: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.login = (500, None)

        code = main(prod_argv(env_prod))

        out, err = capsys.readouterr()
        assert code == 3
        assert f"백엔드의 GET {LOGIN_PATH}가 302와 Location을 돌려주지 않았다" in err
        assert PROD_SERVICE in err
        for word in COMPOSE_WORDS:
            assert word not in err, err
        assert_no_credentials(out, err)

    @pytest.mark.parametrize(
        "error",
        [
            # asyncpg가 내는 예외의 메시지에는 사용자 이름이 들어 있다.
            asyncpg.exceptions.InvalidPasswordError(
                f'password authentication failed for user "{DB_USER}"'
            ),
            asyncpg.exceptions.InvalidCatalogNameError(f'database "neondb" of {DB_USER}'),
            OSError(f"could not connect to {PROD_DATABASE}"),
        ],
    )
    def test_database_unreachable_shows_host_and_error_name_only(
        self,
        fakes: Fakes,
        env_prod: Path,
        capsys: pytest.CaptureFixture[str],
        error: Exception,
    ) -> None:
        fakes.precheck_error = error

        code = main(prod_argv(env_prod))

        out, err = capsys.readouterr()
        assert code == 3
        name = type(error).__name__
        assert f"운영의 데이터베이스({DB_HOST})를 읽지 못했다: {name}" in err
        assert ".env.prod의 DATABASE_URL" in err
        assert "Neon" in err
        for word in COMPOSE_WORDS:
            assert word not in err, err
        assert_no_credentials(out, err)

    @pytest.mark.parametrize(
        ("changes", "key"),
        [
            ({"DATABASE_URL": f"mysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb"}, "DATABASE_URL"),
            ({"DATABASE_URL": None}, "DATABASE_URL"),
            ({"FRONTEND_URL": LOCAL_FRONTEND}, "FRONTEND_URL"),
            ({"LOGIN_SESSION_TTL_HOURS": "0"}, "LOGIN_SESSION_TTL_HOURS"),
        ],
    )
    def test_invalid_env_prod_exits_3_before_any_check(
        self,
        fakes: Fakes,
        env_prod: Path,
        capsys: pytest.CaptureFixture[str],
        changes: dict[str, str | None],
        key: str,
    ) -> None:
        values = dotenv_with(**changes)
        env_prod.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

        code = main(prod_argv(env_prod))

        out, err = capsys.readouterr()
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert key in err
        assert_no_credentials(out, err)
        assert fakes.http_calls == []
        assert fakes.precheck_calls == []
        assert fakes.run_calls == []

    def test_invalid_backend_url_exits_3(
        self, fakes: Fakes, env_prod: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = [*ARGV, "--prod", "--env-file", str(env_prod), "--backend-url", "http://be.x"]

        code = main(argv)

        err = capsys.readouterr().err
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert "--backend-url" in err
        assert fakes.http_calls == []

    def test_missing_env_file_exits_3(
        self, fakes: Fakes, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(prod_argv(tmp_path / "missing.env"))

        err = capsys.readouterr().err
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert "missing.env" in err
        assert fakes.http_calls == []
        assert fakes.run_calls == []
