"""Spotify 연결의 테이블(spotify_connections)을 만든다.

스키마는 docs/ARCHITECTURE.md 6절의 사용자 영역("Spotify 연결")에 있고, 모델은
app/spotify/models.py에 있다. 모델을 import하지 않고 테이블을 여기에 적는다. 모델이 나중에 바뀌어도
이 리비전의 뜻이 달라지지 않게 하기 위해서다.

- 기본 키는 user_id 하나이며 사용자마다 한 줄이다. users.id를 가리키는 외래 키는 ON DELETE
  CASCADE다(docs/ADR.md의 ADR-073).
- 다섯 컬럼이 모두 NOT NULL이다. created_at의 기본값은 now()이고, updated_at에는 기본값이 없다.
  저장소가 쓸 때마다 now()를 적는다.
- 인덱스는 기본 키가 만드는 것 말고는 두지 않는다.

Revision ID: 807593aff587
Revises: d659ba6d81f2
Create Date: 2026-12-11 01:38:10.857545

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "807593aff587"
down_revision: str | Sequence[str] | None = "d659ba6d81f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "spotify_connections",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_spotify_connections_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_spotify_connections")),
    )


def downgrade() -> None:
    # 이 리비전이 만든 테이블만 지운다. users, reading_progress, recommendations와 앞 Epic의 테이블,
    # embedding_models의 행, vector 확장은 이 리비전이 만든 것이 아니므로 건드리지 않는다.
    op.drop_table("spotify_connections")
