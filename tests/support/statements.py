"""저장소가 데이터베이스에 보낸 SQL 문장을 보는 도우미.

독자용과 관리자용 책 읽기(app/books/repository.py)의 통합 테스트가 함께 쓴다. 질의의 수가 책의
크기에 따라 늘지 않는지, 읽기가 행을 잠그거나 커밋하지 않는지를 이것으로 본다(TC-4.2.8,
TC-4.4.10). 도우미가 지키는 약속은 tests/support/test_statements.py가 본다.

- recorded_statements(): 블록 안에서 엔진이 보낸 SQL 문장을 차례대로 담는다.
- recorded_commits(): 블록 안에서 엔진의 연결이 커밋한 횟수만큼 항목이 쌓인다.
- locks_rows(): 문장이 행을 잠그는 SELECT인지. 잠금의 네 세기를 모두 잡는다.
"""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine

# 행을 잠그는 SELECT의 네 세기. FOR UPDATE, FOR NO KEY UPDATE, FOR SHARE, FOR KEY SHARE다.
# "FOR UPDATE"와 "FOR SHARE"라는 글자만 찾으면 FOR NO KEY UPDATE와 FOR KEY SHARE를 놓친다.
_ROW_LOCK = re.compile(
    r"\bFOR\s+(?:NO\s+KEY\s+)?UPDATE\b|\bFOR\s+(?:KEY\s+)?SHARE\b", re.IGNORECASE
)


@asynccontextmanager
async def recorded_statements(engine: AsyncEngine) -> AsyncIterator[list[str]]:
    """블록 안에서 엔진이 데이터베이스에 보낸 SQL 문장을 차례대로 담는 목록.

    엔진이 처음 접속할 때의 준비 문장이 섞이지 않게, 기록을 시작하기 전에 한 번 접속해 둔다.
    """
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    statements: list[str] = []

    def record(*args: object) -> None:
        statements.append(str(args[2]))  # (connection, cursor, statement, parameters, ...)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


@asynccontextmanager
async def recorded_commits(engine: AsyncEngine) -> AsyncIterator[list[object]]:
    """블록 안에서 엔진의 연결이 커밋한 횟수만큼 항목이 쌓이는 목록."""
    commits: list[object] = []

    def record(connection: object) -> None:
        commits.append(connection)

    event.listen(engine.sync_engine, "commit", record)
    try:
        yield commits
    finally:
        event.remove(engine.sync_engine, "commit", record)


def locks_rows(statement: str) -> bool:
    return _ROW_LOCK.search(statement) is not None
