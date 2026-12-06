"""묶음 적재 경로와 실제 어댑터, 실제 repository, 데이터베이스를 이은 통합 테스트.

docs/backlog/epic-3/testcase.md의 TC-3.5.1 ~ TC-3.5.4, TC-3.5.7 ~ TC-3.5.10, TC-3.5.13을 확인한다.
계약은 docs/API.md 4.9절이다.

- 앱은 create_app()으로 만들고, 묶음 읽기(ZipBundleReader), 책 저장(BooksRepository), 트랜잭션
  (DbSession)은 실제의 것을 쓴다. 묶음은 tests/support/bundles.py의 to_zip_bytes()로 만든 zip이다.
  TC-3.5.4는 reader를, TC-3.5.8은 책 저장을 바꿔 끼운다.
- 로그인 상태는 add_login()과 add_admin_login()이 테이블에 직접 넣는다. 로그인 경로는 Epic 1의
  테스트가 확인했으므로, 여기서는 관문이 읽는 행만 만든다.
- 준비와 확인은 앱과 다른 엔진으로, SQL 문장 하나마다 트랜잭션 하나로 한다(execute). 경로가 저장한
  것을 경로나 repository로 다시 읽으면 둘이 함께 틀려도 초록이기 때문이다.
- SQL로 모델을 넣고 빼는 테스트(TC-3.5.10)는 앱과 TestClient를 다시 만들지 않는다. 앱이 모델의
  목록을 메모리에 담아 두면 드러나야 하기 때문이다(ADR-043).
- 응답의 본문은 키까지 정확히 견준다.
"""

import asyncio
import io
import json
import math
import uuid
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.router import get_bundle_reader
from app.books.repository import BooksRepository, get_books_repository
from app.core import security
from app.core.config import get_settings
from app.core.database import DbSession, create_engine
from app.core.ports import BookToStore, EmbeddingModelInfo
from app.main import create_app
from tests.support.bundles import (
    BundleDraft,
    FakeBundleReader,
    normal_bundle,
    to_zip_bytes,
    vector_file_name,
)
from tests.support.settings import TEST_FRONTEND_URL

pytestmark = pytest.mark.integration

BUNDLES_PATH = "/api/admin/bundles"
SESSION_COOKIE = "diegesis_session"
EVIL_ORIGIN = "https://evil.example"
SESSION_TTL = timedelta(hours=336)

BOOK_ID = "sample-novel"
ADMIN = "admin@example.com"
READER = "reader@example.com"
LEFT = "left@example.com"

# embedding_models를 뺀, 책 한 권을 저장하면 행이 생기는 다섯 테이블.
BOOK_TABLES = ("books", "book_versions", "chapters", "scenes", "scene_embeddings")
NO_ROWS = dict.fromkeys(BOOK_TABLES, 0)
NORMAL_BUNDLE_ROWS = {
    "books": 1,
    "book_versions": 1,
    "chapters": 2,
    "scenes": 3,
    "scene_embeddings": 3,
}

BUNDLE_INVALID_MESSAGE = "묶음이 규격에 맞지 않습니다."
MUQ_VECTOR_FILE = vector_file_name("muq-mulan")


# --- SQL ----------------------------------------------------------------------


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


def add_login(url: str, email: str, *, role: str) -> str:
    """email의 사람을 role로 허용 목록에 넣고 로그인 상태를 만든 뒤, 그 쿠키 값을 돌려준다.

    허용 목록, users, login_sessions의 순서로 문장마다 트랜잭션 하나로 넣는다. 그래서 로그인 상태는
    허용 목록에 들어간 시각보다 늦게 만들어지고, 관문을 통과한다(app/core/gate.py). 만료 시각은
    데이터베이스의 now()에 SESSION_TTL을 더한 시각이다.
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


def add_admin_login(url: str) -> str:
    """역할이 admin인 사람(ADMIN)의 로그인 상태를 만들고 그 쿠키 값을 돌려준다."""
    return add_login(url, ADMIN, role="admin")


def row_counts(url: str) -> dict[str, int]:
    return {
        table: execute(url, f"SELECT count(*) AS n FROM {table}")[0]["n"] for table in BOOK_TABLES
    }


def versions(url: str) -> list[dict[str, Any]]:
    return execute(
        url,
        "SELECT id, version_no, is_current FROM book_versions "
        "WHERE book_id = :book_id ORDER BY version_no",
        book_id=BOOK_ID,
    )


def scenes_of(url: str, version_id: uuid.UUID) -> dict[str, str]:
    """그 버전의 장면. external_id에서 캡션으로."""
    rows = execute(
        url,
        "SELECT external_id, caption FROM scenes WHERE book_version_id = :version_id",
        version_id=version_id,
    )
    return {row["external_id"]: row["caption"] for row in rows}


def vectors_of(url: str, version_id: uuid.UUID) -> dict[str, list[float]]:
    """그 버전의 장면 벡터. external_id에서 저장된 값으로."""
    rows = execute(
        url,
        "SELECT s.external_id, e.embedding::real[] AS embedding "
        "FROM scene_embeddings e JOIN scenes s ON s.id = e.scene_id "
        "WHERE s.book_version_id = :version_id",
        version_id=version_id,
    )
    return {row["external_id"]: list(row["embedding"]) for row in rows}


# --- HTTP ---------------------------------------------------------------------


def upload(
    client: TestClient,
    token: str | None,
    data: bytes,
    *,
    origin: str = TEST_FRONTEND_URL,
    filename: str = "sample-novel.zip",
    content_type: str = "application/zip",
) -> httpx.Response:
    """data를 file 필드에 담아 올린다. token이 None이면 쿠키를 붙이지 않는다."""
    client.cookies.clear()
    headers = {"Origin": origin}
    if token is not None:
        headers["Cookie"] = f"{SESSION_COOKIE}={token}"
    return client.post(
        BUNDLES_PATH, files={"file": (filename, data, content_type)}, headers=headers
    )


def assert_bundle_invalid(response: httpx.Response) -> list[dict[str, Any]]:
    """422 BUNDLE_INVALID이며 본문이 정확히 code, message, detail이다. detail을 돌려준다."""
    assert response.status_code == 422, response.text
    body = response.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "BUNDLE_INVALID"
    assert body["message"] == BUNDLE_INVALID_MESSAGE
    for item in body["detail"]:
        assert set(item) <= {"file", "line_no", "reason"}
        assert {"file", "reason"} <= set(item)
    return body["detail"]


def success(version_no: int, **overrides: Any) -> dict[str, Any]:
    return {
        "bundle_type": "book",
        "book": {"id": BOOK_ID, "version_no": version_no},
        "ignored_fields": [],
        "normalized_embeddings": [],
        **overrides,
    }


@pytest.fixture
def app(clean_db: str) -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


# --- TC-3.5.1 -----------------------------------------------------------------


def test_admin_loads_the_normal_bundle(clean_db: str, client: TestClient) -> None:
    """TC-3.5.1."""
    token = add_admin_login(clean_db)

    response = upload(client, token, to_zip_bytes(normal_bundle()))

    assert response.status_code == 200, response.text
    assert response.json() == success(1)
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS
    assert execute(clean_db, "SELECT id, title FROM books") == [
        {"id": BOOK_ID, "title": "견본 소설"}
    ]
    [version] = versions(clean_db)
    assert (version["version_no"], version["is_current"]) == (1, True)
    assert set(scenes_of(clean_db, version["id"])) == {"s1", "s2", "s3"}
    assert set(vectors_of(clean_db, version["id"])) == {"s1", "s2", "s3"}


# --- TC-3.5.2 -----------------------------------------------------------------


def revised(draft: BundleDraft) -> BundleDraft:
    """제목과 장면을 바꾼 묶음. s2를 s2-revised로 바꾸고 그 캡션과 벡터의 id도 바꾼다."""
    draft.manifest["book"]["title"] = "견본 소설 (개정판)"
    draft.scenes[1]["id"] = "s2-revised"
    draft.scenes[1]["caption"] = "soft strings, hopeful and calm"
    rows = draft.vectors[MUQ_VECTOR_FILE]
    rows[1] = ("s2-revised", rows[1][1])
    return draft


def test_same_book_again_is_loaded_as_version_2(clean_db: str, client: TestClient) -> None:
    """TC-3.5.2."""
    token = add_admin_login(clean_db)
    assert upload(client, token, to_zip_bytes(normal_bundle())).status_code == 200

    response = upload(client, token, to_zip_bytes(revised(normal_bundle())))

    assert response.status_code == 200, response.text
    assert response.json() == success(2)
    first, second = versions(clean_db)
    assert (first["version_no"], first["is_current"]) == (1, False)
    assert (second["version_no"], second["is_current"]) == (2, True)
    # 버전 1의 장면과 벡터가 그대로 남아 있다.
    assert set(scenes_of(clean_db, first["id"])) == {"s1", "s2", "s3"}
    assert set(vectors_of(clean_db, first["id"])) == {"s1", "s2", "s3"}
    assert set(scenes_of(clean_db, second["id"])) == {"s1", "s2-revised", "s3"}
    assert set(vectors_of(clean_db, second["id"])) == {"s1", "s2-revised", "s3"}
    assert execute(clean_db, "SELECT title FROM books") == [{"title": "견본 소설 (개정판)"}]


# --- TC-3.5.3 -----------------------------------------------------------------


def test_invalid_bundle_is_rejected_with_all_errors_and_nothing_is_saved(
    clean_db: str, client: TestClient
) -> None:
    """TC-3.5.3."""
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.manifest["book"]["id"] = "Sample"
    draft.scenes[0]["gems"] = ["fear"]

    response = upload(client, token, to_zip_bytes(draft))

    detail = assert_bundle_invalid(response)
    assert len(detail) == 2
    [manifest_item] = [item for item in detail if item["file"] == "manifest.json"]
    [scene_item] = [item for item in detail if item["file"] == "scenes.jsonl"]
    # 줄을 가리킬 수 없는 오류에는 line_no 키가 없다. null로 담지 않는다.
    assert "line_no" not in manifest_item
    assert "Sample" in manifest_item["reason"]
    assert scene_item["line_no"] == 1
    assert "fear" in scene_item["reason"]
    assert row_counts(clean_db) == NO_ROWS


# --- TC-3.5.4 -----------------------------------------------------------------


def test_only_admin_from_the_frontend_can_load_and_the_reader_is_not_called_otherwise(
    clean_db: str, app: FastAPI, client: TestClient
) -> None:
    """TC-3.5.4. 관문이나 출처 확인에서 거절된 요청의 묶음은 읽지 않는다."""
    reader = FakeBundleReader()
    app.dependency_overrides[get_bundle_reader] = lambda: reader
    admin = add_admin_login(clean_db)
    user = add_login(clean_db, READER, role="user")
    left = add_login(clean_db, LEFT, role="user")
    execute(clean_db, "DELETE FROM allowed_emails WHERE email = :email", email=LEFT)
    data = to_zip_bytes(normal_bundle())

    cases = [
        (None, TEST_FRONTEND_URL, 401, "NOT_AUTHENTICATED"),
        (left, TEST_FRONTEND_URL, 403, "NOT_ALLOWED"),
        (user, TEST_FRONTEND_URL, 403, "ADMIN_ONLY"),
        (admin, EVIL_ORIGIN, 403, "ORIGIN_MISMATCH"),
    ]
    for token, origin, status_code, code in cases:
        response = upload(client, token, data, origin=origin)

        assert response.status_code == status_code, response.text
        body = response.json()
        assert set(body) == {"code", "message"}
        assert body["code"] == code

    assert reader.call_count == 0
    assert row_counts(clean_db) == NO_ROWS


# --- TC-3.5.7 -----------------------------------------------------------------


def test_file_that_is_not_a_zip_is_bundle_invalid(clean_db: str, client: TestClient) -> None:
    """TC-3.5.7의 앞의 경우. 400이 아니라 422다."""
    token = add_admin_login(clean_db)

    response = upload(
        client,
        token,
        "책 묶음이 아닌 글\n".encode(),
        filename="notes.txt",
        content_type="text/plain",
    )

    [item] = assert_bundle_invalid(response)
    assert set(item) == {"file", "reason"}
    assert item["file"] == ""
    assert row_counts(clean_db) == NO_ROWS


def test_music_bundle_is_bundle_invalid(clean_db: str, client: TestClient) -> None:
    """TC-3.5.7의 뒤의 경우. 책 묶음의 bundle_type만 music으로 바꾼 묶음은 음악 묶음으로 검증되어
    422로 끝나고 아무것도 저장하지 않는다(E5 S5.4). 음악 묶음에 있어야 할 files.tracks와
    files.segments가 없다는 manifest.json의 오류다.
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.manifest["bundle_type"] = "music"

    response = upload(client, token, to_zip_bytes(draft))

    detail = assert_bundle_invalid(response)
    assert [set(item) for item in detail] == [{"file", "reason"}] * 2
    assert [item["file"] for item in detail] == ["manifest.json"] * 2
    assert "files.tracks" in detail[0]["reason"]
    assert "files.segments" in detail[1]["reason"]
    assert row_counts(clean_db) == NO_ROWS


def test_bundle_of_an_unknown_kind_is_bundle_invalid_with_one_manifest_error(
    clean_db: str, client: TestClient
) -> None:
    """모르는 종류(audio)의 묶음은 manifest.json의 오류 하나인 422이고 아무것도 저장하지 않는다.

    책 묶음도 음악 묶음도 아니므로 나머지 파일을 검사하지 않는다(E3 S3.3, E5 S5.4).
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.manifest["bundle_type"] = "audio"

    response = upload(client, token, to_zip_bytes(draft))

    [item] = assert_bundle_invalid(response)
    assert set(item) == {"file", "reason"}
    assert item["file"] == "manifest.json"
    assert "audio" in item["reason"]
    assert row_counts(clean_db) == NO_ROWS
    assert execute(clean_db, "SELECT count(*) AS n FROM tracks") == [{"n": 0}]


def test_bundle_missing_a_named_file_is_bundle_invalid_naming_that_file(
    clean_db: str, client: TestClient
) -> None:
    """manifest.json은 읽었고 적힌 장면 파일이 없다. 그 파일의 오류 하나인 422다(1차 리뷰 TST-2)."""
    token = add_admin_login(clean_db)

    response = upload(
        client, token, to_zip_bytes(normal_bundle(), overrides={"scenes.jsonl": None})
    )

    [item] = assert_bundle_invalid(response)
    assert set(item) == {"file", "reason"}
    assert item["file"] == "scenes.jsonl"
    assert row_counts(clean_db) == NO_ROWS


@pytest.mark.parametrize(
    "extra",
    [{}, {"not-here.jsonl": b"this line is not json\n"}],
    ids=["file-missing", "line-not-json"],
)
def test_book_bundle_naming_an_unreadable_file_under_a_music_key_is_loaded(
    clean_db: str, client: TestClient, extra: dict[str, bytes]
) -> None:
    """1차 리뷰 BEH-1. files.tracks는 책 묶음의 규격에 없는 필드다(docs/AI_CONTRACT.md 2절, 4.1절).

    어댑터는 묶음의 종류를 보지 않고 그 키의 파일도 읽는다. 그 파일이 없거나 JSON이 아니어도 규격을
    지킨 책 묶음은 그 필드를 무시한 필드로 알리며 적재된다. Epic 3에서와 같다.
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.manifest["files"]["tracks"] = "not-here.jsonl"

    response = upload(client, token, to_zip_bytes(draft, extra=extra))

    assert response.status_code == 200, response.text
    assert response.json() == success(
        1, ignored_fields=[{"file": "manifest.json", "field": "files.tracks"}]
    )
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS


def test_book_bundle_naming_its_own_vector_file_under_a_music_key_is_loaded(
    clean_db: str, client: TestClient
) -> None:
    """2차 리뷰 BEH-1. files.tracks가 그 책 묶음 자신의 벡터 파일을 가리킨다.

    어댑터는 그 파일을 JSONL로도 읽어 오류를 내지만, 벡터 파일로는 읽는다. 규격을 지킨 책 묶음은
    files.tracks를 무시한 필드로 알리며 적재된다. Epic 3에서와 같다.
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.manifest["files"]["tracks"] = MUQ_VECTOR_FILE

    response = upload(client, token, to_zip_bytes(draft))

    assert response.status_code == 200, response.text
    assert response.json() == success(
        1, ignored_fields=[{"file": "manifest.json", "field": "files.tracks"}]
    )
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS


def test_book_bundle_naming_its_own_vector_file_as_scenes_and_under_a_music_key_is_invalid(
    clean_db: str, client: TestClient
) -> None:
    """3차 리뷰 TST-1. files.scenes, files.embeddings, 그리고 규격에 없는 files.tracks가 모두 그 책
    묶음 자신의 벡터 파일을 가리킨다.

    어댑터는 그 파일을 벡터 파일로는 읽지만, 장면 파일(JSONL)로는 읽지 못한다. 그 읽기 오류는
    규격에 있는 키의 오류이므로, 무시한 필드가 같은 이름을 가리켜도 그 파일을 가리키는 422다.
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.manifest["files"]["scenes"] = MUQ_VECTOR_FILE
    draft.manifest["files"]["tracks"] = MUQ_VECTOR_FILE

    response = upload(client, token, to_zip_bytes(draft))

    detail = assert_bundle_invalid(response)
    assert detail, response.text
    assert {item["file"] for item in detail} == {MUQ_VECTOR_FILE}, detail
    assert row_counts(clean_db) == NO_ROWS


MIB = 1024 * 1024


def bundle_with_total_size(total: int) -> bytes:
    """정상 묶음에 0으로 채운 파일을 더해, zip의 목차에 적힌 푼 크기의 합이 total바이트인 zip."""

    def declared_total(data: bytes) -> int:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return sum(info.file_size for info in archive.infolist())

    base = declared_total(to_zip_bytes(normal_bundle()))
    data = to_zip_bytes(normal_bundle(), extra={"padding.bin": b"\0" * (total - base)})
    assert declared_total(data) == total
    return data


def test_assembled_app_reads_bundles_within_the_uncompressed_size_of_the_setting(
    clean_db: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """create_app()이 끼운 reader가 BUNDLE_MAX_UNCOMPRESSED_SIZE_MB를 상한으로 쓴다(1차 리뷰 TST-3).

    상한이 1MB인 환경에서 푼 크기의 합이 1MiB+1인 묶음은 file이 빈 문자열인 오류 하나로 거부하고,
    1MiB인 묶음은 적재한다(API.md 4.9절, AI_CONTRACT.md 5절).
    """
    monkeypatch.setenv("BUNDLE_MAX_UNCOMPRESSED_SIZE_MB", "1")
    get_settings.cache_clear()
    token = add_admin_login(clean_db)

    over = upload(client, token, bundle_with_total_size(MIB + 1))

    [item] = assert_bundle_invalid(over)
    assert set(item) == {"file", "reason"}
    assert item["file"] == ""
    assert row_counts(clean_db) == NO_ROWS

    at_limit = upload(client, token, bundle_with_total_size(MIB))

    assert at_limit.status_code == 200, at_limit.text
    assert at_limit.json() == success(1)


def ascii_jsonl(values: list[Any]) -> bytes:
    """줄마다 JSON 하나. ASCII 밖의 글자는 JSON의 이스케이프(\\u0000, \\udfff)로 쓴다."""
    return "".join(json.dumps(value) + "\n" for value in values).encode("ascii")


def test_text_that_cannot_be_stored_is_bundle_invalid_and_leaves_nothing(
    clean_db: str, client: TestClient
) -> None:
    """캡션의 짝이 없는 서로게이트와 문장의 U+0000은 그 줄의 BUNDLE_INVALID다(1차 리뷰 COR-1).

    검증을 통과하면 저장하다가 데이터베이스의 오류로 위치 없는 500이 된다.
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.scenes[0]["caption"] = "c\udfff"
    draft.sentences[3]["text"] = "a\u0000b"
    overrides = {
        "sentences.jsonl": ascii_jsonl(draft.sentences),
        "scenes.jsonl": ascii_jsonl(draft.scenes),
    }

    response = upload(client, token, to_zip_bytes(normal_bundle(), overrides=overrides))

    detail = assert_bundle_invalid(response)
    assert sorted((item["file"], item["line_no"]) for item in detail) == [
        ("scenes.jsonl", 1),
        ("sentences.jsonl", 4),
    ]
    assert row_counts(clean_db) == NO_ROWS


def test_label_too_small_for_a_32_bit_real_is_loaded_as_zero(
    clean_db: str, client: TestClient
) -> None:
    """0이 아닌 아주 작은 valence와 arousal도 적재되고, 32비트 실수로 반올림한 0으로 담긴다.

    2차 리뷰 COR-1. 두 컬럼은 REAL이다. 검증은 -1 이상 1 이하인 값을 받는데, 이 값을 그대로 넘기면
    PostgreSQL이 REAL로 바꾸다 underflow 오류를 내서 위치 없는 500이 된다.
    """
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.scenes[0]["valence"] = 5e-324
    draft.scenes[1]["arousal"] = -1e-46

    response = upload(client, token, to_zip_bytes(draft))

    assert response.status_code == 200, response.text
    assert response.json() == success(1)
    [version] = versions(clean_db)
    labels = {
        row["external_id"]: (row["valence"], row["arousal"])
        for row in execute(
            clean_db,
            "SELECT external_id, valence, arousal FROM scenes WHERE book_version_id = :version_id",
            version_id=version["id"],
        )
    }
    assert labels == {"s1": (0.0, None), "s2": (None, 0.0), "s3": (None, None)}


# --- TC-3.5.8 -----------------------------------------------------------------

FAILURE_TEXT = "saveThenFail-secret-7d2e"


class SaveThenFail:
    """실제 repository로 저장한 뒤 예외를 던지는 책 저장소.

    던지기 전에 같은 트랜잭션에서 books의 행을 센다. 저장이 실제로 일어났다는 전제를 확인하려는
    것이다.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = BooksRepository(session)
        self.books_before_failing: int | None = None

    async def list_embedding_models(self) -> list[EmbeddingModelInfo]:
        return await self._repository.list_embedding_models()

    async def save_book_version(self, book: BookToStore) -> int:
        await self._repository.save_book_version(book)
        self.books_before_failing = await self._session.scalar(text("SELECT count(*) FROM books"))
        raise RuntimeError(FAILURE_TEXT)


def test_failure_while_saving_is_500_and_leaves_nothing(clean_db: str, app: FastAPI) -> None:
    """TC-3.5.8."""
    stores: list[SaveThenFail] = []

    def save_then_fail(session: DbSession) -> SaveThenFail:
        store = SaveThenFail(session)
        stores.append(store)
        return store

    app.dependency_overrides[get_books_repository] = save_then_fail
    token = add_admin_login(clean_db)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = upload(client, token, to_zip_bytes(normal_bundle()))

    assert response.status_code == 500, response.text
    body = response.json()
    assert set(body) == {"code", "message"}
    assert body["code"] == "INTERNAL_ERROR"
    assert FAILURE_TEXT not in response.text
    # 전제: 저장은 실제로 일어났다. 그 뒤의 예외로 트랜잭션 전체가 되돌려졌다.
    [store] = stores
    assert store.books_before_failing == 1
    assert row_counts(clean_db) == NO_ROWS


# --- TC-3.5.9 -----------------------------------------------------------------


def test_vector_is_normalized_and_unknown_field_is_ignored(
    clean_db: str, client: TestClient
) -> None:
    """TC-3.5.9."""
    token = add_admin_login(clean_db)
    draft = normal_bundle()
    draft.scenes[0]["literary_tags"] = ["melancholy"]
    scene_id, values = draft.vectors[MUQ_VECTOR_FILE][0]
    # 길이가 1인 벡터를 두 배로 늘려 길이가 2.0인 벡터를 만든다. 32비트 실수로도 값이 바뀌지 않는다.
    draft.vectors[MUQ_VECTOR_FILE][0] = (scene_id, [2 * value for value in values])
    assert math.isclose(math.hypot(*draft.vectors[MUQ_VECTOR_FILE][0][1]), 2.0, rel_tol=1e-6)

    response = upload(client, token, to_zip_bytes(draft))

    assert response.status_code == 200, response.text
    assert response.json() == success(
        1,
        ignored_fields=[{"file": "scenes.jsonl", "field": "literary_tags"}],
        normalized_embeddings=[{"file": MUQ_VECTOR_FILE, "count": 1}],
    )
    [version] = versions(clean_db)
    stored = vectors_of(clean_db, version["id"])
    assert abs(math.hypot(*stored[scene_id]) - 1) <= 0.0001
    # 방향은 그대로다. 길이가 1인 원래의 벡터와 같은 값이 된다.
    assert stored[scene_id] == pytest.approx(values, abs=1e-6)


# --- TC-3.5.10 ----------------------------------------------------------------


def test_models_added_or_removed_by_sql_apply_without_recreating_the_app(
    clean_db: str, client: TestClient
) -> None:
    """TC-3.5.10. 앱과 TestClient는 처음에 만든 그대로 쓴다."""
    token = add_admin_login(clean_db)
    data = to_zip_bytes(normal_bundle(models=(("new-model", 4),)))
    execute(clean_db, "INSERT INTO embedding_models (name, dim) VALUES ('new-model', 4)")

    first = upload(client, token, data)

    assert first.status_code == 200, first.text
    assert first.json() == success(1)

    execute(clean_db, "DELETE FROM books WHERE id = :book_id", book_id=BOOK_ID)
    execute(clean_db, "DELETE FROM embedding_models WHERE name = 'new-model'")

    second = upload(client, token, data)

    detail = assert_bundle_invalid(second)
    assert any(
        item["file"] == "manifest.json" and "new-model" in item["reason"] for item in detail
    ), detail
    assert row_counts(clean_db) == NO_ROWS


# --- TC-3.5.13 ----------------------------------------------------------------


def test_accepted_schema_version_no_comes_from_the_setting(
    clean_db: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-3.5.13. BOOK_BUNDLE_SCHEMA_VERSION_NO가 2인 환경."""
    monkeypatch.setenv("BOOK_BUNDLE_SCHEMA_VERSION_NO", "2")
    get_settings.cache_clear()
    token = add_admin_login(clean_db)

    old = upload(client, token, to_zip_bytes(normal_bundle()))

    [item] = assert_bundle_invalid(old)
    assert item["file"] == "manifest.json"
    assert row_counts(clean_db) == NO_ROWS

    draft = normal_bundle()
    draft.manifest["schema_version_no"] = 2
    new = upload(client, token, to_zip_bytes(draft))

    assert new.status_code == 200, new.text
    assert new.json() == success(1)
    assert row_counts(clean_db) == NORMAL_BUNDLE_ROWS
