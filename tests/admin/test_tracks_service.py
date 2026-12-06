"""관리자용 곡 조회 service(app/admin/tracks_service.py)의 테스트(E5 S5.6, TC-5.6.1).

가짜 TrackInspector와 가짜 ObjectStorage(tests/support/music.py)를 끼우고, 가짜 저장소가 답할
값은 같은 파일의 inspected_tracks()와 inspected_track_versions()다. 데이터베이스와 네트워크를 쓰지
않는다.

- service는 저장소가 돌려준 값을 그대로 돌려준다. 그래서 돌려받은 값이 가짜가 돌려준 바로 그
  객체인지(`is`)와, 따로 만든 기대값과 통째로 같은지(`==`)를 함께 본다.
- 저장소가 None을 돌려주면 NOT_FOUND(404)를 올린다. None을 그대로 돌려주면 pytest.raises가, 다른
  예외로 끝나면 그 예외가 실패를 낸다.
- 서명된 주소는 곡 하나를 조회할 때만, 곡을 찾은 뒤에, 요청할 때마다 새로 발급한다(ADR-063). 그래서
  없는 곡, 버전, 목록에서는 가짜 ObjectStorage의 calls가 비어 있어야 하고, 같은 곡을 두 번 조회하면
  두 번 불려야 한다.
- ObjectStorage가 던진 예외는 그대로 올라온다. 주소 없이 곡만 돌려주지 않는다(ADR-064).
"""

import logging
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.admin.tracks_service import TrackInspectionService, TrackWithAudio
from app.core.ports import (
    InspectedTrackEntry,
    InspectedTrackPage,
    ObjectStorageError,
    SignedUrl,
    TrackSort,
)
from tests.admin.test_books_service import assert_not_found, forbidden_imports, imported_names
from tests.support.music import (
    FAKE_SIGNED_EXPIRES_AT,
    FAKE_STORAGE_BUCKET,
    FAKE_STORAGE_HOST,
    FakeObjectStorage,
    FakeTrackInspector,
    inspected_track_versions,
    inspected_tracks,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = REPO_ROOT / "app" / "admin" / "tracks_service.py"


def full_inspector() -> FakeTrackInspector:
    """testcase.md 머리의 옛 묶음과 정상 묶음을 차례로 올린 상태를 답하는 가짜 저장소."""
    return FakeTrackInspector(inspected_tracks(), inspected_track_versions())


def service_with(
    inspector: FakeTrackInspector, storage: FakeObjectStorage | None = None
) -> tuple[TrackInspectionService, FakeObjectStorage]:
    """두 가짜를 끼운 service와, 끼운 가짜 ObjectStorage."""
    used = FakeObjectStorage() if storage is None else storage
    return TrackInspectionService(inspector=inspector, storage=used), used


def signed(no: int) -> SignedUrl:
    """순번마다 주소와 만료 시각이 다른 서명된 주소. 예시 계정 ID만 쓴다."""
    return SignedUrl(
        url=(
            f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/audio/track_a.mp3"
            f"?X-Amz-Signature=issued-{no}"
        ),
        expires_at=datetime(2026, 12, 12, 6, no, 0, tzinfo=UTC),
    )


# --- list_tracks --------------------------------------------------------------------------


async def test_list_tracks_returns_the_page_the_inspector_returned() -> None:
    page = InspectedTrackPage(total_count=1250, tracks=())
    inspector = FakeTrackInspector(inspected_tracks(), page=page)
    service, storage = service_with(inspector)

    result = await service.list_tracks(limit=50, offset=0, sort="id", query=None)

    assert result is page
    assert inspector.calls == [("inspect_tracks", 50, 0, "id", None)]
    assert storage.calls == []


async def test_list_tracks_returns_entries_of_the_inspector_in_its_order() -> None:
    # 저장소의 순서가 곡 ID의 순서와 다르다. service가 정렬하거나 거르면 실패한다.
    track_a, track_b, track_c = inspected_tracks()
    inspector = FakeTrackInspector([track_c, track_a, track_b])
    service, storage = service_with(inspector)

    result = await service.list_tracks(limit=2, offset=0, sort="recent", query="quiet")

    assert result == InspectedTrackPage(
        total_count=3,
        tracks=(
            InspectedTrackEntry(
                id="track_c",
                title="Empty Room",
                artist="Example Artist",
                duration_ms=60000,
                license="CC0 1.0",
                is_excluded=False,
                current_version_no=1,
                version_count=1,
                segment_count=0,
                created_at=track_c.created_at,
                updated_at=track_c.updated_at,
            ),
            InspectedTrackEntry(
                id="track_a",
                title="Quiet Streets",
                artist="Example Artist",
                duration_ms=180000,
                license="CC BY 4.0",
                is_excluded=False,
                current_version_no=2,
                version_count=2,
                segment_count=2,
                created_at=track_a.created_at,
                updated_at=track_a.updated_at,
            ),
            InspectedTrackEntry(
                id="track_b",
                title="Moonlight Sonata",
                artist="Example Pianist",
                duration_ms=240000,
                license="Public Domain",
                is_excluded=False,
                current_version_no=1,
                version_count=1,
                segment_count=1,
                created_at=track_b.created_at,
                updated_at=track_b.updated_at,
            ),
        ),
    )
    assert inspector.calls == [("inspect_tracks", 2, 0, "recent", "quiet")]
    assert storage.calls == []


# service는 limit, offset, q의 형식을 검사하지 않고 받은 값을 그대로 저장소에 넘긴다. 요청의 형식은
# 경로가 검사하고, 데이터베이스가 담을 수 없는 값은 저장소가 빈 목록으로 알린다.
@pytest.mark.parametrize(
    ("limit", "offset", "sort", "query"),
    [
        (50, 0, "id", None),
        (1, 7, "recent", "Quiet Streets"),
        (200, 3, "id", "  quiet  "),
        (0, -1, "recent", ""),
        (1000, 2**64, "id", "\x00"),
        (3, 2, "recent", "100%_\\"),
    ],
)
async def test_list_tracks_passes_the_arguments_as_they_are(
    limit: int, offset: int, sort: TrackSort, query: str | None
) -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    await service.list_tracks(limit=limit, offset=offset, sort=sort, query=query)

    assert inspector.calls == [("inspect_tracks", limit, offset, sort, query)]
    assert storage.calls == []


async def test_list_tracks_does_not_sign_even_when_the_audio_storage_fails() -> None:
    # 목록은 ObjectStorage를 부르지 않으므로, 음원 저장소를 쓸 수 없어도 동작한다(ADR-064).
    inspector = full_inspector()
    service, storage = service_with(
        inspector, FakeObjectStorage(error=ObjectStorageError("unreachable"))
    )

    result = await service.list_tracks(limit=50, offset=0, sort="id", query=None)

    assert [track.id for track in result.tracks] == ["track_a", "track_b", "track_c"]
    assert storage.calls == []


# --- TC-5.6.1 get_track -------------------------------------------------------------------


async def test_get_track_returns_the_track_with_the_url_signed_for_its_storage_key() -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    result = await service.get_track("track_a")

    assert isinstance(result, TrackWithAudio)
    assert result.track is inspector.tracks[0]
    assert result.track == inspected_tracks()[0]
    assert result.audio == SignedUrl(
        url=(
            f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/audio/track_a.mp3"
            "?X-Amz-Signature=fake-signature-1"
        ),
        expires_at=FAKE_SIGNED_EXPIRES_AT,
    )
    assert inspector.calls == [("inspect_track", "track_a")]
    assert storage.calls == [("sign_get_url", "audio/track_a.mp3")]


async def test_get_track_returns_the_url_and_expiry_the_storage_issued_as_they_are() -> None:
    inspector = full_inspector()
    issued = signed(1)
    service, storage = service_with(inspector, FakeObjectStorage(signed=[issued]))

    result = await service.get_track("track_a")

    assert result == TrackWithAudio(track=inspector.tracks[0], audio=issued)
    assert result.audio is issued
    assert storage.calls == [("sign_get_url", "audio/track_a.mp3")]


async def test_get_track_signs_the_stored_key_not_one_made_from_the_track_id() -> None:
    # 음원 키는 곡 ID에서 만들지 않고 저장소가 돌려준 storage_key를 쓴다. 곡을 찾기 전에 곡 ID로
    # 키를 지어 발급하면 실패한다.
    track_a = replace(inspected_tracks()[0], storage_key="audio/quiet-streets-master.mp3")
    inspector = FakeTrackInspector([track_a])
    service, storage = service_with(inspector)

    result = await service.get_track("track_a")

    assert result.track is track_a
    assert storage.calls == [("sign_get_url", "audio/quiet-streets-master.mp3")]
    assert result.audio.url.startswith(
        f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/audio/quiet-streets-master.mp3?"
    )


async def test_get_track_signs_the_key_of_each_requested_track() -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    track_b = await service.get_track("track_b")
    track_c = await service.get_track("track_c")

    assert track_b.track is inspector.tracks[1]
    assert track_c.track is inspector.tracks[2]
    assert storage.calls == [
        ("sign_get_url", "audio/track_b.mp3"),
        ("sign_get_url", "audio/track_c.mp3"),
    ]
    assert "/audio/track_b.mp3?" in track_b.audio.url
    assert "/audio/track_c.mp3?" in track_c.audio.url


async def test_get_track_signs_a_new_url_on_every_request() -> None:
    # 같은 service로 같은 곡을 두 번 조회한다. 발급한 주소를 담아 두었다가 다시 쓰면 가짜가 한 번만
    # 불리고 두 결과의 주소가 같아 실패한다(API.md 4.7절, ADR-063).
    inspector = full_inspector()
    first_issued, second_issued = signed(1), signed(2)
    service, storage = service_with(
        inspector, FakeObjectStorage(signed=[first_issued, second_issued])
    )

    first = await service.get_track("track_a")
    second = await service.get_track("track_a")

    assert first.audio is first_issued
    assert second.audio is second_issued
    assert first.audio.url != second.audio.url
    assert first.audio.expires_at != second.audio.expires_at
    assert storage.calls == [
        ("sign_get_url", "audio/track_a.mp3"),
        ("sign_get_url", "audio/track_a.mp3"),
    ]
    assert inspector.calls == [("inspect_track", "track_a"), ("inspect_track", "track_a")]


async def test_get_track_reads_the_track_again_on_every_request() -> None:
    # 곡도 담아 두지 않는다. 두 조회 사이에 저장소의 곡이 바뀌면 둘째 조회는 바뀐 곡을 돌려준다.
    inspector = full_inspector()
    service, _ = service_with(inspector)

    first = await service.get_track("track_a")
    renamed = replace(inspector.tracks[0], title="Quiet Streets (remastered)")
    inspector.tracks = (renamed, *inspector.tracks[1:])
    second = await service.get_track("track_a")

    assert first.track.title == "Quiet Streets"
    assert second.track is renamed


# 형식에 맞지 않는 곡 ID도 저장소에 그대로 넘기고, 저장소가 없다고 하면 404다(ADR-054). 없는 곡에는
# 서명된 주소를 발급하지 않는다.
@pytest.mark.parametrize("track_id", ["no_such_track", "Track A", "track_A", "\x00", ""])
async def test_get_track_raises_not_found_without_signing_when_there_is_no_such_track(
    track_id: str,
) -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    await assert_not_found(service.get_track(track_id))

    assert inspector.calls == [("inspect_track", track_id)]
    assert storage.calls == []


async def test_get_track_looks_the_track_up_before_touching_the_audio_storage() -> None:
    # 저장소를 쓸 수 없는 상태에서 없는 곡을 조회한다. 곡을 찾기 전에 발급하면 NOT_FOUND가 아니라
    # ObjectStorageError가 올라와 실패한다.
    inspector = full_inspector()
    service, storage = service_with(
        inspector, FakeObjectStorage(error=ObjectStorageError("unreachable"))
    )

    await assert_not_found(service.get_track("no_such_track"))

    assert storage.calls == []


@pytest.mark.parametrize(
    "error",
    [ObjectStorageError("음원 저장소에 닿지 못했다"), RuntimeError("예상하지 못한 실패")],
    ids=["ObjectStorageError", "RuntimeError"],
)
async def test_get_track_raises_the_error_of_the_audio_storage_as_it_is(error: Exception) -> None:
    # 주소를 발급하지 못하면 곡만 돌려주지 않는다. 공통 에러 처리가 500으로 응답한다(ADR-064).
    inspector = full_inspector()
    service, storage = service_with(inspector, FakeObjectStorage(error=error))

    with pytest.raises(type(error)) as exc_info:
        await service.get_track("track_a")

    assert exc_info.value is error
    assert inspector.calls == [("inspect_track", "track_a")]
    assert storage.calls == [("sign_get_url", "audio/track_a.mp3")]


async def test_get_track_does_not_log_the_signed_url(caplog: pytest.LogCaptureFixture) -> None:
    # 서명된 주소의 쿼리를 로그에 남기지 않는다(E5 "못 박을 것").
    inspector = full_inspector()
    service, _ = service_with(inspector)
    caplog.set_level(logging.DEBUG)

    result = await service.get_track("track_a")

    assert "X-Amz-Signature" not in caplog.text
    assert result.audio.url not in caplog.text


# --- TC-5.6.1 get_version -----------------------------------------------------------------


async def test_get_version_returns_the_version_the_inspector_returned_without_signing() -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    version = await service.get_version("track_a", 2)

    assert version is inspector.versions[0]
    assert version == inspected_track_versions()[0]
    assert inspector.calls == [("inspect_track_version", "track_a", 2)]
    assert storage.calls == []


async def test_get_version_reads_the_given_old_version_not_the_latest() -> None:
    # 버전 1은 최신이 아니다. 번호를 넘기지 않고 최신을 읽으면 버전 2가 나와 실패한다.
    inspector = full_inspector()
    service, storage = service_with(inspector)

    version = await service.get_version("track_a", 1)

    assert version is inspector.versions[1]
    assert version.is_current is False
    assert [segment.external_id for segment in version.segments] == ["old1", "old2", "old3"]
    assert storage.calls == []


async def test_get_version_passes_track_id_and_version_no_to_the_inspector() -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    first = await service.get_version("track_a", 1)
    other = await service.get_version("track_b", 1)
    empty = await service.get_version("track_c", 1)

    assert [(v.track_id, v.version_no) for v in (first, other, empty)] == [
        ("track_a", 1),
        ("track_b", 1),
        ("track_c", 1),
    ]
    # 구간이 없는 버전도 None이 아니라 그 버전이다.
    assert empty.segments == ()
    assert empty.embedding_models == ()
    assert inspector.calls == [
        ("inspect_track_version", "track_a", 1),
        ("inspect_track_version", "track_b", 1),
        ("inspect_track_version", "track_c", 1),
    ]
    assert storage.calls == []


async def test_get_version_returns_segment_labels_as_they_are() -> None:
    # 없는 라벨은 None 그대로다. service가 빈 목록이나 0으로 바꾸면 실패한다.
    inspector = full_inspector()
    service, _ = service_with(inspector)

    version = await service.get_version("track_a", 2)

    a1, a2 = version.segments
    assert (a1.valence, a1.arousal, a1.tags, a1.gems) == (None, None, None, None)
    assert (a2.valence, a2.arousal, a2.tags, a2.gems) == (
        0.25,
        -0.5,
        ("calm", "soft"),
        ("peacefulness",),
    )


async def test_get_version_does_not_sign_even_when_the_audio_storage_fails() -> None:
    inspector = full_inspector()
    service, storage = service_with(
        inspector, FakeObjectStorage(error=ObjectStorageError("unreachable"))
    )

    version = await service.get_version("track_a", 2)

    assert version is inspector.versions[0]
    assert storage.calls == []


# 범위 밖의 번호와 형식에 맞지 않는 곡 ID도 저장소에 그대로 넘기고, 저장소가 없다고 하면
# 404다(ADR-054).
@pytest.mark.parametrize(
    ("track_id", "version_no"),
    [
        ("track_a", 3),
        ("track_a", 0),
        ("track_a", -1),
        ("track_a", 2147483648),
        ("track_a", 99999999999999999999),
        ("track_b", 2),
        ("no_such_track", 1),
        ("\x00", 1),
    ],
)
async def test_get_version_raises_not_found_when_inspector_has_no_such_version(
    track_id: str, version_no: int
) -> None:
    inspector = full_inspector()
    service, storage = service_with(inspector)

    await assert_not_found(service.get_version(track_id, version_no))

    assert inspector.calls == [("inspect_track_version", track_id, version_no)]
    assert storage.calls == []


# --- 의존 방향 (ADR-066, TC-5.6.10의 service 부분) -------------------------------------------

# 음원 저장소와 통신하는 도구. app/ 안에서는 app/adapters/storage.py만 import한다(ADR-062).
STORAGE_TOOLS = frozenset({"boto3", "botocore", "httpx"})


def test_service_imports_only_core_from_app_and_no_storage_or_framework() -> None:
    # app/에서 가져오는 것은 app.core뿐이다. SQLAlchemy, app/music/(저장소의 구현체), app/books/,
    # app/adapters/(R2 어댑터)를 가져오면 forbidden_imports에 걸린다.
    source = SERVICE_PATH.read_text(encoding="utf-8")
    names = imported_names(source)

    assert forbidden_imports(source) == set()
    assert {name for name in names if name.split(".")[0] in STORAGE_TOOLS} == set()
    # 전제: 검사할 import가 실제로 있다. 두 포트를 app/core/에서 가져온다.
    assert {"app.core.ports.TrackInspector", "app.core.ports.ObjectStorage"} <= names


def test_service_does_not_know_the_name_of_the_audio_storage_technology() -> None:
    """service는 ObjectStorage 포트에만 기대며 R2나 boto3라는 이름을 모른다(ADR-066)."""
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert re.search(r"\bR2\b", source, flags=re.IGNORECASE) is None
    assert re.search(r"boto", source, flags=re.IGNORECASE) is None
    assert re.search(r"cloudflare", source, flags=re.IGNORECASE) is None
