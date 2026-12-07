"""관리자용 적재된 음악 조회의 세 경로(docs/API.md 4.12절, E5 S5.6).

무엇을 읽고 언제 없다고 할지, 서명된 주소를 언제 발급할지는 service(app/admin/tracks_service.py)가
정한다. 경로는 관문을 통과한 요청의 쿼리와 경로 매개변수를 검사해 service에 넘기고, 돌려받은
레코드를 응답의 형식(app/admin/tracks_schemas.py)으로 바꾸기만 한다. 순서를 다시 정하거나, 구간을
고르거나, 수를 세지 않는다. 그것은 저장소가 끝낸 일이다. 이 모듈이 지키는 것은 다음과 같다.

- 세 경로 모두 관리자 관문(require_admin)을 라우터의 dependencies로 건다. FastAPI는 경로의
  dependencies를 경로 함수의 매개변수보다 먼저 풀고, 쿼리와 경로 매개변수는 의존성을 모두 푼 뒤에
  검증한다. 그래서 관리자가 아닌 사람의 요청은 곡을 읽지 않고 주소를 발급하지 않으며, 없는 곡을
  조회해도 404가 아니라 401이나 403이고, limit=0이나 versions/abc를 보내도 400이 아니라 403이다.
  관리자가 아닌 사람이 곡이 있는지 없는지를 응답으로 알 수 없어야 하기 때문이다.
- 목록의 쿼리는 FastAPI가 검증한다. limit은 1 이상 200 이하(기본값 50), offset은 0 이상(기본값 0),
  sort는 id와 recent 가운데 하나(기본값 id)이며, 어긋나면 고쳐 받지 않고 400 VALIDATION_ERROR다
  (공통 에러 처리가 FastAPI의 422를 바꾼다). 이 범위는 OpenAPI 문서에도 그대로 실린다.
- q는 받은 값 그대로의 길이로 100자를 검사한 뒤에(400의 field는 q) 앞뒤 공백을 뗀다. 뗀 뒤 빈
  값이면 찾지 않은 것(query=None)으로 넘기고, 가운데의 공백은 그대로 둔다(_search_text).
- track_id는 제약 없는 문자열로 받고 형식을 검사하지 않는다. 형식에 맞지 않는 값도 그런 곡이 없는
  것이며 404다(ADR-054). 제약이 없으므로 곡 하나의 경로의 OpenAPI 문서에는 400이 실리지 않는다
  (ADR-057).
- version_no는 공통 층의 PathInt로 받고 범위 제약을 걸지 않는다. 정수가 아닌 표기만
  400 VALIDATION_ERROR이고, 0, 음수, 아주 큰 수는 저장소가 없다고 알려 404다(ADR-054, ADR-058).
- service가 올리는 NOT_FOUND는 그 service를 부르는 경로 함수에 raises로 적는다(ADR-052). 곡 목록은
  없다고 알리지 않으므로 적지 않는다.
- 서명된 음원 주소는 곡 하나의 응답에만 담는다. service가 돌려준 주소를 글자 하나도 고치지 않고
  담고, 만료 시각도 service가 돌려준 값이다. 주소를 로그에 남기거나 담아 두지 않는다(ADR-063).
- 응답의 어디에도 벡터의 값을 담지 않는다. 구간의 embedding_models는 모델 이름의 목록이다
  (ADR-063). 구간의 id는 묶음의 구간 ID(InspectedSegment.external_id)다.
- 곡 읽기는 app/music/의 의존성 함수 get_music_repository로, 음원 저장소는 공통 층의 의존성
  get_object_storage로 받는다(ADR-033, ADR-066). app/admin/에서 app/music/을 가져오는 것은 이
  파일과 묶음 적재의 router.py가 가져오는 그 의존성뿐이다. 테스트는 app.dependency_overrides로
  가짜를 끼운다. 어댑터를 import하지 않는다.
- 데이터베이스에 쓰지 않는다. 읽기만 한다.
- 설정은 요청을 받았을 때 관문과 음원 저장소의 의존성이 읽는다. 모듈의 import와 create_app()은
  설정을 읽지 않는다(tests/test_main.py).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.admin.tracks_schemas import (
    AdminTrackEmbeddingModel,
    AdminTrackListItem,
    AdminTrackListResponse,
    AdminTrackResponse,
    AdminTrackSegment,
    AdminTrackVersionItem,
    AdminTrackVersionResponse,
)
from app.admin.tracks_service import TrackInspectionService
from app.core.errors import NOT_FOUND, raises
from app.core.gate import require_admin
from app.core.ports import InspectedSegment, ObjectStorage, TrackSort
from app.core.schemas import PathInt
from app.core.storage import get_object_storage
from app.music.repository import MusicRepository, get_music_repository

router = APIRouter(
    prefix="/api/admin/tracks", tags=["admin"], dependencies=[Depends(require_admin)]
)

# 목록의 쿼리(API.md 4.12절).
_LIMIT_DEFAULT = 50
_LIMIT_MAX = 200
_SEARCH_TEXT_MAX_LENGTH = 100


def get_track_inspection_service(
    inspector: Annotated[MusicRepository, Depends(get_music_repository)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
) -> TrackInspectionService:
    """요청의 음악 저장소와 앱의 음원 저장소로 만든 관리자용 곡 조회 service. FastAPI 의존성이다.

    저장소의 세션은 첫 질의를 보낼 때 데이터베이스에 접속한다(get_db_session). 음원 저장소를 만드는
    일은 실패하지 않으며, R2의 설정값이 비어 있으면 주소를 발급할 때 실패한다(ADR-064).
    """
    return TrackInspectionService(inspector=inspector, storage=storage)


TrackInspectionServiceDependency = Annotated[
    TrackInspectionService, Depends(get_track_inspection_service)
]


@router.get("")
async def list_tracks(
    service: TrackInspectionServiceDependency,
    limit: Annotated[int, Query(ge=1, le=_LIMIT_MAX)] = _LIMIT_DEFAULT,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort: Annotated[TrackSort, Query()] = "id",
    q: Annotated[str | None, Query(max_length=_SEARCH_TEXT_MAX_LENGTH)] = None,
) -> AdminTrackListResponse:
    """찾을 말에 맞는 곡의 한 쪽과 그 전체의 수. 곡이 없으면 tracks는 빈 목록이다."""
    page = await service.list_tracks(limit=limit, offset=offset, sort=sort, query=_search_text(q))
    return AdminTrackListResponse(
        total_count=page.total_count,
        tracks=[
            AdminTrackListItem(
                id=entry.id,
                title=entry.title,
                artist=entry.artist,
                duration_ms=entry.duration_ms,
                license=entry.license,
                is_excluded=entry.is_excluded,
                current_version_no=entry.current_version_no,
                version_count=entry.version_count,
                segment_count=entry.segment_count,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )
            for entry in page.tracks
        ],
    )


@router.get("/{track_id}")
@raises(NOT_FOUND)
async def get_track(track_id: str, service: TrackInspectionServiceDependency) -> AdminTrackResponse:
    """곡 하나의 정보, 버전의 목록, 새로 발급한 서명된 음원 주소. 버전은 번호가 큰 것부터다."""
    found = await service.get_track(track_id)
    track = found.track
    return AdminTrackResponse(
        id=track.id,
        title=track.title,
        artist=track.artist,
        duration_ms=track.duration_ms,
        license=track.license,
        attribution=track.attribution,
        storage_key=track.storage_key,
        is_excluded=track.is_excluded,
        audio_url=found.audio.url,
        audio_url_expires_at=found.audio.expires_at,
        created_at=track.created_at,
        updated_at=track.updated_at,
        versions=[
            AdminTrackVersionItem(
                version_no=version.version_no,
                is_current=version.is_current,
                created_at=version.created_at,
                segment_count=version.segment_count,
            )
            for version in track.versions
        ],
    )


@router.get("/{track_id}/versions/{version_no}")
@raises(NOT_FOUND)
async def get_version(
    track_id: str, version_no: PathInt, service: TrackInspectionServiceDependency
) -> AdminTrackVersionResponse:
    """버전 하나에 저장된 구간과, 임베딩 모델마다 벡터가 저장된 구간의 수."""
    version = await service.get_version(track_id, version_no)
    return AdminTrackVersionResponse(
        track_id=version.track_id,
        version_no=version.version_no,
        is_current=version.is_current,
        created_at=version.created_at,
        segment_count=version.segment_count,
        embedding_models=[
            AdminTrackEmbeddingModel(
                name=model.name, dim=model.dim, segment_count=model.segment_count
            )
            for model in version.embedding_models
        ],
        segments=[_segment(segment) for segment in version.segments],
    )


def _search_text(q: str | None) -> str | None:
    """받은 q의 앞뒤 공백을 뗀 찾을 말. 보내지 않았거나 공백을 떼고 나서 비면 None(찾지 않음)이다.

    길이(100자)는 FastAPI가 받은 값 그대로 이미 검사했다. 가운데의 공백은 떼지 않는다.
    """
    if q is None:
        return None
    return q.strip() or None


def _segment(segment: InspectedSegment) -> AdminTrackSegment:
    """저장소가 읽은 구간을 응답의 구간으로 담는다. id는 묶음의 구간 ID이고, None은 null로 둔다."""
    return AdminTrackSegment(
        id=segment.external_id,
        start_ms=segment.start_ms,
        end_ms=segment.end_ms,
        valence=segment.valence,
        arousal=segment.arousal,
        tags=None if segment.tags is None else list(segment.tags),
        gems=None if segment.gems is None else list(segment.gems),
        embedding_models=list(segment.embedding_models),
    )
