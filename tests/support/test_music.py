"""음악의 테스트 도우미(tests/support/music.py)가 지키는 약속의 테스트.

적재 service, 적재 경로, 관리자용 곡 조회의 테스트는 FakeMusicStore와 FakeObjectStorage가 남긴
기록으로 "음원을 확인했다", "저장을 부탁했다", "저장소에 요청하지 않았다"를 판정하고, 가짜가 돌려준
값으로 "저장소가 돌려준 순서와 값을 그대로 썼다"를 판정한다. 가짜가 포트의 약속(app/core/ports.py의
MusicStore, ObjectStorage)과 다르게 답하거나 기록을 빠뜨리면, 그 테스트들이 틀린 구현을 통과시킨다.
"""

import asyncio
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast
from urllib.parse import urlsplit

import pytest

from app.core.ports import (
    EmbeddingModelInfo,
    LoadedTrack,
    ObjectStorageError,
    SavedTrackVersion,
    SegmentToStore,
    SignedUrl,
    TrackToStore,
)
from tests.support.music import FakeMusicStore, FakeObjectStorage

FAKE_HOST = "0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com"
_AT = datetime(2026, 12, 6, 7, 0, 0, tzinfo=UTC)


def track(track_id: str) -> TrackToStore:
    """곡 ID 말고는 같은 곡. 음원 키는 audio/<곡 ID>.mp3이고 구간이 하나 있다."""
    return TrackToStore(
        id=track_id,
        title=f"{track_id} 제목",
        artist="견본 아티스트",
        duration_ms=180000,
        license="CC BY 4.0",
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


async def test_fake_object_storage_records_the_thread_of_each_call() -> None:
    storage = FakeObjectStorage(["audio/track_a.mp3"])

    def sign_in_worker() -> int:
        storage.sign_get_url("audio/track_a.mp3")
        return threading.get_ident()

    storage.find_missing_keys(["audio/track_a.mp3"])
    worker = await asyncio.to_thread(sign_in_worker)

    assert worker != threading.get_ident()
    assert storage.threads == [threading.get_ident(), worker]
