"""독자용 책 조회의 테스트가 함께 쓰는 도우미.

- FakeBookReader: BookReader 포트(app/core/ports.py)의 가짜. 넘겨받은 값으로 답하고, 불린 내용을
  기록한다.

독자용 조회 service와 경로의 단위 테스트가 이 도우미를 쓴다. 도우미가 지키는 약속은
tests/support/test_books.py가 본다.
"""

from collections.abc import Sequence

from app.core.ports import BookListEntry, BookOutline, ChapterBody


class FakeBookReader:
    """BookReader의 가짜. 넘겨받은 값으로 답하고, 불린 내용을 calls에 기록한다.

    - books: get_book과 list_books가 답하는 책. list_books는 이 순서대로 BookListEntry를 만들어
      돌려주며, chapter_count는 그 책의 chapters의 길이다.
    - chapters: get_chapter가 답하는 챕터. book_id와 chapter_no가 모두 같은 것을 돌려준다.
    - calls: 불린 메서드와 받은 인자를 부른 순서대로 남긴다. 예: ("list_books",),
      ("get_book", "sample-novel"), ("get_chapter", "sample-novel", 1). "불리지 않았다"는
      calls == []로 확인한다.

    get_book과 get_chapter는 넘겨받은 객체를 그대로 돌려준다. 그래서 테스트는 돌려받은 값이 가짜가
    돌려준 바로 그 값인지를 `is`로 볼 수 있다. 없으면 None이다.
    """

    def __init__(
        self,
        books: Sequence[BookOutline] = (),
        chapters: Sequence[ChapterBody] = (),
    ) -> None:
        self.books: tuple[BookOutline, ...] = tuple(books)
        self.chapters: tuple[ChapterBody, ...] = tuple(chapters)
        self.calls: list[tuple[object, ...]] = []

    async def list_books(self) -> list[BookListEntry]:
        self.calls.append(("list_books",))
        return [
            BookListEntry(
                id=book.id,
                title=book.title,
                author=book.author,
                language=book.language,
                chapter_count=len(book.chapters),
            )
            for book in self.books
        ]

    async def get_book(self, book_id: str) -> BookOutline | None:
        self.calls.append(("get_book", book_id))
        return next((book for book in self.books if book.id == book_id), None)

    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody | None:
        self.calls.append(("get_chapter", book_id, chapter_no))
        return next(
            (
                chapter
                for chapter in self.chapters
                if chapter.book_id == book_id and chapter.chapter_no == chapter_no
            ),
            None,
        )
