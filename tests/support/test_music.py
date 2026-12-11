"""음악의 테스트 도우미(tests/support/music.py)가 지키는 약속의 테스트.

적재 service, 적재 경로, 관리자용 곡 조회의 테스트는 FakeMusicStore와 FakeObjectStorage가 남긴
기록으로 "음원을 확인했다", "저장을 부탁했다", "저장소에 요청하지 않았다"를 판정하고, 가짜가 돌려준
값으로 "저장소가 돌려준 순서와 값을 그대로 썼다"를 판정한다. 가짜가 포트의 약속(app/core/ports.py의
MusicStore, ObjectStorage)과 다르게 답하거나 기록을 빠뜨리면, 그 테스트들이 틀린 구현을 통과시킨다.

음악 저장소(app/music/repository.py)와 이후 step의 테스트는 normal_tracks, old_tracks,
sized_tracks가 만든 곡을 testcase.md 머리에 적힌 "정상 묶음"과 "옛 묶음"으로 믿고 쓴다. 값이 머리와
다르면 그 테스트들의 합격 기준이 다른 묶음을 두고 판정하게 된다.

관리자용 곡 조회의 service와 경로의 테스트는 FakeTrackInspector가 남긴 기록으로 "저장소에 받은 값을
그대로 넘겼다", "저장소를 부르지 않았다"를 판정하고, inspected_tracks와 inspected_track_versions를
옛 묶음과 정상 묶음을 차례로 올린 상태로 믿고 쓴다.
"""

import asyncio
import math
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import (
    EmbeddingModelInfo,
    InspectedSegment,
    InspectedSegmentModel,
    InspectedTrack,
    InspectedTrackEntry,
    InspectedTrackPage,
    InspectedTrackVersion,
    InspectedTrackVersionEntry,
    LoadedTrack,
    ObjectStorageError,
    SavedTrackVersion,
    SegmentToStore,
    SignedUrl,
    TrackToStore,
)
from tests.support.music import (
    INSPECTED_FIRST_LOADED_AT,
    INSPECTED_LAST_LOADED_AT,
    FakeMusicStore,
    FakeObjectStorage,
    FakeTrackInspector,
    inspected_track_versions,
    inspected_tracks,
    normal_tracks,
    old_tracks,
    save_tracks_and_commit,
    sized_tracks,
)

FAKE_HOST = "0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com"
_AT = datetime(2026, 12, 6, 7, 0, 0, tzinfo=UTC)


def track(track_id: str) -> TrackToStore:
    """곡 ID 말고는 같은 곡. 음원 키는 audio/<곡 ID>.mp3이고 구간이 하나 있다."""
    return TrackToStore(
        id=track_id,
        title=f"{track_id} 제목",
        artist="견본 아티스트",
        duration_ms=180000,
        license="CC-BY-4.0",
        attribution="견본 아티스트, CC BY 4.0",
        storage_key=f"audio/{track_id}.mp3",
        segments=(
            SegmentToStore(
                external_id=f"{track_id}-s1",
                start_ms=0,
                end_ms=30000,
                valence=None,
                arousal=None,
                tags=None,
                gems=None,
                embeddings={"test-random": [1.0, 0.0]},
            ),
        ),
    )


# --- FakeMusicStore -------------------------------------------------------------


async def test_fake_music_store_lists_the_seeded_models_and_follows_later_changes() -> None:
    store = FakeMusicStore()

    first = await store.list_embedding_models()
    first.append(EmbeddingModelInfo(name="from-caller", dim=1))
    store.models = [EmbeddingModelInfo(name="extra-model", dim=4)]
    second = await store.list_embedding_models()

    # 처음 목록은 마이그레이션이 넣은 두 모델이다.
    assert first[:2] == [
        EmbeddingModelInfo(name="muq-mulan", dim=512),
        EmbeddingModelInfo(name="test-random", dim=512),
    ]
    # 돌려준 목록을 고쳐도 가짜의 목록은 그대로이고, 바꾼 목록은 다음 호출부터 나온다.
    assert second == [EmbeddingModelInfo(name="extra-model", dim=4)]
    assert store.calls == [("list_embedding_models",), ("list_embedding_models",)]


async def test_fake_music_store_lists_the_given_models() -> None:
    store = FakeMusicStore(models=[EmbeddingModelInfo(name="only-model", dim=3)])

    assert await store.list_embedding_models() == [EmbeddingModelInfo(name="only-model", dim=3)]


TRACK_A = LoadedTrack(id="track_a", storage_key="audio/track_a.mp3")
TRACK_B = LoadedTrack(id="track_b", storage_key="audio/track_b.mp3")
TRACK_C = LoadedTrack(id="track_c", storage_key="audio/track_c.mp3")


async def test_fake_music_store_finds_loaded_tracks_by_id_or_by_storage_key() -> None:
    store = FakeMusicStore(loaded=[TRACK_A, TRACK_B, TRACK_C])

    found = await store.find_loaded_tracks(
        track_ids=["track_a", "track_x"],
        storage_keys=["audio/track_c.mp3", "audio/track_y.mp3"],
    )

    # track_a는 ID로, track_c는 음원 키로 찾는다. 어느 쪽에도 없는 track_b는 돌려주지 않는다.
    assert found == [TRACK_A, TRACK_C]
    # 받은 목록은 튜플로 바꿔 남긴다.
    assert store.calls == [
        (
            "find_loaded_tracks",
            ("track_a", "track_x"),
            ("audio/track_c.mp3", "audio/track_y.mp3"),
        )
    ]


async def test_fake_music_store_returns_a_track_found_by_both_id_and_key_once() -> None:
    store = FakeMusicStore(loaded=[TRACK_A])

    found = await store.find_loaded_tracks(
        track_ids=["track_a"], storage_keys=["audio/track_a.mp3"]
    )

    assert found == [TRACK_A]


async def test_fake_music_store_finds_nothing_for_empty_lists_and_follows_changes() -> None:
    store = FakeMusicStore()

    assert store.loaded == []
    assert await store.find_loaded_tracks(track_ids=["track_a"], storage_keys=[]) == []

    store.loaded = [TRACK_A, TRACK_B]
    assert await store.find_loaded_tracks(track_ids=[], storage_keys=[]) == []
    assert await store.find_loaded_tracks(track_ids=["track_b"], storage_keys=[]) == [TRACK_B]


async def test_fake_music_store_saves_tracks_as_version_1_in_ascending_id_order() -> None:
    store = FakeMusicStore()
    # 곡 ID의 내림차순으로 넘긴다. 받은 순서대로 돌려주는 가짜는 여기서 걸린다.
    tracks = (track("track_c"), track("track_b"), track("track_a"))

    saved = await store.save_track_versions(list(tracks))

    assert saved == [
        SavedTrackVersion(id="track_a", version_no=1, is_new=True),
        SavedTrackVersion(id="track_b", version_no=1, is_new=True),
        SavedTrackVersion(id="track_c", version_no=1, is_new=True),
    ]
    # 받은 곡은 받은 순서대로, 받은 객체 그대로 남긴다.
    assert store.calls == [("save_track_versions", tracks)]
    recorded = cast(tuple[TrackToStore, ...], store.calls[0][1])
    assert all(got is sent for got, sent in zip(recorded, tracks, strict=True))


async def test_fake_music_store_returns_the_given_saved_versions() -> None:
    given = [
        SavedTrackVersion(id="track_a", version_no=2, is_new=False),
        SavedTrackVersion(id="track_b", version_no=1, is_new=True),
    ]
    store = FakeMusicStore(saved=given)

    saved = await store.save_track_versions([track("track_b"), track("track_a")])

    assert saved == given


async def test_fake_music_store_raises_the_save_error_after_recording_the_call() -> None:
    error = RuntimeError("가짜 저장 실패")
    store = FakeMusicStore(save_error=error)

    with pytest.raises(RuntimeError) as caught:
        await store.save_track_versions([track("track_a")])

    assert caught.value is error
    assert store.calls == [("save_track_versions", (track("track_a"),))]


# --- FakeObjectStorage ----------------------------------------------------------


def test_fake_object_storage_returns_missing_keys_in_the_received_order() -> None:
    storage = FakeObjectStorage(["audio/track_a.mp3", "audio/track_c.mp3"])
    keys = ["audio/track_d.mp3", "audio/track_a.mp3", "audio/track_b.mp3", "audio/track_c.mp3"]

    missing = storage.find_missing_keys(keys)

    # 언제나 빈 목록을 돌려주는 가짜는 여기서 걸린다.
    assert missing == ["audio/track_d.mp3", "audio/track_b.mp3"]
    assert storage.calls == [("find_missing_keys", tuple(keys))]


def test_fake_object_storage_returns_nothing_when_it_has_every_key() -> None:
    storage = FakeObjectStorage(["audio/track_a.mp3", "audio/track_b.mp3"])

    assert storage.find_missing_keys(["audio/track_b.mp3", "audio/track_a.mp3"]) == []


def test_fake_object_storage_has_no_keys_by_default_and_follows_changes_to_keys() -> None:
    storage = FakeObjectStorage()

    assert storage.keys == set()
    assert storage.find_missing_keys(["audio/track_a.mp3"]) == ["audio/track_a.mp3"]

    storage.keys.add("audio/track_a.mp3")
    storage.keys.add("audio/track_b.mp3")
    assert storage.find_missing_keys(["audio/track_a.mp3", "audio/track_b.mp3"]) == []

    storage.keys.discard("audio/track_b.mp3")
    assert storage.find_missing_keys(["audio/track_a.mp3", "audio/track_b.mp3"]) == [
        "audio/track_b.mp3"
    ]


def test_fake_object_storage_signs_a_different_url_each_call_with_a_fixed_utc_expiry() -> None:
    storage = FakeObjectStorage()

    first = storage.sign_get_url("audio/track_a.mp3")
    second = storage.sign_get_url("audio/track_a.mp3")
    other = storage.sign_get_url("audio/track_b.mp3")

    # 같은 키라도 부를 때마다 다른 주소다. 주소를 담아 두었다가 다시 쓰는 구현을 가려내기 위해서다.
    assert len({first.url, second.url, other.url}) == 3
    for signed, key in ((first, "audio/track_a.mp3"), (second, "audio/track_a.mp3")):
        parts = urlsplit(signed.url)
        assert parts.scheme == "https"
        assert parts.hostname == FAKE_HOST
        assert parts.path.endswith(f"/{key}")
    assert urlsplit(other.url).path.endswith("/audio/track_b.mp3")
    # 만료 시각은 고정된 UTC 시각이다.
    assert first.expires_at == second.expires_at == other.expires_at
    assert first.expires_at.utcoffset() == timedelta(0)
    assert storage.calls == [
        ("sign_get_url", "audio/track_a.mp3"),
        ("sign_get_url", "audio/track_a.mp3"),
        ("sign_get_url", "audio/track_b.mp3"),
    ]


def test_fake_object_storage_hands_out_the_given_signed_urls_in_order() -> None:
    given = [
        SignedUrl(url=f"https://{FAKE_HOST}/diegesis-music/audio/track_a.mp3?n=1", expires_at=_AT),
        SignedUrl(
            url=f"https://{FAKE_HOST}/diegesis-music/audio/track_a.mp3?n=2",
            expires_at=_AT + timedelta(seconds=1),
        ),
    ]
    storage = FakeObjectStorage(signed=given)

    assert storage.sign_get_url("audio/track_a.mp3") == given[0]
    assert storage.sign_get_url("audio/track_a.mp3") == given[1]
    # 준 주소를 다 쓰면 조용히 되풀이하지 않고 실패한다.
    with pytest.raises(AssertionError):
        storage.sign_get_url("audio/track_a.mp3")


def _find(storage: FakeObjectStorage) -> object:
    return storage.find_missing_keys(["audio/track_a.mp3"])


def _sign(storage: FakeObjectStorage) -> object:
    return storage.sign_get_url("audio/track_a.mp3")


@pytest.mark.parametrize("call", [_find, _sign], ids=["find_missing_keys", "sign_get_url"])
def test_fake_object_storage_raises_the_given_error_from_both_after_recording_the_call(
    call: Callable[[FakeObjectStorage], object],
) -> None:
    error = ObjectStorageError("저장소에 닿지 못했다")
    # 키를 가지고 있어도 error가 있으면 답하지 않고 던진다. "모두 있음"으로 답하면 안 된다.
    storage = FakeObjectStorage(["audio/track_a.mp3"], error=error)

    with pytest.raises(ObjectStorageError) as caught:
        call(storage)

    assert caught.value is error
    assert len(storage.calls) == 1
    assert storage.threads == [threading.get_ident()]


def test_fake_object_storage_records_into_the_given_calls_list() -> None:
    # 다른 가짜가 먼저 남긴 호출이 있는 목록을 넘기면, 그 목록 뒤에 이어서 남긴다. 위치 알림의
    # service 테스트가 이것으로 서명과 선곡 기록의 저장의 앞뒤를 한 목록에서 본다.
    shared: list[tuple[object, ...]] = [("find_embedding_model_id", "m4")]
    storage = FakeObjectStorage(["audio/track_a.mp3"], calls=shared)

    storage.sign_get_url("audio/track_a.mp3")
    storage.find_missing_keys(["audio/track_b.mp3"])

    assert storage.calls is shared
    assert shared == [
        ("find_embedding_model_id", "m4"),
        ("sign_get_url", "audio/track_a.mp3"),
        ("find_missing_keys", ("audio/track_b.mp3",)),
    ]


def test_fake_object_storage_without_calls_starts_its_own_empty_list() -> None:
    first = FakeObjectStorage()
    second = FakeObjectStorage()

    first.sign_get_url("audio/track_a.mp3")

    assert first.calls == [("sign_get_url", "audio/track_a.mp3")]
    assert second.calls == []
    assert first.calls is not second.calls


def test_fake_object_storage_fails_only_the_given_sign_call_after_recording_it() -> None:
    error = ObjectStorageError("저장소에 닿지 못했다")
    storage = FakeObjectStorage(["audio/track_a.mp3"], sign_error_at=(2, error))

    first = storage.sign_get_url("audio/track_a.mp3")
    with pytest.raises(ObjectStorageError) as caught:
        storage.sign_get_url("audio/track_b.mp3")
    third = storage.sign_get_url("audio/track_c.mp3")

    # 둘째 호출만 받은 예외 그대로 던진다. 첫째와 셋째는 평소처럼 서로 다른 주소를 준다.
    assert caught.value is error
    assert first.url != third.url
    assert urlsplit(third.url).path.endswith("/audio/track_c.mp3")
    assert first.expires_at == third.expires_at
    # 실패한 호출도 남는다. 음원을 확인하는 기능은 이 인자와 상관없이 답한다.
    assert storage.calls == [
        ("sign_get_url", "audio/track_a.mp3"),
        ("sign_get_url", "audio/track_b.mp3"),
        ("sign_get_url", "audio/track_c.mp3"),
    ]
    assert storage.find_missing_keys(["audio/track_a.mp3", "audio/track_b.mp3"]) == [
        "audio/track_b.mp3"
    ]
    assert len(storage.threads) == 4


def test_fake_object_storage_fails_the_given_sign_call_also_with_given_urls() -> None:
    given = [
        SignedUrl(url=f"https://{FAKE_HOST}/diegesis-music/audio/track_a.mp3?n=1", expires_at=_AT),
        SignedUrl(url=f"https://{FAKE_HOST}/diegesis-music/audio/track_a.mp3?n=2", expires_at=_AT),
        SignedUrl(url=f"https://{FAKE_HOST}/diegesis-music/audio/track_b.mp3?n=3", expires_at=_AT),
    ]
    error = ObjectStorageError("저장소에 닿지 못했다")
    storage = FakeObjectStorage(signed=given, sign_error_at=(1, error))

    with pytest.raises(ObjectStorageError) as caught:
        storage.sign_get_url("audio/track_a.mp3")

    # 실패한 호출이 순번 하나를 쓰므로, 다음 호출은 둘째 주소를 받는다.
    assert caught.value is error
    assert storage.sign_get_url("audio/track_a.mp3") == given[1]
    assert storage.sign_get_url("audio/track_b.mp3") == given[2]
    assert len(storage.calls) == 3


async def test_fake_object_storage_records_the_thread_of_each_call() -> None:
    storage = FakeObjectStorage(["audio/track_a.mp3"])

    def sign_in_worker() -> int:
        storage.sign_get_url("audio/track_a.mp3")
        return threading.get_ident()

    storage.find_missing_keys(["audio/track_a.mp3"])
    worker = await asyncio.to_thread(sign_in_worker)

    assert worker != threading.get_ident()
    assert storage.threads == [threading.get_ident(), worker]


# --- normal_tracks, old_tracks, sized_tracks ---------------------------------------------


def assert_well_formed(track: TrackToStore, models: dict[str, int]) -> None:
    """저장할 수 있는 곡이다. 음원 키는 audio/<곡 ID>.mp3이고, 구간의 ID는 곡 안에서 겹치지 않으며,
    구간은 곡 안에 있고 길이가 0보다 크며, 구간마다 models의 모델이 하나씩 그 차원의 벡터를 가진다.
    """
    assert track.storage_key == f"audio/{track.id}.mp3"
    assert track.duration_ms > 0
    assert len({segment.external_id for segment in track.segments}) == len(track.segments)
    for segment in track.segments:
        assert 0 <= segment.start_ms < segment.end_ms <= track.duration_ms
        assert {name: len(values) for name, values in segment.embeddings.items()} == models


def segment_ranges(track: TrackToStore) -> list[tuple[str, int, int]]:
    return [(segment.external_id, segment.start_ms, segment.end_ms) for segment in track.segments]


def test_normal_tracks_are_the_three_tracks_of_the_testcase_header() -> None:
    track_a, track_b, track_c = normal_tracks()

    assert [
        (
            track.id,
            track.title,
            track.artist,
            track.duration_ms,
            track.license,
            track.attribution,
            track.storage_key,
        )
        for track in (track_a, track_b, track_c)
    ] == [
        (
            "track_a",
            "Quiet Streets",
            "Example Artist",
            180000,
            "CC-BY-4.0",
            "Quiet Streets by Example Artist, CC BY 4.0",
            "audio/track_a.mp3",
        ),
        (
            "track_b",
            "Moonlight Sonata",
            "Example Pianist",
            240000,
            "CC-PDM-1.0",
            "Moonlight Sonata, performed by Example Pianist",
            "audio/track_b.mp3",
        ),
        (
            "track_c",
            "Empty Room",
            "Example Artist",
            60000,
            "CC0-1.0",
            "Empty Room by Example Artist",
            "audio/track_c.mp3",
        ),
    ]
    for track in (track_a, track_b, track_c):
        assert_well_formed(track, {"muq-mulan": 512})
    assert segment_ranges(track_a) == [("a1", 0, 40000), ("a2", 40000, 95000)]
    assert segment_ranges(track_b) == [("b1", 10000, 70000)]
    # track_c에는 구간이 없다. 구간이 없는 곡의 버전을 보는 케이스가 이 곡을 쓴다.
    assert track_c.segments == ()


def test_normal_tracks_carry_the_labels_of_a2_only_and_a_different_vector_per_segment() -> None:
    track_a, track_b, _ = normal_tracks()
    a1, a2 = track_a.segments
    [b1] = track_b.segments

    assert (a2.valence, a2.arousal, a2.tags, a2.gems) == (
        0.25,
        -0.5,
        ("calm", "soft"),
        ("peacefulness",),
    )
    for segment in (a1, b1):
        assert (segment.valence, segment.arousal, segment.tags, segment.gems) == (None,) * 4
    vectors = [tuple(segment.embeddings["muq-mulan"]) for segment in (a1, a2, b1)]
    assert len(set(vectors)) == 3
    # 길이가 1인 벡터다. 저장소는 정규화하지 않는다(ADR-045).
    assert all(abs(math.fsum(value * value for value in vector) - 1) < 1e-5 for vector in vectors)


def test_old_tracks_hold_the_draft_of_track_a_with_three_segments() -> None:
    [old] = old_tracks()
    normal_a = normal_tracks()[0]

    assert_well_formed(old, {"muq-mulan": 512})
    assert (old.id, old.title, old.duration_ms) == ("track_a", "Quiet Streets (draft)", 170000)
    # 제목과 길이 말고는 정상 묶음의 track_a와 같다.
    assert (old.artist, old.license, old.attribution, old.storage_key) == (
        normal_a.artist,
        normal_a.license,
        normal_a.attribution,
        normal_a.storage_key,
    )
    assert segment_ranges(old) == [
        ("old1", 0, 30000),
        ("old2", 30000, 60000),
        ("old3", 100000, 170000),
    ]
    for segment in old.segments:
        assert (segment.valence, segment.arousal, segment.tags, segment.gems) == (None,) * 4
    old_vectors = {tuple(segment.embeddings["muq-mulan"]) for segment in old.segments}
    normal_vectors = {tuple(segment.embeddings["muq-mulan"]) for segment in normal_a.segments}
    assert len(old_vectors) == 3
    assert old_vectors.isdisjoint(normal_vectors)


def test_track_helpers_return_new_objects_on_every_call() -> None:
    # 한 테스트가 받은 곡의 벡터를 고쳐도 다음에 받는 곡은 그대로여야 한다.
    for make in (normal_tracks, old_tracks):
        first, second = make(), make()
        assert first == second
        first_vectors = first[0].segments[0].embeddings
        second_vectors = second[0].segments[0].embeddings
        assert first_vectors is not second_vectors
        assert first_vectors["muq-mulan"] is not second_vectors["muq-mulan"]


@pytest.mark.parametrize(
    ("track_count", "segment_count", "per_track"),
    [
        (5, 0, [0, 0, 0, 0, 0]),
        (3, 3, [1, 1, 1]),
        (3, 7, [3, 2, 2]),
        (200, 2000, [10] * 200),
    ],
)
def test_sized_tracks_have_the_given_numbers_of_tracks_and_segments(
    track_count: int, segment_count: int, per_track: list[int]
) -> None:
    tracks = sized_tracks(
        track_count=track_count, segment_count=segment_count, model=("extra-model", 4)
    )

    # 곡 ID는 t1부터 차례로 붙는다(TC-5.1.13). 음원 키는 곡 ID를 따른다.
    assert [track.id for track in tracks] == [f"t{n}" for n in range(1, track_count + 1)]
    assert [len(track.segments) for track in tracks] == per_track
    for track in tracks:
        assert_well_formed(track, {"extra-model": 4})
    assert len({track.storage_key for track in tracks}) == track_count
    vectors = {
        tuple(segment.embeddings["extra-model"]) for track in tracks for segment in track.segments
    }
    assert len(vectors) == segment_count


def test_sized_tracks_use_the_given_model_for_every_vector() -> None:
    tracks = sized_tracks(track_count=2, segment_count=4, model=("muq-mulan", 512))

    assert [
        {name: len(values) for name, values in segment.embeddings.items()}
        for track in tracks
        for segment in track.segments
    ] == [{"muq-mulan": 512}] * 4


@pytest.mark.integration
async def test_save_tracks_and_commit_stores_each_call_in_its_own_committed_transaction(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    # 저장한 것이 다른 연결에서 보여야 커밋한 것이다. 저장소가 돌려준 목록을 그대로 돌려준다.
    assert await save_tracks_and_commit(db_session_factory, old_tracks()) == [
        SavedTrackVersion(id="track_a", version_no=1, is_new=True)
    ]
    assert await save_tracks_and_commit(db_session_factory, normal_tracks()) == [
        SavedTrackVersion(id="track_a", version_no=2, is_new=False),
        SavedTrackVersion(id="track_b", version_no=1, is_new=True),
        SavedTrackVersion(id="track_c", version_no=1, is_new=True),
    ]

    async with db_engine.connect() as connection:
        versions = (
            await connection.execute(
                text(
                    "SELECT track_id, version_no, is_current FROM track_versions "
                    "ORDER BY track_id, version_no"
                )
            )
        ).all()
        created = (
            await connection.execute(text("SELECT id, created_at FROM tracks ORDER BY id"))
        ).all()
    assert [tuple(row) for row in versions] == [
        ("track_a", 1, False),
        ("track_a", 2, True),
        ("track_b", 1, True),
        ("track_c", 1, True),
    ]
    # 따로 부른 저장은 트랜잭션이 따로이므로 created_at이 다르다.
    assert created[0].created_at < created[1].created_at == created[2].created_at


# --- FakeTrackInspector -------------------------------------------------------------------


def inspected(
    track_id: str, versions: tuple[tuple[int, bool, int], ...], *, title: str = "제목"
) -> InspectedTrack:
    """곡 ID와 버전의 (번호, 최신인가, 구간 수) 말고는 같은 곡."""
    return InspectedTrack(
        id=track_id,
        title=title,
        artist="견본 아티스트",
        duration_ms=180000,
        license="CC-BY-4.0",
        attribution="견본 아티스트, CC BY 4.0",
        storage_key=f"audio/{track_id}.mp3",
        is_excluded=track_id == "excluded",
        created_at=_AT,
        updated_at=_AT + timedelta(days=1),
        versions=tuple(
            InspectedTrackVersionEntry(
                version_no=no, is_current=current, created_at=_AT, segment_count=count
            )
            for no, current, count in versions
        ),
    )


def version(track_id: str, version_no: int) -> InspectedTrackVersion:
    """구간이 없는 버전."""
    return InspectedTrackVersion(
        track_id=track_id,
        version_no=version_no,
        is_current=True,
        created_at=_AT,
        segment_count=0,
        embedding_models=(),
        segments=(),
    )


async def test_fake_track_inspector_without_values_answers_empty_and_records_calls() -> None:
    inspector = FakeTrackInspector()

    page = await inspector.inspect_tracks(limit=50, offset=0, sort="id", query=None)
    track = await inspector.inspect_track("track_a")
    found = await inspector.inspect_track_version("track_a", 1)

    assert page == InspectedTrackPage(total_count=0, tracks=())
    assert track is None
    assert found is None
    assert inspector.calls == [
        ("inspect_tracks", 50, 0, "id", None),
        ("inspect_track", "track_a"),
        ("inspect_track_version", "track_a", 1),
    ]


async def test_fake_track_inspector_lists_the_tracks_in_the_given_order_without_paging() -> None:
    # 가짜는 정렬하거나 찾거나 자르지 않는다. 받은 인자는 기록만 한다.
    zeta = inspected("zeta", ((3, True, 4), (2, False, 9), (1, False, 1)), title="Zeta")
    alpha = inspected("alpha", ((1, True, 0),), title="Alpha")
    excluded = inspected("excluded", ((2, False, 5), (1, True, 2)))
    inspector = FakeTrackInspector([zeta, alpha, excluded])

    page = await inspector.inspect_tracks(limit=1, offset=5, sort="recent", query="zzz")

    assert page == InspectedTrackPage(
        total_count=3,
        tracks=(
            InspectedTrackEntry(
                id="zeta",
                title="Zeta",
                artist="견본 아티스트",
                duration_ms=180000,
                license="CC-BY-4.0",
                is_excluded=False,
                current_version_no=3,
                version_count=3,
                segment_count=4,
                created_at=_AT,
                updated_at=_AT + timedelta(days=1),
            ),
            InspectedTrackEntry(
                id="alpha",
                title="Alpha",
                artist="견본 아티스트",
                duration_ms=180000,
                license="CC-BY-4.0",
                is_excluded=False,
                current_version_no=1,
                version_count=1,
                segment_count=0,
                created_at=_AT,
                updated_at=_AT + timedelta(days=1),
            ),
            # 최신 버전이 번호가 가장 큰 버전이 아니어도, 최신 버전의 번호와 구간 수를 담는다.
            InspectedTrackEntry(
                id="excluded",
                title="제목",
                artist="견본 아티스트",
                duration_ms=180000,
                license="CC-BY-4.0",
                is_excluded=True,
                current_version_no=1,
                version_count=2,
                segment_count=2,
                created_at=_AT,
                updated_at=_AT + timedelta(days=1),
            ),
        ),
    )
    assert inspector.calls == [("inspect_tracks", 1, 5, "recent", "zzz")]


async def test_fake_track_inspector_returns_the_given_page_whatever_the_arguments() -> None:
    page = InspectedTrackPage(total_count=1250, tracks=())
    track_a = inspected("track_a", ((1, True, 1),))
    inspector = FakeTrackInspector([track_a], page=page)

    first = await inspector.inspect_tracks(limit=50, offset=0, sort="id", query=None)
    second = await inspector.inspect_tracks(limit=2, offset=1000, sort="recent", query="q")

    assert first is page
    assert second is page
    # page가 있어도 곡 하나는 tracks에서 답한다.
    assert await inspector.inspect_track("track_a") is track_a
    assert inspector.calls == [
        ("inspect_tracks", 50, 0, "id", None),
        ("inspect_tracks", 2, 1000, "recent", "q"),
        ("inspect_track", "track_a"),
    ]


@pytest.mark.parametrize(
    "versions",
    [(), ((2, True, 1), (1, True, 1)), ((2, False, 1), (1, False, 1))],
    ids=["no-version", "two-current", "no-current"],
)
async def test_fake_track_inspector_refuses_to_list_a_track_without_one_current_version(
    versions: tuple[tuple[int, bool, int], ...],
) -> None:
    inspector = FakeTrackInspector([inspected("broken", versions)])

    with pytest.raises(ValueError, match="broken"):
        await inspector.inspect_tracks(limit=50, offset=0, sort="id", query=None)


async def test_fake_track_inspector_returns_the_given_track_object_or_none() -> None:
    track_a = inspected("track_a", ((1, True, 1),))
    track_b = inspected("track_b", ((1, True, 1),))
    inspector = FakeTrackInspector([track_a, track_b])

    assert await inspector.inspect_track("track_b") is track_b
    assert await inspector.inspect_track("track_a") is track_a
    assert await inspector.inspect_track("Track_A") is None
    assert await inspector.inspect_track("\x00") is None
    assert inspector.calls == [
        ("inspect_track", "track_b"),
        ("inspect_track", "track_a"),
        ("inspect_track", "Track_A"),
        ("inspect_track", "\x00"),
    ]


async def test_fake_track_inspector_returns_the_version_matching_both_id_and_number() -> None:
    # 곡과 버전은 따로 넘겨받는다. tracks가 없어도 versions로 답한다.
    a1, a2, b1 = version("track_a", 1), version("track_a", 2), version("track_b", 1)
    inspector = FakeTrackInspector(versions=[a2, a1, b1])

    assert await inspector.inspect_track_version("track_a", 1) is a1
    assert await inspector.inspect_track_version("track_a", 2) is a2
    assert await inspector.inspect_track_version("track_b", 1) is b1
    assert await inspector.inspect_track_version("track_b", 2) is None
    assert await inspector.inspect_track_version("track_c", 1) is None
    assert await inspector.inspect_track("track_a") is None
    assert inspector.calls == [
        ("inspect_track_version", "track_a", 1),
        ("inspect_track_version", "track_a", 2),
        ("inspect_track_version", "track_b", 1),
        ("inspect_track_version", "track_b", 2),
        ("inspect_track_version", "track_c", 1),
        ("inspect_track", "track_a"),
    ]


async def test_fake_track_inspector_follows_tracks_replaced_during_a_test() -> None:
    first = inspected("track_a", ((1, True, 1),), title="처음")
    inspector = FakeTrackInspector([first])
    renamed = inspected("track_a", ((1, True, 1),), title="바뀐 제목")

    inspector.tracks = (renamed,)

    assert await inspector.inspect_track("track_a") is renamed


# --- inspected_tracks, inspected_track_versions -----------------------------------------


def test_inspected_tracks_are_the_three_tracks_after_the_old_and_the_normal_bundle() -> None:
    track_a, track_b, track_c = inspected_tracks()
    stored = {track.id: track for track in normal_tracks()}

    # 곡 정보는 정상 묶음(마지막으로 적재한 묶음)의 값이다.
    for track in (track_a, track_b, track_c):
        source = stored[track.id]
        assert (
            track.title,
            track.artist,
            track.duration_ms,
            track.license,
            track.attribution,
            track.storage_key,
            track.is_excluded,
        ) == (
            source.title,
            source.artist,
            source.duration_ms,
            source.license,
            source.attribution,
            source.storage_key,
            False,
        )
    # track_a는 옛 묶음 때 처음 적재했고, 정상 묶음 때 다시 적재했다.
    assert (track_a.created_at, track_a.updated_at) == (
        INSPECTED_FIRST_LOADED_AT,
        INSPECTED_LAST_LOADED_AT,
    )
    assert track_a.versions == (
        InspectedTrackVersionEntry(
            version_no=2, is_current=True, created_at=INSPECTED_LAST_LOADED_AT, segment_count=2
        ),
        InspectedTrackVersionEntry(
            version_no=1, is_current=False, created_at=INSPECTED_FIRST_LOADED_AT, segment_count=3
        ),
    )
    for track, count in ((track_b, 1), (track_c, 0)):
        assert (track.created_at, track.updated_at) == (
            INSPECTED_LAST_LOADED_AT,
            INSPECTED_LAST_LOADED_AT,
        )
        assert track.versions == (
            InspectedTrackVersionEntry(
                version_no=1,
                is_current=True,
                created_at=INSPECTED_LAST_LOADED_AT,
                segment_count=count,
            ),
        )
    assert INSPECTED_FIRST_LOADED_AT < INSPECTED_LAST_LOADED_AT
    assert INSPECTED_FIRST_LOADED_AT.utcoffset() == timedelta(0)


def segments_of(track: TrackToStore) -> list[InspectedSegment]:
    """저장한 곡의 구간을 조회의 구간으로 바꾼 것. 벡터의 값 대신 모델 이름만 담는다."""
    return [
        InspectedSegment(
            external_id=segment.external_id,
            start_ms=segment.start_ms,
            end_ms=segment.end_ms,
            valence=segment.valence,
            arousal=segment.arousal,
            tags=segment.tags,
            gems=segment.gems,
            embedding_models=tuple(sorted(segment.embeddings)),
        )
        for segment in track.segments
    ]


def test_inspected_track_versions_hold_the_segments_of_each_stored_version() -> None:
    a2, a1, b1, c1 = inspected_track_versions()
    new_a, new_b, new_c = normal_tracks()
    (old_a,) = old_tracks()

    expected = [
        (a2, "track_a", 2, True, INSPECTED_LAST_LOADED_AT, new_a),
        (a1, "track_a", 1, False, INSPECTED_FIRST_LOADED_AT, old_a),
        (b1, "track_b", 1, True, INSPECTED_LAST_LOADED_AT, new_b),
        (c1, "track_c", 1, True, INSPECTED_LAST_LOADED_AT, new_c),
    ]
    for found, track_id, version_no, is_current, created_at, source in expected:
        assert (found.track_id, found.version_no, found.is_current, found.created_at) == (
            track_id,
            version_no,
            is_current,
            created_at,
        )
        assert list(found.segments) == segments_of(source)
        assert found.segment_count == len(source.segments)
        expected_models = (
            (InspectedSegmentModel(name="muq-mulan", dim=512, segment_count=len(source.segments)),)
            if source.segments
            else ()
        )
        assert found.embedding_models == expected_models
    # a2의 평가 라벨은 정상 묶음의 값이고, 나머지 구간은 라벨이 없다.
    assert (a2.segments[1].valence, a2.segments[1].tags) == (0.25, ("calm", "soft"))
    assert (a2.segments[0].valence, a2.segments[0].tags) == (None, None)


def test_inspected_tracks_and_versions_agree_with_each_other() -> None:
    versions = {(v.track_id, v.version_no): v for v in inspected_track_versions()}

    for track in inspected_tracks():
        for entry in track.versions:
            found = versions.pop((track.id, entry.version_no))
            assert (entry.is_current, entry.created_at, entry.segment_count) == (
                found.is_current,
                found.created_at,
                found.segment_count,
            )
    assert versions == {}


def test_inspected_helpers_return_equal_values_on_every_call() -> None:
    assert inspected_tracks() == inspected_tracks()
    assert inspected_track_versions() == inspected_track_versions()
