"""설정 클래스의 테스트.

TC-0.1.1 ~ TC-0.1.4, TC-1.2.9, TC-2.1.1, TC-2.1.2, TC-3.2.10, TC-3.5.12, TC-5.2.1,
TC-5.4.21의 설정 부분, TC-6.3.1의 설정 부분, TC-6.6.1의 설정 부분, 그리고 로그인 설정값.

설정 클래스는 작업 경로의 `.env.local`을 읽는다. 테스트는 작업 경로를 임시 폴더로 옮겨서
그 안의 `.env.local`만 보이게 하고, 관련 환경변수를 지운 상태에서 확인한다.
개발자의 실제 `.env.local`이 있든 없든 결과가 같아야 한다.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from tests.support.frontend_urls import ACCEPTED_FRONTEND_URLS, REJECTED_FRONTEND_URLS
from tests.support.imports import imported_modules
from tests.support.settings import (
    SETTING_ENV_NAMES,
    TEST_FRONTEND_URL,
    TEST_GOOGLE_CLIENT_ID,
    TEST_GOOGLE_CLIENT_SECRET,
    TEST_SPOTIFY_CLIENT_ID,
    UNREACHABLE_DATABASE_URL,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "app" / "core" / "config.py"

# 값을 가르는 로직의 구문. 갈래, 비교, 부정, 예외를 던지거나 잡는 것, 반복이다.
JUDGING_NODES = (
    ast.If,
    ast.IfExp,
    ast.Match,
    ast.Compare,
    ast.BoolOp,
    ast.UnaryOp,
    ast.Raise,
    ast.Try,
    ast.Assert,
    ast.For,
    ast.While,
)

# 설정 클래스가 들고 있는 값의 이름. 클래스에 없는 값이 속성으로 남지 않았는지 볼 때 쓴다.
SETTING_FIELDS = {
    "port",
    "log_level",
    "database_url",
    "frontend_url",
    "google_client_id",
    "google_client_secret",
    "login_session_ttl_hours",
    "login_cookie_name",
    "bundle_max_size_mb",
    "bundle_max_uncompressed_size_mb",
    "book_bundle_schema_version_no",
    "music_bundle_schema_version_no",
    "r2_account_id",
    "r2_bucket",
    "r2_access_key_id",
    "r2_secret_access_key",
    "audio_url_ttl_seconds",
    "recommendation_top_k",
    "default_embedding_model",
    "spotify_client_id",
    "spotify_client_secret",
    "spotify_token_encryption_key",
}

# DATABASE_URL 말고 기본값이 없는 값. `.env.local`에 이 줄들을 함께 적으면 DATABASE_URL 하나만
# 빠진다.
OTHER_REQUIRED_DOTENV = (
    f"FRONTEND_URL={TEST_FRONTEND_URL}\n"
    f"GOOGLE_CLIENT_ID={TEST_GOOGLE_CLIENT_ID}\n"
    f"GOOGLE_CLIENT_SECRET={TEST_GOOGLE_CLIENT_SECRET}\n"
)


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """작업 경로를 빈 임시 폴더로 옮기고, 설정값의 환경변수와 get_settings()의 캐시를 비운다."""
    monkeypatch.chdir(tmp_path)
    for name in SETTING_ENV_NAMES:
        # pydantic-settings는 이름의 대소문자를 가리지 않고 읽는다.
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def write_dotenv(folder: Path, content: str) -> None:
    """설정 클래스가 읽는 로컬의 환경변수 파일(`.env.local`)을 쓴다."""
    (folder / ".env.local").write_text(content, encoding="utf-8")


def set_required_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """기본값이 없는 값을 모두 환경변수에 넣는다. 다른 값을 확인하는 테스트의 준비다."""
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/x")
    monkeypatch.setenv("FRONTEND_URL", TEST_FRONTEND_URL)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", TEST_GOOGLE_CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", TEST_GOOGLE_CLIENT_SECRET)


def error_locations(error: ValidationError) -> list[tuple[int | str, ...]]:
    return [e["loc"] for e in error.errors()]


# --- TC-0.1.1 ---------------------------------------------------------------


def test_database_url_missing_everywhere_fails_validation() -> None:
    """DATABASE_URL이 환경변수에도 .env.local에도 없으면 설정을 읽는 순간 검증 오류가 난다."""
    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    missing = [e for e in excinfo.value.errors() if e["loc"] == ("database_url",)]
    assert len(missing) == 1
    assert missing[0]["type"] == "missing"


def test_database_url_missing_with_other_values_in_dotenv_still_fails(
    isolated_env: Path,
) -> None:
    """.env.local에 다른 값만 있고 DATABASE_URL이 없어도 검증 오류가 난다."""
    write_dotenv(isolated_env, "PORT=9000\nLOG_LEVEL=DEBUG\n" + OTHER_REQUIRED_DOTENV)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("database_url",)]


def test_empty_database_url_fails_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """DATABASE_URL이 빈 값이면 설정을 읽는 순간 검증 오류가 난다(CONFIGURATION.md 1절, 3.2절).

    빈 값을 받으면 서버가 뜨고 헬스체크도 200이지만, 데이터베이스를 쓰는 요청은 모두 500이 된다.
    값이 잘못됐으면 시작하는 순간 알아야 한다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "")

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("database_url",)]


# --- TC-0.1.2 ---------------------------------------------------------------


def test_dotenv_with_values_not_in_class_is_read(isolated_env: Path) -> None:
    """.env.local에 설정 클래스에 없는 값이 있어도 거부하지 않고 무시한다."""
    write_dotenv(
        isolated_env,
        "APP_ENV=local\n"
        "FRONTEND_URL=http://localhost:5173\n"
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        "GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com\n"
        "GOOGLE_CLIENT_SECRET=dotenv-secret\n"
        "BOOTSTRAP_ADMIN_EMAILS=admin@example.com\n"
        "STORAGE_BACKEND=local\n",
    )

    settings = get_settings()

    assert settings.database_url == "postgresql+asyncpg://from:dotenv@localhost:5432/diegesis"
    # 클래스에 없는 값은 속성으로도 남지 않는다. APP_ENV와 BOOTSTRAP_ADMIN_EMAILS는
    # ADR-027과 ADR-024가 없앤 값이므로 클래스에 다시 생기면 안 된다.
    assert set(settings.model_dump()) == SETTING_FIELDS


def test_copy_of_env_example_is_read(isolated_env: Path) -> None:
    """`cp .env.example .env.local`을 한 직후의 상태로도 설정을 읽을 수 있다."""
    example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    write_dotenv(isolated_env, example)

    settings = get_settings()

    assert settings.database_url == (
        "postgresql+asyncpg://diegesis:diegesis@localhost:5432/diegesis"
    )
    assert set(settings.model_dump()) == SETTING_FIELDS
    # 견본의 Google 값은 비어 있다. 빈 값으로도 서버는 뜨고, Google 로그인만 실패한다.
    assert settings.google_client_id == ""
    assert settings.google_client_secret.get_secret_value() == ""
    # 견본의 R2 값도 비어 있다. 빈 값으로도 서버는 뜨고, 음원을 쓰는 기능만 실패한다(ADR-064).
    assert settings.r2_account_id == ""
    assert settings.r2_bucket == ""
    assert settings.r2_access_key_id == ""
    assert settings.r2_secret_access_key.get_secret_value() == ""
    assert settings.audio_url_ttl_seconds == 3600
    assert settings.music_bundle_schema_version_no == 1
    # 견본의 선곡 값은 설정 클래스의 기본값과 같다(docs/CONFIGURATION.md 3.4절).
    assert settings.recommendation_top_k == 10
    assert settings.default_embedding_model == "muq-mulan"
    # 견본의 Spotify 값도 비어 있다. 빈 값으로도 서버는 뜨고, Spotify 연결만 실패한다(ADR-073).
    assert settings.spotify_client_id == ""
    assert settings.spotify_client_secret.get_secret_value() == ""
    assert settings.spotify_token_encryption_key.get_secret_value() == ""


# --- TC-0.1.3 ---------------------------------------------------------------


def test_environment_variable_wins_over_dotenv(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """같은 이름의 값이 환경변수와 .env.local에 모두 있으면 환경변수의 값을 쓴다."""
    write_dotenv(
        isolated_env,
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        "PORT=9000\n"
        "LOG_LEVEL=DEBUG\n" + OTHER_REQUIRED_DOTENV,
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://from:env@db:5432/diegesis")
    monkeypatch.setenv("PORT", "9100")
    monkeypatch.setenv("LOG_LEVEL", "ERROR")

    settings = get_settings()

    assert settings.database_url == "postgresql+asyncpg://from:env@db:5432/diegesis"
    assert settings.port == 9100
    assert settings.log_level == "ERROR"


def test_dotenv_value_is_used_when_environment_variable_is_absent(isolated_env: Path) -> None:
    """환경변수가 없으면 .env.local의 값을 쓴다."""
    write_dotenv(
        isolated_env,
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        "PORT=9000\n"
        "LOG_LEVEL=WARNING\n" + OTHER_REQUIRED_DOTENV,
    )

    settings = get_settings()

    assert settings.database_url == "postgresql+asyncpg://from:dotenv@localhost:5432/diegesis"
    assert settings.port == 9000
    assert settings.log_level == "WARNING"


# --- TC-2.1.1, TC-2.1.2: 읽는 환경변수 파일 (ADR-034) ---------------------------


def test_settings_are_read_from_env_local(isolated_env: Path) -> None:
    """TC-2.1.1: 작업 폴더에 `.env.local`만 있으면 설정은 그 파일의 값을 가진다."""
    write_dotenv(
        isolated_env,
        "PORT=9300\n"
        "DATABASE_URL=postgresql+asyncpg://from:env-local@localhost:5432/diegesis\n"
        "FRONTEND_URL=http://localhost:5174\n"
        "GOOGLE_CLIENT_ID=env-local-client-id\n"
        "GOOGLE_CLIENT_SECRET=env-local-secret\n",
    )
    assert sorted(path.name for path in isolated_env.iterdir()) == [".env.local"]

    settings = get_settings()

    assert settings.port == 9300
    assert settings.database_url == "postgresql+asyncpg://from:env-local@localhost:5432/diegesis"
    assert settings.frontend_url == "http://localhost:5174"
    assert settings.google_client_id == "env-local-client-id"
    assert settings.google_client_secret.get_secret_value() == "env-local-secret"


def test_dotenv_and_env_prod_are_not_read(isolated_env: Path) -> None:
    """TC-2.1.2: `.env`와 `.env.prod`는 읽지 않는다. `.env.local`이 없으면 필수 값이 모두 빠진다.

    `.env.prod`에는 운영의 값이 들어 있다. 개발자의 컴퓨터에서 로컬로 띄운 서버나 테스트가 그 값으로
    운영의 데이터베이스에 붙으면 안 된다(ADR-034). `.env`는 바꾸기 전의 로컬 파일 이름이다.
    두 파일의 PORT를 서로 다르게 적어, 어느 파일이 읽히더라도 결과가 달라지게 한다.
    """
    (isolated_env / ".env").write_text(
        "PORT=9401\n"
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        + OTHER_REQUIRED_DOTENV,
        encoding="utf-8",
    )
    (isolated_env / ".env.prod").write_text(
        "PORT=9402\n"
        "DATABASE_URL=postgresql+asyncpg://from:env-prod@ep-x.neon.tech/neondb?ssl=require\n"
        "FRONTEND_URL=https://localhost:5173\n"
        "GOOGLE_CLIENT_ID=prod-client-id\n"
        "GOOGLE_CLIENT_SECRET=prod-secret\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert sorted((e["loc"], e["type"]) for e in excinfo.value.errors()) == [
        (("database_url",), "missing"),
        (("frontend_url",), "missing"),
        (("google_client_id",), "missing"),
        (("google_client_secret",), "missing"),
    ]
    # 오류에는 설정 클래스가 받은 입력이 함께 찍힌다. 두 파일의 값이 하나도 입력에 없어야 한다.
    message = str(excinfo.value)
    for value in ("9401", "9402", "from:dotenv", "from:env-prod", "prod-client-id"):
        assert value not in message


# --- TC-0.1.4 ---------------------------------------------------------------


def test_port_and_log_level_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """PORT와 LOG_LEVEL을 주지 않으면 8080과 INFO다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert settings.port == 8080
    assert settings.log_level == "INFO"


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR"])
def test_allowed_log_levels_are_accepted(monkeypatch: pytest.MonkeyPatch, level: str) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("LOG_LEVEL", level)

    assert get_settings().log_level == level


@pytest.mark.parametrize("level", ["VERBOSE", "TRACE", "CRITICAL", ""])
def test_unknown_log_level_fails_validation(monkeypatch: pytest.MonkeyPatch, level: str) -> None:
    """LOG_LEVEL에 정해지지 않은 값을 주면 검증 오류가 난다."""
    set_required_env(monkeypatch)
    monkeypatch.setenv("LOG_LEVEL", level)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("log_level",)]


def test_port_is_read_as_integer(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("PORT", "9000")

    assert get_settings().port == 9000


def test_non_integer_port_fails_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("PORT", "eighty")

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("port",)]


# --- get_settings() ---------------------------------------------------------


def test_get_settings_reuses_one_instance(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_settings()는 한 번 만든 인스턴스를 재사용한다."""
    set_required_env(monkeypatch)

    first = get_settings()
    second = get_settings()

    assert isinstance(first, Settings)
    assert first is second


# --- 로그인 설정값의 필수 여부 (docs/CONFIGURATION.md 3.1절, 3.3절) -------------


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("FRONTEND_URL", "frontend_url"),
        ("GOOGLE_CLIENT_ID", "google_client_id"),
        ("GOOGLE_CLIENT_SECRET", "google_client_secret"),
    ],
)
def test_login_value_without_default_is_required(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str
) -> None:
    """기본값이 없는 로그인 설정값이 빠지면, 그 값 하나만 빠졌다는 검증 오류가 난다."""
    set_required_env(monkeypatch)
    monkeypatch.delenv(name)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert [(e["loc"], e["type"]) for e in excinfo.value.errors()] == [((field,), "missing")]


def test_google_values_accept_empty_strings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Google의 두 값은 빈 문자열을 받아들인다.

    CI의 compose 스모크는 Google의 값 없이 서버와 마이그레이션을 띄운다. 빈 값으로 뜬 서버는
    Google 로그인만 실패한다(E1 S1.7).
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "")

    settings = get_settings()

    assert settings.google_client_id == ""
    assert settings.google_client_secret.get_secret_value() == ""


def test_google_values_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)

    settings = get_settings()

    assert settings.google_client_id == TEST_GOOGLE_CLIENT_ID
    assert settings.google_client_secret.get_secret_value() == TEST_GOOGLE_CLIENT_SECRET


def test_google_client_secret_is_hidden_when_settings_are_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """설정 객체가 로그나 예외 메시지에 찍혀도 클라이언트 비밀값은 드러나지 않는다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert TEST_GOOGLE_CLIENT_SECRET not in repr(settings)
    assert TEST_GOOGLE_CLIENT_SECRET not in str(settings)
    assert TEST_GOOGLE_CLIENT_SECRET not in str(settings.model_dump())


def test_login_session_values_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """LOGIN_SESSION_TTL_HOURS와 LOGIN_COOKIE_NAME을 주지 않으면 336과 diegesis_session이다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert settings.login_session_ttl_hours == 336
    assert settings.login_cookie_name == "diegesis_session"


def test_login_session_values_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("LOGIN_SESSION_TTL_HOURS", "720")
    monkeypatch.setenv("LOGIN_COOKIE_NAME", "other_session")

    settings = get_settings()

    assert settings.login_session_ttl_hours == 720
    assert settings.login_cookie_name == "other_session"


@pytest.mark.parametrize("hours", ["0", "-1", "twelve"])
def test_login_session_ttl_hours_must_be_positive_integer(
    monkeypatch: pytest.MonkeyPatch, hours: str
) -> None:
    """로그인 상태의 수명이 0 이하이면 로그인하자마자 만료되므로 서버가 뜨지 않아야 한다."""
    set_required_env(monkeypatch)
    monkeypatch.setenv("LOGIN_SESSION_TTL_HOURS", hours)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("login_session_ttl_hours",)]


# --- TC-1.2.9: FRONTEND_URL의 조건 (docs/CONFIGURATION.md 3.1절, ADR-027) ----
#
# 판정 자체는 app/core/frontend_url.py가 하고 tests/core/test_frontend_url.py가 본다. 여기서는 같은
# 값들(tests/support/frontend_urls.py)로 설정 클래스가 그 판정을 거치는지를 본다.


@pytest.mark.parametrize("url", ACCEPTED_FRONTEND_URLS)
def test_frontend_url_is_accepted(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("FRONTEND_URL", url)

    assert get_settings().frontend_url == url


@pytest.mark.parametrize("url", REJECTED_FRONTEND_URLS)
def test_frontend_url_is_rejected(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    """조건에 맞지 않는 FRONTEND_URL로는 설정을 만들 때 검증 오류가 나서 서버가 뜨지 않는다."""
    set_required_env(monkeypatch)
    monkeypatch.setenv("FRONTEND_URL", url)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("frontend_url",)]


# --- cookie_secure (ADR-027의 "Secure와 FRONTEND_URL") -----------------------


@pytest.mark.parametrize(
    ("url", "secure"),
    [
        ("https://diegesis.example", True),
        ("https://localhost:5173", True),
        ("http://localhost:5173", False),
        ("http://127.0.0.1:5173", False),
    ],
)
def test_cookie_secure_follows_frontend_url_scheme(
    monkeypatch: pytest.MonkeyPatch, url: str, secure: bool
) -> None:
    """쿠키에 Secure를 붙일지는 FRONTEND_URL의 스킴 하나로만 정한다."""
    set_required_env(monkeypatch)
    monkeypatch.setenv("FRONTEND_URL", url)

    assert get_settings().cookie_secure is secure


def test_cookie_secure_ignores_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """APP_ENV는 ADR-027이 없앤 값이다. 있어도 Secure를 바꾸지 않는다."""
    set_required_env(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")

    settings = get_settings()

    assert settings.frontend_url == TEST_FRONTEND_URL
    assert settings.cookie_secure is False


# --- TC-3.2.10, TC-3.5.12, TC-5.4.21: 묶음 적재의 설정값 (docs/CONFIGURATION.md 3.6절, ADR-049) ---
#
# TC-5.4.21의 설정 부분: MUSIC_BUNDLE_SCHEMA_VERSION_NO는 없으면 1이고, 2는 받으며, 0은 검증 오류다.
# 경로가 이 값을 검증에 넘기는지는 적재 경로의 테스트가 본다.

BUNDLE_SETTINGS = [
    ("BUNDLE_MAX_SIZE_MB", "bundle_max_size_mb"),
    ("BUNDLE_MAX_UNCOMPRESSED_SIZE_MB", "bundle_max_uncompressed_size_mb"),
    ("BOOK_BUNDLE_SCHEMA_VERSION_NO", "book_bundle_schema_version_no"),
    ("MUSIC_BUNDLE_SCHEMA_VERSION_NO", "music_bundle_schema_version_no"),
]


def test_bundle_values_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """네 값을 주지 않으면 30, 100, 1, 1이다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert settings.bundle_max_size_mb == 30
    assert settings.bundle_max_uncompressed_size_mb == 100
    assert settings.book_bundle_schema_version_no == 1
    assert settings.music_bundle_schema_version_no == 1


@pytest.mark.parametrize(
    ("name", "field", "value", "expected"),
    [
        ("BUNDLE_MAX_SIZE_MB", "bundle_max_size_mb", "20", 20),
        ("BUNDLE_MAX_UNCOMPRESSED_SIZE_MB", "bundle_max_uncompressed_size_mb", "200", 200),
        ("BOOK_BUNDLE_SCHEMA_VERSION_NO", "book_bundle_schema_version_no", "2", 2),
        ("MUSIC_BUNDLE_SCHEMA_VERSION_NO", "music_bundle_schema_version_no", "2", 2),
        # 1은 받는 가장 작은 값이다. 하한을 1보다 크게 잡은 구현을 걸러 낸다.
        ("BUNDLE_MAX_SIZE_MB", "bundle_max_size_mb", "1", 1),
        ("BUNDLE_MAX_UNCOMPRESSED_SIZE_MB", "bundle_max_uncompressed_size_mb", "1", 1),
        ("BOOK_BUNDLE_SCHEMA_VERSION_NO", "book_bundle_schema_version_no", "1", 1),
        ("MUSIC_BUNDLE_SCHEMA_VERSION_NO", "music_bundle_schema_version_no", "1", 1),
    ],
)
def test_bundle_values_are_read(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str, value: str, expected: int
) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv(name, value)

    assert getattr(get_settings(), field) == expected


@pytest.mark.parametrize("value", ["0", "-1", "thirty"])
@pytest.mark.parametrize(("name", "field"), BUNDLE_SETTINGS)
def test_bundle_values_must_be_positive_integers(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str, value: str
) -> None:
    """0이나 음수는 설정을 만들 때 검증 오류가 나서 서버가 뜨지 않는다.

    크기의 상한이 0이면 어떤 묶음도 받지 못하고, 받는 규격 버전 번호가 0이면 어떤 묶음의 번호와도
    맞지 않는다. 값이 잘못됐으면 묶음을 올리는 순간이 아니라 서버가 시작하는 순간에 알아야 한다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [(field,)]


@pytest.mark.parametrize(
    ("name", "other_field"),
    [
        ("MUSIC_BUNDLE_SCHEMA_VERSION_NO", "book_bundle_schema_version_no"),
        ("BOOK_BUNDLE_SCHEMA_VERSION_NO", "music_bundle_schema_version_no"),
    ],
)
def test_book_and_music_schema_version_nos_are_counted_separately(
    monkeypatch: pytest.MonkeyPatch, name: str, other_field: str
) -> None:
    """책 묶음과 음악 묶음의 받는 규격 버전 번호는 따로 센다(CONFIGURATION.md 3.6절).

    한 값을 바꿔도 다른 값은 기본값 그대로다. 두 이름이 한 필드를 함께 읽는 구현을 걸러 낸다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv(name, "2")

    assert getattr(get_settings(), other_field) == 1


# --- TC-5.2.1: 음원 저장소의 설정값 (docs/CONFIGURATION.md 3.5절, ADR-064) ---------------
#
# R2의 네 값은 없거나 비어 있어도 설정이 만들어진다. 서버는 그 값 없이도 뜨고, 음원을 쓰는 기능만
# 실패한다(ADR-064). 운영에서 값이 빠지는 것은 scripts/prod_env.py가 막는다.

R2_SETTINGS = [
    ("R2_ACCOUNT_ID", "r2_account_id"),
    ("R2_BUCKET", "r2_bucket"),
    ("R2_ACCESS_KEY_ID", "r2_access_key_id"),
    ("R2_SECRET_ACCESS_KEY", "r2_secret_access_key"),
]
# 출력에 비밀값이 남았는지 찾을 때 다른 문자열과 헷갈리지 않도록 고유한 값을 쓴다.
TEST_R2_SECRET_ACCESS_KEY = "test-r2-secret-access-key-7c1e"
TEST_R2_VALUES = {
    "R2_ACCOUNT_ID": "0123456789abcdef0123456789abcdef",
    "R2_BUCKET": "diegesis-music",
    "R2_ACCESS_KEY_ID": "test-r2-access-key-id",
    "R2_SECRET_ACCESS_KEY": TEST_R2_SECRET_ACCESS_KEY,
}


def set_r2_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in TEST_R2_VALUES.items():
        monkeypatch.setenv(name, value)


def r2_values(settings: Settings) -> dict[str, str]:
    """설정의 R2 네 값. 비밀값도 꺼내서 함께 돌려준다."""
    return {
        "R2_ACCOUNT_ID": settings.r2_account_id,
        "R2_BUCKET": settings.r2_bucket,
        "R2_ACCESS_KEY_ID": settings.r2_access_key_id,
        "R2_SECRET_ACCESS_KEY": settings.r2_secret_access_key.get_secret_value(),
    }


def test_r2_values_are_not_required_and_default_to_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2의 네 값이 환경변수에도 `.env.local`에도 없어도 설정이 만들어지고, 네 값은 빈 값이다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert r2_values(settings) == dict.fromkeys(TEST_R2_VALUES, "")


def test_r2_values_accept_empty_strings(monkeypatch: pytest.MonkeyPatch) -> None:
    """`.env.example`을 복사한 것처럼 네 값이 빈 값으로 있어도 설정이 만들어진다."""
    set_required_env(monkeypatch)
    for name, _ in R2_SETTINGS:
        monkeypatch.setenv(name, "")

    settings = get_settings()

    assert r2_values(settings) == dict.fromkeys(TEST_R2_VALUES, "")


@pytest.mark.parametrize(("name", "field"), R2_SETTINGS)
def test_each_r2_value_can_be_missing_alone(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str
) -> None:
    """네 값 가운데 하나만 빠져도 설정이 만들어지고, 빠진 값만 빈 값이다."""
    set_required_env(monkeypatch)
    set_r2_env(monkeypatch)
    monkeypatch.delenv(name)

    settings = get_settings()

    assert r2_values(settings) == {**TEST_R2_VALUES, name: ""}


def test_r2_values_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)
    set_r2_env(monkeypatch)

    assert r2_values(get_settings()) == TEST_R2_VALUES


def test_r2_values_are_read_from_dotenv(isolated_env: Path) -> None:
    """네 값은 `.env.local`에서도 읽는다. 로컬에서는 그 파일에 읽기 전용 토큰을 넣는다."""
    write_dotenv(
        isolated_env,
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        + OTHER_REQUIRED_DOTENV
        + "".join(f"{name}={value}\n" for name, value in TEST_R2_VALUES.items()),
    )

    assert r2_values(get_settings()) == TEST_R2_VALUES


def test_r2_secret_access_key_is_hidden_when_settings_are_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """설정 객체가 로그나 예외 메시지에 찍혀도 R2의 비밀값은 드러나지 않는다."""
    set_required_env(monkeypatch)
    set_r2_env(monkeypatch)

    settings = get_settings()

    assert settings.r2_secret_access_key.get_secret_value() == TEST_R2_SECRET_ACCESS_KEY
    assert TEST_R2_SECRET_ACCESS_KEY not in repr(settings)
    assert TEST_R2_SECRET_ACCESS_KEY not in str(settings)
    assert TEST_R2_SECRET_ACCESS_KEY not in str(settings.model_dump())


def test_audio_url_ttl_seconds_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """AUDIO_URL_TTL_SECONDS를 주지 않으면 3600(1시간)이다."""
    set_required_env(monkeypatch)

    assert get_settings().audio_url_ttl_seconds == 3600


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # 1과 604800(7일)은 받는 가장 작은 값과 가장 큰 값이다.
        ("1", 1),
        ("604800", 604800),
        ("1800", 1800),
    ],
)
def test_audio_url_ttl_seconds_is_read(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: int
) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("AUDIO_URL_TTL_SECONDS", value)

    assert get_settings().audio_url_ttl_seconds == expected


@pytest.mark.parametrize("value", ["0", "-1", "604801", "an-hour"])
def test_audio_url_ttl_seconds_out_of_range_fails_validation(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """범위를 벗어나면 설정을 만들 때 검증 오류가 나서 서버가 뜨지 않는다.

    서명된 주소의 유효 시간은 7일(604800초)을 넘을 수 없다. 0 이하이면 발급한 주소가 곧바로
    만료된다. 값이 잘못됐으면 주소를 발급하는 순간이 아니라 서버가 시작하는 순간에 알아야 한다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("AUDIO_URL_TTL_SECONDS", value)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("audio_url_ttl_seconds",)]


# --- TC-6.3.1: 선곡의 설정값 (docs/CONFIGURATION.md 3.4절, ADR-072) ----------------------
#
# RECOMMENDATION_TOP_K는 1 이상 3640 이하의 정수다. DEFAULT_EMBEDDING_MODEL은 빈 값과
# 공백만 있는 값을 받지 않는다. 어긋나면 서버가 시작하지 않는다. 그 이름의 모델이
# embedding_models에 등록되어 있는지는 시작할 때 확인하지 않는다. 모델은 테이블에 행을 더해
# 늘리며(ARCHITECTURE.md 7절), 등록되지 않은 이름은 위치 알림이 실패로 알린다. 그래서 아래
# 테스트는 데이터베이스 없이 돈다.


def test_selection_values_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """두 값이 환경변수에도 `.env.local`에도 없어도 설정이 만들어지고, 값은 10과 muq-mulan이다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert settings.recommendation_top_k == 10
    assert settings.default_embedding_model == "muq-mulan"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # 1은 받는 가장 작은 값이다. 하한을 1보다 크게 잡은 구현을 걸러 낸다.
        ("1", 1),
        ("25", 25),
        ("1000", 1000),
        # 3640은 받는 가장 큰 값이다(docs/CONFIGURATION.md 3.4절). 상한을 3640보다 작게 잡은 구현을
        # 걸러 낸다.
        ("3640", 3640),
    ],
)
def test_recommendation_top_k_is_read(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: int
) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("RECOMMENDATION_TOP_K", value)

    assert get_settings().recommendation_top_k == expected


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5"])
def test_recommendation_top_k_must_be_positive_integer(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """0, 음수, 정수가 아닌 값은 설정을 만들 때 검증 오류가 나서 서버가 뜨지 않는다.

    k가 0이면 위치 알림이 벡터 검색으로 찾는 후보가 언제나 없다. 값이 잘못됐으면 위치 알림을 받는
    순간이 아니라 서버가 시작하는 순간에 알아야 한다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("RECOMMENDATION_TOP_K", value)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("recommendation_top_k",)]


@pytest.mark.parametrize("value", ["3641", "2147483648"])
def test_recommendation_top_k_above_the_upper_bound_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """3640을 넘는 값은 설정을 만들 때 검증 오류가 나서 서버가 뜨지 않는다.

    위치 알림은 후보의 선곡 기록을 SQL 한 문장으로 저장한다. asyncpg가 한 문장에 받는 인자는
    32,767개까지이고 한 행이 인자 9개를 쓰므로, 한 문장에 넣을 수 있는 행은 3,640개까지다. 그보다
    큰 k로 뜬 서버는 위치 알림이 실패하므로, 그 순간이 아니라 서버가 시작하는 순간에 알아야 한다.
    3641은 상한 바로 위의 값이다. 상한을 두지 않거나 3640보다 크게 잡은 구현은 이 값을 받아
    드러난다(1차 리뷰 COR-1).
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("RECOMMENDATION_TOP_K", value)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("recommendation_top_k",)]


@pytest.mark.parametrize("value", ["", " ", "  \t  "])
def test_default_embedding_model_rejects_blank(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    """빈 값과 공백만 있는 값은 설정을 만들 때 검증 오류가 나서 서버가 뜨지 않는다.

    길이만 보는 검사(`min_length=1`)는 공백만 있는 값을 받으므로 공백 하나와 공백 여럿과 탭도 본다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", value)

    with pytest.raises(ValidationError) as excinfo:
        get_settings()

    assert error_locations(excinfo.value) == [("default_embedding_model",)]


@pytest.mark.parametrize("name", ["test-random", "laion-clap-music", "none-model"])
def test_default_embedding_model_accepts_any_name(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """모델의 이름은 그대로 받는다. 어디에도 등록되지 않은 이름(none-model)도 받는다.

    등록 여부는 시작할 때 확인하지 않는다. 받는 이름의 목록을 정해 두고 견주는 구현을 걸러 낸다.
    DATABASE_URL을 PostgreSQL이 없는 주소로 두므로, 설정을 만들 때 데이터베이스에 접속해 등록 여부를
    확인하는 구현은 연결 오류로 드러난다.
    """
    set_required_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DATABASE_URL)
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", name)

    assert get_settings().default_embedding_model == name


def test_settings_class_does_not_judge_and_only_calls_the_core_functions() -> None:
    """설정 클래스의 함수에는 값을 가르는 로직이 없다(docs/DEVELOPMENT.md 4.2절).

    app/core/config.py는 테스트를 먼저 쓰지 않아도 되는 선언 전용 파일이며, 그 대신 판정하는 로직을
    넣지 않는다. 검증과 속성은 app/core/의 함수를 부르기만 한다. FRONTEND_URL의 판정은
    app/core/frontend_url.py가, DEFAULT_EMBEDDING_MODEL의 판정은
    app/core/default_embedding_model.py가 한다. 검증 함수 안에서 직접 공백을 걷어 내고 견주어 예외를
    던지면 그 구문이 드러난다(Epic 6의 1차 리뷰 ARC-3).
    """
    tree = ast.parse(CONFIG_PATH.read_text(encoding="utf-8"))
    [settings_class] = [
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Settings"
    ]
    functions = [node for node in settings_class.body if isinstance(node, ast.FunctionDef)]
    # 전제: 검증 둘과 속성 하나를 실제로 훑는다.
    assert {"check_frontend_url", "check_default_embedding_model", "cookie_secure"} <= {
        function.name for function in functions
    }

    judging = {
        function.name: sorted(
            {type(node).__name__ for node in ast.walk(function) if isinstance(node, JUDGING_NODES)}
        )
        for function in functions
    }

    assert {name: found for name, found in judging.items() if found} == {}
    assert {
        "app.core.frontend_url.check_frontend_url",
        "app.core.default_embedding_model.check_default_embedding_model",
    } <= imported_modules(CONFIG_PATH)


def test_selection_values_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)
    monkeypatch.setenv("RECOMMENDATION_TOP_K", "3")
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", "laion-clap-music")

    settings = get_settings()

    assert settings.recommendation_top_k == 3
    assert settings.default_embedding_model == "laion-clap-music"


def test_selection_values_are_read_from_dotenv(isolated_env: Path) -> None:
    """두 값은 `.env.local`에서도 읽는다.

    예시 묶음만 적재한 환경에서는 그 파일에 DEFAULT_EMBEDDING_MODEL=test-random을 둔다.
    """
    write_dotenv(
        isolated_env,
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        + OTHER_REQUIRED_DOTENV
        + "RECOMMENDATION_TOP_K=5\n"
        + "DEFAULT_EMBEDDING_MODEL=test-random\n",
    )

    settings = get_settings()

    assert settings.recommendation_top_k == 5
    assert settings.default_embedding_model == "test-random"


# --- TC-6.6.1: Spotify 연결의 설정값 (docs/CONFIGURATION.md 3.7절, ADR-073) ----------------
#
# Spotify의 세 값은 없거나 비어 있어도 설정이 만들어진다. 서버는 그 값 없이도 뜨고, Spotify 연결의
# 경로만 실패한다(ADR-073). 암호화 키의 형식도 설정 클래스는 보지 않는다. 형식이 틀린 키를 가려
# 부를 때마다 실패하는 구현체를 넣는 것은 어댑터를 설정에서 만드는 곳이 한다. 운영에서 값이 빠지거나
# 키의 형식이 틀린 것은 scripts/prod_env.py가 막는다.

SPOTIFY_SETTINGS = [
    ("SPOTIFY_CLIENT_ID", "spotify_client_id"),
    ("SPOTIFY_CLIENT_SECRET", "spotify_client_secret"),
    ("SPOTIFY_TOKEN_ENCRYPTION_KEY", "spotify_token_encryption_key"),
]
# 출력에 비밀값이 남았는지 찾을 때 다른 문자열과 헷갈리지 않도록 고유한 값을 쓴다. 암호화 키의 값은
# 설정 클래스가 형식을 보지 않으므로 Fernet의 키가 아니어도 된다.
TEST_SPOTIFY_CLIENT_SECRET_VALUE = "test-spotify-client-secret-3b8d"
TEST_SPOTIFY_TOKEN_ENCRYPTION_KEY = "test-spotify-token-encryption-key-91fa"
TEST_SPOTIFY_VALUES = {
    "SPOTIFY_CLIENT_ID": TEST_SPOTIFY_CLIENT_ID,
    "SPOTIFY_CLIENT_SECRET": TEST_SPOTIFY_CLIENT_SECRET_VALUE,
    "SPOTIFY_TOKEN_ENCRYPTION_KEY": TEST_SPOTIFY_TOKEN_ENCRYPTION_KEY,
}


def set_spotify_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in TEST_SPOTIFY_VALUES.items():
        monkeypatch.setenv(name, value)


def spotify_values(settings: Settings) -> dict[str, str]:
    """설정의 Spotify 세 값. 비밀값도 꺼내서 함께 돌려준다."""
    return {
        "SPOTIFY_CLIENT_ID": settings.spotify_client_id,
        "SPOTIFY_CLIENT_SECRET": settings.spotify_client_secret.get_secret_value(),
        "SPOTIFY_TOKEN_ENCRYPTION_KEY": settings.spotify_token_encryption_key.get_secret_value(),
    }


def test_spotify_values_are_not_required_and_default_to_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """세 값이 환경변수에도 `.env.local`에도 없어도 설정이 만들어지고, 세 값은 빈 값이다."""
    set_required_env(monkeypatch)

    settings = get_settings()

    assert spotify_values(settings) == dict.fromkeys(TEST_SPOTIFY_VALUES, "")


def test_spotify_values_accept_empty_strings(monkeypatch: pytest.MonkeyPatch) -> None:
    """`.env.example`을 복사한 것처럼 세 값이 빈 값으로 있어도 설정이 만들어진다."""
    set_required_env(monkeypatch)
    for name, _ in SPOTIFY_SETTINGS:
        monkeypatch.setenv(name, "")

    settings = get_settings()

    assert spotify_values(settings) == dict.fromkeys(TEST_SPOTIFY_VALUES, "")


@pytest.mark.parametrize(("name", "field"), SPOTIFY_SETTINGS)
def test_each_spotify_value_can_be_missing_alone(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str
) -> None:
    """세 값 가운데 하나만 빠져도 설정이 만들어지고, 빠진 값만 빈 값이다."""
    set_required_env(monkeypatch)
    set_spotify_env(monkeypatch)
    monkeypatch.delenv(name)

    settings = get_settings()

    assert spotify_values(settings) == {**TEST_SPOTIFY_VALUES, name: ""}


def test_spotify_values_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    set_required_env(monkeypatch)
    set_spotify_env(monkeypatch)

    assert spotify_values(get_settings()) == TEST_SPOTIFY_VALUES


def test_spotify_values_are_read_from_dotenv(isolated_env: Path) -> None:
    """세 값은 `.env.local`에서도 읽는다. 로컬에서 Spotify 연결을 쓸 때 그 파일에 넣는다."""
    write_dotenv(
        isolated_env,
        "DATABASE_URL=postgresql+asyncpg://from:dotenv@localhost:5432/diegesis\n"
        + OTHER_REQUIRED_DOTENV
        + "".join(f"{name}={value}\n" for name, value in TEST_SPOTIFY_VALUES.items()),
    )

    assert spotify_values(get_settings()) == TEST_SPOTIFY_VALUES


def test_spotify_token_encryption_key_format_is_not_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fernet의 키가 아닌 암호화 키로도 설정이 만들어진다. 값이 틀려도 서버는 시작해야 한다."""
    set_required_env(monkeypatch)
    set_spotify_env(monkeypatch)
    monkeypatch.setenv("SPOTIFY_TOKEN_ENCRYPTION_KEY", "not-a-fernet-key")

    settings = get_settings()

    assert settings.spotify_token_encryption_key.get_secret_value() == "not-a-fernet-key"


def test_spotify_secrets_are_hidden_when_settings_are_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """설정 객체가 로그나 예외 메시지에 찍혀도 Spotify의 secret과 암호화 키는 드러나지 않는다."""
    set_required_env(monkeypatch)
    set_spotify_env(monkeypatch)

    settings = get_settings()

    assert spotify_values(settings) == TEST_SPOTIFY_VALUES
    for secret in (TEST_SPOTIFY_CLIENT_SECRET_VALUE, TEST_SPOTIFY_TOKEN_ENCRYPTION_KEY):
        assert secret not in repr(settings)
        assert secret not in str(settings)
        assert secret not in str(settings.model_dump())
