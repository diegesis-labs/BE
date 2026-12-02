"""적재된 책을 관리자용으로 읽는 repository(app/books/repository.py의 BookInspector)의 통합 테스트.

TC-4.4.1부터 TC-4.4.10까지를 docs/backlog/epic-4/testcase.md의 합격 기준대로 확인한다. 스키마는
docs/ARCHITECTURE.md 6절에, 응답 필드의 뜻은 docs/API.md 4.11절에 있다.

- 책은 BooksRepository.save_book_version으로 넣고(tests/support/books.py의 save_and_commit),
  기대하는 값은 그 도우미가 만든 책에서 꺼낸다. 시각의 기대값은 repository를 거치지 않고 SQL로
  books와 book_versions에서 직접 읽는다.
- 옛 책과 정상 책을 함께 넣는 테스트에는 다른 책도 넣는다. 버전이나 책으로 거르지 않는 질의가
  옛 버전이나 다른 책의 챕터와 장면을 섞으면 수와 목록으로 드러난다.
- 한 세션으로 이어서 부르는 테스트가 있다. 앞의 호출이 실패한 문장을 보내 트랜잭션을 망가뜨리면
  같은 세션의 뒤 호출이 실패하므로 드러난다.
"""

import re
import struct
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import fields, replace
from datetime import datetime
from typing import Any, cast

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.books.models import SceneEmbeddingModel
from app.books.repository import BooksRepository
from app.core.ports import (
    BookToStore,
    ChapterToStore,
    InspectedBook,
    InspectedBookEntry,
    InspectedChapter,
    InspectedChapterOutline,
    InspectedEmbeddingModel,
    InspectedScene,
    InspectedVersion,
    InspectedVersionEntry,
    MentionedTrack,
    SceneToStore,
)
from tests.support.books import (
    BOOKS_LOADED_TOGETHER,
    INEXACT_LABELS,
    another_book,
    normal_book,
    old_book,
    save_and_commit,
    sized_book,
    with_reversed_scene_ids,
)
from tests.support.statements import locks_rows, recorded_commits, recorded_statements

pytestmark = pytest.mark.integration

BOOK_ID = "sample-novel"

# PostgreSQL의 integer(32비트)가 담는 범위의 양 끝.
INT32_MIN = -(2**31)
INT32_MAX = 2**31 - 1


# --- 기대하는 값 ------------------------------------------------------------------------


async def book_times(engine: AsyncEngine, book_id: str) -> tuple[datetime, datetime]:
    """books에 저장된 (created_at, updated_at)."""
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                text("SELECT created_at, updated_at FROM books WHERE id = :id"), {"id": book_id}
            )
        ).one()
    return row.created_at, row.updated_at


async def version_times(engine: AsyncEngine, book_id: str) -> dict[int, datetime]:
    """book_versions에 저장된 version_no마다의 created_at."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT version_no, created_at FROM book_versions WHERE book_id = :id"),
            {"id": book_id},
        )
        return {row.version_no: row.created_at for row in rows}


def chapter_of(book: BookToStore, chapter_no: int) -> ChapterToStore:
    [chapter] = [chapter for chapter in book.chapters if chapter.chapter_no == chapter_no]
    return chapter


def scene_of(book: BookToStore, external_id: str) -> SceneToStore:
    [scene] = [scene for scene in book.scenes if scene.external_id == external_id]
    return scene


def paragraphs_of(chapter: ChapterToStore) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], chapter.content["paragraphs"])


def expected_scene(scene: SceneToStore) -> InspectedScene:
    """저장한 장면을 읽었을 때의 값. 범위는 그대로이고, 모델 이름은 이름의 오름차순이다."""
    return InspectedScene(
        external_id=scene.external_id,
        start_sentence_idx=scene.start_sentence_idx,
        end_sentence_idx=scene.end_sentence_idx,
        caption=scene.caption,
        valence=scene.valence,
        arousal=scene.arousal,
        tags=scene.tags,
        gems=scene.gems,
        mentioned_tracks=scene.mentioned_tracks,
        embedding_models=tuple(sorted(scene.embeddings)),
    )


def expected_chapter(
    book: BookToStore, version_no: int, chapter_no: int, scene_ids: list[str]
) -> InspectedChapter:
    """저장한 책의 챕터를 inspect_chapter로 읽었을 때의 값. 장면은 적힌 순서대로다."""
    chapter = chapter_of(book, chapter_no)
    return InspectedChapter(
        book_id=book.id,
        version_no=version_no,
        chapter_no=chapter.chapter_no,
        title=chapter.title,
        first_sentence_idx=chapter.first_sentence_idx,
        last_sentence_idx=chapter.last_sentence_idx,
        paragraphs=paragraphs_of(chapter),
        scenes=tuple(expected_scene(scene_of(book, scene_id)) for scene_id in scene_ids),
    )


def sentence_idxs(paragraphs: Any) -> list[list[int]]:
    """문단마다 그 문단의 문장 인덱스 목록."""
    return [[sentence["idx"] for sentence in paragraph["sentences"]] for paragraph in paragraphs]


async def reverse_model_ids(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """muq-mulan의 id를 test-random의 id보다 크게 바꾼다. 벡터를 넣기 전에 부른다.

    마이그레이션은 muq-mulan을 먼저 넣으므로 그대로 두면 모델의 id 순서와 이름의 순서가 같다. 그러면
    모델을 id 순서로 내는 틀린 구현도 초록이 된다. 정상 책은 벡터를 test-random부터 넣으므로, 이것을
    부른 뒤에는 넣은 순서와 id 순서가 모두 이름의 순서와 반대다.
    """
    async with session_factory() as session:
        await session.execute(text("UPDATE embedding_models SET id = 100 WHERE name = 'muq-mulan'"))
        await session.commit()
        names_by_id = (
            await session.scalars(text("SELECT name FROM embedding_models ORDER BY id"))
        ).all()
    assert list(names_by_id) == ["test-random", "muq-mulan"]


async def store_old_normal_and_another(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """옛 책(버전 1), 정상 책(버전 2), 다른 책을 이 순서로 따로 커밋해 저장한다.

    그 전에 모델의 id 순서를 이름의 순서와 반대로 만든다(reverse_model_ids).
    """
    await reverse_model_ids(session_factory)
    assert await save_and_commit(session_factory, old_book()) == 1
    assert await save_and_commit(session_factory, normal_book()) == 2
    assert await save_and_commit(session_factory, another_book()) == 1


# --- TC-4.4.1 ------------------------------------------------------------------------


async def test_inspect_books_counts_versions_and_reads_the_current_version_number(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.4.1: 책이 없을 때 읽고, 옛 책, 다른 책, 정상 책을 따로 커밋해 저장한 뒤 다시 읽는다.

    처음 적재한 순서는 sample-novel이 먼저이고, 마지막으로 적재한 순서와 ID의 순서는 another-book이
    먼저다. 그래서 updated_at이나 id로 정렬하면 드러난다.
    """
    async with db_session_factory() as session:
        assert await BooksRepository(session).inspect_books() == []

    await save_and_commit(db_session_factory, old_book())
    await save_and_commit(db_session_factory, another_book())
    await save_and_commit(db_session_factory, normal_book())
    sample_created, sample_updated = await book_times(db_engine, BOOK_ID)
    another_created, another_updated = await book_times(db_engine, "another-book")
    # 전제: 처음 적재한 순서와 마지막으로 적재한 순서가 서로 반대이고, 다시 적재한 책은
    # updated_at이 created_at보다 늦다.
    assert sample_created < another_created
    assert another_updated < sample_updated
    assert sample_created < sample_updated

    async with db_session_factory() as session:
        entries = await BooksRepository(session).inspect_books()

    normal, another = normal_book(), another_book()
    assert entries == [
        InspectedBookEntry(
            id=BOOK_ID,
            title=normal.title,
            author=normal.author,
            language=normal.language,
            current_version_no=2,
            version_count=2,
            created_at=sample_created,
            updated_at=sample_updated,
        ),
        InspectedBookEntry(
            id="another-book",
            title=another.title,
            author=None,
            language=another.language,
            current_version_no=1,
            version_count=1,
            created_at=another_created,
            updated_at=another_updated,
        ),
    ]
    assert (entries[0].title, entries[0].author) == ("견본 소설", "견본 작가")
    assert entries[0].updated_at > entries[0].created_at


async def test_inspect_books_reads_version_1_as_current_before_the_book_is_loaded_again(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """옛 책만 저장했을 때에는 최신 버전 번호와 버전 수가 1이다. 버전을 세는 조건을 본다."""
    await save_and_commit(db_session_factory, old_book())

    async with db_session_factory() as session:
        [entry] = await BooksRepository(session).inspect_books()

    assert (entry.title, entry.author) == ("견본 소설 초고", None)
    assert (entry.current_version_no, entry.version_count) == (1, 1)


@pytest.mark.parametrize(("saved_ids", "expected_ids"), BOOKS_LOADED_TOGETHER)
async def test_inspect_books_orders_books_loaded_at_the_same_time_by_id(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    saved_ids: tuple[str, ...],
    expected_ids: list[str],
) -> None:
    """TC-4.4.1: 관리자의 책 목록도 독자용 목록과 같은 순서다(ADR-054, TC-4.2.3의 세 경우).

    한 트랜잭션 안에서 책들을 저장해 created_at을 같게 만든다. 저장한 순서는 기대하는 순서와
    다르므로, 순서를 정하지 않거나 created_at만으로 정렬하거나 로캘의 순서로 ID를 견주면 실패한다.
    """
    async with db_session_factory() as session:
        repository = BooksRepository(session)
        for book_id in saved_ids:
            await repository.save_book_version(replace(another_book(), id=book_id))
        await session.commit()
    # 전제: 책들의 created_at이 모두 같고, 저장한 순서가 기대하는 순서가 아니다.
    async with db_engine.connect() as connection:
        rows = (await connection.execute(text("SELECT id, created_at FROM books"))).all()
    assert sorted(row.id for row in rows) == sorted(saved_ids)
    assert len({row.created_at for row in rows}) == 1
    assert list(saved_ids) != expected_ids

    async with db_session_factory() as session:
        entries = await BooksRepository(session).inspect_books()

    assert [entry.id for entry in entries] == expected_ids


# --- TC-4.4.2 ------------------------------------------------------------------------


async def test_inspect_book_lists_versions_from_the_highest_number(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.4.2: 옛 책과 정상 책을 저장한 뒤 sample-novel과 없는 책을 읽는다."""
    await store_old_normal_and_another(db_session_factory)
    created_at, updated_at = await book_times(db_engine, BOOK_ID)
    versions_created = await version_times(db_engine, BOOK_ID)
    # 전제: 두 버전의 적재 시각이 서로 다르다. 같으면 시각을 바꿔 담아도 초록이다.
    assert versions_created[1] < versions_created[2]

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        book = await repository.inspect_book(BOOK_ID)
        missing = await repository.inspect_book("no-such-book")

    normal = normal_book()
    assert book == InspectedBook(
        id=BOOK_ID,
        title=normal.title,
        author=normal.author,
        language=normal.language,
        created_at=created_at,
        updated_at=updated_at,
        versions=(
            InspectedVersionEntry(version_no=2, is_current=True, created_at=versions_created[2]),
            InspectedVersionEntry(version_no=1, is_current=False, created_at=versions_created[1]),
        ),
    )
    assert book is not None
    assert (book.title, book.author) == ("견본 소설", "견본 작가")
    assert [version.is_current for version in book.versions].count(True) == 1
    assert missing is None


# --- TC-4.4.3 ------------------------------------------------------------------------


async def test_inspect_version_summarises_the_current_version(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.4.3: 옛 책과 정상 책을 저장한 뒤 버전 2의 요약을 읽는다.

    정상 책의 벡터는 test-random을 먼저 넣는다. 그래서 넣은 순서나 모델의 id 순서로 내면 순서가
    거꾸로 나온다.
    """
    await store_old_normal_and_another(db_session_factory)
    versions_created = await version_times(db_engine, BOOK_ID)
    # 전제: 정상 책은 장면마다 test-random의 벡터를 먼저 넣는다.
    assert all(list(scene.embeddings)[0] == "test-random" for scene in normal_book().scenes)

    async with db_session_factory() as session:
        version = await BooksRepository(session).inspect_version(BOOK_ID, 2)

    assert version == InspectedVersion(
        book_id=BOOK_ID,
        version_no=2,
        is_current=True,
        created_at=versions_created[2],
        chapter_count=3,
        sentence_count=12,
        scene_count=3,
        chapters=(
            InspectedChapterOutline(
                chapter_no=1,
                title="제1장",
                first_sentence_idx=0,
                last_sentence_idx=5,
                scene_count=2,
            ),
            InspectedChapterOutline(
                chapter_no=2,
                title="제2장",
                first_sentence_idx=6,
                last_sentence_idx=9,
                scene_count=2,
            ),
            InspectedChapterOutline(
                chapter_no=3,
                title="제3장",
                first_sentence_idx=10,
                last_sentence_idx=11,
                scene_count=0,
            ),
        ),
        embedding_models=(
            InspectedEmbeddingModel(name="muq-mulan", dim=512, scene_count=3),
            InspectedEmbeddingModel(name="test-random", dim=512, scene_count=3),
        ),
    )
    assert version is not None
    # 경계를 넘는 s2는 두 챕터에 모두 세므로 합이 버전의 장면 수보다 크다.
    assert sum(chapter.scene_count for chapter in version.chapters) == 4


async def test_inspect_version_reads_the_model_dimension_from_embedding_models(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """모델의 dim은 embedding_models.dim이다. 벡터의 길이를 재거나 512로 고정하면 드러난다.

    등록된 차원을 바꾸어도 이미 저장된 벡터는 그대로이므로, 이 값은 저장한 벡터의 길이와 다르다.
    """
    await save_and_commit(db_session_factory, normal_book())
    async with db_engine.begin() as connection:
        await connection.execute(
            text("UPDATE embedding_models SET dim = 7 WHERE name = 'muq-mulan'")
        )

    async with db_session_factory() as session:
        version = await BooksRepository(session).inspect_version(BOOK_ID, 1)

    assert version is not None
    assert [(model.name, model.dim) for model in version.embedding_models] == [
        ("muq-mulan", 7),
        ("test-random", 512),
    ]


# --- TC-4.4.4 ------------------------------------------------------------------------


async def test_inspect_version_summarises_an_old_version_without_mixing_the_current_one(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.4.4: 같은 상태에서 버전 1의 요약을 읽는다.

    버전 1의 장면에는 muq-mulan의 벡터만 있다. 등록된 모든 모델을 내면 test-random이 0으로 나온다.
    """
    await store_old_normal_and_another(db_session_factory)
    versions_created = await version_times(db_engine, BOOK_ID)

    async with db_session_factory() as session:
        version = await BooksRepository(session).inspect_version(BOOK_ID, 1)

    assert version == InspectedVersion(
        book_id=BOOK_ID,
        version_no=1,
        is_current=False,
        created_at=versions_created[1],
        chapter_count=2,
        sentence_count=10,
        scene_count=1,
        chapters=(
            InspectedChapterOutline(
                chapter_no=1,
                title="첫 장",
                first_sentence_idx=0,
                last_sentence_idx=5,
                scene_count=1,
            ),
            InspectedChapterOutline(
                chapter_no=2,
                title="둘째 장",
                first_sentence_idx=6,
                last_sentence_idx=9,
                scene_count=0,
            ),
        ),
        embedding_models=(InspectedEmbeddingModel(name="muq-mulan", dim=512, scene_count=1),),
    )
    assert version is not None
    assert "test-random" not in [model.name for model in version.embedding_models]


# --- TC-4.4.5 ------------------------------------------------------------------------


async def test_inspect_chapter_returns_scenes_spanning_the_chapter_uncut(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.4.5: 버전 2의 1챕터와 2챕터를 읽는다. s2(4~7)는 두 챕터에 모두 그 범위로 나온다."""
    await store_old_normal_and_another(db_session_factory)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        first = await repository.inspect_chapter(BOOK_ID, 2, 1)
        second = await repository.inspect_chapter(BOOK_ID, 2, 2)

    normal = normal_book()
    assert first == expected_chapter(normal, 2, 1, ["s1", "s2"])
    assert second == expected_chapter(normal, 2, 2, ["s2", "s3"])
    assert first is not None
    assert second is not None
    assert [
        (scene.external_id, scene.start_sentence_idx, scene.end_sentence_idx)
        for scene in first.scenes
    ] == [("s1", 0, 2), ("s2", 4, 7)]
    assert [
        (scene.external_id, scene.start_sentence_idx, scene.end_sentence_idx)
        for scene in second.scenes
    ] == [("s2", 4, 7), ("s3", 8, 9)]
    assert (first.chapter_no, first.title, first.first_sentence_idx, first.last_sentence_idx) == (
        1,
        "제1장",
        0,
        5,
    )
    assert sentence_idxs(first.paragraphs) == [[0, 1, 2], [3, 4, 5]]
    assert sentence_idxs(second.paragraphs) == [[6, 7], [8, 9]]


async def test_inspect_chapter_orders_scenes_by_start_sentence_not_by_id(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.4.5: 장면은 시작 문장의 순서다.

    장면 ID의 사전 순서가 시작 문장의 순서와 반대인 책에서 ID 순으로 내면 실패한다.
    """
    book = with_reversed_scene_ids(normal_book())
    # 전제: 시작 문장의 순서로 놓은 ID가 사전 순서의 반대다.
    by_start = [
        scene.external_id for scene in sorted(book.scenes, key=lambda s: s.start_sentence_idx)
    ]
    assert by_start == sorted(by_start, reverse=True)
    await save_and_commit(db_session_factory, book)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        first = await repository.inspect_chapter(BOOK_ID, 1, 1)
        second = await repository.inspect_chapter(BOOK_ID, 1, 2)

    assert first == expected_chapter(book, 1, 1, ["z-first", "m-middle"])
    assert second == expected_chapter(book, 1, 2, ["m-middle", "a-last"])


async def test_inspect_chapter_of_an_old_version_reads_that_version(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """요청한 version_no의 챕터를 읽는다. 최신 버전으로 바꿔 읽으면 제목과 장면으로 드러난다.

    버전 1의 1챕터는 제목이 `첫 장`이고 장면은 old1 하나다. 문장 범위는 버전 2의 1챕터와 같다.
    """
    await store_old_normal_and_another(db_session_factory)

    async with db_session_factory() as session:
        chapter = await BooksRepository(session).inspect_chapter(BOOK_ID, 1, 1)

    assert chapter == expected_chapter(old_book(), 1, 1, ["old1"])
    assert chapter is not None
    assert chapter.title == "첫 장"
    assert [scene.external_id for scene in chapter.scenes] == ["old1"]
    assert [scene.embedding_models for scene in chapter.scenes] == [("muq-mulan",)]


# --- TC-4.4.6 ------------------------------------------------------------------------


async def test_inspect_chapter_without_scenes_returns_an_empty_scene_list(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.4.6: 버전 2의 3챕터를 읽는다. 장면이 없어도 없음이 아니다."""
    await store_old_normal_and_another(db_session_factory)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        third = await repository.inspect_chapter(BOOK_ID, 2, 3)
        version = await repository.inspect_version(BOOK_ID, 2)

    assert third == expected_chapter(normal_book(), 2, 3, [])
    assert third is not None
    assert third.scenes == ()
    assert sentence_idxs(third.paragraphs) == [[10, 11]]
    assert version is not None
    [outline] = [chapter for chapter in version.chapters if chapter.chapter_no == 3]
    assert len(third.scenes) == outline.scene_count == 0


# --- TC-4.4.7 ------------------------------------------------------------------------


async def test_inspect_chapter_returns_scene_values_as_stored_without_vectors(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.4.7: 버전 2의 1챕터에서 장면의 값을 본다. 레코드를 통째로 견준다."""
    await store_old_normal_and_another(db_session_factory)

    async with db_session_factory() as session:
        chapter = await BooksRepository(session).inspect_chapter(BOOK_ID, 2, 1)

    normal = normal_book()
    assert chapter is not None
    assert chapter.scenes == (
        InspectedScene(
            external_id="s1",
            start_sentence_idx=0,
            end_sentence_idx=2,
            caption=scene_of(normal, "s1").caption,
            valence=0.25,
            arousal=-0.5,
            tags=("calm", "nostalgic"),
            gems=("nostalgia",),
            mentioned_tracks=(),
            embedding_models=("muq-mulan", "test-random"),
        ),
        InspectedScene(
            external_id="s2",
            start_sentence_idx=4,
            end_sentence_idx=7,
            caption=scene_of(normal, "s2").caption,
            valence=None,
            arousal=None,
            tags=None,
            gems=None,
            mentioned_tracks=(
                MentionedTrack(title="Norwegian Wood (This Bird Has Flown)", artist="The Beatles"),
                MentionedTrack(title="Michelle", artist=None),
            ),
            embedding_models=("muq-mulan", "test-random"),
        ),
    )
    # 장면의 ID는 묶음의 ID이고 데이터베이스의 UUID가 아니다.
    for scene in chapter.scenes:
        with pytest.raises(ValueError):
            uuid.UUID(scene.external_id)
    # 레코드에 벡터의 값이나 장면의 UUID를 담을 필드가 없다.
    assert [field.name for field in fields(InspectedScene)] == [
        "external_id",
        "start_sentence_idx",
        "end_sentence_idx",
        "caption",
        "valence",
        "arousal",
        "tags",
        "gems",
        "mentioned_tracks",
        "embedding_models",
    ]
    assert all(isinstance(name, str) for scene in chapter.scenes for name in scene.embedding_models)


def as_float32(value: float) -> float:
    """REAL 컬럼이 담는 32비트 실수를 64비트로 넓힌 값."""
    (rounded,) = struct.unpack("f", struct.pack("f", value))
    return rounded


@pytest.mark.parametrize(("valence", "arousal"), INEXACT_LABELS)
async def test_inspect_chapter_returns_labels_as_written_in_the_bundle(
    db_session_factory: async_sessionmaker[AsyncSession], valence: float, arousal: float
) -> None:
    """TC-4.4.7: 32비트 실수로 정확하지 않은 라벨 값도 묶음에 적은 값 그대로 돌려준다.

    API.md 4.11절이 정한 값이다. REAL을 64비트로 넓힌 값(-0.6이면 -0.6000000238418579)을 그대로
    돌려주면 실패한다.
    """
    # 전제: 두 값 모두 32비트 실수로 정확하지 않다. 정확하면 넓힌 값을 내도 초록이다.
    assert as_float32(valence) != valence
    assert as_float32(arousal) != arousal
    normal = normal_book()
    labeled = replace(scene_of(normal, "s1"), valence=valence, arousal=arousal)
    await save_and_commit(db_session_factory, replace(normal, scenes=(labeled, *normal.scenes[1:])))

    async with db_session_factory() as session:
        chapter = await BooksRepository(session).inspect_chapter(BOOK_ID, 1, 1)

    assert chapter is not None
    [s1] = [scene for scene in chapter.scenes if scene.external_id == "s1"]
    assert (s1.valence, s1.arousal) == (valence, arousal)


# --- TC-4.4.8 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "expected_count"),
    [(5, 5, 0), (5, 6, 1), (9, 10, 1), (10, 10, 0), (0, 11, 1)],
    ids=["5-5", "5-6", "9-10", "10-10", "0-11"],
)
async def test_summary_and_chapter_count_a_scene_on_the_chapter_by_the_same_overlap(
    db_session_factory: async_sessionmaker[AsyncSession],
    start: int,
    end: int,
    expected_count: int,
) -> None:
    """TC-4.4.8: 장면 하나의 범위를 바꿔 가며 2챕터(문장 6~9)를 요약과 챕터 조회로 읽는다.

    정상 책의 챕터는 그대로 두고 장면만 하나로 바꾼다. 경우마다 데이터베이스가 비워진다.
    """
    normal = normal_book()
    only_scene = replace(scene_of(normal, "s1"), start_sentence_idx=start, end_sentence_idx=end)
    await save_and_commit(db_session_factory, replace(normal, scenes=(only_scene,)))

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        version = await repository.inspect_version(BOOK_ID, 1)
        second = await repository.inspect_chapter(BOOK_ID, 1, 2)

    assert version is not None
    assert second is not None
    [outline] = [chapter for chapter in version.chapters if chapter.chapter_no == 2]
    assert (outline.first_sentence_idx, outline.last_sentence_idx) == (6, 9)
    assert outline.scene_count == expected_count
    assert len(second.scenes) == expected_count
    assert outline.scene_count == len(second.scenes)
    assert version.scene_count == 1
    if expected_count:
        assert [
            (scene.external_id, scene.start_sentence_idx, scene.end_sentence_idx)
            for scene in second.scenes
        ] == [("s1", start, end)]


# --- TC-4.4.9 ------------------------------------------------------------------------


# (책 ID, 버전 번호): 요약과 1챕터 조회가 모두 없음인 경우.
MISSING_VERSIONS = [
    (BOOK_ID, 3),
    (BOOK_ID, 0),
    (BOOK_ID, -1),
    (BOOK_ID, 2147483648),
    ("another-book", 2),
    ("no-such-book", 1),
    ("sample\x00novel", 1),
]

# (책 ID, 버전 번호, 챕터 번호): 버전은 있지만 챕터 조회가 없음인 경우. 버전 1의 3챕터는 버전 2에만
# 있다.
MISSING_CHAPTERS = [
    (BOOK_ID, 2, 4),
    (BOOK_ID, 2, 0),
    (BOOK_ID, 1, 3),
]


async def test_missing_versions_and_chapters_are_none_without_breaking_the_session(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-4.4.9: 옛 책, 정상 책, 다른 책을 저장한 뒤 없는 대상을 한 세션으로 이어서 읽는다.

    질의의 예외를 잡아 없음으로 바꾸면 트랜잭션이 망가진 채로 남아, 같은 세션의 뒤 호출이 실패한다.
    """
    await store_old_normal_and_another(db_session_factory)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        for book_id, version_no in MISSING_VERSIONS:
            assert await repository.inspect_version(book_id, version_no) is None, (
                book_id,
                version_no,
            )
            assert await repository.inspect_chapter(book_id, version_no, 1) is None, (
                book_id,
                version_no,
            )
        for book_id, version_no, chapter_no in MISSING_CHAPTERS:
            # 전제: 그 버전은 있다. 챕터만 없다.
            assert await repository.inspect_version(book_id, version_no) is not None
            assert await repository.inspect_chapter(book_id, version_no, chapter_no) is None, (
                book_id,
                version_no,
                chapter_no,
            )
        # 같은 세션으로 있는 대상을 읽을 수 있다.
        assert await repository.inspect_chapter(BOOK_ID, 2, 3) == expected_chapter(
            normal_book(), 2, 3, []
        )
        another = await repository.inspect_version("another-book", 1)

    assert another is not None
    assert (another.book_id, another.chapter_count, another.scene_count) == ("another-book", 1, 1)


# 데이터베이스가 담을 수 없는 값. U+0000과 짝이 없는 서로게이트는 text에 담기지 않고, 32비트를
# 넘는 번호는 integer에 담기지 않는다.
UNSTORABLE_BOOK_IDS = ["sample\x00novel", "\x00", "sample\ud800novel", "\udfff"]
UNSTORABLE_NUMBERS = [INT32_MAX + 1, INT32_MIN - 1, 99999999999999999999, -(10**20)]


async def test_values_the_database_cannot_hold_are_not_sent(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """담을 수 없는 책 ID와 번호는 질의를 보내기 전에 가려 없음을 돌려준다.

    질의를 보낸 뒤 예외를 잡아 없음으로 바꾸면 보낸 문장이 남는다.
    """
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        async with recorded_statements(db_engine) as statements:
            for book_id in UNSTORABLE_BOOK_IDS:
                assert await repository.inspect_book(book_id) is None
                assert await repository.inspect_version(book_id, 1) is None
                assert await repository.inspect_chapter(book_id, 1, 1) is None
            for number in UNSTORABLE_NUMBERS:
                assert await repository.inspect_version(BOOK_ID, number) is None
                assert await repository.inspect_chapter(BOOK_ID, number, 1) is None
                assert await repository.inspect_chapter(BOOK_ID, 1, number) is None
        # 전제: 담을 수 있는 값은 질의를 보낸다. 기록이 아무것도 잡지 못해 초록이 되지 않게 한다.
        async with recorded_statements(db_engine) as sent_for_storable:
            assert await repository.inspect_book("no-such-book") is None
            assert await repository.inspect_version(BOOK_ID, INT32_MAX) is None
            assert await repository.inspect_chapter(BOOK_ID, 1, INT32_MIN) is None

    assert statements == []
    assert len(sent_for_storable) >= 3


# --- TC-4.4.10 -----------------------------------------------------------------------

# 벡터의 값을 담은 컬럼(scene_embeddings.embedding)을 가리키는 글자. 앞에 붙는 테이블 이름이나
# 별칭과 따옴표를 따지지 않고, 식별자 embedding이 홀로 쓰인 자리를 모두 잡는다. 그래서 SQLAlchemy의
# 별칭(scene_embeddings_1), 이름을 준 별칭(aliased(..., name="vec")), 따옴표 친 식별자, 테이블을
# 붙이지 않은 컬럼도 잡는다. embedding_model_id, embedding_models, scene_embeddings는 앞이나 뒤에
# 글자가 이어지므로 잡지 않는다. 지금의 스키마에서 이 이름의 컬럼은 벡터의 컬럼뿐이다.
_EMBEDDING_COLUMN = re.compile(r"(?<!\w)embedding(?!\w)")


def reads_vectors(statement: str) -> bool:
    return _EMBEDDING_COLUMN.search(statement) is not None


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("SELECT scene_embeddings.embedding FROM scene_embeddings", True),
        ("SELECT scene_embeddings.scene_id, scene_embeddings.embedding\nFROM x", True),
        ("SELECT scene_embeddings.embedding_model_id FROM scene_embeddings", False),
        ("SELECT count(*) FROM scene_embeddings JOIN scenes ON x", False),
        ("SELECT scene_embeddings_1.embedding FROM scene_embeddings AS scene_embeddings_1", True),
        (
            "SELECT scene_embeddings_1.embedding_model_id "
            "FROM scene_embeddings AS scene_embeddings_1",
            False,
        ),
        ("SELECT vec.embedding FROM scene_embeddings AS vec", True),
        ("SELECT count(v.embedding) AS count_1 FROM scene_embeddings AS v", True),
        ('SELECT "scene_embeddings"."embedding" FROM "scene_embeddings"', True),
        ('SELECT e."embedding" FROM public.scene_embeddings e', True),
        ("SELECT embedding FROM scene_embeddings", True),
        ("SELECT vec.embedding_model_id FROM scene_embeddings AS vec", False),
        (
            "SELECT embedding_models.name, count(scene_embeddings.scene_id) FROM scene_embeddings "
            "JOIN embedding_models ON embedding_models.id = scene_embeddings.embedding_model_id",
            False,
        ),
    ],
)
def test_vector_column_detector(statement: str, expected: bool) -> None:
    # 아래 검사가 벡터의 컬럼을 놓치면 벡터를 읽어도 초록이 되고, embedding_model_id까지 잡으면
    # 모델을 세는 질의를 쓸 수 없다.
    assert reads_vectors(statement) is expected


async def test_inspections_send_the_same_select_statements_whatever_the_size_of_the_book(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.4.10: 챕터 3개에 장면 3개인 책과 챕터 40개에 장면 400개인 책에서 문장을 센다.

    목록은 책이 하나일 때와 둘일 때를 센다. 나머지 셋은 두 책을 각각 읽는다. 보낸 문장은 모두
    SELECT이고 행을 잠그지 않으며 벡터의 컬럼을 고르지 않는다. 요약은 본문(content)도 읽지 않는다.
    읽기만 하므로 연결은 커밋하지 않는다.
    """
    small = sized_book("small-book", chapter_count=3, scene_count=3)
    large = sized_book("large-book", chapter_count=40, scene_count=400)

    async def statements_of[T](
        read: Callable[[BooksRepository], Awaitable[T]],
    ) -> tuple[list[str], T]:
        async with db_session_factory() as session:
            async with recorded_statements(db_engine) as statements:
                result = await read(BooksRepository(session))
        return statements, result

    await save_and_commit(db_session_factory, small)
    async with recorded_commits(db_engine) as commits:
        list_one, entries_one = await statements_of(lambda r: r.inspect_books())
        await save_and_commit(db_session_factory, large)
        commits.clear()  # 저장의 커밋은 세지 않는다.
        list_two, entries_two = await statements_of(lambda r: r.inspect_books())
        book_small, inspected_small = await statements_of(lambda r: r.inspect_book(small.id))
        book_large, inspected_large = await statements_of(lambda r: r.inspect_book(large.id))
        version_small, summary_small = await statements_of(lambda r: r.inspect_version(small.id, 1))
        version_large, summary_large = await statements_of(lambda r: r.inspect_version(large.id, 1))
        chapter_small, body_small = await statements_of(lambda r: r.inspect_chapter(small.id, 1, 1))
        chapter_large, body_large = await statements_of(lambda r: r.inspect_chapter(large.id, 1, 1))

    # 전제: 두 책을 제대로 읽었다. 아무것도 읽지 않아서 문장의 수가 같아지지 않게 한다.
    assert [(entry.id, entry.version_count) for entry in entries_one] == [(small.id, 1)]
    assert [entry.id for entry in entries_two] == [small.id, large.id]
    assert inspected_small is not None
    assert inspected_large is not None
    assert len(inspected_small.versions) == len(inspected_large.versions) == 1
    assert summary_small is not None
    assert summary_large is not None
    assert (summary_small.chapter_count, summary_small.scene_count) == (3, 3)
    assert (summary_large.chapter_count, summary_large.scene_count) == (40, 400)
    assert [chapter.scene_count for chapter in summary_large.chapters] == [10] * 40
    assert [model.scene_count for model in summary_large.embedding_models] == [400, 400]
    assert body_small is not None
    assert body_large is not None
    assert [scene.external_id for scene in body_small.scenes] == ["z0", "z1"]
    assert [scene.external_id for scene in body_large.scenes] == [f"z{n}" for n in range(10)]
    assert all(
        scene.embedding_models == ("muq-mulan", "test-random") for scene in body_large.scenes
    )

    assert len(list_one) == len(list_two) > 0
    assert len(book_small) == len(book_large) > 0
    assert len(version_small) == len(version_large) > 0
    assert len(chapter_small) == len(chapter_large) > 0
    every_statement = (
        list_one
        + list_two
        + book_small
        + book_large
        + version_small
        + version_large
        + chapter_small
        + chapter_large
    )
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in every_statement)
    assert not any(locks_rows(statement) for statement in every_statement)
    assert not any(reads_vectors(statement) for statement in every_statement)
    assert all("content" not in statement.lower() for statement in version_small + version_large)
    # 전제: 본문을 읽는 문장에는 content가 보이고, 모델을 세는 문장에는 scene_embeddings가 보인다.
    assert any("content" in statement.lower() for statement in chapter_small)
    assert any("scene_embeddings" in statement for statement in version_small)
    assert any("scene_embeddings" in statement for statement in chapter_small)
    assert commits == []


async def test_the_vector_check_finds_a_statement_that_reads_vectors(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-4.4.10의 검사가 실제로 보낸 문장에서 벡터의 컬럼을 찾아내는지 본다.

    장면의 벡터를 ORM 객체로 통째로 읽거나 컬럼으로 고르면, 별칭에 이름을 주거나 식별자에 따옴표를
    쳐도 그 문장이 잡혀야 한다.
    """
    await save_and_commit(db_session_factory, normal_book())

    async with db_session_factory() as session:
        async with recorded_statements(db_engine) as whole_rows:
            assert (await session.scalars(select(SceneEmbeddingModel))).all() != []
        async with recorded_statements(db_engine) as vector_column:
            await session.execute(select(SceneEmbeddingModel.embedding).limit(1))
        async with recorded_statements(db_engine) as aliased_vector_column:
            await session.execute(select(aliased(SceneEmbeddingModel).embedding).limit(1))
        named = aliased(SceneEmbeddingModel, name="vec")
        async with recorded_statements(db_engine) as named_whole_rows:
            assert (await session.scalars(select(named))).all() != []
        async with recorded_statements(db_engine) as named_vector_count:
            counted = aliased(SceneEmbeddingModel, name="v")
            vectors = select(func.count(counted.embedding)).scalar_subquery()
            await session.execute(select(SceneEmbeddingModel.scene_id, vectors).limit(1))
        async with recorded_statements(db_engine) as quoted_vector_column:
            await session.execute(text('SELECT "embedding" FROM "scene_embeddings" LIMIT 1'))
        async with recorded_statements(db_engine) as model_column:
            await session.execute(select(SceneEmbeddingModel.embedding_model_id).limit(1))
            await session.execute(select(named.embedding_model_id).limit(1))

    assert any(reads_vectors(statement) for statement in whole_rows)
    assert any(reads_vectors(statement) for statement in vector_column)
    assert any(reads_vectors(statement) for statement in aliased_vector_column)
    assert any(reads_vectors(statement) for statement in named_whole_rows)
    assert any(reads_vectors(statement) for statement in named_vector_count)
    assert any(reads_vectors(statement) for statement in quoted_vector_column)
    # 전제: 이름을 준 별칭은 테이블 이름 대신 그 이름으로 컬럼을 고른다.
    assert not any("scene_embeddings.embedding" in statement for statement in named_whole_rows)
    assert model_column and not any(reads_vectors(statement) for statement in model_column)
