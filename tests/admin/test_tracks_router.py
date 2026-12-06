"""관리자용 곡 조회 경로(app/admin/tracks_router.py)의 단위 테스트.

docs/backlog/epic-5/testcase.md의 TC-5.6.2 ~ TC-5.6.10을 확인한다. 계약은 docs/API.md 4.12절이다.
실제 데이터베이스에서의 응답은 tests/admin/test_tracks_router_integration.py가 본다.

- 앱은 create_app()으로 만든다. 경로를 따로 만든 앱에만 붙여서 확인하면, create_app()이 경로를
  등록하지 않아도 초록이 되기 때문이다.
- 곡 읽기는 app.dependency_overrides[get_music_repository]로 FakeTrackInspector를, 음원 저장소는
  app.dependency_overrides[get_object_storage]로 FakeObjectStorage를, 관문이 로그인 상태를 찾는
  곳(get_login_lookup)에는 FakeAuthStore를 끼운다. 그래서 데이터베이스와 네트워크에 닿지 않는다.
- 가짜가 답하는 곡은 tests/support/music.py의 inspected_tracks()와 inspected_track_versions()다.
  옛 묶음과 정상 묶음을 올린 상태이며, track_a의 버전 2와 1이 있다. 그래서 정수가 아닌 번호를
  1로 잘못 받는 구현은 400이 아니라 200을 응답해 드러난다. 관문 테스트의 주소는 가짜에 없는
  곡(no_such_track)이며, 관리자가 부르면 404다.
- "가짜가 불리지 않았다"는 calls == []로 확인한다. 관리자가 부르면 calls에 그 호출이 남는다는 것을
  함께 보아, 빈 calls가 관문이나 검증 때문이라는 것을 확인한다.
- 쿠키는 Cookie 헤더로 직접 붙인다. 세 경로 모두 GET이므로 Origin을 붙이지 않는다.
"""

import logging
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app.core import security
from app.core.gate import get_login_lookup
from app.core.ports import (
    InspectedTrack,
    InspectedTrackEntry,
    InspectedTrackPage,
    InspectedTrackVersion,
    ObjectStorageError,
    SignedUrl,
)
from app.core.storage import get_object_storage
from app.main import create_app
from app.music.repository import get_music_repository
from tests.admin.test_books_router import route_paths, schemas_reachable_from
from tests.admin.test_router import admin_files_importing
from tests.support.auth_fakes import FakeAuthStore
from tests.support.imports import imported_modules
from tests.support.music import (
    FAKE_SIGNED_EXPIRES_AT,
    FAKE_STORAGE_BUCKET,
    FAKE_STORAGE_HOST,
    FakeObjectStorage,
    FakeTrackInspector,
    inspected_track_versions,
    inspected_tracks,
)
from tests.support.openapi import (
    conforms_to_documented_error,
    documented_errors,
    mismatches,
    operation,
    resolve,
    response_schema,
)
from tests.test_main_routes import (
    PUBLIC_ROUTES,
    endpoints,
    origin_check_failures,
    unauthenticated_failures,
)

pytestmark = pytest.mark.usefixtures("app_env")

REPO_ROOT = Path(__file__).resolve().parents[2]
ADMIN_DIR = REPO_ROOT / "app" / "admin"
# 묶음 적재의 파일(ADR-048)과 책 조회의 파일(ADR-056). 음악 조회의 코드를 넣지 않는다(ADR-066).
BUNDLE_FILES = ("router.py", "service.py", "schemas.py")
BOOKS_FILES = ("books_router.py", "books_service.py", "books_schemas.py")

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

# 문서에 실린 경로의 모양.
LIST_PATH = "/api/admin/tracks"
TRACK_PATH = "/api/admin/tracks/{track_id}"
VERSION_PATH = "/api/admin/tracks/{track_id}/versions/{version_no}"
ADMIN_TRACK_PATHS = (LIST_PATH, TRACK_PATH, VERSION_PATH)

# Epic 4의 일곱 경로. 곡 조회를 더해도 이 경로들의 문서는 그대로다(TC-5.6.9).
EPIC4_PATHS = (
    "/api/books",
    "/api/books/{book_id}",
    "/api/books/{book_id}/chapters/{chapter_no}",
    "/api/admin/books",
    "/api/admin/books/{book_id}",
    "/api/admin/books/{book_id}/versions/{version_no}",
    "/api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}",
)
BUNDLES_PATH = "/api/admin/bundles"

# 부르는 주소. 관문 테스트의 곡은 가짜에 없다.
MISSING = "no_such_track"
MISSING_URLS = {
    LIST_PATH: LIST_PATH,
    TRACK_PATH: f"/api/admin/tracks/{MISSING}",
    VERSION_PATH: f"/api/admin/tracks/{MISSING}/versions/1",
}
# 관리자가 MISSING_URLS를 부르면 곡 읽기의 가짜에 남는 호출.
MISSING_CALLS: dict[str, tuple[object, ...]] = {
    LIST_PATH: ("inspect_tracks", 50, 0, "id", None),
    TRACK_PATH: ("inspect_track", MISSING),
    VERSION_PATH: ("inspect_track_version", MISSING, 1),
}

TRACK_URL = "/api/admin/tracks/track_a"
TRACK_A_KEY = "audio/track_a.mp3"

ADMIN_EMAIL = "admin@example.com"
USER_EMAIL = "reader@example.com"
# 로그인한 뒤에 허용 목록에서 빠진 사람.
LEFT_EMAIL = "left@example.com"
# 쿠키 값은 서로 다르고 다른 문자열과 겹치지 않게 둔다.
ADMIN_TOKEN = "adminTracksRouterAdminToken3c9e"
USER_TOKEN = "adminTracksRouterUserToken7a2f"
LEFT_TOKEN = "adminTracksRouterLeftToken5d81"

# 형식에 맞지 않는 목록의 쿼리(TC-5.6.4)와, 그때 detail의 field가 가리킬 매개변수.
INVALID_QUERY_CASES = (
    ("limit=0", "limit"),
    ("limit=201", "limit"),
    ("limit=abc", "limit"),
    ("offset=-1", "offset"),
    ("offset=abc", "offset"),
    ("sort=name", "sort"),
    ("sort=", "sort"),
    ("q=" + "x" * 101, "q"),
    # 공백 99개 뒤에 글자 둘. 받은 값 그대로의 길이가 101자이므로, 공백을 뗀 길이로 재면 안 된다.
    ("q=" + "%20" * 99 + "ab", "q"),
)
# 정수가 아닌 경로의 번호(TC-5.6.6, ADR-058).
NOT_INTEGER_URLS = tuple(f"{TRACK_URL}/versions/{value}" for value in ("abc", "1.5", "+1", "1.0"))

# 응답 형식마다 계약(API.md 4.12절)의 필드.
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
TRACK_LIST_FIELDS = {"total_count", "tracks"}
TRACK_VERSION_ITEM_FIELDS = {"version_no", "is_current", "created_at", "segment_count"}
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
EMBEDDING_MODEL_FIELDS = {"name", "dim", "segment_count"}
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
VERSION_FIELDS = {
    "track_id",
    "version_no",
    "is_current",
    "created_at",
    "segment_count",
    "embedding_models",
    "segments",
}

# 관문이 내는 오류와 500. 관리자 관문은 사용자 관문을 먼저 거친다.
ADMIN_GATE_ERRORS = {
    401: {"NOT_AUTHENTICATED"},
    403: {"NOT_ALLOWED", "ADMIN_ONLY"},
    500: {"INTERNAL_ERROR"},
}

# Epic 1의 공개 경로. 곡 조회를 더해도 이 목록은 그대로다(TC-5.6.9).
EPIC1_PUBLIC_ROUTES = frozenset(
    {
        ("GET", "/api/health"),
        ("GET", "/api/auth/google/login"),
        ("GET", "/api/auth/google/callback"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/openapi.json"),
        ("GET", "/api/docs"),
    }
)


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def auth_store() -> FakeAuthStore:
    """admin, user인 사람이 로그인한 상태와, 로그인한 뒤에 허용 목록에서 빠진 사람의 저장소."""
    store = FakeAuthStore()
    expires_at = datetime.now(UTC) + timedelta(days=1)
    for email, role, token in (
        (ADMIN_EMAIL, "admin", ADMIN_TOKEN),
        (USER_EMAIL, "user", USER_TOKEN),
        (LEFT_EMAIL, None, LEFT_TOKEN),
    ):
        # 허용 목록에 먼저 넣는다. 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태는 거절된다.
        if role is not None:
            store.allow(email, role)
        user = store.put_user(email, google_sub=f"sub-{email}")
        store.put_login_session(security.hash_token(token), user.id, expires_at)
    return store


@pytest.fixture
def inspector() -> FakeTrackInspector:
    return FakeTrackInspector(inspected_tracks(), inspected_track_versions())


@pytest.fixture
def storage() -> FakeObjectStorage:
    return FakeObjectStorage()


@pytest.fixture
def app(
    auth_store: FakeAuthStore, inspector: FakeTrackInspector, storage: FakeObjectStorage
) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: auth_store
    app.dependency_overrides[get_music_repository] = lambda: inspector
    app.dependency_overrides[get_object_storage] = lambda: storage
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def document(client: TestClient) -> dict[str, Any]:
    return client.get(OPENAPI_PATH).json()


def get(client: TestClient, url: str, token: str | None = ADMIN_TOKEN) -> httpx.Response:
    """token의 쿠키를 붙여 url을 GET으로 부른다. token이 None이면 쿠키를 붙이지 않는다."""
    client.cookies.clear()
    headers = {} if token is None else {"Cookie": f"{SESSION_COOKIE}={token}"}
    return client.get(url, headers=headers)


def assert_error(response: httpx.Response, status_code: int, code: str) -> None:
    """API.md 2.3절의 형식. detail이 없는 오류다."""
    assert response.status_code == status_code, response.text
    body = response.json()
    assert set(body) == {"code", "message"}, body
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["message"]


def assert_validation_error(response: httpx.Response, field: str) -> None:
    """400 VALIDATION_ERROR이고 detail에 field를 가리키는 항목이 있다."""
    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}, body
    assert body["code"] == "VALIDATION_ERROR"
    assert field in {item["field"] for item in body["detail"]}, body


def in_seconds(value: datetime) -> str:
    """시간대가 있는 시각을 UTC로 바꾸고 초보다 작은 값을 버린 YYYY-MM-DDTHH:MM:SSZ."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def keys_of(value: object) -> set[str]:
    """value 안의 모든 객체의 키."""
    found: set[str] = set()
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, list):
            pending.extend(cast(list[object], current))
        elif isinstance(current, dict):
            mapping = cast(dict[str, object], current)
            found.update(mapping)
            pending.extend(mapping.values())
    return found


def track_a() -> InspectedTrack:
    [found] = [track for track in inspected_tracks() if track.id == "track_a"]
    return found


def version_of(track_id: str, version_no: int) -> InspectedTrackVersion:
    [found] = [
        version
        for version in inspected_track_versions()
        if version.track_id == track_id and version.version_no == version_no
    ]
    return found


def ok_schema(document: Mapping[str, Any], path: str) -> Mapping[str, Any]:
    """그 경로의 200 응답 스키마. $ref를 따라간 것이다."""
    responses = operation(document, "GET", path)["responses"]
    return resolve(document, response_schema(document, responses["200"]))


def items_of(
    document: Mapping[str, Any], schema: Mapping[str, Any], field: str
) -> Mapping[str, Any]:
    """schema의 목록 필드 field의 항목 스키마. $ref를 따라간 것이다."""
    found = schema["properties"][field]
    assert found["type"] == "array", found
    return resolve(document, found["items"])


def response_schemas(document: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """세 경로의 응답 형식 일곱 가지. 이름은 app/admin/tracks_schemas.py의 클래스 이름이다."""
    track_list = ok_schema(document, LIST_PATH)
    track = ok_schema(document, TRACK_PATH)
    version = ok_schema(document, VERSION_PATH)
    return {
        "AdminTrackListResponse": track_list,
        "AdminTrackListItem": items_of(document, track_list, "tracks"),
        "AdminTrackResponse": track,
        "AdminTrackVersionItem": items_of(document, track, "versions"),
        "AdminTrackVersionResponse": version,
        "AdminTrackEmbeddingModel": items_of(document, version, "embedding_models"),
        "AdminTrackSegment": items_of(document, version, "segments"),
    }


# --- TC-5.6.2 -----------------------------------------------------------------


@pytest.mark.parametrize("path", ADMIN_TRACK_PATHS)
def test_only_admins_reach_the_stores_and_others_cannot_tell_whether_the_track_exists(
    client: TestClient, inspector: FakeTrackInspector, storage: FakeObjectStorage, path: str
) -> None:
    """TC-5.6.2. 관리자 관문이 저장소보다 먼저다. 없는 곡이어도 관리자가 아니면 404가 아니다."""
    url = MISSING_URLS[path]

    assert_error(get(client, url, token=None), 401, "NOT_AUTHENTICATED")
    assert_error(get(client, url, token=LEFT_TOKEN), 403, "NOT_ALLOWED")
    assert_error(get(client, url, token=USER_TOKEN), 403, "ADMIN_ONLY")
    assert inspector.calls == []
    assert storage.calls == []

    # 전제: 관리자가 부르면 그 경로가 곡 읽기에 닿는다. 그래서 위의 빈 calls는 관문 때문이다.
    admin = get(client, url, token=ADMIN_TOKEN)

    if path == LIST_PATH:
        assert admin.status_code == 200, admin.text
    else:
        assert_error(admin, 404, "NOT_FOUND")
    assert inspector.calls == [MISSING_CALLS[path]]
    # 없는 곡에는 주소를 발급하지 않는다.
    assert storage.calls == []


# --- TC-5.6.3 -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", (50, 0, "id", None)),
        ("?limit=1", (1, 0, "id", None)),
        ("?limit=200", (200, 0, "id", None)),
        ("?offset=0", (50, 0, "id", None)),
        ("?offset=7", (50, 7, "id", None)),
        ("?sort=recent", (50, 0, "recent", None)),
        ("?sort=id", (50, 0, "id", None)),
        ("?q=" + "x" * 100, (50, 0, "id", "x" * 100)),
        ("?limit=3&offset=2&sort=recent&q=quiet", (3, 2, "recent", "quiet")),
    ],
    ids=[
        "none",
        "limit-1",
        "limit-200",
        "offset-0",
        "offset-7",
        "sort-recent",
        "sort-id",
        "q-100",
        "all",
    ],
)
def test_list_passes_the_query_or_its_defaults_to_the_store(
    client: TestClient,
    inspector: FakeTrackInspector,
    query: str,
    expected: tuple[object, ...],
) -> None:
    """TC-5.6.3. 쿼리가 없으면 기본값을, 있으면 보낸 값을 그대로 저장소에 넘긴다."""
    response = get(client, f"{LIST_PATH}{query}")

    assert response.status_code == 200, response.text
    assert inspector.calls == [("inspect_tracks", *expected)]


# --- TC-5.6.4 -----------------------------------------------------------------


@pytest.mark.parametrize(("query", "field"), INVALID_QUERY_CASES)
def test_query_out_of_range_or_of_the_wrong_kind_is_a_validation_error(
    client: TestClient,
    inspector: FakeTrackInspector,
    storage: FakeObjectStorage,
    query: str,
    field: str,
) -> None:
    """TC-5.6.4. 가까운 값으로 고쳐 받거나 기본값으로 받지 않고, FastAPI의 기본 422도 아니다."""
    response = get(client, f"{LIST_PATH}?{query}")

    assert_validation_error(response, field)
    assert inspector.calls == []
    assert storage.calls == []


def test_gate_comes_before_the_query_check(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """TC-5.6.4의 마지막 경우. 역할이 user인 사람이 limit=0을 보내면 400이 아니라 403이다."""
    url = f"{LIST_PATH}?limit=0"

    assert_error(get(client, url, token=USER_TOKEN), 403, "ADMIN_ONLY")
    assert_error(get(client, url, token=LEFT_TOKEN), 403, "NOT_ALLOWED")
    assert_error(get(client, url, token=None), 401, "NOT_AUTHENTICATED")
    assert inspector.calls == []


# --- TC-5.6.5 -----------------------------------------------------------------


def test_search_text_is_trimmed_and_blank_means_no_search(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """TC-5.6.5. 앞뒤 공백만 떼고 가운데의 공백은 둔다. 공백만 들었거나 빈 값이면 찾지 않는다."""
    for query in ("%20%20quiet%20%20", "%20%20%20", "", "Quiet%20Streets"):
        response = get(client, f"{LIST_PATH}?q={query}")
        assert response.status_code == 200, (query, response.text)

    assert inspector.calls == [
        ("inspect_tracks", 50, 0, "id", "quiet"),
        ("inspect_tracks", 50, 0, "id", None),
        ("inspect_tracks", 50, 0, "id", None),
        ("inspect_tracks", 50, 0, "id", "Quiet Streets"),
    ]


def test_length_limit_counts_the_search_text_as_it_was_received(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """TC-5.6.5. 100자는 공백을 떼기 전의 길이다. 공백 99개와 글자 둘은 101자라서 400이다."""
    too_long = get(client, f"{LIST_PATH}?q={'%20' * 99}ab")

    assert_validation_error(too_long, "q")
    assert inspector.calls == []

    # 공백 98개와 글자 둘은 100자라서 받고, 공백을 뗀 값으로 찾는다.
    at_limit = get(client, f"{LIST_PATH}?q={'%20' * 98}ab")

    assert at_limit.status_code == 200, at_limit.text
    assert inspector.calls == [("inspect_tracks", 50, 0, "id", "ab")]


# --- TC-5.6.6 -----------------------------------------------------------------


@pytest.mark.parametrize("url", NOT_INTEGER_URLS)
def test_version_number_that_is_not_an_integer_is_a_validation_error(
    client: TestClient, inspector: FakeTrackInspector, storage: FakeObjectStorage, url: str
) -> None:
    """TC-5.6.6. 404나 FastAPI의 기본 422가 아니라 400이고, 저장소를 부르지 않는다."""
    response = get(client, url)

    assert_validation_error(response, "version_no")
    assert inspector.calls == []
    assert storage.calls == []


def test_gate_comes_before_the_version_number_check(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """TC-5.6.6의 마지막 경우. 역할이 user인 사람이 versions/abc를 부르면 400이 아니라 403이다."""
    url = f"{TRACK_URL}/versions/abc"

    assert_error(get(client, url, token=USER_TOKEN), 403, "ADMIN_ONLY")
    assert_error(get(client, url, token=None), 401, "NOT_AUTHENTICATED")
    assert inspector.calls == []


@pytest.mark.parametrize("version_no", [0, -1, 2147483648, 99999999999999999999])
def test_integer_version_number_out_of_range_reaches_the_store_and_is_not_found(
    client: TestClient, inspector: FakeTrackInspector, version_no: int
) -> None:
    """정수이면 0, 음수, 아주 큰 수도 그대로 저장소에 넘기고, 없으면 404다(ADR-054, ADR-058)."""
    response = get(client, f"{TRACK_URL}/versions/{version_no}")

    assert_error(response, 404, "NOT_FOUND")
    assert inspector.calls == [("inspect_track_version", "track_a", version_no)]


@pytest.mark.parametrize(
    ("url", "track_id"),
    [
        ("/api/admin/tracks/Track%20A", "Track A"),
        ("/api/admin/tracks/%00", "\x00"),
        ("/api/admin/tracks/track.a", "track.a"),
    ],
)
def test_track_id_is_not_checked_for_its_format(
    client: TestClient,
    inspector: FakeTrackInspector,
    storage: FakeObjectStorage,
    url: str,
    track_id: str,
) -> None:
    """곡 ID의 형식은 검사하지 않고 그대로 저장소에 넘긴다. 형식에 맞지 않는 값은 없는 곡이다."""
    response = get(client, url)

    assert_error(response, 404, "NOT_FOUND")
    assert inspector.calls == [("inspect_track", track_id)]
    assert storage.calls == []


# --- TC-5.6.7 -----------------------------------------------------------------

FIRST_URL = (
    f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{TRACK_A_KEY}"
    "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-Credential=example%2F20261212%2Fauto%2Fs3%2Faws4_request"
    "&X-Amz-Date=20261212T051233Z&X-Amz-Expires=3600&X-Amz-SignedHeaders=host"
    "&X-Amz-Signature=3f9a1c0b"
)
SECOND_URL = (
    f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{TRACK_A_KEY}"
    "?X-Amz-Algorithm=AWS4-HMAC-SHA256"
    "&X-Amz-Credential=example%2F20261212%2Fauto%2Fs3%2Faws4_request"
    "&X-Amz-Date=20261212T051310Z&X-Amz-Expires=3600&X-Amz-SignedHeaders=host"
    "&X-Amz-Signature=7d2e44aa"
)
# 소수 초가 있는 시각과 UTC가 아닌 시각. 응답에서는 UTC의 초 단위로 나가야 한다.
FIRST_EXPIRES_AT = datetime(2026, 12, 12, 6, 12, 33, 987654, tzinfo=UTC)
SECOND_EXPIRES_AT = datetime(2026, 12, 12, 15, 13, 10, 500000, tzinfo=timezone(timedelta(hours=9)))


def test_track_route_signs_a_new_url_on_every_request_and_passes_it_unchanged(
    app: FastAPI, client: TestClient
) -> None:
    """TC-5.6.7. 부를 때마다 새로 발급한 주소를 글자 그대로 담고, 목록과 버전에는 주소가 없다."""
    signing = FakeObjectStorage(
        signed=[
            SignedUrl(url=FIRST_URL, expires_at=FIRST_EXPIRES_AT),
            SignedUrl(url=SECOND_URL, expires_at=SECOND_EXPIRES_AT),
        ]
    )
    app.dependency_overrides[get_object_storage] = lambda: signing

    first = get(client, TRACK_URL)
    second = get(client, TRACK_URL)
    listed = get(client, LIST_PATH)
    version = get(client, f"{TRACK_URL}/versions/2")

    for response in (first, second, listed, version):
        assert response.status_code == 200, response.text
    assert first.json()["audio_url"] == FIRST_URL
    assert second.json()["audio_url"] == SECOND_URL
    assert first.json()["audio_url"] != second.json()["audio_url"]
    assert first.json()["audio_url_expires_at"] == "2026-12-12T06:12:33Z"
    assert second.json()["audio_url_expires_at"] == "2026-12-12T06:13:10Z"
    assert signing.calls == [("sign_get_url", TRACK_A_KEY), ("sign_get_url", TRACK_A_KEY)]
    for response in (listed, version):
        keys = keys_of(response.json())
        assert "audio_url" not in keys, response.json()
        assert "audio_url_expires_at" not in keys, response.json()


def test_track_route_does_not_log_the_signed_url(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """서명된 주소를 로그에 남기지 않는다(E5 "못 박을 것"). 200 응답의 로그를 본다."""
    signing = FakeObjectStorage(signed=[SignedUrl(url=FIRST_URL, expires_at=FIRST_EXPIRES_AT)])
    app.dependency_overrides[get_object_storage] = lambda: signing
    caplog.set_level(logging.DEBUG)

    response = get(client, TRACK_URL)

    assert response.status_code == 200, response.text
    # 전제: 응답에는 그 주소가 있다.
    assert response.json()["audio_url"] == FIRST_URL
    assert "X-Amz-Signature" not in caplog.text
    assert FIRST_URL not in caplog.text


# --- TC-5.6.8 -----------------------------------------------------------------

STORAGE_FAILURE = "r2-unreachable-detail-6f1b"


def test_audio_storage_failure_fails_only_the_track_route(app: FastAPI) -> None:
    """TC-5.6.8. 곡 하나의 경로는 주소 없이 200을 주지 않고 500이며, 목록과 버전은 200이다."""
    failing = FakeObjectStorage(error=ObjectStorageError(STORAGE_FAILURE))
    app.dependency_overrides[get_object_storage] = lambda: failing

    with TestClient(app, raise_server_exceptions=False) as client:
        track = get(client, TRACK_URL)
        listed = get(client, LIST_PATH)
        version = get(client, f"{TRACK_URL}/versions/1")

    assert_error(track, 500, "INTERNAL_ERROR")
    assert STORAGE_FAILURE not in track.text
    assert listed.status_code == 200, listed.text
    assert version.status_code == 200, version.text
    # 저장소를 부른 것은 곡 하나의 경로뿐이다.
    assert failing.calls == [("sign_get_url", TRACK_A_KEY)]


# --- 레코드를 응답으로 바꾸기 ---------------------------------------------------------


def test_list_is_the_page_in_the_contract_shape(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """경로는 저장소가 돌려준 쪽을 바꾸지 않고 계약의 모양으로 담는다.

    total_count는 저장소가 센 수이며 쪽의 곡 수가 아니다. 시각은 UTC의 초 단위다.
    """
    entries = (
        InspectedTrackEntry(
            id="track_0001100",
            title="Quiet Streets",
            artist="Example Artist",
            duration_ms=184000,
            license="CC BY-NC-SA 3.0",
            is_excluded=False,
            current_version_no=2,
            version_count=2,
            segment_count=5,
            created_at=datetime(2026, 12, 10, 2, 14, 7, 999999, tzinfo=UTC),
            updated_at=datetime(2026, 12, 12, 14, 12, 33, tzinfo=timezone(timedelta(hours=9))),
        ),
        InspectedTrackEntry(
            id="track_0001101",
            title="Moonlight Sonata, 1st Movement",
            artist="Example Pianist",
            duration_ms=362000,
            license="Public Domain",
            is_excluded=True,
            current_version_no=1,
            version_count=1,
            segment_count=0,
            created_at=datetime(2026, 12, 10, 2, 14, 7, tzinfo=UTC),
            updated_at=datetime(2026, 12, 10, 2, 14, 7, tzinfo=UTC),
        ),
    )
    inspector.page = InspectedTrackPage(total_count=1250, tracks=entries)

    response = get(client, f"{LIST_PATH}?limit=2")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "total_count": 1250,
        "tracks": [
            {
                "id": "track_0001100",
                "title": "Quiet Streets",
                "artist": "Example Artist",
                "duration_ms": 184000,
                "license": "CC BY-NC-SA 3.0",
                "is_excluded": False,
                "current_version_no": 2,
                "version_count": 2,
                "segment_count": 5,
                "created_at": "2026-12-10T02:14:07Z",
                "updated_at": "2026-12-12T05:12:33Z",
            },
            {
                "id": "track_0001101",
                "title": "Moonlight Sonata, 1st Movement",
                "artist": "Example Pianist",
                "duration_ms": 362000,
                "license": "Public Domain",
                "is_excluded": True,
                "current_version_no": 1,
                "version_count": 1,
                "segment_count": 0,
                "created_at": "2026-12-10T02:14:07Z",
                "updated_at": "2026-12-10T02:14:07Z",
            },
        ],
    }


def test_empty_list_is_an_empty_tracks_list(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """곡이 없는 쪽은 빈 목록이며, 쪽을 넘긴 경우에도 total_count는 저장소가 센 수다."""
    inspector.page = InspectedTrackPage(total_count=3, tracks=())

    response = get(client, f"{LIST_PATH}?offset=1000")

    assert response.status_code == 200, response.text
    assert response.json() == {"total_count": 3, "tracks": []}


def test_track_is_the_record_with_the_signed_url_in_the_contract_shape(
    client: TestClient, storage: FakeObjectStorage
) -> None:
    """곡 하나의 응답은 저장소의 곡과 그 곡의 음원 키로 발급한 주소다. 버전은 받은 순서 그대로다."""
    record = track_a()

    response = get(client, TRACK_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": record.id,
        "title": record.title,
        "artist": record.artist,
        "duration_ms": record.duration_ms,
        "license": record.license,
        "attribution": record.attribution,
        "storage_key": record.storage_key,
        "is_excluded": record.is_excluded,
        "audio_url": (
            f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{TRACK_A_KEY}"
            "?X-Amz-Signature=fake-signature-1"
        ),
        "audio_url_expires_at": in_seconds(FAKE_SIGNED_EXPIRES_AT),
        "created_at": in_seconds(record.created_at),
        "updated_at": in_seconds(record.updated_at),
        "versions": [
            {
                "version_no": version.version_no,
                "is_current": version.is_current,
                "created_at": in_seconds(version.created_at),
                "segment_count": version.segment_count,
            }
            for version in record.versions
        ],
    }
    # 전제: 견본의 버전은 번호가 큰 것부터이며 구간 수가 서로 다르다.
    assert [(v.version_no, v.segment_count) for v in record.versions] == [(2, 2), (1, 3)]
    assert storage.calls == [("sign_get_url", record.storage_key)]


def test_track_excluded_from_search_is_returned_with_is_excluded_true(
    client: TestClient, inspector: FakeTrackInspector
) -> None:
    """1차 리뷰 TST-2(TC-5.5.13, D-62). 견본의 곡은 모두 is_excluded가 거짓이라, 응답의 값을 false로
    고정한 경로도 위 테스트를 통과한다. 검색에서 뺀 곡의 응답은 저장소의 값 그대로 true다."""
    inspector.tracks = tuple(
        replace(track, is_excluded=True) if track.id == "track_a" else track
        for track in inspector.tracks
    )

    response = get(client, TRACK_URL)

    assert response.status_code == 200, response.text
    assert response.json()["is_excluded"] is True


def test_version_segments_carry_the_bundle_segment_id_and_nulls(
    client: TestClient, storage: FakeObjectStorage
) -> None:
    """구간의 id는 묶음의 구간 ID이고, 없는 평가 라벨은 빼지 않고 null로 담는다."""
    record = version_of("track_a", 2)

    response = get(client, f"{TRACK_URL}/versions/2")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "track_id": "track_a",
        "version_no": 2,
        "is_current": True,
        "created_at": in_seconds(record.created_at),
        "segment_count": 2,
        "embedding_models": [{"name": "muq-mulan", "dim": 512, "segment_count": 2}],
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
    assert storage.calls == []


def test_version_is_the_requested_old_version_and_an_empty_version_has_empty_lists(
    client: TestClient,
) -> None:
    """옛 버전을 달라고 하면 그 버전의 구간이 나오고, 구간이 없는 버전은 빈 목록 둘이다."""
    old = get(client, f"{TRACK_URL}/versions/1")
    empty = get(client, "/api/admin/tracks/track_c/versions/1")

    assert old.status_code == 200, old.text
    assert old.json()["is_current"] is False
    assert [segment["id"] for segment in old.json()["segments"]] == ["old1", "old2", "old3"]
    assert empty.status_code == 200, empty.text
    assert empty.json()["segments"] == []
    assert empty.json()["embedding_models"] == []
    assert empty.json()["segment_count"] == 0


# --- TC-5.6.9 (문서) -------------------------------------------------------------


def test_three_routes_are_documented_with_get_only(document: dict[str, Any]) -> None:
    """TC-5.6.9. 세 경로가 문서에 있고 메서드는 GET뿐이다."""
    for path in ADMIN_TRACK_PATHS:
        assert set(document["paths"][path]) == {"get"}, path


def test_routes_document_exactly_the_errors_they_can_return(document: dict[str, Any]) -> None:
    """TC-5.6.9. 404는 곡과 버전의 경로에, 400은 목록과 버전의 경로에만 있다.

    곡 하나의 track_id는 제약 없는 문자열이라서 검증이 실패할 수 없으므로 400이 없다(ADR-057).
    ORIGIN_MISMATCH는 GET이므로 없다.
    """
    not_found = {404: {"NOT_FOUND"}}
    validation = {400: {"VALIDATION_ERROR"}}

    assert documented_errors(document, "GET", LIST_PATH) == {**ADMIN_GATE_ERRORS, **validation}
    assert documented_errors(document, "GET", TRACK_PATH) == {**ADMIN_GATE_ERRORS, **not_found}
    assert documented_errors(document, "GET", VERSION_PATH) == {
        **ADMIN_GATE_ERRORS,
        **validation,
        **not_found,
    }


def parameters_of(document: Mapping[str, Any], path: str) -> dict[str, Mapping[str, Any]]:
    """그 경로의 매개변수. 이름에서 매개변수로."""
    found = operation(document, "GET", path).get("parameters", [])
    return {parameter["name"]: parameter for parameter in found}


def test_list_query_parameters_are_documented_with_their_ranges_and_defaults(
    document: dict[str, Any],
) -> None:
    """TC-5.6.9. limit, offset, sort, q가 쿼리 매개변수로 실리고 sort는 id와 recent만 받는다."""
    parameters = parameters_of(document, LIST_PATH)

    assert set(parameters) == {"limit", "offset", "sort", "q"}
    for name, parameter in parameters.items():
        assert parameter["in"] == "query", name
        assert parameter.get("required", False) is False, name
    limit = parameters["limit"]["schema"]
    assert (limit["type"], limit["minimum"], limit["maximum"], limit["default"]) == (
        "integer",
        1,
        200,
        50,
    )
    offset = parameters["offset"]["schema"]
    assert (offset["type"], offset["minimum"], offset["default"]) == ("integer", 0, 0)
    assert "maximum" not in offset
    sort = parameters["sort"]["schema"]
    assert sort["enum"] == ["id", "recent"]
    assert sort["default"] == "id"
    q = parameters["q"]["schema"]
    [text] = [branch for branch in q["anyOf"] if branch.get("type") == "string"]
    assert text["maxLength"] == 100
    assert {"type": "null"} in q["anyOf"]


def test_track_and_version_routes_take_only_their_path_parameters(
    document: dict[str, Any],
) -> None:
    """곡 하나의 경로는 제약 없는 문자열 track_id만 받고, 버전의 경로는 정수 version_no도 받는다."""
    track = parameters_of(document, TRACK_PATH)
    version = parameters_of(document, VERSION_PATH)

    assert set(track) == {"track_id"}
    assert track["track_id"]["in"] == "path"
    assert track["track_id"]["schema"]["type"] == "string"
    assert set(track["track_id"]["schema"]) <= {"type", "title"}
    assert set(version) == {"track_id", "version_no"}
    assert version["version_no"]["in"] == "path"
    assert version["version_no"]["schema"]["type"] == "integer"


def test_response_schemas_have_exactly_the_contract_fields_all_required(
    document: dict[str, Any],
) -> None:
    """응답의 스키마에 계약의 필드만 있고 모두 필수다. 기본값이 있으면 필수가 아니게 된다."""
    expected = {
        "AdminTrackListResponse": TRACK_LIST_FIELDS,
        "AdminTrackListItem": TRACK_LIST_ITEM_FIELDS,
        "AdminTrackResponse": TRACK_FIELDS,
        "AdminTrackVersionItem": TRACK_VERSION_ITEM_FIELDS,
        "AdminTrackVersionResponse": VERSION_FIELDS,
        "AdminTrackEmbeddingModel": EMBEDDING_MODEL_FIELDS,
        "AdminTrackSegment": SEGMENT_FIELDS,
    }

    schemas = response_schemas(document)

    assert set(schemas) == set(expected)
    for name, schema in schemas.items():
        assert schema["type"] == "object", name
        assert set(schema["properties"]) == expected[name], name
        assert set(schema["required"]) == expected[name], name


def test_response_schemas_are_named_after_their_classes(document: dict[str, Any]) -> None:
    """TC-5.6.9. 응답 형식은 클래스 이름 그대로 실리고, 모듈 경로가 붙은 이름은 없다."""
    names = set(document["components"]["schemas"])

    assert set(response_schemas(document)) <= names
    assert [name for name in names if name.startswith("app__")] == []
    for name, schema in response_schemas(document).items():
        assert document["components"]["schemas"][name] is schema, name


def null_or(document: Mapping[str, Any], field: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """null이거나 다른 하나인 필드면 null이 아닌 갈래를, null이 될 수 없는 필드면 None을 준다."""
    if "anyOf" not in field:
        return None
    branches = [resolve(document, branch) for branch in field["anyOf"]]
    assert len(branches) == 2, branches
    assert {"type": "null"} in branches, branches
    [other] = [branch for branch in branches if branch != {"type": "null"}]
    return other


def test_exactly_the_segment_labels_are_documented_as_nullable(document: dict[str, Any]) -> None:
    """TC-5.6.9. 구간의 평가 라벨 네 필드만 null이 될 수 있다.

    null이 될 수 있는 필드를 null이 될 수 없다고 실으면, 프론트엔드가 만든 타입이 실제 응답과
    어긋난다. 빈 목록으로 담는 segments, embedding_models, versions는 null이 될 수 없다.
    """
    strings = {"type": "array", "items": {"type": "string"}}
    nullable = {
        "AdminTrackSegment": {
            "valence": {"type": "number"},
            "arousal": {"type": "number"},
            "tags": strings,
            "gems": strings,
        },
    }

    for name, schema in response_schemas(document).items():
        found = {
            field: other
            for field, property_schema in schema["properties"].items()
            if (other := null_or(document, property_schema)) is not None
        }
        assert found == nullable.get(name, {}), name


def test_time_fields_are_documented_as_date_time_strings(document: dict[str, Any]) -> None:
    """TC-5.6.9. 시각 필드는 date-time 형식의 문자열이며 null이 될 수 없다(ADR-055)."""
    time_fields = {
        "AdminTrackListItem": {"created_at", "updated_at"},
        "AdminTrackResponse": {"created_at", "updated_at", "audio_url_expires_at"},
        "AdminTrackVersionItem": {"created_at"},
        "AdminTrackVersionResponse": {"created_at"},
    }
    schemas = response_schemas(document)

    for name, fields in time_fields.items():
        for field in fields:
            found = schemas[name]["properties"][field]
            assert "anyOf" not in found, (name, field)
            assert (found["type"], found["format"]) == ("string", "date-time"), (name, field)
    # 다른 필드에는 시각의 형식이 없다. 시각이 아닌 필드를 시각으로 실으면 실패한다.
    for name, schema in schemas.items():
        dated = {field for field, found in schema["properties"].items() if "format" in found}
        assert dated == time_fields.get(name, set()), name


def test_earlier_routes_documentation_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """TC-5.6.9. 곡 조회를 더해도 Epic 4의 일곱 경로와 묶음 적재의 문서는 그대로다.

    곡 조회 라우터를 빈 라우터로 바꿔 만든 앱의 문서와 견준다. operation과, 그것이 가리키는 스키마가
    모두 같아야 한다. 응답 형식의 이름이 겹쳐 앞의 스키마 이름이 바뀌면 여기서 드러난다.
    """
    with TestClient(create_app()) as client:
        document = client.get(OPENAPI_PATH).json()
    monkeypatch.setattr("app.main.admin_tracks_router", APIRouter())
    with TestClient(create_app()) as client:
        baseline = client.get(OPENAPI_PATH).json()

    # 전제: 견주는 앱에는 곡 조회 경로가 없다.
    assert LIST_PATH in document["paths"]
    assert LIST_PATH not in baseline["paths"]
    checked = [("GET", path) for path in EPIC4_PATHS] + [("POST", BUNDLES_PATH)]
    for method, path in checked:
        found = operation(document, method, path)
        assert found == operation(baseline, method, path), path
        for name in schemas_reachable_from(document, found):
            assert (
                document["components"]["schemas"][name] == baseline["components"]["schemas"][name]
            ), (path, name)


def test_actual_responses_match_the_documented_schemas(app: FastAPI, client: TestClient) -> None:
    """TC-5.6.9. 성공, 관문, 검증, 없는 대상, 음원 저장소 실패의 실제 응답이 문서에 맞는다."""
    document = client.get(OPENAPI_PATH).json()
    cases: list[tuple[str, str, str | None]] = [
        (LIST_PATH, LIST_PATH, ADMIN_TOKEN),
        (TRACK_PATH, TRACK_URL, ADMIN_TOKEN),
        (VERSION_PATH, f"{TRACK_URL}/versions/2", ADMIN_TOKEN),
        (VERSION_PATH, f"{TRACK_URL}/versions/1", ADMIN_TOKEN),
        (VERSION_PATH, "/api/admin/tracks/track_c/versions/1", ADMIN_TOKEN),
        (TRACK_PATH, MISSING_URLS[TRACK_PATH], ADMIN_TOKEN),
        (VERSION_PATH, MISSING_URLS[VERSION_PATH], ADMIN_TOKEN),
        (VERSION_PATH, f"{TRACK_URL}/versions/abc", ADMIN_TOKEN),
        (LIST_PATH, f"{LIST_PATH}?limit=0", ADMIN_TOKEN),
    ]
    cases += [
        (path, MISSING_URLS[path], token)
        for path in ADMIN_TRACK_PATHS
        for token in (None, LEFT_TOKEN, USER_TOKEN)
    ]

    statuses: list[int] = []
    for path, url, token in cases:
        response = get(client, url, token=token)
        statuses.append(response.status_code)
        responses = operation(document, "GET", path)["responses"]
        assert str(response.status_code) in responses, (url, response.status_code)
        schema = response_schema(document, responses[str(response.status_code)])
        assert mismatches(document, schema, response.json()) == [], (url, token)

    failing = FakeObjectStorage(error=ObjectStorageError(STORAGE_FAILURE))
    app.dependency_overrides[get_object_storage] = lambda: failing
    with TestClient(app, raise_server_exceptions=False) as failing_client:
        response = get(failing_client, TRACK_URL)
    statuses.append(response.status_code)
    assert conforms_to_documented_error(document, "GET", TRACK_PATH, 500, response.json()) == []

    # 전제: 여섯 가지 상태를 모두 대조했다.
    assert set(statuses) == {200, 400, 401, 403, 404, 500}


def test_epic1_gate_tests_pass_without_changing_the_public_routes() -> None:
    """TC-5.6.9. 공개 경로의 목록은 그대로이고, 세 경로가 Epic 1의 두 관문 검사에 걸린다.

    TC-1.5.2와 TC-1.5.4의 검사 함수(tests/test_main_routes.py)를 그대로 돌린다.
    """
    app = create_app()
    found = {endpoint.key for endpoint in endpoints(app)}

    assert PUBLIC_ROUTES == EPIC1_PUBLIC_ROUTES
    assert {("GET", path) for path in ADMIN_TRACK_PATHS} <= found
    assert {("GET", path) for path in ADMIN_TRACK_PATHS}.isdisjoint(PUBLIC_ROUTES)
    assert unauthenticated_failures(app) == []
    assert origin_check_failures(app) == []


# --- TC-5.6.10 ----------------------------------------------------------------


def admin_files() -> list[Path]:
    paths = sorted(ADMIN_DIR.glob("*.py"))
    # 전제: 훑는 파일이 맞다. 하나도 읽지 못하면 아래 검사는 언제나 초록이다.
    assert {path.name for path in paths} >= {
        *BUNDLE_FILES,
        *BOOKS_FILES,
        "tracks_router.py",
        "tracks_service.py",
        "tracks_schemas.py",
    }
    return paths


def names_under(modules: set[str], package: str) -> set[str]:
    """modules 가운데 package이거나 그 아래의 것."""
    return {name for name in modules if name == package or name.startswith(f"{package}.")}


def test_tracks_service_does_not_import_storage_implementations() -> None:
    """TC-5.6.10. 조회 service는 SQLAlchemy, 어댑터, 음악과 책의 기능 폴더를 import하지 않는다."""
    modules = imported_modules(ADMIN_DIR / "tracks_service.py")

    assert "app.core.ports" in modules
    for package in ("sqlalchemy", "app.adapters", "app.music", "app.books"):
        assert names_under(modules, package) == set(), package


def test_only_the_two_routers_import_music_and_only_its_repository() -> None:
    """TC-5.6.10. app/admin/에서 app.music을 import하는 곳은 router.py와 tracks_router.py뿐이고,
    둘 다 app/music/repository.py의 것만 가져온다. 어댑터를 import하는 파일은 없다."""
    admin_files()

    assert admin_files_importing("app.music") == {"router.py", "tracks_router.py"}
    for name in ("router.py", "tracks_router.py"):
        found = names_under(imported_modules(ADMIN_DIR / name), "app.music")
        assert found, name
        assert all(module.startswith("app.music.repository") for module in found), (name, found)
    assert names_under(imported_modules(ADMIN_DIR / "tracks_router.py"), "app.music") == {
        "app.music.repository",
        "app.music.repository.MusicRepository",
        "app.music.repository.get_music_repository",
    }
    assert admin_files_importing("app.adapters") == set()


def is_tracks_route(path: str) -> bool:
    return path.startswith("/tracks") or "/admin/tracks" in path


def test_route_path_detector_finds_a_tracks_route(tmp_path: Path) -> None:
    """route_paths가 /tracks로 시작하는 GET 경로를 실제로 찾아낸다."""
    source = tmp_path / "module.py"
    source.write_text(
        '@router.get("/tracks/{track_id}")\nasync def f(): ...\n'
        'other.add_api_route("/api/admin/tracks", f)\n',
        encoding="utf-8",
    )

    assert [path for path in route_paths(source) if is_tracks_route(path)] == [
        "/tracks/{track_id}",
        "/api/admin/tracks",
    ]


def test_bundle_and_books_files_have_no_tracks_routes() -> None:
    """TC-5.6.10. 묶음 적재의 파일과 books_로 시작하는 파일에 /tracks 경로가 없다.

    앱에 등록된 곡 조회 경로의 함수는 모두 tracks_router.py에 있다.
    """
    admin_files()
    for name in (*BUNDLE_FILES, *BOOKS_FILES):
        found = [path for path in route_paths(ADMIN_DIR / name) if is_tracks_route(path)]
        assert found == [], (name, found)

    modules = {
        (method, route.path): route.endpoint.__module__
        for route in iter_route_contexts(create_app().routes)
        if route.path is not None and route.methods is not None
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    admin_tracks = {
        key: module for key, module in modules.items() if key[1].startswith("/api/admin/tracks")
    }
    assert set(admin_tracks) == {("GET", path) for path in ADMIN_TRACK_PATHS}
    assert set(admin_tracks.values()) == {"app.admin.tracks_router"}
