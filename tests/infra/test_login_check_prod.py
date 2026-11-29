"""`scripts/login_check.py`의 운영 모드(`--prod`)의 설정, 판정, 안내의 테스트 (E2 S2.4, T2.4.1).

운영 모드는 이 컴퓨터의 대역 서버를 운영의 백엔드 앞에 세우고, Neon을 읽기 전용으로 읽어 Epic 1과
같은 표로 판정한다(ADR-035). Epic 1의 표와 다른 것은 두 쿠키에 `Secure`가 붙어야 한다는 것과,
로그인 상태의 수명이 `.env.prod`의 값이라는 것이다(docs/backlog/epic-2/testcase.md의 "운영 로그인
점검의 테이블 상태").

- TC-2.4.1: 운영 모드의 설정은 `--env-file`의 값과 `--backend-url`만으로 정하며, 환경변수를 보지
  않는다. `https://localhost:포트`의 `FRONTEND_URL`과 https의 백엔드만 받는다. 데이터베이스에는
  서버의 인증서를 확인하는 TLS로, 읽기 전용으로 접속한다. 읽기 전용은 Neon의 프록시를 거쳐도
  풀리지 않는다. 로컬 모드의 설정은 Epic 1과 같다.
- TC-2.4.2: 로그인 후의 판정은 모드에 따라 `diegesis_session`과, 로그인 시작이 심은
  `diegesis_oauth_state`의 `Secure`를 본다. 점검을 진행하는 층은 설정의 모드와 수명, 대역 서버가 본
  로그인 시작의 `Set-Cookie`를 판정에 넘긴다.
- TC-2.4.3: 운영 모드의 대역 서버는 HTTPS로 받고, `/api` 요청을 백엔드로 HTTPS로 넘기며 백엔드의
  인증서와 호스트 이름을 확인한다. 믿을 수 없는 인증서의 백엔드로는 넘기지 않고 502를 돌려준다. TLS
  핸드셰이크는 연결마다의 스레드에서 하므로, 아무것도 보내지 않는 연결 하나가 대역 서버를 멈추지
  않는다. 점검 전 확인(`_http_get`)도 https의 주소에는 인증서를 확인하며 HTTPS로 보낸다.
- TC-2.4.4: 운영 모드의 설정 줄, 점검 전 확인의 출력, 데이터베이스에 닿지 못했을 때의 출력에
  `DATABASE_URL`의 사용자 이름과 비밀번호가 없다. 고치는 방법은 compose가 아니라 운영의 방법을
  안내한다.
- 1차 리뷰: 비밀번호에 인코딩하지 않은 `/`가 든 주소로 접속하려 할 때 asyncpg의 `ValueError`가
  비밀번호의 조각을 담은 채로 새지 않는다(SEC-4). 운영 모드의 점검 전 헬스체크는 콜드 스타트를
  기다리며 몇 번 다시 묻는다(COR-4).
- 2차 리뷰: 다시 묻기 전에는 시도 사이마다 정해진 시간만큼 쉰다(TST-2). 인증서 확인의 실패와
  asyncpg의 설정 오류는 주소를 읽지 못한 것으로 바꾸지 않는다(COR-1). 비밀번호에 인코딩하지 않은
  `/`나 `@`가 든 주소는 거절하며, 비밀번호의 조각이나 사용자 이름을 호스트로 찍지 않는다(SEC-1).
  운영 모드의 인증서 안내는 README처럼 레포 밖의 `~/.diegesis-tls`를 쓴다(BEH-2).

Epic 1의 테스트 파일(`test_login_check*.py`)은 단언을 바꾸지 않고 그대로 통과해야 하므로(S2.4의
"못 박을 것"), 운영 모드의 테스트는 이 파일에만 둔다. 네트워크, 데이터베이스, 대역 서버에 닿는
함수는 monkeypatch로 가짜로 바꾸며, 이 파일의 어떤 테스트도 운영의 백엔드나 Neon에 닿지 않는다.
HTTPS의 테스트는 이 컴퓨터 안(`127.0.0.1`)에 띄운 가짜 백엔드만 쓴다.

TLS의 인증서는 테스트가 돌 때 `openssl` 명령으로 임시 폴더에 만든다(임시 CA, 그 CA가 서명한
인증서, CA와 무관한 자체 서명 인증서). 레포에는 인증서와 개인 키를 두지 않는다. `openssl`을 찾지
못하면 건너뛰지 않고 실패한다. 건너뛴 테스트는 초록으로 보이기 때문이다.
"""

import asyncio
import contextlib
import hashlib
import http.client
import re
import shutil
import socket
import ssl
import subprocess
import threading
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
    FrontendStandIn,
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
    run_checks,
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
# Neon이 주는 연결 문자열 그대로의 꼴. CONFIGURATION 3.2절의 꼴로 바꾸기 전이다.
NEON_ORIGINAL_DATABASE = (
    f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb?sslmode=require&channel_binding=require"
)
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


# --- 임시 인증서 -----------------------------------------------------------------------------
#
# mkcert가 하는 일(이 컴퓨터만 믿는 CA를 만들고, 그 CA로 localhost와 127.0.0.1의 인증서를
# 서명한다)을 openssl로 흉내 낸다. 점검 스크립트의 클라이언트 쪽 기본 컨텍스트
# (ssl.create_default_context)는 X.509를 엄격하게 확인하므로, mkcert의 인증서처럼 CA에는
# basicConstraints와 keyUsage와 SKI를, 서명한 인증서에는 SAN과 AKI를 넣는다.

CA_EXTENSIONS = """[ext]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
"""

LOCALHOST_NAMES = "DNS:localhost, IP:127.0.0.1"


def leaf_extensions(names: str, *, signed_by_ca: bool) -> str:
    authority = "authorityKeyIdentifier = keyid\n" if signed_by_ca else ""
    return (
        "[ext]\n"
        "basicConstraints = critical, CA:FALSE\n"
        "keyUsage = critical, digitalSignature, keyEncipherment\n"
        "extendedKeyUsage = serverAuth\n"
        f"subjectAltName = {names}\n"
        "subjectKeyIdentifier = hash\n"
        f"{authority}"
    )


def openssl(folder: Path, command: str, *extra: str) -> None:
    """openssl 명령 하나를 folder에서 실행한다. 찾지 못하거나 실패하면 테스트를 실패시킨다.

    command는 공백으로 나눈다. 파일의 이름에는 공백이 없고, 공백이 든 인자는 extra로 준다.
    """
    args = [*command.split(), *extra]
    executable = shutil.which("openssl")
    if executable is None:
        pytest.fail(
            "openssl을 찾지 못했다. TLS의 테스트는 openssl로 임시 인증서를 만든다. "
            "건너뛰면 초록으로 보이므로 실패로 둔다.",
            pytrace=False,
        )
    result = subprocess.run(
        [executable, *args], cwd=folder, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, f"openssl {' '.join(args)}이 실패했다:\n{result.stderr}"


def new_key_and_request(folder: Path, name: str, common_name: str) -> None:
    command = f"req -new -newkey rsa:2048 -nodes -keyout {name}-key.pem -out {name}.csr"
    openssl(folder, command, "-subj", f"/CN={common_name}")


def write_extensions(folder: Path, name: str, text: str) -> str:
    path = folder / f"{name}.ext"
    path.write_text(text, encoding="utf-8")
    return path.name


@dataclass(frozen=True)
class Certs:
    """테스트가 만든 임시 인증서와 개인 키의 경로."""

    folder: Path
    # 임시 CA의 인증서. 이 CA를 믿는 컨텍스트는 trusting()이 만든다.
    ca: Path
    # 그 CA가 서명한 localhost와 127.0.0.1의 인증서. mkcert localhost 127.0.0.1이 만드는 것과 같다.
    cert: Path
    key: Path
    # CA와 무관한 자체 서명 인증서. 이름(SAN)은 위와 같으므로, 믿을 수 없는 까닭은 서명뿐이다.
    self_signed: Path
    self_signed_key: Path
    # CA가 서명했지만 다른 이름(wrong.invalid)의 인증서. 호스트 이름의 확인만 이것을 거른다.
    wrong_name: Path
    wrong_name_key: Path

    def trusting(self) -> ssl.SSLContext:
        """임시 CA를 믿는 클라이언트 쪽 컨텍스트. 인증서와 호스트 이름을 확인한다."""
        return ssl.create_default_context(cafile=self.ca)


@pytest.fixture(scope="module")
def certs(tmp_path_factory: pytest.TempPathFactory) -> Certs:
    folder = tmp_path_factory.mktemp("tls")

    new_key_and_request(folder, "ca", "login_check test CA")
    extensions = write_extensions(folder, "ca", CA_EXTENSIONS)
    openssl(
        folder,
        "x509 -req -in ca.csr -signkey ca-key.pem -days 2 "
        f"-extfile {extensions} -extensions ext -out ca.pem",
    )

    signed = (
        ("localhost", "localhost", LOCALHOST_NAMES, 2),
        ("wrong-name", "wrong.invalid", "DNS:wrong.invalid", 3),
    )
    for name, common_name, names, serial in signed:
        new_key_and_request(folder, name, common_name)
        extensions = write_extensions(folder, name, leaf_extensions(names, signed_by_ca=True))
        openssl(
            folder,
            f"x509 -req -in {name}.csr -CA ca.pem -CAkey ca-key.pem -set_serial {serial} -days 2 "
            f"-extfile {extensions} -extensions ext -out {name}.pem",
        )

    new_key_and_request(folder, "self-signed", "localhost")
    extensions = write_extensions(
        folder, "self-signed", leaf_extensions(LOCALHOST_NAMES, signed_by_ca=False)
    )
    openssl(
        folder,
        "x509 -req -in self-signed.csr -signkey self-signed-key.pem -days 2 "
        f"-extfile {extensions} -extensions ext -out self-signed.pem",
    )

    return Certs(
        folder=folder,
        ca=folder / "ca.pem",
        cert=folder / "localhost.pem",
        key=folder / "localhost-key.pem",
        self_signed=folder / "self-signed.pem",
        self_signed_key=folder / "self-signed-key.pem",
        wrong_name=folder / "wrong-name.pem",
        wrong_name_key=folder / "wrong-name-key.pem",
    )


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

    @pytest.mark.parametrize(
        "password",
        ["pw-head@pw-mid/pw-tail", "pw-head/pw-tail", "pw-head@pw-tail"],
        ids=["@와 /", "/", "@"],
    )
    def test_rejects_database_url_with_unencoded_password(self, password: str) -> None:
        # urlsplit은 비밀번호의 / 앞에서 주소의 호스트 부분을 끝낸다. 그러면 비밀번호의 조각
        # (@와 /)이나 사용자 이름(/)을 호스트로 읽어 설정 줄과 점검 전 확인에 찍는다(2차 리뷰
        # SEC-1). @만 든 비밀번호는 prod_env.py가 거절하는 꼴이라 같은 기준으로 거절한다.
        url = PROD_DATABASE.replace(DB_PASSWORD, password)

        with pytest.raises(ValueError, match="DATABASE_URL") as excinfo:
            resolve_prod_settings(dotenv_with(DATABASE_URL=url), backend_url=PROD_BACKEND)

        message = str(excinfo.value)
        for part in (DB_USER, "pw-head", "pw-mid", "pw-tail"):
            assert part not in message

    def test_accepts_percent_encoded_password(self) -> None:
        url = PROD_DATABASE.replace(DB_PASSWORD, "pw-head%40pw-mid%2Fpw-tail")

        settings = resolve_prod_settings(dotenv_with(DATABASE_URL=url), backend_url=PROD_BACKEND)

        assert settings.database_label == DB_HOST

    @pytest.mark.parametrize(
        "database_url",
        [
            NEON_ORIGINAL_DATABASE,
            f"postgresql+asyncpg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb",
            PROD_DATABASE.replace("ssl=require", "ssl=prefer"),
            PROD_DATABASE.replace("ssl=require", "ssl=disable"),
            PROD_DATABASE.replace("ssl=require", "ssl="),
            PROD_DATABASE + "&sslmode=require",
            PROD_DATABASE + "&ssl=prefer",
            PROD_DATABASE.replace("ssl=require", "SSL=require"),
        ],
        ids=[
            "Neon의 원본",
            "ssl 없음",
            "prefer",
            "disable",
            "빈 값",
            "sslmode도 있음",
            "ssl이 둘",
            "대문자 키",
        ],
    )
    def test_rejects_database_url_that_does_not_verify_the_server(self, database_url: str) -> None:
        # TC-2.4.1: 운영 모드는 서버의 인증서와 호스트 이름을 확인하는 TLS로만 접속한다. 점검
        # 스크립트는 .env.prod를 직접 읽고 prod_env.py를 거치지 않는다. 이 꼴의 주소를 받으면
        # asyncpg는 확인하지 않는 TLS(sslmode=require)나 평문(ssl 없음, prefer)으로 Neon 소유자의
        # 비밀번호를 보낸다(3차 리뷰 SEC-1). 확인하는 값과 확인하지 않는 값이 함께 있으면
        # 주소만으로는 어느 쪽으로 접속할지 정해지지 않으므로 그것도 받지 않는다.
        # 접속(asyncpg_target)은 키를 대소문자대로 읽어 `SSL`을 TLS 설정으로 보지 않으므로, 판정도
        # 그 키를 받지 않는다(4차 리뷰 TST-2).
        with pytest.raises(ValueError, match="DATABASE_URL") as excinfo:
            resolve_prod_settings(dotenv_with(DATABASE_URL=database_url), backend_url=PROD_BACKEND)

        message = str(excinfo.value)
        assert DB_USER not in message
        assert DB_PASSWORD not in message
        # 고치는 방법을 알린다.
        assert "ssl=require" in message

    @pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
    def test_accepts_database_url_that_verifies_the_server(self, mode: str) -> None:
        url = PROD_DATABASE.replace("ssl=require", f"ssl={mode}") + "&application_name=login-check"

        settings = resolve_prod_settings(dotenv_with(DATABASE_URL=url), backend_url=PROD_BACKEND)

        assert settings.database_url == url
        assert settings.database_label == DB_HOST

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


# Neon의 프록시가 서버로 넘기는 시작 파라미터. asyncpg의 server_settings 가운데 나머지는 버린다.
# 실제 Neon에서 default_transaction_read_only와 statement_timeout은 버려지고, application_name과
# options(`-c 이름=값`)는 적용됨을 확인했다.
NEON_FORWARDED_STARTUP = frozenset({"application_name", "options"})
SET_PATTERN = re.compile(r"\s*SET\s+(?:SESSION\s+)?(\w+)\s*(?:=|TO)\s*'?(\w+)'?\s*;?\s*", re.I)
SET_READ_ONLY_PATTERN = re.compile(
    r"\s*SET\s+SESSION\s+CHARACTERISTICS\s+AS\s+TRANSACTION\s+READ\s+ONLY\s*;?\s*", re.I
)
SHOW_PATTERN = re.compile(r"\s*SHOW\s+(\w+)\s*;?\s*", re.I)


class FakeNeonConnection:
    """Neon의 프록시를 거친 연결을 흉내 낸다. 시작 파라미터는 프록시가 넘기는 것만 적용된다."""

    def __init__(self, server_settings: Mapping[str, str] | None) -> None:
        self.settings = {"default_transaction_read_only": "off"}
        # 접속한 뒤에 받은 문장. 읽기 전용을 SET으로 걸었는지 본다.
        self.executed: list[str] = []
        for name, value in (server_settings or {}).items():
            if name == "options":
                self.settings.update(re.findall(r"-c\s*(\w+)=(\S+)", value))
            elif name in NEON_FORWARDED_STARTUP:
                self.settings[name] = value

    async def execute(self, query: str, *args: object) -> str:
        self.executed.append(query)
        if SET_READ_ONLY_PATTERN.fullmatch(query):
            self.settings["default_transaction_read_only"] = "on"
            return "SET"
        if match := SET_PATTERN.fullmatch(query):
            self.settings[match[1].lower()] = match[2].lower()
            return "SET"
        raise AssertionError(f"가짜 연결이 모르는 문장이다: {query}")

    async def fetchval(self, query: str, *args: object) -> object:
        match = SHOW_PATTERN.fullmatch(query)
        assert match, f"가짜 연결이 모르는 문장이다: {query}"
        return self.settings.get(match[1].lower(), "")


@dataclass
class ConnectCall:
    dsn: str
    kwargs: dict[str, object]
    conn: FakeNeonConnection

    async def read_only(self) -> object:
        return await self.conn.fetchval("SHOW default_transaction_read_only")


@pytest.fixture
def connect_calls(monkeypatch: pytest.MonkeyPatch) -> list[ConnectCall]:
    """asyncpg.connect를 가짜로 바꿔, 받은 DSN과 인자와 돌려준 연결을 기록한다.

    돌려주는 연결은 Neon의 프록시를 흉내 낸다(FakeNeonConnection). 어디에도 접속하지 않는다.
    """
    calls: list[ConnectCall] = []

    async def fake_connect(dsn: str, **kwargs: object) -> FakeNeonConnection:
        server_settings = kwargs.get("server_settings")
        assert server_settings is None or isinstance(server_settings, dict)
        conn = FakeNeonConnection(server_settings)
        calls.append(ConnectCall(dsn, kwargs, conn))
        return conn

    monkeypatch.setattr(asyncpg, "connect", fake_connect)
    return calls


class TestConnectReadOnly:
    """TC-2.4.1. 운영의 DATABASE_URL로 서버의 인증서를 확인하는 TLS를 켜고, 읽기 전용으로 접속한다.

    asyncpg는 주소의 `ssl`을 TLS 설정이 아니라 서버 설정으로 넘긴다. 그리고 `sslmode=require`는
    암호화만 하고 서버의 인증서를 확인하지 않는다. 그러면 공용 Wi-Fi 같은 곳에서 중간자가 자기
    인증서를 내밀어도 연결되고, 서버인 척 평문 비밀번호를 요구하면 asyncpg가 보낸다
    (1차 리뷰 SEC-1).
    그래서 TLS를 요구하는 주소이면 `ssl`을 주소에서 빼고, 인증서와 호스트 이름을 확인하는
    `SSLContext`를 asyncpg의 `ssl` 인자로 넘긴다.
    """

    @pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
    async def test_tls_url_connects_with_a_context_that_verifies_the_server(
        self, connect_calls: list[ConnectCall], mode: str
    ) -> None:
        await connect_read_only(PROD_DATABASE.replace("ssl=require", f"ssl={mode}"))

        (call,) = connect_calls
        assert call.dsn == f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/neondb"
        context = call.kwargs.get("ssl")
        # 문자열 "require"나 주소의 sslmode=require로는 asyncpg가 인증서를 확인하지 않는다.
        assert isinstance(context, ssl.SSLContext), (
            f"인증서를 확인하는 SSLContext가 아니다: {context!r}"
        )
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True
        assert await call.read_only() == "on"

    @pytest.mark.parametrize(
        "database_url",
        [
            PROD_DATABASE,
            PROD_DATABASE.replace("ssl=require", "ssl=verify-ca"),
            PROD_DATABASE.replace("ssl=require", "ssl=verify-full"),
            PROD_DATABASE + "&application_name=login-check",
            PROD_DATABASE.replace(DB_PASSWORD, "pw-head%40pw-mid%2Fpw-tail"),
        ],
        ids=["require", "verify-ca", "verify-full", "다른 인자", "인코딩한 비밀번호"],
    )
    async def test_every_url_the_prod_settings_accept_connects_with_a_context_that_verifies(
        self, connect_calls: list[ConnectCall], database_url: str
    ) -> None:
        # 판정(_prod_database_label)과 접속(asyncpg_target)은 질의 문자열의 ssl을 따로 읽는다.
        # 판정이 받은 주소를 접속이 다르게 읽으면, 확인하지 않는 TLS나 평문으로 비밀번호를 보낸다
        # (4차 리뷰 TST-2). 그래서 판정을 거친 주소를 그대로 접속에 넘겨 둘을 묶는다.
        settings = resolve_prod_settings(
            dotenv_with(DATABASE_URL=database_url), backend_url=PROD_BACKEND
        )

        await connect_read_only(settings.database_url)

        (call,) = connect_calls
        assert "ssl" not in parse_qs(urlsplit(call.dsn).query)
        context = call.kwargs.get("ssl")
        assert isinstance(context, ssl.SSLContext), (
            f"인증서를 확인하는 SSLContext가 아니다: {context!r}"
        )
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True

    async def test_other_parameters_are_kept(self, connect_calls: list[ConnectCall]) -> None:
        await connect_read_only(PROD_DATABASE + "&application_name=login-check")

        (call,) = connect_calls
        parts = urlsplit(call.dsn)
        assert (parts.scheme, parts.netloc, parts.path) == (
            "postgresql",
            f"{DB_USER}:{DB_PASSWORD}@{DB_HOST}",
            "/neondb",
        )
        assert parse_qs(parts.query) == {"application_name": ["login-check"]}
        assert isinstance(call.kwargs.get("ssl"), ssl.SSLContext)
        assert await call.read_only() == "on"

    async def test_prod_settings_connect_with_tls(self, connect_calls: list[ConnectCall]) -> None:
        settings = resolve_prod_settings(PROD_DOTENV, backend_url=PROD_BACKEND)

        await connect_read_only(settings.database_url)

        (call,) = connect_calls
        assert urlsplit(call.dsn).query == ""
        context = call.kwargs.get("ssl")
        assert isinstance(context, ssl.SSLContext)
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True
        assert await call.read_only() == "on"

    @pytest.mark.parametrize(
        "url", [PROD_DATABASE, resolve_settings({}, {}).database_url], ids=["운영", "로컬"]
    )
    async def test_connection_stays_read_only_behind_neon_proxy(
        self, connect_calls: list[ConnectCall], url: str
    ) -> None:
        # Neon의 프록시는 server_settings의 default_transaction_read_only를 서버에 넘기지 않는다.
        # 그것만으로 읽기 전용을 걸면 운영에서는 쓰기가 되는 연결이 나온다. 그 server_settings만
        # 넘기는 구현이면 이 테스트가 빨개진다.
        await connect_read_only(url)

        (call,) = connect_calls
        assert await call.read_only() == "on"
        # 읽기 전용은 접속한 뒤의 SET으로 건다(ADR-036). 지금의 Neon 프록시는 시작 파라미터의
        # options(-c 이름=값)를 넘기므로, options로만 걸어도 위의 단언은 통과한다. 그러나 TC-2.4.1은
        # 시작 파라미터로만 걸면 실패해야 한다고 정했다(3차 리뷰 TST-1).
        assert call.kwargs.get("server_settings") is None
        assert [
            query
            for query in call.conn.executed
            if SET_PATTERN.fullmatch(query) or SET_READ_ONLY_PATTERN.fullmatch(query)
        ], call.conn.executed

    async def test_password_with_unencoded_slash_is_a_database_error_without_its_text(self) -> None:
        # asyncpg는 비밀번호의 `/` 앞을 포트로 읽어 ValueError를 낸다. 그 메시지에는 비밀번호의
        # 조각이 들어 있고, 점검 스크립트가 받는 예외 밖이라 traceback으로 찍힌다(1차 리뷰 SEC-4).
        # asyncpg는 주소를 읽다가 실패하므로 어디에도 접속하지 않는다.
        url = PROD_DATABASE.replace(DB_PASSWORD, "pw-head/pw-tail")

        with pytest.raises(login_check.DATABASE_ERRORS) as caught:
            await connect_read_only(url)

        error = caught.value
        for part in ("pw-head", "pw-tail"):
            assert part not in str(error)
            assert part not in repr(error)
        # 원래의 예외를 이어 붙이지 않으므로 traceback에도 그 메시지가 나오지 않는다.
        assert error.__cause__ is None
        assert error.__suppress_context__

    @pytest.mark.parametrize(
        "error",
        [
            ssl.SSLCertVerificationError(
                1, "certificate verify failed: unable to get local issuer certificate"
            ),
            asyncpg.exceptions.ClientConfigurationError(
                "`sslmode` parameter must be one of: disable, allow, prefer, require"
            ),
            asyncpg.InvalidPasswordError(f'password authentication failed for user "{DB_USER}"'),
        ],
        ids=["인증서 확인 실패", "asyncpg의 설정 오류", "비밀번호가 틀림"],
    )
    async def test_tls_and_client_errors_keep_their_own_name(
        self, monkeypatch: pytest.MonkeyPatch, error: Exception
    ) -> None:
        # 앞의 두 예외는 ValueError이기도 하다. 주소를 읽지 못한 것(DatabaseUrlError)으로 바꾸면
        # 사람이 보는 예외의 이름이 바뀌어, 인증서나 TLS 설정 대신 주소를 고치라는 안내를 받는다
        # (2차 리뷰 COR-1). 비밀번호가 틀린 것은 ValueError가 아니다. 주소의 오류만 바꿔야 하는데
        # 넓게 잡으면 이것도 "주소를 읽지 못했다"가 된다(3차 리뷰 TST-4).
        async def failing_connect(dsn: str, **kwargs: object) -> object:
            raise error

        monkeypatch.setattr(asyncpg, "connect", failing_connect)

        with pytest.raises(login_check.DATABASE_ERRORS) as caught:
            await connect_read_only(PROD_DATABASE)

        assert caught.value is error
        assert type(caught.value).__name__ == type(error).__name__

    async def test_local_address_is_passed_as_before(
        self, connect_calls: list[ConnectCall]
    ) -> None:
        local = resolve_settings({}, {}).database_url

        await connect_read_only(local)

        (call,) = connect_calls
        assert call.dsn == local
        # compose의 데이터베이스는 TLS를 쓰지 않는다. ssl=None은 asyncpg의 기본값과 같다.
        assert call.kwargs.get("ssl") is None
        assert await call.read_only() == "on"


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
    # 사람이 받은 안내. 화면을 열라는 안내의 주소를 본다.
    messages: list[tuple[str, str]] = field(default_factory=list)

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
        self.messages.append((step, message))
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

    async def test_open_guidance_shows_the_https_address(self, prod_server: ProdServer) -> None:
        await login_check._check_allowed(
            prod_server.exchanges, PROD_SETTINGS, Args(allowed_email=A, denied_email=B), []
        )

        (open_message,) = [message for step, message in prod_server.messages if step == STEP_OPEN]
        assert f"{PROD_FRONTEND}/ 를 연" in open_message


# --- 명령의 인자 -------------------------------------------------------------------------------

TLS_CERT = Path("localhost+1.pem")
TLS_KEY = Path("localhost+1-key.pem")
TLS_ARGV = ["--tls-cert", str(TLS_CERT), "--tls-key", str(TLS_KEY)]


class TestArguments:
    def test_prod_reads_env_prod_at_repo_root_by_default(self) -> None:
        args = parse_args([*ARGV, "--prod", "--backend-url", PROD_BACKEND, *TLS_ARGV])

        assert login_check.PROD_DOTENV_PATH == REPO_ROOT / ".env.prod"
        assert args == Args(
            allowed_email=A,
            denied_email=B,
            prod=ProdArgs(
                env_file=REPO_ROOT / ".env.prod",
                backend_url=PROD_BACKEND,
                tls_cert=TLS_CERT,
                tls_key=TLS_KEY,
            ),
        )

    def test_prod_with_env_file(self, tmp_path: Path) -> None:
        path = tmp_path / "prod.env"

        args = parse_args(
            [*ARGV, "--prod", "--env-file", str(path), "--backend-url", PROD_BACKEND, *TLS_ARGV]
        )

        assert args.prod == ProdArgs(
            env_file=path, backend_url=PROD_BACKEND, tls_cert=TLS_CERT, tls_key=TLS_KEY
        )

    def test_local_mode_has_no_prod_values(self) -> None:
        assert parse_args(ARGV) == Args(allowed_email=A, denied_email=B)

    @pytest.mark.parametrize(
        "extra",
        [
            ["--env-file", ".env.prod"],
            ["--backend-url", PROD_BACKEND],
            ["--env-file", ".env.prod", "--backend-url", PROD_BACKEND],
            # 운영 모드에는 백엔드의 주소가 반드시 필요하다.
            ["--prod", *TLS_ARGV],
            ["--prod", "--env-file", ".env.prod", *TLS_ARGV],
            # 운영 모드에는 대역 서버의 인증서와 개인 키가 반드시 필요하다.
            ["--prod", "--backend-url", PROD_BACKEND],
            ["--prod", "--backend-url", PROD_BACKEND, "--tls-cert", str(TLS_CERT)],
            ["--prod", "--backend-url", PROD_BACKEND, "--tls-key", str(TLS_KEY)],
            # 로컬 모드의 대역 서버는 HTTP로 받으므로 인증서를 받지 않는다.
            TLS_ARGV,
            ["--tls-cert", str(TLS_CERT)],
            ["--tls-key", str(TLS_KEY)],
        ],
    )
    def test_rejects(self, extra: list[str]) -> None:
        with pytest.raises(SystemExit) as excinfo:
            parse_args([*ARGV, *extra])

        assert excinfo.value.code == 2

    @pytest.mark.parametrize(
        "extra",
        [
            ["--prod", "--backend-url", PROD_BACKEND],
            TLS_ARGV,
        ],
    )
    def test_main_exits_2_on_wrong_tls_arguments(
        self, extra: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def no_settings(args: Args) -> CheckSettings:
            raise AssertionError("인자가 틀렸는데 설정을 읽으려 했다")

        monkeypatch.setattr(login_check, "_settings", no_settings)

        with pytest.raises(SystemExit) as excinfo:
            main([*ARGV, *extra])

        assert excinfo.value.code == 2

    def test_help_describes_the_prod_mode(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as excinfo:
            parse_args(["--help"])

        assert excinfo.value.code == 0
        help_text = capsys.readouterr().out
        for option in ("--prod", "--env-file", "--backend-url", "--tls-cert", "--tls-key"):
            assert option in help_text
        assert "ADR-035" in help_text

    def test_service_name_is_that_of_prod_env(self) -> None:
        assert PROD_SERVICE == prod_env.SERVICE


# 운영 모드의 실행 방법에 적혀 있어야 하는 것. 스크립트의 안내(독스트링과 --help)만 보고 운영
# 점검을 준비할 수 있어야 한다.
# 인증서와 개인 키는 README와 MANUAL처럼 레포 밖의 ~/.diegesis-tls에 만든다(2차 리뷰 BEH-2).
TLS_FOLDER_COMMAND = "(cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)"
TLS_ARGS = (
    "--tls-cert ~/.diegesis-tls/localhost+1.pem --tls-key ~/.diegesis-tls/localhost+1-key.pem"
)
PROD_RUN_EXAMPLE = (
    "uv run python scripts/login_check.py --prod",
    "--backend-url https://<서비스 주소>.run.app",
    TLS_ARGS,
    "--allowed-email <운영의 허용 목록에 넣은 계정 A> --denied-email <허용 목록에 없는 계정 B>",
)
PROD_NEEDS = (
    ".env.prod",
    "https://localhost:5173/api/auth/google/callback",
    "mkcert -install",
    "mkdir -p ~/.diegesis-tls",
    TLS_FOLDER_COMMAND,
    "운영의 허용 목록",
)


class TestHowToRunTheProdMode:
    """운영 모드에 필요한 것과 실행 예가 모듈 독스트링과 --help에 있다."""

    @pytest.mark.parametrize("where", ["docstring", "help"])
    def test_lists_what_the_prod_mode_needs_and_an_example(self, where: str) -> None:
        if where == "docstring":
            text = login_check.__doc__ or ""
        else:
            parser = login_check._parser()
            text = f"{parser.description}\n{parser.epilog}"

        for needed in (*PROD_NEEDS, *PROD_RUN_EXAMPLE):
            assert needed in text, needed

    def test_tls_folder_is_that_of_the_readme(self) -> None:
        # 스크립트의 안내와 README의 "운영 로그인 점검하기"가 같은 곳에 인증서를 만들게 한다.
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

        for needed in ("mkdir -p ~/.diegesis-tls", TLS_FOLDER_COMMAND, TLS_ARGS):
            assert needed in readme, needed

    def test_tls_cert_help_makes_the_files_outside_the_repo(self) -> None:
        # README는 명령을 레포 최상위에서 실행하게 한다. 도움말이 `mkcert localhost 127.0.0.1`만
        # 말하면 그대로 따른 사람의 개인 키가 작업 폴더에 생긴다(3차 리뷰 BEH-4).
        parser = login_check._parser()
        (action,) = [a for a in parser._actions if "--tls-cert" in a.option_strings]
        help_text = action.help or ""

        assert TLS_FOLDER_COMMAND in help_text
        assert "~/.diegesis-tls/localhost+1.pem" in help_text

    @pytest.mark.parametrize(
        "tls",
        [[], ["--tls-cert", str(TLS_CERT)], ["--tls-key", str(TLS_KEY)]],
        ids=["둘 다 없음", "개인 키 없음", "인증서 없음"],
    )
    def test_missing_tls_files_error_makes_them_outside_the_repo(
        self, capsys: pytest.CaptureFixture[str], tls: list[str]
    ) -> None:
        with pytest.raises(SystemExit) as excinfo:
            parse_args([*ARGV, "--prod", "--backend-url", PROD_BACKEND, *tls])

        assert excinfo.value.code == 2
        err = capsys.readouterr().err
        for needed in ("mkdir -p ~/.diegesis-tls", TLS_FOLDER_COMMAND, TLS_ARGS):
            assert needed in err, needed

    def test_docstring_keeps_the_rules_in_the_prod_mode(self) -> None:
        text = login_check.__doc__ or ""
        (rules,) = [part for part in text.split("\n## ") if part.startswith("지키는 것")]

        assert "운영 모드" in rules
        assert "인증서" in rules


# --- TC-2.4.4: 운영 모드의 출력 --------------------------------------------------------------


# 로그인을 시작할 때 서버가 만드는 임의의 값. 출력에 나오면 찾을 수 있도록 표지값으로 둔다.
OAUTH_STATE = "oauth-state-marker-7f3a"
OAUTH_NONCE = "oauth-nonce-marker-2c9d"


def google_location(**params: str) -> str:
    """`GET /api/auth/google/login`이 돌려주는 Location. 기본값은 확인을 모두 통과하는 꼴이다."""
    query = {
        "client_id": PROD_DOTENV["GOOGLE_CLIENT_ID"],
        "redirect_uri": PROD_FRONTEND + CALLBACK_PATH,
        "response_type": "code",
        "scope": "openid email profile",
        "state": OAUTH_STATE,
        "nonce": OAUTH_NONCE,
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
    # asyncio.sleep이 받은 초. 가짜는 기다리지 않고 기록만 한다.
    sleeps: list[float] = field(default_factory=list)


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

    real_sleep = asyncio.sleep

    async def recording_sleep(seconds: float) -> None:
        # 운영 모드는 헬스체크를 쉬었다가 다시 묻는다. 테스트는 그 사이를 기다리지 않고, 쉰 시간만
        # 기록해 단언한다(2차 리뷰 TST-2). 이벤트 루프에 차례는 넘긴다.
        fakes.sleeps.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(login_check, "_http_get", fake_http_get)
    monkeypatch.setattr(asyncio, "sleep", recording_sleep)
    monkeypatch.setattr(login_check, "precheck", fake_precheck)
    monkeypatch.setattr(login_check, "port_in_use", fake_port_in_use)
    monkeypatch.setattr(login_check, "run_checks", fake_run_checks)
    monkeypatch.setattr(login_check, "connect_read_only", no_database)
    return fakes


def prod_argv(env_file: Path, certs: Certs) -> list[str]:
    return [
        *ARGV,
        "--prod",
        "--env-file",
        str(env_file),
        "--backend-url",
        PROD_BACKEND,
        "--tls-cert",
        str(certs.cert),
        "--tls-key",
        str(certs.key),
    ]


def assert_no_credentials(*outputs: str) -> None:
    """출력에 데이터베이스의 자격 증명, Google의 비밀값, 로그인을 시작할 때 만든 값이 없다.

    state와 nonce는 `diegesis_oauth_state` 쿠키의 값의 일부다(`app/auth/service.py`). 그래서
    Location을 그대로 출력하면 TC-2.4.4가 막는 쿠키의 값이 터미널에 남는다.
    """
    for output in outputs:
        for secret in (*SECRETS, OAUTH_STATE, OAUTH_NONCE):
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
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(prod_argv(env_prod, certs))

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
                    prod=ProdArgs(
                        env_file=env_prod,
                        backend_url=PROD_BACKEND,
                        tls_cert=certs.cert,
                        tls_key=certs.key,
                    ),
                ),
            )
        ]
        # 대역 서버가 HTTPS로 받을 TLS 설정은 --tls-cert와 --tls-key로 만든다.
        ((settings, _),) = fakes.run_calls
        assert isinstance(settings.tls, ssl.SSLContext)
        assert fakes.http_calls == [(PROD_BACKEND, HEALTH_PATH), (PROD_BACKEND, LOGIN_PATH)]
        assert fakes.precheck_calls == [(PROD_DATABASE, A, B)]
        assert fakes.port_calls == [("localhost", 5173)]

    def test_unencoded_password_is_not_printed_as_the_host(
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # 비밀번호에 인코딩하지 않은 @와 /가 함께 있으면 urlsplit은 그 사이를 호스트로 읽는다. 그
        # 값을 설정 줄의 "데이터베이스="에 찍지 않고 점검을 시작하지 않는다(2차 리뷰 SEC-1).
        url = PROD_DATABASE.replace(DB_PASSWORD, "pw-head@pw-mid/pw-tail")
        values = dotenv_with(DATABASE_URL=url)
        env_prod.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

        code = main(prod_argv(env_prod, certs))

        out, err = capsys.readouterr()
        assert code == 3
        assert "DATABASE_URL" in err
        for part in (DB_USER, "pw-head", "pw-mid", "pw-tail"):
            assert part not in out + err, part
        assert fakes.http_calls == []
        assert fakes.precheck_calls == []
        assert fakes.run_calls == []

    def test_preflight_problems_show_prod_fixes(
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.login = (
            302,
            google_location(client_id="", redirect_uri=PROD_BACKEND + CALLBACK_PATH),
        )
        fakes.precheck_result = [A_NOT_ALLOWED]
        fakes.port_busy = True

        code = main(prod_argv(env_prod, certs))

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
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.health = None

        code = main(prod_argv(env_prod, certs))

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
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.login = (500, None)

        code = main(prod_argv(env_prod, certs))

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
        certs: Certs,
        capsys: pytest.CaptureFixture[str],
        error: Exception,
    ) -> None:
        fakes.precheck_error = error

        code = main(prod_argv(env_prod, certs))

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
            # 서버의 인증서를 확인하지 않는 주소로는 데이터베이스에 접속하지 않는다(3차 리뷰 SEC-1).
            ({"DATABASE_URL": NEON_ORIGINAL_DATABASE}, "DATABASE_URL"),
            ({"FRONTEND_URL": LOCAL_FRONTEND}, "FRONTEND_URL"),
            ({"LOGIN_SESSION_TTL_HOURS": "0"}, "LOGIN_SESSION_TTL_HOURS"),
        ],
    )
    def test_invalid_env_prod_exits_3_before_any_check(
        self,
        fakes: Fakes,
        env_prod: Path,
        certs: Certs,
        capsys: pytest.CaptureFixture[str],
        changes: dict[str, str | None],
        key: str,
    ) -> None:
        values = dotenv_with(**changes)
        env_prod.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

        code = main(prod_argv(env_prod, certs))

        out, err = capsys.readouterr()
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert key in err
        assert_no_credentials(out, err)
        assert fakes.http_calls == []
        assert fakes.precheck_calls == []
        assert fakes.run_calls == []

    def test_invalid_backend_url_exits_3(
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = prod_argv(env_prod, certs)
        argv[argv.index(PROD_BACKEND)] = "http://be.x"

        code = main(argv)

        err = capsys.readouterr().err
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert "--backend-url" in err
        assert fakes.http_calls == []

    def test_missing_env_file_exits_3(
        self, fakes: Fakes, tmp_path: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(prod_argv(tmp_path / "missing.env", certs))

        err = capsys.readouterr().err
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert "missing.env" in err
        assert fakes.http_calls == []
        assert fakes.run_calls == []


class TestTlsFilesOfTheStandIn:
    """`--tls-cert`와 `--tls-key`를 읽지 못하거나 둘이 맞지 않으면 점검을 시작하지 않고 3으로
    끝난다.

    고치는 방법(mkcert)을 보여 주되, 키 파일의 내용은 출력하지 않는다.
    """

    @pytest.mark.parametrize("case", ["key_of_another_cert", "missing_cert", "missing_key"])
    def test_exits_3_with_mkcert_fix(
        self,
        fakes: Fakes,
        env_prod: Path,
        certs: Certs,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        case: str,
    ) -> None:
        argv = prod_argv(env_prod, certs)
        if case == "key_of_another_cert":
            argv[argv.index(str(certs.key))] = str(certs.self_signed_key)
        elif case == "missing_cert":
            argv[argv.index(str(certs.cert))] = str(tmp_path / "missing.pem")
        else:
            argv[argv.index(str(certs.key))] = str(tmp_path / "missing-key.pem")

        code = main(argv)

        out, err = capsys.readouterr()
        assert code == 3
        assert "설정을 읽지 못했다:" in err
        assert "mkcert -install" in err
        assert TLS_FOLDER_COMMAND in err
        assert TLS_ARGS in err
        assert fakes.http_calls == []
        assert fakes.precheck_calls == []
        assert fakes.run_calls == []
        assert_no_credentials(out, err)
        for key in (certs.key, certs.self_signed_key):
            for line in key.read_text(encoding="utf-8").splitlines():
                if not line.startswith("-----"):
                    assert line not in out + err, "키 파일의 내용이 출력에 나왔다"


class TestProdPreflightWaitsForColdStart:
    """1차 리뷰 COR-4. 운영의 Cloud Run은 최소 인스턴스가 0이라, 잠든 뒤의 첫 요청은 인스턴스가 뜰
    때까지 기다린다. 점검 전 확인의 시간 제한이 그보다 짧아도 곧바로 "닿지 못함"으로 끝내지 않는다.
    """

    def test_health_is_asked_again_until_the_backend_wakes_up(
        self,
        fakes: Fakes,
        env_prod: Path,
        certs: Certs,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        health_replies: Iterator[HttpReply] = iter([None, None, (200, None)])
        paths: list[str] = []

        def waking_http_get(backend_url: str, path: str) -> HttpReply:
            paths.append(path)
            return next(health_replies) if path == HEALTH_PATH else fakes.login

        monkeypatch.setattr(login_check, "_http_get", waking_http_get)

        code = main(prod_argv(env_prod, certs))

        _, err = capsys.readouterr()
        assert code == 0, err
        assert paths == [HEALTH_PATH, HEALTH_PATH, HEALTH_PATH, LOGIN_PATH]
        assert len(fakes.run_calls) == 1
        # 닿지 못한 두 번 뒤에 각각 정해진 시간만큼 쉰다. 쉬지 않고 곧바로 다시 물으면 콜드 스타트를
        # 기다리지 못한다.
        assert login_check.PROD_HEALTH_RETRY_SECONDS > 0
        assert fakes.sleeps == [login_check.PROD_HEALTH_RETRY_SECONDS] * 2

    def test_backend_that_never_answers_is_reported_after_a_few_tries(
        self, fakes: Fakes, env_prod: Path, certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fakes.health = None

        code = main(prod_argv(env_prod, certs))

        _, err = capsys.readouterr()
        assert code == 3
        tries = [call for call in fakes.http_calls if call[1] == HEALTH_PATH]
        assert 2 <= len(tries) <= 5, tries
        # 시도와 시도 사이에만 쉬고, 마지막 시도 뒤에는 쉬지 않는다.
        assert fakes.sleeps == [login_check.PROD_HEALTH_RETRY_SECONDS] * (len(tries) - 1)
        assert f"백엔드({PROD_BACKEND})의 GET {HEALTH_PATH}가 200이 아니다(닿지 못함)." in err
        assert fakes.run_calls == []

    async def test_local_mode_asks_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # 로컬 모드의 동작은 Epic 1과 같다(S2.4의 못 박을 것).
        paths: list[str] = []

        def unreachable(backend_url: str, path: str) -> HttpReply:
            paths.append(path)
            return None

        monkeypatch.setattr(login_check, "_http_get", unreachable)
        settings = CheckSettings.local(LOCAL_FRONTEND, 8080, 5432)

        problems = await login_check.preflight(settings, Args(allowed_email=A, denied_email=B))

        assert paths == [HEALTH_PATH]
        assert problems


# --- TC-2.4.3: HTTPS로 받고 HTTPS로 넘기는 대역 서버 ------------------------------------------

LOOPBACK = "127.0.0.1"
LOCATION = "https://example.invalid/after"
SET_COOKIES = [
    f"{SESSION_COOKIE}=c2; HttpOnly; SameSite=Lax; Path=/; Max-Age=60; Secure",
    f"{STATE_COOKIE}=; Max-Age=0; Path=/api/auth/google; Secure",
]
BACKEND_BODY = b"moved"
LOGOUT_BODY = '{"reason": "테스트"}'.encode()
# 이 시간 안에 응답이 오지 않으면 실패로 본다. 대역 서버의 TLS 핸드셰이크의 제한 시간보다 짧아야
# 연결을 받는 루프에서 핸드셰이크를 하는 대역 서버를 거른다.
REPLY_TIMEOUT_SECONDS = 5.0

Headers = list[tuple[str, str]]


@dataclass(frozen=True)
class Received:
    """가짜 백엔드가 받은 요청 하나."""

    method: str
    target: str
    headers: Headers
    body: bytes


@dataclass(frozen=True)
class Reply:
    """대역 서버에서 받은 응답 하나."""

    status: int
    headers: Headers
    body: bytes

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]


class HttpsBackend:
    """TC-1.7.1의 가짜 백엔드를 HTTPS로 띄운 것. 받은 요청을 모두 기록하고, 어떤 요청에도 302,
    Location, Set-Cookie 두 개로 답한다."""

    def __init__(self, cert: Path, key: Path) -> None:
        self.received: list[Received] = []
        self.lock = threading.Lock()
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self) -> None:
                length = self.headers.get("Content-Length")
                body = self.rfile.read(int(length)) if length is not None else b""
                with backend.lock:
                    backend.received.append(
                        Received(self.command, self.path, list(self.headers.items()), body)
                    )
                self.send_response_only(302, "Found")
                self.send_header("Location", LOCATION)
                for cookie in SET_COOKIES:
                    self.send_header("Set-Cookie", cookie)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(BACKEND_BODY)))
                self.end_headers()
                self.wfile.write(BACKEND_BODY)

            do_GET = do_POST = handle_any

            def log_message(self, format: str, *args: object) -> None:
                return

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self.server = ThreadingHTTPServer((LOOPBACK, 0), Handler)
        # 이 가짜는 핸드셰이크를 연결을 받는 루프에서 한다. 이 가짜에는 대역 서버만 차례로 연결한다.
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )

    @property
    def netloc(self) -> str:
        return f"{LOOPBACK}:{self.server.server_port}"

    @property
    def url(self) -> str:
        return f"https://{self.netloc}"

    def requests(self) -> list[Received]:
        with self.lock:
            return list(self.received)

    def __enter__(self) -> HttpsBackend:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


@pytest.fixture
def https_backend(certs: Certs) -> Iterator[HttpsBackend]:
    """임시 CA가 서명한 localhost와 127.0.0.1의 인증서로 띄운 가짜 백엔드."""
    with HttpsBackend(certs.cert, certs.key) as backend:
        yield backend


@contextlib.contextmanager
def tls_stand_in(
    backend_url: str, certs: Certs, *, backend_tls: ssl.SSLContext | None
) -> Iterator[tuple[FrontendStandIn, list[Exchange]]]:
    """운영 모드의 대역 서버. 임시 CA가 서명한 인증서로 HTTPS로 받고, https의 백엔드로 넘긴다.

    backend_tls가 None이면 대역 서버의 기본 컨텍스트로 백엔드의 인증서를 확인한다.
    """
    observed: list[Exchange] = []
    stand_in = FrontendStandIn(
        listen_host=LOOPBACK,
        listen_port=0,
        backend_url=backend_url,
        observe=observed.append,
        tls=login_check.stand_in_tls_context(certs.cert, certs.key),
        backend_https=True,
        backend_tls=backend_tls,
    )
    stand_in.start()
    try:
        yield stand_in, observed
    finally:
        stand_in.stop()


def send_https(
    port: int,
    method: str,
    target: str,
    headers: Headers,
    body: bytes | None = None,
    *,
    context: ssl.SSLContext,
) -> Reply:
    """대역 서버에 HTTPS로 요청 하나를 보낸다. 적은 헤더만 보내며, 리디렉션을 따라가지 않는다.

    context로 대역 서버의 인증서를 확인한다. 대역 서버가 HTTPS로 응답하지 않으면 여기서 실패한다.
    """
    conn = http.client.HTTPSConnection(
        LOOPBACK, port, timeout=REPLY_TIMEOUT_SECONDS, context=context
    )
    try:
        conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
        for name, value in headers:
            conn.putheader(name, value)
        conn.endheaders(body)
        response = conn.getresponse()
        return Reply(response.status, response.getheaders(), response.read())
    finally:
        conn.close()


def callback_headers(port: int) -> Headers:
    return [
        ("Host", f"localhost:{port}"),
        ("Accept", "text/html"),
        ("Cookie", f"{SESSION_COOKIE}=c1; {STATE_COOKIE}=s.n.v"),
    ]


def logout_headers(port: int) -> Headers:
    return [
        ("Host", f"localhost:{port}"),
        ("Origin", PROD_FRONTEND),
        ("Referer", f"{PROD_FRONTEND}/books/1?page=2"),
        ("Cookie", f"{SESSION_COOKIE}=c1"),
        ("Content-Type", "application/json"),
        ("X-Requested-With", "fetch"),
        ("Content-Length", str(len(LOGOUT_BODY))),
    ]


def normalized(headers: Headers) -> list[tuple[str, str]]:
    return sorted((name.lower(), value) for name, value in headers)


def only(headers: Headers, name: str) -> str:
    values = [value for key, value in headers if key.lower() == name.lower()]
    assert len(values) == 1, f"{name} 헤더가 정확히 하나가 아니다: {values}"
    return values[0]


def assert_forwarded(
    received: Received,
    *,
    method: str,
    target: str,
    sent: Headers,
    body: bytes,
    backend: HttpsBackend,
    stand_in_port: int,
) -> None:
    """가짜 백엔드가 받은 요청이, 대역 서버가 받은 요청에서 Host만 바꾼 것인지 확인한다."""
    assert (received.method, received.target, received.body) == (method, target, body)
    assert only(received.headers, "Host") == backend.netloc
    assert only(received.headers, "Host") != f"localhost:{stand_in_port}"
    for name in ("Origin", "Referer", "Cookie"):
        sent_values = [value for key, value in sent if key == name]
        received_values = [value for key, value in received.headers if key.lower() == name.lower()]
        assert received_values == sent_values, name
    expected = [(name, value) for name, value in sent if name != "Host"]
    assert normalized(received.headers) == normalized([*expected, ("Host", backend.netloc)])


def assert_relayed(reply: Reply) -> None:
    """대역 서버의 응답이 가짜 백엔드의 응답을 그대로 담았는지 확인한다."""
    assert reply.status == 302
    assert reply.all("Location") == [LOCATION]
    assert reply.all("Set-Cookie") == SET_COOKIES
    assert reply.body == BACKEND_BODY


class TestHttpsStandIn:
    """TC-2.4.3. 운영 모드의 대역 서버는 HTTPS로 받고, 인증서를 확인하며 HTTPS로 넘긴다."""

    def test_callback_is_forwarded_over_https(
        self, certs: Certs, https_backend: HttpsBackend
    ) -> None:
        target = "/api/auth/google/callback?code=x&state=s"
        with tls_stand_in(https_backend.url, certs, backend_tls=certs.trusting()) as (stand_in, _):
            port = stand_in.port
            sent = callback_headers(port)
            reply = send_https(port, "GET", target, sent, context=certs.trusting())

        (received,) = https_backend.requests()
        assert_forwarded(
            received,
            method="GET",
            target=target,
            sent=sent,
            body=b"",
            backend=https_backend,
            stand_in_port=port,
        )
        assert_relayed(reply)

    def test_logout_is_forwarded_over_https_with_origin_referer_and_body(
        self, certs: Certs, https_backend: HttpsBackend
    ) -> None:
        with tls_stand_in(https_backend.url, certs, backend_tls=certs.trusting()) as (
            stand_in,
            observed,
        ):
            port = stand_in.port
            sent = logout_headers(port)
            reply = send_https(
                port, "POST", LOGOUT_PATH, sent, LOGOUT_BODY, context=certs.trusting()
            )

        (received,) = https_backend.requests()
        assert_forwarded(
            received,
            method="POST",
            target=LOGOUT_PATH,
            sent=sent,
            body=LOGOUT_BODY,
            backend=https_backend,
            stand_in_port=port,
        )
        assert_relayed(reply)
        # 대역 서버의 기록도 로컬 모드와 같다. 백엔드가 보낸 Set-Cookie를 순서대로 모두 담는다.
        (recorded,) = observed
        assert (recorded.method, recorded.target, recorded.status) == ("POST", LOGOUT_PATH, 302)
        assert recorded.set_cookies == tuple(parse_set_cookie(value) for value in SET_COOKIES)

    def test_page_is_served_over_https(self, certs: Certs, https_backend: HttpsBackend) -> None:
        with tls_stand_in(https_backend.url, certs, backend_tls=certs.trusting()) as (stand_in, _):
            reply = send_https(
                stand_in.port, "GET", "/", [("Host", "localhost:5173")], context=certs.trusting()
            )

        assert reply.status == 200
        assert "프론트엔드 대역" in reply.body.decode("utf-8")
        assert https_backend.requests() == []

    @pytest.mark.parametrize("which", ["self_signed", "wrong_name"])
    def test_untrusted_backend_gets_nothing(self, certs: Certs, which: str) -> None:
        # 자체 서명 인증서는 서명을, 다른 이름의 인증서는 호스트 이름을 확인해야 거른다.
        cert, key = {
            "self_signed": (certs.self_signed, certs.self_signed_key),
            "wrong_name": (certs.wrong_name, certs.wrong_name_key),
        }[which]
        with (
            HttpsBackend(cert, key) as backend,
            tls_stand_in(backend.url, certs, backend_tls=certs.trusting()) as (stand_in, observed),
        ):
            sent = logout_headers(stand_in.port)
            reply = send_https(
                stand_in.port, "POST", LOGOUT_PATH, sent, LOGOUT_BODY, context=certs.trusting()
            )

        assert backend.requests() == [], "믿을 수 없는 백엔드로 쿠키를 넘겼다"
        assert reply.status == 502
        assert reply.all("Set-Cookie") == []
        assert "인증서" in reply.body.decode("utf-8")
        (recorded,) = observed
        assert (recorded.method, recorded.target, recorded.status) == ("POST", LOGOUT_PATH, 502)

    def test_default_context_checks_the_backend_certificate(
        self, certs: Certs, https_backend: HttpsBackend
    ) -> None:
        # 기본 컨텍스트는 이 컴퓨터가 믿는 CA로 확인하므로, 테스트의 임시 CA가 서명한 인증서는
        # 거른다.
        with tls_stand_in(https_backend.url, certs, backend_tls=None) as (stand_in, observed):
            reply = send_https(
                stand_in.port, "GET", HEALTH_PATH, [("Host", "localhost")], context=certs.trusting()
            )

        assert https_backend.requests() == []
        assert reply.status == 502
        assert [exchange.status for exchange in observed] == [502]

    def test_idle_connection_does_not_stop_the_stand_in(
        self, certs: Certs, https_backend: HttpsBackend
    ) -> None:
        # 브라우저는 연결을 미리 열어 두고 아무것도 보내지 않기도 한다. 그 연결의 핸드셰이크를
        # 기다리는 동안에도 다른 연결의 요청을 받아야 한다. 연결을 받는 루프에서 핸드셰이크를 하면
        # 핸드셰이크의 제한 시간이 지날 때까지 응답이 오지 않으므로, 그보다 짧게 기다린다.
        assert REPLY_TIMEOUT_SECONDS < login_check.TLS_HANDSHAKE_TIMEOUT_SECONDS
        with (
            tls_stand_in(https_backend.url, certs, backend_tls=certs.trusting()) as (stand_in, _),
            socket.create_connection((LOOPBACK, stand_in.port)),
        ):
            reply = send_https(
                stand_in.port,
                "GET",
                "/api/auth/google/callback?code=x&state=s",
                callback_headers(stand_in.port),
                context=certs.trusting(),
            )

        assert_relayed(reply)
        assert len(https_backend.requests()) == 1

    def test_failed_handshake_closes_only_that_connection(
        self, certs: Certs, https_backend: HttpsBackend
    ) -> None:
        with tls_stand_in(https_backend.url, certs, backend_tls=certs.trusting()) as (
            stand_in,
            observed,
        ):
            # HTTPS로 받는 대역 서버에 HTTP로 보낸 요청은 핸드셰이크에서 실패한다.
            with socket.create_connection((LOOPBACK, stand_in.port)) as plain:
                plain.settimeout(REPLY_TIMEOUT_SECONDS)
                plain.sendall(b"GET /api/health HTTP/1.1\r\nHost: localhost\r\n\r\n")
                try:
                    answer = plain.recv(1024)
                except ConnectionResetError:
                    answer = b""
            reply = send_https(
                stand_in.port,
                "GET",
                "/api/auth/google/callback?code=x&state=s",
                callback_headers(stand_in.port),
                context=certs.trusting(),
            )

        assert not answer.startswith(b"HTTP/"), "HTTPS로 받는 대역 서버가 HTTP로 응답했다"
        assert_relayed(reply)
        # 핸드셰이크에서 실패한 연결은 백엔드로 넘기지도 기록하지도 않는다.
        assert [r.target for r in https_backend.requests()] == [
            "/api/auth/google/callback?code=x&state=s"
        ]
        assert [exchange.target for exchange in observed] == [CALLBACK_PATH]


class TestBackendAddress:
    """대역 서버를 만드는 쪽이 백엔드의 스킴을 정한다. 로컬 모드는 http만, 운영 모드는 https만이다.

    넘기는 요청의 Host는 백엔드의 `호스트[:포트]`이며, 기본 포트이면 포트를 붙이지 않는다.
    """

    @pytest.mark.parametrize(
        ("url", "port", "host"),
        [
            ("https://be.example.run.app", 443, "be.example.run.app"),
            ("https://be.example.run.app/", 443, "be.example.run.app"),
            ("https://be.example.run.app:443", 443, "be.example.run.app"),
            ("https://be.example.run.app:8443", 8443, "be.example.run.app:8443"),
        ],
    )
    def test_https_backend(self, url: str, port: int, host: str) -> None:
        backend = login_check._Backend.parse(url, https=True)

        assert (backend.host, backend.port, backend.host_header) == (
            "be.example.run.app",
            port,
            host,
        )

    @pytest.mark.parametrize(
        "url",
        [
            "http://be.example.run.app",
            "https://be.example.run.app/api",
            "https://be.example.run.app?x=1",
            "https://user@be.example.run.app",
            "https://",
        ],
    )
    def test_prod_mode_takes_https_origin_only(self, url: str) -> None:
        with pytest.raises(ValueError):
            FrontendStandIn(
                listen_host=LOOPBACK, listen_port=0, backend_url=url, backend_https=True
            )

    def test_local_mode_keeps_the_port_in_host(self) -> None:
        backend = login_check._Backend.parse("http://localhost:8080")

        assert backend.host_header == "localhost:8080"

    def test_backend_context_is_for_https_backend_only(self, certs: Certs) -> None:
        with pytest.raises(ValueError):
            FrontendStandIn(
                listen_host=LOOPBACK,
                listen_port=0,
                backend_url="http://localhost:8080",
                backend_tls=certs.trusting(),
            )


class TestPreflightOverHttps:
    """TC-2.4.3. 점검 전 확인(`_http_get`)은 https의 주소에 인증서를 확인하며 HTTPS로 보낸다."""

    def test_reaches_https_backend(self, certs: Certs, https_backend: HttpsBackend) -> None:
        reply = login_check._http_get(https_backend.url, HEALTH_PATH, context=certs.trusting())

        assert reply == (302, LOCATION)
        (received,) = https_backend.requests()
        assert (received.method, received.target) == ("GET", HEALTH_PATH)

    @pytest.mark.parametrize("which", ["self_signed", "wrong_name"])
    def test_untrusted_backend_is_unreachable(self, certs: Certs, which: str) -> None:
        cert, key = {
            "self_signed": (certs.self_signed, certs.self_signed_key),
            "wrong_name": (certs.wrong_name, certs.wrong_name_key),
        }[which]
        with HttpsBackend(cert, key) as backend:
            reply = login_check._http_get(backend.url, HEALTH_PATH, context=certs.trusting())

        assert reply is None
        assert backend.requests() == []

    def test_default_context_checks_the_certificate(self, https_backend: HttpsBackend) -> None:
        assert login_check._http_get(https_backend.url, HEALTH_PATH) is None
        assert https_backend.requests() == []


class TestRunChecksServesHttpsInProd:
    """운영 모드의 run_checks는 대역 서버에 TLS 설정을 넘기고 https의 백엔드로 넘기게 한다."""

    @pytest.fixture
    def made(self, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
        made: list[dict[str, object]] = []

        class RecordingStandIn:
            def __init__(self, **kwargs: object) -> None:
                made.append(kwargs)

            def start(self) -> None:
                return

            def stop(self) -> None:
                return

            def tick(self) -> int:
                return 0

        async def checked(*args: object, **kwargs: object) -> None:
            return

        monkeypatch.setattr(login_check, "FrontendStandIn", RecordingStandIn)
        monkeypatch.setattr(login_check, "_check_allowed", checked)
        monkeypatch.setattr(login_check, "_check_denied", checked)
        return made

    async def test_stand_in_gets_tls_and_https_backend(
        self, made: list[dict[str, object]], certs: Certs, capsys: pytest.CaptureFixture[str]
    ) -> None:
        tls = login_check.stand_in_tls_context(certs.cert, certs.key)

        found = await run_checks(
            replace(PROD_SETTINGS, tls=tls), Args(allowed_email=A, denied_email=B)
        )

        assert found == []
        (kwargs,) = made
        assert callable(kwargs.pop("observe"))
        # 백엔드의 컨텍스트는 넘기지 않는다. 대역 서버의 기본 컨텍스트가 인증서를 확인한다.
        assert kwargs == {
            "listen_host": "localhost",
            "listen_port": 5173,
            "backend_url": PROD_BACKEND,
            "tls": tls,
            "backend_https": True,
        }
        assert f"대역 서버가 {PROD_FRONTEND}에서 받고 있다." in capsys.readouterr().out

    async def test_prod_settings_without_tls_are_refused(
        self, made: list[dict[str, object]]
    ) -> None:
        with pytest.raises(ValueError, match="--tls-cert"):
            await run_checks(PROD_SETTINGS, Args(allowed_email=A, denied_email=B))

        assert made == []
