"""SQL 문장을 보는 도우미(tests/support/statements.py)가 지키는 약속.

기록이 문장을 놓치면 문장의 수를 세는 테스트가 아무것도 세지 않고 초록이 되고, 잠금 검사가 한
세기라도 놓치면 그 세기로 행을 잠그는 읽기가 초록이 된다. 그래서 기록이 보낸 문장을 빠짐없이
순서대로 담는지, 블록을 나간 뒤에는 담지 않는지, 잠금 검사가 네 세기를 모두 잡는지를 여기서 본다.
"""

import pytest
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine

from app.books.models import ChapterModel
from tests.support.statements import locks_rows, recorded_commits, recorded_statements


@pytest.mark.parametrize(
    ("read", "key_share", "clause"),
    [
        (False, False, "FOR UPDATE"),
        (False, True, "FOR NO KEY UPDATE"),
        (True, False, "FOR SHARE"),
        (True, True, "FOR KEY SHARE"),
    ],
    ids=["update", "no-key-update", "share", "key-share"],
)
def test_row_lock_detector_finds_every_lock_strength(
    read: bool, key_share: bool, clause: str
) -> None:
    # 아래 검사가 잠금의 세기 하나라도 놓치면, 그 세기로 행을 잠그는 읽기도 초록이 된다.
    plain = select(ChapterModel.chapter_no)
    locked = plain.with_for_update(read=read, key_share=key_share)
    statement = str(locked.compile(dialect=postgresql.dialect()))
    # 전제: SQLAlchemy가 그 세기의 절을 붙였다.
    assert clause in statement
    assert locks_rows(statement)
    assert not locks_rows(str(plain.compile(dialect=postgresql.dialect())))


@pytest.mark.integration
async def test_recorded_statements_holds_every_statement_sent_in_the_block_in_order(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.connect() as connection:
        async with recorded_statements(db_engine) as statements:
            await connection.execute(text("SELECT 11"))
            await connection.execute(text("SELECT 22"))
        await connection.execute(text("SELECT 33"))

    assert statements == ["SELECT 11", "SELECT 22"]


@pytest.mark.integration
async def test_recorded_statements_counts_executemany_once_per_parameter_set(
    db_engine: AsyncEngine,
) -> None:
    """1차 리뷰 TST-1. executemany는 데이터베이스에서 매개변수 묶음마다 한 번씩 실행된다.

    그것을 한 번으로 세면, 행마다 문장을 보내는 저장도 문장의 수가 늘지 않는 것처럼 보인다
    (TC-5.1.14). 그래서 매개변수 묶음마다 그 문장을 한 번씩 담는다.
    """
    async with db_engine.connect() as connection:
        await connection.execute(text("CREATE TEMPORARY TABLE recorded_rows (n integer)"))
        async with recorded_statements(db_engine) as statements:
            await connection.execute(
                text("INSERT INTO recorded_rows (n) VALUES (:n)"), [{"n": 1}, {"n": 2}, {"n": 3}]
            )
            await connection.execute(text("SELECT count(*) FROM recorded_rows"))
        await connection.rollback()

    assert len(statements) == 4, statements
    assert len(set(statements[:3])) == 1
    assert statements[0].startswith("INSERT INTO recorded_rows")
    assert statements[3] == "SELECT count(*) FROM recorded_rows"


@pytest.mark.integration
async def test_recorded_commits_counts_each_commit_in_the_block(db_engine: AsyncEngine) -> None:
    async with recorded_commits(db_engine) as commits:
        async with db_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        assert commits == []
        async with db_engine.begin() as connection:
            await connection.execute(text("SELECT 1"))
        async with db_engine.begin() as connection:
            await connection.execute(text("SELECT 1"))
    async with db_engine.begin() as connection:
        await connection.execute(text("SELECT 1"))

    assert len(commits) == 2
