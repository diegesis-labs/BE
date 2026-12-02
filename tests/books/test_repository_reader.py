"""독자용으로 책을 읽는 repository(app/books/repository.py의 BookReader 기능)의 통합 테스트.

TC-4.2.1부터 TC-4.2.8까지를 docs/backlog/epic-4/testcase.md의 합격 기준대로 확인한다. 스키마는
docs/ARCHITECTURE.md 6절에, 응답의 대상과 순서는 docs/API.md 4.5절과 4.6절에 있다.

- 책은 BooksRepository.save_book_version으로 넣고(tests/support/books.py의 save_and_commit),
  기대하는 값은 그 도우미가 만든 책에서 꺼낸다. 테스트에 값을 따로 적으면 저장한 책과 기대가
  어긋나도 모른다.
- 저장의 결과가 테스트의 전제가 되는 곳(created_at의 순서와 같음)은 repository를 거치지 않고 SQL로
  먼저 확인한다. 전제가 어긋나면 틀린 정렬도 초록이 되기 때문이다.
- 한 세션으로 이어서 부르는 테스트가 있다. 앞의 호출이 실패한 문장을 보내 트랜잭션을 망가뜨리면
  같은 세션의 뒤 호출이 실패하므로 드러난다.
"""

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any, cast

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.books.models import ChapterModel, SceneEmbeddingModel, SceneModel
from app.books.repository import BooksRepository
from app.core.ports import (
    BookListEntry,
    BookOutline,
    BookToStore,
    ChapterBody,
    ChapterOutline,
    ChapterToStore,
)
from tests.support.books import (
    another_book,
    normal_book,
    old_book,
    save_and_commit,
    sized_book,
)

pytestmark = pytest.mark.integration

BOOK_ID = "sample-novel"

# PostgreSQL의 integer(32비트)가 담는 범위의 양 끝.
INT32_MIN = -(2**31)
INT32_MAX = 2**31 - 1


def expected_outline(book: BookToStore, version_no: int) -> BookOutline:
    """저장한 책을 get_book으로 읽었을 때의 값. 챕터는 번호순이고 본문은 담지 않는다."""
    return BookOutline(
        id=book.id,
        title=book.title,
        author=book.author,
        language=book.language,
        version_no=version_no,
        chapters=tuple(
            ChapterOutline(
                chapter_no=chapter.chapter_no,
                title=chapter.title,
                first_sentence_idx=chapter.first_sentence_idx,
                last_sentence_idx=chapter.last_sentence_idx,
            )
            for chapter in sorted(book.chapters, key=lambda chapter: chapter.chapter_no)
        ),
    )


def paragraphs_of(chapter: ChapterToStore) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], chapter.content["paragraphs"])


def expected_body(book: BookToStore, version_no: int, chapter_no: int) -> ChapterBody:
    """저장한 책의 챕터를 get_chapter로 읽었을 때의 값. 본문은 넘긴 paragraphs 그대로다."""
    [chapter] = [chapter for chapter in book.chapters if chapter.chapter_no == chapter_no]
    return ChapterBody(
        book_id=book.id,
        version_no=version_no,
        chapter_no=chapter.chapter_no,
        title=chapter.title,
        paragraphs=paragraphs_of(chapter),
    )


def sentence_idxs(body: ChapterBody) -> list[list[int]]:
    """챕터 본문의 문단마다 그 문단의 문장 인덱스 목록."""
    return [
        [
            cast(dict[str, Any], sentence)["idx"]
            for sentence in cast(list[Any], paragraph["sentences"])
        ]
        for paragraph in body.paragraphs
    ]


def sentence_texts(body: ChapterBody) -> list[str]:
    return [
        cast(dict[str, Any], sentence)["text"]
        for paragraph in body.paragraphs
        for sentence in cast(list[Any], paragraph["sentences"])
    ]


async def created_at_by_id(engine: AsyncEngine) -> dict[str, Any]:
    async with engine.connect() as connection:
        rows = await connection.execute(text("SELECT id, created_at FROM books"))
        return {row.id: row.created_at for row in rows}


async def updated_at_by_id(engine: AsyncEngine) -> dict[str, Any]:
    async with engine.connect() as connection:
        rows = await connection.execute(text("SELECT id, updated_at FROM books"))
        return {row.id: row.updated_at for row in rows}


@asynccontextmanager
async def recorded_statements(engine: AsyncEngine) -> AsyncIterator[list[str]]:
    """블록 안에서 엔진이 데이터베이스에 보낸 SQL 문장을 차례대로 담는 목록.

    엔진이 처음 접속할 때의 준비 문장이 섞이지 않게, 기록을 시작하기 전에 한 번 접속해 둔다.
    """
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    statements: list[str] = []

    def record(*args: object) -> None:
        statements.append(str(args[2]))  # (connection, cursor, statement, parameters, ...)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


@asynccontextmanager
async def recorded_commits(engine: AsyncEngine) -> AsyncIterator[list[object]]:
    """블록 안에서 엔진의 연결이 커밋한 횟수만큼 항목이 쌓이는 목록."""
    commits: list[object] = []

    def record(connection: object) -> None:
        commits.append(connection)

    event.listen(engine.sync_engine, "commit", record)
    try:
        yield commits
    finally:
        event.remove(engine.sync_engine, "commit", record)


async def read_with_new_session[T](
    session_factory: async_sessionmaker[AsyncSession],
    read: Callable[[BooksRepository], Awaitable[T]],
) -> T:
    """새 세션의 repository로 한 번 읽는다. 세션은 커밋하지 않고 닫는다."""
    async with session_factory() as session:
        return await read(BooksRepository(session))


# --- TC-4.2.1 ------------------------------------------------------------------------


async def test_list_books_is_empty_when_no_book_is_stored(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.2.1: 책이 없는 데이터베이스에서 책의 목록을 읽는다."""
    async with db_session_factory() as session:
        assert await BooksRepository(session).list_books() == []


# --- TC-4.2.2 ------------------------------------------------------------------------


async def test_list_books_orders_by_first_load_and_counts_current_chapters(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.2.2: 옛 책, 다른 책, 정상 책을 이 순서로 따로 커밋해 저장한 뒤 목록을 읽는다.

    created_at은 트랜잭션이 시작한 시각이므로, 따로 커밋해야 세 저장의 시각이 서로 다르다.
    마지막으로 적재한 순서(updated_at)와 ID의 순서는 둘 다 another-book이 먼저이고, 처음 적재한
    순서만 sample-novel이 먼저다.
    """
    await save_and_commit(db_session_factory, old_book())
    await save_and_commit(db_session_factory, another_book())
    await save_and_commit(db_session_factory, normal_book())
    # 전제: 처음 적재한 순서와 마지막으로 적재한 순서가 서로 반대다. 같으면 틀린 정렬도 초록이다.
    created_at = await created_at_by_id(db_engine)
    updated_at = await updated_at_by_id(db_engine)
    assert created_at[BOOK_ID] < created_at["another-book"]
    assert updated_at["another-book"] < updated_at[BOOK_ID]

    async with db_session_factory() as session:
        entries = await BooksRepository(session).list_books()

    normal, another = normal_book(), another_book()
    assert entries == [
        BookListEntry(
            id=BOOK_ID,
            title=normal.title,
            author=normal.author,
            language=normal.language,
            chapter_count=3,
        ),
        BookListEntry(
            id="another-book",
            title=another.title,
            author=None,
            language=another.language,
            chapter_count=1,
        ),
    ]
    assert (entries[0].title, entries[0].author) == ("견본 소설", "견본 작가")


# --- TC-4.2.3 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("saved_ids", "expected_ids"),
    [
        (("b-book", "a-book"), ["a-book", "b-book"]),
        # ID의 순서는 글자의 코드 포인트 순서다(`-`가 영소문자보다 앞). 데이터베이스의 로캘에 따라
        # 문장 부호를 건너뛰고 비교하면 `ab`가 먼저 나온다. 운영과 테스트의 로캘이 달라도 순서는
        # 같아야 한다.
        (("ab", "a-c"), ["a-c", "ab"]),
        # 두 권으로는 순서를 정하지 않은 구현이 우연히 맞을 수 있다(집계의 해시 순서 등). 여러 권을
        # 섞인 순서로 저장해 우연히 맞을 가능성을 없앤다.
        (
            ("d-book", "b-book", "f-book", "a-book", "e-book", "c-book"),
            ["a-book", "b-book", "c-book", "d-book", "e-book", "f-book"],
        ),
    ],
    ids=["a-book-b-book", "code-point-order", "six-books"],
)
async def test_list_books_orders_books_loaded_at_the_same_time_by_id(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    saved_ids: tuple[str, ...],
    expected_ids: list[str],
) -> None:
    """TC-4.2.3: 한 트랜잭션 안에서 책들을 저장해 created_at을 같게 만든 뒤 목록을 읽는다.

    저장한 순서는 기대하는 순서와 다르다. 그래서 순서를 정하지 않아 넣은 순서대로 나와도 실패한다.
    """
    async with db_session_factory() as session:
        repository = BooksRepository(session)
        for book_id in saved_ids:
            await repository.save_book_version(replace(another_book(), id=book_id))
        await session.commit()
    # 전제: 책들의 created_at이 모두 같고, 저장한 순서가 기대하는 순서가 아니다.
    created_at = await created_at_by_id(db_engine)
    assert sorted(created_at) == sorted(saved_ids)
    assert len(set(created_at.values())) == 1
    assert list(saved_ids) != expected_ids

    async with db_session_factory() as session:
        entries = await BooksRepository(session).list_books()

    assert [entry.id for entry in entries] == expected_ids


# --- TC-4.2.4 ------------------------------------------------------------------------


async def test_get_book_reads_the_current_version_with_its_chapters_in_order(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.2.4: 옛 책과 정상 책을 저장한 뒤 sample-novel과 없는 책 no-such-book을 읽는다."""
    await save_and_commit(db_session_factory, old_book())
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        book = await repository.get_book(BOOK_ID)
        missing = await repository.get_book("no-such-book")

    assert book == expected_outline(normal_book(), version_no=2)
    assert book is not None
    assert (book.title, book.author, book.version_no) == ("견본 소설", "견본 작가", 2)
    assert book.chapters == (
        ChapterOutline(chapter_no=1, title="제1장", first_sentence_idx=0, last_sentence_idx=5),
        ChapterOutline(chapter_no=2, title="제2장", first_sentence_idx=6, last_sentence_idx=9),
        ChapterOutline(chapter_no=3, title="제3장", first_sentence_idx=10, last_sentence_idx=11),
    )
    assert missing is None


async def test_get_book_reads_version_1_before_the_book_is_loaded_again(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """옛 책만 저장했을 때에는 그 버전(1)이 현재 버전이다. 현재 버전을 고르는 조건을 본다."""
    await save_and_commit(db_session_factory, old_book())

    book = await read_with_new_session(db_session_factory, lambda r: r.get_book(BOOK_ID))

    assert book == expected_outline(old_book(), version_no=1)


async def test_get_book_orders_chapters_by_number_whatever_order_they_were_stored_in(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.2.4: 챕터를 3, 2, 1의 순서로 저장한 책도 챕터 목록은 번호순이다.

    다른 테스트의 책은 챕터를 번호순으로 저장하므로, 순서를 정하지 않아 저장한 순서대로 내는
    구현도 초록이 된다.
    """
    normal = normal_book()
    stored = replace(normal, chapters=tuple(reversed(normal.chapters)))
    # 전제: 저장하는 순서가 번호순이 아니다.
    assert [chapter.chapter_no for chapter in stored.chapters] == [3, 2, 1]
    await save_and_commit(db_session_factory, stored)

    book = await read_with_new_session(db_session_factory, lambda r: r.get_book(BOOK_ID))

    assert book == expected_outline(normal, version_no=1)
    assert book is not None
    assert [chapter.chapter_no for chapter in book.chapters] == [1, 2, 3]


# --- TC-4.2.5 ------------------------------------------------------------------------


async def test_get_chapter_reads_the_body_of_the_current_version_as_stored(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.2.5: 옛 책과 정상 책을 저장한 뒤 sample-novel의 1챕터와 3챕터를 읽는다.

    옛 책의 1챕터도 번호와 문장 범위가 같고 본문만 다르다. 그래서 옛 버전에서 읽으면 본문으로
    드러난다.
    """
    await save_and_commit(db_session_factory, old_book())
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        first = await repository.get_chapter(BOOK_ID, 1)
        third = await repository.get_chapter(BOOK_ID, 3)

    normal = normal_book()
    assert first == expected_body(normal, version_no=2, chapter_no=1)
    assert third == expected_body(normal, version_no=2, chapter_no=3)
    assert first is not None
    assert third is not None
    assert (first.book_id, first.version_no, first.chapter_no, first.title) == (
        BOOK_ID,
        2,
        1,
        "제1장",
    )
    assert [paragraph["paragraph_idx"] for paragraph in first.paragraphs] == [0, 1]
    assert sentence_idxs(first) == [[0, 1, 2], [3, 4, 5]]
    assert sentence_idxs(third) == [[10, 11]]
    # 전제와 함께 본다: 옛 책의 1챕터는 문장 인덱스가 같고 본문이 모두 다르다.
    old_first = expected_body(old_book(), version_no=1, chapter_no=1)
    assert sentence_idxs(old_first) == sentence_idxs(first)
    assert set(sentence_texts(first)).isdisjoint(sentence_texts(old_first))


async def test_get_chapter_reads_the_old_body_before_the_book_is_loaded_again(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """옛 책만 저장했을 때에는 그 버전의 본문이 나온다. 현재 버전을 고르는 조건을 본다."""
    await save_and_commit(db_session_factory, old_book())

    body = await read_with_new_session(db_session_factory, lambda r: r.get_chapter(BOOK_ID, 1))

    assert body == expected_body(old_book(), version_no=1, chapter_no=1)


async def test_get_chapter_does_not_find_a_chapter_only_in_another_book(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """다른 책에만 있는 챕터 번호는 없음이다. 책을 보지 않고 챕터 번호로만 찾으면 드러난다."""
    await save_and_commit(db_session_factory, normal_book())
    await save_and_commit(db_session_factory, another_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        another_first = await repository.get_chapter("another-book", 1)
        another_third = await repository.get_chapter("another-book", 3)

    assert another_first == expected_body(another_book(), version_no=1, chapter_no=1)
    assert another_third is None


# --- TC-4.2.6 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "chapter_no",
    [0, -1, 4, 2147483648, 99999999999999999999, INT32_MIN - 1, INT32_MAX, INT32_MIN],
)
async def test_get_chapter_returns_none_for_chapter_numbers_outside_the_current_version(
    db_session_factory: async_sessionmaker[AsyncSession], chapter_no: int
) -> None:
    """TC-4.2.6: 정상 책을 저장한 뒤 범위 밖의 챕터 번호로 읽는다.

    한 세션으로 이어서 부른다. 큰 번호를 그대로 질의에 넘겨 실패한 문장을 보내면 트랜잭션이
    망가져 뒤의 호출(1챕터 읽기)이 실패한다. 32비트 정수의 양 끝(INT32_MAX, INT32_MIN)은 담을 수
    있는 값이므로 질의를 보내고 없음을 받는다.
    """
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        assert await repository.get_chapter(BOOK_ID, chapter_no) is None
        assert await repository.get_chapter(BOOK_ID, 1) == expected_body(
            normal_book(), version_no=1, chapter_no=1
        )


async def test_get_chapter_returns_none_for_a_missing_book(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.2.6: 없는 책 no-such-book의 1챕터를 읽는다."""
    await save_and_commit(db_session_factory, normal_book())

    assert (
        await read_with_new_session(db_session_factory, lambda r: r.get_chapter("no-such-book", 1))
        is None
    )


@pytest.mark.parametrize("chapter_no", [2147483648, 99999999999999999999, INT32_MIN - 1, -(10**20)])
async def test_chapter_numbers_the_database_cannot_hold_are_not_sent(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    chapter_no: int,
) -> None:
    """32비트 정수의 범위를 넘는 번호는 질의를 보내기 전에 가려 없음을 돌려준다.

    질의를 보낸 뒤 예외를 잡아 없음으로 바꾸면 보낸 문장이 남는다.
    """
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        async with recorded_statements(db_engine) as statements:
            assert await repository.get_chapter(BOOK_ID, chapter_no) is None
        # 전제: 담을 수 있는 번호는 질의를 보낸다. 기록이 아무것도 잡지 못해 초록이 되지 않게 한다.
        async with recorded_statements(db_engine) as sent_for_storable:
            assert await repository.get_chapter(BOOK_ID, INT32_MAX) is None

    assert statements == []
    assert len(sent_for_storable) == 1


# --- TC-4.2.7 ------------------------------------------------------------------------

# 책 ID의 형식에 맞지 않는 값. 형식을 검사하지 않고 그런 책이 없는 것으로 다룬다(ADR-054).
MALFORMED_BOOK_IDS = [
    pytest.param("Sample Novel", id="space-and-capitals"),
    pytest.param("", id="empty"),
    pytest.param("sample\x00novel", id="nul"),
    pytest.param("a" * 1000, id="1000-letters"),
    pytest.param("sample-novel'; --", id="quote"),
    pytest.param("sample\ud800novel", id="lone-surrogate"),
]

# 데이터베이스가 담을 수 없는 글자가 든 책 ID. U+0000은 text에 담기지 않고, 짝이 없는 서로게이트는
# UTF-8로 나타낼 수 없다(docs/GLOSSARY.md).
UNSTORABLE_BOOK_IDS = [
    pytest.param("sample\x00novel", id="nul"),
    pytest.param("\x00", id="nul-only"),
    pytest.param("sample\ud800novel", id="lone-surrogate"),
    pytest.param("\udfff", id="low-surrogate-only"),
]


@pytest.mark.parametrize("book_id", MALFORMED_BOOK_IDS)
async def test_malformed_book_ids_are_missing_and_leave_the_session_usable(
    db_session_factory: async_sessionmaker[AsyncSession], book_id: str
) -> None:
    """TC-4.2.7: 정상 책을 저장한 뒤 형식에 맞지 않는 책 ID로 책과 그 1챕터를 읽는다.

    한 세션으로 이어서 부른다. 질의의 예외를 잡아 없음으로 바꾸면 트랜잭션이 망가진 채로 남아,
    같은 세션에서 sample-novel을 읽는 뒤의 호출이 실패한다.
    """
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        assert await repository.get_book(book_id) is None
        assert await repository.get_chapter(book_id, 1) is None
        assert await repository.list_books() != []
        assert await repository.get_book(BOOK_ID) == expected_outline(normal_book(), version_no=1)
        assert await repository.get_chapter(BOOK_ID, 1) == expected_body(
            normal_book(), version_no=1, chapter_no=1
        )


@pytest.mark.parametrize("book_id", UNSTORABLE_BOOK_IDS)
async def test_book_ids_the_database_cannot_hold_are_not_sent(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    book_id: str,
) -> None:
    """데이터베이스가 담을 수 없는 글자가 든 책 ID는 질의를 보내기 전에 가려 없음을 돌려준다."""
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        async with recorded_statements(db_engine) as statements:
            assert await repository.get_book(book_id) is None
            assert await repository.get_chapter(book_id, 1) is None
        # 전제: 담을 수 있는 책 ID는 질의를 보낸다.
        async with recorded_statements(db_engine) as sent_for_storable:
            assert await repository.get_book("no-such-book") is None
            assert await repository.get_chapter("no-such-book", 1) is None

    assert statements == []
    assert len(sent_for_storable) == 2


# --- TC-4.2.8 ------------------------------------------------------------------------

# 행을 잠그는 SELECT의 네 세기. FOR UPDATE, FOR NO KEY UPDATE, FOR SHARE, FOR KEY SHARE다.
# "FOR UPDATE"와 "FOR SHARE"라는 글자만 찾으면 FOR NO KEY UPDATE와 FOR KEY SHARE를 놓친다.
_ROW_LOCK = re.compile(
    r"\bFOR\s+(?:NO\s+KEY\s+)?UPDATE\b|\bFOR\s+(?:KEY\s+)?SHARE\b", re.IGNORECASE
)

# 장면의 테이블을 가리키는 글자. SQLAlchemy가 붙이는 별칭(scenes_1 등)도 잡는다. 독자용 읽기는
# 장면을 조회하지 않는다(E4 "못 박을 것", ADR-005).
_SCENE_TABLE = re.compile(r"\b(?:scenes|scene_embeddings)(?:_\d+)?\b")


def locks_rows(statement: str) -> bool:
    return _ROW_LOCK.search(statement) is not None


def reads_scenes(statement: str) -> bool:
    return _SCENE_TABLE.search(statement) is not None


@pytest.mark.parametrize(
    ("read", "key_share", "clause"),
    [
        (False, False, "FOR UPDATE"),
        (False, True, "FOR NO KEY UPDATE"),
        (True, False, "FOR SHARE"),
        (True, True, "FOR KEY SHARE"),
    ],
    ids=["update", "no-key-update", "share", "key-share"],
)
def test_row_lock_detector_finds_every_lock_strength(
    read: bool, key_share: bool, clause: str
) -> None:
    # 아래 검사가 잠금의 세기 하나라도 놓치면, 그 세기로 행을 잠그는 읽기도 초록이 된다.
    plain = select(ChapterModel.chapter_no)
    locked = plain.with_for_update(read=read, key_share=key_share)
    statement = str(locked.compile(dialect=postgresql.dialect()))
    # 전제: SQLAlchemy가 그 세기의 절을 붙였다.
    assert clause in statement
    assert locks_rows(statement)
    assert not locks_rows(str(plain.compile(dialect=postgresql.dialect())))


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("SELECT scenes.caption FROM scenes", True),
        ("SELECT scenes_1.caption FROM scenes AS scenes_1", True),
        ("SELECT count(*) FROM scene_embeddings", True),
        ("SELECT chapters.content FROM chapters JOIN book_versions ON x", False),
        ("SELECT chapters.first_sentence_idx, chapters.last_sentence_idx FROM chapters", False),
    ],
)
def test_scene_table_detector(statement: str, expected: bool) -> None:
    # 아래 검사가 장면의 테이블을 놓치면 독자용 읽기가 장면을 조회해도 초록이 된다.
    assert reads_scenes(statement) is expected


async def test_the_scene_check_finds_a_statement_that_reads_scenes(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.2.8의 장면 검사가 실제로 보낸 문장에서 장면의 테이블을 찾아내는지 본다.

    장면의 캡션을 부질의로 고르거나 벡터의 행을 세는 문장은 잡히고, 챕터만 읽는 문장은 잡히지 않아야
    한다.
    """
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        async with recorded_statements(db_engine) as caption_subquery:
            caption = select(SceneModel.caption).limit(1).scalar_subquery()
            await session.execute(select(ChapterModel.chapter_no, caption).limit(1))
        async with recorded_statements(db_engine) as embedding_rows:
            await session.execute(select(func.count()).select_from(SceneEmbeddingModel))
        async with recorded_statements(db_engine) as chapters_only:
            await session.execute(select(ChapterModel.chapter_no, ChapterModel.content).limit(1))

    assert any(reads_scenes(statement) for statement in caption_subquery)
    assert any(reads_scenes(statement) for statement in embedding_rows)
    assert chapters_only and not any(reads_scenes(statement) for statement in chapters_only)


async def test_reads_send_the_same_select_statements_whatever_the_number_of_chapters(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.2.8: 챕터가 3개인 책과 40개인 책에서 세 기능이 보내는 SQL 문장을 센다.

    목록은 책이 하나일 때와 둘일 때를 센다. 책 한 권과 챕터 하나는 두 책을 각각 읽는다. 보낸 문장은
    모두 SELECT이고 행을 잠그지 않으며 장면의 테이블을 읽지 않는다. 책 한 권을 읽는 문장에는
    본문(content)이 없다. 읽기만 하므로 연결은 커밋하지 않는다.
    """
    small = normal_book()
    large = sized_book("large-book", chapter_count=40, scene_count=40)

    async def statements_of[T](
        read: Callable[[BooksRepository], Awaitable[T]],
    ) -> tuple[list[str], T]:
        async with db_session_factory() as session:
            async with recorded_statements(db_engine) as statements:
                result = await read(BooksRepository(session))
        return statements, result

    await save_and_commit(db_session_factory, small)
    async with recorded_commits(db_engine) as commits:
        list_one, entries_one = await statements_of(lambda r: r.list_books())
        await save_and_commit(db_session_factory, large)
        commits.clear()  # 저장의 커밋은 세지 않는다.
        list_two, entries_two = await statements_of(lambda r: r.list_books())
        book_small, outline_small = await statements_of(lambda r: r.get_book(small.id))
        book_large, outline_large = await statements_of(lambda r: r.get_book(large.id))
        chapter_small, body_small = await statements_of(lambda r: r.get_chapter(small.id, 3))
        chapter_large, body_large = await statements_of(lambda r: r.get_chapter(large.id, 40))

    # 전제: 두 책을 제대로 읽었다. 아무것도 읽지 않아서 문장의 수가 같아지지 않게 한다.
    assert [entry.chapter_count for entry in entries_one] == [3]
    assert [(entry.id, entry.chapter_count) for entry in entries_two] == [
        (small.id, 3),
        (large.id, 40),
    ]
    assert outline_small == expected_outline(small, version_no=1)
    assert outline_large == expected_outline(large, version_no=1)
    assert body_small == expected_body(small, version_no=1, chapter_no=3)
    assert body_large == expected_body(large, version_no=1, chapter_no=40)

    assert len(list_one) == len(list_two) == 1
    assert len(book_small) == len(book_large) > 0
    assert len(chapter_small) == len(chapter_large) > 0
    every_statement = list_one + list_two + book_small + book_large + chapter_small + chapter_large
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in every_statement)
    assert not any(locks_rows(statement) for statement in every_statement)
    assert not any(reads_scenes(statement) for statement in every_statement)
    assert all("content" not in statement.lower() for statement in book_small + book_large)
    # 전제: 본문을 읽는 문장에는 content가 보인다. 검사가 컬럼 이름을 놓치지 않는지 본다.
    assert all("content" in statement.lower() for statement in chapter_small)
    assert commits == []
