"""읽은 위치의 도우미(tests/support/reading_progress.py)가 지키는 약속.

가짜가 틀리면 그 가짜를 끼운 service와 경로의 테스트가 함께 틀려도 초록이 된다. 예를 들어 가짜가
사용자를 가리지 않고 책 ID로만 값을 쥐면, 다른 사용자의 읽은 위치를 내는 service도 초록이 된다.
그래서 가짜가 사용자와 책의 쌍마다 값을 따로 쥐는지, 불린 내용을 빠짐없이 남기는지를 여기서 본다.
"""

from uuid import UUID

from app.core.ports import ReadingPosition
from tests.support.reading_progress import FakeReadingProgressStore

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
