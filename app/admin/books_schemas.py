"""관리자용 적재된 책 조회의 응답 형식(docs/API.md 4.11절, E4 S4.5).

- 필드의 이름과 타입은 계약의 예시 그대로이며, 계약에 없는 필드를 두지 않는다. 벡터의 값은 담지
  않는다. 장면의 embedding_models는 모델 이름의 목록이다(ADR-053).
- author, 평가 라벨 네 필드(valence, arousal, tags, gems), 언급된 곡의 artist와 spotify_track_id는
  값이 없으면 필드를 빼지 않고 null로 담는다. 그래서 어느 필드에도 기본값을 두지 않는다. 기본값이
  있으면 OpenAPI 문서에서 없어도 되는 필드가 되어, 프론트엔드가 문서로 만든 타입에서 undefined가 될
  수 있기 때문이다. mentioned_tracks, scenes, embedding_models는 없으면 빈 목록이다.
- 시각은 app/core/schemas.py의 UtcDateTime으로 담는다. UTC의 초 단위이며 Z로 끝난다(ADR-055).
- 챕터 본문의 문단과 문장은 app/core/schemas.py의 Paragraph를 쓰고, 여기에 다시 선언하지 않는다.
  독자용 챕터 본문과 같은 타입이다(ADR-059). app/books/schemas.py에서 가져오지 않는다(ADR-056).
- 클래스 이름은 Admin으로 시작해 다른 폴더의 응답 형식과 겹치지 않게 둔다. 이름이 겹치면
  FastAPI가 OpenAPI 문서의 타입 이름에 모듈 경로(app__...)를 붙인다.
- 선언만 둔다. 판정하는 로직을 넣지 않는다.
"""

from pydantic import BaseModel

from app.core.schemas import Paragraph, UtcDateTime


class AdminBookListItem(BaseModel):
    """관리자용 책 목록의 항목.

    current_version_no는 독자에게 보이는 버전의 번호이고, version_count는 저장된 버전의 수다.
    created_at은 처음 적재한 시각, updated_at은 마지막으로 적재한 시각이다.
    """

    id: str
    title: str
    author: str | None
    language: str
    current_version_no: int
    version_count: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class AdminBookListResponse(BaseModel):
    """GET /api/admin/books의 200 응답. 책은 처음 적재한 순서이며, 없으면 빈 목록이다."""

    books: list[AdminBookListItem]


class AdminBookVersionItem(BaseModel):
    """책의 버전 하나. created_at은 그 버전을 적재한 시각이다."""

    version_no: int
    is_current: bool
    created_at: UtcDateTime


class AdminBookResponse(BaseModel):
    """GET /api/admin/books/{book_id}의 200 응답. versions는 번호가 큰 버전부터다.

    책 정보는 어느 버전을 보든 마지막으로 적재한 값이다(ADR-047).
    """

    id: str
    title: str
    author: str | None
    language: str
    created_at: UtcDateTime
    updated_at: UtcDateTime
    versions: list[AdminBookVersionItem]


class AdminVersionChapterItem(BaseModel):
    """버전 요약의 챕터 하나. scene_count는 그 챕터에 걸친 장면의 수다."""

    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    scene_count: int


class AdminVersionEmbeddingModel(BaseModel):
    """그 버전의 장면 벡터가 저장된 모델 하나. scene_count는 그 모델의 벡터가 있는 장면의 수다."""

    name: str
    dim: int
    scene_count: int


class AdminVersionResponse(BaseModel):
    """GET /api/admin/books/{book_id}/versions/{version_no}의 200 응답.

    chapters는 번호순이고, embedding_models는 모델 이름의 오름차순이다.
    """

    book_id: str
    version_no: int
    is_current: bool
    created_at: UtcDateTime
    chapter_count: int
    sentence_count: int
    scene_count: int
    chapters: list[AdminVersionChapterItem]
    embedding_models: list[AdminVersionEmbeddingModel]


class AdminMentionedTrack(BaseModel):
    """장면의 본문에 언급된 곡 하나. 아티스트가 없으면 artist는 null이다.

    spotify_track_id는 그 곡의 Spotify 트랙 ID이며, 없으면 null이다. 필드의 이름은 여기에 적어
    선언하고, 값은 등록표(app/core/streaming.py)로 쌍에서 꺼낸다(ADR-068, ADR-075).
    """

    title: str
    artist: str | None
    spotify_track_id: str | None


class AdminScene(BaseModel):
    """챕터에 걸친 장면 하나.

    id는 묶음의 장면 ID다. 범위는 저장된 값 그대로이며 챕터에 맞춰 자르지 않는다. embedding_models는
    그 장면의 벡터가 저장된 모델의 이름이며 이름의 오름차순이다.
    """

    id: str
    start_sentence_idx: int
    end_sentence_idx: int
    caption: str
    valence: float | None
    arousal: float | None
    tags: list[str] | None
    gems: list[str] | None
    mentioned_tracks: list[AdminMentionedTrack]
    embedding_models: list[str]


class AdminChapterResponse(BaseModel):
    """GET /api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}의 200 응답.

    scenes는 시작 문장의 순서이며, 걸친 장면이 없으면 빈 목록이다.
    """

    book_id: str
    version_no: int
    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    paragraphs: list[Paragraph]
    scenes: list[AdminScene]
