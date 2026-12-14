"""반응 기록과 좋아요, 싫어요의 테이블(playback_events, likes, dislikes)을 만든다.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역("반응 기록", "좋아요와 싫어요")에 있고, 모델은
app/playback/models.py에 있다. 모델을 import하지 않고 테이블을 여기에 적는다. 모델이 나중에 바뀌어도
이 리비전의 뜻이 달라지지 않게 하기 위해서다.

- id와 created_at은 데이터베이스가 채운다. NULL을 받는 컬럼은 likes의 track_id, streaming_service,
  streaming_track_id와 dislikes의 segment_id, streaming_service, streaming_track_id뿐이다.
- CHECK는 테이블마다 둘이다. playback_events는 type의 여섯 값과 position_ms가 0 이상인 것, likes와
  dislikes는 대상이 정확히 하나인 것과 streaming_service가 등록표의 이름인 것이다(docs/ADR.md의
  ADR-077, ADR-075).
- 유니크 제약은 likes와 dislikes에 둘씩이며 NULLS NOT DISTINCT를 쓰지 않는다. 대상의 종류가 다른
  행끼리 부딪치지 않아야 하기 때문이다(ADR-077).
- 외래 키 다섯은 모두 ON DELETE CASCADE다(ADR-077).
- 인덱스는 기본 키와 유니크 제약이 만드는 것 말고는 두지 않는다.

Revision ID: 28b0e1c5802c
Revises: 807593aff587
Create Date: 2026-12-13 23:55:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "28b0e1c5802c"
down_revision: str | Sequence[str] | None = "807593aff587"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "playback_events",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("recommendation_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("position_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "type IN ('started', 'completed', 'liked', 'unliked', 'disliked', 'undisliked')",
            name=op.f("ck_playback_events_type_allowed"),
        ),
        sa.CheckConstraint(
            "position_ms >= 0", name=op.f("ck_playback_events_position_ms_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_id"],
            ["recommendations.id"],
            name=op.f("fk_playback_events_recommendation_id_recommendations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_playback_events")),
    )
    op.create_table(
        "likes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("track_id", sa.Text(), nullable=True),
        sa.Column("streaming_service", sa.Text(), nullable=True),
        sa.Column("streaming_track_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # 대상은 정확히 하나다. 두 갈래를 OR로 이은 한 제약이다(ADR-077).
        sa.CheckConstraint(
            "(track_id IS NOT NULL"
            " AND streaming_service IS NULL AND streaming_track_id IS NULL)"
            " OR (track_id IS NULL"
            " AND streaming_service IS NOT NULL AND streaming_track_id IS NOT NULL)",
            name=op.f("ck_likes_one_target"),
        ),
        sa.CheckConstraint(
            "streaming_service IN ('spotify')", name=op.f("ck_likes_streaming_service_allowed")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_likes_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["track_id"], ["tracks.id"], name=op.f("fk_likes_track_id_tracks"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_likes")),
        sa.UniqueConstraint("user_id", "track_id", name=op.f("uq_likes_user_id_track_id")),
        sa.UniqueConstraint(
            "user_id",
            "streaming_service",
            "streaming_track_id",
            name=op.f("uq_likes_user_id_streaming_service_streaming_track_id"),
        ),
    )
    op.create_table(
        "dislikes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("segment_id", sa.Uuid(), nullable=True),
        sa.Column("streaming_service", sa.Text(), nullable=True),
        sa.Column("streaming_track_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # 대상은 정확히 하나다. 우리 곡의 싫어요는 구간에 단다(ADR-022, ADR-077).
        sa.CheckConstraint(
            "(segment_id IS NOT NULL"
            " AND streaming_service IS NULL AND streaming_track_id IS NULL)"
            " OR (segment_id IS NULL"
            " AND streaming_service IS NOT NULL AND streaming_track_id IS NOT NULL)",
            name=op.f("ck_dislikes_one_target"),
        ),
        sa.CheckConstraint(
            "streaming_service IN ('spotify')", name=op.f("ck_dislikes_streaming_service_allowed")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_dislikes_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["segment_id"],
            ["track_segments.id"],
            name=op.f("fk_dislikes_segment_id_track_segments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dislikes")),
        sa.UniqueConstraint("user_id", "segment_id", name=op.f("uq_dislikes_user_id_segment_id")),
        sa.UniqueConstraint(
            "user_id",
            "streaming_service",
            "streaming_track_id",
            name=op.f("uq_dislikes_user_id_streaming_service_streaming_track_id"),
        ),
    )


def downgrade() -> None:
    # 이 리비전이 만든 세 테이블만 지운다. spotify_connections, recommendations와 앞 Epic의 테이블,
    # embedding_models의 행, vector 확장은 이 리비전이 만든 것이 아니므로 건드리지 않는다.
    op.drop_table("dislikes")
    op.drop_table("likes")
    op.drop_table("playback_events")
