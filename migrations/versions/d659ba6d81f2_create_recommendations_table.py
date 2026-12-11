"""선곡 기록의 테이블(recommendations)을 만든다.

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역에 있고, 모델은 app/recommendation/models.py에 있다.
모델을 import하지 않고 테이블을 여기에 적는다. 모델이 나중에 바뀌어도 이 리비전의 뜻이 달라지지 않게
하기 위해서다.

- id와 created_at은 데이터베이스가 채운다. candidate_list_id에는 기본값이 없고 외래 키도 아니다.
- CHECK는 셋이다. rank_idx는 0 이상, selection_reason은 designated와 embedding만, 그리고 뽑힌
  이유별로 채우는 열이다(docs/ADR.md의 ADR-071).
- 외래 키 다섯에는 ON DELETE CASCADE를 걸지 않는다. 선곡 기록이 남아 있는 사용자, 장면, 모델, 곡,
  구간은 지워지지 않아야 한다(ADR-071).
- 인덱스는 기본 키와 (candidate_list_id, rank_idx)의 유니크 제약이 만드는 것 말고는 두지 않는다.

Revision ID: d659ba6d81f2
Revises: 87bc9edb5861
Create Date: 2026-12-10 21:38:08.373431

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d659ba6d81f2"
down_revision: str | Sequence[str] | None = "87bc9edb5861"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recommendations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_list_id", sa.Uuid(), nullable=False),
        sa.Column("rank_idx", sa.Integer(), nullable=False),
        sa.Column("selection_reason", sa.Text(), nullable=False),
        sa.Column("embedding_model_id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Text(), nullable=True),
        sa.Column("segment_id", sa.Uuid(), nullable=True),
        sa.Column("similarity", sa.Double(), nullable=True),
        sa.Column("spotify_track_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rank_idx >= 0", name=op.f("ck_recommendations_rank_idx_nonnegative")),
        sa.CheckConstraint(
            "selection_reason IN ('designated', 'embedding')",
            name=op.f("ck_recommendations_selection_reason_allowed"),
        ),
        # 뽑힌 이유별로 채우는 열. 두 갈래를 OR로 이은 한 제약이다(ADR-071).
        sa.CheckConstraint(
            "(selection_reason = 'embedding'"
            " AND track_id IS NOT NULL AND segment_id IS NOT NULL AND similarity IS NOT NULL"
            " AND spotify_track_id IS NULL)"
            " OR (selection_reason = 'designated'"
            " AND spotify_track_id IS NOT NULL"
            " AND track_id IS NULL AND segment_id IS NULL AND similarity IS NULL)",
            name=op.f("ck_recommendations_columns_by_selection_reason"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_recommendations_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["scene_id"], ["scenes.id"], name=op.f("fk_recommendations_scene_id_scenes")
        ),
        sa.ForeignKeyConstraint(
            ["embedding_model_id"],
            ["embedding_models.id"],
            name=op.f("fk_recommendations_embedding_model_id_embedding_models"),
        ),
        sa.ForeignKeyConstraint(
            ["track_id"], ["tracks.id"], name=op.f("fk_recommendations_track_id_tracks")
        ),
        sa.ForeignKeyConstraint(
            ["segment_id"],
            ["track_segments.id"],
            name=op.f("fk_recommendations_segment_id_track_segments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendations")),
        sa.UniqueConstraint(
            "candidate_list_id",
            "rank_idx",
            name=op.f("uq_recommendations_candidate_list_id_rank_idx"),
        ),
    )


def downgrade() -> None:
    # 이 리비전이 만든 테이블만 지운다. reading_progress, 앞 Epic의 테이블, embedding_models의 행,
    # vector 확장은 이 리비전이 만든 것이 아니므로 건드리지 않는다.
    op.drop_table("recommendations")
