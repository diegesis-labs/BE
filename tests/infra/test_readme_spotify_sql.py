"""README의 Spotify 연결에 관한 두 절을 본다.

docs/backlog/epic-6/testcase.md의 TC-6.9.3을 확인하고, README의 "로컬에서 Spotify 연결 쓰기" 절과
"저장된 Spotify 연결 지우기" 절에서 단언할 수 있는 것, 그리고 README 전체에 Fernet의 키나 암호문처럼
보이는 값이 없는지를 본다(E6 S6.9의 T6.9.2).

저장된 연결을 지우는 SQL은 사람이 운영에서도 그대로 실행한다. 그래서 테스트는 SQL을 자기 안에 옮겨
적지 않고, README의 절을 제목으로 찾아 그 `sql` 블록을 적힌 그대로, 적힌 순서대로 실행한다(E6 S6.9
"못 박을 것", D-69). 절을 찾고 블록을 뽑아 실행하는 규칙은 tests/support/readme.py에 있다.

README를 일부러 틀리게 바꾼 문서로 같은 확인을 돌려, 확인이 실패하는지도 본다. 한 사용자의 연결만
지우거나, 사용자, 선곡 기록, 읽은 위치를 함께 지우거나 바꾸거나, 테이블의 이름이 틀리거나, COMMIT이
빠지면 이 테스트가 빨개져야 하기 때문이다.

로컬에서 Spotify 연결을 쓰는 절은 설정값의 뜻, 암호화 키를 만드는 명령, 대시보드에 등록할 것을 옮겨
적지 않고 CONFIGURATION.md 3.7절과 INFRA.md 3.10절로 링크한다(D-20). 그래서 그 링크와 링크가
가리키는 절이 있는지, 로컬의 주소와 세 값의 이름과 점검 스크립트의 명령이 적혀 있는지를 본다.
"""

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass

import asyncpg
import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from app.core.ports import (
    DesignatedCandidate,
    EmbeddingCandidate,
    ReadingPosition,
    StreamingTrackRef,
)
from app.spotify.repository import SpotifyRepository
from tests.infra.test_readme_bundle_sql import (
    ALLOWLIST_SECTION,
    LOCAL_POSITION_SECTION,
    TRACK_A,
    anchor,
    headings,
    move_section_before,
    save_recommendation,
    sql_statements,
)
from tests.infra.test_readme_bundle_sql import DELETE_SECTION as SAMPLE_DELETE_SECTION
from tests.infra.test_readme_track_sql import EXAMPLE_ACCOUNT_ID
from tests.support.readme import (
    README,
    code_blocks,
    fetch,
    mutate,
    read_readme,
    run_blocks,
    section_lines,
    section_sql,
)
from tests.support.recommendation import (
    BOOK_A,
    M4,
    OTHER_ID,
    READER_ID,
    add_normal_users,
    save_normal_books,
    save_normal_tracks,
)
from tests.support.spotify import SPOTIFY_GRANTED_SCOPE, FakeTokenCipher
from tests.support.streaming import ID1

LOCAL_SPOTIFY_SECTION = "로컬에서 Spotify 연결 쓰기"
DELETE_CONNECTIONS_SECTION = "저장된 Spotify 연결 지우기"
# 저장된 연결을 지우는 절의 바로 뒤에 있어야 하는 절.
NOTES_SECTION = "알아 둘 것"

# 로컬에서 Spotify 연결을 쓰려면 `.env.local`에 넣는 세 값(docs/CONFIGURATION.md 3.7절). R2의 값도
# 들어 있는 scripts/prod_env.py의 PROD_REQUIRED_KEYS에서 읽지 않고 여기에 적는다.
SPOTIFY_SETTING_NAMES = (
    "SPOTIFY_CLIENT_ID",
    "SPOTIFY_CLIENT_SECRET",
    "SPOTIFY_TOKEN_ENCRYPTION_KEY",
)
# Spotify가 돌아올 주소로 받는 로컬의 프론트엔드 주소(ADR-074).
LOCAL_FRONTEND_URL = "http://127.0.0.1:5173"
CHECK_SCRIPT = "scripts/spotify_check.py"

# 로컬에서 Spotify 연결을 쓰는 절이 옮겨 적지 않고 가리키는 곳. (링크의 대상 문서, 앵커)이며, 대상
# 문서가 빈 문자열이면 README다.
LOCAL_SPOTIFY_LINKS = (
    ("docs/API.md", "413-spotify-연결"),
    ("docs/CONFIGURATION.md", "37-spotify-연결"),
    ("docs/INFRA.md", "310-spotify-연결-설정"),
    ("", "허용-목록에-사람-넣고-빼기"),
)
# 위 링크 가운데 둘이 가리키는 제목. 문서를 읽어 이 줄을 찾는다.
LINKED_HEADINGS = (
    ("docs/CONFIGURATION.md", "### 3.7 Spotify 연결"),
    ("docs/INFRA.md", "### 3.10 Spotify 연결 설정"),
)
INFRA_LINK = "(docs/INFRA.md#310-spotify-연결-설정)"

# 지우는 SQL을 실행하기 전과 뒤에 견주는 테이블. 행의 모든 열을 읽는다.
USERS = "SELECT * FROM users ORDER BY id"
RECOMMENDATIONS = "SELECT * FROM recommendations ORDER BY id"
READING_PROGRESS = "SELECT * FROM reading_progress ORDER BY user_id, book_id"
CONNECTIONS = "SELECT * FROM spotify_connections ORDER BY user_id"

# README의 지우는 절에서 연결을 지우는 문장. 변형은 이 문장을 바꾸거나 뒤에 문장을 더한다.
CONNECTIONS_DELETE = r"^DELETE FROM spotify_connections;$"
AFTER_CONNECTIONS_DELETE = r"^(DELETE FROM spotify_connections;)$"

type Row = tuple[object, ...]


# --- TC-6.9.3 저장된 Spotify 연결 지우기 -------------------------------------------------------


@dataclass(frozen=True)
class Snapshot:
    """지우는 SQL을 실행하기 전과 뒤에 견주는 데이터베이스의 행."""

    users: list[Row]
    recommendations: list[Row]
    reading_progress: list[Row]
    connections: list[Row]


async def snapshot(url: str) -> Snapshot:
    """fetch는 부를 때마다 새 연결을 연다. 그래서 지우는 SQL을 실행한 연결과 다른 연결로 읽는다."""
    return Snapshot(
        users=await fetch(url, USERS),
        recommendations=await fetch(url, RECOMMENDATIONS),
        reading_progress=await fetch(url, READING_PROGRESS),
        connections=await fetch(url, CONNECTIONS),
    )


async def save_connected_state(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """TC-6.9.3의 상태를 만든다.

    - "정상 상태"의 책과 곡, 사용자 reader와 other는 tests/support/recommendation.py의 도우미로
      저장한다. 이 파일에서 다시 만들지 않는다.
    - reader와 other의 Spotify 연결을 실제 저장소(SpotifyRepository)로 넣고 커밋한다. 암호문의
      자리에는 가짜 암호화(FakeTokenCipher)가 만든 enc(…)의 글자를 넣는다.
    - reader가 book_a의 s1에서 받은 후보 둘(지정 곡과 임베딩)의 선곡 기록을 실제 저장소
      (test_readme_bundle_sql.py의 save_recommendation)로 넣는다.
    - (reader, book_a)의 읽은 위치를 BooksRepository.save_position으로 넣고 커밋한다.
    """
    stored_books = await save_normal_books(session_factory)
    stored_tracks = await save_normal_tracks(session_factory)
    users = await add_normal_users(session_factory)
    assert users == {"reader": READER_ID, "other": OTHER_ID}

    cipher = FakeTokenCipher()
    async with session_factory() as session:
        repository = SpotifyRepository(session)
        for name, user_id in users.items():
            await repository.upsert_connection(
                user_id,
                refresh_token_encrypted=cipher.encrypt(f"refresh-{name}"),
                scope=SPOTIFY_GRANTED_SCOPE,
            )
        await session.commit()

    m4 = stored_books.model_ids[M4]
    s1 = stored_books.scene_ids["s1"]
    for candidate in (
        DesignatedCandidate(refs=(StreamingTrackRef("spotify", ID1),)),
        EmbeddingCandidate(
            track_id=TRACK_A, segment_id=stored_tracks.segment_ids["a1"], similarity=1.0
        ),
    ):
        await save_recommendation(
            session_factory,
            user_id=READER_ID,
            scene_id=s1,
            embedding_model_id=m4,
            candidate=candidate,
        )

    async with session_factory() as session:
        await BooksRepository(session).save_position(
            READER_ID, BOOK_A, ReadingPosition(chapter_no=1, first_sentence_idx=50)
        )
        await session.commit()


async def assert_connected_state(url: str, before: Snapshot) -> None:
    """전제: TC-6.9.3의 상태다. 넷 모두 비어 있지 않아야 "그대로다"가 빈 것끼리의 비교로 통과하지
    않는다.

    - 사용자는 reader와 other 둘이고, 두 사람 모두 연결이 있다(연결은 두 행).
    - 선곡 기록은 reader의 것 둘이고, 읽은 위치는 (reader, book_a) 하나다.
    """
    assert len(before.users) == 2
    assert len(before.connections) == 2
    assert len(before.recommendations) == 2
    assert len(before.reading_progress) == 1
    assert await fetch(url, "SELECT id FROM users ORDER BY id") == [(READER_ID,), (OTHER_ID,)]
    assert await fetch(url, "SELECT user_id FROM spotify_connections ORDER BY user_id") == [
        (READER_ID,),
        (OTHER_ID,),
    ]
    assert await fetch(url, "SELECT DISTINCT user_id FROM recommendations") == [(READER_ID,)]
    assert await fetch(url, "SELECT user_id, book_id FROM reading_progress") == [
        (READER_ID, BOOK_A)
    ]


async def check_delete_connections_section(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> None:
    """TC-6.9.3의 상태를 만든 뒤 "저장된 Spotify 연결 지우기" 절의 `sql` 블록을 실행하고 남은 것을
    본다.

    `spotify_connections`에는 행이 없어야 하고, `users`, `recommendations`, `reading_progress`의
    행은 실행하기 전과 행 하나하나의 모든 열이 같아야 한다. 어긋나면 AssertionError를, SQL이
    실패하면 asyncpg.PostgresError를, 절이나 `sql` 블록이 없으면 ValueError를 올린다.
    """
    blocks = section_sql(markdown, DELETE_CONNECTIONS_SECTION)
    await save_connected_state(session_factory)
    before = await snapshot(url)
    await assert_connected_state(url, before)

    assert await run_blocks(url, blocks) == []

    after = await snapshot(url)
    assert after.connections == []
    assert after.users == before.users
    assert after.recommendations == before.recommendations
    assert after.reading_progress == before.reading_progress


@pytest.mark.integration
async def test_readme_sql_deletes_every_spotify_connection_and_nothing_else(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.9.3."""
    await check_delete_connections_section(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            CONNECTIONS_DELETE,
            f"DELETE FROM spotify_connections WHERE user_id = '{READER_ID}';",
            AssertionError,
            id="reader-only",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            r"\1\nDELETE FROM users;",
            asyncpg.ForeignKeyViolationError,
            id="deletes-users",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            rf"\1\nDELETE FROM users WHERE id = '{OTHER_ID}';",
            AssertionError,
            id="deletes-the-user-without-records",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            r"\1\nUPDATE users SET display_name = '바뀐 이름';",
            AssertionError,
            id="changes-users-keeping-the-count",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            r"\1\nDELETE FROM recommendations;",
            AssertionError,
            id="deletes-recommendations",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            r"\1\nUPDATE recommendations SET similarity = 0.5 WHERE similarity IS NOT NULL;",
            AssertionError,
            id="changes-recommendations-keeping-the-count",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            r"\1\nDELETE FROM reading_progress;",
            AssertionError,
            id="deletes-reading-progress",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE,
            rf"\1\nDELETE FROM reading_progress;\n"
            rf"INSERT INTO reading_progress "
            rf"(user_id, book_id, chapter_no, first_sentence_idx, updated_at) "
            rf"VALUES ('{READER_ID}', '{BOOK_A}', 1, 0, now());",
            AssertionError,
            id="replaces-reading-progress-keeping-the-count",
        ),
        pytest.param(
            CONNECTIONS_DELETE,
            "DELETE FROM spotify_connection;",
            asyncpg.UndefinedTableError,
            id="wrong-table-name",
        ),
        pytest.param(r"^COMMIT;$", "", AssertionError, id="no-commit"),
    ],
)
async def test_delete_connections_check_fails_on_wrong_readme(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    pattern: str,
    replacement: str,
    error: type[Exception],
) -> None:
    """README가 스키마나 의도와 어긋나면 TC-6.9.3의 확인이 실패한다.

    reader의 연결만 지우면 other의 연결이 남는다. 사용자를 모두 지우려 하면 선곡 기록이 reader를
    가리켜 외래 키 위반으로 실패하고, 기록이 없는 other만 지우면 `users`가 달라진다. 선곡 기록이나
    읽은 위치를 지우면 그 테이블이 달라진다. 행의 수는 그대로 두고 값을 바꾸거나, 지운 뒤 다른 행을
    넣어도 행 하나하나를 견주므로 드러난다. 테이블의 이름이 틀리면 SQL이 실패하고, COMMIT이 빠지면
    연결을 닫을 때 되돌려져 다른 연결에서 행이 그대로 보인다.
    """
    markdown = mutate(read_readme(), DELETE_CONNECTIONS_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_delete_connections_section(clean_db, db_session_factory, markdown)


def renamed_delete_section(markdown: str) -> str:
    renamed = markdown.replace(
        f"### {DELETE_CONNECTIONS_SECTION}\n", f"### {DELETE_CONNECTIONS_SECTION} (바뀐 제목)\n"
    )
    assert renamed != markdown
    return renamed


def delete_section_without_sql_block(markdown: str) -> str:
    return mutate(markdown, DELETE_CONNECTIONS_SECTION, r"^```sql$", "```text")


@pytest.mark.integration
@pytest.mark.parametrize("change", [renamed_delete_section, delete_section_without_sql_block])
async def test_delete_connections_check_is_not_silently_skipped(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    change: object,
) -> None:
    """절의 제목이 바뀌거나 `sql` 블록이 없으면, 아무것도 실행하지 않고 통과하지 않고 실패한다."""
    assert callable(change)
    markdown = change(read_readme())
    assert isinstance(markdown, str)

    with pytest.raises(ValueError):
        await check_delete_connections_section(clean_db, db_session_factory, markdown)


# --- 저장된 Spotify 연결 지우기 절의 글 ---------------------------------------------------------


def following_heading(markdown: str, title: str) -> tuple[int, str] | None:
    """README의 제목들을 차례로 읽었을 때, 제목이 title인 절의 바로 다음의 같거나 높은 단계의
    제목. title의 제목이 정확히 하나가 아니면 AssertionError다."""
    order = headings(markdown)
    found = [index for index, (_, heading) in enumerate(order) if heading == title]
    assert len(found) == 1, (title, found)
    level = order[found[0]][0]
    return next((heading for heading in order[found[0] + 1 :] if heading[0] <= level), None)


def check_delete_connections_text(markdown: str) -> None:
    """README의 "저장된 Spotify 연결 지우기" 절이 자리와 글을 지키는지 본다. 어긋나면
    AssertionError다.

    - "예시 책과 예시 음악 지우기"의 바로 다음 절이고, 그 다음이 "알아 둘 것"이다.
    - `sql` 블록이 하나이고, 주석을 뺀 첫 문장이 BEGIN, 마지막 문장이 COMMIT이며, 그 사이의 문장은
      조건(WHERE) 없이 `spotify_connections`를 지우는 문장 하나뿐이다. run_blocks는 블록 하나를 한
      번에 보내 BEGIN이 없어도 위의 실행 결과가 같으므로 글자로 본다.
    - 한 문단 안에서 사용자, 선곡 기록, 읽은 위치가 지워지지 않는다고 안내한다.
    - 언제 실행하는지는 INFRA.md 3.10절과 D-69를 가리키고, 운영에서는 "운영의 허용 목록"처럼 SQL
      Editor에서 실행한다고 적는다.
    """
    level = next(
        heading[0] for heading in headings(markdown) if heading[1] == DELETE_CONNECTIONS_SECTION
    )
    assert following_heading(markdown, SAMPLE_DELETE_SECTION) == (
        level,
        DELETE_CONNECTIONS_SECTION,
    )
    assert following_heading(markdown, DELETE_CONNECTIONS_SECTION) == (level, NOTES_SECTION)

    blocks = section_sql(markdown, DELETE_CONNECTIONS_SECTION)
    assert len(blocks) == 1, blocks
    statements = sql_statements(blocks[0])
    assert statements[0] == "BEGIN", statements
    assert statements[-1] == "COMMIT", statements
    body = statements[1:-1]
    assert body == ["DELETE FROM spotify_connections"], body
    assert not re.search(r"\bWHERE\b", " ".join(body), flags=re.IGNORECASE), body

    lines = section_lines(markdown, DELETE_CONNECTIONS_SECTION)
    text = "\n".join(lines)
    assert any(
        "사용자" in line and "선곡 기록" in line and "읽은 위치" in line and "지워지지 않" in line
        for line in lines
    ), lines
    assert INFRA_LINK in text
    assert "D-69" in text
    assert "(#운영의-허용-목록)" in text
    assert "SQL Editor" in text


def test_delete_connections_section_deletes_only_spotify_connections_without_condition() -> None:
    """T6.9.2, D-69."""
    check_delete_connections_text(read_readme())


@pytest.mark.parametrize(
    ("pattern", "replacement"),
    [
        pytest.param(
            CONNECTIONS_DELETE,
            "DELETE FROM spotify_connections WHERE user_id IS NOT NULL;",
            id="with-where",
        ),
        pytest.param(
            AFTER_CONNECTIONS_DELETE, r"\1\nDELETE FROM login_sessions;", id="another-table"
        ),
        pytest.param(r"^BEGIN;\n", "", id="no-begin"),
        pytest.param(r"^COMMIT;$", "", id="no-commit"),
        pytest.param(r"^BEGIN;\n", "BEGIN;\n```\n\n```sql\n", id="split-into-two-blocks"),
        pytest.param(r"지워지지 않습니다", "지워집니다", id="no-notice-of-kept-rows"),
        pytest.param(r"\(docs/INFRA\.md#310-spotify-연결-설정\)", "(docs/INFRA.md)", id="no-infra"),
        pytest.param(r"D-69", "D-6", id="no-d-69"),
        pytest.param(r"\(#운영의-허용-목록\)", "", id="no-production-link"),
    ],
)
def test_delete_connections_text_check_fails_on_wrong_readme(
    pattern: str, replacement: str
) -> None:
    markdown = mutate(read_readme(), DELETE_CONNECTIONS_SECTION, pattern, replacement)

    with pytest.raises(AssertionError):
        check_delete_connections_text(markdown)


def test_delete_connections_check_fails_when_the_section_moves_before_the_sample_delete() -> None:
    markdown = read_readme()
    moved = move_section_before(markdown, DELETE_CONNECTIONS_SECTION, SAMPLE_DELETE_SECTION)
    assert moved != markdown

    with pytest.raises(AssertionError):
        check_delete_connections_text(moved)


# --- 로컬에서 Spotify 연결 쓰기 절 (T6.9.2) -----------------------------------------------------


def bash_lines(lines: Sequence[str]) -> list[str]:
    """줄들 안의 `bash` 블록의 줄. 앞뒤 공백을 떼고, 빈 줄과 셸의 주석 줄은 뺀다."""
    return [
        line.strip()
        for info, body in code_blocks(lines)
        if info == "bash"
        for line in body.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def check_local_spotify_section(markdown: str) -> None:
    """README의 "로컬에서 Spotify 연결 쓰기" 절이 자리와 내용을 지키는지 본다. 어긋나면
    AssertionError다.

    - "로컬에서 위치 알림 쓰기"의 바로 다음 절이다. 그래서 "허용 목록에 사람 넣고 빼기"보다 앞에
      있다.
    - 로컬의 주소 `http://127.0.0.1:5173`, `.env.local`, `FRONTEND_URL`, Spotify의 세 값의 이름이
      있다. `dotenv` 블록이 `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 둔다.
    - `bash` 블록에 점검 스크립트의 명령(`uv run python scripts/spotify_check.py`)이 인자 없이 한
      줄로 있고, 그 파일이 레포에 있다. 끝내는 방법(Ctrl+C)을 적는다.
    - compose로 띄우는 명령마다 `--env-file` 바로 뒤가 `.env.local`이다.
    - 계약, 설정값, 대시보드의 등록, 허용 목록을 옮겨 적지 않고 링크하며, 링크가 가리키는 제목이 그
      문서에 실제로 있다. 암호화 키를 만드는 명령(`Fernet.generate_key`)은 옮겨 적지 않는다.
    """
    level = next(
        heading[0] for heading in headings(markdown) if heading[1] == LOCAL_SPOTIFY_SECTION
    )
    assert following_heading(markdown, LOCAL_POSITION_SECTION) == (level, LOCAL_SPOTIFY_SECTION)
    order = [heading for _, heading in headings(markdown)]
    assert order.index(LOCAL_SPOTIFY_SECTION) < order.index(ALLOWLIST_SECTION)

    lines = section_lines(markdown, LOCAL_SPOTIFY_SECTION)
    text = "\n".join(lines)
    assert LOCAL_FRONTEND_URL in text
    assert ".env.local" in text
    assert "`FRONTEND_URL`" in text
    for name in SPOTIFY_SETTING_NAMES:
        assert f"`{name}`" in text, name
    frontend_lines = [
        line.strip()
        for info, body in code_blocks(lines)
        if info == "dotenv"
        for line in body.splitlines()
        if line.strip().startswith("FRONTEND_URL=")
    ]
    assert frontend_lines == [f"FRONTEND_URL={LOCAL_FRONTEND_URL}"], frontend_lines

    commands = bash_lines(lines)
    script_commands = [shlex.split(line) for line in commands if "spotify_check" in line]
    assert script_commands == [["uv", "run", "python", CHECK_SCRIPT]], script_commands
    assert (README.parent / CHECK_SCRIPT).is_file()
    assert "Ctrl+C" in text

    compose_commands = [line for line in commands if line.startswith("docker compose")]
    assert compose_commands, "compose로 띄우는 명령이 없습니다."
    for command in compose_commands:
        words = shlex.split(command)
        assert "--env-file" in words, command
        assert words[words.index("--env-file") + 1] == ".env.local", command

    assert "Fernet.generate_key" not in text

    for path, fragment in LOCAL_SPOTIFY_LINKS:
        link = f"({path}#{fragment})"
        assert link in text, link
        # 링크가 가리키는 제목이 그 문서에 실제로 있다.
        target = (README.parent / path).read_text(encoding="utf-8") if path else markdown
        assert fragment in {anchor(title) for _, title in headings(target)}, link
    for path, heading in LINKED_HEADINGS:
        assert heading in (README.parent / path).read_text(encoding="utf-8").splitlines(), heading


def test_local_spotify_section_follows_the_local_position_section_and_names_the_values() -> None:
    """T6.9.2."""
    check_local_spotify_section(read_readme())


@pytest.mark.parametrize(
    ("pattern", "replacement"),
    [
        pytest.param(r"http://127\.0\.0\.1:5173", "http://localhost:5173", id="localhost"),
        pytest.param(
            r"^(\s*)FRONTEND_URL=http://127\.0\.0\.1:5173$",
            r"\1FRONTEND_URL=http://localhost:5173",
            id="dotenv-localhost",
        ),
        pytest.param(r"`FRONTEND_URL`", "FRONTEND_URL", id="no-frontend-url-name"),
        *(
            pytest.param(rf"\b{name}\b", "SPOTIFY_VALUE", id=f"no-{name.lower()}")
            for name in SPOTIFY_SETTING_NAMES
        ),
        pytest.param(r"scripts/spotify_check\.py", "scripts/spotify_test.py", id="other-script"),
        pytest.param(r"(scripts/spotify_check\.py)$", r"\1 --prod", id="script-with-argument"),
        pytest.param(r"^\s*uv run python scripts/spotify_check\.py\n", "", id="no-script"),
        pytest.param(r"Ctrl\+C", "Ctrl+D", id="no-ctrl-c"),
        pytest.param(r" --env-file \.env\.local\b", "", id="no-env-file"),
        pytest.param(r"--env-file \.env\.local\b", "--env-file .env", id="other-env-file"),
        pytest.param(r"\(docs/API\.md#413-spotify-연결\)", "(docs/API.md)", id="no-api-link"),
        pytest.param(
            r"\(docs/CONFIGURATION\.md#37-spotify-연결\)",
            "(docs/CONFIGURATION.md#35-음원-저장소)",
            id="no-configuration-link",
        ),
        pytest.param(
            r"\(docs/INFRA\.md#310-spotify-연결-설정\)",
            "(docs/INFRA.md#310-spotify-연결)",
            id="infra-link-to-a-missing-heading",
        ),
        pytest.param(r"\(#허용-목록에-사람-넣고-빼기\)", "", id="no-allowlist-link"),
        pytest.param(
            r"^(\s*)(uv run python scripts/spotify_check\.py)$",
            r'\1uv run python -c "from cryptography.fernet import Fernet; '
            r'print(Fernet.generate_key().decode())"\n\1\2',
            id="copies-the-key-command",
        ),
    ],
)
def test_local_spotify_check_fails_on_wrong_readme(pattern: str, replacement: str) -> None:
    markdown = mutate(read_readme(), LOCAL_SPOTIFY_SECTION, pattern, replacement)

    with pytest.raises(AssertionError):
        check_local_spotify_section(markdown)


def test_local_spotify_check_fails_when_the_section_moves_after_the_allowlist() -> None:
    markdown = read_readme()
    order = headings(markdown)
    following_allowlist = order[order.index((3, ALLOWLIST_SECTION)) + 1][1]
    moved = move_section_before(markdown, LOCAL_SPOTIFY_SECTION, following_allowlist)
    assert moved != markdown

    with pytest.raises(AssertionError):
        check_local_spotify_section(moved)


def test_renamed_local_spotify_section_is_not_silently_skipped() -> None:
    """제목이 바뀌면 절을 찾지 못해 실패한다. 이 절에는 `sql` 블록이 없으므로 section_lines로
    본다."""
    markdown = read_readme()
    renamed = markdown.replace(
        f"### {LOCAL_SPOTIFY_SECTION}\n", f"### {LOCAL_SPOTIFY_SECTION} (바뀐 제목)\n"
    )
    assert renamed != markdown

    with pytest.raises(ValueError):
        section_lines(renamed, LOCAL_SPOTIFY_SECTION)


# --- README에 Fernet의 키나 암호문처럼 보이는 값이 없는지 --------------------------------------

# Fernet의 키는 32바이트를 base64url로 적은 44자(43자 뒤에 `=`)이고, 암호문은 `gAAAA`로 시작하는 긴
# base64url이다(docs/CONFIGURATION.md 3.7절). README에는 이런 값을 예시로도 적지 않는다(E6 S6.9).
# 글자의 범위는 ASCII로 적는다. \w는 한글도 받아, 한글 링크의 앵커를 base64url로 잘못 읽는다.
FERNET_KEY = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{43}=(?![A-Za-z0-9_\-=])")
FERNET_TOKEN = re.compile(r"gAAAA[A-Za-z0-9_\-]{20,}=*")


def fernet_looking_values(markdown: str) -> list[str]:
    """Fernet의 키처럼 보이는 값과 암호문처럼 보이는 값. 키를 먼저, 암호문을 뒤에 적힌 순서대로."""
    return FERNET_KEY.findall(markdown) + FERNET_TOKEN.findall(markdown)


def test_readme_has_no_value_shaped_like_a_fernet_key_or_token() -> None:
    assert fernet_looking_values(read_readme()) == []


def test_fernet_detector_finds_them() -> None:
    # 위 테스트의 빈 목록이 검출기가 아무것도 찾지 못하기 때문이 아님을 확인한다. 실제 키처럼 보이는
    # 글자를 이 파일에 적지 않으려고, 키와 암호문은 실행할 때 만든다.
    key = Fernet.generate_key().decode()
    token = Fernet(key.encode()).encrypt(b"refresh-1").decode()
    markdown = "\n".join(
        [
            f"SPOTIFY_TOKEN_ENCRYPTION_KEY={key}",
            f"refresh_token_encrypted: {token}",
            "SPOTIFY_TOKEN_ENCRYPTION_KEY=<CONFIGURATION.md 3.7절의 명령으로 만든 키>",
            "암호문은 `gAAAA`로 시작합니다.",
            f"SPOTIFY_CLIENT_ID={EXAMPLE_ACCOUNT_ID}",
            "[CONFIGURATION.md](docs/CONFIGURATION.md#37-spotify-연결)",
        ]
    )

    assert fernet_looking_values(markdown) == [key, token]
