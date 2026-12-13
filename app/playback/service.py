"""반응 기록의 규칙(E7 S7.3). 형식과 동작 순서는 docs/API.md 4.8절(POST …/events)에 있다.

구현 전의 자리다. record의 몸통은 다음 커밋에서 채운다.
"""

from dataclasses import dataclass
from uuid import UUID

from app.core.ports import ReactionStore, ReactionTargetReader, ReactionType


@dataclass(frozen=True)
class Reaction:
    """반응 하나. 형식은 경로가 이미 검사했다."""

    type: ReactionType
    position_ms: int


class ReactionService:
    def __init__(self, *, targets: ReactionTargetReader, store: ReactionStore) -> None:
        self._targets = targets
        self._store = store

    async def record(self, recommendation_id: UUID, user_id: UUID, reaction: Reaction) -> None:
        """user_id의 사용자가 recommendation_id의 후보에 보낸 반응을 기록한다.

        그 사용자의 그런 선곡 기록이 없으면 NOT_FOUND를 올린다.
        """
        raise NotImplementedError
