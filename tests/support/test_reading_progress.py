"""읽은 위치의 도우미(tests/support/reading_progress.py)가 지키는 약속.

가짜가 틀리면 그 가짜를 끼운 service와 경로의 테스트가 함께 틀려도 초록이 된다. 예를 들어 가짜가
사용자를 가리지 않고 책 ID로만 값을 쥐면, 다른 사용자의 읽은 위치를 내는 service도 초록이 된다.
그래서 가짜가 사용자와 책의 쌍마다 값을 따로 쥐는지, 불린 내용을 빠짐없이 남기는지를 여기서 본다.

책을 만드는 도우미(book_with_chapters)도 여기서 본다. 챕터의 범위가 틀리면 그 책을 저장한 저장소,
service, 경로의 테스트가 틀린 범위를 전제로 초록이 된다. 데이터베이스 없이 본다.
"""

import re
from typing import Any, cast
from uuid import UUID

import pytest

from app.core.ports import ChapterToStore, ReadingPosition
from tests.support.reading_progress import (
    BOOK_A,
    BOOK_B,
    FakeReadingProgressStore,
    book_with_chapters,
)

READER = UUID("00000000-0000-4000-8000-000000000001")
OTHER = UUID("00000000-0000-4000-8000-000000000002")


async def test_saved_position_is_read_back() -> None:
    store = FakeReadingProgressStore()

    await store.save_position(READER, "book_a", ReadingPosition(1, 50))

    assert await store.get_position(READER, "book_a") == ReadingPosition(1, 50)


async def test_saving_the_same_pair_again_replaces_the_value() -> None:
    store = FakeReadingProgressStore()

    await store.save_position(READER, "book_a", ReadingPosition(1, 50))
    await store.save_position(READER, "book_a", ReadingPosition(2, 110))

    assert await store.get_position(READER, "book_a") == ReadingPosition(2, 110)
    assert store.positions == {(READER, "book_a"): ReadingPosition(2, 110)}


async def test_values_of_other_users_and_other_books_do_not_mix() -> None:
    store = FakeReadingProgressStore()

    await store.save_position(READER, "book_a", ReadingPosition(1, 50))
    await store.save_position(OTHER, "book_a", ReadingPosition(1, 7))
    await store.save_position(READER, "book_b", ReadingPosition(1, 5))

    assert await store.get_position(READER, "book_a") == ReadingPosition(1, 50)
    assert await store.get_position(OTHER, "book_a") == ReadingPosition(1, 7)
    assert await store.get_position(READER, "book_b") == ReadingPosition(1, 5)
    assert await store.get_position(OTHER, "book_b") is None


async def test_value_of_another_user_is_not_read_for_a_user_without_one() -> None:
    store = FakeReadingProgressStore({(OTHER, "book_a"): ReadingPosition(1, 7)})

    assert await store.get_position(READER, "book_a") is None
    assert await store.get_position(OTHER, "book_a") == ReadingPosition(1, 7)


async def test_pair_never_saved_is_none() -> None:
    store = FakeReadingProgressStore()

    assert await store.get_position(READER, "book_a") is None


async def test_given_positions_are_copied() -> None:
    given = {(READER, "book_a"): ReadingPosition(1, 50)}
    store = FakeReadingProgressStore(given)

    given[(READER, "book_a")] = ReadingPosition(9, 9)
    await store.save_position(READER, "book_b", ReadingPosition(1, 5))

    assert await store.get_position(READER, "book_a") == ReadingPosition(1, 50)
    assert given == {(READER, "book_a"): ReadingPosition(9, 9)}


async def test_calls_are_recorded_in_order_with_their_arguments() -> None:
    store = FakeReadingProgressStore()
    assert store.calls == []

    await store.get_position(READER, "book_a")
    await store.save_position(READER, "book_a", ReadingPosition(1, 50))
    await store.get_position(OTHER, "book_b")

    assert store.calls == [
        ("get_position", READER, "book_a"),
        ("save_position", READER, "book_a", ReadingPosition(1, 50)),
        ("get_position", OTHER, "book_b"),
    ]


# --- book_with_chapters ---------------------------------------------------------------

# books.id의 CHECK(app/books/models.py). 도우미의 책 ID가 이 형식이어야 저장된다.
BOOK_ID_FORMAT = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def sentence_idxs(chapter: ChapterToStore) -> list[int]:
    """챕터 본문의 모든 문장 인덱스를 문단과 문장의 순서대로."""
    paragraphs = cast(list[dict[str, Any]], chapter.content["paragraphs"])
    return [sentence["idx"] for paragraph in paragraphs for sentence in paragraph["sentences"]]


def test_book_ids_are_the_testcase_names_in_the_stored_format() -> None:
    assert (BOOK_A, BOOK_B) == ("book-a", "book-b")
    assert BOOK_ID_FORMAT.fullmatch(BOOK_A)
    assert BOOK_ID_FORMAT.fullmatch(BOOK_B)


@pytest.mark.parametrize(
    "ranges",
    [
        pytest.param([(0, 199)], id="book-a-version-1"),
        pytest.param([(0, 99), (100, 149)], id="book-a-version-2"),
        pytest.param([(0, 39)], id="book-b"),
        pytest.param([(0, 9), (10, 10), (11, 30)], id="three-chapters"),
    ],
)
def test_each_chapter_has_its_number_and_the_given_range(ranges: list[tuple[int, int]]) -> None:
    book = book_with_chapters(BOOK_A, ranges)

    assert book.id == BOOK_A
    assert [
        (chapter.chapter_no, chapter.first_sentence_idx, chapter.last_sentence_idx)
        for chapter in book.chapters
    ] == [(no, first, last) for no, (first, last) in enumerate(ranges, start=1)]
    for chapter, (first, last) in zip(book.chapters, ranges, strict=True):
        assert sentence_idxs(chapter) == list(range(first, last + 1))
    assert book.scenes == ()


def test_chapter_content_has_the_stored_shape() -> None:
    """본문은 {"paragraphs": [...]}이고, 문단은 0부터 센 paragraph_idx와 문장의 idx, text를 가진다.

    tests/support/books.py가 만드는 챕터와 같은 모양이다.
    """
    book = book_with_chapters(BOOK_B, [(0, 1)])

    assert book.chapters[0].content == {
        "paragraphs": [
            {
                "paragraph_idx": 0,
                "sentences": [
                    {"idx": 0, "text": "book-b의 0번째 문장이다."},
                    {"idx": 1, "text": "book-b의 1번째 문장이다."},
                ],
            }
        ]
    }


def test_each_call_makes_a_book_of_its_own_id() -> None:
    first = book_with_chapters(BOOK_A, [(0, 99), (100, 149)])
    second = book_with_chapters(BOOK_B, [(0, 39)])

    assert (first.id, len(first.chapters)) == (BOOK_A, 2)
    assert (second.id, len(second.chapters)) == (BOOK_B, 1)
    assert first.title != second.title
