"""위치 알림의 규칙(E6 S6.4). 형식과 동작 순서는 docs/API.md 4.7절(POST …/position)에 있다."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.core.ports import (
    ObjectStorage,
    RecommendationStore,
    SceneReader,
    StreamingTrackRef,
    VectorSearch,
)


@dataclass(frozen=True)
class PositionNotice:
    chapter_no: int
    first_sentence_idx: int
    last_sentence_idx: int
    current_recommendation_id: UUID | None


@dataclass(frozen=True)
class CandidateSegment:
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Candidate:
    recommendation_id: UUID
    selection_reason: Literal["designated", "embedding"]
    track_id: str | None
    title: str
    artist: str | None
    refs: tuple[StreamingTrackRef, ...]
    audio_url: str | None
    audio_url_expires_at: datetime | None
    duration_ms: int | None
    segment: CandidateSegment | None
    license: str | None
    attribution: str | None
    liked: bool


@dataclass(frozen=True)
class Keep:
    pass


@dataclass(frozen=True)
class Play:
    candidates: tuple[Candidate, ...]


PositionResult = Keep | Play


class PositionService:
    def __init__(
        self,
        *,
        scenes: SceneReader,
        search: VectorSearch,
        store: RecommendationStore,
        storage: ObjectStorage,
        default_embedding_model: str,
        top_k: int,
    ) -> None:
        self._scenes = scenes
        self._search = search
        self._store = store
        self._storage = storage
        self._default_embedding_model = default_embedding_model
        self._top_k = top_k

    async def notify(self, book_id: str, user_id: UUID, notice: PositionNotice) -> PositionResult:
        raise NotImplementedError
