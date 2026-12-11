"""읽은 위치를 저장하는 경로(PUT /api/books/{book_id}/last-position)와 책 정보의 last_position.

docs/backlog/epic-6/testcase.md의 TC-6.2.6(형식), TC-6.2.7(검증의 순서), TC-6.2.8(관문과 출처 확인),
TC-6.2.11(문서)과 T6.2.5의 책 정보를 확인한다. 계약은 docs/API.md 2.2절 ~ 2.4절, 4.5절, 4.7절이고,
본문을 관문 뒤에 읽는 방식은 ADR-076, 검증의 순서는 ADR-072가 정한다. 실제 데이터베이스에서의
동작은 tests/books/test_router_last_position_integration.py가 본다.

- 앱은 create_app()으로 만들고, 관문이 로그인 상태를 찾는 곳(get_login_lookup)에 FakeAuthStore를
  끼운다. 그래서 데이터베이스에 닿지 않는다.
- "가짜 service"(RecordingService)는 app.dependency_overrides[get_book_read_service]로 끼우며, 받은
  호출을 기록하기만 한다. 형식과 관문을 볼 때 쓴다. 형식을 지난 값이 경로에서 바뀌지 않고 service에
  닿는지를 보기 위해서다.
- "실제 service"는 get_books_repository를 FakeBookReader로, get_reading_progress_store를
  FakeReadingProgressStore로 덮어써서 경로가 스스로 만든다. 검증의 순서와 책 정보를 볼 때 쓴다.
- 책은 book-a의 최신 버전(버전 2) 하나다. 1장이 문장 0~99, 2장이 문장 100~149다.
- 상태를 바꾸는 요청에는 Origin: TEST_FRONTEND_URL을 붙인다(API.md 2.4절). 쿠키는 Cookie 헤더로
  직접 붙인다. 본문은 바이트로 적어 보낸다. JSON으로 바꾸는 도구가 큰 정수나 깨진 JSON을 바꾸지
  않게 하기 위해서다.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.books.repository import get_books_repository
from app.books.router import get_book_read_service, get_reading_progress_store
from app.books.schemas import LastPositionRequest
from app.core import security
from app.core.gate import get_login_lookup
from app.core.ports import ReadingPosition
from app.main import create_app
from tests.books.test_router import (
    ADMIN_EMAIL,
    ADMIN_TOKEN,
    LEFT_EMAIL,
    LEFT_TOKEN,
    OPENAPI_PATH,
    SESSION_COOKIE,
    USER_EMAIL,
    USER_TOKEN,
    assert_error,
    outline_of,
)
from tests.support.auth_fakes import FakeAuthStore
from tests.support.books import FakeBookReader
from tests.support.openapi import conforms_to_documented_error, documented_errors, operation
from tests.support.reading_progress import BOOK_A, FakeReadingProgressStore, book_with_chapters
from tests.support.settings import TEST_FRONTEND_URL

pytestmark = pytest.mark.usefixtures("app_env")

# 문서에 실린 경로의 모양.
PATH = "/api/books/{book_id}/last-position"
BOOK_PATH = "/api/books/{book_id}"

# 부르는 주소.
URL = f"/api/books/{BOOK_A}/last-position"
MISSING_BOOK = "no-such-book"
MISSING_URL = f"/api/books/{MISSING_BOOK}/last-position"
# U+0000이 든 책 ID. 데이터베이스가 담을 수 없는 값이다.
NUL_URL = "/api/books/%00/last-position"
BOOK_URL = f"/api/books/{BOOK_A}"

EVIL_ORIGIN = "https://evil.example"

# book-a의 최신 버전. 1장이 문장 0~99, 2장이 문장 100~149다.
BOOK_A_VERSION_NO = 2
BOOK_A_RANGES = [(0, 99), (100, 149)]

VALID_BODY = b'{"chapter_no": 1, "first_sentence_idx": 50}'
VALIDATION_ERROR_MESSAGE = "요청 형식이 올바르지 않습니다."


# --- 준비 -----------------------------------------------------------------------


@dataclass
class RecordingService:
    """가짜 service. save_last_position이 받은 (책 ID, 사용자의 ID, 읽은 위치)를 기록하기만 한다."""

    calls: list[tuple[str, UUID, ReadingPosition]] = field(default_factory=lambda: [])

    async def save_last_position(
        self, book_id: str, user_id: UUID, position: ReadingPosition
    ) -> None:
        self.calls.append((book_id, user_id, position))


@dataclass(frozen=True)
class People:
    """로그인한 사람들의 저장소와, 쿠키마다 그 사람의 ID."""

    store: FakeAuthStore
    user: UUID  # USER_TOKEN의 사람(역할 user)
    admin: UUID  # ADMIN_TOKEN의 사람(역할 admin)


@pytest.fixture
def people() -> People:
    """admin, user인 사람이 로그인한 상태와, 로그인한 뒤에 허용 목록에서 빠진 사람."""
    store = FakeAuthStore()
    expires_at = datetime.now(UTC) + timedelta(days=1)
    ids: dict[str, UUID] = {}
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
        ids[email] = user.id
    return People(store=store, user=ids[USER_EMAIL], admin=ids[ADMIN_EMAIL])


@pytest.fixture
def service() -> RecordingService:
    return RecordingService()


@pytest.fixture
def reader() -> FakeBookReader:
    """book-a의 최신 버전 하나를 답하는 책 저장소."""
    return FakeBookReader(
        books=(outline_of(book_with_chapters(BOOK_A, BOOK_A_RANGES), BOOK_A_VERSION_NO),)
    )


@pytest.fixture
def progress() -> FakeReadingProgressStore:
    """읽은 위치를 저장한 적이 없는 저장소. 테스트가 positions에 값을 넣어 두기도 한다."""
    return FakeReadingProgressStore()


@pytest.fixture
def fake_client(people: People, service: RecordingService) -> Iterator[TestClient]:
    """가짜 service를 끼운 앱."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_book_read_service] = lambda: service
    with TestClient(app) as client:
        yield client


@pytest.fixture
def real_app(people: People, reader: FakeBookReader, progress: FakeReadingProgressStore) -> FastAPI:
    """가짜 포트를 끼운 실제 service의 앱."""
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: people.store
    app.dependency_overrides[get_books_repository] = lambda: reader
    app.dependency_overrides[get_reading_progress_store] = lambda: progress
    return app


@pytest.fixture
def real_client(real_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(real_app) as client:
        yield client


@pytest.fixture
def document(real_client: TestClient) -> dict[str, Any]:
    return real_client.get(OPENAPI_PATH).json()


def put(
    client: TestClient,
    content: bytes,
    *,
    url: str = URL,
    token: str | None = USER_TOKEN,
    origin: str | None = TEST_FRONTEND_URL,
) -> httpx.Response:
    """content를 본문으로 url에 PUT을 보낸다.

    token이나 origin이 None이면 그 헤더를 붙이지 않는다.
    """
    client.cookies.clear()
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Cookie"] = f"{SESSION_COOKIE}={token}"
    if origin is not None:
        headers["Origin"] = origin
    return client.put(url, content=content, headers=headers)


def get_book(client: TestClient, token: str = USER_TOKEN) -> httpx.Response:
    client.cookies.clear()
    return client.get(BOOK_URL, headers={"Cookie": f"{SESSION_COOKIE}={token}"})


def assert_validation_error(response: httpx.Response, fields: list[str]) -> dict[str, Any]:
    """API.md 2.3절의 400 VALIDATION_ERROR이고 detail의 field가 차례로 fields다. 본문을 돌려준다."""
    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}, body
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == VALIDATION_ERROR_MESSAGE
    assert isinstance(body["detail"], list)
    for item in body["detail"]:
        assert set(item) == {"field", "reason"}, item
        assert isinstance(item["reason"], str) and item["reason"]
    assert [item["field"] for item in body["detail"]] == fields
    return body


def saves(progress: FakeReadingProgressStore) -> list[tuple[Any, ...]]:
    """가짜 저장소가 받은 save_position 호출."""
    return [call for call in progress.calls if call[0] == "save_position"]


# --- TC-6.2.6 형식 ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "fields"),
    [
        pytest.param(b"{not json", [""], id="not-json"),
        pytest.param(b"{}", ["chapter_no", "first_sentence_idx"], id="empty-object"),
        pytest.param(b'{"chapter_no": 1}', ["first_sentence_idx"], id="chapter-no-only"),
        pytest.param(b"[]", [""], id="list"),
        pytest.param(b'{"chapter_no": "1", "first_sentence_idx": 0}', ["chapter_no"], id="ch-str"),
        pytest.param(
            b'{"chapter_no": true, "first_sentence_idx": 0}', ["chapter_no"], id="ch-true"
        ),
        pytest.param(
            b'{"chapter_no": 1.5, "first_sentence_idx": 0}', ["chapter_no"], id="ch-float"
        ),
        pytest.param(
            b'{"chapter_no": null, "first_sentence_idx": 0}', ["chapter_no"], id="ch-null"
        ),
        pytest.param(
            b'{"chapter_no": 1, "first_sentence_idx": "0"}', ["first_sentence_idx"], id="idx-str"
        ),
        pytest.param(
            b'{"chapter_no": 1, "first_sentence_idx": true}', ["first_sentence_idx"], id="idx-true"
        ),
        pytest.param(
            b'{"chapter_no": 1, "first_sentence_idx": 0.5}', ["first_sentence_idx"], id="idx-float"
        ),
        pytest.param(
            b'{"chapter_no": 1, "first_sentence_idx": null}', ["first_sentence_idx"], id="idx-null"
        ),
    ],
)
def test_body_of_the_wrong_shape_is_a_validation_error_before_the_service(
    fake_client: TestClient, service: RecordingService, content: bytes, fields: list[str]
) -> None:
    """TC-6.2.6. 422가 아니라 400이고, 문자열과 true와 실수를 정수로 바꿔 받지 않는다."""
    response = put(fake_client, content)

    assert response.status_code != 422
    assert_validation_error(response, fields)
    assert service.calls == []


@pytest.mark.parametrize(
    ("content", "position"),
    [
        pytest.param(VALID_BODY, ReadingPosition(1, 50), id="normal"),
        pytest.param(
            b'{"chapter_no": 0, "first_sentence_idx": 50}', ReadingPosition(0, 50), id="ch-0"
        ),
        pytest.param(
            b'{"chapter_no": -1, "first_sentence_idx": 50}', ReadingPosition(-1, 50), id="ch-neg"
        ),
        pytest.param(
            b'{"chapter_no": 2147483648, "first_sentence_idx": 50}',
            ReadingPosition(2147483648, 50),
            id="ch-int32-overflow",
        ),
        pytest.param(
            b'{"chapter_no": 9223372036854775808, "first_sentence_idx": 50}',
            ReadingPosition(9223372036854775808, 50),
            id="ch-int64-overflow",
        ),
        pytest.param(
            b'{"chapter_no": 1, "first_sentence_idx": -1}', ReadingPosition(1, -1), id="idx-neg"
        ),
    ],
)
def test_body_of_the_right_shape_reaches_the_service_as_sent(
    fake_client: TestClient,
    service: RecordingService,
    people: People,
    content: bytes,
    position: ReadingPosition,
) -> None:
    """TC-6.2.6. 범위의 제약 없이 보낸 값 그대로, 쿠키의 사용자의 ID와 함께 service에 닿는다.

    성공은 204이고 본문이 없다. 저장한 값을 되돌려 주지 않는다.
    """
    response = put(fake_client, content)

    assert response.status_code == 204, response.text
    assert response.content == b""
    assert service.calls == [(BOOK_A, people.user, position)]


# --- TC-6.2.7 검증의 순서 ----------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "content"),
    [
        pytest.param(
            MISSING_URL, b'{"chapter_no": 1, "first_sentence_idx": 99999}', id="missing-book"
        ),
        pytest.param(URL, b'{"chapter_no": 0, "first_sentence_idx": 0}', id="chapter-0"),
        pytest.param(URL, b'{"chapter_no": -1, "first_sentence_idx": 0}', id="chapter-negative"),
        pytest.param(
            URL,
            b'{"chapter_no": 9223372036854775808, "first_sentence_idx": 0}',
            id="chapter-int64-overflow",
        ),
        pytest.param(NUL_URL, VALID_BODY, id="nul-book-id"),
    ],
)
def test_missing_book_or_chapter_is_not_found_and_nothing_is_saved(
    real_client: TestClient, progress: FakeReadingProgressStore, url: str, content: bytes
) -> None:
    """TC-6.2.7. 없는 책은 문장 인덱스가 범위 밖이어도 400이 아니라 404다. 없는 챕터도 404다.

    U+0000이 든 책 ID도 500이 아니라 404다.
    """
    response = put(real_client, content, url=url)

    assert_error(response, 404, "NOT_FOUND")
    assert saves(progress) == []
    assert progress.positions == {}


def test_shape_is_checked_before_the_book_is_looked_up(
    real_client: TestClient, reader: FakeBookReader, progress: FakeReadingProgressStore
) -> None:
    """TC-6.2.7. 없는 책에 형식이 틀린 본문을 보내면 404가 아니라 400이고, 책을 찾지 않는다."""
    response = put(real_client, b'{"chapter_no": "1", "first_sentence_idx": 0}', url=MISSING_URL)

    assert_validation_error(response, ["chapter_no"])
    assert reader.calls == []
    assert progress.calls == []


def test_index_out_of_the_chapter_is_a_validation_error_shaped_like_the_shape_check(
    real_client: TestClient, document: dict[str, Any], progress: FakeReadingProgressStore
) -> None:
    """TC-6.2.7. 1장(0~99)의 100은 400이고 detail은 first_sentence_idx의 항목 하나다.

    본문의 모양이 같은 경로의 형식 검사가 내는 400과 같고, 문서에 실린 400의 스키마에도 맞는다.
    """
    out_of_range = put(real_client, b'{"chapter_no": 1, "first_sentence_idx": 100}')
    shape = put(real_client, b'{"chapter_no": "1", "first_sentence_idx": 0}')

    range_body = assert_validation_error(out_of_range, ["first_sentence_idx"])
    shape_body = assert_validation_error(shape, ["chapter_no"])
    assert set(range_body) == set(shape_body)
    assert range_body["code"] == shape_body["code"]
    assert range_body["message"] == shape_body["message"]
    assert [set(item) for item in range_body["detail"]] == [
        set(item) for item in shape_body["detail"]
    ]
    for body in (range_body, shape_body):
        assert conforms_to_documented_error(document, "PUT", PATH, 400, body) == []
    assert saves(progress) == []
    assert progress.positions == {}


def test_chapter_boundaries_are_saved_for_the_cookie_user(
    real_client: TestClient, progress: FakeReadingProgressStore, people: People
) -> None:
    """TC-6.2.7. 1장의 0과 99, 2장의 100과 149는 204이고 그 값이 저장소에 닿는다."""
    positions = [
        ReadingPosition(1, 0),
        ReadingPosition(1, 99),
        ReadingPosition(2, 100),
        ReadingPosition(2, 149),
    ]

    for position in positions:
        content = (
            f'{{"chapter_no": {position.chapter_no}, '
            f'"first_sentence_idx": {position.first_sentence_idx}}}'
        ).encode()
        response = put(real_client, content)
        assert response.status_code == 204, (position, response.text)
        assert response.content == b""

    assert progress.calls == [
        ("save_position", people.user, BOOK_A, position) for position in positions
    ]
    assert progress.positions == {(people.user, BOOK_A): ReadingPosition(2, 149)}


# --- TC-6.2.8 관문과 출처 확인 -----------------------------------------------------

# 관문이나 출처 확인에서 거절되는 요청: (주소, 본문, 쿠키, Origin, 상태, code).
REJECTED = [
    pytest.param(
        URL, VALID_BODY, None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="no-cookie"
    ),
    pytest.param(URL, VALID_BODY, LEFT_TOKEN, TEST_FRONTEND_URL, 403, "NOT_ALLOWED", id="left"),
    pytest.param(URL, VALID_BODY, USER_TOKEN, None, 403, "ORIGIN_MISMATCH", id="no-origin"),
    pytest.param(
        URL, VALID_BODY, USER_TOKEN, EVIL_ORIGIN, 403, "ORIGIN_MISMATCH", id="evil-origin"
    ),
    pytest.param(
        MISSING_URL,
        VALID_BODY,
        None,
        TEST_FRONTEND_URL,
        401,
        "NOT_AUTHENTICATED",
        id="missing-book-no-cookie",
    ),
    # 형식이 틀린 본문. 깨진 JSON을 빼지 않는다. 타입만 틀린 본문은 본문을 매개변수로 받는 틀린
    # 구현에서도 401이므로, 그것만으로는 관문이 먼저인지 알 수 없다.
    pytest.param(
        URL, b"{not json", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="broken-json"
    ),
    pytest.param(URL, b"", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="empty-body"),
    pytest.param(
        URL,
        b'{"chapter_no": "1", "first_sentence_idx": 0}',
        None,
        TEST_FRONTEND_URL,
        401,
        "NOT_AUTHENTICATED",
        id="wrong-type-only",
    ),
    pytest.param(URL, b"{}", None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED", id="empty-object"),
    pytest.param(
        URL, b"{not json", LEFT_TOKEN, TEST_FRONTEND_URL, 403, "NOT_ALLOWED", id="left-broken-json"
    ),
]


@pytest.mark.parametrize(("url", "content", "token", "origin", "status", "code"), REJECTED)
def test_gate_and_origin_check_come_before_the_body_and_the_service(
    fake_client: TestClient,
    service: RecordingService,
    url: str,
    content: bytes,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-6.2.8. 없는 책도 404가 아니라, 형식이 틀린 본문도 400이 아니라 관문의 응답이다."""
    response = put(fake_client, content, url=url, token=token, origin=origin)

    assert_error(response, status, code)
    assert service.calls == []


@pytest.mark.parametrize(("url", "content", "token", "origin", "status", "code"), REJECTED)
def test_rejected_requests_do_not_reach_the_book_or_progress_store(
    real_client: TestClient,
    reader: FakeBookReader,
    progress: FakeReadingProgressStore,
    url: str,
    content: bytes,
    token: str | None,
    origin: str | None,
    status: int,
    code: str,
) -> None:
    """TC-6.2.8. 관문에서 거절된 요청은 책 저장소도 읽은 위치의 저장소도 부르지 않는다."""
    response = put(real_client, content, url=url, token=token, origin=origin)

    assert_error(response, status, code)
    assert reader.calls == []
    assert progress.calls == []


def test_user_and_admin_can_both_save(
    fake_client: TestClient, service: RecordingService, people: People
) -> None:
    """TC-6.2.8. 관문은 역할을 보지 않는다. 각자 자기 ID로 service에 닿는다."""
    user = put(fake_client, VALID_BODY, token=USER_TOKEN)
    admin = put(fake_client, VALID_BODY, token=ADMIN_TOKEN)

    assert user.status_code == 204, user.text
    assert admin.status_code == 204, admin.text
    assert service.calls == [
        (BOOK_A, people.user, ReadingPosition(1, 50)),
        (BOOK_A, people.admin, ReadingPosition(1, 50)),
    ]


# --- T6.2.5 책 정보의 last_position ----------------------------------------------


def test_book_carries_the_cookie_users_saved_position(
    real_client: TestClient, progress: FakeReadingProgressStore, people: People
) -> None:
    """저장된 (1, 50)이 그대로 나오고, 쿠키의 사용자의 것을 한 번만 읽는다."""
    progress.positions[(people.user, BOOK_A)] = ReadingPosition(1, 50)

    response = get_book(real_client, USER_TOKEN)

    assert response.status_code == 200, response.text
    assert response.json()["last_position"] == {"chapter_no": 1, "first_sentence_idx": 50}
    assert progress.calls == [("get_position", people.user, BOOK_A)]


def test_book_of_another_user_has_null_last_position(
    real_client: TestClient, progress: FakeReadingProgressStore, people: People
) -> None:
    """다른 사람이 저장한 값은 내 책 정보에 나오지 않는다. 필드를 빼지 않고 null로 담는다."""
    progress.positions[(people.user, BOOK_A)] = ReadingPosition(1, 50)

    response = get_book(real_client, ADMIN_TOKEN)

    assert response.status_code == 200, response.text
    body = response.json()
    assert "last_position" in body and body["last_position"] is None
    assert progress.calls == [("get_position", people.admin, BOOK_A)]


def test_book_hides_a_saved_position_out_of_the_current_range(
    real_client: TestClient, progress: FakeReadingProgressStore, people: People
) -> None:
    """저장된 (1, 150)은 최신 버전의 1장(0~99) 밖이므로 null이다. 저장된 값은 그대로다."""
    progress.positions[(people.user, BOOK_A)] = ReadingPosition(1, 150)

    response = get_book(real_client, USER_TOKEN)

    assert response.status_code == 200, response.text
    body = response.json()
    assert "last_position" in body and body["last_position"] is None
    assert progress.positions == {(people.user, BOOK_A): ReadingPosition(1, 150)}


# --- TC-6.2.11 문서 --------------------------------------------------------------


def test_route_is_documented_with_put_only_and_exactly_its_responses(
    document: dict[str, Any],
) -> None:
    """TC-6.2.11. 성공은 본문 없는 204이고, 200과 422는 없다."""
    assert set(document["paths"][PATH]) == {"put"}
    responses = operation(document, "PUT", PATH)["responses"]
    assert set(responses) == {"204", "400", "401", "403", "404", "500"}
    assert "content" not in responses["204"]


def test_route_documents_exactly_the_errors_it_can_return(document: dict[str, Any]) -> None:
    """TC-6.2.11. 관문, 출처 확인, 형식과 범위의 400, 없는 책과 챕터의 404, 500."""
    assert documented_errors(document, "PUT", PATH) == {
        400: {"VALIDATION_ERROR"},
        401: {"NOT_AUTHENTICATED"},
        403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
        404: {"NOT_FOUND"},
        500: {"INTERNAL_ERROR"},
    }


def test_request_body_is_documented_as_the_last_position_request(
    document: dict[str, Any],
) -> None:
    """TC-6.2.11. 요청 본문은 필수이고 LastPositionRequest를 가리킨다.

    두 필드는 범위의 제약이 없는 정수다.
    """
    body = operation(document, "PUT", PATH)["requestBody"]

    assert body["required"] is True
    assert body["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/LastPositionRequest"}}
    }
    schema = document["components"]["schemas"]["LastPositionRequest"]
    assert schema == LastPositionRequest.model_json_schema()
    assert set(schema["required"]) == {"chapter_no", "first_sentence_idx"}
    assert set(schema["properties"]) == {"chapter_no", "first_sentence_idx"}
    for name, field_schema in schema["properties"].items():
        assert field_schema["type"] == "integer", name
        assert "minimum" not in field_schema, name
        assert "exclusiveMinimum" not in field_schema, name


def test_actual_responses_match_the_documented_schemas(
    real_client: TestClient, document: dict[str, Any]
) -> None:
    """TC-6.2.11. 관문, 출처 확인, 형식, 범위, 없는 책의 실제 오류 응답이 문서의 스키마에 맞는다."""
    cases: list[tuple[str, bytes, str | None, str | None]] = [
        (URL, VALID_BODY, None, TEST_FRONTEND_URL),
        (URL, VALID_BODY, LEFT_TOKEN, TEST_FRONTEND_URL),
        (URL, VALID_BODY, USER_TOKEN, EVIL_ORIGIN),
        (URL, b"{not json", USER_TOKEN, TEST_FRONTEND_URL),
        (URL, b'{"chapter_no": 1, "first_sentence_idx": 100}', USER_TOKEN, TEST_FRONTEND_URL),
        (MISSING_URL, VALID_BODY, USER_TOKEN, TEST_FRONTEND_URL),
    ]

    statuses: list[int] = []
    for url, content, token, origin in cases:
        response = put(real_client, content, url=url, token=token, origin=origin)
        statuses.append(response.status_code)
        problems = conforms_to_documented_error(
            document, "PUT", PATH, response.status_code, response.json()
        )
        assert problems == [], (url, content, token, origin, problems)

    # 전제: 네 가지 오류를 모두 대조했다.
    assert set(statuses) == {400, 401, 403, 404}
