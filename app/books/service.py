"""독자용 책 조회와 읽은 위치의 규칙(E4 S4.3, E6 S6.2). 경로의 형식과 동작 순서는 docs/API.md
4.5절, 4.6절, 4.7절(PUT …/last-position)에 있다.

책의 목록, 책 한 권, 최신 버전의 챕터 하나를 BookReader로 읽어 돌려준다. 저장소가 없다고 알리면
NOT_FOUND(404)를 올린다. 사용자가 책에서 읽은 위치를 ReadingProgressStore로 저장하고, 책 정보를
돌려줄 때 그 사용자의 읽은 위치를 함께 돌려준다.

지키는 것:

- 두 포트 BookReader와 ReadingProgressStore에만 기댄다. app/에서는 app/core/만 import하며,
  SQLAlchemy, FastAPI, app/adapters/, 이 폴더의 repository와 models와 schemas를 모른다. 가짜
  저장소로 데이터베이스 없이 시험하기 위해서다(ADR-056). 포트에 장면과 옛 버전을 읽는 기능이
  없으므로, 독자에게 그것을 내줄 길이 없다(ADR-005, ADR-013).
- 저장소가 돌려준 값을 바꾸지 않고 그대로 돌려준다. 순서와 본문을 정하는 것은 저장소의 약속이다.
- book_id의 형식과 chapter_no의 범위를 검사하지 않는다. 형식에 맞지 않는 값도 "그런 책이 없다"로
  다루며, 그 판단은 저장소가 None으로 알린다(ADR-054).
- 읽은 위치를 저장할 때의 검증은 책과 챕터(404), 범위(400)의 순서다. 형식(400)은 경로가 이보다
  먼저 가린다(ADR-072). 책이 없으면 문장 인덱스가 무엇이든 404다. 챕터는 최신 버전의 챕터 목록에
  그 번호가 있는가만 보며, 0, 음수, 아주 큰 수도 목록에 없으므로 404다. first_sentence_idx가 그
  챕터의 첫 문장 인덱스부터 마지막 문장 인덱스까지(두 경계 포함)를 벗어나면 range_validation_error로
  field가 first_sentence_idx인 400을 올린다. 범위는 책 전체가 아니라 그 챕터의 것이다.
- 책과 챕터를 찾고 범위를 가리는 데에는 BookReader의 책 정보 조회(get_book) 하나만 쓴다. 챕터의
  범위는 책 정보에 이미 있으므로 챕터 본문을 읽지 않으며, 포트에 새 조회를 더하지 않는다(ADR-070).
- 검증을 통과하지 못한 요청은 저장소의 쓰기를 부르지 않는다. 저장된 값은 그대로다.
- 책 정보의 읽은 위치는 응답할 때마다 최신 버전의 범위로 가린다. 저장한 챕터가 최신 버전에 없거나
  문장 인덱스가 그 챕터의 범위 밖이면 None이고, 범위 안이면 저장된 값 그대로다. 저장된 값을
  지우거나 고치지 않으므로, 범위가 다시 넓어진 버전이 올라오면 같은 값이 다시 나온다(API.md
  4.5절). 책이 없으면 읽은 위치를 읽지 않는다.
- 저장과 가리기는 "이 위치가 최신 버전의 범위 안인가"를 같은 규칙(_place)으로 본다.
- 읽은 위치는 받은 사용자의 것만 읽고 쓴다.
- 책의 본문을 로그에 남기지 않는다.
"""

from dataclasses import dataclass
from enum import Enum, auto
from uuid import UUID

from app.core.errors import NOT_FOUND, FieldProblem, range_validation_error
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
    """책 한 권의 정보와, 그 사용자가 이 책에서 마지막으로 읽은 위치.

    last_position은 최신 버전의 범위 안에 있는 저장된 값이며, 저장한 적이 없거나 범위 밖이면
    None이다.
    """

    book: BookOutline
    last_position: ReadingPosition | None


class _Place(Enum):
    """읽은 위치가 책의 최신 버전에서 어디에 놓이는가."""

    INSIDE = auto()  # 그 번호의 챕터가 있고, 문장 인덱스가 그 챕터의 범위 안이다.
    NO_CHAPTER = auto()  # 최신 버전에 그 번호의 챕터가 없다.
    OUT_OF_RANGE = auto()  # 챕터는 있지만 문장 인덱스가 그 챕터의 범위 밖이다.


def _place(book: BookOutline, position: ReadingPosition) -> _Place:
    """읽은 위치가 최신 버전의 범위 안인지를 가린다. 저장과 책 정보가 함께 쓰는 규칙이다.

    챕터는 최신 버전의 챕터 목록에서 번호로만 찾는다. 범위는 그 챕터의 첫 문장 인덱스부터 마지막
    문장 인덱스까지이며, 두 경계를 포함한다.
    """
    chapter = next(
        (chapter for chapter in book.chapters if chapter.chapter_no == position.chapter_no),
        None,
    )
    if chapter is None:
        return _Place.NO_CHAPTER
    if chapter.first_sentence_idx <= position.first_sentence_idx <= chapter.last_sentence_idx:
        return _Place.INSIDE
    return _Place.OUT_OF_RANGE


class BookReadService:
    def __init__(self, reader: BookReader, progress: ReadingProgressStore) -> None:
        self._reader = reader
        self._progress = progress

    async def list_books(self) -> list[BookListEntry]:
        """책을 모두 처음 적재한 순서로 돌려준다. 책이 없으면 빈 목록이다."""
        return await self._reader.list_books()

    async def get_book(self, book_id: str, user_id: UUID) -> BookWithPosition:
        """책 한 권의 정보와 최신 버전의 챕터 목록, 그리고 그 사용자의 읽은 위치.

        그런 책이 없으면 읽은 위치를 읽지 않고 NOT_FOUND를 올린다. 읽은 위치는 최신 버전의 범위
        안일 때만 담고, 범위 밖이면 None을 담는다. 저장된 값은 바꾸지 않는다.
        """
        book = await self._reader.get_book(book_id)
        if book is None:
            raise NOT_FOUND.error()
        stored = await self._progress.get_position(user_id, book_id)
        if stored is None or _place(book, stored) is not _Place.INSIDE:
            return BookWithPosition(book=book, last_position=None)
        return BookWithPosition(book=book, last_position=stored)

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
        """그 사용자가 이 책에서 읽은 위치를 저장한다.

        그런 책이 없거나 최신 버전에 그 번호의 챕터가 없으면 NOT_FOUND를, first_sentence_idx가 그
        챕터의 범위 밖이면 400 VALIDATION_ERROR를 올린다. 둘 다 저장소에 쓰지 않는다.
        """
        book = await self._reader.get_book(book_id)
        if book is None:
            raise NOT_FOUND.error()
        match _place(book, position):
            case _Place.NO_CHAPTER:
                raise NOT_FOUND.error()
            case _Place.OUT_OF_RANGE:
                raise range_validation_error(
                    FieldProblem(
                        "first_sentence_idx",
                        f"챕터 {position.chapter_no}의 문장 인덱스 범위를 벗어났습니다.",
                    )
                )
            case _Place.INSIDE:
                await self._progress.save_position(user_id, book_id, position)
