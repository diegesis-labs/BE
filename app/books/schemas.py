"""독자용 책 조회의 응답 형식(docs/API.md 4.5절, 4.6절).

- 필드의 이름과 타입은 계약의 예시 그대로이며, 계약에 없는 필드를 두지 않는다. 장면(범위, 캡션,
  라벨, 언급된 곡)에 관한 필드는 없다(ADR-005).
- author와 last_position은 값이 없으면 필드를 빼지 않고 null로 담는다. 그래서 어느 필드에도 기본값을
  두지 않는다. 기본값이 있으면 OpenAPI 문서에서 없어도 되는 필드가 되어, 프론트엔드가 문서로 만든
  타입에서 undefined가 될 수 있기 때문이다.
- 챕터 본문의 문단과 문장은 app/core/schemas.py의 Paragraph를 쓰고, 여기에 다시 선언하지 않는다
  (ADR-059).
- 선언만 둔다. 판정하는 로직을 넣지 않는다.
"""

from pydantic import BaseModel

from app.core.schemas import Paragraph


class BookListItem(BaseModel):
    """책 목록의 항목. chapter_count는 최신 버전의 챕터 수다."""

    id: str
    title: str
    author: str | None
    language: str
    chapter_count: int


class BookListResponse(BaseModel):
    """GET /api/books의 200 응답. 책은 처음 적재한 순서이며, 없으면 빈 목록이다."""

    books: list[BookListItem]


class ChapterItem(BaseModel):
    """책 정보의 챕터 목록 항목. 챕터의 첫 문장과 마지막 문장의 문장 인덱스를 담는다."""

    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int


class LastPosition(BaseModel):
    """사용자가 그 책을 마지막으로 읽은 위치. 값은 위치 알림 Epic(E6)이 채운다."""

    chapter_no: int
    first_sentence_idx: int


class BookResponse(BaseModel):
    """GET /api/books/{book_id}의 200 응답. 언제나 최신 버전의 내용이다."""

    id: str
    title: str
    author: str | None
    language: str
    version_no: int
    chapters: list[ChapterItem]
    last_position: LastPosition | None


class ChapterResponse(BaseModel):
    """GET /api/books/{book_id}/chapters/{chapter_no}의 200 응답. 언제나 최신 버전의 본문이다."""

    book_id: str
    version_no: int
    chapter_no: int
    title: str
    paragraphs: list[Paragraph]
