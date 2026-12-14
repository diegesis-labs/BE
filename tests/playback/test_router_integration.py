"""반응 기록의 경로를 실제 저장소, 데이터베이스와 이은 통합 테스트.

docs/backlog/epic-7/testcase.md의 TC-7.3.9(흐름), TC-7.3.10(없는 기록과 다른 사용자의 기록),
TC-7.3.11(실패와 트랜잭션), TC-7.3.12(문장의 수), TC-7.3.13(로그), TC-7.3.15(형식에 맞지 않는
저장값)를 확인한다. 계약은 docs/API.md 4.8절이고, 테이블과 상태의 규칙은 ADR-077, 코드의 배치와
문장의 수, 형식에 맞지 않는 저장값은 ADR-078, 트랜잭션은 ADR-072가 정한다.

- 앱은 create_app()으로 만들고, 두 저장소와 트랜잭션(DbSession)은 실제의 것을 쓴다. 500을 응답으로
  보려고 TestClient(app, raise_server_exceptions=False)로 띄운다. 위치 알림을 부르지 않으므로 음원
  저장소는 끼우지 않는다. 어느 케이스도 네트워크에 요청하지 않는다.
- "정상 상태"는 tests/support/playback.py의 store_normal_reactions로 넣는다. 선곡 기록 일곱의 ID는
  testcase.md의 이름(rd1 … ro1)으로 찾는다. 두 사용자 reader와 other의 로그인 상태는
  tests/support/recommendation.py의 store_normal_logins가 만들며, 사용자의 ID는 READER_ID와
  OTHER_ID다.
- 세 테이블의 행은 이 파일의 event_rows, like_rows, dislike_rows가 SQL로 읽는다.
- 문장의 수는 관문이 보내는 문장을 빼고 센다(testcase.md). 그래서 HTTP 요청이 아니라, 경로가 쓰는
  것과 같은 방법(get_reaction_service)으로 조립한 service를 테스트의 이벤트 루프에서 직접 부르며
  센다. recorded_statements는 테스트 자신의 이벤트 루프에 있는 엔진에만 쓸 수 있어서 TestClient로
  띄운 앱에는 쓰지 못한다.
- 상태를 바꾸는 요청이므로 Origin: TEST_FRONTEND_URL을 붙인다.
"""

import logging
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.database import DbSession
from app.core.ports import ReactionStore, ReactionTarget, ReactionType
from app.core.streaming import streaming_fields
from app.main import create_app
from app.playback.repository import PlaybackRepository, get_playback_repository
from app.playback.router import get_reaction_service
from app.playback.service import Reaction
from app.recommendation.repository import RecommendationRepository
from tests.books.test_router import assert_error
from tests.books.test_router_integration import SESSION_COOKIE, execute
from tests.playback.test_repository import (
    FILLER_ROW_COUNT,
    filler_track_ids,
    insert_states,
)
from tests.playback.test_repository import dislike_rows as dislike_rows_of
from tests.playback.test_repository import like_rows as like_rows_of
from tests.playback.test_service import SERVICE_LOGGER
from tests.support.playback import (
    REACTION_TYPES,
    StoredReactions,
    save_normal_reactions,
    store_normal_reactions,
)
from tests.support.recommendation import READER_ID, store_normal_logins
from tests.support.settings import TEST_FRONTEND_URL
from tests.support.statements import locks_rows, recorded_statements
from tests.support.streaming import ID1

pytestmark = pytest.mark.integration

# 어느 선곡 기록의 ID도 아닌 UUID.
MISSING_ID = UUID("6e1d0c4b-8a7f-4e2d-9c3b-5a4f3e2d1c0b")

# 감싼 저장소가 던지는 예외의 문구. 테스트만 아는 낱말을 넣어 둔다.
STORE_FAILURE = "store-failure-detail-7b2e"

# playback_events를 고치거나 지우는 SQL 문장.
CHANGES_PLAYBACK_EVENTS = re.compile(
    r"\bUPDATE\s+playback_events\b|\bDELETE\s+FROM\s+playback_events\b", re.IGNORECASE
)

# (사용자 ID, 곡 ID 또는 구간 ID, 서비스, 서비스의 곡 ID). 상태 테이블의 한 행이다.
StateRow = tuple[UUID, object, str | None, str | None]


# --- 준비 -----------------------------------------------------------------------


@dataclass(frozen=True)
class Normal:
    """데이터베이스에 넣은 "정상 상태"와 두 사용자의 쿠키 값."""

    url: str
    stored: StoredReactions
    tokens: Mapping[str, str]  # "reader", "other" → 쿠키 값

    def id_of(self, name: str) -> UUID:
        """testcase.md의 이름(rd1 … ro1)의 선곡 ID."""
        return self.stored.recommendation_ids[name]

    def segment(self, name: str) -> UUID:
        """구간(a1, a2, b1)의 ID."""
        return self.stored.tracks.segment_ids[name]


@pytest.fixture
def normal(clean_db: str) -> Normal:
    """testcase.md의 "정상 상태"와 reader, other의 로그인 상태."""
    stored = store_normal_reactions(clean_db)
    tokens = store_normal_logins(clean_db)
    return Normal(url=clean_db, stored=stored, tokens=tokens)


@pytest.fixture
def app(normal: Normal) -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def body(reaction_type: str, position_ms: int) -> bytes:
    return f'{{"type": "{reaction_type}", "position_ms": {position_ms}}}'.encode()


def post(
    client: TestClient, token: str, recommendation_id: UUID | str, content: bytes
) -> httpx.Response:
    client.cookies.clear()
    return client.post(
        f"/api/recommendations/{recommendation_id}/events",
        content=content,
        headers={
            "Content-Type": "application/json",
            "Cookie": f"{SESSION_COOKIE}={token}",
            "Origin": TEST_FRONTEND_URL,
        },
    )


def event_rows(url: str) -> list[dict[str, Any]]:
    """playback_events의 모든 행. 모든 열을 읽는다."""
    return execute(
        url,
        "SELECT id, recommendation_id, type, position_ms, created_at FROM playback_events "
        "ORDER BY created_at, position_ms",
    )


def _state_rows(url: str, statement: str) -> set[StateRow]:
    rows = [
        (row["user_id"], row["target"], row["streaming_service"], row["streaming_track_id"])
        for row in execute(url, statement)
    ]
    # 집합으로 견주면 겹친 행을 놓친다.
    assert len(rows) == len(set(rows)), rows
    return set(rows)


def like_rows(url: str) -> set[StateRow]:
    """likes의 행. (사용자, 곡, 서비스, 서비스의 곡 ID)다."""
    return _state_rows(
        url,
        "SELECT user_id, track_id AS target, streaming_service, streaming_track_id FROM likes",
    )


def dislike_rows(url: str) -> set[StateRow]:
    """dislikes의 행. (사용자, 구간, 서비스, 서비스의 곡 ID)다."""
    return _state_rows(
        url,
        "SELECT user_id, segment_id AS target, streaming_service, streaming_track_id FROM dislikes",
    )


def assert_tables_empty(url: str) -> None:
    assert event_rows(url) == []
    assert like_rows(url) == set()
    assert dislike_rows(url) == set()


def assert_no_content(response: httpx.Response) -> None:
    assert response.status_code == 204, response.text
    assert response.content == b""


def assert_internal_error(response: httpx.Response, hidden: str) -> None:
    """500 INTERNAL_ERROR이며 본문이 정확히 code와 message다. 예외의 문구는 본문에 없다."""
    assert response.status_code == 500, response.text
    found = response.json()
    assert set(found) == {"code", "message"}, found
    assert found["code"] == "INTERNAL_ERROR"
    assert hidden not in response.text


# --- TC-7.3.9 흐름 ---------------------------------------------------------------


def test_reactions_in_order_build_the_log_and_the_states(
    normal: Normal, client: TestClient
) -> None:
    """TC-7.3.9. reader의 열세 요청과 그때마다의 세 테이블.

    반응은 보낸 요청마다 한 행씩 쌓이고 앞서 쌓인 행(id, created_at 포함)은 바뀌지 않는다. 좋아요는
    곡이나 쌍에, 싫어요는 구간이나 쌍에 달리며, 다른 장면의 같은 지정 곡은 같은 행이고, 싫어요가
    좋아요를 지우지 않는다.
    """
    reader = normal.tokens["reader"]
    spotify_id1 = (READER_ID, None, "spotify", ID1)
    track_a = (READER_ID, "track_a", None, None)
    track_b = (READER_ID, "track_b", None, None)
    a1 = (READER_ID, normal.segment("a1"), None, None)
    history: list[dict[str, Any]] = []  # 요청마다 새로 생긴 반응의 행. 보낸 순서다.
    sent: list[tuple[UUID, str, int]] = []  # 보낸 (선곡 ID, 종류, 위치)

    def send(name: str, reaction_type: str) -> None:
        position_ms = 1000 * (len(sent) + 1) + 7  # 요청마다 다른 값
        response = post(client, reader, normal.id_of(name), body(reaction_type, position_ms))
        assert_no_content(response)
        sent.append((normal.id_of(name), reaction_type, position_ms))
        rows = event_rows(normal.url)
        by_id = {row["id"]: row for row in rows}
        # 앞서 쌓인 행은 모든 열이 그대로다.
        for old in history:
            assert by_id.get(old["id"]) == old, old
        new = [row for row in rows if row["id"] not in {old["id"] for old in history}]
        assert len(new) == 1, new
        [row] = new
        assert (row["recommendation_id"], row["type"], row["position_ms"]) == sent[-1]
        assert row["created_at"] is not None
        history.append(row)

    # (1) rb1에 started. 상태는 바뀌지 않는다.
    send("rb1", "started")
    assert like_rows(normal.url) == set()
    assert dislike_rows(normal.url) == set()

    # (2) rb1에 liked 두 번. 곡 track_b의 한 행이다.
    send("rb1", "liked")
    send("rb1", "liked")
    assert like_rows(normal.url) == {track_b}

    # (3) ra1과 ra2에 liked. 같은 곡 track_a의 두 구간은 한 행이다.
    send("ra1", "liked")
    send("ra2", "liked")
    assert like_rows(normal.url) == {track_b, track_a}

    # (4) rb1에 unliked 두 번. track_b만 없어진다.
    send("rb1", "unliked")
    send("rb1", "unliked")
    assert like_rows(normal.url) == {track_a}
    assert dislike_rows(normal.url) == set()

    # (5) ra1에 disliked. 구간 a1의 행이고, 좋아요한 track_a는 남는다.
    send("ra1", "disliked")
    assert dislike_rows(normal.url) == {a1}
    assert like_rows(normal.url) == {track_a}

    # (6) rd1과 rd1x에 liked. 다른 장면의 같은 지정 곡은 쌍 (spotify, ID1)의 한 행이다.
    send("rd1", "liked")
    send("rd1x", "liked")
    assert like_rows(normal.url) == {track_a, spotify_id1}

    # (7) rd1x에 disliked, 그다음 rd1에 undisliked. 다른 장면의 기록으로도 같은 행을 지운다.
    send("rd1x", "disliked")
    assert dislike_rows(normal.url) == {a1, spotify_id1}
    send("rd1", "undisliked")
    assert dislike_rows(normal.url) == {a1}
    assert like_rows(normal.url) == {track_a, spotify_id1}

    # (8) rd2에 completed. 상태는 바뀌지 않는다.
    send("rd2", "completed")
    assert like_rows(normal.url) == {track_a, spotify_id1}
    assert dislike_rows(normal.url) == {a1}

    rows = event_rows(normal.url)
    assert len(rows) == len(sent) == 13
    assert len({position for _, _, position in sent}) == 13
    assert {row["id"]: row for row in rows} == {row["id"]: row for row in history}
    assert [(row["recommendation_id"], row["type"], row["position_ms"]) for row in history] == sent
    assert len({row["id"] for row in rows}) == 13


# --- TC-7.3.10 없는 기록과 다른 사용자의 기록 ----------------------------------------------


def test_missing_and_other_users_records_are_the_same_not_found(
    normal: Normal, client: TestClient
) -> None:
    """TC-7.3.10. 세 404의 본문이 바이트까지 같고, 형식이 틀린 본문은 기록을 찾기 전에 400이다.

    세 테이블에 행이 하나도 생기지 않는다.
    """
    reader, other = normal.tokens["reader"], normal.tokens["other"]

    not_found = [
        post(client, reader, normal.id_of("ro1"), body("liked", 1000)),
        post(client, reader, MISSING_ID, body("liked", 1000)),
        post(client, other, normal.id_of("rb1"), body("liked", 1000)),
    ]
    broken = post(client, reader, MISSING_ID, b"{not json")

    for response in not_found:
        assert_error(response, 404, "NOT_FOUND")
    assert not_found[0].content == not_found[1].content == not_found[2].content
    assert broken.status_code == 400, broken.text
    assert broken.json()["code"] == "VALIDATION_ERROR"
    assert_tables_empty(normal.url)


# --- TC-7.3.11 실패와 트랜잭션 -----------------------------------------------------------


class FailAfterCall:
    """실제 PlaybackRepository를 감싸, 정한 기능 하나만 실제로 부른 뒤 예외를 던지는 ReactionStore.

    나머지 기능은 실제 저장소에 그대로 넘긴다. 불린 기능의 이름을 called에 차례로 남긴다. 실패하는
    기능도 실제로 문장을 보낸 뒤에 던지므로, 요청의 트랜잭션이 그 행까지 되돌리는지를 볼 수 있다.
    """

    def __init__(self, inner: PlaybackRepository, failing: str, called: list[str]) -> None:
        self._inner = inner
        self._failing = failing
        self._called = called

    def _after(self, name: str) -> None:
        self._called.append(name)
        if name == self._failing:
            raise RuntimeError(STORE_FAILURE)

    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None:
        await self._inner.add_event(recommendation_id, reaction_type, position_ms)
        self._after("add_event")

    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None:
        await self._inner.add_like(user_id, target)
        self._after("add_like")

    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None:
        await self._inner.remove_like(user_id, target)
        self._after("remove_like")

    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        await self._inner.add_dislike(user_id, target)
        self._after("add_dislike")

    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        await self._inner.remove_dislike(user_id, target)
        self._after("remove_dislike")


def failing_store(failing: str, called: list[str]) -> Callable[[AsyncSession], ReactionStore]:
    """get_playback_repository를 덮어쓰는 의존성. 요청의 세션으로 감싼 저장소를 만든다."""

    def make(session: DbSession) -> ReactionStore:
        return FailAfterCall(PlaybackRepository(session), failing, called)

    return make


@pytest.mark.parametrize(
    ("failing", "name", "reaction_type", "expected_called"),
    [
        pytest.param("add_like", "rb1", "liked", ["add_event", "add_like"], id="add-like"),
        pytest.param(
            "add_dislike", "ra1", "disliked", ["add_event", "add_dislike"], id="add-dislike"
        ),
        pytest.param("add_event", "rb1", "started", ["add_event"], id="add-event"),
    ],
)
def test_failure_while_recording_is_internal_error_and_leaves_no_rows(
    normal: Normal,
    app: FastAPI,
    client: TestClient,
    failing: str,
    name: str,
    reaction_type: str,
    expected_called: list[str],
) -> None:
    """TC-7.3.11. 저장소가 행을 보낸 뒤에 실패하면 500이고, 반응의 행도 상태의 행도 남지 않는다.

    응답 본문에 예외의 문구가 없다.
    """
    called: list[str] = []
    app.dependency_overrides[get_playback_repository] = failing_store(failing, called)

    response = post(client, normal.tokens["reader"], normal.id_of(name), body(reaction_type, 500))

    assert_internal_error(response, STORE_FAILURE)
    # 전제: 실제 저장소가 문장을 보낸 뒤에 정한 기능에서 실패했다.
    assert called == expected_called
    assert_tables_empty(normal.url)


# --- TC-7.3.12 문장의 수 ----------------------------------------------------------------


async def count_statements(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    stored: StoredReactions,
) -> dict[tuple[str, ReactionType], list[str]]:
    """경로가 쓰는 것과 같은 방법으로 조립한 service의 record 한 번이 보낸 문장.

    rb1(우리 곡)과 rd1(지정 곡)에 여섯 종류를 차례로 보낸다. 한 세션에서 보내고 마지막에 되돌린다.
    """
    found: dict[tuple[str, ReactionType], list[str]] = {}
    async with session_factory() as session:
        service = get_reaction_service(
            RecommendationRepository(session), PlaybackRepository(session)
        )
        for name in ("rb1", "rd1"):
            for reaction_type in REACTION_TYPES:
                async with recorded_statements(engine) as statements:
                    await service.record(
                        stored.recommendation_ids[name],
                        READER_ID,
                        Reaction(type=reaction_type, position_ms=1000),
                    )
                found[(name, reaction_type)] = statements
        await session.rollback()
    return found


async def test_statement_count_does_not_grow_with_the_state_tables(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.3.12. started와 completed는 두 문장, 나머지는 세 문장 이하이며, 상태 테이블에 쌍의 행이
    500개씩 있어도 수가 같다.

    어느 문장도 playback_events를 고치거나 지우지 않고 행을 잠그지 않는다.
    """
    stored = await save_normal_reactions(db_session_factory)

    empty = await count_statements(db_engine, db_session_factory, stored)
    filler: list[StateRow] = [
        (READER_ID, None, "spotify", value) for value in filler_track_ids(FILLER_ROW_COUNT)
    ]
    await insert_states(db_engine, likes=filler, dislikes=filler)
    # 전제: 채움 행만 있다(앞의 셈은 되돌렸다).
    assert len(await like_rows_of(db_engine)) == FILLER_ROW_COUNT
    assert len(await dislike_rows_of(db_engine)) == FILLER_ROW_COUNT
    filled = await count_statements(db_engine, db_session_factory, stored)

    assert (
        set(empty)
        == set(filled)
        == {(name, reaction_type) for name in ("rb1", "rd1") for reaction_type in REACTION_TYPES}
    )
    for key, statements in empty.items():
        _, reaction_type = key
        if reaction_type in ("started", "completed"):
            assert len(statements) == 2, (key, statements)
        else:
            assert len(statements) <= 3, (key, statements)
        assert len(filled[key]) == len(statements), (key, filled[key])
    for statements in (*empty.values(), *filled.values()):
        for statement in statements:
            assert not CHANGES_PLAYBACK_EVENTS.search(statement), statement
            assert not locks_rows(statement), statement


def test_changes_playback_events_pattern() -> None:
    # 아래 검사가 꼴을 놓치면 playback_events를 고치는 문장을 보내도 초록이 된다.
    assert CHANGES_PLAYBACK_EVENTS.search("UPDATE playback_events SET type = $1")
    assert CHANGES_PLAYBACK_EVENTS.search("delete from playback_events where id = $1")
    assert not CHANGES_PLAYBACK_EVENTS.search("INSERT INTO playback_events (type) VALUES ($1)")
    assert not CHANGES_PLAYBACK_EVENTS.search("DELETE FROM likes WHERE user_id = $1")


# --- TC-7.3.13 로그 ---------------------------------------------------------------------


def test_log_has_the_user_the_record_and_the_type_but_no_track_or_cookie(
    normal: Normal, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """TC-7.3.13. 요청마다 사용자 ID, 선곡 ID, 반응의 종류가 든 줄이 있다.

    로그에 지정 곡의 곡 ID, 곡의 제목, 쿠키의 값이 없다.
    """
    caplog.set_level(logging.DEBUG)
    reader = normal.tokens["reader"]

    liked = post(client, reader, normal.id_of("rd1"), body("liked", 3000))
    disliked = post(client, reader, normal.id_of("ra1"), body("disliked", 4000))

    assert_no_content(liked)
    assert_no_content(disliked)
    messages = [record.getMessage() for record in caplog.records if record.name == SERVICE_LOGGER]
    assert len(messages) == 2, messages
    for message, name, reaction_type in zip(
        messages, ("rd1", "ra1"), ("liked", "disliked"), strict=True
    ):
        assert str(READER_ID) in message, message
        assert str(normal.id_of(name)) in message, message
        assert re.search(rf"\b{reaction_type}\b", message), message
    for word in (ID1, "Song A", "Quiet Streets", reader, normal.tokens["other"]):
        assert word not in caplog.text, word


# --- TC-7.3.15 형식에 맞지 않는 저장값 ---------------------------------------------------


def test_record_with_an_invalid_stored_value_is_logged_without_states(
    normal: Normal, client: TestClient
) -> None:
    """TC-7.3.15. rd2의 서비스 열이 abc이면 네 반응이 모두 204이고 반응의 행만 남는다.

    형식에 맞지 않는 값은 상태 테이블에 들어가지 않는다.
    """
    fields = streaming_fields()
    # 전제: 등록표에 서비스가 있다. 비어 있으면 아무 열도 바꾸지 않는다.
    assert fields
    for field_name in fields:
        execute(
            normal.url,
            f"UPDATE recommendations SET {field_name} = 'abc' WHERE id = :id",
            id=normal.id_of("rd2"),
        )
    [stored] = execute(
        normal.url,
        f"SELECT {', '.join(fields)} FROM recommendations WHERE id = :id",
        id=normal.id_of("rd2"),
    )
    assert set(stored.values()) == {"abc"}
    sent = [("liked", 1001), ("disliked", 1002), ("unliked", 1003), ("undisliked", 1004)]

    for reaction_type, position_ms in sent:
        assert_no_content(
            post(
                client,
                normal.tokens["reader"],
                normal.id_of("rd2"),
                body(reaction_type, position_ms),
            )
        )

    rows = sorted(event_rows(normal.url), key=lambda row: row["position_ms"])
    assert [(row["recommendation_id"], row["type"], row["position_ms"]) for row in rows] == [
        (normal.id_of("rd2"), reaction_type, position_ms) for reaction_type, position_ms in sent
    ]
    assert like_rows(normal.url) == set()
    assert dislike_rows(normal.url) == set()
