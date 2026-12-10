"""로컬 로그인 점검 스크립트.

백엔드 담당자가 프론트엔드 레포 없이, 로컬에서 실제 Google 계정으로 로그인과 로그아웃을 끝까지
확인하는 도구다(docs/ADR.md의 ADR-026과 ADR-031, docs/backlog/epic-1/E1-login-allowlist.md의 S1.7).

## 실행 방법

### 로컬 모드

compose로 서버를 띄우고, 허용 목록에 계정 A를 `user`로 넣은 뒤 실행한다.

    uv run python scripts/login_check.py --allowed-email <허용 목록에 넣은 계정 A> \
        --denied-email <허용 목록에 없는 계정 B>

`FRONTEND_URL`, `API_PORT`, `DB_PORT`는 compose와 같은 방법으로 정한다. 환경변수가 있으면 그것을,
없으면 레포 최상위의 `.env.local`을, 그것도 없으면 compose의 기본값을 쓴다. compose도 서버를
`docker compose --env-file .env.local ...`로 띄우면 같은 파일을 읽는다(ADR-034). 대역 서버는 서버가
쓰는 것과 같은 `FRONTEND_URL`에 떠야 하기 때문이다(E1 T1.7.3).

### 운영 모드

`--prod`를 주면 운영의 백엔드(Cloud Run)와 데이터베이스(Neon)를 상대로 같은 점검을 한다(ADR-035).
대역 서버는 이 컴퓨터의 `https://localhost:5173`에서 HTTPS로 받고, `/api` 요청을 운영의 백엔드로
HTTPS로 넘긴다. 운영 모드에는 다음이 필요하다.

- 값을 채운 `.env.prod`. `FRONTEND_URL`은 `https://localhost:5173`이고, 그 값과 Google 클라이언트의
  값을 `uv run python -m scripts.prod_env`로 운영에 반영해 두었어야 한다.
- 운영의 Google OAuth 클라이언트(Google 콘솔)에 돌아올 주소로 등록한
  `https://localhost:5173/api/auth/google/callback`
- mkcert로 만든 `localhost`의 인증서와 개인 키. 개인 키를 커밋하지 않도록 레포 밖의
  `~/.diegesis-tls`에 만든다. `mkcert -install`로 이 컴퓨터와 브라우저가
  mkcert의 CA를 믿게 한 뒤, `mkdir -p ~/.diegesis-tls`와
  `(cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)`로 `localhost+1.pem`과
  `localhost+1-key.pem`을 만든다.
- 운영의 허용 목록에 `user`로 넣은 계정 A와, 넣지 않은 계정 B

    uv run python scripts/login_check.py --prod \
        --backend-url https://<서비스 주소>.run.app \
        --tls-cert ~/.diegesis-tls/localhost+1.pem --tls-key ~/.diegesis-tls/localhost+1-key.pem \
        --allowed-email <운영의 허용 목록에 넣은 계정 A> --denied-email <허용 목록에 없는 계정 B>

운영 모드는 환경변수와 `.env.local`을 보지 않고, `--env-file`의 파일(기본값은 레포 최상위의
`.env.prod`)에서 `FRONTEND_URL`, `DATABASE_URL`, `LOGIN_SESSION_TTL_HOURS`를 읽는다. 로컬의 셸에
남은 값이 운영의 값을 덮으면 운영의 서버와 다른 주소에 대역 서버가 뜨기 때문이다. `FRONTEND_URL`은
`https://localhost:포트`나 `https://127.0.0.1:포트`여야 하고, 백엔드의 주소는 https여야 한다. 판정은
로컬의 표와 같되, `diegesis_session`과 로그인 시작이 심은 `diegesis_oauth_state`에 `Secure`가 붙어야
하고, `expires_at`은 `.env.prod`의 수명(없으면 336시간)으로 본다. 점검 전 확인이 보여 주는 고치는
방법은 compose 대신 운영의 방법(`.env.prod`와 `scripts/prod_env.py`, Neon 콘솔)이다.

## 사람이 하는 일

스크립트는 브라우저를 열거나 조종하지 않는다(ADR-031). 사람은 평소 쓰는 브라우저에서 점검마다 새
게스트 창을 열고, 터미널의 안내에 따라 대역 서버의 화면(`FRONTEND_URL/`)에서 버튼을 누르고, Google
화면에서 안내받은 계정을 고른다. 스크립트는 비밀번호를 받지 않는다. 그리고 시점마다 출력된 상태를
docs/backlog/epic-1/testcase.md의 "로컬 로그인 점검의 테이블 상태"와 대조한다. 스크립트도 같은
표로 판정해서, 다른 것을 끝에 모아 보여 준다. 다만 `display_name`이 계정 A의 Google 이름인지는
스크립트가 알 수 없으므로, 그 칸은 사람이 출력을 보고 대조한다.

## 브라우저의 상태를 보는 방법

브라우저가 받은 응답과 보낸 요청은 모두 대역 서버를 지난다. 대역 서버는 요청과 응답 하나마다
`Exchange`를 하나 기록하고, `BrowserWatch`가 그것으로 브라우저를 따라간다.

- 주소는 브라우저가 마지막으로 연 화면(`/api` 밖의 경로)이다.
- 쿠키와 그 속성은 백엔드가 보낸 `Set-Cookie`를 브라우저처럼 이름과 경로로 쌓아 센다(`CookieJar`).
- 게스트 창의 화면 이동과 `/api` 요청에 붙은 `Cookie`가 그 셈과 다르면 표와 다른 것으로
  보고한다. 브라우저의 쿠키 저장소를 직접 읽지 못하므로, 브라우저가 쿠키를 받아들이지 않은 경우를
  이것으로 잡는다. 그 밖의 요청(다른 창의 탭이 보낸 아이콘이나 끈 Vite의 재연결 요청 같은 것)에
  붙은 `Cookie`는 대조하지 않는다(ADR-032).

## 종료 코드

- 0: 스크립트가 판정하는 칸이 모든 시점에서 표와 같다. `display_name`이 Google 이름인지는 사람이
  본다.
- 1: 표와 다른 것이 있다. 끝에 모아 보여 준다.
- 2: 명령의 인자가 잘못됐다.
- 3: 점검을 시작하기 전의 확인(서버, Google 설정, 점검 전의 테이블 상태, 포트)이 어긋났다.
  점검을 시작하지 않고, 어긋난 것과 고치는 방법을 보여 준다. 상태를 맞추는 SQL은 보여 주기만 한다.
- 4: 점검을 끝내지 못했다. 안내한 요청이 기다리는 시간 안에 대역 서버를 지나가지 않았거나,
  데이터베이스에 닿지 못했다. 그때까지 표와 다른 것이 있었으면 그것도 보여 준다.

## 지키는 것

- 사람이 phase의 MANUAL 점검에서 실행한다. 실제 Google 계정과 사람의 입력이 필요하므로
  `scripts/check.sh`와 CI에서는 실행하지 않는다. 검사가 확인하는 것은 Google 없이 확인할 수 있는
  부분(대역 서버와 그 기록, 브라우저를 따라가는 셈, 점검 전 확인, 표와의 대조, 출력)뿐이며, 그
  테스트는 `tests/infra/test_login_check*.py`에 있다. 그래서 판정과 출력은 대역 서버와
  데이터베이스에서 떼어 낸 순수 함수로 두고, 점검을 진행하는 부분은 그 함수들을 부르는 얇은 층으로
  둔다.
- 개발용 데이터베이스와 운영의 데이터베이스를 읽기 전용 트랜잭션으로만 읽는다. 개발자의 데이터와
  운영의 데이터를 지우거나 바꾸지 않는다.
- 데이터베이스의 주소(`DATABASE_URL`)는 출력하지 않는다. 운영의 주소에는 사용자 이름과 비밀번호가
  들어 있으므로, 출력에는 호스트 이름만 쓰고 예외는 이름만 쓴다.
- 운영 모드도 같은 규칙을 지킨다. Neon을 읽기 전용 트랜잭션으로만 읽고, 쿠키의 값과 운영의 자격
  증명(`DATABASE_URL`, 대역 서버의 개인 키 파일의 내용)을 출력하지 않으며, 검사와 CI에서 실행하지
  않는다. 브라우저를 자동화하지 않는 것, 게스트 창, 기록한 뒤 응답하는 것도 로컬 모드와 같다.
- 운영 모드의 대역 서버와 점검 전 확인은 백엔드의 인증서와 호스트 이름을 확인하고, 확인하지 못하면
  넘기지 않는다(대역 서버는 502, 점검 전 확인은 닿지 못함). 믿을 수 없는 서버로 브라우저의 쿠키를
  넘기면 안 되기 때문이다. 인증서의 확인을 끄는 옵션은 두지 않는다.
- 브라우저를 자동화하는 도구를 쓰지 않고, 사람이 연 브라우저에 연결하지도 않는다. Google은 자동화로
  조종되는 브라우저의 로그인을 막는다(ADR-031).
- 쿠키의 값은 헤더를 읽는 자리에서 바로 SHA-256으로 바꾸고, 값 자체는 어디에도 담지 않는다. 쿠키의
  값과 `token_hash`의 값은 출력하지 않으며, `token_hash`는 쿠키 값의 SHA-256과 같은지만 출력한다.
  로그인 결과 처리의 쿼리(Google의 code와 state)도 기록하지 않는다.

이 파일은 `app/`을 import하지 않는다. 점검 스크립트는 compose로 띄운 서버(운영 모드에서는 Cloud
Run의 서버)를 바깥에서 보는 도구다. 서버의 코드를 끌어오면 서버를 거치지 않은 것을 확인하게 된다.

## 프론트엔드 대역 서버

`FrontendStandIn`은 프론트엔드의 개발 서버(Vite)를 흉내 낸다. `FRONTEND_URL`의 주소에서 요청을
받아, `/api`로 시작하는 요청은 백엔드로 넘기고 그 밖의 경로에는 대역의 화면을 낸다. 화면에는 지금의
주소와, 프론트엔드가 하는 일을 대신하는 세 버튼(Google로 로그인, 내 정보 확인, 로그아웃)이 있다.
로컬 모드에서는 HTTP로 받아 http의 백엔드로 넘기고, 운영 모드에서는 mkcert의 인증서로 HTTPS로 받아
https의 백엔드로 넘긴다. 백엔드로 넘길 때 하는 일은 다음과 같다.

- `Host`는 백엔드의 `호스트[:포트]`로 바꾸며, 기본 포트(http의 80, https의 443)이면 포트를 붙이지
  않는다. 프론트엔드의 개발 서버가 `changeOrigin: true`로 하는 일이다(ADR-025). 그래서 돌아올 주소를
  요청의 Host로 만드는 결함이 로컬에서도 드러난다(ADR-026).
- `Origin`, `Referer`, `Cookie`를 포함한 나머지 헤더와 메서드, 경로와 쿼리, 본문은 그대로 넘긴다.
  백엔드의 출처 확인과 로그인 상태가 이 값을 본다. 연결 하나에만 해당하는 hop-by-hop 헤더만 뺀다.
- 백엔드의 응답은 리디렉션을 따라가지 않고 상태 코드, 헤더, 본문을 그대로 돌려준다. `Set-Cookie`가
  여러 개면 하나로 합치지 않고 각각 따로 돌려준다. 로그인 결과 처리는 `diegesis_oauth_state`를
  지우는 것과 로그인 상태의 쿠키를 심는 것을 함께 보내므로, 합치거나 하나를 빠뜨리면 브라우저의
  상태가 실제 프론트엔드와 달라진다.

백엔드와는 `http.client`로 통신한다(https의 백엔드는 `HTTPSConnection`). `http.client`는
리디렉션을 따라가지 않고, 응답 헤더를 받은 그대로(같은 이름이 여러 번 와도 따로따로) 돌려준다.

운영 모드의 HTTPS는 다음과 같이 다룬다.

- https의 백엔드로는 `ssl.create_default_context()`로 인증서와 호스트 이름을 확인하며 넘긴다.
  확인하지 못하면 요청을 한 바이트도 보내지 않고 502와 이유를 돌려주며, 그 요청과 응답도 기록한다.
- HTTPS로 받을 때 TLS 핸드셰이크는 연결마다의 스레드에서 한다. 연결을 받는 루프에서 하면 브라우저가
  미리 열어 두고 아무것도 보내지 않는 연결 하나가 대역 서버 전체를 멈추기 때문이다. 핸드셰이크가
  실패하거나 제한 시간이 지나면 그 연결만 닫는다.
"""

import argparse
import asyncio
import contextlib
import hashlib
import html
import http.client
import itertools
import json
import os
import socket
import ssl
import sys
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

# 이 접두사로 시작하는 경로를 백엔드로 넘긴다. 프론트엔드의 개발 서버의 proxy 설정과 같은 꼴이다.
API_PREFIX = "/api"

# 대역의 화면이 부르는 경로와 점검이 기다리는 경로. docs/API.md 4.2절과 4.3절의 엔드포인트다.
HEALTH_PATH = "/api/health"
LOGIN_PATH = "/api/auth/google/login"
CALLBACK_PATH = "/api/auth/google/callback"
ME_PATH = "/api/me"
LOGOUT_PATH = "/api/auth/logout"

# 연결 하나에만 해당하는 헤더(RFC 9110 7.6.1). 대역 서버는 백엔드와 연결을 따로 맺으므로 넘기지
# 않는다. `Connection` 헤더에 이름이 적힌 헤더도 함께 뺀다.
HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)

# 로그인 결과 처리는 백엔드가 Google과 `code`를 교환한 뒤에 응답한다. 그 교환의 타임아웃(10초)보다
# 넉넉하게 기다린다.
BACKEND_TIMEOUT_SECONDS = 30

# 요청을 받는 스레드가 멈추라는 신호를 확인하는 간격. stop()이 이만큼 안에 돌아온다.
SHUTDOWN_POLL_SECONDS = 0.05

# HTTPS로 받는 대역 서버가 연결 하나의 TLS 핸드셰이크를 기다리는 시간의 상한. 브라우저가 미리 열어
# 두고 쓰지 않는 연결은 이만큼 지나면 닫는다. 핸드셰이크는 연결마다의 스레드에서 하므로, 기다리는
# 동안에도 다른 연결의 요청을 받는다.
TLS_HANDSHAKE_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class _Backend:
    url: str
    https: bool
    host: str
    port: int
    # 넘기는 요청의 Host. 백엔드의 `호스트[:포트]`이며, 기본 포트(http의 80, https의 443)이면
    # 포트를 붙이지 않는다. 브라우저와 프론트엔드의 개발 서버가 Host를 적는 모양이다.
    host_header: str

    @classmethod
    def parse(cls, url: str, *, https: bool = False) -> Self:
        """`http://호스트:포트`(https이면 `https://호스트[:포트]`) 꼴의 주소만 받는다.

        어느 스킴을 받을지는 대역 서버를 만드는 쪽이 정한다(로컬 모드는 http만, 운영 모드는
        https만). 다른 스킴이거나 경로, 쿼리, 사용자 정보가 붙으면 거절한다.
        """
        scheme, default_port = ("https", 443) if https else ("http", 80)
        parts = urlsplit(url)
        if (
            parts.scheme != scheme
            or not parts.hostname
            or parts.username is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError(f"backend_url은 {scheme}://호스트:포트 꼴이어야 한다: {url!r}")
        host_header = parts.netloc
        if parts.port == default_port:
            host_header = host_header.rsplit(":", 1)[0]
        return cls(
            url=url,
            https=https,
            host=parts.hostname,
            port=parts.port or default_port,
            host_header=host_header,
        )


def _verifying_context() -> ssl.SSLContext:
    """백엔드에 HTTPS로 보낼 때의 기본 컨텍스트. 이 컴퓨터가 믿는 CA로 인증서를 확인하고, 주소의
    호스트 이름이 인증서에 있는지 확인한다.

    http.client에 맡기지 않고 직접 만든다. 맡기면 바꿔 끼울 수 있는
    `ssl._create_default_https_context`를 따르기 때문이다. 확인을 끄는 길은 두지 않는다. 믿을 수
    없는 서버로 브라우저의 쿠키를 넘기면 안 된다(ADR-035).
    """
    return ssl.create_default_context()


def _dropped_headers(connection_values: list[str]) -> frozenset[str]:
    """넘기지 않을 헤더 이름(소문자). hop-by-hop 헤더와 `Connection`에 적힌 이름이다."""
    listed = {token.strip().lower() for value in connection_values for token in value.split(",")}
    return HOP_BY_HOP_HEADERS | {name for name in listed if name}


def _may_have_body(method: str, status: int) -> bool:
    return method != "HEAD" and not (100 <= status < 200 or status in (204, 304))


# --- 대역 서버가 본 것 -----------------------------------------------------------------------
#
# 점검 스크립트는 브라우저를 조종하지 않는다(ADR-031). 브라우저가 받은 응답과 보낸 요청은 모두
# 대역 서버를 지나므로, 대역 서버가 요청과 응답 하나마다 Exchange를 하나 기록하고 점검 스크립트가
# 그것으로 브라우저를 따라간다. 쿠키의 값은 헤더를 읽는 자리에서 바로 SHA-256으로 바꾼다.


def sha256_hex(value: str) -> str:
    """서버가 token_hash를 만드는 방법(SHA-256의 16진수 소문자)과 같다."""
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class SentCookie:
    """브라우저가 요청에 붙인 쿠키 하나. 값은 담지 않고 SHA-256만 담는다(repr에도 넣지 않는다)."""

    name: str
    value_sha256: str = field(repr=False)


@dataclass(frozen=True)
class SetCookie:
    """백엔드가 응답에 담은 `Set-Cookie` 하나.

    값은 SHA-256만 담는다(repr에도 넣지 않는다). 읽지 못한 속성은 없는 것으로 둔다.
    """

    name: str
    value_sha256: str = field(repr=False)
    path: str | None
    http_only: bool
    secure: bool
    same_site: str
    max_age: int | None
    expires: datetime | None


@dataclass(frozen=True)
class Exchange:
    """대역 서버를 지난 요청 하나와 그 응답."""

    # 대역 서버가 응답을 돌려주기 직전의 시각.
    at: datetime
    method: str
    # `request_target`을 거친 요청의 대상. `/api` 아래는 쿼리를 담지 않는다.
    target: str
    # 브라우저가 화면을 옮긴 요청인가(`is_navigation`). 화면 안의 fetch는 아니다.
    navigation: bool
    sent: tuple[SentCookie, ...]
    status: int
    set_cookies: tuple[SetCookie, ...]
    # 응답의 본문이 JSON 객체일 때만 담는다. `GET /api/me`의 응답을 판정하려고 담는다.
    body: dict[str, object] | None
    # 대역 서버가 이 요청을 받은 순번과 이 기록을 남긴 순번. 두 순번은 대역 서버의 카운터 하나에서
    # 나온다. 그래서 브라우저가 이 요청을 보낼 때 이미 받은 응답은 received보다 작은 recorded를
    # 가진다. 대역 서버를 거치지 않고 만든 기록에는 없다(None). 그때는 기록된 차례대로 보낸 것으로
    # 본다.
    received: int | None = None
    recorded: int | None = None


def parse_cookie_header(value: str | None) -> tuple[SentCookie, ...]:
    """요청의 `Cookie` 헤더. `=`이 없는 조각은 쿠키가 아니므로 건너뛴다."""
    cookies: list[SentCookie] = []
    for part in (value or "").split(";"):
        name, separator, cookie_value = part.strip().partition("=")
        if separator and name.strip():
            cookies.append(SentCookie(name.strip(), sha256_hex(cookie_value.strip())))
    return tuple(cookies)


_SAME_SITE = {"lax": "Lax", "strict": "Strict", "none": "None"}


def parse_set_cookie(header: str) -> SetCookie:
    """응답의 `Set-Cookie` 하나(RFC 6265 5.2). 속성의 이름은 대소문자를 가리지 않는다."""
    pair, *attributes = header.split(";")
    name, _, value = pair.partition("=")
    path: str | None = None
    http_only = secure = False
    same_site = ""
    max_age: int | None = None
    expires: datetime | None = None
    for attribute in attributes:
        key, _, raw = attribute.partition("=")
        key, raw = key.strip().lower(), raw.strip()
        if key == "path":
            # `/`로 시작하지 않는 Path는 없는 것으로 본다. 그때는 요청의 기본 경로를 쓴다.
            path = raw if raw.startswith("/") else None
        elif key == "httponly":
            http_only = True
        elif key == "secure":
            secure = True
        elif key == "samesite":
            same_site = _SAME_SITE.get(raw.lower(), raw)
        elif key == "max-age":
            with contextlib.suppress(ValueError):
                max_age = int(raw)
        elif key == "expires":
            with contextlib.suppress(TypeError, ValueError):
                parsed = parsedate_to_datetime(raw)
                expires = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return SetCookie(
        name=name.strip(),
        value_sha256=sha256_hex(value.strip()),
        path=path,
        http_only=http_only,
        secure=secure,
        same_site=same_site,
        max_age=max_age,
        expires=expires,
    )


def _is_api(target: str) -> bool:
    """대역 서버가 백엔드로 넘기는 요청의 대상(또는 주소)인가. 경로가 `/api`로 시작하면 그렇다.

    넘기는 판정과, 기록과 출력에서 쿼리를 빼는 판정이 모두 이 함수 하나를 쓴다. 둘이 다르면 백엔드로
    넘기면서 쿼리를 기록하는 틈이 생긴다(3차 리뷰 SEC-1).
    """
    return urlsplit(target).path.startswith(API_PREFIX)


def request_target(raw: str) -> str:
    """기록할 요청의 대상. `/api` 아래는 경로만 담는다.

    로그인 결과 처리의 쿼리에는 Google의 `code`와 `state`가 있다. 화면의 주소는 쿼리까지 담는다.
    점검 2는 `/login?error=NOT_ALLOWED`를 본다.
    """
    return urlsplit(raw).path if _is_api(raw) else raw


def is_navigation(sec_fetch_dest: str | None, accept: str | None) -> bool:
    """브라우저가 화면을 옮긴 요청인가.

    `Sec-Fetch-Dest`를 보고, 그것을 보내지 않는 브라우저는 `Accept`에 text/html이 있는지로 가른다.
    """
    if sec_fetch_dest is not None:
        return sec_fetch_dest == "document"
    return accept is not None and "text/html" in accept


def _json_object(content_type: str | None, content: bytes) -> dict[str, object] | None:
    if (content_type or "").split(";")[0].strip().lower() != "application/json":
        return None
    try:
        body = json.loads(content)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


# 대역의 화면. 사람이 터미널의 안내에 따라 버튼을 누른다(ADR-031). 로그인은 프론트엔드처럼 화면을
# 로그인 시작 주소로 옮기고, 나머지는 쿠키를 붙이는 fetch로 부른다. 로그아웃 버튼은 로그아웃한 뒤 내
# 정보를 한 번 더 확인한다(표의 "로그아웃 후").
_PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>프론트엔드 대역</title></head>
<body>
<h1>프론트엔드 대역</h1>
<p>로컬 로그인 점검의 화면입니다. 터미널의 안내에 따라 버튼을 누릅니다.</p>
<p>지금 주소: <code id="address">__ADDRESS__</code></p>
<p><a id="login" href="__LOGIN__">Google로 로그인</a></p>
<p><button id="me" type="button">내 정보 확인</button>
<button id="logout" type="button">로그아웃</button></p>
<pre id="result"></pre>
<script>
const $ = (id) => document.getElementById(id);
async function call(method, path) {
  try {
    const response = await fetch(path, { method, credentials: 'include' });
    $("result").textContent += `${method} ${path} → ${response.status}\\n`;
  } catch (error) {
    $("result").textContent += `${method} ${path} → 보내지 못함\\n`;
  }
}
$("me").onclick = () => call('GET', '__ME__');
$("logout").onclick = () => call('POST', '__LOGOUT__').then(() => call('GET', '__ME__'));
</script>
</body></html>
"""


def _stand_in_page(address: str) -> str:
    page = _PAGE.replace("__LOGIN__", LOGIN_PATH).replace("__ME__", ME_PATH)
    # 주소는 마지막에 넣는다. 주소에 든 글자가 다른 자리표시로 읽히지 않게 하기 위해서다.
    return page.replace("__LOGOUT__", LOGOUT_PATH).replace("__ADDRESS__", html.escape(address))


class _StandInServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        backend: _Backend,
        observe: Callable[[Exchange], None] | None,
        *,
        tls: ssl.SSLContext | None,
        backend_tls: ssl.SSLContext | None,
        page: Callable[[str], str] = _stand_in_page,
    ) -> None:
        super().__init__(address, _StandInHandler)
        self.backend = backend
        self.observe = observe
        # `/api` 밖의 경로에 낼 화면. 요청의 경로와 쿼리를 받아 HTML을 돌려준다.
        self.page = page
        # 서버 쪽 TLS 설정. 있으면 HTTPS로, 없으면 HTTP로 받는다.
        self.tls = tls
        # https의 백엔드로 넘길 때 백엔드의 인증서를 확인하는 클라이언트 쪽 컨텍스트.
        self.backend_tls = backend_tls
        # 요청을 받은 순번과 기록을 남긴 순번을 매기는 카운터. 요청은 스레드마다 따로 받는다.
        self._ticks = itertools.count(1)
        self._lock = threading.Lock()

    def tick(self) -> int:
        with self._lock:
            return next(self._ticks)

    def record(self, make: Callable[[int], Exchange]) -> None:
        """기록의 순번을 매겨 observe에 넘긴다. 순번을 매기는 것과 넘기는 것을 한 번에 해서, 넘기는
        차례가 순번의 차례와 같게 한다."""
        if self.observe is None:
            return
        with self._lock:
            self.observe(make(next(self._ticks)))

    def finish_request(
        self, request: socket.socket | tuple[bytes, socket.socket], client_address: Any
    ) -> None:
        """연결 하나를 처리한다. ThreadingMixIn이 연결마다의 스레드에서 부른다.

        HTTPS로 받으면 TLS 핸드셰이크를 여기서 한다. 연결을 받는 루프(get_request)에서 하면,
        브라우저가 미리 열어 두고 아무것도 보내지 않는 연결 하나가 그 루프를 붙잡아 대역 서버 전체가
        멈춘다. 표준 라이브러리의 HTTPSServer가 그렇게 하므로 쓰지 않는다. 핸드셰이크가 실패하거나
        제한 시간이 지나면 그 연결만 닫으며, 그 연결은 기록하지도 백엔드로 넘기지도 않는다.
        """
        if self.tls is None:
            super().finish_request(request, client_address)
            return
        assert isinstance(request, socket.socket)
        request.settimeout(TLS_HANDSHAKE_TIMEOUT_SECONDS)
        try:
            connection = self.tls.wrap_socket(request, server_side=True)
        except OSError:
            # 실패한 핸드셰이크의 소켓은 wrap_socket이 닫았다. ssl.SSLError도 OSError다.
            return
        try:
            # 핸드셰이크 뒤에는 HTTP로 받을 때처럼 제한 시간 없이 요청을 읽는다.
            connection.settimeout(None)
            super().finish_request(connection, client_address)
        finally:
            self.shutdown_request(connection)


class _StandInHandler(BaseHTTPRequestHandler):
    def _handle(self) -> None:
        server = self.server
        assert isinstance(server, _StandInServer)
        self._received = server.tick()
        if _is_api(self.path):
            self._forward()
        else:
            self._page()

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _handle

    def log_message(self, format: str, *args: Any) -> None:
        # 요청 줄을 찍지 않는다. 로그인 결과 처리의 요청 줄에는 Google의 `code`와 `state`가 있다.
        return

    def _record(
        self,
        status: int,
        set_cookies: Sequence[str] = (),
        body: dict[str, object] | None = None,
    ) -> None:
        """이 요청과 그 응답을 기록한다. 응답을 돌려주기 전에 부른다.

        응답을 받은 브라우저는 곧바로 다음 요청(결과 처리 뒤의 화면 등)을 보낸다. 그 요청은 다른
        스레드가 받으므로, 응답을 돌려준 뒤에 기록하면 다음 요청이 먼저 기록될 수 있다.
        """
        server = self.server
        assert isinstance(server, _StandInServer)
        server.record(
            lambda recorded: Exchange(
                at=datetime.now(UTC),
                method=self.command,
                target=request_target(self.path),
                navigation=is_navigation(
                    self.headers.get("Sec-Fetch-Dest"), self.headers.get("Accept")
                ),
                sent=parse_cookie_header("; ".join(self.headers.get_all("Cookie") or [])),
                status=status,
                set_cookies=tuple(parse_set_cookie(value) for value in set_cookies),
                body=body,
                received=self._received,
                recorded=recorded,
            )
        )

    def _forward(self) -> None:
        server = self.server
        assert isinstance(server, _StandInServer)
        backend = server.backend

        # 본문은 Content-Length만큼 읽는다. 다른 방식으로 온 본문을 빈 본문으로 넘기지 않는다.
        if "Transfer-Encoding" in self.headers:
            self._plain(411, "대역 서버는 Content-Length가 있는 요청 본문만 넘긴다.")
            return
        length = self.headers.get("Content-Length")
        try:
            body = self.rfile.read(int(length)) if length is not None else None
        except ValueError:
            self._plain(400, f"Content-Length를 읽지 못했다: {length!r}")
            return

        dropped = _dropped_headers(self.headers.get_all("Connection") or [])
        conn: http.client.HTTPConnection
        if backend.https:
            # 연결할 때 백엔드의 인증서와 호스트 이름을 확인한다. 확인하지 못하면 요청을 한 바이트도
            # 보내지 않는다.
            conn = http.client.HTTPSConnection(
                backend.host,
                backend.port,
                timeout=BACKEND_TIMEOUT_SECONDS,
                context=server.backend_tls,
            )
        else:
            conn = http.client.HTTPConnection(
                backend.host, backend.port, timeout=BACKEND_TIMEOUT_SECONDS
            )
        try:
            conn.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            conn.putheader("Host", backend.host_header)
            for name, value in self.headers.items():
                if name.lower() != "host" and name.lower() not in dropped:
                    conn.putheader(name, value)
            conn.endheaders(body)
            response = conn.getresponse()
            status, reason = response.status, response.reason
            headers = response.getheaders()
            content = response.read()
        except ssl.SSLCertVerificationError as exc:
            # 믿을 수 없는 서버로 브라우저의 쿠키를 넘기면 안 된다(ADR-035).
            self._plain(
                502,
                f"백엔드({backend.url})의 인증서를 확인하지 못해 넘기지 않았다: "
                f"{exc.verify_message}",
            )
            return
        except (OSError, http.client.HTTPException) as exc:
            self._plain(502, f"백엔드({backend.url})에 닿지 못했다: {type(exc).__name__}")
            return
        finally:
            conn.close()

        content_type = next((v for k, v in headers if k.lower() == "content-type"), None)
        self._record(
            status,
            [value for name, value in headers if name.lower() == "set-cookie"],
            _json_object(content_type, content),
        )

        # send_response는 Server와 Date를 덧붙이므로 쓰지 않는다. 백엔드가 보낸 헤더만 돌려준다.
        self.send_response_only(status, reason)
        response_dropped = _dropped_headers([v for k, v in headers if k.lower() == "connection"])
        has_length = False
        for name, value in headers:
            if name.lower() in response_dropped:
                continue
            has_length = has_length or name.lower() == "content-length"
            self.send_header(name, value)
        if not has_length and _may_have_body(self.command, status):
            # 백엔드가 길이 없이(chunked) 보낸 본문은 다 읽었으므로 길이를 붙여 돌려준다.
            self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _page(self) -> None:
        """대역의 화면. 기본값은 지금의 주소(경로와 쿼리)와 세 버튼이 있는 로그인 점검의
        화면이다."""
        server = self.server
        assert isinstance(server, _StandInServer)
        self._record(200)
        self._send(200, "text/html; charset=utf-8", server.page(self.path))

    def _plain(self, status: int, message: str) -> None:
        self._record(status)
        self._send(status, "text/plain; charset=utf-8", message + "\n")

    def _send(self, status: int, content_type: str, text: str) -> None:
        content = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)


class FrontendStandIn:
    """프론트엔드의 개발 서버를 흉내 내는 대역 서버. 백그라운드 스레드에서 요청을 받는다.

    `observe`를 주면 요청과 응답 하나마다 `Exchange`를 하나 넘긴다. 요청을 받는 스레드에서 부르므로,
    `observe`는 오래 걸리지 않아야 하고 다른 스레드에서 불려도 안전해야 한다.

    `tls`(서버 쪽 TLS 설정)를 주면 HTTPS로, 주지 않으면 HTTP로 받는다. `backend_https`가 참이면
    `backend_url`은 `https://호스트[:포트]`여야 하고 백엔드로 HTTPS로 넘기며, 거짓이면
    `http://호스트:포트`여야 한다. https의 백엔드는 `backend_tls`(기본값은 `_verifying_context()`)로
    인증서와 호스트 이름을 확인하며, 확인하지 못하면 넘기지 않고 502를 돌려준다.

    `page`를 주면 `/api` 밖의 경로에 그 함수가 돌려준 HTML을 낸다. 함수는 요청의 경로와 쿼리를
    받는다. 주지 않으면 로그인 점검의 화면을 낸다. Spotify 점검(scripts/spotify_check.py)이 넘기는
    코드는 그대로 쓰고 화면만 바꿔 넣는 데 쓴다(E6 S6.9).
    """

    def __init__(
        self,
        *,
        listen_host: str,
        listen_port: int,
        backend_url: str,
        observe: Callable[[Exchange], None] | None = None,
        tls: ssl.SSLContext | None = None,
        backend_https: bool = False,
        backend_tls: ssl.SSLContext | None = None,
        page: Callable[[str], str] | None = None,
    ) -> None:
        if backend_tls is not None and not backend_https:
            raise ValueError("backend_tls는 https의 백엔드(backend_https=True)에만 쓴다.")
        self._address = (listen_host, listen_port)
        self._backend = _Backend.parse(backend_url, https=backend_https)
        self._observe = observe
        self._tls = tls
        self._backend_tls: ssl.SSLContext | None = None
        if backend_https:
            self._backend_tls = backend_tls if backend_tls is not None else _verifying_context()
        self._page = page if page is not None else _stand_in_page
        self._server: _StandInServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """포트를 잡고 백그라운드 스레드에서 요청을 받기 시작한다."""
        if self._server is not None:
            raise RuntimeError("대역 서버가 이미 떠 있다.")
        server = _StandInServer(
            self._address,
            self._backend,
            self._observe,
            tls=self._tls,
            backend_tls=self._backend_tls,
            page=self._page,
        )
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": SHUTDOWN_POLL_SECONDS},
            name="frontend-stand-in",
            daemon=True,
        )
        thread.start()
        self._server, self._thread = server, thread

    def stop(self) -> None:
        """요청을 그만 받고 포트를 놓는다. 뜨지 않았으면 아무것도 하지 않는다."""
        server, thread = self._server, self._thread
        if server is None:
            return
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join()
        self._server = self._thread = None

    @property
    def port(self) -> int:
        """듣고 있는 포트. `listen_port=0`이면 운영체제가 고른 포트다."""
        if self._server is None:
            raise RuntimeError("대역 서버가 아직 뜨지 않았다. start()를 먼저 부른다.")
        return self._server.server_port

    def tick(self) -> int:
        """기록의 순번을 매기는 카운터에서 순번 하나를 받는다.

        이보다 먼저 받은 요청의 `received`는 이보다 작고, 뒤에 받은 요청의 `received`는 이보다 크다.
        점검 2가 점검 1의 창이 보낸 요청을 가려내는 데 쓴다(4차 리뷰 COR-2).
        """
        if self._server is None:
            raise RuntimeError("대역 서버가 아직 뜨지 않았다. start()를 먼저 부른다.")
        return self._server.tick()


# ---------------------------------------------------------------------------------------------
# 점검 스크립트
# ---------------------------------------------------------------------------------------------

SESSION_COOKIE = "diegesis_session"
STATE_COOKIE = "diegesis_oauth_state"

NOT_ALLOWED_PATH = "/login?error=NOT_ALLOWED"

# compose는 서버에 LOGIN_SESSION_TTL_HOURS를 넘기지 않으므로 서버는 기본값을 쓴다
# (docs/CONFIGURATION.md 3.3절).
LOGIN_SESSION_TTL = timedelta(hours=336)
# 표의 "1분 안에서 같다"와 "방금"의 폭.
TIME_TOLERANCE = timedelta(minutes=1)
# 사람이 Google 화면에서 계정을 고를 때까지 기다리는 시간의 상한.
LOGIN_WAIT_SECONDS = 300
# 점검을 시작하기 전에 백엔드를 부를 때 기다리는 시간.
PREFLIGHT_TIMEOUT_SECONDS = 5
# 운영의 Cloud Run은 최소 인스턴스가 0이라, 잠든 뒤의 첫 요청은 인스턴스가 뜰 때까지 기다린다. 그
# 시간이 위의 제한을 넘을 수 있으므로, 운영 모드의 점검 전 헬스체크는 닿지 못하면 이만큼 쉬었다가
# 모두 이만큼 묻는다. 로컬 모드는 한 번만 묻는다.
PROD_HEALTH_ATTEMPTS = 4
PROD_HEALTH_RETRY_SECONDS = 3

# compose.yaml의 기본값과 db 서비스의 로컬 전용 계정.
DEFAULT_FRONTEND_URL = "http://localhost:5173"
DEFAULT_API_PORT = 8080
DEFAULT_DB_PORT = 5432
DB_LOGIN = "diegesis:diegesis"
DB_NAME = "diegesis"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})

# 로컬의 값이 든 파일. compose에 `--env-file .env.local`로 넘겨 `${...}`를 채우는 파일이며,
# compose.yaml과 같은 폴더(레포 최상위)에 있다(ADR-034).
DOTENV_PATH = Path(__file__).resolve().parents[1] / ".env.local"
# 운영 모드가 기본으로 읽는 파일. 운영의 값의 원본이며 레포 최상위에 있다(ADR-034, ADR-035).
PROD_DOTENV_PATH = Path(__file__).resolve().parents[1] / ".env.prod"

# 운영 모드의 고치는 방법에 쓰는 이름. 이 파일은 scripts/prod_env.py를 import하지 않으므로(그
# 파일은 app/을 import한다) 서비스의 이름을 따로 적고, 같은 값인지는 테스트가 확인한다.
PROD_SERVICE = "diegesis-be"
PROD_ENV_SYNC = "uv run python -m scripts.prod_env"
NEON_SQL_EDITOR = "Neon 콘솔의 SQL Editor"

EXIT_OK = 0
EXIT_MISMATCH = 1
EXIT_PREFLIGHT = 3
EXIT_ABORTED = 4

# compose는 이름이 `.env`인 파일만 저절로 읽으므로 `.env.local`은 옵션으로 넘긴다.
COMPOSE_UP = "docker compose --env-file .env.local up --build -d --wait"
PSQL = "docker compose exec db psql -U diegesis -d diegesis"


# --- 설정과 인자 ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CheckSettings:
    """점검이 쓰는 값.

    로컬 모드는 resolve_settings가, 운영 모드는 resolve_prod_settings가 정한다.
    """

    # 대역 서버가 받을 주소. 서버의 FRONTEND_URL과 같아야 한다.
    frontend_url: str
    backend_url: str
    # 운영의 주소에는 데이터베이스의 사용자 이름과 비밀번호가 들어 있으므로 repr에 넣지 않는다.
    database_url: str = field(repr=False)
    # 사람에게 보여 줄 데이터베이스의 이름. 로컬은 `localhost:포트`, 운영은 호스트 이름만이다.
    database_label: str
    # 서버의 로그인 상태의 수명(LOGIN_SESSION_TTL_HOURS). 로그인 후의 expires_at을 이것으로 본다.
    session_ttl: timedelta
    # 운영 모드인가. 두 쿠키의 Secure의 판정과 고치는 방법의 안내가 이것으로 갈린다.
    prod: bool
    # 운영 모드의 대역 서버가 HTTPS로 받을 때의 서버 쪽 TLS 설정(stand_in_tls_context). 로컬 모드는
    # None이며 HTTP로 받는다. SSLContext는 값으로 견줄 수 없으므로 설정끼리 견줄 때 뺀다.
    tls: ssl.SSLContext | None = field(default=None, repr=False, compare=False)

    @classmethod
    def local(cls, frontend_url: str, api_port: int, db_port: int) -> Self:
        """compose로 띄운 서버와 데이터베이스를 보는 로컬 모드의 설정."""
        return cls(
            frontend_url=frontend_url,
            backend_url=f"http://localhost:{api_port}",
            database_url=f"postgresql://{DB_LOGIN}@localhost:{db_port}/{DB_NAME}",
            database_label=f"localhost:{db_port}",
            session_ttl=LOGIN_SESSION_TTL,
            prod=False,
        )

    @property
    def frontend_host(self) -> str:
        return urlsplit(self.frontend_url).hostname or ""

    @property
    def frontend_port(self) -> int:
        return urlsplit(self.frontend_url).port or 80

    @property
    def api_port(self) -> int:
        """백엔드의 주소의 포트."""
        parts = urlsplit(self.backend_url)
        return parts.port or (443 if parts.scheme == "https" else 80)

    @property
    def db_port(self) -> int:
        """데이터베이스의 주소의 포트."""
        return urlsplit(self.database_url).port or DEFAULT_DB_PORT


def parse_dotenv(text: str) -> dict[str, str]:
    """`.env.local`의 `이름=값` 줄을 읽는다. 빈 줄과 `#`으로 시작하는 줄은 건너뛴다.

    값을 따옴표로 감쌌으면 닫는 따옴표까지가 값이고, 그 뒤(줄 끝 주석 등)는 compose처럼 버린다.
    감싸지 않았으면 ` #` 뒤의 줄 끝 주석을 뺀다.
    """
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").lstrip()
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not name:
            continue
        if value[:1] in ("'", '"') and (closing := value.find(value[0], 1)) != -1:
            value = value[1:closing]
        else:
            value = value.split(" #", 1)[0].rstrip()
        values[name] = value
    return values


def _compose_value(
    name: str, environ: Mapping[str, str], dotenv: Mapping[str, str], default: str
) -> str:
    # compose는 셸의 환경변수를 `--env-file`로 받은 파일보다 먼저 보고, `${이름:-기본값}`은
    # 비어 있는 값도 기본값으로 바꾼다.
    value = environ[name] if name in environ else dotenv.get(name, "")
    return value or default


def _port(name: str, value: str) -> int:
    if not value.isdigit() or not 0 < int(value) < 65536:
        raise ValueError(f"{name}는 1부터 65535까지의 포트 번호여야 한다: {value!r}")
    return int(value)


def resolve_settings(environ: Mapping[str, str], dotenv: Mapping[str, str]) -> CheckSettings:
    """compose의 `${이름:-기본값}`과 같은 방법으로 세 값을 정한다. 값이 잘못됐으면 ValueError.

    `FRONTEND_URL`은 대역 서버가 이 컴퓨터에서 받을 주소이므로 `http://localhost:포트`나
    `http://127.0.0.1:포트` 꼴이어야 한다.
    """
    frontend_url = _compose_value("FRONTEND_URL", environ, dotenv, DEFAULT_FRONTEND_URL)
    parts = urlsplit(frontend_url)
    try:
        _ = parts.port
    except ValueError as error:
        raise ValueError(f"FRONTEND_URL의 포트를 읽지 못했다: {frontend_url!r}") from error
    if (
        parts.scheme != "http"
        or parts.hostname not in LOCAL_HOSTS
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise ValueError(
            "로컬 점검의 FRONTEND_URL은 http://localhost:포트나 http://127.0.0.1:포트 꼴이어야 "
            f"한다: {frontend_url!r}"
        )
    return CheckSettings.local(
        frontend_url=frontend_url,
        api_port=_port("API_PORT", _compose_value("API_PORT", environ, dotenv, "8080")),
        db_port=_port("DB_PORT", _compose_value("DB_PORT", environ, dotenv, "5432")),
    )


def _prod_frontend_url(value: str) -> str:
    """운영 점검의 FRONTEND_URL. 대역 서버가 이 컴퓨터에서 HTTPS로 받을 주소다.

    서버는 이 값이 https이면 쿠키에 Secure를 붙이고(ADR-027), 상태를 바꾸는 요청의 Origin을 이 값과
    글자 그대로 비교한다. 그래서 브라우저가 Origin을 적는 모양(소문자, 기본 포트를 적지 않음)과
    같아야 한다.
    """
    form = "https://localhost:포트나 https://127.0.0.1:포트"
    parts = urlsplit(value)
    try:
        port = parts.port
    except ValueError:
        raise ValueError(f"FRONTEND_URL의 포트를 읽지 못했다: {value!r}") from None
    if (
        parts.scheme != "https"
        or parts.hostname not in LOCAL_HOSTS
        or port is None
        or value != f"https://{parts.hostname}:{port}"
    ):
        raise ValueError(f"운영 점검의 FRONTEND_URL은 {form} 꼴이어야 한다: {value!r}")
    if not 0 < port < 65536 or port == 443:
        # 브라우저는 Origin에 기본 포트(443)를 적지 않으므로 서버의 출처 확인과 맞지 않는다.
        raise ValueError(
            f"FRONTEND_URL의 포트는 443이 아닌 1부터 65535까지의 번호여야 한다: {value!r}"
        )
    return value


def _prod_backend_url(value: str) -> str:
    """운영의 백엔드 주소(Cloud Run 서비스의 주소). `https://호스트[:포트]`만 받는다."""
    parts = urlsplit(value)
    try:
        _ = parts.port
    except ValueError:
        raise ValueError(f"--backend-url의 포트를 읽지 못했다: {value!r}") from None
    if (
        parts.scheme != "https"
        or not parts.hostname
        or "@" in parts.netloc
        or parts.path
        or parts.query
        or parts.fragment
        or value.endswith(("?", "#"))
    ):
        raise ValueError(f"--backend-url은 https://호스트[:포트] 꼴이어야 한다: {value!r}")
    return value


def _database_host(value: str) -> str:
    """운영의 DATABASE_URL의 호스트 이름. 이유에 주소의 값(사용자 이름과 비밀번호)을 담지 않는다."""
    if not value:
        raise ValueError("DATABASE_URL이 없거나 비어 있다.")
    if not value.startswith(("postgresql+asyncpg://", "postgresql://")):
        raise ValueError("DATABASE_URL은 postgresql+asyncpg://나 postgresql://로 시작해야 한다.")
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        parts, host = None, None
    # 사용자 이름과 비밀번호 뒤의 @는 주소 전체에서도, 호스트 부분에서도 한 번이어야 한다.
    # scripts/prod_env.py의 database_url_reasons와 같은 기준이다. 비밀번호에 인코딩하지 않은 /가
    # 있으면 그 앞에서 호스트 부분이 끝나, 비밀번호의 조각이나 사용자 이름을 호스트로 읽는다.
    # 그 값은 설정 줄과 점검 전 확인에 찍힌다(2차 리뷰 SEC-1).
    if parts is not None and (value.count("@") != 1 or parts.netloc.count("@") != 1):
        raise ValueError(
            "DATABASE_URL에서 사용자 이름과 비밀번호, 호스트를 나누지 못했다(@가 한 번이어야 "
            "한다). 비밀번호의 /, @, ?, #는 퍼센트 인코딩한다."
        )
    if not host:
        raise ValueError("DATABASE_URL에서 데이터베이스의 호스트를 읽지 못했다.")
    return host


def _prod_database_label(value: str) -> str:
    """운영의 DATABASE_URL의 호스트 이름. 서버의 인증서를 확인하는 TLS를 요구하는 주소만 받는다.

    질의 문자열에 `ssl`이 하나만 있고 그 값이 TLS_REQUIRED 가운데 하나이며 `sslmode`가 없어야 한다.
    그래야 connect_read_only가 인증서와 호스트 이름을 확인하며 접속한다(ADR-036). Neon이 준 원본
    주소(`sslmode=require`)는 암호화만 하고 상대를 확인하지 않으며, `ssl`이 없거나 `prefer`이면
    TLS를 거절하는 상대에게 평문으로 내려가 Neon 소유자의 비밀번호를 보낸다. 이 스크립트는
    `.env.prod`를 직접 읽고 scripts/prod_env.py의 검사를 거치지 않으므로 여기서 거절한다
    (3차 리뷰 SEC-1). 이유에 주소의 값을 담지 않는다.
    """
    host = _database_host(value)
    pairs = parse_qsl(urlsplit(value).query, keep_blank_values=True)
    ssl_values = [mode for name, mode in pairs if name == "ssl"]
    if (
        len(ssl_values) != 1
        or ssl_values[0] not in TLS_REQUIRED
        or any(name == "sslmode" for name, _ in pairs)
    ):
        raise ValueError(
            "운영 점검의 DATABASE_URL은 서버의 인증서를 확인하는 TLS를 요구해야 한다. "
            "질의 문자열에 ssl=require(또는 verify-ca, verify-full)가 하나만 있고 sslmode가 "
            "없어야 한다. Neon이 준 연결 문자열이면 질의 문자열을 ?ssl=require로 바꾼다"
            "(docs/CONFIGURATION.md 3.2절)."
        )
    return host


def _session_ttl(value: str | None) -> timedelta:
    """LOGIN_SESSION_TTL_HOURS. 없으면 서버의 기본값(336시간)이다."""
    if value is None:
        return LOGIN_SESSION_TTL
    if not (value.isascii() and value.isdigit()) or int(value) <= 0:
        raise ValueError(f"LOGIN_SESSION_TTL_HOURS는 양의 정수여야 한다: {value!r}")
    return timedelta(hours=int(value))


# 대역 서버의 인증서를 만드는 방법. 브라우저가 https://localhost의 대역 서버를 믿어야 하므로
# mkcert로 만든다(ADR-035).
MKCERT_FIX = (
    "mkcert -install로 이 컴퓨터와 브라우저가 mkcert의 CA를 믿게 한 뒤, 개인 키를 커밋하지 않도록 "
    "레포 밖의 폴더에서 인증서와 개인 키를 만든다(mkdir -p ~/.diegesis-tls, "
    "(cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)). 그 둘을 "
    "--tls-cert ~/.diegesis-tls/localhost+1.pem --tls-key ~/.diegesis-tls/localhost+1-key.pem으로 "
    "준다."
)


def stand_in_tls_context(cert: Path, key: Path) -> ssl.SSLContext:
    """운영 모드의 대역 서버가 HTTPS로 받을 때 쓰는 서버 쪽 TLS 설정.

    파일을 읽지 못하거나 인증서와 개인 키가 짝이 아니면 고치는 방법을 담은 ValueError를 낸다.
    이유에는 파일의 경로와 예외의 이름만 담고, 키 파일의 내용은 담지 않는다.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(cert, key)
    except OSError as error:
        # ssl.SSLError도 OSError다. 그 reason은 OpenSSL의 이유 코드(KEY_VALUES_MISMATCH 등)다.
        reason = getattr(error, "reason", None)
        name = type(error).__name__ + (f"({reason})" if isinstance(reason, str) else "")
        raise ValueError(
            f"대역 서버의 인증서(--tls-cert {cert})와 개인 키(--tls-key {key})를 읽지 못했거나 "
            f"둘이 짝이 아니다: {name}. {MKCERT_FIX}"
        ) from None
    return context


def resolve_prod_settings(dotenv: Mapping[str, str], *, backend_url: str) -> CheckSettings:
    """운영 모드의 설정. `--env-file`의 값(dotenv)과 `--backend-url`만 본다.

    환경변수는 보지 않는다. 로컬의 셸에 남은 `FRONTEND_URL`이 운영의 값을 덮으면, 운영의 서버와 다른
    주소에 대역 서버가 뜨기 때문이다. 값이 틀리면 키의 이름과 이유를 담은 ValueError를 낸다.
    `DATABASE_URL`의 값은 이유에 담지 않는다. `DATABASE_URL`은 서버의 인증서를 확인하는 TLS를
    요구하는 꼴만 받는다(_prod_database_label).
    """
    database_url = dotenv.get("DATABASE_URL", "")
    return CheckSettings(
        frontend_url=_prod_frontend_url(dotenv.get("FRONTEND_URL", "")),
        backend_url=_prod_backend_url(backend_url),
        database_url=database_url,
        database_label=_prod_database_label(database_url),
        session_ttl=_session_ttl(dotenv.get("LOGIN_SESSION_TTL_HOURS")),
        prod=True,
    )


@dataclass(frozen=True)
class ProdArgs:
    """운영 모드(`--prod`)의 값."""

    env_file: Path
    backend_url: str
    # 대역 서버가 HTTPS로 받을 때 쓰는 인증서와 개인 키(mkcert로 만든 localhost의 것).
    tls_cert: Path
    tls_key: Path


@dataclass(frozen=True)
class Args:
    allowed_email: str
    denied_email: str
    # 운영 모드이면 그 두 값, 로컬 모드이면 None.
    prod: ProdArgs | None = None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="login_check.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "실제 Google 계정 두 개로 로컬의 로그인과 로그아웃을 점검한다(ADR-026, ADR-031).\n"
            "compose로 띄운 서버 앞에 프론트엔드 대역 서버를 띄운다.\n"
            "스크립트는 브라우저를 열거나 조종하지 않는다. 사람이 평소의 브라우저에서 점검마다\n"
            "새 게스트 창을 열고, 터미널의 안내대로 대역 서버의 화면에서 버튼을 누르고, Google\n"
            "화면에서 계정을 고른다. 스크립트는 시점마다 세 테이블과, 대역 서버가 본 브라우저의\n"
            "상태를 출력하고 testcase.md의 표와 대조한다.\n\n"
            "--prod를 주면 운영 모드다(ADR-035). 운영의 백엔드(--backend-url) 앞에 대역 서버를\n"
            "띄우고, Neon을 읽기 전용으로 읽어 같은 표로 대조하되 두 쿠키에 Secure가 붙어야 한다.\n"
            "대역 서버는 --tls-cert와 --tls-key의 인증서로 https://localhost:5173에서 HTTPS로\n"
            "받고, 백엔드의 인증서를 확인하며 HTTPS로 넘긴다. 확인하지 못하면 넘기지 않는다."
        ),
        epilog=(
            "FRONTEND_URL, API_PORT, DB_PORT는 환경변수, 레포 최상위의 .env.local, compose의\n"
            "기본값의 순서로 정한다. compose에도 --env-file .env.local로 같은 파일을 넘긴다.\n"
            "운영 모드는 환경변수를 보지 않고 --env-file의 파일(기본값은 레포 최상위의 .env.prod)\n"
            "에서 FRONTEND_URL, DATABASE_URL, LOGIN_SESSION_TTL_HOURS를 읽는다.\n\n"
            "운영 모드에 필요한 것:\n"
            "  - 값을 채운 .env.prod(FRONTEND_URL은 https://localhost:5173). 그 값을\n"
            f"    {PROD_ENV_SYNC}로 운영에 반영해 두었어야 한다.\n"
            "  - Google 콘솔의 운영 OAuth 클라이언트에 돌아올 주소로 등록한\n"
            "    https://localhost:5173/api/auth/google/callback\n"
            "  - mkcert의 인증서. mkcert -install로 이 컴퓨터와 브라우저가 mkcert의 CA를 믿게\n"
            "    한 뒤, 개인 키를 커밋하지 않도록 레포 밖의 폴더에 만든다.\n"
            "      mkdir -p ~/.diegesis-tls\n"
            "      (cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)\n"
            "  - 운영의 허용 목록에 user로 넣은 계정 A와, 넣지 않은 계정 B\n\n"
            "운영 모드의 실행 예:\n"
            "  uv run python scripts/login_check.py --prod \\\n"
            "      --backend-url https://<서비스 주소>.run.app \\\n"
            "      --tls-cert ~/.diegesis-tls/localhost+1.pem "
            "--tls-key ~/.diegesis-tls/localhost+1-key.pem \\\n"
            "      --allowed-email <운영의 허용 목록에 넣은 계정 A> "
            "--denied-email <허용 목록에 없는 계정 B>\n\n"
            "종료 코드:\n"
            "  0  스크립트가 판정하는 칸이 모든 시점에서 표와 같다. display_name이 계정 A의\n"
            "     Google 이름인지는 사람이 출력을 보고 대조한다.\n"
            "  1  표와 다른 것이 있다.\n"
            "  2  명령의 인자가 잘못됐다.\n"
            "  3  점검을 시작하기 전의 확인이 어긋났다. 고치는 방법을 보여 준다.\n"
            "  4  점검을 끝내지 못했다. 안내한 요청이 기다리는 시간 안에 대역 서버를 지나가지\n"
            "     않았거나, 데이터베이스에 닿지 못했다. 그때까지 표와 다른 것이 있었으면 보여 준다."
        ),
    )
    parser.add_argument(
        "--allowed-email",
        required=True,
        metavar="EMAIL",
        help="허용 목록에 user로 넣은 Google 계정 A의 이메일",
    )
    parser.add_argument(
        "--denied-email",
        required=True,
        metavar="EMAIL",
        help="허용 목록에 없는 Google 계정 B의 이메일",
    )
    parser.add_argument(
        "--prod",
        action="store_true",
        help="운영 모드. 운영의 백엔드와 Neon을 상대로 점검한다(ADR-035).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        metavar="PATH",
        help="운영 모드에서 읽을 파일. 기본값은 레포 최상위의 .env.prod. --prod와 함께만 쓴다.",
    )
    parser.add_argument(
        "--backend-url",
        metavar="URL",
        help="운영의 백엔드 주소(Cloud Run 서비스의 https 주소). --prod에서 반드시 준다.",
    )
    parser.add_argument(
        "--tls-cert",
        type=Path,
        metavar="PATH",
        help=(
            "대역 서버의 인증서. 개인 키를 커밋하지 않도록 레포 밖에서 "
            "mkdir -p ~/.diegesis-tls, (cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)로 만든 "
            "~/.diegesis-tls/localhost+1.pem. --prod에서 반드시 준다."
        ),
    )
    parser.add_argument(
        "--tls-key",
        type=Path,
        metavar="PATH",
        help="대역 서버의 개인 키(localhost+1-key.pem). --prod에서 반드시 준다.",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> Args:
    """명령의 인자. 이메일은 소문자로 바꾼다."""
    parser = _parser()
    namespace = parser.parse_args(argv)
    allowed = str(namespace.allowed_email).strip().lower()
    denied = str(namespace.denied_email).strip().lower()
    if not allowed or not denied:
        parser.error("두 계정의 이메일이 비어 있으면 안 된다.")
    if allowed == denied:
        parser.error("--allowed-email과 --denied-email은 서로 다른 계정이어야 한다.")
    env_file: Path | None = namespace.env_file
    backend_url: str | None = namespace.backend_url
    tls_cert: Path | None = namespace.tls_cert
    tls_key: Path | None = namespace.tls_key
    if not namespace.prod:
        if any(value is not None for value in (env_file, backend_url, tls_cert, tls_key)):
            parser.error("--env-file, --backend-url, --tls-cert, --tls-key는 --prod와 함께만 쓴다.")
        return Args(allowed_email=allowed, denied_email=denied)
    if backend_url is None:
        parser.error("--prod에는 운영의 백엔드 주소(--backend-url)가 필요하다.")
    if tls_cert is None or tls_key is None:
        parser.error(
            "--prod에는 대역 서버의 인증서(--tls-cert)와 개인 키(--tls-key)가 필요하다. "
            + MKCERT_FIX
        )
    prod = ProdArgs(
        env_file=env_file or PROD_DOTENV_PATH,
        backend_url=backend_url,
        tls_cert=tls_cert,
        tls_key=tls_key,
    )
    return Args(allowed_email=allowed, denied_email=denied, prod=prod)


# --- 점검을 시작하기 전의 확인 ---------------------------------------------------------------


@dataclass(frozen=True)
class PreflightProblem:
    problem: str  # 어긋난 것
    fix: str  # 고치는 방법


def health_problems(
    status: int | None, *, backend_url: str, prod: bool = False
) -> list[PreflightProblem]:
    """백엔드의 `GET /api/health`가 200인지. status가 None이면 닿지 못한 것이다."""
    if status == 200:
        return []
    seen = "닿지 못함" if status is None else f"응답: {status}"
    if prod:
        fix = (
            f"--backend-url이 Cloud Run 서비스 {PROD_SERVICE}의 주소인지, 그 서비스에 지금의 "
            "코드가 반영되었는지 확인한다(docs/INFRA.md 3.7절)."
        )
    else:
        fix = (
            f"README의 '로컬에서 서버 띄우기'대로 compose로 서버를 띄운다({COMPOSE_UP}). "
            "API_PORT를 바꿔서 띄웠다면 같은 값을 이 스크립트에도 준다(환경변수나 .env.local)."
        )
    return [
        PreflightProblem(
            problem=f"백엔드({backend_url})의 GET {HEALTH_PATH}가 200이 아니다({seen}).", fix=fix
        )
    ]


def login_redirect_problems(
    status: int | None, location: str | None, *, frontend_url: str, prod: bool = False
) -> list[PreflightProblem]:
    """`GET /api/auth/google/login`의 Location에서 redirect_uri와 client_id를 확인한다.

    서버와 이 스크립트의 `FRONTEND_URL`이 다르거나, `.env.local`에 Google 클라이언트의 값을 넣지
    않고 compose를 띄웠으면 Google 화면까지 가서야 실패하므로 점검을 시작하기 전에 본다. Location의
    나머지(state, nonce, code_challenge)는 보지도 출력하지도 않는다. 운영 모드에서는 운영의 값을
    고치고 반영하는 방법(.env.prod와 scripts/prod_env.py)을 안내한다.
    """
    restart = f"고친 뒤에는 서버가 새 값을 받도록 compose로 다시 띄운다({COMPOSE_UP})."
    apply = f"고친 뒤에는 {PROD_ENV_SYNC}로 운영에 반영한다."
    if status != 302 or not location:
        if prod:
            fix = (
                f"Cloud Run 서비스 {PROD_SERVICE}의 로그(Google Cloud 콘솔의 Cloud Run)를 확인한다."
            )
        else:
            fix = f"서버의 로그(docker compose logs api)를 확인한다. {restart}"
        return [
            PreflightProblem(
                problem=(
                    f"백엔드의 GET {LOGIN_PATH}가 302와 Location을 돌려주지 않았다"
                    f"(응답: {status if status is not None else '닿지 못함'})."
                ),
                fix=fix,
            )
        ]
    query = parse_qs(urlsplit(location).query, keep_blank_values=True)
    problems: list[PreflightProblem] = []
    expected = frontend_url + CALLBACK_PATH
    redirect_uris = query.get("redirect_uri", [])
    if redirect_uris != [expected]:
        actual = ", ".join(redirect_uris) or "(없음)"
        if prod:
            fix = (
                "이 스크립트가 읽은 .env.prod와 운영의 서버가 다른 FRONTEND_URL을 쓰고 있다. "
                f".env.prod의 FRONTEND_URL을 {frontend_url}로 고친다. {apply}"
            )
        else:
            fix = (
                "서버와 이 스크립트의 FRONTEND_URL이 다르다. 레포 최상위의 .env.local과 "
                "환경변수의 "
                f"FRONTEND_URL을 {frontend_url}로 맞춘다. {restart}"
            )
        problems.append(
            PreflightProblem(
                problem=(
                    "서버가 Google에 보내는 redirect_uri가 다르다"
                    f"(지금: {actual}, 기대한 값: {expected})."
                ),
                fix=fix,
            )
        )
    client_ids = query.get("client_id", [])
    if len(client_ids) != 1 or not client_ids[0]:
        if prod:
            fix = (
                ".env.prod에 GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET을 넣는다. "
                f"운영의 서버는 Secret Manager에서 이 두 값을 받는다. {apply}"
            )
        else:
            fix = (
                "레포 최상위의 .env.local에 GOOGLE_CLIENT_ID와 GOOGLE_CLIENT_SECRET을 "
                "넣는다(cp .env.example .env.local). compose는 --env-file .env.local로 받은 "
                "이 두 값을 서버에 넘긴다. "
                f"{restart}"
            )
        problems.append(
            PreflightProblem(problem="서버가 Google에 보내는 client_id가 비어 있다.", fix=fix)
        )
    return problems


def frontend_port_problems(frontend_url: str, *, in_use: bool) -> list[PreflightProblem]:
    """대역 서버가 뜰 `FRONTEND_URL`의 포트가 비어 있는지."""
    if not in_use:
        return []
    return [
        PreflightProblem(
            problem=f"{frontend_url}에서 이미 다른 프로그램이 연결을 받고 있다.",
            fix=(
                "프론트엔드의 개발 서버가 떠 있으면 끈다. 대역 서버가 서버와 같은 "
                "FRONTEND_URL에 떠야 한다."
            ),
        )
    ]


def database_problem(settings: CheckSettings, error_name: str) -> PreflightProblem:
    """점검 전의 상태를 읽으려다 데이터베이스를 읽지 못한 것. 주소는 사람에게 보일 이름만 쓴다."""
    if settings.prod:
        return PreflightProblem(
            problem=f"운영의 데이터베이스({settings.database_label})를 읽지 못했다: {error_name}",
            fix=(
                "이 스크립트가 읽은 .env.prod의 DATABASE_URL이 Neon 프로젝트의 직접 연결 주소인지"
                "(호스트, 데이터베이스, 사용자와 비밀번호), Neon 프로젝트가 있고 켜져 있는지 "
                "Neon 콘솔에서 확인한다."
            ),
        )
    return PreflightProblem(
        problem=f"개발용 데이터베이스({settings.database_label})를 읽지 못했다: {error_name}",
        fix=(
            f"compose로 띄웠는지 확인한다({COMPOSE_UP}). DB_PORT를 바꿔서 띄웠다면 "
            "같은 값을 이 스크립트에도 준다(환경변수나 .env.local)."
        ),
    )


def port_in_use(host: str, port: int) -> bool:
    """그 주소에 무엇인가가 연결을 받고 있으면 True.

    포트를 잡아 보지 않고 연결해 본다. `localhost`는 IPv4와 IPv6의 두 주소로 풀리므로, 한쪽에
    떠 있는 개발 서버도 찾기 위해서다.
    """
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


# --- 데이터베이스의 상태 ---------------------------------------------------------------------


@dataclass(frozen=True)
class AllowedRow:
    email: str
    role: str
    created_at: datetime


@dataclass(frozen=True)
class UserRow:
    id: uuid.UUID
    email: str
    google_sub: str
    display_name: str | None
    created_at: datetime


@dataclass(frozen=True)
class SessionRow:
    """login_sessions의 행. user_email은 users와 이어서 읽은 그 사람의 이메일이다.

    token_hash는 쿠키 값의 SHA-256과 같은지 판정하는 데에만 쓰고 출력하지 않는다. repr에도 넣지
    않는다.
    """

    token_hash: str = field(repr=False)
    user_id: uuid.UUID
    user_email: str
    expires_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class DbState:
    """한 시점의 세 테이블.

    행은 두 계정의 이메일에 관한 것만 담고, session_total은 login_sessions의 전체 행의 수다.
    """

    allowed: tuple[AllowedRow, ...]
    users: tuple[UserRow, ...]
    sessions: tuple[SessionRow, ...]
    session_total: int

    def allowed_for(self, email: str) -> tuple[AllowedRow, ...]:
        return tuple(row for row in self.allowed if row.email.lower() == email.lower())

    def users_for(self, email: str) -> tuple[UserRow, ...]:
        return tuple(row for row in self.users if row.email.lower() == email.lower())

    def sessions_for(self, email: str) -> tuple[SessionRow, ...]:
        return tuple(row for row in self.sessions if row.user_email.lower() == email.lower())


@dataclass(frozen=True)
class PrecheckProblem:
    problem: str  # 맞지 않는 조건
    fix_sql: str  # 그것을 맞추는 SQL. README의 SQL과 같은 꼴(이메일을 lower()로 감쌈)


class DatabaseUrlError(Exception):
    """asyncpg가 데이터베이스의 주소를 읽지 못했다. 주소의 조각을 담지 않는다."""


# 데이터베이스를 읽다가 날 수 있는 예외. 닿지 못함(OSError), 서버가 거부함(PostgresError), 그리고
# asyncpg가 서버와 말을 맞추지 못함(InterfaceError, InternalClientError)이다. 마지막 경우의 예는
# DB_PORT의 서버가 asyncpg가 지원하지 않는 인증이나 프로토콜을 쓸 때다. 뒤의 둘은 앞의 둘의 하위
# 클래스가 아니다(2차 리뷰 COR-1). 주소를 읽지 못한 경우는 connect_read_only가 DatabaseUrlError로
# 바꾼다.
DATABASE_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
    asyncpg.exceptions.InternalClientError,
    DatabaseUrlError,
)


# 주소의 `ssl`이 이 값이면 TLS를 요구하는 주소로 보고, 서버의 인증서와 호스트 이름을 확인한다.
# 앱의 엔진(app/core/database.py)과 같은 규칙이다. 이 스크립트는 app/을 import하지 않는다.
TLS_REQUIRED = frozenset({"require", "verify-ca", "verify-full"})


def asyncpg_target(database_url: str) -> tuple[str, ssl.SSLContext | None]:
    """asyncpg에 넘길 주소와 TLS 설정. SQLAlchemy 형식의 주소를 asyncpg가 알아듣는 꼴로 바꾼다.

    운영의 `DATABASE_URL`은 `postgresql+asyncpg://...?ssl=require` 꼴이다(ADR-034). asyncpg는
    주소의 `ssl`을 TLS 설정이 아니라 서버 설정으로 넘기고, `sslmode=require`는 암호화만 하고 서버의
    인증서를 확인하지 않는다. 그러면 중간자가 자기 인증서를 내밀어도 연결되고, 서버인 척 평문
    비밀번호를 요구하면 asyncpg가 보낸다(Epic 2 1차 리뷰 SEC-1). 그래서 TLS를 요구하는 주소이면
    `ssl`을 주소에서 빼고, 시스템의 CA로 인증서와 호스트 이름을 확인하는 `SSLContext`를 돌려준다.
    그 밖의 `ssl` 값은 asyncpg가 TLS 설정으로 읽는 `sslmode`로 바꾼다. 질의 문자열이 없는
    주소(로컬)는 스킴만 바꾸고 TLS 설정은 없다.
    """
    dsn = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    parts = urlsplit(dsn)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if not any(name == "ssl" for name, _ in pairs):
        return dsn, None
    context: ssl.SSLContext | None = None
    kept: list[tuple[str, str]] = []
    for name, value in pairs:
        if name == "ssl" and value in TLS_REQUIRED:
            context = ssl.create_default_context()
        elif name == "ssl":
            kept.append(("sslmode", value))
        else:
            kept.append((name, value))
    return urlunsplit(parts._replace(query=urlencode(kept))), context


async def connect_read_only(database_url: str) -> asyncpg.Connection:
    """모든 트랜잭션이 읽기 전용인 연결. 이 연결로는 어떤 행도 바꿀 수 없다.

    주소는 asyncpg 형식(`postgresql://`)과 SQLAlchemy 형식(`postgresql+asyncpg://`)을 모두 받는다.
    TLS를 요구하는 주소이면 서버의 인증서를 확인하며 접속한다(asyncpg_target).
    asyncpg는 주소를 읽지 못하면 ValueError를 내며, 그 메시지에는 주소의 조각이 들어 있다.
    비밀번호에 인코딩하지 않은 `/`가 있으면 비밀번호의 앞부분을 포트로 읽다가 그 조각을 메시지에
    담는다. 그래서 그 예외를 이어 붙이지 않고 DatabaseUrlError로 바꾼다.

    인증서 확인의 실패(`ssl.SSLCertVerificationError`)와 asyncpg의 설정 오류
    (`ClientConfigurationError`)도 ValueError의 하위 클래스다. 이것들은 바꾸지 않고 그대로 낸다.
    둘 다 DATABASE_ERRORS(OSError, InterfaceError)로 잡히며, 사람은 예외의 이름으로 무엇을 고칠지
    안다(2차 리뷰 COR-1).
    """
    dsn, tls = asyncpg_target(database_url)
    try:
        # ssl=None(로컬)이면 asyncpg는 주소의 sslmode를, 없으면 자기 기본값을 따른다.
        conn = await asyncpg.connect(dsn, timeout=10, ssl=tls)
    except asyncpg.InterfaceError, OSError:
        raise
    except ValueError:
        raise DatabaseUrlError("데이터베이스의 주소를 읽지 못했다") from None
    # 읽기 전용은 접속한 뒤의 문장으로 건다. 시작 파라미터(server_settings)로 넘기면 Neon의 프록시가
    # 그 값을 서버에 넘기지 않아, 운영에서는 쓰기가 되는 연결이 나온다.
    await conn.execute("SET default_transaction_read_only = on")
    return conn


async def read_db_state(conn: asyncpg.Connection, *, emails: Sequence[str]) -> DbState:
    """두 계정의 이메일에 관한 세 테이블의 행과 login_sessions의 전체 행 수를 한 번에 읽는다.

    네 질의를 읽기 전용 트랜잭션 하나(REPEATABLE READ)에서 돌려, 같은 시점의 상태를 본다.
    이메일은 소문자로 바꿔서 비교한다. 소문자가 아닌 행이 있어도 찾아서 판정이 보게 하기 위해서다.
    """
    lowered = sorted({email.lower() for email in emails})
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        allowed = await conn.fetch(
            "SELECT email, role, created_at FROM allowed_emails "
            "WHERE lower(email) = ANY($1::text[]) ORDER BY email",
            lowered,
        )
        users = await conn.fetch(
            "SELECT id, email, google_sub, display_name, created_at FROM users "
            "WHERE lower(email) = ANY($1::text[]) ORDER BY email",
            lowered,
        )
        sessions = await conn.fetch(
            "SELECT s.token_hash, s.user_id, u.email, s.expires_at, s.created_at "
            "FROM login_sessions AS s JOIN users AS u ON u.id = s.user_id "
            "WHERE lower(u.email) = ANY($1::text[]) ORDER BY s.created_at, s.token_hash",
            lowered,
        )
        total = await conn.fetchval("SELECT count(*) FROM login_sessions")
    if not isinstance(total, int):
        raise TypeError(f"login_sessions의 행 수를 읽지 못했다: {total!r}")
    return DbState(
        allowed=tuple(AllowedRow(r["email"], r["role"], r["created_at"]) for r in allowed),
        users=tuple(
            UserRow(r["id"], r["email"], r["google_sub"], r["display_name"], r["created_at"])
            for r in users
        ),
        sessions=tuple(
            SessionRow(r["token_hash"], r["user_id"], r["email"], r["expires_at"], r["created_at"])
            for r in sessions
        ),
        session_total=total,
    )


async def read_state(database_url: str, *, emails: Sequence[str]) -> DbState:
    conn = await connect_read_only(database_url)
    try:
        return await read_db_state(conn, emails=emails)
    finally:
        await conn.close()


def _sql_email(email: str) -> str:
    return "lower('" + email.replace("'", "''") + "')"


def _allow_as_user_sql(email: str) -> str:
    # README의 "한 사람을 넣습니다. 이미 있으면 역할만 바꿉니다."와 같은 꼴.
    return (
        "INSERT INTO allowed_emails (email, role)\n"
        f"VALUES ({_sql_email(email)}, 'user')\n"
        "ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role;"
    )


def _remove_from_allowlist_sql(email: str) -> str:
    # README의 "한 사람을 뺍니다."와 같은 꼴.
    value = _sql_email(email)
    return (
        "BEGIN;\n"
        "DELETE FROM login_sessions\n"
        f"WHERE user_id IN (SELECT id FROM users WHERE email = {value});\n"
        f"DELETE FROM allowed_emails WHERE email = {value};\n"
        "COMMIT;"
    )


def _delete_user_sql(email: str) -> str:
    return (
        "-- 그 사람의 login_sessions 행도 함께 지워진다(ON DELETE CASCADE).\n"
        f"DELETE FROM users WHERE email = {_sql_email(email)};"
    )


def precheck_problems(
    state: DbState, *, allowed_email: str, denied_email: str
) -> list[PrecheckProblem]:
    """testcase.md 두 표의 "로그인 전" 줄과 다른 조건. 모두 맞으면 빈 목록이다.

    A가 허용 목록에 `user`로 있다, A의 `users` 행이 없다, B가 허용 목록에 없다, B의 `users` 행이
    없다. A의 `login_sessions` 행은 A의 `users` 행이 없으면 있을 수 없다(외래 키).
    """
    a, b = allowed_email.lower(), denied_email.lower()
    problems: list[PrecheckProblem] = []
    allowed_a = state.allowed_for(a)
    if not allowed_a:
        problems.append(
            PrecheckProblem(
                f"계정 A({a})가 허용 목록에 없다. user로 있어야 한다.", _allow_as_user_sql(a)
            )
        )
    elif allowed_a[0].role != "user":
        problems.append(
            PrecheckProblem(
                f"계정 A({a})의 허용 목록의 역할이 user가 아니다(지금: {allowed_a[0].role}).",
                _allow_as_user_sql(a),
            )
        )
    if state.users_for(a):
        problems.append(
            PrecheckProblem(
                f"계정 A({a})의 users 행이 있다. 로그인 전에는 없어야 한다.", _delete_user_sql(a)
            )
        )
    if state.allowed_for(b):
        problems.append(
            PrecheckProblem(
                f"계정 B({b})가 허용 목록에 있다. 없어야 한다.", _remove_from_allowlist_sql(b)
            )
        )
    if state.users_for(b):
        problems.append(
            PrecheckProblem(f"계정 B({b})의 users 행이 있다. 없어야 한다.", _delete_user_sql(b))
        )
    return problems


async def precheck(
    database_url: str, *, allowed_email: str, denied_email: str
) -> list[PrecheckProblem]:
    """점검 전 상태 확인(TC-1.7.2). 데이터베이스를 읽기만 하고, 맞추는 SQL은 실행하지 않는다."""
    state = await read_state(database_url, emails=(allowed_email, denied_email))
    return precheck_problems(state, allowed_email=allowed_email, denied_email=denied_email)


# --- 브라우저의 상태 -------------------------------------------------------------------------


@dataclass(frozen=True)
class CookieState:
    """쿠키 하나. 값은 담지 않고 그 SHA-256만 담는다(repr에도 넣지 않는다)."""

    name: str
    path: str
    http_only: bool
    secure: bool
    same_site: str
    value_sha256: str = field(repr=False)


@dataclass(frozen=True)
class FetchResult:
    """화면 안에서 부른 요청의 결과. body는 JSON 객체로 읽혔을 때만 있다."""

    status: int
    body: dict[str, object] | None


@dataclass(frozen=True)
class SentCookies:
    """한 요청에 브라우저가 붙인 쿠키의 이름들. 사람이 "쿠키가 없습니다"를 대조할 때 본다."""

    request: str
    names: tuple[str, ...]


@dataclass(frozen=True)
class BrowserState:
    url: str
    # 대역 서버가 본 Set-Cookie대로라면 브라우저에 남아 있어야 할 쿠키(`CookieJar`).
    cookies: tuple[CookieState, ...]
    me: FetchResult | None = None
    logout_status: int | None = None
    # 이 시점의 기준이 된 요청에 브라우저가 실제로 붙인 쿠키.
    sent: SentCookies | None = None

    def cookies_named(self, name: str) -> tuple[CookieState, ...]:
        return tuple(cookie for cookie in self.cookies if cookie.name == name)


@dataclass(frozen=True)
class Snapshot:
    db: DbState
    browser: BrowserState


def default_cookie_path(request_path: str) -> str:
    """Path 속성이 없는 `Set-Cookie`의 경로(RFC 6265 5.1.4의 default-path)."""
    if not request_path.startswith("/") or request_path.count("/") == 1:
        return "/"
    return request_path[: request_path.rindex("/")]


def cookie_path_matches(request_path: str, cookie_path: str) -> bool:
    """브라우저가 이 경로의 요청에 그 경로의 쿠키를 붙이는가(RFC 6265 5.1.4의 path-match)."""
    if request_path == cookie_path:
        return True
    return request_path.startswith(cookie_path) and (
        cookie_path.endswith("/") or request_path[len(cookie_path)] == "/"
    )


@dataclass(frozen=True)
class CookieMismatch:
    """대역 서버가 센 쿠키와 브라우저가 요청에 붙인 쿠키가 다른 것 하나.

    kind는 넷 가운데 하나다. missing은 붙여야 할 쿠키를 붙이지 않은 것, unexpected는 이번 점검에서
    심지 않은 쿠키를 붙인 것, different는 붙인 쿠키의 값이 심은 값과 다른 것, kept는 이번 점검에서
    지운 쿠키를 그 값 그대로 다시 붙인 것이다.
    """

    kind: str
    name: str
    request: str

    def text(self) -> str:
        if self.kind == "missing":
            return (
                f"브라우저: {self.request}에 {self.name} 쿠키를 붙이지 않았다. 대역 서버가 본 "
                "Set-Cookie대로라면 붙어 있어야 한다."
            )
        if self.kind == "unexpected":
            return (
                f"브라우저: {self.request}에 이번 점검에서 심지 않은 {self.name} 쿠키를 붙였다. "
                "새 게스트 창에서 시작했는지 확인한다."
            )
        if self.kind == "kept":
            # 새 게스트 창에서 다시 해도 같은 결과가 나오므로, 새 창이 아니라 지우는 Set-Cookie를
            # 가리킨다(4차 리뷰 BEH-1).
            return (
                f"브라우저: {self.request}에 이번 점검에서 지운 {self.name} 쿠키를 다시 붙였다. "
                "브라우저가 지우는 Set-Cookie를 받아들이지 않았으므로, 그 응답의 Set-Cookie "
                "속성(Path, SameSite, Secure 등)을 확인한다."
            )
        return (
            f"브라우저: {self.request}에 붙인 {self.name} 쿠키의 값이 대역 서버가 본 Set-Cookie의 "
            "값과 다르다."
        )


def _cookie_expiry(cookie: SetCookie, at: datetime) -> datetime | None:
    """그 Set-Cookie를 at에 받은 쿠키가 만료되는 시각. Max-Age가 Expires보다 앞선다(RFC 6265)."""
    if cookie.max_age is not None:
        return at + timedelta(seconds=cookie.max_age)
    return cookie.expires


def _deletes(cookie: SetCookie, at: datetime) -> bool:
    """at에 받은 그 Set-Cookie가 쿠키를 지우는 것인가(만료 시각이 이미 지났다)."""
    expires_at = _cookie_expiry(cookie, at)
    return expires_at is not None and expires_at <= at


class CookieJar:
    """백엔드가 보낸 `Set-Cookie`를 브라우저처럼 쌓아, 브라우저에 남아 있어야 할 쿠키를 센다.

    쿠키는 이름과 경로로 구별한다. 그래서 지우는 `Set-Cookie`는 이름과 경로가 모두 같을 때에만
    지운다. 이름만 보고 지우면, 경로가 틀려 실제 브라우저에서는 지워지지 않는 쿠키를 지워졌다고
    센다.

    지운 쿠키는 그 이름과 경로, 값(의 SHA-256)을 기억한다. 브라우저가 지우는 `Set-Cookie`를
    받아들이지 않고 그 쿠키를 다시 붙이면, 심지 않은 쿠키가 아니라 지운 쿠키로 보고하기
    위해서다(4차 리뷰 BEH-1).
    """

    def __init__(self) -> None:
        self._held: dict[tuple[str, str], tuple[CookieState, datetime | None]] = {}
        self._deleted: dict[tuple[str, str], str] = {}

    def copy(self) -> Self:
        jar = type(self)()
        jar._held = dict(self._held)
        jar._deleted = dict(self._deleted)
        return jar

    def apply(self, exchange: Exchange) -> None:
        request_path = urlsplit(exchange.target).path
        for cookie in exchange.set_cookies:
            path = cookie.path or default_cookie_path(request_path)
            expires_at = _cookie_expiry(cookie, exchange.at)
            key = (cookie.name, path)
            if _deletes(cookie, exchange.at):
                removed = self._held.pop(key, None)
                if removed is not None:
                    self._deleted[key] = removed[0].value_sha256
                continue
            held = CookieState(
                name=cookie.name,
                path=path,
                http_only=cookie.http_only,
                secure=cookie.secure,
                same_site=cookie.same_site,
                value_sha256=cookie.value_sha256,
            )
            self._held[key] = (held, expires_at)

    def cookies(self, at: datetime) -> tuple[CookieState, ...]:
        """그 시각에 만료되지 않은 쿠키. 받은 순서대로다."""
        return tuple(
            cookie
            for cookie, expires_at in self._held.values()
            if expires_at is None or at < expires_at
        )

    def compare(self, exchange: Exchange) -> list[CookieMismatch]:
        """요청에 브라우저가 붙인 쿠키를, 경로가 맞아 붙어 있어야 할 쿠키와 견준다."""
        request_path = urlsplit(exchange.target).path
        request = f"{exchange.method} {request_path}"
        expected = [
            cookie
            for cookie in self.cookies(exchange.at)
            if cookie_path_matches(request_path, cookie.path)
        ]
        mismatches: list[CookieMismatch] = []
        for cookie in expected:
            values = {sent.value_sha256 for sent in exchange.sent if sent.name == cookie.name}
            if not values:
                mismatches.append(CookieMismatch("missing", cookie.name, request))
            elif cookie.value_sha256 not in values:
                mismatches.append(CookieMismatch("different", cookie.name, request))
        expected_names = {cookie.name for cookie in expected}
        for sent in exchange.sent:
            if sent.name not in expected_names:
                kind = "kept" if self._was_deleted(sent, request_path) else "unexpected"
                mismatches.append(CookieMismatch(kind, sent.name, request))
        return mismatches

    def _was_deleted(self, sent: SentCookie, request_path: str) -> bool:
        """이 요청에 붙은 쿠키가, 경로가 맞아 이 요청에 붙었을 지운 쿠키와 이름과 값이 같은가."""
        return any(
            name == sent.name
            and value_sha256 == sent.value_sha256
            and cookie_path_matches(request_path, path)
            for (name, path), value_sha256 in self._deleted.items()
        )


class BrowserWatch:
    """한 점검 동안 대역 서버를 지난 요청과 응답으로 브라우저를 따라간다. 점검마다 새로 만든다.

    since는 이 점검을 시작할 때 받아 둔 대역 서버의 순번(`FrontendStandIn.tick`)이다.
    """

    def __init__(self, frontend_url: str, *, since: int = 0) -> None:
        self._frontend_url = frontend_url
        self._since = since
        self._jar = CookieJar()
        # 기록마다, 그 응답까지 반영한 셈. (기록의 순번, 셈)이다. 요청을 보낸 때의 셈을 찾는다.
        self._history: list[tuple[int, CookieJar]] = []
        self._url = ""
        # 같은 쿠키의 같은 어긋남은 요청마다 되풀이되므로, 시점마다 처음 본 것 하나만 보고한다.
        self._problems: dict[tuple[str, str], CookieMismatch] = {}
        # 로그인 시작의 응답이 diegesis_oauth_state를 심은 Set-Cookie. 그 쿠키는 결과 처리가 곧바로
        # 지우므로, 로그인 후의 셈에는 남지 않는다. 그래서 심을 때의 속성을 따로 둔다.
        self._login_state_cookie: SetCookie | None = None

    def belongs(self, exchange: Exchange) -> bool:
        """이 점검에서 따라갈 요청인가.

        이 점검을 시작하기 전에 대역 서버가 받은 요청은 앞 점검의 창이 보낸 것이다. 그 응답이 늦게
        끝나 이 점검이 시작한 뒤에 기록되어도, 셈에 넣거나 기다리는 요청으로 쓰지 않는다. 이 점검의
        빈 셈과 견주면 심지 않은 쿠키로 거짓 보고된다(4차 리뷰 COR-2). 순번이 없는 기록은 이 점검의
        것으로 본다.
        """
        return exchange.received is None or exchange.received > self._since

    def observe(self, exchange: Exchange) -> None:
        # 쿠키는 게스트 창의 화면 이동과 /api 요청에서만 대조한다. 대역 서버에는 다른 창에 남은 탭이
        # 보낸 요청(끈 Vite의 재연결 요청, 화면의 아이콘 같은 것)도 오는데, 거기 붙은 평소 창의
        # 쿠키는 표의 브라우저가 아니다(ADR-032).
        if exchange.navigation or _is_api(exchange.target):
            # 요청은 그 응답보다 먼저 갔으므로, 응답의 Set-Cookie를 반영하기 전의 셈과 견준다.
            for mismatch in self._jar_when_sent(exchange).compare(exchange):
                self._problems.setdefault((mismatch.kind, mismatch.name), mismatch)
        self._jar.apply(exchange)
        if exchange.recorded is not None:
            self._history.append((exchange.recorded, self._jar.copy()))
        if (exchange.method, exchange.target) == ("GET", LOGIN_PATH):
            for cookie in exchange.set_cookies:
                if cookie.name == STATE_COOKIE and not _deletes(cookie, exchange.at):
                    self._login_state_cookie = cookie
        if exchange.navigation and not _is_api(exchange.target):
            self._url = self._frontend_url + exchange.target

    def _jar_when_sent(self, exchange: Exchange) -> CookieJar:
        """브라우저가 그 요청을 보낸 때까지 받은 응답만 반영한 셈.

        브라우저가 함께 보낸 요청은 응답이 끝나는 차례가 보낸 차례와 다르다. 뒤에 보낸 요청의 응답이
        먼저 끝나 쿠키를 지워도, 앞의 요청은 지우기 전에 보냈다(3차 리뷰 COR-2). 순번이 없는 기록은
        기록된 차례대로 보냈다고 본다.
        """
        if exchange.received is None:
            return self._jar
        before = [
            (recorded, jar) for recorded, jar in self._history if recorded < exchange.received
        ]
        return max(before, key=lambda item: item[0])[1] if before else CookieJar()

    def state(
        self,
        request: Exchange,
        *,
        me: FetchResult | None = None,
        logout_status: int | None = None,
    ) -> BrowserState:
        """request를 기준으로 한 브라우저의 상태."""
        sent = SentCookies(
            f"{request.method} {urlsplit(request.target).path}",
            tuple(cookie.name for cookie in request.sent),
        )
        return BrowserState(
            url=self._url,
            cookies=self._jar.cookies(request.at),
            me=me,
            logout_status=logout_status,
            sent=sent,
        )

    @property
    def login_state_cookie(self) -> SetCookie | None:
        """이 점검에서 로그인 시작의 응답이 diegesis_oauth_state를 심은 Set-Cookie.

        로그인 시작을 여러 번 했으면 마지막 것이다. 브라우저는 나중에 심은 쿠키로 결과 처리에 간다.
        지우는 Set-Cookie와 다른 응답의 Set-Cookie는 보지 않는다. 보지 못했으면 None이다.
        """
        return self._login_state_cookie

    def take_problems(self) -> list[str]:
        """지난 시점 뒤로 본 쿠키의 어긋남. 돌려준 것은 비운다."""
        problems = [mismatch.text() for mismatch in self._problems.values()]
        self._problems.clear()
        return problems


def _display_url(url: str) -> str:
    # `/api` 아래의 주소(로그인 결과 처리)는 쿼리에 Google의 code와 state가 있으므로 쿼리를 뺀다.
    parts = urlsplit(url)
    if _is_api(url) and parts.query:
        return f"{parts.scheme}://{parts.netloc}{parts.path}?(쿼리 생략)"
    return url


# --- 표와의 대조 -----------------------------------------------------------------------------
#
# 판정의 문장은 표의 칸 이름(allowed_emails, users, login_sessions, 브라우저)으로 시작한다. 쿠키의
# 값과 token_hash의 값은 문장에 넣지 않는다.


def _time(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _hours(value: timedelta) -> int:
    return int(value.total_seconds() // 3600)


def _row_text(row: AllowedRow | UserRow | SessionRow) -> str:
    match row:
        case AllowedRow():
            return f"{row.email} role={row.role} created_at={_time(row.created_at)}"
        case UserRow():
            return (
                f"{row.email} id={row.id} google_sub={row.google_sub} "
                f"display_name={row.display_name!r} created_at={_time(row.created_at)}"
            )
        case SessionRow():
            return (
                f"{row.user_email} user_id={row.user_id} created_at={_time(row.created_at)} "
                f"expires_at={_time(row.expires_at)}"
            )


def _rows_text(rows: Sequence[AllowedRow | UserRow | SessionRow]) -> str:
    return "; ".join(_row_text(row) for row in rows) or "행 없음"


def _token_hashes(rows: Sequence[AllowedRow | UserRow | SessionRow]) -> set[str]:
    return {row.token_hash for row in rows if isinstance(row, SessionRow)}


def _unchanged(
    column: str,
    previous: Sequence[AllowedRow | UserRow | SessionRow],
    now: Sequence[AllowedRow | UserRow | SessionRow],
    label: str,
) -> list[str]:
    """ "그대로입니다"의 칸. 바로 앞 시점과 값까지 같아야 한다."""
    if tuple(previous) == tuple(now):
        return []
    message = (
        f"{column}: {label} 시점과 같아야 하는데 다르다. "
        f"{label}: {_rows_text(previous)} / 지금: {_rows_text(now)}"
    )
    if _token_hashes(previous) != _token_hashes(now):
        message += " (token_hash가 다르다)"
    return [message]


def _no_cookies(browser: BrowserState) -> list[str]:
    if not browser.cookies:
        return []
    names = ", ".join(cookie.name for cookie in browser.cookies)
    return [f"브라우저: 쿠키가 없어야 하는데 {names}가 있다."]


def _no_cookie(browser: BrowserState, name: str) -> list[str]:
    if not browser.cookies_named(name):
        return []
    return [f"브라우저: {name} 쿠키가 있다. 없어야 한다."]


def _me_status(browser: BrowserState, expected: int) -> list[str]:
    if browser.me is None:
        return [f"브라우저: GET {ME_PATH}를 부르지 않았다."]
    if browser.me.status != expected:
        return [f"브라우저: GET {ME_PATH}가 {expected}가 아니다(지금: {browser.me.status})."]
    return []


def _url(browser: BrowserState, expected: str) -> list[str]:
    if browser.url == expected:
        return []
    return [f"브라우저: 주소가 {expected}가 아니다(지금: {_display_url(browser.url)})."]


def judge_allowed_before_login(now: Snapshot, *, email: str) -> list[str]:
    """점검 1의 로그인 전."""
    mismatches: list[str] = []
    allowed = now.db.allowed_for(email)
    if len(allowed) != 1:
        mismatches.append(f"allowed_emails: A의 행이 {len(allowed)}개다. 하나여야 한다.")
    elif allowed[0].role != "user":
        mismatches.append(f"allowed_emails: A의 role이 user가 아니다(지금: {allowed[0].role}).")
    if users := now.db.users_for(email):
        mismatches.append(f"users: A의 행이 {len(users)}개 있다. 없어야 한다.")
    if sessions := now.db.sessions_for(email):
        mismatches.append(f"login_sessions: A의 행이 {len(sessions)}개 있다. 없어야 한다.")
    mismatches += _no_cookies(now.browser)
    mismatches += _me_status(now.browser, 401)
    return mismatches


def judge_allowed_after_login(
    now: Snapshot,
    *,
    before: Snapshot,
    email: str,
    login_at: datetime,
    frontend_url: str,
    prod: bool = False,
    session_ttl: timedelta = LOGIN_SESSION_TTL,
    state_cookie: SetCookie | None = None,
) -> list[str]:
    """점검 1의 로그인 후.

    prod는 운영 모드인가이고, session_ttl은 서버의 로그인 상태의 수명이다. state_cookie는 이
    점검에서 로그인 시작의 응답이 diegesis_oauth_state를 심은 Set-Cookie다
    (`BrowserWatch.login_state_cookie`). 운영 모드에서는 두 쿠키에 Secure가 붙어야 하고, 로컬
    모드에서는 붙지 않아야 한다. 서버는 FRONTEND_URL이 https일 때에만 Secure를 붙이기
    때문이다(ADR-027, ADR-035).
    """
    mismatches = _unchanged(
        "allowed_emails", before.db.allowed_for(email), now.db.allowed_for(email), "로그인 전"
    )

    users = now.db.users_for(email)
    if len(users) != 1:
        mismatches.append(f"users: A의 행이 {len(users)}개다. 하나가 생겨야 한다.")
    else:
        user = users[0]
        if user.email != email.lower():
            mismatches.append(
                f"users: email이 소문자의 {email.lower()}가 아니다(지금: {user.email})."
            )
        if not user.google_sub:
            mismatches.append("users: google_sub가 비어 있다.")
        if not user.display_name:
            mismatches.append("users: display_name이 비어 있다. A의 Google 이름이어야 한다.")
        if abs(user.created_at - login_at) > TIME_TOLERANCE:
            mismatches.append(
                "users: created_at이 방금이 아니다. 로그인한 시각"
                f"({_time(login_at)})과 1분 안이어야 한다(지금: {_time(user.created_at)})."
            )

    session_cookies = now.browser.cookies_named(SESSION_COOKIE)
    sessions = now.db.sessions_for(email)
    if len(sessions) != 1:
        mismatches.append(f"login_sessions: A의 행이 {len(sessions)}개다. 하나가 생겨야 한다.")
    else:
        session = sessions[0]
        if len(session_cookies) != 1:
            mismatches.append(
                f"login_sessions: {SESSION_COOKIE} 쿠키가 하나가 아니어서 token_hash를 "
                "대조하지 못했다."
            )
        elif session.token_hash != session_cookies[0].value_sha256:
            mismatches.append(
                f"login_sessions: token_hash가 {SESSION_COOKIE} 쿠키 값의 SHA-256과 다르다."
            )
        expected = login_at + session_ttl
        if abs(session.expires_at - expected) > TIME_TOLERANCE:
            hours = _hours(session_ttl)
            mismatches.append(
                f"login_sessions: expires_at이 로그인한 시각에 {hours}시간을 더한 시각"
                f"({_time(expected)})과 1분 안이어야 한다(지금: {_time(session.expires_at)})."
            )

    mismatches += _url(now.browser, frontend_url + "/")
    if len(session_cookies) != 1:
        mismatches.append(
            f"브라우저: {SESSION_COOKIE} 쿠키가 {len(session_cookies)}개다. 하나여야 한다."
        )
    else:
        cookie = session_cookies[0]
        if not cookie.http_only:
            mismatches.append(f"브라우저: {SESSION_COOKIE} 쿠키에 HttpOnly가 없다.")
        if cookie.same_site != "Lax":
            mismatches.append(
                f"브라우저: {SESSION_COOKIE} 쿠키의 SameSite가 Lax가 아니다"
                f"(지금: {cookie.same_site or '없음'})."
            )
        if cookie.path != "/":
            mismatches.append(
                f"브라우저: {SESSION_COOKIE} 쿠키의 Path가 /가 아니다(지금: {cookie.path})."
            )
        if prod and not cookie.secure:
            mismatches.append(
                f"브라우저: {SESSION_COOKIE} 쿠키에 Secure가 없다. https의 FRONTEND_URL에서는 "
                "붙어야 한다."
            )
        if not prod and cookie.secure:
            mismatches.append(
                f"브라우저: {SESSION_COOKIE} 쿠키에 Secure가 붙었다. http의 FRONTEND_URL에서는 "
                "붙지 않아야 한다."
            )
    mismatches += _state_cookie_secure(state_cookie, prod=prod)
    mismatches += _no_cookie(now.browser, STATE_COOKIE)
    return mismatches


def _state_cookie_secure(cookie: SetCookie | None, *, prod: bool) -> list[str]:
    """로그인 시작이 diegesis_oauth_state를 심은 Set-Cookie의 Secure.

    그 쿠키는 결과 처리가 지우므로 로그인 후의 브라우저에는 없다. 그래서 심을 때의 속성을 본다.
    로컬 모드에서 그 Set-Cookie를 보지 못한 경우는 보고하지 않는다. 그때 결과 처리가 실패하면 다른
    칸(주소와 테이블)이 표와 달라진다.
    """
    planted = f"로그인 시작(GET {LOGIN_PATH})이 심은 {STATE_COOKIE} 쿠키"
    if cookie is None:
        if not prod:
            return []
        return [
            f"브라우저: 로그인 시작(GET {LOGIN_PATH})의 응답에서 {STATE_COOKIE} 쿠키를 심는 "
            "Set-Cookie를 보지 못했다. https의 FRONTEND_URL에서는 Secure를 붙여 심어야 한다."
        ]
    if prod and not cookie.secure:
        return [f"브라우저: {planted}에 Secure가 없다. https의 FRONTEND_URL에서는 붙어야 한다."]
    if not prod and cookie.secure:
        return [
            f"브라우저: {planted}에 Secure가 붙었다. http의 FRONTEND_URL에서는 붙지 않아야 한다."
        ]
    return []


def judge_allowed_before_logout(now: Snapshot, *, after_login: Snapshot, email: str) -> list[str]:
    """점검 1의 로그아웃 전. 세 테이블은 로그인 후와 값까지 같아야 한다."""
    mismatches = [
        *_unchanged(
            "allowed_emails",
            after_login.db.allowed_for(email),
            now.db.allowed_for(email),
            "로그인 후",
        ),
        *_unchanged("users", after_login.db.users_for(email), now.db.users_for(email), "로그인 후"),
        *_unchanged(
            "login_sessions",
            after_login.db.sessions_for(email),
            now.db.sessions_for(email),
            "로그인 후",
        ),
    ]
    me = now.browser.me
    if me is None or me.status != 200:
        return mismatches + _me_status(now.browser, 200)
    body = me.body or {}
    if body.get("email") != email.lower():
        mismatches.append(
            f"브라우저: GET {ME_PATH}의 email이 A({email.lower()})가 아니다"
            f"(지금: {body.get('email')!r})."
        )
    if body.get("role") != "user":
        mismatches.append(
            f"브라우저: GET {ME_PATH}의 role이 user가 아니다(지금: {body.get('role')!r})."
        )
    users = now.db.users_for(email)
    if len(users) != 1:
        mismatches.append(
            f"브라우저: users에 A의 행이 하나가 아니어서 GET {ME_PATH}의 display_name을 "
            "대조하지 못했다."
        )
    elif body.get("display_name") != users[0].display_name:
        mismatches.append(
            f"브라우저: GET {ME_PATH}의 display_name이 users.display_name과 다르다"
            f"(지금: {body.get('display_name')!r}, users: {users[0].display_name!r})."
        )
    return mismatches


def judge_allowed_after_logout(now: Snapshot, *, before_logout: Snapshot, email: str) -> list[str]:
    """점검 1의 로그아웃 후."""
    mismatches = [
        *_unchanged(
            "allowed_emails",
            before_logout.db.allowed_for(email),
            now.db.allowed_for(email),
            "로그아웃 전",
        ),
        *_unchanged(
            "users", before_logout.db.users_for(email), now.db.users_for(email), "로그아웃 전"
        ),
    ]
    if sessions := now.db.sessions_for(email):
        mismatches.append(f"login_sessions: A의 행이 {len(sessions)}개 남아 있다. 없어야 한다.")
    if now.browser.logout_status is None:
        mismatches.append(f"브라우저: 로그아웃(POST {LOGOUT_PATH})을 부르지 않았다.")
    elif now.browser.logout_status != 204:
        mismatches.append(
            f"브라우저: 로그아웃의 응답이 204가 아니다(지금: {now.browser.logout_status})."
        )
    mismatches += _no_cookie(now.browser, SESSION_COOKIE)
    mismatches += _me_status(now.browser, 401)
    return mismatches


def judge_denied_before_login(now: Snapshot, *, email: str) -> list[str]:
    """점검 2의 로그인 전. login_sessions는 전체 행의 수를 기록하기만 한다."""
    mismatches: list[str] = []
    if allowed := now.db.allowed_for(email):
        mismatches.append(f"allowed_emails: B의 행이 {len(allowed)}개 있다. 없어야 한다.")
    if users := now.db.users_for(email):
        mismatches.append(f"users: B의 행이 {len(users)}개 있다. 없어야 한다.")
    mismatches += _no_cookies(now.browser)
    return mismatches


def judge_denied_after_attempt(
    now: Snapshot, *, before: Snapshot, email: str, frontend_url: str
) -> list[str]:
    """점검 2의 로그인 시도 후."""
    mismatches = [
        *_unchanged(
            "allowed_emails", before.db.allowed_for(email), now.db.allowed_for(email), "로그인 전"
        ),
        *_unchanged("users", before.db.users_for(email), now.db.users_for(email), "로그인 전"),
    ]
    if now.db.session_total != before.db.session_total:
        mismatches.append(
            "login_sessions: 전체 행의 수가 로그인 전과 다르다"
            f"(로그인 전: {before.db.session_total}, 지금: {now.db.session_total})."
        )
    mismatches += _url(now.browser, frontend_url + NOT_ALLOWED_PATH)
    mismatches += _no_cookie(now.browser, SESSION_COOKIE)
    mismatches += _no_cookie(now.browser, STATE_COOKIE)
    mismatches += _me_status(now.browser, 401)
    return mismatches


# --- 출력 ------------------------------------------------------------------------------------


def _token_relation(session: SessionRow, browser: BrowserState) -> str:
    cookies = browser.cookies_named(SESSION_COOKIE)
    if len(cookies) != 1:
        return f"token_hash는 대조하지 않음({SESSION_COOKIE} 쿠키가 {len(cookies)}개)"
    if session.token_hash == cookies[0].value_sha256:
        return f"token_hash는 {SESSION_COOKIE} 쿠키 값의 SHA-256과 같다"
    return f"token_hash는 {SESSION_COOKIE} 쿠키 값의 SHA-256과 다르다"


def _cookie_text(cookie: CookieState) -> str:
    flags = [f"Path={cookie.path}", f"SameSite={cookie.same_site or '(없음)'}"]
    flags.append("HttpOnly" if cookie.http_only else "HttpOnly 없음")
    flags.append("Secure" if cookie.secure else "Secure 없음")
    return f"{cookie.name}: " + ", ".join(flags)


def render_snapshot(
    title: str, snapshot: Snapshot, *, allowed_email: str, denied_email: str
) -> str:
    """한 시점의 세 테이블과 브라우저의 상태. 쿠키의 값과 token_hash의 값은 출력하지 않는다."""
    db, browser = snapshot.db, snapshot.browser
    accounts = (("A", allowed_email), ("B", denied_email))
    lines = [f"=== {title}", "allowed_emails"]
    for label, email in accounts:
        lines.append(f"  {label} {email}: {_rows_text(db.allowed_for(email))}")
    lines.append("users")
    for label, email in accounts:
        lines.append(f"  {label} {email}: {_rows_text(db.users_for(email))}")
    lines.append(f"login_sessions (전체 {db.session_total}행)")
    for label, email in accounts:
        sessions = db.sessions_for(email)
        if not sessions:
            lines.append(f"  {label} {email}: 행 없음")
        for session in sessions:
            relation = _token_relation(session, browser)
            lines.append(f"  {label} {_row_text(session)}, {relation}")
    lines.append("브라우저")
    lines.append(f"  주소: {_display_url(browser.url) or '(아직 연 화면 없음)'}")
    if browser.cookies:
        lines.append("  쿠키:")
        lines.extend(f"    {_cookie_text(cookie)}" for cookie in browser.cookies)
    else:
        lines.append("  쿠키: 없음")
    if browser.sent is not None:
        names = ", ".join(browser.sent.names) or "없음"
        lines.append(f"  보낸 쿠키({browser.sent.request}): {names}")
    if browser.me is not None:
        body = json.dumps(browser.me.body, ensure_ascii=False) if browser.me.body else ""
        lines.append(f"  GET {ME_PATH}: {browser.me.status} {body}".rstrip())
    if browser.logout_status is not None:
        lines.append(f"  POST {LOGOUT_PATH}: {browser.logout_status}")
    return "\n".join(lines)


def render_preflight(problems: Sequence[PreflightProblem]) -> str:
    lines = ["점검을 시작하기 전의 확인에서 어긋난 것이 있어, 점검을 시작하지 않고 끝낸다.", ""]
    for number, problem in enumerate(problems, start=1):
        lines.append(f"{number}. {problem.problem}")
        lines.append("   고치는 방법:")
        lines.extend(f"     {line}" for line in problem.fix.splitlines())
        lines.append("")
    return "\n".join(lines).rstrip()


# 스크립트가 판정하지 못하는 칸. 스크립트는 계정 A의 Google 이름을 모른다. 결과는 이 칸까지 판정한
# 것처럼 말하지 않는다(3차 리뷰 BEH-2).
DISPLAY_NAME_NOTE = (
    "users.display_name과 GET /api/me의 display_name이 계정 A의 Google 이름인지는 스크립트가 알 수 "
    "없으므로, 시점마다 출력된 display_name을 보고 사람이 대조한다."
)


def render_report(mismatches: Sequence[str]) -> str:
    if not mismatches:
        lines = ["=== 결과", "스크립트가 판정하는 칸은 모든 시점에서 testcase.md의 표와 같다."]
    else:
        lines = ["=== 결과", f"testcase.md의 표와 다른 것이 {len(mismatches)}개 있다."]
        lines.extend(f"- {mismatch}" for mismatch in mismatches)
    lines.append(DISPLAY_NAME_NOTE)
    return "\n".join(lines)


def render_partial_report(found: Sequence[str]) -> str:
    """끝내지 못한 점검에서 그때까지 표와 다른 것. 점검을 끝내지 못했으므로 결과가 아니다."""
    lines = [
        "=== 끝내지 못한 점검의 중간 결과",
        f"점검을 끝내기 전까지 testcase.md의 표와 다른 것이 {len(found)}개 있었다.",
    ]
    lines.extend(f"- {mismatch}" for mismatch in found)
    return "\n".join(lines)


# --- 점검을 진행하는 층 ----------------------------------------------------------------------
#
# 아래는 위의 순수 함수들을 부르기만 한다. 판정과 출력의 규칙을 여기에 두지 않는다.


class CheckAbortedError(Exception):
    """점검을 끝내지 못했다. 메시지는 사람에게 보여 줄 안내다.

    found는 끝내기 전까지 모은 표와 다른 것이다. main이 4로 끝내기 전에 보여 준다. 쿠키의 대조
    결과는 스냅숏에 찍히지 않으므로, 버리면 다시 볼 길이 없다(3차 리뷰 COR-3).
    """

    def __init__(self, message: str, *, found: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.found = tuple(found)


def _http_get(
    backend_url: str, path: str, *, context: ssl.SSLContext | None = None
) -> tuple[int, str | None] | None:
    """백엔드에 GET을 보내 상태 코드와 Location을 돌려준다. 닿지 못하면 None.

    https의 주소에는 HTTPS로 보내며, context(기본값은 대역 서버와 같은 `_verifying_context()`)로
    인증서와 호스트 이름을 확인한다. 확인하지 못하면 닿지 못한 것(None)으로 본다. 리디렉션을
    따라가지 않는다. 응답의 Set-Cookie와 본문은 읽기만 하고 버린다.
    """
    parts = urlsplit(backend_url)
    host = parts.hostname or "localhost"
    conn: http.client.HTTPConnection
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(
            host,
            parts.port or 443,
            timeout=PREFLIGHT_TIMEOUT_SECONDS,
            context=context if context is not None else _verifying_context(),
        )
    else:
        conn = http.client.HTTPConnection(host, parts.port or 80, timeout=PREFLIGHT_TIMEOUT_SECONDS)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        response.read()
        return response.status, response.getheader("Location")
    except OSError, http.client.HTTPException:
        return None
    finally:
        conn.close()


async def _preflight_health(settings: CheckSettings) -> tuple[int, str | None] | None:
    """점검 전의 헬스체크. 운영 모드는 닿지 못하면 쉬었다가 다시 묻는다(PROD_HEALTH_ATTEMPTS)."""
    attempts = PROD_HEALTH_ATTEMPTS if settings.prod else 1
    for attempt in range(1, attempts + 1):
        health = _http_get(settings.backend_url, HEALTH_PATH)
        if health is not None or attempt == attempts:
            return health
        print(
            f"백엔드가 응답하지 않는다. 잠든 Cloud Run이 깨어나기를 기다려 다시 묻는다"
            f"({attempt}/{attempts - 1}).",
            flush=True,
        )
        await asyncio.sleep(PROD_HEALTH_RETRY_SECONDS)
    return None


async def preflight(settings: CheckSettings, args: Args) -> list[PreflightProblem]:
    """점검을 시작하기 전의 네 확인. 서버가 응답하지 않으면 나머지는 보지 않는다."""
    health = await _preflight_health(settings)
    problems = health_problems(
        health[0] if health else None, backend_url=settings.backend_url, prod=settings.prod
    )
    if problems:
        return problems

    login = _http_get(settings.backend_url, LOGIN_PATH)
    problems += login_redirect_problems(
        login[0] if login else None,
        login[1] if login else None,
        frontend_url=settings.frontend_url,
        prod=settings.prod,
    )

    try:
        found = await precheck(
            settings.database_url,
            allowed_email=args.allowed_email,
            denied_email=args.denied_email,
        )
    except DATABASE_ERRORS as error:
        # 예외의 메시지에는 데이터베이스의 사용자 이름 같은 것이 들어 있으므로 이름만 보여 준다.
        problems.append(database_problem(settings, type(error).__name__))
    else:
        connect = NEON_SQL_EDITOR if settings.prod else PSQL
        problems += [
            PreflightProblem(
                problem=item.problem,
                fix=(
                    "아래 SQL을 실행한다. 스크립트는 실행하지 않는다. "
                    f"접속은 {connect}\n{item.fix_sql}"
                ),
            )
            for item in found
        ]

    problems += frontend_port_problems(
        settings.frontend_url,
        in_use=port_in_use(settings.frontend_host, settings.frontend_port),
    )
    return problems


# 사람에게 하는 안내의 이름. 테스트는 이 이름으로 안내를 받은 사람을 흉내 낸다.
STEP_OPEN = "open"
STEP_REOPEN = "reopen"
STEP_LOG_IN = "log_in"
STEP_ME = "me"
STEP_LOG_OUT = "log_out"


def _ask(step: str, message: str) -> None:
    """사람에게 다음에 할 일을 안내한다."""
    print(f"\n>>> {message} (최대 {LOGIN_WAIT_SECONDS // 60}분 기다립니다)", flush=True)


def _is_me(exchange: Exchange) -> bool:
    return (exchange.method, exchange.target) == ("GET", ME_PATH)


def _is_logout(exchange: Exchange) -> bool:
    return (exchange.method, exchange.target) == ("POST", LOGOUT_PATH)


def _is_callback(exchange: Exchange) -> bool:
    return (exchange.method, exchange.target) == ("GET", CALLBACK_PATH)


def _is_page(exchange: Exchange) -> bool:
    return exchange.navigation and not _is_api(exchange.target)


async def _wait_for(
    exchanges: asyncio.Queue[Exchange],
    watch: BrowserWatch,
    wanted: Callable[[Exchange], bool],
    what: str,
) -> Exchange:
    """wanted에 맞는 요청이 대역 서버를 지나갈 때까지 기다린다.

    그사이 지난 요청과 응답도 모두 watch에 넣는다. 쿠키의 셈은 빠짐없이 보아야 맞는다. 다만 이
    점검을 시작하기 전에 대역 서버가 받은 요청(`BrowserWatch.belongs`)은 넣지도, 기다리는 요청으로
    쓰지도 않는다.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + LOGIN_WAIT_SECONDS
    while True:
        try:
            exchange = await asyncio.wait_for(
                exchanges.get(), timeout=max(deadline - loop.time(), 0)
            )
        except TimeoutError:
            raise CheckAbortedError(
                f"{LOGIN_WAIT_SECONDS // 60}분 안에 다음 요청이 대역 서버를 지나가지 않았다: "
                f"{what}. "
                "터미널의 안내대로 했는지 확인하고 다시 실행한다. Google이 로그인을 막았다면 그 "
                "화면의 안내를 사람이 확인한다."
            ) from None
        if not watch.belongs(exchange):
            continue
        watch.observe(exchange)
        if wanted(exchange):
            return exchange


def _fetched(exchange: Exchange) -> FetchResult:
    return FetchResult(status=exchange.status, body=exchange.body)


async def _snapshot(settings: CheckSettings, args: Args, browser: BrowserState) -> Snapshot:
    db = await read_state(settings.database_url, emails=(args.allowed_email, args.denied_email))
    return Snapshot(db=db, browser=browser)


def _report(title: str, snapshot: Snapshot, args: Args) -> None:
    print(
        "\n"
        + render_snapshot(
            title, snapshot, allowed_email=args.allowed_email, denied_email=args.denied_email
        ),
        flush=True,
    )


def _tagged(title: str, mismatches: list[str]) -> list[str]:
    return [f"[{title}] {mismatch}" for mismatch in mismatches]


async def _check_allowed(
    exchanges: asyncio.Queue[Exchange], settings: CheckSettings, args: Args, found: list[str]
) -> None:
    """점검 1: 허용된 계정 A의 로그인과 로그아웃 (TC-1.7.3). 표와 다른 것은 found에 더한다.

    끝내지 못하면, 그 시점에 이미 본 쿠키의 어긋남도 found에 더한 뒤 예외를 그대로 낸다.
    """
    email, frontend = args.allowed_email, settings.frontend_url
    watch = BrowserWatch(frontend)

    title = "점검 1 · 로그인 전"
    try:
        _ask(
            STEP_OPEN,
            f"브라우저에서 새 게스트 창을 열고(Chrome은 프로필 메뉴의 '게스트') {frontend}/ 를 연 "
            "뒤, 화면의 [내 정보 확인]을 누르세요.",
        )
        me = await _wait_for(exchanges, watch, _is_me, f"GET {ME_PATH}")
        before = await _snapshot(settings, args, watch.state(me, me=_fetched(me)))
        _report(title, before, args)
        found += _tagged(
            title, judge_allowed_before_login(before, email=email) + watch.take_problems()
        )

        title = "점검 1 · 로그인 후"
        _ask(
            STEP_LOG_IN,
            f"화면의 [Google로 로그인]을 누르고, Google 화면에서 계정 A({email})를 고르세요. "
            "비밀번호를 물으면 직접 넣습니다.",
        )
        callback = await _wait_for(
            exchanges, watch, _is_callback, f"로그인 결과 처리(GET {CALLBACK_PATH})"
        )
        landing = await _wait_for(exchanges, watch, _is_page, "결과 처리가 보낸 화면")
        after_login = await _snapshot(settings, args, watch.state(landing))
        _report(title, after_login, args)
        found += _tagged(
            title,
            judge_allowed_after_login(
                after_login,
                before=before,
                email=email,
                login_at=callback.at,
                frontend_url=frontend,
                prod=settings.prod,
                session_ttl=settings.session_ttl,
                state_cookie=watch.login_state_cookie,
            )
            + watch.take_problems(),
        )

        # 두 시점 사이에는 GET /api/me를 한 번 부른 것만 있다.
        title = "점검 1 · 로그아웃 전"
        _ask(STEP_ME, "화면의 [내 정보 확인]을 누르세요.")
        me = await _wait_for(exchanges, watch, _is_me, f"GET {ME_PATH}")
        before_logout = await _snapshot(settings, args, watch.state(me, me=_fetched(me)))
        _report(title, before_logout, args)
        found += _tagged(
            title,
            judge_allowed_before_logout(before_logout, after_login=after_login, email=email)
            + watch.take_problems(),
        )

        title = "점검 1 · 로그아웃 후"
        _ask(
            STEP_LOG_OUT,
            "화면의 [로그아웃]을 누르세요. 화면이 로그아웃한 뒤 내 정보를 한 번 더 확인합니다.",
        )
        logout = await _wait_for(exchanges, watch, _is_logout, f"POST {LOGOUT_PATH}")
        me = await _wait_for(exchanges, watch, _is_me, f"GET {ME_PATH}")
        after_logout = await _snapshot(
            settings, args, watch.state(me, me=_fetched(me), logout_status=logout.status)
        )
        _report(title, after_logout, args)
        found += _tagged(
            title,
            judge_allowed_after_logout(after_logout, before_logout=before_logout, email=email)
            + watch.take_problems(),
        )
    except (CheckAbortedError, *DATABASE_ERRORS):
        found += _tagged(title, watch.take_problems())
        raise


async def _check_denied(
    exchanges: asyncio.Queue[Exchange],
    settings: CheckSettings,
    args: Args,
    found: list[str],
    *,
    since: int,
) -> None:
    """점검 2: 허용 목록 밖 계정 B의 로그인 시도 (TC-1.7.4). 표와 다른 것은 found에 더한다.

    since는 점검 2를 시작할 때 받아 둔 대역 서버의 순번이다. 끝내지 못하면, 그 시점에 이미 본
    쿠키의 어긋남도 found에 더한 뒤 예외를 그대로 낸다.
    """
    email, frontend = args.denied_email, settings.frontend_url
    # 새 게스트 창은 쿠키가 없는 브라우저이므로 새로 따라간다. 점검 1의 창이 since 전에 보낸
    # 요청(로그아웃을 겹쳐 누른 것 등)은, 응답이 늦게 끝나 지금 뒤에 기록되어도 보지 않는다.
    watch = BrowserWatch(frontend, since=since)

    title = "점검 2 · 로그인 전"
    try:
        _ask(
            STEP_REOPEN,
            f"열려 있는 게스트 창을 모두 닫고, 새 게스트 창에서 {frontend}/ 를 연 뒤 "
            "화면의 [내 정보 확인]을 누르세요.",
        )
        # 사람이 점검 1의 창에서 늦게 누른 버튼의 요청은 since 뒤에도 온다. 그것을 점검 2의 대상으로
        # 쓰면 새 창을 열기도 전에 판정하고 다음 안내로 넘어간다. 그 요청은 화면 이동이 아니므로, 새
        # 창이 화면을 연 뒤에 온 GET /api/me로 판정한다(4차 리뷰 COR-1).
        await _wait_for(exchanges, watch, _is_page, f"새 게스트 창이 연 화면({frontend}/)")
        me = await _wait_for(exchanges, watch, _is_me, f"GET {ME_PATH}")
        before = await _snapshot(settings, args, watch.state(me, me=_fetched(me)))
        _report(title, before, args)
        found += _tagged(
            title, judge_denied_before_login(before, email=email) + watch.take_problems()
        )

        title = "점검 2 · 로그인 시도 후"
        _ask(
            STEP_LOG_IN,
            f"화면의 [Google로 로그인]을 누르고, Google 화면에서 계정 B({email})를 고르세요. "
            "계정 A가 보이면 '다른 계정 사용'을 고릅니다.",
        )
        await _wait_for(exchanges, watch, _is_callback, f"로그인 결과 처리(GET {CALLBACK_PATH})")
        await _wait_for(exchanges, watch, _is_page, "결과 처리가 보낸 화면")
        _ask(STEP_ME, "화면의 [내 정보 확인]을 누르세요.")
        me = await _wait_for(exchanges, watch, _is_me, f"GET {ME_PATH}")
        after = await _snapshot(settings, args, watch.state(me, me=_fetched(me)))
        _report(title, after, args)
        found += _tagged(
            title,
            judge_denied_after_attempt(after, before=before, email=email, frontend_url=frontend)
            + watch.take_problems(),
        )
    except (CheckAbortedError, *DATABASE_ERRORS):
        found += _tagged(title, watch.take_problems())
        raise


async def run_checks(settings: CheckSettings, args: Args) -> list[str]:
    """대역 서버를 띄우고 사람에게 안내하며 두 점검을 차례로 하고, 표와 다른 것을 모은다.

    끝내지 못하면 CheckAbortedError를 내고, 그때까지 모은 것을 그 예외의 found에 싣는다.
    """
    loop = asyncio.get_running_loop()
    exchanges: asyncio.Queue[Exchange] = asyncio.Queue()

    def observe(exchange: Exchange) -> None:
        # 대역 서버의 스레드에서 불린다. 점검이 끝나 이벤트 루프가 닫혔으면 버린다.
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(exchanges.put_nowait, exchange)

    if settings.prod:
        # 운영 모드의 대역 서버는 HTTPS로 받고, 백엔드로 HTTPS로 넘기며 그 인증서를 확인한다
        # (ADR-035). 백엔드의 컨텍스트는 넘기지 않는다. 대역 서버의 기본값이 인증서를 확인한다.
        if settings.tls is None:
            raise ValueError(
                "운영 모드의 대역 서버에는 TLS 설정(--tls-cert, --tls-key)이 필요하다."
            )
        stand_in = FrontendStandIn(
            listen_host=settings.frontend_host,
            listen_port=settings.frontend_port,
            backend_url=settings.backend_url,
            observe=observe,
            tls=settings.tls,
            backend_https=True,
        )
    else:
        stand_in = FrontendStandIn(
            listen_host=settings.frontend_host,
            listen_port=settings.frontend_port,
            backend_url=settings.backend_url,
            observe=observe,
        )
    try:
        stand_in.start()
    except OSError as error:
        raise CheckAbortedError(
            f"대역 서버를 {settings.frontend_url}에 띄우지 못했다: {type(error).__name__}. "
            "프론트엔드의 개발 서버가 떠 있으면 끈다."
        ) from None
    print(f"\n대역 서버가 {settings.frontend_url}에서 받고 있다.", flush=True)
    found: list[str] = []
    try:
        await _check_allowed(exchanges, settings, args, found)
        await _check_denied(exchanges, settings, args, found, since=stand_in.tick())
    except CheckAbortedError as error:
        raise CheckAbortedError(str(error), found=found) from None
    except DATABASE_ERRORS as error:
        which = "운영의 데이터베이스" if settings.prod else "개발용 데이터베이스"
        raise CheckAbortedError(
            f"점검 중에 {which}를 읽지 못했다: {type(error).__name__}", found=found
        ) from None
    finally:
        stand_in.stop()
    return found


def _settings(args: Args) -> CheckSettings:
    """모드에 맞게 설정을 정한다. 읽지 못하면 OSError나 ValueError를 낸다."""
    if args.prod is not None:
        # 운영 모드는 --env-file의 파일만 보고, 환경변수와 .env.local을 보지 않는다.
        path = args.prod.env_file
        if not path.is_file():
            raise ValueError(f"운영의 값이 든 파일이 없다: {path}")
        dotenv = parse_dotenv(path.read_text(encoding="utf-8"))
        settings = resolve_prod_settings(dotenv, backend_url=args.prod.backend_url)
        tls = stand_in_tls_context(args.prod.tls_cert, args.prod.tls_key)
        return replace(settings, tls=tls)
    dotenv = parse_dotenv(DOTENV_PATH.read_text(encoding="utf-8")) if DOTENV_PATH.exists() else {}
    return resolve_settings(os.environ, dotenv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        settings = _settings(args)
    except (OSError, ValueError) as error:
        print(f"설정을 읽지 못했다: {error}", file=sys.stderr)
        return EXIT_PREFLIGHT

    # 데이터베이스는 사람에게 보일 이름만 보여 준다. 운영의 DATABASE_URL에는 사용자 이름과
    # 비밀번호가 들어 있다.
    line = (
        f"FRONTEND_URL={settings.frontend_url}, 백엔드={settings.backend_url}, "
        f"데이터베이스={settings.database_label}"
    )
    if settings.prod:
        line = f"운영 모드: {line}, 로그인 상태의 수명={_hours(settings.session_ttl)}시간"
    print(line, flush=True)
    problems = asyncio.run(preflight(settings, args))
    if problems:
        print(render_preflight(problems), file=sys.stderr)
        return EXIT_PREFLIGHT

    try:
        mismatches = asyncio.run(run_checks(settings, args))
    except CheckAbortedError as error:
        if error.found:
            print("\n" + render_partial_report(error.found), flush=True)
        print(f"\n점검을 끝내지 못했다. {error}", file=sys.stderr)
        return EXIT_ABORTED

    print("\n" + render_report(mismatches))
    return EXIT_MISMATCH if mismatches else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
