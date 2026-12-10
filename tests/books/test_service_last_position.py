"""독자용 service(app/books/service.py)의 읽은 위치(E6 S6.2, TC-6.2.4, TC-6.2.5).

docs/backlog/epic-6/testcase.md의 TC-6.2.4(저장)와 TC-6.2.5(책 정보의 last_position)를 확인한다.
계약은 docs/API.md 4.5절과 4.7절(PUT …/last-position)이고, 검증의 순서는 ADR-072, 책과 챕터를 찾는
조회는 ADR-070이 정한다.

- 가짜 BookReader(tests/support/books.py)와 가짜 ReadingProgressStore(tests/support/
  reading_progress.py)를 끼운다. 데이터베이스와 앱을 쓰지 않는다.
- 책은 testcase.md의 book_a의 최신 버전(버전 2) 하나다. 1장이 문장 0~99, 2장이 문장 100~149다.
  그래서 1장의 100과 2장의 99는 책 전체의 범위(0~149) 안이지만 그 챕터의 범위 밖이다.
- 사용자는 reader와 other 둘이다.
- "저장소의 쓰기가 불리지 않았다"는 가짜 저장소의 calls == []로, "저장된 값이 그대로다"는 가짜의
  positions가 처음과 같은 것으로 본다. 두 가짜가 받은 호출은 목록 통째로 견준다.
"""

from typing import get_type_hints
from uuid import UUID

import pytest

from app.books.service import BookReadService, BookWithPosition
from app.core.errors import AppError, FieldProblem, range_validation_error
from app.core.ports import BookOutline, BookReader, ReadingPosition, ReadingProgressStore
from tests.books.test_router import outline_of
from tests.books.test_service import assert_not_found
from tests.support.books import FakeBookReader
from tests.support.reading_progress import (
    BOOK_A,
    BOOK_B,
    FakeReadingProgressStore,
    book_with_chapters,
)

READER = UUID("6f1c2a4e-3b5d-4c7e-9a8b-0d1e2f3a4b5c")
OTHER = UUID("a9b8c7d6-e5f4-4a3b-8c2d-1e0f9a8b7c6d")

# book_a의 최신 버전. 1장이 문장 0~99, 2장이 문장 100~149다.
BOOK_A_VERSION_NO = 2
BOOK_A_RANGES = [(0, 99), (100, 149)]
MISSING_BOOK = "no-such-book"

# 최신 버전에 없는 챕터 번호. 32비트 정수와 64비트 정수를 넘는 값을 함께 둔다.
MISSING_CHAPTER_NOS = [3, 0, -1, 2147483648, 9223372036854775808]


def book_a() -> BookOutline:
    """저장소가 get_book으로 읽은 book_a의 최신 버전."""
    return outline_of(book_with_chapters(BOOK_A, BOOK_A_RANGES), BOOK_A_VERSION_NO)


def service_with(reader: FakeBookReader, progress: FakeReadingProgressStore) -> BookReadService:
    return BookReadService(reader, progress)


def assert_out_of_range(error: AppError) -> None:
    """범위 위반의 400 VALIDATION_ERROR이고, detail이 first_sentence_idx의 항목 하나인지 본다.

    공통 함수 range_validation_error가 같은 이유로 만든 오류와 상태, code, message, detail이 모두
    같아야 한다. 그래서 다른 모양의 detail이나 다른 message를 직접 만들면 실패한다.
    """
    assert (error.status_code, error.code) == (400, "VALIDATION_ERROR")
    assert isinstance(error.detail, list)
    [item] = error.detail
    assert isinstance(item, dict)
    assert set(item) == {"field", "reason"}
    assert item["field"] == "first_sentence_idx"
    assert isinstance(item["reason"], str) and item["reason"].strip()
    expected = range_validation_error(FieldProblem("first_sentence_idx", item["reason"]))
    assert (error.status_code, error.code, error.message, error.detail) == (
        expected.status_code,
        expected.code,
        expected.message,
        expected.detail,
    )


# --- TC-6.2.4 저장 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("chapter_no", "first_sentence_idx"),
    [(1, 0), (1, -1), (1, 150), (0, 0), (3, 9223372036854775808)],
)
async def test_saving_to_a_missing_book_is_not_found_whatever_the_position(
    chapter_no: int, first_sentence_idx: int
) -> None:
    # 책이 없으면 문장 인덱스가 무엇이든 404다. 범위를 먼저 보면 400이 나와 실패한다(ADR-072).
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore()

    await assert_not_found(
        service_with(reader, progress).save_last_position(
            MISSING_BOOK, READER, ReadingPosition(chapter_no, first_sentence_idx)
        )
    )

    assert progress.calls == []
    assert reader.calls == [("get_book", MISSING_BOOK)]


@pytest.mark.parametrize("chapter_no", MISSING_CHAPTER_NOS)
async def test_saving_to_a_chapter_missing_from_the_latest_version_is_not_found(
    chapter_no: int,
) -> None:
    # 0, 음수, 아주 큰 수도 400이나 500이 아니라 404다. 챕터 목록에 그 번호가 있는가만 본다.
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore()

    await assert_not_found(
        service_with(reader, progress).save_last_position(
            BOOK_A, READER, ReadingPosition(chapter_no, 0)
        )
    )

    assert progress.calls == []
    assert reader.calls == [("get_book", BOOK_A)]


@pytest.mark.parametrize(
    ("chapter_no", "first_sentence_idx"),
    [(3, 1000), (0, -1), (-1, 150), (2147483648, 2147483648)],
)
async def test_missing_chapter_is_not_found_even_when_the_index_is_also_out_of_range(
    chapter_no: int, first_sentence_idx: int
) -> None:
    # 챕터를 찾는 것이 범위를 보는 것보다 먼저다(ADR-072).
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore()

    await assert_not_found(
        service_with(reader, progress).save_last_position(
            BOOK_A, READER, ReadingPosition(chapter_no, first_sentence_idx)
        )
    )

    assert progress.calls == []
    assert reader.calls == [("get_book", BOOK_A)]


@pytest.mark.parametrize(
    ("chapter_no", "first_sentence_idx"),
    # 1장의 100과 2장의 99는 책 전체의 범위 안이다. 책 전체로 가리면 받아 버려 실패한다.
    [(1, 100), (1, -1), (2, 99), (2, 150)],
)
async def test_index_outside_the_chapter_is_a_validation_error_and_nothing_is_saved(
    chapter_no: int, first_sentence_idx: int
) -> None:
    stored = {(READER, BOOK_A): ReadingPosition(1, 50)}
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore(stored)

    with pytest.raises(AppError) as exc_info:
        await service_with(reader, progress).save_last_position(
            BOOK_A, READER, ReadingPosition(chapter_no, first_sentence_idx)
        )

    assert_out_of_range(exc_info.value)
    # 검증하기 전에 저장하고 나서 오류를 올리면 calls에 save_position이 남는다.
    assert progress.calls == []
    assert progress.positions == stored
    assert reader.calls == [("get_book", BOOK_A)]


@pytest.mark.parametrize(
    ("chapter_no", "first_sentence_idx"),
    # 각 챕터의 첫 문장과 마지막 문장. 두 경계의 값은 받는다.
    [(1, 0), (1, 99), (2, 100), (2, 149)],
)
async def test_index_on_the_chapter_boundaries_is_saved_as_given(
    chapter_no: int, first_sentence_idx: int
) -> None:
    # other의 값과 다른 책의 값이 있다. 저장은 받은 사용자와 책에만 간다.
    other_values = {
        (OTHER, BOOK_A): ReadingPosition(1, 7),
        (READER, BOOK_B): ReadingPosition(1, 3),
    }
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore(other_values)
    position = ReadingPosition(chapter_no, first_sentence_idx)

    result = await service_with(reader, progress).save_last_position(BOOK_A, READER, position)

    assert result is None
    # 사용자, 책 ID, 챕터 번호, 문장 인덱스를 모두 견준다. 둘을 뒤바꿔 넘기면 실패한다.
    assert progress.calls == [
        ("save_position", READER, BOOK_A, ReadingPosition(chapter_no, first_sentence_idx))
    ]
    assert progress.positions == {
        **other_values,
        (READER, BOOK_A): ReadingPosition(chapter_no, first_sentence_idx),
    }
    # 책과 챕터는 책 정보 하나로 찾는다. 챕터 본문을 읽지 않는다(ADR-070).
    assert reader.calls == [("get_book", BOOK_A)]


# --- TC-6.2.5 책 정보의 last_position -----------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        (None, None),
        (ReadingPosition(1, 50), ReadingPosition(1, 50)),
        (ReadingPosition(2, 100), ReadingPosition(2, 100)),
        # 최신 버전에 3장이 없다.
        (ReadingPosition(3, 0), None),
        # 1장의 범위 밖이다. 책 전체의 범위 안이어도 가린다.
        (ReadingPosition(1, 150), None),
        (ReadingPosition(2, 99), None),
        # 경계
        (ReadingPosition(1, 0), ReadingPosition(1, 0)),
        (ReadingPosition(1, 99), ReadingPosition(1, 99)),
        (ReadingPosition(2, 149), ReadingPosition(2, 149)),
        (ReadingPosition(1, 100), None),
        (ReadingPosition(2, 150), None),
        (ReadingPosition(0, 0), None),
    ],
    ids=lambda value: "none" if value is None else f"{value.chapter_no}-{value.first_sentence_idx}",
)
async def test_last_position_is_the_stored_value_masked_by_the_latest_version(
    stored: ReadingPosition | None, expected: ReadingPosition | None
) -> None:
    outline = book_a()
    initial = {} if stored is None else {(READER, BOOK_A): stored}
    reader = FakeBookReader(books=[outline])
    progress = FakeReadingProgressStore(initial)

    result = await service_with(reader, progress).get_book(BOOK_A, READER)

    assert result == BookWithPosition(book=book_a(), last_position=expected)
    # 책 정보는 저장소가 돌려준 값을 바꾸지 않고 그대로 담는다.
    assert result.book is outline
    # 가린 뒤에도 저장된 값은 그대로다. 지우거나 고치지 않는다.
    assert progress.calls == [("get_position", READER, BOOK_A)]
    assert progress.positions == initial
    assert reader.calls == [("get_book", BOOK_A)]


async def test_last_position_of_another_user_is_not_returned() -> None:
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore({(OTHER, BOOK_A): ReadingPosition(1, 7)})

    result = await service_with(reader, progress).get_book(BOOK_A, READER)

    assert result.last_position is None
    assert progress.calls == [("get_position", READER, BOOK_A)]


async def test_each_user_gets_their_own_last_position_of_the_book() -> None:
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore(
        {
            (READER, BOOK_A): ReadingPosition(1, 50),
            (OTHER, BOOK_A): ReadingPosition(2, 120),
            (READER, BOOK_B): ReadingPosition(1, 3),
        }
    )
    service = service_with(reader, progress)

    mine = await service.get_book(BOOK_A, READER)
    theirs = await service.get_book(BOOK_A, OTHER)

    assert (mine.last_position, theirs.last_position) == (
        ReadingPosition(1, 50),
        ReadingPosition(2, 120),
    )
    assert progress.calls == [
        ("get_position", READER, BOOK_A),
        ("get_position", OTHER, BOOK_A),
    ]


async def test_masked_position_comes_back_when_a_later_version_widens_the_range() -> None:
    # 응답할 때마다 가린다. 저장된 값을 지우지 않았으므로, 범위가 다시 넓어지면 같은 값이 나온다.
    progress = FakeReadingProgressStore({(READER, BOOK_A): ReadingPosition(1, 150)})
    narrow = FakeBookReader(books=[book_a()])
    wide = FakeBookReader(
        books=[outline_of(book_with_chapters(BOOK_A, [(0, 199)]), BOOK_A_VERSION_NO + 1)]
    )

    masked = await service_with(narrow, progress).get_book(BOOK_A, READER)
    shown = await service_with(wide, progress).get_book(BOOK_A, READER)

    assert masked.last_position is None
    assert shown.last_position == ReadingPosition(1, 150)
    assert progress.positions == {(READER, BOOK_A): ReadingPosition(1, 150)}
    assert [call[0] for call in progress.calls] == ["get_position", "get_position"]


async def test_missing_book_is_not_found_without_reading_the_position() -> None:
    reader = FakeBookReader(books=[book_a()])
    progress = FakeReadingProgressStore({(READER, MISSING_BOOK): ReadingPosition(1, 0)})

    await assert_not_found(service_with(reader, progress).get_book(MISSING_BOOK, READER))

    assert progress.calls == []
    assert reader.calls == [("get_book", MISSING_BOOK)]


# --- 받는 포트 ----------------------------------------------------------------------------


def test_service_takes_exactly_the_book_reader_and_the_reading_progress_store() -> None:
    # 장면이나 다른 저장소를 받지 않는다. 받는 포트는 이 둘뿐이다(ADR-056, ADR-070).
    assert get_type_hints(BookReadService.__init__) == {
        "reader": BookReader,
        "progress": ReadingProgressStore,
        "return": type(None),
    }
