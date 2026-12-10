"""독자용 책 조회 경로(app/books/router.py)의 단위 테스트.

docs/backlog/epic-4/testcase.md의 TC-4.3.6, TC-4.3.7, TC-4.3.8(문서)을 확인한다. 계약은 docs/API.md
4.5절과 4.6절이다. 실제 데이터베이스에서의 응답은 tests/books/test_router_integration.py가 본다.

- 앱은 create_app()으로 만든다. 경로를 따로 만든 앱에만 붙여서 확인하면, create_app()이 경로를
  등록하지 않아도 초록이 되기 때문이다.
- 책 읽기는 app.dependency_overrides[get_books_repository]로 FakeBookReader를, 관문이 로그인 상태를
  찾는 곳(get_login_lookup)에는 FakeAuthStore를 끼운다. 그래서 데이터베이스에 닿지 않는다. 닿으면
  app_env의 닿지 않는 DATABASE_URL 때문에 연결 오류로 드러난다.
- 가짜가 답하는 책은 정상 책(버전 2)과 다른 책(버전 1)을 읽은 값이며, tests/support/books.py의
  normal_book()과 another_book()에서 만든다. 정상 책의 1챕터가 있으므로, 정수가 아닌 표기를 1로
  잘못 받는 구현은 400이 아니라 200을 응답해 드러난다.
- "가짜가 불리지 않았다"는 reader.calls == []로 확인한다.
- 쿠키는 Cookie 헤더로 직접 붙인다. 세 경로 모두 GET이므로 Origin을 붙이지 않는다.
"""

import logging
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.books.repository import get_books_repository
from app.books.router import get_reading_progress_store
from app.core import security
from app.core.gate import get_login_lookup
from app.core.ports import BookOutline, BookToStore, ChapterBody, ChapterOutline
from app.main import create_app
from tests.support.auth_fakes import FakeAuthStore
from tests.support.books import FakeBookReader, another_book, normal_book
from tests.support.openapi import (
    conforms_to_documented_error,
    documented_errors,
    operation,
    resolve,
    response_schema,
)
from tests.support.reading_progress import FakeReadingProgressStore

pytestmark = pytest.mark.usefixtures("app_env")

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

# 문서에 실린 경로의 모양.
LIST_PATH = "/api/books"
BOOK_PATH = "/api/books/{book_id}"
CHAPTER_PATH = "/api/books/{book_id}/chapters/{chapter_no}"

# 부르는 주소.
BOOK_ID = "sample-novel"
BOOK_URL = f"/api/books/{BOOK_ID}"
CHAPTER_URL = f"{BOOK_URL}/chapters/1"

ADMIN_EMAIL = "admin@example.com"
USER_EMAIL = "reader@example.com"
# 로그인한 뒤에 허용 목록에서 빠진 사람.
LEFT_EMAIL = "left@example.com"
# 쿠키 값은 서로 다르고 다른 문자열과 겹치지 않게 둔다.
ADMIN_TOKEN = "booksRouterAdminToken7a1e"
USER_TOKEN = "booksRouterUserToken2b9f"
LEFT_TOKEN = "booksRouterLeftToken5c3d"

NORMAL_VERSION_NO = 2
ANOTHER_VERSION_NO = 1

# 정수가 아닌 경로의 번호(ADR-058). +1, 1.0, 1_0은 FastAPI의 기본 정수 해석이 받는 표기다.
NOT_INTEGER_NOTATIONS = ("abc", "1.5", "1e2", "+1", "1.0", "1_0")

BOOK_LIST_ITEM_FIELDS = {"id", "title", "author", "language", "chapter_count"}
BOOK_FIELDS = {"id", "title", "author", "language", "version_no", "chapters", "last_position"}
CHAPTER_ITEM_FIELDS = {"chapter_no", "title", "first_sentence_idx", "last_sentence_idx"}
CHAPTER_FIELDS = {"book_id", "version_no", "chapter_no", "title", "paragraphs"}


# --- 가짜가 답하는 값 ------------------------------------------------------------


def outline_of(book: BookToStore, version_no: int) -> BookOutline:
    """저장한 책을 저장소가 get_book으로 읽었을 때의 값."""
    return BookOutline(
        id=book.id,
        title=book.title,
        author=book.author,
        language=book.language,
        version_no=version_no,
        chapters=tuple(
            ChapterOutline(
                chapter_no=chapter.chapter_no,
                title=chapter.title,
                first_sentence_idx=chapter.first_sentence_idx,
                last_sentence_idx=chapter.last_sentence_idx,
            )
            for chapter in book.chapters
        ),
    )


def body_of(book: BookToStore, version_no: int, chapter_no: int) -> ChapterBody:
    """저장한 책의 챕터를 저장소가 get_chapter로 읽었을 때의 값."""
    [chapter] = [chapter for chapter in book.chapters if chapter.chapter_no == chapter_no]
    return ChapterBody(
        book_id=book.id,
        version_no=version_no,
        chapter_no=chapter.chapter_no,
        title=chapter.title,
        paragraphs=cast(Sequence[Mapping[str, object]], chapter.content["paragraphs"]),
    )


NORMAL_OUTLINE = outline_of(normal_book(), NORMAL_VERSION_NO)
ANOTHER_OUTLINE = outline_of(another_book(), ANOTHER_VERSION_NO)
NORMAL_CHAPTER_1 = body_of(normal_book(), NORMAL_VERSION_NO, 1)

# 가짜의 값을 응답으로 바꾼 본문. 계약(API.md 4.5절, 4.6절)의 필드만 있고, 값이 없는 author와
# last_position은 null이다.
EXPECTED_BODIES: dict[str, dict[str, Any]] = {
    LIST_PATH: {
        "books": [
            {
                "id": outline.id,
                "title": outline.title,
                "author": outline.author,
                "language": outline.language,
                "chapter_count": len(outline.chapters),
            }
            for outline in (NORMAL_OUTLINE, ANOTHER_OUTLINE)
        ]
    },
    BOOK_URL: {
        "id": NORMAL_OUTLINE.id,
        "title": NORMAL_OUTLINE.title,
        "author": NORMAL_OUTLINE.author,
        "language": NORMAL_OUTLINE.language,
        "version_no": NORMAL_VERSION_NO,
        "chapters": [
            {
                "chapter_no": chapter.chapter_no,
                "title": chapter.title,
                "first_sentence_idx": chapter.first_sentence_idx,
                "last_sentence_idx": chapter.last_sentence_idx,
            }
            for chapter in NORMAL_OUTLINE.chapters
        ],
        "last_position": None,
    },
    CHAPTER_URL: {
        "book_id": NORMAL_CHAPTER_1.book_id,
        "version_no": NORMAL_VERSION_NO,
        "chapter_no": NORMAL_CHAPTER_1.chapter_no,
        "title": NORMAL_CHAPTER_1.title,
        "paragraphs": list(NORMAL_CHAPTER_1.paragraphs),
    },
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
def reader() -> FakeBookReader:
    return FakeBookReader(books=(NORMAL_OUTLINE, ANOTHER_OUTLINE), chapters=(NORMAL_CHAPTER_1,))


@pytest.fixture
def progress() -> FakeReadingProgressStore:
    """읽은 위치를 저장한 적이 없는 저장소."""
    return FakeReadingProgressStore()


@pytest.fixture
def app(
    auth_store: FakeAuthStore, reader: FakeBookReader, progress: FakeReadingProgressStore
) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_login_lookup] = lambda: auth_store
    app.dependency_overrides[get_books_repository] = lambda: reader
    app.dependency_overrides[get_reading_progress_store] = lambda: progress
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def document(client: TestClient) -> dict[str, Any]:
    return client.get(OPENAPI_PATH).json()


def get(client: TestClient, url: str, token: str | None = USER_TOKEN) -> httpx.Response:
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


# --- TC-4.3.6 -----------------------------------------------------------------


@pytest.mark.parametrize("notation", NOT_INTEGER_NOTATIONS)
def test_chapter_no_that_is_not_an_integer_is_a_validation_error(
    client: TestClient, reader: FakeBookReader, notation: str
) -> None:
    """TC-4.3.6. 404나 FastAPI의 기본 422가 아니라 400이고, 저장소를 부르지 않는다."""
    response = get(client, f"{BOOK_URL}/chapters/{notation}")

    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "VALIDATION_ERROR"
    assert "chapter_no" in {item["field"] for item in body["detail"]}
    assert reader.calls == []


def test_gate_comes_before_the_chapter_no_check(client: TestClient, reader: FakeBookReader) -> None:
    """TC-4.3.6의 마지막 경우. 쿠키 없이 정수가 아닌 번호로 부르면 400이 아니라 401이다."""
    response = get(client, f"{BOOK_URL}/chapters/abc", token=None)

    assert_error(response, 401, "NOT_AUTHENTICATED")
    assert reader.calls == []


# --- TC-4.3.7 -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "call"),
    [
        pytest.param(LIST_PATH, ("list_books",), id="list"),
        pytest.param(BOOK_URL, ("get_book", BOOK_ID), id="book"),
        pytest.param(CHAPTER_URL, ("get_chapter", BOOK_ID, 1), id="chapter"),
    ],
)
def test_only_allowed_people_read_and_user_and_admin_get_the_same_response(
    client: TestClient, reader: FakeBookReader, url: str, call: tuple[object, ...]
) -> None:
    """TC-4.3.7. 관문을 통과하지 못하면 책을 읽지 않고, 역할이 user여도 막히지 않는다."""
    assert_error(get(client, url, token=None), 401, "NOT_AUTHENTICATED")
    assert_error(get(client, url, token=LEFT_TOKEN), 403, "NOT_ALLOWED")
    assert reader.calls == []

    user = get(client, url, token=USER_TOKEN)
    admin = get(client, url, token=ADMIN_TOKEN)

    assert user.status_code == 200, user.text
    assert admin.status_code == 200, admin.text
    assert user.json() == EXPECTED_BODIES[url]
    assert admin.json() == user.json()
    assert reader.calls == [call, call]


def test_responses_carry_null_rather_than_dropping_fields(client: TestClient) -> None:
    """author가 없는 책은 author가 null이고, last_position은 언제나 null이다. 필드를 빼지 않는다."""
    [_, another] = get(client, LIST_PATH).json()["books"]
    book = get(client, BOOK_URL).json()

    assert set(another) == BOOK_LIST_ITEM_FIELDS
    assert "author" in another and another["author"] is None
    assert set(book) == BOOK_FIELDS
    assert "last_position" in book and book["last_position"] is None


def test_missing_book_and_chapter_are_not_found(client: TestClient, reader: FakeBookReader) -> None:
    """저장소가 없다고 알리면 404 NOT_FOUND다. 0과 음수도 400이 아니라 저장소에 묻고 404다."""
    for url in ("/api/books/no-such-book", f"{BOOK_URL}/chapters/0", f"{BOOK_URL}/chapters/-1"):
        assert_error(get(client, url), 404, "NOT_FOUND")

    assert reader.calls == [
        ("get_book", "no-such-book"),
        ("get_chapter", BOOK_ID, 0),
        ("get_chapter", BOOK_ID, -1),
    ]


def sentence_texts(paragraphs: Sequence[Mapping[str, object]]) -> list[str]:
    """문단들의 문장 본문."""
    return [
        cast(Mapping[str, str], sentence)["text"]
        for paragraph in paragraphs
        for sentence in cast(Sequence[object], paragraph["sentences"])
    ]


def test_chapter_route_does_not_log_the_text(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """책의 본문을 로그에 남기지 않는다(E4 "못 박을 것"). 200 챕터 응답을 내는 동안의 로그를 본다.

    service의 같은 검사(tests/books/test_service.py)는 경로가 남기는 로그를 보지 못한다.
    """
    texts = sentence_texts(NORMAL_CHAPTER_1.paragraphs)
    caplog.set_level(logging.DEBUG)

    response = get(client, CHAPTER_URL)

    assert response.status_code == 200, response.text
    # 전제: 응답에는 그 본문이 모두 있다.
    assert texts and sentence_texts(response.json()["paragraphs"]) == texts
    for text in texts:
        assert text not in caplog.text, text


# --- TC-4.3.8 (문서) -------------------------------------------------------------


def test_three_routes_are_documented_with_get_only(document: dict[str, Any]) -> None:
    """TC-4.3.8. 세 경로가 문서에 있고 메서드는 GET뿐이다."""
    for path in (LIST_PATH, BOOK_PATH, CHAPTER_PATH):
        assert set(document["paths"][path]) == {"get"}, path


def test_routes_document_exactly_the_errors_they_can_return(document: dict[str, Any]) -> None:
    """TC-4.3.8. 404는 책 정보와 챕터 본문에만, 400은 챕터 본문에만 있다(ADR-052, ADR-057).

    ADMIN_ONLY(관리자 관문)와 ORIGIN_MISMATCH(상태를 바꾸는 요청의 출처 확인)는 없다.
    """
    gate = {401: {"NOT_AUTHENTICATED"}, 403: {"NOT_ALLOWED"}, 500: {"INTERNAL_ERROR"}}

    assert documented_errors(document, "GET", LIST_PATH) == gate
    assert documented_errors(document, "GET", BOOK_PATH) == {**gate, 404: {"NOT_FOUND"}}
    assert documented_errors(document, "GET", CHAPTER_PATH) == {
        **gate,
        400: {"VALIDATION_ERROR"},
        404: {"NOT_FOUND"},
    }


def test_response_schemas_have_exactly_the_contract_fields_all_required(
    document: dict[str, Any],
) -> None:
    """응답의 스키마에 계약의 필드만 있고 모두 필수다. 기본값이 있으면 필수가 아니게 된다."""
    book_list = ok_schema(document, LIST_PATH)
    book_list_item = resolve(document, book_list["properties"]["books"]["items"])
    book = ok_schema(document, BOOK_PATH)
    chapter_item = resolve(document, book["properties"]["chapters"]["items"])
    chapter = ok_schema(document, CHAPTER_PATH)

    for schema, fields in (
        (book_list, {"books"}),
        (book_list_item, BOOK_LIST_ITEM_FIELDS),
        (book, BOOK_FIELDS),
        (chapter_item, CHAPTER_ITEM_FIELDS),
        (chapter, CHAPTER_FIELDS),
    ):
        assert set(schema["properties"]) == fields, schema
        assert set(schema["required"]) == fields, schema


def test_paragraphs_use_the_common_paragraph_schema(document: dict[str, Any]) -> None:
    """챕터 본문의 문단은 공통 층의 Paragraph 하나를 가리킨다(ADR-059)."""
    paragraphs = ok_schema(document, CHAPTER_PATH)["properties"]["paragraphs"]

    assert paragraphs["type"] == "array"
    assert paragraphs["items"] == {"$ref": "#/components/schemas/Paragraph"}


def null_or(document: Mapping[str, Any], field: Mapping[str, Any]) -> Mapping[str, Any]:
    """null이거나 다른 하나인 필드의 스키마에서, null이 아닌 갈래를 $ref를 따라가 돌려준다."""
    assert set(field) <= {"anyOf", "title", "description"}, field
    branches = [resolve(document, branch) for branch in field["anyOf"]]
    assert len(branches) == 2, branches
    assert {"type": "null"} in branches, branches
    [other] = [branch for branch in branches if branch != {"type": "null"}]
    return other


def test_author_is_documented_as_a_string_or_null(document: dict[str, Any]) -> None:
    """TC-4.3.8. 책 목록의 항목과 책 정보의 author는 문자열이거나 null이며 필수다."""
    book_list = ok_schema(document, LIST_PATH)
    book_list_item = resolve(document, book_list["properties"]["books"]["items"])

    for schema in (book_list_item, ok_schema(document, BOOK_PATH)):
        assert "author" in schema["required"]
        assert null_or(document, schema["properties"]["author"]) == {"type": "string"}


def test_last_position_is_documented_as_a_position_object_or_null(
    document: dict[str, Any],
) -> None:
    """TC-4.3.8. last_position은 chapter_no와 first_sentence_idx(정수)를 가진 객체이거나 null이다.

    값은 언제나 null이지만, 타입을 정해 두어 프론트엔드가 위치 알림 Epic(E6)에서 타입을 다시 만들지
    않게 한다. null만이거나 아무 값이나 받는 타입이면 실패한다.
    """
    book = ok_schema(document, BOOK_PATH)

    assert "last_position" in book["required"]
    position = null_or(document, book["properties"]["last_position"])
    assert position["type"] == "object"
    assert {name: field["type"] for name, field in position["properties"].items()} == {
        "chapter_no": "integer",
        "first_sentence_idx": "integer",
    }
    assert set(position["required"]) == {"chapter_no", "first_sentence_idx"}


def test_actual_gate_and_validation_errors_match_the_documented_schema(
    client: TestClient, document: dict[str, Any]
) -> None:
    """TC-4.3.8. 관문과 번호 검사가 내는 실제 오류 응답이 그 경로의 문서 스키마에 맞는다."""
    cases = [
        (path, url, token)
        for path, url in (
            (LIST_PATH, LIST_PATH),
            (BOOK_PATH, BOOK_URL),
            (CHAPTER_PATH, CHAPTER_URL),
        )
        for token in (None, LEFT_TOKEN)
    ]
    cases += [
        (CHAPTER_PATH, f"{BOOK_URL}/chapters/{notation}", USER_TOKEN)
        for notation in NOT_INTEGER_NOTATIONS
    ]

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
