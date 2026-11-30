"""검증을 마친 책을 저장하고 등록된 임베딩 모델을 읽는 repository.

스키마는 docs/ARCHITECTURE.md 6절에, 저장의 순서는 docs/API.md 4.9절의 동작 순서에 있다. 이 모듈이
지키는 것은 다음과 같다.

- 커밋하지 않는다. 트랜잭션의 경계는 get_db_session(app/core/database.py)이 정한다. 책의 정보, 새
  버전, 챕터, 장면, 벡터가 한 트랜잭션이어야 저장 중에 문제가 생겼을 때 전부 되돌려진다(ADR-019).
- 버전 번호를 읽기 전에 books의 행을 넣거나 갱신해서 잠근다. 같은 책의 동시 적재가 같은 번호를
  계산하지 않게 하기 위해서다(ADR-047).
- 이전 버전의 행은 지우거나 고치지 않는다. 바꾸는 것은 is_current 하나다(ADR-013).
- 등록된 모델을 담아 두지 않는다. SQL로 넣거나 뺀 모델이 다음 적재부터 반영되어야 한다(ADR-043).
- 묶음의 규격을 검사하지 않는다. 그것은 검증 로직(app/admin/)의 일이고, 데이터베이스의 제약이
  마지막 방어선이다. 그 제약의 위반은 삼키지 않고 그대로 올린다.

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

import struct
import uuid

from sqlalchemy import bindparam, func, insert, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.books.models import (
    BookModel,
    BookVersionModel,
    ChapterModel,
    SceneEmbeddingModel,
    SceneModel,
)
from app.core.database import DbSession
from app.core.models import EmbeddingModelModel
from app.core.ports import BookToStore, EmbeddingModelInfo, SceneToStore

# 평가 라벨의 tags와 gems가 없으면 SQL의 NULL로 넣는다. JSONB의 기본 동작은 파이썬의 None을 JSON의
# null로 넣으므로, 이 두 값은 None을 SQL의 NULL로 넣는 타입으로 묶는다(ARCHITECTURE.md 6절).
_NULLABLE_JSONB = JSONB(none_as_null=True)

# 장면은 여러 행을 한 번에 넣고, 벡터의 외래 키로 쓸 id를 external_id와 함께 돌려받는다. 장편은
# 장면이 수천 개이고 적재는 한 요청 안에서 끝나야 하므로, 행마다 왕복하지 않는다(ADR-019).
_INSERT_SCENES = (
    insert(SceneModel)
    .values(
        book_version_id=bindparam("p_book_version_id"),
        external_id=bindparam("p_external_id"),
        start_sentence_idx=bindparam("p_start_sentence_idx"),
        end_sentence_idx=bindparam("p_end_sentence_idx"),
        caption=bindparam("p_caption"),
        valence=bindparam("p_valence"),
        arousal=bindparam("p_arousal"),
        tags=bindparam("p_tags", type_=_NULLABLE_JSONB),
        gems=bindparam("p_gems", type_=_NULLABLE_JSONB),
        mentioned_tracks=bindparam("p_mentioned_tracks", type_=JSONB),
    )
    .returning(SceneModel.id, SceneModel.external_id)
)

# 벡터의 모델은 이름으로 찾는다. 등록되지 않은 이름이면 모델의 id가 NULL이 되어 제약 위반으로
# 거부된다. 벡터는 받은 값 그대로 넣으며, 정규화하거나 차원을 맞추지 않는다(ADR-045).
_INSERT_SCENE_EMBEDDINGS = insert(SceneEmbeddingModel).values(
    scene_id=bindparam("p_scene_id"),
    embedding_model_id=select(EmbeddingModelModel.id)
    .where(EmbeddingModelModel.name == bindparam("p_model_name"))
    .scalar_subquery(),
    embedding=bindparam("p_embedding", type_=SceneEmbeddingModel.embedding.type),
)


class BooksRepository:
    """BookStore(app/core/ports.py)를 구조적으로 만족한다.

    책을 읽는 기능(책 목록, 챕터 본문, 장면 찾기)은 책을 조회하는 Epic(E4)이 더한다. 책이나 버전을
    지우고 임베딩 모델을 넣고 빼는 메서드는 두지 않는다. 그 일은 SQL로만 한다(ADR-043, D-58).
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        """등록된 임베딩 모델을 이름순으로 모두 돌려준다. 부를 때마다 테이블을 읽는다(ADR-043)."""
        rows = await self._session.execute(
            select(EmbeddingModelModel.name, EmbeddingModelModel.dim).order_by(
                EmbeddingModelModel.name
            )
        )
        return [EmbeddingModelInfo(name=row.name, dim=row.dim) for row in rows]

    async def save_book_version(self, book: BookToStore) -> int:
        """책 한 권을 새 버전으로 저장하고 그 version_no를 돌려준다. 커밋하지 않는다.

        순서는 docs/API.md 4.9절의 동작 순서와 같다.

        1. books의 행을 넣거나 제목, 저자, 언어, updated_at을 갱신한다. 이 문장이 그 행을 트랜잭션이
           끝날 때까지 잠그므로, 같은 책을 저장하는 다른 트랜잭션은 여기에서 기다린다(ADR-047).
        2. 그 책의 가장 큰 version_no에 1을 더한다. 잠근 뒤에 읽어야 번호가 겹치지 않는다.
        3. 현재 버전의 is_current를 내린다. 4번보다 먼저 해야 현재 버전이 하나라는 부분 유니크
           인덱스를 어기지 않는다.
        4. 새 버전을 현재 버전으로 넣는다.
        5. 챕터, 장면, 장면의 벡터를 넣는다.
        """
        await self._upsert_and_lock_book(book)
        latest = await self._session.scalar(
            select(func.max(BookVersionModel.version_no)).where(BookVersionModel.book_id == book.id)
        )
        version_no = 1 if latest is None else latest + 1
        await self._session.execute(
            update(BookVersionModel)
            .where(BookVersionModel.book_id == book.id, BookVersionModel.is_current.is_(True))
            .values(is_current=False)
        )
        version_id = (
            await self._session.execute(
                insert(BookVersionModel)
                .values(book_id=book.id, version_no=version_no, is_current=True)
                .returning(BookVersionModel.id)
            )
        ).scalar_one()
        await self._insert_chapters(version_id, book)
        await self._insert_scenes_and_embeddings(version_id, book.scenes)
        return version_no

    async def _upsert_and_lock_book(self, book: BookToStore) -> None:
        """books에 행을 넣거나, 이미 있으면 제목, 저자, 언어를 새 값으로 덮어쓴다.

        created_at은 처음 넣을 때 데이터베이스가 정하고 갱신하지 않는다. updated_at은 데이터베이스의
        now()다.
        """
        statement = pg_insert(BookModel).values(
            id=book.id,
            title=book.title,
            author=book.author,
            language=book.language,
            updated_at=func.now(),
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[BookModel.id],
                set_={
                    "title": statement.excluded.title,
                    "author": statement.excluded.author,
                    "language": statement.excluded.language,
                    "updated_at": func.now(),
                },
            )
        )

    async def _insert_chapters(self, version_id: uuid.UUID, book: BookToStore) -> None:
        """챕터를 한 번에 넣는다. content는 넘긴 본문 그대로다."""
        if not book.chapters:
            return
        await self._session.execute(
            insert(ChapterModel),
            [
                {
                    "book_version_id": version_id,
                    "chapter_no": chapter.chapter_no,
                    "title": chapter.title,
                    "first_sentence_idx": chapter.first_sentence_idx,
                    "last_sentence_idx": chapter.last_sentence_idx,
                    "content": chapter.content,
                }
                for chapter in book.chapters
            ],
        )

    async def _insert_scenes_and_embeddings(
        self, version_id: uuid.UUID, scenes: tuple[SceneToStore, ...]
    ) -> None:
        """장면을 한 번에 넣고, 돌려받은 장면의 id로 벡터를 한 번에 넣는다.

        파라미터의 목록으로 실행하면 SQLAlchemy가 여러 행을 묶은 INSERT로 보낸다. 그래서 장면의 수가
        늘어도 데이터베이스와 주고받는 횟수는 늘지 않는다.
        """
        if not scenes:
            return
        rows = await self._session.execute(
            _INSERT_SCENES,
            [
                {
                    "p_book_version_id": version_id,
                    "p_external_id": scene.external_id,
                    "p_start_sentence_idx": scene.start_sentence_idx,
                    "p_end_sentence_idx": scene.end_sentence_idx,
                    "p_caption": scene.caption,
                    "p_valence": _as_real(scene.valence),
                    "p_arousal": _as_real(scene.arousal),
                    "p_tags": None if scene.tags is None else list(scene.tags),
                    "p_gems": None if scene.gems is None else list(scene.gems),
                    "p_mentioned_tracks": [
                        {"title": track.title, "artist": track.artist}
                        for track in scene.mentioned_tracks
                    ],
                }
                for scene in scenes
            ],
        )
        scene_ids = {row.external_id: row.id for row in rows}
        embeddings = [
            {
                "p_scene_id": scene_ids[scene.external_id],
                "p_model_name": model_name,
                "p_embedding": list(values),
            }
            for scene in scenes
            for model_name, values in scene.embeddings.items()
        ]
        if embeddings:
            await self._session.execute(_INSERT_SCENE_EMBEDDINGS, embeddings)


def _as_real(value: float | None) -> float | None:
    """REAL(32비트 실수) 컬럼에 넣을 값. 32비트 실수로 반올림한 값이며 None은 그대로다.

    PostgreSQL은 64비트 실수를 REAL로 바꾸다 0이 아닌 값이 0이 되면 underflow 오류를 낸다. 그래서
    절댓값이 아주 작은 값(약 7e-46 미만)이 위치 없는 500이 되지 않도록, 컬럼이 담을 값으로 먼저
    반올림해 넘긴다. 그 값은 0이 된다. 다른 값은 데이터베이스가 반올림해 담을 값과 같다.
    """
    if value is None:
        return None
    (rounded,) = struct.unpack("f", struct.pack("f", value))
    return rounded


def get_books_repository(session: DbSession) -> BooksRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return BooksRepository(session)
