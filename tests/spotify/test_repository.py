"""Spotify 연결의 저장소(app/spotify/repository.py)의 테스트 (TC-6.7.2 ~ TC-6.7.5).

포트의 약속은 app/core/ports.py의 SpotifyConnectionStore에, 결정은 docs/ADR.md의 ADR-033, ADR-073,
ADR-075에, 토큰 발급과 연결 해제가 연결을 잠그고 읽는 까닭은 docs/API.md 4.13절에 있다.

- 사용자 reader와 other는 tests/support/recommendation.py의 add_normal_users로 SQL로 넣는다. 연결이
  없는 사용자가 더 필요하면 tests/books/test_models_reading_progress.py의 insert_user로 넣는다.
- 저장된 값은 저장소를 거치지 않고, 저장소가 쓴 세션과 다른 연결에서 SQL로 읽는다. 저장소로 다시
  읽어 견주면 저장과 읽기가 함께 틀려도 초록이다.
- 암호문의 자리에는 testcase.md의 표식(enc-1, enc-2, enc-3, enc-9, enc-new)을 쓴다. 실제 토큰이나
  암호화 키를 적지 않으며, 암호화 어댑터를 쓰지 않는다.
- 보낸 문장과 커밋을 tests/support/statements.py로 기록한다. 기능마다 한 문장이고, 저장소는 커밋하지
  않는다.
"""

import asyncio
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from asyncpg.exceptions import ForeignKeyViolationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import SpotifyConnection, SpotifyConnectionStore
from app.spotify.repository import SpotifyRepository
from tests.books.test_models_reading_progress import insert_user
from tests.core.test_ports import public_methods
from tests.music.test_repository import (
    LOCK_POLL_SECONDS,
    LOCK_WAIT_TIMEOUT_SECONDS,
    SAVE_TIMEOUT_SECONDS,
    WAIT_BEFORE_COMMIT_SECONDS,
    lock_waiters,
)
from tests.support.imports import imported_modules
from tests.support.recommendation import add_normal_users
from tests.support.statements import locks_rows, recorded_commits, recorded_statements

pytestmark = pytest.mark.integration

REPOSITORY_PATH = Path(__file__).resolve().parents[2] / "app" / "spotify" / "repository.py"

# users에 없는 사용자 ID.
MISSING_USER_ID = uuid.uuid5(uuid.NAMESPACE_URL, "diegesis-test/missing-spotify-user")

# 저장한 updated_at이 "그때의 시각"인지 보는 폭. 데이터베이스의 지금 시각과 이만큼 안이어야 한다.
RECENT = timedelta(seconds=5)
# 셋째 세션의 읽기가 잠금에 걸리지 않고 끝나야 하는 상한. 테이블 전체를 잠그면 이 안에 끝나지
# 않는다.
UNBLOCKED_READ_TIMEOUT_SECONDS = 5.0


class StoredRow(NamedTuple):
    refresh_token_encrypted: str
    scope: str
    created_at: datetime
    updated_at: datetime


async def stored_rows(engine: AsyncEngine) -> dict[uuid.UUID, list[StoredRow]]:
    """사용자 ID → 그 사용자의 줄들. 저장소의 세션과 다른 연결로 읽는다.

    사용자마다 줄의 목록을 돌려준다. 한 사용자의 줄이 둘이 되면 목록의 길이로 드러난다.
    """
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT user_id, refresh_token_encrypted, scope, created_at, updated_at "
                "FROM spotify_connections ORDER BY user_id, created_at"
            )
        )
        found: dict[uuid.UUID, list[StoredRow]] = {}
        for row in rows:
            found.setdefault(row.user_id, []).append(
                StoredRow(row.refresh_token_encrypted, row.scope, row.created_at, row.updated_at)
            )
        return found


async def only_row(engine: AsyncEngine, user_id: uuid.UUID) -> StoredRow:
    """그 사용자의 줄. 정확히 하나여야 한다."""
    rows = (await stored_rows(engine)).get(user_id, [])
    assert len(rows) == 1, rows
    return rows[0]


async def database_now(engine: AsyncEngine) -> datetime:
    async with engine.connect() as connection:
        now = await connection.scalar(text("SELECT now()"))
    assert isinstance(now, datetime)
    return now


async def write(
    session_factory: async_sessionmaker[AsyncSession],
    action: Callable[[SpotifyRepository], Awaitable[None]],
) -> datetime:
    """한 세션에서 저장소의 기능을 부르고, 커밋하기 전에 그 트랜잭션의 now()를 읽은 뒤 커밋한다.

    돌려주는 값은 그 트랜잭션의 now()다. 저장소가 updated_at에 데이터베이스의 now()를 적었다면 이
    값과 같다.
    """
    async with session_factory() as session:
        await action(SpotifyRepository(session))
        now = await session.scalar(text("SELECT now()"))
        await session.commit()
    assert isinstance(now, datetime)
    return now


async def upsert(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: uuid.UUID,
    encrypted: str,
    scope: str,
) -> datetime:
    return await write(
        session_factory,
        lambda repository: repository.upsert_connection(
            user_id, refresh_token_encrypted=encrypted, scope=scope
        ),
    )


async def update_token(
    session_factory: async_sessionmaker[AsyncSession], user_id: uuid.UUID, encrypted: str
) -> datetime:
    return await write(
        session_factory, lambda repository: repository.update_refresh_token(user_id, encrypted)
    )


async def age(engine: AsyncEngine, user_id: uuid.UUID, *columns: str) -> StoredRow:
    """그 사용자의 줄의 시각 컬럼을 하루 전으로 바꾸고 커밋한 뒤, 바뀐 줄을 돌려준다."""
    assignments = ", ".join(f"{column} = {column} - interval '1 day'" for column in columns)
    async with engine.begin() as connection:
        await connection.execute(
            text(f"UPDATE spotify_connections SET {assignments} WHERE user_id = :user_id"),
            {"user_id": user_id},
        )
    return await only_row(engine, user_id)


async def normal_users(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID]:
    users = await add_normal_users(session_factory)
    return users["reader"], users["other"]


async def connected_users(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID]:
    """reader에게 (enc-1, scope-1), other에게 (enc-9, scope-9)의 연결이 커밋된 상태."""
    reader, other = await normal_users(session_factory)
    await upsert(session_factory, reader, "enc-1", "scope-1")
    await upsert(session_factory, other, "enc-9", "scope-9")
    return reader, other


# --- TC-6.7.2: 넣기, 다시 넣기, 암호문만 바꾸기 ------------------------------------------------


async def test_upsert_keeps_one_row_per_user_and_update_changes_only_the_token(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.7.2. 시각을 SQL로 하루 전으로 바꿔 두어, 바뀌었는지와 그대로인지를 가른다."""
    reader, other = await normal_users(db_session_factory)

    # other의 연결을 먼저 넣는다. 이 줄은 끝까지 그대로여야 한다.
    other_now = await upsert(db_session_factory, other, "enc-9", "scope-9")
    other_row = await only_row(db_engine, other)
    assert other_row == StoredRow("enc-9", "scope-9", other_now, other_now)

    # reader를 처음 넣는다. created_at과 updated_at이 모두 그 트랜잭션의 now()다.
    first_now = await upsert(db_session_factory, reader, "enc-1", "scope-1")
    assert await only_row(db_engine, reader) == StoredRow("enc-1", "scope-1", first_now, first_now)
    assert await only_row(db_engine, other) == other_row

    # 두 시각을 하루 전으로 바꾼 뒤 다시 넣는다.
    aged = await age(db_engine, reader, "created_at", "updated_at")
    assert aged.created_at == first_now - timedelta(days=1)
    second_now = await upsert(db_session_factory, reader, "enc-2", "scope-2")
    after_upsert = await only_row(db_engine, reader)
    assert (after_upsert.refresh_token_encrypted, after_upsert.scope) == ("enc-2", "scope-2")
    assert after_upsert.created_at == aged.created_at
    assert after_upsert.updated_at > aged.updated_at
    assert after_upsert.updated_at == second_now
    assert abs(await database_now(db_engine) - after_upsert.updated_at) < RECENT
    assert await only_row(db_engine, other) == other_row

    # updated_at만 다시 하루 전으로 바꾸고 암호문만 바꾼다.
    aged_again = await age(db_engine, reader, "updated_at")
    assert aged_again.created_at == aged.created_at
    third_now = await update_token(db_session_factory, reader, "enc-3")
    after_update = await only_row(db_engine, reader)
    assert (after_update.refresh_token_encrypted, after_update.scope) == ("enc-3", "scope-2")
    assert after_update.created_at == aged.created_at
    assert after_update.updated_at > aged_again.updated_at
    assert after_update.updated_at == third_now
    assert abs(await database_now(db_engine) - after_update.updated_at) < RECENT
    assert await only_row(db_engine, other) == other_row

    assert set(await stored_rows(db_engine)) == {reader, other}


async def test_update_refresh_token_of_a_user_without_a_connection_inserts_nothing(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """연결이 없는 사용자에게 암호문을 바꾸면 오류가 없고 줄이 생기지 않으며, 다른 줄은 그대로다."""
    reader, other = await connected_users(db_session_factory)
    newcomer = await insert_user(db_engine, "newcomer")
    before = await stored_rows(db_engine)

    await update_token(db_session_factory, newcomer, "enc-new")

    assert await stored_rows(db_engine) == before
    assert set(before) == {reader, other}


async def test_upsert_for_a_missing_user_raises_the_foreign_key_violation(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """사용자가 있는지 먼저 확인하지 않는다. 없는 사용자로 넣으면 외래 키 위반이 그대로 올라온다."""
    await connected_users(db_session_factory)
    before = await stored_rows(db_engine)

    async with db_session_factory() as session:
        with pytest.raises(IntegrityError) as caught:
            await SpotifyRepository(session).upsert_connection(
                MISSING_USER_ID, refresh_token_encrypted="enc-1", scope="scope-1"
            )
        await session.rollback()

    assert caught.value.orig is not None
    cause = caught.value.orig.__cause__
    assert isinstance(cause, ForeignKeyViolationError)
    assert cause.as_dict().get("constraint_name") == "fk_spotify_connections_user_id_users"
    assert await stored_rows(db_engine) == before


# --- TC-6.7.3: 잠그고 읽기 -------------------------------------------------------------


async def wait_until_blocked(engine: AsyncEngine, task: asyncio.Task[Any]) -> None:
    """task가 잠금을 기다리기 시작할 때까지 기다린다.

    잠금을 기다리는 연결이 생기기 전에 task가 끝나면(잠그지 않았거나 NOWAIT, SKIP LOCKED로 곧바로
    끝나면) 실패한다. 상한을 넘겨도 실패한다. 시간에 기대지 않고, 둘째 읽기가 실제로 잠금에서
    기다린다는 것을 확인한다.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + LOCK_WAIT_TIMEOUT_SECONDS
    while await lock_waiters(engine) < 1:
        assert not task.done(), "잠금을 기다리지 않고 끝났다"
        assert loop.time() < deadline, "잠금을 기다리는 연결이 생기지 않았다"
        await asyncio.sleep(LOCK_POLL_SECONDS)


async def test_lock_connection_waits_for_the_holder_and_locks_only_that_users_row(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.7.3. 세 세션으로 본다.

    첫 세션이 reader의 줄을 잠근 동안, 둘째 세션의 같은 줄 읽기는 끝나지 않고, 셋째 세션의 other와
    연결이 없는 사용자의 읽기는 기다리지 않고 끝난다. 첫 세션이 암호문을 바꾸고 커밋하면, 둘째
    세션은 그때 저장된 값을 읽는다.
    """
    reader, other = await connected_users(db_session_factory)
    newcomer = await insert_user(db_engine, "newcomer")

    async with (
        db_session_factory() as first,
        db_session_factory() as second,
        db_session_factory() as third,
    ):
        holder = SpotifyRepository(first)
        assert await holder.lock_connection(reader) == SpotifyConnection("enc-1", "scope-1")
        second_read = asyncio.create_task(SpotifyRepository(second).lock_connection(reader))
        try:
            await wait_until_blocked(db_engine, second_read)
            done, _ = await asyncio.wait({second_read}, timeout=WAIT_BEFORE_COMMIT_SECONDS)
            # 첫 세션이 커밋하기 전에는 둘째 세션의 읽기가 끝나지 않는다.
            assert done == set()

            # 첫 세션이 잠금을 쥔 동안 셋째 세션의 두 읽기는 기다리지 않고 끝난다.
            reader_of_others = SpotifyRepository(third)
            other_connection = await asyncio.wait_for(
                reader_of_others.lock_connection(other), timeout=UNBLOCKED_READ_TIMEOUT_SECONDS
            )
            missing = await asyncio.wait_for(
                reader_of_others.lock_connection(newcomer),
                timeout=UNBLOCKED_READ_TIMEOUT_SECONDS,
            )
            assert other_connection == SpotifyConnection("enc-9", "scope-9")
            assert missing is None
            assert not second_read.done()

            # 두 호출에 시간 상한을 둔다. 셋째 세션이 other의 줄을 잠근 채이므로, 사용자를 조건에
            # 넣지 않아 other의 줄까지 바꾸려는 구현은 그 잠금에서 끝없이 기다린다. 상한이 없으면
            # 그런 구현에서 이 테스트가 실패하지 않고 pytest 전체가 멈춘다(1차 리뷰 TST-4).
            await asyncio.wait_for(
                holder.update_refresh_token(reader, "enc-new"), timeout=SAVE_TIMEOUT_SECONDS
            )
            await asyncio.wait_for(first.commit(), timeout=SAVE_TIMEOUT_SECONDS)
            second_result = await asyncio.wait_for(second_read, timeout=SAVE_TIMEOUT_SECONDS)
            await second.commit()
            await third.commit()
        finally:
            second_read.cancel()

    assert second_result == SpotifyConnection("enc-new", "scope-1")
    assert second_result is not None
    assert second_result.refresh_token_encrypted == "enc-new"


async def test_lock_connection_of_a_user_without_a_connection_is_none(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await connected_users(db_session_factory)

    async with db_session_factory() as session:
        assert await SpotifyRepository(session).lock_connection(MISSING_USER_ID) is None


# --- TC-6.7.4: 지우기와 커밋하지 않기 ------------------------------------------------------


async def test_delete_connection_deletes_only_that_users_row_and_tolerates_none(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.7.4. reader의 연결을 지우고 한 번 더 지운 뒤, users의 other를 SQL로 지운다."""
    reader, other = await connected_users(db_session_factory)
    other_row = await only_row(db_engine, other)

    await write(db_session_factory, lambda repository: repository.delete_connection(reader))

    assert await stored_rows(db_engine) == {other: [other_row]}

    # 한 번 더 지워도 오류가 없고 아무것도 바뀌지 않는다.
    await write(db_session_factory, lambda repository: repository.delete_connection(reader))

    assert await stored_rows(db_engine) == {other: [other_row]}

    # users의 행을 지우면 그 연결도 함께 없어진다.
    async with db_engine.begin() as connection:
        await connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": other})

    assert await stored_rows(db_engine) == {}


async def test_deleted_row_comes_back_when_the_session_is_rolled_back(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """지운 세션을 커밋하지 않고 되돌리면 지운 줄이 다시 있다. 저장소가 스스로 커밋하지 않는다."""
    reader, other = await connected_users(db_session_factory)
    before = await stored_rows(db_engine)

    async with db_session_factory() as session:
        await SpotifyRepository(session).delete_connection(reader)
        # 같은 세션에서는 지워져 있다(전제). 다른 연결에서는 아직 커밋되지 않았으므로 그대로다.
        remaining = set(
            (await session.execute(text("SELECT user_id FROM spotify_connections"))).scalars()
        )
        assert remaining == {other}
        assert await stored_rows(db_engine) == before
        await session.rollback()

    assert await stored_rows(db_engine) == before
    assert set(before) == {reader, other}


async def test_no_function_commits_and_each_sends_one_statement(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """네 기능은 각각 SQL 한 문장만 보내고, 스스로 커밋하지 않는다.

    잠그고 읽는 기능의 문장만 행을 잠근다. 세션을 되돌리면 네 기능이 바꾼 것이 모두 없어진다.
    """
    reader, other = await connected_users(db_session_factory)
    newcomer = await insert_user(db_engine, "newcomer")
    before = await stored_rows(db_engine)

    calls: list[tuple[str, Callable[[SpotifyRepository], Awaitable[object]]]] = [
        ("lock_connection", lambda repository: repository.lock_connection(reader)),
        (
            "upsert_connection",
            lambda repository: repository.upsert_connection(
                newcomer, refresh_token_encrypted="enc-new", scope="scope-new"
            ),
        ),
        (
            "upsert_connection",
            lambda repository: repository.upsert_connection(
                reader, refresh_token_encrypted="enc-2", scope="scope-2"
            ),
        ),
        (
            "update_refresh_token",
            lambda repository: repository.update_refresh_token(reader, "enc-3"),
        ),
        ("delete_connection", lambda repository: repository.delete_connection(other)),
    ]

    async with recorded_commits(db_engine) as commits, db_session_factory() as session:
        repository = SpotifyRepository(session)
        for name, call in calls:
            async with recorded_statements(db_engine) as statements:
                await call(repository)
            assert len(statements) == 1, (name, statements)
            assert "spotify_connections" in statements[0], (name, statements)
            assert locks_rows(statements[0]) is (name == "lock_connection"), (name, statements)
        # 전제: 같은 세션에서는 네 기능이 바꾼 것이 보인다.
        changed = {
            row.user_id: (row.refresh_token_encrypted, row.scope)
            for row in await session.execute(
                text("SELECT user_id, refresh_token_encrypted, scope FROM spotify_connections")
            )
        }
        assert changed == {reader: ("enc-3", "scope-2"), newcomer: ("enc-new", "scope-new")}
        assert commits == []
        await session.rollback()

    assert commits == []
    assert await stored_rows(db_engine) == before


# --- TC-6.7.5: 암호문만 다룬다 ----------------------------------------------------------


async def test_the_stored_string_is_the_given_ciphertext_as_is(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """저장소는 받은 문자열을 그대로 저장하고, 저장된 문자열을 그대로 돌려준다."""
    reader, _ = await normal_users(db_session_factory)

    await upsert(db_session_factory, reader, "enc-1", "scope-1")

    async with db_engine.connect() as connection:
        stored = await connection.scalar(
            text(
                "SELECT refresh_token_encrypted FROM spotify_connections WHERE user_id = :user_id"
            ),
            {"user_id": reader},
        )
    assert stored == "enc-1"
    async with db_session_factory() as session:
        connection_record = await SpotifyRepository(session).lock_connection(reader)
    assert connection_record == SpotifyConnection(refresh_token_encrypted="enc-1", scope="scope-1")
    assert connection_record is not None
    assert connection_record.refresh_token_encrypted == "enc-1"


FORBIDDEN_IMPORTS = (
    "app.adapters",
    "app.auth",
    "app.books",
    "app.music",
    "app.recommendation",
    "app.admin",
    "cryptography",
    "httpx",
)


def test_repository_imports_only_the_standard_library_sqlalchemy_and_the_common_layer() -> None:
    """저장소는 표준 라이브러리, sqlalchemy, app.core의 모듈, app.spotify.models만 import한다.

    TokenCipher, 어댑터, cryptography를 import하지 않으므로 평문의 토큰을 다룰 길이 없다(ADR-073).
    다른 기능 폴더도 import하지 않는다(ADR-075).
    """
    modules = imported_modules(REPOSITORY_PATH)

    assert any(name.startswith("app.spotify.models") for name in modules), modules
    assert not any(
        name == forbidden or name.startswith(f"{forbidden}.")
        for name in modules
        for forbidden in FORBIDDEN_IMPORTS
    ), modules
    assert all(
        name.split(".")[0] in sys.stdlib_module_names
        or name.split(".")[0] == "sqlalchemy"
        or name.startswith("app.core.")
        or name == "app.spotify.models"
        or name.startswith("app.spotify.models.")
        for name in modules
    ), modules


def test_repository_does_not_name_the_token_cipher() -> None:
    assert "TokenCipher" not in REPOSITORY_PATH.read_text(encoding="utf-8")


def test_repository_has_only_the_four_functions_of_the_port() -> None:
    """공개 메서드는 포트의 넷과 같다. 잠그지 않고 읽는 기능이나 연결 여부만 답하는 기능이 없다."""
    port_methods = public_methods(SpotifyConnectionStore)

    assert set(port_methods) == {
        "lock_connection",
        "upsert_connection",
        "update_refresh_token",
        "delete_connection",
    }
    assert public_methods(SpotifyRepository) == port_methods
