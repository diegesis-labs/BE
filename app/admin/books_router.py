"""관리자용 적재된 책 조회의 네 경로(docs/API.md 4.11절, E4 S4.5).

무엇을 읽고 언제 없다고 할지는 service(app/admin/books_service.py)가 정한다. 경로는 관문을 통과한
요청의 경로 매개변수를 service에 넘기고, 돌려받은 레코드를 응답의 형식(app/admin/books_schemas.py)
으로 바꾸기만 한다. 순서를 다시 정하거나, 장면을 고르거나, 수를 세지 않는다. 그것은 저장소가 끝낸
일이다. 이 모듈이 지키는 것은 다음과 같다.

- 네 경로 모두 관리자 관문(require_admin)을 라우터의 dependencies로 건다. FastAPI는 경로의
  dependencies를 경로 함수의 매개변수보다 먼저 풀고, 경로 매개변수는 의존성을 모두 푼 뒤에
  검증한다. 그래서 관리자가 아닌 사람의 요청은 저장소를 부르지 않고, 역할이 user인 사람이 없는
  책을 조회해도 404가 아니라 403 ADMIN_ONLY이며, 정수가 아닌 번호로 불러도 400이 아니라 403이다.
  관리자가 아닌 사람이 책이 있는지 없는지를 응답으로 알 수 없어야 하기 때문이다.
- book_id는 제약 없는 문자열로 받고 형식을 검사하지 않는다. 형식에 맞지 않는 값도 그런 책이 없는
  것이며 404다(ADR-054). 제약이 없으므로 책 정보 경로의 OpenAPI 문서에는 400이 실리지 않는다
  (ADR-057).
- version_no와 chapter_no는 공통 층의 PathInt로 받고 범위 제약을 걸지 않는다. 정수가 아닌 표기만
  400 VALIDATION_ERROR이고, 0, 음수, 아주 큰 수는 저장소가 없다고 알려 404다(ADR-054, ADR-058).
- service가 올리는 NOT_FOUND는 그 service를 부르는 경로 함수에 raises로 적는다(ADR-052). 책 목록은
  없다고 알리지 않으므로 적지 않는다.
- 응답의 어디에도 벡터의 값을 담지 않는다. 장면의 embedding_models는 모델 이름의 목록이다
  (ADR-053). 장면의 id는 묶음의 장면 ID(InspectedScene.external_id)다.
- 언급된 곡의 스트리밍 서비스 필드의 값은 등록표(app/core/streaming.py)로 쌍에서 꺼낸다(ADR-075).
- 저장소는 app/books/의 의존성 함수 get_books_repository로 받는다(ADR-033, ADR-056). app/admin/에서
  app/books/를 가져오는 것은 이 파일과 묶음 적재의 router.py가 가져오는 그 의존성뿐이다. 테스트는
  app.dependency_overrides[get_books_repository]로 가짜를 끼운다. 어댑터를 import하지 않는다.
- 데이터베이스에 쓰지 않는다. 읽기만 한다.
- 설정은 요청을 받았을 때 관문이 읽는다. 모듈의 import와 create_app()은 설정을 읽지 않는다
  (tests/test_main.py).
- 책의 본문과 캡션을 로그에 남기지 않는다(E4 "못 박을 것"). 책 ID는 가릴 대상이 아니다. uvicorn의
  접근 로그가 요청의 경로를 남기므로(쿼리만 뗀다, app/core/log_config.py) 경로의 책 ID와 번호는
  거기에 남는다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.admin.books_schemas import (
    AdminBookListItem,
    AdminBookListResponse,
    AdminBookResponse,
    AdminBookVersionItem,
    AdminChapterResponse,
    AdminMentionedTrack,
    AdminScene,
    AdminVersionChapterItem,
    AdminVersionEmbeddingModel,
    AdminVersionResponse,
)
from app.admin.books_service import BookInspectionService
from app.books.repository import BooksRepository, get_books_repository
from app.core.errors import NOT_FOUND, raises
from app.core.gate import require_admin
from app.core.ports import InspectedScene
from app.core.schemas import Paragraph, PathInt
from app.core.streaming import fields_from_refs

router = APIRouter(prefix="/api/admin/books", tags=["admin"], dependencies=[Depends(require_admin)])


def get_book_inspection_service(
    inspector: Annotated[BooksRepository, Depends(get_books_repository)],
) -> BookInspectionService:
    """요청의 책 저장소로 만든 관리자용 조회 service. FastAPI 의존성이다.

    저장소의 세션은 첫 질의를 보낼 때 데이터베이스에 접속한다(get_db_session).
    """
    return BookInspectionService(inspector)


BookInspectionServiceDependency = Annotated[
    BookInspectionService, Depends(get_book_inspection_service)
]


@router.get("")
async def list_books(service: BookInspectionServiceDependency) -> AdminBookListResponse:
    """적재된 책을 모두 처음 적재한 순서로 내준다. 책이 없으면 books는 빈 목록이다."""
    entries = await service.list_books()
    return AdminBookListResponse(
        books=[
            AdminBookListItem(
                id=entry.id,
                title=entry.title,
                author=entry.author,
                language=entry.language,
                current_version_no=entry.current_version_no,
                version_count=entry.version_count,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )
            for entry in entries
        ]
    )


@router.get("/{book_id}")
@raises(NOT_FOUND)
async def get_book(book_id: str, service: BookInspectionServiceDependency) -> AdminBookResponse:
    """책 한 권의 정보와 버전의 목록. 버전은 번호가 큰 것부터다."""
    book = await service.get_book(book_id)
    return AdminBookResponse(
        id=book.id,
        title=book.title,
        author=book.author,
        language=book.language,
        created_at=book.created_at,
        updated_at=book.updated_at,
        versions=[
            AdminBookVersionItem(
                version_no=version.version_no,
                is_current=version.is_current,
                created_at=version.created_at,
            )
            for version in book.versions
        ],
    )


@router.get("/{book_id}/versions/{version_no}")
@raises(NOT_FOUND)
async def get_version(
    book_id: str, version_no: PathInt, service: BookInspectionServiceDependency
) -> AdminVersionResponse:
    """버전 하나의 챕터 목록과 챕터, 문장, 장면의 수, 장면 벡터가 저장된 모델."""
    version = await service.get_version(book_id, version_no)
    return AdminVersionResponse(
        book_id=version.book_id,
        version_no=version.version_no,
        is_current=version.is_current,
        created_at=version.created_at,
        chapter_count=version.chapter_count,
        sentence_count=version.sentence_count,
        scene_count=version.scene_count,
        chapters=[
            AdminVersionChapterItem(
                chapter_no=chapter.chapter_no,
                title=chapter.title,
                first_sentence_idx=chapter.first_sentence_idx,
                last_sentence_idx=chapter.last_sentence_idx,
                scene_count=chapter.scene_count,
            )
            for chapter in version.chapters
        ],
        embedding_models=[
            AdminVersionEmbeddingModel(
                name=model.name, dim=model.dim, scene_count=model.scene_count
            )
            for model in version.embedding_models
        ],
    )


@router.get("/{book_id}/versions/{version_no}/chapters/{chapter_no}")
@raises(NOT_FOUND)
async def get_chapter(
    book_id: str,
    version_no: PathInt,
    chapter_no: PathInt,
    service: BookInspectionServiceDependency,
) -> AdminChapterResponse:
    """버전 하나의 챕터 본문과, 그 챕터에 걸친 장면."""
    chapter = await service.get_chapter(book_id, version_no, chapter_no)
    return AdminChapterResponse(
        book_id=chapter.book_id,
        version_no=chapter.version_no,
        chapter_no=chapter.chapter_no,
        title=chapter.title,
        first_sentence_idx=chapter.first_sentence_idx,
        last_sentence_idx=chapter.last_sentence_idx,
        paragraphs=[Paragraph.model_validate(paragraph) for paragraph in chapter.paragraphs],
        scenes=[_scene(scene) for scene in chapter.scenes],
    )


def _scene(scene: InspectedScene) -> AdminScene:
    """저장소가 읽은 장면을 응답의 장면으로 담는다. id는 묶음의 장면 ID이고, None은 null로 둔다.

    언급된 곡은 저장소가 준 순서와 수 그대로 담는다. 곡의 쌍은 등록표의 기능으로 필드와 값으로
    바꾸며, 쌍이 없는 서비스의 필드는 None, 곧 null이다.
    """
    return AdminScene(
        id=scene.external_id,
        start_sentence_idx=scene.start_sentence_idx,
        end_sentence_idx=scene.end_sentence_idx,
        caption=scene.caption,
        valence=scene.valence,
        arousal=scene.arousal,
        tags=None if scene.tags is None else list(scene.tags),
        gems=None if scene.gems is None else list(scene.gems),
        mentioned_tracks=[
            AdminMentionedTrack(
                title=track.title, artist=track.artist, **fields_from_refs(track.refs)
            )
            for track in scene.mentioned_tracks
        ],
        embedding_models=list(scene.embedding_models),
    )
