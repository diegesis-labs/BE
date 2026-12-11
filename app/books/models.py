"""책, 버전, 챕터, 장면, 장면의 벡터, 읽은 위치의 테이블 선언. 판정하는 로직은 두지 않는다.

스키마는 docs/ARCHITECTURE.md 6절에 있고, 제약을 그렇게 정한 이유는 docs/ADR.md의 ADR-047(책 영역)과
ADR-071(읽은 위치)에 있다.

- 책 영역 안의 외래 키는 모두 ON DELETE CASCADE다. 예시 묶음의 책을 `DELETE FROM books` 한 줄로
  지우기 위해서다. 장면의 벡터에서 임베딩 모델로 가는 외래 키에는 걸지 않는다. 벡터가 남아 있는
  모델이 지워지면 안 되기 때문이다.
- 벡터 인덱스(HNSW, IVFFlat)는 두지 않는다. 정확 검색을 쓴다(ADR-019).
"""

import uuid
from datetime import datetime
from typing import Any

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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base


class BookModel(Base):
    """책 한 권. 제목, 저자, 언어는 가장 최근에 적재한 묶음의 값이다(ADR-047)."""

    __tablename__ = "books"
    __table_args__ = (
        # 책의 ID는 주소에 그대로 들어가므로 형식과 길이를 데이터베이스에서도 지킨다(ADR-045).
        CheckConstraint(
            "id ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND char_length(id) <= 64", name="id_format"
        ),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BookVersionModel(Base):
    """책을 적재할 때마다 쌓이는 버전. 옛 버전은 지우지 않고 is_current만 내린다(ADR-013)."""

    __tablename__ = "book_versions"
    __table_args__ = (
        UniqueConstraint("book_id", "version_no"),
        # 현재 버전은 책마다 하나다. is_current가 참인 행에만 건다. 옛 버전은 여럿 쌓여야 한다.
        Index(
            "uq_book_versions_book_id_where_current",
            "book_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    book_id: Mapped[str] = mapped_column(Text, ForeignKey("books.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(Integer)
    is_current: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChapterModel(Base):
    """챕터 하나. 본문은 문단과 문장으로 묶은 JSON 하나로 담는다(ADR-012).

    content는 `{"paragraphs": [...]}`인 객체이며, 그 배열은 docs/API.md 4.6절 응답의 paragraphs와
    같다(docs/ARCHITECTURE.md 6절).
    """

    __tablename__ = "chapters"

    book_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("book_versions.id", ondelete="CASCADE"), primary_key=True
    )
    chapter_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    first_sentence_idx: Mapped[int] = mapped_column(Integer)
    last_sentence_idx: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)


class SceneModel(Base):
    """장면 하나. external_id는 묶음 안에서 장면과 벡터를 잇는 ID이며, 버전 안에서만 겹치지 않는다.

    그래서 같은 장면이라도 버전이 다르면 다른 행이다.
    """

    __tablename__ = "scenes"
    __table_args__ = (
        UniqueConstraint("book_version_id", "external_id"),
        Index(
            "ix_scenes_book_version_id_start_sentence_idx",
            "book_version_id",
            "start_sentence_idx",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, server_default=func.gen_random_uuid()
    )
    book_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("book_versions.id", ondelete="CASCADE")
    )
    external_id: Mapped[str] = mapped_column(Text)
    start_sentence_idx: Mapped[int] = mapped_column(Integer)
    end_sentence_idx: Mapped[int] = mapped_column(Integer)
    caption: Mapped[str] = mapped_column(Text)
    # 평가 라벨. 묶음이 담지 않아도 되므로 비어 있을 수 있다(ADR-041).
    valence: Mapped[float | None] = mapped_column(REAL)
    arousal: Mapped[float | None] = mapped_column(REAL)
    tags: Mapped[list[str] | None] = mapped_column(JSONB)
    gems: Mapped[list[str] | None] = mapped_column(JSONB)
    mentioned_tracks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class SceneEmbeddingModel(Base):
    """장면의 벡터. 어느 임베딩 모델이 만들었는지를 함께 담는다."""

    __tablename__ = "scene_embeddings"

    scene_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("scenes.id", ondelete="CASCADE"), primary_key=True
    )
    # ON DELETE CASCADE를 걸지 않는다. 벡터가 남아 있는 모델은 지울 수 없어야 한다.
    embedding_model_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("embedding_models.id"), primary_key=True
    )
    # 차원을 고정하지 않는다. 모델마다 차원이 다를 수 있다.
    embedding: Mapped[list[float]] = mapped_column(VECTOR())


class ReadingProgressModel(Base):
    """사용자와 책의 쌍마다 마지막으로 읽은 위치 한 줄(docs/ADR.md의 ADR-071).

    - 두 외래 키는 ON DELETE CASCADE다. 사용자나 책이 없어지면 가리킬 곳이 없으므로 함께 지운다.
    - users.id는 테이블의 이름으로 가리키고 app/auth/를 import하지 않는다. 기능 폴더는 서로
      import하지 않기 때문이다(docs/ARCHITECTURE.md 8절). user_id의 타입을 직접 적어, users의 모델을
      불러오지 않은 채로도 이 모델로 문장을 만들 수 있게 한다.
    - 책의 버전을 가리키지 않는다. 책을 다시 적재해도 이 행은 그대로 남고, 저장된 위치가 최신 버전의
      범위 안인지는 응답할 때 service가 가린다(ADR-072).
    - updated_at에는 데이터베이스의 기본값을 두지 않는다. 저장소가 넣을 때와 바꿀 때 모두 now()를
      적는다. books.updated_at과 같다.
    - 인덱스는 기본 키가 만드는 것 하나뿐이다. 읽기와 저장이 모두 기본 키로 찾는다.
    """

    __tablename__ = "reading_progress"
    __table_args__ = (
        CheckConstraint("chapter_no >= 1", name="chapter_no_positive"),
        CheckConstraint("first_sentence_idx >= 0", name="first_sentence_idx_nonnegative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    book_id: Mapped[str] = mapped_column(
        Text, ForeignKey("books.id", ondelete="CASCADE"), primary_key=True
    )
    chapter_no: Mapped[int] = mapped_column(Integer)
    first_sentence_idx: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
