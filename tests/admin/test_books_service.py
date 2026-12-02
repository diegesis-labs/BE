"""관리자용 조회 service(app/admin/books_service.py)의 테스트(E4 S4.5, TC-4.5.1, TC-4.5.12).

가짜 BookInspector(tests/support/books.py)를 끼운다. 데이터베이스를 쓰지 않는다.

- service는 저장소가 돌려준 값을 그대로 돌려준다. 그래서 돌려받은 값이 가짜가 돌려준 바로 그
  객체인지(`is`)와, 따로 만든 기대값과 통째로 같은지(`==`)를 함께 본다. 값의 일부를 바꾸거나 비워서
  돌려주면 둘 다 실패한다.
- 저장소가 None을 돌려주면 NOT_FOUND(404)를 올린다. None을 그대로 돌려주면 pytest.raises가, 다른
  예외로 끝나면 그 예외가 실패를 낸다.
- service는 책 ID의 형식과 번호의 범위를 보지 않고 받은 값을 그대로 저장소에 넘긴다(ADR-054). 넘긴
  값은 가짜의 calls로 본다. 버전 번호와 챕터 번호는 서로 다른 값으로 불러, 둘을 바꿔 넘기면
  calls와 돌려받은 값이 달라지게 한다.
"""

import ast
import logging
from collections.abc import Awaitable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.admin.books_service import BookInspectionService
from app.core.errors import NOT_FOUND, AppError
from app.core.ports import (
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedChapterOutline,
    InspectedEmbeddingModel,
    InspectedScene,
    InspectedVersion,
    InspectedVersionEntry,
    MentionedTrack,
)
from tests.support.books import FakeBookInspector

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = REPO_ROOT / "app" / "admin" / "books_service.py"
SERVICE_PACKAGE = "app.admin"

NOT_FOUND_ERROR = (404, "NOT_FOUND", NOT_FOUND.message)

FIRST_SENTENCE = "기차가 역을 빠져나가자 창밖으로 낮은 지붕들이 천천히 흘러갔다."
CAPTION = "A slow, wistful piano piece with a gentle sense of motion"


def at(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, 14, 7, tzinfo=UTC)


def sample_book() -> InspectedBook:
    return InspectedBook(
        id="sample-novel",
        title="견본 소설",
        author="견본 작가",
        language="ko",
        created_at=at(30),
        updated_at=at(30, 5),
        versions=(
            InspectedVersionEntry(version_no=2, is_current=True, created_at=at(30, 5)),
            InspectedVersionEntry(version_no=1, is_current=False, created_at=at(30)),
        ),
    )


def another_book() -> InspectedBook:
    return InspectedBook(
        id="another-book",
        title="다른 책",
        author=None,
        language="ko",
        created_at=at(29),
        updated_at=at(29),
        versions=(InspectedVersionEntry(version_no=1, is_current=True, created_at=at(29)),),
    )


def sample_version(version_no: int) -> InspectedVersion:
    """sample-novel의 버전 요약. 버전마다 챕터와 수가 달라서, 다른 버전을 돌려주면 ==가 실패한다."""
    chapter_count = version_no + 1
    return InspectedVersion(
        book_id="sample-novel",
        version_no=version_no,
        is_current=version_no == 2,
        created_at=at(30, version_no),
        chapter_count=chapter_count,
        sentence_count=10 * chapter_count,
        scene_count=version_no,
        chapters=tuple(
            InspectedChapterOutline(
                chapter_no=no,
                title=f"버전 {version_no}의 제{no}장",
                first_sentence_idx=10 * (no - 1),
                last_sentence_idx=10 * no - 1,
                scene_count=no % 2,
            )
            for no in range(1, chapter_count + 1)
        ),
        embedding_models=(
            InspectedEmbeddingModel(name="muq-mulan", dim=512, scene_count=version_no),
        ),
    )


def another_version() -> InspectedVersion:
    return InspectedVersion(
        book_id="another-book",
        version_no=1,
        is_current=True,
        created_at=at(29),
        chapter_count=1,
        sentence_count=2,
        scene_count=1,
        chapters=(
            InspectedChapterOutline(
                chapter_no=1,
                title="제1장",
                first_sentence_idx=0,
                last_sentence_idx=1,
                scene_count=1,
            ),
        ),
        embedding_models=(),
    )


def sample_chapter(version_no: int, chapter_no: int) -> InspectedChapter:
    """sample-novel의 버전 version_no의 챕터 chapter_no. 번호마다 제목과 범위가 다르다."""
    first = 100 * version_no + 10 * (chapter_no - 1)
    return InspectedChapter(
        book_id="sample-novel",
        version_no=version_no,
        chapter_no=chapter_no,
        title=f"버전 {version_no}의 제{chapter_no}장",
        first_sentence_idx=first,
        last_sentence_idx=first + 2,
        paragraphs=[
            {
                "paragraph_idx": 0,
                "sentences": [
                    {"idx": first, "text": FIRST_SENTENCE},
                    {"idx": first + 1, "text": f"버전 {version_no}의 제{chapter_no}장."},
                ],
            },
            {"paragraph_idx": 1, "sentences": [{"idx": first + 2, "text": "새 문단의 문장."}]},
        ],
        scenes=(
            InspectedScene(
                external_id="s1",
                start_sentence_idx=first,
                end_sentence_idx=first + 1,
                caption=CAPTION,
                valence=0.25,
                arousal=-0.5,
                tags=("calm", "nostalgic"),
                gems=("nostalgia",),
                mentioned_tracks=(),
                embedding_models=("muq-mulan", "test-random"),
            ),
            InspectedScene(
                external_id="s2",
                start_sentence_idx=first + 1,
                end_sentence_idx=first + 20,
                caption="An old, warm radio ballad playing softly in the background",
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                mentioned_tracks=(
                    MentionedTrack(
                        title="Norwegian Wood (This Bird Has Flown)", artist="The Beatles"
                    ),
                    MentionedTrack(title="Michelle", artist=None),
                ),
                embedding_models=("muq-mulan",),
            ),
        ),
    )


def full_inspector() -> FakeBookInspector:
    """sample-novel의 버전 1과 2, another-book의 버전 1을 가진 가짜.

    챕터는 sample-novel의 (버전 2, 챕터 3), (버전 3, 챕터 2), (버전 2, 챕터 1), (버전 1, 챕터 1)
    이다. (2, 3)과 (3, 2)가 함께 있으므로, 두 번호를 바꿔 넘기면 다른 챕터가 나온다.
    """
    return FakeBookInspector(
        books=[sample_book(), another_book()],
        versions=[sample_version(2), another_version(), sample_version(1)],
        chapters=[
            sample_chapter(2, 3),
            sample_chapter(3, 2),
            sample_chapter(2, 1),
            sample_chapter(1, 1),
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


# --- list_books -------------------------------------------------------------------------


async def test_list_books_returns_empty_list_when_inspector_has_no_books() -> None:
    inspector = FakeBookInspector()

    books = await BookInspectionService(inspector).list_books()

    assert books == []
    assert inspector.calls == [("inspect_books",)]


async def test_list_books_returns_entries_of_the_inspector_in_its_order() -> None:
    # 저장소의 순서가 id의 순서와도 created_at의 순서와도 다르다. service가 정렬하거나 거르면
    # 실패한다.
    inspector = FakeBookInspector(books=[sample_book(), another_book()])

    books = await BookInspectionService(inspector).list_books()

    assert books == [
        InspectedBookEntry(
            id="sample-novel",
            title="견본 소설",
            author="견본 작가",
            language="ko",
            current_version_no=2,
            version_count=2,
            created_at=at(30),
            updated_at=at(30, 5),
        ),
        InspectedBookEntry(
            id="another-book",
            title="다른 책",
            author=None,
            language="ko",
            current_version_no=1,
            version_count=1,
            created_at=at(29),
            updated_at=at(29),
        ),
    ]
    assert inspector.calls == [("inspect_books",)]


async def test_list_books_returns_the_list_the_inspector_returned() -> None:
    entries = [
        InspectedBookEntry(
            id="b",
            title="t",
            author=None,
            language="ko",
            current_version_no=1,
            version_count=1,
            created_at=at(1),
            updated_at=at(1),
        ),
    ]

    class ListReturningInspector(FakeBookInspector):
        async def inspect_books(self) -> list[InspectedBookEntry]:
            await super().inspect_books()
            return entries

    books = await BookInspectionService(ListReturningInspector()).list_books()

    assert books is entries


# --- TC-4.5.1 get_book ------------------------------------------------------------------


async def test_get_book_returns_the_book_the_inspector_returned() -> None:
    inspector = full_inspector()

    book = await BookInspectionService(inspector).get_book("sample-novel")

    assert book is inspector.books[0]
    assert book == sample_book()
    assert inspector.calls == [("inspect_book", "sample-novel")]


async def test_get_book_returns_a_book_without_author_as_it_is() -> None:
    inspector = full_inspector()

    book = await BookInspectionService(inspector).get_book("another-book")

    assert book is inspector.books[1]
    assert book == another_book()
    assert book.author is None
    assert inspector.calls == [("inspect_book", "another-book")]


# 형식에 맞지 않는 책 ID도 저장소에 그대로 넘기고, 저장소가 없다고 하면 404다(ADR-054).
@pytest.mark.parametrize("book_id", ["no-such-book", "Sample Novel", "\x00", ""])
async def test_get_book_raises_not_found_when_inspector_has_no_such_book(book_id: str) -> None:
    inspector = full_inspector()

    await assert_not_found(BookInspectionService(inspector).get_book(book_id))

    assert inspector.calls == [("inspect_book", book_id)]


# --- TC-4.5.1 get_version ---------------------------------------------------------------


async def test_get_version_returns_the_version_the_inspector_returned() -> None:
    inspector = full_inspector()

    version = await BookInspectionService(inspector).get_version("sample-novel", 2)

    assert version is inspector.versions[0]
    assert version == sample_version(2)
    assert inspector.calls == [("inspect_version", "sample-novel", 2)]


async def test_get_version_reads_the_given_old_version_not_the_latest() -> None:
    # 버전 1은 최신이 아니다. 버전 번호를 넘기지 않고 최신을 읽으면 버전 2가 나와 실패한다.
    inspector = full_inspector()

    version = await BookInspectionService(inspector).get_version("sample-novel", 1)

    assert version is inspector.versions[2]
    assert version == sample_version(1)
    assert version.is_current is False
    assert inspector.calls == [("inspect_version", "sample-novel", 1)]


async def test_get_version_passes_book_id_and_version_no_to_the_inspector() -> None:
    inspector = full_inspector()
    service = BookInspectionService(inspector)

    first = await service.get_version("sample-novel", 1)
    another = await service.get_version("another-book", 1)
    second = await service.get_version("sample-novel", 2)

    assert [(v.book_id, v.version_no) for v in (first, another, second)] == [
        ("sample-novel", 1),
        ("another-book", 1),
        ("sample-novel", 2),
    ]
    assert inspector.calls == [
        ("inspect_version", "sample-novel", 1),
        ("inspect_version", "another-book", 1),
        ("inspect_version", "sample-novel", 2),
    ]


# 범위 밖의 번호와 형식에 맞지 않는 책 ID도 저장소에 그대로 넘기고, 저장소가 없다고 하면
# 404다(ADR-054).
@pytest.mark.parametrize(
    ("book_id", "version_no"),
    [
        ("sample-novel", 3),
        ("sample-novel", 0),
        ("sample-novel", -1),
        ("sample-novel", 2147483648),
        ("another-book", 2),
        ("no-such-book", 1),
        ("\x00", 1),
    ],
)
async def test_get_version_raises_not_found_when_inspector_has_no_such_version(
    book_id: str, version_no: int
) -> None:
    inspector = full_inspector()

    await assert_not_found(BookInspectionService(inspector).get_version(book_id, version_no))

    assert inspector.calls == [("inspect_version", book_id, version_no)]


# --- TC-4.5.1 get_chapter ---------------------------------------------------------------


async def test_get_chapter_returns_the_chapter_the_inspector_returned() -> None:
    # (버전 3, 챕터 2)도 가짜에 있다. 두 번호를 바꿔 넘기면 그 챕터가 나와 실패한다.
    inspector = full_inspector()

    chapter = await BookInspectionService(inspector).get_chapter("sample-novel", 2, 3)

    assert chapter is inspector.chapters[0]
    assert chapter == sample_chapter(2, 3)
    assert inspector.calls == [("inspect_chapter", "sample-novel", 2, 3)]


async def test_get_chapter_passes_book_id_version_no_and_chapter_no_in_order() -> None:
    inspector = full_inspector()
    service = BookInspectionService(inspector)

    swapped = await service.get_chapter("sample-novel", 3, 2)
    old = await service.get_chapter("sample-novel", 1, 1)
    latest = await service.get_chapter("sample-novel", 2, 1)

    assert swapped is inspector.chapters[1]
    assert old is inspector.chapters[3]
    assert latest is inspector.chapters[2]
    assert [(c.version_no, c.chapter_no) for c in (swapped, old, latest)] == [
        (3, 2),
        (1, 1),
        (2, 1),
    ]
    assert inspector.calls == [
        ("inspect_chapter", "sample-novel", 3, 2),
        ("inspect_chapter", "sample-novel", 1, 1),
        ("inspect_chapter", "sample-novel", 2, 1),
    ]


async def test_get_chapter_returns_scenes_labels_and_tracks_as_they_are() -> None:
    # 없는 라벨과 아티스트는 None 그대로다. service가 빈 목록이나 빈 문자열로 바꾸면 실패한다.
    inspector = full_inspector()

    chapter = await BookInspectionService(inspector).get_chapter("sample-novel", 2, 1)

    assert chapter == sample_chapter(2, 1)
    s1, s2 = chapter.scenes
    assert (s1.valence, s1.arousal, s1.tags, s1.gems) == (
        0.25,
        -0.5,
        ("calm", "nostalgic"),
        ("nostalgia",),
    )
    assert (s2.valence, s2.arousal, s2.tags, s2.gems) == (None, None, None, None)
    assert s2.mentioned_tracks[1] == MentionedTrack(title="Michelle", artist=None)


# 범위 밖의 번호와 형식에 맞지 않는 책 ID도 저장소에 그대로 넘기고, 저장소가 없다고 하면
# 404다(ADR-054). 버전 1의 챕터 3은 버전 2에만 있다.
@pytest.mark.parametrize(
    ("book_id", "version_no", "chapter_no"),
    [
        ("sample-novel", 1, 3),
        ("sample-novel", 2, 2),
        ("sample-novel", 2, 4),
        ("sample-novel", 2, 0),
        ("sample-novel", 2, -1),
        ("sample-novel", 2, 2147483648),
        ("sample-novel", 2147483648, 1),
        ("sample-novel", 0, 1),
        ("another-book", 2, 3),
        ("no-such-book", 2, 3),
        ("\x00", 2, 3),
    ],
)
async def test_get_chapter_raises_not_found_when_inspector_has_no_such_chapter(
    book_id: str, version_no: int, chapter_no: int
) -> None:
    inspector = full_inspector()

    await assert_not_found(
        BookInspectionService(inspector).get_chapter(book_id, version_no, chapter_no)
    )

    assert inspector.calls == [("inspect_chapter", book_id, version_no, chapter_no)]


async def test_service_does_not_log_the_text_or_captions(caplog: pytest.LogCaptureFixture) -> None:
    # 책의 본문과 캡션을 로그에 남기지 않는다(E4 "못 박을 것").
    inspector = full_inspector()
    service = BookInspectionService(inspector)
    caplog.set_level(logging.DEBUG)

    await service.list_books()
    await service.get_book("sample-novel")
    await service.get_version("sample-novel", 2)
    await service.get_chapter("sample-novel", 2, 1)
    await assert_not_found(service.get_chapter("sample-novel", 2, 9))

    assert FIRST_SENTENCE not in caplog.text
    assert CAPTION not in caplog.text


# --- TC-4.5.12 의존 방향 (ADR-056) ------------------------------------------------------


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
    """service가 가져오면 안 되는 것. app/에서는 app/core/만 가져올 수 있다(ADR-056).

    그래서 app.books(저장소의 구현체), app.adapters, 같은 폴더의 묶음 적재 파일도 걸린다.
    """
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
        (
            "from ..books.repository import BooksRepository",
            {"app.books.repository.BooksRepository"},
        ),
        ("from ..books import repository", {"app.books.repository"}),
        ("import app.books.repository", {"app.books.repository"}),
        ("import app.books", {"app.books"}),
        ("from ..adapters import storage", {"app.adapters.storage"}),
        ("import app.adapters.pgvector", {"app.adapters.pgvector"}),
        ("from .service import BundleService", {"app.admin.service.BundleService"}),
        ("from . import validation", {"app.admin.validation"}),
        ("from sqlalchemy import select", {"sqlalchemy.select"}),
        (
            "from sqlalchemy.ext.asyncio import AsyncSession",
            {"sqlalchemy.ext.asyncio.AsyncSession"},
        ),
        ("import sqlalchemy as sa", {"sqlalchemy"}),
        ("from fastapi import Depends", {"fastapi.Depends"}),
        ("def f():\n    import sqlalchemy\n    return sqlalchemy", {"sqlalchemy"}),
        ("__import__('app.books.repository')", {"__import__"}),
        ("import app", {"app"}),
        ("from app.corex import thing", {"app.corex.thing"}),
        ("from app.core.ports import BookInspector", set()),
        ("from ..core.errors import NOT_FOUND", set()),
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
    assert "app.core.ports.BookInspector" in imported_names(source)
