"""읽은 위치를 저장하고 읽는 저장소(app/books/repository.py의 ReadingProgressStore 기능).

TC-6.2.3을 docs/backlog/epic-6/testcase.md의 합격 기준대로 확인하고, S6.2의 "못 박을 것" 가운데
저장소가 지키는 것(책을 다시 적재해도 읽은 위치를 지우지 않는다, 범위로 가리지 않는다)을 본다.
테이블의 제약은 tests/books/test_models_reading_progress.py가 본다.

- 사용자 reader와 other는 users에 SQL로 넣는다. 사용자를 저장하는 기능은 책 저장소에 없다.
- 책은 BooksRepository.save_book_version으로 저장하고 커밋해 둔다(tests/support/books.py의
  save_and_commit). book-a는 버전 1이 [(0, 199)], 최신 버전 2가 [(0, 99), (100, 149)]이고, book-b는
  [(0, 39)]다(testcase.md의 "정상 상태").
- 저장소는 커밋하지 않는다. 그래서 세션을 되돌리면(rollback) 저장한 것이 남지 않아야 한다.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import asyncpg
import pytest
from asyncpg.exceptions import ForeignKeyViolationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from app.core.ports import ReadingPosition
from tests.support.books import save_and_commit
from tests.support.reading_progress import BOOK_A, BOOK_B, book_with_chapters
from tests.support.statements import recorded_commits, recorded_statements

pytestmark = pytest.mark.integration

INSERT_USER = (
    "INSERT INTO users (email, google_sub, display_name) "
    "VALUES (:email, :google_sub, '이름') RETURNING id"
)
SELECT_ROWS = (
    "SELECT user_id, book_id, chapter_no, first_sentence_idx, updated_at FROM reading_progress"
)

# 책 영역에서 읽은 위치 말고 다른 테이블을 가리키는 글자. 읽기는 저장된 값을 그대로 돌려주므로
# 책이나 챕터를 함께 읽지 않는다. reading_progress.book_id의 `book_id`는 걸리지 않는다.
BOOK_TABLE = re.compile(r"\b(?:books|book_versions|chapters)\b", re.IGNORECASE)


class Users(NamedTuple):
    reader: uuid.UUID
    other: uuid.UUID


async def insert_user(engine: AsyncEngine, name: str) -> uuid.UUID:
    async with engine.begin() as connection:
        user_id = await connection.scalar(
            text(INSERT_USER), {"email": f"{name}@example.com", "google_sub": f"sub-{name}"}
        )
    assert isinstance(user_id, uuid.UUID)
    return user_id


async def prepare(engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]) -> Users:
    """사용자 둘과 book-a(버전 1, 2), book-b를 저장하고 커밋한다."""
    users = Users(
        reader=await insert_user(engine, "reader"), other=await insert_user(engine, "other")
    )
    assert await save_and_commit(session_factory, book_with_chapters(BOOK_A, [(0, 199)])) == 1
    assert (
        await save_and_commit(session_factory, book_with_chapters(BOOK_A, [(0, 99), (100, 149)]))
        == 2
    )
    assert await save_and_commit(session_factory, book_with_chapters(BOOK_B, [(0, 39)])) == 1
    return users


async def stored_rows(
    engine: AsyncEngine,
) -> dict[tuple[uuid.UUID, str], tuple[int, int, datetime]]:
    async with engine.connect() as connection:
        rows = await connection.execute(text(SELECT_ROWS))
        return {
            (row.user_id, row.book_id): (row.chapter_no, row.first_sentence_idx, row.updated_at)
            for row in rows
        }


# --- TC-6.2.3 ------------------------------------------------------------------------


async def test_saving_inserts_or_replaces_only_that_pair_in_one_statement_without_commit(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.2.3: 한 세션에서 저장하고 다시 저장하고 읽은 뒤, 커밋하지 않고 되돌린다.

    다시 저장하기 전에 updated_at을 하루 전으로 바꿔 둔다. 다시 저장할 때 updated_at을 바꾸지 않으면
    하루 전의 값이 남는다. 같은 트랜잭션 안의 now()는 트랜잭션이 시작한 시각이므로, 다시 저장한
    시각은 지금과 한 시간 안쪽으로 본다.
    """
    users = await prepare(db_engine, db_session_factory)

    async with recorded_commits(db_engine) as commits:
        async with db_session_factory() as session:
            repository = BooksRepository(session)
            async with recorded_statements(db_engine) as first_save:
                await repository.save_position(users.reader, BOOK_A, ReadingPosition(1, 50))
            await session.execute(
                text(
                    "UPDATE reading_progress SET updated_at = now() - interval '1 day' "
                    "WHERE user_id = :user_id AND book_id = :book_id"
                ),
                {"user_id": users.reader, "book_id": BOOK_A},
            )
            day_ago = await session.scalar(
                text(
                    "SELECT updated_at FROM reading_progress "
                    "WHERE user_id = :user_id AND book_id = :book_id"
                ),
                {"user_id": users.reader, "book_id": BOOK_A},
            )
            async with recorded_statements(db_engine) as later_saves:
                await repository.save_position(users.reader, BOOK_A, ReadingPosition(2, 110))
                await repository.save_position(users.reader, BOOK_B, ReadingPosition(1, 5))
                await repository.save_position(users.other, BOOK_A, ReadingPosition(1, 7))
            async with recorded_statements(db_engine) as reads:
                read = [
                    await repository.get_position(users.reader, BOOK_A),
                    await repository.get_position(users.reader, BOOK_B),
                    await repository.get_position(users.other, BOOK_A),
                    await repository.get_position(users.other, BOOK_B),
                ]
            rows = {
                (row.user_id, row.book_id): (
                    row.chapter_no,
                    row.first_sentence_idx,
                    row.updated_at,
                )
                for row in await session.execute(text(SELECT_ROWS))
            }
            await session.rollback()
    now = datetime.now(UTC)

    # 전제: 하루 전으로 바꾸는 문장이 그 행을 바꿨다.
    assert isinstance(day_ago, datetime)
    assert abs(day_ago - (now - timedelta(days=1))) < timedelta(hours=1)

    assert set(rows) == {(users.reader, BOOK_A), (users.reader, BOOK_B), (users.other, BOOK_A)}
    assert rows[(users.reader, BOOK_A)][:2] == (2, 110)
    assert rows[(users.reader, BOOK_B)][:2] == (1, 5)
    assert rows[(users.other, BOOK_A)][:2] == (1, 7)
    updated_at = rows[(users.reader, BOOK_A)][2]
    assert updated_at != day_ago
    assert abs(updated_at - now) < timedelta(hours=1)
    for _, _, saved_at in rows.values():
        assert abs(saved_at - now) < timedelta(hours=1)

    assert read == [
        ReadingPosition(chapter_no=2, first_sentence_idx=110),
        ReadingPosition(chapter_no=1, first_sentence_idx=5),
        ReadingPosition(chapter_no=1, first_sentence_idx=7),
        None,
    ]

    # 저장은 호출마다 SQL 한 문장(INSERT ... ON CONFLICT DO UPDATE)이고, 읽기도 호출마다 한
    # 문장이다.
    for statement in first_save + later_saves:
        assert re.search(r"\bINSERT\s+INTO\s+reading_progress\b", statement, re.IGNORECASE)
        assert re.search(r"\bON\s+CONFLICT\b", statement, re.IGNORECASE)
    assert len(first_save) == 1
    assert len(later_saves) == 3
    assert len(reads) == 4
    assert [statement for statement in reads if BOOK_TABLE.search(statement)] == []

    # 저장소는 커밋하지 않는다. 되돌린 뒤에는 행이 없다.
    assert commits == []
    assert await stored_rows(db_engine) == {}


# --- 재적재 (S6.2 못 박을 것) -----------------------------------------------------------


async def test_reloading_the_book_keeps_the_saved_position_and_reading_does_not_filter_it(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """(1, 50)을 저장한 뒤 book-a를 [(0, 39)]로 다시 적재한다(버전 3).

    저장된 위치는 새 버전의 범위 밖이지만, 행은 그대로이고 저장소는 저장된 값을 그대로 돌려준다.
    범위 밖인지는 service가 응답할 때 가린다.
    """
    users = await prepare(db_engine, db_session_factory)
    async with db_session_factory() as session:
        await BooksRepository(session).save_position(users.reader, BOOK_A, ReadingPosition(1, 50))
        await session.commit()
    before_reload = await stored_rows(db_engine)

    version_no = await save_and_commit(db_session_factory, book_with_chapters(BOOK_A, [(0, 39)]))
    async with db_session_factory() as session:
        position = await BooksRepository(session).get_position(users.reader, BOOK_A)

    assert version_no == 3
    assert list(before_reload) == [(users.reader, BOOK_A)]
    assert before_reload[(users.reader, BOOK_A)][:2] == (1, 50)
    assert await stored_rows(db_engine) == before_reload
    assert position == ReadingPosition(chapter_no=1, first_sentence_idx=50)


# --- 담을 수 없는 책 ID ---------------------------------------------------------------


@pytest.mark.parametrize(
    "book_id",
    [
        pytest.param("book\x00a", id="nul"),
        pytest.param("\x00", id="nul-only"),
        pytest.param("book\ud800a", id="lone-surrogate"),
    ],
)
async def test_book_id_the_database_cannot_hold_is_not_sent(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    book_id: str,
) -> None:
    """데이터베이스가 담을 수 없는 글자가 든 책 ID는 문장을 보내기 전에 가려 None을 돌려준다.

    문장을 보낸 뒤 예외를 잡아 None으로 바꾸면 보낸 문장이 남고, 같은 세션의 뒤 호출이 실패한다.
    """
    users = await prepare(db_engine, db_session_factory)
    async with db_session_factory() as session:
        repository = BooksRepository(session)
        await repository.save_position(users.reader, BOOK_A, ReadingPosition(1, 50))
        async with recorded_statements(db_engine) as statements:
            assert await repository.get_position(users.reader, book_id) is None
        # 전제: 담을 수 있는 책 ID는 문장을 보낸다. 기록이 아무것도 잡지 못해 초록이 되지 않게 한다.
        async with recorded_statements(db_engine) as sent_for_storable:
            assert await repository.get_position(users.reader, "no-such-book") is None
            assert await repository.get_position(users.reader, BOOK_A) == ReadingPosition(1, 50)

    assert statements == []
    assert len(sent_for_storable) == 2


# --- 없는 대상 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("target", "constraint"),
    [
        pytest.param("book", "fk_reading_progress_book_id_books", id="missing-book"),
        pytest.param("user", "fk_reading_progress_user_id_users", id="missing-user"),
    ],
)
async def test_saving_for_a_missing_book_or_user_raises_the_integrity_error(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    target: str,
    constraint: str,
) -> None:
    """저장소는 책이나 사용자가 있는지 다시 확인하지 않고, 외래 키 위반을 삼키지 않는다."""
    users = await prepare(db_engine, db_session_factory)
    user_id = uuid.uuid4() if target == "user" else users.reader
    book_id = "no-such-book" if target == "book" else BOOK_A

    async with db_session_factory() as session:
        with pytest.raises(IntegrityError) as caught:
            await BooksRepository(session).save_position(user_id, book_id, ReadingPosition(1, 0))

    assert caught.value.orig is not None
    cause = caught.value.orig.__cause__
    assert isinstance(cause, asyncpg.PostgresError)
    assert (type(cause), cause.as_dict().get("constraint_name")) == (
        ForeignKeyViolationError,
        constraint,
    )
    assert await stored_rows(db_engine) == {}
