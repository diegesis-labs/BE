"""관리자용 책 조회 경로(app/admin/books_router.py)의 단위 테스트.

docs/backlog/epic-4/testcase.md의 TC-4.5.2, TC-4.5.10, TC-4.5.11(문서), TC-4.5.12를 확인한다.
계약은 docs/API.md 4.11절이다. 실제 데이터베이스에서의 응답은
tests/admin/test_books_router_integration.py가 본다.

- 앱은 create_app()으로 만든다. 경로를 따로 만든 앱에만 붙여서 확인하면, create_app()이 경로를
  등록하지 않아도 초록이 되기 때문이다.
- 책 읽기는 app.dependency_overrides[get_books_repository]로 FakeBookInspector를, 관문이 로그인
  상태를 찾는 곳(get_login_lookup)에는 FakeAuthStore를 끼운다. 그래서 데이터베이스에 닿지 않는다.
  닿으면 app_env의 닿지 않는 DATABASE_URL 때문에 연결 오류로 드러난다.
- 가짜가 답하는 책은 tests/support/inspected_books.py의 full_inspector()다. sample-novel의 버전 1과
  2, 그 챕터들이 있으므로, 정수가 아닌 표기를 1로 잘못 받는 구현은 400이 아니라 200을 응답해
  드러난다. 관문 테스트의 주소는 가짜에 없는 책(no-such-book)이며, 관리자가 부르면 404다.
- "가짜가 불리지 않았다"는 inspector.calls == []로 확인한다. 관리자가 부르면 calls에 그 호출이
  남는다는 것을 함께 보아, 빈 calls가 관문 때문이라는 것을 확인한다.
- 쿠키는 Cookie 헤더로 직접 붙인다. 네 경로 모두 GET이므로 Origin을 붙이지 않는다.
"""

import ast
import logging
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from app.admin.books_schemas import AdminMentionedTrack
from app.books.repository import get_books_repository
from app.core import security
from app.core.gate import get_login_lookup
from app.core.ports import MentionedTrack, StreamingTrackRef
from app.core.streaming import streaming_fields
from app.main import create_app
from tests.support.auth_fakes import FakeAuthStore
from tests.support.books import FakeBookInspector
from tests.support.imports import imported_modules
from tests.support.inspected_books import full_inspector, sample_chapter, sample_version
from tests.support.openapi import (
    SCHEMA_PREFIX,
    conforms_to_documented_error,
    documented_errors,
    operation,
    resolve,
    response_schema,
)
from tests.support.streaming import ID1

pytestmark = pytest.mark.usefixtures("app_env")

REPO_ROOT = Path(__file__).resolve().parents[2]
ADMIN_DIR = REPO_ROOT / "app" / "admin"
# 묶음 적재의 파일(ADR-048). 조회의 코드를 넣지 않는다(ADR-056).
BUNDLE_FILES = ("router.py", "service.py", "schemas.py", "validation.py")

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

# 문서에 실린 경로의 모양.
LIST_PATH = "/api/admin/books"
BOOK_PATH = "/api/admin/books/{book_id}"
VERSION_PATH = "/api/admin/books/{book_id}/versions/{version_no}"
CHAPTER_PATH = "/api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}"
ADMIN_BOOK_PATHS = (LIST_PATH, BOOK_PATH, VERSION_PATH, CHAPTER_PATH)
READER_CHAPTER_PATH = "/api/books/{book_id}/chapters/{chapter_no}"
BUNDLES_PATH = "/api/admin/bundles"

# 부르는 주소. 관문 테스트의 책은 가짜에 없다.
MISSING = "no-such-book"
MISSING_URLS = {
    LIST_PATH: LIST_PATH,
    BOOK_PATH: f"/api/admin/books/{MISSING}",
    VERSION_PATH: f"/api/admin/books/{MISSING}/versions/1",
    CHAPTER_PATH: f"/api/admin/books/{MISSING}/versions/1/chapters/1",
}
# 관리자가 MISSING_URLS를 부르면 가짜에 남는 호출.
MISSING_CALLS: dict[str, tuple[object, ...]] = {
    LIST_PATH: ("inspect_books",),
    BOOK_PATH: ("inspect_book", MISSING),
    VERSION_PATH: ("inspect_version", MISSING, 1),
    CHAPTER_PATH: ("inspect_chapter", MISSING, 1, 1),
}

SAMPLE_URL = "/api/admin/books/sample-novel"

ADMIN_EMAIL = "admin@example.com"
USER_EMAIL = "reader@example.com"
# 로그인한 뒤에 허용 목록에서 빠진 사람.
LEFT_EMAIL = "left@example.com"
# 쿠키 값은 서로 다르고 다른 문자열과 겹치지 않게 둔다.
ADMIN_TOKEN = "adminBooksRouterAdminToken4e2a"
USER_TOKEN = "adminBooksRouterUserToken8d1c"
LEFT_TOKEN = "adminBooksRouterLeftToken6b7f"

# 정수가 아닌 경로의 번호(TC-4.5.10, ADR-058)와, 그때 detail의 field가 가리킬 매개변수.
NOT_INTEGER_CASES = (
    (f"{SAMPLE_URL}/versions/abc", VERSION_PATH, "version_no"),
    (f"{SAMPLE_URL}/versions/1.5", VERSION_PATH, "version_no"),
    (f"{SAMPLE_URL}/versions/+1", VERSION_PATH, "version_no"),
    (f"{SAMPLE_URL}/versions/abc/chapters/1", CHAPTER_PATH, "version_no"),
    (f"{SAMPLE_URL}/versions/1/chapters/abc", CHAPTER_PATH, "chapter_no"),
    (f"{SAMPLE_URL}/versions/1/chapters/1.0", CHAPTER_PATH, "chapter_no"),
)

# 응답 형식마다 계약(API.md 4.11절)의 필드.
BOOK_LIST_ITEM_FIELDS = {
    "id",
    "title",
    "author",
    "language",
    "current_version_no",
    "version_count",
    "created_at",
    "updated_at",
}
VERSION_ITEM_FIELDS = {"version_no", "is_current", "created_at"}
BOOK_FIELDS = {"id", "title", "author", "language", "created_at", "updated_at", "versions"}
VERSION_CHAPTER_FIELDS = {
    "chapter_no",
    "title",
    "first_sentence_idx",
    "last_sentence_idx",
    "scene_count",
}
EMBEDDING_MODEL_FIELDS = {"name", "dim", "scene_count"}
VERSION_FIELDS = {
    "book_id",
    "version_no",
    "is_current",
    "created_at",
    "chapter_count",
    "sentence_count",
    "scene_count",
    "chapters",
    "embedding_models",
}
MENTIONED_TRACK_FIELDS = {"title", "artist", "spotify_track_id"}
SCENE_FIELDS = {
    "id",
    "start_sentence_idx",
    "end_sentence_idx",
    "caption",
    "valence",
    "arousal",
    "tags",
    "gems",
    "mentioned_tracks",
    "embedding_models",
}
CHAPTER_FIELDS = {
    "book_id",
    "version_no",
    "chapter_no",
    "title",
    "first_sentence_idx",
    "last_sentence_idx",
    "paragraphs",
    "scenes",
}

# 관문이 내는 오류와 500. 관리자 관문은 사용자 관문을 먼저 거친다.
ADMIN_GATE_ERRORS = {
    401: {"NOT_AUTHENTICATED"},
    403: {"NOT_ALLOWED", "ADMIN_ONLY"},
    500: {"INTERNAL_ERROR"},
}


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
def inspector() -> FakeBookInspector:
    return full_inspector()


@pytest.fixture
def app(auth_store: FakeAuthStore, inspector: FakeBookInspector) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: auth_store
    app.dependency_overrides[get_books_repository] = lambda: inspector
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
    """네 경로의 응답 형식 열 가지. 이름은 app/admin/books_schemas.py의 클래스 이름이다."""
    book_list = ok_schema(document, LIST_PATH)
    book = ok_schema(document, BOOK_PATH)
    version = ok_schema(document, VERSION_PATH)
    chapter = ok_schema(document, CHAPTER_PATH)
    scene = items_of(document, chapter, "scenes")
    return {
        "AdminBookListResponse": book_list,
        "AdminBookListItem": items_of(document, book_list, "books"),
        "AdminBookResponse": book,
        "AdminBookVersionItem": items_of(document, book, "versions"),
        "AdminVersionResponse": version,
        "AdminVersionChapterItem": items_of(document, version, "chapters"),
        "AdminVersionEmbeddingModel": items_of(document, version, "embedding_models"),
        "AdminChapterResponse": chapter,
        "AdminScene": scene,
        "AdminMentionedTrack": items_of(document, scene, "mentioned_tracks"),
    }


# --- TC-4.5.2 -----------------------------------------------------------------


@pytest.mark.parametrize("path", ADMIN_BOOK_PATHS)
def test_only_admins_reach_the_store_and_others_cannot_tell_whether_the_book_exists(
    client: TestClient, inspector: FakeBookInspector, path: str
) -> None:
    """TC-4.5.2. 관리자 관문이 저장소보다 먼저다. 없는 책이어도 관리자가 아니면 404가 아니다."""
    url = MISSING_URLS[path]

    assert_error(get(client, url, token=None), 401, "NOT_AUTHENTICATED")
    assert_error(get(client, url, token=LEFT_TOKEN), 403, "NOT_ALLOWED")
    assert_error(get(client, url, token=USER_TOKEN), 403, "ADMIN_ONLY")
    assert inspector.calls == []

    # 전제: 관리자가 부르면 그 경로가 저장소에 닿는다. 그래서 위의 빈 calls는 관문 때문이다.
    admin = get(client, url, token=ADMIN_TOKEN)

    if path == LIST_PATH:
        assert admin.status_code == 200, admin.text
    else:
        assert_error(admin, 404, "NOT_FOUND")
    assert inspector.calls == [MISSING_CALLS[path]]


# --- TC-4.5.10 ----------------------------------------------------------------


@pytest.mark.parametrize(("url", "path", "field"), NOT_INTEGER_CASES)
def test_number_that_is_not_an_integer_is_a_validation_error(
    client: TestClient, inspector: FakeBookInspector, url: str, path: str, field: str
) -> None:
    """TC-4.5.10. 404나 FastAPI의 기본 422가 아니라 400이고, 저장소를 부르지 않는다."""
    response = get(client, url)

    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "VALIDATION_ERROR"
    assert field in {item["field"] for item in body["detail"]}, body
    assert inspector.calls == []


def test_gate_comes_before_the_number_check(
    client: TestClient, inspector: FakeBookInspector
) -> None:
    """TC-4.5.10의 마지막 경우. 역할이 user인 사람이 versions/abc를 부르면 400이 아니라 403이다."""
    url = f"{SAMPLE_URL}/versions/abc"

    assert_error(get(client, url, token=USER_TOKEN), 403, "ADMIN_ONLY")
    assert_error(get(client, url, token=None), 401, "NOT_AUTHENTICATED")
    assert inspector.calls == []


# --- 레코드를 응답으로 바꾸기 ---------------------------------------------------------


def test_version_summary_is_the_record_in_the_contract_shape(client: TestClient) -> None:
    """경로는 저장소가 돌려준 버전 요약을 바꾸지 않고 계약의 모양으로 담는다."""
    record = sample_version(1)

    response = get(client, f"{SAMPLE_URL}/versions/1")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "book_id": record.book_id,
        "version_no": record.version_no,
        "is_current": record.is_current,
        "created_at": record.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "chapter_count": record.chapter_count,
        "sentence_count": record.sentence_count,
        "scene_count": record.scene_count,
        "chapters": [
            {
                "chapter_no": chapter.chapter_no,
                "title": chapter.title,
                "first_sentence_idx": chapter.first_sentence_idx,
                "last_sentence_idx": chapter.last_sentence_idx,
                "scene_count": chapter.scene_count,
            }
            for chapter in record.chapters
        ],
        "embedding_models": [
            {"name": model.name, "dim": model.dim, "scene_count": model.scene_count}
            for model in record.embedding_models
        ],
    }


def test_chapter_scenes_carry_the_bundle_scene_id_and_nulls(client: TestClient) -> None:
    """장면의 id는 묶음의 장면 ID이고, 없는 평가 라벨과 아티스트는 빼지 않고 null로 담는다."""
    record = sample_chapter(2, 1)

    response = get(client, f"{SAMPLE_URL}/versions/2/chapters/1")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "book_id": record.book_id,
        "version_no": record.version_no,
        "chapter_no": record.chapter_no,
        "title": record.title,
        "first_sentence_idx": record.first_sentence_idx,
        "last_sentence_idx": record.last_sentence_idx,
        "paragraphs": list(record.paragraphs),
        "scenes": [
            {
                "id": scene.external_id,
                "start_sentence_idx": scene.start_sentence_idx,
                "end_sentence_idx": scene.end_sentence_idx,
                "caption": scene.caption,
                "valence": scene.valence,
                "arousal": scene.arousal,
                "tags": None if scene.tags is None else list(scene.tags),
                "gems": None if scene.gems is None else list(scene.gems),
                "mentioned_tracks": [
                    {"title": track.title, "artist": track.artist, "spotify_track_id": None}
                    for track in scene.mentioned_tracks
                ],
                "embedding_models": list(scene.embedding_models),
            }
            for scene in record.scenes
        ],
    }
    [_, second] = response.json()["scenes"]
    assert second["valence"] is None and second["tags"] is None
    assert second["mentioned_tracks"][1] == {
        "title": "Michelle",
        "artist": None,
        "spotify_track_id": None,
    }


def test_chapter_route_does_not_log_the_text_or_captions(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """책의 본문과 캡션을 로그에 남기지 않는다(E4 "못 박을 것"). 200 챕터 응답의 로그를 본다.

    service의 같은 검사(tests/admin/test_books_service.py)는 경로가 남기는 로그를 보지 못한다.
    """
    record = sample_chapter(2, 1)
    texts = [
        cast(Mapping[str, str], sentence)["text"]
        for paragraph in record.paragraphs
        for sentence in cast(Sequence[object], paragraph["sentences"])
    ]
    captions = [scene.caption for scene in record.scenes]
    caplog.set_level(logging.DEBUG)

    response = get(client, f"{SAMPLE_URL}/versions/2/chapters/1")

    assert response.status_code == 200, response.text
    # 전제: 응답에는 그 본문과 캡션이 모두 있다.
    body = response.json()
    sent = [sentence["text"] for item in body["paragraphs"] for sentence in item["sentences"]]
    assert texts and sent == texts
    assert captions and [scene["caption"] for scene in body["scenes"]] == captions
    for value in (*texts, *captions):
        assert value not in caplog.text, value


# --- TC-6.1.9 (응답) ------------------------------------------------------------

# TC-6.1.4의 장면이 저장소에서 읽힌 모양. 쌍이 없는 곡(아티스트 있음), 쌍이 없는 곡(아티스트 없음),
# 쌍이 (spotify, ID1)인 곡, 다시 쌍이 (spotify, ID1)인 곡이다. 제목은 넷이 서로 다르다.
FOUR_TRACKS = (
    MentionedTrack(title="Song A", artist="Artist A", refs=()),
    MentionedTrack(title="Song B", artist=None, refs=()),
    MentionedTrack(
        title="Song C",
        artist="Artist C",
        refs=(StreamingTrackRef(service="spotify", track_id=ID1),),
    ),
    MentionedTrack(
        title="Song D", artist=None, refs=(StreamingTrackRef(service="spotify", track_id=ID1),)
    ),
)


def test_chapter_mentioned_tracks_carry_the_track_id_or_null_in_the_stored_order(
    client: TestClient, inspector: FakeBookInspector
) -> None:
    """TC-6.1.9. 언급된 곡마다 키가 정확히 title, artist, spotify_track_id이고 값이 없으면 null이다.

    기대값은 글자 그대로 적는다. 등록표의 기능(fields_from_refs)으로 만들면 경로와 등록표가 함께
    틀려도 초록이다. 목록을 통째로 견주므로, null인 필드를 빼거나, 언제나 null을 담거나, 빈 문자열을
    담거나, 같은 ID의 곡을 하나로 줄이거나, 순서를 바꾸거나, 계약에 없는 필드를 더하면 실패한다.
    """
    record = sample_chapter(2, 1)
    first, *others = record.scenes
    inspector.chapters = (
        replace(record, scenes=(replace(first, mentioned_tracks=FOUR_TRACKS), *others)),
    )

    response = get(client, f"{SAMPLE_URL}/versions/2/chapters/1")

    assert response.status_code == 200, response.text
    scene = response.json()["scenes"][0]
    assert scene["id"] == first.external_id
    assert scene["mentioned_tracks"] == [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": None},
        {"title": "Song B", "artist": None, "spotify_track_id": None},
        {"title": "Song C", "artist": "Artist C", "spotify_track_id": ID1},
        {"title": "Song D", "artist": None, "spotify_track_id": ID1},
    ]
    assert [set(track) for track in scene["mentioned_tracks"]] == [MENTIONED_TRACK_FIELDS] * 4
    assert inspector.calls == [("inspect_chapter", "sample-novel", 2, 1)]


def test_every_registry_field_is_declared_on_the_mentioned_track_response() -> None:
    """등록표의 모든 필드가 응답 형식(AdminMentionedTrack)에 선언되어 있다(ADR-075의 "고칠 곳").

    서비스를 더할 때 표에만 줄을 더하고 응답 형식의 선언을 빠뜨리면, 그 서비스의 곡 ID가 응답에서
    조용히 빠진다.
    """
    fields = streaming_fields()

    # 전제: 표에 필드가 있다. 비어 있으면 아래 검사는 언제나 초록이다.
    assert fields
    assert set(fields) <= set(AdminMentionedTrack.model_fields)


def test_books_router_does_not_name_any_streaming_service() -> None:
    """경로 파일에는 서비스의 이름도 필드의 이름도 없다. 값은 등록표로 쌍에서 꺼낸다(ADR-075).

    주석과 독스트링까지 보며, 대소문자를 가리지 않는다.
    """
    source = (ADMIN_DIR / "books_router.py").read_text(encoding="utf-8")

    # 전제: 읽은 파일이 챕터 조회의 경로 파일이다.
    assert "def get_chapter(" in source
    assert "spotify" not in source.lower()


# --- TC-4.5.11 (문서) ------------------------------------------------------------


def test_four_routes_are_documented_with_get_only(document: dict[str, Any]) -> None:
    """TC-4.5.11. 네 경로가 문서에 있고 메서드는 GET뿐이다."""
    for path in ADMIN_BOOK_PATHS:
        assert set(document["paths"][path]) == {"get"}, path


def test_routes_document_exactly_the_errors_they_can_return(document: dict[str, Any]) -> None:
    """TC-4.5.11. 404는 책 목록을 뺀 세 경로에, 400은 version_no를 받는 두 경로에만 있다.

    책 정보의 book_id는 제약 없는 문자열이라서 검증이 실패할 수 없으므로 400이 없다(ADR-057).
    ORIGIN_MISMATCH는 GET이므로 없다.
    """
    not_found = {404: {"NOT_FOUND"}}
    validation = {400: {"VALIDATION_ERROR"}}

    assert documented_errors(document, "GET", LIST_PATH) == ADMIN_GATE_ERRORS
    assert documented_errors(document, "GET", BOOK_PATH) == {**ADMIN_GATE_ERRORS, **not_found}
    for path in (VERSION_PATH, CHAPTER_PATH):
        assert documented_errors(document, "GET", path) == {
            **ADMIN_GATE_ERRORS,
            **validation,
            **not_found,
        }, path


def test_response_schemas_have_exactly_the_contract_fields_all_required(
    document: dict[str, Any],
) -> None:
    """응답의 스키마에 계약의 필드만 있고 모두 필수다. 기본값이 있으면 필수가 아니게 된다."""
    expected = {
        "AdminBookListResponse": {"books"},
        "AdminBookListItem": BOOK_LIST_ITEM_FIELDS,
        "AdminBookResponse": BOOK_FIELDS,
        "AdminBookVersionItem": VERSION_ITEM_FIELDS,
        "AdminVersionResponse": VERSION_FIELDS,
        "AdminVersionChapterItem": VERSION_CHAPTER_FIELDS,
        "AdminVersionEmbeddingModel": EMBEDDING_MODEL_FIELDS,
        "AdminChapterResponse": CHAPTER_FIELDS,
        "AdminScene": SCENE_FIELDS,
        "AdminMentionedTrack": MENTIONED_TRACK_FIELDS,
    }

    schemas = response_schemas(document)

    assert set(schemas) == set(expected)
    for name, schema in schemas.items():
        assert schema["type"] == "object", name
        assert set(schema["properties"]) == expected[name], name
        assert set(schema["required"]) == expected[name], name


def test_response_schemas_are_named_after_their_classes(document: dict[str, Any]) -> None:
    """TC-4.5.11. 응답 형식은 클래스 이름 그대로 실리고, 모듈 경로가 붙은 이름은 없다.

    다른 폴더의 응답 형식과 이름이 겹치면 FastAPI가 이름에 모듈 경로(app__...)를 붙인다.
    """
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


def test_exactly_the_contract_nullable_fields_are_documented_as_nullable(
    document: dict[str, Any],
) -> None:
    """TC-4.5.11, TC-6.1.9. author, 평가 라벨 네 필드, mentioned_tracks의 artist와
    spotify_track_id만 null이 될 수 있다.

    null이 될 수 있는 필드를 문서에 null이 될 수 없다고 실으면, 프론트엔드가 만든 타입이 실제 응답과
    어긋난다. 빈 목록으로 담는 mentioned_tracks, scenes, embedding_models는 null이 될 수 없다.
    """
    string = {"type": "string"}
    strings = {"type": "array", "items": {"type": "string"}}
    nullable = {
        "AdminBookListItem": {"author": string},
        "AdminBookResponse": {"author": string},
        "AdminScene": {
            "valence": {"type": "number"},
            "arousal": {"type": "number"},
            "tags": strings,
            "gems": strings,
        },
        "AdminMentionedTrack": {"artist": string, "spotify_track_id": string},
    }

    for name, schema in response_schemas(document).items():
        found = {
            field: other
            for field, property_schema in schema["properties"].items()
            if (other := null_or(document, property_schema)) is not None
        }
        assert found == nullable.get(name, {}), name


def test_time_fields_are_documented_as_date_time_strings(document: dict[str, Any]) -> None:
    """TC-4.5.11. 시각 필드는 date-time 형식의 문자열이며 null이 될 수 없다(ADR-055)."""
    time_fields = {
        "AdminBookListItem": {"created_at", "updated_at"},
        "AdminBookResponse": {"created_at", "updated_at"},
        "AdminBookVersionItem": {"created_at"},
        "AdminVersionResponse": {"created_at"},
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


def test_admin_and_reader_chapters_share_the_paragraph_schema(document: dict[str, Any]) -> None:
    """TC-4.5.11. 두 챕터 응답의 paragraphs가 공통 층의 Paragraph 하나를 가리킨다(ADR-059)."""
    paragraph_ref = {"$ref": f"{SCHEMA_PREFIX}Paragraph"}

    for path in (CHAPTER_PATH, READER_CHAPTER_PATH):
        paragraphs = ok_schema(document, path)["properties"]["paragraphs"]
        assert paragraphs["type"] == "array", path
        assert paragraphs["items"] == paragraph_ref, path
    # 문단과 문장의 스키마는 하나씩뿐이다. 다시 선언하면 이름이 다른 같은 모양의 스키마가 생긴다.
    names = document["components"]["schemas"]
    assert sorted(name for name in names if "Paragraph" in name or "Sentence" in name) == [
        "Paragraph",
        "Sentence",
    ]


def schemas_reachable_from(document: Mapping[str, Any], value: object) -> set[str]:
    """value 안의 $ref가 가리키는 스키마의 이름. 가리킨 스키마 안의 $ref까지 따라간다."""
    found: set[str] = set()
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, dict):
            ref = current.get("$ref")
            if isinstance(ref, str) and ref.startswith(SCHEMA_PREFIX):
                name = ref.removeprefix(SCHEMA_PREFIX)
                if name not in found:
                    found.add(name)
                    pending.append(document["components"]["schemas"][name])
            pending.extend(current.values())
        elif isinstance(current, list):
            pending.extend(current)
    return found


def test_bundle_upload_documentation_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """TC-4.5.11. 조회 경로를 더해도 POST /api/admin/bundles의 문서(TC-3.5.14)는 그대로다.

    조회 라우터를 빈 라우터로 바꿔 만든 앱의 문서와 견준다. 그 operation과, 그것이 가리키는 스키마가
    모두 같아야 한다. 응답 형식의 이름이 겹쳐 묶음 적재의 스키마 이름이 바뀌면 여기서 드러난다.
    """
    with TestClient(create_app()) as client:
        document = client.get(OPENAPI_PATH).json()
    monkeypatch.setattr("app.main.admin_books_router", APIRouter())
    with TestClient(create_app()) as client:
        baseline = client.get(OPENAPI_PATH).json()

    # 전제: 견주는 앱에는 조회 경로가 없다.
    assert LIST_PATH in document["paths"]
    assert LIST_PATH not in baseline["paths"]
    bundle_operation = operation(document, "POST", BUNDLES_PATH)
    assert bundle_operation == operation(baseline, "POST", BUNDLES_PATH)
    reachable = schemas_reachable_from(document, bundle_operation)
    assert {"BookBundleLoadResponse", "MusicBundleLoadResponse"} <= reachable
    for name in reachable:
        assert document["components"]["schemas"][name] == baseline["components"]["schemas"][name]


def test_actual_gate_and_validation_errors_match_the_documented_schema(
    client: TestClient, document: dict[str, Any]
) -> None:
    """TC-4.5.11. 관문과 번호 검사가 내는 실제 오류 응답이 그 경로의 문서 스키마에 맞는다."""
    cases = [
        (path, MISSING_URLS[path], token)
        for path in ADMIN_BOOK_PATHS
        for token in (None, LEFT_TOKEN, USER_TOKEN)
    ]
    cases += [(path, url, ADMIN_TOKEN) for url, path, _ in NOT_INTEGER_CASES]

    statuses: list[int] = []
    for path, url, token in cases:
        response = get(client, url, token=token)
        statuses.append(response.status_code)
        problems = conforms_to_documented_error(
            document, "GET", path, response.status_code, response.json()
        )
        assert problems == [], (url, token, problems)

    # 전제: 세 가지 오류를 모두 대조했다.
    assert set(statuses) == {400, 401, 403}


# --- TC-4.5.12 ----------------------------------------------------------------


def admin_files() -> list[Path]:
    paths = sorted(ADMIN_DIR.glob("*.py"))
    # 전제: 훑는 파일이 맞다. 하나도 읽지 못하면 아래 검사는 언제나 초록이다.
    assert {path.name for path in paths} >= {*BUNDLE_FILES, "books_service.py"}
    return paths


def names_under(modules: set[str], package: str) -> set[str]:
    """modules 가운데 package이거나 그 아래의 것."""
    return {name for name in modules if name == package or name.startswith(f"{package}.")}


def test_books_service_depends_only_on_the_common_layer() -> None:
    """TC-4.5.12. 조회 service는 저장소의 구현체, SQLAlchemy, 어댑터를 모른다(ADR-056)."""
    modules = imported_modules(ADMIN_DIR / "books_service.py")

    assert "app.core.ports" in modules
    for package in ("sqlalchemy", "app.adapters", "app.books", "fastapi"):
        assert names_under(modules, package) == set(), package


def test_only_the_two_routers_import_books_and_only_its_repository() -> None:
    """TC-4.5.12. app/admin/에서 app.books를 import하는 곳은 두 경로의 저장소 의존성뿐이다.

    응답 형식을 app/books/schemas.py에서, service를 app/books/service.py에서 가져오면 실패한다
    (ADR-048, ADR-056). 어댑터를 아는 곳은 app/main.py뿐이다.
    """
    books_imports = {
        path.name: names_under(imported_modules(path), "app.books") for path in admin_files()
    }

    assert {name for name, found in books_imports.items() if found} == {
        "router.py",
        "books_router.py",
    }
    for name in ("router.py", "books_router.py"):
        assert all(module.startswith("app.books.repository") for module in books_imports[name]), (
            name,
            books_imports[name],
        )
    assert books_imports["books_router.py"] == {
        "app.books.repository",
        "app.books.repository.BooksRepository",
        "app.books.repository.get_books_repository",
    }
    for path in admin_files():
        assert names_under(imported_modules(path), "app.adapters") == set(), path.name


def test_paragraph_comes_from_the_common_layer_and_is_not_redeclared() -> None:
    """TC-4.5.12. 문단과 문장의 형식은 app.core.schemas에서 가져오고 app/admin/에 다시 두지
    않는다."""
    assert "app.core.schemas.Paragraph" in imported_modules(ADMIN_DIR / "books_schemas.py")
    for path in admin_files():
        classes = {
            node.name
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.ClassDef)
        }
        assert classes.isdisjoint({"Paragraph", "Sentence"}), (path.name, classes)


# 경로를 정하는 호출. @router.get(...), router.api_route(...), router.add_api_route(...)다.
ROUTE_CALLS = frozenset({"get", "api_route", "add_api_route"})


def route_paths(path: Path) -> list[str]:
    """파일에서 경로를 정하는 호출의 첫 인자인 문자열. dict.get("...")의 키도 함께 나온다."""
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ROUTE_CALLS
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            found.append(node.args[0].value)
    return found


def is_books_route(path: str) -> bool:
    return path.startswith("/books") or "/admin/books" in path


def test_route_path_detector_finds_a_books_route(tmp_path: Path) -> None:
    """route_paths가 /books로 시작하는 GET 경로를 실제로 찾아낸다."""
    source = tmp_path / "module.py"
    source.write_text(
        '@router.get("/books/{book_id}")\nasync def f(): ...\nx = {}.get("files")\n',
        encoding="utf-8",
    )

    assert [path for path in route_paths(source) if is_books_route(path)] == ["/books/{book_id}"]


def test_bundle_files_have_no_books_routes() -> None:
    """TC-4.5.12. 묶음 적재의 네 파일에 조회 경로가 없다. 조회는 books_ 로 시작하는 파일에 둔다."""
    for name in BUNDLE_FILES:
        found = [path for path in route_paths(ADMIN_DIR / name) if is_books_route(path)]
        assert found == [], (name, found)

    # 앱에 등록된 경로로도 본다. 조회 경로의 함수는 모두 books_router.py에 있다.
    modules = {
        (method, route.path): route.endpoint.__module__
        for route in iter_route_contexts(create_app().routes)
        if route.path is not None and route.methods is not None
        for method in route.methods - {"HEAD", "OPTIONS"}
    }
    admin_books = {
        key: module for key, module in modules.items() if key[1].startswith("/api/admin/books")
    }
    assert set(admin_books) == {("GET", path) for path in ADMIN_BOOK_PATHS}
    assert set(admin_books.values()) == {"app.admin.books_router"}
    assert [key for key, module in modules.items() if module == "app.admin.router"] == [
        ("POST", BUNDLES_PATH)
    ]
