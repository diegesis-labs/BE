"""읽은 위치를 저장하는 경로와 책 정보를 실제 저장소, 데이터베이스와 이은 통합 테스트.

docs/backlog/epic-6/testcase.md의 TC-6.2.9(저장과 다시 읽기, 재적재)와 TC-6.2.10(문장의 수)을
확인한다. 계약은 docs/API.md 4.5절과 4.7절이고, 조회를 더하지 않는 규칙은 ADR-070이 정한다.

- 앱은 create_app()으로 만들고, 저장소(BooksRepository)와 트랜잭션(DbSession)은 실제의 것을 쓴다.
- 로그인 상태는 tests/books/test_router_integration.py의 add_login()이 테이블에 직접 넣는다.
  사용자는 reader와 other이며 둘 다 역할이 user다.
- 책은 store_book()이 앱과 다른 엔진으로 넣고 커밋한다. book-a는 [(0, 199)](버전 1)를 먼저,
  [(0, 99), (100, 149)](버전 2)를 다음에 저장하고, book-b는 [(0, 39)]다(testcase.md의 "정상 상태").
- 문장의 수는 관문이 보내는 문장을 빼고 센다(testcase.md). 그래서 HTTP 요청이 아니라, 경로가 쓰는
  것과 같은 방법(get_book_read_service)으로 조립한 service를 테스트의 이벤트 루프에서 직접 부르며
  센다. recorded_statements는 테스트 자신의 이벤트 루프에 있는 엔진에만 쓸 수 있어서 TestClient로
  띄운 앱에는 쓰지 못한다.
"""

import re
import uuid
from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from app.books.router import get_book_read_service
from app.core.ports import ReadingPosition
from app.main import create_app
from tests.books.test_repository_progress import insert_user
from tests.books.test_router_integration import (
    SESSION_COOKIE,
    add_login,
    assert_not_found,
    book_body,
    documented_mismatches,
    execute,
    get,
)
from tests.support.books import save_and_commit, store_book
from tests.support.openapi import conforms_to_documented_error, operation
from tests.support.reading_progress import BOOK_A, BOOK_B, book_with_chapters
from tests.support.settings import TEST_FRONTEND_URL
from tests.support.statements import recorded_statements

pytestmark = pytest.mark.integration

OPENAPI_PATH = "/api/openapi.json"

READER = "reader@example.com"
OTHER = "other@example.com"

# 문서에 실린 경로의 모양.
PATH = "/api/books/{book_id}/last-position"
BOOK_PATH = "/api/books/{book_id}"

URL_A = f"/api/books/{BOOK_A}/last-position"
BOOK_A_URL = f"/api/books/{BOOK_A}"
BOOK_B_URL = f"/api/books/{BOOK_B}"
# U+0000이 든 책 ID. 데이터베이스가 담을 수 없는 값이다.
NUL_URL = "/api/books/%00/last-position"

BOOK_A_V1 = [(0, 199)]
BOOK_A_V2 = [(0, 99), (100, 149)]
BOOK_A_V3 = [(0, 39)]
BOOK_A_V4 = [(0, 99)]
BOOK_B_RANGES = [(0, 39)]

SELECT_ROWS = (
    "SELECT user_id, book_id, chapter_no, first_sentence_idx, updated_at FROM reading_progress"
)

# 독자용 조회가 읽으면 안 되는 장면의 테이블.
SCENE_TABLE = re.compile(r"\b(?:scenes|scene_embeddings)\b", re.IGNORECASE)


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def client(clean_db: str) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def store_books(url: str) -> None:
    """book-a(버전 1, 2)와 book-b를 저장하고 커밋한다."""
    assert store_book(url, book_with_chapters(BOOK_A, BOOK_A_V1)) == 1
    assert store_book(url, book_with_chapters(BOOK_A, BOOK_A_V2)) == 2
    assert store_book(url, book_with_chapters(BOOK_B, BOOK_B_RANGES)) == 1


def put(client: TestClient, token: str, content: bytes, url: str = URL_A) -> httpx.Response:
    """token의 쿠키와 같은 출처의 Origin을 붙여 content를 본문으로 PUT을 보낸다."""
    client.cookies.clear()
    return client.put(
        url,
        content=content,
        headers={
            "Cookie": f"{SESSION_COOKIE}={token}",
            "Origin": TEST_FRONTEND_URL,
            "Content-Type": "application/json",
        },
    )


def position_body(chapter_no: int, first_sentence_idx: int) -> bytes:
    return f'{{"chapter_no": {chapter_no}, "first_sentence_idx": {first_sentence_idx}}}'.encode()


def last_position(client: TestClient, token: str, url: str = BOOK_A_URL) -> object:
    """책 정보의 last_position. 응답이 200이고 필드가 빠지지 않았는지 함께 본다."""
    response = get(client, token, url)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "last_position" in body, body
    return body["last_position"]


def position(chapter_no: int, first_sentence_idx: int) -> dict[str, int]:
    return {"chapter_no": chapter_no, "first_sentence_idx": first_sentence_idx}


def rows(url: str) -> dict[tuple[uuid.UUID, str], tuple[int, int, datetime]]:
    """reading_progress의 행 모두. (사용자, 책)마다 (챕터 번호, 첫 문장 인덱스, updated_at)이다."""
    found = execute(url, SELECT_ROWS)
    keyed = {
        (row["user_id"], row["book_id"]): (
            row["chapter_no"],
            row["first_sentence_idx"],
            row["updated_at"],
        )
        for row in found
    }
    assert len(keyed) == len(found)
    return keyed


def user_id(url: str, email: str) -> uuid.UUID:
    [row] = execute(url, "SELECT id FROM users WHERE email = :email", email=email)
    return row["id"]


def assert_no_content(response: httpx.Response) -> None:
    assert response.status_code == 204, response.text
    assert response.content == b""


def assert_out_of_range(response: httpx.Response) -> None:
    """범위 위반의 400. detail이 first_sentence_idx의 항목 하나다."""
    assert response.status_code == 400, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}, body
    assert body["code"] == "VALIDATION_ERROR"
    [item] = body["detail"]
    assert set(item) == {"field", "reason"}
    assert item["field"] == "first_sentence_idx"


# --- TC-6.2.9 -----------------------------------------------------------------


def test_saved_position_survives_failures_and_reloads_and_comes_back(
    clean_db: str, client: TestClient
) -> None:
    """TC-6.2.9. 실패한 요청과 다시 적재한 책은 저장된 행을 바꾸지 않는다.

    범위가 좁아진 버전에서는 null이고, 범위가 다시 넓어진 버전에서는 같은 값이 다시 나온다. 다른
    사용자와 다른 책의 last_position은 null이다.
    """
    store_books(clean_db)
    reader = add_login(clean_db, READER)
    other = add_login(clean_db, OTHER)
    reader_id = user_id(clean_db, READER)

    # 1. 저장하고 다시 읽는다. 책 정보는 버전 2의 내용에 저장한 값을 담는다.
    assert_no_content(put(client, reader, position_body(1, 50)))
    response = get(client, reader, BOOK_A_URL)
    assert response.status_code == 200, response.text
    assert response.json() == {
        **book_body(book_with_chapters(BOOK_A, BOOK_A_V2), 2),
        "last_position": position(1, 50),
    }
    saved = rows(clean_db)
    assert set(saved) == {(reader_id, BOOK_A)}
    assert saved[(reader_id, BOOK_A)][:2] == (1, 50)

    # 2. 범위 밖의 값과 없는 챕터는 저장된 값을 바꾸지 않는다.
    assert_out_of_range(put(client, reader, position_body(1, 100)))
    assert_not_found(put(client, reader, position_body(3, 0)))
    assert last_position(client, reader) == position(1, 50)
    assert rows(clean_db) == saved

    # 3. 다른 사용자의 같은 책, 같은 사용자의 다른 책.
    assert last_position(client, other) is None
    assert last_position(client, reader, BOOK_B_URL) is None

    # 4. 1장이 문장 0~39인 버전 3. 범위 밖이 되어 null이지만 행은 그대로다.
    assert store_book(clean_db, book_with_chapters(BOOK_A, BOOK_A_V3)) == 3
    assert last_position(client, reader) is None
    assert rows(clean_db) == saved

    # 5. 1장이 문장 0~99인 버전 4. 범위 안이 되어 다시 나온다.
    assert store_book(clean_db, book_with_chapters(BOOK_A, BOOK_A_V4)) == 4
    assert last_position(client, reader) == position(1, 50)

    # 6. 새 값으로 바꾼다. 그 사용자와 그 책의 행은 하나다.
    assert_no_content(put(client, reader, position_body(1, 60)))
    assert last_position(client, reader) == position(1, 60)
    changed = rows(clean_db)
    assert set(changed) == {(reader_id, BOOK_A)}
    assert changed[(reader_id, BOOK_A)][:2] == (1, 60)


@pytest.mark.parametrize(
    ("url", "content"),
    [
        pytest.param(NUL_URL, position_body(1, 50), id="nul-book-id"),
        pytest.param(URL_A, position_body(2147483648, 0), id="chapter-int32-overflow"),
        pytest.param(URL_A, position_body(9223372036854775808, 0), id="chapter-int64-overflow"),
    ],
)
def test_values_the_database_cannot_hold_are_not_found_not_server_errors(
    clean_db: str, client: TestClient, url: str, content: bytes
) -> None:
    """TC-6.2.9. U+0000이 든 책 ID와 32비트, 64비트를 넘는 챕터 번호는 500이 아니라 404다."""
    store_books(clean_db)
    reader = add_login(clean_db, READER)
    assert_no_content(put(client, reader, position_body(1, 50)))
    saved = rows(clean_db)

    assert_not_found(put(client, reader, content, url))

    assert rows(clean_db) == saved
    assert last_position(client, reader) == position(1, 50)


def put_mismatches(document: Mapping[str, Any], response: httpx.Response) -> list[str]:
    """저장 경로의 실제 응답이 문서가 그 상태에 적은 것에 맞지 않는 곳."""
    if response.status_code == 204:
        responses = operation(document, "PUT", PATH)["responses"]
        problems: list[str] = []
        if "204" not in responses:
            problems.append("PUT의 문서에 204가 없다")
        elif "content" in responses["204"]:
            problems.append("PUT의 문서가 204에 본문을 적었다")
        if response.content != b"":
            problems.append("204 응답에 본문이 있다")
        return problems
    return conforms_to_documented_error(
        document, "PUT", PATH, response.status_code, response.json()
    )


def test_actual_responses_match_the_documented_schemas(clean_db: str, client: TestClient) -> None:
    """TC-6.2.9. 저장의 204, 400, 404와 last_position이 담긴 책 정보가 문서의 스키마에 맞는다."""
    document = client.get(OPENAPI_PATH).json()
    store_books(clean_db)
    reader = add_login(clean_db, READER)
    checked: list[int] = []

    for url, content, status in (
        (URL_A, position_body(1, 50), 204),
        (URL_A, position_body(1, 100), 400),
        (URL_A, b"{not json", 400),
        (URL_A, position_body(3, 0), 404),
        (NUL_URL, position_body(1, 50), 404),
    ):
        response = put(client, reader, content, url)
        assert response.status_code == status, (url, content, response.text)
        assert put_mismatches(document, response) == [], (url, content)
        checked.append(status)

    book = get(client, reader, BOOK_A_URL)
    assert book.json()["last_position"] == position(1, 50)
    assert documented_mismatches(document, BOOK_PATH, book) == []

    # 전제: 성공과 두 오류를 모두 대조했다.
    assert set(checked) == {204, 400, 404}


# --- TC-6.2.10 ----------------------------------------------------------------


async def test_book_reads_one_more_statement_and_saving_sends_at_most_two(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.2.10. 책 정보는 Epic 4의 문장에 읽은 위치를 읽는 문장 하나가 더해진 것이다.

    저장은 두 문장 이하이고 그 가운데 reading_progress에 넣는 문장 하나에 ON CONFLICT가 있다. 어느
    문장도 장면을 읽지 않는다. 저장한 값이 있을 때와 없을 때 책 정보의 문장은 같다.
    """
    reader = await insert_user(db_engine, "reader")
    assert await save_and_commit(db_session_factory, book_with_chapters(BOOK_A, BOOK_A_V1)) == 1
    assert await save_and_commit(db_session_factory, book_with_chapters(BOOK_A, BOOK_A_V2)) == 2

    async with db_session_factory() as session:
        repository = BooksRepository(session)
        service = get_book_read_service(repository, repository)

        async with recorded_statements(db_engine) as epic4:
            assert await repository.get_book(BOOK_A) is not None
        async with recorded_statements(db_engine) as without_position:
            found = await service.get_book(BOOK_A, reader)
        async with recorded_statements(db_engine) as saving:
            await service.save_last_position(BOOK_A, reader, ReadingPosition(1, 50))
        async with recorded_statements(db_engine) as with_position:
            again = await service.get_book(BOOK_A, reader)
        await session.rollback()

    # 전제: 문장을 모았고, 저장한 값이 실제로 읽혔다.
    assert epic4
    assert found.last_position is None
    assert again.last_position == ReadingPosition(1, 50)

    # 책 정보: Epic 4의 문장 그대로에 reading_progress를 읽는 문장 하나.
    assert len(without_position) == len(epic4) + 1
    assert without_position[:-1] == epic4
    assert "reading_progress" in without_position[-1]
    assert not any("reading_progress" in statement for statement in epic4)
    assert with_position == without_position

    # 저장: 두 문장 이하이고, reading_progress에 넣는 문장 하나에 ON CONFLICT가 있다.
    assert 1 <= len(saving) <= 2
    inserts = [s for s in saving if re.search(r"\bINSERT\s+INTO\s+reading_progress\b", s, re.I)]
    assert len(inserts) == 1, saving
    assert "ON CONFLICT" in inserts[0].upper()

    for statement in (*epic4, *without_position, *saving, *with_position):
        assert not SCENE_TABLE.search(statement), statement
