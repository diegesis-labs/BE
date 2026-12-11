"""독자용 책 조회 경로와 실제 repository, 데이터베이스를 이은 통합 테스트.

docs/backlog/epic-4/testcase.md의 TC-4.3.2 ~ TC-4.3.5와 TC-4.3.8(응답 대조)을 확인한다. 계약은
docs/API.md 4.5절과 4.6절이다.

- 앱은 create_app()으로 만들고, 책 읽기(BooksRepository)와 트랜잭션(DbSession)은 실제의 것을 쓴다.
- 책은 store_book()이 앱과 다른 엔진으로 넣고 커밋한다(tests/support/books.py). 넣는 것은
  BooksRepository의 저장 기능이다. 기대하는 값은 그 도우미가 만든 책(normal_book() 등)에서
  꺼낸다. 테스트에 값을 따로 적으면 저장한 책과 기대가 어긋나도 모른다.
- 로그인 상태는 add_login()이 테이블에 직접 넣는다. 로그인 경로는 Epic 1의 테스트가 확인했으므로,
  여기서는 관문이 읽는 행만 만든다. 독자용 경로는 역할이 user인 사람의 쿠키로 부른다.
- 응답의 본문은 키까지 정확히 견준다. 딕셔너리의 같음은 키의 집합까지 견주므로, 값이 없는 필드를
  빼거나 계약에 없는 필드를 더하면 어긋난다.
"""

import asyncio
import logging
from collections.abc import Iterator, Mapping
from datetime import timedelta
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import security
from app.core.database import create_engine
from app.core.ports import BookToStore, ChapterToStore
from app.main import create_app
from tests.support.books import another_book, normal_book, old_book, store_book
from tests.support.openapi import mismatches, operation, response_schema

pytestmark = pytest.mark.integration

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"
SESSION_TTL = timedelta(hours=336)

READER = "reader@example.com"

# 문서에 실린 경로의 모양.
LIST_PATH = "/api/books"
BOOK_PATH = "/api/books/{book_id}"
CHAPTER_PATH = "/api/books/{book_id}/chapters/{chapter_no}"

BOOK_ID = "sample-novel"
BOOK_URL = f"/api/books/{BOOK_ID}"

BOOK_LIST_ITEM_FIELDS = {"id", "title", "author", "language", "chapter_count"}
BOOK_FIELDS = {"id", "title", "author", "language", "version_no", "chapters", "last_position"}
CHAPTER_ITEM_FIELDS = {"chapter_no", "title", "first_sentence_idx", "last_sentence_idx"}
CHAPTER_FIELDS = {"book_id", "version_no", "chapter_no", "title", "paragraphs"}

# 독자에게 보이면 안 되는 장면의 키(ADR-005).
SCENE_KEYS = ("scenes", "caption", "start_sentence_idx", "mentioned_tracks")


# --- 준비 -----------------------------------------------------------------------


def execute(url: str, statement: str, **params: Any) -> list[dict[str, Any]]:
    """SQL 문장 하나를 한 트랜잭션에서 실행하고 커밋한다. 행을 돌려주는 문장이면 그 행들을 준다."""

    async def run() -> list[dict[str, Any]]:
        engine = create_engine(url)
        try:
            async with engine.begin() as connection:
                result = await connection.execute(text(statement), params)
                if not result.returns_rows:
                    return []
                return [dict(row) for row in result.mappings()]
        finally:
            await engine.dispose()

    return asyncio.run(run())


def add_login(url: str, email: str = READER, *, role: str = "user") -> str:
    """email의 사람을 role로 허용 목록에 넣고 로그인 상태를 만든 뒤, 그 쿠키 값을 돌려준다.

    허용 목록, users, login_sessions의 순서로 문장마다 트랜잭션 하나로 넣는다. 그래서 로그인 상태는
    허용 목록에 들어간 시각보다 늦게 만들어지고, 관문을 통과한다(app/core/gate.py).
    """
    execute(
        url,
        "INSERT INTO allowed_emails (email, role) VALUES (:email, :role)",
        email=email,
        role=role,
    )
    [user] = execute(
        url,
        "INSERT INTO users (email, google_sub) VALUES (:email, :google_sub) RETURNING id",
        email=email,
        google_sub=f"sub-{email}",
    )
    token = security.new_token()
    execute(
        url,
        "INSERT INTO login_sessions (token_hash, user_id, expires_at) "
        "VALUES (:token_hash, :user_id, now() + :expires_in)",
        token_hash=security.hash_token(token),
        user_id=user["id"],
        expires_in=SESSION_TTL,
    )
    return token


@pytest.fixture
def client(clean_db: str) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def get(client: TestClient, token: str, url: str) -> httpx.Response:
    client.cookies.clear()
    return client.get(url, headers={"Cookie": f"{SESSION_COOKIE}={token}"})


# --- 기대하는 본문 ----------------------------------------------------------------


def list_item(book: BookToStore) -> dict[str, Any]:
    """book이 최신 버전일 때 책 목록의 항목."""
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author,
        "language": book.language,
        "chapter_count": len(book.chapters),
    }


def book_body(book: BookToStore, version_no: int) -> dict[str, Any]:
    """book이 최신 버전(version_no)일 때 책 정보의 본문.

    last_position은 저장한 위치가 없으면 null이다.
    """
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author,
        "language": book.language,
        "version_no": version_no,
        "chapters": [
            {
                "chapter_no": chapter.chapter_no,
                "title": chapter.title,
                "first_sentence_idx": chapter.first_sentence_idx,
                "last_sentence_idx": chapter.last_sentence_idx,
            }
            for chapter in sorted(book.chapters, key=lambda chapter: chapter.chapter_no)
        ],
        "last_position": None,
    }


def paragraphs_of(chapter: ChapterToStore) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], chapter.content["paragraphs"])


def chapter_body(book: BookToStore, version_no: int, chapter_no: int) -> dict[str, Any]:
    """book이 최신 버전(version_no)일 때 챕터 본문. 문단은 저장한 그대로다."""
    [chapter] = [chapter for chapter in book.chapters if chapter.chapter_no == chapter_no]
    return {
        "book_id": book.id,
        "version_no": version_no,
        "chapter_no": chapter.chapter_no,
        "title": chapter.title,
        "paragraphs": paragraphs_of(chapter),
    }


def assert_not_found(response: httpx.Response) -> None:
    """404이고 본문이 정확히 code(NOT_FOUND)와 message다. message의 문구는 판정하지 않는다."""
    assert response.status_code == 404, response.text
    body = response.json()
    assert set(body) == {"code", "message"}, body
    assert body["code"] == "NOT_FOUND"
    assert isinstance(body["message"], str) and body["message"]


# --- TC-4.3.2 -----------------------------------------------------------------


def test_book_list_is_in_first_loaded_order_with_the_latest_values(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.3.2. 다시 적재한 책도 처음 적재한 자리에 있고, 저자가 없으면 null이다."""
    token = add_login(clean_db)

    empty = get(client, token, LIST_PATH)

    assert empty.status_code == 200, empty.text
    assert empty.json() == {"books": []}

    assert store_book(clean_db, old_book()) == 1
    store_book(clean_db, another_book())
    assert store_book(clean_db, normal_book()) == 2

    response = get(client, token, LIST_PATH)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"books"}
    assert body["books"] == [list_item(normal_book()), list_item(another_book())]
    [sample, another] = body["books"]
    assert set(sample) == set(another) == BOOK_LIST_ITEM_FIELDS
    assert sample["chapter_count"] == 3
    assert "author" in another and another["author"] is None


# --- TC-4.3.3 -----------------------------------------------------------------


def test_book_is_the_current_version_with_null_last_position(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.3.3. 다시 적재하면 새 버전을 응답한다. 챕터에 장면의 수 같은 다른 필드가 없다."""
    token = add_login(clean_db)
    store_book(clean_db, old_book())

    first = get(client, token, BOOK_URL)

    assert first.status_code == 200, first.text
    assert first.json() == book_body(old_book(), 1)
    assert first.json()["author"] is None
    assert len(first.json()["chapters"]) == 2

    store_book(clean_db, normal_book())

    second = get(client, token, BOOK_URL)

    assert second.status_code == 200, second.text
    body = second.json()
    assert body == book_body(normal_book(), 2)
    assert set(body) == BOOK_FIELDS
    assert len(body["chapters"]) == 3
    for chapter in body["chapters"]:
        assert set(chapter) == CHAPTER_ITEM_FIELDS
    assert "last_position" in body and body["last_position"] is None


# --- TC-4.3.4 -----------------------------------------------------------------


def test_chapter_is_the_current_version_without_scenes(clean_db: str, client: TestClient) -> None:
    """TC-4.3.4. 최신 버전의 본문을 내주고, 장면의 키와 캡션은 응답의 어디에도 없다."""
    token = add_login(clean_db)
    store_book(clean_db, old_book())
    store_book(clean_db, normal_book())

    response = get(client, token, f"{BOOK_URL}/chapters/1")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body == chapter_body(normal_book(), 2, 1)
    assert set(body) == CHAPTER_FIELDS
    assert len(body["paragraphs"]) == 2
    for paragraph in body["paragraphs"]:
        assert set(paragraph) == {"paragraph_idx", "sentences"}
        for sentence in paragraph["sentences"]:
            assert set(sentence) == {"idx", "text"}
    assert [[sentence["idx"] for sentence in p["sentences"]] for p in body["paragraphs"]] == [
        [0, 1, 2],
        [3, 4, 5],
    ]
    for key in SCENE_KEYS:
        assert f'"{key}"' not in response.text, key
    for scene in (*normal_book().scenes, *old_book().scenes):
        assert scene.caption not in response.text, scene.external_id


def test_chapter_text_is_not_logged_on_the_way_from_the_database(
    clean_db: str, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """책의 본문을 로그에 남기지 않는다(E4 "못 박을 것"). 200 챕터 응답을 내는 동안의 로그를 본다.

    경로의 단위 테스트(tests/books/test_router.py)는 가짜 저장소를 끼우므로, 본문을 실제로 읽는
    repository가 남기는 로그를 보지 못한다. 여기서는 경로, service, repository를 한 번에 지난다.
    """
    token = add_login(clean_db)
    store_book(clean_db, normal_book())
    [chapter] = [chapter for chapter in normal_book().chapters if chapter.chapter_no == 1]
    texts = [
        sentence["text"]
        for paragraph in paragraphs_of(chapter)
        for sentence in cast(list[dict[str, Any]], paragraph["sentences"])
    ]
    caplog.set_level(logging.DEBUG)

    response = get(client, token, f"{BOOK_URL}/chapters/1")

    assert response.status_code == 200, response.text
    # 전제: 응답에는 그 본문이 모두 있다.
    sent = [s["text"] for p in response.json()["paragraphs"] for s in p["sentences"]]
    assert texts and sent == texts
    for sentence in texts:
        assert sentence not in caplog.text, sentence


# --- TC-4.3.5 -----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "/api/books/no-such-book",
        "/api/books/no-such-book/chapters/1",
        # 형식에 맞지 않는 책 ID. 공백과 U+0000이다.
        "/api/books/Sample%20Novel",
        "/api/books/%00",
        f"{BOOK_URL}/chapters/0",
        f"{BOOK_URL}/chapters/-1",
        f"{BOOK_URL}/chapters/4",
        # 32비트 정수의 범위를 넘는 번호.
        f"{BOOK_URL}/chapters/99999999999999999999",
    ],
)
def test_missing_targets_are_not_found(clean_db: str, client: TestClient, url: str) -> None:
    """TC-4.3.5. 형식이 틀린 책 ID, 0과 음수, 큰 번호, U+0000도 400이나 500이 아니라 404다.

    없는 경로의 404도 같은 본문이다. 그래서 먼저 그 책과 마지막 챕터(3)가 200인 것을 본다. 경로가
    없거나 무엇이든 404로 응답하는 구현은 여기서 드러난다.
    """
    token = add_login(clean_db)
    store_book(clean_db, normal_book())
    for found in (BOOK_URL, f"{BOOK_URL}/chapters/3"):
        response = get(client, token, found)
        assert response.status_code == 200, (found, response.text)

    assert_not_found(get(client, token, url))


# --- TC-4.3.8 (응답 대조) ---------------------------------------------------------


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
    """TC-4.3.8. TC-4.3.2 ~ TC-4.3.6의 실제 응답(200, 404, 400)이 문서의 스키마에 맞는다.

    author가 null인 응답과 문자열인 응답, 빈 목록과 항목이 있는 목록을 모두 대어 본다.
    """
    document = client.get(OPENAPI_PATH).json()
    token = add_login(clean_db)
    checked: list[tuple[str, int]] = []

    def check(path: str, url: str, status: int) -> None:
        response = get(client, token, url)
        assert response.status_code == status, (url, response.text)
        assert documented_mismatches(document, path, response) == [], url
        checked.append((path, status))

    check(LIST_PATH, LIST_PATH, 200)
    store_book(clean_db, old_book())
    check(BOOK_PATH, BOOK_URL, 200)
    store_book(clean_db, another_book())
    store_book(clean_db, normal_book())
    check(LIST_PATH, LIST_PATH, 200)
    check(BOOK_PATH, BOOK_URL, 200)
    check(CHAPTER_PATH, f"{BOOK_URL}/chapters/1", 200)
    check(BOOK_PATH, "/api/books/no-such-book", 404)
    check(BOOK_PATH, "/api/books/%00", 404)
    check(CHAPTER_PATH, f"{BOOK_URL}/chapters/4", 404)
    check(CHAPTER_PATH, f"{BOOK_URL}/chapters/99999999999999999999", 404)
    check(CHAPTER_PATH, f"{BOOK_URL}/chapters/abc", 400)

    # 전제: 세 경로의 성공 응답과 오류 응답을 모두 대조했다.
    assert set(checked) >= {
        (LIST_PATH, 200),
        (BOOK_PATH, 200),
        (CHAPTER_PATH, 200),
        (BOOK_PATH, 404),
        (CHAPTER_PATH, 404),
        (CHAPTER_PATH, 400),
    }
