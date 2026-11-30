"""의존성의 테스트 (ADR-028, ADR-031, ADR-046, TC-3.2.11).

서버의 이미지는 `uv sync --locked --no-dev`로 운영 의존성만 설치한다(Dockerfile). 그래서 서버가
import하는 패키지가 개발 의존성에만 있으면, 테스트는 초록인데 운영 서버는 import에서 죽는다.
서버가 쓰는 패키지는 RUNTIME_PACKAGES에 이유와 함께 적는다.

로컬 로그인 점검은 브라우저를 자동화하지 않는다(ADR-031). 그래서 브라우저 자동화 도구는 어느
의존성에도 두지 않는다.

묶음의 Parquet 파일은 pyarrow로 읽고, pyarrow는 `app/` 안에서 묶음을 읽는 어댑터만 import한다.
pandas와 numpy는 의존성에 직접 넣지 않는다(ADR-046). service와 검증 로직이 벡터 파일의 형식을
몰라야 하기 때문이다.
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
    """TC-3.2.11: `app/` 안에서 pyarrow를 import하는 파일은 묶음을 읽는 어댑터뿐이다.

    그 어댑터는 뒤의 step에서 만들므로, 지금은 부분집합으로 확인한다.
    """
    importers = app_files_importing("pyarrow")

    assert importers <= PYARROW_IMPORTERS, importers - PYARROW_IMPORTERS


def test_pandas_and_numpy_are_not_direct_dependencies() -> None:
    """TC-3.2.11: pandas와 numpy는 운영 의존성에도 개발 의존성에도 직접 적혀 있지 않다(ADR-046)."""
    dependencies = runtime_dependencies() | dev_dependencies() | locked_runtime_dependencies()

    assert DATAFRAME_LIBRARIES.isdisjoint(dependencies), DATAFRAME_LIBRARIES & dependencies
