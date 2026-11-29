"""운영 데이터베이스에 붙을 때 서버의 인증서를 확인하는지의 테스트 (Epic 2 1차 리뷰 SEC-1, ADR-034).

운영의 `DATABASE_URL`은 `postgresql+asyncpg://…?ssl=require` 꼴이다. SQLAlchemy는 주소의 `ssl`을
asyncpg의 `ssl` 인자로 그대로 넘기는데, asyncpg는 문자열 `require`를 "암호화하되 상대를 확인하지
않는다"로 다룬다. 그러면 통신 경로에 끼어든 중간자가 자기 인증서를 내밀어도 연결되고, 서버인 척
평문 비밀번호를 요구하면 asyncpg가 보낸다. asyncpg는 그것을 막는 `channel_binding`도
지원하지 않는다.

그래서 TLS를 요구하는 주소이면 엔진이 asyncpg에 인증서와 호스트 이름을 확인하는 `SSLContext`를
넘겨야 한다. 마이그레이션 Job도 같은 엔진(`create_engine`)으로 접속한다(migrations/env.py).

`asyncpg.connect`를 가짜로 바꿔 엔진이 넘기는 인자만 기록하고, 어디에도 접속하지 않는다.
"""

import ssl
from typing import Any

import asyncpg
import pytest
from alembic import command

from app.core.database import create_engine
from tests.support.postgres import alembic_config

NEON_HOST = "ep-quiet-wave-a1b2c3d4.ap-southeast-1.aws.neon.tech"
NEON_URL = f"postgresql+asyncpg://neondb_owner:s3cr3t-db-password@{NEON_HOST}/neondb?ssl=require"
LOCAL_URL = "postgresql+asyncpg://diegesis:diegesis@localhost:5432/diegesis"


class StopBeforeConnecting(Exception):
    """가짜 asyncpg.connect가 인자를 기록한 뒤 내는 예외. 실제로 접속하지 않으려고 쓴다."""


@pytest.fixture
def connect_kwargs(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake_connect(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        raise StopBeforeConnecting

    monkeypatch.setattr(asyncpg, "connect", fake_connect)
    return calls


async def kwargs_of_first_connection(url: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    engine = create_engine(url)
    try:
        with pytest.raises(StopBeforeConnecting):
            async with engine.connect():
                pass
    finally:
        await engine.dispose()
    (kwargs,) = calls
    return kwargs


@pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
async def test_tls_url_passes_a_context_that_verifies_the_server(
    connect_kwargs: list[dict[str, Any]], mode: str
) -> None:
    url = NEON_URL.replace("ssl=require", f"ssl={mode}")

    kwargs = await kwargs_of_first_connection(url, connect_kwargs)

    context = kwargs.get("ssl")
    # 문자열 "require"를 넘기면 asyncpg는 인증서를 확인하지 않는다(CERT_NONE).
    assert isinstance(context, ssl.SSLContext), (
        f"인증서를 확인하는 SSLContext가 아니다: {context!r}"
    )
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    # 주소의 나머지는 그대로 넘어간다.
    assert kwargs["host"] == NEON_HOST
    assert kwargs["database"] == "neondb"
    assert kwargs["user"] == "neondb_owner"


async def test_local_url_without_ssl_does_not_force_tls(
    connect_kwargs: list[dict[str, Any]],
) -> None:
    # compose의 데이터베이스와 통합 테스트의 컨테이너는 TLS를 쓰지 않는다.
    kwargs = await kwargs_of_first_connection(LOCAL_URL, connect_kwargs)

    assert "ssl" not in kwargs


def test_migration_connects_with_a_context_that_verifies_the_server(
    connect_kwargs: list[dict[str, Any]],
) -> None:
    """마이그레이션 Job도 Neon 소유자의 비밀번호로 운영 DB에 붙는다(E2 못 박을 것 6, ADR-036).

    migrations/env.py가 create_engine 대신 create_async_engine으로 엔진을 만들면, 주소의
    `ssl=require`가 문자열 그대로 asyncpg에 가서 인증서를 확인하지 않는다. 통합 테스트는 `ssl`이 없는
    컨테이너의 주소로 돌므로 이것을 잡지 못한다(3차 리뷰 TST-3). env.py가 asyncio.run()을 부르므로
    동기 테스트로 둔다.
    """
    with pytest.raises(StopBeforeConnecting):
        command.upgrade(alembic_config(NEON_URL), "head")

    (kwargs,) = connect_kwargs
    context = kwargs.get("ssl")
    assert isinstance(context, ssl.SSLContext), (
        f"인증서를 확인하는 SSLContext가 아니다: {context!r}"
    )
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert kwargs["host"] == NEON_HOST
