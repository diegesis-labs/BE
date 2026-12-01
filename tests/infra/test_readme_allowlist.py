"""README의 허용 목록 SQL이 마이그레이션한 스키마에서 도는지 확인하는 테스트 (TC-1.6.1).

README의 "허용 목록에 사람 넣고 빼기" 절에 있는 SQL은 운영 환경에서도 사람이 그대로 실행한다.
그래서 테스트는 그 SQL을 자기 안에 옮겨 적지 않고, README에서 읽어서 실행한다. 옮겨 적으면 README가
스키마와 어긋나도 테스트가 통과하기 때문이다(E1 S1.6 "못 박을 것").

절을 찾고 `sql` 블록을 뽑아 실행하는 방법과 그 규칙은 tests/support/readme.py에 있다. 그 절에 `sql`
블록이 하나도 없거나 제목이 바뀌어 절을 찾지 못하면 실패한다.
"""

import asyncpg
import pytest

from tests.support.readme import fetch, plain_dsn, read_readme, run_blocks, section_sql

SECTION_TITLE = "허용 목록에 사람 넣고 빼기"

READER = "reader@example.com"
OTHER = "other@example.com"


# --- README의 SQL을 실제 스키마에서 실행하는 테스트 ---


async def set_up_two_logged_in_users(url: str) -> None:
    conn = await asyncpg.connect(plain_dsn(url))
    try:
        for email, sub, token_hash in (
            (READER, "sub-reader", "hash-reader"),
            (OTHER, "sub-other", "hash-other"),
        ):
            await conn.execute(
                "INSERT INTO users (email, google_sub, display_name) VALUES ($1, $2, '이름')",
                email,
                sub,
            )
            await conn.execute(
                "INSERT INTO login_sessions (token_hash, user_id, expires_at) "
                "SELECT $2, id, now() + interval '1 day' FROM users WHERE email = $1",
                email,
                token_hash,
            )
    finally:
        await conn.close()


USERS = "SELECT * FROM users ORDER BY email"
SESSIONS = (
    "SELECT u.email, s.* FROM login_sessions s JOIN users u ON u.id = s.user_id ORDER BY u.email"
)


@pytest.mark.integration
async def test_readme_allowlist_sql_runs_and_removes_only_that_persons_login(clean_db: str) -> None:
    blocks = section_sql(read_readme(), SECTION_TITLE)
    await set_up_two_logged_in_users(clean_db)
    users_before = await fetch(clean_db, USERS)
    sessions_before = await fetch(clean_db, SESSIONS)
    assert [row[0] for row in sessions_before] == [OTHER, READER]

    warnings = await run_blocks(clean_db, blocks)

    assert warnings == []
    assert await fetch(clean_db, "SELECT email, role FROM allowed_emails ORDER BY email") == [
        ("tester1@example.com", "user"),
        ("tester2@example.com", "user"),
    ]
    # 사람을 빼도 users 행은 남는다. 기록이 그 행을 가리키기 때문이다(ARCHITECTURE.md 6절).
    assert await fetch(clean_db, USERS) == users_before
    # 뺀 사람의 로그인 상태만 지워지고, 다른 사람의 것은 그대로다(ADR-027).
    assert await fetch(clean_db, SESSIONS) == [row for row in sessions_before if row[0] == OTHER]
