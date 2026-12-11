"""위치 알림의 도우미(tests/support/recommendation.py)가 지키는 약속.

가짜가 틀리면 그 가짜를 끼운 service와 경로의 테스트가 함께 틀려도 초록이 된다. 예를 들어 가짜
벡터 검색이 먼 것부터 내거나 유사도 자리에 거리를 담으면, 후보의 순서를 뒤집는 service도 초록이
된다. 가짜 장면 읽기가 옛 버전의 장면을 내면, 옛 버전을 가리지 않는 service도 초록이 된다. 그래서
가짜가 포트의 약속(app/core/ports.py의 SceneReader, VectorSearch, RecommendationStore)을 실제 구현과
같은 규칙으로 지키는지를 여기서 본다.

"정상 상태"의 책과 곡도 여기서 본다. 값이 docs/backlog/epic-6/testcase.md의 머리와 다르면, 그
상태를 전제로 쓴 케이스가 엉뚱한 값으로 초록이 된다. 그래서 값을 testcase.md의 글자 그대로
견준다. 데이터베이스와 네트워크 없이 본다.

"정상 상태"의 책과 곡과 사용자를 데이터베이스에 만드는 도우미(add_embedding_models,
save_normal_books, store_normal_books, save_normal_tracks, store_normal_tracks, add_normal_users,
store_normal_logins)는 실제 데이터베이스로 본다. 이 테스트들에만 integration 표시가 있다. 저장된
상태는 도우미를 거치지 않고 SQL로 읽는다.
"""

import ast
import asyncio
import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, async_sessionmaker

from app.core.database import create_engine
from app.core.ports import (
    BookToStore,
    ChapterScenes,
    DesignatedCandidate,
    EmbeddingCandidate,
    MentionedTrack,
    SceneSpan,
    SegmentMatch,
    SegmentToStore,
    StreamingTrackRef,
    TrackToStore,
)
from app.main import create_app
from tests.support import reading_progress, streaming
from tests.support.recommendation import (
    BOOK_A,
    BOOK_B,
    ID1,
    ID2,
    M4,
    NORMAL_MODELS,
    OTHER4,
    OTHER_ID,
    READER_ID,
    FakeRecommendationStore,
    FakeSceneReader,
    FakeVectorSearch,
    NormalFakes,
    StoredBooks,
    StoredTracks,
    add_embedding_models,
    add_normal_users,
    fake_scene_id,
    fake_segment_id,
    normal_fakes,
    normal_state_books,
    normal_state_tracks,
    replace_scene,
    save_normal_books,
    save_normal_tracks,
    store_normal_books,
    store_normal_logins,
    store_normal_tracks,
)

RECOMMENDATION_PATH = Path(__file__).with_name("recommendation.py")

# 가짜에 넘기는 모델의 ID. 이름과 ID가 서로 다르면 가짜가 모델을 가리는지 볼 수 있다.
MODEL_IDS = {M4: 41, OTHER4: 47}

S1_VECTOR = [1.0, 0.0, 0.0, 0.0]
S2_VECTOR = [0.0, 1.0, 0.0, 0.0]
S3_VECTOR = [0.0, 0.0, 1.0, 0.0]


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


# --- 상수 -------------------------------------------------------------------------------------


def test_models_and_users_are_the_fixed_values() -> None:
    assert (M4, OTHER4) == ("m4", "other4")
    assert NORMAL_MODELS == (("m4", 4), ("other4", 4))
    assert isinstance(READER_ID, UUID)
    assert isinstance(OTHER_ID, UUID)
    assert READER_ID != OTHER_ID


def test_book_ids_and_spotify_ids_are_imported_not_written_again() -> None:
    """ID1, ID2, BOOK_A, BOOK_B는 원래의 파일에서 가져온 값이다.

    같은 값을 두 곳에 적으면 한쪽만 고쳤을 때 테스트끼리 어긋난다. 문자열은 값이 같으면 같은 객체일
    수 있어서 `is`로는 가려지지 않으므로, 파일의 내용에 ID의 글자열이 없는지와 이름에 값을 대입하는
    문장이 없는지를 본다.
    """
    source = RECOMMENDATION_PATH.read_text(encoding="utf-8")

    assert streaming.ID1 not in source
    assert streaming.ID2 not in source
    assigned = {
        target.id
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    }
    assert assigned.isdisjoint({"ID1", "ID2", "BOOK_A", "BOOK_B"})
    assert (ID1, ID2) == (streaming.ID1, streaming.ID2)
    assert (BOOK_A, BOOK_B) == (reading_progress.BOOK_A, reading_progress.BOOK_B)
    assert (BOOK_A, BOOK_B) == ("book-a", "book-b")


# --- 정상 상태의 책 -----------------------------------------------------------------------------

S2_TRACKS = (
    MentionedTrack(title="Song A", artist="Artist A", refs=(spotify(ID1),)),
    MentionedTrack(title="Song B", artist=None, refs=()),
    MentionedTrack(title="Song C", artist="Artist C", refs=(spotify(ID2),)),
)
S4_TRACKS = (MentionedTrack(title="Song E", artist=None, refs=()),)
T1_TRACKS = (MentionedTrack(title="Song D", artist="Artist D", refs=(spotify(ID1),)),)

# 저장하는 순서의 책마다 (책 ID, 챕터의 (번호, 첫 문장, 마지막 문장), 장면의 (ID, 시작, 끝, 언급된
# 곡, 벡터)). testcase.md 머리의 "정상 상태" 그대로다.
EXPECTED_BOOKS = [
    (
        "book-a",
        [(1, 0, 199)],
        [("old", 0, 199, (), {"m4": [1.0, 0.0, 0.0, 0.0]})],
    ),
    (
        "book-a",
        [(1, 0, 99), (2, 100, 149)],
        [
            ("s1", 10, 29, (), {"m4": [1.0, 0.0, 0.0, 0.0]}),
            ("s2", 30, 49, S2_TRACKS, {"m4": [0.0, 1.0, 0.0, 0.0]}),
            ("s3", 60, 79, (), {"m4": [0.0, 0.0, 1.0, 0.0]}),
            ("s4", 100, 119, S4_TRACKS, {"m4": [1.0, 0.0, 0.0, 0.0]}),
        ],
    ),
    (
        "book-b",
        [(1, 0, 39)],
        [
            ("t1", 0, 19, T1_TRACKS, {"other4": [1.0, 0.0, 0.0, 0.0]}),
            ("t2", 20, 39, (), {"other4": [0.0, 1.0, 0.0, 0.0]}),
        ],
    ),
]


def book_summary(book: BookToStore) -> tuple[object, ...]:
    return (
        book.id,
        [(c.chapter_no, c.first_sentence_idx, c.last_sentence_idx) for c in book.chapters],
        [
            (
                s.external_id,
                s.start_sentence_idx,
                s.end_sentence_idx,
                s.mentioned_tracks,
                {name: list(vector) for name, vector in s.embeddings.items()},
            )
            for s in book.scenes
        ],
    )


def test_normal_state_books_are_the_testcase_values() -> None:
    assert [book_summary(book) for book in normal_state_books()] == [
        (book_id, chapters, scenes) for book_id, chapters, scenes in EXPECTED_BOOKS
    ]


def test_normal_state_scenes_have_no_labels_and_unit_vectors() -> None:
    for book in normal_state_books():
        for scene in book.scenes:
            assert (scene.valence, scene.arousal, scene.tags, scene.gems) == (
                None,
                None,
                None,
                None,
            )
            assert isinstance(scene.caption, str) and scene.caption
            for vector in scene.embeddings.values():
                assert math.isclose(sum(x * x for x in vector), 1.0)


def test_normal_state_chapters_hold_their_own_sentences() -> None:
    # 챕터의 본문은 그 챕터의 문장 범위를 빠짐없이 담고, 문장마다 다른 글이다.
    for book in normal_state_books():
        assert book.title and book.language
        texts: list[str] = []
        for chapter in book.chapters:
            paragraphs = chapter.content["paragraphs"]
            assert isinstance(paragraphs, list)
            sentences = [s for p in paragraphs for s in p["sentences"]]
            assert [s["idx"] for s in sentences] == list(
                range(chapter.first_sentence_idx, chapter.last_sentence_idx + 1)
            )
            texts.extend(s["text"] for s in sentences)
        assert len(texts) == len(set(texts))


def test_normal_state_books_are_new_objects_on_every_call() -> None:
    # 케이스가 한 곳을 바꿔 써도 다른 케이스의 상태가 바뀌지 않아야 한다.
    first, second = normal_state_books(), normal_state_books()

    assert first == second
    assert first[1] is not second[1]
    assert first[1].scenes[0].embeddings is not second[1].scenes[0].embeddings
    assert first[1].scenes[0].embeddings["m4"] is not second[1].scenes[0].embeddings["m4"]


def test_replace_scene_changes_only_that_scene() -> None:
    books = normal_state_books()
    tracks = (MentionedTrack(title="Song X", artist=None, refs=()),)

    changed = replace_scene(books, "s2", mentioned_tracks=tracks)

    assert changed[1].scenes[1] == replace(books[1].scenes[1], mentioned_tracks=tracks)
    assert (
        changed[1].scenes[:1] + changed[1].scenes[2:] == books[1].scenes[:1] + books[1].scenes[2:]
    )
    assert (changed[0], changed[2]) == (books[0], books[2])
    assert changed[1].chapters == books[1].chapters
    assert books == normal_state_books()  # 받은 책은 그대로다.


@pytest.mark.parametrize("external_id", ["nope", "dup"])
def test_replace_scene_rejects_an_id_that_is_not_exactly_one_scene(external_id: str) -> None:
    books = normal_state_books()
    books = replace_scene(books, "t2", external_id="dup")
    books = replace_scene(books, "s3", external_id="dup") if external_id == "dup" else books

    with pytest.raises(ValueError):
        replace_scene(books, external_id, start_sentence_idx=0)


# --- 정상 상태의 곡 -----------------------------------------------------------------------------


def _segment(external_id: str, start_ms: int, end_ms: int, vector: list[float]) -> SegmentToStore:
    return SegmentToStore(
        external_id=external_id,
        start_ms=start_ms,
        end_ms=end_ms,
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        embeddings={"m4": vector},
    )


EXPECTED_TRACKS = (
    TrackToStore(
        id="track_a",
        title="Quiet Streets",
        artist="Example Artist",
        duration_ms=180000,
        license="CC-BY-4.0",
        attribution="Quiet Streets by Example Artist, CC BY 4.0",
        storage_key="audio/track_a.mp3",
        segments=(
            _segment("a1", 0, 40000, [1.0, 0.0, 0.0, 0.0]),
            _segment("a2", 40000, 95000, [0.6, 0.8, 0.0, 0.0]),
        ),
    ),
    TrackToStore(
        id="track_b",
        title="Moonlight Sonata",
        artist="Example Pianist",
        duration_ms=240000,
        license="CC-PDM-1.0",
        attribution="Moonlight Sonata, performed by Example Pianist",
        storage_key="audio/track_b.mp3",
        segments=(_segment("b1", 10000, 70000, [0.0, 1.0, 0.0, 0.0]),),
    ),
)


def test_normal_state_tracks_are_the_testcase_values() -> None:
    assert normal_state_tracks() == EXPECTED_TRACKS


def test_normal_state_tracks_are_new_objects_with_unit_vectors() -> None:
    first, second = normal_state_tracks(), normal_state_tracks()

    assert first[0] is not second[0]
    assert first[0].segments[0].embeddings is not second[0].segments[0].embeddings
    for track in first:
        for segment in track.segments:
            for vector in segment.embeddings.values():
                assert math.isclose(sum(x * x for x in vector), 1.0)


# --- 가짜의 ID ----------------------------------------------------------------------------------


def test_fake_scene_id_is_the_same_for_the_same_arguments_only() -> None:
    assert fake_scene_id("book-a", 2, "s1") == fake_scene_id("book-a", 2, "s1")
    ids = {
        fake_scene_id("book-a", 2, "s1"),
        fake_scene_id("book-b", 2, "s1"),
        fake_scene_id("book-a", 1, "s1"),
        fake_scene_id("book-a", 2, "s2"),
        fake_scene_id("book-a", 21, "s1"),
        fake_scene_id("book-a2", 1, "s1"),
    }
    assert len(ids) == 6
    assert all(isinstance(i, UUID) for i in ids)


def test_fake_segment_id_is_the_same_for_the_same_arguments_only() -> None:
    assert fake_segment_id("track_a", "a1") == fake_segment_id("track_a", "a1")
    ids = {
        fake_segment_id("track_a", "a1"),
        fake_segment_id("track_b", "a1"),
        fake_segment_id("track_a", "a2"),
        fake_segment_id("track_a1", ""),
    }
    assert len(ids) == 4
    assert fake_segment_id("track_a", "a1") != fake_scene_id("track_a", 1, "a1")


# --- FakeSceneReader --------------------------------------------------------------------------


def span(
    book_id: str,
    version_no: int,
    external_id: str,
    start: int,
    end: int,
    tracks: tuple[MentionedTrack, ...] = (),
) -> SceneSpan:
    return SceneSpan(
        id=fake_scene_id(book_id, version_no, external_id),
        start_sentence_idx=start,
        end_sentence_idx=end,
        mentioned_tracks=tracks,
    )


SPANS = {
    "s1": span(BOOK_A, 2, "s1", 10, 29),
    "s2": span(BOOK_A, 2, "s2", 30, 49, S2_TRACKS),
    "s3": span(BOOK_A, 2, "s3", 60, 79),
    "s4": span(BOOK_A, 2, "s4", 100, 119, S4_TRACKS),
    "t1": span(BOOK_B, 1, "t1", 0, 19, T1_TRACKS),
    "t2": span(BOOK_B, 1, "t2", 20, 39),
}


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        (29, 30, ["s1", "s2"]),
        (30, 30, ["s2"]),
        (50, 59, []),  # s2는 49에서 끝나고 s3은 60에서 시작한다. 맞닿기만 한 장면은 겹치지 않는다.
        (49, 60, ["s2", "s3"]),
        (0, 99, ["s1", "s2", "s3"]),
    ],
)
async def test_find_scenes_returns_overlapping_scenes_of_the_latest_version(
    first: int, last: int, expected: list[str]
) -> None:
    reader = FakeSceneReader(normal_state_books(), model_ids=MODEL_IDS)

    found = await reader.find_scenes(BOOK_A, 1, first, last)

    # 챕터의 범위는 최신 버전의 것이다. 옛 버전의 (0, 199)가 아니다. 옛 버전의 장면 old도 없다.
    assert found == ChapterScenes(
        first_sentence_idx=0,
        last_sentence_idx=99,
        scenes=tuple(SPANS[name] for name in expected),
    )


async def test_find_scenes_reads_each_chapter_and_book_by_itself() -> None:
    reader = FakeSceneReader(normal_state_books(), model_ids=MODEL_IDS)

    assert await reader.find_scenes(BOOK_A, 2, 100, 119) == ChapterScenes(100, 149, (SPANS["s4"],))
    assert await reader.find_scenes(BOOK_B, 1, 0, 39) == ChapterScenes(
        0, 39, (SPANS["t1"], SPANS["t2"])
    )
    # book_a의 1장의 문장 범위로 book_b를 읽어도 book_a의 장면은 나오지 않는다.
    assert await reader.find_scenes(BOOK_B, 1, 0, 99) == ChapterScenes(
        0, 39, (SPANS["t1"], SPANS["t2"])
    )


@pytest.mark.parametrize(
    ("book_id", "chapter_no"),
    [("nope", 1), (BOOK_A, 3), (BOOK_A, 0), (BOOK_A, -1), (BOOK_B, 2)],
)
async def test_find_scenes_is_none_without_the_book_or_chapter(
    book_id: str, chapter_no: int
) -> None:
    reader = FakeSceneReader(normal_state_books(), model_ids=MODEL_IDS)

    assert await reader.find_scenes(book_id, chapter_no, 0, 9) is None


async def test_find_scenes_does_not_check_the_range_against_the_chapter() -> None:
    # 받은 범위가 챕터 안인지, 순서가 맞는지는 service가 돌려받은 범위로 가린다.
    reader = FakeSceneReader(normal_state_books(), model_ids=MODEL_IDS)

    wide = await reader.find_scenes(BOOK_A, 1, 0, 1099511627776)
    reversed_range = await reader.find_scenes(BOOK_A, 1, 50, 10)

    # 32비트를 넘는 문장 인덱스에서 장면의 내용은 포트가 정하지 않는다. 챕터의 범위만 본다.
    assert wide is not None
    assert (wide.first_sentence_idx, wide.last_sentence_idx) == (0, 99)
    assert reversed_range == ChapterScenes(0, 99, ())


async def test_find_scenes_with_only_the_old_version_reads_the_old_chapter() -> None:
    # 버전 1만 넘기면 그것이 최신이다. 같은 ID의 책 가운데 뒤에 온 것이 최신이라는 규칙의 확인이다.
    old_only = normal_state_books()[:1]
    reader = FakeSceneReader(old_only, model_ids=MODEL_IDS)

    assert await reader.find_scenes(BOOK_A, 1, 0, 9) == ChapterScenes(
        0, 199, (span(BOOK_A, 1, "old", 0, 199),)
    )
    assert await reader.find_scenes(BOOK_A, 2, 100, 119) is None


async def test_find_scenes_orders_by_start_then_by_scene_id() -> None:
    # 장면을 넣은 순서와 상관없이 시작 문장의 순서이고, 시작이 같으면 장면 ID의 순서다.
    books = normal_state_books()
    latest = books[1]
    twin = replace(latest.scenes[0], external_id="s1-twin", end_sentence_idx=12)
    shuffled = replace(latest, scenes=(latest.scenes[2], twin, latest.scenes[1], latest.scenes[0]))
    reader = FakeSceneReader((books[0], shuffled), model_ids=MODEL_IDS)

    found = await reader.find_scenes(BOOK_A, 1, 0, 99)

    assert found is not None
    twin_span = span(BOOK_A, 2, "s1-twin", 10, 12)
    first_two = sorted([SPANS["s1"], twin_span], key=lambda s: s.id)
    assert found.scenes == (*first_two, SPANS["s2"], SPANS["s3"])


@pytest.mark.parametrize(
    ("scene", "model", "expected"),
    [
        ("s1", M4, [1.0, 0.0, 0.0, 0.0]),
        ("s2", M4, [0.0, 1.0, 0.0, 0.0]),
        ("t1", M4, None),  # book_b의 장면은 other4의 벡터만 있다.
        ("t1", OTHER4, [1.0, 0.0, 0.0, 0.0]),
        ("t2", OTHER4, [0.0, 1.0, 0.0, 0.0]),
        ("s1", OTHER4, None),
        ("old", M4, [1.0, 0.0, 0.0, 0.0]),  # 옛 버전의 장면도 ID로 찾는다.
    ],
)
async def test_get_scene_vector_returns_only_the_vector_of_that_model(
    scene: str, model: str, expected: list[float] | None
) -> None:
    fakes = normal_fakes()

    vector = await fakes.scenes.get_scene_vector(fakes.scene_ids[scene], fakes.model_ids[model])

    assert (None if vector is None else list(vector)) == expected


async def test_get_scene_vector_is_none_for_an_unknown_scene_or_model() -> None:
    fakes = normal_fakes()

    assert await fakes.scenes.get_scene_vector(uuid4(), fakes.model_ids[M4]) is None
    assert await fakes.scenes.get_scene_vector(fakes.scene_ids["s1"], 999) is None


async def test_scene_reader_records_calls_in_order() -> None:
    reader = FakeSceneReader(normal_state_books(), model_ids=MODEL_IDS)
    scene_id = fake_scene_id(BOOK_A, 2, "s1")

    await reader.find_scenes(BOOK_A, 1, 10, 20)
    await reader.get_scene_vector(scene_id, 41)
    await reader.find_scenes("nope", 1, 0, 9)

    assert reader.calls == [
        ("find_scenes", BOOK_A, 1, 10, 20),
        ("get_scene_vector", scene_id, 41),
        ("find_scenes", "nope", 1, 0, 9),
    ]


# --- FakeVectorSearch -------------------------------------------------------------------------

# 곡마다 (제목, 아티스트, 길이, 라이선스, 저작자 표기, 음원의 키). testcase.md 그대로다.
TRACK_INFO = {
    "track_a": (
        "Quiet Streets",
        "Example Artist",
        180000,
        "CC-BY-4.0",
        "Quiet Streets by Example Artist, CC BY 4.0",
        "audio/track_a.mp3",
    ),
    "track_b": (
        "Moonlight Sonata",
        "Example Pianist",
        240000,
        "CC-PDM-1.0",
        "Moonlight Sonata, performed by Example Pianist",
        "audio/track_b.mp3",
    ),
}
SEGMENT_INFO = {
    "a1": ("track_a", 0, 40000),
    "a2": ("track_a", 40000, 95000),
    "b1": ("track_b", 10000, 70000),
}


def expected_match(segment: str, similarity: float) -> SegmentMatch:
    track_id, start_ms, end_ms = SEGMENT_INFO[segment]
    title, artist, duration_ms, license_id, attribution, audio_key = TRACK_INFO[track_id]
    return SegmentMatch(
        track_id=track_id,
        title=title,
        artist=artist,
        duration_ms=duration_ms,
        license=license_id,
        attribution=attribution,
        audio_key=audio_key,
        segment_id=fake_segment_id(track_id, segment),
        start_ms=start_ms,
        end_ms=end_ms,
        similarity=similarity,
    )


def assert_matches(found: list[SegmentMatch], expected: list[tuple[str, float]]) -> None:
    """순서, 곡과 구간의 값을 그대로, 유사도는 오차 1e-6으로 견준다."""
    assert [replace(m, similarity=0.0) for m in found] == [
        expected_match(segment, 0.0) for segment, _ in expected
    ]
    assert [m.similarity for m in found] == [
        pytest.approx(similarity, abs=1e-6) for _, similarity in expected
    ]


async def test_search_orders_by_similarity_for_the_s1_and_s2_vectors() -> None:
    search = FakeVectorSearch(normal_state_tracks(), model_ids=MODEL_IDS)

    assert_matches(
        await search.search_segments(S1_VECTOR, 41, 10), [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)]
    )
    assert_matches(
        await search.search_segments(S2_VECTOR, 41, 10), [("b1", 1.0), ("a2", 0.8), ("a1", 0.0)]
    )


async def test_search_computes_the_cosine_similarity() -> None:
    # 길이가 1이 아닌 벡터와, 정해 둔 답이 없는 벡터로도 코사인 유사도를 계산해 낸다.
    search = FakeVectorSearch(normal_state_tracks(), model_ids=MODEL_IDS)

    assert_matches(
        await search.search_segments([2.0, 0.0, 0.0, 0.0], 41, 10),
        [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)],
    )
    found = await search.search_segments([1.0, 1.0, 0.0, 0.0], 41, 10)
    half = 1 / math.sqrt(2)
    tied = sorted(["a1", "b1"], key=lambda name: fake_segment_id(SEGMENT_INFO[name][0], name))
    assert_matches(found, [("a2", 1.4 * half), (tied[0], half), (tied[1], half)])


@pytest.mark.parametrize(
    ("k", "expected"),
    [(1, ["a1"]), (2, ["a1", "a2"]), (3, ["a1", "a2", "b1"]), (10, ["a1", "a2", "b1"])],
)
async def test_search_returns_at_most_k_segments(k: int, expected: list[str]) -> None:
    search = FakeVectorSearch(normal_state_tracks(), model_ids=MODEL_IDS)

    found = await search.search_segments(S1_VECTOR, 41, k)

    assert [m.segment_id for m in found] == [
        fake_segment_id(SEGMENT_INFO[name][0], name) for name in expected
    ]


async def test_search_without_tracks_is_empty() -> None:
    assert await FakeVectorSearch(model_ids=MODEL_IDS).search_segments(S1_VECTOR, 41, 10) == []


async def test_search_looks_only_at_vectors_of_that_model() -> None:
    track_c = TrackToStore(
        id="track_c",
        title="Other Model",
        artist="Example Artist",
        duration_ms=60000,
        license="CC0-1.0",
        attribution="Other Model by Example Artist",
        storage_key="audio/track_c.mp3",
        segments=(replace(_segment("c1", 0, 1000, S1_VECTOR), embeddings={"other4": S1_VECTOR}),),
    )
    search = FakeVectorSearch((*normal_state_tracks(), track_c), model_ids=MODEL_IDS)

    by_m4 = await search.search_segments(S1_VECTOR, 41, 10)
    by_other4 = await search.search_segments(S1_VECTOR, 47, 10)
    by_unknown = await search.search_segments(S1_VECTOR, 999, 10)

    assert_matches(by_m4, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)])
    assert [(m.track_id, m.segment_id, m.audio_key) for m in by_other4] == [
        ("track_c", fake_segment_id("track_c", "c1"), "audio/track_c.mp3")
    ]
    assert by_other4[0].similarity == pytest.approx(1.0, abs=1e-6)
    assert by_unknown == []


@pytest.mark.parametrize("reverse_tracks", [False, True])
async def test_search_breaks_ties_by_segment_id(reverse_tracks: bool) -> None:
    # s3의 벡터와 세 구간의 유사도는 모두 0.0이다. 곡을 넣는 순서를 뒤집어도 구간 ID의 순서다.
    # 세 구간의 순서는 넣은 순서와 뒤집은 순서 가운데 적어도 하나와 다르다.
    tracks = normal_state_tracks()
    search = FakeVectorSearch(tracks[::-1] if reverse_tracks else tracks, model_ids=MODEL_IDS)
    by_id = sorted(SEGMENT_INFO, key=lambda name: fake_segment_id(SEGMENT_INFO[name][0], name))

    first = await search.search_segments(S3_VECTOR, 41, 10)
    again = await search.search_segments(S3_VECTOR, 41, 10)
    top = await search.search_segments(S3_VECTOR, 41, 1)

    assert_matches(first, [(name, 0.0) for name in by_id])
    assert again == first
    assert_matches(top, [(by_id[0], 0.0)])


async def test_vector_search_records_calls_in_order() -> None:
    search = FakeVectorSearch(normal_state_tracks(), model_ids=MODEL_IDS)

    await search.search_segments(S1_VECTOR, 41, 10)
    await search.search_segments((0.0, 1.0, 0.0, 0.0), 47, 1)

    assert search.calls == [
        ("search_segments", (1.0, 0.0, 0.0, 0.0), 41, 10),
        ("search_segments", (0.0, 1.0, 0.0, 0.0), 47, 1),
    ]


# --- FakeRecommendationStore ------------------------------------------------------------------

SCENE = fake_scene_id(BOOK_A, 2, "s2")
CANDIDATES = (
    DesignatedCandidate(refs=(spotify(ID1),)),
    EmbeddingCandidate(
        track_id="track_b", segment_id=fake_segment_id("track_b", "b1"), similarity=1.0
    ),
    EmbeddingCandidate(
        track_id="track_a", segment_id=fake_segment_id("track_a", "a2"), similarity=0.8
    ),
)


async def test_find_embedding_model_id_reads_the_current_models() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)

    assert await store.find_embedding_model_id(M4) == 41
    assert await store.find_embedding_model_id("muq-mulan") is None
    store.models["muq-mulan"] = 1
    del store.models[M4]
    assert await store.find_embedding_model_id("muq-mulan") == 1
    assert await store.find_embedding_model_id(M4) is None
    assert MODEL_IDS == {M4: 41, OTHER4: 47}  # 넘긴 사전은 그대로다.


async def test_save_candidates_returns_new_ids_in_the_order_of_the_candidates() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)

    ids = await store.save_candidates(
        user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=list(CANDIDATES)
    )

    assert len(ids) == 3 and len(set(ids)) == 3
    assert store.issued == [tuple(ids)]
    assert [store.records[i].candidate for i in ids] == list(CANDIDATES)
    assert {(store.records[i].user_id, store.records[i].scene_id) for i in ids} == {
        (READER_ID, SCENE)
    }


async def test_save_candidates_issues_different_ids_on_every_call() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)

    first = await store.save_candidates(
        user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=CANDIDATES
    )
    second = await store.save_candidates(
        user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=CANDIDATES
    )

    assert set(first).isdisjoint(second)
    assert store.issued == [tuple(first), tuple(second)]


async def test_save_candidates_with_no_candidates_stores_nothing() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)

    assert (
        await store.save_candidates(
            user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=[]
        )
        == []
    )
    assert store.issued == [()]
    assert store.records == {}


async def test_save_error_is_raised_after_the_call_is_recorded() -> None:
    error = RuntimeError("저장 실패")
    store = FakeRecommendationStore(model_ids=MODEL_IDS, save_error=error)

    with pytest.raises(RuntimeError) as raised:
        await store.save_candidates(
            user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=CANDIDATES
        )

    assert raised.value is error
    assert store.calls == [("save_candidates", READER_ID, SCENE, 41, CANDIDATES)]
    assert store.issued == []
    assert store.records == {}


async def test_find_scene_id_needs_both_the_id_and_the_user() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)
    ids = await store.save_candidates(
        user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=CANDIDATES
    )

    assert [await store.find_scene_id(i, READER_ID) for i in ids] == [SCENE, SCENE, SCENE]
    assert await store.find_scene_id(ids[0], OTHER_ID) is None
    assert await store.find_scene_id(uuid4(), READER_ID) is None


async def test_add_record_plants_an_existing_record() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)
    other_s1 = fake_scene_id(BOOK_A, 2, "s1")
    old = fake_scene_id(BOOK_A, 1, "old")

    from_other = store.add_record(user_id=OTHER_ID, scene_id=other_s1)
    from_old = store.add_record(user_id=READER_ID, scene_id=old)

    assert from_other != from_old
    assert await store.find_scene_id(from_other, OTHER_ID) == other_s1
    assert await store.find_scene_id(from_other, READER_ID) is None
    assert await store.find_scene_id(from_old, READER_ID) == old
    # 심은 기록은 저장으로 세지 않는다. calls에는 포트의 기능만 남는다.
    assert store.issued == []
    assert [call[0] for call in store.calls] == ["find_scene_id"] * 3


async def test_recommendation_store_records_calls_in_order() -> None:
    store = FakeRecommendationStore(model_ids=MODEL_IDS)
    record_id = uuid4()

    await store.find_embedding_model_id(M4)
    await store.save_candidates(
        user_id=READER_ID, scene_id=SCENE, embedding_model_id=41, candidates=list(CANDIDATES)
    )
    await store.find_scene_id(record_id, READER_ID)

    assert store.calls == [
        ("find_embedding_model_id", M4),
        ("save_candidates", READER_ID, SCENE, 41, CANDIDATES),
        ("find_scene_id", record_id, READER_ID),
    ]


# --- 함께 쓰는 기록 ---------------------------------------------------------------------------


async def test_fakes_given_the_same_list_record_into_it_in_order() -> None:
    shared: list[tuple[object, ...]] = []
    reader = FakeSceneReader(normal_state_books(), model_ids=MODEL_IDS, calls=shared)
    search = FakeVectorSearch(normal_state_tracks(), model_ids=MODEL_IDS, calls=shared)
    store = FakeRecommendationStore(model_ids=MODEL_IDS, calls=shared)
    scene_id = fake_scene_id(BOOK_A, 2, "s1")
    record_id = uuid4()

    await store.find_scene_id(record_id, READER_ID)
    await reader.find_scenes(BOOK_A, 1, 10, 20)
    await store.find_embedding_model_id(M4)
    await reader.get_scene_vector(scene_id, 41)
    await search.search_segments(S1_VECTOR, 41, 10)
    await store.save_candidates(
        user_id=READER_ID, scene_id=scene_id, embedding_model_id=41, candidates=()
    )

    assert shared == [
        ("find_scene_id", record_id, READER_ID),
        ("find_scenes", BOOK_A, 1, 10, 20),
        ("find_embedding_model_id", M4),
        ("get_scene_vector", scene_id, 41),
        ("search_segments", (1.0, 0.0, 0.0, 0.0), 41, 10),
        ("save_candidates", READER_ID, scene_id, 41, ()),
    ]
    assert reader.calls is shared and search.calls is shared and store.calls is shared


def test_fakes_without_a_list_each_record_into_their_own() -> None:
    reader, search, store = FakeSceneReader(), FakeVectorSearch(), FakeRecommendationStore()

    assert reader.calls == search.calls == store.calls == []
    assert reader.calls is not search.calls
    assert search.calls is not store.calls
    assert FakeSceneReader().calls is not reader.calls


# --- normal_fakes -----------------------------------------------------------------------------


def test_normal_fakes_share_one_list_and_one_set_of_models() -> None:
    fakes = normal_fakes()

    assert isinstance(fakes, NormalFakes)
    assert fakes.calls == []
    assert fakes.scenes.calls is fakes.calls
    assert fakes.search.calls is fakes.calls
    assert fakes.store.calls is fakes.calls
    assert set(fakes.model_ids) == {"m4", "other4"}
    assert len(set(fakes.model_ids.values())) == 2
    assert fakes.store.models == dict(fakes.model_ids)
    assert fakes.store.issued == []
    assert fakes.store.records == {}


def test_normal_fakes_name_the_scene_and_segment_ids() -> None:
    fakes = normal_fakes()

    assert fakes.scene_ids == {
        "old": fake_scene_id(BOOK_A, 1, "old"),
        "s1": fake_scene_id(BOOK_A, 2, "s1"),
        "s2": fake_scene_id(BOOK_A, 2, "s2"),
        "s3": fake_scene_id(BOOK_A, 2, "s3"),
        "s4": fake_scene_id(BOOK_A, 2, "s4"),
        "t1": fake_scene_id(BOOK_B, 1, "t1"),
        "t2": fake_scene_id(BOOK_B, 1, "t2"),
    }
    assert fakes.segment_ids == {
        "a1": fake_segment_id("track_a", "a1"),
        "a2": fake_segment_id("track_a", "a2"),
        "b1": fake_segment_id("track_b", "b1"),
    }


async def test_normal_fakes_hold_the_normal_state() -> None:
    fakes = normal_fakes()
    m4 = fakes.model_ids[M4]

    chapter = await fakes.scenes.find_scenes(BOOK_A, 1, 0, 99)
    vector = await fakes.scenes.get_scene_vector(fakes.scene_ids["s1"], m4)
    assert vector is not None
    found = await fakes.search.search_segments(vector, m4, 10)

    assert chapter == ChapterScenes(0, 99, (SPANS["s1"], SPANS["s2"], SPANS["s3"]))
    assert [m.segment_id for m in found] == [
        fakes.segment_ids["a1"],
        fakes.segment_ids["a2"],
        fakes.segment_ids["b1"],
    ]
    assert await fakes.store.find_embedding_model_id(M4) == m4
    assert await fakes.store.find_scene_id(uuid4(), READER_ID) is None


async def test_normal_fakes_take_changed_books_and_tracks() -> None:
    books = replace_scene(normal_state_books(), "s2", mentioned_tracks=())
    tracks = normal_state_tracks()[1:]

    fakes = normal_fakes(books=books, tracks=tracks)

    chapter = await fakes.scenes.find_scenes(BOOK_A, 1, 30, 30)
    assert chapter == ChapterScenes(0, 99, (replace(SPANS["s2"], mentioned_tracks=()),))
    assert fakes.segment_ids == {"b1": fake_segment_id("track_b", "b1")}
    found = await fakes.search.search_segments(S1_VECTOR, fakes.model_ids[M4], 10)
    assert [m.track_id for m in found] == ["track_b"]


def test_normal_fakes_reject_scene_ids_repeated_across_books() -> None:
    books = replace_scene(normal_state_books(), "t1", external_id="s1")

    with pytest.raises(ValueError):
        normal_fakes(books=books)


def test_normal_fakes_reject_segment_ids_repeated_across_tracks() -> None:
    track_a, track_b = normal_state_tracks()
    track_b = replace(track_b, segments=(replace(track_b.segments[0], external_id="a1"),))

    with pytest.raises(ValueError):
        normal_fakes(tracks=(track_a, track_b))


# --- 정상 상태를 데이터베이스에 만드는 도우미 -----------------------------------------------------

NORMAL_SCENE_NAMES = {"old", "s1", "s2", "s3", "s4", "t1", "t2"}


async def fetch(connection: AsyncConnection, sql: str, **params: object) -> list[Any]:
    return list((await connection.execute(text(sql), params)).all())


async def stored_state(connection: AsyncConnection) -> dict[str, Any]:
    """저장된 정상 상태를 도우미와 저장소를 거치지 않고 SQL로 읽는다."""
    return {
        "versions": [
            tuple(row)
            for row in await fetch(
                connection,
                "SELECT book_id, version_no, is_current FROM book_versions "
                "ORDER BY book_id, version_no",
            )
        ],
        "scenes": {
            row.external_id: (row.id, row.book_id, row.version_no)
            for row in await fetch(
                connection,
                "SELECT s.external_id, s.id, v.book_id, v.version_no FROM scenes s "
                "JOIN book_versions v ON v.id = s.book_version_id",
            )
        },
        "current_chapters": [
            tuple(row)
            for row in await fetch(
                connection,
                "SELECT v.book_id, c.chapter_no, c.first_sentence_idx, c.last_sentence_idx "
                "FROM chapters c JOIN book_versions v ON v.id = c.book_version_id "
                "WHERE v.is_current ORDER BY v.book_id, c.chapter_no",
            )
        ],
        "models": {
            row.name: (row.id, row.dim)
            for row in await fetch(connection, "SELECT name, id, dim FROM embedding_models")
        },
    }


@pytest.mark.integration
async def test_add_embedding_models_adds_only_missing_models_and_returns_their_ids(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """m4와 other4를 넣고 커밋한다. 두 번 불러도 오류 없이 같은 ID다. 받은 이름의 ID만 돌려준다.

    다른 연결에서 보이면 커밋한 것이다. 이미 있는 모델은 다시 넣지 않으므로 행의 수가 늘지 않는다.
    """
    first = await add_embedding_models(db_session_factory)
    second = await add_embedding_models(db_session_factory)
    mixed = await add_embedding_models(db_session_factory, [(OTHER4, 4), ("x8", 8)])

    async with db_engine.connect() as connection:
        models = (await stored_state(connection))["models"]

    assert list(first) == [M4, OTHER4]
    assert second == first
    assert mixed == {OTHER4: first[OTHER4], "x8": models["x8"][0]}
    assert list(mixed) == [OTHER4, "x8"]
    assert models == {
        "muq-mulan": (models["muq-mulan"][0], 512),
        "test-random": (models["test-random"][0], 512),
        M4: (first[M4], 4),
        OTHER4: (first[OTHER4], 4),
        "x8": (mixed["x8"], 8),
    }


@pytest.mark.integration
async def test_save_normal_books_stores_the_normal_state_in_the_given_order(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """book_a는 버전이 둘이고 최신이 2이며 그 내용이 버전 2의 것이다. scene_ids는 scenes.id다.

    저장하는 순서가 바뀌면 book_a의 최신 버전이 옛 버전(1장 0~199, 장면 old)의 내용이 된다.
    book_b의 장면에는 m4의 벡터가 없고 other4의 벡터만 있다. 언급된 곡은 저장소가 쓰는 모양(등록표의
    키를 모두 가진 항목)으로 저장되어 있다.
    """
    stored = await save_normal_books(db_session_factory)

    async with db_engine.connect() as connection:
        state = await stored_state(connection)
        vectors = {
            (row.external_id, row.name)
            for row in await fetch(
                connection,
                "SELECT s.external_id, m.name FROM scene_embeddings e "
                "JOIN scenes s ON s.id = e.scene_id "
                "JOIN embedding_models m ON m.id = e.embedding_model_id",
            )
        }
        [s2_tracks] = [
            json.loads(row.tracks)
            for row in await fetch(
                connection,
                "SELECT mentioned_tracks::text AS tracks FROM scenes WHERE id = :id",
                id=stored.scene_ids["s2"],
            )
        ]

    assert isinstance(stored, StoredBooks)
    assert state["versions"] == [("book-a", 1, False), ("book-a", 2, True), ("book-b", 1, True)]
    assert {name: (book, no) for name, (_, book, no) in state["scenes"].items()} == {
        "old": ("book-a", 1),
        "s1": ("book-a", 2),
        "s2": ("book-a", 2),
        "s3": ("book-a", 2),
        "s4": ("book-a", 2),
        "t1": ("book-b", 1),
        "t2": ("book-b", 1),
    }
    assert state["current_chapters"] == [
        ("book-a", 1, 0, 99),
        ("book-a", 2, 100, 149),
        ("book-b", 1, 0, 39),
    ]
    assert set(stored.scene_ids) == NORMAL_SCENE_NAMES
    assert dict(stored.scene_ids) == {name: row[0] for name, row in state["scenes"].items()}
    assert dict(stored.model_ids) == {
        M4: state["models"][M4][0],
        OTHER4: state["models"][OTHER4][0],
    }
    assert (state["models"][M4][1], state["models"][OTHER4][1]) == (4, 4)
    assert {(name, model) for name, model in vectors if name in {"t1", "t2"}} == {
        ("t1", OTHER4),
        ("t2", OTHER4),
    }
    assert {name for name, model in vectors if model == M4} == {"old", "s1", "s2", "s3", "s4"}
    assert s2_tracks == [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1},
        {"title": "Song B", "artist": None, "spotify_track_id": None},
        {"title": "Song C", "artist": "Artist C", "spotify_track_id": ID2},
    ]


@pytest.mark.integration
async def test_save_normal_books_takes_changed_books(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    books = replace_scene(normal_state_books(), "s2", mentioned_tracks=())

    stored = await save_normal_books(db_session_factory, books)

    async with db_engine.connect() as connection:
        [tracks] = [
            row.tracks
            for row in await fetch(
                connection,
                "SELECT mentioned_tracks::text AS tracks FROM scenes WHERE id = :id",
                id=stored.scene_ids["s2"],
            )
        ]
    assert set(stored.scene_ids) == NORMAL_SCENE_NAMES
    assert json.loads(tracks) == []


@pytest.mark.integration
async def test_save_normal_books_rejects_scene_ids_repeated_across_books(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    books = replace_scene(normal_state_books(), "t1", external_id="s1")

    with pytest.raises(ValueError):
        await save_normal_books(db_session_factory, books)


@pytest.mark.integration
def test_store_normal_books_stores_the_normal_state_with_its_own_engine(clean_db: str) -> None:
    """동기 테스트에서 부른다. 저장한 것이 다른 엔진에서 보여야 커밋한 것이다."""
    stored = store_normal_books(clean_db)

    async def read() -> dict[str, Any]:
        engine = create_engine(clean_db)
        try:
            async with engine.connect() as connection:
                return await stored_state(connection)
        finally:
            await engine.dispose()

    state = asyncio.run(read())
    assert state["versions"] == [("book-a", 1, False), ("book-a", 2, True), ("book-b", 1, True)]
    assert dict(stored.scene_ids) == {name: row[0] for name, row in state["scenes"].items()}
    assert set(stored.scene_ids) == NORMAL_SCENE_NAMES
    assert dict(stored.model_ids) == {
        M4: state["models"][M4][0],
        OTHER4: state["models"][OTHER4][0],
    }


# --- 정상 상태의 곡을 데이터베이스에 만드는 도우미 ------------------------------------------------

NORMAL_SEGMENT_NAMES = {"a1", "a2", "b1"}


async def stored_music(connection: AsyncConnection) -> dict[str, Any]:
    """저장된 곡과 구간을 도우미와 저장소를 거치지 않고 SQL로 읽는다."""
    return {
        "tracks": [
            tuple(row)
            for row in await fetch(
                connection, 'SELECT id, is_excluded FROM tracks ORDER BY id COLLATE "C"'
            )
        ],
        "versions": [
            tuple(row)
            for row in await fetch(
                connection,
                "SELECT track_id, version_no, is_current FROM track_versions "
                'ORDER BY track_id COLLATE "C", version_no',
            )
        ],
        "current_segments": {
            row.external_id: row.id
            for row in await fetch(
                connection,
                "SELECT s.external_id, s.id FROM track_segments s "
                "JOIN track_versions v ON v.id = s.track_version_id WHERE v.is_current",
            )
        },
        "vectors": sorted(
            tuple(row)
            for row in await fetch(
                connection,
                "SELECT s.external_id, m.name, vector_dims(e.embedding) AS dims, "
                "e.embedding::text AS embedding FROM segment_embeddings e "
                "JOIN track_segments s ON s.id = e.segment_id "
                "JOIN track_versions v ON v.id = s.track_version_id "
                "JOIN embedding_models m ON m.id = e.embedding_model_id WHERE v.is_current",
            )
        ),
        "models": {
            row.name: row.id
            for row in await fetch(connection, "SELECT name, id FROM embedding_models")
        },
    }


@pytest.mark.integration
async def test_save_normal_tracks_stores_the_normal_state(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """곡이 둘이고 모두 현재 버전이며 검색에서 빼지 않았다. segment_ids는 track_segments.id다.

    구간의 벡터는 m4의 것 하나씩이고 4차원이며 값이 testcase.md의 것이다. 모델은 m4와 other4의
    embedding_models.id다.
    """
    stored = await save_normal_tracks(db_session_factory)

    async with db_engine.connect() as connection:
        state = await stored_music(connection)

    assert isinstance(stored, StoredTracks)
    assert state["tracks"] == [("track_a", False), ("track_b", False)]
    assert state["versions"] == [("track_a", 1, True), ("track_b", 1, True)]
    assert dict(stored.segment_ids) == state["current_segments"]
    assert set(stored.segment_ids) == NORMAL_SEGMENT_NAMES
    assert len(set(stored.segment_ids.values())) == 3
    assert state["vectors"] == [
        ("a1", M4, 4, "[1,0,0,0]"),
        ("a2", M4, 4, "[0.6,0.8,0,0]"),
        ("b1", M4, 4, "[0,1,0,0]"),
    ]
    assert dict(stored.model_ids) == {M4: state["models"][M4], OTHER4: state["models"][OTHER4]}


@pytest.mark.integration
async def test_save_normal_tracks_returns_the_segment_ids_of_the_current_version(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """같은 곡을 두 번 저장하면 segment_ids는 둘째 저장이 만든 현재 버전의 구간 ID다.

    옛 버전의 구간 ID를 담거나 두 버전의 구간을 섞으면 SQL로 읽은 현재 버전의 ID와 다르다. 모델은
    다시 넣지 않으므로 ID가 같다.
    """
    first = await save_normal_tracks(db_session_factory)
    second = await save_normal_tracks(db_session_factory)

    async with db_engine.connect() as connection:
        state = await stored_music(connection)

    assert state["versions"] == [
        ("track_a", 1, False),
        ("track_a", 2, True),
        ("track_b", 1, False),
        ("track_b", 2, True),
    ]
    assert dict(second.segment_ids) == state["current_segments"]
    assert set(second.segment_ids) == NORMAL_SEGMENT_NAMES
    assert set(second.segment_ids.values()).isdisjoint(first.segment_ids.values())
    assert second.model_ids == first.model_ids


@pytest.mark.integration
async def test_save_normal_tracks_takes_changed_tracks_and_returns_only_their_segments(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """넘긴 곡만 저장하고, 그 곡들의 현재 버전의 구간만 돌려준다."""
    [_, track_b] = normal_state_tracks()

    stored = await save_normal_tracks(db_session_factory, [track_b])

    async with db_engine.connect() as connection:
        state = await stored_music(connection)
    assert state["tracks"] == [("track_b", False)]
    assert dict(stored.segment_ids) == state["current_segments"]
    assert set(stored.segment_ids) == {"b1"}


@pytest.mark.integration
@pytest.mark.parametrize("books_first", [True, False])
async def test_save_normal_tracks_and_books_can_be_called_in_either_order(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    books_first: bool,
) -> None:
    """책의 도우미와 곡의 도우미를 어느 쪽을 먼저 불러도 둘 다 저장되고 모델의 ID가 같다."""
    if books_first:
        books = await save_normal_books(db_session_factory)
        tracks = await save_normal_tracks(db_session_factory)
    else:
        tracks = await save_normal_tracks(db_session_factory)
        books = await save_normal_books(db_session_factory)

    async with db_engine.connect() as connection:
        music = await stored_music(connection)
        state = await stored_state(connection)
    assert tracks.model_ids == books.model_ids
    assert dict(tracks.segment_ids) == music["current_segments"]
    assert set(books.scene_ids) == NORMAL_SCENE_NAMES
    assert state["versions"] == [("book-a", 1, False), ("book-a", 2, True), ("book-b", 1, True)]


@pytest.mark.integration
async def test_save_normal_tracks_rejects_segment_ids_repeated_across_tracks(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    track_a, track_b = normal_state_tracks()
    track_b = replace(track_b, segments=(replace(track_b.segments[0], external_id="a1"),))

    with pytest.raises(ValueError):
        await save_normal_tracks(db_session_factory, [track_a, track_b])


@pytest.mark.integration
def test_store_normal_tracks_stores_the_normal_state_with_its_own_engine(clean_db: str) -> None:
    """동기 테스트에서 부른다. 저장한 것이 다른 엔진에서 보여야 커밋한 것이다."""
    stored = store_normal_tracks(clean_db)

    async def read() -> dict[str, Any]:
        engine = create_engine(clean_db)
        try:
            async with engine.connect() as connection:
                return await stored_music(connection)
        finally:
            await engine.dispose()

    state = asyncio.run(read())
    assert state["tracks"] == [("track_a", False), ("track_b", False)]
    assert dict(stored.segment_ids) == state["current_segments"]
    assert set(stored.segment_ids) == NORMAL_SEGMENT_NAMES
    assert dict(stored.model_ids) == {M4: state["models"][M4], OTHER4: state["models"][OTHER4]}


@pytest.mark.integration
async def test_add_normal_users_adds_reader_and_other_with_fixed_ids(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """reader와 other를 정해 둔 ID와 이메일로 넣고 커밋한다. 두 번 불러도 오류 없이 같은 값이다.

    다른 연결에서 보이면 커밋한 것이다. 허용 목록과 로그인 상태는 넣지 않는다.
    """
    first = await add_normal_users(db_session_factory)
    second = await add_normal_users(db_session_factory)

    async with db_engine.connect() as connection:
        users = (
            await connection.execute(text("SELECT id, email, google_sub FROM users ORDER BY email"))
        ).all()
        allowed = await connection.scalar(text("SELECT count(*) FROM allowed_emails"))
        logins = await connection.scalar(text("SELECT count(*) FROM login_sessions"))

    assert first == {"reader": READER_ID, "other": OTHER_ID}
    assert list(first) == ["reader", "other"]
    assert second == first
    assert [(row.id, row.email) for row in users] == [
        (OTHER_ID, "other@example.com"),
        (READER_ID, "reader@example.com"),
    ]
    assert users[0].google_sub != users[1].google_sub
    assert (allowed, logins) == (0, 0)


def _rows(url: str, statement: str) -> list[Any]:
    """앱과 다른 엔진으로 문장 하나를 실행해 행을 읽는다. 동기 테스트가 쓴다."""

    async def run() -> list[Any]:
        engine = create_engine(url)
        try:
            async with engine.connect() as connection:
                return list((await connection.execute(text(statement))).all())
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.mark.integration
def test_store_normal_logins_lets_reader_and_other_through_the_gate(clean_db: str) -> None:
    """두 사람의 쿠키 값이 서로 다르고, 그 쿠키로 부른 독자용 경로가 200이다.

    사용자는 add_normal_users가 넣은 두 행뿐이고 ID가 READER_ID와 OTHER_ID다. 허용 목록에는 두
    이메일이 user로 있고, 로그인 상태는 사람마다 하나이며 쿠키 값이 아니라 그 해시를 담는다.
    """
    tokens = store_normal_logins(clean_db)

    assert set(tokens) == {"reader", "other"}
    assert tokens["reader"] != tokens["other"]
    users = _rows(clean_db, "SELECT id, email FROM users ORDER BY email")
    assert [(row.id, row.email) for row in users] == [
        (OTHER_ID, "other@example.com"),
        (READER_ID, "reader@example.com"),
    ]
    allowed = _rows(clean_db, "SELECT email, role FROM allowed_emails ORDER BY email")
    assert [(row.email, row.role) for row in allowed] == [
        ("other@example.com", "user"),
        ("reader@example.com", "user"),
    ]
    logins = _rows(clean_db, "SELECT token_hash, user_id FROM login_sessions")
    assert sorted((row.user_id for row in logins), key=str) == sorted(
        [READER_ID, OTHER_ID], key=str
    )
    assert not {row.token_hash for row in logins} & set(tokens.values())

    with TestClient(create_app()) as client:
        for name, token in tokens.items():
            client.cookies.clear()
            response = client.get("/api/books", headers={"Cookie": f"diegesis_session={token}"})
            assert response.status_code == 200, (name, response.text)
        # 전제: 쿠키가 없으면 같은 경로가 401이다. 관문이 정말 쿠키를 보았다.
        client.cookies.clear()
        assert client.get("/api/books").status_code == 401
