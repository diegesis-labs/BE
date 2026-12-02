"""관리자용 적재된 책 조회의 규칙(E4 S4.5). 경로의 형식과 동작 순서는 docs/API.md 4.11절에 있다.

책의 목록, 책 한 권과 그 버전의 목록, 버전 하나의 요약, 버전의 챕터 하나와 그 챕터에 걸친 장면을
BookInspector로 읽어 돌려준다. 저장소가 없다고 알리면 NOT_FOUND(404)를 올린다.

지키는 것:

- 읽기 포트 BookInspector에만 기댄다. app/에서는 app/core/만 import하며, SQLAlchemy, FastAPI,
  app/adapters/, app/books/를 모른다. 가짜 저장소로 데이터베이스 없이 시험하기 위해서다(ADR-056).
  묶음 적재의 service(app/admin/service.py)와는 따로 둔다.
- 저장소가 돌려준 값을 바꾸지 않고 그대로 돌려준다. 순서, 장면이 챕터에 걸쳤는지, 없는 평가 라벨과
  아티스트를 None으로 두는 것은 저장소의 약속이다.
- book_id의 형식과 version_no, chapter_no의 범위를 검사하지 않는다. 형식에 맞지 않는 값도 "그런
  대상이 없다"로 다루며, 그 판단은 저장소가 None으로 알린다(ADR-054).
- 책의 본문과 캡션을 로그에 남기지 않는다.
"""

from app.core.errors import NOT_FOUND
from app.core.ports import (
    BookInspector,
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedVersion,
)


class BookInspectionService:
    def __init__(self, inspector: BookInspector) -> None:
        self._inspector = inspector

    async def list_books(self) -> list[InspectedBookEntry]:
        """적재된 책을 모두 처음 적재한 순서로 돌려준다. 책이 없으면 빈 목록이다."""
        return await self._inspector.inspect_books()

    async def get_book(self, book_id: str) -> InspectedBook:
        """책 한 권의 정보와 버전의 목록. 그런 책이 없으면 NOT_FOUND를 올린다."""
        book = await self._inspector.inspect_book(book_id)
        if book is None:
            raise NOT_FOUND.error()
        return book

    async def get_version(self, book_id: str, version_no: int) -> InspectedVersion:
        """버전 하나의 요약. 그런 책이나 그 책에 version_no의 버전이 없으면 NOT_FOUND를 올린다."""
        version = await self._inspector.inspect_version(book_id, version_no)
        if version is None:
            raise NOT_FOUND.error()
        return version

    async def get_chapter(self, book_id: str, version_no: int, chapter_no: int) -> InspectedChapter:
        """버전의 챕터 하나의 본문과 그 챕터에 걸친 장면.

        그런 책, 그 책의 version_no의 버전, 그 버전의 chapter_no의 챕터 가운데 하나라도 없으면
        NOT_FOUND를 올린다.
        """
        chapter = await self._inspector.inspect_chapter(book_id, version_no, chapter_no)
        if chapter is None:
            raise NOT_FOUND.error()
        return chapter
