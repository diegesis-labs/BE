"""위치 알림의 경로를 실제 저장소, 데이터베이스와 이은 통합 테스트.

docs/backlog/epic-6/testcase.md의 TC-6.4.32(흐름), TC-6.4.33(문장의 수), TC-6.4.34(실패와
트랜잭션), TC-6.4.35(읽은 위치와 로그), TC-6.4.36(없는 대상과 범위)을 확인한다. 계약은 docs/API.md
4.7절이고, 판단의 세부와 서명과 저장의 순서는 ADR-072, R2의 설정이 비어 있을 때는 ADR-064가 정한다.

- 앱은 create_app()으로 만들고, 세 저장소와 트랜잭션(DbSession)은 실제의 것을 쓴다. 500을 응답으로
  보려고 TestClient(app, raise_server_exceptions=False)로 띄운다.
- 음원 저장소는 tests/support/music.py의 FakeObjectStorage를 set_object_storage_factory로 끼운다.
  부를 때마다 키와 순번이 든 서로 다른 주소를 돌려준다. R2의 설정이 비어 있는 경우만
  create_app()이 넣는 실제 구현체를 쓴다. 어느 경우도 네트워크에 요청하지 않는다.
- 상태는 tests/support/recommendation.py의 store_normal_books, store_normal_tracks로 넣는다
  (testcase.md의 "정상 상태"). 두 사용자 reader와 other의 로그인 상태는 store_normal_logins가
  만들며, 사용자의 ID는 READER_ID와 OTHER_ID다. 이 파일에서 사용자를 다시 만들지 않는다.
- 선곡 ID는 데이터베이스가 만든다. 테스트는 응답에서 읽어 다음 요청에 붙인다.
- 설정의 DEFAULT_EMBEDDING_MODEL은 m4이고, RECOMMENDATION_TOP_K는 케이스가 정한 값이다. clean_db가
  DATABASE_URL을 바꾸며 설정의 캐시를 비우므로, 이 값은 clean_db 뒤에 넣는다.
- recommendations의 행은 recommendation_rows가 SQL로 읽는다.
- 문장의 수는 관문이 보내는 문장을 빼고 센다(testcase.md). 그래서 HTTP 요청이 아니라, 경로가 쓰는
  것과 같은 방법(get_position_service)으로 조립한 service를 테스트의 이벤트 루프에서 직접 부르며
  센다. recorded_statements는 테스트 자신의 이벤트 루프에 있는 엔진에만 쓸 수 있어서 TestClient로
  띄운 앱에는 쓰지 못한다.
- 따로 적지 않으면 reader의 쿠키로 book-a의 1장에 보낸다. 상태를 바꾸는 요청이므로 Origin:
  TEST_FRONTEND_URL을 붙인다.
"""

import logging
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from app.core.config import Settings, get_settings
from app.core.database import DbSession
from app.core.ports import CandidateToStore, ObjectStorage, ObjectStorageError
from app.core.storage import set_object_storage_factory
from app.main import create_app
from app.music.repository import MusicRepository
from app.playback.repository import PlaybackRepository
from app.recommendation.repository import RecommendationRepository, get_recommendation_repository
from app.recommendation.router import get_position_service
from app.recommendation.service import (
    Keep,
    Play,
    PositionNotice,
    PositionResult,
    PositionService,
)
from tests.books.test_router import assert_error
from tests.books.test_router_integration import OPENAPI_PATH, SESSION_COOKIE, execute
from tests.recommendation.test_service_play import SERVICE_LOGGER, numbers_in
from tests.support.books import save_and_commit, sized_book
from tests.support.music import (
    FAKE_STORAGE_BUCKET,
    FAKE_STORAGE_HOST,
    FakeObjectStorage,
    save_tracks_and_commit,
    sized_tracks,
)
from tests.support.openapi import (
    conforms_to_documented_error,
    mismatches,
    operation,
    response_schema,
)
from tests.support.recommendation import (
    BOOK_A,
    BOOK_B,
    M4,
    OTHER_ID,
    READER_ID,
    StoredBooks,
    StoredTracks,
    add_normal_users,
    save_normal_books,
    save_normal_tracks,
    store_normal_books,
    store_normal_logins,
    store_normal_tracks,
)
from tests.support.settings import TEST_FRONTEND_URL
from tests.support.statements import recorded_statements
from tests.support.streaming import ID1, ID2

pytestmark = pytest.mark.integration

# 문서에 실린 경로의 모양.
PATH = "/api/books/{book_id}/position"

MISSING_BOOK = "no-such-book"

# 큰 상태(TC-6.4.33). sized_book의 장면과 sized_tracks의 구간은 이 모델의 벡터를 가진다.
BIG_BOOK = "big-book"
BIG_MODEL = "test-random"

# 가짜 음원 저장소와 감싼 저장소가 던지는 예외의 문구. 테스트만 아는 낱말을 넣어 둔다.
SIGN_FAILURE = "sign-failure-detail-3c8e"
SAVE_FAILURE = "save-failure-detail-9a1d"


# --- 준비 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Normal:
    """데이터베이스에 넣은 "정상 상태"와 두 사용자의 쿠키 값."""

    url: str
    books: StoredBooks
    tracks: StoredTracks
    tokens: Mapping[str, str]  # "reader", "other" → 쿠키 값


def use_settings(monkeypatch: pytest.MonkeyPatch, *, model: str = M4, top_k: int = 10) -> None:
    """DEFAULT_EMBEDDING_MODEL과 RECOMMENDATION_TOP_K를 넣고 설정의 캐시를 비운다."""
    monkeypatch.setenv("DEFAULT_EMBEDDING_MODEL", model)
    monkeypatch.setenv("RECOMMENDATION_TOP_K", str(top_k))
    get_settings.cache_clear()


@pytest.fixture
def normal(clean_db: str, monkeypatch: pytest.MonkeyPatch) -> Normal:
    """testcase.md의 "정상 상태"와 reader, other의 로그인 상태. 설정은 m4와 k 10이다."""
    books = store_normal_books(clean_db)
    tracks = store_normal_tracks(clean_db)
    tokens = store_normal_logins(clean_db)
    use_settings(monkeypatch)
    return Normal(url=clean_db, books=books, tracks=tracks, tokens=tokens)


@pytest.fixture
def storage() -> FakeObjectStorage:
    return FakeObjectStorage()


def storage_factory(storage: ObjectStorage) -> Callable[[Settings], ObjectStorage]:
    def factory(settings: Settings) -> ObjectStorage:
        return storage

    return factory


@pytest.fixture
def app(normal: Normal, storage: FakeObjectStorage) -> FastAPI:
    app = create_app()
    set_object_storage_factory(app, storage_factory(storage))
    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def position_url(book_id: str = BOOK_A) -> str:
    return f"/api/books/{book_id}/position"


def position_body(
    first: int, last: int, current: UUID | str | None = None, *, chapter_no: int | str = 1
) -> bytes:
    """위치 알림의 본문. 정수는 받은 그대로 적고, 문자열인 chapter_no는 JSON 문자열로 적는다."""
    chapter_json = f'"{chapter_no}"' if isinstance(chapter_no, str) else str(chapter_no)
    current_json = "null" if current is None else f'"{current}"'
    return (
        f'{{"chapter_no": {chapter_json}, "first_sentence_idx": {first}, '
        f'"last_sentence_idx": {last}, "current_recommendation_id": {current_json}}}'
    ).encode()


def post(
    client: TestClient, token: str, content: bytes, *, url: str | None = None
) -> httpx.Response:
    client.cookies.clear()
    return client.post(
        position_url() if url is None else url,
        content=content,
        headers={
            "Content-Type": "application/json",
            "Cookie": f"{SESSION_COOKIE}={token}",
            "Origin": TEST_FRONTEND_URL,
        },
    )


def recommendation_rows(url: str) -> list[dict[str, Any]]:
    """recommendations의 모든 행. 넣은 순서(created_at)로, 같은 목록 안에서는 rank_idx의 순서다."""
    return execute(
        url,
        "SELECT id, user_id, scene_id, candidate_list_id, rank_idx, selection_reason, "
        "embedding_model_id, track_id, segment_id, similarity, spotify_track_id "
        "FROM recommendations ORDER BY created_at, candidate_list_id, rank_idx",
    )


def new_rows(
    before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """after에서 before에 없던 행. rank_idx의 순서다."""
    seen = {row["id"] for row in before}
    return sorted((row for row in after if row["id"] not in seen), key=lambda row: row["rank_idx"])


def candidate_ids(response: httpx.Response) -> list[UUID]:
    """play 응답의 후보의 선곡 ID. 응답의 순서다."""
    body = response.json()
    assert body["action"] == "play", body
    return [UUID(candidate["recommendation_id"]) for candidate in body["candidates"]]


def assert_recorded(
    response: httpx.Response,
    rows: Sequence[Mapping[str, Any]],
    *,
    user_id: UUID,
    scene_id: UUID,
) -> UUID:
    """play 응답의 후보가 새로 생긴 행(rows)과 하나씩 맞는지 본다. 그 목록의 ID를 돌려준다.

    응답의 선곡 ID가 모두 행의 id이고, rank_idx의 순서가 응답의 순서이며, 행마다 사용자와 장면이
    그 요청의 것이고, candidate_list_id가 모두 같다.
    """
    assert [row["id"] for row in rows] == candidate_ids(response)
    assert [row["rank_idx"] for row in rows] == list(range(len(rows)))
    assert {row["user_id"] for row in rows} == {user_id}
    assert {row["scene_id"] for row in rows} == {scene_id}
    lists = {row["candidate_list_id"] for row in rows}
    assert len(lists) == 1, lists
    return lists.pop()


def documented_mismatches(document: Mapping[str, Any], response: httpx.Response) -> list[str]:
    """실제 응답이 이 경로의 문서가 그 상태에 적은 스키마에 맞지 않는 곳."""
    responses = operation(document, "POST", PATH)["responses"]
    status = str(response.status_code)
    if status not in responses:
        return [f"POST {PATH}의 문서에 {status}가 없다"]
    return mismatches(document, response_schema(document, responses[status]), response.json())


def signed_url(key: str, no: int) -> str:
    """FakeObjectStorage가 no번째로 서명한 key의 주소."""
    return f"https://{FAKE_STORAGE_HOST}/{FAKE_STORAGE_BUCKET}/{key}?X-Amz-Signature=fake-signature-{no}"


def sign_calls(storage: FakeObjectStorage) -> list[tuple[object, ...]]:
    return [call for call in storage.calls if call[0] == "sign_get_url"]


def assert_internal_error(response: httpx.Response, hidden: str) -> None:
    """500 INTERNAL_ERROR이며 본문이 정확히 code와 message다. 예외의 문구는 본문에 없다."""
    assert response.status_code == 500, response.text
    body = response.json()
    assert set(body) == {"code", "message"}, body
    assert body["code"] == "INTERNAL_ERROR"
    assert hidden not in response.text


# --- TC-6.4.32 흐름 ---------------------------------------------------------------


def test_flow_records_only_new_candidate_lists_and_keeps_the_same_scene(
    normal: Normal,
    client: TestClient,
    storage: FakeObjectStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-6.4.32. k가 2일 때 여덟 번의 요청과 그때마다의 recommendations의 행."""
    use_settings(monkeypatch, top_k=2)
    reader, other = normal.tokens["reader"], normal.tokens["other"]
    scenes = normal.books.scene_ids
    segments = normal.tracks.segment_ids
    document = client.get(OPENAPI_PATH).json()
    lists: list[UUID] = []

    # 1. s2의 play. 지정 곡 둘과 임베딩 후보 둘(b1, a2)이다. 지정 곡은 k에 세지 않는다.
    before = recommendation_rows(normal.url)
    first = post(client, reader, position_body(30, 40))
    after = recommendation_rows(normal.url)
    assert first.status_code == 200, first.text
    rows = new_rows(before, after)
    assert len(rows) == 4
    lists.append(assert_recorded(first, rows, user_id=READER_ID, scene_id=scenes["s2"]))
    assert [
        (row["selection_reason"], row["track_id"], row["segment_id"], row["spotify_track_id"])
        for row in rows
    ] == [
        ("designated", None, None, ID1),
        ("designated", None, None, ID2),
        ("embedding", "track_b", segments["b1"], None),
        ("embedding", "track_a", segments["a2"], None),
    ]
    candidates = first.json()["candidates"]
    assert [
        (
            c["selection_reason"],
            c["track"]["title"],
            c["track"]["spotify_track_id"],
            c["track"]["audio_url"],
        )
        for c in candidates
    ] == [
        ("designated", "Song A", ID1, None),
        ("designated", "Song C", ID2, None),
        ("embedding", "Moonlight Sonata", None, signed_url("audio/track_b.mp3", 1)),
        ("embedding", "Quiet Streets", None, signed_url("audio/track_a.mp3", 2)),
    ]
    assert sign_calls(storage) == [
        ("sign_get_url", "audio/track_b.mp3"),
        ("sign_get_url", "audio/track_a.mp3"),
    ]
    first_id, last_id = candidate_ids(first)[0], candidate_ids(first)[-1]

    # 2. 같은 장면(s2)에서 첫 후보를 재생 중이다. keep이고 행이 늘지 않는다.
    second = post(client, reader, position_body(41, 49, first_id))
    assert second.status_code == 200, second.text
    assert second.json() == {"action": "keep"}
    assert recommendation_rows(normal.url) == after

    # 3. (45, 55)에 걸친 장면은 s2뿐이다. 마지막 후보를 재생 중이므로 keep이다.
    third = post(client, reader, position_body(45, 55, last_id))
    assert third.status_code == 200, third.text
    assert third.json() == {"action": "keep"}
    assert recommendation_rows(normal.url) == after

    # 4. s3의 play. s3의 벡터와 세 구간의 유사도는 모두 0이므로 어느 구간인지는 보지 않는다.
    before = after
    fourth = post(client, reader, position_body(60, 70, first_id))
    after = recommendation_rows(normal.url)
    assert fourth.status_code == 200, fourth.text
    rows = new_rows(before, after)
    assert len(rows) == 2
    lists.append(assert_recorded(fourth, rows, user_id=READER_ID, scene_id=scenes["s3"]))

    # 5. other가 reader의 선곡 ID를 붙여도 그 기록은 other의 것이 아니다. play이고 other의 행이다.
    before = after
    fifth = post(client, other, position_body(30, 40, first_id))
    after = recommendation_rows(normal.url)
    assert fifth.status_code == 200, fifth.text
    rows = new_rows(before, after)
    assert len(rows) == 4
    lists.append(assert_recorded(fifth, rows, user_id=OTHER_ID, scene_id=scenes["s2"]))

    # 6. 전제: (20, 32)에는 s1(10~29)의 문장 10개와 s2(30~49)의 문장 3개가 걸친다. 언급된 곡이 있는
    #    s2를 고르므로, 재생 중인 s2의 후보가 있으면 keep이다.
    assert (29 - 20 + 1, 32 - 30 + 1) == (10, 3)
    sixth = post(client, reader, position_body(20, 32, first_id))
    assert sixth.status_code == 200, sixth.text
    assert sixth.json() == {"action": "keep"}
    assert recommendation_rows(normal.url) == after

    # 7. s1의 play. 지정 곡이 없고 임베딩 후보가 둘(a1, a2)이다.
    before = after
    seventh = post(client, reader, position_body(10, 20))
    after = recommendation_rows(normal.url)
    assert seventh.status_code == 200, seventh.text
    rows = new_rows(before, after)
    assert [row["segment_id"] for row in rows] == [segments["a1"], segments["a2"]]
    lists.append(assert_recorded(seventh, rows, user_id=READER_ID, scene_id=scenes["s1"]))

    # 8. s1의 후보를 재생 중일 때 (20, 32)는 s2의 play다.
    before = after
    eighth = post(client, reader, position_body(20, 32, candidate_ids(seventh)[0]))
    after = recommendation_rows(normal.url)
    assert eighth.status_code == 200, eighth.text
    rows = new_rows(before, after)
    assert len(rows) == 4
    lists.append(assert_recorded(eighth, rows, user_id=READER_ID, scene_id=scenes["s2"]))

    assert len(after) == 16
    # 한 응답의 행은 목록 ID가 같고, 응답마다 다르다.
    assert len(set(lists)) == len(lists) == 5
    assert documented_mismatches(document, first) == []
    assert documented_mismatches(document, second) == []


# --- TC-6.4.33 문장의 수 ------------------------------------------------------------


@dataclass
class Counted:
    """service.notify 한 번이 보낸 문장과 그 결과."""

    statements: list[str]
    result: PositionResult

    def first_id(self) -> UUID:
        assert isinstance(self.result, Play), self.result
        return self.result.candidates[0].recommendation_id


@dataclass
class Counter:
    """경로가 쓰는 것과 같은 방법으로 조립한 service의 notify가 보낸 문장을 센다."""

    engine: AsyncEngine
    session: AsyncSession
    counted: list[Counted] = field(default_factory=lambda: [])

    def service(self) -> PositionService:
        """지금의 설정으로 get_position_service를 함수로 불러 service를 만든다."""
        return get_position_service(
            BooksRepository(self.session),
            MusicRepository(self.session),
            RecommendationRepository(self.session),
            FakeObjectStorage(),
            reactions=PlaybackRepository(self.session),
        )

    async def count(
        self, book_id: str, first: int, last: int, current: UUID | None = None
    ) -> Counted:
        service = self.service()
        async with recorded_statements(self.engine) as statements:
            result = await service.notify(
                book_id, READER_ID, PositionNotice(1, first, last, current)
            )
        counted = Counted(statements=statements, result=result)
        self.counted.append(counted)
        return counted


def inserts_into_recommendations(statements: Sequence[str]) -> list[str]:
    return [s for s in statements if re.search(r"\bINSERT\s+INTO\s+recommendations\b", s, re.I)]


def has_insert(statements: Sequence[str]) -> bool:
    return any(re.search(r"\bINSERT\b", s, re.I) for s in statements)


async def test_statement_count_does_not_grow_with_scenes_segments_or_k(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TC-6.4.33. 장면이 없는 범위는 한 문장, 같은 장면의 keep은 두 문장 이하, play는 일곱 문장
    이하다(ADR-078).

    장면 300개가 모두 화면에 걸친 범위와 구간 2,000개, k 1과 10에서도 종류마다 수가 같다.
    """
    await save_normal_books(db_session_factory)
    await save_normal_tracks(db_session_factory)
    await add_normal_users(db_session_factory)

    async with db_session_factory() as session:
        counter = Counter(db_engine, session)

        # "정상 상태", m4, k 10.
        use_settings(monkeypatch, model=M4, top_k=10)
        empty = await counter.count(BOOK_A, 50, 59)
        s2_play = await counter.count(BOOK_A, 30, 40)
        keep = await counter.count(BOOK_A, 41, 49, s2_play.first_id())
        play_null = await counter.count(BOOK_A, 10, 20)
        play_with_id = await counter.count(BOOK_A, 10, 20, s2_play.first_id())

        # 큰 상태. 장면 300개(장면 n은 문장 n 하나)와 곡 200개의 구간 2,000개. 다른 세션에서 넣고
        # 커밋하므로, 이 세션의 다음 문장부터 보인다(READ COMMITTED).
        assert (
            await save_and_commit(
                db_session_factory, sized_book(BIG_BOOK, chapter_count=1, scene_count=300)
            )
            == 1
        )
        await save_tracks_and_commit(
            db_session_factory,
            sized_tracks(track_count=200, segment_count=2000, model=(BIG_MODEL, 512)),
        )
        big: dict[int, tuple[Counted, Counted, Counted]] = {}
        for top_k in (1, 10):
            use_settings(monkeypatch, model=BIG_MODEL, top_k=top_k)
            seed = await counter.count(BIG_BOOK, 5, 5)
            big_null = await counter.count(BIG_BOOK, 0, 299)
            big_with_id = await counter.count(BIG_BOOK, 0, 299, seed.first_id())
            big_keep = await counter.count(BIG_BOOK, 0, 299, big_with_id.first_id())
            big[top_k] = (big_null, big_with_id, big_keep)
        await session.rollback()

    # 전제: 문장을 모았고, 결과가 케이스가 뜻한 종류다.
    assert all(counted.statements for counted in counter.counted)
    assert isinstance(empty.result, Keep)
    assert isinstance(keep.result, Keep)
    assert isinstance(play_null.result, Play) and isinstance(play_with_id.result, Play)
    for top_k, (big_null, big_with_id, big_keep) in big.items():
        assert isinstance(big_null.result, Play) and isinstance(big_with_id.result, Play)
        assert isinstance(big_keep.result, Keep)
        # 후보가 정말 k개로 늘었다(큰 책의 장면에는 언급된 곡이 없다).
        assert len(big_null.result.candidates) == top_k
        assert len(big_with_id.result.candidates) == top_k

    # "정상 상태"의 수.
    assert len(empty.statements) == 1, empty.statements
    assert len(keep.statements) <= 2, keep.statements
    assert not has_insert(keep.statements)
    assert len(play_null.statements) <= 7, play_null.statements
    assert len(inserts_into_recommendations(play_null.statements)) == 1, play_null.statements
    assert len(play_with_id.statements) <= 7, play_with_id.statements
    assert len(inserts_into_recommendations(play_with_id.statements)) == 1

    # 장면과 구간의 수, k가 달라져도 종류마다 같은 수다.
    for big_null, big_with_id, big_keep in big.values():
        assert len(big_null.statements) == len(play_null.statements), big_null.statements
        assert len(big_with_id.statements) == len(play_with_id.statements), big_with_id.statements
        assert len(big_keep.statements) == len(keep.statements), big_keep.statements
        assert not has_insert(big_keep.statements)


# --- TC-6.4.34 실패와 트랜잭션 -------------------------------------------------------


def test_signing_failure_is_internal_error_without_rows(
    normal: Normal, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TC-6.4.34. 서명이 실패하면 500이고 후보를 하나도 기록에 남기지 않는다."""
    failing = FakeObjectStorage(error=ObjectStorageError(SIGN_FAILURE))
    app = create_app()
    set_object_storage_factory(app, storage_factory(failing))

    with TestClient(app, raise_server_exceptions=False) as client:
        document = client.get(OPENAPI_PATH).json()
        response = post(client, normal.tokens["reader"], position_body(10, 20))

    assert_internal_error(response, SIGN_FAILURE)
    # 전제: 서명을 불렀다.
    assert sign_calls(failing)
    assert recommendation_rows(normal.url) == []
    assert conforms_to_documented_error(document, "POST", PATH, 500, response.json()) == []


def test_without_r2_settings_only_requests_that_sign_fail(normal: Normal) -> None:
    """TC-6.4.34. R2의 값이 비어 있는 실제 구현체에서 서명이 필요 없는 응답은 200이다.

    음원 저장소를 바꿔 끼우지 않는다. R2_로 시작하는 값은 app_env가 지웠다. 빈 설정의 구현체는
    요청을 보내지 않고 예외를 던진다.
    """
    # 전제: R2의 값이 하나도 없다.
    settings = get_settings()
    assert (settings.r2_account_id, settings.r2_bucket, settings.r2_access_key_id) == ("", "", "")
    assert settings.r2_secret_access_key.get_secret_value() == ""
    reader = normal.tokens["reader"]

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        document = client.get(OPENAPI_PATH).json()
        failed = post(client, reader, position_body(10, 20))
        rows_after_failure = recommendation_rows(normal.url)
        no_scene = post(client, reader, position_body(50, 59))
        designated_only = post(client, reader, position_body(0, 10), url=position_url(BOOK_B))

    assert_internal_error(failed, "R2_")
    assert rows_after_failure == []
    assert conforms_to_documented_error(document, "POST", PATH, 500, failed.json()) == []
    assert no_scene.status_code == 200, no_scene.text
    assert no_scene.json() == {"action": "keep"}
    assert designated_only.status_code == 200, designated_only.text
    [candidate] = designated_only.json()["candidates"]
    assert candidate["selection_reason"] == "designated"
    assert candidate["track"]["title"] == "Song D"
    assert candidate["track"]["spotify_track_id"] == ID1
    rows = recommendation_rows(normal.url)
    assert len(rows) == 1
    assert_recorded(designated_only, rows, user_id=READER_ID, scene_id=normal.books.scene_ids["t1"])


class SaveThenFail:
    """실제 RecommendationRepository를 감싸, 저장을 실제로 한 뒤에 예외를 던지는 저장소.

    find_embedding_model_id와 find_scene_id는 그대로 넘긴다. save_candidates는 실제 저장을 부르고,
    돌려받은 선곡 ID를 saved에 남긴 뒤 예외를 던진다.
    """

    def __init__(self, inner: RecommendationRepository, saved: list[list[UUID]]) -> None:
        self._inner = inner
        self._saved = saved

    async def find_embedding_model_id(self, name: str) -> int | None:
        return await self._inner.find_embedding_model_id(name)

    async def find_scene_id(self, recommendation_id: UUID, user_id: UUID) -> UUID | None:
        return await self._inner.find_scene_id(recommendation_id, user_id)

    async def save_candidates(
        self,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]:
        ids = await self._inner.save_candidates(
            user_id=user_id,
            scene_id=scene_id,
            embedding_model_id=embedding_model_id,
            candidates=candidates,
        )
        self._saved.append(ids)
        raise RuntimeError(SAVE_FAILURE)


def test_saving_failure_rolls_back_the_rows_already_sent(
    normal: Normal, app: FastAPI, client: TestClient
) -> None:
    """TC-6.4.34. 저장소가 행을 보낸 뒤에 실패해도 요청의 트랜잭션이 되돌려져 행이 없다."""
    saved: list[list[UUID]] = []

    def failing_store(session: DbSession) -> SaveThenFail:
        return SaveThenFail(RecommendationRepository(session), saved)

    app.dependency_overrides[get_recommendation_repository] = failing_store
    document = client.get(OPENAPI_PATH).json()

    response = post(client, normal.tokens["reader"], position_body(30, 40))

    assert_internal_error(response, SAVE_FAILURE)
    # 전제: 실제 저장이 다섯 행을 보낸 뒤에 실패했다.
    assert [len(ids) for ids in saved] == [5]
    assert recommendation_rows(normal.url) == []
    assert conforms_to_documented_error(document, "POST", PATH, 500, response.json()) == []


# --- TC-6.4.35 읽은 위치와 로그 ------------------------------------------------------


def test_position_does_not_save_reading_progress_or_log_urls_and_titles(
    normal: Normal, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """TC-6.4.35. 위치 알림은 읽은 위치를 저장하지 않고, 읽은 위치의 저장은 선곡 기록을 남기지
    않는다.

    로그에는 고른 장면의 ID, 응답의 종류, 후보의 수, 모델의 이름이 있고, 서명된 주소와 그 쿼리,
    곡의 제목과 곡 ID는 없다.
    """
    caplog.set_level(logging.DEBUG)
    reader = normal.tokens["reader"]
    cookie = {"Cookie": f"{SESSION_COOKIE}={reader}"}

    played = post(client, reader, position_body(30, 40))
    kept = post(client, reader, position_body(41, 49, candidate_ids(played)[0]))
    progress = execute(normal.url, "SELECT * FROM reading_progress")
    client.cookies.clear()
    book = client.get(f"/api/books/{BOOK_A}", headers=cookie)
    before = recommendation_rows(normal.url)
    client.cookies.clear()
    saved = client.put(
        f"/api/books/{BOOK_A}/last-position",
        content=b'{"chapter_no": 1, "first_sentence_idx": 30}',
        headers={"Content-Type": "application/json", "Origin": TEST_FRONTEND_URL, **cookie},
    )
    after = recommendation_rows(normal.url)

    assert played.status_code == 200, played.text
    assert kept.json() == {"action": "keep"}
    assert progress == []
    assert book.status_code == 200, book.text
    assert book.json()["last_position"] is None
    assert saved.status_code == 204, saved.text
    assert len(before) == 5
    assert after == before

    messages = [record.getMessage() for record in caplog.records if record.name == SERVICE_LOGGER]
    assert len(messages) == 2, messages
    play_log, keep_log = messages
    s2_id = str(normal.books.scene_ids["s2"])
    assert s2_id in play_log
    assert "play" in play_log
    assert {2, 3} <= set(numbers_in(play_log)), play_log
    assert M4 in play_log
    assert s2_id in keep_log
    assert "keep" in keep_log

    urls = [
        candidate["track"]["audio_url"]
        for candidate in played.json()["candidates"]
        if candidate["track"]["audio_url"] is not None
    ]
    # 전제: 서명된 주소 셋이 응답에 있고, 주소마다 쿼리가 있다.
    assert len(urls) == 3
    forbidden = ["Song A", "Song C", "Quiet Streets", "Moonlight Sonata", ID1, ID2]
    for url in urls:
        query = urlsplit(url).query
        assert query
        forbidden += [url, query]
    for word in forbidden:
        assert word not in caplog.text, word


# --- TC-6.4.36 없는 대상과 범위 ------------------------------------------------------


def test_missing_targets_and_ranges_in_order(
    normal: Normal, client: TestClient, storage: FakeObjectStorage
) -> None:
    """TC-6.4.36. 형식(400), 책과 챕터(404), 범위(400)의 순서로 가린다. 어느 요청도 500이 아니다."""
    reader = normal.tokens["reader"]
    document = client.get(OPENAPI_PATH).json()
    responses: list[httpx.Response] = []

    def send(content: bytes, url: str | None = None) -> httpx.Response:
        response = post(client, reader, content, url=url)
        responses.append(response)
        assert recommendation_rows(normal.url) == []
        return response

    missing = position_url(MISSING_BOOK)
    assert_error(send(position_body(30, 20), missing), 404, "NOT_FOUND")
    format_error = send(position_body(10, 20, chapter_no="1"), missing)
    assert format_error.status_code == 400, format_error.text
    assert format_error.json()["code"] == "VALIDATION_ERROR"
    for chapter_no in (3, 0, -1, 2147483648, 9223372036854775808):
        assert_error(send(position_body(10, 20, chapter_no=chapter_no)), 404, "NOT_FOUND")

    range_errors: list[tuple[httpx.Response, str]] = [
        (send(position_body(90, 100)), "last_sentence_idx"),
        (send(position_body(30, 20)), "last_sentence_idx"),
        (send(position_body(0, 9223372036854775808)), "last_sentence_idx"),
        (send(position_body(90, 110, chapter_no=2)), "first_sentence_idx"),
    ]
    assert_error(send(position_body(10, 20), position_url("%00")), 404, "NOT_FOUND")

    format_body = format_error.json()
    [format_item] = format_body["detail"]
    for response, field_name in range_errors:
        assert response.status_code == 400, response.text
        body = response.json()
        [item] = body["detail"]
        assert item["field"] == field_name, body
        # 형식 검사의 400과 같은 모양이다.
        assert set(body) == set(format_body)
        assert (body["code"], body["message"]) == (format_body["code"], format_body["message"])
        assert set(item) == set(format_item)
        assert conforms_to_documented_error(document, "POST", PATH, 400, body) == []

    # 없는 책 둘, 없는 챕터 다섯, 범위 넷, U+0000 하나.
    assert len(responses) == 2 + 5 + 4 + 1
    assert not [response for response in responses if response.status_code == 500]
    assert storage.calls == []
