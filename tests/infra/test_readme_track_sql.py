"""README의 곡을 검색에서 빼고 되돌리는 SQL과 곡을 지우는 SQL이 마이그레이션한 스키마에서 도는지
본다.

docs/backlog/epic-5/testcase.md의 TC-5.8.1과 TC-5.8.2를 확인하고, README의 음원 저장소에 관한 내용
가운데 단언할 수 있는 것(실제 계정 ID나 토큰처럼 보이는 값이 없는지, 로컬과 운영에 R2의 네 값을 넣는
곳이 적혀 있는지)을 본다.

README의 SQL은 사람이 운영에서도 그대로 실행한다. 그래서 테스트는 SQL을 자기 안에 옮겨 적지 않고,
README의 절을 제목으로 찾아 그 `sql` 블록을 적힌 그대로, 적힌 순서대로 실행한다(E5 S5.8 "못 박을
것"). 절을 찾고 블록을 뽑아 실행하는 규칙은 tests/support/readme.py에 있다. README가 예로 든 곡의
ID는 테스트에 적지 않고 README의 SQL에서 읽어 내어, 그 ID의 곡을 저장한다.

README를 일부러 틀리게 바꾼 문서로 같은 확인을 돌려, 확인이 실패하는지도 본다. 컬럼의 이름이 틀렸을
때, 다른 곡까지 바꿀 때, 버전을 지울 때, 되돌리는 SQL이 없을 때, 딸린 테이블을 하나씩 지울 때처럼
README가 스키마나 의도와 어긋나면 이 테스트가 빨개져야 하기 때문이다.

곡의 행을 곡 ID별로 읽는 도구(track_rows, save_tracks)는 예시 음악을 지우는 SQL의 테스트
(test_readme_bundle_sql.py, TC-5.8.3)도 쓴다.
"""

import re
import shlex
from collections.abc import Sequence
from dataclasses import replace

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.admin.music_validation import TRACK_ID_PATTERN
from scripts.prod_env import PROD_REQUIRED_KEYS
from tests.support.music import save_tracks_and_commit, sized_tracks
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

EXCLUDE_SECTION = "곡을 검색에서 빼고 되돌리기"
DELETE_SECTION = "곡 지우기"
LOCAL_AUDIO_SECTION = "로컬에서 음원 기능 쓰기"
PROD_ENV_SECTION = "운영의 환경변수 값을 바꾸기"

# 로컬에서 음원 기능을 쓰려면 `.env.local`에 넣는 R2의 네 값(docs/CONFIGURATION.md 3.5절).
R2_SETTING_NAMES = ("R2_ACCOUNT_ID", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")

KEPT_TRACK_ID = "keep_me"

# 곡 하나를 저장하면 행이 생기는 네 테이블. 행마다 맨 앞에 그 행이 속한 곡의 ID를 붙여 읽는다.
# 벡터는 asyncpg가 읽을 수 있도록 글자로 바꾸어 읽는다.
TRACK_ROWS = {
    "tracks": "SELECT t.id, t.* FROM tracks t ORDER BY t.id",
    "track_versions": (
        "SELECT v.track_id, v.* FROM track_versions v ORDER BY v.track_id, v.version_no"
    ),
    "track_segments": (
        "SELECT v.track_id, s.* FROM track_segments s "
        "JOIN track_versions v ON v.id = s.track_version_id "
        "ORDER BY v.track_id, v.version_no, s.external_id"
    ),
    "segment_embeddings": (
        "SELECT v.track_id, e.segment_id, e.embedding_model_id, e.embedding::text "
        "FROM segment_embeddings e JOIN track_segments s ON s.id = e.segment_id "
        "JOIN track_versions v ON v.id = s.track_version_id "
        "ORDER BY v.track_id, v.version_no, s.external_id, e.embedding_model_id"
    ),
}
# 곡이 검색에서 빠졌는지와, 그 값을 뺀 tracks의 행. 빼고 되돌리는 SQL이 is_excluded만 바꾸는지 본다.
EXCLUDED = "SELECT id, is_excluded FROM tracks ORDER BY id"
TRACKS_BUT_EXCLUDED = "SELECT id, (to_jsonb(t) - 'is_excluded')::text FROM tracks t ORDER BY id"
MODELS = "SELECT id, name, dim, created_at FROM embedding_models ORDER BY name"

# SQL의 작은따옴표로 적은 값과 주석.
QUOTED = re.compile(r"'([^']*)'")
SQL_COMMENT = re.compile(r"--[^\n]*")

type Row = tuple[object, ...]
type TrackRows = dict[str, dict[str, list[Row]]]  # 테이블 → 곡의 ID → 행


async def track_rows(url: str) -> TrackRows:
    """네 테이블의 행을 곡의 ID별로 모은다. 행이 없는 곡은 그 테이블의 키에 없다."""
    result: TrackRows = {}
    for table, sql in TRACK_ROWS.items():
        by_track: dict[str, list[Row]] = {}
        for row in await fetch(url, sql):
            by_track.setdefault(str(row[0]), []).append(row[1:])
        result[table] = by_track
    return result


async def excluded(url: str) -> dict[str, object]:
    return {str(track_id): flag for track_id, flag in await fetch(url, EXCLUDED)}


async def save_tracks(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    removed: tuple[str, str],
    kept: tuple[str, str],
) -> None:
    """지울(뺄) 곡과 남길 곡을 MusicRepository로 저장하고 커밋한다.

    removed와 kept는 (곡 ID, 벡터의 모델 이름)이다. 벡터는 512차원이다. 지울 곡은 운영에서처럼 두 번
    올려 버전을 둘 만든다(TC-5.4.12). 옛 버전도 지워지거나 그대로 남아야 한다. 음원 키는
    audio/<곡 ID>.mp3다.
    """
    (removed_track,) = sized_tracks(track_count=1, segment_count=3, model=(removed[1], 512))
    (kept_track,) = sized_tracks(track_count=1, segment_count=2, model=(kept[1], 512))
    removed_track = replace(removed_track, id=removed[0], storage_key=f"audio/{removed[0]}.mp3")
    kept_track = replace(kept_track, id=kept[0], storage_key=f"audio/{kept[0]}.mp3")
    await save_tracks_and_commit(session_factory, [removed_track, kept_track])
    await save_tracks_and_commit(session_factory, [removed_track])


def assert_both_tracks_are_stored(rows: TrackRows, track_id: str, kept_id: str) -> None:
    """전제: 두 곡 모두 네 테이블에 행이 있고, 지울 곡은 버전이 둘이다.

    그래야 "하나도 없다"나 "그대로다"가 빈 검사로 통과하지 않는다.
    """
    for table in TRACK_ROWS:
        assert set(rows[table]) == {track_id, kept_id}, table
    assert len(rows["track_versions"][track_id]) == 2


def example_track_id(blocks: Sequence[str]) -> str:
    """절의 `sql` 블록들이 예로 든 곡의 ID.

    주석을 뺀 SQL에 작은따옴표로 적은 값이 그것 하나여야 한다.
    """
    literals = {
        literal for block in blocks for literal in QUOTED.findall(SQL_COMMENT.sub("", block))
    }
    assert len(literals) == 1, literals
    (track_id,) = literals
    assert TRACK_ID_PATTERN.fullmatch(track_id), track_id
    assert track_id != KEPT_TRACK_ID
    return track_id


# --- TC-5.8.1 곡을 검색에서 빼고 되돌리기 -----------------------------------------------------


async def check_exclude_section(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> str:
    """README의 "곡을 검색에서 빼고 되돌리기" 절을 블록마다 실행하며 곡의 행을 본다.

    블록은 빼는 블록과 되돌리는 블록, 이 순서의 둘이다. 합격하면 예로 든 곡의 ID를 돌려준다.
    어긋나면 AssertionError를, SQL이 실패하면 asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, EXCLUDE_SECTION)
    assert len(blocks) == 2, "빼는 블록과 되돌리는 블록, 둘이어야 합니다."
    exclude_block, restore_block = blocks
    track_id = example_track_id(blocks)
    await save_tracks(
        session_factory, removed=(track_id, "muq-mulan"), kept=(KEPT_TRACK_ID, "muq-mulan")
    )
    before = await track_rows(url)
    before_but_excluded = await fetch(url, TRACKS_BUT_EXCLUDED)
    assert_both_tracks_are_stored(before, track_id, KEPT_TRACK_ID)
    assert await excluded(url) == {track_id: False, KEPT_TRACK_ID: False}

    assert await run_blocks(url, [exclude_block]) == []

    # 뺀 뒤에는 그 곡의 is_excluded만 true다. tracks의 다른 값과 다른 곡, 버전, 구간, 벡터는
    # 그대로다.
    assert await excluded(url) == {track_id: True, KEPT_TRACK_ID: False}
    assert await fetch(url, TRACKS_BUT_EXCLUDED) == before_but_excluded
    after_exclude = await track_rows(url)
    for table in TRACK_ROWS:
        if table != "tracks":
            assert after_exclude[table] == before[table], table

    assert await run_blocks(url, [restore_block]) == []

    # 되돌린 뒤에는 처음과 같다.
    assert await excluded(url) == {track_id: False, KEPT_TRACK_ID: False}
    assert await track_rows(url) == before
    return track_id


@pytest.mark.integration
async def test_readme_exclude_sql_flips_only_is_excluded_of_the_example_track(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.8.1."""
    await check_exclude_section(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            r"\bis_excluded\b", "is_hidden", asyncpg.UndefinedColumnError, id="wrong-column-name"
        ),
        pytest.param(
            r"\bUPDATE tracks\b", "UPDATE track", asyncpg.UndefinedTableError, id="wrong-table-name"
        ),
        pytest.param(
            r"^(UPDATE tracks SET is_excluded = true)\b.*$",
            r"\1;",
            AssertionError,
            id="exclude-changes-other-tracks",
        ),
        pytest.param(
            r"^(UPDATE tracks SET is_excluded = true\b.*)$",
            r"\1\nDELETE FROM track_versions WHERE NOT is_current;",
            AssertionError,
            id="exclude-deletes-old-versions",
        ),
        pytest.param(
            r"\bSET is_excluded = true\b",
            "SET is_excluded = true, updated_at = now()",
            AssertionError,
            id="exclude-changes-another-column",
        ),
        pytest.param(
            r"^UPDATE tracks SET is_excluded = false\b.*$",
            "SELECT 1;",
            AssertionError,
            id="restore-does-nothing",
        ),
        pytest.param(
            r"\n```sql\n[^`]*\bis_excluded = false\b[^`]*```",
            "",
            AssertionError,
            id="no-restore-block",
        ),
    ],
)
async def test_exclude_check_fails_on_wrong_readme(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    pattern: str,
    replacement: str,
    error: type[Exception],
) -> None:
    """README가 스키마나 의도와 어긋나면 TC-5.8.1의 확인이 실패한다."""
    markdown = mutate(read_readme(), EXCLUDE_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_exclude_section(clean_db, db_session_factory, markdown)


# --- TC-5.8.2 곡 지우기 -----------------------------------------------------------------------


async def check_delete_section(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> str:
    """두 곡을 저장한 뒤 README의 "곡 지우기" 절의 `sql` 블록을 실행하고 남은 것을 본다.

    합격하면 예로 든 곡의 ID를 돌려준다. 어긋나면 AssertionError를, SQL이 실패하면
    asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, DELETE_SECTION)
    track_id = example_track_id(blocks)
    await save_tracks(
        session_factory, removed=(track_id, "muq-mulan"), kept=(KEPT_TRACK_ID, "muq-mulan")
    )
    before = await track_rows(url)
    models_before = await fetch(url, MODELS)
    assert_both_tracks_are_stored(before, track_id, KEPT_TRACK_ID)

    assert await run_blocks(url, blocks) == []

    after = await track_rows(url)
    for table in TRACK_ROWS:
        # 예로 든 곡의 행은 하나도 없고, 남길 곡의 행은 그대로다.
        assert after[table] == {KEPT_TRACK_ID: before[table][KEPT_TRACK_ID]}, table
        # 어느 곡에도 잇지 못하는 행도 남지 않는다.
        assert await fetch(url, f"SELECT count(*) FROM {table}") == [
            (len(before[table][KEPT_TRACK_ID]),)
        ], table
    # 임베딩 모델은 그대로다.
    assert await fetch(url, MODELS) == models_before
    return track_id


@pytest.mark.integration
async def test_readme_delete_track_sql_removes_only_the_example_track_with_its_rows(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-5.8.2."""
    await check_delete_section(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            r"\bFROM tracks\b", "FROM track", asyncpg.UndefinedTableError, id="wrong-table-name"
        ),
        pytest.param(
            r"^(DELETE FROM tracks WHERE id = ('[^']*');)$",
            r"DELETE FROM track_segments WHERE track_id = \2;\n\1",
            asyncpg.UndefinedColumnError,
            id="deletes-dependent-tables-one-by-one",
        ),
        pytest.param(
            r"^DELETE FROM tracks\b.*$", "DELETE FROM tracks;", AssertionError, id="no-condition"
        ),
        pytest.param(
            r"^DELETE FROM tracks WHERE id\b",
            "DELETE FROM track_versions WHERE track_id",
            AssertionError,
            id="tracks-row-remains",
        ),
        pytest.param(
            r"^DELETE FROM tracks (WHERE id\b.*)$",
            r"UPDATE tracks SET title = title \1",
            AssertionError,
            id="nothing-is-deleted",
        ),
    ],
)
async def test_delete_track_check_fails_on_wrong_readme(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    pattern: str,
    replacement: str,
    error: type[Exception],
) -> None:
    """README가 스키마나 의도와 어긋나면 TC-5.8.2의 확인이 실패한다."""
    markdown = mutate(read_readme(), DELETE_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_delete_section(clean_db, db_session_factory, markdown)


def test_readme_delete_track_sql_deletes_from_tracks_only() -> None:
    """곡을 지우는 문장은 tracks의 행만 지운다. 딸린 테이블은 ON DELETE CASCADE로 지워진다(ADR-060).

    딸린 테이블을 하나씩 바르게 지우는 문장을 더해도 결과가 같아 위의 확인으로는 드러나지 않으므로,
    지우는 테이블을 따로 본다.
    """
    sql = "\n".join(section_sql(read_readme(), DELETE_SECTION))
    statements = re.findall(r"\bDELETE\s+FROM\s+(\w+)", sql, flags=re.IGNORECASE)

    assert statements == ["tracks"]


def test_both_track_sections_use_the_same_example_track() -> None:
    # TC-5.8.2는 TC-5.8.1과 같은 두 곡을 저장한다. 두 절이 같은 곡을 예로 든다.
    markdown = read_readme()

    assert example_track_id(section_sql(markdown, EXCLUDE_SECTION)) == example_track_id(
        section_sql(markdown, DELETE_SECTION)
    )


def rclone_commands(lines: Sequence[str]) -> list[list[str]]:
    """줄들 안의 `bash` 블록에서 rclone을 부르는 명령. 셸의 주석 줄은 뺀다."""
    return [
        shlex.split(line)
        for info, body in code_blocks(lines)
        if info == "bash"
        for line in body.splitlines()
        if line.strip().startswith("rclone")
    ]


def test_delete_track_section_tells_how_to_delete_the_audio_file() -> None:
    """곡을 지워도 저장소의 음원은 남는다. 그 절에 음원을 지우는 방법이 적혀 있다(E5 S5.8)."""
    lines = section_lines(read_readme(), DELETE_SECTION)
    text = "\n".join(lines)

    assert "rclone" in text or "Cloudflare 콘솔" in text
    assert "audio/" in text
    # rclone을 적었다면 파일 하나만 지운다. `rclone delete`나 `purge`는 경로 아래를 모두 지운다.
    for words in rclone_commands(lines):
        assert words[1] == "deletefile", words
        assert re.fullmatch(r"\w+:[a-z0-9-]+/audio/[a-z0-9_.-]+", words[2]), words


def test_delete_track_section_tells_that_a_recorded_track_is_excluded_instead() -> None:
    """선곡 기록이 가리키는 곡은 지워지지 않는다(ADR-071). 그 절은 그런 곡을 지우지 않고 검색에서
    빼기로 다룬다고 안내하며, 이유는 옮겨 적지 않고 ADR-071로 링크한다(E6 S6.5, TC-6.5.2).

    그 SQL이 실제로 실패하는지는 test_readme_bundle_sql.py의 TC-6.5.2가 본다.
    """
    lines = section_lines(read_readme(), DELETE_SECTION)
    text = "\n".join(lines)

    assert "선곡 기록" in text
    assert "(#곡을-검색에서-빼고-되돌리기)" in text
    # 안내는 한 문단 안에서 선곡 기록, 검색에서 빼는 절, ADR-071을 함께 말한다.
    assert any(
        "선곡 기록" in line
        and "(#곡을-검색에서-빼고-되돌리기)" in line
        and "(docs/ADR.md#adr-071-" in line
        for line in lines
    ), lines


# --- README에 실제 값이 없는지 ----------------------------------------------------------------

# Cloudflare의 계정 ID와 R2 토큰의 액세스 키 ID는 32자리, 비밀값은 64자리의 16진수다. README에는
# 예시 값만 쓴다(E5 "못 박을 것").
EXAMPLE_ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
LONG_HEX = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{32,}(?![0-9A-Fa-f])")


def long_hex_values(markdown: str) -> list[str]:
    """32자리 이상 이어진 16진수 가운데 예시 계정 ID가 아닌 것."""
    return [value for value in LONG_HEX.findall(markdown) if value != EXAMPLE_ACCOUNT_ID]


def test_readme_has_no_hex_value_shaped_like_an_account_id_or_token() -> None:
    assert long_hex_values(read_readme()) == []


def test_long_hex_detector_finds_them() -> None:
    # 위 테스트의 빈 목록이 검출기가 아무것도 찾지 못하기 때문이 아님을 확인한다. 예시가 아닌 계정
    # ID 꼴의 값은 누가 봐도 지어낸 값으로 만든다. 실제 계정 ID처럼 보이는 값을 레포에 적지
    # 않는다(1차 리뷰 SEC-1).
    fake_account_id = "ab" * 16
    markdown = "\n".join(
        [
            f"R2_ACCOUNT_ID={fake_account_id}",
            "R2_SECRET_ACCESS_KEY=" + "A1" * 32,
            f"R2_ACCOUNT_ID={EXAMPLE_ACCOUNT_ID}",
            "16자리 0123456789abcdef",
            "16진수가 아닌 글자로 끊긴 값 0123456789abcdefg123456789abcdef",
        ]
    )

    assert long_hex_values(markdown) == [fake_account_id, "A1" * 32]


# --- R2의 네 값을 넣는 곳 ---------------------------------------------------------------------


def test_local_audio_section_names_the_r2_values_and_passes_them_to_compose() -> None:
    """로컬에서 음원 기능을 쓰려면 .env.local에 R2의 네 값을 넣고 compose에 그 파일을 넘긴다."""
    lines = section_lines(read_readme(), LOCAL_AUDIO_SECTION)
    text = "\n".join(lines)
    commands = [
        line.strip()
        for info, body in code_blocks(lines)
        if info == "bash"
        for line in body.splitlines()
        if line.strip().startswith("docker compose")
    ]

    for key in R2_SETTING_NAMES:
        assert f"`{key}`" in text, key
    assert ".env.local" in text
    assert commands, "compose로 띄우는 명령이 없습니다."
    for command in commands:
        words = shlex.split(command)
        assert "--env-file" in words, command
        assert words[words.index("--env-file") + 1] == ".env.local"


def test_prod_env_section_points_to_where_the_r2_values_are_required() -> None:
    """scripts/prod_env.py가 .env.prod에 반드시 있어야 한다고 검사하는 R2의 네 값이다.

    README는 그 목록을 옮겨 적지 않고 CONFIGURATION.md 4.2절로 링크한다. 한 정보는 한 문서에만
    적기 때문이다(D-20). 그래서 README의 절이 그 절을 가리키는지와, 그 절이 네 값을 필수 값으로
    적었는지를 본다.
    """
    text = "\n".join(section_lines(read_readme(), PROD_ENV_SECTION))
    configuration = (README.parent / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    [required_line] = [
        line
        for line in section_lines(configuration, "4.2 `.env.prod` 파일의 예시")
        if line.startswith("- 필수 값(")
    ]

    assert "(docs/CONFIGURATION.md#42-envprod-파일의-예시)" in text
    for key in PROD_REQUIRED_KEYS:
        assert f"`{key}`" in required_line, key
