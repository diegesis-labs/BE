"""반응 기록의 규칙(E7 S7.3). 형식과 동작 순서는 docs/API.md 4.8절(POST …/events)에 있다.

후보 하나에 온 반응(재생 시작, 끝까지 재생, 좋아요와 싫어요와 그 취소)을 기록한다. 경로의 id와
본문의 형식(400)은 경로가 먼저 가리며, record는 그 뒤의 판단을 아래의 순서로 한다(API.md 4.8절의
그림, ADR-077, ADR-078).

1. 대상 찾기. ReactionTargetReader.find_reaction_target에 선곡 ID와 요청한 사용자를 그대로 넘긴다.
   사용자를 빼거나 다른 값으로 바꿔 넘기지 않는다.
2. 없으면 NOT_FOUND(404). 저장소가 None으로 알리면 NOT_FOUND를 올리고 ReactionStore의 기능은
   하나도 부르지 않는다. 없는 선곡 ID와 다른 사용자의 선곡 ID를 구별하지 않는다(ADR-077).
3. 반응 행. ReactionStore.add_event에 선곡 ID, 반응의 종류, 위치를 넘긴다. 종류와 관계없이 언제나
   부른다.
4. 상태. 종류에 따라 아래의 기능 하나를 (사용자, 찾은 대상)으로 한 번 부른다(API.md 4.8절의 표).
   started와 completed는 상태를 바꾸지 않는다. liked는 add_like, unliked는 remove_like, disliked는
   add_dislike, undisliked는 remove_dislike다. 좋아요가 싫어요를, 싫어요가 좋아요를 지우지 않는다
   (D-75). 분기는 여섯 값을 빠짐없이 다루며, 값이 늘면 pyright가 빠진 값을 알린다.
5. 로그. 3과 4가 끝나면 한 줄을 남긴다. 사용자 ID, 선곡 ID, 반응의 종류, 위치다. 대상의 곡 ID,
   구간 ID, 지정 곡의 곡 ID, 곡의 제목은 로그에도 예외의 문구에도 남기지 않는다(E7 "못 박을 것").

지키는 것:

- 포트 둘(ReactionTargetReader, ReactionStore)에만 기댄다. app/에서는 app/core/만 import하며,
  SQLAlchemy, FastAPI, 다른 기능 폴더, app/adapters/, 이 폴더의 repository와 models를 모른다. 가짜
  포트로 데이터베이스 없이 시험하기 위해서다(ARCHITECTURE.md 8절, ADR-078).
- 저장소의 예외를 잡지 않는다. 반응 행이나 상태의 변경이 실패하면 예외가 그대로 올라가고, 요청의
  트랜잭션이 함께 되돌린다. 그래서 상태를 바꾸지 못했는데 반응 행만 남거나 204로 응답하는 일이
  없다. 커밋이나 되돌리기를 하지 않는다. 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다(ADR-072).
- 상태를 담아 두지 않는다. 직전의 반응을 기억해 같은 반응을 건너뛰거나 순서를 검사하지 않는다.
  started 없는 completed, 같은 반응의 반복, 지난 후보 목록의 반응을 모두 받는다(API.md 4.8절,
  D-46). 서버는 여러 프로세스로 돌 수 있다.
- 대상의 모양을 보고 가르지 않는다. 곡, 구간, 쌍이 있는지, 뽑힌 이유가 무엇인지 보지 않고 찾은 대상
  객체를 고치거나 새로 만들지 않고 그대로 넘긴다. 곡도 구간도 쌍도 없는 대상(형식에 맞지 않는
  저장값)도 그대로 넘기며, 문장을 보낼지는 저장소가 정한다(ADR-078).
- 스트리밍 서비스의 이름을 모른다. 지정 곡의 쌍을 값으로만 넘기며, 서비스에 따라 거르거나 바꾸지
  않고 등록표를 쓰지 않는다(ADR-075).
"""

import logging
from dataclasses import dataclass
from typing import assert_never
from uuid import UUID

from app.core.errors import NOT_FOUND
from app.core.ports import ReactionStore, ReactionTarget, ReactionTargetReader, ReactionType

logger = logging.getLogger(__name__)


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
        target = await self._targets.find_reaction_target(recommendation_id, user_id)
        if target is None:
            raise NOT_FOUND.error()
        await self._store.add_event(recommendation_id, reaction.type, reaction.position_ms)
        await self._change_state(user_id, target, reaction.type)
        logger.info(
            "반응 기록: 사용자 %s, 선곡 %s, 반응 %s, 위치 %d",
            user_id,
            recommendation_id,
            reaction.type,
            reaction.position_ms,
        )

    async def _change_state(
        self, user_id: UUID, target: ReactionTarget, reaction_type: ReactionType
    ) -> None:
        """반응의 종류에 맞는 상태의 기능 하나를 찾은 대상 그대로 부른다(API.md 4.8절의 표)."""
        match reaction_type:
            case "started" | "completed":
                return
            case "liked":
                await self._store.add_like(user_id, target)
            case "unliked":
                await self._store.remove_like(user_id, target)
            case "disliked":
                await self._store.add_dislike(user_id, target)
            case "undisliked":
                await self._store.remove_dislike(user_id, target)
            case _:
                assert_never(reaction_type)
