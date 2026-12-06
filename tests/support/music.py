"""음악의 테스트가 함께 쓰는 도우미.

- FakeMusicStore, FakeObjectStorage: MusicStore와 ObjectStorage 포트(app/core/ports.py)의 가짜.
  데이터베이스와 네트워크에 닿지 않고, 불린 기능과 받은 인자를 calls에 부른 순서대로 남긴다.

적재 service, 적재 경로, 관리자용 곡 조회의 테스트가 이 도우미를 쓴다. 도우미가 지키는 약속은
tests/support/test_music.py가 본다. 가짜에 쓰는 계정 ID는 예시 값이다. 실제 계정 ID를 적지 않는다.
"""

import threading
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from app.core.ports import (
    EmbeddingModelInfo,
    LoadedTrack,
    SavedTrackVersion,
    SignedUrl,
    TrackToStore,
)
from tests.support.bundles import SEEDED_MODELS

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
