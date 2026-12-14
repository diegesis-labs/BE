"""반응 기록(playback_events)을 더하고, 좋아요(likes)와 싫어요(dislikes)의 상태를 바꾸고 읽는
repository.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역("반응 기록", "좋아요와 싫어요")에, 포트의 약속은
app/core/ports.py의 ReactionStore와 ReactionStateReader에 있다. 테이블과 멱등한 상태 변경을 그렇게
정한 이유는 docs/ADR.md의 ADR-077에, 이 저장소를 두는 곳과 문장의 수는 ADR-078에, 쌍을 담는 방식은
ADR-075에 있다. 이 저장소는 두 포트를 함께 만족하며, 반응 기록의 경로(app/playback/router.py)는
ReactionStore로, 위치 알림의 경로(app/recommendation/router.py)는 ReactionStateReader로 이 모듈의
의존성 함수(get_playback_repository)를 써서 넣는다(ADR-078). 이 모듈이 지키는 것은 다음과 같다.

- 커밋하지 않는다. commit, rollback, begin을 부르지 않는다. 트랜잭션의 경계는
  get_db_session(app/core/database.py)이 정한다. 같은 요청에서 더한 반응의 행과 바꾼 상태가 함께
  저장되거나 함께 저장되지 않아야 하기 때문이다(ADR-072, ADR-078).
- 반응을 더하는 기능(add_event)은 playback_events에 넣는 INSERT 한 문장이다. 받은 선곡 ID, 종류,
  위치를 그대로 넣고, id와 created_at은 데이터베이스가 채운다. 선곡 기록이 있는지 먼저 읽지 않는다.
  대상을 찾은 뒤에 불리기 때문이다. ON CONFLICT를 쓰지 않으므로 같은 반응을 두 번 받으면 두 행이다.
- playback_events를 고치거나 지우는 문장은 이 모듈에 없고, 이 테이블을 읽지도 않는다. 이 테이블은
  평가 자료의 원본이다(ADR-077).
- 좋아요의 대상은 곡(track_id)과 쌍이고, 싫어요의 대상은 구간(segment_id)과 쌍이다. 좋아요의 두
  기능은 대상의 segment_id를, 싫어요의 두 기능은 대상의 track_id를 보지 않는다. 그래서 같은 곡의
  다른 구간에 누른 좋아요는 같은 행이고, 싫어요는 구간마다 다른 행이다(ADR-022).
- 상태를 넣는 기능은 INSERT … ON CONFLICT DO NOTHING 한 문장이다. 곡(또는 구간)이 있으면 그 행 하나,
  쌍마다 행 하나를 한 문장에 넣는다. 충돌 대상을 적지 않는다. 한 테이블에 유니크가 둘(곡이나 구간의
  것, 쌍의 것)이므로, 한 유니크로 좁히면 다른 유니크의 충돌이 오류가 된다. 행이 있는지 먼저 읽지
  않으므로, 같은 것을 두 번 넣어도, 두 트랜잭션이 함께 넣어도 오류 없이 한 행이다(ADR-077).
- 상태를 지우는 기능은 DELETE 한 문장이다. 조건은 그 사용자의 행 가운데 대상이 받은 곡(또는
  구간)이거나 받은 쌍 가운데 하나인 것이다. 없는 행을 지워도 오류가 없고, 다른 사용자의 행과 다른
  대상의 행은 지우지 않는다. 행이 있는지 먼저 읽지 않는다.
- 넣거나 지울 것이 없는 대상이면 문장을 보내지 않고 아무것도 바꾸지 않는다. 좋아요의 기능이 받은
  대상에 곡도 쌍도 없거나, 싫어요의 기능이 받은 대상에 구간도 쌍도 없는 경우다. 선곡 기록의 서비스
  열이 등록표의 형식에 맞지 않으면 대상이 빈다(ADR-078). 조건이 빈 DELETE로 그 사용자의 행을 모두
  지우거나, 빈 VALUES의 INSERT로 오류를 내지 않기 위해서다.
- 상태를 읽는 기능(find_reaction_states)은 SQL 한 문장이다. likes를 읽는 SELECT와 dislikes를 읽는
  SELECT를 UNION ALL로 잇고, 행마다 어느 테이블의 것인지 표시해 좋아요한 곡과 쌍, 싫어요한 구간과
  쌍의 네 가지를 함께 읽는다. 받은 값은 IN의 목록으로 넘기므로 문장의 수는 받은 값의 수와 테이블의
  행 수에 상관없다. 행을 잠그지 않는다.
  - 그 사용자의 행 가운데 받은 곡, 구간, 쌍인 것만 돌려준다. likes의 쌍은 liked_refs로, dislikes의
    쌍은 disliked_refs로만 간다.
  - 쌍은 읽은 두 열(streaming_service, streaming_track_id)로 만든다. 같은 서비스와 같은 곡 ID의
    쌍끼리만 맞는다.
  - 셋 가운데 일부가 빈 목록이면 그 조건을 거짓으로 둔다. 문장은 그대로 하나다. 셋이 모두 비어
    있으면 문장을 보내지 않고 빈 ReactionStates()를 돌려준다.
  - 장면, 책, 선곡 기록을 받지 않고 읽지 않는다. 상태는 장면과 관계없다(D-74).
- recommendations를 읽지 않는다. 반응의 대상은 ReactionTargetReader
  (app/recommendation/repository.py)가 찾아 service가 넘긴다(ADR-078). 이 모듈은 app/core/와 자기
  폴더의 models만 import한다.
- 서비스의 이름을 적지 않는다. 쌍을 서비스에 따라 가르거나 거르지 않고, 형식을 다시 검사하지 않는다.
  쌍의 서비스와 곡 ID를 streaming_service와 streaming_track_id에 그대로 담는다. 등록표에 없는
  서비스는 테이블의 CHECK(streaming_service_allowed)가 거부하며, 그 예외는 그대로 올라간다(ADR-075).
- 없는 곡이나 구간, 사용자를 가리키면 외래 키 위반이 그대로 올라간다. 있는지 먼저 읽지 않는다.

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Uuid,
    delete,
    false,
    insert,
    literal,
    null,
    or_,
    select,
    tuple_,
    union_all,
)
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.database import DbSession
from app.core.ports import (
    ReactionStates,
    ReactionTarget,
    ReactionType,
    StreamingService,
    StreamingTrackRef,
)
from app.playback.models import DislikeModel, LikeModel, PlaybackEventModel

# 상태를 읽는 문장에서 행이 어느 테이블의 것인지 가르는 표시.
_LIKED = "liked"
_DISLIKED = "disliked"

# 상태 테이블의 행 하나. 여러 행을 한 문장으로 넣으려면 모든 행이 같은 키를 가져야 한다.
_StateRow = dict[str, Any]


class PlaybackRepository:
    """ReactionStore와 ReactionStateReader(app/core/ports.py)를 구조적으로 만족한다.

    공개 기능은 두 포트의 여섯(add_event, add_like, remove_like, add_dislike, remove_dislike,
    find_reaction_states)뿐이다. 반응을 읽거나 고치거나 지우는 기능은 두지 않는다.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None:
        """playback_events에 받은 값 그대로 행 하나를 넣는다. INSERT 한 문장이다."""
        await self._session.execute(
            insert(PlaybackEventModel).values(
                recommendation_id=recommendation_id,
                type=reaction_type,
                position_ms=position_ms,
            )
        )

    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 곡과 쌍마다 그 사용자의 likes 행을 넣는다. 이미 있으면 그대로 둔다."""
        await self._add_states(LikeModel, "track_id", user_id, target.track_id, target.refs)

    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 곡과 쌍의 그 사용자의 likes 행을 지운다. 없으면 아무것도 하지 않는다."""
        condition = _target_condition(
            LikeModel.track_id,
            target.track_id,
            LikeModel.streaming_service,
            LikeModel.streaming_track_id,
            target.refs,
        )
        if condition is None:
            return
        await self._session.execute(
            delete(LikeModel)
            .where(LikeModel.user_id == user_id, condition)
            .execution_options(synchronize_session=False)
        )

    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 구간과 쌍마다 그 사용자의 dislikes 행을 넣는다. 이미 있으면 그대로 둔다."""
        await self._add_states(DislikeModel, "segment_id", user_id, target.segment_id, target.refs)

    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        """대상의 구간과 쌍의 그 사용자의 dislikes 행을 지운다. 없으면 아무것도 하지 않는다."""
        condition = _target_condition(
            DislikeModel.segment_id,
            target.segment_id,
            DislikeModel.streaming_service,
            DislikeModel.streaming_track_id,
            target.refs,
        )
        if condition is None:
            return
        await self._session.execute(
            delete(DislikeModel)
            .where(DislikeModel.user_id == user_id, condition)
            .execution_options(synchronize_session=False)
        )

    async def find_reaction_states(
        self,
        user_id: UUID,
        *,
        track_ids: Sequence[str],
        segment_ids: Sequence[UUID],
        refs: Sequence[StreamingTrackRef],
    ) -> ReactionStates:
        """그 사용자의 상태 가운데 받은 곡, 구간, 쌍의 것. 두 테이블을 한 문장으로 함께 읽는다."""
        tracks = list(dict.fromkeys(track_ids))
        segments = list(dict.fromkeys(segment_ids))
        pairs = list(dict.fromkeys((ref.service, ref.track_id) for ref in refs))
        if not tracks and not segments and not pairs:
            return ReactionStates()

        liked = select(
            literal(_LIKED).label("state"),
            LikeModel.track_id.label("track_id"),
            null().cast(Uuid).label("segment_id"),
            LikeModel.streaming_service.label("streaming_service"),
            LikeModel.streaming_track_id.label("streaming_track_id"),
        ).where(
            LikeModel.user_id == user_id,
            or_(
                _in(LikeModel.track_id, tracks),
                _pair_in(LikeModel.streaming_service, LikeModel.streaming_track_id, pairs),
            ),
        )
        disliked = select(
            literal(_DISLIKED).label("state"),
            null().label("track_id"),
            DislikeModel.segment_id.label("segment_id"),
            DislikeModel.streaming_service.label("streaming_service"),
            DislikeModel.streaming_track_id.label("streaming_track_id"),
        ).where(
            DislikeModel.user_id == user_id,
            or_(
                _in(DislikeModel.segment_id, segments),
                _pair_in(DislikeModel.streaming_service, DislikeModel.streaming_track_id, pairs),
            ),
        )
        result = await self._session.execute(union_all(liked, disliked))

        liked_track_ids: set[str] = set()
        liked_refs: set[StreamingTrackRef] = set()
        disliked_segment_ids: set[UUID] = set()
        disliked_refs: set[StreamingTrackRef] = set()
        for row in result:
            if row.state == _LIKED:
                if row.track_id is not None:
                    liked_track_ids.add(row.track_id)
                else:
                    liked_refs.add(_ref(row.streaming_service, row.streaming_track_id))
            elif row.segment_id is not None:
                disliked_segment_ids.add(row.segment_id)
            else:
                disliked_refs.add(_ref(row.streaming_service, row.streaming_track_id))
        return ReactionStates(
            liked_track_ids=frozenset(liked_track_ids),
            liked_refs=frozenset(liked_refs),
            disliked_segment_ids=frozenset(disliked_segment_ids),
            disliked_refs=frozenset(disliked_refs),
        )

    async def _add_states(
        self,
        model: type[LikeModel] | type[DislikeModel],
        own_column: str,
        user_id: UUID,
        own_value: object | None,
        refs: Sequence[StreamingTrackRef],
    ) -> None:
        """곡(또는 구간)의 행과 쌍마다의 행을 INSERT … ON CONFLICT DO NOTHING 한 문장으로 넣는다.

        넣을 행이 없으면 문장을 보내지 않는다. 충돌 대상을 적지 않으므로 두 유니크 가운데 어느 것에
        부딪쳐도 그 행을 넣지 않고 넘어간다.
        """
        rows: list[_StateRow] = []
        if own_value is not None:
            rows.append(
                {
                    "user_id": user_id,
                    own_column: own_value,
                    "streaming_service": None,
                    "streaming_track_id": None,
                }
            )
        rows.extend(
            {
                "user_id": user_id,
                own_column: None,
                "streaming_service": ref.service,
                "streaming_track_id": ref.track_id,
            }
            for ref in refs
        )
        if not rows:
            return
        await self._session.execute(upsert(model).values(rows).on_conflict_do_nothing())


def _target_condition(
    own_column: InstrumentedAttribute[Any],
    own_value: object | None,
    service_column: InstrumentedAttribute[str | None],
    track_id_column: InstrumentedAttribute[str | None],
    refs: Sequence[StreamingTrackRef],
) -> ColumnElement[bool] | None:
    """대상이 받은 곡(또는 구간)이거나 받은 쌍 가운데 하나인 행의 조건. 둘 다 없으면 None이다."""
    conditions: list[ColumnElement[bool]] = []
    if own_value is not None:
        conditions.append(own_column == own_value)
    if refs:
        pairs = list(dict.fromkeys((ref.service, ref.track_id) for ref in refs))
        conditions.append(_pair_in(service_column, track_id_column, pairs))
    if not conditions:
        return None
    return or_(*conditions)


def _in(column: InstrumentedAttribute[Any], values: Sequence[object]) -> ColumnElement[bool]:
    """열의 값이 받은 값 가운데 하나인지. 받은 값이 없으면 거짓이다."""
    return column.in_(values) if values else false()


def _pair_in(
    service_column: InstrumentedAttribute[str | None],
    track_id_column: InstrumentedAttribute[str | None],
    pairs: Sequence[tuple[str, str]],
) -> ColumnElement[bool]:
    """두 열의 쌍이 받은 쌍 가운데 하나인지. 받은 쌍이 없으면 거짓이다."""
    if not pairs:
        return false()
    return tuple_(service_column, track_id_column).in_(pairs)


def _ref(service: str, track_id: str) -> StreamingTrackRef:
    """읽은 두 열로 만든 쌍. 서비스의 이름은 테이블의 CHECK가 등록표의 것만 받는다."""
    return StreamingTrackRef(service=cast(StreamingService, service), track_id=track_id)


def get_playback_repository(session: DbSession) -> PlaybackRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return PlaybackRepository(session)
