"""`scripts/spotify_check.py`의 대역 서버와 터미널 출력의 테스트 (TC-6.9.1, TC-6.9.2, E6 S6.9).

점검 스크립트는 `/api` 요청을 백엔드로 넘기는 코드를 `scripts/login_check.py`의 대역 서버
(`FrontendStandIn`)에서 가져다 쓰고, 화면만 바꿔 넣는다(E6 S6.9의 "못 박을 것"). 그래서 이 파일은
다음을 본다.

- `FrontendStandIn`의 새 인자 `page`: 주면 `/api` 밖의 경로에 그 함수의 화면이 나오고, 주지 않으면
  로그인 점검의 화면이 그대로 나온다. 어느 쪽이든 `/api` 요청은 백엔드로 간다.
- TC-6.9.1: `make_stand_in`으로 만든 대역 서버가 `/`에는 점검 화면을 내고, `/api` 요청은
  메서드, 경로와 쿼리, `Cookie`, `Origin`, 본문 그대로 넘기며, 응답의 상태 코드, `Location`,
  `Set-Cookie` 둘을 그대로 돌려주고 `302`를 따라가지 않는다. 스크립트가 넘기는 코드를 한 번 더
  만들지 않는다.
- TC-6.9.2의 출력: 대역 서버를 지난 요청마다 터미널에 찍는 줄(`exchange_line`)에는 상태 코드,
  토큰의 만료 시각, 오류의 `code`가 있고, 토큰, 쿠키, `state`, 인가 코드의 값은 없다.

받은 요청을 기록하는 가짜 백엔드를 무작위 포트에 띄우고, 요청은 `http.client`로 보낸다
(tests/infra/test_login_check.py와 같은 방식이며, 그 파일은 고치지 않는다). 네트워크는 이 컴퓨터
안(`127.0.0.1`)만 쓴다. 실제 서버, compose, Spotify, Google에는 요청하지 않는다.
"""

import ast
import http.client
import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scripts import login_check
from scripts.login_check import CheckSettings, Exchange, FrontendStandIn
from scripts.spotify_check import (
    CONNECT_PATH,
    CONNECTION_PATH,
    TOKEN_PATH,
    check_page,
    exchange_line,
    make_stand_in,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "spotify_check.py"
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check.sh"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"

LOOPBACK = "127.0.0.1"
FRONTEND_URL = "http://127.0.0.1:5173"
CALLBACK_PATH = "/api/spotify/callback"
CALLBACK_TARGET = f"{CALLBACK_PATH}?code=x&state=y"

# 가짜 백엔드가 응답하는 쿠키와 토큰, 그리고 이 테스트가 요청에 붙이는 값. 출력과 화면에 나오면
# 안 되는 값이며, 다른 글자와 헷갈리지 않도록 서로 다른 고유한 값으로 둔다.
ACCESS_TOKEN = "ACCESSTOKENq7Lm2Zx9"
SESSION_COOKIE_VALUE = "SESSIONCOOKIEp8f2Kd4"
STATE_COOKIE_VALUE = "STATECOOKIEr5t1Wq3"
STATE_QUERY_VALUE = "STATEQUERYh4n6Bv8"
CODE_VALUE = "AUTHCODEz2y8Nc5"
REQUEST_SESSION_VALUE = "REQUESTSESSIONm1q3Gh7"
REQUEST_STATE_VALUE = "REQUESTSTATEj6u0Ty2"
SECRETS = (
    ACCESS_TOKEN,
    SESSION_COOKIE_VALUE,
    STATE_COOKIE_VALUE,
    STATE_QUERY_VALUE,
    CODE_VALUE,
    REQUEST_SESSION_VALUE,
    REQUEST_STATE_VALUE,
)

EXPIRES_AT = "2026-12-08T08:28:07Z"
NOT_CONNECTED_MESSAGE = "연결하지-않은-사용자의-문구"

Headers = list[tuple[str, str]]


@dataclass(frozen=True)
class Answer:
    """가짜 백엔드가 돌려줄 응답 하나."""

    status: int
    headers: Headers
    body: bytes = b""


@dataclass(frozen=True)
class Received:
    """가짜 백엔드가 받은 요청 하나."""

    method: str
    target: str
    headers: Headers
    body: bytes

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]


@dataclass(frozen=True)
class Reply:
    """대역 서버에서 받은 응답 하나."""

    status: int
    headers: Headers
    body: bytes

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key.lower() == name.lower()]


# 기본 응답: 302, Location, Set-Cookie 둘(TC-6.9.1). 두 쿠키는 콜백이 실제로 보내는 꼴이다.
SET_COOKIES = [
    f"diegesis_session={SESSION_COOKIE_VALUE}; HttpOnly; SameSite=Lax; Path=/",
    "diegesis_spotify_state=; Max-Age=0; Path=/api/spotify",
]
REDIRECT_BODY = b"moved"


@dataclass
class FakeBackend:
    """받은 요청을 모두 기록하고, `answers`에 없는 요청에는 302와 `Set-Cookie` 둘로 답한다.

    `answers`의 키는 (메서드, 쿼리를 뺀 경로)다. 기본 응답의 `Location`은 가짜 백엔드 자신의
    `/api` 경로를 가리킨다. 대역 서버가 리디렉션을 따라가면 받은 요청의 수가 늘어난다.
    """

    port: int = 0
    answers: dict[tuple[str, str], Answer] = field(default_factory=dict)
    received: list[Received] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.port}"

    @property
    def location(self) -> str:
        return f"{self.url}/api/spotify/after"

    def answer(self, method: str, target: str) -> Answer:
        found = self.answers.get((method, urlsplit(target).path))
        if found is not None:
            return found
        headers = [("Location", self.location)]
        headers += [("Set-Cookie", value) for value in SET_COOKIES]
        headers.append(("Content-Type", "text/plain"))
        return Answer(302, headers, REDIRECT_BODY)

    def requests(self) -> list[Received]:
        with self.lock:
            return list(self.received)


def make_backend_handler(backend: FakeBackend) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def handle_any(self) -> None:
            length = self.headers.get("Content-Length")
            body = self.rfile.read(int(length)) if length is not None else b""
            with backend.lock:
                backend.received.append(
                    Received(self.command, self.path, list(self.headers.items()), body)
                )
            answer = backend.answer(self.command, self.path)
            has_body = answer.status not in (204, 304)
            self.send_response_only(answer.status)
            for name, value in answer.headers:
                self.send_header(name, value)
            if has_body:
                self.send_header("Content-Length", str(len(answer.body)))
            self.end_headers()
            if has_body:
                self.wfile.write(answer.body)

        do_GET = do_POST = do_PUT = do_DELETE = handle_any

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


@contextmanager
def running_backend() -> Iterator[FakeBackend]:
    backend = FakeBackend()
    server = ThreadingHTTPServer((LOOPBACK, 0), make_backend_handler(backend))
    backend.port = server.server_port
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield backend
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@contextmanager
def started(stand_in: FrontendStandIn) -> Iterator[FrontendStandIn]:
    stand_in.start()
    try:
        yield stand_in
    finally:
        stand_in.stop()


def send(port: int, method: str, target: str, headers: Headers, body: bytes | None = None) -> Reply:
    """대역 서버에 요청 하나를 보낸다. 적은 헤더만 보내며, 리디렉션을 따라가지 않는다."""
    conn = http.client.HTTPConnection(LOOPBACK, port, timeout=10)
    try:
        conn.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
        for name, value in headers:
            conn.putheader(name, value)
        conn.endheaders(body)
        response = conn.getresponse()
        return Reply(response.status, response.getheaders(), response.read())
    finally:
        conn.close()


def settings_for(backend: FakeBackend) -> CheckSettings:
    """점검 스크립트의 설정. 백엔드의 주소만 가짜 백엔드로 바꾼다."""
    settings = CheckSettings.local(frontend_url=FRONTEND_URL, api_port=8080, db_port=5432)
    return replace(settings, backend_url=backend.url)


@dataclass
class Check:
    """`make_stand_in`으로 만든 대역 서버, 그 앞의 가짜 백엔드, `report`가 받은 줄."""

    backend: FakeBackend
    stand_in: FrontendStandIn
    lines: list[str]

    @property
    def port(self) -> int:
        return self.stand_in.port

    def page(self, target: str) -> str:
        reply = send(self.port, "GET", target, [("Host", "127.0.0.1:5173")])
        assert reply.status == 200
        return reply.body.decode("utf-8")


@pytest.fixture
def check() -> Iterator[Check]:
    lines: list[str] = []
    with running_backend() as backend:
        stand_in = make_stand_in(settings_for(backend), listen_port=0, report=lines.append)
        with started(stand_in):
            yield Check(backend, stand_in, lines)


def json_answer(status: int, body: object, set_cookies: tuple[str, ...] = ()) -> Answer:
    headers = [("Content-Type", "application/json")]
    headers += [("Set-Cookie", value) for value in set_cookies]
    return Answer(status, headers, json.dumps(body).encode())


# --- FrontendStandIn의 새 인자 page ------------------------------------------------------------


@dataclass
class PageStandIn:
    backend: FakeBackend
    stand_in: FrontendStandIn
    calls: list[str]


def recording_page(calls: list[str]) -> Callable[[str], str]:
    def page(address: str) -> str:
        calls.append(address)
        return f"<!doctype html><p>바꿔 넣은 화면 {len(calls)}</p>"

    return page


@pytest.fixture
def page_stand_in() -> Iterator[PageStandIn]:
    calls: list[str] = []
    with running_backend() as backend:
        stand_in = FrontendStandIn(
            listen_host=LOOPBACK,
            listen_port=0,
            backend_url=backend.url,
            page=recording_page(calls),
        )
        with started(stand_in):
            yield PageStandIn(backend, stand_in, calls)


class TestPageArgument:
    """`FrontendStandIn(page=...)`는 `/api` 밖의 경로의 화면만 바꾼다."""

    def test_given_page_serves_what_the_function_returns(self, page_stand_in: PageStandIn) -> None:
        port = page_stand_in.stand_in.port

        first = send(port, "GET", "/", [("Host", "127.0.0.1:5173")])
        second = send(port, "GET", "/?spotify=connected", [("Host", "127.0.0.1:5173")])

        assert (first.status, second.status) == (200, 200)
        assert first.all("Content-Type") == ["text/html; charset=utf-8"]
        assert first.body.decode("utf-8") == "<!doctype html><p>바꿔 넣은 화면 1</p>"
        assert second.body.decode("utf-8") == "<!doctype html><p>바꿔 넣은 화면 2</p>"
        # 함수가 받은 값은 요청의 경로와 쿼리다.
        assert page_stand_in.calls == ["/", "/?spotify=connected"]
        assert page_stand_in.backend.requests() == []

    def test_given_page_still_forwards_api_requests(self, page_stand_in: PageStandIn) -> None:
        reply = send(
            page_stand_in.stand_in.port,
            "GET",
            CALLBACK_TARGET,
            [("Host", "127.0.0.1:5173"), ("Cookie", "diegesis_session=c1")],
        )

        assert reply.status == 302
        assert reply.all("Set-Cookie") == SET_COOKIES
        assert [(r.method, r.target) for r in page_stand_in.backend.requests()] == [
            ("GET", CALLBACK_TARGET)
        ]
        # `/api` 요청에는 화면의 함수를 부르지 않는다.
        assert page_stand_in.calls == []

    @pytest.mark.parametrize("target", ["/", "/login?error=NOT_ALLOWED"])
    def test_without_page_serves_the_login_check_page(self, target: str) -> None:
        with running_backend() as backend:
            stand_in = FrontendStandIn(listen_host=LOOPBACK, listen_port=0, backend_url=backend.url)
            with started(stand_in):
                reply = send(stand_in.port, "GET", target, [("Host", "localhost:5173")])

        page = reply.body.decode("utf-8")
        assert reply.status == 200
        # 로그인 점검의 화면 그대로다(세 버튼과 지금 주소).
        assert page == login_check._stand_in_page(target)
        for label in ("Google로 로그인", "내 정보 확인", "로그아웃"):
            assert label in page
        assert backend.requests() == []


# --- TC-6.9.1 ---------------------------------------------------------------------------------


def token_request() -> tuple[Headers, bytes]:
    body = b'{"why": "check"}'
    headers = [
        ("Host", "127.0.0.1:5173"),
        ("Origin", FRONTEND_URL),
        ("Cookie", f"diegesis_session={REQUEST_SESSION_VALUE}"),
        ("Content-Type", "application/json"),
        ("Content-Length", str(len(body))),
    ]
    return headers, body


def callback_request() -> Headers:
    return [
        ("Host", "127.0.0.1:5173"),
        ("Accept", "text/html"),
        (
            "Cookie",
            f"diegesis_spotify_state={REQUEST_STATE_VALUE}.u; "
            f"diegesis_session={REQUEST_SESSION_VALUE}",
        ),
    ]


def assert_relayed(reply: Reply, backend: FakeBackend) -> None:
    """대역 서버의 응답이 가짜 백엔드의 응답을 그대로 담았는지 확인한다."""
    assert reply.status == 302
    assert reply.all("Location") == [backend.location]
    # 두 Set-Cookie는 하나로 합치지 않고 각각 따로, 보낸 순서대로 온다.
    assert reply.all("Set-Cookie") == SET_COOKIES
    assert reply.body == REDIRECT_BODY


class TestStandIn:
    """TC-6.9.1. `make_stand_in`의 대역 서버는 점검 화면을 내고 `/api` 요청을 그대로 넘긴다."""

    def test_root_is_the_check_page_and_does_not_reach_backend(self, check: Check) -> None:
        reply = send(check.port, "GET", "/", [("Host", "127.0.0.1:5173")])

        page = reply.body.decode("utf-8")
        assert reply.status == 200
        assert reply.all("Content-Type") == ["text/html; charset=utf-8"]
        assert page == check_page("/")
        # 로그인 점검의 화면이 아니다.
        assert page != login_check._stand_in_page("/")
        assert "내 정보 확인" not in page
        assert check.backend.requests() == []

    def test_returned_page_shows_the_spotify_query(self, check: Check) -> None:
        assert check.page("/?spotify=denied") == check_page("/?spotify=denied")
        assert check.backend.requests() == []

    def test_token_post_reaches_backend_as_sent(self, check: Check) -> None:
        headers, body = token_request()

        reply = send(check.port, "POST", TOKEN_PATH, headers, body)

        [received] = check.backend.requests()
        assert (received.method, received.target, received.body) == ("POST", TOKEN_PATH, body)
        assert received.all("Cookie") == [f"diegesis_session={REQUEST_SESSION_VALUE}"]
        assert received.all("Origin") == [FRONTEND_URL]
        assert received.all("Content-Type") == ["application/json"]
        # Host는 백엔드의 주소로 바뀐다(로그인 점검의 대역 서버가 하는 일).
        assert received.all("Host") == [f"{LOOPBACK}:{check.backend.port}"]
        assert_relayed(reply, check.backend)

    def test_callback_reaches_backend_with_query_and_cookie(self, check: Check) -> None:
        reply = send(check.port, "GET", CALLBACK_TARGET, callback_request())

        [received] = check.backend.requests()
        assert (received.method, received.target, received.body) == ("GET", CALLBACK_TARGET, b"")
        assert received.all("Cookie") == [
            f"diegesis_spotify_state={REQUEST_STATE_VALUE}.u; "
            f"diegesis_session={REQUEST_SESSION_VALUE}"
        ]
        assert_relayed(reply, check.backend)

    def test_redirects_are_not_followed(self, check: Check) -> None:
        headers, body = token_request()

        first = send(check.port, "POST", TOKEN_PATH, headers, body)
        second = send(check.port, "GET", CALLBACK_TARGET, callback_request())

        # 기본 응답의 Location은 가짜 백엔드 자신을 가리키므로, 따라갔다면 요청이 늘어난다.
        assert [(r.method, r.target) for r in check.backend.requests()] == [
            ("POST", TOKEN_PATH),
            ("GET", CALLBACK_TARGET),
        ]
        assert_relayed(first, check.backend)
        assert_relayed(second, check.backend)

    def test_stand_in_listens_on_the_frontend_host(self) -> None:
        settings = CheckSettings.local(frontend_url=FRONTEND_URL, api_port=18080, db_port=5432)
        stand_in = make_stand_in(settings, listen_port=0)
        with started(stand_in):
            reply = send(stand_in.port, "GET", "/", [("Host", "127.0.0.1:5173")])
        assert reply.body.decode("utf-8") == check_page("/")


# --- 스크립트가 넘기는 코드를 한 벌 더 만들지 않는다 ------------------------------------------

# `/api`를 넘기는 데 쓸 수 있는 모듈. 스크립트는 이것들을 import하지 않고 login_check의 대역 서버를
# 쓴다(E6 S6.9).
FORWARDING_MODULES = (
    "http.server",
    "http.client",
    "socketserver",
    "socket",
    "urllib.request",
    "httpx",
    "requests",
    "urllib3",
    "aiohttp",
    "asyncio",
)
# `import http`와 `import urllib`도 막는다. login_check가 이미 불러온 하위 모듈(`http.server` 등)을
# 속성으로 꺼내 쓸 수 있기 때문이다. `from urllib.parse import ...`는 막지 않는다.
FORWARDING_PACKAGES = frozenset({"http", "urllib"})
# 요청을 받는 처리기와 서버의 바탕 클래스. 스크립트에 이것들을 물려받는 클래스가 없다.
SERVER_BASES = frozenset(
    {
        "BaseHTTPRequestHandler",
        "SimpleHTTPRequestHandler",
        "BaseRequestHandler",
        "StreamRequestHandler",
        "HTTPServer",
        "ThreadingHTTPServer",
        "TCPServer",
        "ThreadingTCPServer",
    }
)
BROWSER_MODULES = ("webbrowser", "playwright", "selenium")


def imported_names(source: str) -> set[str]:
    """소스가 import하는 이름. `from a.b import c`는 `a.b`와 `a.b.c`로 센다."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def imports_any(source: str, modules: tuple[str, ...]) -> bool:
    names = imported_names(source)
    return any(name == m or name.startswith(f"{m}.") for name in names for m in modules)


def imports_forwarding_code(source: str) -> bool:
    """`/api`를 넘기는 코드를 다시 만들 때 쓰는 모듈을 import하는가."""
    if imports_any(source, FORWARDING_MODULES):
        return True
    plain = {
        alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    return bool(plain & FORWARDING_PACKAGES)


def server_classes(source: str) -> list[str]:
    """요청을 받는 처리기나 서버의 바탕 클래스를 물려받는 클래스의 이름."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
                if name in SERVER_BASES:
                    found.append(node.name)
    return found


def imports_stand_in_from_login_check(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "scripts.login_check":
            if any(alias.name == "FrontendStandIn" for alias in node.names):
                return True
    return False


class TestNoSecondForwarder:
    """TC-6.9.1. 넘기는 코드를 한 번 더 만들면 실패해야 한다(E6 S6.9)."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("import http.server", True),
            ("from http.server import BaseHTTPRequestHandler", True),
            ("from http import client", True),
            ("import http.client as hc", True),
            ("import socketserver", True),
            ("import urllib.request", True),
            ("from urllib import request", True),
            ("import httpx", True),
            ("def f():\n    import socket\n", True),
            ("import http", True),
            ("import urllib", True),
            ("from urllib.parse import urlsplit", False),
            ("from http import HTTPStatus", False),
            ("from scripts.login_check import FrontendStandIn", False),
            ("import html", False),
        ],
    )
    def test_forwarding_import_detector(self, source: str, expected: bool) -> None:
        assert imports_forwarding_code(source) is expected

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("class H(BaseHTTPRequestHandler):\n    pass\n", ["H"]),
            ("class H(server.BaseHTTPRequestHandler):\n    pass\n", ["H"]),
            ("class S(ThreadingHTTPServer):\n    pass\n", ["S"]),
            ("class T(object):\n    pass\n", []),
        ],
    )
    def test_server_class_detector(self, source: str, expected: list[str]) -> None:
        assert server_classes(source) == expected

    def test_script_uses_the_login_check_stand_in(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")

        assert imports_stand_in_from_login_check(source)
        assert not imports_forwarding_code(source)
        assert server_classes(source) == []


class TestBoundaries:
    """점검 스크립트는 띄운 서버를 바깥에서 보며, 브라우저를 조종하지 않고, 검사와 CI에서 돌지
    않는다(ADR-026, ADR-031)."""

    def test_script_does_not_import_app_or_drive_a_browser(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")

        assert not imports_any(source, ("app",))
        assert not imports_any(source, BROWSER_MODULES)

    def test_check_and_ci_do_not_run_script(self) -> None:
        workflows = sorted(WORKFLOWS.glob("*.y*ml"))
        assert workflows, "워크플로 파일을 찾지 못했다"
        for path in [CHECK_SCRIPT, *workflows]:
            assert "spotify_check" not in path.read_text(encoding="utf-8"), path


# --- TC-6.9.2: 출력 ---------------------------------------------------------------------------


def secrets_in(text: str) -> list[str]:
    return [secret for secret in SECRETS if secret in text]


class TestOutput:
    """TC-6.9.2. 터미널의 줄과 화면에 토큰, 쿠키, state, 인가 코드의 값이 없다."""

    def test_token_and_cookie_values_are_not_printed(self, check: Check) -> None:
        check.backend.answers[("POST", TOKEN_PATH)] = json_answer(
            200,
            {"access_token": ACCESS_TOKEN, "expires_at": EXPIRES_AT},
            (
                f"diegesis_session={SESSION_COOKIE_VALUE}; HttpOnly; SameSite=Lax; Path=/",
                f"diegesis_spotify_state={STATE_COOKIE_VALUE}; HttpOnly; Path=/api/spotify",
            ),
        )
        check.backend.answers[("POST", CONNECT_PATH)] = json_answer(
            200,
            {
                "authorization_url": "https://accounts.spotify.com/authorize?client_id="
                f"0123456789abcdef0123456789abcdef&state={STATE_QUERY_VALUE}"
            },
            (f"diegesis_spotify_state={STATE_COOKIE_VALUE}.u; HttpOnly; Path=/api/spotify",),
        )
        cookie = f"diegesis_session={REQUEST_SESSION_VALUE}"
        post = [("Host", "127.0.0.1:5173"), ("Origin", FRONTEND_URL), ("Cookie", cookie)]

        connect = send(check.port, "POST", CONNECT_PATH, post)
        token = send(check.port, "POST", TOKEN_PATH, post)
        callback = send(
            check.port,
            "GET",
            f"{CALLBACK_PATH}?code={CODE_VALUE}&state={STATE_QUERY_VALUE}",
            [("Host", "127.0.0.1:5173"), ("Cookie", f"{cookie}; x={REQUEST_STATE_VALUE}")],
        )
        pages = [check.page("/"), check.page("/?spotify=connected")]

        # 대역 서버는 백엔드의 응답을 그대로 돌려줬다. 값이 없는 것은 줄과 화면 쪽의 일이다.
        assert ACCESS_TOKEN in token.body.decode("utf-8")
        assert (connect.status, token.status, callback.status) == (200, 200, 302)
        # 요청 하나에 줄 하나다. 화면 둘도 대역 서버를 지난다.
        assert len(check.lines) == 5
        output = "\n".join(check.lines)
        assert secrets_in(output) == []
        assert secrets_in("\n".join(pages)) == []
        [token_line] = [line for line in check.lines if TOKEN_PATH in line]
        assert "200" in token_line
        assert EXPIRES_AT in token_line
        [connect_line] = [line for line in check.lines if CONNECT_PATH in line]
        assert "200" in connect_line
        assert "authorization_url" not in connect_line
        [callback_line] = [line for line in check.lines if CALLBACK_PATH in line]
        assert "302" in callback_line
        # 콜백이 돌려보낸 spotify의 값은 줄에 넣지 않는다. 그 값은 화면이 보여 준다.
        assert "connected" not in output

    def test_error_code_and_status_are_printed(self, check: Check) -> None:
        check.backend.answers[("POST", TOKEN_PATH)] = json_answer(
            404,
            {
                "code": "SPOTIFY_NOT_CONNECTED",
                "message": NOT_CONNECTED_MESSAGE,
                "detail": None,
            },
        )
        check.backend.answers[("DELETE", CONNECTION_PATH)] = Answer(204, [])
        post = [
            ("Host", "127.0.0.1:5173"),
            ("Origin", FRONTEND_URL),
            ("Cookie", f"diegesis_session={REQUEST_SESSION_VALUE}"),
        ]

        deleted = send(check.port, "DELETE", CONNECTION_PATH, post)
        token = send(check.port, "POST", TOKEN_PATH, post)

        assert (deleted.status, token.status) == (204, 404)
        [delete_line] = [line for line in check.lines if CONNECTION_PATH in line]
        [token_line] = [line for line in check.lines if TOKEN_PATH in line]
        assert "DELETE" in delete_line
        assert "204" in delete_line
        assert "404" in token_line
        assert "SPOTIFY_NOT_CONNECTED" in token_line
        # 본문의 다른 필드는 보여 주지 않는다.
        assert NOT_CONNECTED_MESSAGE not in "\n".join(check.lines)
        assert secrets_in("\n".join(check.lines)) == []


def exchange(
    method: str,
    target: str,
    status: int,
    body: dict[str, object] | None = None,
) -> Exchange:
    return Exchange(
        at=datetime(2026, 12, 8, 7, 28, 7, tzinfo=UTC),
        method=method,
        target=target,
        navigation=False,
        sent=(),
        status=status,
        set_cookies=(),
        body=body,
    )


class TestExchangeLine:
    """`exchange_line`은 메서드, 경로, 상태 코드와 본문의 두 값(`expires_at`, `code`)만 담는다."""

    def test_token_line_has_status_and_expiry_but_not_the_token(self) -> None:
        line = exchange_line(
            exchange(
                "POST",
                TOKEN_PATH,
                200,
                {"access_token": ACCESS_TOKEN, "expires_at": EXPIRES_AT},
            )
        )

        assert "POST" in line
        assert TOKEN_PATH in line
        assert "200" in line
        assert EXPIRES_AT in line
        assert ACCESS_TOKEN not in line
        assert "access_token" not in line

    def test_error_line_has_code_but_not_other_fields(self) -> None:
        line = exchange_line(
            exchange(
                "POST",
                TOKEN_PATH,
                401,
                {"code": "NOT_AUTHENTICATED", "message": NOT_CONNECTED_MESSAGE, "detail": None},
            )
        )

        assert "401" in line
        assert "NOT_AUTHENTICATED" in line
        assert NOT_CONNECTED_MESSAGE not in line
        assert "detail" not in line

    def test_bad_gateway_line_has_code(self) -> None:
        line = exchange_line(exchange("POST", TOKEN_PATH, 502, {"code": "BAD_GATEWAY"}))
        assert "502" in line
        assert "BAD_GATEWAY" in line

    def test_connect_line_does_not_show_the_authorization_url(self) -> None:
        url = f"https://accounts.spotify.com/authorize?state={STATE_QUERY_VALUE}"
        line = exchange_line(exchange("POST", CONNECT_PATH, 200, {"authorization_url": url}))

        assert "200" in line
        assert STATE_QUERY_VALUE not in line
        assert "authorization_url" not in line

    @pytest.mark.parametrize(
        "body",
        [
            None,
            {},
            {"expires_at": 1765178887},
            {"expires_at": None},
            {"expires_at": ["2026-12-08T08:28:07Z"]},
        ],
    )
    def test_token_line_without_a_text_expiry_adds_nothing(
        self, body: dict[str, object] | None
    ) -> None:
        line = exchange_line(exchange("POST", TOKEN_PATH, 200, body))

        assert line == exchange_line(exchange("POST", TOKEN_PATH, 200))
        assert "200" in line
        assert EXPIRES_AT not in line

    @pytest.mark.parametrize("body", [None, {}, {"code": 404}, {"code": None}])
    def test_error_line_without_a_text_code_adds_nothing(
        self, body: dict[str, object] | None
    ) -> None:
        line = exchange_line(exchange("POST", TOKEN_PATH, 404, body))

        assert line == exchange_line(exchange("POST", TOKEN_PATH, 404))
        assert "404" in line

    def test_expiry_is_read_only_from_the_token_response(self) -> None:
        line = exchange_line(exchange("POST", CONNECT_PATH, 200, {"expires_at": EXPIRES_AT}))
        assert EXPIRES_AT not in line

    def test_code_is_read_only_from_an_error_response(self) -> None:
        line = exchange_line(exchange("POST", TOKEN_PATH, 200, {"code": "SPOTIFY_NOT_CONNECTED"}))
        assert "SPOTIFY_NOT_CONNECTED" not in line

    def test_page_line_leaves_out_the_query(self) -> None:
        line = exchange_line(exchange("GET", "/?spotify=connected", 200))

        assert line.startswith("GET /")
        assert "200" in line
        assert "connected" not in line
        assert "?" not in line

    def test_line_is_not_the_repr_of_the_exchange(self) -> None:
        recorded = exchange("POST", TOKEN_PATH, 200, {"access_token": ACCESS_TOKEN})
        line = exchange_line(recorded)

        assert line != repr(recorded)
        assert "Exchange(" not in line
        assert ACCESS_TOKEN not in line
