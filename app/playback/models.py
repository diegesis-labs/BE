"""반응 기록(playback_events)과 좋아요(likes), 싫어요(dislikes)의 테이블 선언. 판정하는 로직은
두지 않는다.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역("반응 기록", "좋아요와 싫어요")에 있고, 제약을 그렇게
정한 이유는 docs/ADR.md의 ADR-077에, 서비스의 이름을 담는 방식은 ADR-075에 있다.

- playback_events는 프론트엔드가 보낸 반응 한 건이 한 행이다. 행은 넣기만 하고 고치거나 지우지
  않는다. 반응이 가리키는 사용자, 장면, 곡, 구간은 선곡 기록(recommendation_id)을 따라가서 안다.
- likes와 dislikes는 사용자가 지금 무엇을 좋아요하고 싫어요한 상태인지를 담는다. 장면을 가리키는
  열을 두지 않는다. 반응이 어느 장면에서 났는지는 playback_events에만 둔다.
- 한 행의 대상은 정확히 하나다. 우리 곡(likes의 track_id)이나 구간(dislikes의 segment_id)의 열만
  있거나, 스트리밍 곡의 쌍(streaming_service, streaming_track_id)의 두 열만 있다. 두 갈래를 OR로
  이은 CHECK 하나(one_target)로 지킨다.
- streaming_service는 등록표(app/core/streaming.py)에 있는 서비스의 이름만 받는다
  (streaming_service_allowed). 서비스를 더하면 등록표와 이 CHECK를 함께 고친다(ADR-075).
  streaming_track_id의 형식은 검사하지 않는다. 형식은 묶음을 적재할 때 검증이 끝냈다.
- 유니크 제약은 테이블마다 둘이며 NULLS NOT DISTINCT를 쓰지 않는다. PostgreSQL의 UNIQUE는 NULL을
  서로 다른 값으로 보므로, 우리 곡(구간)의 행(쌍이 NULL)과 쌍의 행(곡이나 구간이 NULL)이 서로
  부딪치지 않는다(ADR-077).
- 외래 키 다섯(recommendation_id, likes의 user_id와 track_id, dislikes의 user_id와
  segment_id)은 모두 ON DELETE CASCADE다. 반응은 선곡 기록에 딸린 것이고, 좋아요와 싫어요는 평가의
  원본이 아니라 사용자에게 딸린 상태이기 때문이다(ADR-077). 선곡 기록
  (app/recommendation/models.py)의 외래 키에는 CASCADE가 없으므로 그 본보기와 다르다. README의
  예시 지우기 SQL이 선곡 기록, 곡, 구간을 지우면 이 테이블들의 행이 함께 지워진다.
- 외래 키는 테이블의 이름으로 가리키고 app/recommendation/, app/auth/, app/music/을 import하지
  않는다. 기능 폴더는 서로 import하지 않기 때문이다(docs/ARCHITECTURE.md 8절). 컬럼의 타입을 직접
  적어, 다른 폴더의 모델을 불러오지 않은 채로도 이 모델로 문장을 만들 수 있게 한다.
- 인덱스는 기본 키와 유니크 제약이 만드는 것뿐이다. 기간으로 반응을 뽑는 쿼리가 느려지면
  playback_events(created_at)의 인덱스를 더한다(ADR-077의 재검토 조건).
- id와 created_at은 데이터베이스가 채운다. id는 데이터베이스의 gen_random_uuid()로 만든다.
  app/에서 임의의 값을 만드는 곳은 app/core/security.py 하나이기 때문이다.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base


class PlaybackEventModel(Base):
    """반응 한 건. 어느 선곡 기록에, 어떤 반응이, 곡 전체의 어디쯤에서 왔는지를 남긴다.

    position_ms는 곡 전체에서의 재생 위치이며 integer다(ADR-077).
    """

    __tablename__ = "playback_events"
    __table_args__ = (
        CheckConstraint(
            "type IN ('started', 'completed', 'liked', 'unliked', 'disliked', 'undisliked')",
            name="type_allowed",
        ),
        CheckConstraint("position_ms >= 0", name="position_ms_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("recommendations.id", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(Text)
    position_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LikeModel(Base):
    """사용자가 좋아요한 곡 하나. 우리 곡(track_id)이나 스트리밍 곡의 쌍 가운데 하나를 가리킨다."""

    __tablename__ = "likes"
    __table_args__ = (
        CheckConstraint(
            "(track_id IS NOT NULL"
            " AND streaming_service IS NULL AND streaming_track_id IS NULL)"
            " OR (track_id IS NULL"
            " AND streaming_service IS NOT NULL AND streaming_track_id IS NOT NULL)",
            name="one_target",
        ),
        CheckConstraint("streaming_service IN ('spotify')", name="streaming_service_allowed"),
        UniqueConstraint("user_id", "track_id"),
        UniqueConstraint("user_id", "streaming_service", "streaming_track_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    track_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tracks.id", ondelete="CASCADE"))
    streaming_service: Mapped[str | None] = mapped_column(Text)
    streaming_track_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DislikeModel(Base):
    """사용자가 싫어요한 것 하나. 우리 구간(segment_id)이나 스트리밍 곡의 쌍 가운데 하나를 가리킨다.

    우리 곡의 싫어요는 곡이 아니라 구간에 단다(ADR-022).
    """

    __tablename__ = "dislikes"
    __table_args__ = (
        CheckConstraint(
            "(segment_id IS NOT NULL"
            " AND streaming_service IS NULL AND streaming_track_id IS NULL)"
            " OR (segment_id IS NULL"
            " AND streaming_service IS NOT NULL AND streaming_track_id IS NOT NULL)",
            name="one_target",
        ),
        CheckConstraint("streaming_service IN ('spotify')", name="streaming_service_allowed"),
        UniqueConstraint("user_id", "segment_id"),
        UniqueConstraint("user_id", "streaming_service", "streaming_track_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    segment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("track_segments.id", ondelete="CASCADE")
    )
    streaming_service: Mapped[str | None] = mapped_column(Text)
    streaming_track_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
