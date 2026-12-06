"""관리자용 적재된 음악 조회의 응답 형식(docs/API.md 4.12절, E5 S5.6).

- 필드의 이름과 타입은 계약의 예시 그대로이며, 계약에 없는 필드를 두지 않는다. 벡터의 값과 구간의
  UUID는 담지 않는다. 구간의 embedding_models는 모델 이름의 목록이다(ADR-063).
- 서명된 음원 주소(audio_url)와 그 만료 시각은 곡 하나의 응답에만 있다. 목록과 버전의 응답에는
  없다(ADR-063).
- 평가 라벨 네 필드(valence, arousal, tags, gems)는 값이 없으면 필드를 빼지 않고 null로 담는다.
  그래서 어느 필드에도 기본값을 두지 않는다. 기본값이 있으면 OpenAPI 문서에서 없어도 되는 필드가
  되어, 프론트엔드가 문서로 만든 타입에서 undefined가 될 수 있기 때문이다. tracks, versions,
  segments, embedding_models는 없으면 빈 목록이다.
- 시각은 app/core/schemas.py의 UtcDateTime으로 담는다. UTC의 초 단위이며 Z로 끝난다(ADR-055).
- 클래스 이름은 AdminTrack으로 시작해 다른 폴더의 응답 형식과 겹치지 않게 둔다. 이름이 겹치면
  FastAPI가 OpenAPI 문서의 타입 이름에 모듈 경로(app__...)를 붙인다.
- 선언만 둔다. 판정하는 로직을 넣지 않는다.
"""

from pydantic import BaseModel

from app.core.schemas import UtcDateTime


class AdminTrackListItem(BaseModel):
    """관리자용 곡 목록의 항목.

    current_version_no는 검색에 쓰이는 최신 버전의 번호이고, version_count는 저장된 버전의 수다.
    segment_count는 최신 버전의 구간 수다. created_at은 처음 적재한 시각, updated_at은 마지막으로
    적재한 시각이다.
    """

    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    is_excluded: bool
    current_version_no: int
    version_count: int
    segment_count: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class AdminTrackListResponse(BaseModel):
    """GET /api/admin/tracks의 200 응답.

    total_count는 찾을 말에 맞는 곡 전체의 수이며 limit과 offset과 상관없다. tracks는 그 가운데 한
    쪽이며, 없으면 빈 목록이다.
    """

    total_count: int
    tracks: list[AdminTrackListItem]


class AdminTrackVersionItem(BaseModel):
    """곡의 버전 하나. created_at은 그 버전을 적재한 시각, segment_count는 그 버전의 구간 수다."""

    version_no: int
    is_current: bool
    created_at: UtcDateTime
    segment_count: int


class AdminTrackResponse(BaseModel):
    """GET /api/admin/tracks/{track_id}의 200 응답. versions는 번호가 큰 버전부터다.

    곡 정보는 어느 버전을 보든 마지막으로 적재한 값이다(ADR-060). audio_url은 요청할 때마다 새로
    발급한 서명된 음원 주소이고, audio_url_expires_at은 그 주소가 만료되는 시각이다(API.md 4.7절).
    """

    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    storage_key: str
    is_excluded: bool
    audio_url: str
    audio_url_expires_at: UtcDateTime
    created_at: UtcDateTime
    updated_at: UtcDateTime
    versions: list[AdminTrackVersionItem]


class AdminTrackEmbeddingModel(BaseModel):
    """그 버전의 구간 벡터가 저장된 모델 하나. segment_count는 그 모델의 벡터가 있는 구간의 수다."""

    name: str
    dim: int
    segment_count: int


class AdminTrackSegment(BaseModel):
    """버전에 저장된 구간 하나.

    id는 묶음의 구간 ID다. 평가 라벨은 묶음에 담지 않았으면 null이다. embedding_models는 그 구간의
    벡터가 저장된 모델의 이름이며 이름의 오름차순이다.
    """

    id: str
    start_ms: int
    end_ms: int
    valence: float | None
    arousal: float | None
    tags: list[str] | None
    gems: list[str] | None
    embedding_models: list[str]


class AdminTrackVersionResponse(BaseModel):
    """GET /api/admin/tracks/{track_id}/versions/{version_no}의 200 응답.

    segments는 시작 위치의 순서이고 같으면 구간 ID의 순서다. embedding_models는 모델 이름의
    오름차순이다. 구간이 없는 버전은 두 목록이 비어 있다.
    """

    track_id: str
    version_no: int
    is_current: bool
    created_at: UtcDateTime
    segment_count: int
    embedding_models: list[AdminTrackEmbeddingModel]
    segments: list[AdminTrackSegment]
