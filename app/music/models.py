"""곡, 곡의 버전, 구간, 구간의 벡터의 테이블 선언. 판정하는 로직은 두지 않는다.

스키마는 docs/ARCHITECTURE.md 6절의 음악 영역에 있고, 곡마다 버전으로 쌓는 이유는 docs/ADR.md의
ADR-060에 있다. 책 영역(app/books/models.py)과 같은 모양이다.

- 음악 영역 안의 외래 키(곡 → 버전 → 구간 → 벡터)는 모두 ON DELETE CASCADE다. 문제가 생긴 곡을
  `DELETE FROM tracks` 한 줄로 지우기 위해서다(docs/DECISIONS.md의 D-62). 구간의 벡터에서 임베딩
  모델로 가는 외래 키에는 걸지 않는다. 벡터가 남아 있는 모델이 지워지면 안 되기 때문이다(ADR-047).
- 임베딩 모델의 테이블은 책과 음악이 함께 가리키므로 app/core/models.py에 있다(ADR-066).
- 벡터 인덱스(HNSW, IVFFlat)는 두지 않는다. 정확 검색을 쓴다(ADR-019).
"""

import uuid
from datetime import datetime

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    REAL,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base

# tracks.license에 들어갈 수 있는 값. 라이선스의 SPDX 식별자다(docs/AI_CONTRACT.md 3.2절, ADR-067).
# 묶음 검증(app/admin/music_validation.py의 ALLOWED_LICENSES)과 같은 목록이어야 하며, 그것은
# tests/music/test_models.py가 지킨다. 목록을 바꾸면 제약을 고치는 마이그레이션도 만든다.
_LICENSES = (
    *(
        f"CC-{kind}-{version}"
        for kind in ("BY", "BY-SA", "BY-NC", "BY-NC-SA", "BY-ND", "BY-NC-ND")
        for version in ("1.0", "2.0", "2.5", "3.0", "4.0")
    ),
    "CC0-1.0",
    "CC-PDM-1.0",
)
_LICENSE_CHECK = "license IN (" + ", ".join(f"'{name}'" for name in _LICENSES) + ")"


class TrackModel(Base):
    """음원 파일 하나에 해당하는 곡. 제목부터 저작자 표기까지는 가장 최근에 적재한 묶음의 값이다."""

    __tablename__ = "tracks"
    __table_args__ = (
        # 곡의 ID는 AI 레포가 붙인 것이며, 주소와 음원 키에 들어가므로 데이터베이스에서도 지킨다.
        CheckConstraint("id ~ '^[a-z0-9_-]{1,64}$'", name="id_format"),
        CheckConstraint("duration_ms > 0", name="duration_ms_positive"),
        # SQL로 직접 넣는 값도 라이선스 목록을 벗어나지 못하게 한다(ADR-067).
        CheckConstraint(_LICENSE_CHECK, name="license_allowed"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    artist: Mapped[str] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer)
    license: Mapped[str] = mapped_column(Text)
    attribution: Mapped[str] = mapped_column(Text)
    # `audio/<음원 파일의 이름>`. 두 곡이 같은 음원 파일을 가리킬 수 없다(ADR-062).
    storage_key: Mapped[str] = mapped_column(Text, unique=True)
    # 검색에서 뺀 곡. 묶음 적재로는 바뀌지 않고 SQL로만 바꾼다(D-62).
    is_excluded: Mapped[bool] = mapped_column(Boolean, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TrackVersionModel(Base):
    """곡을 적재할 때마다 쌓이는 버전. 옛 버전은 지우지 않고 is_current만 내린다(ADR-060)."""

    __tablename__ = "track_versions"
    __table_args__ = (
        UniqueConstraint("track_id", "version_no"),
        # 현재 버전은 곡마다 하나다. is_current가 참인 행에만 건다. 옛 버전은 여럿 쌓여야 한다.
        Index(
            "uq_track_versions_track_id_where_current",
            "track_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    track_id: Mapped[str] = mapped_column(Text, ForeignKey("tracks.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TrackSegmentModel(Base):
    """구간 하나. external_id는 묶음 안에서 구간과 벡터를 잇는 ID이며, 버전 안에서만 겹치지 않는다.

    그래서 범위가 같은 구간이라도 버전이 다르면 다른 행이다.
    """

    __tablename__ = "track_segments"
    __table_args__ = (
        UniqueConstraint("track_version_id", "external_id"),
        CheckConstraint("start_ms >= 0", name="start_ms_nonnegative"),
        CheckConstraint("end_ms > start_ms", name="end_ms_after_start_ms"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    track_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("track_versions.id", ondelete="CASCADE")
    )
    external_id: Mapped[str] = mapped_column(Text)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    # 평가 라벨. 묶음이 담지 않아도 되므로 비어 있을 수 있다(ADR-041). 장면과 같은 타입이다.
    valence: Mapped[float | None] = mapped_column(REAL)
    arousal: Mapped[float | None] = mapped_column(REAL)
    tags: Mapped[list[str] | None] = mapped_column(JSONB)
    gems: Mapped[list[str] | None] = mapped_column(JSONB)


class SegmentEmbeddingModel(Base):
    """구간의 벡터. 어느 임베딩 모델이 만들었는지를 함께 담는다."""

    __tablename__ = "segment_embeddings"

    segment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("track_segments.id", ondelete="CASCADE"), primary_key=True
    )
    # ON DELETE CASCADE를 걸지 않는다. 벡터가 남아 있는 모델은 지울 수 없어야 한다.
    embedding_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("embedding_models.id"), primary_key=True
    )
    # 차원을 고정하지 않는다. 모델마다 차원이 다를 수 있다.
    embedding: Mapped[list[float]] = mapped_column(VECTOR())
