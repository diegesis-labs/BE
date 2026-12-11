"""책을 저장하는 repository(app/books/repository.py)의 통합 테스트.

TC-3.1.8부터 TC-3.1.12까지를 docs/backlog/epic-3/testcase.md의 합격 기준대로 확인한다. 스키마는
docs/ARCHITECTURE.md 6절에, 저장의 순서는 docs/API.md 4.9절의 동작 순서에 있다.

- 확인은 repository를 거치지 않고 SQL로 한다. repository가 저장한 것을 repository로 읽으면 둘이
  함께 틀려도 초록이기 때문이다.
- repository는 커밋하지 않는다. 그래서 저장한 것을 확인하는 테스트는 그 세션을 직접 커밋한 뒤 다른
  연결로 읽는다.
- 비어 있는 컬럼은 SQL의 NULL인지로 본다. JSONB 컬럼에 JSON의 null이 들어가도 값을 파이썬으로 읽으면
  None이 되어 SQL의 NULL과 가려낼 수 없으므로, JSONB는 `::text`로 읽어 SQL의 NULL(None)과 JSON의
  null("null")을 가른다.
"""

import asyncio
import json
import uuid
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, assert_type

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.books.models import ChapterModel
from app.books.repository import BooksRepository
from app.core.ports import BookToStore, EmbeddingModelInfo, MentionedTrack, SceneToStore
from tests.support.bundles import normal_book_to_store, unit_vector

pytestmark = pytest.mark.integration

BOOK_ID = "sample-novel"

# embedding_models를 뺀, 책 한 권을 저장하면 행이 생기는 다섯 테이블.
BOOK_TABLES = ("books", "book_versions", "chapters", "scenes", "scene_embeddings")

# 둘째 저장이 잠금에서 기다리는지를 보는 시간. 책 한 권의 저장은 이보다 훨씬 빨리 끝난다.
WAIT_BEFORE_COMMIT_SECONDS = 0.5
# 잠금이 풀린 뒤 둘째 저장을 기다리는 상한. 교착에 빠져도 테스트가 멈추지 않게 한다.
SAVE_TIMEOUT_SECONDS = 10.0


class _SqlNull:
    """SQL의 NULL. JSON의 null(None)과 가르기 위한 표시다."""

    def __repr__(self) -> str:
        return "SQL_NULL"


SQL_NULL = _SqlNull()


def float32(values: Sequence[float]) -> list[float]:
    """32비트 실수로 반올림한 값. vector 컬럼은 값을 32비트 실수로 담는다."""
    return array("f", values).tolist()


# 평가 라벨을 담은 장면과 언급된 곡을 담은 장면(TC-3.1.8). 저장을 시험하므로 범위가 다른 장면과
# 겹쳐도 된다(범위는 검증 로직이 본다).
LABELED_SCENE = SceneToStore(
    external_id="s4",
    start_sentence_idx=3,
    end_sentence_idx=3,
    caption="calm, soft ambient pad, peaceful",
    valence=0.25,
    arousal=-0.5,
    tags=("calm", "soft"),
    gems=("peacefulness", "nostalgia"),
    mentioned_tracks=(),
    embeddings={"muq-mulan": unit_vector(512, seed=4004)},
)
MENTIONING_SCENE = SceneToStore(
    external_id="s5",
    start_sentence_idx=2,
    end_sentence_idx=3,
    caption="gentle 1960s acoustic folk rock, wistful and nostalgic",
    valence=None,
    arousal=None,
    tags=None,
    gems=None,
    mentioned_tracks=(
        MentionedTrack(title="Norwegian Wood (This Bird Has Flown)", artist="The Beatles"),
        MentionedTrack(title="Michelle", artist=None),
    ),
    embeddings={"muq-mulan": unit_vector(512, seed=4005)},
)


# --- SQL로 읽기 ------------------------------------------------------------------


@dataclass(frozen=True)
class StoredBook:
    id: str
    title: str
    author: str | None
    language: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StoredVersion:
    id: uuid.UUID
    version_no: int
    is_current: bool


@dataclass(frozen=True)
class StoredScene:
    """scenes의 한 행. 비어 있는 컬럼은 SQL_NULL이고, JSONB 컬럼은 JSON으로 읽은 값이다."""

    start_sentence_idx: int
    end_sentence_idx: int
    caption: str
    valence: object
    arousal: object
    tags: object
    gems: object
    mentioned_tracks: object


def json_or_sql_null(value: str | None) -> object:
    """`::text`로 읽은 JSONB 컬럼의 값. SQL의 NULL이면 SQL_NULL이다."""
    return SQL_NULL if value is None else json.loads(value)


def expected_scene(scene: SceneToStore) -> StoredScene:
    """넘긴 장면이 scenes에 저장되었을 때의 모양(docs/ARCHITECTURE.md 6절).

    평가 라벨이 없으면 SQL의 NULL이고, mentioned_tracks는 {"title", "artist", "spotify_track_id"}의
    목록이며 언급된 곡이 없으면 빈 목록이다. 이 파일의 책에는 곡 ID가 없으므로 spotify_track_id는
    언제나 JSON의 null이다.
    """
    return StoredScene(
        start_sentence_idx=scene.start_sentence_idx,
        end_sentence_idx=scene.end_sentence_idx,
        caption=scene.caption,
        valence=SQL_NULL if scene.valence is None else scene.valence,
        arousal=SQL_NULL if scene.arousal is None else scene.arousal,
        tags=SQL_NULL if scene.tags is None else list(scene.tags),
        gems=SQL_NULL if scene.gems is None else list(scene.gems),
        mentioned_tracks=[
            {"title": track.title, "artist": track.artist, "spotify_track_id": None}
            for track in scene.mentioned_tracks
        ],
    )


def expected_vectors(book: BookToStore) -> dict[tuple[str, str], list[float]]:
    """(장면의 external_id, 모델 이름)에서 저장되었어야 할 벡터로."""
    return {
        (scene.external_id, model): float32(values)
        for scene in book.scenes
        for model, values in scene.embeddings.items()
    }


async def stored_books(engine: AsyncEngine) -> list[StoredBook]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT id, title, author, language, created_at, updated_at FROM books ORDER BY id"
            )
        )
        return [StoredBook(*row) for row in rows]


async def stored_versions(engine: AsyncEngine, book_id: str = BOOK_ID) -> list[StoredVersion]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT id, version_no, is_current FROM book_versions "
                "WHERE book_id = :book_id ORDER BY version_no"
            ),
            {"book_id": book_id},
        )
        return [StoredVersion(*row) for row in rows]


async def stored_chapters(
    engine: AsyncEngine, version_id: uuid.UUID
) -> list[tuple[int, str, int, int, object]]:
    """(chapter_no, title, first_sentence_idx, last_sentence_idx, content)의 목록. 번호 순이다."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT chapter_no, title, first_sentence_idx, last_sentence_idx, content::text "
                "FROM chapters WHERE book_version_id = :version_id ORDER BY chapter_no"
            ),
            {"version_id": version_id},
        )
        return [
            (no, title, first, last, json_or_sql_null(content))
            for no, title, first, last, content in rows
        ]


async def stored_scenes(engine: AsyncEngine, version_id: uuid.UUID) -> dict[str, StoredScene]:
    """external_id에서 그 장면의 행으로."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT external_id, start_sentence_idx, end_sentence_idx, caption, valence, "
                "arousal, tags::text, gems::text, mentioned_tracks::text "
                "FROM scenes WHERE book_version_id = :version_id"
            ),
            {"version_id": version_id},
        )
        scenes: dict[str, StoredScene] = {}
        for row in rows:
            external_id, start, end, caption, valence, arousal, tags, gems, mentioned = row
            assert external_id not in scenes
            scenes[external_id] = StoredScene(
                start_sentence_idx=start,
                end_sentence_idx=end,
                caption=caption,
                valence=SQL_NULL if valence is None else valence,
                arousal=SQL_NULL if arousal is None else arousal,
                tags=json_or_sql_null(tags),
                gems=json_or_sql_null(gems),
                mentioned_tracks=json_or_sql_null(mentioned),
            )
        return scenes


async def stored_vectors(
    engine: AsyncEngine, version_id: uuid.UUID
) -> dict[tuple[str, str], list[float]]:
    """(장면의 external_id, 모델 이름)에서 저장된 벡터로."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT s.external_id, m.name, e.embedding::real[] "
                "FROM scene_embeddings e "
                "JOIN scenes s ON s.id = e.scene_id "
                "JOIN embedding_models m ON m.id = e.embedding_model_id "
                "WHERE s.book_version_id = :version_id"
            ),
            {"version_id": version_id},
        )
        vectors: dict[tuple[str, str], list[float]] = {}
        for external_id, model, values in rows:
            assert (external_id, model) not in vectors
            vectors[(external_id, model)] = list(values)
        return vectors


async def row_counts(engine: AsyncEngine) -> dict[str, int]:
    async with engine.connect() as connection:
        return {
            table: int(await connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)
            for table in BOOK_TABLES
        }


async def save_and_commit(
    session_factory: async_sessionmaker[AsyncSession], book: BookToStore
) -> int:
    """새 세션에서 책을 저장하고 커밋한다. 저장은 커밋하지 않으므로 테스트가 커밋한다."""
    async with session_factory() as session:
        version_no = await BooksRepository(session).save_book_version(book)
        await session.commit()
    return version_no


# --- TC-3.1.8 ------------------------------------------------------------------------


async def test_save_book_version_stores_the_book_as_version_1(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-3.1.8: 정상 묶음의 책에 평가 라벨을 담은 장면과 언급된 곡을 담은 장면을 더해 저장한다."""
    plain = normal_book_to_store()
    book = replace(plain, scenes=(*plain.scenes, LABELED_SCENE, MENTIONING_SCENE))

    version_no = await save_and_commit(db_session_factory, book)

    assert version_no == 1
    assert [
        (row.id, row.title, row.author, row.language) for row in await stored_books(db_engine)
    ] == [(BOOK_ID, "견본 소설", "견본 작가", "ko")]
    versions = await stored_versions(db_engine)
    assert [(version.version_no, version.is_current) for version in versions] == [(1, True)]
    version_id = versions[0].id

    # 챕터의 양 끝 문장 인덱스는 넘긴 값이고, content는 넘긴 본문 그대로다.
    chapters = await stored_chapters(db_engine, version_id)
    assert chapters == [
        (1, "제1장", 0, 5, book.chapters[0].content),
        (2, "제2장", 6, 9, book.chapters[1].content),
    ]
    assert all(content != {"paragraphs": []} for *_, content in chapters)

    scenes = await stored_scenes(db_engine, version_id)
    assert scenes == {scene.external_id: expected_scene(scene) for scene in book.scenes}
    # 평가 라벨이 없는 장면의 네 컬럼은 SQL의 NULL이다. 0이나 []나 JSON의 null이 아니다.
    for external_id in ("s1", "s2", "s3", "s5"):
        scene = scenes[external_id]
        assert (scene.valence, scene.arousal, scene.tags, scene.gems) == (SQL_NULL,) * 4
    labeled = scenes["s4"]
    assert (labeled.valence, labeled.arousal, labeled.tags, labeled.gems) == (
        0.25,
        -0.5,
        ["calm", "soft"],
        ["peacefulness", "nostalgia"],
    )
    # 언급된 곡이 없는 장면은 빈 목록이며 NULL이 아니다. 언급된 곡은 받은 순서대로 담는다.
    for external_id in ("s1", "s2", "s3", "s4"):
        assert scenes[external_id].mentioned_tracks == []
    assert scenes["s5"].mentioned_tracks == [
        {
            "title": "Norwegian Wood (This Bird Has Flown)",
            "artist": "The Beatles",
            "spotify_track_id": None,
        },
        {"title": "Michelle", "artist": None, "spotify_track_id": None},
    ]

    # 벡터는 장면마다 한 행이고, 장면마다 다른 넘긴 값이 32비트 실수의 오차 안에서 그대로 있다.
    vectors = await stored_vectors(db_engine, version_id)
    assert vectors == expected_vectors(book)
    assert len({tuple(values) for values in vectors.values()}) == len(book.scenes) == 5


async def test_chapter_model_reads_content_as_an_object_holding_paragraphs(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """1차 리뷰 ARC-1. content는 `{"paragraphs": [...]}`인 객체다(docs/ARCHITECTURE.md 6절).

    챕터를 조회하는 경로는 모델(ChapterModel)로 읽은 content에서 paragraphs를 꺼낸다. 그래서 모델의
    타입이 그 모양을 가리켜야 한다. 값은 처음부터 객체였으므로 실행은 언제나 통과하고, 모델의 타입이
    배열이면 pyright가 아래의 `content["paragraphs"]`를 거부한다. 타입을 Any로 풀면 그 줄은
    통과하므로, assert_type으로 타입 자체를 pyright에게 확인받는다(4차 리뷰 TST-8).
    """
    book = normal_book_to_store()
    await save_and_commit(db_session_factory, book)

    async with db_session_factory() as session:
        chapters = await session.scalars(select(ChapterModel).order_by(ChapterModel.chapter_no))
        contents = [chapter.content for chapter in chapters]

    assert_type(contents, list[dict[str, Any]])

    assert [set(content) for content in contents] == [{"paragraphs"}] * len(book.chapters)
    assert [content["paragraphs"] for content in contents] == [
        chapter.content["paragraphs"] for chapter in book.chapters
    ]


async def test_saving_more_scenes_does_not_send_more_statements(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """장면과 벡터는 행마다 왕복하지 않고 여러 행을 한 번에 넣는다.

    장편은 장면이 수천 개이고 적재는 한 요청 안에서 끝나야 한다(ADR-019). 그래서 장면이 3개인 책과
    60개인 책을 저장할 때 데이터베이스에 보내는 문장의 수가 같아야 한다.
    """
    plain = normal_book_to_store()
    many = replace(
        plain,
        id="many-scenes",
        scenes=tuple(
            replace(
                plain.scenes[0],
                external_id=f"m{n}",
                embeddings={"muq-mulan": unit_vector(512, seed=6000 + n)},
            )
            for n in range(60)
        ),
    )
    # 엔진이 처음 접속할 때의 준비가 세는 문장에 섞이지 않게 먼저 한 번 접속해 둔다.
    async with db_engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    statements: list[object] = []

    def record(*args: object) -> None:
        statements.append(args[2])  # (connection, cursor, statement, parameters, ...)

    event.listen(db_engine.sync_engine, "before_cursor_execute", record)
    try:
        await save_and_commit(db_session_factory, plain)
        few = len(statements)
        await save_and_commit(db_session_factory, many)
        more = len(statements) - few
    finally:
        event.remove(db_engine.sync_engine, "before_cursor_execute", record)

    # 전제: 60개의 장면과 그 벡터가 모두 저장되었다.
    [many_version] = await stored_versions(db_engine, "many-scenes")
    assert len(await stored_vectors(db_engine, many_version.id)) == 60
    assert few > 0
    assert more == few


# --- TC-3.1.9 ------------------------------------------------------------------------


async def test_saving_the_same_book_again_adds_version_2_and_keeps_version_1(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-3.1.9: 같은 id의 책을 제목과 장면을 바꿔 한 번 더 저장한다."""
    first_book = normal_book_to_store()
    second_book = replace(
        first_book,
        title="견본 소설 (개정판)",
        author=None,
        language="en",
        scenes=(
            # 버전 1에도 있는 external_id다. 버전이 다르면 다른 행이어야 한다.
            replace(
                first_book.scenes[0],
                end_sentence_idx=3,
                caption="melancholic strings, slow and heavy",
                embeddings={"muq-mulan": unit_vector(512, seed=5001)},
            ),
            replace(
                first_book.scenes[2],
                external_id="s9",
                start_sentence_idx=4,
                caption="bright upbeat piano, hopeful",
                embeddings={"muq-mulan": unit_vector(512, seed=5002)},
            ),
        ),
    )

    assert await save_and_commit(db_session_factory, first_book) == 1
    [book_before] = await stored_books(db_engine)
    [version_1] = await stored_versions(db_engine)
    chapters_1 = await stored_chapters(db_engine, version_1.id)
    scenes_1 = await stored_scenes(db_engine, version_1.id)
    vectors_1 = await stored_vectors(db_engine, version_1.id)
    # 전제: 버전 1이 첫 책 그대로 저장되었다.
    assert scenes_1 == {scene.external_id: expected_scene(scene) for scene in first_book.scenes}
    assert vectors_1 == expected_vectors(first_book)

    version_no = await save_and_commit(db_session_factory, second_book)

    assert version_no == 2
    # books의 행은 하나다. 제목, 저자, 언어는 새 값이고, created_at은 그대로, updated_at은 더 늦다.
    [book_after] = await stored_books(db_engine)
    assert (book_after.id, book_after.title, book_after.author, book_after.language) == (
        BOOK_ID,
        "견본 소설 (개정판)",
        None,
        "en",
    )
    assert book_after.created_at == book_before.created_at
    assert book_after.updated_at > book_before.updated_at

    # 버전 1은 현재 버전이 아니게 될 뿐, 행과 그 챕터, 장면, 벡터는 그대로다.
    version_1_after, version_2 = await stored_versions(db_engine)
    assert version_1_after == replace(version_1, is_current=False)
    assert (version_2.version_no, version_2.is_current) == (2, True)
    assert await stored_chapters(db_engine, version_1.id) == chapters_1
    assert await stored_scenes(db_engine, version_1.id) == scenes_1
    assert await stored_vectors(db_engine, version_1.id) == vectors_1

    # 버전 2는 둘째 책의 챕터, 장면, 벡터를 가진다.
    assert await stored_chapters(db_engine, version_2.id) == [
        (chapter.chapter_no, chapter.title, chapter.first_sentence_idx, chapter.last_sentence_idx)
        + (chapter.content,)
        for chapter in second_book.chapters
    ]
    assert await stored_scenes(db_engine, version_2.id) == {
        scene.external_id: expected_scene(scene) for scene in second_book.scenes
    }
    assert await stored_vectors(db_engine, version_2.id) == expected_vectors(second_book)
    assert await row_counts(db_engine) == {
        "books": 1,
        "book_versions": 2,
        "chapters": 4,
        "scenes": 5,
        "scene_embeddings": 5,
    }


# --- TC-3.1.10 -----------------------------------------------------------------------


@pytest.mark.parametrize("saved_before", [0, 1], ids=["new-book", "existing-book"])
async def test_concurrent_saves_of_the_same_book_wait_for_the_first_commit(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    saved_before: int,
) -> None:
    """TC-3.1.10: 두 세션이 같은 id의 책을 저장한다.

    처음 저장하는 책(new-book)과 이미 버전이 있는 책(existing-book)을 함께 본다. 둘째 저장은 첫
    세션이 커밋할 때까지 books의 행에서 기다렸다가 그다음 번호를 받아야 한다. 잠그지 않고 가장 큰
    version_no부터 읽으면, 둘째 저장이 첫 저장과 같은 번호를 계산하여 유니크 제약 위반으로 실패한다.
    """
    book = normal_book_to_store()
    for _ in range(saved_before):
        await save_and_commit(db_session_factory, book)

    async with db_session_factory() as first, db_session_factory() as second:
        first_no = await BooksRepository(first).save_book_version(book)
        second_save = asyncio.create_task(BooksRepository(second).save_book_version(book))
        try:
            done, _ = await asyncio.wait({second_save}, timeout=WAIT_BEFORE_COMMIT_SECONDS)
            # 첫 세션이 커밋하기 전에는 둘째 저장이 끝나지 않는다.
            assert done == set()
            await first.commit()
            second_no = await asyncio.wait_for(second_save, timeout=SAVE_TIMEOUT_SECONDS)
            await second.commit()
        finally:
            second_save.cancel()

    assert (first_no, second_no) == (saved_before + 1, saved_before + 2)
    last_no = saved_before + 2
    assert [
        (version.version_no, version.is_current) for version in await stored_versions(db_engine)
    ] == [(no, no == last_no) for no in range(1, last_no + 1)]


# --- TC-3.1.11 -----------------------------------------------------------------------


async def test_rolled_back_save_leaves_no_rows(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-3.1.11: 저장한 세션을 커밋하지 않고 되돌리면 다섯 테이블에 행이 없다."""
    async with db_session_factory() as session:
        version_no = await BooksRepository(session).save_book_version(normal_book_to_store())
        # 전제: 저장은 그 세션 안에서는 보인다. 저장이 아무것도 하지 않아서 초록이 되지 않게 한다.
        assert version_no == 1
        assert await session.scalar(text("SELECT count(*) FROM scene_embeddings")) == 3
        await session.rollback()

    assert await row_counts(db_engine) == dict.fromkeys(BOOK_TABLES, 0)


async def test_save_book_version_raises_for_an_unregistered_model(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """등록되지 않은 모델의 벡터는 데이터베이스의 제약이 거부하고, repository는 그 예외를 삼키지
    않는다.

    벡터를 빼고 나머지만 저장하면 안 된다(ADR-043). 모델의 등록 여부는 검증 로직이 먼저 보며, 이것은
    마지막 방어선이다.
    """
    book = normal_book_to_store((("muq-mulan", 512), ("not-registered", 4)))

    async with db_session_factory() as session:
        with pytest.raises(IntegrityError):
            await BooksRepository(session).save_book_version(book)
        await session.rollback()

    assert await row_counts(db_engine) == dict.fromkeys(BOOK_TABLES, 0)


async def test_labels_are_stored_as_32_bit_reals_even_when_they_round_to_zero(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """valence와 arousal의 컬럼은 REAL(32비트 실수)이며, 넘긴 값을 32비트 실수로 반올림해 담는다.

    2차 리뷰 COR-1. 0이 아닌 아주 작은 값(절댓값이 약 7e-46 미만)은 반올림하면 0이다. PostgreSQL은
    64비트 실수를 REAL로 바꾸다 0이 아닌 값이 0이 되면 underflow 오류를 내므로, 그 값이 저장에서
    위치 없는 500이 되면 안 된다. 32비트 실수로 나타낼 수 있는 작은 값은 0으로 뭉개지 않는다.
    """
    plain = normal_book_to_store()
    vanishing = replace(LABELED_SCENE, valence=5e-324, arousal=-1e-46)
    subnormal = replace(MENTIONING_SCENE, valence=1e-40, arousal=-3e-39)
    # 3차 리뷰 TST-2. 32비트 실수가 0으로 떨어지는 경계는 2^-150(약 7.0065e-46)이다. 그보다 조금
    # 작은 값은 0이 되고, 조금 큰 값은 가장 작은 subnormal(2^-149)이 된다. 경계에서 먼 값만 보면
    # "절댓값이 3e-46 미만이면 0" 같은 임의의 문턱도 통과하고, 그 구현은 경계 바로 아래의 값을
    # 여전히 500으로 만든다.
    below_boundary = replace(LABELED_SCENE, external_id="s6", valence=7.0e-46, arousal=-7.0e-46)
    above_boundary = replace(LABELED_SCENE, external_id="s7", valence=7.1e-46, arousal=-7.1e-46)
    book = replace(
        plain, scenes=(*plain.scenes, vanishing, subnormal, below_boundary, above_boundary)
    )

    await save_and_commit(db_session_factory, book)

    [version] = await stored_versions(db_engine)
    scenes = await stored_scenes(db_engine, version.id)
    assert (scenes["s4"].valence, scenes["s4"].arousal) == (0.0, 0.0)
    assert (scenes["s5"].valence, scenes["s5"].arousal) == tuple(float32([1e-40, -3e-39]))
    assert 0 not in (scenes["s5"].valence, scenes["s5"].arousal)
    assert (scenes["s6"].valence, scenes["s6"].arousal) == (0.0, 0.0)
    smallest_subnormal = 2.0**-149  # 1.401298464324817e-45
    assert (scenes["s7"].valence, scenes["s7"].arousal) == (
        smallest_subnormal,
        -smallest_subnormal,
    )


# --- TC-3.1.12 -----------------------------------------------------------------------


async def test_models_are_read_on_every_call_and_vectors_of_different_dims_are_stored(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-3.1.12: 같은 repository로 모델을 두 번 읽고, 4차원과 512차원의 벡터를 함께 저장한다."""
    book = normal_book_to_store((("muq-mulan", 512), ("extra-model", 4)))

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        before = await repository.list_embedding_models()
        async with db_engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO embedding_models (name, dim) VALUES ('extra-model', 4)")
            )
        after = await repository.list_embedding_models()
        version_no = await repository.save_book_version(book)
        await session.commit()

    assert before == [
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="test-random", dim=512),
    ]
    # 나중에 넣은 모델도 이름순의 자리에 나온다.
    assert after == [
        EmbeddingModelInfo(name="extra-model", dim=4),
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="test-random", dim=512),
    ]
    assert version_no == 1
    async with db_engine.connect() as connection:
        dims = (
            await connection.execute(
                text(
                    "SELECT m.name, vector_dims(e.embedding), count(*) "
                    "FROM scene_embeddings e "
                    "JOIN embedding_models m ON m.id = e.embedding_model_id "
                    "GROUP BY m.name, vector_dims(e.embedding) ORDER BY m.name"
                )
            )
        ).all()
    assert [tuple(row) for row in dims] == [("extra-model", 4, 3), ("muq-mulan", 512, 3)]
    [version] = await stored_versions(db_engine)
    assert await stored_vectors(db_engine, version.id) == expected_vectors(book)
