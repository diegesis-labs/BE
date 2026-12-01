"""책 영역의 다섯 테이블과 임베딩 모델의 허용 목록을 만들고, 처음 쓸 모델 두 개를 넣는다.

스키마는 docs/ARCHITECTURE.md 6절에 있고, 모델은 app/core/models.py(embedding_models)와
app/books/models.py에 있다. 모델을 import하지 않고 테이블을 여기에 적는다. 모델이 나중에 바뀌어도
이 리비전의 뜻이 달라지지 않게 하기 위해서다.

- 책 영역 안의 외래 키는 모두 ON DELETE CASCADE이고, 장면의 벡터에서 임베딩 모델로 가는 외래 키에는
  걸지 않는다(docs/ADR.md의 ADR-047).
- 벡터 컬럼은 차원을 고정하지 않고, 벡터 인덱스는 두지 않는다(ADR-019).
- 모델은 muq-mulan(512)과 test-random(512)만 넣는다(ADR-043).

Revision ID: e4251c1bcbc8
Revises: 8bb879ed9e41
Create Date: 2026-11-30 22:08:38.436485

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e4251c1bcbc8"
down_revision: str | Sequence[str] | None = "8bb879ed9e41"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    embedding_models = op.create_table(
        "embedding_models",
        sa.Column("id", sa.Integer(), sa.Identity(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # pgvector의 vector는 16000차원까지 담는다(ADR-050).
        sa.CheckConstraint("dim BETWEEN 1 AND 16000", name=op.f("ck_embedding_models_dim_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embedding_models")),
        sa.UniqueConstraint("name", name=op.f("uq_embedding_models_name")),
    )
    op.create_table(
        "books",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("author", sa.Text(), nullable=True),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "id ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND char_length(id) <= 64",
            name=op.f("ck_books_id_format"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_books")),
    )
    op.create_table(
        "book_versions",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("book_id", sa.Text(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_book_versions_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_book_versions")),
        sa.UniqueConstraint(
            "book_id", "version_no", name=op.f("uq_book_versions_book_id_version_no")
        ),
    )
    op.create_index(
        op.f("uq_book_versions_book_id_where_current"),
        "book_versions",
        ["book_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_table(
        "chapters",
        sa.Column("book_version_id", sa.Uuid(), nullable=False),
        sa.Column("chapter_no", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("first_sentence_idx", sa.Integer(), nullable=False),
        sa.Column("last_sentence_idx", sa.Integer(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_version_id"],
            ["book_versions.id"],
            name=op.f("fk_chapters_book_version_id_book_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("book_version_id", "chapter_no", name=op.f("pk_chapters")),
    )
    op.create_table(
        "scenes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("book_version_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("start_sentence_idx", sa.Integer(), nullable=False),
        sa.Column("end_sentence_idx", sa.Integer(), nullable=False),
        sa.Column("caption", sa.Text(), nullable=False),
        sa.Column("valence", sa.REAL(), nullable=True),
        sa.Column("arousal", sa.REAL(), nullable=True),
        sa.Column("tags", postgresql.JSONB(), nullable=True),
        sa.Column("gems", postgresql.JSONB(), nullable=True),
        sa.Column("mentioned_tracks", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_version_id"],
            ["book_versions.id"],
            name=op.f("fk_scenes_book_version_id_book_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scenes")),
        sa.UniqueConstraint(
            "book_version_id", "external_id", name=op.f("uq_scenes_book_version_id_external_id")
        ),
    )
    op.create_index(
        op.f("ix_scenes_book_version_id_start_sentence_idx"),
        "scenes",
        ["book_version_id", "start_sentence_idx"],
    )
    op.create_table(
        "scene_embeddings",
        sa.Column("scene_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_model_id", sa.Integer(), nullable=False),
        sa.Column("embedding", VECTOR(), nullable=False),
        sa.ForeignKeyConstraint(
            ["scene_id"],
            ["scenes.id"],
            name=op.f("fk_scene_embeddings_scene_id_scenes"),
            ondelete="CASCADE",
        ),
        # ON DELETE CASCADE를 걸지 않는다. 벡터가 남아 있는 모델은 지울 수 없어야 한다.
        sa.ForeignKeyConstraint(
            ["embedding_model_id"],
            ["embedding_models.id"],
            name=op.f("fk_scene_embeddings_embedding_model_id_embedding_models"),
        ),
        sa.PrimaryKeyConstraint("scene_id", "embedding_model_id", name=op.f("pk_scene_embeddings")),
    )
    op.bulk_insert(
        embedding_models,
        [
            {"name": "muq-mulan", "dim": 512},
            {"name": "test-random", "dim": 512},
        ],
    )


def downgrade() -> None:
    # vector 확장과 Epic 1의 테이블은 이 리비전이 만든 것이 아니므로 지우지 않는다.
    op.drop_table("scene_embeddings")
    op.drop_index(op.f("ix_scenes_book_version_id_start_sentence_idx"), table_name="scenes")
    op.drop_table("scenes")
    op.drop_table("chapters")
    op.drop_index(op.f("uq_book_versions_book_id_where_current"), table_name="book_versions")
    op.drop_table("book_versions")
    op.drop_table("books")
    op.drop_table("embedding_models")
