"""반응 기록(playback_events)을 더하고, 좋아요(likes)와 싫어요(dislikes)의 상태를 바꾸고 읽는
repository.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역에, 포트의 약속은 app/core/ports.py의 ReactionStore와
ReactionStateReader에 있다.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import DbSession
from app.core.ports import ReactionStates, ReactionTarget, ReactionType, StreamingTrackRef


class PlaybackRepository:
    """ReactionStore와 ReactionStateReader(app/core/ports.py)를 구조적으로 만족한다."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None:
        raise NotImplementedError

    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None:
        raise NotImplementedError

    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None:
        raise NotImplementedError

    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        raise NotImplementedError

    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        raise NotImplementedError

    async def find_reaction_states(
        self,
        user_id: UUID,
        *,
        track_ids: Sequence[str],
        segment_ids: Sequence[UUID],
        refs: Sequence[StreamingTrackRef],
    ) -> ReactionStates:
        raise NotImplementedError


def get_playback_repository(session: DbSession) -> PlaybackRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return PlaybackRepository(session)
