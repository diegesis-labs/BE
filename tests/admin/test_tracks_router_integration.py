"""관리자용 곡 조회 경로와 실제 repository, 데이터베이스를 이은 통합 테스트.

docs/backlog/epic-5/testcase.md의 TC-5.6.11 ~ TC-5.6.13과 TC-5.6.9(응답 대조)를 확인한다. 계약은
docs/API.md 4.12절이다.

- 앱은 create_app()으로 만들고, 곡 읽기(MusicRepository)와 트랜잭션(DbSession)은 실제의 것을 쓴다.
- 음원 저장소(ObjectStorage)만 가짜(FakeObjectStorage)로 바꾼다. set_object_storage_factory에 가짜를
  돌려주는 함수를 넣는다. 실제 R2에는 요청하지 않는다(ADR-064).
- 곡은 묶음 적재 경로로 올린다. 옛 묶음을 올린 뒤 정상 묶음을 올린다(testcase.md 머리). 올리는
  도우미와 로그인 상태를 만드는 도우미는 tests/admin/test_router_music_integration.py와
  tests/admin/test_router_integration.py의 것이다. 관리자의 쿠키로 부른다.
- 기대하는 곡 정보는 묶음을 만든 도우미(normal_music_bundle())에서 꺼낸다. testcase.md가 적은
  수(버전, 구간의 수)와 값은 그대로 적는다.
- 응답의 시각은 정규식으로 모양을 보고, 데이터베이스에서 SQL로 읽은 값에서 소수 초를 버린 것과
  견준다(ADR-055). 경로나 repository로 다시 읽으면 둘이 함께 틀려도 초록이기 때문이다.
- 응답의 본문은 키까지 정확히 견준다. 딕셔너리의 같음은 키의 집합까지 견주므로, 값이 없는 필드를
  빼거나 계약에 없는 필드를 더하면 어긋난다.
"""

import re
from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.storage import set_object_storage_factory
from app.main import create_app
from tests.admin.test_books_router_integration import in_seconds, number_lists_of_length
from tests.admin.test_router_integration import add_admin_login, execute
from tests.admin.test_router_music_integration import storage_factory, upload_music
from tests.support.music import (
    FAKE_SIGNED_EXPIRES_AT,
    FAKE_STORAGE_BUCKET,
    FAKE_STORAGE_HOST,
    FakeObjectStorage,
)
from tests.support.music_bundles import normal_audio_keys, normal_music_bundle, old_music_bundle
from tests.support.openapi import mismatches, operation, response_schema

pytestmark = pytest.mark.integration

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

# 문서에 실린 경로의 모양.
LIST_PATH = "/api/admin/tracks"
TRACK_PATH = "/api/admin/tracks/{track_id}"
VERSION_PATH = "/api/admin/tracks/{track_id}/versions/{version_no}"

TRACK_A_URL = "/api/admin/tracks/track_a"

# 응답의 시각(ADR-055). UTC의 초 단위이며 Z로 끝난다.
TIME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
VECTOR_DIM = 512

TRACK_LIST_ITEM_FIELDS = {
    "id",
    "title",
    "artist",
    "duration_ms",
    "license",
    "is_excluded",
    "current_version_no",
    "version_count",
    "segment_count",
    "created_at",
    "updated_at",
}
TRACK_FIELDS = {
    "id",
    "title",
    "artist",
    "duration_ms",
    "license",
    "attribution",
    "storage_key",
    "is_excluded",
    "audio_url",
    "audio_url_expires_at",
    "created_at",
    "updated_at",
    "versions",
}
TRACK_VERSION_ITEM_FIELDS = {"version_no", "is_current", "created_at", "segment_count"}
VERSION_FIELDS = {
    "track_id",
    "version_no",
    "is_current",
    "created_at",
    "segment_count",
    "embedding_models",
    "segments",
}
SEGMENT_FIELDS = {
    "id",
    "start_ms",
    "end_ms",
    "valence",
    "arousal",
    "tags",
    "gems",
    "embedding_models",
}

# 옛 묶음과 정상 묶음을 올린 뒤 곡마다 (최신 버전 번호, 버전 수, 최신 버전의 구간 수)
# (testcase.md TC-5.6.11, TC-5.5.2).
LOADED_COUNTS = {"track_a": (2, 2, 2), "track_b": (1, 1, 1), "track_c": (1, 1, 0)}

# 없는 대상(TC-5.6.13). 모두 404다.
NOT_FOUND_URLS = (
    "/api/admin/tracks/no_such_track",
    "/api/admin/tracks/%00",
    "/api/admin/tracks/Track%20A",
    "/api/admin/tracks/track_a/versions/3",
    "/api/admin/tracks/track_a/versions/0",
    "/api/admin/tracks/track_a/versions/-1",
    "/api/admin/tracks/track_a/versions/99999999999999999999",
    "/api/admin/tracks/track_b/versions/2",
    "/api/admin/tracks/no_such_track/versions/1",
)


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def storage() -> FakeObjectStorage:
    """정상 묶음의 음원 셋을 가진 가짜 음원 저장소."""
    return FakeObjectStorage(normal_audio_keys())


@pytest.fixture
def app(clean_db: str, storage: FakeObjectStorage) -> FastAPI:
    app = create_app()
    set_object_storage_factory(app, storage_factory(storage))
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def get(client: TestClient, token: str, url: str) -> httpx.Response:
    client.cookies.clear()
    return client.get(url, headers={"Cookie": f"{SESSION_COOKIE}={token}"})


def get_ok(client: TestClient, token: str, url: str) -> dict[str, Any]:
    response = get(client, token, url)
    assert response.status_code == 200, (url, response.text)
    return response.json()


def load_old_and_normal(client: TestClient, token: str) -> None:
    """옛 묶음과 정상 묶음을 차례로 묶음 적재 경로로 올린다."""
    for draft in (old_music_bundle(), normal_music_bundle()):
        response = upload_music(client, token, draft)
        assert response.status_code == 200, response.text


def assert_not_found(response: httpx.Response) -> None:
    """404이고 본문이 정확히 code(NOT_FOUND)와 message다. message의 문구는 판정하지 않는다."""
    assert response.status_code == 404, response.text
    body = response.json()
    assert set(body) == {"code", "message"}, body
    assert body["code"] == "NOT_FOUND"
    assert isinstance(body["message"], str) and body["message"]


def signed_url(key: str, count: int) -> str:
    """FakeObjectStorage가 count번째로 발급하는 그 키의 주소."""
    return (
        f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{key}"
        f"?X-Amz-Signature=fake-signature-{count}"
    )


def sign_calls(storage: FakeObjectStorage) -> list[tuple[object, ...]]:
    return [call for call in storage.calls if call[0] == "sign_get_url"]


# --- 데이터베이스의 값 -------------------------------------------------------------


def track_times(url: str) -> dict[str, tuple[datetime, datetime]]:
    """곡 ID에서 (created_at, updated_at)으로."""
    rows = execute(url, "SELECT id, created_at, updated_at FROM tracks")
    return {row["id"]: (row["created_at"], row["updated_at"]) for row in rows}


def version_times(url: str, track_id: str) -> dict[int, datetime]:
    """그 곡의 버전 번호에서 created_at으로."""
    rows = execute(
        url,
        "SELECT version_no, created_at FROM track_versions WHERE track_id = :track_id",
        track_id=track_id,
    )
    return {row["version_no"]: row["created_at"] for row in rows}


def bundle_tracks() -> dict[str, Mapping[str, Any]]:
    """정상 묶음의 곡. 곡 ID에서 tracks.jsonl의 줄로."""
    return {track["id"]: track for track in normal_music_bundle().tracks}


def expected_list_item(url: str, track_id: str) -> dict[str, Any]:
    """옛 묶음과 정상 묶음을 올린 뒤 그 곡의 목록 항목. 시각은 SQL로 읽은 값이다."""
    track = bundle_tracks()[track_id]
    created_at, updated_at = track_times(url)[track_id]
    current_version_no, version_count, segment_count = LOADED_COUNTS[track_id]
    return {
        "id": track_id,
        "title": track["title"],
        "artist": track["artist"],
        "duration_ms": track["duration_ms"],
        "license": track["license"],
        "is_excluded": False,
        "current_version_no": current_version_no,
        "version_count": version_count,
        "segment_count": segment_count,
        "created_at": in_seconds(created_at),
        "updated_at": in_seconds(updated_at),
    }


def assert_times_in_seconds(body: object, fields: set[str]) -> None:
    """body 안의 모든 객체에서 fields의 값이 YYYY-MM-DDTHH:MM:SSZ 모양이다."""
    pending = [body]
    seen = 0
    while pending:
        current = pending.pop()
        if isinstance(current, list):
            pending.extend(cast(list[object], current))
        elif isinstance(current, dict):
            for key, value in cast(dict[str, object], current).items():
                if key in fields:
                    assert isinstance(value, str) and TIME_PATTERN.fullmatch(value), (key, value)
                    seen += 1
                else:
                    pending.append(value)
    # 전제: 시각을 하나 이상 보았다.
    assert seen > 0


# --- TC-5.6.11 ----------------------------------------------------------------


def test_list_is_empty_then_shows_loaded_tracks_in_pages_and_by_search(
    clean_db: str, client: TestClient
) -> None:
    """TC-5.6.11."""
    token = add_admin_login(clean_db)

    empty = get_ok(client, token, LIST_PATH)

    assert empty == {"total_count": 0, "tracks": []}

    load_old_and_normal(client, token)
    listed = get_ok(client, token, LIST_PATH)

    assert listed == {
        "total_count": 3,
        "tracks": [
            expected_list_item(clean_db, track_id) for track_id in ("track_a", "track_b", "track_c")
        ],
    }
    for item in listed["tracks"]:
        assert set(item) == TRACK_LIST_ITEM_FIELDS, item
    [track_a, *_] = listed["tracks"]
    assert (track_a["current_version_no"], track_a["version_count"]) == (2, 2)
    assert track_a["segment_count"] == 2
    # 전제: 다시 적재한 곡은 마지막으로 적재한 시각이 처음 적재한 시각보다 늦다.
    times = track_times(clean_db)
    assert times["track_a"][1] > times["track_a"][0]
    assert_times_in_seconds(listed, {"created_at", "updated_at"})

    # recent는 마지막으로 적재한 시각이 늦은 곡부터이고, 같으면 곡 ID의 순서다.
    [most_recent, *_] = sorted(
        times, key=lambda track_id: (-times[track_id][1].timestamp(), track_id)
    )
    recent = get_ok(client, token, f"{LIST_PATH}?sort=recent&limit=1")

    assert recent == {
        "total_count": 3,
        "tracks": [expected_list_item(clean_db, most_recent)],
    }

    searched = get_ok(client, token, f"{LIST_PATH}?q=moonlight")

    assert searched == {"total_count": 1, "tracks": [expected_list_item(clean_db, "track_b")]}


# --- TC-5.6.12 ----------------------------------------------------------------


def test_track_and_its_versions_are_the_stored_values_with_nulls_and_no_vectors(
    clean_db: str, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-5.6.12."""
    token = add_admin_login(clean_db)
    load_old_and_normal(client, token)
    track = bundle_tracks()["track_a"]
    created_at, updated_at = track_times(clean_db)["track_a"]
    created = version_times(clean_db, "track_a")

    body = get_ok(client, token, TRACK_A_URL)

    assert body == {
        "id": "track_a",
        "title": track["title"],
        "artist": track["artist"],
        "duration_ms": track["duration_ms"],
        "license": track["license"],
        "attribution": track["attribution"],
        "storage_key": "audio/track_a.mp3",
        "is_excluded": False,
        "audio_url": signed_url("audio/track_a.mp3", 1),
        "audio_url_expires_at": in_seconds(FAKE_SIGNED_EXPIRES_AT),
        "created_at": in_seconds(created_at),
        "updated_at": in_seconds(updated_at),
        "versions": [
            {
                "version_no": 2,
                "is_current": True,
                "created_at": in_seconds(created[2]),
                "segment_count": 2,
            },
            {
                "version_no": 1,
                "is_current": False,
                "created_at": in_seconds(created[1]),
                "segment_count": 3,
            },
        ],
    }
    assert set(body) == TRACK_FIELDS
    for version in body["versions"]:
        assert set(version) == TRACK_VERSION_ITEM_FIELDS
    assert body["title"] == "Quiet Streets"
    assert_times_in_seconds(body, {"created_at", "updated_at", "audio_url_expires_at"})
    assert sign_calls(storage) == [("sign_get_url", "audio/track_a.mp3")]

    version_2 = get_ok(client, token, f"{TRACK_A_URL}/versions/2")

    assert version_2 == {
        "track_id": "track_a",
        "version_no": 2,
        "is_current": True,
        "created_at": in_seconds(created[2]),
        "segment_count": 2,
        "embedding_models": [{"name": "muq-mulan", "dim": VECTOR_DIM, "segment_count": 2}],
        "segments": [
            {
                "id": "a1",
                "start_ms": 0,
                "end_ms": 40000,
                "valence": None,
                "arousal": None,
                "tags": None,
                "gems": None,
                "embedding_models": ["muq-mulan"],
            },
            {
                "id": "a2",
                "start_ms": 40000,
                "end_ms": 95000,
                "valence": 0.25,
                "arousal": -0.5,
                "tags": ["calm", "soft"],
                "gems": ["peacefulness"],
                "embedding_models": ["muq-mulan"],
            },
        ],
    }
    assert set(version_2) == VERSION_FIELDS
    for segment in version_2["segments"]:
        assert set(segment) == SEGMENT_FIELDS

    version_1 = get_ok(client, token, f"{TRACK_A_URL}/versions/1")

    assert version_1 == {
        "track_id": "track_a",
        "version_no": 1,
        "is_current": False,
        "created_at": in_seconds(created[1]),
        "segment_count": 3,
        "embedding_models": [{"name": "muq-mulan", "dim": VECTOR_DIM, "segment_count": 3}],
        "segments": [
            {
                "id": segment_id,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "valence": None,
                "arousal": None,
                "tags": None,
                "gems": None,
                "embedding_models": ["muq-mulan"],
            }
            for segment_id, start_ms, end_ms in (
                ("old1", 0, 30000),
                ("old2", 30000, 60000),
                ("old3", 100000, 170000),
            )
        ],
    }
    # 옛 버전을 조회한 뒤에도 곡 정보는 마지막으로 적재한 값이다.
    again = get_ok(client, token, TRACK_A_URL)
    assert again["title"] == "Quiet Streets"
    assert again["audio_url"] == signed_url("audio/track_a.mp3", 2)

    empty_version = get_ok(client, token, "/api/admin/tracks/track_c/versions/1")

    assert empty_version["segments"] == []
    assert empty_version["embedding_models"] == []
    assert empty_version["segment_count"] == 0
    assert set(empty_version) == VERSION_FIELDS

    for response_body in (body, version_2, version_1, again, empty_version):
        assert number_lists_of_length(response_body, VECTOR_DIM) == []


# --- TC-5.6.13 ----------------------------------------------------------------


def test_missing_targets_are_not_found_and_lists_past_the_end_are_empty(
    clean_db: str, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-5.6.13. 형식에 맞지 않는 곡 ID, 0과 음수, 아주 큰 번호, U+0000도 400이나 500이 아니다."""
    token = add_admin_login(clean_db)
    load_old_and_normal(client, token)

    for url in NOT_FOUND_URLS:
        assert_not_found(get(client, token, url))

    # 없는 곡에는 주소를 발급하지 않는다.
    assert sign_calls(storage) == []

    past_the_end = get_ok(client, token, f"{LIST_PATH}?offset=1000")
    unstorable = get_ok(client, token, f"{LIST_PATH}?q=%00")

    assert past_the_end == {"total_count": 3, "tracks": []}
    assert unstorable["tracks"] == []
    # 그 뒤에도 곡은 그대로 읽힌다.
    assert get_ok(client, token, TRACK_A_URL)["id"] == "track_a"


def test_track_excluded_by_sql_is_listed_and_returned_with_is_excluded_true(
    clean_db: str, client: TestClient
) -> None:
    """1차 리뷰 TST-2. TC-5.5.13을 경로까지 잇는다.

    README의 SQL로 track_b를 검색에서 빼도(D-62) 관리자의 목록에서 빠지지 않고, 목록과 곡 하나의
    응답 모두 is_excluded가 true다. 응답의 is_excluded를 false로 고정한 경로는 여기서 드러난다.
    """
    token = add_admin_login(clean_db)
    load_old_and_normal(client, token)
    execute(clean_db, "UPDATE tracks SET is_excluded = true WHERE id = 'track_b'")

    listed = get_ok(client, token, LIST_PATH)
    track_b = get_ok(client, token, "/api/admin/tracks/track_b")
    track_a = get_ok(client, token, TRACK_A_URL)

    assert [(item["id"], item["is_excluded"]) for item in listed["tracks"]] == [
        ("track_a", False),
        ("track_b", True),
        ("track_c", False),
    ]
    assert track_b["is_excluded"] is True
    assert track_a["is_excluded"] is False


# --- TC-5.6.9 (응답 대조) ---------------------------------------------------------


def documented_mismatches(
    document: Mapping[str, Any], path: str, response: httpx.Response
) -> list[str]:
    """실제 응답이 그 경로의 문서가 그 상태에 적은 스키마에 맞지 않는 곳."""
    responses = operation(document, "GET", path)["responses"]
    status = str(response.status_code)
    if status not in responses:
        return [f"GET {path}의 문서에 {status}가 없다"]
    return mismatches(document, response_schema(document, responses[status]), response.json())


def test_actual_responses_match_the_documented_schemas(clean_db: str, client: TestClient) -> None:
    """TC-5.6.9. TC-5.6.11 ~ TC-5.6.13의 실제 응답(200, 404, 400)이 문서의 스키마에 맞는다.

    빈 목록과 항목이 있는 목록, 평가 라벨이 있는 구간과 null인 구간, 구간이 없는 버전을 모두 대어
    본다.
    """
    document = client.get(OPENAPI_PATH).json()
    token = add_admin_login(clean_db)
    checked: list[tuple[str, int]] = []

    def check(path: str, url: str, status: int) -> None:
        response = get(client, token, url)
        assert response.status_code == status, (url, response.text)
        assert documented_mismatches(document, path, response) == [], url
        checked.append((path, status))

    check(LIST_PATH, LIST_PATH, 200)
    load_old_and_normal(client, token)
    check(LIST_PATH, LIST_PATH, 200)
    check(LIST_PATH, f"{LIST_PATH}?sort=recent&limit=1", 200)
    check(LIST_PATH, f"{LIST_PATH}?q=moonlight", 200)
    check(LIST_PATH, f"{LIST_PATH}?offset=1000", 200)
    check(LIST_PATH, f"{LIST_PATH}?q=%00", 200)
    check(TRACK_PATH, TRACK_A_URL, 200)
    check(VERSION_PATH, f"{TRACK_A_URL}/versions/2", 200)
    check(VERSION_PATH, f"{TRACK_A_URL}/versions/1", 200)
    check(VERSION_PATH, "/api/admin/tracks/track_c/versions/1", 200)
    for url in NOT_FOUND_URLS:
        check(VERSION_PATH if "/versions/" in url else TRACK_PATH, url, 404)
    check(LIST_PATH, f"{LIST_PATH}?limit=0", 400)
    check(LIST_PATH, f"{LIST_PATH}?sort=name", 400)
    check(VERSION_PATH, f"{TRACK_A_URL}/versions/abc", 400)

    # 전제: 세 경로의 성공 응답과 두 경로의 404, 두 경로의 400을 모두 대조했다.
    assert set(checked) >= {
        (LIST_PATH, 200),
        (TRACK_PATH, 200),
        (VERSION_PATH, 200),
        (TRACK_PATH, 404),
        (VERSION_PATH, 404),
        (LIST_PATH, 400),
        (VERSION_PATH, 400),
    }
