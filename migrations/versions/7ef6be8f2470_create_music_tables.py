"""음악 영역의 네 테이블(곡, 곡의 버전, 구간, 구간의 벡터)을 만든다.

스키마는 docs/ARCHITECTURE.md 6절의 음악 영역에 있고, 모델은 app/music/models.py에 있다. 모델을
import하지 않고 테이블을 여기에 적는다. 모델이 나중에 바뀌어도 이 리비전의 뜻이 달라지지 않게 하기
위해서다.

- 음악 영역 안의 외래 키는 모두 ON DELETE CASCADE이고, 구간의 벡터에서 임베딩 모델로 가는 외래
  키에는 걸지 않는다(docs/ADR.md의 ADR-047, ADR-060).
- 벡터 컬럼은 차원을 고정하지 않고, 벡터 인덱스는 두지 않는다(ADR-019).
- 임베딩 모델의 허용 목록과 그 행은 Epic 3의 리비전이 만든 것이므로 건드리지 않는다.

Revision ID: 7ef6be8f2470
Revises: e4251c1bcbc8
Create Date: 2026-12-06 15:42:41.232458

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "7ef6be8f2470"
down_revision: str | Sequence[str] | None = "e4251c1bcbc8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tracks",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("artist", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("license", sa.Text(), nullable=False),
        sa.Column("attribution", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        # 검색에서 뺀 곡. 묶음 적재로는 바뀌지 않고 SQL로만 바꾼다(docs/DECISIONS.md의 D-62).
        sa.Column("is_excluded", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id ~ '^[a-z0-9_-]{1,64}$'", name=op.f("ck_tracks_id_format")),
        sa.CheckConstraint("duration_ms > 0", name=op.f("ck_tracks_duration_ms_positive")),
        # 라이선스의 SPDX 식별자 서른두 개(docs/AI_CONTRACT.md 3.2절, ADR-067).
        sa.CheckConstraint(
            "license IN ("
            "'CC-BY-1.0', 'CC-BY-2.0', 'CC-BY-2.5', 'CC-BY-3.0', 'CC-BY-4.0', "
            "'CC-BY-SA-1.0', 'CC-BY-SA-2.0', 'CC-BY-SA-2.5', 'CC-BY-SA-3.0', 'CC-BY-SA-4.0', "
            "'CC-BY-NC-1.0', 'CC-BY-NC-2.0', 'CC-BY-NC-2.5', 'CC-BY-NC-3.0', 'CC-BY-NC-4.0', "
            "'CC-BY-NC-SA-1.0', 'CC-BY-NC-SA-2.0', 'CC-BY-NC-SA-2.5', "
            "'CC-BY-NC-SA-3.0', 'CC-BY-NC-SA-4.0', "
            "'CC-BY-ND-1.0', 'CC-BY-ND-2.0', 'CC-BY-ND-2.5', 'CC-BY-ND-3.0', 'CC-BY-ND-4.0', "
            "'CC-BY-NC-ND-1.0', 'CC-BY-NC-ND-2.0', 'CC-BY-NC-ND-2.5', "
            "'CC-BY-NC-ND-3.0', 'CC-BY-NC-ND-4.0', "
            "'CC0-1.0', 'CC-PDM-1.0'"
            ")",
            name=op.f("ck_tracks_license_allowed"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tracks")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_tracks_storage_key")),
    )
    op.create_table(
        "track_versions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("track_id", sa.Text(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["track_id"],
            ["tracks.id"],
            name=op.f("fk_track_versions_track_id_tracks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_track_versions")),
        sa.UniqueConstraint(
            "track_id", "version_no", name=op.f("uq_track_versions_track_id_version_no")
        ),
    )
    # 현재 버전은 곡마다 하나다. is_current가 참인 행에만 건다.
    op.create_index(
        op.f("uq_track_versions_track_id_where_current"),
        "track_versions",
        ["track_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "track_segments",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("track_version_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("valence", sa.REAL(), nullable=True),
        sa.Column("arousal", sa.REAL(), nullable=True),
        sa.Column("tags", postgresql.JSONB(), nullable=True),
        sa.Column("gems", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint("start_ms >= 0", name=op.f("ck_track_segments_start_ms_nonnegative")),
        sa.CheckConstraint(
            "end_ms > start_ms", name=op.f("ck_track_segments_end_ms_after_start_ms")
        ),
        sa.ForeignKeyConstraint(
            ["track_version_id"],
            ["track_versions.id"],
            name=op.f("fk_track_segments_track_version_id_track_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_track_segments")),
        sa.UniqueConstraint(
            "track_version_id",
            "external_id",
            name=op.f("uq_track_segments_track_version_id_external_id"),
        ),
    )
    op.create_table(
        "segment_embeddings",
        sa.Column("segment_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_model_id", sa.Integer(), nullable=False),
        sa.Column("embedding", VECTOR(), nullable=False),
        sa.ForeignKeyConstraint(
            ["segment_id"],
            ["track_segments.id"],
            name=op.f("fk_segment_embeddings_segment_id_track_segments"),
            ondelete="CASCADE",
        ),
        # ON DELETE CASCADE를 걸지 않는다. 벡터가 남아 있는 모델은 지울 수 없어야 한다.
        sa.ForeignKeyConstraint(
            ["embedding_model_id"],
            ["embedding_models.id"],
            name=op.f("fk_segment_embeddings_embedding_model_id_embedding_models"),
        ),
        sa.PrimaryKeyConstraint(
            "segment_id", "embedding_model_id", name=op.f("pk_segment_embeddings")
        ),
    )


def downgrade() -> None:
    # 이 리비전이 만든 네 테이블만 지운다. vector 확장, Epic 1과 Epic 3의 테이블, embedding_models의
    # 행은 이 리비전이 만든 것이 아니므로 건드리지 않는다.
    op.drop_table("segment_embeddings")
    op.drop_table("track_segments")
    op.drop_index(op.f("uq_track_versions_track_id_where_current"), table_name="track_versions")
    op.drop_table("track_versions")
    op.drop_table("tracks")
