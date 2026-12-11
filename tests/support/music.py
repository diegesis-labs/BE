"""음악의 테스트가 함께 쓰는 도우미.

- FakeMusicStore, FakeObjectStorage, FakeTrackInspector: MusicStore, ObjectStorage, TrackInspector
  포트(app/core/ports.py)의 가짜. 데이터베이스와 네트워크에 닿지 않고, 불린 기능과 받은 인자를
  calls에 부른 순서대로 남긴다.
- normal_tracks(), old_tracks(): docs/backlog/epic-5/testcase.md 머리의 "정상 묶음"과 "옛 묶음"의
  곡을 저장할 수 있는 TrackToStore로 만든다. 부를 때마다 새 객체를 돌려준다.
- sized_tracks(): 곡과 구간의 수를 정해 만든 곡들. 저장이 보내는 문장의 수가 묶음의 크기에 따라
  늘지 않는지 볼 때 쓴다(TC-5.1.14).
- save_tracks_and_commit(): 새 세션에서 곡들을 MusicRepository.save_track_versions로 저장하고
  커밋한다.
- inspected_tracks(), inspected_track_versions(): 옛 묶음과 정상 묶음을 차례로 올린 상태를
  TrackInspector가 돌려줄 레코드로 만든다. FakeTrackInspector에 넘겨 관리자용 곡 조회의 service와
  경로를 시험한다.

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
    TrackSort,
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
    - sign_error_at: (n, 예외)이면 n번째(1부터 센다) sign_get_url만 호출을 기록한 뒤 그 예외를
      던지고, 다른 호출은 평소대로 답한다. 실패한 호출도 순번을 하나 쓴다. 여러 구간을 차례로
      서명하다 중간에 실패하는 경우를 흉내 낸다. 없으면 지금처럼 실패하지 않는다.
    - calls: 불린 기능과 받은 인자를 부른 순서대로 남긴다. ("find_missing_keys", keys)와
      ("sign_get_url", key)의 모양이며, 받은 목록은 튜플로 바꿔 남긴다. 생성자에 목록을 넘기면 그
      목록에 남기고, 넘기지 않으면 새 목록이다. 다른 가짜와 같은 목록을 넘기면 가짜들에 걸친 호출의
      순서를 한 목록에서 볼 수 있다.
    - threads: 기능이 불린 스레드의 식별자(threading.get_ident())를 부른 순서대로 남긴다. service가
      저장소를 이벤트 루프의 스레드가 아닌 곳에서 부르는지를 이것으로 본다.
    """

    def __init__(
        self,
        keys: Iterable[str] = (),
        *,
        error: Exception | None = None,
        signed: Sequence[SignedUrl] | None = None,
        sign_error_at: tuple[int, ObjectStorageError] | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.keys: set[str] = set(keys)
        self.error = error
        self.signed: list[SignedUrl] | None = None if signed is None else list(signed)
        self.sign_error_at = sign_error_at
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls
        self.threads: list[int] = []
        self._signed_count = 0

    def find_missing_keys(self, keys: Sequence[str]) -> list[str]:
        self._record(("find_missing_keys", tuple(keys)))
        return [key for key in keys if key not in self.keys]

    def sign_get_url(self, key: str) -> SignedUrl:
        self._record(("sign_get_url", key))
        self._signed_count += 1
        if self.sign_error_at is not None and self._signed_count == self.sign_error_at[0]:
            raise self.sign_error_at[1]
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


class FakeTrackInspector:
    """TrackInspector의 가짜. 넘겨받은 값으로 답하고, 불린 내용을 calls에 기록한다.

    - tracks: inspect_track이 답하는 곡. 테스트 중간에 새 튜플로 바꿔도 된다.
    - versions: inspect_track_version이 답하는 버전. track_id와 version_no가 모두 같은 것을
      돌려준다.
    - page: 있으면 inspect_tracks가 받은 인자와 상관없이 이것을 돌려준다. 없으면 tracks의 순서대로
      InspectedTrackEntry를 만들어, total_count가 tracks의 수인 쪽을 돌려준다. 항목의
      current_version_no와 segment_count는 그 곡의 versions 가운데 is_current인 버전의 번호와
      구간 수이고, version_count는 versions의 길이다. is_current인 버전이 하나가 아니면 그 곡으로
      항목을 만들 수 없으므로 ValueError를 올린다. 가짜는 정렬하거나 찾거나 limit과 offset으로
      자르지 않는다. 받은 인자를 calls에 기록할 뿐이다.
    - calls: 불린 메서드와 받은 인자를 부른 순서대로 남긴다. ("inspect_tracks", limit, offset,
      sort, query), ("inspect_track", track_id), ("inspect_track_version", track_id, version_no)의
      모양이다. "불리지 않았다"는 calls == []로 확인한다.

    inspect_track과 inspect_track_version은 넘겨받은 객체를 그대로 돌려준다. 그래서 테스트는
    돌려받은 값이 가짜가 돌려준 바로 그 값인지를 `is`로 볼 수 있다. 없으면 None이다. 곡과 버전은
    따로 넘겨받으며 서로에게서 만들어 내지 않는다.
    """

    def __init__(
        self,
        tracks: Sequence[InspectedTrack] = (),
        versions: Sequence[InspectedTrackVersion] = (),
        *,
        page: InspectedTrackPage | None = None,
    ) -> None:
        self.tracks: tuple[InspectedTrack, ...] = tuple(tracks)
        self.versions: tuple[InspectedTrackVersion, ...] = tuple(versions)
        self.page = page
        self.calls: list[tuple[object, ...]] = []

    async def inspect_tracks(
        self, *, limit: int, offset: int, sort: TrackSort, query: str | None
    ) -> InspectedTrackPage:
        self.calls.append(("inspect_tracks", limit, offset, sort, query))
        if self.page is not None:
            return self.page
        entries = tuple(_track_entry(track) for track in self.tracks)
        return InspectedTrackPage(total_count=len(entries), tracks=entries)

    async def inspect_track(self, track_id: str) -> InspectedTrack | None:
        self.calls.append(("inspect_track", track_id))
        return next((track for track in self.tracks if track.id == track_id), None)

    async def inspect_track_version(
        self, track_id: str, version_no: int
    ) -> InspectedTrackVersion | None:
        self.calls.append(("inspect_track_version", track_id, version_no))
        return next(
            (
                version
                for version in self.versions
                if version.track_id == track_id and version.version_no == version_no
            ),
            None,
        )


def _track_entry(track: InspectedTrack) -> InspectedTrackEntry:
    """곡 하나의 목록 항목. is_current인 버전이 하나가 아니면 ValueError를 올린다."""
    current = [version for version in track.versions if version.is_current]
    if len(current) != 1:
        raise ValueError(f"{track.id}에 is_current인 버전이 {len(current)}개다. 하나여야 한다.")
    return InspectedTrackEntry(
        id=track.id,
        title=track.title,
        artist=track.artist,
        duration_ms=track.duration_ms,
        license=track.license,
        is_excluded=track.is_excluded,
        current_version_no=current[0].version_no,
        version_count=len(track.versions),
        segment_count=current[0].segment_count,
        created_at=track.created_at,
        updated_at=track.updated_at,
    )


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
            license="CC-BY-4.0",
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
            license="CC-PDM-1.0",
            attribution="Moonlight Sonata, performed by Example Pianist",
            storage_key="audio/track_b.mp3",
            segments=(_segment("b1", 10000, 70000, seed=7201),),
        ),
        TrackToStore(
            id="track_c",
            title="Empty Room",
            artist="Example Artist",
            duration_ms=60000,
            license="CC0-1.0",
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
            license="CC-BY-4.0",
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
                license="CC-BY-4.0",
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


# --- 조회한 곡 (옛 묶음과 정상 묶음을 차례로 올린 상태) -------------------------------------

# 옛 묶음과 정상 묶음을 적재한 시각. 시간대가 UTC다.
INSPECTED_FIRST_LOADED_AT = datetime(2026, 12, 10, 2, 14, 7, tzinfo=UTC)
INSPECTED_LAST_LOADED_AT = datetime(2026, 12, 12, 5, 12, 33, tzinfo=UTC)


def inspected_tracks() -> tuple[InspectedTrack, ...]:
    """옛 묶음과 정상 묶음을 차례로 올린 뒤 inspect_track이 돌려줄 곡 셋(track_a, track_b, track_c).

    - 곡 정보는 정상 묶음(normal_tracks())의 값이고, is_excluded는 모두 거짓이다.
    - track_a는 옛 묶음 때(INSPECTED_FIRST_LOADED_AT) 처음 적재했고 정상 묶음 때
      (INSPECTED_LAST_LOADED_AT) 다시 적재했다. 버전은 (2, 최신, 구간 2), (1, 최신 아님, 구간 3)의
      순서다.
    - track_b와 track_c는 정상 묶음 때 처음 적재했고, 버전 1 하나(구간 1과 0)를 가진다.
    """
    first, last = INSPECTED_FIRST_LOADED_AT, INSPECTED_LAST_LOADED_AT
    created = {"track_a": first, "track_b": last, "track_c": last}
    versions = {
        "track_a": (
            InspectedTrackVersionEntry(
                version_no=2, is_current=True, created_at=last, segment_count=2
            ),
            InspectedTrackVersionEntry(
                version_no=1, is_current=False, created_at=first, segment_count=3
            ),
        ),
        "track_b": (
            InspectedTrackVersionEntry(
                version_no=1, is_current=True, created_at=last, segment_count=1
            ),
        ),
        "track_c": (
            InspectedTrackVersionEntry(
                version_no=1, is_current=True, created_at=last, segment_count=0
            ),
        ),
    }
    return tuple(
        InspectedTrack(
            id=track.id,
            title=track.title,
            artist=track.artist,
            duration_ms=track.duration_ms,
            license=track.license,
            attribution=track.attribution,
            storage_key=track.storage_key,
            is_excluded=False,
            created_at=created[track.id],
            updated_at=last,
            versions=versions[track.id],
        )
        for track in normal_tracks()
    )


def _inspected_version(
    track: TrackToStore, *, version_no: int, is_current: bool, created_at: datetime
) -> InspectedTrackVersion:
    """저장한 곡 하나의 구간으로 만든 버전. 벡터의 값 대신 모델의 이름과 구간 수만 담는다."""
    segments = tuple(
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
        for segment in sorted(track.segments, key=lambda s: (s.start_ms, s.external_id))
    )
    dims = {
        name: len(vector)
        for segment in track.segments
        for name, vector in segment.embeddings.items()
    }
    models = tuple(
        InspectedSegmentModel(
            name=name,
            dim=dim,
            segment_count=sum(1 for segment in track.segments if name in segment.embeddings),
        )
        for name, dim in sorted(dims.items())
    )
    return InspectedTrackVersion(
        track_id=track.id,
        version_no=version_no,
        is_current=is_current,
        created_at=created_at,
        segment_count=len(segments),
        embedding_models=models,
        segments=segments,
    )


def inspected_track_versions() -> tuple[InspectedTrackVersion, ...]:
    """옛 묶음과 정상 묶음을 차례로 올린 뒤 inspect_track_version이 돌려줄 버전 넷.

    순서는 track_a의 버전 2(정상 묶음의 a1, a2), track_a의 버전 1(옛 묶음의 old1, old2, old3),
    track_b의 버전 1(b1), track_c의 버전 1(구간 없음)이다. 모델은 muq-mulan(512) 하나이며, 구간이
    없는 버전은 모델도 없다.
    """
    first, last = INSPECTED_FIRST_LOADED_AT, INSPECTED_LAST_LOADED_AT
    new_a, new_b, new_c = normal_tracks()
    (old_a,) = old_tracks()
    return (
        _inspected_version(new_a, version_no=2, is_current=True, created_at=last),
        _inspected_version(old_a, version_no=1, is_current=False, created_at=first),
        _inspected_version(new_b, version_no=1, is_current=True, created_at=last),
        _inspected_version(new_c, version_no=1, is_current=True, created_at=last),
    )
