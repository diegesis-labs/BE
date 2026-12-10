"""독자용 책 조회의 세 경로와 읽은 위치를 저장하는 경로(docs/API.md 4.5절, 4.6절, 4.7절, E4 S4.3,
E6 S6.2).

무엇을 읽고 쓰며 언제 없다고 할지는 service(app/books/service.py)가 정한다. 경로는 관문을 통과한
요청의 경로 매개변수와 본문을 service에 넘기고, 돌려받은 레코드를 응답의 형식(app/books/schemas.py)
으로 바꾸기만 한다. 이 모듈이 지키는 것은 다음과 같다.

- 네 경로 모두 사용자 관문(require_user)을 라우터의 dependencies로 건다. FastAPI는 경로의
  dependencies를 경로 함수의 매개변수보다 먼저 풀고, 경로 매개변수는 의존성을 모두 푼 뒤에
  검증한다. 그래서 관문을 통과하지 못한 요청은 저장소를 부르지 않고, 쿠키 없이 정수가 아닌 번호로
  부르면 400이 아니라 401이다. 관문은 역할을 보지 않으므로 user와 admin이 같은 응답을 받는다
  (API.md 2.2절). 읽은 위치의 저장은 상태를 바꾸는 요청이므로 관문보다 앞에서 출처 확인을 거친다
  (API.md 2.4절, app/core/origin.py). 경로마다 따로 걸지 않는다.
- 읽은 위치를 저장하는 경로는 JSON 본문을 경로 함수의 매개변수로 선언하지 않고 공통 층의
  json_body(LastPositionRequest)를 의존성으로 받는다. 본문을 매개변수로 받으면 FastAPI가 관문보다
  먼저 본문을 JSON으로 해석해, 로그인하지 않은 요청의 깨진 JSON에 401이 아니라 400이 나가기
  때문이다(ADR-076). 요청 본문과 그 400은 json_body_openapi가 문서에 싣는다.
- 읽은 위치를 저장할 때의 검증은 형식(400), 책과 챕터(404), 범위(400)의 순서다(ADR-072). 형식은
  json_body가, 나머지는 service.save_last_position이 가린다. 경로는 본문의 두 값을 ReadingPosition에
  담아 쿠키의 사용자의 ID와 함께 넘기기만 하며, 책을 찾거나 범위를 검사하지 않는다. 범위 위반의
  400은 형식의 400과 같은 응답이므로 문서에 따로 적지 않는다. 성공은 204이고 본문이 없다.
- book_id는 제약 없는 문자열로 받고 형식을 검사하지 않는다. 형식에 맞지 않는 값도 그런 책이 없는
  것이며 404다(ADR-054). 제약이 없으므로 책 정보 경로의 OpenAPI 문서에는 400이 실리지 않는다
  (ADR-057).
- chapter_no는 공통 층의 PathInt로 받고 범위 제약을 걸지 않는다. 정수가 아닌 표기만 400
  VALIDATION_ERROR이고, 0, 음수, 아주 큰 수는 저장소가 없다고 알려 404다(ADR-054, ADR-058).
- service가 올리는 NOT_FOUND는 그 service를 부르는 경로 함수에 raises로 적는다(ADR-052). 책 목록은
  없다고 알리지 않으므로 적지 않는다.
- 책 정보와 읽은 위치의 저장은 로그인한 사용자를 require_user로 받아 service에 넘긴다. 라우터의
  dependencies에 건 관문과 같은 함수이므로 FastAPI가 한 요청에서 한 번만 푼다. 사용자의 ID를
  본문이나 주소에서 받지 않는다. last_position은 service가 그 사용자의 읽은 위치를 최신 버전의
  범위로 가려 돌려준 값이며, 없으면 필드를 빼지 않고 null로 담는다(API.md 4.5절).
- 응답에 장면을 담지 않는다. service의 포트(BookReader)에 장면을 읽는 기능이 없고, 응답 형식에도 그
  필드가 없다(ADR-005). 저장소가 돌려준 문단은 Paragraph로 검증해 담으며, 다시 나누거나 정렬하지
  않는다(ADR-012).
- 저장소는 같은 폴더의 의존성 함수 get_books_repository로 받는다(ADR-033). 읽은 위치의 저장소는
  그 결과를 ReadingProgressStore로 내주는 의존성 함수 get_reading_progress_store로 받는다.
  운영에서는 FastAPI가 한 요청 안에서 get_books_repository의 결과를 한 번만 만들므로 같은 저장소가
  두 포트로 들어간다. 테스트는 app.dependency_overrides[get_books_repository]와
  app.dependency_overrides[get_reading_progress_store]로 가짜를 따로 끼운다. 어댑터를 import하지
  않는다.
- 데이터베이스에 쓰는 것은 읽은 위치의 저장이 넣거나 바꾸는 reading_progress의 한 줄(그 사용자와
  그 책)뿐이다. 나머지 세 경로는 읽기만 한다.
- 설정은 요청을 받았을 때 관문이 읽는다. 모듈의 import와 create_app()은 설정을 읽지 않는다
  (tests/test_main.py).
- 책의 본문을 로그에 남기지 않는다(E4 "못 박을 것"). 책 ID는 가릴 대상이 아니다. uvicorn의 접근
  로그가 요청의 경로를 남기므로(쿼리만 뗀다, app/core/log_config.py) 경로의 책 ID와 번호는 거기에
  남는다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.books.repository import BooksRepository, get_books_repository
from app.books.schemas import (
    BookListItem,
    BookListResponse,
    BookResponse,
    ChapterItem,
    ChapterResponse,
    LastPosition,
    LastPositionRequest,
)
from app.books.service import BookReadService
from app.core.errors import NOT_FOUND, raises
from app.core.gate import CurrentUser, require_user
from app.core.json_body import json_body, json_body_openapi
from app.core.ports import ReadingPosition, ReadingProgressStore
from app.core.schemas import Paragraph, PathInt

router = APIRouter(prefix="/api/books", tags=["books"], dependencies=[Depends(require_user)])


def get_reading_progress_store(
    repository: Annotated[BooksRepository, Depends(get_books_repository)],
) -> ReadingProgressStore:
    """요청의 책 저장소를 읽은 위치의 저장소로 내준다. FastAPI 의존성이다."""
    return repository


def get_book_read_service(
    reader: Annotated[BooksRepository, Depends(get_books_repository)],
    progress: Annotated[ReadingProgressStore, Depends(get_reading_progress_store)],
) -> BookReadService:
    """요청의 책 저장소로 만든 독자용 조회 service. FastAPI 의존성이다.

    저장소의 세션은 첫 질의를 보낼 때 데이터베이스에 접속한다(get_db_session).
    """
    return BookReadService(reader, progress)


BookReadServiceDependency = Annotated[BookReadService, Depends(get_book_read_service)]


@router.get("")
async def list_books(service: BookReadServiceDependency) -> BookListResponse:
    """책을 모두 처음 적재한 순서로 내준다. 책이 없으면 books는 빈 목록이다."""
    entries = await service.list_books()
    return BookListResponse(
        books=[
            BookListItem(
                id=entry.id,
                title=entry.title,
                author=entry.author,
                language=entry.language,
                chapter_count=entry.chapter_count,
            )
            for entry in entries
        ]
    )


@router.get("/{book_id}")
@raises(NOT_FOUND)
async def get_book(
    book_id: str,
    user: Annotated[CurrentUser, Depends(require_user)],
    service: BookReadServiceDependency,
) -> BookResponse:
    """책 한 권의 정보와 최신 버전의 챕터 목록, 그리고 그 사용자의 읽은 위치."""
    found = await service.get_book(book_id, user.id)
    book = found.book
    position = found.last_position
    return BookResponse(
        id=book.id,
        title=book.title,
        author=book.author,
        language=book.language,
        version_no=book.version_no,
        chapters=[
            ChapterItem(
                chapter_no=chapter.chapter_no,
                title=chapter.title,
                first_sentence_idx=chapter.first_sentence_idx,
                last_sentence_idx=chapter.last_sentence_idx,
            )
            for chapter in book.chapters
        ],
        last_position=None
        if position is None
        else LastPosition(
            chapter_no=position.chapter_no, first_sentence_idx=position.first_sentence_idx
        ),
    )


@router.get("/{book_id}/chapters/{chapter_no}")
@raises(NOT_FOUND)
async def get_chapter(
    book_id: str, chapter_no: PathInt, service: BookReadServiceDependency
) -> ChapterResponse:
    """최신 버전의 챕터 하나와 그 본문."""
    chapter = await service.get_chapter(book_id, chapter_no)
    return ChapterResponse(
        book_id=chapter.book_id,
        version_no=chapter.version_no,
        chapter_no=chapter.chapter_no,
        title=chapter.title,
        paragraphs=[Paragraph.model_validate(paragraph) for paragraph in chapter.paragraphs],
    )


@router.put(
    "/{book_id}/last-position",
    status_code=204,
    openapi_extra=json_body_openapi(LastPositionRequest),
)
@raises(NOT_FOUND)
async def save_last_position(
    book_id: str,
    body: Annotated[LastPositionRequest, Depends(json_body(LastPositionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: BookReadServiceDependency,
) -> None:
    """그 사용자가 이 책에서 읽은 위치를 저장한다. 성공하면 본문 없이 204다."""
    await service.save_last_position(
        book_id,
        user.id,
        ReadingPosition(chapter_no=body.chapter_no, first_sentence_idx=body.first_sentence_idx),
    )
