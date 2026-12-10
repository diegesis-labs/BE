"""검증을 마친 책을 저장하고, 등록된 임베딩 모델과 저장된 책을 읽고, 읽은 위치를 저장하고 읽고,
위치 알림이 쓸 장면과 장면의 벡터를 읽는 repository.

스키마는 docs/ARCHITECTURE.md 6절에, 저장의 순서는 docs/API.md 4.9절의 동작 순서에, 독자용 읽기의
대상과 순서는 docs/API.md 4.5절과 4.6절에, 관리자용 읽기의 대상과 순서는 docs/API.md 4.11절에, 읽은
위치를 저장하는 요청과 위치 알림이 장면을 읽는 자리는 docs/API.md 4.7절에 있다. 이 모듈이 지키는
것은 다음과 같다.

- 커밋하지 않는다. 트랜잭션의 경계는 get_db_session(app/core/database.py)이 정한다. 책의 정보, 새
  버전, 챕터, 장면, 벡터가 한 트랜잭션이어야 저장 중에 문제가 생겼을 때 전부 되돌려진다(ADR-019).
- 버전 번호를 읽기 전에 books의 행을 넣거나 갱신해서 잠근다. 같은 책의 동시 적재가 같은 번호를
  계산하지 않게 하기 위해서다(ADR-047).
- 이전 버전의 행은 지우거나 고치지 않는다. 바꾸는 것은 is_current 하나다(ADR-013).
- 등록된 모델을 담아 두지 않는다. SQL로 넣거나 뺀 모델이 다음 적재부터 반영되어야 한다(ADR-043).
- 묶음의 규격을 검사하지 않는다. 그것은 검증 로직(app/admin/)의 일이고, 데이터베이스의 제약이
  마지막 방어선이다. 그 제약의 위반은 삼키지 않고 그대로 올린다.
- 읽기는 SELECT만 보내고 행을 잠그지 않는다. 독자용 읽기와 위치 알림용 읽기는 is_current인
  버전만 읽고, 관리자용 읽기는 요청한 version_no의 버전을 읽는다(ADR-072). 한 기능이 보내는 질의의
  수는 책의 크기와 상관없이 같다. 읽은 결과를 담아 두지 않는다. 다시 적재한 책이 다음 요청부터
  보여야 하기 때문이다.
- 독자용 읽기와 관리자용 읽기는 벡터의 값(scene_embeddings.embedding)을 읽지 않는다. 그 읽기가
  벡터에 관해 읽는 것은 어느 장면에 어느 모델의 행이 있는지뿐이다(ADR-053). 벡터의 값을 읽는 것은
  위치 알림용 get_scene_vector 하나이며, 고른 장면 하나의 한 모델의 벡터만 읽는다(ADR-070). 그래서
  ORM 객체를 통째로 읽지 않고 필요한 컬럼만 고른다.
- 데이터베이스가 담을 수 없는 값(32비트를 넘는 번호, U+0000이나 짝이 없는 서로게이트가 든
  문자열)은 질의를 보내기 전에 가려 "없음"으로 돌려준다. 질의의 예외를 잡아 바꾸지 않는다. 실패한
  문장은 그 트랜잭션의 뒤 문장을 모두 실패시키고, 예외를 넓게 잡으면 다른 오류까지 숨기기
  때문이다(ADR-054).
- 언급된 곡의 항목과 쌍은 등록표(app/core/streaming.py)로 서로 바꾼다(ADR-075).
- 읽은 위치(reading_progress)는 사용자와 책의 쌍마다 한 줄이다. 저장은 INSERT ... ON CONFLICT DO
  UPDATE 한 문장으로 그 쌍의 줄만 넣거나 바꾸고, updated_at을 그때마다 now()로 적는다. 읽고 나서
  넣거나 바꾸는 두 문장으로 쓰면 동시에 온 두 요청이 둘 다 넣으려다 하나가 실패한다(ADR-071).
  책이나 챕터가 있는지, 문장 인덱스가 범위 안인지는 다시 확인하지 않는다. 검증은 service의 일이다.
  읽을 때 최신 버전의 범위로 가리지 않고 저장된 값을 그대로 돌려주며, 책을 다시 저장할 때 읽은
  위치를 지우거나 고치지 않는다(ADR-072).

ORM 객체가 아니라 문장을 실행하고, 포트의 레코드(app/core/ports.py)를 받고 돌려준다(ADR-029).
"""

import math
import re
import struct
import uuid
from collections.abc import Mapping, Sequence
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN, Decimal
from typing import Any

from sqlalchemy import ARRAY, Text, and_, bindparam, func, insert, null, select, update
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.books.models import (
    BookModel,
    BookVersionModel,
    ChapterModel,
    ReadingProgressModel,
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
    ChapterScenes,
    EmbeddingModelInfo,
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedChapterOutline,
    InspectedEmbeddingModel,
    InspectedScene,
    InspectedVersion,
    InspectedVersionEntry,
    MentionedTrack,
    ReadingPosition,
    SceneSpan,
    SceneToStore,
)
from app.core.streaming import fields_from_refs, read_refs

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
# 나타낼 수 없다(docs/GLOSSARY.md). 묶음의 검증(app/admin/validation_common.py)이 거부하는 글자와
# 같다.
_UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# 32비트 실수를 십진 표기로 적었다가 다시 읽어도 언제나 같은 값이 되는 유효 숫자의 자릿수.
_REAL_ROUND_TRIP_DIGITS = 9

# 현재 버전(is_current)과 그 책을 잇는 조건. 독자용 읽기는 이 버전만 읽는다(ADR-013).
_CURRENT_VERSION_OF_BOOK = and_(
    BookVersionModel.book_id == BookModel.id, BookVersionModel.is_current.is_(True)
)

# 책을 처음 적재한 순서. books.created_at의 오름차순이고, 같으면 id의 코드 포인트 순서다(ADR-054).
# id는 COLLATE "C"로 비교한다. 데이터베이스의 로캘이 문장 부호를 건너뛰고 비교하면 운영과 테스트의
# 순서가 달라지기 때문이다. 독자용 목록과 관리자용 목록이 이 순서를 함께 쓴다.
_FIRST_LOADED_ORDER = (BookModel.created_at, BookModel.id.collate("C"))

# 장면이 챕터에 걸쳤다는 조건. 같은 버전의 장면이고, 장면의 시작 문장이 챕터의 마지막 문장보다 뒤가
# 아니며, 장면의 끝 문장이 챕터의 첫 문장보다 앞이 아니다. 양 끝의 문장도 범위에 든다. 버전 요약의
# 챕터별 장면 수와 챕터 조회의 장면 목록이 이 조건 하나를 함께 쓴다. 두 곳에 따로 적으면 요약의 수와
# 조회의 목록 길이가 어긋날 수 있기 때문이다(docs/API.md 4.11절).
_SCENE_SPANS_CHAPTER = and_(
    SceneModel.book_version_id == ChapterModel.book_version_id,
    SceneModel.start_sentence_idx <= ChapterModel.last_sentence_idx,
    SceneModel.end_sentence_idx >= ChapterModel.first_sentence_idx,
)

# 임베딩 모델의 이름을 비교하는 방식. 책의 id와 같은 까닭으로 코드 포인트 순서로 비교한다.
_MODEL_NAME_ORDER = EmbeddingModelModel.name.collate("C")


class BooksRepository:
    """BookStore, BookReader, BookInspector, ReadingProgressStore, SceneReader(app/core/ports.py)를
    구조적으로 만족한다.

    책이나 버전을 지우고 임베딩 모델을 넣고 빼는 메서드는 두지 않는다. 그 일은 SQL로만 한다
    (ADR-043, D-58). 독자용 포트(BookReader)에는 장면과 옛 버전을 읽는 기능이 없다(ADR-056). 장면은
    관리자용 포트(BookInspector)와 위치 알림용 포트(SceneReader)가 읽으며, 위치 알림용 포트는 최신
    버전의 장면만 읽는다(ADR-070, ADR-072).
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

        순서는 처음 적재한 순서(_FIRST_LOADED_ORDER)다. updated_at으로 정렬하지 않는다. 다시
        적재해도 순서가 그대로여야 한다.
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
            .order_by(*_FIRST_LOADED_ORDER)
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
        if not _storable_text(book_id) or not _storable_integer(chapter_no):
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

    async def save_position(
        self, user_id: uuid.UUID, book_id: str, position: ReadingPosition
    ) -> None:
        """그 사용자와 책의 읽은 위치를 넣거나 바꾼다. 문장 하나이고, 커밋하지 않는다.

        INSERT ... ON CONFLICT (user_id, book_id) DO UPDATE로 그 쌍의 줄만 다룬다. updated_at은 넣을
        때에도 바꿀 때에도 데이터베이스의 now()다. 검증을 마친 값만 받으므로 책이나 챕터를 찾지
        않는다. 없는 사용자나 없는 책이면 외래 키 위반이 그대로 올라간다(ADR-071).
        """
        statement = pg_insert(ReadingProgressModel).values(
            user_id=user_id,
            book_id=book_id,
            chapter_no=position.chapter_no,
            first_sentence_idx=position.first_sentence_idx,
            updated_at=func.now(),
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[ReadingProgressModel.user_id, ReadingProgressModel.book_id],
                set_={
                    "chapter_no": statement.excluded.chapter_no,
                    "first_sentence_idx": statement.excluded.first_sentence_idx,
                    "updated_at": func.now(),
                },
            )
        )

    async def get_position(self, user_id: uuid.UUID, book_id: str) -> ReadingPosition | None:
        """그 사용자와 책의 읽은 위치를 문장 하나로 읽는다. 저장한 적이 없으면 None이다.

        저장된 값을 그대로 돌려준다. 책의 최신 버전의 범위 안인지는 가리지 않으므로 책, 버전,
        챕터를 함께 읽지 않는다. 그 일은 service가 한다(ADR-072). 데이터베이스가 담을 수 없는 책
        ID는 그런 줄이 있을 수 없으므로 문장을 보내지 않고 None을 돌려준다.
        """
        if not _storable_text(book_id):
            return None
        row = (
            await self._session.execute(
                select(
                    ReadingProgressModel.chapter_no, ReadingProgressModel.first_sentence_idx
                ).where(
                    ReadingProgressModel.user_id == user_id,
                    ReadingProgressModel.book_id == book_id,
                )
            )
        ).one_or_none()
        if row is None:
            return None
        return ReadingPosition(chapter_no=row.chapter_no, first_sentence_idx=row.first_sentence_idx)

    async def find_scenes(
        self, book_id: str, chapter_no: int, first_sentence_idx: int, last_sentence_idx: int
    ) -> ChapterScenes | None:
        """최신 버전의 챕터 하나의 문장 범위와, 받은 범위에 겹치는 장면을 문장 하나로 읽는다.

        챕터의 행에 겹치는 장면을 바깥 조인한다. 그래서 겹치는 장면이 없는 챕터도 행 하나로 나오고,
        그때 scenes는 빈 튜플이다. 행이 없으면 그런 책이나 챕터가 없으므로 None이다. 챕터를 찾는
        조건은 get_chapter와 같다(is_current인 버전, 그 번호의 챕터).

        - 겹침은 장면의 start_sentence_idx가 받은 last_sentence_idx 이하이고 장면의
          end_sentence_idx가 받은 first_sentence_idx 이상인 것이다. 양 끝의 문장도 범위에 든다.
        - 받은 범위가 챕터 안인지, 순서가 뒤바뀌었는지는 보지 않고, 장면을 챕터의 범위로 자르지
          않는다. 그것은 돌려받은 챕터의 범위로 service가 가린다(ADR-072).
        - 장면은 start_sentence_idx의 오름차순이고, 같으면 장면 ID(scenes.id)의 순서다.
        - 장면 선택에 쓰는 값(ID, 범위, 언급된 곡)만 고른다. 캡션, 평가 라벨, 벡터는 읽지 않는다.
          언급된 곡은 관리자용 읽기와 같은 함수(_mentioned_tracks_from_json)로 되돌린다.
        - 담을 수 없는 책 ID와 32비트를 넘는 챕터 번호는 문장을 보내지 않고 None이다. 문장 인덱스는
          32비트 정수의 범위로 좁혀서 견준다(_integer_bound). integer 열과 견줄 값이 32비트를 넘으면
          보내지 못하기 때문이다. 그래서 큰 문장 인덱스에도 챕터의 범위를 돌려준다(ADR-054).
        """
        if not _storable_text(book_id) or not _storable_integer(chapter_no):
            return None
        rows = (
            await self._session.execute(
                select(
                    ChapterModel.first_sentence_idx.label("chapter_first_sentence_idx"),
                    ChapterModel.last_sentence_idx.label("chapter_last_sentence_idx"),
                    SceneModel.id.label("scene_id"),
                    SceneModel.start_sentence_idx,
                    SceneModel.end_sentence_idx,
                    SceneModel.mentioned_tracks,
                )
                .select_from(BookVersionModel)
                .join(ChapterModel, ChapterModel.book_version_id == BookVersionModel.id)
                .outerjoin(
                    SceneModel,
                    and_(
                        SceneModel.book_version_id == ChapterModel.book_version_id,
                        SceneModel.start_sentence_idx <= _integer_bound(last_sentence_idx),
                        SceneModel.end_sentence_idx >= _integer_bound(first_sentence_idx),
                    ),
                )
                .where(
                    BookVersionModel.book_id == book_id,
                    BookVersionModel.is_current.is_(True),
                    ChapterModel.chapter_no == chapter_no,
                )
                .order_by(SceneModel.start_sentence_idx, SceneModel.id)
            )
        ).all()
        if not rows:
            return None
        first = rows[0]
        return ChapterScenes(
            first_sentence_idx=first.chapter_first_sentence_idx,
            last_sentence_idx=first.chapter_last_sentence_idx,
            scenes=tuple(
                SceneSpan(
                    id=row.scene_id,
                    start_sentence_idx=row.start_sentence_idx,
                    end_sentence_idx=row.end_sentence_idx,
                    mentioned_tracks=_mentioned_tracks_from_json(row.mentioned_tracks),
                )
                for row in rows
                if row.scene_id is not None
            ),
        )

    async def get_scene_vector(
        self, scene_id: uuid.UUID, embedding_model_id: int
    ) -> Sequence[float] | None:
        """그 장면에 저장된 그 모델의 벡터를 문장 하나로 읽는다. 없으면 None이다.

        scene_embeddings에서 장면과 모델이 모두 같은 행만 찾는다. 다른 모델의 벡터를 대신 돌려주지
        않는다. 벡터는 저장된 값 그대로이며, 벡터의 열의 타입(pgvector)이 list[float]로 돌려준다.
        32비트를 넘는 모델 ID는 그런 행이 있을 수 없으므로 문장을 보내지 않고 None이다(ADR-054).
        """
        if not _storable_integer(embedding_model_id):
            return None
        return await self._session.scalar(
            select(SceneEmbeddingModel.embedding).where(
                SceneEmbeddingModel.scene_id == scene_id,
                SceneEmbeddingModel.embedding_model_id == embedding_model_id,
            )
        )

    async def inspect_books(self) -> list[InspectedBookEntry]:
        """책마다 책 정보, 최신 버전의 번호, 버전의 수를 처음 적재한 순서로 질의 하나로 읽는다.

        순서는 독자용 목록과 같다(_FIRST_LOADED_ORDER). 책 정보와 두 시각은 books의 값이다(ADR-047).
        """
        rows = await self._session.execute(
            select(
                BookModel.id,
                BookModel.title,
                BookModel.author,
                BookModel.language,
                BookModel.created_at,
                BookModel.updated_at,
                func.max(BookVersionModel.version_no)
                .filter(BookVersionModel.is_current.is_(True))
                .label("current_version_no"),
                func.count(BookVersionModel.id).label("version_count"),
            )
            .join(BookVersionModel, BookVersionModel.book_id == BookModel.id)
            .group_by(BookModel.id)
            .order_by(*_FIRST_LOADED_ORDER)
        )
        return [
            InspectedBookEntry(
                id=row.id,
                title=row.title,
                author=row.author,
                language=row.language,
                current_version_no=row.current_version_no,
                version_count=row.version_count,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]

    async def inspect_book(self, book_id: str) -> InspectedBook | None:
        """책 한 권의 정보와 버전의 목록을 질의 하나로 읽는다. 없으면 None이다.

        버전은 version_no의 내림차순이다. 책 정보와 두 시각은 books의 값이다(ADR-047).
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
                    BookModel.created_at,
                    BookModel.updated_at,
                    BookVersionModel.version_no,
                    BookVersionModel.is_current,
                    BookVersionModel.created_at.label("version_created_at"),
                )
                .join(BookVersionModel, BookVersionModel.book_id == BookModel.id)
                .where(BookModel.id == book_id)
                .order_by(BookVersionModel.version_no.desc())
            )
        ).all()
        if not rows:
            return None
        first = rows[0]
        return InspectedBook(
            id=first.id,
            title=first.title,
            author=first.author,
            language=first.language,
            created_at=first.created_at,
            updated_at=first.updated_at,
            versions=tuple(
                InspectedVersionEntry(
                    version_no=row.version_no,
                    is_current=row.is_current,
                    created_at=row.version_created_at,
                )
                for row in rows
            ),
        )

    async def inspect_version(self, book_id: str, version_no: int) -> InspectedVersion | None:
        """버전 하나의 요약을 질의 셋으로 읽는다. 없으면 None이다.

        1. 그 버전과 그 버전의 장면 수를 읽는다. 없으면 여기에서 None을 돌려준다.
        2. 1이 읽은 버전의 id로 챕터와, 챕터마다 걸친 장면의 수(_SCENE_SPANS_CHAPTER)를 읽는다.
           장면이 걸치지 않은 챕터도 0으로 나오도록 장면을 바깥 조인한다. 본문은 읽지 않는다.
        3. 1이 읽은 버전의 id로, 그 버전의 장면에 벡터가 있는 모델과 그 장면의 수를 읽는다. 벡터가
           없는 모델은 나오지 않는다. 벡터의 값은 읽지 않는다(ADR-053).

        챕터 수는 2의 행 수이고, 문장 수는 2의 last_sentence_idx 가운데 가장 큰 값에 1을 더한
        값이다. 본문을 읽어서 세지 않는다.
        """
        if not _storable_text(book_id) or not _storable_integer(version_no):
            return None
        version = (
            await self._session.execute(
                select(
                    BookVersionModel.id,
                    BookVersionModel.book_id,
                    BookVersionModel.version_no,
                    BookVersionModel.is_current,
                    BookVersionModel.created_at,
                    select(func.count())
                    .select_from(SceneModel)
                    .where(SceneModel.book_version_id == BookVersionModel.id)
                    .scalar_subquery()
                    .label("scene_count"),
                ).where(
                    BookVersionModel.book_id == book_id,
                    BookVersionModel.version_no == version_no,
                )
            )
        ).one_or_none()
        if version is None:
            return None
        chapters = (
            await self._session.execute(
                select(
                    ChapterModel.chapter_no,
                    ChapterModel.title,
                    ChapterModel.first_sentence_idx,
                    ChapterModel.last_sentence_idx,
                    func.count(SceneModel.id).label("scene_count"),
                )
                .outerjoin(SceneModel, _SCENE_SPANS_CHAPTER)
                .where(ChapterModel.book_version_id == version.id)
                .group_by(ChapterModel.book_version_id, ChapterModel.chapter_no)
                .order_by(ChapterModel.chapter_no)
            )
        ).all()
        models = await self._session.execute(
            select(
                EmbeddingModelModel.name,
                EmbeddingModelModel.dim,
                func.count().label("scene_count"),
            )
            .select_from(SceneEmbeddingModel)
            .join(SceneModel, SceneModel.id == SceneEmbeddingModel.scene_id)
            .join(
                EmbeddingModelModel,
                EmbeddingModelModel.id == SceneEmbeddingModel.embedding_model_id,
            )
            .where(SceneModel.book_version_id == version.id)
            .group_by(EmbeddingModelModel.id)
            .order_by(_MODEL_NAME_ORDER)
        )
        return InspectedVersion(
            book_id=version.book_id,
            version_no=version.version_no,
            is_current=version.is_current,
            created_at=version.created_at,
            chapter_count=len(chapters),
            sentence_count=max(row.last_sentence_idx for row in chapters) + 1,
            scene_count=version.scene_count,
            chapters=tuple(
                InspectedChapterOutline(
                    chapter_no=row.chapter_no,
                    title=row.title,
                    first_sentence_idx=row.first_sentence_idx,
                    last_sentence_idx=row.last_sentence_idx,
                    scene_count=row.scene_count,
                )
                for row in chapters
            ),
            embedding_models=tuple(
                InspectedEmbeddingModel(name=row.name, dim=row.dim, scene_count=row.scene_count)
                for row in models
            ),
        )

    async def inspect_chapter(
        self, book_id: str, version_no: int, chapter_no: int
    ) -> InspectedChapter | None:
        """버전의 챕터 하나의 본문과 그 챕터에 걸친 장면을 질의 둘로 읽는다. 없으면 None이다.

        1. 그 버전의 챕터를 본문과 함께 읽는다. 없으면 여기에서 None을 돌려준다.
        2. 1이 읽은 버전의 id와 챕터 번호로, 그 챕터에 걸친 장면(_SCENE_SPANS_CHAPTER)과 장면마다
           벡터가 있는 모델의 이름을 읽는다. 장면은 start_sentence_idx의 오름차순이고, 범위는 챕터에
           맞춰 자르지 않는다(ADR-053). 모델의 이름은 장면마다 이름의 오름차순으로 모으며, 벡터의
           값은 읽지 않는다. 벡터가 없는 장면도 빠지지 않도록 벡터를 바깥 조인하고, 그때 생기는
           NULL은 이름의 목록에서 뺀다.

        장면이 걸치지 않은 챕터는 None이 아니라 scenes가 빈 튜플이다.
        """
        if (
            not _storable_text(book_id)
            or not _storable_integer(version_no)
            or not _storable_integer(chapter_no)
        ):
            return None
        chapter = (
            await self._session.execute(
                select(
                    BookVersionModel.id.label("version_id"),
                    BookVersionModel.book_id,
                    BookVersionModel.version_no,
                    ChapterModel.chapter_no,
                    ChapterModel.title,
                    ChapterModel.first_sentence_idx,
                    ChapterModel.last_sentence_idx,
                    ChapterModel.content,
                )
                .join(ChapterModel, ChapterModel.book_version_id == BookVersionModel.id)
                .where(
                    BookVersionModel.book_id == book_id,
                    BookVersionModel.version_no == version_no,
                    ChapterModel.chapter_no == chapter_no,
                )
            )
        ).one_or_none()
        if chapter is None:
            return None
        model_names = func.array_remove(
            func.array_agg(aggregate_order_by(EmbeddingModelModel.name, _MODEL_NAME_ORDER)),
            null(),
            type_=ARRAY(Text),
        )
        scenes = await self._session.execute(
            select(
                SceneModel.external_id,
                SceneModel.start_sentence_idx,
                SceneModel.end_sentence_idx,
                SceneModel.caption,
                SceneModel.valence,
                SceneModel.arousal,
                SceneModel.tags,
                SceneModel.gems,
                SceneModel.mentioned_tracks,
                model_names.label("model_names"),
            )
            .select_from(ChapterModel)
            .join(SceneModel, _SCENE_SPANS_CHAPTER)
            .outerjoin(SceneEmbeddingModel, SceneEmbeddingModel.scene_id == SceneModel.id)
            .outerjoin(
                EmbeddingModelModel,
                EmbeddingModelModel.id == SceneEmbeddingModel.embedding_model_id,
            )
            .where(
                ChapterModel.book_version_id == chapter.version_id,
                ChapterModel.chapter_no == chapter.chapter_no,
            )
            .group_by(SceneModel.id)
            .order_by(SceneModel.start_sentence_idx, SceneModel.external_id.collate("C"))
        )
        return InspectedChapter(
            book_id=chapter.book_id,
            version_no=chapter.version_no,
            chapter_no=chapter.chapter_no,
            title=chapter.title,
            first_sentence_idx=chapter.first_sentence_idx,
            last_sentence_idx=chapter.last_sentence_idx,
            paragraphs=chapter.content["paragraphs"],
            scenes=tuple(
                InspectedScene(
                    external_id=row.external_id,
                    start_sentence_idx=row.start_sentence_idx,
                    end_sentence_idx=row.end_sentence_idx,
                    caption=row.caption,
                    valence=_from_real(row.valence),
                    arousal=_from_real(row.arousal),
                    tags=None if row.tags is None else tuple(row.tags),
                    gems=None if row.gems is None else tuple(row.gems),
                    mentioned_tracks=_mentioned_tracks_from_json(row.mentioned_tracks),
                    embedding_models=tuple(row.model_names),
                )
                for row in scenes
            ),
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

        언급된 곡의 항목은 title, artist와 등록표의 모든 필드를 키로 가진다(fields_from_refs). 쌍이
        없는 서비스의 필드도 키를 빼지 않고 JSON의 null을 담으며, artist가 없어도 null을 담는다.
        곡의 순서와 수는 받은 그대로이고, 같은 곡 ID의 곡을 하나로 줄이지 않는다(ADR-068).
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
                        {
                            "title": track.title,
                            "artist": track.artist,
                            **fields_from_refs(track.refs),
                        }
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


def _mentioned_tracks_from_json(items: Sequence[Mapping[str, Any]]) -> tuple[MentionedTrack, ...]:
    """저장된 scenes.mentioned_tracks의 목록을 언급된 곡의 튜플로 바꾼다.

    곡의 순서와 수는 저장된 그대로다. artist 키가 없거나 null이면 artist는 None이다. 쌍은 등록표의
    기능(read_refs)으로 읽으므로 등록표의 순서이고, 표에 없는 키는 읽지 않는다. 장면을 읽는 기능은
    모두 이 함수를 써서, 읽는 곳마다 같은 곡을 돌려준다.

    - 등록표의 필드가 없는 항목은 쌍이 없는 곡이며 오류가 아니다. 이 모양은 스트리밍 서비스의 곡
      ID를 받기 전에 적재된 장면의 항목이고, 저장된 값을 고치지 않고 그대로 읽는다(ADR-068).
    - 형식을 따지지 않는다. read_refs가 돌려주는 invalid_fields는 보지 않으므로, SQL로 넣은 형식이
      틀린 값은 예외 없이 쌍이 없는 곡으로 읽힌다. 형식의 검사는 적재할 때 검증 로직이 끝낸
      일이고, 읽기가 저장된 값 때문에 실패하면 그 챕터를 볼 길이 없어진다.
    """
    return tuple(
        MentionedTrack(title=item["title"], artist=item.get("artist"), refs=read_refs(item).refs)
        for item in items
    )


def _storable_text(value: str) -> bool:
    """데이터베이스의 text에 담을 수 있는 문자열인지. 담을 수 없으면 그 값의 행도 있을 수 없다."""
    return _UNSTORABLE_CHARACTER.search(value) is None


def _storable_integer(value: int) -> bool:
    """데이터베이스의 integer(32비트)에 담을 수 있는 번호인지. 담을 수 없으면 그 행도 없다."""
    return _INTEGER_MIN <= value <= _INTEGER_MAX


def _integer_bound(value: int) -> int:
    """integer(32비트) 열과 견주려고 32비트 정수의 범위로 좁힌 값.

    열의 값은 모두 이 범위 안이므로, 범위 밖의 값과 견준 결과는 좁힌 값과 견준 결과와 같다. 다만
    열의 값이 그 범위의 끝 값과 같을 때에는 다를 수 있다. 문장 인덱스가 범위 밖이면 service가 범위
    위반으로 끝내므로, 그때의 결과는 쓰이지 않는다(ADR-054).
    """
    return min(max(value, _INTEGER_MIN), _INTEGER_MAX)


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


def _from_real(value: float | None) -> float | None:
    """REAL(32비트 실수) 컬럼에서 읽은 값을, 같은 32비트 실수가 되는 가장 짧은 십진 표기의 값으로.

    _as_real의 짝이다. asyncpg는 REAL을 64비트 실수로 넓혀 돌려주므로, 묶음에 -0.6으로 적은 값이
    -0.6000000238418579가 된다. 유효 숫자를 한 자리씩 늘려 같은 32비트 실수로 돌아오는 첫 표기를
    고르므로, 32비트 실수가 담는 자릿수 안에서 적은 값은 적은 그대로 나온다(docs/API.md 4.11절).

    자릿수마다 읽은 값을 사이에 둔 두 표기(내림과 올림)를 가까운 것부터 시험한다. 2의 거듭제곱에서는
    아래쪽 반올림 구간이 위쪽의 절반이라, 가장 가까운 표기만 시험하면 반대쪽의 더 짧은 표기를
    놓친다(2^-96). 0은 부호와 함께, None과 유한하지 않은 값은 그대로 돌려준다.
    """
    if value is None or value == 0 or not math.isfinite(value):
        return value
    stored = struct.pack("f", value)
    exact = Decimal(value)
    for digits in range(1, _REAL_ROUND_TRIP_DIGITS + 1):
        unit = Decimal(1).scaleb(exact.adjusted() - digits + 1)
        for rounding in (ROUND_HALF_EVEN, ROUND_FLOOR, ROUND_CEILING):
            candidate = float(exact.quantize(unit, rounding))
            if struct.pack("f", candidate) == stored:
                return candidate
    return float(f"{value:.{_REAL_ROUND_TRIP_DIGITS}g}")


def get_books_repository(session: DbSession) -> BooksRepository:
    """요청의 세션으로 만든 repository. FastAPI 의존성이다(ADR-033)."""
    return BooksRepository(session)
