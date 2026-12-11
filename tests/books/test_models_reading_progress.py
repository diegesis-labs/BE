"""읽은 위치의 테이블(reading_progress)의 제약과 마이그레이션 (TC-6.2.1, TC-6.2.2).

스키마는 docs/ARCHITECTURE.md 6절의 읽기 상태에, 제약을 그렇게 정한 이유는 docs/ADR.md의
ADR-071에 있다. 저장소를 거치지 않고 행을 SQL로 넣는다. 저장소의 테스트는
tests/books/test_repository_progress.py에 있다.

TC-6.2.2와 컬럼의 테스트는 마이그레이션을 끝까지 적용한 데이터베이스(`clean_db`)에서 한다.
되돌리기의 테스트는 같은 컨테이너에 새로 만든 데이터베이스에서 한다.

거부될 때에는 예외가 났다는 것만 보지 않고, 데이터베이스가 알려 준 위반의 종류와 제약(또는 컬럼)의
이름까지 확인한다. 그러지 않으면 다른 이유로 거부된 것도 통과한다.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import NamedTuple

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from asyncpg.exceptions import (
    CheckViolationError,
    ForeignKeyViolationError,
    NotNullViolationError,
    UniqueViolationError,
)
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer

from app.core.database import create_engine
from tests.books.test_models import (
    AUTH_TABLES,
    BOOK_TABLES,
    INSERT_BOOK,
    Violation,
    execute,
    execute_autocommit,
    insert_book_with_contents,
    rejection,
)
from tests.music.test_models import MUSIC_TABLES
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.postgres import alembic_config

pytestmark = pytest.mark.integration

# 이 테이블을 만든 리비전과 그 바로 앞의 리비전(Epic 5의 마이그레이션). head가 아니라 이름으로
# 가리킨다. 이 Epic의 뒤의 step이 리비전을 더해도 이 테스트를 고치지 않기 위해서다.
READING_PROGRESS_REVISION = "87bc9edb5861"
MUSIC_REVISION = "7ef6be8f2470"

TABLE = "reading_progress"
# 앞 Epic의 테이블. 되돌리기가 이 테이블들과 그 행을 건드리지 않는지 본다. 이 Epic의 뒤의 step이
# 더하는 테이블(recommendations 등)은 보지 않는다.
EARLIER_TABLES = AUTH_TABLES | BOOK_TABLES | MUSIC_TABLES

# 컬럼 → (타입, NOT NULL). docs/ARCHITECTURE.md 6절의 그림과 같다.
READING_PROGRESS_COLUMNS = {
    "user_id": ("uuid", True),
    "book_id": ("text", True),
    "chapter_no": ("integer", True),
    "first_sentence_idx": ("integer", True),
    "updated_at": ("timestamp with time zone", True),
}

INSERT_USER = (
    "INSERT INTO users (email, google_sub, display_name) "
    "VALUES (:email, :google_sub, '이름') RETURNING id"
)
INSERT_PROGRESS = (
    "INSERT INTO reading_progress (user_id, book_id, chapter_no, first_sentence_idx, updated_at) "
    "VALUES (:user_id, :book_id, :chapter_no, :first_sentence_idx, now())"
)
# updated_at까지 매개변수로 받는 문장. NULL을 넣어 보는 테스트가 쓴다.
INSERT_PROGRESS_ALL_PARAMS = (
    "INSERT INTO reading_progress (user_id, book_id, chapter_no, first_sentence_idx, updated_at) "
    "VALUES (:user_id, :book_id, :chapter_no, :first_sentence_idx, :updated_at)"
)

PK = "pk_reading_progress"
CHAPTER_NO_CHECK = "ck_reading_progress_chapter_no_positive"
FIRST_SENTENCE_IDX_CHECK = "ck_reading_progress_first_sentence_idx_nonnegative"
USER_FK = "fk_reading_progress_user_id_users"
BOOK_FK = "fk_reading_progress_book_id_books"


async def insert_user(engine: AsyncEngine, name: str) -> uuid.UUID:
    """users에 사람 하나를 넣고 그 id를 돌려준다. 이메일은 `<name>@example.com`이다."""
    async with engine.begin() as connection:
        user_id = await connection.scalar(
            text(INSERT_USER), {"email": f"{name}@example.com", "google_sub": f"sub-{name}"}
        )
    assert isinstance(user_id, uuid.UUID)
    return user_id


async def insert_progress(
    engine: AsyncEngine,
    user_id: uuid.UUID,
    book_id: str,
    chapter_no: int = 1,
    first_sentence_idx: int = 0,
) -> None:
    await execute(
        engine,
        INSERT_PROGRESS,
        user_id=user_id,
        book_id=book_id,
        chapter_no=chapter_no,
        first_sentence_idx=first_sentence_idx,
    )


async def progress_rows(engine: AsyncEngine) -> set[tuple[uuid.UUID, str, int, int]]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT user_id, book_id, chapter_no, first_sentence_idx FROM reading_progress")
        )
        return {(row.user_id, row.book_id, row.chapter_no, row.first_sentence_idx) for row in rows}


# --- TC-6.2.1: 컬럼, 기본 키, 인덱스 ------------------------------------------------------


async def test_reading_progress_has_the_columns_of_the_architecture_document(
    db_engine: AsyncEngine,
) -> None:
    """컬럼은 다섯이고 모두 NOT NULL이며, 데이터베이스의 기본값을 두지 않는다.

    updated_at은 books.updated_at처럼 저장소가 넣을 때와 바꿀 때 모두 now()를 적는다.
    """
    async with db_engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :table"
                ),
                {"table": TABLE},
            )
        ).all()

    assert {row.column_name: (row.data_type, row.is_nullable == "NO") for row in rows} == (
        READING_PROGRESS_COLUMNS
    )
    assert {row.column_name: row.column_default for row in rows} == dict.fromkeys(
        READING_PROGRESS_COLUMNS
    )


async def test_primary_key_is_user_then_book_and_it_is_the_only_index(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.connect() as connection:
        primary_key = (
            await connection.execute(
                text(
                    "SELECT k.column_name FROM information_schema.table_constraints c "
                    "JOIN information_schema.key_column_usage k "
                    "ON k.constraint_name = c.constraint_name AND k.table_name = c.table_name "
                    "WHERE c.table_schema = 'public' AND c.table_name = :table "
                    "AND c.constraint_type = 'PRIMARY KEY' AND c.constraint_name = :pk "
                    "ORDER BY k.ordinal_position"
                ),
                {"table": TABLE, "pk": PK},
            )
        ).scalars()
        primary_key_columns = list(primary_key)
        indexes = list(
            (
                await connection.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE schemaname = 'public' AND tablename = :table"
                    ),
                    {"table": TABLE},
                )
            ).scalars()
        )

    assert primary_key_columns == ["user_id", "book_id"]
    assert indexes == [PK]


# --- TC-6.2.1: 되돌리기 ---------------------------------------------------------------


class SchemaState(NamedTuple):
    """되돌리기의 앞뒤에 견주는 상태. 이름을 정한 테이블만 본다."""

    tables: frozenset[str]
    reading_progress_columns: tuple[tuple[str, str, bool], ...]
    embedding_models: tuple[tuple[str, int], ...]
    # 앞 Epic의 테이블마다 행의 수. 되돌리기가 그 행을 지우거나 비우면 드러난다.
    earlier_row_counts: tuple[tuple[str, int], ...]
    user_emails: tuple[str, ...]
    book_ids: tuple[str, ...]


async def schema_state(url: str) -> SchemaState:
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            tables = frozenset(
                (
                    await connection.execute(
                        text(
                            "SELECT tablename FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = ANY(:names)"
                        ),
                        {"names": sorted(EARLIER_TABLES | {TABLE})},
                    )
                ).scalars()
            )
            columns = (
                await connection.execute(
                    text(
                        "SELECT column_name, data_type, is_nullable "
                        "FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :table "
                        "ORDER BY column_name"
                    ),
                    {"table": TABLE},
                )
            ).all()
            counts: list[tuple[str, int]] = []
            for table in sorted(tables & EARLIER_TABLES):
                count = await connection.scalar(text(f'SELECT count(*) FROM "{table}"'))
                counts.append((table, int(count or 0)))
            models = tuple(
                (name, dim)
                for name, dim in await connection.execute(
                    text("SELECT name, dim FROM embedding_models ORDER BY name")
                )
            )
            emails = tuple(
                (await connection.execute(text("SELECT email FROM users ORDER BY email"))).scalars()
            )
            book_ids = tuple(
                (await connection.execute(text("SELECT id FROM books ORDER BY id"))).scalars()
            )
            return SchemaState(
                tables=tables,
                reading_progress_columns=tuple(
                    (row.column_name, row.data_type, row.is_nullable == "NO") for row in columns
                ),
                embedding_models=models,
                earlier_row_counts=tuple(counts),
                user_emails=emails,
                book_ids=book_ids,
            )
    finally:
        await engine.dispose()


async def insert_reader_with_book_and_progress(url: str) -> None:
    """사용자 하나, 챕터와 장면이 있는 책 하나, 그 둘의 읽은 위치 하나를 넣는다."""
    engine = create_engine(url)
    try:
        await execute(
            engine, "INSERT INTO allowed_emails (email, role) VALUES ('reader@example.com', 'user')"
        )
        user_id = await insert_user(engine, "reader")
        await insert_book_with_contents(engine, "sample-novel")
        await insert_progress(engine, user_id, "sample-novel", chapter_no=2, first_sentence_idx=6)
    finally:
        await engine.dispose()


async def progress_count(url: str) -> int:
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            return int(await connection.scalar(text("SELECT count(*) FROM reading_progress")) or 0)
    finally:
        await engine.dispose()


def test_migration_creates_reading_progress_and_downgrade_leaves_earlier_epics_alone(
    postgres_container: PostgresContainer,
) -> None:
    """끝까지 올리고, 이 테이블을 만든 리비전까지 내린 뒤 한 단계 더 되돌렸다가, 다시 끝까지 올린다.

    `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 되돌리는 도중에
    실패하면 함께 쓰는 데이터베이스에 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨지기 때문이다.

    동기 테스트로 둔다. migrations/env.py가 asyncio.run()을 부르므로, 이벤트 루프가 도는 비동기
    테스트 안에서는 Alembic 명령을 부를 수 없다.
    """
    admin_url = postgres_container.get_connection_url()
    database = f"reading_progress_migration_{uuid.uuid4().hex}"
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    config = alembic_config(url)

    asyncio.run(execute_autocommit(admin_url, f'CREATE DATABASE "{database}"'))
    try:
        command.upgrade(config, "head")
        asyncio.run(insert_reader_with_book_and_progress(url))
        after_first_upgrade = asyncio.run(schema_state(url))
        progress_after_first_upgrade = asyncio.run(progress_count(url))
        command.downgrade(config, READING_PROGRESS_REVISION)
        before_downgrade = asyncio.run(schema_state(url))
        command.downgrade(config, MUSIC_REVISION)
        after_downgrade = asyncio.run(schema_state(url))
        command.upgrade(config, "head")
        after_upgrade = asyncio.run(schema_state(url))
    finally:
        # 남은 연결이 있어도 지울 수 있게 FORCE를 붙인다.
        asyncio.run(
            execute_autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        )

    # 전제: 올린 상태에 이 테이블과 넣은 행이 있다. 행을 넣지 못한 채로 견주면 되돌리기가 행을
    # 지워도 드러나지 않는다.
    assert after_first_upgrade.tables == EARLIER_TABLES | {TABLE}
    assert after_first_upgrade.reading_progress_columns == tuple(
        (name, kind, not_null)
        for name, (kind, not_null) in sorted(READING_PROGRESS_COLUMNS.items())
    )
    assert after_first_upgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_first_upgrade.user_emails == ("reader@example.com",)
    assert after_first_upgrade.book_ids == ("sample-novel",)
    assert dict(after_first_upgrade.earlier_row_counts) == {
        "allowed_emails": 1,
        "users": 1,
        "login_sessions": 0,
        "embedding_models": len(SEEDED_EMBEDDING_MODELS),
        "books": 1,
        "book_versions": 2,
        "chapters": 4,
        "scenes": 4,
        "scene_embeddings": 8,
        "tracks": 0,
        "track_versions": 0,
        "track_segments": 0,
        "segment_embeddings": 0,
    }
    assert progress_after_first_upgrade == 1
    assert before_downgrade == after_first_upgrade

    # 한 단계 더 되돌리면 이 테이블만 없어진다.
    assert after_downgrade == before_downgrade._replace(
        tables=before_downgrade.tables - {TABLE}, reading_progress_columns=()
    )
    # 다시 올리면 처음과 같다.
    assert after_upgrade == after_first_upgrade


def test_the_revision_that_creates_reading_progress_follows_the_music_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused/unused"))
    revision = script.get_revision(READING_PROGRESS_REVISION)

    assert revision is not None
    assert revision.down_revision == MUSIC_REVISION


# --- TC-6.2.2 ---------------------------------------------------------------------


async def test_second_row_for_the_same_user_and_book_is_rejected(db_engine: AsyncEngine) -> None:
    reader = await insert_user(db_engine, "reader")
    other = await insert_user(db_engine, "other")
    await execute(db_engine, INSERT_BOOK, id="book-a")
    await execute(db_engine, INSERT_BOOK, id="book-b")
    await insert_progress(db_engine, reader, "book-a", chapter_no=1, first_sentence_idx=50)

    violation = await rejection(
        db_engine,
        INSERT_PROGRESS,
        user_id=reader,
        book_id="book-a",
        chapter_no=2,
        first_sentence_idx=110,
    )
    # 같은 사용자의 다른 책, 다른 사용자의 같은 책은 받는다.
    await insert_progress(db_engine, reader, "book-b", chapter_no=1, first_sentence_idx=5)
    await insert_progress(db_engine, other, "book-a", chapter_no=1, first_sentence_idx=7)

    assert violation == Violation(UniqueViolationError, PK)
    assert await progress_rows(db_engine) == {
        (reader, "book-a", 1, 50),
        (reader, "book-b", 1, 5),
        (other, "book-a", 1, 7),
    }


async def test_chapter_no_zero_is_rejected_and_one_is_accepted(db_engine: AsyncEngine) -> None:
    reader = await insert_user(db_engine, "reader")
    await execute(db_engine, INSERT_BOOK, id="book-a")

    violation = await rejection(
        db_engine,
        INSERT_PROGRESS,
        user_id=reader,
        book_id="book-a",
        chapter_no=0,
        first_sentence_idx=0,
    )
    await insert_progress(db_engine, reader, "book-a", chapter_no=1, first_sentence_idx=0)

    assert violation == Violation(CheckViolationError, CHAPTER_NO_CHECK)
    assert await progress_rows(db_engine) == {(reader, "book-a", 1, 0)}


async def test_first_sentence_idx_minus_one_is_rejected_and_zero_is_accepted(
    db_engine: AsyncEngine,
) -> None:
    reader = await insert_user(db_engine, "reader")
    await execute(db_engine, INSERT_BOOK, id="book-a")

    violation = await rejection(
        db_engine,
        INSERT_PROGRESS,
        user_id=reader,
        book_id="book-a",
        chapter_no=1,
        first_sentence_idx=-1,
    )
    await insert_progress(db_engine, reader, "book-a", chapter_no=1, first_sentence_idx=0)

    assert violation == Violation(CheckViolationError, FIRST_SENTENCE_IDX_CHECK)
    assert await progress_rows(db_engine) == {(reader, "book-a", 1, 0)}


async def test_row_pointing_at_a_missing_user_is_rejected(db_engine: AsyncEngine) -> None:
    await execute(db_engine, INSERT_BOOK, id="book-a")

    violation = await rejection(
        db_engine,
        INSERT_PROGRESS,
        user_id=uuid.uuid4(),
        book_id="book-a",
        chapter_no=1,
        first_sentence_idx=0,
    )

    assert violation == Violation(ForeignKeyViolationError, USER_FK)
    assert await progress_rows(db_engine) == set()


async def test_row_pointing_at_a_missing_book_is_rejected(db_engine: AsyncEngine) -> None:
    reader = await insert_user(db_engine, "reader")

    violation = await rejection(
        db_engine,
        INSERT_PROGRESS,
        user_id=reader,
        book_id="no-such-book",
        chapter_no=1,
        first_sentence_idx=0,
    )

    assert violation == Violation(ForeignKeyViolationError, BOOK_FK)
    assert await progress_rows(db_engine) == set()


async def test_deleting_a_user_deletes_only_that_users_rows(db_engine: AsyncEngine) -> None:
    reader = await insert_user(db_engine, "reader")
    other = await insert_user(db_engine, "other")
    await execute(db_engine, INSERT_BOOK, id="book-a")
    await insert_progress(db_engine, reader, "book-a", chapter_no=1, first_sentence_idx=50)
    await insert_progress(db_engine, other, "book-a", chapter_no=1, first_sentence_idx=7)

    await execute(db_engine, "DELETE FROM users WHERE id = :id", id=reader)

    assert await progress_rows(db_engine) == {(other, "book-a", 1, 7)}


async def test_deleting_a_book_deletes_only_that_books_rows(db_engine: AsyncEngine) -> None:
    reader = await insert_user(db_engine, "reader")
    await insert_book_with_contents(db_engine, "book-a")
    await execute(db_engine, INSERT_BOOK, id="book-b")
    await insert_progress(db_engine, reader, "book-a", chapter_no=2, first_sentence_idx=6)
    await insert_progress(db_engine, reader, "book-b", chapter_no=1, first_sentence_idx=5)

    await execute(db_engine, "DELETE FROM books WHERE id = 'book-a'")

    assert await progress_rows(db_engine) == {(reader, "book-b", 1, 5)}


@pytest.mark.parametrize("column", list(READING_PROGRESS_COLUMNS))
async def test_null_in_any_column_is_rejected(db_engine: AsyncEngine, column: str) -> None:
    reader = await insert_user(db_engine, "reader")
    await execute(db_engine, INSERT_BOOK, id="book-a")
    params: dict[str, object] = {
        "user_id": reader,
        "book_id": "book-a",
        "chapter_no": 1,
        "first_sentence_idx": 0,
        "updated_at": datetime.now(UTC),
    }
    # 전제: NULL이 없으면 같은 값이 들어간다. 다른 이유로 거부되는 값이 아니다.
    await execute(db_engine, INSERT_PROGRESS_ALL_PARAMS, **params)
    await execute(db_engine, "DELETE FROM reading_progress")

    with pytest.raises(IntegrityError) as caught:
        await execute(db_engine, INSERT_PROGRESS_ALL_PARAMS, **{**params, column: None})

    assert caught.value.orig is not None
    cause = caught.value.orig.__cause__
    assert isinstance(cause, asyncpg.PostgresError)
    assert (type(cause), cause.as_dict().get("column_name")) == (NotNullViolationError, column)
    assert await progress_rows(db_engine) == set()
