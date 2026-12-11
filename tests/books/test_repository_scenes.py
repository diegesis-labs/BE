"""위치 알림이 장면을 읽는 저장소(app/books/repository.py의 SceneReader 기능)의 통합 테스트.

TC-6.3.2부터 TC-6.3.6까지와 TC-6.1.8의 `SceneReader` 쪽을 docs/backlog/epic-6/testcase.md의 합격
기준대로 확인한다. 포트의 약속은 app/core/ports.py의 SceneReader에, 결정은 ADR-054, ADR-070,
ADR-072에 있다.

- 상태는 tests/support/recommendation.py의 save_normal_books로 만든다. 책은 저장 기능으로 넣으므로
  저장된 값의 모양이 저장소가 쓰는 것과 같다. 장면의 ID는 그 도우미가 SQL로 읽어 준 것이다.
- 기대하는 장면의 범위는 normal_state_books()에서 꺼내고, 언급된 곡은 testcase.md의 값을 글자
  그대로 적어 함께 견준다. 도우미의 값으로만 기대를 만들면 도우미와 저장소가 함께 틀려도 초록이다.
- 곡 ID는 tests/support/streaming.py의 ID1, ID2만 쓴다(D-68).
- 한 세션으로 이어서 부르는 테스트가 있다. 앞의 호출이 실패한 문장을 보내 트랜잭션을 망가뜨리면
  같은 세션의 뒤 호출이 실패하므로 드러난다.
- TC-6.1.8의 관리자용 읽기 포트 쪽은 tests/books/test_repository_refs.py가 본다.
"""

import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.books import repository as books_repository
from app.books.repository import BooksRepository
from app.core.ports import ChapterScenes, MentionedTrack, SceneSpan, StreamingTrackRef
from tests.support.books import save_and_commit, sized_book
from tests.support.reading_progress import BOOK_A, BOOK_B
from tests.support.recommendation import (
    M4,
    OTHER4,
    StoredBooks,
    normal_state_books,
    save_normal_books,
)
from tests.support.statements import locks_rows, recorded_commits, recorded_statements
from tests.support.streaming import ID1, ID2

pytestmark = pytest.mark.integration

# 32비트 정수(PostgreSQL의 integer)와 64비트 정수(bigint)의 범위를 넘는 수.
OVER_INT32 = 2**31
UNDER_INT32 = -(2**31) - 1
OVER_INT64 = 2**63
UNDER_INT64 = -(2**63) - 1
FORTY_BITS = 2**40  # 1099511627776. 32비트는 넘고 64비트에는 드는 수.

# 이 Epic 전에 적재된 장면의 언급된 곡. 서비스의 키가 없고, 둘째 항목에는 artist 키도 없다.
OLD_TRACKS_JSON = '[{"title": "Old Song", "artist": null}, {"title": "Older Song"}]'
OLD_TRACKS = (
    MentionedTrack(title="Old Song", artist=None, refs=()),
    MentionedTrack(title="Older Song", artist=None, refs=()),
)


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


# testcase.md 머리의 "정상 상태"에 적힌 언급된 곡. 순서와 쌍까지 글자 그대로다.
S2_TRACKS = (
    MentionedTrack(title="Song A", artist="Artist A", refs=(spotify(ID1),)),
    MentionedTrack(title="Song B", artist=None, refs=()),
    MentionedTrack(title="Song C", artist="Artist C", refs=(spotify(ID2),)),
)
S4_TRACKS = (MentionedTrack(title="Song E", artist=None, refs=()),)
T1_TRACKS = (MentionedTrack(title="Song D", artist="Artist D", refs=(spotify(ID1),)),)


def span(stored: StoredBooks, external_id: str) -> SceneSpan:
    """정상 상태의 장면 하나를 find_scenes로 읽었을 때의 값. ID는 저장된 scenes.id다."""
    [scene] = [
        scene
        for book in normal_state_books()
        for scene in book.scenes
        if scene.external_id == external_id
    ]
    return SceneSpan(
        id=stored.scene_ids[external_id],
        start_sentence_idx=scene.start_sentence_idx,
        end_sentence_idx=scene.end_sentence_idx,
        mentioned_tracks=scene.mentioned_tracks,
    )


async def overwrite_tracks(engine: AsyncEngine, scene_id: uuid.UUID, tracks_json: str) -> None:
    """장면 하나의 mentioned_tracks를 SQL로 tracks_json(JSON의 글자)으로 바꾼다."""
    async with engine.begin() as connection:
        result = await connection.execute(
            text("UPDATE scenes SET mentioned_tracks = CAST(:tracks AS jsonb) WHERE id = :id"),
            {"tracks": tracks_json, "id": scene_id},
        )
    assert result.rowcount == 1


async def model_id(engine: AsyncEngine, name: str) -> int:
    async with engine.connect() as connection:
        return (
            await connection.execute(
                text("SELECT id FROM embedding_models WHERE name = :name"), {"name": name}
            )
        ).scalar_one()


def ids_of(chapter: ChapterScenes | None, stored: StoredBooks) -> list[str]:
    """돌려받은 장면들의 이름(external_id). 정상 상태에 없는 ID는 그 UUID의 글자로 둔다."""
    assert chapter is not None
    names = {scene_id: name for name, scene_id in stored.scene_ids.items()}
    return [names.get(scene.id, str(scene.id)) for scene in chapter.scenes]


# --- TC-6.3.2 없는 대상과 담을 수 없는 값 -----------------------------------------------------


async def test_find_scenes_is_none_without_the_book_or_chapter_and_reads_the_latest_range(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.3.2: 없는 대상은 오류 없이 None이고, 큰 문장 인덱스에도 최신 버전의 챕터 범위가 나온다.

    모든 호출을 한 세션으로 이어서 부른다. 담을 수 없는 책 ID와 챕터 번호는 문장을 하나도 보내지
    않는다. 데이터베이스의 오류를 잡아 None으로 바꾸는 구현은 문장을 보내므로 드러난다.
    """
    stored = await save_normal_books(db_session_factory)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        async with recorded_statements(db_engine) as unstorable_statements:
            unstorable = [
                await repository.find_scenes(book_id, chapter_no, 0, 9)
                for book_id, chapter_no in [
                    ("book-\x00a", 1),
                    ("book-\ud800a", 1),
                    (BOOK_A, OVER_INT32),
                    (BOOK_A, OVER_INT64),
                    (BOOK_A, UNDER_INT32),
                    (BOOK_A, UNDER_INT64),
                ]
            ]
        missing = [
            await repository.find_scenes(book_id, chapter_no, 0, 9)
            for book_id, chapter_no in [
                ("no-such-book", 1),
                (BOOK_A, 3),
                (BOOK_A, 0),
                (BOOK_A, -1),
            ]
        ]
        small = await repository.find_scenes(BOOK_A, 1, 0, 9)
        big_last = [
            await repository.find_scenes(BOOK_A, 1, first, last)
            for first, last in [
                (0, FORTY_BITS),
                (0, OVER_INT64),
                (FORTY_BITS, FORTY_BITS + 1),
                (OVER_INT64, OVER_INT64 + 1),
                (UNDER_INT64, 9),
                (UNDER_INT32, UNDER_INT32),
            ]
        ]
        second = await repository.find_scenes(BOOK_A, 2, 100, 119)

    assert unstorable == [None] * 6
    assert unstorable_statements == []
    assert missing == [None] * 4
    # 옛 버전의 1장은 문장 0~199다. 최신 버전의 1장은 0~99이고, 그 앞부분에는 장면이 없다.
    assert small == ChapterScenes(first_sentence_idx=0, last_sentence_idx=99, scenes=())
    # 큰 문장 인덱스에는 챕터의 범위를 돌려준다. 그때의 장면 목록은 포트가 정하지 않는다.
    assert [
        None if chapter is None else (chapter.first_sentence_idx, chapter.last_sentence_idx)
        for chapter in big_last
    ] == [(0, 99)] * 6
    assert second == ChapterScenes(
        first_sentence_idx=100, last_sentence_idx=149, scenes=(span(stored, "s4"),)
    )
    assert second is not None
    assert second.scenes[0].mentioned_tracks == S4_TRACKS


# --- TC-6.3.3 겹침의 조건과 장면의 값 ---------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        (29, 30, ["s1", "s2"]),  # s1의 끝 문장과 s2의 첫 문장이 한 문장씩만 겹친다.
        (30, 30, ["s2"]),
        (50, 59, []),  # s2(30~49)와 s3(60~79) 사이. 둘 다 맞닿기만 한다.
        (49, 60, ["s2", "s3"]),  # s2의 끝 문장과 s3의 첫 문장.
        (0, 99, ["s1", "s2", "s3"]),
    ],
    ids=["29-30", "30-30", "50-59", "49-60", "0-99"],
)
async def test_find_scenes_returns_scenes_that_share_at_least_one_sentence(
    db_session_factory: async_sessionmaker[AsyncSession],
    first: int,
    last: int,
    expected: list[str],
) -> None:
    """TC-6.3.3: 한 문장만 겹쳐도 나오고, 맞닿기만 한 장면은 나오지 않는다.

    장면마다 ID, 시작과 끝의 문장 인덱스, 언급된 곡을 레코드로 통째로 견준다.
    """
    stored = await save_normal_books(db_session_factory)

    async with db_session_factory() as session:
        chapter = await BooksRepository(session).find_scenes(BOOK_A, 1, first, last)

    assert chapter == ChapterScenes(
        first_sentence_idx=0,
        last_sentence_idx=99,
        scenes=tuple(span(stored, name) for name in expected),
    )
    assert ids_of(chapter, stored) == expected


async def test_find_scenes_returns_the_mentioned_tracks_in_order_with_their_refs(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.3: s2의 언급된 곡 셋이 적힌 순서와 쌍 그대로다. 기대값은 testcase.md의 글자다."""
    stored = await save_normal_books(db_session_factory)

    async with db_session_factory() as session:
        chapter = await BooksRepository(session).find_scenes(BOOK_A, 1, 30, 49)

    assert chapter is not None
    assert chapter.scenes == (
        SceneSpan(
            id=stored.scene_ids["s2"],
            start_sentence_idx=30,
            end_sentence_idx=49,
            mentioned_tracks=S2_TRACKS,
        ),
    )


# --- TC-6.3.4 최신 버전과 그 책의 장면만 --------------------------------------------------------


async def test_find_scenes_reads_only_the_latest_version_of_that_book(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.4: book_a의 결과에 옛 버전의 old와 book_b의 장면이 없고, book_b는 t1, t2뿐이다.

    old(문장 0~199)와 t1, t2(문장 0~39)는 모두 book_a의 1장의 범위 (0, 99)와 겹친다. 그래서 버전이나
    책을 가리지 않는 구현은 이 장면들을 함께 낸다.
    """
    stored = await save_normal_books(db_session_factory)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        book_a = await repository.find_scenes(BOOK_A, 1, 0, 99)
        book_b = await repository.find_scenes(BOOK_B, 1, 0, 39)

    assert ids_of(book_a, stored) == ["s1", "s2", "s3"]
    assert book_a is not None
    found = {scene.id for scene in book_a.scenes}
    assert found.isdisjoint({stored.scene_ids[name] for name in ("old", "t1", "t2")})
    assert book_b == ChapterScenes(
        first_sentence_idx=0,
        last_sentence_idx=39,
        scenes=(span(stored, "t1"), span(stored, "t2")),
    )
    assert book_b is not None
    assert book_b.scenes[0].mentioned_tracks == T1_TRACKS
    assert book_b.scenes[1].mentioned_tracks == ()


# --- TC-6.3.5 SQL 한 문장 ---------------------------------------------------------------------

# 장면 선택에 쓰지 않는 값. find_scenes의 문장에 나오면 안 된다.
UNUSED_SCENE_VALUES = re.compile(r"\b(caption|valence|arousal|tags|gems|scene_embeddings)\b")


@pytest.mark.parametrize("scene_count", [3, 300])
async def test_find_scenes_and_get_scene_vector_send_one_select_each(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    scene_count: int,
) -> None:
    """TC-6.3.5: 장면이 3개인 책과 300개인 책에서 두 기능은 호출 하나에 SQL 한 문장이다.

    챕터를 찾는 문장과 장면을 찾는 문장을 따로 보내거나 장면마다 문장을 보내면 문장의 수가
    늘어난다. 문장은 행을 잠그지 않는 SELECT이고, 커밋하지 않는다. 장면을 고르는 데 쓰지 않는
    캡션, 평가 라벨, 벡터는 find_scenes가 읽지 않는다.
    """
    book = sized_book("sized-book", chapter_count=1, scene_count=scene_count)
    await save_and_commit(db_session_factory, book)
    [chapter_to_store] = book.chapters
    muq_mulan = await model_id(db_engine, "muq-mulan")

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        async with recorded_commits(db_engine) as commits:
            async with recorded_statements(db_engine) as scene_statements:
                chapter = await repository.find_scenes(
                    book.id,
                    1,
                    chapter_to_store.first_sentence_idx,
                    chapter_to_store.last_sentence_idx,
                )
            assert chapter is not None
            async with recorded_statements(db_engine) as vector_statements:
                vector = await repository.get_scene_vector(chapter.scenes[-1].id, muq_mulan)

    assert len(chapter.scenes) == scene_count
    assert [scene.start_sentence_idx for scene in chapter.scenes] == list(range(scene_count))
    assert vector is not None
    assert len(vector) == 512
    assert len(scene_statements) == 1
    assert len(vector_statements) == 1
    for statement in (*scene_statements, *vector_statements):
        assert statement.lstrip().upper().startswith("SELECT"), statement
        assert not locks_rows(statement), statement
    assert UNUSED_SCENE_VALUES.search(scene_statements[0]) is None, scene_statements[0]
    assert commits == []


# --- TC-6.3.6 장면의 벡터 ---------------------------------------------------------------------


async def test_get_scene_vector_returns_only_the_vector_of_that_scene_and_model(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.3.6: (s1, m4)만 [1,0,0,0]이고 나머지는 None이다.

    t1에는 other4의 벡터가, s1에는 m4의 벡터가 있다(전제로 읽어 둔다). 그래서 모델을 조건에서 뺀
    구현은 (t1, m4)와 (s1, other4)에 다른 모델의 벡터를 낸다. 32비트 정수를 넘는 모델 ID는 문장을
    보내지 않는다. 모든 호출을 한 세션으로 이어서 부른다.
    """
    stored = await save_normal_books(db_session_factory)
    m4, other4 = stored.model_ids[M4], stored.model_ids[OTHER4]
    s1, t1 = stored.scene_ids["s1"], stored.scene_ids["t1"]

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        async with recorded_statements(db_engine) as unstorable_statements:
            over_int32 = await repository.get_scene_vector(s1, OVER_INT32)
            under_int32 = await repository.get_scene_vector(s1, UNDER_INT32)
        s1_m4 = await repository.get_scene_vector(s1, m4)
        t1_m4 = await repository.get_scene_vector(t1, m4)
        s1_other4 = await repository.get_scene_vector(s1, other4)
        unknown_m4 = await repository.get_scene_vector(uuid.uuid4(), m4)
        t1_other4 = await repository.get_scene_vector(t1, other4)

    assert s1_m4 == [1.0, 0.0, 0.0, 0.0]
    assert t1_m4 is None
    assert s1_other4 is None
    assert unknown_m4 is None
    assert (over_int32, under_int32) == (None, None)
    assert unstorable_statements == []
    # 전제: t1에는 other4의 벡터가 있다. 없으면 (t1, m4)가 모델을 가리지 않아도 None이다.
    assert t1_other4 == [1.0, 0.0, 0.0, 0.0]


# --- TC-6.1.8 (SceneReader 쪽) 곡 ID를 받기 전에 적재된 장면 ----------------------------------


async def test_items_without_registry_keys_read_as_tracks_without_refs(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.1.8(SceneReader): 서비스의 키가 없는 항목은 오류 없이 쌍이 없는 곡이다.

    둘째 항목은 artist 키까지 없다. 항목에서 키를 `[]`로 꺼내는 구현은 KeyError를 낸다. 곡을
    건너뛰는 구현은 곡이 둘보다 적다. 같은 세션으로 2장을 이어서 읽어, 앞의 읽기가 트랜잭션을
    망가뜨리지 않았음을 본다.
    """
    stored = await save_normal_books(db_session_factory)
    await overwrite_tracks(db_engine, stored.scene_ids["s2"], OLD_TRACKS_JSON)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        first = await repository.find_scenes(BOOK_A, 1, 30, 49)
        second = await repository.find_scenes(BOOK_A, 2, 100, 119)

    assert first == ChapterScenes(
        first_sentence_idx=0,
        last_sentence_idx=99,
        scenes=(
            SceneSpan(
                id=stored.scene_ids["s2"],
                start_sentence_idx=30,
                end_sentence_idx=49,
                mentioned_tracks=OLD_TRACKS,
            ),
        ),
    )
    assert first is not None
    assert [track.refs for track in first.scenes[0].mentioned_tracks] == [(), ()]
    assert second == ChapterScenes(
        first_sentence_idx=100, last_sentence_idx=149, scenes=(span(stored, "s4"),)
    )


# --- 관리자용 읽기와 같은 곡 ------------------------------------------------------------------


@pytest.mark.parametrize(
    "tracks_json", [None, OLD_TRACKS_JSON], ids=["normal-state", "before-track-ids"]
)
async def test_find_scenes_and_inspect_chapter_return_the_same_tracks(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    tracks_json: str | None,
) -> None:
    """같은 장면을 위치 알림용 읽기와 관리자용 읽기로 읽으면 언급된 곡이 같다.

    두 읽기가 다르면 관리자가 본 곡과 독자가 받는 후보가 어긋난다. 정상 상태의 s2와, 이 Epic 전의
    모양으로 바꾼 s2를 본다. 최신 버전은 2이고 그 1장에 s2가 있다.
    """
    stored = await save_normal_books(db_session_factory)
    if tracks_json is not None:
        await overwrite_tracks(db_engine, stored.scene_ids["s2"], tracks_json)

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        inspected = await repository.inspect_chapter(BOOK_A, 2, 1)
        found = await repository.find_scenes(BOOK_A, 1, 30, 49)

    assert inspected is not None
    assert found is not None
    [inspected_s2] = [scene for scene in inspected.scenes if scene.external_id == "s2"]
    [found_s2] = found.scenes
    assert found_s2.mentioned_tracks == inspected_s2.mentioned_tracks
    assert found_s2.mentioned_tracks == (S2_TRACKS if tracks_json is None else OLD_TRACKS)


async def test_find_scenes_turns_the_stored_tracks_into_tracks_with_the_shared_function(
    db_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """find_scenes는 저장된 목록을 관리자용 읽기와 같은 함수(_mentioned_tracks_from_json)로 바꾼다.

    그 함수를 기록하는 것으로 바꿔 두고 읽는다. 장면마다 저장된 목록 그대로 한 번씩 불리고, 그
    함수가 돌려준 값이 장면에 그대로 담긴다. 같은 변환을 따로 만든 구현은 그 함수를 부르지 않는다.
    """
    stored = await save_normal_books(db_session_factory)
    received: list[Sequence[Mapping[str, Any]]] = []
    marker = (MentionedTrack(title="marker", artist=None, refs=()),)

    def recording(items: Sequence[Mapping[str, Any]]) -> tuple[MentionedTrack, ...]:
        received.append(items)
        return marker

    monkeypatch.setattr(books_repository, "_mentioned_tracks_from_json", recording)

    async with db_session_factory() as session:
        chapter = await BooksRepository(session).find_scenes(BOOK_A, 1, 29, 30)

    assert ids_of(chapter, stored) == ["s1", "s2"]
    assert chapter is not None
    assert [scene.mentioned_tracks for scene in chapter.scenes] == [marker, marker]
    assert received == [
        [],
        [
            {"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1},
            {"title": "Song B", "artist": None, "spotify_track_id": None},
            {"title": "Song C", "artist": "Artist C", "spotify_track_id": ID2},
        ],
    ]
