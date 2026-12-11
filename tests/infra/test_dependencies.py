"""의존성의 테스트 (ADR-028, ADR-031, ADR-046, ADR-073, TC-3.2.11, TC-6.6.10).

서버의 이미지는 `uv sync --locked --no-dev`로 운영 의존성만 설치한다(Dockerfile). 그래서 서버가
import하는 패키지가 개발 의존성에만 있으면, 테스트는 초록인데 운영 서버는 import에서 죽는다.
서버가 쓰는 패키지는 RUNTIME_PACKAGES에 이유와 함께 적는다.

로컬 로그인 점검은 브라우저를 자동화하지 않는다(ADR-031). 그래서 브라우저 자동화 도구는 어느
의존성에도 두지 않는다.

묶음의 Parquet 파일은 pyarrow로 읽고, pyarrow는 `app/` 안에서 묶음을 읽는 어댑터만 import한다.
pandas와 numpy는 의존성에 직접 넣지 않는다(ADR-046). service와 검증 로직이 벡터 파일의 형식을
몰라야 하기 때문이다.

음원 저장소(Cloudflare R2)와는 boto3로 통신하고, boto3와 botocore는 `app/` 안에서 음원 저장소
어댑터만 import한다. 그 어댑터는 버킷에 쓰거나 버킷에서 지우는 호출을 갖지 않는다(ADR-062, ADR-064,
ADR-066, TC-5.2.10).

저장할 refresh token은 `cryptography`의 Fernet으로 암호화하고, `cryptography`는 `app/` 안에서 토큰을
암호화하는 어댑터만 import한다. service와 저장소는 TokenCipher 포트에만 기대고 암호화 도구를
모른다(ADR-073, TC-6.6.10).
"""

import ast
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "app"
PROJECT_NAME = "diegesis-be"

# Google과의 통신을 맡길 수 있는 라이브러리. ADR-028은 이것들을 쓰지 않고 httpx와 표준 라이브러리로
# 직접 구현하기로 했다. 라이브러리의 기본값(서명 확인을 위한 공개키 받아 오기 등)에 클레임 확인을
# 맡기지 않기 위해서다.
OAUTH_OR_JWT_LIBRARIES = frozenset(
    {
        "authlib",
        "pyjwt",
        "python-jose",
        "jwcrypto",
        "joserfc",
        "google-auth",
        "oauthlib",
        "requests-oauthlib",
    }
)


def normalize(name: str) -> str:
    """패키지 이름을 PEP 503의 방식으로 맞춘다. `Py_JWT`와 `py-jwt`는 같은 패키지다."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(requirement: str) -> str:
    """`sqlalchemy[asyncio]>=2.1.9` 같은 요구 사항에서 패키지 이름만 꺼낸다."""
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
    assert match, requirement
    return normalize(match.group(1))


def load_toml(name: str) -> dict[str, Any]:
    return tomllib.loads((REPO_ROOT / name).read_text(encoding="utf-8"))


def runtime_dependencies() -> set[str]:
    return {
        requirement_name(item) for item in load_toml("pyproject.toml")["project"]["dependencies"]
    }


def dev_dependencies() -> set[str]:
    group = load_toml("pyproject.toml").get("dependency-groups", {}).get("dev", [])
    # `{include-group = ...}` 같은 표는 패키지가 아니므로 건너뛴다.
    return {requirement_name(item) for item in group if isinstance(item, str)}


def locked_runtime_dependencies() -> set[str]:
    """uv.lock이 이 프로젝트의 운영 의존성으로 적어 둔 패키지. `--no-dev`가 설치하는 것이다."""
    packages = [
        package for package in load_toml("uv.lock")["package"] if package["name"] == PROJECT_NAME
    ]
    assert len(packages) == 1, packages
    return {normalize(dependency["name"]) for dependency in packages[0].get("dependencies", [])}


@pytest.mark.parametrize(
    ("requirement", "name"),
    [
        ("httpx>=0.28.1", "httpx"),
        ("sqlalchemy[asyncio]>=2.1.9", "sqlalchemy"),
        ("Py_JWT==2.0", "py-jwt"),
        # 이름에 httpx가 들어 있을 뿐인 다른 패키지를 httpx로 세지 않는다.
        ("httpx-sse>=0.4", "httpx-sse"),
    ],
)
def test_requirement_name_extracts_the_normalized_package_name(requirement: str, name: str) -> None:
    assert requirement_name(requirement) == name


# 운영 서버가 쓰는 패키지와 그 이유.
RUNTIME_PACKAGES = [
    # Google 어댑터(app/adapters/google.py)가 Google과 통신한다(ADR-028).
    "httpx",
    # 묶음을 읽는 어댑터가 벡터 파일(Parquet)을 읽는다(ADR-046).
    "pyarrow",
    # FastAPI가 묶음을 올리는 요청(multipart/form-data)의 본문을 읽는다.
    "python-multipart",
    # 음원 저장소 어댑터(app/adapters/storage.py)가 Cloudflare R2와 통신한다(ADR-062).
    "boto3",
    # 토큰을 암호화하는 어댑터(app/adapters/token_cipher.py)가 저장할 refresh token을 Fernet으로
    # 암호화하고 복호화한다(ADR-073).
    "cryptography",
]


@pytest.mark.parametrize("package", RUNTIME_PACKAGES)
def test_server_package_is_a_runtime_dependency(package: str) -> None:
    assert package in runtime_dependencies()
    # 버전의 하한은 pyproject.toml의 한 곳에만 적는다(docs/DEVELOPMENT.md 1절).
    assert package not in dev_dependencies()


@pytest.mark.parametrize("package", RUNTIME_PACKAGES)
def test_lockfile_installs_server_package_without_dev_dependencies(package: str) -> None:
    # pyproject.toml만 고치고 uv.lock을 다시 만들지 않으면 이미지의 `uv sync --locked`가 실패한다.
    # 이 테스트는 이미지가 실제로 설치하는 목록(uv.lock의 운영 의존성)에 그 패키지가 있는지 본다.
    assert package in locked_runtime_dependencies()


def test_no_oauth_or_jwt_library_is_a_dependency() -> None:
    dependencies = runtime_dependencies() | dev_dependencies() | locked_runtime_dependencies()

    assert OAUTH_OR_JWT_LIBRARIES.isdisjoint(dependencies), OAUTH_OR_JWT_LIBRARIES & dependencies


# 브라우저를 열거나 조종하는 도구. Google은 자동화로 조종되는 브라우저의 로그인을 막는다(ADR-031).
BROWSER_AUTOMATION = frozenset({"playwright", "selenium", "pyppeteer", "undetected-chromedriver"})


def test_no_browser_automation_tool_is_a_dependency() -> None:
    dependencies = runtime_dependencies() | dev_dependencies() | locked_runtime_dependencies()

    assert BROWSER_AUTOMATION.isdisjoint(dependencies), BROWSER_AUTOMATION & dependencies


# --- ADR-046, TC-3.2.11: pyarrow를 import하는 곳과 pandas, numpy ------------------

# 의존성에 직접 적지 않는 패키지. pyarrow나 다른 패키지가 스스로 끌고 오는 것은 상관없다.
DATAFRAME_LIBRARIES = frozenset({"pandas", "numpy"})

# `app/` 안에서 pyarrow를 import할 수 있는 파일. 묶음을 읽는 어댑터 하나뿐이다.
PYARROW_IMPORTERS = frozenset({"app/adapters/bundle.py"})


def imported_packages(source: str) -> set[str]:
    """소스가 import하는 패키지의 최상위 이름. 함수와 클래스 안의 import도 센다.

    `import a.b as c`와 `from a.b import c`는 모두 `a`로 센다. `from . import a` 같은 상대 import는
    이 프로젝트 안의 모듈이므로 세지 않는다.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def app_files_importing(package: str) -> set[str]:
    """`app/` 아래에서 그 패키지를 import하는 파일의 경로(레포 최상위 기준)."""
    return {
        path.relative_to(REPO_ROOT).as_posix()
        for path in sorted(APP_DIR.rglob("*.py"))
        if package in imported_packages(path.read_text(encoding="utf-8"))
    }


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import pyarrow", True),
        ("import pyarrow.parquet as pq", True),
        ("from pyarrow import parquet", True),
        ("from pyarrow.parquet import read_table", True),
        ("import os, pyarrow", True),
        ("def read():\n    import pyarrow.parquet as pq\n    return pq", True),
        ("class A:\n    def read(self):\n        from pyarrow import ipc\n", True),
        ("if TYPE_CHECKING:\n    import pyarrow\n", True),
        # 이름에 pyarrow가 들어 있을 뿐인 다른 패키지나, 문자열 안의 글자는 세지 않는다.
        ("import pyarrowish", False),
        ("from app.adapters import pyarrow_helpers", False),
        ("from . import pyarrow", False),
        ("text = 'import pyarrow'", False),
    ],
)
def test_import_detector(source: str, found: bool) -> None:
    # 아래 검사가 import를 놓치면 service나 검증 로직이 pyarrow를 import해도 초록이 된다.
    assert ("pyarrow" in imported_packages(source)) is found


def test_app_file_scan_finds_imports() -> None:
    # 전제: 훑는 폴더가 맞고 파일을 실제로 읽는다.
    # 훑는 파일이 하나도 없으면 아래 검사는 언제나 초록이다.
    assert "app/adapters/google.py" in app_files_importing("httpx")


def test_only_bundle_adapter_imports_pyarrow() -> None:
    """TC-3.2.11: `app/` 안에서 pyarrow를 import하는 파일은 묶음을 읽는 어댑터 하나뿐이다.

    부분집합이 아니라 같음으로 확인한다. 어댑터가 pyarrow를 쓰지 않게 바뀌면 이 목록도 고쳐야 한다.
    """
    assert app_files_importing("pyarrow") == PYARROW_IMPORTERS


def test_pandas_and_numpy_are_not_direct_dependencies() -> None:
    """TC-3.2.11: pandas와 numpy는 운영 의존성에도 개발 의존성에도 직접 적혀 있지 않다(ADR-046)."""
    dependencies = runtime_dependencies() | dev_dependencies() | locked_runtime_dependencies()

    assert DATAFRAME_LIBRARIES.isdisjoint(dependencies), DATAFRAME_LIBRARIES & dependencies


# --- ADR-062, ADR-064, ADR-066, TC-5.2.10: boto3를 import하는 곳과 버킷에 쓰는 호출 ----------

STORAGE_ADAPTER = "app/adapters/storage.py"
# `app/` 안에서 boto3나 botocore를 import할 수 있는 파일. 음원 저장소 어댑터 하나뿐이다.
BOTO_IMPORTERS = frozenset({STORAGE_ADAPTER})

# 버킷에 객체를 올리거나, 지우거나, 덮어쓰는 boto3의 호출과 그 연산의 이름. 어댑터의 어디에도(주석과
# 문자열을 포함해) 이 글자가 없어야 한다. `delete_object`는 `delete_objects`를, `upload_file`은
# `upload_fileobj`를 함께 걸러 낸다.
BUCKET_WRITE_CALLS = (
    "put_object",
    "delete_object",
    "upload_file",
    "upload_part",
    "copy_object",
    "multipart_upload",
    "generate_presigned_post",
    "put_bucket",
    "delete_bucket",
    "restore_object",
    "PutObject",
    "DeleteObject",
    "CopyObject",
    "UploadPart",
)
# 서명된 주소의 HTTP 메서드로 쓰기를 고르는 것도 막는다. 서명하는 연산은 get_object 하나다.
BUCKET_WRITE_METHODS = re.compile(r"\b(PUT|POST|DELETE|PATCH)\b")


def test_only_storage_adapter_imports_boto3_or_botocore() -> None:
    """TC-5.2.10: `app/` 안에서 boto3나 botocore를 import하는 파일은 음원 저장소 어댑터뿐이다.

    service와 검증 로직은 ObjectStorage 포트에만 기대고 R2라는 이름을 모른다(ADR-066).
    """
    assert app_files_importing("boto3") == BOTO_IMPORTERS
    assert app_files_importing("botocore") <= BOTO_IMPORTERS


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import boto3", True),
        ("from botocore.config import Config", True),
        ("import boto3.session", True),
        ("def make():\n    import botocore.exceptions\n", True),
        ("import boto3_helpers", False),
        ("text = 'import boto3'", False),
    ],
)
def test_boto_import_detector(source: str, found: bool) -> None:
    assert bool({"boto3", "botocore"} & imported_packages(source)) is found


def test_storage_adapter_has_no_bucket_write_call() -> None:
    """TC-5.2.10: 어댑터에는 객체를 올리거나 지우거나 덮어쓰는 호출이 없다(ADR-064).

    백엔드의 토큰은 읽기 전용이고 로컬과 운영이 같은 버킷을 쓴다. 어댑터가 저장소에 하는 요청은 키
    목록을 받는 것뿐이고, 서명하는 주소는 GET으로 객체를 받는 주소뿐이다.
    """
    source = (REPO_ROOT / STORAGE_ADAPTER).read_text(encoding="utf-8")
    # 전제: 읽은 것이 어댑터의 내용이다. 비어 있거나 다른 파일이면 아래 검사는 언제나 초록이다.
    assert "generate_presigned_url" in source
    assert "list_objects_v2" in source
    assert '"get_object"' in source

    assert [name for name in BUCKET_WRITE_CALLS if name in source] == []
    assert BUCKET_WRITE_METHODS.findall(source) == []


# --- ADR-073, TC-6.6.10: cryptography를 import하는 곳 ------------------------------------

# `app/` 안에서 cryptography를 import할 수 있는 파일. 토큰을 암호화하는 어댑터 하나뿐이다.
CRYPTOGRAPHY_IMPORTERS = frozenset({"app/adapters/token_cipher.py"})


def test_only_token_cipher_adapter_imports_cryptography() -> None:
    """TC-6.6.10: `app/` 안에서 cryptography를 import하는 파일은 토큰을 암호화하는 어댑터뿐이다.

    부분집합이 아니라 같음으로 확인한다. service, 저장소, 공통 층(app/core/)은 TokenCipher 포트에만
    기대고 암호화 도구를 모른다(ADR-073, ADR-075).
    """
    assert app_files_importing("cryptography") == CRYPTOGRAPHY_IMPORTERS


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import cryptography", True),
        ("from cryptography.fernet import Fernet", True),
        ("from cryptography.hazmat.primitives import hashes", True),
        ("def make():\n    from cryptography import fernet\n", True),
        ("import cryptography_helpers", False),
        ("text = 'from cryptography.fernet import Fernet'", False),
    ],
)
def test_cryptography_import_detector(source: str, found: bool) -> None:
    assert ("cryptography" in imported_packages(source)) is found


# --- ADR-073, TC-6.6.10: Spotify의 주소를 아는 곳 -----------------------------------------

SPOTIFY_ADAPTER = "app/adapters/spotify.py"
SPOTIFY_HOSTS = ("accounts.spotify.com", "api.spotify.com")
# 어댑터가 부르는 주소는 이 셋뿐이다(동의 화면의 주소는 만들기만 한다).
SPOTIFY_ADDRESSES = (
    "https://accounts.spotify.com/authorize",
    "https://accounts.spotify.com/api/token",
    "https://api.spotify.com/v1/me",
)
# 백엔드는 Spotify의 재생 API와 검색 API를 부르지 않는다(ADR-073).
SPOTIFY_UNUSED_APIS = ("/v1/me/player", "/v1/search")


def app_files_containing(text: str) -> set[str]:
    """`app/` 아래에서 내용(주석과 독스트링 포함)에 그 글자가 든 파일의 경로(레포 최상위 기준)."""
    return {
        path.relative_to(REPO_ROOT).as_posix()
        for path in sorted(APP_DIR.rglob("*.py"))
        if text in path.read_text(encoding="utf-8")
    }


def test_spotify_adapter_has_the_three_addresses_and_no_playback_or_search_api() -> None:
    """TC-6.6.10: 어댑터의 주소는 셋이고, 재생 API와 검색 API의 주소는 어디에도 없다."""
    source = (REPO_ROOT / SPOTIFY_ADAPTER).read_text(encoding="utf-8")
    # 전제: 읽은 것이 어댑터의 내용이다. 비어 있거나 다른 파일이면 아래 검사는 언제나 초록이다.
    assert [address for address in SPOTIFY_ADDRESSES if address not in source] == []

    assert [api for api in SPOTIFY_UNUSED_APIS if api in source] == []


def test_only_spotify_adapter_knows_spotify_addresses() -> None:
    """TC-6.6.10: `app/` 안에서 Spotify의 주소가 든 파일은 Spotify 어댑터 하나뿐이다.

    부분집합이 아니라 같음으로 확인한다. service, 저장소, 공통 층(app/core/)은 SpotifyProvider
    포트에만 기대고 Spotify의 주소를 모른다(ADR-073, ADR-075).
    """
    for host in SPOTIFY_HOSTS:
        assert app_files_containing(host) == {SPOTIFY_ADAPTER}, host
