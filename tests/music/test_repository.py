"""음악을 저장하는 저장소(app/music/repository.py)의 통합 테스트.

TC-5.1.8부터 TC-5.1.15까지를 docs/backlog/epic-5/testcase.md의 합격 기준대로 확인한다. 스키마는
docs/ARCHITECTURE.md 6절에, 저장의 순서는 docs/API.md 4.9절의 동작 순서(음악 묶음)에 있다.

- 확인은 저장소를 거치지 않고 SQL로 한다. 저장소가 저장한 것을 저장소로 읽으면 둘이 함께 틀려도
  초록이기 때문이다.
- 저장소는 커밋하지 않는다. 그래서 저장한 것을 확인하는 테스트는 그 세션을 직접 커밋한 뒤 다른
  연결로 읽는다(save_tracks_and_commit).
- 비어 있는 컬럼은 SQL의 NULL인지로 본다. JSONB 컬럼은 `::text`로 읽어 SQL의 NULL(None)과 JSON의
  null("null")을 가른다.
"""

import asyncio
import json
import uuid
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import (
    EmbeddingModelInfo,
    LoadedTrack,
    SavedTrackVersion,
    TrackToStore,
)
from app.music.repository import MusicRepository
from tests.support.bundles import unit_vector
from tests.support.music import normal_tracks, old_tracks, save_tracks_and_commit, sized_tracks
from tests.support.statements import locks_rows, recorded_statements

pytestmark = pytest.mark.integration

# embedding_models를 뺀, 곡을 저장하면 행이 생기는 네 테이블.
MUSIC_TABLES = ("tracks", "track_versions", "track_segments", "segment_embeddings")

# 둘째 저장이 잠금에서 기다리는지를 보는 시간. 곡 몇 개의 저장은 이보다 훨씬 빨리 끝난다.
WAIT_BEFORE_COMMIT_SECONDS = 0.5
# 잠금이 풀린 뒤 저장을 기다리는 상한. 교착에 빠져도 테스트가 멈추지 않게 한다.
SAVE_TIMEOUT_SECONDS = 10.0
# 저장이 잠금에서 기다리기 시작하는지를 살피는 간격과 상한.
LOCK_POLL_SECONDS = 0.02
LOCK_WAIT_TIMEOUT_SECONDS = 10.0


class _SqlNull:
    """SQL의 NULL. JSON의 null(None)과 가르기 위한 표시다."""

    def __repr__(self) -> str:
        return "SQL_NULL"


SQL_NULL = _SqlNull()


def float32(values: Sequence[float]) -> list[float]:
    """32비트 실수로 반올림한 값. vector 컬럼은 값을 32비트 실수로 담는다."""
    return array("f", values).tolist()


def saved(track_id: str, version_no: int, *, is_new: bool) -> SavedTrackVersion:
    return SavedTrackVersion(id=track_id, version_no=version_no, is_new=is_new)


# --- SQL로 읽기 ------------------------------------------------------------------


@dataclass(frozen=True)
class StoredTrack:
    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    storage_key: str
    is_excluded: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class StoredVersion:
    id: uuid.UUID
    version_no: int
    is_current: bool


@dataclass(frozen=True)
class StoredSegment:
    """track_segments의 한 행. 비어 있는 컬럼은 SQL_NULL이고, JSONB 컬럼은 JSON으로 읽은 값이다."""

    start_ms: int
    end_ms: int
    valence: object
    arousal: object
    tags: object
    gems: object


def json_or_sql_null(value: str | None) -> object:
    """`::text`로 읽은 JSONB 컬럼의 값. SQL의 NULL이면 SQL_NULL이다."""
    return SQL_NULL if value is None else json.loads(value)


def expected_track(track: TrackToStore) -> tuple[object, ...]:
    """넘긴 곡이 tracks에 저장되었을 때의 컬럼 값. 곡 ID부터 음원 키까지 일곱이다."""
    return (
        track.id,
        track.title,
        track.artist,
        track.duration_ms,
        track.license,
        track.attribution,
        track.storage_key,
    )


def track_columns(track: StoredTrack) -> tuple[object, ...]:
    return (
        track.id,
        track.title,
        track.artist,
        track.duration_ms,
        track.license,
        track.attribution,
        track.storage_key,
    )


def expected_segments(track: TrackToStore) -> dict[str, StoredSegment]:
    """넘긴 곡의 구간이 track_segments에 저장되었을 때의 모양. 평가 라벨이 없으면 SQL의 NULL이다."""
    return {
        segment.external_id: StoredSegment(
            start_ms=segment.start_ms,
            end_ms=segment.end_ms,
            valence=SQL_NULL if segment.valence is None else segment.valence,
            arousal=SQL_NULL if segment.arousal is None else segment.arousal,
            tags=SQL_NULL if segment.tags is None else list(segment.tags),
            gems=SQL_NULL if segment.gems is None else list(segment.gems),
        )
        for segment in track.segments
    }


def expected_vectors(track: TrackToStore) -> dict[tuple[str, str], list[float]]:
    """(구간의 external_id, 모델 이름)에서 저장되었어야 할 벡터로."""
    return {
        (segment.external_id, model): float32(values)
        for segment in track.segments
        for model, values in segment.embeddings.items()
    }


async def stored_tracks(engine: AsyncEngine) -> dict[str, StoredTrack]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT id, title, artist, duration_ms, license, attribution, storage_key, "
                "is_excluded, created_at, updated_at FROM tracks ORDER BY id"
            )
        )
        return {row.id: StoredTrack(*row) for row in rows}


async def stored_versions(engine: AsyncEngine, track_id: str) -> list[StoredVersion]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT id, version_no, is_current FROM track_versions "
                "WHERE track_id = :track_id ORDER BY version_no"
            ),
            {"track_id": track_id},
        )
        return [StoredVersion(*row) for row in rows]


async def stored_segments(engine: AsyncEngine, version_id: uuid.UUID) -> dict[str, StoredSegment]:
    """external_id에서 그 구간의 행으로."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT external_id, start_ms, end_ms, valence, arousal, tags::text, gems::text "
                "FROM track_segments WHERE track_version_id = :version_id"
            ),
            {"version_id": version_id},
        )
        segments: dict[str, StoredSegment] = {}
        for external_id, start, end, valence, arousal, tags, gems in rows:
            assert external_id not in segments
            segments[external_id] = StoredSegment(
                start_ms=start,
                end_ms=end,
                valence=SQL_NULL if valence is None else valence,
                arousal=SQL_NULL if arousal is None else arousal,
                tags=json_or_sql_null(tags),
                gems=json_or_sql_null(gems),
            )
        return segments


async def stored_vectors(
    engine: AsyncEngine, version_id: uuid.UUID
) -> dict[tuple[str, str], list[float]]:
    """(구간의 external_id, 모델 이름)에서 저장된 벡터로."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT s.external_id, m.name, e.embedding::real[] "
                "FROM segment_embeddings e "
                "JOIN track_segments s ON s.id = e.segment_id "
                "JOIN embedding_models m ON m.id = e.embedding_model_id "
                "WHERE s.track_version_id = :version_id"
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
            for table in MUSIC_TABLES
        }


async def lock_waiters(engine: AsyncEngine) -> int:
    """이 데이터베이스에서 잠금을 기다리는 연결의 수.

    pg_stat_activity는 트랜잭션마다 한 번 찍은 값을 보여 주므로, 부를 때마다 새 연결로 읽는다.
    """
    async with engine.connect() as connection:
        return int(
            await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
            or 0
        )


async def wait_for_lock_waiters(engine: AsyncEngine, count: int) -> None:
    """잠금을 기다리는 연결이 count개가 될 때까지 기다린다. 상한을 넘기면 실패한다."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + LOCK_WAIT_TIMEOUT_SECONDS
    while await lock_waiters(engine) < count:
        assert loop.time() < deadline, f"잠금을 기다리는 연결이 {count}개가 되지 않았다"
        await asyncio.sleep(LOCK_POLL_SECONDS)


# --- TC-5.1.8 ------------------------------------------------------------------------


async def test_save_track_versions_stores_each_track_as_version_1_in_id_order(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.8: 정상 묶음의 곡 셋을 track_c, track_a, track_b의 순서로 넘겨 저장한다."""
    track_a, track_b, track_c = normal_tracks()

    result = await save_tracks_and_commit(db_session_factory, [track_c, track_a, track_b])

    # 넘긴 순서가 아니라 곡 ID의 오름차순이다.
    assert result == [
        saved("track_a", 1, is_new=True),
        saved("track_b", 1, is_new=True),
        saved("track_c", 1, is_new=True),
    ]
    tracks = await stored_tracks(db_engine)
    assert [track_columns(track) for track in tracks.values()] == [
        expected_track(track) for track in (track_a, track_b, track_c)
    ]
    assert [track.is_excluded for track in tracks.values()] == [False, False, False]

    for track in (track_a, track_b, track_c):
        versions = await stored_versions(db_engine, track.id)
        assert [(version.version_no, version.is_current) for version in versions] == [(1, True)]
        [version] = versions
        segments = await stored_segments(db_engine, version.id)
        assert segments == expected_segments(track)
        vectors = await stored_vectors(db_engine, version.id)
        assert vectors == expected_vectors(track)

    # 구간은 셋이고, a2만 평가 라벨을 가지며 a1과 b1의 네 컬럼은 SQL의 NULL이다.
    [version_a] = await stored_versions(db_engine, "track_a")
    [version_b] = await stored_versions(db_engine, "track_b")
    [version_c] = await stored_versions(db_engine, "track_c")
    segments_a = await stored_segments(db_engine, version_a.id)
    segments_b = await stored_segments(db_engine, version_b.id)
    a2 = segments_a["a2"]
    assert (a2.valence, a2.arousal, a2.tags, a2.gems) == (
        0.25,
        -0.5,
        ["calm", "soft"],
        ["peacefulness"],
    )
    for segment in (segments_a["a1"], segments_b["b1"]):
        assert (segment.valence, segment.arousal, segment.tags, segment.gems) == (SQL_NULL,) * 4
    # 구간이 없는 track_c도 버전이 있고, 그 버전에는 구간이 없다.
    assert await stored_segments(db_engine, version_c.id) == {}
    # 벡터는 구간마다 한 행이고, 구간마다 다른 값이다.
    assert await row_counts(db_engine) == {
        "tracks": 3,
        "track_versions": 3,
        "track_segments": 3,
        "segment_embeddings": 3,
    }
    all_vectors = {
        **await stored_vectors(db_engine, version_a.id),
        **await stored_vectors(db_engine, version_b.id),
    }
    assert len({tuple(values) for values in all_vectors.values()}) == 3


async def test_labels_are_stored_as_32_bit_reals_even_when_they_round_to_zero(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """구간의 valence와 arousal은 REAL(32비트 실수)이며, 넘긴 값을 32비트 실수로 반올림해 담는다.

    장면의 라벨(tests/books/test_repository.py)과 같은 규칙이다. PostgreSQL은 64비트 실수를 REAL로
    바꾸다 0이 아닌 값이 0이 되면 underflow 오류를 내므로, 그 값이 저장에서 500이 되면 안 된다.
    32비트 실수가 0으로 떨어지는 경계는 2^-150(약 7.0065e-46)이다.
    """
    track_a = normal_tracks()[0]
    a1, a2 = track_a.segments
    track = replace(
        track_a,
        segments=(
            replace(a1, valence=5e-324, arousal=-7.0e-46),
            replace(a2, valence=7.1e-46, arousal=-3e-39),
        ),
    )

    await save_tracks_and_commit(db_session_factory, [track])

    [version] = await stored_versions(db_engine, "track_a")
    segments = await stored_segments(db_engine, version.id)
    assert (segments["a1"].valence, segments["a1"].arousal) == (0.0, 0.0)
    smallest_subnormal = 2.0**-149
    assert (segments["a2"].valence, segments["a2"].arousal) == (
        smallest_subnormal,
        float32([-3e-39])[0],
    )


async def test_save_track_versions_raises_for_an_unregistered_model(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """등록되지 않은 모델의 벡터는 데이터베이스의 제약이 거부하고, 저장소는 그 예외를 삼키지 않는다.

    벡터를 빼고 나머지만 저장하면 안 된다(ADR-043). 모델의 등록 여부는 검증 로직이 먼저 보며, 이것은
    마지막 방어선이다.
    """
    track_a = normal_tracks()[0]
    a1, a2 = track_a.segments
    track = replace(
        track_a,
        segments=(a1, replace(a2, embeddings={**a2.embeddings, "not-registered": [1.0, 0.0]})),
    )

    async with db_session_factory() as session:
        with pytest.raises(IntegrityError):
            await MusicRepository(session).save_track_versions([track])
        await session.rollback()

    assert await row_counts(db_engine) == dict.fromkeys(MUSIC_TABLES, 0)


# --- TC-5.1.9 ------------------------------------------------------------------------


async def test_saving_a_track_again_adds_version_2_and_keeps_version_1_and_exclusion(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.9: 옛 묶음을 저장하고 track_a를 검색에서 뺀 뒤 정상 묶음을 저장한다."""
    [old_a] = old_tracks()
    track_a, track_b, track_c = normal_tracks()

    assert await save_tracks_and_commit(db_session_factory, [old_a]) == [
        saved("track_a", 1, is_new=True)
    ]
    async with db_engine.begin() as connection:
        await connection.execute(text("UPDATE tracks SET is_excluded = true WHERE id = 'track_a'"))
    before = (await stored_tracks(db_engine))["track_a"]
    [version_1] = await stored_versions(db_engine, "track_a")
    segments_1 = await stored_segments(db_engine, version_1.id)
    vectors_1 = await stored_vectors(db_engine, version_1.id)
    # 전제: 버전 1이 옛 묶음 그대로 저장되었다.
    assert segments_1 == expected_segments(old_a)
    assert vectors_1 == expected_vectors(old_a)

    result = await save_tracks_and_commit(db_session_factory, [track_b, track_c, track_a])

    assert result == [
        saved("track_a", 2, is_new=False),
        saved("track_b", 1, is_new=True),
        saved("track_c", 1, is_new=True),
    ]
    # 버전 1은 현재 버전이 아니게 될 뿐, 행과 그 구간 셋, 벡터 셋은 그대로다.
    version_1_after, version_2 = await stored_versions(db_engine, "track_a")
    assert version_1_after == replace(version_1, is_current=False)
    assert await stored_segments(db_engine, version_1.id) == segments_1
    assert await stored_vectors(db_engine, version_1.id) == vectors_1
    assert len(segments_1) == len(vectors_1) == 3
    # 버전 2가 현재 버전이고 구간은 a1, a2다.
    assert (version_2.version_no, version_2.is_current) == (2, True)
    assert await stored_segments(db_engine, version_2.id) == expected_segments(track_a)
    assert await stored_vectors(db_engine, version_2.id) == expected_vectors(track_a)

    # tracks의 행은 하나다. 곡 정보는 새 값이고, created_at, storage_key, is_excluded는 그대로이며,
    # updated_at은 더 늦다.
    after = (await stored_tracks(db_engine))["track_a"]
    assert track_columns(after) == expected_track(track_a)
    assert (after.title, after.duration_ms) == ("Quiet Streets", 180000)
    assert after.created_at == before.created_at
    assert after.updated_at > before.updated_at
    assert after.storage_key == before.storage_key == "audio/track_a.mp3"
    assert after.is_excluded is True
    assert await row_counts(db_engine) == {
        "tracks": 3,
        "track_versions": 4,
        "track_segments": 6,
        "segment_embeddings": 6,
    }


async def test_saving_a_track_again_with_another_key_is_refused_and_keeps_its_key(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.9의 반증 조건과 1차 리뷰 COR-1. 이미 있는 곡의 storage_key는 저장으로 바뀌지 않는다.

    정상 묶음과 옛 묶음의 track_a는 음원 키가 같으므로, storage_key를 덮어쓰는 구현도 TC-5.1.9를
    통과한다. 그래서 다른 키를 넘겨 본다. 구간의 위치가 처음 적재한 음원 파일을 기준으로 하므로
    키는 바뀌면 안 되며(docs/AI_CONTRACT.md 3.5절, ADR-061), 다른 음원을 기준으로 만든 구간과 벡터를
    그 곡의 현재 버전으로 붙여서도 안 된다. 바뀐 키는 service의 검증이 먼저 거부하므로, 저장소에
    오는 것은 검증과 저장 사이에 다른 적재가 끼어든 경우뿐이다(아래의 테스트). 저장소는 예외를
    올린다.
    """
    [old_a] = old_tracks()
    track_a = replace(normal_tracks()[0], storage_key="audio/track_a_renamed.mp3")
    await save_tracks_and_commit(db_session_factory, [old_a])
    before = await stored_tracks(db_engine)
    [version_1] = await stored_versions(db_engine, "track_a")

    with pytest.raises(RuntimeError, match="track_a"):
        await save_tracks_and_commit(db_session_factory, [track_a])

    assert await stored_tracks(db_engine) == before
    assert before["track_a"].storage_key == "audio/track_a.mp3"
    assert await stored_versions(db_engine, "track_a") == [version_1]


async def test_track_with_another_key_is_refused_even_if_saved_with_a_new_track(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """2차 리뷰 TST-1. 실제 묶음에는 곡이 여럿이므로, 키가 바뀐 곡을 새 곡과 함께 저장한다.

    한 청크에서 새 곡(track_b)은 넣어지고 키가 바뀐 곡(track_a)만 갱신되지 않는다. 청크의 곡이 모두
    갱신되지 않았을 때에만 예외를 올리는 구현은 이 경우를 놓치고, 다른 음원을 기준으로 만든 구간을
    track_a의 현재 버전으로 붙인다. 저장소는 예외를 올리고, 되돌린 뒤에는 새 곡도 남지 않는다.
    """
    [old_a] = old_tracks()
    _, track_b, _ = normal_tracks()
    track_a = replace(normal_tracks()[0], storage_key="audio/track_a_renamed.mp3")
    await save_tracks_and_commit(db_session_factory, [old_a])
    before = await stored_tracks(db_engine)
    [version_1] = await stored_versions(db_engine, "track_a")

    with pytest.raises(RuntimeError, match="track_a"):
        await save_tracks_and_commit(db_session_factory, [track_a, track_b])

    assert await stored_tracks(db_engine) == before
    assert set(before) == {"track_a"}
    assert await stored_versions(db_engine, "track_a") == [version_1]
    assert await stored_versions(db_engine, "track_b") == []


async def test_concurrent_save_of_a_new_track_with_another_key_is_refused(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """1차 리뷰 COR-1. 두 세션이 아직 없는 곡 track_a를 서로 다른 음원 키로 저장한다.

    두 묶음 모두 이미 적재된 곡을 찾을 때 track_a를 보지 못했으므로 검증을 통과한다. 그 조회는 행을
    잠그지 않는다. 둘째 저장은 첫 세션이 커밋할 때까지 tracks의 행에서 기다린다. 그 뒤에 음원 키를
    견주지 않고 갱신하면, 둘째 묶음이 다른 음원(audio/other.mp3)을 기준으로 만든 구간과 벡터가 첫
    묶음의 음원(audio/track_a.mp3)에 현재 버전으로 붙고 아무도 알아채지 못한다. 둘째 저장은 실패해야
    하고, 그 세션을 되돌린 뒤에는 첫 저장만 남아야 한다.
    """
    first_track = normal_tracks()[0]
    second_track = replace(old_tracks()[0], storage_key="audio/other.mp3")

    async with db_session_factory() as first, db_session_factory() as second:
        first_result = await MusicRepository(first).save_track_versions([first_track])
        second_save = asyncio.create_task(
            MusicRepository(second).save_track_versions([second_track])
        )
        try:
            done, _ = await asyncio.wait({second_save}, timeout=WAIT_BEFORE_COMMIT_SECONDS)
            # 첫 세션이 커밋하기 전에는 둘째 저장이 끝나지 않는다.
            assert done == set()
            await first.commit()
            with pytest.raises(RuntimeError, match="track_a"):
                await asyncio.wait_for(second_save, timeout=SAVE_TIMEOUT_SECONDS)
            await second.rollback()
        finally:
            second_save.cancel()

    assert first_result == [saved("track_a", 1, is_new=True)]
    stored = (await stored_tracks(db_engine))["track_a"]
    assert track_columns(stored) == expected_track(first_track)
    [version] = await stored_versions(db_engine, "track_a")
    assert (version.version_no, version.is_current) == (1, True)
    assert await stored_segments(db_engine, version.id) == expected_segments(first_track)
    assert await stored_vectors(db_engine, version.id) == expected_vectors(first_track)


# --- TC-5.1.10 -----------------------------------------------------------------------


async def test_saving_one_track_without_segments_leaves_the_other_tracks_alone(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.10: 정상 묶음을 저장한 뒤 track_a만 구간 없이 다시 저장한다."""
    track_a, _, _ = normal_tracks()
    await save_tracks_and_commit(db_session_factory, normal_tracks())
    before = await stored_tracks(db_engine)
    [version_1] = await stored_versions(db_engine, "track_a")
    segments_1 = await stored_segments(db_engine, version_1.id)
    vectors_1 = await stored_vectors(db_engine, version_1.id)
    others_before = {
        track_id: await stored_versions(db_engine, track_id) for track_id in ("track_b", "track_c")
    }

    result = await save_tracks_and_commit(db_session_factory, [replace(track_a, segments=())])

    assert result == [saved("track_a", 2, is_new=False)]
    # track_a는 구간이 없는 버전 2가 현재 버전이고, 버전 1은 구간 둘과 벡터가 그대로다.
    version_1_after, version_2 = await stored_versions(db_engine, "track_a")
    assert version_1_after == replace(version_1, is_current=False)
    assert (version_2.version_no, version_2.is_current) == (2, True)
    assert await stored_segments(db_engine, version_2.id) == {}
    assert await stored_segments(db_engine, version_1.id) == segments_1
    assert await stored_vectors(db_engine, version_1.id) == vectors_1
    assert set(segments_1) == {"a1", "a2"}
    # 묶음에 없던 곡은 버전도 updated_at도 그대로다.
    after = await stored_tracks(db_engine)
    for track_id in ("track_b", "track_c"):
        assert await stored_versions(db_engine, track_id) == others_before[track_id]
        assert [
            (version.version_no, version.is_current) for version in others_before[track_id]
        ] == [(1, True)]
        assert after[track_id] == before[track_id]
    assert after["track_a"].updated_at > before["track_a"].updated_at


# --- TC-5.1.11 -----------------------------------------------------------------------


@pytest.mark.parametrize("saved_before", [0, 1], ids=["new-tracks", "existing-tracks"])
async def test_concurrent_saves_of_the_same_tracks_wait_for_the_first_commit(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    saved_before: int,
) -> None:
    """TC-5.1.11: 두 세션이 track_a와 track_b를 서로 다른 순서로 넘겨 저장한다.

    처음 저장하는 곡(new-tracks)과 이미 버전이 있는 곡(existing-tracks)을 함께 본다. 둘째 저장은 첫
    세션이 커밋할 때까지 tracks의 행에서 기다렸다가 그다음 번호를 받아야 한다. 잠그지 않고 가장 큰
    version_no부터 읽으면, 둘째 저장이 첫 저장과 같은 번호를 계산하여 유니크 제약 위반으로 실패한다.
    """
    track_a, track_b, _ = normal_tracks()
    for _ in range(saved_before):
        await save_tracks_and_commit(db_session_factory, [track_a, track_b])

    async with db_session_factory() as first, db_session_factory() as second:
        first_result = await MusicRepository(first).save_track_versions([track_a, track_b])
        second_save = asyncio.create_task(
            MusicRepository(second).save_track_versions([track_b, track_a])
        )
        try:
            done, _ = await asyncio.wait({second_save}, timeout=WAIT_BEFORE_COMMIT_SECONDS)
            # 첫 세션이 커밋하기 전에는 둘째 저장이 끝나지 않는다.
            assert done == set()
            await first.commit()
            second_result = await asyncio.wait_for(second_save, timeout=SAVE_TIMEOUT_SECONDS)
            await second.commit()
        finally:
            second_save.cancel()

    first_no, second_no = saved_before + 1, saved_before + 2
    assert first_result == [
        saved("track_a", first_no, is_new=saved_before == 0),
        saved("track_b", first_no, is_new=saved_before == 0),
    ]
    assert second_result == [
        saved("track_a", second_no, is_new=False),
        saved("track_b", second_no, is_new=False),
    ]
    for track_id in ("track_a", "track_b"):
        assert [
            (version.version_no, version.is_current)
            for version in await stored_versions(db_engine, track_id)
        ] == [(no, no == second_no) for no in range(1, second_no + 1)]


async def test_saves_lock_tracks_in_id_order_whatever_order_they_are_given(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.11의 반증 조건. 곡을 넘겨받은 순서대로 잠그면 두 저장이 교착에 빠진다.

    위 테스트는 첫 저장이 끝난 뒤에 둘째 저장을 부르므로, 둘째 저장이 어떤 순서로 잠그든 첫 세션이
    쥔 행에서 기다리기만 한다. 그래서 두 저장이 서로 잠금을 쥔 채 엇갈리게 만든다.

    1. 다른 연결(blocker)이 track_a의 행을 잠근다.
    2. 첫 저장(track_a, track_b)이 track_a에서 기다린다.
    3. 둘째 저장(track_b, track_a)을 부른다. 곡 ID의 순서로 잠그면 아무것도 쥐지 않고 track_a에서
       기다리고, 넘겨받은 순서로 잠그면 track_b를 쥔 채 track_a에서 기다린다.
    4. blocker가 잠금을 풀면 첫 저장이 track_a를 쥐고 track_b로 간다. 넘겨받은 순서로 잠근
       구현이면 거기에서 둘째 저장과 서로를 기다리며 교착 오류가 난다.
    """
    track_a, track_b, _ = normal_tracks()
    await save_tracks_and_commit(db_session_factory, [track_a, track_b])

    async with (
        db_engine.connect() as blocker,
        db_session_factory() as first,
        db_session_factory() as second,
    ):
        await blocker.execute(text("SELECT 1 FROM tracks WHERE id = 'track_a' FOR UPDATE"))
        first_save = asyncio.create_task(
            MusicRepository(first).save_track_versions([track_a, track_b])
        )
        second_save: asyncio.Task[list[SavedTrackVersion]] | None = None
        try:
            await wait_for_lock_waiters(db_engine, 1)
            second_save = asyncio.create_task(
                MusicRepository(second).save_track_versions([track_b, track_a])
            )
            await wait_for_lock_waiters(db_engine, 2)
            await blocker.rollback()

            # 어느 저장이 먼저 track_a를 쥐든, 먼저 끝난 저장을 커밋해야 다른 저장이 이어진다.
            done, _ = await asyncio.wait(
                {first_save, second_save},
                timeout=SAVE_TIMEOUT_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            # 교착에 빠졌으면 끝난 저장이 교착 오류를 낸다. 그 오류를 그대로 올린다.
            for task in done:
                task.result()
            assert len(done) == 1, "두 저장이 같은 곡을 저장하면서 함께 끝났다"
            [winner] = done
            loser = second_save if winner is first_save else first_save
            winner_session, loser_session = (
                (first, second) if winner is first_save else (second, first)
            )
            winner_result = winner.result()
            assert not loser.done()
            await winner_session.commit()
            loser_result = await asyncio.wait_for(loser, timeout=SAVE_TIMEOUT_SECONDS)
            await loser_session.commit()
        finally:
            # 실패해서 여기에 왔으면, 남은 저장을 끊기 전에 끝나기를 기다린다. 질의를 기다리는
            # 도중에 끊으면 연결이 닫혀, 세션을 닫을 때의 오류가 원래의 오류(교착 등)를 가린다.
            await blocker.rollback()
            pending = {
                task for task in (first_save, second_save) if task is not None and not task.done()
            }
            if pending:
                _, unfinished = await asyncio.wait(pending, timeout=SAVE_TIMEOUT_SECONDS)
                for task in unfinished:
                    task.cancel()

    assert winner_result == [saved("track_a", 2, is_new=False), saved("track_b", 2, is_new=False)]
    assert loser_result == [saved("track_a", 3, is_new=False), saved("track_b", 3, is_new=False)]
    for track_id in ("track_a", "track_b"):
        assert [
            (version.version_no, version.is_current)
            for version in await stored_versions(db_engine, track_id)
        ] == [(1, False), (2, False), (3, True)]


# --- TC-5.1.12 -----------------------------------------------------------------------


async def test_rolled_back_save_leaves_no_rows(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.12: 저장한 세션을 커밋하지 않고 되돌리면 네 테이블에 행이 없다."""
    async with db_session_factory() as session:
        result = await MusicRepository(session).save_track_versions(normal_tracks())
        # 전제: 저장은 그 세션 안에서는 보인다. 저장이 아무것도 하지 않아서 초록이 되지 않게 한다.
        assert [entry.version_no for entry in result] == [1, 1, 1]
        assert await session.scalar(text("SELECT count(*) FROM segment_embeddings")) == 3
        await session.rollback()

    assert await row_counts(db_engine) == dict.fromkeys(MUSIC_TABLES, 0)


# --- TC-5.1.13 -----------------------------------------------------------------------


async def test_find_loaded_tracks_finds_tracks_by_id_or_by_storage_key_only(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.13: 곡 다섯을 저장하고, ID와 음원 키로 이미 적재된 곡을 찾는다."""
    tracks = sized_tracks(track_count=5, segment_count=0, model=("muq-mulan", 512))
    assert [(track.id, track.storage_key) for track in tracks] == [
        (f"t{n}", f"audio/t{n}.mp3") for n in range(1, 6)
    ]
    await save_tracks_and_commit(db_session_factory, tracks)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        async with recorded_statements(db_engine) as statements:
            found = await repository.find_loaded_tracks(
                track_ids=["t1", "new"], storage_keys=["audio/t3.mp3", "audio/none.mp3"]
            )
        async with recorded_statements(db_engine) as empty_statements:
            nothing = await repository.find_loaded_tracks(track_ids=[], storage_keys=[])

    # t1은 ID로, t3은 음원 키로 찾는다. 순서는 정하지 않는다.
    assert sorted(found, key=lambda track: track.id) == [
        LoadedTrack(id="t1", storage_key="audio/t1.mp3"),
        LoadedTrack(id="t3", storage_key="audio/t3.mp3"),
    ]
    assert nothing == []
    # 두 목록이 비어 있으면 문장을 보내지 않는다.
    assert empty_statements == []
    # 보낸 문장은 행을 잠그지 않는 SELECT 하나이며, ID와 음원 키의 조건으로 tracks를 읽는다.
    [statement] = statements
    assert statement.lstrip().upper().startswith("SELECT")
    assert not locks_rows(statement)
    assert "WHERE" in statement
    _, where = statement.split("WHERE", 1)
    assert "tracks.id" in where
    assert "tracks.storage_key" in where


async def test_find_loaded_tracks_returns_a_track_found_by_both_id_and_key_once(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tracks = sized_tracks(track_count=3, segment_count=0, model=("muq-mulan", 512))
    await save_tracks_and_commit(db_session_factory, tracks)

    async with db_session_factory() as session:
        found = await MusicRepository(session).find_loaded_tracks(
            track_ids=["t2"], storage_keys=["audio/t2.mp3"]
        )

    assert found == [LoadedTrack(id="t2", storage_key="audio/t2.mp3")]


async def test_find_loaded_tracks_treats_values_the_database_cannot_hold_as_absent(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """U+0000이나 짝이 없는 서로게이트가 든 값은 질의에 넣지 않고 없는 것으로 다룬다.

    데이터베이스는 그런 글자를 담지 못하므로 그런 값을 가진 곡은 적재되어 있을 수 없다. 질의에
    넣으면 예외가 나서 적재가 500이 된다(app/core/ports.py의 MusicStore).
    """
    tracks = sized_tracks(track_count=3, segment_count=0, model=("muq-mulan", 512))
    await save_tracks_and_commit(db_session_factory, tracks)

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        mixed = await repository.find_loaded_tracks(
            track_ids=["t1\x00", "t2"], storage_keys=["audio/\ud800.mp3", "audio/t3.mp3"]
        )
        async with recorded_statements(db_engine) as statements:
            unstorable = await repository.find_loaded_tracks(
                track_ids=["t1\x00", "\udfff"], storage_keys=["audio/t1.mp3\x00"]
            )

    assert sorted(mixed, key=lambda track: track.id) == [
        LoadedTrack(id="t2", storage_key="audio/t2.mp3"),
        LoadedTrack(id="t3", storage_key="audio/t3.mp3"),
    ]
    assert unstorable == []
    assert statements == []


# --- TC-5.1.14 -----------------------------------------------------------------------


async def test_saving_more_tracks_and_segments_does_not_send_many_more_statements(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.14: 곡 3개에 구간 3개인 묶음과 곡 200개에 구간 2,000개인 묶음의 문장 수를 견준다.

    큰 묶음의 t1부터 t3까지는 작은 묶음과 ID가 같으므로 그 셋은 버전 2가 된다.
    """
    model = ("extra-model", 4)
    async with db_engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO embedding_models (name, dim) VALUES ('extra-model', 4)")
        )
    small = sized_tracks(track_count=3, segment_count=3, model=model)
    big = sized_tracks(track_count=200, segment_count=2000, model=model)

    async with recorded_statements(db_engine) as small_statements:
        await save_tracks_and_commit(db_session_factory, small)
    async with recorded_statements(db_engine) as big_statements:
        result = await save_tracks_and_commit(db_session_factory, big)

    assert len(small_statements) > 0
    assert len(big_statements) - len(small_statements) <= 20
    # 큰 묶음의 곡 200개, 버전 200개, 구간 2,000개, 벡터 2,000개가 모두 저장되어 있다.
    assert len(result) == 200
    assert sorted(entry.id for entry in result) == [entry.id for entry in result]
    async with db_engine.connect() as connection:
        counts = (
            await connection.execute(
                text(
                    "SELECT "
                    "(SELECT count(*) FROM tracks), "
                    "(SELECT count(*) FROM track_versions WHERE is_current), "
                    "(SELECT count(*) FROM track_segments s "
                    " JOIN track_versions v ON v.id = s.track_version_id WHERE v.is_current), "
                    "(SELECT count(*) FROM segment_embeddings e "
                    " JOIN track_segments s ON s.id = e.segment_id "
                    " JOIN track_versions v ON v.id = s.track_version_id "
                    " WHERE v.is_current AND vector_dims(e.embedding) = 4)"
                )
            )
        ).one()
    assert tuple(counts) == (200, 200, 2000, 2000)
    assert await row_counts(db_engine) == {
        "tracks": 200,
        "track_versions": 203,
        "track_segments": 2003,
        "segment_embeddings": 2003,
    }


# --- TC-5.1.15 -----------------------------------------------------------------------


async def test_models_are_read_on_every_call_and_vectors_of_different_dims_are_stored(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.1.15: 같은 저장소로 모델을 두 번 읽고, 4차원과 512차원의 벡터를 함께 저장한다."""
    track_a = normal_tracks()[0]
    track = replace(
        track_a,
        segments=tuple(
            replace(
                segment,
                embeddings={
                    "muq-mulan": list(segment.embeddings["muq-mulan"]),
                    "extra-model": unit_vector(4, seed=7900 + n),
                },
            )
            for n, segment in enumerate(track_a.segments)
        ),
    )

    async with db_session_factory() as session:
        repository = MusicRepository(session)
        before = await repository.list_embedding_models()
        async with db_engine.begin() as connection:
            await connection.execute(
                text("INSERT INTO embedding_models (name, dim) VALUES ('extra-model', 4)")
            )
        after = await repository.list_embedding_models()
        result = await repository.save_track_versions([track])
        await session.commit()

    assert before == [
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="test-random", dim=512),
    ]
    assert after == [
        EmbeddingModelInfo(name="extra-model", dim=4),
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="test-random", dim=512),
    ]
    assert result == [saved("track_a", 1, is_new=True)]
    async with db_engine.connect() as connection:
        dims = (
            await connection.execute(
                text(
                    "SELECT m.name, vector_dims(e.embedding), count(*) "
                    "FROM segment_embeddings e "
                    "JOIN embedding_models m ON m.id = e.embedding_model_id "
                    "GROUP BY m.name, vector_dims(e.embedding) ORDER BY m.name"
                )
            )
        ).all()
    assert [tuple(row) for row in dims] == [("extra-model", 4, 2), ("muq-mulan", 512, 2)]
    [version] = await stored_versions(db_engine, "track_a")
    assert await stored_vectors(db_engine, version.id) == expected_vectors(track)
