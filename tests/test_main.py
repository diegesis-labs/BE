"""앱 조립의 테스트 (TC-0.1.5, TC-5.2.9).

`import app.main`과 `create_app()`은 설정을 읽지 않아야 한다. 테스트는 DATABASE_URL을 지우고
작업 경로를 빈 임시 폴더로 옮겨서, 설정을 읽으려 하면 검증 오류가 나는 상태를 만든다.
개발자의 `.env.local`에 DATABASE_URL이 있더라도 그것이 보이지 않게 하기 위해서다.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import get_settings

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def no_settings_available(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("database_url", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_settings_are_unreadable_in_this_state() -> None:
    """전제: 이 상태에서는 설정을 읽으려 하면 실패한다.

    그래야 아래 테스트들이 "설정을 읽지 않는다"를 확인하는 의미를 가진다.
    """
    with pytest.raises(ValidationError):
        get_settings()


def run_python_without_settings(code: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """DATABASE_URL이 없는 환경변수와 빈 작업 경로로, 새 파이썬 프로세스에서 코드를 돌린다.

    이 프로세스에서 `app`의 어느 모듈도 미리 import되어 있지 않으므로, `app.main`이 끌어오는
    모든 하위 모듈이 처음부터 실행된다.
    """
    env = {key: value for key, value in os.environ.items() if key.upper() != "DATABASE_URL"}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(REPO_ROOT), env.get("PYTHONPATH")]))
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_import_app_main_does_not_read_settings(tmp_path: Path) -> None:
    """DATABASE_URL이 없어도 app.main을 import할 수 있다. app.main이 끌어오는 모듈도 마찬가지다."""
    # 전제: 그 프로세스에서는 설정을 읽으려 하면 실패한다.
    precondition = run_python_without_settings(
        "from app.core.config import get_settings; get_settings()", tmp_path
    )
    assert precondition.returncode != 0
    assert "database_url" in precondition.stderr

    result = run_python_without_settings(
        "import app.main; assert app.main.app is not None", tmp_path
    )

    assert result.returncode == 0, result.stderr


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_gate_of_created_app_finds_logins_with_auth_repository() -> None:
    """관문이 쓰는 LoginLookup 포트의 구현체는 create_app()이 넣는 AuthRepository다(ADR-029).

    관문의 단위 테스트는 이 자리를 가짜로 바꾸므로, 실제 앱의 조립은 여기서 본다.
    """
    from typing import cast

    from fastapi import Request
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.auth.repository import AuthRepository
    from app.core.gate import get_login_lookup
    from app.main import create_app

    session = cast(AsyncSession, object())
    lookup = get_login_lookup(Request({"type": "http", "app": create_app()}), session)

    assert isinstance(lookup, AuthRepository)


R2_SETTING_NAMES = ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")


def test_app_without_r2_values_serves_health_check(app_env: None) -> None:
    """TC-5.2.9: R2_로 시작하는 값 없이 만든 앱도 뜨고 헬스체크에 200을 준다(ADR-064).

    설정은 읽히는 상태에서 R2의 값만 없다. 그래서 R2의 값이 없다고 앱을 만들거나 띄울 때 실패하는
    구현은 여기서 걸린다.
    """
    from app.main import create_app

    # 전제: 설정은 읽히고, R2의 네 값은 환경변수에도 설정에도 없다.
    assert all(name not in os.environ for name in R2_SETTING_NAMES)
    settings = get_settings()
    assert settings.r2_account_id == ""
    assert settings.r2_bucket == ""
    assert settings.r2_access_key_id == ""
    assert settings.r2_secret_access_key.get_secret_value() == ""

    with TestClient(create_app()) as test_client:
        response = test_client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_created_app_makes_object_storage_from_settings(app_env: None) -> None:
    """create_app()이 넣는 음원 저장소는 설정으로 만든 어댑터다(ADR-064, ADR-066).

    R2의 값이 없으면 만드는 일은 실패하지 않고, 음원을 쓰는 기능을 부를 때 포트의 예외가 난다.
    """
    from fastapi import Request

    from app.adapters.storage import UnconfiguredObjectStorage
    from app.core.ports import ObjectStorageError
    from app.core.storage import get_object_storage
    from app.main import create_app

    storage = get_object_storage(Request({"type": "http", "app": create_app()}))

    assert isinstance(storage, UnconfiguredObjectStorage)
    with pytest.raises(ObjectStorageError):
        storage.find_missing_keys(["audio/track_a.mp3"])


def test_openapi_document_is_served_under_api(client: TestClient) -> None:
    response = client.get("/api/openapi.json")

    assert response.status_code == 200
    document = response.json()
    assert document["openapi"].startswith("3.")
    assert "info" in document
    assert "paths" in document


def test_docs_page_is_served_under_api(client: TestClient) -> None:
    response = client.get("/api/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    # 문서 화면이 /api 아래의 OpenAPI 문서를 불러온다.
    assert "/api/openapi.json" in response.text


# /docs/oauth2-redirect는 문서 화면의 OAuth2 로그인이 돌아오는 경로다. FastAPI는 docs_url과 별개로
# 이 경로를 기본값으로 연다. 이 서버는 문서 화면에서 OAuth2 로그인을 쓰지 않는다.
@pytest.mark.parametrize("path", ["/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"])
def test_default_documentation_paths_are_closed(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 404


# --- TC-6.6.9: Spotify의 설정값이 맞지 않아도 앱이 뜬다 --------------------------------------

SPOTIFY_SETTING_NAMES = (
    "SPOTIFY_CLIENT_ID",
    "SPOTIFY_CLIENT_SECRET",
    "SPOTIFY_TOKEN_ENCRYPTION_KEY",
)


def use_spotify_env(monkeypatch: pytest.MonkeyPatch, changes: dict[str, str] | None) -> None:
    """Spotify의 세 값을 환경변수에 넣는다. changes가 None이면 세 값을 아예 넣지 않는다.

    나머지 값은 모두 맞는 값이다. 암호화 키는 그때 만들며, 이 레포는 공개이므로 키의 글자를 파일에
    적지 않는다.
    """
    from cryptography.fernet import Fernet

    from tests.support.settings import (
        TEST_SPOTIFY_CLIENT_ID,
        TEST_SPOTIFY_CLIENT_SECRET,
        TEST_SPOTIFY_FRONTEND_URL,
    )

    monkeypatch.setenv("FRONTEND_URL", TEST_SPOTIFY_FRONTEND_URL)
    if changes is not None:
        values = {
            "SPOTIFY_CLIENT_ID": TEST_SPOTIFY_CLIENT_ID,
            "SPOTIFY_CLIENT_SECRET": TEST_SPOTIFY_CLIENT_SECRET,
            "SPOTIFY_TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
            **changes,
        }
        for name, value in values.items():
            monkeypatch.setenv(name, value)
    get_settings.cache_clear()


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"SPOTIFY_CLIENT_ID": ""}, id="client-id-empty"),
        pytest.param({"SPOTIFY_CLIENT_SECRET": ""}, id="client-secret-empty"),
        pytest.param({"SPOTIFY_TOKEN_ENCRYPTION_KEY": ""}, id="encryption-key-empty"),
        pytest.param(None, id="all-missing"),
        pytest.param({"SPOTIFY_TOKEN_ENCRYPTION_KEY": "not-a-fernet-key"}, id="key-not-fernet"),
    ],
)
def test_app_with_bad_spotify_settings_serves_health_and_has_failing_ports(
    app_env: None, monkeypatch: pytest.MonkeyPatch, changes: dict[str, str] | None
) -> None:
    """TC-6.6.9: Spotify의 값이 비어 있거나 키가 틀려도 앱이 뜨고 헬스체크에 200을 준다(ADR-073).

    그 앱이 넣은 두 포트는 모두 "설정이 맞지 않을 때의 구현체"다. 암호화 키만 틀려도
    SpotifyProvider가, Client ID만 비어도 TokenCipher가 그 구현체다.
    """
    from fastapi import Request

    from app.adapters.spotify import UnconfiguredSpotifyProvider, UnconfiguredTokenCipher
    from app.core.spotify import get_spotify_provider, get_token_cipher
    from app.main import create_app

    use_spotify_env(monkeypatch, changes)
    if changes is None:
        # 전제: 세 값은 환경변수에도 설정에도 없다.
        assert all(name not in os.environ for name in SPOTIFY_SETTING_NAMES)
        assert get_settings().spotify_client_id == ""
    app = create_app()

    with TestClient(app) as test_client:
        response = test_client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    request = Request({"type": "http", "app": app})
    assert isinstance(get_spotify_provider(request), UnconfiguredSpotifyProvider)
    assert isinstance(get_token_cipher(request), UnconfiguredTokenCipher)


def test_app_with_good_spotify_settings_has_the_two_adapters(
    app_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """create_app()이 넣는 두 포트는 설정으로 만든 Spotify 어댑터와 Fernet 어댑터다(ADR-073)."""
    from fastapi import Request

    from app.adapters.spotify import SpotifyWebProvider
    from app.adapters.token_cipher import FernetTokenCipher
    from app.core.spotify import get_spotify_provider, get_token_cipher
    from app.main import create_app

    use_spotify_env(monkeypatch, {})
    app = create_app()

    with TestClient(app) as test_client:
        response = test_client.get("/api/health")

    assert response.status_code == 200
    request = Request({"type": "http", "app": app})
    assert isinstance(get_spotify_provider(request), SpotifyWebProvider)
    assert isinstance(get_token_cipher(request), FernetTokenCipher)
