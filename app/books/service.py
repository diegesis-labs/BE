"""독자용 책 조회의 규칙(E4 S4.3). 경로의 형식과 동작 순서는 docs/API.md 4.5절과 4.6절에 있다.

책의 목록, 책 한 권, 최신 버전의 챕터 하나를 BookReader로 읽어 돌려준다. 저장소가 없다고 알리면
NOT_FOUND(404)를 올린다.

지키는 것:

- 읽기 포트 BookReader에만 기댄다. app/에서는 app/core/만 import하며, SQLAlchemy, FastAPI,
  app/adapters/, 이 폴더의 repository와 models를 모른다. 가짜 저장소로 데이터베이스 없이 시험하기
  위해서다(ADR-056). 포트에 장면과 옛 버전을 읽는 기능이 없으므로, 독자에게 그것을 내줄 길이 없다
  (ADR-005, ADR-013).
- 저장소가 돌려준 값을 바꾸지 않고 그대로 돌려준다. 순서와 본문을 정하는 것은 저장소의 약속이다.
- book_id의 형식과 chapter_no의 범위를 검사하지 않는다. 형식에 맞지 않는 값도 "그런 책이 없다"로
  다루며, 그 판단은 저장소가 None으로 알린다(ADR-054).
- 책의 본문을 로그에 남기지 않는다.
"""

from dataclasses import dataclass
from uuid import UUID

from app.core.errors import NOT_FOUND
from app.core.ports import (
    BookListEntry,
    BookOutline,
    BookReader,
    ChapterBody,
    ReadingPosition,
    ReadingProgressStore,
)


@dataclass(frozen=True)
class BookWithPosition:
    """책 한 권의 정보와, 그 사용자가 이 책에서 마지막으로 읽은 위치."""

    book: BookOutline
    last_position: ReadingPosition | None


class BookReadService:
    def __init__(self, reader: BookReader, progress: ReadingProgressStore) -> None:
        self._reader = reader
        self._progress = progress

    async def list_books(self) -> list[BookListEntry]:
        """책을 모두 처음 적재한 순서로 돌려준다. 책이 없으면 빈 목록이다."""
        return await self._reader.list_books()

    async def get_book(self, book_id: str, user_id: UUID) -> BookWithPosition:
        """책 한 권의 정보와 최신 버전의 챕터 목록. 그런 책이 없으면 NOT_FOUND를 올린다."""
        book = await self._reader.get_book(book_id)
        if book is None:
            raise NOT_FOUND.error()
        return BookWithPosition(book=book, last_position=None)

    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody:
        """최신 버전의 챕터 하나와 그 본문.

        그런 책이 없거나 그 책의 최신 버전에 chapter_no의 챕터가 없으면 NOT_FOUND를 올린다.
        """
        chapter = await self._reader.get_chapter(book_id, chapter_no)
        if chapter is None:
            raise NOT_FOUND.error()
        return chapter

    async def save_last_position(
        self, book_id: str, user_id: UUID, position: ReadingPosition
    ) -> None:
        raise NotImplementedError
