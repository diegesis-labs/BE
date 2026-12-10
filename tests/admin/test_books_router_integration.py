"""관리자용 책 조회 경로와 실제 repository, 데이터베이스를 이은 통합 테스트.

docs/backlog/epic-4/testcase.md의 TC-4.5.3 ~ TC-4.5.9, TC-4.5.13과 TC-4.5.11(응답 대조)을 확인한다.
계약은 docs/API.md 4.11절이다.

- 앱은 create_app()으로 만들고, 책 읽기(BooksRepository)와 트랜잭션(DbSession)은 실제의 것을 쓴다.
- 책은 store_book()이 앱과 다른 엔진으로 넣고 커밋한다(tests/support/books.py).
  넣는 것은 BooksRepository의 저장 기능이다. 기대하는 값은 그 도우미가 만든 책(normal_book() 등)
  에서 꺼낸다. 테스트에 값을 따로 적으면 저장한 책과 기대가 어긋나도 모른다. testcase.md가 적은 수
  (챕터, 문장, 장면의 수)는 그대로 적는다.
- TC-4.5.13은 Epic 3의 정상 묶음을 묶음 적재 경로로 올린다. 올리는 도우미와 로그인 상태를 만드는
  도우미는 tests/admin/test_router_integration.py의 것이다. 관리자용 경로는 역할이 admin인 사람의,
  독자용 경로는 역할이 user인 사람의 쿠키로 부른다.
- 응답의 시각은 정규식으로 모양을 보고, 데이터베이스에서 SQL로 읽은 값에서 소수 초를 버린 것과
  견준다(ADR-055). 경로나 repository로 다시 읽으면 둘이 함께 틀려도 초록이기 때문이다.
- 응답의 본문은 키까지 정확히 견준다. 딕셔너리의 같음은 키의 집합까지 견주므로, 값이 없는 필드를
  빼거나 계약에 없는 필드를 더하면 어긋난다.
"""

import logging
import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.ports import BookToStore, ChapterToStore, SceneToStore
from app.main import create_app
from tests.admin.test_router_integration import add_admin_login, add_login, execute, upload
from tests.support.books import (
    INEXACT_LABELS,
    another_book,
    normal_book,
    old_book,
    store_book,
    with_reversed_scene_ids,
)
from tests.support.bundles import normal_bundle, to_zip_bytes
from tests.support.openapi import mismatches, operation, response_schema
from tests.support.streaming import ID1

pytestmark = pytest.mark.integration

OPENAPI_PATH = "/api/openapi.json"
SESSION_COOKIE = "diegesis_session"

READER = "reader@example.com"

# 문서에 실린 경로의 모양.
LIST_PATH = "/api/admin/books"
BOOK_PATH = "/api/admin/books/{book_id}"
VERSION_PATH = "/api/admin/books/{book_id}/versions/{version_no}"
CHAPTER_PATH = "/api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}"

BOOK_ID = "sample-novel"
BOOK_URL = f"/api/admin/books/{BOOK_ID}"
READER_CHAPTER_URL = f"/api/books/{BOOK_ID}/chapters/1"

# 응답의 시각(ADR-055). UTC의 초 단위이며 Z로 끝난다.
TIME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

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
BOOK_FIELDS = {"id", "title", "author", "language", "created_at", "updated_at", "versions"}
VERSION_ITEM_FIELDS = {"version_no", "is_current", "created_at"}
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

# 정상 책의 챕터별 scene_count(testcase.md 머리). 경계를 넘는 s2를 두 챕터에서 센다.
NORMAL_CHAPTER_SCENE_COUNTS = (2, 2, 0)
VECTOR_DIM = 512


# --- 준비 -----------------------------------------------------------------------


@pytest.fixture
def client(clean_db: str) -> Iterator[TestClient]:
    with TestClient(create_app()) as test_client:
        yield test_client


def get(client: TestClient, token: str, url: str) -> httpx.Response:
    client.cookies.clear()
    return client.get(url, headers={"Cookie": f"{SESSION_COOKIE}={token}"})


def get_ok(client: TestClient, token: str, url: str) -> dict[str, Any]:
    response = get(client, token, url)
    assert response.status_code == 200, (url, response.text)
    return response.json()


def assert_not_found(response: httpx.Response) -> None:
    """404이고 본문이 정확히 code(NOT_FOUND)와 message다. message의 문구는 판정하지 않는다."""
    assert response.status_code == 404, response.text
    body = response.json()
    assert set(body) == {"code", "message"}, body
    assert body["code"] == "NOT_FOUND"
    assert isinstance(body["message"], str) and body["message"]


# --- 데이터베이스의 시각 -----------------------------------------------------------


def in_seconds(value: datetime) -> str:
    """시간대가 있는 시각을 UTC로 바꾸고 초보다 작은 값을 버린 YYYY-MM-DDTHH:MM:SSZ."""
    assert value.tzinfo is not None, value
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def book_times(url: str, book_id: str) -> tuple[str, str]:
    """books의 (created_at, updated_at)을 초 단위로 버린 것."""
    [row] = execute(url, "SELECT created_at, updated_at FROM books WHERE id = :id", id=book_id)
    return in_seconds(row["created_at"]), in_seconds(row["updated_at"])


def version_times(url: str, book_id: str) -> dict[int, str]:
    """그 책의 버전 번호에서, book_versions.created_at을 초 단위로 버린 것으로 간다."""
    rows = execute(
        url,
        "SELECT version_no, created_at FROM book_versions WHERE book_id = :id",
        id=book_id,
    )
    return {row["version_no"]: in_seconds(row["created_at"]) for row in rows}


def assert_time_shape(*values: object) -> None:
    for value in values:
        assert isinstance(value, str) and TIME_PATTERN.fullmatch(value), value


# --- 기대하는 본문 ----------------------------------------------------------------


def paragraphs_of(chapter: ChapterToStore) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], chapter.content["paragraphs"])


def chapter_of(book: BookToStore, chapter_no: int) -> ChapterToStore:
    [chapter] = [chapter for chapter in book.chapters if chapter.chapter_no == chapter_no]
    return chapter


def scene_body(scene: SceneToStore) -> dict[str, Any]:
    """저장한 장면이 챕터 조회에 담기는 모양. id는 묶음의 장면 ID이고, 모델은 이름순이다."""
    return {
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
        "embedding_models": sorted(scene.embeddings),
    }


def scenes_by_id(book: BookToStore, *external_ids: str) -> list[dict[str, Any]]:
    found = {scene.external_id: scene for scene in book.scenes}
    return [scene_body(found[external_id]) for external_id in external_ids]


def chapter_body(
    book: BookToStore, version_no: int, chapter_no: int, scene_ids: tuple[str, ...]
) -> dict[str, Any]:
    """저장한 책의 버전 version_no의 챕터 조회. 장면은 scene_ids의 순서다."""
    chapter = chapter_of(book, chapter_no)
    return {
        "book_id": book.id,
        "version_no": version_no,
        "chapter_no": chapter.chapter_no,
        "title": chapter.title,
        "first_sentence_idx": chapter.first_sentence_idx,
        "last_sentence_idx": chapter.last_sentence_idx,
        "paragraphs": paragraphs_of(chapter),
        "scenes": scenes_by_id(book, *scene_ids),
    }


def version_chapters(book: BookToStore, scene_counts: tuple[int, ...]) -> list[dict[str, Any]]:
    """버전 요약의 chapters. scene_counts는 챕터 번호순의 걸친 장면의 수다."""
    chapters = sorted(book.chapters, key=lambda chapter: chapter.chapter_no)
    assert len(chapters) == len(scene_counts)
    return [
        {
            "chapter_no": chapter.chapter_no,
            "title": chapter.title,
            "first_sentence_idx": chapter.first_sentence_idx,
            "last_sentence_idx": chapter.last_sentence_idx,
            "scene_count": scene_count,
        }
        for chapter, scene_count in zip(chapters, scene_counts, strict=True)
    ]


def store_old_and_normal(url: str) -> None:
    """옛 책을 버전 1로, 정상 책을 버전 2로 저장한다."""
    assert store_book(url, old_book()) == 1
    assert store_book(url, normal_book()) == 2


# --- TC-4.5.3 -----------------------------------------------------------------


def test_book_list_is_in_first_loaded_order_with_versions_and_second_precision_times(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.3. 다시 적재한 책도 처음 적재한 자리에 있고, 시각은 초 단위이며 Z로 끝난다."""
    token = add_admin_login(clean_db)

    empty = get(client, token, LIST_PATH)

    assert empty.status_code == 200, empty.text
    assert empty.json() == {"books": []}

    assert store_book(clean_db, old_book()) == 1
    store_book(clean_db, another_book())
    assert store_book(clean_db, normal_book()) == 2

    body = get_ok(client, token, LIST_PATH)

    sample_created, sample_updated = book_times(clean_db, BOOK_ID)
    another_created, another_updated = book_times(clean_db, another_book().id)
    assert body == {
        "books": [
            {
                "id": BOOK_ID,
                "title": normal_book().title,
                "author": normal_book().author,
                "language": normal_book().language,
                "current_version_no": 2,
                "version_count": 2,
                "created_at": sample_created,
                "updated_at": sample_updated,
            },
            {
                "id": another_book().id,
                "title": another_book().title,
                "author": None,
                "language": another_book().language,
                "current_version_no": 1,
                "version_count": 1,
                "created_at": another_created,
                "updated_at": another_updated,
            },
        ]
    }
    for item in body["books"]:
        assert set(item) == BOOK_LIST_ITEM_FIELDS
        assert_time_shape(item["created_at"], item["updated_at"])


# --- TC-4.5.4 -----------------------------------------------------------------


def test_book_lists_versions_from_the_newest(clean_db: str, client: TestClient) -> None:
    """TC-4.5.4. 버전은 번호가 큰 것부터이고, 책 정보는 마지막으로 적재한 값이다."""
    token = add_admin_login(clean_db)
    store_old_and_normal(clean_db)

    body = get_ok(client, token, BOOK_URL)

    created, updated = book_times(clean_db, BOOK_ID)
    versions = version_times(clean_db, BOOK_ID)
    assert body == {
        "id": BOOK_ID,
        "title": "견본 소설",
        "author": "견본 작가",
        "language": normal_book().language,
        "created_at": created,
        "updated_at": updated,
        "versions": [
            {"version_no": 2, "is_current": True, "created_at": versions[2]},
            {"version_no": 1, "is_current": False, "created_at": versions[1]},
        ],
    }
    assert set(body) == BOOK_FIELDS
    for version in body["versions"]:
        assert set(version) == VERSION_ITEM_FIELDS
    assert_time_shape(body["created_at"], body["updated_at"])
    assert body["versions"][1]["created_at"] == body["created_at"]
    assert body["versions"][0]["created_at"] == body["updated_at"]


# --- TC-4.5.5 -----------------------------------------------------------------


def test_version_summary_counts_chapters_sentences_scenes_and_models(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.5. 경계를 넘는 장면은 걸친 챕터마다 센다. 모델은 이름순이다."""
    token = add_admin_login(clean_db)
    store_old_and_normal(clean_db)

    body = get_ok(client, token, f"{BOOK_URL}/versions/2")

    assert body == {
        "book_id": BOOK_ID,
        "version_no": 2,
        "is_current": True,
        "created_at": version_times(clean_db, BOOK_ID)[2],
        "chapter_count": 3,
        "sentence_count": 12,
        "scene_count": 3,
        "chapters": version_chapters(normal_book(), NORMAL_CHAPTER_SCENE_COUNTS),
        "embedding_models": [
            {"name": "muq-mulan", "dim": VECTOR_DIM, "scene_count": 3},
            {"name": "test-random", "dim": VECTOR_DIM, "scene_count": 3},
        ],
    }
    assert_time_shape(body["created_at"])
    assert [chapter["scene_count"] for chapter in body["chapters"]] == [2, 2, 0]
    assert sum(chapter["scene_count"] for chapter in body["chapters"]) == 4


# --- TC-4.5.6 -----------------------------------------------------------------


def test_old_version_is_readable_with_the_latest_book_values(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.6. 관리자는 옛 버전의 챕터와 장면을 보고, 책 정보는 최신 값이다."""
    token = add_admin_login(clean_db)
    store_old_and_normal(clean_db)

    summary = get_ok(client, token, f"{BOOK_URL}/versions/1")
    chapter = get_ok(client, token, f"{BOOK_URL}/versions/1/chapters/1")
    book = get_ok(client, token, BOOK_URL)

    assert summary == {
        "book_id": BOOK_ID,
        "version_no": 1,
        "is_current": False,
        "created_at": version_times(clean_db, BOOK_ID)[1],
        "chapter_count": 2,
        "sentence_count": 10,
        "scene_count": 1,
        "chapters": version_chapters(old_book(), (1, 0)),
        "embedding_models": [{"name": "muq-mulan", "dim": VECTOR_DIM, "scene_count": 1}],
    }
    assert [item["title"] for item in summary["chapters"]] == ["첫 장", "둘째 장"]
    assert chapter == chapter_body(old_book(), 1, 1, ("old1",))
    assert chapter["title"] == "첫 장"
    assert chapter["scenes"][0]["embedding_models"] == ["muq-mulan"]
    assert book["title"] == "견본 소설"


# --- TC-4.5.7 -----------------------------------------------------------------


def test_chapters_carry_every_scene_spanning_them_with_uncut_ranges(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.7. 경계를 넘는 장면은 두 챕터에 모두 나오고, 장면이 없는 챕터의 scenes는 []다."""
    token = add_admin_login(clean_db)
    reader_token = add_login(clean_db, READER, role="user")
    store_old_and_normal(clean_db)

    summary = get_ok(client, token, f"{BOOK_URL}/versions/2")
    chapters = [get_ok(client, token, f"{BOOK_URL}/versions/2/chapters/{no}") for no in (1, 2, 3)]
    reader_chapter = get_ok(client, reader_token, READER_CHAPTER_URL)

    first, second, third = chapters
    assert first == chapter_body(normal_book(), 2, 1, ("s1", "s2"))
    assert set(first) == CHAPTER_FIELDS
    assert (first["first_sentence_idx"], first["last_sentence_idx"]) == (0, 5)
    assert first["paragraphs"] == reader_chapter["paragraphs"]
    assert second == chapter_body(normal_book(), 2, 2, ("s2", "s3"))
    assert third == chapter_body(normal_book(), 2, 3, ())
    assert third["scenes"] == []
    assert [scene["id"] for scene in first["scenes"]] == ["s1", "s2"]
    assert [scene["id"] for scene in second["scenes"]] == ["s2", "s3"]
    for crossing in (first["scenes"][1], second["scenes"][0]):
        assert (crossing["start_sentence_idx"], crossing["end_sentence_idx"]) == (4, 7)
    assert [len(chapter["scenes"]) for chapter in chapters] == [
        item["scene_count"] for item in summary["chapters"]
    ]


def test_chapter_scenes_are_in_start_sentence_order_not_id_order(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.7. 장면은 시작 문장의 순서다.

    장면 ID의 사전 순서가 시작 문장의 순서와 반대인 책에서 ID 순으로 내면 실패한다. 정상 책의 s1,
    s2, s3은 두 순서가 같아서 위 테스트로는 가려지지 않는다.
    """
    token = add_admin_login(clean_db)
    book = with_reversed_scene_ids(normal_book())
    assert store_book(clean_db, book) == 1

    first = get_ok(client, token, f"{BOOK_URL}/versions/1/chapters/1")
    second = get_ok(client, token, f"{BOOK_URL}/versions/1/chapters/2")

    assert first == chapter_body(book, 1, 1, ("z-first", "m-middle"))
    assert second == chapter_body(book, 1, 2, ("m-middle", "a-last"))


def test_chapter_text_and_captions_are_not_logged_on_the_way_from_the_database(
    clean_db: str, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """책의 본문과 캡션을 로그에 남기지 않는다(E4 "못 박을 것"). 200 챕터 응답의 로그를 본다.

    경로의 단위 테스트(tests/admin/test_books_router.py)는 가짜 저장소를 끼우므로, 본문과 캡션을
    실제로 읽는 repository가 남기는 로그를 보지 못한다. 여기서는 경로, service, repository를 한 번에
    지난다.
    """
    token = add_admin_login(clean_db)
    store_old_and_normal(clean_db)
    texts = [
        sentence["text"]
        for paragraph in paragraphs_of(chapter_of(normal_book(), 1))
        for sentence in cast(list[dict[str, Any]], paragraph["sentences"])
    ]
    captions = [body["caption"] for body in scenes_by_id(normal_book(), "s1", "s2")]
    caplog.set_level(logging.DEBUG)

    body = get_ok(client, token, f"{BOOK_URL}/versions/2/chapters/1")

    # 전제: 응답에는 그 본문과 캡션이 모두 있다.
    sent = [sentence["text"] for item in body["paragraphs"] for sentence in item["sentences"]]
    assert texts and sent == texts
    assert captions and [scene["caption"] for scene in body["scenes"]] == captions
    for value in (*texts, *captions):
        assert value not in caplog.text, value


# --- TC-4.5.8 -----------------------------------------------------------------


def number_lists_of_length(value: object, length: int) -> list[object]:
    """value 안에서 길이가 length이고 숫자로만 된 목록을 모두 찾는다."""
    found: list[object] = []
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, list):
            items = cast(list[object], current)
            if len(items) == length and all(
                isinstance(item, int | float) and not isinstance(item, bool) for item in items
            ):
                found.append(items)
            pending.extend(items)
        elif isinstance(current, dict):
            pending.extend(cast(dict[str, object], current).values())
    return found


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


def test_number_list_finder_finds_a_vector() -> None:
    """number_lists_of_length가 실제로 벡터를 찾아낸다. 못 찾으면 TC-4.5.8은 언제나 초록이다."""
    vector = [0.0] * VECTOR_DIM
    value = {"scenes": [{"id": "s1", "embedding": vector}]}

    assert number_lists_of_length(value, VECTOR_DIM) == [vector]
    assert "embedding" in keys_of(value)


def test_scene_labels_tracks_and_models_are_stored_values_with_nulls_and_no_vectors(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.8. null인 필드를 빼지 않고, 벡터의 값을 담지 않으며, 모델은 이름순이다."""
    token = add_admin_login(clean_db)
    store_old_and_normal(clean_db)

    response = get(client, token, f"{BOOK_URL}/versions/2/chapters/1")

    assert response.status_code == 200, response.text
    body = response.json()
    s1, s2 = body["scenes"]
    for scene in (s1, s2):
        assert set(scene) == SCENE_FIELDS
        # 벡터는 test-random을 먼저 넣었다. 넣은 순서로 내면 실패한다.
        assert scene["embedding_models"] == ["muq-mulan", "test-random"]
    assert (s1["id"], s1["valence"], s1["arousal"]) == ("s1", 0.25, -0.5)
    assert (s1["tags"], s1["gems"], s1["mentioned_tracks"]) == (
        ["calm", "nostalgic"],
        ["nostalgia"],
        [],
    )
    assert s2["id"] == "s2"
    for label in ("valence", "arousal", "tags", "gems"):
        assert label in s2 and s2[label] is None, label
    assert s2["mentioned_tracks"] == [
        {
            "title": "Norwegian Wood (This Bird Has Flown)",
            "artist": "The Beatles",
            "spotify_track_id": None,
        },
        {"title": "Michelle", "artist": None, "spotify_track_id": None},
    ]
    assert number_lists_of_length(body, VECTOR_DIM) == []
    assert "embedding" not in keys_of(body)


@pytest.mark.parametrize(("valence", "arousal"), INEXACT_LABELS)
def test_scene_labels_are_the_values_written_in_the_bundle_even_when_real_cannot_hold_them(
    clean_db: str, client: TestClient, valence: float, arousal: float
) -> None:
    """TC-4.5.8. 32비트 실수로 정확하지 않은 라벨도 묶음에 적은 값 그대로 응답에 담긴다.

    예시 묶음과 docs/AI_CONTRACT.md 4.3절의 예가 쓰는 -0.6과 -0.35, 그리고 유효 숫자 4자리부터
    8자리까지의 값을 저장한다. REAL을 64비트로 넓힌 값(-0.6000000238418579)을 내거나, 자릿수를 줄여
    반올림한 값(0.1234567을 0.123457로)을 내면 실패한다.
    """
    token = add_admin_login(clean_db)
    normal = normal_book()
    labeled = replace(normal.scenes[0], valence=valence, arousal=arousal)
    # 전제: 바꾼 장면은 1챕터에 걸치는 s1이다.
    assert labeled.external_id == "s1"
    assert store_book(clean_db, replace(normal, scenes=(labeled, *normal.scenes[1:]))) == 1

    response = get(client, token, f"{BOOK_URL}/versions/1/chapters/1")

    assert response.status_code == 200, response.text
    s1 = response.json()["scenes"][0]
    assert (s1["id"], s1["valence"], s1["arousal"]) == ("s1", valence, arousal)
    # JSON에도 묶음에 적은 표기 그대로 실린다.
    assert f'"valence":{valence!r}' in response.text.replace(" ", "")
    assert f'"arousal":{arousal!r}' in response.text.replace(" ", "")


# --- TC-4.5.9 -----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "/api/admin/books/no-such-book",
        # PostgreSQL이 담지 못하는 글자(U+0000)가 든 책 ID.
        "/api/admin/books/%00",
        f"{BOOK_URL}/versions/3",
        f"{BOOK_URL}/versions/0",
        f"{BOOK_URL}/versions/-1",
        # 32비트 정수의 범위를 넘는 번호.
        f"{BOOK_URL}/versions/99999999999999999999",
        f"{BOOK_URL}/versions/2/chapters/4",
        f"{BOOK_URL}/versions/2/chapters/0",
        # 버전 2에는 있고 버전 1에는 없는 챕터.
        f"{BOOK_URL}/versions/1/chapters/3",
        f"{BOOK_URL}/versions/3/chapters/1",
        # 다른 책에는 없는 버전 번호. sample-novel에는 버전 2가 있다.
        "/api/admin/books/another-book/versions/2",
    ],
)
def test_missing_targets_are_not_found(clean_db: str, client: TestClient, url: str) -> None:
    """TC-4.5.9. 0과 음수, 큰 번호, U+0000도 400이나 500이 아니라 404다.

    없는 경로의 404도 같은 본문이다. 그래서 먼저 가까운 대상이 200인 것을 본다. 경로가 없거나
    무엇이든 404로 응답하는 구현은 여기서 드러난다.
    """
    token = add_admin_login(clean_db)
    store_old_and_normal(clean_db)
    store_book(clean_db, another_book())
    for found in (
        BOOK_URL,
        f"{BOOK_URL}/versions/1",
        f"{BOOK_URL}/versions/2/chapters/3",
        f"{BOOK_URL}/versions/1/chapters/2",
        "/api/admin/books/another-book/versions/1",
    ):
        get_ok(client, token, found)

    assert_not_found(get(client, token, url))


# --- TC-4.5.13 ----------------------------------------------------------------


def expected_paragraphs(sentences: list[dict[str, Any]], first: int, last: int) -> list[Any]:
    """묶음의 문장(sentences.jsonl의 줄) first~last를 문단의 시작 표시로 나눈 문단."""
    paragraphs: list[dict[str, Any]] = []
    for sentence in sentences[first : last + 1]:
        if sentence["is_paragraph_start"] or not paragraphs:
            paragraphs.append({"paragraph_idx": len(paragraphs), "sentences": []})
        paragraphs[-1]["sentences"].append({"idx": sentence["idx"], "text": sentence["text"]})
    return paragraphs


def test_what_the_upload_route_stored_is_what_inspection_reads(
    clean_db: str, client: TestClient
) -> None:
    """TC-4.5.13. Epic 3의 정상 묶음을 적재 경로로 올리고, 적재 응답의 책과 버전을 조회한다."""
    token = add_admin_login(clean_db)
    reader_token = add_login(clean_db, READER, role="user")
    draft = normal_bundle()

    loaded = upload(client, token, to_zip_bytes(draft))

    assert loaded.status_code == 200, loaded.text
    book_id = loaded.json()["book"]["id"]
    version_no = loaded.json()["book"]["version_no"]
    summary = get_ok(client, token, f"/api/admin/books/{book_id}/versions/{version_no}")
    chapter = get_ok(client, token, f"/api/admin/books/{book_id}/versions/{version_no}/chapters/1")
    reader_chapter = get_ok(client, reader_token, f"/api/books/{book_id}/chapters/1")

    assert (summary["chapter_count"], summary["sentence_count"], summary["scene_count"]) == (
        2,
        10,
        3,
    )
    assert summary["embedding_models"] == [
        {"name": "muq-mulan", "dim": VECTOR_DIM, "scene_count": 3}
    ]
    scenes = {scene["id"]: scene for scene in draft.scenes}
    assert chapter["scenes"] == [
        {
            "id": scene_id,
            "start_sentence_idx": start,
            "end_sentence_idx": end,
            "caption": scenes[scene_id]["caption"],
            "valence": None,
            "arousal": None,
            "tags": None,
            "gems": None,
            "mentioned_tracks": [],
            "embedding_models": ["muq-mulan"],
        }
        for scene_id, start, end in (("s1", 0, 2), ("s2", 4, 5))
    ]
    # 1챕터는 문장 0~5다. 2챕터의 첫 문장 인덱스가 6이다(정상 묶음의 manifest.json).
    paragraphs = expected_paragraphs(draft.sentences, 0, 5)
    assert reader_chapter["paragraphs"] == paragraphs
    assert chapter["paragraphs"] == paragraphs
    assert [
        (sentence["idx"], sentence["text"])
        for paragraph in reader_chapter["paragraphs"]
        for sentence in paragraph["sentences"]
    ] == [(sentence["idx"], sentence["text"]) for sentence in draft.sentences[:6]]


# --- TC-4.5.11 (응답 대조) --------------------------------------------------------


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
    """TC-4.5.11. TC-4.5.3 ~ TC-4.5.10의 실제 응답(200, 404, 400)이 문서의 스키마에 맞는다.

    author가 null인 응답과 문자열인 응답, 평가 라벨이 있는 장면과 null인 장면, 빈 목록과 항목이
    있는 목록을 모두 대어 본다.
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
    store_book(clean_db, old_book())
    check(BOOK_PATH, BOOK_URL, 200)
    store_book(clean_db, another_book())
    store_book(clean_db, normal_book())
    check(LIST_PATH, LIST_PATH, 200)
    check(BOOK_PATH, BOOK_URL, 200)
    check(VERSION_PATH, f"{BOOK_URL}/versions/1", 200)
    check(VERSION_PATH, f"{BOOK_URL}/versions/2", 200)
    for chapter_url in (f"{BOOK_URL}/versions/1/chapters/1", f"{BOOK_URL}/versions/2/chapters/1"):
        check(CHAPTER_PATH, chapter_url, 200)
    check(CHAPTER_PATH, f"{BOOK_URL}/versions/2/chapters/3", 200)
    check(BOOK_PATH, "/api/admin/books/no-such-book", 404)
    check(BOOK_PATH, "/api/admin/books/%00", 404)
    check(VERSION_PATH, f"{BOOK_URL}/versions/99999999999999999999", 404)
    check(CHAPTER_PATH, f"{BOOK_URL}/versions/2/chapters/4", 404)
    check(VERSION_PATH, f"{BOOK_URL}/versions/abc", 400)
    check(CHAPTER_PATH, f"{BOOK_URL}/versions/2/chapters/1.0", 400)

    # 전제: 네 경로의 성공 응답과 세 경로의 404, 두 경로의 400을 모두 대조했다.
    assert set(checked) >= {
        (LIST_PATH, 200),
        (BOOK_PATH, 200),
        (VERSION_PATH, 200),
        (CHAPTER_PATH, 200),
        (BOOK_PATH, 404),
        (VERSION_PATH, 404),
        (CHAPTER_PATH, 404),
        (VERSION_PATH, 400),
        (CHAPTER_PATH, 400),
    }


# --- TC-6.1.9 (적재에서 조회까지) ---------------------------------------------------------


def test_uploaded_track_ids_come_back_in_the_admin_chapter_with_nulls(
    clean_db: str, client: TestClient
) -> None:
    """TC-6.1.9. 적재 경로로 올린 곡 ID가 저장소를 거쳐 관리자용 챕터 조회에 그대로 나온다.

    가짜 저장소를 끼운 단위 테스트(tests/admin/test_books_router.py)는 저장소가 쌍을 돌려주지 않아도
    초록이다. 여기서는 적재, 저장, 읽기, 응답을 한 번에 지난다. 적지 않은 artist와 곡 ID는 빼지 않고
    null이며, 응답은 문서의 스키마와 맞는다.
    """
    document = client.get(OPENAPI_PATH).json()
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    # 1챕터에 걸치는 장면 s2다.
    assert draft.scenes[1]["id"] == "s2"
    draft.scenes[1]["mentioned_tracks"] = [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1},
        {"title": "Song B"},
    ]

    loaded = upload(client, token, to_zip_bytes(draft))

    assert loaded.status_code == 200, loaded.text
    book_id = loaded.json()["book"]["id"]
    version_no = loaded.json()["book"]["version_no"]
    response = get(client, token, f"/api/admin/books/{book_id}/versions/{version_no}/chapters/1")

    assert response.status_code == 200, response.text
    scenes = {scene["id"]: scene for scene in response.json()["scenes"]}
    assert scenes["s2"]["mentioned_tracks"] == [
        {"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1},
        {"title": "Song B", "artist": None, "spotify_track_id": None},
    ]
    assert scenes["s1"]["mentioned_tracks"] == []
    assert documented_mismatches(document, CHAPTER_PATH, response) == []
