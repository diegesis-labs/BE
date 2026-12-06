"""적재된 곡을 관리자용으로 읽는 저장소(app/music/repository.py의 TrackInspector)의 통합 테스트.

TC-5.5.1부터 TC-5.5.13까지를 docs/backlog/epic-5/testcase.md의 합격 기준대로 확인한다. 스키마는
docs/ARCHITECTURE.md 6절의 음악 영역에, 돌려줄 값의 뜻과 순서는 docs/API.md 4.12절에 있다.

- 곡은 MusicRepository.save_track_versions로 넣는다(tests/support/music.py의
  save_tracks_and_commit). 기대하는 값은 그 도우미의 곡에서 꺼내고, 시각의 기대값은 저장소를 거치지
  않고 SQL로 tracks와 track_versions에서 직접 읽는다.
- 옛 묶음과 정상 묶음을 함께 넣는 테스트에는 다른 곡(track_b, track_c)도 있다. 버전이나 곡으로
  거르지 않는 질의가 옛 버전이나 다른 곡의 구간을 섞으면 수와 목록으로 드러난다.
- 한 세션으로 이어서 부르는 테스트가 있다. 앞의 호출이 실패한 문장을 보내 트랜잭션을 망가뜨리면
  같은 세션의 뒤 호출이 실패하므로 드러난다.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import (
    InspectedSegmentModel,
    InspectedTrackEntry,
    InspectedTrackPage,
    InspectedTrackVersion,
    SegmentToStore,
    TrackSort,
    TrackToStore,
)
from app.music.models import SegmentEmbeddingModel
from app.music.repository import MusicRepository
from tests.books.test_repository_inspector import reads_vectors
from tests.books.test_repository_real import WRITTEN_LABELS, as_float32
from tests.support.books import INEXACT_LABELS
from tests.support.bundles import unit_vector
from tests.support.music import (
    inspected_track_versions,
    inspected_tracks,
    normal_tracks,
    old_tracks,
    save_tracks_and_commit,
    sized_tracks,
)
from tests.support.statements import locks_rows, recorded_commits, recorded_statements

pytestmark = pytest.mark.integration

# PostgreSQL의 integer(32비트)와 bigint(64비트)가 담는 범위의 양 끝.
INT32_MIN = -(2**31)
INT32_MAX = 2**31 - 1
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1

MUQ = ("muq-mulan", 512)


# --- 곡을 넣고 읽기 ------------------------------------------------------------------


def plain_track(track_id: str, title: str, artist: str) -> TrackToStore:
    """제목과 아티스트를 정한, 구간이 없는 곡. 음원 키는 audio/<곡 ID>.mp3다."""
    return TrackToStore(
        id=track_id,
        title=title,
        artist=artist,
        duration_ms=60000,
        license="CC0 1.0",
        attribution=f"{title} by {artist}",
        storage_key=f"audio/{track_id}.mp3",
        segments=(),
    )


def track_with_segments(track_id: str, segments: Sequence[SegmentToStore]) -> TrackToStore:
    """구간을 정한 곡. 곡의 길이는 구간을 모두 담는다."""
    return replace(
        plain_track(track_id, f"{track_id}의 제목", "견본 아티스트"),
        duration_ms=max(segment.end_ms for segment in segments),
        segments=tuple(segments),
    )


def segment(
    external_id: str,
    start_ms: int,
    end_ms: int,
    *,
    models: Sequence[str] = ("muq-mulan",),
    valence: float | None = None,
    arousal: float | None = None,
) -> SegmentToStore:
    """models의 벡터를 그 순서로 가진 구간. 벡터는 512차원이며 값은 구간과 모델마다 다르다."""
    seed = sum(ord(char) for char in external_id) * 1000 + start_ms
    return SegmentToStore(
        external_id=external_id,
        start_ms=start_ms,
        end_ms=end_ms,
        valence=valence,
        arousal=arousal,
        tags=None,
        gems=None,
        embeddings={name: unit_vector(512, seed=seed + n) for n, name in enumerate(models)},
    )


async def store_old_and_normal(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """옛 묶음과 정상 묶음의 곡을 이 순서로 따로 커밋해 저장한다.

    track_a는 옛 묶음이 버전 1, 정상 묶음이 버전 2이고, track_b와 track_c는 버전 1이다.
    """
    [old_a] = await save_tracks_and_commit(session_factory, old_tracks())
    assert (old_a.id, old_a.version_no) == ("track_a", 1)
    saved = await save_tracks_and_commit(session_factory, normal_tracks())
    assert [(track.id, track.version_no) for track in saved] == [
        ("track_a", 2),
        ("track_b", 1),
        ("track_c", 1),
    ]


async def track_times(engine: AsyncEngine, track_id: str) -> tuple[datetime, datetime]:
    """tracks에 저장된 (created_at, updated_at)."""
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                text("SELECT created_at, updated_at FROM tracks WHERE id = :id"), {"id": track_id}
            )
        ).one()
    return row.created_at, row.updated_at


async def version_times(engine: AsyncEngine, track_id: str) -> dict[int, datetime]:
    """track_versions에 저장된 version_no마다의 created_at."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT version_no, created_at FROM track_versions WHERE track_id = :id"),
            {"id": track_id},
        )
        return {row.version_no: row.created_at for row in rows}


async def read_page(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    limit: int = 50,
    offset: int = 0,
    sort: TrackSort = "id",
    query: str | None = None,
) -> InspectedTrackPage:
    async with session_factory() as session:
        return await MusicRepository(session).inspect_tracks(
            limit=limit, offset=offset, sort=sort, query=query
        )


async def read_version(
    session_factory: async_sessionmaker[AsyncSession], track_id: str, version_no: int
) -> InspectedTrackVersion:
    async with session_factory() as session:
        version = await MusicRepository(session).inspect_track_version(track_id, version_no)
    assert version is not None, (track_id, version_no)
    return version


def ids_of(page: InspectedTrackPage) -> list[str]:
    return [entry.id for entry in page.tracks]


def entry_of(
    track: TrackToStore,
    *,
    current_version_no: int,
    version_count: int,
    segment_count: int,
    created_at: datetime,
    updated_at: datetime,
) -> InspectedTrackEntry:
    """저장한 곡이 목록에 나올 때의 항목. is_excluded는 거짓이다."""
    return InspectedTrackEntry(
        id=track.id,
        title=track.title,
        artist=track.artist,
        duration_ms=track.duration_ms,
        license=track.license,
        is_excluded=False,
        current_version_no=current_version_no,
        version_count=version_count,
        segment_count=segment_count,
        created_at=created_at,
        updated_at=updated_at,
    )


async def reverse_model_ids(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """muq-mulan의 id를 test-random의 id보다 크게 바꾼다. 벡터를 넣기 전에 부른다.

    마이그레이션은 muq-mulan을 먼저 넣으므로 그대로 두면 모델의 id 순서와 이름의 순서가 같다. 그러면
    모델을 id 순서로 내는 틀린 구현도 초록이 된다.
    """
    async with session_factory() as session:
        await session.execute(text("UPDATE embedding_models SET id = 100 WHERE name = 'muq-mulan'"))
        await session.commit()
        names_by_id = (
            await session.scalars(text("SELECT name FROM embedding_models ORDER BY id"))
        ).all()
    assert list(names_by_id) == ["test-random", "muq-mulan"]


def holds_a_vector(value: object) -> bool:
    """돌려받은 값의 어딘가에 실수 512개의 목록이 있는지. 레코드와 튜플을 끝까지 훑는다."""
    if is_dataclass(value) and not isinstance(value, type):
        return any(holds_a_vector(getattr(value, field.name)) for field in fields(value))
    if isinstance(value, (list, tuple)):
        items: Sequence[object] = value
        if len(items) == 512 and all(isinstance(item, float) for item in items):
            return True
        return any(holds_a_vector(item) for item in items)
    return False


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


# --- TC-5.5.1 ------------------------------------------------------------------------


@pytest.mark.parametrize("sort", ["id", "recent"])
async def test_inspect_tracks_of_an_empty_database_is_an_empty_page(
    db_session_factory: async_sessionmaker[AsyncSession], sort: TrackSort
) -> None:
    """TC-5.5.1: 곡이 없으면 곡은 빈 목록이고 전체의 수는 0이다."""
    assert await read_page(db_session_factory, sort=sort) == InspectedTrackPage(
        total_count=0, tracks=()
    )
    assert await read_page(db_session_factory, sort=sort, query="quiet") == InspectedTrackPage(
        total_count=0, tracks=()
    )


# --- TC-5.5.2 ------------------------------------------------------------------------


async def test_inspect_tracks_counts_versions_and_the_segments_of_the_current_version(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.2: 옛 묶음과 정상 묶음의 곡을 따로 커밋해 저장한 뒤 곡 ID의 순서로 읽는다.

    track_a는 옛 버전에 구간이 셋, 최신 버전에 둘이다. 옛 버전의 구간까지 세면 5가 되고, 버전마다
    곡을 내면 track_a가 두 번 나온다. track_c는 구간이 없다.
    """
    await store_old_and_normal(db_session_factory)
    times = {track.id: await track_times(db_engine, track.id) for track in normal_tracks()}
    # 전제: 다시 적재한 track_a는 updated_at이 created_at보다 늦다.
    a_created, a_updated = times["track_a"]
    assert a_created < a_updated

    page = await read_page(db_session_factory, sort="id")

    new_a, new_b, new_c = normal_tracks()
    assert page == InspectedTrackPage(
        total_count=3,
        tracks=(
            entry_of(
                new_a,
                current_version_no=2,
                version_count=2,
                segment_count=2,
                created_at=a_created,
                updated_at=a_updated,
            ),
            entry_of(
                new_b,
                current_version_no=1,
                version_count=1,
                segment_count=1,
                created_at=times["track_b"][0],
                updated_at=times["track_b"][1],
            ),
            entry_of(
                new_c,
                current_version_no=1,
                version_count=1,
                segment_count=0,
                created_at=times["track_c"][0],
                updated_at=times["track_c"][1],
            ),
        ),
    )
    assert (page.tracks[0].title, page.tracks[0].duration_ms) == ("Quiet Streets", 180000)
    assert all(entry.is_excluded is False for entry in page.tracks)


# --- TC-5.5.3 ------------------------------------------------------------------------


async def test_recent_order_is_the_last_loaded_time_descending(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.3: track_b, track_c, track_a의 순서로 따로 커밋해 저장하고 track_b를 다시 저장한다.

    처음 적재한 순서(b, c, a)와 마지막으로 적재한 순서(c, a, b)가 다르므로, created_at으로 정렬하면
    드러난다.
    """
    tracks = {track.id: track for track in normal_tracks()}
    for track_id in ("track_b", "track_c", "track_a", "track_b"):
        await save_tracks_and_commit(db_session_factory, [tracks[track_id]])
    b_created, b_updated = await track_times(db_engine, "track_b")
    c_created, c_updated = await track_times(db_engine, "track_c")
    a_created, a_updated = await track_times(db_engine, "track_a")
    # 전제: 처음 적재한 순서와 마지막으로 적재한 순서가 위와 같고, 시각이 서로 다르다.
    assert b_created < c_created < a_created
    assert c_updated < a_updated < b_updated

    page = await read_page(db_session_factory, sort="recent")

    assert ids_of(page) == ["track_b", "track_a", "track_c"]
    assert page.total_count == 3


async def test_recent_order_breaks_ties_of_the_same_time_by_track_id(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.3: 한 트랜잭션 안에 track_c, track_a, track_b를 저장하면 세 곡의 updated_at이 같다.

    넣은 순서(c, a, b)가 곡 ID의 순서와 다르므로, 시각이 같을 때의 순서를 정하지 않아 넣은 순서대로
    나오면 드러난다.
    """
    tracks = {track.id: track for track in normal_tracks()}
    async with db_session_factory() as session:
        repository = MusicRepository(session)
        for track_id in ("track_c", "track_a", "track_b"):
            await repository.save_track_versions([tracks[track_id]])
        await session.commit()
    updated = {(await track_times(db_engine, track_id))[1] for track_id in tracks}
    # 전제: 세 곡의 updated_at이 같다.
    assert len(updated) == 1

    page = await read_page(db_session_factory, sort="recent")

    assert ids_of(page) == ["track_a", "track_b", "track_c"]


@pytest.mark.parametrize("sort", ["id", "recent"])
async def test_track_ids_are_ordered_by_code_point_not_by_the_database_locale(
    db_session_factory: async_sessionmaker[AsyncSession], sort: TrackSort
) -> None:
    """곡 ID의 순서는 글자의 코드 포인트 순서다(`-` < `_` < 영소문자).

    한 트랜잭션에 넣어 updated_at이 같으므로 recent도 곡 ID의 순서다. 데이터베이스의 로캘이 문장
    부호를 건너뛰고 비교하면 ab, a-c, a_d의 순서가 된다. 운영과 테스트의 로캘이 달라도 순서는 같아야
    한다.
    """
    await save_tracks_and_commit(
        db_session_factory,
        [plain_track(track_id, "제목", "아티스트") for track_id in ("ab", "a_d", "a-c")],
    )

    page = await read_page(db_session_factory, sort=sort)

    assert ids_of(page) == ["a-c", "a_d", "ab"]


# --- TC-5.5.4 ------------------------------------------------------------------------

# 받을 수 2에 건너뛸 수를 바꿔 읽었을 때의 (건너뛸 수, 곡의 수).
PAGES = [(0, 2), (2, 2), (4, 1), (5, 0), (100, 0)]

# 곡 다섯을 따로 커밋해 저장하는 순서와, 두 순서로 읽은 목록.
FIVE_SAVED_IN = ("t3", "t1", "t5", "t2", "t4")
FIVE_IN_ORDER: dict[TrackSort, list[str]] = {
    "id": ["t1", "t2", "t3", "t4", "t5"],
    "recent": ["t4", "t2", "t5", "t1", "t3"],
}


async def store_five_tracks(session_factory: async_sessionmaker[AsyncSession]) -> None:
    tracks = {track.id: track for track in sized_tracks(track_count=5, segment_count=10, model=MUQ)}
    for track_id in FIVE_SAVED_IN:
        await save_tracks_and_commit(session_factory, [tracks[track_id]])


@pytest.mark.parametrize("sort", ["id", "recent"])
async def test_pages_split_the_whole_list_without_gaps_or_repeats(
    db_session_factory: async_sessionmaker[AsyncSession], sort: TrackSort
) -> None:
    """TC-5.5.4: 곡 다섯을 받을 수 2에 건너뛸 수 0, 2, 4, 5, 100으로 읽는다.

    전체의 수는 언제나 5다. 그 쪽의 곡 수를 전체의 수로 내면 드러난다.
    """
    await store_five_tracks(db_session_factory)
    whole = await read_page(db_session_factory, limit=200, sort=sort)
    # 전제: 건너뛰지 않고 읽은 목록이 그 순서다.
    assert ids_of(whole) == FIVE_IN_ORDER[sort]

    pages: dict[int, InspectedTrackPage] = {}
    for offset, expected_count in PAGES:
        page = await read_page(db_session_factory, limit=2, offset=offset, sort=sort)
        assert page.total_count == 5, offset
        assert len(page.tracks) == expected_count, offset
        pages[offset] = page

    joined = pages[0].tracks + pages[2].tracks + pages[4].tracks
    assert joined == whole.tracks
    assert len({entry.id for entry in joined}) == 5


@pytest.mark.parametrize("offset", [INT32_MAX + 1, INT64_MAX])
async def test_offsets_beyond_32_bits_are_read_as_empty_pages_with_the_whole_count(
    db_session_factory: async_sessionmaker[AsyncSession], offset: int
) -> None:
    """64비트 정수에 담기는 건너뛸 수는 32비트를 넘어도 데이터베이스에 보내 빈 쪽을 읽는다.

    건너뛸 수가 전체의 수 이상이므로 곡은 빈 목록이고, 전체의 수는 그대로다. 건너뛸 수를 32비트
    정수로 보내면 데이터베이스의 오류가 올라온다.
    """
    await store_five_tracks(db_session_factory)

    page = await read_page(db_session_factory, limit=200, offset=offset)

    assert page == InspectedTrackPage(total_count=5, tracks=())


# --- TC-5.5.5 ------------------------------------------------------------------------

# 하위 표 "찾을 말의 경우"의 곡 넷. (곡 ID, 제목, 아티스트)다.
SEARCH_TRACKS = [
    ("track_0001100", "Quiet Streets", "Example Artist"),
    ("track_0001101", "Moonlight Sonata", "Example Pianist"),
    ("demo_song", "100% Pure_Love", "The A_B Band"),
    ("piano_demo", "Rainy Day", "Another Artist"),
]

# 하위 표 "찾을 말의 경우"의 모든 행. (찾을 말, 곡 ID의 순서로 나올 곡)이다.
SEARCH_CASES = [
    pytest.param(None, ["demo_song", "piano_demo", "track_0001100", "track_0001101"], id="none"),
    pytest.param("track_00011", ["track_0001100", "track_0001101"], id="id-prefix-two"),
    pytest.param("track_0001101", ["track_0001101"], id="id-prefix-one"),
    # 곡 ID는 앞에서부터만 견준다.
    pytest.param("0001100", [], id="id-middle"),
    pytest.param("quiet", ["track_0001100"], id="title-lower"),
    pytest.param("STREETS", ["track_0001100"], id="title-upper"),
    pytest.param("pianist", ["track_0001101"], id="artist-lower"),
    pytest.param("artist", ["piano_demo", "track_0001100"], id="artist-two"),
    # piano_demo는 곡 ID의 접두이고, track_0001101은 아티스트에 Pianist가 있다.
    pytest.param("pian", ["piano_demo", "track_0001101"], id="id-prefix-and-artist"),
    # piano_demo는 곡 ID의 중간에 있으므로 나오지 않는다.
    pytest.param("demo", ["demo_song"], id="demo"),
    pytest.param("%", ["demo_song"], id="percent"),
    pytest.param("_", ["demo_song"], id="underscore"),
    pytest.param("A_B", ["demo_song"], id="a-underscore-b"),
    pytest.param("AxB", [], id="a-x-b"),
    # 오류가 아니다.
    pytest.param("\\", [], id="backslash"),
    pytest.param("없는 말", [], id="korean"),
]


@pytest.mark.parametrize(("query", "expected"), SEARCH_CASES)
async def test_query_matches_an_id_prefix_or_a_title_or_an_artist_as_written(
    db_session_factory: async_sessionmaker[AsyncSession], query: str | None, expected: list[str]
) -> None:
    """TC-5.5.5: 찾을 말을 바꿔 가며 읽는다. 전체의 수는 돌려준 곡의 수와 같다.

    곡 ID의 중간에 든 말로 찾거나, 대소문자를 가리거나, `%`와 `_`를 패턴으로 해석하면 표와 다르다.
    """
    await save_tracks_and_commit(
        db_session_factory, [plain_track(*values) for values in SEARCH_TRACKS]
    )

    page = await read_page(db_session_factory, limit=200, query=query)

    assert ids_of(page) == expected
    assert page.total_count == len(expected)


# --- TC-5.5.6 ------------------------------------------------------------------------


async def test_whole_count_is_the_count_of_tracks_matching_the_query(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-5.5.6: 곡 다섯 가운데 artist에 맞는 곡이 셋이다. 받을 수 2에 건너뛸 수 0과 2로 읽는다."""
    tracks = [plain_track(*values) for values in SEARCH_TRACKS]
    tracks.append(plain_track("empty_room", "Empty Room", "Example Artist"))
    await save_tracks_and_commit(db_session_factory, tracks)
    # 전제: 찾을 말이 없으면 다섯이다.
    assert (await read_page(db_session_factory)).total_count == 5

    first = await read_page(db_session_factory, limit=2, offset=0, query="artist")
    second = await read_page(db_session_factory, limit=2, offset=2, query="artist")

    assert (first.total_count, ids_of(first)) == (3, ["empty_room", "piano_demo"])
    assert (second.total_count, ids_of(second)) == (3, ["track_0001100"])


# --- TC-5.5.7 ------------------------------------------------------------------------


async def test_inspect_track_returns_the_track_and_its_versions_newest_first(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.7: 옛 묶음과 정상 묶음의 곡을 저장한 뒤 track_a와 없는 곡을 읽는다.

    버전 1은 구간이 셋이고 버전 2는 둘이다. 버전마다 최신 버전의 구간 수를 내거나 번호가 작은
    버전부터 내면 드러난다. 기대값은 FakeTrackInspector의 견본(inspected_tracks())에 실제 시각을
    넣은 것이다.
    """
    await store_old_and_normal(db_session_factory)
    created, updated = await track_times(db_engine, "track_a")
    versions = await version_times(db_engine, "track_a")

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        track = await repository.inspect_track("track_a")
        missing = await repository.inspect_track("no_such_track")

    sample = inspected_tracks()[0]
    assert sample.id == "track_a"
    assert track == replace(
        sample,
        created_at=created,
        updated_at=updated,
        versions=tuple(
            replace(version, created_at=versions[version.version_no]) for version in sample.versions
        ),
    )
    assert track is not None
    assert (track.title, track.storage_key) == ("Quiet Streets", "audio/track_a.mp3")
    assert track.attribution == "Quiet Streets by Example Artist, CC BY 4.0"
    assert [(v.version_no, v.is_current, v.segment_count) for v in track.versions] == [
        (2, True, 2),
        (1, False, 3),
    ]
    assert missing is None


# --- TC-5.5.8 ------------------------------------------------------------------------


async def test_inspect_track_version_reads_only_the_segments_of_that_version(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.8: 같은 상태에서 track_a의 버전 2와 1, track_b와 track_c의 버전 1을 읽는다.

    기대값은 FakeTrackInspector의 견본(inspected_track_versions())에 실제 시각을 넣은 것이다. 옛
    버전에 최신 버전의 구간이 섞이거나, 없는 라벨을 빈 목록이나 0으로 바꾸거나, 구간이 없는 버전을
    없음으로 다루면 드러난다.
    """
    await store_old_and_normal(db_session_factory)
    times = {track.id: await version_times(db_engine, track.id) for track in normal_tracks()}

    read = [
        await read_version(db_session_factory, sample.track_id, sample.version_no)
        for sample in inspected_track_versions()
    ]

    assert read == [
        replace(sample, created_at=times[sample.track_id][sample.version_no])
        for sample in inspected_track_versions()
    ]
    new_v2, old_v1, _, empty = read
    assert (new_v2.track_id, new_v2.version_no, new_v2.is_current) == ("track_a", 2, True)
    assert [(s.external_id, s.start_ms, s.end_ms) for s in new_v2.segments] == [
        ("a1", 0, 40000),
        ("a2", 40000, 95000),
    ]
    a1, a2 = new_v2.segments
    assert (a1.valence, a1.arousal, a1.tags, a1.gems) == (None, None, None, None)
    assert (a2.valence, a2.arousal, a2.tags, a2.gems) == (
        0.25,
        -0.5,
        ("calm", "soft"),
        ("peacefulness",),
    )
    assert new_v2.embedding_models == (
        InspectedSegmentModel(name="muq-mulan", dim=512, segment_count=2),
    )
    assert all(s.embedding_models == ("muq-mulan",) for s in new_v2.segments)
    assert (old_v1.version_no, old_v1.is_current) == (1, False)
    assert [s.external_id for s in old_v1.segments] == ["old1", "old2", "old3"]
    assert (empty.track_id, empty.segment_count) == ("track_c", 0)
    assert (empty.segments, empty.embedding_models) == ((), ())
    assert not any(is_uuid(s.external_id) for version in read for s in version.segments)
    assert not any(holds_a_vector(version) for version in read)


@dataclass(frozen=True)
class Holder:
    values: tuple[object, ...]


def test_vector_detector_finds_a_list_of_512_reals_anywhere_in_a_record() -> None:
    # 위의 검사가 벡터를 놓치면 벡터의 값을 담아도 초록이 된다.
    vector = unit_vector(512, seed=1)
    assert holds_a_vector(Holder(values=("a", (1, tuple(vector)))))
    assert holds_a_vector([vector])
    assert not holds_a_vector(Holder(values=("a", tuple(vector[:511]))))
    assert not holds_a_vector(inspected_track_versions())


# --- TC-5.5.9 ------------------------------------------------------------------------


async def test_segments_and_models_are_ordered_by_position_and_by_name(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-5.5.9: 구간 넷을 z, b, a, m의 순서로 넣고, 벡터를 test-random부터 넣어 저장한 뒤 읽는다.

    그 전에 모델의 id 순서를 이름의 순서와 반대로 만든다. 넣은 순서나 모델의 id 순서로 내거나, 시작
    위치가 같은 a와 b의 순서를 정하지 않으면 드러난다.
    """
    await reverse_model_ids(db_session_factory)
    both = ("test-random", "muq-mulan")
    track = track_with_segments(
        "ordered_track",
        [
            segment("z", 5000, 9000, models=both),
            segment("b", 0, 1000, models=both),
            segment("a", 0, 2000, models=both),
            segment("m", 3000, 4000, models=both),
        ],
    )
    await save_tracks_and_commit(db_session_factory, [track])

    version = await read_version(db_session_factory, "ordered_track", 1)

    assert [s.external_id for s in version.segments] == ["a", "b", "m", "z"]
    assert version.embedding_models == (
        InspectedSegmentModel(name="muq-mulan", dim=512, segment_count=4),
        InspectedSegmentModel(name="test-random", dim=512, segment_count=4),
    )
    assert all(s.embedding_models == ("muq-mulan", "test-random") for s in version.segments)
    assert version.segment_count == 4


async def test_segments_with_the_same_start_are_in_code_point_order_of_their_ids(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """시작 위치가 같은 구간은 구간 ID의 코드 포인트 순서다. 로캘에 기대면 ab가 먼저 나온다."""
    track = track_with_segments(
        "same_start",
        [segment("ab", 0, 1000), segment("a_d", 0, 3000), segment("a-c", 0, 2000)],
    )
    await save_tracks_and_commit(db_session_factory, [track])

    version = await read_version(db_session_factory, "same_start", 1)

    assert [s.external_id for s in version.segments] == ["a-c", "a_d", "ab"]


async def test_models_count_only_the_segments_of_that_version_that_have_their_vectors(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """버전의 모델은 그 버전의 구간에 벡터가 있는 모델뿐이며, 수는 그 모델의 벡터가 있는 구간 수다.

    옛 버전은 test-random의 벡터만, 새 버전은 구간마다 다른 모델의 벡터를 가진다. 벡터가 없는 구간도
    빠지지 않는다. 다른 버전의 벡터를 세거나, 등록된 모든 모델을 내거나, 벡터가 없는 구간을 빼면
    드러난다.
    """
    old = track_with_segments("mixed", [segment("o1", 0, 1000, models=("test-random",))])
    new = track_with_segments(
        "mixed",
        [
            segment("n1", 0, 1000, models=("muq-mulan", "test-random")),
            segment("n2", 1000, 2000, models=("muq-mulan",)),
            segment("n3", 2000, 3000, models=()),
        ],
    )
    await save_tracks_and_commit(db_session_factory, [old])
    await save_tracks_and_commit(db_session_factory, [new])

    old_version = await read_version(db_session_factory, "mixed", 1)
    new_version = await read_version(db_session_factory, "mixed", 2)

    assert old_version.embedding_models == (
        InspectedSegmentModel(name="test-random", dim=512, segment_count=1),
    )
    assert [(s.external_id, s.embedding_models) for s in old_version.segments] == [
        ("o1", ("test-random",))
    ]
    assert new_version.embedding_models == (
        InspectedSegmentModel(name="muq-mulan", dim=512, segment_count=2),
        InspectedSegmentModel(name="test-random", dim=512, segment_count=1),
    )
    assert [(s.external_id, s.embedding_models) for s in new_version.segments] == [
        ("n1", ("muq-mulan", "test-random")),
        ("n2", ("muq-mulan",)),
        ("n3", ()),
    ]
    assert new_version.segment_count == 3


# --- TC-5.5.10 -----------------------------------------------------------------------


@pytest.mark.parametrize(("valence", "arousal"), INEXACT_LABELS)
async def test_labels_come_back_as_written_in_the_bundle(
    db_session_factory: async_sessionmaker[AsyncSession], valence: float, arousal: float
) -> None:
    """TC-5.5.10: 32비트 실수로 정확하지 않은 라벨 값도 저장한 값 그대로 돌려준다.

    REAL을 64비트로 넓힌 값(-0.6이면 -0.6000000238418579)을 그대로 내거나 자릿수를 줄여 반올림하면
    드러난다.
    """
    # 전제: 두 값 모두 32비트 실수로 정확하지 않다. 정확하면 넓힌 값을 내도 초록이다.
    assert as_float32(valence) != valence
    assert as_float32(arousal) != arousal
    new_a, *others = normal_tracks()
    labeled = replace(new_a.segments[1], valence=valence, arousal=arousal)
    await save_tracks_and_commit(
        db_session_factory, [replace(new_a, segments=(new_a.segments[0], labeled)), *others]
    )

    version = await read_version(db_session_factory, "track_a", 1)

    [a2] = [s for s in version.segments if s.external_id == "a2"]
    assert (a2.valence, a2.arousal) == (valence, arousal)


# (저장할 값, 돌려받을 값). 32비트 실수가 담는 자릿수 안에서 적은 값은 적은 그대로이고, 더 길게
# 적은 값은 그 32비트 실수가 되는 가장 짧은 십진 표기다. 2의 거듭제곱(2^-96)에서는 가장 가까운
# 8자리가 아니라 반대쪽의 8자리가 같은 32비트 실수다(tests/books/test_repository_real.py).
REAL_LABELS = [(float(written), float(written)) for written in WRITTEN_LABELS] + [
    (0.123456789, 0.12345679),
    (0.30000001192092896, 0.3),
    (2.0**-96, 1.2621775e-29),
    (-(2.0**-96), -1.2621775e-29),
]


async def test_labels_come_back_as_the_shortest_decimal_of_the_stored_real(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """라벨의 표기는 책 조회의 장면과 같다(ADR-053). 값마다 구간 하나에 담아 한 번에 읽는다."""
    segments = [
        segment(f"r{n}", n * 1000, (n + 1) * 1000, valence=stored, arousal=-stored)
        for n, (stored, _) in enumerate(REAL_LABELS)
    ]
    await save_tracks_and_commit(db_session_factory, [track_with_segments("reals", segments)])

    version = await read_version(db_session_factory, "reals", 1)

    assert [(s.valence, s.arousal) for s in version.segments] == [
        (expected, -expected) for _, expected in REAL_LABELS
    ]


# --- TC-5.5.11 -----------------------------------------------------------------------

# (곡 ID, 버전 번호): 버전 하나를 읽으면 없음인 경우.
MISSING_VERSIONS = [
    ("track_a", 3),
    ("track_a", 0),
    ("track_a", -1),
    ("track_a", INT32_MAX + 1),
    ("track_b", 2),
    ("no_such_track", 1),
    ("track\x00a", 1),
]


async def test_missing_and_unholdable_targets_are_none_without_breaking_the_session(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """TC-5.5.11: 옛 묶음과 정상 묶음의 곡을 저장한 뒤 없는 대상을 한 세션으로 이어서 읽는다.

    질의의 예외를 잡아 없음으로 바꾸면 트랜잭션이 망가진 채로 남아, 같은 세션의 뒤 호출이 실패한다.
    다른 곡의 버전을 돌려주면(track_b의 버전 2를 track_a에서 찾으면) 없음이 아니다.
    """
    await store_old_and_normal(db_session_factory)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        for track_id, version_no in MISSING_VERSIONS:
            assert await repository.inspect_track_version(track_id, version_no) is None, (
                track_id,
                version_no,
            )
        assert await repository.inspect_track("track\x00a") is None
        assert await repository.inspect_tracks(
            limit=50, offset=0, sort="id", query="quiet\x00"
        ) == InspectedTrackPage(total_count=0, tracks=())
        # 담을 수 없는 건너뛸 수는 쪽만 비운다. 전체의 수는 그대로다(옛 묶음과 정상 묶음의 곡 셋).
        assert await repository.inspect_tracks(
            limit=50, offset=INT64_MAX + 1, sort="id", query=None
        ) == InspectedTrackPage(total_count=3, tracks=())
        # 같은 세션으로 있는 대상을 읽을 수 있다.
        track = await repository.inspect_track("track_a")
        version = await repository.inspect_track_version("track_a", 2)
        page = await repository.inspect_tracks(limit=50, offset=0, sort="id", query=None)

    assert track is not None
    assert (track.id, track.title, len(track.versions)) == ("track_a", "Quiet Streets", 2)
    assert version is not None
    assert [s.external_id for s in version.segments] == ["a1", "a2"]
    assert page.total_count == 3


# 데이터베이스가 담을 수 없는 값. U+0000과 짝이 없는 서로게이트는 text에 담기지 않고, 32비트를
# 넘는 번호는 integer에, 64비트를 넘는 건너뛸 수는 bigint에 담기지 않는다.
UNHOLDABLE_TEXTS = ["track\x00a", "\x00", "track\ud800a", "\udfff"]
UNHOLDABLE_VERSION_NOS = [INT32_MAX + 1, INT32_MIN - 1, 99999999999999999999, -(10**20)]
UNHOLDABLE_OFFSETS = [INT64_MAX + 1, INT64_MIN - 1, 10**20]
# 담을 수 없는 건너뛸 수와 함께 보내는 찾을 말과, 정상 묶음의 곡 셋 가운데 그 말에 맞는 곡의 수.
# "quiet"은 track_a의 제목에만 맞는다. 모든 곡에 맞는 말만 쓰면, 찾을 말 없이 곡 전체를 세는 틀린
# 구현도 같은 수를 돌려준다(3차 리뷰 TST-2).
OFFSET_QUERIES: list[tuple[str | None, int]] = [(None, 3), ("track", 3), ("quiet", 1)]


async def test_values_the_database_cannot_hold_are_not_sent(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """담을 수 없는 곡 ID, 찾을 말, 버전 번호는 문장을 보내기 전에 가린다.

    질의를 보낸 뒤 예외를 잡아 없음으로 바꾸면 보낸 문장이 남는다. 담을 수 없는 건너뛸 수는 곡을
    읽는 문장만 보내지 않는다. 전체의 수는 건너뛸 수와 상관없으므로 세는 문장 하나는 보낸다.
    """
    await save_tracks_and_commit(db_session_factory, normal_tracks())
    empty = InspectedTrackPage(total_count=0, tracks=())
    sorts: tuple[TrackSort, ...] = ("id", "recent")

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        async with recorded_statements(db_engine) as statements:
            for value in UNHOLDABLE_TEXTS:
                assert await repository.inspect_track(value) is None
                assert await repository.inspect_track_version(value, 1) is None
                for sort in sorts:
                    assert (
                        await repository.inspect_tracks(limit=50, offset=0, sort=sort, query=value)
                        == empty
                    )
            for number in UNHOLDABLE_VERSION_NOS:
                assert await repository.inspect_track_version("track_a", number) is None
        async with recorded_statements(db_engine) as sent_for_offsets:
            for offset in UNHOLDABLE_OFFSETS:
                for query, total_count in OFFSET_QUERIES:
                    assert await repository.inspect_tracks(
                        limit=50, offset=offset, sort="id", query=query
                    ) == InspectedTrackPage(total_count=total_count, tracks=()), (offset, query)
        # 전제: 담을 수 있는 값은 문장을 보낸다. 기록이 아무것도 잡지 못해 초록이 되지 않게 한다.
        async with recorded_statements(db_engine) as sent_for_holdable:
            assert await repository.inspect_track("no_such_track") is None
            assert await repository.inspect_track_version("track_a", INT32_MAX) is None
            assert await repository.inspect_track_version("track_a", INT32_MIN) is None
            page = await repository.inspect_tracks(
                limit=50, offset=INT64_MAX, sort="id", query="track"
            )

    assert statements == []
    assert len(sent_for_offsets) == len(UNHOLDABLE_OFFSETS) * len(OFFSET_QUERIES)
    assert page == InspectedTrackPage(total_count=3, tracks=())
    assert len(sent_for_holdable) >= 4


# --- TC-5.5.12 -----------------------------------------------------------------------


def test_vector_check_finds_the_music_vector_column() -> None:
    # 아래 검사가 구간의 벡터 컬럼을 놓치면 벡터를 읽어도 초록이 된다.
    assert reads_vectors("SELECT segment_embeddings.embedding FROM segment_embeddings")
    assert reads_vectors('SELECT v."embedding" FROM segment_embeddings AS v')
    assert not reads_vectors(
        "SELECT embedding_models.name, count(segment_embeddings.segment_id) "
        "FROM segment_embeddings JOIN embedding_models "
        "ON embedding_models.id = segment_embeddings.embedding_model_id"
    )


async def test_the_vector_check_finds_a_statement_that_reads_music_vectors(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """구간의 벡터를 ORM 객체로 통째로 읽거나 컬럼으로 고르는 실제 문장이 검사에 잡힌다."""
    await save_tracks_and_commit(db_session_factory, normal_tracks())

    async with db_session_factory() as session:
        async with recorded_statements(db_engine) as whole_rows:
            assert (await session.scalars(select(SegmentEmbeddingModel))).all() != []
        async with recorded_statements(db_engine) as vector_column:
            await session.execute(select(SegmentEmbeddingModel.embedding).limit(1))
        async with recorded_statements(db_engine) as model_column:
            await session.execute(select(SegmentEmbeddingModel.embedding_model_id).limit(1))

    assert any(reads_vectors(statement) for statement in whole_rows)
    assert any(reads_vectors(statement) for statement in vector_column)
    assert model_column and not any(reads_vectors(statement) for statement in model_column)


async def test_inspections_send_the_same_select_statements_whatever_the_number_of_tracks(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.12: 곡 3개에 구간 3개인 상태와 곡 300개에 구간 3,000개인 상태에서 문장을 센다.

    큰 상태는 작은 상태 위에 곡 300개를 저장해 만든다. 그래서 t1은 큰 상태에서 버전이 둘이고 최신
    버전의 구간이 열이다. 세 기능 모두 두 상태에서 같은 수의 SELECT를 보내고, 행을 잠그지 않으며,
    벡터의 컬럼을 고르지 않는다. 읽기만 하므로 연결은 커밋하지 않는다.
    """
    small = sized_tracks(track_count=3, segment_count=3, model=MUQ)
    large = sized_tracks(track_count=300, segment_count=3000, model=MUQ)

    async def statements_of[T](
        read: Callable[[MusicRepository], Awaitable[T]],
    ) -> tuple[list[str], T]:
        async with db_session_factory() as session:
            async with recorded_statements(db_engine) as statements:
                result = await read(MusicRepository(session))
        return statements, result

    def list_page(repository: MusicRepository) -> Awaitable[InspectedTrackPage]:
        return repository.inspect_tracks(limit=200, offset=0, sort="recent", query="t")

    await save_tracks_and_commit(db_session_factory, small)
    async with recorded_commits(db_engine) as commits:
        list_small, page_small = await statements_of(list_page)
        track_small, inspected_small = await statements_of(lambda r: r.inspect_track("t1"))
        version_small, read_small = await statements_of(lambda r: r.inspect_track_version("t1", 1))
        await save_tracks_and_commit(db_session_factory, large)
        commits.clear()  # 저장의 커밋은 세지 않는다.
        list_large, page_large = await statements_of(list_page)
        track_large, inspected_large = await statements_of(lambda r: r.inspect_track("t1"))
        version_large, read_large = await statements_of(lambda r: r.inspect_track_version("t1", 2))

    # 전제: 두 상태를 제대로 읽었다. 아무것도 읽지 않아서 문장의 수가 같아지지 않게 한다.
    assert (page_small.total_count, len(page_small.tracks)) == (3, 3)
    assert (page_large.total_count, len(page_large.tracks)) == (300, 200)
    assert sum(entry.segment_count for entry in page_large.tracks) == 2000
    assert inspected_small is not None
    assert inspected_large is not None
    assert [v.segment_count for v in inspected_small.versions] == [1]
    assert [v.segment_count for v in inspected_large.versions] == [10, 1]
    assert read_small is not None
    assert read_large is not None
    assert (read_small.segment_count, len(read_small.segments)) == (1, 1)
    assert (read_large.segment_count, len(read_large.segments)) == (10, 10)
    assert read_large.embedding_models == (
        InspectedSegmentModel(name="muq-mulan", dim=512, segment_count=10),
    )

    assert len(list_small) == len(list_large) > 0
    assert len(track_small) == len(track_large) > 0
    assert len(version_small) == len(version_large) > 0
    every_statement = (
        list_small + list_large + track_small + track_large + version_small + version_large
    )
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in every_statement)
    assert not any(locks_rows(statement) for statement in every_statement)
    assert not any(reads_vectors(statement) for statement in every_statement)
    # 전제: 모델을 세는 문장에는 segment_embeddings가 보인다.
    assert any("segment_embeddings" in statement for statement in version_small)
    assert commits == []


# --- TC-5.5.13 -----------------------------------------------------------------------


async def test_excluded_tracks_stay_in_the_admin_list(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.5.13: 정상 묶음의 곡을 저장하고 SQL로 track_b를 검색에서 뺀 뒤 목록과 track_b를 읽는다.

    검색에서 뺀 곡을 관리자의 목록에서도 빼면 드러난다.
    """
    await save_tracks_and_commit(db_session_factory, normal_tracks())
    async with db_engine.begin() as connection:
        await connection.execute(text("UPDATE tracks SET is_excluded = true WHERE id = 'track_b'"))

    page = await read_page(db_session_factory)
    async with db_session_factory() as session:
        track_b = await MusicRepository(session).inspect_track("track_b")

    assert [(entry.id, entry.is_excluded) for entry in page.tracks] == [
        ("track_a", False),
        ("track_b", True),
        ("track_c", False),
    ]
    assert page.total_count == 3
    assert track_b is not None
    assert track_b.is_excluded is True
