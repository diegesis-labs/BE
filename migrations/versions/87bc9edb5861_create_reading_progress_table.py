"""읽은 위치의 테이블(reading_progress)을 만든다.

스키마는 docs/ARCHITECTURE.md 6절의 읽기 상태에 있고, 모델은 app/books/models.py에 있다. 모델을
import하지 않고 테이블을 여기에 적는다. 모델이 나중에 바뀌어도 이 리비전의 뜻이 달라지지 않게 하기
위해서다.

- 기본 키는 (user_id, book_id)이고, 두 외래 키는 ON DELETE CASCADE다(docs/ADR.md의 ADR-071).
- chapter_no는 1 이상, first_sentence_idx는 0 이상이다(CHECK).
- updated_at에는 데이터베이스의 기본값을 두지 않는다. 저장소가 저장할 때마다 now()를 적는다.
- 인덱스는 기본 키가 만드는 것 말고는 두지 않는다.

Revision ID: 87bc9edb5861
Revises: 7ef6be8f2470
Create Date: 2026-12-10 19:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "87bc9edb5861"
down_revision: str | Sequence[str] | None = "7ef6be8f2470"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reading_progress",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("book_id", sa.Text(), nullable=False),
        sa.Column("chapter_no", sa.Integer(), nullable=False),
        sa.Column("first_sentence_idx", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("chapter_no >= 1", name=op.f("ck_reading_progress_chapter_no_positive")),
        sa.CheckConstraint(
            "first_sentence_idx >= 0",
            name=op.f("ck_reading_progress_first_sentence_idx_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_reading_progress_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["book_id"],
            ["books.id"],
            name=op.f("fk_reading_progress_book_id_books"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "book_id", name=op.f("pk_reading_progress")),
    )


def downgrade() -> None:
    # 이 리비전이 만든 테이블만 지운다. vector 확장, 앞 Epic의 테이블, embedding_models의 행은 이
    # 리비전이 만든 것이 아니므로 건드리지 않는다.
    op.drop_table("reading_progress")
