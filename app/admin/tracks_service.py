"""관리자용 적재된 음악 조회의 규칙(E5 S5.6). 경로의 형식과 동작 순서는 docs/API.md 4.12절에 있다.

곡의 목록, 곡 하나와 그 버전의 목록, 버전 하나의 구간을 TrackInspector로 읽어 돌려준다. 저장소가
없다고 알리면 NOT_FOUND(404)를 올린다. 곡 하나를 조회할 때에는 ObjectStorage로 그 곡의 음원 키에
서명된 주소를 발급해 함께 돌려준다.

지키는 것:

- 포트 TrackInspector와 ObjectStorage에만 기댄다. app/에서는 app/core/만 import하며, SQLAlchemy,
  FastAPI, app/music/, app/books/, app/adapters/를 모른다. 가짜 저장소로 데이터베이스와 네트워크
  없이 시험하기 위해서다(ADR-066). 묶음 적재의 service와 책 조회의 service와는 따로 둔다.
- 서명된 주소는 get_track만 발급하며, 곡을 찾은 뒤에 그 곡의 storage_key로 발급한다. 없는 곡에는
  발급하지 않는다. 목록과 버전은 ObjectStorage를 부르지 않으므로, 음원 저장소의 설정값이 비어
  있어도 동작한다(ADR-063, ADR-064).
- 요청할 때마다 새로 발급한다. 발급한 주소를 담아 두지 않는다. 주소는 만료되기 때문이다(API.md
  4.7절).
- ObjectStorage가 던진 예외는 잡지 않고 그대로 올린다. 주소 없이 곡만 돌려주지 않으며, 공통 에러
  처리가 500 INTERNAL_ERROR로 응답한다(ADR-064).
- sign_get_url은 네트워크에 요청하지 않는 계산이므로 이벤트 루프에서 바로 부른다.
- 저장소가 돌려준 값을 바꾸지 않고 그대로 돌려준다. 순서와 없는 평가 라벨을 None으로 두는 것은
  저장소의 약속이다.
- limit, offset, sort, query의 형식과 track_id의 형식, version_no의 범위를 검사하지 않는다. 요청의
  형식은 경로가 검사하고, 형식에 맞지 않는 ID와 범위 밖의 번호는 저장소가 None으로 알린다
  (ADR-054).
- 서명된 주소를 로그에 남기지 않는다.
"""

from dataclasses import dataclass

from app.core.errors import NOT_FOUND
from app.core.ports import (
    InspectedTrack,
    InspectedTrackPage,
    InspectedTrackVersion,
    ObjectStorage,
    SignedUrl,
    TrackInspector,
    TrackSort,
)


@dataclass(frozen=True)
class TrackWithAudio:
    """곡 하나와, 그 곡의 음원을 받는 서명된 주소와 그 만료 시각."""

    track: InspectedTrack
    audio: SignedUrl


class TrackInspectionService:
    def __init__(self, *, inspector: TrackInspector, storage: ObjectStorage) -> None:
        self._inspector = inspector
        self._storage = storage

    async def list_tracks(
        self, *, limit: int, offset: int, sort: TrackSort, query: str | None
    ) -> InspectedTrackPage:
        """찾을 말에 맞는 곡의 한 쪽과 그 전체의 수. 서명된 주소는 발급하지 않는다."""
        return await self._inspector.inspect_tracks(
            limit=limit, offset=offset, sort=sort, query=query
        )

    async def get_track(self, track_id: str) -> TrackWithAudio:
        """곡 하나의 정보와 버전의 목록, 그리고 새로 발급한 서명된 음원 주소.

        그런 곡이 없으면 주소를 발급하지 않고 NOT_FOUND를 올린다. ObjectStorage가 던진 예외는
        그대로 올라간다.
        """
        track = await self._inspector.inspect_track(track_id)
        if track is None:
            raise NOT_FOUND.error()
        return TrackWithAudio(track=track, audio=self._storage.sign_get_url(track.storage_key))

    async def get_version(self, track_id: str, version_no: int) -> InspectedTrackVersion:
        """버전 하나와 그 버전의 구간. 그런 곡이나 그 곡에 version_no의 버전이 없으면 NOT_FOUND."""
        version = await self._inspector.inspect_track_version(track_id, version_no)
        if version is None:
            raise NOT_FOUND.error()
        return version
