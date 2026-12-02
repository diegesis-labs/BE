"""독자용 책 조회의 도우미(tests/support/books.py)가 지키는 약속.

가짜가 틀리면 그 가짜를 끼운 service와 경로의 테스트가 함께 틀려도 초록이 된다. 그래서 가짜가
넘겨받은 값으로만 답하는지, 불린 내용을 빠짐없이 남기는지를 여기서 본다.
"""

from app.core.ports import BookListEntry, BookOutline, ChapterBody, ChapterOutline
from tests.support.books import FakeBookReader


def outline(book_id: str, *, author: str | None, chapter_count: int) -> BookOutline:
    return BookOutline(
        id=book_id,
        title=f"{book_id}의 제목",
        author=author,
        language="ko",
        version_no=2,
        chapters=tuple(
            ChapterOutline(
                chapter_no=no,
                title=f"제{no}장",
                first_sentence_idx=(no - 1) * 10,
                last_sentence_idx=no * 10 - 1,
            )
            for no in range(1, chapter_count + 1)
        ),
    )


def body(book_id: str, chapter_no: int) -> ChapterBody:
    return ChapterBody(
        book_id=book_id,
        version_no=2,
        chapter_no=chapter_no,
        title=f"{book_id}의 제{chapter_no}장",
        paragraphs=[
            {"paragraph_idx": 0, "sentences": [{"idx": 0, "text": f"{book_id} {chapter_no}"}]}
        ],
    )


async def test_fake_book_reader_answers_nothing_by_default() -> None:
    reader = FakeBookReader()

    assert await reader.list_books() == []
    assert await reader.get_book("sample-novel") is None
    assert await reader.get_chapter("sample-novel", 1) is None
    assert reader.calls == [
        ("list_books",),
        ("get_book", "sample-novel"),
        ("get_chapter", "sample-novel", 1),
    ]


async def test_fake_book_reader_lists_entries_in_given_order_with_chapter_counts() -> None:
    # 받은 순서가 id의 순서와 다르게 둔다. 가짜가 정렬하면 이 테스트가 실패한다.
    reader = FakeBookReader(
        books=[
            outline("sample-novel", author="견본 작가", chapter_count=3),
            outline("another-book", author=None, chapter_count=1),
        ]
    )

    entries = await reader.list_books()

    assert entries == [
        BookListEntry(
            id="sample-novel",
            title="sample-novel의 제목",
            author="견본 작가",
            language="ko",
            chapter_count=3,
        ),
        BookListEntry(
            id="another-book",
            title="another-book의 제목",
            author=None,
            language="ko",
            chapter_count=1,
        ),
    ]
    assert reader.calls == [("list_books",)]


async def test_fake_book_reader_returns_the_given_book_itself_or_none() -> None:
    sample = outline("sample-novel", author="견본 작가", chapter_count=3)
    another = outline("another-book", author=None, chapter_count=1)
    reader = FakeBookReader(books=[sample, another])

    assert await reader.get_book("another-book") is another
    assert await reader.get_book("sample-novel") is sample
    assert await reader.get_book("no-such-book") is None
    assert reader.calls == [
        ("get_book", "another-book"),
        ("get_book", "sample-novel"),
        ("get_book", "no-such-book"),
    ]


async def test_fake_book_reader_matches_chapters_by_both_book_id_and_chapter_no() -> None:
    # 같은 번호의 챕터가 다른 책에도 있다. 번호만 보거나 책만 보면 다른 챕터를 돌려준다.
    sample_1 = body("sample-novel", 1)
    sample_2 = body("sample-novel", 2)
    another_1 = body("another-book", 1)
    reader = FakeBookReader(chapters=[sample_1, another_1, sample_2])

    assert await reader.get_chapter("sample-novel", 2) is sample_2
    assert await reader.get_chapter("another-book", 1) is another_1
    assert await reader.get_chapter("sample-novel", 1) is sample_1
    assert await reader.get_chapter("another-book", 2) is None
    assert await reader.get_chapter("no-such-book", 1) is None
    assert reader.calls == [
        ("get_chapter", "sample-novel", 2),
        ("get_chapter", "another-book", 1),
        ("get_chapter", "sample-novel", 1),
        ("get_chapter", "another-book", 2),
        ("get_chapter", "no-such-book", 1),
    ]


async def test_fake_book_reader_does_not_answer_chapters_from_books_or_books_from_chapters() -> (
    None
):
    # 책과 챕터는 따로 넘겨받는다. 책만 있으면 챕터가 없고, 챕터만 있으면 책이 없다.
    only_book = FakeBookReader(books=[outline("sample-novel", author=None, chapter_count=3)])
    only_chapter = FakeBookReader(chapters=[body("sample-novel", 1)])

    assert await only_book.get_chapter("sample-novel", 1) is None
    assert await only_chapter.get_book("sample-novel") is None
    assert await only_chapter.list_books() == []
