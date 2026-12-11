"""선곡 기록(recommendations)의 테이블 선언. 판정하는 로직은 두지 않는다.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역에 있고, 제약을 그렇게 정한 이유는 docs/ADR.md의
ADR-071에, 서비스의 열을 두는 방식은 ADR-075에 있다.

- 한 행이 후보 하나다. 위치 알림 응답 하나에 담긴 후보들은 같은 candidate_list_id를 가지며,
  rank_idx는 그 목록 안에서의 순서다. candidate_list_id를 담는 테이블은 따로 두지 않는다.
- 뽑힌 이유(selection_reason)마다 채우는 열이 다르다. embedding인 행은 곡, 구간, 유사도가 있고
  서비스의 열이 없으며, designated인 행은 서비스의 열이 있고 앞의 세 값이 없다. 이 조건을 CHECK
  하나로 지킨다. 서비스의 열은 등록표(app/core/streaming.py)의 필드마다 같은 이름으로 하나씩 둔다.
- embedding_model_id는 모든 행에 있다. 지정 곡의 행에도 그 후보 목록을 만들 때 쓴 모델을 남긴다.
- 외래 키 다섯(user_id, scene_id, embedding_model_id, track_id, segment_id)에는 ON DELETE CASCADE를
  걸지 않는다. 선곡 기록은 평가의 원본이어서, 책이나 곡을 지울 때 기록이 조용히 사라지기보다 지우는
  문장이 실패해야 하기 때문이다(ADR-071). 책 영역과 음악 영역의 외래 키는 CASCADE이므로 그 본보기와
  다르다.
- 외래 키는 테이블의 이름으로 가리키고 app/auth/, app/books/, app/music/을 import하지 않는다. 기능
  폴더는 서로 import하지 않기 때문이다(docs/ARCHITECTURE.md 8절). 컬럼의 타입을 직접 적어, 다른
  폴더의 모델을 불러오지 않은 채로도 이 모델로 문장을 만들 수 있게 한다.
- 인덱스는 기본 키와 (candidate_list_id, rank_idx)의 유니크 제약이 만드는 것 둘뿐이다. 선곡 기록은
  선곡 ID(기본 키)로만 찾는다(ADR-071).
- id와 created_at은 데이터베이스가 채운다. 선곡 ID와 candidate_list_id는 데이터베이스의
  gen_random_uuid()로 만든다. app/에서 임의의 값을 만드는 곳은 app/core/security.py 하나이기
  때문이다.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base


class RecommendationModel(Base):
    """선곡 기록 한 행. 누구에게, 어느 장면 때문에, 어떤 모델로, 어떤 이유로, 몇 번째로 오른
    후보인지를 남긴다.

    similarity는 장면의 벡터와 구간의 벡터의 코사인 유사도(1 − 코사인 거리)이며 double
    precision이다.
    """

    __tablename__ = "recommendations"
    __table_args__ = (
        CheckConstraint("rank_idx >= 0", name="rank_idx_nonnegative"),
        CheckConstraint(
            "selection_reason IN ('designated', 'embedding')", name="selection_reason_allowed"
        ),
        CheckConstraint(
            "(selection_reason = 'embedding'"
            " AND track_id IS NOT NULL AND segment_id IS NOT NULL AND similarity IS NOT NULL"
            " AND spotify_track_id IS NULL)"
            " OR (selection_reason = 'designated'"
            " AND spotify_track_id IS NOT NULL"
            " AND track_id IS NULL AND segment_id IS NULL AND similarity IS NULL)",
            name="columns_by_selection_reason",
        ),
        UniqueConstraint("candidate_list_id", "rank_idx"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"))
    scene_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("scenes.id"))
    candidate_list_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    rank_idx: Mapped[int] = mapped_column(Integer)
    selection_reason: Mapped[str] = mapped_column(Text)
    embedding_model_id: Mapped[int] = mapped_column(Integer, ForeignKey("embedding_models.id"))
    track_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tracks.id"))
    segment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("track_segments.id"))
    similarity: Mapped[float | None] = mapped_column(Double)
    spotify_track_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
