"""쿠키를 심는 Set-Cookie의 값을 만드는 함수(app/core/cookies.py)의 테스트 (TC-6.8.1의 앞부분).

E6 T6.8.1, ADR-027, ADR-030. 이 함수는 Google 로그인의 라우터(app/auth/router.py)에 있던 것을
공통 층으로 옮긴 것이며, Google 로그인과 Spotify 연결이 함께 쓴다. 이 파일은 두 가지를 본다.

- 옮긴 함수가 내는 값이 옮기기 전의 값과 글자 하나까지 같다. 기대하는 문자열은 옮기기 전의 함수가
  내던 값을 리터럴로 적는다. 구현을 불러 기대값을 만들면 구현이 바뀔 때 기대값도 함께 바뀐다.
  속성을 하나씩 찾지 않고 문자열 전체를 견주므로, 순서, 대소문자, 구분자가 바뀌거나 속성이 더해지면
  실패한다.
- 쿠키 헤더를 만드는 코드는 app/ 전체에 하나다. app/auth/router.py에 옛 함수가 남아 있거나, 같은
  함수를 다른 이름으로 한 벌 더 두면 실패한다. 함수의 이름이 아니라 `HttpOnly`가 든 문자열 상수의
  위치로 본다.

Epic 1의 로그인 테스트(tests/auth/)는 고치지 않은 채 Google 로그인의 Set-Cookie를 지킨다.
"""

import ast
import sys
from pathlib import Path

import pytest

from app.core.cookies import set_cookie_header
from tests.support.imports import imported_modules

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "app"
COOKIES_PATH = APP_DIR / "core" / "cookies.py"
AUTH_ROUTER_PATH = APP_DIR / "auth" / "router.py"

# 쿠키 헤더를 만드는 코드만 적는 속성. 이 글자가 든 문자열 상수가 있는 파일이 쿠키 헤더를 만든다.
COOKIE_ATTRIBUTE = "HttpOnly"

# Spotify 연결이 쓸 쿠키의 값. API.md 4.13절의 꼴 {state}.{user_id}이며, 실제 값이 아니다.
SPOTIFY_STATE_VALUE = "st.0b0e7f0a-0000-4000-8000-000000000001"


# --- TC-6.8.1: 옮기기 전의 값과 글자 하나까지 같다 ----------------------------------------------


def test_google_login_state_cookie_is_the_same_as_before_the_move() -> None:
    # 로그인 시작이 심는 diegesis_oauth_state. FRONTEND_URL이 http일 때다.
    header = set_cookie_header(
        "diegesis_oauth_state", "s.n.v", path="/api/auth/google", max_age=600, secure=False
    )

    assert header == (
        "diegesis_oauth_state=s.n.v; HttpOnly; SameSite=Lax; Path=/api/auth/google; Max-Age=600"
    )


def test_google_login_session_cookie_is_the_same_as_before_the_move() -> None:
    # 결과 처리가 심는 diegesis_session. FRONTEND_URL이 https일 때이므로 맨 뒤에 Secure가 붙는다.
    header = set_cookie_header("diegesis_session", "tok", path="/", max_age=1209600, secure=True)

    assert header == "diegesis_session=tok; HttpOnly; SameSite=Lax; Path=/; Max-Age=1209600; Secure"


def test_logout_cookie_is_the_same_as_before_the_move() -> None:
    # 로그아웃이 diegesis_session을 지우는 헤더. 심을 때와 같은 속성에 빈 값과 Max-Age=0이다.
    header = set_cookie_header("diegesis_session", "", path="/", max_age=0, secure=False)

    assert header == "diegesis_session=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"


@pytest.mark.parametrize(
    ("secure", "expected"),
    [
        pytest.param(
            False,
            "diegesis_spotify_state=st.0b0e7f0a-0000-4000-8000-000000000001; HttpOnly; "
            "SameSite=Lax; Path=/api/spotify; Max-Age=600",
            id="http",
        ),
        pytest.param(
            True,
            "diegesis_spotify_state=st.0b0e7f0a-0000-4000-8000-000000000001; HttpOnly; "
            "SameSite=Lax; Path=/api/spotify; Max-Age=600; Secure",
            id="https",
        ),
    ],
)
def test_spotify_state_cookie_has_the_contract_attributes(secure: bool, expected: str) -> None:
    # Spotify 연결을 시작하는 경로가 심을 diegesis_spotify_state(API.md 4.13절).
    header = set_cookie_header(
        "diegesis_spotify_state",
        SPOTIFY_STATE_VALUE,
        path="/api/spotify",
        max_age=600,
        secure=secure,
    )

    assert header == expected


# --- TC-6.8.1: 쿠키 헤더를 만드는 코드는 하나다 ------------------------------------------------


def defined_function_names(path: Path) -> list[str]:
    """파일 안에 정의된 모든 함수(메서드와 안쪽 함수 포함)의 이름."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def string_constants(path: Path) -> list[str]:
    """파일의 문자열 상수. 독스트링처럼 식 하나만으로 된 문장의 문자열은 세지 않는다.

    주석은 AST에 없으므로 저절로 빠진다. f-string의 글자 부분은 센다. 식 하나만으로 된 문장의
    문자열은 실행해도 값을 만들지 않으므로 쿠키 헤더를 만들 수 없다.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    statement_strings = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in statement_strings
    ]


def files_building_cookie_headers(app_dir: Path) -> list[str]:
    """app_dir 아래의 Python 파일 가운데 `HttpOnly`가 든 문자열 상수가 있는 것. 정렬한 상대 경로."""
    return sorted(
        path.relative_to(app_dir).as_posix()
        for path in app_dir.rglob("*.py")
        if any(COOKIE_ATTRIBUTE in value for value in string_constants(path))
    )


def _write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def test_cookie_header_finder_counts_constants_but_not_docstrings_or_comments(
    tmp_path: Path,
) -> None:
    # 찾는 함수가 놓치면 같은 함수를 다른 곳에 한 벌 더 두어도 아래의 실제 검사가 초록이 된다.
    # 반대로 독스트링과 주석을 세면, 설명에 그 낱말을 적은 파일 때문에 실제 검사가 빨개진다.
    _write(tmp_path, "core/cookies.py", 'ATTRIBUTES = ["HttpOnly", "SameSite=Lax"]\n')
    _write(tmp_path, "auth/router.py", 'def _cookie(n):\n    return f"{n}=x; HttpOnly"\n')
    _write(tmp_path, "spotify/router.py", 'def head():\n    return "a=b" + "; HttpOnly"\n')
    _write(tmp_path, "auth/service.py", '"""쿠키에는 HttpOnly가 붙는다."""\n')
    _write(tmp_path, "books/router.py", 'def f():\n    """HttpOnly를 붙인다."""\n    return 1\n')
    _write(tmp_path, "admin/router.py", "x = 1  # HttpOnly\n")
    _write(tmp_path, "music/router.py", 'class A:\n    """HttpOnly"""\n\n    name = "a"\n')
    _write(tmp_path, "health/router.py", 'X = 1\n"""HttpOnly를 붙이는 상수의 설명."""\n')

    assert files_building_cookie_headers(tmp_path) == [
        "auth/router.py",
        "core/cookies.py",
        "spotify/router.py",
    ]


def test_auth_router_has_no_cookie_header_function_and_uses_the_core_one() -> None:
    names = defined_function_names(AUTH_ROUTER_PATH)

    # 하나도 읽지 못하면 이 검사는 언제나 초록이다. 로그인의 경로 함수는 읽혀야 한다.
    assert "start_google_login" in names
    assert [name for name in names if "cookie_header" in name] == []
    assert "app.core.cookies.set_cookie_header" in imported_modules(AUTH_ROUTER_PATH)


def test_only_the_core_cookies_module_builds_cookie_headers() -> None:
    # 읽어야 할 파일이 있다. 쿠키 헤더를 만드는 곳이 한 군데도 없으면 아래의 같음은 성립하지 않는다.
    assert AUTH_ROUTER_PATH.is_file()
    assert files_building_cookie_headers(APP_DIR) == ["core/cookies.py"]


def test_cookies_module_imports_only_the_standard_library() -> None:
    # 공통 층의 모듈이므로 기능 폴더와 어댑터를 import하지 않고, 설정도 읽지 않는다. secure는 부르는
    # 쪽이 settings.cookie_secure로 넘긴다.
    imported = imported_modules(COOKIES_PATH)

    assert [name for name in imported if name == "app" or name.startswith("app.")] == []
    assert [name for name in imported if name.split(".")[0] not in sys.stdlib_module_names] == []
