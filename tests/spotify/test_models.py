"""Spotify 연결의 테이블(spotify_connections)의 컬럼, 제약, 지우기, 마이그레이션 (TC-6.7.1).

스키마는 docs/ARCHITECTURE.md 6절의 사용자 영역("Spotify 연결")에, 그렇게 정한 이유는 docs/ADR.md의
ADR-073에 있다. 저장소(app/spotify/repository.py)를 거치지 않고 행을 SQL로 넣는다. 모델의 테스트가
저장소의 결함에 가려지지 않게 하기 위해서다. 저장소의 테스트는 tests/spotify/test_repository.py에
있다.

- 컬럼, 제약, 지우기의 테스트는 마이그레이션을 끝까지 적용한 데이터베이스(`clean_db`)에서 한다.
  사용자 reader와 other는 tests/support/recommendation.py의 add_normal_users로 SQL로 넣는다.
- 되돌리기의 테스트는 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 되돌리는 도중에 실패하면 함께
  쓰는 데이터베이스에 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨지기 때문이다.
- 암호문의 자리에는 testcase.md의 표식(enc-1, enc-9)을 쓴다. 실제 토큰이나 암호화 키를 적지 않는다.
- 거부될 때에는 예외가 났다는 것만 보지 않고, 데이터베이스가 알려 준 위반의 종류와 제약(또는 컬럼)의
  이름까지 확인한다. 그러지 않으면 다른 이유로 거부된 것도 통과한다.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from asyncpg.exceptions import (
    ForeignKeyViolationError,
    NotNullViolationError,
    UniqueViolationError,
)
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.core.database import create_engine
from tests.books.test_models import Violation, execute, execute_autocommit, rejection
from tests.recommendation.test_models import (
    RECOMMENDATIONS_REVISION,
    insert_reader_book_progress_and_record,
)
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.imports import imported_modules
from tests.support.postgres import alembic_config
from tests.support.recommendation import add_normal_users

pytestmark = pytest.mark.integration

# 이 테이블을 만든 리비전. head가 아니라 이름으로 가리킨다. 뒤에 리비전이 더해져도 이 테스트를
# 고치지 않기 위해서다.
SPOTIFY_CONNECTIONS_REVISION = "807593aff587"

REVISION_PATH = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / f"{SPOTIFY_CONNECTIONS_REVISION}_create_spotify_connections_table.py"
)

TABLE = "spotify_connections"

# 컬럼 → (타입, NOT NULL). docs/ARCHITECTURE.md 6절의 그림과 ADR-073 그대로이며, 순서도 같다.
SPOTIFY_CONNECTION_COLUMNS = {
    "user_id": ("uuid", True),
    "refresh_token_encrypted": ("text", True),
    "scope": ("text", True),
    "created_at": ("timestamp with time zone", True),
    "updated_at": ("timestamp with time zone", True),
}

PK = "pk_spotify_connections"
USER_FK = "fk_spotify_connections_user_id_users"

# 값을 모두 매개변수로 받는 문장. NULL을 넣어 보는 테스트가 쓴다.
INSERT_CONNECTION_ALL_PARAMS = (
    "INSERT INTO spotify_connections "
    "(user_id, refresh_token_encrypted, scope, created_at, updated_at) "
    "VALUES (:user_id, :refresh_token_encrypted, :scope, :created_at, :updated_at)"
)
# created_at을 적지 않는 문장. 저장소처럼 updated_at에는 now()를 적는다.
INSERT_CONNECTION = (
    "INSERT INTO spotify_connections (user_id, refresh_token_encrypted, scope, updated_at) "
    "VALUES (:user_id, :refresh_token_encrypted, :scope, now())"
)

# 모든 컬럼을 매개변수로 넣는 행의 시각.
FIXED_TIME = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

# users에 없는 사용자 ID.
MISSING_USER_ID = uuid.uuid5(uuid.NAMESPACE_URL, "diegesis-test/missing-spotify-user")


async def insert_connection(
    engine: AsyncEngine, user_id: uuid.UUID, encrypted: str, scope: str
) -> None:
    await execute(
        engine,
        INSERT_CONNECTION,
        user_id=user_id,
        refresh_token_encrypted=encrypted,
        scope=scope,
    )


async def connection_values(engine: AsyncEngine) -> dict[uuid.UUID, tuple[str, str]]:
    """사용자 ID → (암호문, 권한). 새 연결로 읽는다."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT user_id, refresh_token_encrypted, scope FROM spotify_connections")
        )
        return {row.user_id: (row.refresh_token_encrypted, row.scope) for row in rows}


async def normal_users(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID]:
    users = await add_normal_users(session_factory)
    return users["reader"], users["other"]


# --- 컬럼, 기본값, 인덱스, 제약 ----------------------------------------------------------


async def test_spotify_connections_has_the_columns_of_the_architecture_document(
    db_engine: AsyncEngine,
) -> None:
    """컬럼은 다섯이고 그 순서와 타입이 그림과 같으며, 다섯 모두 NOT NULL이다.

    데이터베이스의 기본값은 created_at(now())에만 있다. updated_at에는 기본값이 없고, 저장소가 쓸
    때마다 now()를 적는다.
    """
    async with db_engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :table "
                    "ORDER BY ordinal_position"
                ),
                {"table": TABLE},
            )
        ).all()

    assert [row.column_name for row in rows] == list(SPOTIFY_CONNECTION_COLUMNS)
    assert {row.column_name: (row.data_type, row.is_nullable == "NO") for row in rows} == (
        SPOTIFY_CONNECTION_COLUMNS
    )
    assert all(row.is_nullable == "NO" for row in rows)
    assert {row.column_name: row.column_default for row in rows} == {
        **dict.fromkeys(SPOTIFY_CONNECTION_COLUMNS),
        "created_at": "now()",
    }


async def test_only_the_primary_key_makes_an_index(db_engine: AsyncEngine) -> None:
    """인덱스는 기본 키(user_id)가 만드는 것 하나뿐이다. 사용자마다 한 줄은 기본 키가 지킨다."""
    async with db_engine.connect() as connection:
        indexes = {
            row.indexname: row.indexdef
            for row in await connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND tablename = :table"
                ),
                {"table": TABLE},
            )
        }

    assert indexes == {
        PK: f"CREATE UNIQUE INDEX {PK} ON public.spotify_connections USING btree (user_id)",
    }


async def test_the_constraints_are_the_primary_key_and_a_cascading_foreign_key(
    db_engine: AsyncEngine,
) -> None:
    """제약은 기본 키와 users.id를 가리키는 외래 키 둘뿐이고, 외래 키는 ON DELETE CASCADE다.

    CHECK나 유니크 제약을 더하지 않는다. PostgreSQL 18은 NOT NULL도 pg_constraint에 contype 'n'으로
    싣는데, NOT NULL은 컬럼의 테스트가 보므로 여기에서는 뺀다.
    """
    async with db_engine.connect() as connection:
        constraints = {
            row.conname: (row.contype, row.definition)
            for row in await connection.execute(
                text(
                    "SELECT conname, contype::text AS contype, "
                    "pg_get_constraintdef(oid) AS definition "
                    "FROM pg_constraint "
                    "WHERE conrelid = 'public.spotify_connections'::regclass AND contype <> 'n'"
                )
            )
        }

    assert constraints == {
        PK: ("p", "PRIMARY KEY (user_id)"),
        USER_FK: ("f", "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"),
    }


async def test_the_database_fills_created_at(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """created_at을 적지 않고 넣으면 데이터베이스가 그 트랜잭션의 now()로 채운다."""
    reader, _ = await normal_users(db_session_factory)

    async with db_engine.begin() as connection:
        row = (
            await connection.execute(
                text(f"{INSERT_CONNECTION} RETURNING created_at, updated_at, now() AS now"),
                {"user_id": reader, "refresh_token_encrypted": "enc-1", "scope": "scope-1"},
            )
        ).one()

    assert row.created_at is not None
    assert row.created_at == row.now
    assert row.updated_at == row.now


def connection_row(user_id: uuid.UUID, /, **changes: object) -> dict[str, object]:
    """user_id의 맞는 행. changes의 열만 바꾼다.

    시각은 매개변수로 넘기는 고정한 값이다. 이 테스트들은 NULL을 받는지만 보므로 값에는 뜻이 없다.
    """
    return {
        "user_id": user_id,
        "refresh_token_encrypted": "enc-1",
        "scope": "scope-1",
        "created_at": FIXED_TIME,
        "updated_at": FIXED_TIME,
    } | changes


async def test_a_well_formed_row_with_every_column_given_is_accepted(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    # 아래 NULL 케이스의 전제: 한 컬럼만 NULL로 바꾸지 않은 행은 받아들여진다. 그러지 않으면 다른
    # 이유로 거부되어도 NULL 케이스가 통과한다.
    reader, _ = await normal_users(db_session_factory)

    await execute(db_engine, INSERT_CONNECTION_ALL_PARAMS, **connection_row(reader))

    assert await connection_values(db_engine) == {reader: ("enc-1", "scope-1")}


@pytest.mark.parametrize("column", list(SPOTIFY_CONNECTION_COLUMNS))
async def test_every_column_rejects_null(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], column: str
) -> None:
    """다섯 컬럼 각각에 NULL을 넣으면 그 컬럼의 NOT NULL 위반으로 거절된다.

    created_at도 NULL을 적어 넣으면 기본값이 쓰이지 않고 거절된다.
    """
    reader, _ = await normal_users(db_session_factory)

    with pytest.raises(IntegrityError) as caught:
        await execute(
            db_engine, INSERT_CONNECTION_ALL_PARAMS, **connection_row(reader, **{column: None})
        )

    assert caught.value.orig is not None
    cause = caught.value.orig.__cause__
    assert isinstance(cause, asyncpg.PostgresError)
    assert (type(cause), cause.as_dict().get("column_name")) == (NotNullViolationError, column)
    assert await connection_values(db_engine) == {}


async def test_a_second_row_for_the_same_user_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """사용자마다 한 줄이다. 같은 사용자의 둘째 줄은 기본 키 위반이고, 첫 줄은 그대로다."""
    reader, other = await normal_users(db_session_factory)
    await insert_connection(db_engine, reader, "enc-1", "scope-1")
    await insert_connection(db_engine, other, "enc-9", "scope-9")

    violation = await rejection(
        db_engine,
        INSERT_CONNECTION,
        user_id=reader,
        refresh_token_encrypted="enc-2",
        scope="scope-2",
    )

    assert violation == Violation(UniqueViolationError, PK)
    assert await connection_values(db_engine) == {
        reader: ("enc-1", "scope-1"),
        other: ("enc-9", "scope-9"),
    }


async def test_long_encrypted_token_is_stored_as_is(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """암호문의 길이를 제한하지 않는다(text). 10,000자의 값도 글자 그대로 담긴다."""
    reader, _ = await normal_users(db_session_factory)
    long_value = "enc-" + "x" * 10_000

    await insert_connection(db_engine, reader, long_value, "scope-1")

    assert await connection_values(db_engine) == {reader: (long_value, "scope-1")}


# --- 지우기와 외래 키 ------------------------------------------------------------------


async def test_deleting_a_user_deletes_only_that_users_connection(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """users의 행을 지우면 그 사용자의 연결이 함께 없어지고, 다른 사용자의 연결은 남는다
    (TC-6.7.4의 모델 쪽)."""
    reader, other = await normal_users(db_session_factory)
    await insert_connection(db_engine, reader, "enc-1", "scope-1")
    await insert_connection(db_engine, other, "enc-9", "scope-9")

    await execute(db_engine, "DELETE FROM users WHERE id = :id", id=reader)

    assert await connection_values(db_engine) == {other: ("enc-9", "scope-9")}
    async with db_engine.connect() as connection:
        remaining = set((await connection.execute(text("SELECT id FROM users"))).scalars())
    assert remaining == {other}


async def test_a_connection_for_a_missing_user_is_rejected(db_engine: AsyncEngine) -> None:
    violation = await rejection(
        db_engine,
        INSERT_CONNECTION,
        user_id=MISSING_USER_ID,
        refresh_token_encrypted="enc-1",
        scope="scope-1",
    )

    assert violation == Violation(ForeignKeyViolationError, USER_FK)
    assert await connection_values(db_engine) == {}


# --- 마이그레이션 ----------------------------------------------------------------------


class SchemaState(NamedTuple):
    """되돌리기의 앞뒤에 견주는 상태."""

    tables: frozenset[str]  # public 스키마의 테이블 전체
    spotify_columns: tuple[tuple[str, str, bool], ...]
    connection_rows: tuple[tuple[str, str, str], ...] | None  # 테이블이 없으면 None
    embedding_models: tuple[tuple[str, int], ...]
    user_emails: tuple[str, ...]
    progress_count: int
    recommendation_count: int
    has_vector: bool


async def schema_state(url: str) -> SchemaState:
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            tables = frozenset(
                (
                    await connection.execute(
                        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                    )
                ).scalars()
            )
            columns = (
                await connection.execute(
                    text(
                        "SELECT column_name, data_type, is_nullable "
                        "FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :table "
                        "ORDER BY ordinal_position"
                    ),
                    {"table": TABLE},
                )
            ).all()
            connection_rows = None
            if TABLE in tables:
                connection_rows = tuple(
                    (row.email, row.refresh_token_encrypted, row.scope)
                    for row in await connection.execute(
                        text(
                            "SELECT u.email, c.refresh_token_encrypted, c.scope "
                            "FROM spotify_connections c JOIN users u ON u.id = c.user_id "
                            "ORDER BY u.email"
                        )
                    )
                )
            models = tuple(
                (name, dim)
                for name, dim in await connection.execute(
                    text("SELECT name, dim FROM embedding_models ORDER BY name")
                )
            )
            emails = tuple(
                (await connection.execute(text("SELECT email FROM users ORDER BY email"))).scalars()
            )
            progress_count = int(
                await connection.scalar(text("SELECT count(*) FROM reading_progress")) or 0
            )
            recommendation_count = int(
                await connection.scalar(text("SELECT count(*) FROM recommendations")) or 0
            )
            has_vector = await connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            return SchemaState(
                tables=tables,
                spotify_columns=tuple(
                    (row.column_name, row.data_type, row.is_nullable == "NO") for row in columns
                ),
                connection_rows=connection_rows,
                embedding_models=models,
                user_emails=emails,
                progress_count=progress_count,
                recommendation_count=recommendation_count,
                has_vector=bool(has_vector),
            )
    finally:
        await engine.dispose()


async def insert_reader_connection(url: str) -> None:
    """insert_reader_book_progress_and_record가 넣은 reader의 연결 하나를 SQL로 넣는다."""
    engine = create_engine(url)
    try:
        await execute(
            engine,
            "INSERT INTO spotify_connections (user_id, refresh_token_encrypted, scope, updated_at) "
            "SELECT id, 'enc-1', 'scope-1', now() FROM users WHERE email = 'reader@example.com'",
        )
    finally:
        await engine.dispose()


def test_migration_creates_spotify_connections_and_downgrade_removes_only_that_table(
    postgres_container: PostgresContainer,
) -> None:
    """끝까지 올리고, 이 테이블을 만든 리비전까지 내린 뒤 한 단계 더 되돌렸다가, 다시 끝까지 올린다.

    `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 동기 테스트로 둔다.
    migrations/env.py가 asyncio.run()을 부르기 때문이다. 올린 상태에 사용자, 책, 읽은 위치, 선곡
    기록, 연결을 하나씩 넣어 두고, 되돌리기가 이 테이블 말고는 행 하나도 건드리지 않는지 본다.

    head가 이 리비전이라고 단언하지 않고, head의 테이블 집합을 글자로 적지 않는다. 뒤에 리비전과
    테이블이 더해져도 이 테스트를 고치지 않기 위해서다.
    """
    admin_url = postgres_container.get_connection_url()
    database = f"spotify_migration_{uuid.uuid4().hex}"
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    config = alembic_config(url)

    asyncio.run(execute_autocommit(admin_url, f'CREATE DATABASE "{database}"'))
    try:
        command.upgrade(config, "head")
        asyncio.run(insert_reader_book_progress_and_record(url))
        asyncio.run(insert_reader_connection(url))
        after_first_upgrade = asyncio.run(schema_state(url))
        command.downgrade(config, SPOTIFY_CONNECTIONS_REVISION)
        at_this_revision = asyncio.run(schema_state(url))
        command.downgrade(config, RECOMMENDATIONS_REVISION)
        after_downgrade = asyncio.run(schema_state(url))
        command.upgrade(config, "head")
        after_upgrade = asyncio.run(schema_state(url))
    finally:
        # 남은 연결이 있어도 지울 수 있게 FORCE를 붙인다.
        asyncio.run(
            execute_autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        )

    # 전제: 올린 상태에 이 테이블과 넣은 행들이 있다. 행을 넣지 못한 채로 견주면 되돌리기가 행을
    # 지워도 드러나지 않는다.
    assert TABLE in after_first_upgrade.tables
    assert after_first_upgrade.spotify_columns == tuple(
        (name, kind, not_null) for name, (kind, not_null) in SPOTIFY_CONNECTION_COLUMNS.items()
    )
    assert after_first_upgrade.connection_rows == (("reader@example.com", "enc-1", "scope-1"),)
    assert after_first_upgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_first_upgrade.user_emails == ("reader@example.com",)
    assert after_first_upgrade.progress_count == 1
    assert after_first_upgrade.recommendation_count == 1
    assert after_first_upgrade.has_vector
    assert TABLE in at_this_revision.tables

    # 한 단계 더 되돌리면 그 직전과 견주어 이 테이블 하나만 없어진다.
    assert TABLE not in after_downgrade.tables
    assert at_this_revision.tables == after_downgrade.tables | {TABLE}
    assert after_downgrade == at_this_revision._replace(
        tables=at_this_revision.tables - {TABLE},
        spotify_columns=(),
        connection_rows=None,
    )
    assert {"reading_progress", "recommendations", "users"} <= after_downgrade.tables
    assert after_downgrade.user_emails == ("reader@example.com",)
    assert after_downgrade.progress_count == 1
    assert after_downgrade.recommendation_count == 1
    assert after_downgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_downgrade.has_vector

    # 다시 올리면 테이블과 컬럼이 처음과 같고, 앞에서 넣은 다른 테이블의 행이 그대로다.
    assert after_upgrade.tables == after_first_upgrade.tables
    assert after_upgrade.spotify_columns == after_first_upgrade.spotify_columns
    assert after_upgrade.connection_rows == ()
    assert after_upgrade._replace(connection_rows=None) == after_first_upgrade._replace(
        connection_rows=None
    )


def test_the_revision_that_creates_spotify_connections_follows_the_recommendations_revision() -> (
    None
):
    """이 Epic의 마이그레이션은 reading_progress, recommendations, spotify_connections의 순서다."""
    script = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused/unused"))
    revision = script.get_revision(SPOTIFY_CONNECTIONS_REVISION)

    assert revision is not None
    assert revision.down_revision == RECOMMENDATIONS_REVISION


def test_the_revision_does_not_import_the_models() -> None:
    """리비전은 테이블을 스스로 적는다. 모델이 바뀌어도 이 리비전의 뜻이 달라지지 않게 한다."""
    modules = imported_modules(REVISION_PATH)

    assert "alembic" in modules
    assert not any(name.split(".")[0] == "app" for name in modules), modules
