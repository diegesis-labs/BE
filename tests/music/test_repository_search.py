"""장면의 벡터와 가까운 구간을 찾는 저장소(app/music/repository.py의 VectorSearch)의 통합 테스트.

TC-6.3.7부터 TC-6.3.13까지를 docs/backlog/epic-6/testcase.md의 합격 기준대로 확인한다. 포트의 약속은
app/core/ports.py의 VectorSearch에, 결정은 ADR-002, ADR-019, ADR-060, ADR-070, ADR-071, D-62에 있다.

- 상태는 tests/support/recommendation.py의 save_normal_tracks로 만든다. 곡은 저장 기능으로 넣으므로
  저장된 값의 모양이 저장소가 쓰는 것과 같다. 구간의 ID는 그 도우미가 SQL로 읽어 준
  track_segments.id다.
- 기대하는 곡의 정보와 구간의 위치는 testcase.md의 값을 글자 그대로 적는다. 도우미의 값으로만 기대를
  만들면 도우미와 저장소가 함께 틀려도 초록이다.
- 유사도는 오차 1e-6 안에서 견준다. 벡터가 32비트 실수로 저장되므로 0.6은 0.6000000238…로 나온다.
  "정상 상태"의 벡터는 모두 길이가 1이어서 코사인 거리, 유클리드 거리, 내적의 순서가 같다. 그래서
  순서만이 아니라 유사도의 값(0.6, 0.8)까지 견준다.
- 한 세션으로 이어서 부르는 테스트가 있다. 앞의 호출이 실패한 문장을 보내 트랜잭션을 망가뜨리면
  같은 세션의 뒤 호출이 실패하므로 드러난다.
"""

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import SegmentMatch, SegmentToStore, TrackToStore
from app.music.repository import MusicRepository
from tests.support.bundles import unit_vector
from tests.support.music import save_tracks_and_commit, sized_tracks
from tests.support.recommendation import (
    M4,
    OTHER4,
    StoredTracks,
    add_embedding_models,
    normal_state_tracks,
    save_normal_tracks,
)
from tests.support.statements import locks_rows, recorded_commits, recorded_statements

pytestmark = pytest.mark.integration

# 32비트 정수(PostgreSQL의 integer)와 64비트 정수(bigint)의 범위를 넘는 수.
OVER_INT32 = 2**31
UNDER_INT32 = -(2**31) - 1
OVER_INT64 = 2**63

# testcase.md 머리의 "정상 상태"에 적힌 장면의 m4 벡터.
S1_VECTOR = [1.0, 0.0, 0.0, 0.0]
S2_VECTOR = [0.0, 1.0, 0.0, 0.0]
S3_VECTOR = [0.0, 0.0, 1.0, 0.0]


@dataclass(frozen=True)
class TrackInfo:
    """검색 결과에 담기는 곡의 정보. audio_key는 음원의 키(tracks.storage_key)다."""

    track_id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    audio_key: str


# testcase.md 머리의 "정상 상태"에 적힌 곡의 정보.
TRACK_INFO = {
    "track_a": TrackInfo(
        track_id="track_a",
        title="Quiet Streets",
        artist="Example Artist",
        duration_ms=180000,
        license="CC-BY-4.0",
        attribution="Quiet Streets by Example Artist, CC BY 4.0",
        audio_key="audio/track_a.mp3",
    ),
    "track_b": TrackInfo(
        track_id="track_b",
        title="Moonlight Sonata",
        artist="Example Pianist",
        duration_ms=240000,
        license="CC-PDM-1.0",
        attribution="Moonlight Sonata, performed by Example Pianist",
        audio_key="audio/track_b.mp3",
    ),
}

# 구간마다 (곡 ID, 시작 위치, 끝 위치). testcase.md 머리의 "정상 상태"와 TC-6.3.9의 a3이다.
A3_RANGE = (5000, 20000)
SEGMENTS: dict[str, tuple[str, int, int]] = {
    "a1": ("track_a", 0, 40000),
    "a2": ("track_a", 40000, 95000),
    "b1": ("track_b", 10000, 70000),
    "a3": ("track_a", *A3_RANGE),
}


def match(name: str, segment_id: UUID, similarity: float) -> SegmentMatch:
    """이름이 name인 구간을 찾았을 때 돌려받을 값. 곡의 정보는 testcase.md의 값이다."""
    track_id, start_ms, end_ms = SEGMENTS[name]
    return SegmentMatch(
        **asdict(TRACK_INFO[track_id]),
        segment_id=segment_id,
        start_ms=start_ms,
        end_ms=end_ms,
        similarity=similarity,
    )


def assert_matches(
    found: list[SegmentMatch],
    segment_ids: dict[str, UUID],
    expected: Sequence[tuple[str, float]],
) -> None:
    """found가 expected의 (구간 이름, 유사도)를 그 순서로 담는지. 유사도는 오차 1e-6 안에서 본다.

    유사도를 뺀 모든 필드는 글자 그대로 견준다. 유사도는 파이썬의 float이어야 한다.
    """
    assert type(found) is list
    assert all(type(item) is SegmentMatch for item in found)
    assert [replace(item, similarity=0.0) for item in found] == [
        match(name, segment_ids[name], 0.0) for name, _ in expected
    ]
    assert all(type(item.similarity) is float for item in found)
    assert [item.similarity for item in found] == pytest.approx(
        [similarity for _, similarity in expected], abs=1e-6
    )


def names_of(found: list[SegmentMatch], segment_ids: dict[str, UUID]) -> list[str]:
    """돌려받은 구간들의 이름(external_id). 이름을 모르는 ID는 그 UUID의 글자로 둔다."""
    names = {segment_id: name for name, segment_id in segment_ids.items()}
    return [names.get(item.segment_id, str(item.segment_id)) for item in found]


def track(track_id: str, segments: Sequence[SegmentToStore]) -> TrackToStore:
    """정해진 구간을 가진 곡. 곡의 정보는 곡 ID에서 만든다."""
    return TrackToStore(
        id=track_id,
        title=f"{track_id}의 제목",
        artist="견본 아티스트",
        duration_ms=600000,
        license="CC0-1.0",
        attribution=f"{track_id}의 제목, 견본 아티스트",
        storage_key=f"audio/{track_id}.mp3",
        segments=tuple(segments),
    )


def segment(
    external_id: str, start_ms: int, end_ms: int, embeddings: dict[str, list[float]]
) -> SegmentToStore:
    """평가 라벨이 없고, 받은 벡터들을 가진 구간."""
    return SegmentToStore(
        external_id=external_id,
        start_ms=start_ms,
        end_ms=end_ms,
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        embeddings=embeddings,
    )


async def set_excluded(engine: AsyncEngine, track_id: str, excluded: bool) -> None:
    """곡 하나의 is_excluded를 SQL로 바꾸고 커밋한다(D-62)."""
    async with engine.begin() as connection:
        result = await connection.execute(
            text("UPDATE tracks SET is_excluded = :excluded WHERE id = :id"),
            {"excluded": excluded, "id": track_id},
        )
    assert result.rowcount == 1


async def model_id(engine: AsyncEngine, name: str) -> int:
    async with engine.connect() as connection:
        return (
            await connection.execute(
                text("SELECT id FROM embedding_models WHERE name = :name"), {"name": name}
            )
        ).scalar_one()


async def search(
    session_factory: async_sessionmaker[AsyncSession],
    vector: Sequence[float],
    embedding_model_id: int,
    k: int,
) -> list[SegmentMatch]:
    """새 세션에서 한 번 찾는다."""
    async with session_factory() as session:
        return await MusicRepository(session).search_segments(vector, embedding_model_id, k)


# --- TC-6.3.7 가까운 순서, 유사도, 곡의 정보 -----------------------------------------------------


async def test_search_returns_the_nearest_segments_with_their_track_and_similarity(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.7: s1의 벡터로는 a1, a2, b1이고 s2의 벡터로는 b1, a2, a1이다.

    유사도는 1 − 코사인 거리다. 거리를 그대로 담으면 a2가 0.4이고, 유클리드 거리나 내적으로 견주면
    a2가 0.6, 0.8이 아니다. 곡의 정보는 그 구간이 든 곡의 것이고 segment_id는 track_segments.id다.
    벡터를 튜플로 넘겨도 같은 결과다. 모든 호출을 한 세션으로 이어서 부른다.
    """
    stored = await save_normal_tracks(db_session_factory)
    m4 = stored.model_ids[M4]
    segment_ids = dict(stored.segment_ids)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        s1 = await repository.search_segments(S1_VECTOR, m4, 10)
        s2 = await repository.search_segments(S2_VECTOR, m4, 10)
        s1_from_tuple = await repository.search_segments(tuple(S1_VECTOR), m4, 10)

    assert_matches(s1, segment_ids, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)])
    assert_matches(s2, segment_ids, [("b1", 1.0), ("a2", 0.8), ("a1", 0.0)])
    assert s1_from_tuple == s1


# --- TC-6.3.8 k개까지 ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "expected"),
    [
        (1, [("a1", 1.0)]),
        (2, [("a1", 1.0), ("a2", 0.6)]),
        (3, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)]),
        (10, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)]),
    ],
)
async def test_search_returns_at_most_k_segments(
    db_session_factory: async_sessionmaker[AsyncSession],
    k: int,
    expected: list[tuple[str, float]],
) -> None:
    """TC-6.3.8: k개까지 돌려주고, 구간이 k개보다 적으면 오류 없이 있는 만큼 돌려준다."""
    stored = await save_normal_tracks(db_session_factory)

    found = await search(db_session_factory, S1_VECTOR, stored.model_ids[M4], k)

    assert_matches(found, dict(stored.segment_ids), expected)


async def test_search_without_music_is_empty(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.8: 음악이 하나도 없는 데이터베이스에서는 오류 없이 빈 목록이다."""
    model_ids = await add_embedding_models(db_session_factory)

    found = await search(db_session_factory, S1_VECTOR, model_ids[M4], 10)

    assert found == []
    assert type(found) is list


# --- TC-6.3.9 현재 버전만 -----------------------------------------------------------------------


async def test_search_reads_only_the_current_version_of_each_track(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.9: track_a를 구간 a3 하나로 다시 저장하면 a3과 b1뿐이고 옛 버전의 a1, a2가 없다.

    a1과 a3은 벡터가 같으므로, 현재 버전을 보지 않는 구현은 a1을 a3과 같은 유사도로 낸다.
    """
    first = await save_normal_tracks(db_session_factory)
    [track_a, _] = normal_state_tracks()
    reloaded = replace(
        track_a,
        segments=(segment("a3", *A3_RANGE, {M4: [1.0, 0.0, 0.0, 0.0]}),),
    )
    second = await save_normal_tracks(db_session_factory, [reloaded])
    segment_ids = {**first.segment_ids, **second.segment_ids}

    found = await search(db_session_factory, S1_VECTOR, first.model_ids[M4], 10)

    assert_matches(found, segment_ids, [("a3", 1.0), ("b1", 0.0)])
    assert {item.segment_id for item in found}.isdisjoint(
        {first.segment_ids["a1"], first.segment_ids["a2"]}
    )


# --- TC-6.3.10 검색에서 뺀 곡 ---------------------------------------------------------------------


async def test_search_leaves_out_excluded_tracks_until_they_are_put_back(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.3.10: track_a를 뺀 동안에는 b1만 나오고, 되돌리면 세 구간이 나온다.

    세 번의 검색을 한 저장소 객체로 부른다. 읽은 결과를 담아 두면 바꾼 뒤의 결과가 같아 드러난다.
    """
    stored = await save_normal_tracks(db_session_factory)
    m4 = stored.model_ids[M4]
    segment_ids = dict(stored.segment_ids)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        before = await repository.search_segments(S1_VECTOR, m4, 10)
        await set_excluded(db_engine, "track_a", True)
        excluded = await repository.search_segments(S1_VECTOR, m4, 10)
        await set_excluded(db_engine, "track_a", False)
        restored = await repository.search_segments(S1_VECTOR, m4, 10)

    assert_matches(before, segment_ids, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)])
    assert_matches(excluded, segment_ids, [("b1", 0.0)])
    assert_matches(restored, segment_ids, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)])


# --- TC-6.3.11 그 모델의 벡터만 ------------------------------------------------------------------

# track_d의 구간 d1이 가진, 마이그레이션이 넣은 512차원 모델(muq-mulan)의 벡터.
D1_VECTOR = unit_vector(512, seed=6311)


async def test_search_compares_only_vectors_of_that_model(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.3.11: m4의 결과에 track_c의 구간이 없고, other4의 결과는 track_c의 구간뿐이다.

    track_c의 c1은 other4의 벡터 [1,0,0,0]만 가진다. 모델을 가리지 않는 구현은 m4의 결과 맨 앞에
    c1을 낸다. track_d의 d1은 마이그레이션이 넣은 512차원 모델(muq-mulan)의 벡터만 가진다. 모델로
    거르기 전에 거리를 계산하면 PostgreSQL이 차원이 다르다는 오류를 낸다. 모든 호출을 한 세션으로
    이어서 부른다.
    """
    stored = await save_normal_tracks(db_session_factory)
    other = await save_normal_tracks(
        db_session_factory,
        [
            track("track_c", [segment("c1", 0, 30000, {OTHER4: [1.0, 0.0, 0.0, 0.0]})]),
            track("track_d", [segment("d1", 0, 30000, {"muq-mulan": D1_VECTOR})]),
        ],
    )
    m4, other4 = stored.model_ids[M4], stored.model_ids[OTHER4]
    muq_mulan = await model_id(db_engine, "muq-mulan")
    segment_ids = dict(stored.segment_ids)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        with_m4 = await repository.search_segments(S1_VECTOR, m4, 10)
        with_other4 = await repository.search_segments(S1_VECTOR, other4, 10)
        with_muq_mulan = await repository.search_segments(D1_VECTOR, muq_mulan, 10)

    assert_matches(with_m4, segment_ids, [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)])
    assert [(item.track_id, item.segment_id) for item in with_other4] == [
        ("track_c", other.segment_ids["c1"])
    ]
    assert with_other4[0].similarity == pytest.approx(1.0, abs=1e-6)
    assert [(item.track_id, item.segment_id) for item in with_muq_mulan] == [
        ("track_d", other.segment_ids["d1"])
    ]


# --- TC-6.3.12 거리가 같을 때의 순서, 한 곡의 여러 구간 ------------------------------------------


async def test_search_breaks_ties_by_segment_id_and_keeps_segments_of_one_track(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.12: s3의 벡터와는 세 구간의 유사도가 모두 0.0이고, 순서는 구간 ID의 순서다.

    여러 번 불러도 같고, k 1의 결과는 그 순서의 첫 구간이다. 한 곡의 두 구간 a1과 a2가 함께
    나온다. 모든 호출을 한 세션으로 이어서 부른다.
    """
    stored = await save_normal_tracks(db_session_factory)
    m4 = stored.model_ids[M4]
    segment_ids = dict(stored.segment_ids)
    by_id = sorted(segment_ids, key=lambda name: segment_ids[name])

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        all_three = [await repository.search_segments(S3_VECTOR, m4, 10) for _ in range(3)]
        first_only = [await repository.search_segments(S3_VECTOR, m4, 1) for _ in range(3)]

    for found in all_three:
        assert_matches(found, segment_ids, [(name, 0.0) for name in by_id])
    for found in first_only:
        assert_matches(found, segment_ids, [(by_id[0], 0.0)])
    assert {"a1", "a2"} <= set(names_of(all_three[0], segment_ids))


# s3의 벡터 [0,0,1,0]와 직교하는 m4의 벡터. 셋째 값이 0이므로 유사도가 정확히 0이다.
ORTHOGONAL_TO_S3 = (
    [1.0, 0.0, 0.0, 0.0],
    [0.0, 1.0, 0.0, 0.0],
    [0.0, 0.0, 0.0, 1.0],
    [0.6, 0.8, 0.0, 0.0],
    [0.0, 0.6, 0.0, 0.8],
)


async def test_search_breaks_ties_by_segment_id_among_many_segments(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-6.3.12: s3의 벡터와 유사도가 0.0인 m4의 구간을 스무 개 더 넣어도 순서는 구간 ID의 순서다.

    구간 셋만으로는 순서를 정하지 않은 구현이 우연히 맞을 수 있다. 스물셋의 구간 ID는 데이터베이스가
    무작위로 붙이므로, 넣은 순서나 다른 순서로 내면 드러난다. k 10은 그 순서의 앞 열 개다.
    """
    stored = await save_normal_tracks(db_session_factory)
    extra = await save_normal_tracks(
        db_session_factory,
        [
            track(
                "track_z",
                [
                    segment(
                        f"z{no}",
                        no * 1000,
                        (no + 1) * 1000,
                        {M4: ORTHOGONAL_TO_S3[no % len(ORTHOGONAL_TO_S3)]},
                    )
                    for no in range(20)
                ],
            )
        ],
    )
    m4 = stored.model_ids[M4]
    segment_ids = {**stored.segment_ids, **extra.segment_ids}
    by_id = sorted(segment_ids.values())

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        everything = [await repository.search_segments(S3_VECTOR, m4, 100) for _ in range(3)]
        first_ten = await repository.search_segments(S3_VECTOR, m4, 10)

    assert len(segment_ids) == 23
    for found in everything:
        assert [item.segment_id for item in found] == by_id
        assert [item.similarity for item in found] == pytest.approx([0.0] * 23, abs=1e-6)
    assert [item.segment_id for item in first_ten] == by_id[:10]


# --- TC-6.3.13 SQL 한 문장 ----------------------------------------------------------------------

# 문장이 함께 읽어야 하는 곡의 정보. 구간을 찾은 뒤 곡을 따로 읽으면 검색의 문장에 없다.
TRACK_COLUMNS = (
    "tracks.id",
    "tracks.title",
    "tracks.artist",
    "tracks.duration_ms",
    "tracks.license",
    "tracks.attribution",
    "tracks.storage_key",
)


async def stored_tracks_of_size(
    session_factory: async_sessionmaker[AsyncSession], segment_count: int
) -> StoredTracks | None:
    """구간이 segment_count개인 음악을 저장한다. 3개는 "정상 상태"이고 그 밖은 sized_tracks다."""
    if segment_count == 3:
        return await save_normal_tracks(session_factory)
    await add_embedding_models(session_factory)
    await save_tracks_and_commit(
        session_factory,
        sized_tracks(track_count=20, segment_count=segment_count, model=(M4, 4)),
    )
    return None


@pytest.mark.parametrize("k", [1, 10])
@pytest.mark.parametrize("segment_count", [3, 2000])
async def test_search_sends_one_select_that_reads_the_tracks_too(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    segment_count: int,
    k: int,
) -> None:
    """TC-6.3.13: 구간이 3개일 때와 2,000개일 때, k가 1일 때와 10일 때 모두 SQL 한 문장이다.

    그 문장은 행을 잠그지 않는 SELECT이고 곡의 정보를 함께 읽는다. 데이터베이스가 코사인 거리(<=>)로
    견주고 LIMIT으로 자른다. 벡터를 모두 읽어 와 파이썬에서 정렬하면 이 둘이 없다. 커밋하지 않는다.
    """
    await stored_tracks_of_size(db_session_factory, segment_count)
    m4 = await model_id(db_engine, M4)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        async with recorded_commits(db_engine) as commits:
            async with recorded_statements(db_engine) as statements:
                found = await repository.search_segments(S1_VECTOR, m4, k)

    assert len(found) == min(k, segment_count)
    similarities = [item.similarity for item in found]
    assert similarities == sorted(similarities, reverse=True)
    assert len(statements) == 1, statements
    [statement] = statements
    assert statement.lstrip().upper().startswith("SELECT"), statement
    assert not locks_rows(statement), statement
    assert "<=>" in statement, statement
    assert re.search(r"\bLIMIT\b", statement), statement
    for column in TRACK_COLUMNS:
        assert column in statement, (column, statement)
    assert commits == []


# --- 담을 수 없는 값 ----------------------------------------------------------------------------


async def test_search_screens_values_the_database_cannot_hold(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """k가 0 이하이거나 모델 ID가 32비트를 벗어나면 문장을 보내지 않고 빈 목록이다.

    k가 32비트나 64비트를 넘으면 오류 없이 세 구간이다. 모든 호출을 한 세션으로 이어서 부른다.
    데이터베이스의 오류를 잡아 빈 목록으로 바꾸는 구현은 문장을 보내거나, 그 뒤의 호출이 실패한다.
    """
    stored = await save_normal_tracks(db_session_factory)
    m4 = stored.model_ids[M4]
    segment_ids = dict(stored.segment_ids)
    three = [("a1", 1.0), ("a2", 0.6), ("b1", 0.0)]

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        async with recorded_statements(db_engine) as screened_statements:
            screened = [
                await repository.search_segments(S1_VECTOR, model, k)
                for model, k in [
                    (m4, 0),
                    (m4, -1),
                    (OVER_INT32, 10),
                    (UNDER_INT32, 10),
                    (OVER_INT64, 10),
                ]
            ]
        over_int32_k = await repository.search_segments(S1_VECTOR, m4, OVER_INT32)
        over_int64_k = await repository.search_segments(S1_VECTOR, m4, OVER_INT64)
        afterwards = await repository.search_segments(S1_VECTOR, m4, 1)

    assert screened == [[], [], [], [], []]
    assert screened_statements == []
    assert_matches(over_int32_k, segment_ids, three)
    assert_matches(over_int64_k, segment_ids, three)
    assert_matches(afterwards, segment_ids, [("a1", 1.0)])
