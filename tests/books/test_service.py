"""독자용 조회 service(app/books/service.py)의 테스트(E4 S4.3, TC-4.3.1, TC-4.3.9).

가짜 BookReader(tests/support/books.py)를 끼운다. 데이터베이스를 쓰지 않는다.

- service는 저장소가 돌려준 값을 그대로 돌려준다. 그래서 돌려받은 값이 가짜가 돌려준 바로 그
  객체인지(`is`)와, 따로 만든 기대값과 통째로 같은지(`==`)를 함께 본다. 값의 일부를 바꾸거나 비워서
  돌려주면 둘 다 실패한다.
- 저장소가 None을 돌려주면 NOT_FOUND(404)를 올린다. 다른 예외로 끝나면 pytest.raises가 그 예외를
  그대로 올려 실패한다.
- service는 book_id의 형식과 chapter_no의 범위를 보지 않고 받은 값을 그대로 저장소에 넘긴다
  (ADR-054). 넘긴 값은 가짜의 calls로 본다.
"""

import ast
import logging
from collections.abc import Awaitable
from pathlib import Path
from uuid import UUID

import pytest

from app.books.service import BookReadService
from app.core.errors import NOT_FOUND, AppError
from app.core.ports import BookListEntry, BookOutline, ChapterBody, ChapterOutline
from tests.support.books import FakeBookReader
from tests.support.reading_progress import FakeReadingProgressStore

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = REPO_ROOT / "app" / "books" / "service.py"
SERVICE_PACKAGE = "app.books"

NOT_FOUND_ERROR = (404, "NOT_FOUND", NOT_FOUND.message)

# 책 정보를 읽는 사용자. 읽은 위치를 저장한 적이 없다.
USER_ID = UUID("0b5e1d2c-7a4f-4e3b-9c6d-8f1a2b3c4d5e")

FIRST_SENTENCE = "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다."


def sample_outline() -> BookOutline:
    return BookOutline(
        id="sample-novel",
        title="견본 소설",
        author="견본 작가",
        language="ko",
        version_no=2,
        chapters=(
            ChapterOutline(chapter_no=1, title="제1장", first_sentence_idx=0, last_sentence_idx=5),
            ChapterOutline(chapter_no=2, title="제2장", first_sentence_idx=6, last_sentence_idx=9),
            ChapterOutline(
                chapter_no=3, title="제3장", first_sentence_idx=10, last_sentence_idx=11
            ),
        ),
    )


def another_outline() -> BookOutline:
    return BookOutline(
        id="another-book",
        title="다른 책",
        author=None,
        language="ko",
        version_no=1,
        chapters=(
            ChapterOutline(chapter_no=1, title="첫 장", first_sentence_idx=0, last_sentence_idx=2),
        ),
    )


def sample_chapter(chapter_no: int) -> ChapterBody:
    return ChapterBody(
        book_id="sample-novel",
        version_no=2,
        chapter_no=chapter_no,
        title=f"제{chapter_no}장",
        paragraphs=[
            {
                "paragraph_idx": 0,
                "sentences": [
                    {"idx": 0, "text": FIRST_SENTENCE},
                    {"idx": 1, "text": f"제{chapter_no}장의 두 번째 문장."},
                ],
            },
            {"paragraph_idx": 1, "sentences": [{"idx": 2, "text": "새 문단의 문장."}]},
        ],
    )


async def assert_not_found(call: Awaitable[object]) -> None:
    """await할 호출이 NOT_FOUND(404)로 끝나는지 확인한다.

    None을 돌려주고 끝나면 pytest.raises가, AppError가 아닌 예외(ValueError 등)로 끝나면 그 예외가
    실패를 낸다. 다른 상태의 AppError(500 등)는 아래의 비교가 실패를 낸다.
    """
    with pytest.raises(AppError) as exc_info:
        await call
    error = exc_info.value
    assert (error.status_code, error.code, error.message) == NOT_FOUND_ERROR
    assert error.detail is None


# --- TC-4.3.1 list_books ----------------------------------------------------------------


async def test_list_books_returns_empty_list_when_reader_has_no_books() -> None:
    reader = FakeBookReader()

    books = await BookReadService(reader, FakeReadingProgressStore()).list_books()

    assert books == []
    assert reader.calls == [("list_books",)]


async def test_list_books_returns_entries_of_the_reader_in_its_order() -> None:
    # 저장소의 순서가 id의 순서와 다르다. service가 정렬하거나 거르면 실패한다.
    reader = FakeBookReader(books=[sample_outline(), another_outline()])

    books = await BookReadService(reader, FakeReadingProgressStore()).list_books()

    assert books == [
        BookListEntry(
            id="sample-novel",
            title="견본 소설",
            author="견본 작가",
            language="ko",
            chapter_count=3,
        ),
        BookListEntry(
            id="another-book", title="다른 책", author=None, language="ko", chapter_count=1
        ),
    ]
    assert reader.calls == [("list_books",)]


async def test_list_books_returns_the_list_the_reader_returned() -> None:
    entries = [
        BookListEntry(id="b", title="t", author=None, language="ko", chapter_count=1),
    ]

    class ListReturningReader(FakeBookReader):
        async def list_books(self) -> list[BookListEntry]:
            await super().list_books()
            return entries

    books = await BookReadService(ListReturningReader(), FakeReadingProgressStore()).list_books()

    assert books is entries


# --- TC-4.3.1 get_book ------------------------------------------------------------------


async def test_get_book_returns_the_outline_the_reader_returned() -> None:
    outline = sample_outline()
    reader = FakeBookReader(books=[another_outline(), outline])

    book = (
        await BookReadService(reader, FakeReadingProgressStore()).get_book("sample-novel", USER_ID)
    ).book

    assert book is outline
    assert book == sample_outline()
    assert reader.calls == [("get_book", "sample-novel")]


async def test_get_book_returns_a_book_without_author_as_it_is() -> None:
    outline = another_outline()
    reader = FakeBookReader(books=[sample_outline(), outline])

    book = (
        await BookReadService(reader, FakeReadingProgressStore()).get_book("another-book", USER_ID)
    ).book

    assert book is outline
    assert book == another_outline()
    assert book.author is None


# 형식에 맞지 않는 책 ID도 저장소에 그대로 넘기고, 저장소가 없다고 하면 404다(ADR-054).
@pytest.mark.parametrize("book_id", ["no-such-book", "Sample Novel", "\x00", ""])
async def test_get_book_raises_not_found_when_reader_has_no_such_book(book_id: str) -> None:
    reader = FakeBookReader(books=[sample_outline()])

    await assert_not_found(
        BookReadService(reader, FakeReadingProgressStore()).get_book(book_id, USER_ID)
    )

    assert reader.calls == [("get_book", book_id)]


# --- TC-4.3.1 get_chapter ---------------------------------------------------------------


async def test_get_chapter_returns_the_chapter_the_reader_returned() -> None:
    # 같은 책의 다른 챕터도 가짜에 있다. chapter_no를 다르게 넘기면 다른 챕터가 나오거나 404다.
    chapter = sample_chapter(2)
    reader = FakeBookReader(
        books=[sample_outline()], chapters=[sample_chapter(1), chapter, sample_chapter(3)]
    )

    body = await BookReadService(reader, FakeReadingProgressStore()).get_chapter("sample-novel", 2)

    assert body is chapter
    assert body == sample_chapter(2)
    assert reader.calls == [("get_chapter", "sample-novel", 2)]


async def test_get_chapter_passes_book_id_and_chapter_no_to_the_reader() -> None:
    reader = FakeBookReader(chapters=[sample_chapter(1), sample_chapter(3)])
    service = BookReadService(reader, FakeReadingProgressStore())

    third = await service.get_chapter("sample-novel", 3)
    first = await service.get_chapter("sample-novel", 1)

    assert (first.chapter_no, third.chapter_no) == (1, 3)
    assert reader.calls == [
        ("get_chapter", "sample-novel", 3),
        ("get_chapter", "sample-novel", 1),
    ]


# 범위 밖의 번호도 저장소에 그대로 넘기고, 저장소가 없다고 하면 404다(ADR-054).
@pytest.mark.parametrize(
    ("book_id", "chapter_no"),
    [
        ("sample-novel", 4),
        ("sample-novel", 0),
        ("sample-novel", -1),
        ("sample-novel", 99999999999999999999),
        ("no-such-book", 1),
        ("\x00", 1),
    ],
)
async def test_get_chapter_raises_not_found_when_reader_has_no_such_chapter(
    book_id: str, chapter_no: int
) -> None:
    reader = FakeBookReader(
        books=[sample_outline()], chapters=[sample_chapter(no) for no in (1, 2, 3)]
    )

    await assert_not_found(
        BookReadService(reader, FakeReadingProgressStore()).get_chapter(book_id, chapter_no)
    )

    assert reader.calls == [("get_chapter", book_id, chapter_no)]


async def test_get_chapter_does_not_log_the_text(caplog: pytest.LogCaptureFixture) -> None:
    # 책의 본문을 로그에 남기지 않는다(E4 "못 박을 것").
    reader = FakeBookReader(chapters=[sample_chapter(1)])
    caplog.set_level(logging.DEBUG)

    await BookReadService(reader, FakeReadingProgressStore()).get_chapter("sample-novel", 1)
    await assert_not_found(
        BookReadService(reader, FakeReadingProgressStore()).get_chapter("sample-novel", 9)
    )

    assert FIRST_SENTENCE not in caplog.text


# --- TC-4.3.9 의존 방향 (ADR-056) -------------------------------------------------------


def _absolute(module: str, level: int, package: str) -> str:
    """점 level개로 시작하는 상대 이름을 package 기준의 절대 이름으로 바꾼다."""
    parts = package.split(".")
    base = parts[: len(parts) - (level - 1)]
    return ".".join([*base, *([module] if module else [])])


def imported_names(source: str, package: str = SERVICE_PACKAGE) -> set[str]:
    """소스가 가져오는 것의 전체 이름. 함수 안의 import도 센다.

    `from a.b import c`는 a.b.c로 센다(c가 모듈일 수 있기 때문이다). 상대 import는 package를
    기준으로 절대 이름으로 바꾼다. `__import__(...)`를 부르면 "__import__"로 센다.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = (
                _absolute(node.module or "", node.level, package)
                if node.level
                else node.module or ""
            )
            found.update(f"{module}.{alias.name}" for alias in node.names)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "__import__"
        ):
            found.add("__import__")
    return found


# service가 import하지 않는 것. 데이터베이스, 웹 프레임워크, 모듈을 문자열로 가져오는 importlib이다.
FORBIDDEN_TOP_LEVEL = frozenset({"sqlalchemy", "asyncpg", "fastapi", "starlette", "importlib"})


def forbidden_imports(source: str) -> set[str]:
    """service가 가져오면 안 되는 것. app/에서는 app/core/만 가져올 수 있다(ADR-056)."""
    names = imported_names(source)
    return {
        name
        for name in names
        if name == "__import__"
        or name.split(".")[0] in FORBIDDEN_TOP_LEVEL
        or ((name == "app" or name.startswith("app.")) and not name.startswith("app.core."))
    }


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "from app.books.repository import BooksRepository",
            {"app.books.repository.BooksRepository"},
        ),
        ("from .repository import BooksRepository", {"app.books.repository.BooksRepository"}),
        ("from . import repository", {"app.books.repository"}),
        ("import app.books.models", {"app.books.models"}),
        ("from ..adapters import storage", {"app.adapters.storage"}),
        ("import app.adapters.pgvector", {"app.adapters.pgvector"}),
        ("from sqlalchemy import select", {"sqlalchemy.select"}),
        (
            "from sqlalchemy.ext.asyncio import AsyncSession",
            {"sqlalchemy.ext.asyncio.AsyncSession"},
        ),
        ("from fastapi import Depends", {"fastapi.Depends"}),
        ("def f():\n    import sqlalchemy\n    return sqlalchemy", {"sqlalchemy"}),
        ("__import__('app.books.repository')", {"__import__"}),
        ("import app", {"app"}),
        ("from app.corex import thing", {"app.corex.thing"}),
        ("from app.core.ports import BookReader", set()),
        ("from app.core import errors", set()),
        ("from collections.abc import Sequence", set()),
        ("text = 'from app.books.repository import BooksRepository'", set()),
    ],
)
def test_forbidden_imports_detector(source: str, expected: set[str]) -> None:
    # 아래 검사가 import를 놓치면 service가 저장소의 구현체나 SQLAlchemy를 import해도 초록이 된다.
    assert forbidden_imports(source) == expected


def test_service_imports_only_core_from_app_and_no_storage_or_framework() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert forbidden_imports(source) == set()
    # 전제: 검사할 import가 실제로 있다. 포트를 app/core/에서 가져온다.
    assert "app.core.ports.BookReader" in imported_names(source)
