"""묶음 적재 경로(app/admin/router.py)의 단위 테스트.

docs/backlog/epic-3/testcase.md의 TC-3.5.5, TC-3.5.6, TC-3.5.11과, 관문이 본문보다 먼저라는 것,
파일의 이름과 Content-Type으로 묶음의 종류를 판단하지 않는다는 것을 확인한다. 그리고
docs/backlog/epic-5/testcase.md의 TC-5.4.23 가운데 두 종류의 실제 응답이 문서의 스키마에 맞는지를
가짜 음악 저장소와 음원 저장소로 확인한다. 계약은 docs/API.md 4.9절이다.

- 앱은 create_app()으로 만든다. 경로를 따로 만든 앱에만 붙여서 확인하면, create_app()이 경로를
  등록하지 않아도 초록이 되기 때문이다.
- 묶음 읽기는 app.dependency_overrides[get_bundle_reader]로 FakeBundleReader를, 책 저장은
  app.dependency_overrides[get_books_repository]로 FakeBookStore를 끼운다. 관문이 로그인 상태를
  찾는 곳(get_login_lookup)에는 FakeAuthStore를 끼운다. 그래서 데이터베이스에 닿지 않는다. 닿으면
  app_env의 닿지 않는 DATABASE_URL 때문에 연결 오류로 드러난다.
- 설정은 요청을 받았을 때 읽어야 한다. 그래서 설정값을 바꾸는 테스트는 앱과 TestClient를 만든 뒤에
  바꾼다.
- 상태를 바꾸는 요청이므로 Origin: TEST_FRONTEND_URL을 붙인다(API.md 2.4절). 쿠키는 Cookie 헤더로
  직접 붙인다.
"""

import dataclasses
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message

from app.admin.router import MULTIPART_OVERHEAD_BYTES, get_bundle_reader
from app.books.repository import get_books_repository
from app.core import security
from app.core.config import get_settings
from app.core.gate import get_login_lookup
from app.core.ports import BundleError, ObjectStorageError, ReadBundle
from app.core.storage import get_object_storage
from app.main import create_app
from app.music.repository import get_music_repository
from tests.support.auth_fakes import FakeAuthStore
from tests.support.bundles import (
    FakeBookStore,
    FakeBundleReader,
    normal_bundle,
    to_read_bundle,
    to_zip_bytes,
    vector_file_name,
)
from tests.support.imports import imported_modules
from tests.support.music import FakeMusicStore, FakeObjectStorage
from tests.support.music_bundles import music_to_read_bundle, normal_audio_keys, normal_music_bundle
from tests.support.openapi import conforms_to_documented_error, mismatches
from tests.support.openapi import operation as operation_of
from tests.support.openapi import response_schema as schema_of_response
from tests.support.settings import TEST_FRONTEND_URL

pytestmark = pytest.mark.usefixtures("app_env")

REPO_ROOT = Path(__file__).resolve().parents[2]
ADMIN_DIR = REPO_ROOT / "app" / "admin"

BUNDLES_PATH = "/api/admin/bundles"
OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

ADMIN_EMAIL = "admin@example.com"
USER_EMAIL = "reader@example.com"
# 쿠키 값은 서로 다르고 다른 문자열과 겹치지 않게 둔다.
ADMIN_TOKEN = "bundleRouterAdminToken3f8a"
USER_TOKEN = "bundleRouterUserToken9c2d"

MIB = 1024 * 1024
# 1MiB 그대로의 바이트. zip이 아니어도 가짜 reader는 정상 묶음을 읽은 결과를 돌려준다.
EXACTLY_ONE_MIB = bytes(range(256)) * (MIB // 256)
ONE_MIB_PLUS_ONE = EXACTLY_ONE_MIB + b"\x00"

BOUNDARY = "bundle-boundary-5e7c"
MULTIPART_CONTENT_TYPE = f"multipart/form-data; boundary={BOUNDARY}"

VALIDATION_ERROR_MESSAGE = "요청 형식이 올바르지 않습니다."
TOO_LARGE_BODY = {"code": "CONTENT_TOO_LARGE", "message": "묶음이 너무 큽니다."}


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def auth_store() -> FakeAuthStore:
    """역할이 admin인 사람과 user인 사람이 각각 로그인한 상태의 저장소."""
    store = FakeAuthStore()
    expires_at = datetime.now(UTC) + timedelta(days=1)
    for email, role, token in (
        (ADMIN_EMAIL, "admin", ADMIN_TOKEN),
        (USER_EMAIL, "user", USER_TOKEN),
    ):
        # 허용 목록에 먼저 넣는다. 허용 목록에 들어간 시각보다 먼저 만든 로그인 상태는 거절된다.
        store.allow(email, role)
        user = store.put_user(email, google_sub=f"sub-{email}")
        store.put_login_session(security.hash_token(token), user.id, expires_at)
    return store


@pytest.fixture
def reader() -> FakeBundleReader:
    return FakeBundleReader()


@pytest.fixture
def book_store() -> FakeBookStore:
    return FakeBookStore()


@pytest.fixture
def app(auth_store: FakeAuthStore, reader: FakeBundleReader, book_store: FakeBookStore) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: auth_store
    app.dependency_overrides[get_bundle_reader] = lambda: reader
    app.dependency_overrides[get_books_repository] = lambda: book_store
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def headers(token: str | None = ADMIN_TOKEN, **extra: str) -> dict[str, str]:
    found = {"Origin": TEST_FRONTEND_URL, **extra}
    if token is not None:
        found["Cookie"] = f"{SESSION_COOKIE}={token}"
    return found


def upload(
    client: TestClient,
    data: bytes,
    *,
    token: str | None = ADMIN_TOKEN,
    field: str = "file",
    filename: str = "sample-novel.zip",
    content_type: str = "application/zip",
) -> httpx.Response:
    """data를 field에 파일로 담아 multipart/form-data로 올린다. Content-Length가 붙는다."""
    return client.post(
        BUNDLES_PATH,
        files={field: (filename, data, content_type)},
        headers=headers(token),
    )


def multipart_body(
    data: bytes,
    *,
    field: str = "file",
    filename: str | None = "sample-novel.zip",
    content_type: str = "application/zip",
) -> bytes:
    """BOUNDARY로 나눈 multipart/form-data의 본문. filename이 None이면 파일이 아닌 값이다."""
    disposition = f'form-data; name="{field}"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    head = f"--{BOUNDARY}\r\nContent-Disposition: {disposition}\r\n"
    if filename is not None:
        head += f"Content-Type: {content_type}\r\n"
    return head.encode() + b"\r\n" + data + f"\r\n--{BOUNDARY}--\r\n".encode()


def in_chunks(data: bytes, size: int = 64 * 1024) -> Iterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start : start + size]


def upload_chunked(client: TestClient, body: bytes) -> httpx.Response:
    """본문을 제너레이터로 넘겨 Content-Length 없이(Transfer-Encoding: chunked) 올린다."""
    request = client.build_request(
        "POST",
        BUNDLES_PATH,
        content=in_chunks(body),
        headers=headers(**{"Content-Type": MULTIPART_CONTENT_TYPE}),
    )
    # 전제: 정말로 Content-Length 없이 보낸다. 붙어 있으면 아래 테스트는 chunked를 확인하지 않는다.
    assert "content-length" not in request.headers
    assert request.headers["transfer-encoding"] == "chunked"
    return client.send(request)


def set_max_size_mb(monkeypatch: pytest.MonkeyPatch, value: int) -> None:
    monkeypatch.setenv("BUNDLE_MAX_SIZE_MB", str(value))
    get_settings.cache_clear()


def assert_validation_error(response: httpx.Response) -> None:
    """API.md 2.3절의 VALIDATION_ERROR. detail은 file 필드를 가리키는 항목 하나다."""
    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == VALIDATION_ERROR_MESSAGE
    [item] = body["detail"]
    assert set(item) == {"field", "reason"}
    assert item["field"] == "file"
    assert isinstance(item["reason"], str) and item["reason"]


def assert_error(response: httpx.Response, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == code


# --- 성공 ----------------------------------------------------------------------


def test_normal_bundle_is_read_and_the_result_is_returned(
    client: TestClient, reader: FakeBundleReader, book_store: FakeBookStore
) -> None:
    data = to_zip_bytes(normal_bundle())

    response = upload(client, data)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "bundle_type": "book",
        "book": {"id": "sample-novel", "version_no": 1},
        "ignored_fields": [],
        "normalized_embeddings": [],
    }
    # 올린 파일의 바이트가 그대로 reader에 넘어가고, 검증을 마친 책이 저장소에 넘어간다.
    assert reader.received == [data]
    assert book_store.calls == ["list_embedding_models", "save_book_version"]


def test_response_carries_version_ignored_fields_and_normalized_embeddings(
    client: TestClient, reader: FakeBundleReader, book_store: FakeBookStore
) -> None:
    draft = normal_bundle()
    draft.scenes[0]["literary_tags"] = ["melancholy"]
    draft.scenes[2]["literary_tags"] = ["dread"]
    draft.scenes[1]["mentioned_tracks"] = [{"title": "곡", "artist": "가수", "composer": "작곡가"}]
    vector_file = vector_file_name("muq-mulan")
    scene_id, values = draft.vectors[vector_file][0]
    draft.vectors[vector_file][0] = (scene_id, [2 * value for value in values])
    reader.result = to_read_bundle(draft)
    book_store.version_no = 3

    response = upload(client, b"zip")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "bundle_type": "book",
        "book": {"id": "sample-novel", "version_no": 3},
        "ignored_fields": [
            {"file": "scenes.jsonl", "field": "literary_tags"},
            {"file": "scenes.jsonl", "field": "mentioned_tracks.composer"},
        ],
        "normalized_embeddings": [{"file": vector_file, "count": 1}],
    }


def test_file_name_and_content_type_do_not_decide_the_bundle(
    client: TestClient, reader: FakeBundleReader
) -> None:
    """판단의 근거는 manifest.json뿐이다. .txt와 text/plain이어도 그대로 reader에 넘어간다."""
    data = to_zip_bytes(normal_bundle())

    response = upload(client, data, filename="notes.txt", content_type="text/plain")

    assert response.status_code == 200, response.text
    assert reader.received == [data]


# --- TC-3.5.5 -----------------------------------------------------------------


def test_file_in_a_field_with_another_name_is_a_validation_error(
    client: TestClient, reader: FakeBundleReader, book_store: FakeBookStore
) -> None:
    """TC-3.5.5의 앞의 경우."""
    response = upload(client, to_zip_bytes(normal_bundle()), field="bundle")

    assert_validation_error(response)
    assert reader.call_count == 0
    assert book_store.calls == []


def test_json_body_is_a_validation_error(
    client: TestClient, reader: FakeBundleReader, book_store: FakeBookStore
) -> None:
    """TC-3.5.5의 뒤의 경우. file이라는 키가 있어도 multipart가 아니면 파일이 없는 것이다."""
    response = client.post(BUNDLES_PATH, json={"file": "c2FtcGxl"}, headers=headers())

    assert_validation_error(response)
    assert reader.call_count == 0
    assert book_store.calls == []


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        # 경계(boundary)가 맞지 않는 깨진 multipart
        (MULTIPART_CONTENT_TYPE, b"--other-boundary\r\nnot a part\r\n"),
        # 경계가 적히지 않은 multipart
        ("multipart/form-data", multipart_body(b"zip")),
        # file 필드가 파일이 아니라 글자인 multipart
        (MULTIPART_CONTENT_TYPE, multipart_body(b"zip", filename=None)),
        # file 필드가 글자인 urlencoded
        ("application/x-www-form-urlencoded", b"file=zip"),
        # 본문이 없는 요청
        (None, b""),
    ],
    ids=["broken-multipart", "no-boundary", "text-field", "urlencoded", "empty"],
)
def test_request_without_a_file_in_the_file_field_is_a_validation_error(
    client: TestClient,
    reader: FakeBundleReader,
    book_store: FakeBookStore,
    content_type: str | None,
    body: bytes,
) -> None:
    extra = {} if content_type is None else {"Content-Type": content_type}

    response = client.post(BUNDLES_PATH, content=body, headers=headers(**extra))

    assert_validation_error(response)
    assert reader.call_count == 0
    assert book_store.calls == []


# --- TC-3.5.6 -----------------------------------------------------------------


def test_file_larger_than_the_limit_is_too_large(
    client: TestClient,
    reader: FakeBundleReader,
    book_store: FakeBookStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-3.5.6의 첫 경우. 1MB는 1024×1024바이트다."""
    set_max_size_mb(monkeypatch, 1)

    response = upload(client, ONE_MIB_PLUS_ONE)

    assert response.status_code == 413, response.text
    assert response.json() == TOO_LARGE_BODY
    assert reader.call_count == 0
    assert book_store.calls == []


def test_file_larger_than_the_limit_is_too_large_without_content_length(
    client: TestClient,
    reader: FakeBundleReader,
    book_store: FakeBookStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-3.5.6의 둘째 경우. Content-Length가 없어도 파일의 실제 바이트 수로 판정한다."""
    set_max_size_mb(monkeypatch, 1)

    response = upload_chunked(client, multipart_body(ONE_MIB_PLUS_ONE))

    assert response.status_code == 413, response.text
    assert response.json() == TOO_LARGE_BODY
    assert reader.call_count == 0
    assert book_store.calls == []


def test_file_as_large_as_the_limit_is_accepted(
    client: TestClient, reader: FakeBundleReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-3.5.6의 마지막 경우. 상한과 같은 크기는 받는다."""
    set_max_size_mb(monkeypatch, 1)

    response = upload(client, EXACTLY_ONE_MIB, filename="random.bin")

    assert response.status_code == 200, response.text
    assert reader.received == [EXACTLY_ONE_MIB]


def test_file_as_large_as_the_limit_is_accepted_without_content_length(
    client: TestClient, reader: FakeBundleReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_max_size_mb(monkeypatch, 1)

    response = upload_chunked(client, multipart_body(EXACTLY_ONE_MIB))

    assert response.status_code == 200, response.text
    assert reader.received == [EXACTLY_ONE_MIB]


def test_body_far_larger_than_the_limit_is_rejected_while_reading(
    client: TestClient, reader: FakeBundleReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """본문이 상한에 multipart의 여유를 더한 것보다 크면, 다 읽기 전에 413으로 거절한다.

    file 필드가 없는 본문이어도 그렇다. 끝까지 읽어서 file 필드가 없다는 것을 알아내려면 상한이 없는
    본문을 모두 받아 두어야 하기 때문이다(API.md 4.9절, E3 S3.5).
    """
    set_max_size_mb(monkeypatch, 1)
    body = multipart_body(bytes(MIB + MULTIPART_OVERHEAD_BYTES), field="bundle")

    response = upload_chunked(client, body)

    assert response.status_code == 413, response.text
    assert response.json() == TOO_LARGE_BODY
    assert reader.call_count == 0


def test_limit_is_read_when_the_request_arrives(
    client: TestClient, reader: FakeBundleReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """앱을 만든 뒤에 바꾼 상한이 다음 요청부터 걸린다. 기본값(30)으로는 1MiB+1을 받는다."""
    assert upload(client, ONE_MIB_PLUS_ONE).status_code == 200

    set_max_size_mb(monkeypatch, 1)

    assert upload(client, ONE_MIB_PLUS_ONE).status_code == 413
    assert reader.call_count == 1


# --- 관문이 본문보다 먼저다 -----------------------------------------------------


def test_gate_comes_before_the_body(client: TestClient, reader: FakeBundleReader) -> None:
    """쿠키 없이 file 없는 본문을 보내면 400이 아니라 401이다. 역할이 user면 403이다."""
    no_file = multipart_body(b"zip", field="bundle")

    for token, status_code, code in (
        (None, 401, "NOT_AUTHENTICATED"),
        (USER_TOKEN, 403, "ADMIN_ONLY"),
    ):
        response = client.post(
            BUNDLES_PATH,
            content=no_file,
            headers=headers(token, **{"Content-Type": MULTIPART_CONTENT_TYPE}),
        )
        assert_error(response, status_code, code)
        # 깨진 multipart도 본문을 해석하기 전에 관문에서 거절된다.
        response = client.post(
            BUNDLES_PATH,
            content=b"not multipart",
            headers=headers(token, **{"Content-Type": MULTIPART_CONTENT_TYPE}),
        )
        assert_error(response, status_code, code)

    assert reader.call_count == 0


@pytest.mark.parametrize(
    ("token", "status_code"),
    [(None, 401), (USER_TOKEN, 403)],
    ids=["no-cookie", "user-role"],
)
async def test_body_is_not_received_unless_the_gate_passes(
    app: FastAPI, token: str | None, status_code: int
) -> None:
    """관리자가 아닌 사람의 요청에서는 본문을 받지 않는다. ASGI의 receive를 부르지 않는다."""
    received: list[Message] = []
    body = multipart_body(to_zip_bytes(normal_bundle()))

    async def receive() -> Message:
        message: Message = {"type": "http.request", "body": body, "more_body": False}
        received.append(message)
        return message

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    request_headers = [
        (b"host", b"testserver"),
        (b"origin", TEST_FRONTEND_URL.encode()),
        (b"content-type", MULTIPART_CONTENT_TYPE.encode()),
        (b"content-length", str(len(body)).encode()),
    ]
    if token is not None:
        request_headers.append((b"cookie", f"{SESSION_COOKIE}={token}".encode()))
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": BUNDLES_PATH,
        "raw_path": BUNDLES_PATH.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": request_headers,
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }

    await app(scope, receive, send)

    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == status_code
    assert received == []


# --- TC-3.5.11 ----------------------------------------------------------------


def resolve(document: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """$ref면 그것이 가리키는 components의 스키마, 아니면 그대로."""
    ref = schema.get("$ref")
    if ref is None:
        return schema
    prefix = "#/components/schemas/"
    assert ref.startswith(prefix), ref
    return document["components"]["schemas"][ref.removeprefix(prefix)]


def test_openapi_documents_the_route_with_a_multipart_file(client: TestClient) -> None:
    """TC-3.5.11. 경로 관문 테스트(TC-1.5.2, TC-1.5.4)는 tests/test_main_routes.py가 돌린다."""
    document = client.get(OPENAPI_PATH).json()

    operations = document["paths"][BUNDLES_PATH]
    assert set(operations) == {"post"}
    operation = operations["post"]

    request_body = operation["requestBody"]
    assert request_body["required"] is True
    assert set(request_body["content"]) == {"multipart/form-data"}
    form = resolve(document, request_body["content"]["multipart/form-data"]["schema"])
    assert form["type"] == "object"
    assert form["required"] == ["file"]
    assert set(form["properties"]) == {"file"}
    assert form["properties"]["file"]["type"] == "string"
    assert form["properties"]["file"]["format"] == "binary"

    # 성공 응답은 묶음의 종류마다 한 모양이며 bundle_type으로 갈린다(TC-5.4.23).
    # 책 묶음의 모양을 본다.
    union = operation["responses"]["200"]["content"]["application/json"]["schema"]
    success = resolve(document, {"$ref": union["discriminator"]["mapping"]["book"]})
    # 빈 목록인 필드도 응답에서 빠지지 않는다.
    assert set(success["required"]) == {
        "bundle_type",
        "book",
        "ignored_fields",
        "normalized_embeddings",
    }
    book = resolve(document, success["properties"]["book"])
    assert set(book["required"]) == {"id", "version_no"}


def test_openapi_documents_the_missing_file_as_400_in_error_format(client: TestClient) -> None:
    """file 필드가 없는 요청의 400을 다른 입력 경로처럼 문서에 싣는다(1차 리뷰 ARC-2).

    본문을 매개변수로 받지 않으므로 FastAPI가 400을 스스로 싣지 않는다. 문서의 형식은 실제 응답과
    같은 공통 에러 형식이다(app/core/errors.py).
    """
    document = client.get(OPENAPI_PATH).json()
    actual = upload(client, b"zip", field="attachment").json()

    operation = document["paths"][BUNDLES_PATH]["post"]
    error = resolve(
        document, operation["responses"]["400"]["content"]["application/json"]["schema"]
    )
    assert set(error["properties"]) == set(actual) == {"code", "message", "detail"}
    assert error["properties"]["code"]["const"] == actual["code"] == "VALIDATION_ERROR"


def test_openapi_documents_bundle_invalid_with_the_shape_of_its_detail(client: TestClient) -> None:
    """TC-3.5.14. 관리자 화면이 오류 목록의 타입을 문서에서 만든다(1차 리뷰 ARC-2, ADR-052).

    detail의 항목은 file과 reason이 필수이고, line_no는 JSONL의 줄에서 난 오류에만 있는 정수다.
    """
    document = client.get(OPENAPI_PATH).json()

    operation = document["paths"][BUNDLES_PATH]["post"]
    error = resolve(
        document, operation["responses"]["422"]["content"]["application/json"]["schema"]
    )
    assert error["properties"]["code"]["const"] == "BUNDLE_INVALID"
    assert set(error["required"]) == {"code", "message", "detail"}
    detail = error["properties"]["detail"]
    assert detail["type"] == "array"
    item = resolve(document, detail["items"])
    assert set(item["properties"]) == {"file", "line_no", "reason"}
    assert set(item["required"]) == {"file", "reason"}
    assert item["properties"]["line_no"]["type"] == "integer"


def bundle_with_two_errors() -> ReadBundle:
    """오류가 둘인 묶음. manifest.json의 오류에는 line_no가 없고 scenes.jsonl의 오류에는 있다."""
    draft = normal_bundle()
    draft.manifest["book"]["id"] = "Sample"
    draft.scenes[0]["gems"] = ["fear"]
    return to_read_bundle(draft)


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("no-cookie", 401),
        ("user", 403),
        ("other-origin", 403),
        ("too-large", 413),
        ("bundle-invalid", 422),
        ("save-fails", 500),
    ],
)
def test_actual_error_responses_match_the_documented_schema(
    app: FastAPI,
    reader: FakeBundleReader,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    status: int,
) -> None:
    """TC-3.5.14. 경로가 실제로 낸 오류의 본문이 문서가 그 상태에 적은 스키마에 맞는다."""
    if case == "save-fails":
        failing = FakeBookStore(save_error=RuntimeError("저장 중에 끊겼다"))
        app.dependency_overrides[get_books_repository] = lambda: failing
    with TestClient(app, raise_server_exceptions=False) as client:
        document = client.get(OPENAPI_PATH).json()
        set_max_size_mb(monkeypatch, 1)
        if case == "bundle-invalid":
            reader.result = bundle_with_two_errors()
        data = ONE_MIB_PLUS_ONE if case == "too-large" else b"zip"
        token = {"no-cookie": None, "user": USER_TOKEN}.get(case, ADMIN_TOKEN)
        origin = "https://evil.example" if case == "other-origin" else TEST_FRONTEND_URL
        response = client.post(
            BUNDLES_PATH,
            files={"file": ("sample-novel.zip", data, "application/zip")},
            headers={**headers(token), "Origin": origin},
        )

    assert response.status_code == status, response.text
    body = response.json()
    if case == "bundle-invalid":
        # line_no가 있는 항목과 없는 항목을 둘 다 대조한다.
        assert sorted("line_no" in item for item in body["detail"]) == [False, True]
    assert conforms_to_documented_error(document, "POST", BUNDLES_PATH, status, body) == []


# --- TC-5.4.23 ----------------------------------------------------------------

STORAGE_FAILURE_TEXT = "routerStorageFailure-secret-0a6f"


def invalid_music_bundle() -> ReadBundle:
    """TC-5.4.13의 묶음. tracks.jsonl의 1번째 줄과 segments.jsonl의 2번째 줄에 오류가 있다."""
    draft = normal_music_bundle()
    draft.tracks[0]["id"] = "Track A"
    draft.segments[1]["gems"] = ["fear"]
    return music_to_read_bundle(draft)


def success_schema(document: dict[str, Any]) -> Any:
    """적재 경로의 200 응답 스키마."""
    return schema_of_response(
        document, operation_of(document, "POST", BUNDLES_PATH)["responses"]["200"]
    )


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("book-success", 200),  # TC-3.5.1
        ("music-success", 200),  # TC-5.4.11
        ("music-invalid", 422),  # TC-5.4.13
        ("storage-fails", 500),  # TC-5.4.16
    ],
)
def test_actual_responses_of_both_bundle_kinds_match_the_documented_schema(
    app: FastAPI, reader: FakeBundleReader, case: str, status: int
) -> None:
    """TC-5.4.23. 책 묶음과 음악 묶음의 실제 응답이 문서가 그 상태에 적은 스키마에 맞는다."""
    music_store = FakeMusicStore()
    storage = FakeObjectStorage(
        normal_audio_keys(),
        error=ObjectStorageError(STORAGE_FAILURE_TEXT) if case == "storage-fails" else None,
    )
    app.dependency_overrides[get_music_repository] = lambda: music_store
    app.dependency_overrides[get_object_storage] = lambda: storage
    if case in ("music-success", "storage-fails"):
        reader.result = music_to_read_bundle(normal_music_bundle())
    elif case == "music-invalid":
        reader.result = invalid_music_bundle()

    with TestClient(app, raise_server_exceptions=False) as client:
        document = client.get(OPENAPI_PATH).json()
        response = upload(client, b"zip")

    assert response.status_code == status, response.text
    body = response.json()
    if status == 200:
        assert body["bundle_type"] == ("music" if case == "music-success" else "book")
        assert mismatches(document, success_schema(document), body) == []
    else:
        assert STORAGE_FAILURE_TEXT not in response.text
        assert conforms_to_documented_error(document, "POST", BUNDLES_PATH, status, body) == []


def test_documented_success_schema_rejects_a_mixed_or_incomplete_shape(client: TestClient) -> None:
    """TC-5.4.23. 문서의 200 스키마는 종류에 맞지 않는 키를 담은 응답을 받지 않는다.

    음악 묶음의 응답에 "book": null을 담거나, 두 필드를 함께 담거나, 종류의 필드를 빼면 어긋난다.
    문서가 book과 music이 모두 선택인 한 모양이면 이 가운데 일부를 받아들인다.
    """
    document = client.get(OPENAPI_PATH).json()
    schema = success_schema(document)
    music = {
        "bundle_type": "music",
        "music": {
            "track_count": 1,
            "new_track_count": 1,
            "segment_count": 0,
            "tracks": [{"id": "track_a", "version_no": 1}],
        },
        "ignored_fields": [],
        "normalized_embeddings": [],
    }
    book = {
        "bundle_type": "book",
        "book": {"id": "sample-novel", "version_no": 1},
        "ignored_fields": [],
        "normalized_embeddings": [],
    }
    # 전제: 두 모양 그대로는 맞는다.
    assert mismatches(document, schema, music) == []
    assert mismatches(document, schema, book) == []

    wrong = [
        {**music, "book": None},
        {**music, "book": book["book"]},
        {**book, "music": None},
        {key: value for key, value in music.items() if key != "music"},
        {key: value for key, value in book.items() if key != "book"},
        {**music, "bundle_type": "book"},
        {**music, "bundle_type": "audio"},
        {**music, "music": {**music["music"], "tracks": [{"id": "track_a", "version_no": "1"}]}},
    ]
    for value in wrong:
        assert mismatches(document, schema, value) != [], value


# --- 인코딩할 수 없는 이름 (1차 리뷰 COR-2) ------------------------------------------
# 응답은 UTF-8로 보내므로 짝이 없는 서로게이트를 그대로 담을 수 없다. JSON의 \ud800 같은
# 이스케이프로 manifest.json의 파일 이름이나 JSONL의 키에 들어올 수 있다. 응답에는 reason의 값처럼
# \ud800 같은 글자로 바꿔 담는다.


def test_file_name_with_a_lone_surrogate_is_escaped_in_the_bundle_invalid_detail(
    client: TestClient, reader: FakeBundleReader, book_store: FakeBookStore
) -> None:
    draft = normal_bundle()
    draft.manifest["files"]["sentences"] = "s\ud800.jsonl"
    missing = BundleError(
        file="s\ud800.jsonl", reason="묶음의 최상위에 s\ud800.jsonl이(가) 없습니다."
    )
    read = to_read_bundle(draft, errors=[missing])
    reader.result = dataclasses.replace(
        read, jsonl_files={"scenes.jsonl": read.jsonl_files["scenes.jsonl"]}
    )

    response = upload(client, b"zip")

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == [
        {"file": "s\\ud800.jsonl", "reason": "묶음의 최상위에 s\\ud800.jsonl이(가) 없습니다."}
    ]
    assert book_store.saved_books == []


def test_file_name_and_field_with_lone_surrogates_are_escaped_in_ignored_fields(
    client: TestClient, reader: FakeBundleReader
) -> None:
    draft = normal_bundle()
    draft.manifest["files"]["scenes"] = "c\ud800.jsonl"
    draft.scenes[0]["note\udc00"] = 1
    reader.result = to_read_bundle(draft)

    response = upload(client, b"zip")

    assert response.status_code == 200, response.text
    assert response.json()["ignored_fields"] == [{"file": "c\\ud800.jsonl", "field": "note\\udc00"}]


# --- 의존 방향 ------------------------------------------------------------------


def admin_files_importing(package: str) -> set[str]:
    return {
        path.name
        for path in sorted(ADMIN_DIR.glob("*.py"))
        if any(name == package or name.startswith(f"{package}.") for name in imported_modules(path))
    }


def test_only_the_router_imports_books_and_no_admin_file_imports_adapters() -> None:
    """ADR-048, ADR-056: app/admin/에서 app/books/를 import하는 곳은 적재 경로(router.py)와 조회
    경로(books_router.py)뿐이다. 둘이 무엇을 가져오는지는 tests/admin/test_books_router.py가 본다.

    어댑터를 아는 곳은 app/main.py뿐이므로 app/admin/의 어느 파일도 어댑터를 import하지 않는다.
    """
    # 전제: 훑는 파일이 맞다. 하나도 읽지 못하면 아래 검사는 언제나 초록이다.
    assert "app.core.ports" in imported_modules(ADMIN_DIR / "service.py")

    assert admin_files_importing("app.books") == {"router.py", "books_router.py"}
    assert admin_files_importing("app.adapters") == set()


def test_only_the_router_imports_music_and_only_its_repository() -> None:
    """ADR-066: app/admin/에서 app/music/을 import하는 곳은 적재 경로(router.py)와 곡 조회
    경로(tracks_router.py)뿐이고, 적재 경로가 가져오는 것은 app/music/repository.py의 저장소와
    의존성 함수뿐이다. 곡 조회 경로가 무엇을 가져오는지는 tests/admin/test_tracks_router.py가
    본다(TC-5.6.10).
    """
    router_imports = imported_modules(ADMIN_DIR / "router.py")

    assert admin_files_importing("app.music") == {"router.py", "tracks_router.py"}
    assert {
        name for name in router_imports if name == "app.music" or name.startswith("app.music.")
    } == {
        "app.music.repository",
        "app.music.repository.MusicRepository",
        "app.music.repository.get_music_repository",
    }
