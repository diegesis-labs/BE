"""반응과 좋아요, 싫어요의 저장소(app/playback/repository.py)의 통합 테스트 (TC-7.2.2 ~ TC-7.2.7,
TC-7.2.9).

포트의 약속은 app/core/ports.py의 ReactionStore와 ReactionStateReader에, 결정은 docs/ADR.md의
ADR-022, ADR-072, ADR-075, ADR-077, ADR-078에 있다.

- "정상 상태"(docs/backlog/epic-7/testcase.md 머리)는 tests/support/playback.py의
  save_normal_reactions로 만들어 커밋해 둔다. 반응의 대상은 testcase.md의 "대상(rX)"과 같은 값을
  ReactionTarget으로 직접 만든다. 곡 ID와 구간 ID는 그 도우미가 돌려준 것을, 쌍의 곡 ID는 ID1, ID2를
  쓴다. 대상(rd1)과 대상(rd1x)은 같은 값이다.
- 테이블은 저장소를 거치지 않고 SQL로 읽어 (사용자, 곡 또는 구간, 서비스, 서비스의 곡 ID)의 집합으로
  견준다. 저장소로 다시 읽어 견주면 쓰기와 읽기가 함께 틀려도 초록이다. 미리 둘 상태도 SQL로 넣는다.
- 보낸 문장과 커밋을 tests/support/statements.py로 기록한다. 상태를 바꾸는 기능은 호출마다 한 문장
  (INSERT … ON CONFLICT DO NOTHING 또는 DELETE)이고, 행이 있는지 먼저 읽지 않으며, 커밋하지 않는다.
  상태를 읽는 기능은 받은 값의 수와 행의 수에 상관없이 한 문장이다. 이 파일이 기록한 문장은 모두
  행을 잠그지 않고 recommendations 테이블에 닿지 않는다(ADR-078).
- 경합(TC-7.2.5)은 둘째 트랜잭션이 첫째의 행에서 실제로 기다리는 것을 pg_stat_activity로 확인한 뒤에
  첫째를 커밋한다. 둘째가 기다리지 않고 끝나면 경합을 보지 않은 것이므로 실패한다.
"""

import asyncio
import inspect
import re
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import (
    ReactionStateReader,
    ReactionStates,
    ReactionStore,
    ReactionTarget,
    ReactionType,
    StreamingTrackRef,
)
from app.playback.repository import PlaybackRepository
from tests.support.imports import imported_modules
from tests.support.playback import StoredReactions, save_normal_reactions
from tests.support.recommendation import OTHER_ID, READER_ID
from tests.support.statements import locks_rows, recorded_commits, recorded_statements
from tests.support.streaming import ID1, ID2

pytestmark = pytest.mark.integration

REPOSITORY_PATH = Path(__file__).resolve().parents[2] / "app" / "playback" / "repository.py"

# recommendations 테이블의 이름. playback_events.recommendation_id의 열 이름과 구별되게 단어의
# 경계로 찾는다.
RECOMMENDATIONS = re.compile(r"\brecommendations\b", re.IGNORECASE)
# 두 상태 테이블과 반응 기록 테이블의 이름. "likes"는 "dislikes"의 일부이므로 단어의 경계로 찾는다.
LIKES = re.compile(r"\blikes\b", re.IGNORECASE)
DISLIKES = re.compile(r"\bdislikes\b", re.IGNORECASE)
PLAYBACK_EVENTS = re.compile(r"\bplayback_events\b", re.IGNORECASE)
# 충돌 대상을 적지 않은 ON CONFLICT DO NOTHING. 한 유니크에 충돌 대상을 걸면 다른 유니크의 위반이
# 그대로 오류가 된다(ADR-077).
ON_CONFLICT_DO_NOTHING = re.compile(r"\bON\s+CONFLICT\s+DO\s+NOTHING\b", re.IGNORECASE)
ON_CONFLICT = re.compile(r"\bON\s+CONFLICT\b", re.IGNORECASE)

# Spotify 트랙 ID의 형식(영문 대소문자와 숫자 22자). 채움 값이 이 형식에 맞지 않는지 볼 때 쓴다.
SPOTIFY_TRACK_ID_FORMAT = re.compile(r"[0-9A-Za-z]{22}")

# 경합을 기다리는 상한과, 잠금을 기다리는 연결을 다시 세는 간격.
CONTENTION_TIMEOUT_SECONDS = 10.0
LOCK_POLL_SECONDS = 0.05

# 상태 읽기의 큰 입력의 수와 채움 행의 수(TC-7.2.7).
LARGE_INPUT_SIZE = 300
FILLER_ROW_COUNT = 500

# 큰 입력의 구간 ID를 만드는 이름공간. 값 자체에는 뜻이 없다.
_LARGE_SEGMENT_NAMESPACE = uuid.UUID("3f7a9c21-5b84-4e60-9d1f-6a2b8c4e0d17")

# (사용자 ID, 곡 ID 또는 구간 ID, 서비스, 서비스의 곡 ID). 상태 테이블의 한 행이다.
StateRow = tuple[UUID, object, str | None, str | None]


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def targets_of(stored: StoredReactions) -> dict[str, ReactionTarget]:
    """testcase.md의 "대상(rX)". 임베딩 후보는 곡과 구간이, 지정 곡 후보는 쌍 하나가 있다."""
    segments = stored.tracks.segment_ids
    return {
        "rd1": ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID1),)),
        "rd2": ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID2),)),
        "rb1": ReactionTarget(track_id="track_b", segment_id=segments["b1"], refs=()),
        "ra2": ReactionTarget(track_id="track_a", segment_id=segments["a2"], refs=()),
        "ra1": ReactionTarget(track_id="track_a", segment_id=segments["a1"], refs=()),
        "rd1x": ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID1),)),
        "ro1": ReactionTarget(track_id="track_a", segment_id=segments["a1"], refs=()),
    }


# --- 테이블을 SQL로 읽고 쓰기 ----------------------------------------------------------------


async def like_rows(engine: AsyncEngine) -> set[StateRow]:
    """likes의 행. 같은 행이 둘이면 실패한다(집합으로 견주면 겹친 행을 놓친다)."""
    async with engine.connect() as connection:
        rows = [
            (row.user_id, row.track_id, row.streaming_service, row.streaming_track_id)
            for row in await connection.execute(
                text("SELECT user_id, track_id, streaming_service, streaming_track_id FROM likes")
            )
        ]
    assert len(rows) == len(set(rows)), rows
    return set(rows)


async def dislike_rows(engine: AsyncEngine) -> set[StateRow]:
    """dislikes의 행. 같은 행이 둘이면 실패한다."""
    async with engine.connect() as connection:
        rows = [
            (row.user_id, row.segment_id, row.streaming_service, row.streaming_track_id)
            for row in await connection.execute(
                text(
                    "SELECT user_id, segment_id, streaming_service, streaming_track_id "
                    "FROM dislikes"
                )
            )
        ]
    assert len(rows) == len(set(rows)), rows
    return set(rows)


async def insert_states(
    engine: AsyncEngine, *, likes: Sequence[StateRow], dislikes: Sequence[StateRow]
) -> None:
    """상태 테이블에 행을 SQL로 넣고 커밋한다. 저장소를 거치지 않는다."""
    async with engine.begin() as connection:
        if likes:
            await connection.execute(
                text(
                    "INSERT INTO likes (user_id, track_id, streaming_service, streaming_track_id) "
                    "VALUES (:user_id, :target, :service, :track_id)"
                ),
                [{"user_id": u, "target": t, "service": s, "track_id": i} for u, t, s, i in likes],
            )
        if dislikes:
            await connection.execute(
                text(
                    "INSERT INTO dislikes "
                    "(user_id, segment_id, streaming_service, streaming_track_id) "
                    "VALUES (:user_id, :target, :service, :track_id)"
                ),
                [
                    {"user_id": u, "target": t, "service": s, "track_id": i}
                    for u, t, s, i in dislikes
                ],
            )


# --- 문장을 보기 --------------------------------------------------------------------------


def assert_common(statement: str) -> None:
    """이 파일이 기록한 모든 문장의 약속. 행을 잠그지 않고 recommendations에 닿지 않는다."""
    assert not locks_rows(statement), statement
    assert not RECOMMENDATIONS.search(statement), statement


def assert_state_insert(statements: Sequence[str], table: re.Pattern[str]) -> None:
    """상태를 넣는 호출 하나의 문장. 충돌 대상이 없는 INSERT … ON CONFLICT DO NOTHING 하나다."""
    assert len(statements) == 1, statements
    [statement] = statements
    assert statement.lstrip().upper().startswith("INSERT"), statement
    assert ON_CONFLICT_DO_NOTHING.search(statement), statement
    assert table.search(statement), statement
    assert not PLAYBACK_EVENTS.search(statement), statement
    assert_common(statement)


def assert_state_delete(statements: Sequence[str], table: re.Pattern[str]) -> None:
    """상태를 지우는 호출 하나의 문장. DELETE 하나다."""
    assert len(statements) == 1, statements
    [statement] = statements
    assert statement.lstrip().upper().startswith("DELETE"), statement
    assert table.search(statement), statement
    assert not PLAYBACK_EVENTS.search(statement), statement
    assert_common(statement)


def assert_state_read(statements: Sequence[str]) -> None:
    """상태를 읽는 호출 하나의 문장. 두 상태 테이블을 함께 읽는 SELECT 하나다."""
    assert len(statements) == 1, statements
    [statement] = statements
    assert statement.lstrip().lstrip("(").lstrip().upper().startswith("SELECT"), statement
    assert LIKES.search(statement), statement
    assert DISLIKES.search(statement), statement
    assert not PLAYBACK_EVENTS.search(statement), statement
    assert not re.search(r"\b(scenes|books|tracks|track_segments)\b", statement), statement
    assert_common(statement)


async def call_and_commit(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    action: Callable[[PlaybackRepository], Awaitable[object]],
) -> list[str]:
    """새 세션의 저장소로 기능 하나를 부르고, 그 호출이 보낸 문장을 돌려준다.

    호출하는 동안 커밋이 없어야 한다. 호출이 끝난 뒤 테스트가 커밋해서, 다른 연결의 SQL로 읽을 수
    있게 한다.
    """
    async with session_factory() as session:
        repository = PlaybackRepository(session)
        async with recorded_commits(engine) as commits:
            async with recorded_statements(engine) as statements:
                await action(repository)
        assert commits == [], "저장소가 스스로 커밋했다"
        await session.commit()
    return statements


# --- TC-7.2.2: 반응 더하기 ---------------------------------------------------------------


async def test_add_event_inserts_one_row_per_call_and_leaves_the_transaction_to_the_caller(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.2: 반응 넷을 더한다. 같은 반응 둘은 두 행이다.

    호출마다 playback_events에 넣는 INSERT 한 문장이며, ON CONFLICT가 없고 recommendations를
    읽지 않는다. 호출하는 동안 커밋이 없고, 커밋하지 않고 되돌리면 행이 하나도 남지 않는다. 같은
    반응을 한 행으로 합치거나(ON CONFLICT, 찾아서 고치기), 선곡 기록을 먼저 읽거나(문장 둘, 또는
    INSERT … SELECT … FROM recommendations), 스스로 커밋하면 드러난다.
    """
    stored = await save_normal_reactions(db_session_factory)
    ids = stored.recommendation_ids
    events: list[tuple[UUID, ReactionType, int]] = [
        (ids["rb1"], "started", 10000),
        (ids["rb1"], "started", 10000),
        (ids["rd1"], "liked", 0),
        (ids["ra1"], "completed", 2147483647),
    ]

    async with db_session_factory() as session:
        repository = PlaybackRepository(session)
        statement_lists: list[list[str]] = []
        async with recorded_commits(db_engine) as commits:
            for recommendation_id, reaction_type, position_ms in events:
                async with recorded_statements(db_engine) as statements:
                    await repository.add_event(recommendation_id, reaction_type, position_ms)
                statement_lists.append(statements)
        # 커밋하지 않은 행은 같은 트랜잭션에서 읽는다.
        rows = (
            await session.execute(
                text(
                    "SELECT id, recommendation_id, type, position_ms, created_at "
                    "FROM playback_events"
                )
            )
        ).all()
        await session.rollback()

    assert commits == [], "저장소가 스스로 커밋했다"
    assert sorted(
        ((row.recommendation_id, row.type, row.position_ms) for row in rows), key=str
    ) == sorted(events, key=str)
    assert len({row.id for row in rows}) == 4
    assert all(row.created_at is not None for row in rows)
    for statements in statement_lists:
        assert len(statements) == 1, statements
        [statement] = statements
        assert statement.lstrip().upper().startswith("INSERT"), statement
        assert PLAYBACK_EVENTS.search(statement), statement
        assert not ON_CONFLICT.search(statement), statement
        assert not LIKES.search(statement) and not DISLIKES.search(statement), statement
        assert_common(statement)
    async with db_engine.connect() as connection:
        remaining = await connection.scalar(text("SELECT count(*) FROM playback_events"))
    assert remaining == 0


# --- TC-7.2.3: 좋아요 --------------------------------------------------------------------


async def test_likes_are_put_on_the_track_or_the_pair_idempotently_and_only_for_the_user(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.3: 좋아요를 여섯 단계로 다루고 단계마다 likes를 통째로 견준다.

    좋아요는 곡(track_id)이나 쌍에 달고 구간을 보지 않는다. 두 번 넣어도 한 행이며, (3)의
    대상(rd1)과 대상(rd1x)은 같은 쌍이므로 한 행이다. 충돌 대상을 한 유니크로 좁히면 (1)이나 (3)의
    둘째 넣기가 유니크 위반으로 실패한다. (5)는 reader의 track_a만 지우고 other의 행은 남긴다.
    (6)은 없는 행을 지우므로 아무것도 바꾸지 않는다. 호출마다 한 문장이며, 행을 읽는 SELECT가 없다.
    dislikes는 내내 비어 있다.
    """
    stored = await save_normal_reactions(db_session_factory)
    target = targets_of(stored)

    async def run(action: Callable[[PlaybackRepository], Awaitable[object]]) -> list[str]:
        return await call_and_commit(db_engine, db_session_factory, action)

    inserts: list[list[str]] = []
    deletes: list[list[str]] = []

    # (1)
    inserts.append(await run(lambda r: r.add_like(READER_ID, target["rb1"])))
    inserts.append(await run(lambda r: r.add_like(READER_ID, target["rb1"])))
    after_1 = await like_rows(db_engine)
    # (2)
    inserts.append(await run(lambda r: r.add_like(READER_ID, target["ra1"])))
    inserts.append(await run(lambda r: r.add_like(READER_ID, target["ra2"])))
    after_2 = await like_rows(db_engine)
    # (3)
    inserts.append(await run(lambda r: r.add_like(READER_ID, target["rd1"])))
    inserts.append(await run(lambda r: r.add_like(READER_ID, target["rd1x"])))
    after_3 = await like_rows(db_engine)
    # (4)
    inserts.append(await run(lambda r: r.add_like(OTHER_ID, target["ro1"])))
    after_4 = await like_rows(db_engine)
    # (5)
    deletes.append(await run(lambda r: r.remove_like(READER_ID, target["ra2"])))
    deletes.append(await run(lambda r: r.remove_like(READER_ID, target["ra2"])))
    after_5 = await like_rows(db_engine)
    # (6)
    deletes.append(await run(lambda r: r.remove_like(READER_ID, target["rd2"])))
    after_6 = await like_rows(db_engine)

    reader_b = (READER_ID, "track_b", None, None)
    reader_a = (READER_ID, "track_a", None, None)
    reader_id1 = (READER_ID, None, "spotify", ID1)
    other_a = (OTHER_ID, "track_a", None, None)
    assert after_1 == {reader_b}
    assert after_2 == {reader_b, reader_a}
    assert after_3 == {reader_b, reader_a, reader_id1}
    assert after_4 == {reader_b, reader_a, reader_id1, other_a}
    assert after_5 == {reader_b, reader_id1, other_a}
    assert after_6 == after_5
    assert await dislike_rows(db_engine) == set()
    for statements in inserts:
        assert_state_insert(statements, LIKES)
        assert not DISLIKES.search(statements[0]), statements
    for statements in deletes:
        assert_state_delete(statements, LIKES)
        assert not DISLIKES.search(statements[0]), statements


# --- TC-7.2.4: 싫어요 --------------------------------------------------------------------


async def test_dislikes_are_put_on_the_segment_or_the_pair_idempotently_and_only_for_the_user(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.4: 싫어요를 여섯 단계로 다루고 단계마다 dislikes와 likes를 통째로 견준다.

    싫어요는 구간(segment_id)이나 쌍에 달고 곡을 보지 않는다. 같은 곡 track_a의 두 구간 a1과 a2는
    따로 행이다. (5)는 reader의 a1만 지우고 reader의 a2와 other의 a1을 남긴다. 곡으로 지우면 a2가,
    사용자를 빼면 other의 행이 함께 지워져 드러난다. (6)은 reader의 (spotify, ID1)이 남은 채로
    대상(rd2)을 넣고 지운다. 지운 뒤에는 (5) 뒤와 같다. 곡 ID를 보지 않고 같은 서비스의 쌍을 모두
    지우면 ID1의 행이 함께 지워져 드러난다(1차 리뷰 TST-2). likes는 내내 비어 있다. 호출마다 한
    문장이다.
    """
    stored = await save_normal_reactions(db_session_factory)
    target = targets_of(stored)
    segments = stored.tracks.segment_ids

    async def run(action: Callable[[PlaybackRepository], Awaitable[object]]) -> list[str]:
        return await call_and_commit(db_engine, db_session_factory, action)

    inserts: list[list[str]] = []
    deletes: list[list[str]] = []
    likes_after_steps: list[set[StateRow]] = []

    # (1)
    inserts.append(await run(lambda r: r.add_dislike(READER_ID, target["ra1"])))
    inserts.append(await run(lambda r: r.add_dislike(READER_ID, target["ra1"])))
    after_1 = await dislike_rows(db_engine)
    likes_after_steps.append(await like_rows(db_engine))
    # (2)
    inserts.append(await run(lambda r: r.add_dislike(READER_ID, target["ra2"])))
    after_2 = await dislike_rows(db_engine)
    likes_after_steps.append(await like_rows(db_engine))
    # (3)
    inserts.append(await run(lambda r: r.add_dislike(READER_ID, target["rd1"])))
    inserts.append(await run(lambda r: r.add_dislike(READER_ID, target["rd1x"])))
    after_3 = await dislike_rows(db_engine)
    likes_after_steps.append(await like_rows(db_engine))
    # (4)
    inserts.append(await run(lambda r: r.add_dislike(OTHER_ID, target["ro1"])))
    after_4 = await dislike_rows(db_engine)
    likes_after_steps.append(await like_rows(db_engine))
    # (5)
    deletes.append(await run(lambda r: r.remove_dislike(READER_ID, target["ra1"])))
    deletes.append(await run(lambda r: r.remove_dislike(READER_ID, target["ra1"])))
    after_5 = await dislike_rows(db_engine)
    likes_after_steps.append(await like_rows(db_engine))
    # (6)
    inserts.append(await run(lambda r: r.add_dislike(READER_ID, target["rd2"])))
    after_6_insert = await dislike_rows(db_engine)
    deletes.append(await run(lambda r: r.remove_dislike(READER_ID, target["rd2"])))
    after_6 = await dislike_rows(db_engine)
    likes_after_steps.append(await like_rows(db_engine))

    reader_a1 = (READER_ID, segments["a1"], None, None)
    reader_a2 = (READER_ID, segments["a2"], None, None)
    reader_id1 = (READER_ID, None, "spotify", ID1)
    reader_id2 = (READER_ID, None, "spotify", ID2)
    other_a1 = (OTHER_ID, segments["a1"], None, None)
    assert after_1 == {reader_a1}
    assert after_2 == {reader_a1, reader_a2}
    assert after_3 == {reader_a1, reader_a2, reader_id1}
    assert after_4 == {reader_a1, reader_a2, reader_id1, other_a1}
    assert after_5 == {reader_a2, reader_id1, other_a1}
    assert after_6_insert == {reader_a2, reader_id1, reader_id2, other_a1}
    assert after_6 == {reader_a2, reader_id1, other_a1}
    assert likes_after_steps == [set()] * 6
    for statements in inserts:
        assert_state_insert(statements, DISLIKES)
        assert not LIKES.search(statements[0]), statements
    for statements in deletes:
        assert_state_delete(statements, DISLIKES)
        assert not LIKES.search(statements[0]), statements


# --- TC-7.2.10: 쌍이 여럿인 대상 -------------------------------------------------------------


async def test_a_target_with_several_pairs_puts_and_removes_a_row_per_pair_in_one_statement(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.10: 쌍이 둘인 대상의 좋아요와 싫어요를 넣고 지운다(1차 리뷰 TST-3).

    쌍이 여럿인 대상은 쌍마다 한 행이며, 그래도 호출 하나에 SQL 한 문장이다(E7 S7.2). 등록된
    서비스가 하나뿐이라 지금의 선곡 기록에서는 쌍이 둘인 대상이 생기지 않는다. 테이블의 CHECK가
    등록표 밖의 서비스를 거부하므로, 쌍 둘은 같은 서비스의 두 곡 ID로 만든다. 저장소는 서비스를
    보지 않으므로 뜻은 같다. 첫 쌍만 넣으면 ID2의 행이 생기지 않고, 첫 쌍만 지우면 ID2의 행이 남아
    드러난다. 미리 둔 행(reader의 우리 곡과 구간, other의 같은 두 쌍)은 그대로 남는다.
    """
    stored = await save_normal_reactions(db_session_factory)
    segments = stored.tracks.segment_ids
    two_pairs = ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID1), spotify(ID2)))
    other_pairs = {(OTHER_ID, None, "spotify", ID1), (OTHER_ID, None, "spotify", ID2)}
    kept_likes = {(READER_ID, "track_a", None, None), *other_pairs}
    kept_dislikes = {(READER_ID, segments["a1"], None, None), *other_pairs}
    await insert_states(
        db_engine,
        likes=sorted(kept_likes, key=repr),
        dislikes=sorted(kept_dislikes, key=repr),
    )
    reader_pairs = {(READER_ID, None, "spotify", ID1), (READER_ID, None, "spotify", ID2)}

    async def run(action: Callable[[PlaybackRepository], Awaitable[object]]) -> list[str]:
        return await call_and_commit(db_engine, db_session_factory, action)

    like_insert = await run(lambda r: r.add_like(READER_ID, two_pairs))
    likes_after_insert = await like_rows(db_engine)
    like_delete = await run(lambda r: r.remove_like(READER_ID, two_pairs))
    likes_after_delete = await like_rows(db_engine)
    dislikes_after_likes = await dislike_rows(db_engine)
    dislike_insert = await run(lambda r: r.add_dislike(READER_ID, two_pairs))
    dislikes_after_insert = await dislike_rows(db_engine)
    dislike_delete = await run(lambda r: r.remove_dislike(READER_ID, two_pairs))
    dislikes_after_delete = await dislike_rows(db_engine)
    likes_after_dislikes = await like_rows(db_engine)

    assert likes_after_insert == kept_likes | reader_pairs
    assert likes_after_delete == kept_likes
    assert dislikes_after_likes == kept_dislikes
    assert dislikes_after_insert == kept_dislikes | reader_pairs
    assert dislikes_after_delete == kept_dislikes
    assert likes_after_dislikes == kept_likes
    assert_state_insert(like_insert, LIKES)
    assert_state_delete(like_delete, LIKES)
    assert_state_insert(dislike_insert, DISLIKES)
    assert_state_delete(dislike_delete, DISLIKES)
    for statements in (like_insert, like_delete):
        assert not DISLIKES.search(statements[0]), statements
    for statements in (dislike_insert, dislike_delete):
        assert not LIKES.search(statements[0]), statements


# --- TC-7.2.5: 동시에 같은 것을 넣기 ---------------------------------------------------------


async def lock_waiters(engine: AsyncEngine) -> int:
    """이 데이터베이스에서 잠금을 기다리는 연결의 수.

    pg_stat_activity는 트랜잭션마다 한 번 찍은 값을 보여 주므로, 부를 때마다 새 연결로 읽는다.
    """
    async with engine.connect() as connection:
        return int(
            await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
            or 0
        )


async def insert_twice_concurrently(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    add: Callable[[PlaybackRepository], Coroutine[Any, Any, None]],
) -> None:
    """두 트랜잭션이 같은 상태를 넣는다. 첫째가 넣고 커밋하기 전에 둘째가 넣는다.

    둘째는 첫째의 행에서 기다려야 한다. 기다리는 연결이 생길 때까지 짧게 다시 세며, 둘째가 그 전에
    끝나면 경합이 일어나지 않은 것이므로 실패한다. 기다리는 것을 본 뒤에 첫째를 커밋하고, 둘째를
    기다려 커밋한다. 어느 쪽이든 예외가 나면 그대로 올라가 테스트가 실패한다.
    """
    loop = asyncio.get_running_loop()
    async with session_factory() as first, session_factory() as second:
        await add(PlaybackRepository(first))
        second_add = asyncio.create_task(add(PlaybackRepository(second)))
        try:
            deadline = loop.time() + CONTENTION_TIMEOUT_SECONDS
            while await lock_waiters(engine) < 1:
                if second_add.done():
                    second_add.result()  # 둘째의 예외가 있으면 그것을 올린다.
                    pytest.fail(
                        "둘째 트랜잭션이 첫째의 행을 기다리지 않고 끝났다. 경합이 일어나지 "
                        "않았으므로 이 테스트는 아무것도 보지 않았다."
                    )
                assert loop.time() < deadline, "둘째 트랜잭션이 잠금을 기다리는 것을 보지 못했다"
                await asyncio.sleep(LOCK_POLL_SECONDS)
            assert not second_add.done()
            await asyncio.wait_for(first.commit(), timeout=CONTENTION_TIMEOUT_SECONDS)
            await asyncio.wait_for(second_add, timeout=CONTENTION_TIMEOUT_SECONDS)
            await asyncio.wait_for(second.commit(), timeout=CONTENTION_TIMEOUT_SECONDS)
        finally:
            second_add.cancel()


async def test_concurrent_like_of_the_same_target_ends_without_error_in_one_row(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.5: 두 트랜잭션이 reader, 대상(rb1)의 좋아요를 함께 넣어도 오류 없이 한 행이다.

    행이 있는지 먼저 읽고 없으면 넣는 구현은 둘째의 읽기가 첫째의 커밋하지 않은 행을 보지 못하므로,
    첫째가 커밋한 뒤 둘째의 INSERT가 유니크 위반으로 실패해 드러난다.
    """
    stored = await save_normal_reactions(db_session_factory)
    target = targets_of(stored)["rb1"]

    await insert_twice_concurrently(
        db_engine, db_session_factory, lambda r: r.add_like(READER_ID, target)
    )

    assert await like_rows(db_engine) == {(READER_ID, "track_b", None, None)}
    assert await dislike_rows(db_engine) == set()


async def test_concurrent_dislike_of_the_same_target_ends_without_error_in_one_row(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.5: 두 트랜잭션이 reader, 대상(ra1)의 싫어요를 함께 넣어도 오류 없이 한 행이다."""
    stored = await save_normal_reactions(db_session_factory)
    target = targets_of(stored)["ra1"]

    await insert_twice_concurrently(
        db_engine, db_session_factory, lambda r: r.add_dislike(READER_ID, target)
    )

    assert await dislike_rows(db_engine) == {
        (READER_ID, stored.tracks.segment_ids["a1"], None, None)
    }
    assert await like_rows(db_engine) == set()


# --- TC-7.2.6: 상태 읽기 -----------------------------------------------------------------


async def read_states(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    user_id: UUID,
    *,
    track_ids: Sequence[str],
    segment_ids: Sequence[UUID],
    refs: Sequence[StreamingTrackRef],
) -> tuple[ReactionStates, list[str]]:
    """새 세션의 저장소로 상태를 읽고, 읽은 상태와 보낸 문장을 돌려준다. 커밋이 없어야 한다."""
    async with session_factory() as session:
        async with recorded_commits(engine) as commits:
            async with recorded_statements(engine) as statements:
                states = await PlaybackRepository(session).find_reaction_states(
                    user_id, track_ids=track_ids, segment_ids=segment_ids, refs=refs
                )
    assert commits == [], "상태 읽기가 커밋했다"
    assert type(states) is ReactionStates
    assert all(
        type(value) is frozenset
        for value in (
            states.liked_track_ids,
            states.liked_refs,
            states.disliked_segment_ids,
            states.disliked_refs,
        )
    ), states
    return states, statements


async def test_find_reaction_states_returns_only_the_users_states_of_the_received_values(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.6: 세 번 읽어 ReactionStates를 통째로 견준다.

    reader는 track_a와 (spotify, ID1)을 좋아요하고 a2와 (spotify, ID2)를 싫어요한 상태, other는
    track_b를 좋아요하고 b1과 (spotify, ID1)을 싫어요한 상태다. 사용자를 조건에서 빼면 (1)에
    other의 상태가, 받은 값으로 거르지 않으면 (2)에 받지 않은 상태가, 좋아요한 쌍과 싫어요한 쌍을
    섞으면 (1)과 (3)의 쌍이 틀려 드러난다. 호출마다 두 상태 테이블을 함께 읽는 한 문장이다.
    """
    stored = await save_normal_reactions(db_session_factory)
    segments = stored.tracks.segment_ids
    await insert_states(
        db_engine,
        likes=[
            (READER_ID, "track_a", None, None),
            (READER_ID, None, "spotify", ID1),
            (OTHER_ID, "track_b", None, None),
        ],
        dislikes=[
            (READER_ID, segments["a2"], None, None),
            (READER_ID, None, "spotify", ID2),
            (OTHER_ID, segments["b1"], None, None),
            (OTHER_ID, None, "spotify", ID1),
        ],
    )
    all_values = {
        "track_ids": ["track_a", "track_b"],
        "segment_ids": [segments["a1"], segments["a2"], segments["b1"]],
        "refs": [spotify(ID1), spotify(ID2)],
    }

    first, first_statements = await read_states(
        db_engine, db_session_factory, READER_ID, **all_values
    )
    second, second_statements = await read_states(
        db_engine,
        db_session_factory,
        READER_ID,
        track_ids=["track_b"],
        segment_ids=[segments["a1"]],
        refs=[spotify(ID2)],
    )
    third, third_statements = await read_states(
        db_engine, db_session_factory, OTHER_ID, **all_values
    )

    assert first == ReactionStates(
        liked_track_ids=frozenset({"track_a"}),
        liked_refs=frozenset({spotify(ID1)}),
        disliked_segment_ids=frozenset({segments["a2"]}),
        disliked_refs=frozenset({spotify(ID2)}),
    )
    assert second == ReactionStates(disliked_refs=frozenset({spotify(ID2)}))
    assert third == ReactionStates(
        liked_track_ids=frozenset({"track_b"}),
        disliked_segment_ids=frozenset({segments["b1"]}),
        disliked_refs=frozenset({spotify(ID1)}),
    )
    for statements in (first_statements, second_statements, third_statements):
        assert_state_read(statements)


async def test_find_reaction_states_accepts_the_same_value_more_than_once(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """같은 값을 여러 번 받아도 한 번 받은 것과 같은 상태이고, 한 문장이다(포트의 약속)."""
    stored = await save_normal_reactions(db_session_factory)
    segments = stored.tracks.segment_ids
    await insert_states(
        db_engine,
        likes=[(READER_ID, "track_a", None, None), (READER_ID, None, "spotify", ID1)],
        dislikes=[(READER_ID, segments["a1"], None, None), (READER_ID, None, "spotify", ID1)],
    )

    states, statements = await read_states(
        db_engine,
        db_session_factory,
        READER_ID,
        track_ids=["track_a", "track_a"],
        segment_ids=[segments["a1"], segments["a1"]],
        refs=[spotify(ID1), spotify(ID1)],
    )

    assert states == ReactionStates(
        liked_track_ids=frozenset({"track_a"}),
        liked_refs=frozenset({spotify(ID1)}),
        disliked_segment_ids=frozenset({segments["a1"]}),
        disliked_refs=frozenset({spotify(ID1)}),
    )
    assert_state_read(statements)


# --- TC-7.2.7: 상태 읽기의 문장 수 ------------------------------------------------------------


def filler_track_ids(count: int) -> list[str]:
    """채움 행의 서비스 곡 ID. filler-000부터 차례로 만든다.

    실제 곡을 가리킬 수 없는 값이다. 하이픈이 들어 있어 Spotify 트랙 ID의 형식(영문 대소문자와 숫자
    22자)에 맞지 않는다. 상태 테이블에는 형식의 CHECK가 없으므로 그대로 들어간다(D-68).
    """
    return [f"filler-{index:03d}" for index in range(count)]


def test_filler_track_ids_cannot_point_to_a_real_track() -> None:
    # 채움 값이 Spotify 트랙 ID의 형식에 맞거나 ID1, ID2와 겹치면 실제 곡이나 정상 상태의 쌍을
    # 가리킬 수 있다.
    values = filler_track_ids(FILLER_ROW_COUNT)

    assert len(set(values)) == FILLER_ROW_COUNT
    assert values[0] == "filler-000" and values[-1] == "filler-499"
    assert not any(SPOTIFY_TRACK_ID_FORMAT.fullmatch(value) for value in values)
    assert not {ID1, ID2} & set(values)
    # 전제: 형식의 검사기가 ID1과 ID2는 형식에 맞다고 본다.
    assert SPOTIFY_TRACK_ID_FORMAT.fullmatch(ID1) and SPOTIFY_TRACK_ID_FORMAT.fullmatch(ID2)


async def test_find_reaction_states_sends_one_statement_whatever_the_sizes(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.7: 작은 입력과 큰 입력, 행이 없을 때와 채움 행이 있을 때 모두 한 문장이다.

    큰 입력은 곡 300개(track_a, track_b와 겹치지 않음), 구간 300개(uuid5), 쌍 300개(spotify와
    채움 값)다. 채움 행은 reader의 likes와 dislikes에 쌍의 행 500개씩이다. 큰 입력의 쌍은 채움 행의
    앞 300개와 같으므로, 채움 행이 있으면 그 300개가 좋아요한 쌍과 싫어요한 쌍으로 함께 나온다.
    좋아요와 싫어요를 따로 읽거나, 곡과 구간과 쌍을 따로 읽거나, 받은 값마다 문장을 보내면 문장이
    늘어 드러난다.
    """
    stored = await save_normal_reactions(db_session_factory)
    segments = stored.tracks.segment_ids
    small = {
        "track_ids": ["track_a", "track_b"],
        "segment_ids": [segments["a1"], segments["a2"], segments["b1"]],
        "refs": [spotify(ID1), spotify(ID2)],
    }
    large_refs = [spotify(value) for value in filler_track_ids(LARGE_INPUT_SIZE)]
    large = {
        "track_ids": [f"absent-track-{index:03d}" for index in range(LARGE_INPUT_SIZE)],
        "segment_ids": [
            uuid.uuid5(_LARGE_SEGMENT_NAMESPACE, str(index)) for index in range(LARGE_INPUT_SIZE)
        ],
        "refs": large_refs,
    }
    assert not {"track_a", "track_b"} & set(large["track_ids"])

    small_empty, small_empty_statements = await read_states(
        db_engine, db_session_factory, READER_ID, **small
    )
    large_empty, large_empty_statements = await read_states(
        db_engine, db_session_factory, READER_ID, **large
    )
    filler = [(READER_ID, None, "spotify", value) for value in filler_track_ids(FILLER_ROW_COUNT)]
    await insert_states(db_engine, likes=filler, dislikes=filler)
    small_filled, small_filled_statements = await read_states(
        db_engine, db_session_factory, READER_ID, **small
    )
    large_filled, large_filled_statements = await read_states(
        db_engine, db_session_factory, READER_ID, **large
    )

    # 전제: 채움 행이 들어갔다.
    assert len(await like_rows(db_engine)) == FILLER_ROW_COUNT
    assert len(await dislike_rows(db_engine)) == FILLER_ROW_COUNT
    assert small_empty == ReactionStates()
    assert large_empty == ReactionStates()
    assert small_filled == ReactionStates()
    assert large_filled == ReactionStates(
        liked_refs=frozenset(large_refs), disliked_refs=frozenset(large_refs)
    )
    for statements in (
        small_empty_statements,
        large_empty_statements,
        small_filled_statements,
        large_filled_statements,
    ):
        assert_state_read(statements)


async def test_find_reaction_states_sends_nothing_for_all_empty_and_one_statement_for_some_empty(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.7: 셋이 모두 빈 목록이면 문장이 없고 빈 상태다. 셋 가운데 하나만 비우면 한 문장이고,
    빈 목록의 조건은 거짓으로 다뤄 그 값의 상태는 나오지 않는다.
    """
    stored = await save_normal_reactions(db_session_factory)
    segments = stored.tracks.segment_ids
    await insert_states(
        db_engine,
        likes=[(READER_ID, "track_a", None, None), (READER_ID, None, "spotify", ID1)],
        dislikes=[(READER_ID, segments["a1"], None, None), (READER_ID, None, "spotify", ID2)],
    )
    tracks = ["track_a"]
    segment_ids = [segments["a1"]]
    refs = [spotify(ID1), spotify(ID2)]

    nothing, nothing_statements = await read_states(
        db_engine, db_session_factory, READER_ID, track_ids=[], segment_ids=[], refs=[]
    )
    no_tracks, no_tracks_statements = await read_states(
        db_engine, db_session_factory, READER_ID, track_ids=[], segment_ids=segment_ids, refs=refs
    )
    no_segments, no_segments_statements = await read_states(
        db_engine, db_session_factory, READER_ID, track_ids=tracks, segment_ids=[], refs=refs
    )
    no_refs, no_refs_statements = await read_states(
        db_engine, db_session_factory, READER_ID, track_ids=tracks, segment_ids=segment_ids, refs=[]
    )

    assert nothing == ReactionStates()
    assert nothing_statements == []
    assert no_tracks == ReactionStates(
        liked_refs=frozenset({spotify(ID1)}),
        disliked_segment_ids=frozenset({segments["a1"]}),
        disliked_refs=frozenset({spotify(ID2)}),
    )
    assert no_segments == ReactionStates(
        liked_track_ids=frozenset({"track_a"}),
        liked_refs=frozenset({spotify(ID1)}),
        disliked_refs=frozenset({spotify(ID2)}),
    )
    assert no_refs == ReactionStates(
        liked_track_ids=frozenset({"track_a"}), disliked_segment_ids=frozenset({segments["a1"]})
    )
    for statements in (no_tracks_statements, no_segments_statements, no_refs_statements):
        assert_state_read(statements)


# --- TC-7.2.9: 빈 대상 -------------------------------------------------------------------


async def test_targets_without_anything_to_change_send_no_statement_and_change_nothing(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.2.9: 곡, 구간, 쌍이 모두 없는 대상으로 네 기능을 부르면 문장이 없고 테이블이 그대로다.

    좋아요의 기능에 구간만 있는 대상, 싫어요의 기능에 곡만 있는 대상도 넣거나 지울 것이 없으므로
    같다. 빈 조건의 DELETE를 보내면 reader의 행이 모두 지워지고, 빈 VALUES의 INSERT를 보내면 오류가
    나서 드러난다.
    """
    stored = await save_normal_reactions(db_session_factory)
    segments = stored.tracks.segment_ids
    await insert_states(
        db_engine,
        likes=[(READER_ID, "track_a", None, None), (READER_ID, None, "spotify", ID1)],
        dislikes=[(READER_ID, segments["a1"], None, None), (READER_ID, None, "spotify", ID1)],
    )
    likes_before = await like_rows(db_engine)
    dislikes_before = await dislike_rows(db_engine)
    empty = ReactionTarget(track_id=None, segment_id=None, refs=())
    track_only = ReactionTarget(track_id="track_a", segment_id=None, refs=())
    segment_only = ReactionTarget(track_id=None, segment_id=segments["a1"], refs=())
    actions: list[tuple[str, Callable[[PlaybackRepository], Awaitable[None]]]] = [
        ("add_like, 빈 대상", lambda r: r.add_like(READER_ID, empty)),
        ("remove_like, 빈 대상", lambda r: r.remove_like(READER_ID, empty)),
        ("add_dislike, 빈 대상", lambda r: r.add_dislike(READER_ID, empty)),
        ("remove_dislike, 빈 대상", lambda r: r.remove_dislike(READER_ID, empty)),
        ("add_dislike, 곡만", lambda r: r.add_dislike(READER_ID, track_only)),
        ("remove_dislike, 곡만", lambda r: r.remove_dislike(READER_ID, track_only)),
        ("add_like, 구간만", lambda r: r.add_like(READER_ID, segment_only)),
        ("remove_like, 구간만", lambda r: r.remove_like(READER_ID, segment_only)),
    ]

    sent = {
        name: await call_and_commit(db_engine, db_session_factory, action)
        for name, action in actions
    }

    assert sent == {name: [] for name, _ in actions}
    assert await like_rows(db_engine) == likes_before
    assert await dislike_rows(db_engine) == dislikes_before
    # 전제: 처음 상태에 reader의 행이 있다. 없으면 조건이 빠진 DELETE를 놓친다.
    assert len(likes_before) == 2 and len(dislikes_before) == 2


# --- 포트의 약속, import와 글자 ---------------------------------------------------------------


def public_methods(cls: type) -> dict[str, list[str]]:
    """클래스가 선언한 공개 메서드와 그 매개변수의 이름(self 포함).

    tests/core/test_ports.py의 public_methods와 같다.
    """
    return {
        name: list(inspect.signature(value).parameters)
        for name, value in vars(cls).items()
        if not name.startswith("_") and inspect.isfunction(value)
    }


def test_repository_has_only_the_functions_of_its_two_ports() -> None:
    """ReactionStore의 다섯과 ReactionStateReader의 하나, 여섯뿐이다.

    playback_events를 고치거나 지우는 기능, 반응을 읽는 기능이 더해지면 드러난다.
    """
    expected = {**public_methods(ReactionStore), **public_methods(ReactionStateReader)}

    assert set(expected) == {
        "add_event",
        "add_like",
        "remove_like",
        "add_dislike",
        "remove_dislike",
        "find_reaction_states",
    }
    assert public_methods(PlaybackRepository) == expected


def test_repository_imports_only_the_common_layer_and_its_own_models() -> None:
    """app/core/와 app.playback.models만 import한다. 다른 기능 폴더(특히 app/recommendation/),
    app/spotify/, app/adapters/를 import하지 않는다(ADR-078)."""
    app_modules = {
        name for name in imported_modules(REPOSITORY_PATH) if name.split(".")[0] == "app"
    }

    assert app_modules
    assert all(
        name.startswith("app.core.") or name.startswith("app.playback.models")
        for name in app_modules
    ), app_modules


def test_repository_does_not_name_any_streaming_service() -> None:
    """서비스의 이름과 필드 이름은 등록표에만 있다(ADR-075). 주석과 독스트링도 센다."""
    assert "spotify" not in REPOSITORY_PATH.read_text(encoding="utf-8").lower()


# playback_events를 고치거나 지우는 문장을 만드는 꼴. ORM의 update/delete와 SQL의 글자를 함께
# 찾는다.
_CHANGES_PLAYBACK_EVENTS = re.compile(
    r"\b(?:update|delete)\(\s*PlaybackEventModel\b"
    r"|\bUPDATE\s+playback_events\b"
    r"|\bDELETE\s+FROM\s+playback_events\b",
    re.IGNORECASE,
)


def test_changes_playback_events_detector() -> None:
    # 아래 검사가 꼴을 놓치면 playback_events를 고치는 문장을 저장소에 더해도 초록이 된다.
    assert _CHANGES_PLAYBACK_EVENTS.search("delete(PlaybackEventModel).where(...)")
    assert _CHANGES_PLAYBACK_EVENTS.search("update( PlaybackEventModel ).values(...)")
    assert _CHANGES_PLAYBACK_EVENTS.search('text("UPDATE playback_events SET type = 1")')
    assert _CHANGES_PLAYBACK_EVENTS.search('text("delete from playback_events")')
    assert not _CHANGES_PLAYBACK_EVENTS.search("insert(PlaybackEventModel).values(...)")
    assert not _CHANGES_PLAYBACK_EVENTS.search("delete(LikeModel).where(...)")


def test_repository_has_no_statement_that_changes_playback_events() -> None:
    """playback_events는 넣기만 한다(ADR-077). app/ 전체를 보는 검사는 step 6의 TC-7.3.14가 한다."""
    source = REPOSITORY_PATH.read_text(encoding="utf-8")

    assert not _CHANGES_PLAYBACK_EVENTS.search(source)
    # 전제: 이 파일이 playback_events에 넣는 문장을 만든다.
    assert "insert(PlaybackEventModel)" in source
