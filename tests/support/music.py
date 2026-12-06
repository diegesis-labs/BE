"""음악의 테스트가 함께 쓰는 도우미.

- FakeMusicStore, FakeObjectStorage: MusicStore와 ObjectStorage 포트(app/core/ports.py)의 가짜.
  데이터베이스와 네트워크에 닿지 않고, 불린 기능과 받은 인자를 calls에 부른 순서대로 남긴다.
- normal_tracks(), old_tracks(): docs/backlog/epic-5/testcase.md 머리의 "정상 묶음"과 "옛 묶음"의
  곡을 저장할 수 있는 TrackToStore로 만든다. 부를 때마다 새 객체를 돌려준다.
- sized_tracks(): 곡과 구간의 수를 정해 만든 곡들. 저장이 보내는 문장의 수가 묶음의 크기에 따라
  늘지 않는지 볼 때 쓴다(TC-5.1.14).
- save_tracks_and_commit(): 새 세션에서 곡들을 MusicRepository.save_track_versions로 저장하고
  커밋한다.

적재 service, 적재 경로, 음악 저장소, 관리자용 곡 조회의 테스트가 이 도우미를 쓴다. 도우미가 지키는
약속은 tests/support/test_music.py가 본다. 가짜에 쓰는 계정 ID는 예시 값이다. 실제 계정 ID를 적지
않는다.
"""

import threading
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.ports import (
    EmbeddingModelInfo,
    LoadedTrack,
    SavedTrackVersion,
    SegmentToStore,
    SignedUrl,
    TrackToStore,
)
from app.music.repository import MusicRepository
from tests.support.bundles import SEEDED_MODELS, unit_vector

# FakeObjectStorage가 만드는 서명된 주소의 호스트와 버킷, 만료 시각.
FAKE_STORAGE_HOST = "0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com"
FAKE_STORAGE_BUCKET = "diegesis-music"
FAKE_SIGNED_EXPIRES_AT = datetime(2026, 12, 6, 7, 0, 0, tzinfo=UTC)


class FakeMusicStore:
    """MusicStore의 가짜. 데이터베이스에 닿지 않는다.

    - models: list_embedding_models가 돌려주는 모델. 처음에는 마이그레이션이 넣은 두 모델이다.
      테스트 중간에 바꾸면 다음 호출부터 바뀐 목록을 돌려준다. 호출마다 새 목록으로 돌려주므로,
      돌려받은 목록을 고쳐도 가짜의 목록은 바뀌지 않는다.
    - loaded: 이미 적재된 곡. find_loaded_tracks는 이 가운데 ID나 음원 키가 받은 목록에 든 곡을 이
      순서로, 곡마다 한 번씩 돌려준다. 테스트 중간에 바꿔도 된다.
    - saved: 있으면 save_track_versions가 받은 곡과 상관없이 이것을 돌려준다. 없으면 받은 곡을 곡
      ID의 오름차순으로, 버전 1이고 처음 적재한 곡으로 돌려준다.
    - save_error: 있으면 save_track_versions가 호출을 기록한 뒤 그 예외를 던진다.
    - calls: 불린 기능과 받은 인자를 부른 순서대로 남긴다. 받은 목록은 튜플로 바꿔 남긴다.
      ("list_embedding_models",), ("find_loaded_tracks", track_ids, storage_keys),
      ("save_track_versions", tracks)의 모양이다. 예외를 던진 호출도 남는다.
    """

    def __init__(
        self,
        *,
        models: Sequence[EmbeddingModelInfo] = SEEDED_MODELS,
        loaded: Sequence[LoadedTrack] = (),
        saved: Sequence[SavedTrackVersion] | None = None,
        save_error: Exception | None = None,
    ) -> None:
        self.models: list[EmbeddingModelInfo] = list(models)
        self.loaded: list[LoadedTrack] = list(loaded)
        self.saved: list[SavedTrackVersion] | None = None if saved is None else list(saved)
        self.save_error = save_error
        self.calls: list[tuple[object, ...]] = []

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        self.calls.append(("list_embedding_models",))
        return list(self.models)

    async def find_loaded_tracks(
        self, *, track_ids: Sequence[str], storage_keys: Sequence[str]
    ) -> list[LoadedTrack]:
        self.calls.append(("find_loaded_tracks", tuple(track_ids), tuple(storage_keys)))
        ids = set(track_ids)
        keys = set(storage_keys)
        return [track for track in self.loaded if track.id in ids or track.storage_key in keys]

    async def save_track_versions(self, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]:
        self.calls.append(("save_track_versions", tuple(tracks)))
        if self.save_error is not None:
            raise self.save_error
        if self.saved is not None:
            return list(self.saved)
        return [
            SavedTrackVersion(id=track_id, version_no=1, is_new=True)
            for track_id in sorted(track.id for track in tracks)
        ]


class FakeObjectStorage:
    """ObjectStorage의 가짜. 네트워크에 닿지 않는다.

    - keys: 저장소가 가지고 있는 키. find_missing_keys는 받은 키 가운데 여기에 없는 것을 받은
      순서대로 돌려준다. 테스트 중간에 더하고 빼도 된다.
    - signed: 있으면 sign_get_url이 부를 때마다 이 목록에서 차례로 하나씩 돌려준다. 다 쓴 뒤에
      부르면 AssertionError로 실패한다. 없으면 부를 때마다 키와 순번이 든 다른 주소와
      FAKE_SIGNED_EXPIRES_AT을 돌려준다. 주소의 모양은
      https://<FAKE_STORAGE_HOST>/<FAKE_STORAGE_BUCKET>/<키>?X-Amz-Signature=fake-signature-<순번>
      이고, 순번은 1부터 센다.
    - error: 있으면 두 기능 모두 호출을 기록한 뒤 그 예외를 던진다. 저장소에 닿지 못한 경우를
      흉내 낸다.
    - calls: 불린 기능과 받은 인자를 부른 순서대로 남긴다. ("find_missing_keys", keys)와
      ("sign_get_url", key)의 모양이며, 받은 목록은 튜플로 바꿔 남긴다.
    - threads: 기능이 불린 스레드의 식별자(threading.get_ident())를 부른 순서대로 남긴다. service가
      저장소를 이벤트 루프의 스레드가 아닌 곳에서 부르는지를 이것으로 본다.
    """

    def __init__(
        self,
        keys: Iterable[str] = (),
        *,
        error: Exception | None = None,
        signed: Sequence[SignedUrl] | None = None,
    ) -> None:
        self.keys: set[str] = set(keys)
        self.error = error
        self.signed: list[SignedUrl] | None = None if signed is None else list(signed)
        self.calls: list[tuple[object, ...]] = []
        self.threads: list[int] = []
        self._signed_count = 0

    def find_missing_keys(self, keys: Sequence[str]) -> list[str]:
        self._record(("find_missing_keys", tuple(keys)))
        return [key for key in keys if key not in self.keys]

    def sign_get_url(self, key: str) -> SignedUrl:
        self._record(("sign_get_url", key))
        self._signed_count += 1
        if self.signed is not None:
            assert self._signed_count <= len(self.signed), (
                f"signed에 준 주소 {len(self.signed)}개를 다 썼다"
            )
            return self.signed[self._signed_count - 1]
        return SignedUrl(
            url=(
                f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{key}"
                f"?X-Amz-Signature=fake-signature-{self._signed_count}"
            ),
            expires_at=FAKE_SIGNED_EXPIRES_AT,
        )

    def _record(self, call: tuple[object, ...]) -> None:
        """호출과 그 스레드를 남기고, error가 있으면 던진다."""
        self.calls.append(call)
        self.threads.append(threading.get_ident())
        if self.error is not None:
            raise self.error


# --- 저장할 곡 ---------------------------------------------------------------------------


def _segment(
    external_id: str,
    start_ms: int,
    end_ms: int,
    *,
    seed: int,
    model: tuple[str, int] = ("muq-mulan", 512),
) -> SegmentToStore:
    """평가 라벨이 없고, model의 벡터 하나를 가진 구간. 벡터의 값은 seed마다 다르다."""
    name, dim = model
    return SegmentToStore(
        external_id=external_id,
        start_ms=start_ms,
        end_ms=end_ms,
        valence=None,
        arousal=None,
        tags=None,
        gems=None,
        embeddings={name: unit_vector(dim, seed=seed)},
    )


def normal_tracks() -> tuple[TrackToStore, ...]:
    """testcase.md 머리의 "정상 묶음"의 곡 셋(track_a, track_b, track_c). 부를 때마다 새 객체다.

    - track_a는 구간 a1(0~40000)과 a2(40000~95000)를, track_b는 b1(10000~70000)을 가지고, track_c는
      구간이 없다.
    - a2만 평가 라벨을 모두 담는다. 벡터는 구간마다 muq-mulan(512) 하나이며 값은 구간마다 다르다.
    - 음원 키는 audio/<곡 ID>.mp3다.
    """
    return (
        TrackToStore(
            id="track_a",
            title="Quiet Streets",
            artist="Example Artist",
            duration_ms=180000,
            license="CC BY 4.0",
            attribution="Quiet Streets by Example Artist, CC BY 4.0",
            storage_key="audio/track_a.mp3",
            segments=(
                _segment("a1", 0, 40000, seed=7101),
                SegmentToStore(
                    external_id="a2",
                    start_ms=40000,
                    end_ms=95000,
                    valence=0.25,
                    arousal=-0.5,
                    tags=("calm", "soft"),
                    gems=("peacefulness",),
                    embeddings={"muq-mulan": unit_vector(512, seed=7102)},
                ),
            ),
        ),
        TrackToStore(
            id="track_b",
            title="Moonlight Sonata",
            artist="Example Pianist",
            duration_ms=240000,
            license="Public Domain",
            attribution="Moonlight Sonata, performed by Example Pianist",
            storage_key="audio/track_b.mp3",
            segments=(_segment("b1", 10000, 70000, seed=7201),),
        ),
        TrackToStore(
            id="track_c",
            title="Empty Room",
            artist="Example Artist",
            duration_ms=60000,
            license="CC0 1.0",
            attribution="Empty Room by Example Artist",
            storage_key="audio/track_c.mp3",
            segments=(),
        ),
    )


def old_tracks() -> tuple[TrackToStore, ...]:
    """testcase.md 머리의 "옛 묶음"의 곡 하나(track_a). 정상 묶음보다 먼저 저장한다.

    제목이 `Quiet Streets (draft)`이고 길이가 170000이며, 나머지 곡 정보는 정상 묶음의 track_a와
    같다. 구간은 old1(0~30000), old2(30000~60000), old3(100000~170000)이고 평가 라벨이 없으며,
    벡터는 muq-mulan 하나다. 벡터의 값은 정상 묶음의 것과 모두 다르다.
    """
    return (
        TrackToStore(
            id="track_a",
            title="Quiet Streets (draft)",
            artist="Example Artist",
            duration_ms=170000,
            license="CC BY 4.0",
            attribution="Quiet Streets by Example Artist, CC BY 4.0",
            storage_key="audio/track_a.mp3",
            segments=(
                _segment("old1", 0, 30000, seed=7301),
                _segment("old2", 30000, 60000, seed=7302),
                _segment("old3", 100000, 170000, seed=7303),
            ),
        ),
    )


def sized_tracks(
    *, track_count: int, segment_count: int, model: tuple[str, int]
) -> tuple[TrackToStore, ...]:
    """곡 track_count개와 구간 segment_count개를 가진 곡들.

    - 곡 ID는 t1부터 차례로 붙고, 음원 키는 audio/<곡 ID>.mp3다.
    - 구간은 곡마다 같은 수로 나누고, 나머지는 앞의 곡부터 하나씩 더 준다. 곡 안의 구간은
      1초씩 이어지며, 곡의 길이는 그 구간들을 담는다(구간이 없으면 1초).
    - 벡터는 구간마다 model(이름, 차원)의 벡터 하나이며, 값은 구간마다 다르다.
    """
    per_track, remainder = divmod(segment_count, track_count)
    tracks: list[TrackToStore] = []
    serial = 0
    for no in range(1, track_count + 1):
        count = per_track + (1 if no <= remainder else 0)
        segments: list[SegmentToStore] = []
        for position in range(count):
            segments.append(
                _segment(
                    f"s{position + 1}",
                    position * 1000,
                    (position + 1) * 1000,
                    seed=80000 + serial,
                    model=model,
                )
            )
            serial += 1
        tracks.append(
            TrackToStore(
                id=f"t{no}",
                title=f"t{no}의 제목",
                artist="견본 아티스트",
                duration_ms=max(count, 1) * 1000,
                license="CC BY 4.0",
                attribution=f"t{no}의 제목, 견본 아티스트, CC BY 4.0",
                storage_key=f"audio/t{no}.mp3",
                segments=tuple(segments),
            )
        )
    return tuple(tracks)


async def save_tracks_and_commit(
    session_factory: async_sessionmaker[AsyncSession], tracks: Sequence[TrackToStore]
) -> list[SavedTrackVersion]:
    """새 세션에서 곡들을 저장하고 커밋한 뒤, 저장소가 돌려준 새 버전의 목록을 그대로 돌려준다.

    저장(MusicRepository.save_track_versions)은 커밋하지 않으므로 이 도우미가 커밋한다. 세션마다
    트랜잭션이 따로이므로, 따로 부른 두 저장에서 처음 넣은 곡의 created_at은 서로 다르다.
    """
    async with session_factory() as session:
        result = await MusicRepository(session).save_track_versions(tracks)
        await session.commit()
    return result
