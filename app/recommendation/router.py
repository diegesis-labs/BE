"""위치 알림의 경로(docs/API.md 4.7절의 POST /api/books/{book_id}/position, E6 S6.4).

곡을 어떻게 할지(keep인지, 어떤 후보를 낼지)는 service(app/recommendation/service.py)가 정한다.
경로는 관문을 통과한 요청의 책 ID와 본문을 service에 넘기고, 돌려받은 결과를 응답의 형식
(app/recommendation/schemas.py)으로 바꾸기만 한다. 이 모듈이 지키는 것은 다음과 같다.

- 사용자 관문(require_user)을 라우터의 dependencies로 건다. FastAPI는 경로의 dependencies를 경로
  함수의 매개변수보다 먼저 풀므로, 관문을 통과하지 못한 요청은 저장소도 음원 저장소도 부르지 않고,
  쿠키 없이 없는 책을 부르면 404가 아니라 401이다. 관문은 역할을 보지 않으므로 user와 admin이 같은
  응답을 받는다(API.md 2.2절). 상태를 바꾸는 요청이므로 관문보다 앞에서 출처 확인을 거친다(API.md
  2.4절, app/core/origin.py). 이 경로에 따로 걸지 않는다.
- JSON 본문은 경로 함수의 매개변수로 선언하지 않고 공통 층의 json_body(PositionRequest)를 의존성으로
  받는다. 본문을 매개변수로 받으면 FastAPI가 관문보다 먼저 본문을 해석해, 로그인하지 않은 요청의
  깨진 JSON에 401이 아니라 400이 나가기 때문이다(ADR-076). 요청 본문과 그 400은 json_body_openapi가
  문서에 싣는다.
- 검증은 형식(400), 책과 챕터(404), 범위(400)의 순서다(ADR-072). 형식은 json_body가, 나머지는
  service.notify가 가린다. 경로는 본문의 네 값을 PositionNotice에 받은 그대로 담아 쿠키의 사용자의
  ID와 함께 넘기기만 하며, 책을 찾거나 범위를 검사하지 않는다. 범위 위반의 400은 형식의 400과 같은
  응답이므로 문서에 따로 적지 않는다. service가 올리는 NOT_FOUND는 raises로 적는다(ADR-052).
- book_id는 제약 없는 문자열로 받고 형식을 검사하지 않는다. 형식에 맞지 않는 값도 그런 책이 없는
  것이며 404다(ADR-054).
- 사용자의 ID는 require_user로 받는다. 라우터의 dependencies에 건 관문과 같은 함수이므로 FastAPI가
  한 요청에서 한 번만 푼다. 본문이나 주소에서 받지 않는다.
- service는 get_position_service가 요청마다 만든다. 저장소 포트 넷의 구현체는 네 폴더의 저장소를
  내주는 의존성 함수(get_books_repository, get_music_repository, get_recommendation_repository,
  후보의 좋아요와 싫어요 상태를 읽는 get_playback_repository)로 받고(ADR-033, ADR-070, ADR-078),
  음원 저장소는 앱에 넣어 둔 것을 get_object_storage로 받는다(ADR-066). 네 저장소의 세션은 요청의
  세션 하나다. 어댑터를 import하지 않는다. app/recommendation/에서 app.playback을 import하는 파일은
  이 경로 파일 하나다. 테스트는 app.dependency_overrides로 저장소나 음원 저장소, 또는
  get_position_service를 바꾼다.
- 기본 임베딩 모델(DEFAULT_EMBEDDING_MODEL)과 임베딩 후보의 수(RECOMMENDATION_TOP_K)는 service를
  만들 때마다 설정에서 읽어 넘긴다. 모듈이나 앱에 담아 두지 않으며, 모듈의 import와 create_app()은
  설정을 읽지 않는다(tests/test_main.py).
- keep의 본문은 action 하나뿐이고, play의 후보는 service가 돌려준 순서 그대로 담는다. track의
  liked와 disliked는 service가 채운 값을 그대로 담는다. track의 스트리밍 서비스 필드는 등록표의
  fields_from_refs로 채운다(ADR-075). 서비스의 이름을 이 모듈에 적지 않으며, 쌍의 첫 값을 꺼내
  담지 않는다. 값이 없는 필드는 빼지 않고 null로 담는다(API.md 4.7절, ADR-069).
- 데이터베이스에 쓰는 테이블은 recommendations 하나다. play일 때 service가 새 후보 목록의 선곡
  기록을 넣는다. likes와 dislikes는 후보의 표시를 채우려고 읽기만 한다(ADR-078). 읽은
  위치(reading_progress)는 저장하지 않는다. 읽은 위치는 PUT /api/books/{book_id}/last-position이
  따로 저장한다(app/books/router.py, ADR-072). 경로는 커밋하지 않고 세션을 열지 않는다. 요청의
  세션(get_db_session)이 경로 함수가 끝난 뒤 커밋하고, 예외가 나면 되돌린다.
- service가 올린 예외를 잡지 않는다. 음원 주소의 서명이나 선곡 기록의 저장이 실패하면 앱 전체의
  처리기가 500 INTERNAL_ERROR로 답하고, 저장한 것은 되돌려진다.
- 로그는 service가 남긴다. 경로는 로그를 남기지 않는다. 서명된 음원 주소와 곡의 제목을 로그에 남기지
  않기 위해서다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.books.repository import BooksRepository, get_books_repository
from app.core.config import get_settings
from app.core.errors import NOT_FOUND, raises
from app.core.gate import CurrentUser, require_user
from app.core.json_body import json_body, json_body_openapi
from app.core.ports import ObjectStorage
from app.core.storage import get_object_storage
from app.core.streaming import fields_from_refs
from app.music.repository import MusicRepository, get_music_repository
from app.playback.repository import PlaybackRepository, get_playback_repository
from app.recommendation.repository import (
    RecommendationRepository,
    get_recommendation_repository,
)
from app.recommendation.schemas import (
    KeepResponse,
    PlayResponse,
    PositionCandidate,
    PositionRequest,
    PositionResponse,
    PositionSegment,
    PositionTrack,
)
from app.recommendation.service import Candidate, Keep, PositionNotice, PositionService

router = APIRouter(
    prefix="/api/books", tags=["recommendation"], dependencies=[Depends(require_user)]
)


def get_position_service(
    scenes: Annotated[BooksRepository, Depends(get_books_repository)],
    search: Annotated[MusicRepository, Depends(get_music_repository)],
    store: Annotated[RecommendationRepository, Depends(get_recommendation_repository)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
    reactions: Annotated[PlaybackRepository, Depends(get_playback_repository)],
) -> PositionService:
    """위치 알림 service. FastAPI 의존성이다.

    요청의 책 저장소, 음악 저장소, 선곡 기록 저장소, 반응 기록 저장소(후보의 좋아요와 싫어요 상태를
    읽는 곳)와 앱의 음원 저장소, 이 요청에서 읽은 DEFAULT_EMBEDDING_MODEL과 RECOMMENDATION_TOP_K로
    만든다. 네 저장소의 세션은 요청의 세션 하나이며, 첫 질의를 보낼 때 데이터베이스에
    접속한다(get_db_session). 음원 저장소는 만들 때 네트워크에 닿지 않는다(app/core/storage.py).
    """
    settings = get_settings()
    return PositionService(
        scenes=scenes,
        search=search,
        store=store,
        storage=storage,
        reactions=reactions,
        default_embedding_model=settings.default_embedding_model,
        top_k=settings.recommendation_top_k,
    )


PositionServiceDependency = Annotated[PositionService, Depends(get_position_service)]


@router.post("/{book_id}/position", openapi_extra=json_body_openapi(PositionRequest))
@raises(NOT_FOUND)
async def notify_position(
    book_id: str,
    body: Annotated[PositionRequest, Depends(json_body(PositionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: PositionServiceDependency,
) -> PositionResponse:
    """보이는 범위를 받아, 지금 곡을 그대로 둘지(keep) 새 후보 목록을 낼지(play)를 답한다."""
    result = await service.notify(
        book_id,
        user.id,
        PositionNotice(
            chapter_no=body.chapter_no,
            first_sentence_idx=body.first_sentence_idx,
            last_sentence_idx=body.last_sentence_idx,
            current_recommendation_id=body.current_recommendation_id,
        ),
    )
    if isinstance(result, Keep):
        return KeepResponse(action="keep")
    return PlayResponse(
        action="play", candidates=[_candidate(candidate) for candidate in result.candidates]
    )


def _candidate(candidate: Candidate) -> PositionCandidate:
    """service의 후보 하나를 응답의 후보로 바꾼다."""
    segment = candidate.segment
    track = PositionTrack.model_validate(
        {
            "id": candidate.track_id,
            "title": candidate.title,
            "artist": candidate.artist,
            "audio_url": candidate.audio_url,
            "audio_url_expires_at": candidate.audio_url_expires_at,
            "duration_ms": candidate.duration_ms,
            "segment": None
            if segment is None
            else PositionSegment(start_ms=segment.start_ms, end_ms=segment.end_ms),
            "license": candidate.license,
            "attribution": candidate.attribution,
            "liked": candidate.liked,
            "disliked": candidate.disliked,
            **fields_from_refs(candidate.refs),
        }
    )
    return PositionCandidate(
        recommendation_id=candidate.recommendation_id,
        selection_reason=candidate.selection_reason,
        track=track,
    )
