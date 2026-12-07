"""묶음 적재 경로가 음악 묶음을 받는 통합 테스트.

docs/backlog/epic-5/testcase.md의 TC-5.4.11 ~ TC-5.4.22를 확인한다. 계약은 docs/API.md 4.9절이다.

- 앱은 create_app()으로 만들고, 묶음 읽기(ZipBundleReader), 음악 저장(MusicRepository),
  트랜잭션(DbSession)은 실제의 것을 쓴다. 묶음은 tests/support/music_bundles.py의
  music_to_zip_bytes()로 만든 zip이다.
- 음원 저장소(ObjectStorage)만 가짜(FakeObjectStorage)로 바꾼다. set_object_storage_factory에 가짜를
  돌려주는 함수를 넣는다. 실제 R2에는 요청하지 않는다(ADR-064). TC-5.4.22만 가짜로 바꾸지 않고,
  R2의 값이 없는 설정으로 create_app()이 넣는 구현체를 쓴다.
- 로그인 상태, 업로드, SQL은 tests/admin/test_router_integration.py의 도우미를 쓴다. 준비와 확인은
  앱과 다른 엔진으로 한다. 경로가 저장한 것을 경로나 repository로 다시 읽으면 둘이 함께 틀려도
  초록이기 때문이다.
- 응답의 본문은 키까지 정확히 견준다. TC-5.4.11, TC-5.4.13, TC-5.4.16의 실제 응답은 문서의
  스키마에도 대어 본다(TC-5.4.23).
"""

import math
import os
import socket
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.storage import R2ObjectStorage
from app.admin.router import get_bundle_reader
from app.core.config import Settings, get_settings
from app.core.database import DbSession
from app.core.ports import (
    EmbeddingModelInfo,
    LoadedTrack,
    ObjectStorage,
    ObjectStorageError,
    SavedTrackVersion,
    TrackToStore,
)
from app.core.storage import set_object_storage_factory
from app.main import create_app
from app.music.repository import MusicRepository, get_music_repository
from tests.admin.test_router_integration import (
    EVIL_ORIGIN,
    LEFT,
    NO_ROWS,
    NORMAL_BUNDLE_ROWS,
    READER,
    add_admin_login,
    add_login,
    assert_bundle_invalid,
    execute,
    row_counts,
    success,
    upload,
)
from tests.support.bundles import FakeBundleReader, normal_bundle, to_zip_bytes
from tests.support.music import FakeObjectStorage
from tests.support.music_bundles import (
    MusicBundleDraft,
    music_to_read_bundle,
    music_to_zip_bytes,
    normal_audio_keys,
    normal_music_bundle,
    old_music_bundle,
    segment_vector_file_name,
)
from tests.support.openapi import conforms_to_documented_error, mismatches, operation
from tests.support.openapi import response_schema as schema_of_response
from tests.support.settings import TEST_FRONTEND_URL

pytestmark = pytest.mark.integration

BUNDLES_PATH = "/api/admin/bundles"
OPENAPI_PATH = "/api/openapi.json"
MUSIC_ZIP_NAME = "music.zip"
MUQ_VECTOR_FILE = segment_vector_file_name("muq-mulan")
TRACKS_FILE = "tracks.jsonl"
SEGMENTS_FILE = "segments.jsonl"

# embedding_models를 뺀, 곡을 저장하면 행이 생기는 음악 영역의 네 테이블.
MUSIC_TABLES = ("tracks", "track_versions", "track_segments", "segment_embeddings")
NO_MUSIC_ROWS = dict.fromkeys(MUSIC_TABLES, 0)
NORMAL_MUSIC_ROWS = dict.fromkeys(MUSIC_TABLES, 3)

# 정상 묶음의 곡과 음원 키. 묶음의 줄 순서이며, 곡 ID의 오름차순이기도 하다.
NORMAL_TRACK_KEYS = {
    "track_a": "audio/track_a.mp3",
    "track_b": "audio/track_b.mp3",
    "track_c": "audio/track_c.mp3",
}
# 계정 ID는 예시 값이다. 실제 계정 ID를 적지 않는다.
EXAMPLE_ACCOUNT_ID = "0123456789abcdef0123456789abcdef"


# --- SQL ----------------------------------------------------------------------


def music_row_counts(url: str) -> dict[str, int]:
    return {
        table: execute(url, f"SELECT count(*) AS n FROM {table}")[0]["n"] for table in MUSIC_TABLES
    }


def current_versions(url: str) -> list[tuple[str, int]]:
    """is_current인 버전. (곡 ID, 버전 번호)의 곡 ID 순."""
    rows = execute(
        url,
        "SELECT track_id, version_no FROM track_versions WHERE is_current ORDER BY track_id",
    )
    return [(row["track_id"], row["version_no"]) for row in rows]


def stored_keys(url: str) -> dict[str, str]:
    """곡 ID에서 음원 키로."""
    rows = execute(url, "SELECT id, storage_key FROM tracks ORDER BY id")
    return {row["id"]: row["storage_key"] for row in rows}


def music_state(url: str) -> dict[str, list[dict[str, Any]]]:
    """음악 영역의 네 테이블의 내용. 데이터베이스가 붙이는 id와 시각은 빼고 정해진 순서로 읽는다."""
    return {
        "tracks": execute(
            url,
            "SELECT id, title, artist, duration_ms, license, attribution, storage_key, "
            "is_excluded FROM tracks ORDER BY id",
        ),
        "track_versions": execute(
            url,
            "SELECT track_id, version_no, is_current FROM track_versions "
            "ORDER BY track_id, version_no",
        ),
        "track_segments": execute(
            url,
            "SELECT v.track_id, v.version_no, s.external_id, s.start_ms, s.end_ms, "
            "s.valence, s.arousal, s.tags::text AS tags, s.gems::text AS gems "
            "FROM track_segments s JOIN track_versions v ON v.id = s.track_version_id "
            "ORDER BY v.track_id, v.version_no, s.external_id",
        ),
        "segment_embeddings": execute(
            url,
            "SELECT v.track_id, v.version_no, s.external_id, m.name AS model, "
            "e.embedding::real[] AS embedding "
            "FROM segment_embeddings e "
            "JOIN track_segments s ON s.id = e.segment_id "
            "JOIN track_versions v ON v.id = s.track_version_id "
            "JOIN embedding_models m ON m.id = e.embedding_model_id "
            "ORDER BY v.track_id, v.version_no, s.external_id, m.name",
        ),
    }


def segment_vectors(url: str, track_id: str, version_no: int) -> dict[str, list[float]]:
    """그 곡의 그 버전의 구간 벡터. 구간 ID에서 저장된 값으로."""
    rows = execute(
        url,
        "SELECT s.external_id, e.embedding::real[] AS embedding "
        "FROM segment_embeddings e "
        "JOIN track_segments s ON s.id = e.segment_id "
        "JOIN track_versions v ON v.id = s.track_version_id "
        "WHERE v.track_id = :track_id AND v.version_no = :version_no",
        track_id=track_id,
        version_no=version_no,
    )
    return {row["external_id"]: list(row["embedding"]) for row in rows}


# --- 묶음 ---------------------------------------------------------------------


def part_of_normal_bundle(track_ids: set[str]) -> MusicBundleDraft:
    """정상 묶음에서 track_ids의 곡과 그 곡들의 구간, 벡터만 남긴 묶음. 줄 순서는 그대로다."""
    draft = normal_music_bundle()
    draft.tracks = [track for track in draft.tracks if track["id"] in track_ids]
    kept = {segment["id"] for segment in draft.segments if segment["track_id"] in track_ids}
    draft.segments = [segment for segment in draft.segments if segment["id"] in kept]
    draft.vectors = {
        name: [row for row in rows if row[0] in kept] for name, rows in draft.vectors.items()
    }
    return draft


def bundle_of_new_tracks(*tracks: tuple[str, str]) -> MusicBundleDraft:
    """(곡 ID, 음원 파일 이름)마다 곡 하나와 구간 하나를 담은 묶음.

    곡과 구간은 정상 묶음의 track_b와 b1을 본뜬다.
    """
    draft = normal_music_bundle()
    [track_b] = [track for track in draft.tracks if track["id"] == "track_b"]
    [b1] = [segment for segment in draft.segments if segment["id"] == "b1"]
    [b1_vector] = [
        values for segment_id, values in draft.vectors[MUQ_VECTOR_FILE] if segment_id == "b1"
    ]
    draft.tracks = [
        {**track_b, "id": track_id, "audio_file": audio_file} for track_id, audio_file in tracks
    ]
    draft.segments = [
        {**b1, "id": f"{track_id}-s1", "track_id": track_id} for track_id, _ in tracks
    ]
    draft.vectors = {
        MUQ_VECTOR_FILE: [(f"{track_id}-s1", list(b1_vector)) for track_id, _ in tracks]
    }
    return draft


def shuffled_normal_bundle() -> MusicBundleDraft:
    """정상 묶음의 곡, 구간, 벡터의 줄 순서를 섞은 묶음. 곡은 track_c, track_a, track_b의 순서다."""
    draft = normal_music_bundle()
    by_id = {track["id"]: track for track in draft.tracks}
    draft.tracks = [by_id["track_c"], by_id["track_a"], by_id["track_b"]]
    draft.segments = list(reversed(draft.segments))
    draft.vectors = {name: list(reversed(rows)) for name, rows in draft.vectors.items()}
    return draft


# --- HTTP ---------------------------------------------------------------------


def upload_music(client: TestClient, token: str | None, draft: MusicBundleDraft) -> httpx.Response:
    return upload(client, token, music_to_zip_bytes(draft), filename=MUSIC_ZIP_NAME)


def music_success(
    tracks: list[tuple[str, int]],
    *,
    new_track_count: int,
    segment_count: int,
    **overrides: Any,
) -> dict[str, Any]:
    """음악 묶음의 200 응답. tracks는 (곡 ID, 버전 번호)의 목록이다."""
    return {
        "bundle_type": "music",
        "music": {
            "track_count": len(tracks),
            "new_track_count": new_track_count,
            "segment_count": segment_count,
            "tracks": [{"id": track_id, "version_no": no} for track_id, no in tracks],
        },
        "ignored_fields": [],
        "normalized_embeddings": [],
        **overrides,
    }


NORMAL_SUCCESS = music_success(
    [("track_a", 1), ("track_b", 1), ("track_c", 1)], new_track_count=3, segment_count=3
)


def assert_internal_error(response: httpx.Response, hidden: str) -> None:
    """500 INTERNAL_ERROR이며 본문이 정확히 code와 message다. 예외의 내용은 본문에 없다."""
    assert response.status_code == 500, response.text
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == "INTERNAL_ERROR"
    assert hidden not in response.text


def success_schema(document: dict[str, Any]) -> dict[str, Any]:
    return dict(
        schema_of_response(document, operation(document, "POST", BUNDLES_PATH)["responses"]["200"])
    )


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def storage() -> FakeObjectStorage:
    """정상 묶음의 음원 셋을 가진 가짜 음원 저장소."""
    return FakeObjectStorage(normal_audio_keys())


def storage_factory(storage: ObjectStorage) -> Callable[[Settings], ObjectStorage]:
    def factory(settings: Settings) -> ObjectStorage:
        return storage

    return factory


@pytest.fixture
def app(clean_db: str, storage: FakeObjectStorage) -> FastAPI:
    app = create_app()
    set_object_storage_factory(app, storage_factory(storage))
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


# --- TC-5.4.11 ----------------------------------------------------------------


@pytest.mark.parametrize(
    "draft_of",
    [normal_music_bundle, shuffled_normal_bundle],
    ids=["normal", "shuffled-lines"],
)
def test_admin_loads_the_normal_music_bundle(
    clean_db: str,
    client: TestClient,
    storage: FakeObjectStorage,
    draft_of: Callable[[], MusicBundleDraft],
) -> None:
    """TC-5.4.11. 묶음의 줄 순서와 상관없이 tracks는 곡 ID의 오름차순이며 구간이 없는 곡도 있다."""
    token = add_admin_login(clean_db)

    response = upload_music(client, token, draft_of())

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"bundle_type", "music", "ignored_fields", "normalized_embeddings"}
    assert "book" not in body
    assert set(body["music"]) == {"track_count", "new_track_count", "segment_count", "tracks"}
    assert body == NORMAL_SUCCESS
    # 음원은 묶음의 곡 셋을 한 번에 확인했다.
    [call] = storage.calls
    assert call[0] == "find_missing_keys"
    assert set(cast(tuple[str, ...], call[1])) == set(NORMAL_TRACK_KEYS.values())
    assert len(cast(tuple[str, ...], call[1])) == len(NORMAL_TRACK_KEYS)
    assert music_row_counts(clean_db) == NORMAL_MUSIC_ROWS
    assert current_versions(clean_db) == [("track_a", 1), ("track_b", 1), ("track_c", 1)]
    assert stored_keys(clean_db) == NORMAL_TRACK_KEYS
    # 책 영역에는 아무것도 쓰지 않는다.
    assert row_counts(clean_db) == NO_ROWS
    # 실제 응답이 문서의 스키마에 맞는다(TC-5.4.23).
    document = client.get(OPENAPI_PATH).json()
    assert mismatches(document, success_schema(document), body) == []


# --- TC-5.4.12 ----------------------------------------------------------------


def test_old_then_normal_bundle_makes_version_2_of_track_a(
    clean_db: str, client: TestClient
) -> None:
    """TC-5.4.12."""
    token = add_admin_login(clean_db)

    first = upload_music(client, token, old_music_bundle())

    assert first.status_code == 200, first.text
    assert first.json() == music_success([("track_a", 1)], new_track_count=1, segment_count=3)

    second = upload_music(client, token, normal_music_bundle())

    assert second.status_code == 200, second.text
    assert second.json() == music_success(
        [("track_a", 2), ("track_b", 1), ("track_c", 1)], new_track_count=2, segment_count=3
    )
    versions = execute(
        clean_db,
        "SELECT version_no, is_current FROM track_versions WHERE track_id = 'track_a' "
        "ORDER BY version_no",
    )
    assert versions == [
        {"version_no": 1, "is_current": False},
        {"version_no": 2, "is_current": True},
    ]
    assert current_versions(clean_db) == [("track_a", 2), ("track_b", 1), ("track_c", 1)]
    # 버전 1의 구간과 벡터가 그대로 남아 있다.
    assert set(segment_vectors(clean_db, "track_a", 1)) == {"old1", "old2", "old3"}
    assert set(segment_vectors(clean_db, "track_a", 2)) == {"a1", "a2"}
    old_segments = execute(
        clean_db,
        "SELECT s.external_id FROM track_segments s "
        "JOIN track_versions v ON v.id = s.track_version_id "
        "WHERE v.track_id = 'track_a' AND v.version_no = 1 ORDER BY s.external_id",
    )
    assert [row["external_id"] for row in old_segments] == ["old1", "old2", "old3"]


# --- TC-5.4.13 ----------------------------------------------------------------


def test_invalid_music_bundle_is_rejected_with_all_errors_and_nothing_is_saved(
    clean_db: str, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-5.4.13."""
    token = add_admin_login(clean_db)
    draft = normal_music_bundle()
    draft.tracks[0]["id"] = "Track A"
    draft.segments[1]["gems"] = ["fear"]

    response = upload_music(client, token, draft)

    detail = assert_bundle_invalid(response)
    assert sorted((item["file"], item["line_no"]) for item in detail) == [
        (SEGMENTS_FILE, 2),
        (TRACKS_FILE, 1),
    ]
    [track_item] = [item for item in detail if item["file"] == TRACKS_FILE]
    [segment_item] = [item for item in detail if item["file"] == SEGMENTS_FILE]
    assert "Track A" in track_item["reason"]
    assert "fear" in segment_item["reason"]
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS
    assert storage.calls == []
    document = client.get(OPENAPI_PATH).json()
    assert conforms_to_documented_error(document, "POST", BUNDLES_PATH, 422, response.json()) == []


# --- TC-5.4.14 ----------------------------------------------------------------


def test_bundle_with_a_missing_audio_file_is_rejected_whole_until_it_is_uploaded(
    clean_db: str, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-5.4.14."""
    token = add_admin_login(clean_db)
    storage.keys.discard("audio/track_b.mp3")

    first = upload_music(client, token, normal_music_bundle())

    [item] = assert_bundle_invalid(first)
    assert (item["file"], item["line_no"]) == (TRACKS_FILE, 2)
    assert "track_b.mp3" in item["reason"]
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS

    storage.keys.add("audio/track_b.mp3")
    second = upload_music(client, token, normal_music_bundle())

    assert second.status_code == 200, second.text
    assert second.json() == NORMAL_SUCCESS
    assert music_row_counts(clean_db) == NORMAL_MUSIC_ROWS


# --- TC-5.4.15 ----------------------------------------------------------------


def renamed_audio_of_track_a() -> MusicBundleDraft:
    draft = normal_music_bundle()
    draft.tracks[0]["audio_file"] = "track_a_v2.mp3"
    return draft


@pytest.mark.parametrize(
    ("draft_of", "line_no", "word"),
    [
        (renamed_audio_of_track_a, 1, "track_a.mp3"),
        (lambda: bundle_of_new_tracks(("track_d", "track_b.mp3")), 1, "track_b"),
        (
            lambda: bundle_of_new_tracks(("track_d", "shared.mp3"), ("track_e", "shared.mp3")),
            2,
            "track_d",
        ),
    ],
    ids=["renamed-audio", "audio-of-a-loaded-track", "audio-shared-in-the-bundle"],
)
def test_audio_file_that_conflicts_with_a_track_is_bundle_invalid_on_that_line(
    clean_db: str,
    client: TestClient,
    storage: FakeObjectStorage,
    draft_of: Callable[[], MusicBundleDraft],
    line_no: int,
    word: str,
) -> None:
    """TC-5.4.15. 유니크 제약에 걸려 500이 되지 않고, 이미 적재된 곡의 음원 키를 바꾸지 않는다."""
    token = add_admin_login(clean_db)
    assert upload_music(client, token, normal_music_bundle()).status_code == 200
    # 음원이 없어서 거부되는 것이 아님을 분명히 한다.
    storage.keys.update({"audio/track_a_v2.mp3", "audio/shared.mp3"})

    response = upload_music(client, token, draft_of())

    [item] = assert_bundle_invalid(response)
    assert (item["file"], item["line_no"]) == (TRACKS_FILE, line_no)
    assert word in item["reason"]
    assert stored_keys(clean_db) == NORMAL_TRACK_KEYS
    assert music_row_counts(clean_db) == NORMAL_MUSIC_ROWS
    assert current_versions(clean_db) == [("track_a", 1), ("track_b", 1), ("track_c", 1)]


# --- ADR-067: 라이선스 목록에 없는 license ------------------------------------------


@pytest.mark.parametrize("license_name", ["Public Domain", "cc-by-4.0", "MIT"])
def test_license_outside_the_allowed_list_is_bundle_invalid_and_nothing_is_saved(
    clean_db: str, client: TestClient, storage: FakeObjectStorage, license_name: str
) -> None:
    """TC-5.3.18을 경로에서 본다. CHECK 제약에 걸려 500이 되지 않고, 그 곡의 줄을 가리키는 422다.
    음원 저장소에는 묻지 않는다."""
    token = add_admin_login(clean_db)
    draft = normal_music_bundle()
    draft.tracks[1]["license"] = license_name

    response = upload_music(client, token, draft)

    [item] = assert_bundle_invalid(response)
    assert (item["file"], item["line_no"]) == (TRACKS_FILE, 2)
    assert "license" in item["reason"]
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS
    assert storage.calls == []


# --- TC-5.4.16 ----------------------------------------------------------------

STORAGE_FAILURE_TEXT = "objectStorageUnreachable-secret-4b1c"


def test_storage_failure_is_500_and_leaves_nothing(
    clean_db: str, app: FastAPI, storage: FakeObjectStorage
) -> None:
    """TC-5.4.16."""
    storage.error = ObjectStorageError(STORAGE_FAILURE_TEXT)
    token = add_admin_login(clean_db)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = upload_music(client, token, normal_music_bundle())
        document = client.get(OPENAPI_PATH).json()

    assert_internal_error(response, STORAGE_FAILURE_TEXT)
    # 전제: 음원 저장소에 실제로 물었다.
    assert [call[0] for call in storage.calls] == ["find_missing_keys"]
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS
    assert conforms_to_documented_error(document, "POST", BUNDLES_PATH, 500, response.json()) == []


# --- TC-5.4.17 ----------------------------------------------------------------

SAVE_FAILURE_TEXT = "saveMusicThenFail-secret-91e0"


class SaveMusicThenFail:
    """실제 repository로 곡들을 저장한 뒤 예외를 던지는 음악 저장소.

    던지기 전에 같은 트랜잭션에서 네 테이블의 행을 센다. 저장이 실제로 일어났다는 전제를 확인하려는
    것이다.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = MusicRepository(session)
        self.rows_before_failing: dict[str, int] = {}

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        return await self._repository.list_embedding_models()

    async def find_loaded_tracks(
        self, *, track_ids: list[str], storage_keys: list[str]
    ) -> list[LoadedTrack]:
        return await self._repository.find_loaded_tracks(
            track_ids=track_ids, storage_keys=storage_keys
        )

    async def save_track_versions(self, tracks: list[TrackToStore]) -> list[SavedTrackVersion]:
        await self._repository.save_track_versions(tracks)
        for table in MUSIC_TABLES:
            count = await self._session.scalar(text(f"SELECT count(*) FROM {table}"))
            self.rows_before_failing[table] = int(count or 0)
        raise RuntimeError(SAVE_FAILURE_TEXT)


def test_failure_while_saving_music_is_500_and_leaves_nothing(clean_db: str, app: FastAPI) -> None:
    """TC-5.4.17."""
    stores: list[SaveMusicThenFail] = []

    def save_then_fail(session: DbSession) -> SaveMusicThenFail:
        store = SaveMusicThenFail(session)
        stores.append(store)
        return store

    app.dependency_overrides[get_music_repository] = save_then_fail
    token = add_admin_login(clean_db)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = upload_music(client, token, normal_music_bundle())

    assert_internal_error(response, SAVE_FAILURE_TEXT)
    # 전제: 저장은 실제로 일어났다. 그 뒤의 예외로 트랜잭션 전체가 되돌려졌다.
    [store] = stores
    assert store.rows_before_failing == NORMAL_MUSIC_ROWS
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS


# --- TC-5.4.18 ----------------------------------------------------------------


def test_only_admin_from_the_frontend_can_load_music_and_nothing_is_read_otherwise(
    clean_db: str, app: FastAPI, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-5.4.18. 관문이나 출처 확인에서 거절되면 묶음을 읽지 않고 음원 저장소에 묻지 않는다."""
    reader = FakeBundleReader(music_to_read_bundle(normal_music_bundle()))
    app.dependency_overrides[get_bundle_reader] = lambda: reader
    admin = add_admin_login(clean_db)
    user = add_login(clean_db, READER, role="user")
    left = add_login(clean_db, LEFT, role="user")
    execute(clean_db, "DELETE FROM allowed_emails WHERE email = :email", email=LEFT)
    data = music_to_zip_bytes(normal_music_bundle())

    cases = [
        (None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED"),
        (left, TEST_FRONTEND_URL, 403, "NOT_ALLOWED"),
        (user, TEST_FRONTEND_URL, 403, "ADMIN_ONLY"),
        (admin, EVIL_ORIGIN, 403, "ORIGIN_MISMATCH"),
    ]
    for token, origin, status_code, code in cases:
        response = upload(client, token, data, origin=origin, filename=MUSIC_ZIP_NAME)

        assert response.status_code == status_code, response.text
        body = response.json()
        assert set(body) == {"code", "message"}
        assert body["code"] == code

    assert reader.call_count == 0
    assert storage.calls == []
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS


# --- TC-5.4.19 ----------------------------------------------------------------


def test_music_vectors_are_normalized_and_unknown_field_is_ignored(
    clean_db: str, client: TestClient
) -> None:
    """TC-5.4.19."""
    token = add_admin_login(clean_db)
    draft = normal_music_bundle()
    draft.tracks[0]["album"] = "Example Album"
    rows = draft.vectors[MUQ_VECTOR_FILE]
    originals = {segment_id: values for segment_id, values in rows[:2]}
    # 길이가 1인 벡터를 두 배로 늘려 길이가 2.0인 벡터 둘을 만든다.
    # 32비트 실수로도 값이 바뀌지 않는다.
    for index, (segment_id, values) in enumerate(rows[:2]):
        rows[index] = (segment_id, [2 * value for value in values])
        assert math.isclose(math.hypot(*rows[index][1]), 2.0, rel_tol=1e-6)

    response = upload_music(client, token, draft)

    assert response.status_code == 200, response.text
    assert response.json() == {
        **NORMAL_SUCCESS,
        "ignored_fields": [{"file": TRACKS_FILE, "field": "album"}],
        "normalized_embeddings": [{"file": MUQ_VECTOR_FILE, "count": 2}],
    }
    stored = segment_vectors(clean_db, "track_a", 1)
    # 전제: 늘린 벡터는 a1과 a2다.
    assert set(originals) == {"a1", "a2"}
    for segment_id, values in originals.items():
        assert abs(math.hypot(*stored[segment_id]) - 1) <= 0.0001, segment_id
        # 방향은 그대로다. 길이가 1인 원래의 벡터와 같은 값이 된다.
        assert stored[segment_id] == pytest.approx(values, abs=1e-6), segment_id


def test_music_bundle_naming_a_missing_file_under_a_book_key_is_loaded(
    clean_db: str, client: TestClient
) -> None:
    """1차 리뷰 BEH-1. files.sentences는 음악 묶음의 규격에 없는 필드다(docs/AI_CONTRACT.md 2절).

    어댑터는 그 키의 파일도 읽으려 하지만, 그 파일이 묶음에 없다고 규격을 지킨 음악 묶음을 거부하지
    않는다. 그 필드를 무시한 필드로 알리며 적재한다.
    """
    token = add_admin_login(clean_db)
    draft = normal_music_bundle()
    draft.manifest["files"]["sentences"] = "notes.jsonl"

    response = upload_music(client, token, draft)

    assert response.status_code == 200, response.text
    assert response.json() == {
        **NORMAL_SUCCESS,
        "ignored_fields": [{"file": "manifest.json", "field": "files.sentences"}],
    }
    assert music_row_counts(clean_db) == NORMAL_MUSIC_ROWS


@pytest.mark.parametrize("key", ["sentences", "scenes"])
def test_music_bundle_naming_its_own_vector_file_under_a_book_key_is_loaded(
    clean_db: str, client: TestClient, key: str
) -> None:
    """2차 리뷰 BEH-1. 책 묶음의 키가 그 음악 묶음 자신의 벡터 파일을 가리킨다. 어댑터는 그 파일을
    JSONL로도 읽어 오류를 내지만 벡터 파일로는 읽는다. 그 필드를 무시한 필드로 알리며 적재한다."""
    token = add_admin_login(clean_db)
    draft = normal_music_bundle()
    draft.manifest["files"][key] = MUQ_VECTOR_FILE

    response = upload_music(client, token, draft)

    assert response.status_code == 200, response.text
    assert response.json() == {
        **NORMAL_SUCCESS,
        "ignored_fields": [{"file": "manifest.json", "field": f"files.{key}"}],
    }
    assert music_row_counts(clean_db) == NORMAL_MUSIC_ROWS


def test_music_bundle_naming_its_own_vector_file_as_segments_and_under_a_book_key_is_invalid(
    clean_db: str, client: TestClient
) -> None:
    """3차 리뷰 TST-1. files.segments, files.embeddings, 그리고 규격에 없는 files.scenes가 모두 그
    음악 묶음 자신의 벡터 파일을 가리킨다.

    어댑터는 그 파일을 벡터 파일로는 읽지만, 구간 파일(JSONL)로는 읽지 못한다. 그 읽기 오류는
    규격에 있는 키의 오류이므로, 무시한 필드가 같은 이름을 가리켜도 그 파일을 가리키는 422다.
    """
    token = add_admin_login(clean_db)
    draft = normal_music_bundle()
    draft.manifest["files"]["segments"] = MUQ_VECTOR_FILE
    draft.manifest["files"]["scenes"] = MUQ_VECTOR_FILE

    response = upload_music(client, token, draft)

    detail = assert_bundle_invalid(response)
    assert detail, response.text
    assert {item["file"] for item in detail} == {MUQ_VECTOR_FILE}, detail
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS


# --- TC-5.4.20 ----------------------------------------------------------------


def test_music_split_into_two_bundles_is_stored_like_one_bundle(
    clean_db: str, client: TestClient
) -> None:
    """TC-5.4.20의 앞의 경우. 묶음에 없는 곡은 지우지도 비활성화하지도 않는다."""
    token = add_admin_login(clean_db)
    # 견줄 상태: 정상 묶음을 한 번에 올린 것(TC-5.4.11). 본 뒤에 곡을 모두 지워 빈 상태로 돌린다.
    assert upload_music(client, token, normal_music_bundle()).status_code == 200
    at_once = music_state(clean_db)
    execute(clean_db, "DELETE FROM tracks")
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS

    second = upload_music(client, token, part_of_normal_bundle({"track_b"}))
    first = upload_music(client, token, part_of_normal_bundle({"track_a", "track_c"}))

    assert second.status_code == 200, second.text
    assert second.json() == music_success([("track_b", 1)], new_track_count=1, segment_count=1)
    assert first.status_code == 200, first.text
    assert first.json() == music_success(
        [("track_a", 1), ("track_c", 1)], new_track_count=2, segment_count=2
    )
    assert music_state(clean_db) == at_once
    # 전제: 견준 상태에 세 곡이 다 있다.
    assert [row["id"] for row in at_once["tracks"]] == ["track_a", "track_b", "track_c"]


def test_invalid_second_part_leaves_the_first_part_as_it_was(
    clean_db: str, client: TestClient
) -> None:
    """TC-5.4.20의 뒤의 경우."""
    token = add_admin_login(clean_db)
    assert (
        upload_music(client, token, part_of_normal_bundle({"track_a", "track_c"})).status_code
        == 200
    )
    before = music_state(clean_db)
    invalid = part_of_normal_bundle({"track_b"})
    invalid.segments[0]["valence"] = 1.5

    response = upload_music(client, token, invalid)

    [item] = assert_bundle_invalid(response)
    assert (item["file"], item["line_no"]) == (SEGMENTS_FILE, 1)
    assert music_state(clean_db) == before
    assert current_versions(clean_db) == [("track_a", 1), ("track_c", 1)]


# --- TC-5.4.21 ----------------------------------------------------------------


def test_accepted_music_schema_version_no_comes_from_its_own_setting(
    clean_db: str, client: TestClient, storage: FakeObjectStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-5.4.21. MUSIC_BUNDLE_SCHEMA_VERSION_NO가 2인 환경.

    책 묶음은 BOOK_BUNDLE_SCHEMA_VERSION_NO의 값(기본값 1)을 그대로 쓴다.
    """
    # 설정: 없으면 1이고, 0은 받지 않는다.
    assert get_settings().music_bundle_schema_version_no == 1
    monkeypatch.setenv("MUSIC_BUNDLE_SCHEMA_VERSION_NO", "0")
    get_settings.cache_clear()
    with pytest.raises(ValidationError):
        get_settings()
    monkeypatch.setenv("MUSIC_BUNDLE_SCHEMA_VERSION_NO", "2")
    get_settings.cache_clear()
    assert get_settings().music_bundle_schema_version_no == 2
    assert get_settings().book_bundle_schema_version_no == 1
    token = add_admin_login(clean_db)

    old = upload_music(client, token, normal_music_bundle())

    [item] = assert_bundle_invalid(old)
    assert set(item) == {"file", "reason"}
    assert item["file"] == "manifest.json"
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS
    assert storage.calls == []

    draft = normal_music_bundle()
    draft.manifest["schema_version_no"] = 2
    new = upload_music(client, token, draft)

    assert new.status_code == 200, new.text
    assert new.json() == NORMAL_SUCCESS
    assert music_row_counts(clean_db) == NORMAL_MUSIC_ROWS

    book = upload(client, token, to_zip_bytes(normal_bundle()))

    assert book.status_code == 200, book.text
    assert book.json() == success(1)
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS


# --- TC-5.4.22 ----------------------------------------------------------------


@pytest.fixture
def foreign_socket_attempts(clean_db: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """테스트용 데이터베이스가 아닌 곳으로 소켓을 열거나 이름을 찾으면 남기고 실패하게 한다.

    남긴 시도의 목록을 돌려준다. 앱과 도우미는 데이터베이스에 접속해야 하므로, 그 주소(호스트와
    포트)만 그대로 통과시킨다.
    """
    url = make_url(clean_db)
    database_host = url.host
    database_port = url.port
    assert database_host is not None and database_port is not None
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_getaddrinfo = socket.getaddrinfo
    database_addresses = {info[4][0] for info in original_getaddrinfo(database_host, database_port)}
    attempts: list[str] = []

    def is_database(address: object) -> bool:
        return (
            isinstance(address, tuple)
            and len(address) >= 2
            and address[0] in database_addresses
            and address[1] == database_port
        )

    def refuse(what: str) -> AssertionError:
        attempts.append(what)
        return AssertionError(f"데이터베이스가 아닌 곳에 닿으려 했다: {what}")

    def connect(self: socket.socket, address: Any) -> None:
        if not is_database(address):
            raise refuse(f"socket.connect {address!r}")
        original_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if not is_database(address):
            raise refuse(f"socket.connect_ex {address!r}")
        return original_connect_ex(self, address)

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        if host != database_host and host not in database_addresses:
            raise refuse(f"socket.getaddrinfo {host!r}")
        return original_getaddrinfo(host, port, *args, **kwargs)

    def create_connection(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
        raise refuse(f"socket.create_connection {address!r}")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    return attempts


def test_without_r2_settings_books_load_and_music_fails_without_touching_the_network(
    clean_db: str,
    foreign_socket_attempts: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-5.4.22. 음원 저장소를 가짜로 바꾸지 않는다. R2_로 시작하는 값은 app_env가 지웠다."""
    # boto3가 개발자의 AWS 설정을 읽지 않게 한다. 마지막 전제에서 실제 클라이언트를 만든다.
    for name in list(os.environ):
        if name.upper().startswith("AWS_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "missing-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "missing-aws-credentials"))
    # 전제: R2의 값이 하나도 없다.
    settings = get_settings()
    assert (settings.r2_account_id, settings.r2_bucket, settings.r2_access_key_id) == ("", "", "")
    assert settings.r2_secret_access_key.get_secret_value() == ""
    token = add_admin_login(clean_db)
    invalid = normal_music_bundle()
    invalid.segments[0]["valence"] = 1.5

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        book = upload(client, token, to_zip_bytes(normal_bundle()))
        rejected = upload_music(client, token, invalid)
        failed = upload_music(client, token, normal_music_bundle())

    assert book.status_code == 200, book.text
    assert book.json() == success(1)
    [item] = assert_bundle_invalid(rejected)
    assert (item["file"], item["line_no"]) == (SEGMENTS_FILE, 1)
    assert_internal_error(failed, "R2_")
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS
    assert foreign_socket_attempts == []

    # 전제: 이 테스트의 소켓 감시는 음원 저장소로 가는 실제 요청을 잡는다.
    r2 = R2ObjectStorage(
        account_id=EXAMPLE_ACCOUNT_ID,
        bucket="diegesis-music",
        access_key_id="exampleAccessKeyId",
        secret_access_key="exampleSecretAccessKey",
        ttl_seconds=60,
    )
    with pytest.raises((ObjectStorageError, AssertionError)):
        r2.find_missing_keys(["audio/track_a.mp3"])
    assert any(EXAMPLE_ACCOUNT_ID in attempt for attempt in foreign_socket_attempts), (
        foreign_socket_attempts
    )


@pytest.mark.parametrize(
    "account_id",
    ["bad id", "a:80", "a/b", f"https://{EXAMPLE_ACCOUNT_ID}.r2.cloudflarestorage.com"],
    ids=["space-inside", "port", "path", "full-endpoint"],
)
def test_r2_account_id_unusable_as_a_host_fails_only_the_audio_paths(
    account_id: str,
    clean_db: str,
    foreign_socket_attempts: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1차 리뷰 COR-3, 3차 리뷰 BEH-1. R2의 네 값이 있지만 계정 ID가 16진수 32자가 아니어서
    클라이언트를 만들지 않는다. 전체 주소나 경로가 든 값도 다른 호스트로 요청하지 않는다. 값이
    비어 있을 때(TC-5.4.22)처럼 음원을 쓰는 경로만 500이고, 책 묶음의 적재와 곡 목록은 그대로
    동작한다(ADR-064). 음원 저장소를 가짜로 바꾸지 않는다.
    """
    for name in list(os.environ):
        if name.upper().startswith("AWS_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "missing-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "missing-aws-credentials"))
    monkeypatch.setenv("R2_ACCOUNT_ID", account_id)
    monkeypatch.setenv("R2_BUCKET", "diegesis-music")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "exampleAccessKeyId")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "exampleSecretAccessKey")
    get_settings.cache_clear()
    token = add_admin_login(clean_db)

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        book = upload(client, token, to_zip_bytes(normal_bundle()))
        client.cookies.clear()
        listed = client.get("/api/admin/tracks", headers={"Cookie": f"diegesis_session={token}"})
        failed = upload_music(client, token, normal_music_bundle())

    assert book.status_code == 200, book.text
    assert book.json() == success(1)
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"total_count": 0, "tracks": []}
    assert_internal_error(failed, account_id)
    assert music_row_counts(clean_db) == NO_MUSIC_ROWS
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS
    assert foreign_socket_attempts == []
