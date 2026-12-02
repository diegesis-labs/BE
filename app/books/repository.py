"""검증을 마친 책을 저장하고, 등록된 임베딩 모델과 저장된 책을 읽는 repository.

스키마는 docs/ARCHITECTURE.md 6절에, 저장의 순서는 docs/API.md 4.9절의 동작 순서에, 독자용 읽기의
대상과 순서는 docs/API.md 4.5절과 4.6절에 있다. 이 모듈이 지키는 것은 다음과 같다.

- 커밋하지 않는다. 트랜잭션의 경계는 get_db_session(app/core/database.py)이 정한다. 책의 정보, 새
  버전, 챕터, 장면, 벡터가 한 트랜잭션이어야 저장 중에 문제가 생겼을 때 전부 되돌려진다(ADR-019).
- 버전 번호를 읽기 전에 books의 행을 넣거나 갱신해서 잠근다. 같은 책의 동시 적재가 같은 번호를
  계산하지 않게 하기 위해서다(ADR-047).
- 이전 버전의 행은 지우거나 고치지 않는다. 바꾸는 것은 is_current 하나다(ADR-013).
- 등록된 모델을 담아 두지 않는다. SQL로 넣거나 뺀 모델이 다음 적재부터 반영되어야 한다(ADR-043).
- 묶음의 규격을 검사하지 않는다. 그것은 검증 로직(app/admin/)의 일이고, 데이터베이스의 제약이
  마지막 방어선이다. 그 제약의 위반은 삼키지 않고 그대로 올린다.
- 읽기는 SELECT만 보내고 행을 잠그지 않는다. 독자용 읽기는 is_current인 버전만 읽고, 한 기능이
  보내는 질의의 수는 책의 크기와 상관없이 같다. 읽은 결과를 담아 두지 않는다. 다시 적재한 책이
  다음 요청부터 보여야 하기 때문이다.
- 데이터베이스가 담을 수 없는 값(32비트를 넘는 번호, U+0000이나 짝이 없는 서로게이트가 든
  문자열)은 질의를 보내기 전에 가려 "없음"으로 돌려준다. 질의의 예외를 잡아 바꾸지 않는다. 실패한
  문장은 그 트랜잭션의 뒤 문장을 모두 실패시키고, 예외를 넓게 잡으면 다른 오류까지 숨기기
  때문이다(ADR-054).

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

import re
import struct
import uuid

from sqlalchemy import and_, bindparam, func, insert, select, update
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
from app.core.ports import (
    BookListEntry,
    BookOutline,
    BookToStore,
    ChapterBody,
    ChapterOutline,
    EmbeddingModelInfo,
    SceneToStore,
)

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


# PostgreSQL의 integer(32비트)가 담는 범위. 챕터와 버전의 번호는 이 타입의 컬럼이다.
_INTEGER_MIN = -(2**31)
_INTEGER_MAX = 2**31 - 1

# 데이터베이스가 담을 수 없는 글자. U+0000은 text에 담기지 않고, 짝이 없는 서로게이트는 UTF-8로
# 나타낼 수 없다(docs/GLOSSARY.md). 묶음의 검증(app/admin/validation.py)이 거부하는 글자와 같다.
_UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# 현재 버전(is_current)과 그 책을 잇는 조건. 독자용 읽기는 이 버전만 읽는다(ADR-013).
_CURRENT_VERSION_OF_BOOK = and_(
    BookVersionModel.book_id == BookModel.id, BookVersionModel.is_current.is_(True)
)


class BooksRepository:
    """BookStore와 BookReader(app/core/ports.py)를 구조적으로 만족한다.

    책이나 버전을 지우고 임베딩 모델을 넣고 빼는 메서드는 두지 않는다. 그 일은 SQL로만 한다
    (ADR-043, D-58). 장면과 옛 버전을 읽는 기능은 독자용 포트에 없다(ADR-056).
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

    async def list_books(self) -> list[BookListEntry]:
        """책과 현재 버전의 챕터 수를 처음 적재한 순서로 모두 돌려준다. 질의 하나로 읽는다.

        순서는 books.created_at의 오름차순이고, 같으면 id의 코드 포인트 순서다(ADR-054). id는
        COLLATE "C"로 비교한다. 데이터베이스의 로캘이 문장 부호를 건너뛰고 비교하면 운영과 테스트의
        순서가 달라지기 때문이다. updated_at으로 정렬하지 않는다. 다시 적재해도 순서가 그대로여야
        한다.
        """
        rows = await self._session.execute(
            select(
                BookModel.id,
                BookModel.title,
                BookModel.author,
                BookModel.language,
                func.count(ChapterModel.chapter_no).label("chapter_count"),
            )
            .join(BookVersionModel, _CURRENT_VERSION_OF_BOOK)
            .outerjoin(ChapterModel, ChapterModel.book_version_id == BookVersionModel.id)
            .group_by(BookModel.id)
            .order_by(BookModel.created_at, BookModel.id.collate("C"))
        )
        return [
            BookListEntry(
                id=row.id,
                title=row.title,
                author=row.author,
                language=row.language,
                chapter_count=row.chapter_count,
            )
            for row in rows
        ]

    async def get_book(self, book_id: str) -> BookOutline | None:
        """책 한 권의 정보와 현재 버전의 챕터 목록을 질의 하나로 읽는다. 없으면 None이다.

        챕터는 chapter_no의 오름차순이다. 챕터의 본문(content)은 읽지 않으며, 번호, 제목, 문장
        범위만 고른다. 책 정보와 챕터를 한 문장으로 읽으므로 그 사이에 다시 적재되어도 서로 다른
        버전의 값이 섞이지 않는다.
        """
        if not _storable_text(book_id):
            return None
        rows = (
            await self._session.execute(
                select(
                    BookModel.id,
                    BookModel.title,
                    BookModel.author,
                    BookModel.language,
                    BookVersionModel.version_no,
                    ChapterModel.chapter_no,
                    ChapterModel.title.label("chapter_title"),
                    ChapterModel.first_sentence_idx,
                    ChapterModel.last_sentence_idx,
                )
                .join(BookVersionModel, _CURRENT_VERSION_OF_BOOK)
                .join(ChapterModel, ChapterModel.book_version_id == BookVersionModel.id)
                .where(BookModel.id == book_id)
                .order_by(ChapterModel.chapter_no)
            )
        ).all()
        if not rows:
            return None
        first = rows[0]
        return BookOutline(
            id=first.id,
            title=first.title,
            author=first.author,
            language=first.language,
            version_no=first.version_no,
            chapters=tuple(
                ChapterOutline(
                    chapter_no=row.chapter_no,
                    title=row.chapter_title,
                    first_sentence_idx=row.first_sentence_idx,
                    last_sentence_idx=row.last_sentence_idx,
                )
                for row in rows
            ),
        )

    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody | None:
        """현재 버전의 챕터 하나를 본문과 함께 질의 하나로 읽는다. 없으면 None이다.

        본문은 chapters.content의 paragraphs 그대로이며, 문단이나 문장을 다시 나누거나 세지 않는다
        (ADR-012). 0, 음수, 마지막 번호보다 큰 번호는 그런 챕터가 없으므로 None이다.
        """
        if not _storable_text(book_id) or not _INTEGER_MIN <= chapter_no <= _INTEGER_MAX:
            return None
        row = (
            await self._session.execute(
                select(
                    BookVersionModel.book_id,
                    BookVersionModel.version_no,
                    ChapterModel.chapter_no,
                    ChapterModel.title,
                    ChapterModel.content,
                )
                .join(ChapterModel, ChapterModel.book_version_id == BookVersionModel.id)
                .where(
                    BookVersionModel.book_id == book_id,
                    BookVersionModel.is_current.is_(True),
                    ChapterModel.chapter_no == chapter_no,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        return ChapterBody(
            book_id=row.book_id,
            version_no=row.version_no,
            chapter_no=row.chapter_no,
            title=row.title,
            paragraphs=row.content["paragraphs"],
        )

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


def _storable_text(value: str) -> bool:
    """데이터베이스의 text에 담을 수 있는 문자열인지. 담을 수 없으면 그 값의 행도 있을 수 없다."""
    return _UNSTORABLE_CHARACTER.search(value) is None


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
