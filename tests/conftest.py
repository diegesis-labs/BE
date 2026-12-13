"""여러 테스트 파일이 함께 쓰는 fixture.

통합 테스트용 데이터베이스는 testcontainers로 띄운다(docs/ADR.md의 ADR-011).
아래 fixture는 autouse가 아니므로, 컨테이너는 이 fixture를 요청한 통합 테스트가 있을 때만 뜬다.
단위 테스트만 돌릴 때에는 Docker가 필요 없다.

앱을 만드는 테스트는 `app_env`로 설정을 준비한다. 설정을 준비하는 방법을 테스트마다 따로 두지
않는다.

데이터베이스를 읽고 쓰는 통합 테스트는 `clean_db`로 빈 테이블에서 시작하고, 테스트 안에서 직접
읽고 쓸 때에는 `db_engine`이나 `db_session_factory`를 쓴다.
"""

import asyncio
from collections.abc import AsyncIterator, Coroutine, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.auth import models as auth_models
from app.books import models as book_models
from app.core.config import get_settings
from app.core.database import create_engine, create_session_factory
from app.core.models import Base
from app.music import models as music_models
from app.playback import models as playback_models
from app.recommendation import models as recommendation_models
from app.spotify import models as spotify_models
from tests.support.embedding_models import insert_seeded_embedding_models
from tests.support.postgres import alembic_config, start_database
from tests.support.settings import (
    SETTING_ENV_NAMES,
    TEST_FRONTEND_URL,
    TEST_GOOGLE_CLIENT_ID,
    TEST_GOOGLE_CLIENT_SECRET,
    UNREACHABLE_DATABASE_URL,
)

# 아래 fixture를 쓰는 테스트 실행을 따로 돌려서 그 결과(건너뛰기인지 오류인지)를 확인하는 데 쓴다
# (tests/support/test_postgres.py의 TC-0.2.5).
pytest_plugins = ["pytester"]

# 모델 모듈을 import해야 그 테이블이 Base.metadata에 실리고, clean_db가 그 테이블을 비운다.
# migrations/env.py의 MODEL_MODULES와 같은 모듈을 둔다.
MODEL_MODULES = (
    auth_models,
    book_models,
    music_models,
    playback_models,
    recommendation_models,
    spotify_models,
)


@pytest.fixture(scope="session")
def postgres_container() -> Iterator[PostgresContainer]:
    """compose.yaml의 db 이미지로 띄운 데이터베이스 컨테이너. 테스트가 모두 끝나면 지운다."""
    container = start_database()
    try:
        yield container
    finally:
        container.stop()


@pytest.fixture(scope="session")
def database_url(postgres_container: PostgresContainer) -> str:
    """마이그레이션을 끝까지 적용한 컨테이너의 주소. asyncpg 형식(postgresql+asyncpg://...)이다.

    개발자의 `.env.local`이나 개발용 데이터베이스가 아니라 이 주소에만 접속해야 한다
    (docs/DEVELOPMENT.md 4.3절).
    """
    url = postgres_container.get_connection_url()
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture
def app_env(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """테스트용 설정값(tests/support/settings.py)으로 get_settings()가 읽히는 상태를 만든다.

    - 작업 경로를 빈 임시 폴더로 옮긴다. 개발자의 `.env.local`에 다른 값이 있으면 테스트가 그 값으로
      돌기 때문이다. 테스트가 쓰는 tmp_path와는 다른 폴더라서, 테스트가 만든 파일도 보이지 않는다.
    - 설정 클래스의 환경변수를 모두 지운 뒤 기본값이 없는 값만 넣는다. 나머지는 기본값으로 읽힌다.
    - DATABASE_URL은 닿지 않는 주소다. 단위 테스트가 실수로 데이터베이스에 닿으면 연결 오류로
      드러난다. 통합 테스트는 이 값을 컨테이너의 주소로 바꾼다.
    """
    monkeypatch.chdir(tmp_path_factory.mktemp("app-env-cwd"))
    for name in SETTING_ENV_NAMES:
        # pydantic-settings는 이름의 대소문자를 가리지 않고 읽는다.
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_DATABASE_URL)
    monkeypatch.setenv("FRONTEND_URL", TEST_FRONTEND_URL)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", TEST_GOOGLE_CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", TEST_GOOGLE_CLIENT_SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def run_in_new_event_loop[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """코루틴을 다른 스레드의 새 이벤트 루프에서 끝까지 돌린다.

    동기 fixture는 비동기 테스트의 이벤트 루프가 이미 만들어진 뒤에 불릴 수 있다. 같은 스레드에서
    asyncio.run()을 부르면 그 스레드의 현재 이벤트 루프를 바꿔 놓으므로, 다른 스레드에서 돌린다.
    """
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coroutine).result()


async def truncate_tables(url: str) -> None:
    """Base.metadata의 모든 테이블을 비운 뒤, 마이그레이션이 넣은 임베딩 모델만 다시 넣는다.

    embedding_models도 Base.metadata에 있으므로 함께 비워진다. 그래서 테스트가 넣은 모델은
    없어지고, 테스트가 지우거나 고친 모델은 마이그레이션이 넣은 값으로 돌아온다
    (tests/support/embedding_models.py).
    번호(IDENTITY)도 처음부터 다시 세어, 모델의 번호가 마이그레이션 직후와 같다.
    """
    tables = Base.metadata.sorted_tables
    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            preparer = connection.dialect.identifier_preparer
            names = ", ".join(preparer.format_table(table) for table in tables)
            await connection.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
            await insert_seeded_embedding_models(connection)
    finally:
        await engine.dispose()


@pytest.fixture
def clean_db(app_env: None, database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """테이블을 모두 비운 통합 테스트용 데이터베이스의 주소. `database_url`과 같은 값이다.

    `embedding_models`에는 마이그레이션이 넣은 두 모델만 남겨 둔다(truncate_tables).

    - `app_env`의 설정 위에서 DATABASE_URL만 이 주소로 바꾼다. 그래서 get_settings()로 엔진을 만드는
      코드(앱, 마이그레이션)도 이 데이터베이스에 접속한다.
    - 테이블은 테스트가 끝날 때가 아니라 시작할 때 비운다. 앞 테스트가 중간에 실패해도 다음 테스트가
      깨끗한 상태에서 시작한다.
    - 동기 fixture이므로 동기 테스트(TestClient)와 비동기 테스트에서 모두 쓸 수 있다.
    """
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()
    run_in_new_event_loop(truncate_tables(database_url))
    return database_url


@pytest.fixture
async def db_engine(clean_db: str) -> AsyncIterator[AsyncEngine]:
    """`clean_db`의 데이터베이스에 접속하는 엔진. 테스트가 데이터베이스를 직접 읽고 쓸 때 쓴다.

    엔진은 테스트마다 새로 만들고 테스트가 끝나면 닫는다. pytest-asyncio는 테스트마다 이벤트 루프를
    새로 만드는데(pyproject.toml), 다른 루프에서 만든 asyncpg 연결은 다시 쓸 수 없기 때문이다.
    """
    engine = create_engine(clean_db)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
def db_session_factory(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """`db_engine`으로 비동기 세션을 만드는 팩토리. 앱과 같은 설정(create_session_factory)이다."""
    return create_session_factory(db_engine)
