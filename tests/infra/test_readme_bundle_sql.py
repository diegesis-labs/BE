"""README의 임베딩 모델 SQL과 예시 책과 예시 음악을 지우는 SQL이 마이그레이션한 스키마에서 도는지
본다.

docs/backlog/epic-3/testcase.md의 TC-3.7.1과 TC-3.7.2, docs/backlog/epic-5/testcase.md의 TC-5.8.3을
확인하고, README의 "예시 묶음 만들고 올리기" 절에서 단언할 수 있는 것을 본다. TC-3.7.2와 TC-5.8.3은
같은 절("예시 책과 예시 음악 지우기")을 한 번에 확인한다. 예시 책과 예시 곡을 함께 저장한 뒤 그 절을
실행하기 때문이다.

README의 SQL은 사람이 운영에서도 그대로 실행한다. 그래서 테스트는 SQL을 자기 안에 옮겨 적지 않고,
README의 절을 제목으로 찾아 그 `sql` 블록을 적힌 그대로, 적힌 순서대로 실행한다(E3 S3.7 "못 박을
것"). 절을 찾고 블록을 뽑아 실행하는 규칙은 tests/support/readme.py에 있다.

README를 일부러 틀리게 바꾼 문서로 같은 확인을 돌려, 확인이 실패하는지도 본다. 테이블의 이름이
틀렸을 때, 모델을 책이나 곡보다 먼저 지울 때, 책이나 곡을 지우는 문장에 조건이 없을 때처럼 README가
스키마나 의도와 어긋나면 이 테스트가 빨개져야 하기 때문이다.
"""

import re
import shlex
from dataclasses import replace
from itertools import pairwise

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from scripts import make_sample_bundles, make_sample_music_bundle
from tests.infra.test_readme_track_sql import TRACK_ROWS, save_tracks, track_rows
from tests.support.bundles import normal_book_to_store
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.readme import (
    code_blocks,
    fetch,
    mutate,
    read_readme,
    run_blocks,
    section_lines,
    section_sql,
)

MODEL_SECTION = "임베딩 모델 넣고 빼기"
DELETE_SECTION = "예시 책과 예시 음악 지우기"
SAMPLE_SECTION = "예시 묶음 만들고 올리기"

SEEDED_NAMES = {name for name, _ in SEEDED_EMBEDDING_MODELS}
SAMPLE_BOOK_IDS = ("unsu-joeun-nal", "bombom", "memilkkot")
KEPT_BOOK_ID = "keep-me"
# 예시 곡(D-65)과 남길 곡. 예시 곡의 벡터는 test-random, 남길 곡의 벡터는 muq-mulan이다.
SAMPLE_TRACK_ID = "sample_moonlight_sonata"
KEPT_TRACK_ID = "keep_me"

MODELS = "SELECT id, name, dim, created_at FROM embedding_models ORDER BY name"

# 책 한 권을 저장하면 행이 생기는 다섯 테이블. 행마다 맨 앞에 그 행이 속한 책의 ID를 붙여 읽는다.
# 벡터는 asyncpg가 읽을 수 있도록 글자로 바꾸어 읽는다.
BOOK_ROWS = {
    "books": "SELECT b.id, b.* FROM books b ORDER BY b.id",
    "book_versions": "SELECT v.book_id, v.* FROM book_versions v ORDER BY v.book_id, v.version_no",
    "chapters": (
        "SELECT v.book_id, c.* FROM chapters c JOIN book_versions v ON v.id = c.book_version_id "
        "ORDER BY v.book_id, v.version_no, c.chapter_no"
    ),
    "scenes": (
        "SELECT v.book_id, s.* FROM scenes s JOIN book_versions v ON v.id = s.book_version_id "
        "ORDER BY v.book_id, v.version_no, s.external_id"
    ),
    "scene_embeddings": (
        "SELECT v.book_id, e.scene_id, e.embedding_model_id, e.embedding::text "
        "FROM scene_embeddings e JOIN scenes s ON s.id = e.scene_id "
        "JOIN book_versions v ON v.id = s.book_version_id "
        "ORDER BY v.book_id, v.version_no, s.external_id, e.embedding_model_id"
    ),
}

type Row = tuple[object, ...]
type BookRows = dict[str, dict[str, list[Row]]]  # 테이블 → 책의 ID → 행


# --- TC-3.7.1 임베딩 모델 넣고 빼기 ------------------------------------------------------------


async def check_model_section(url: str, markdown: str) -> tuple[str, int]:
    """README의 "임베딩 모델 넣고 빼기" 절을 블록마다 실행하며 `embedding_models`를 본다.

    합격하면 README가 예로 든 모델의 (이름, 차원)을 돌려준다. 그 모델은 넣기 전과 넣은 뒤의
    차이로 알아낸다. 어긋나면 AssertionError를, SQL이 실패하면 asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, MODEL_SECTION)
    before = await fetch(url, MODELS)
    assert {(row[1], row[2]) for row in before} == set(SEEDED_EMBEDDING_MODELS)

    snapshots = [before]
    for block in blocks:
        assert await run_blocks(url, [block]) == []
        snapshots.append(await fetch(url, MODELS))

    # 처음부터 있는 두 모델은 어느 블록의 뒤에도 그대로다. 번호, 차원, 만든 시각까지 같다.
    for snapshot in snapshots:
        assert [row for row in snapshot if row[1] in SEEDED_NAMES] == before

    # 한 블록이 모델 하나를 넣고, 그 뒤의 한 블록이 그 모델을 뺀다. 나머지 블록은 바꾸지 않는다.
    changes = [
        (index, set(after) - set(previous), set(previous) - set(after))
        for index, (previous, after) in enumerate(pairwise(snapshots))
    ]
    changed = [change for change in changes if change[1] or change[2]]
    assert len(changed) == 2, changed
    (insert_at, inserted, removed_by_insert), (delete_at, inserted_by_delete, deleted) = changed
    assert insert_at < delete_at
    assert len(inserted) == 1
    assert removed_by_insert == set()
    assert inserted_by_delete == set()
    assert deleted == inserted
    ((_, name, dim, _),) = inserted
    assert isinstance(name, str)
    assert isinstance(dim, int)
    # 넣은 모델은 README의 그 블록에 적힌 이름과 차원이다.
    assert f"'{name}'" in blocks[insert_at]
    assert str(dim) in blocks[insert_at]
    assert snapshots[-1] == before
    return name, dim


@pytest.mark.integration
async def test_readme_embedding_model_sql_inserts_and_removes_only_the_example_model(
    clean_db: str,
) -> None:
    """TC-3.7.1."""
    name, dim = await check_model_section(clean_db, read_readme())

    assert name not in SEEDED_NAMES
    assert dim > 0


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            r"\bembedding_models\b",
            "embedding_model_list",
            asyncpg.UndefinedTableError,
            id="wrong-table-name",
        ),
        pytest.param(
            r"^(INSERT INTO embedding_models\b)",
            r"UPDATE embedding_models SET dim = 256 WHERE name = 'muq-mulan';\n\1",
            AssertionError,
            id="insert-changes-muq-mulan",
        ),
        pytest.param(
            r"^(INSERT INTO embedding_models\b)",
            r"DELETE FROM embedding_models WHERE name = 'test-random';\n\1",
            AssertionError,
            id="insert-removes-test-random",
        ),
        pytest.param(
            r"^DELETE FROM embedding_models\b.*$",
            "SELECT 1;",
            AssertionError,
            id="no-delete",
        ),
    ],
)
async def test_model_check_fails_on_wrong_readme(
    clean_db: str, pattern: str, replacement: str, error: type[Exception]
) -> None:
    """README가 스키마나 의도와 어긋나면 TC-3.7.1의 확인이 실패한다."""
    markdown = mutate(read_readme(), MODEL_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_model_section(clean_db, markdown)


# --- TC-3.7.2, TC-5.8.3 예시 책과 예시 음악 지우기 ----------------------------------------------


async def save_books(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """예시 책 세 권(test-random의 벡터)과 남길 책(muq-mulan의 벡터)을 저장하고 커밋한다.

    예시 책 한 권은 운영에서처럼 두 번 올려 버전을 둘 만든다(TC-3.6.6). 옛 버전도 지워져야 한다.
    """
    sample = normal_book_to_store(models=(("test-random", 512),))
    kept = normal_book_to_store(models=(("muq-mulan", 512),))
    async with session_factory() as session:
        repository = BooksRepository(session)
        for book_id in (*SAMPLE_BOOK_IDS, SAMPLE_BOOK_IDS[0]):
            await repository.save_book_version(replace(sample, id=book_id))
        await repository.save_book_version(replace(kept, id=KEPT_BOOK_ID))
        await session.commit()


async def book_rows(url: str) -> BookRows:
    """다섯 테이블의 행을 책의 ID별로 모은다. 행이 없는 책은 그 테이블의 키에 없다."""
    result: BookRows = {}
    for table, sql in BOOK_ROWS.items():
        by_book: dict[str, list[Row]] = {}
        for row in await fetch(url, sql):
            by_book.setdefault(str(row[0]), []).append(row[1:])
        result[table] = by_book
    return result


async def check_delete_section(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> None:
    """책 네 권과 곡 둘을 저장한 뒤 "예시 책과 예시 음악 지우기" 절의 `sql` 블록을 실행하고 남은
    것을 본다.

    예시 책 세 권과 예시 곡은 test-random의 벡터를, 남길 책과 곡은 muq-mulan의 벡터를 가진다. 예시
    곡은 버전이 둘이다. 어긋나면 AssertionError를, SQL이 실패하면 asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, DELETE_SECTION)
    await save_books(session_factory)
    await save_tracks(
        session_factory,
        removed=(SAMPLE_TRACK_ID, "test-random"),
        kept=(KEPT_TRACK_ID, "muq-mulan"),
    )
    before = await book_rows(url)
    tracks_before = await track_rows(url)
    models_before = await fetch(url, MODELS)
    # 전제: 책 네 권 모두 다섯 테이블에, 곡 둘 모두 네 테이블에 행이 있고, 예시 곡은 버전이 둘이다.
    # 그래야 "하나도 없다"가 빈 검사로 통과하지 않는다.
    for table in BOOK_ROWS:
        assert set(before[table]) == {*SAMPLE_BOOK_IDS, KEPT_BOOK_ID}, table
    for table in TRACK_ROWS:
        assert set(tracks_before[table]) == {SAMPLE_TRACK_ID, KEPT_TRACK_ID}, table
    assert len(tracks_before["track_versions"][SAMPLE_TRACK_ID]) == 2
    assert [row[1] for row in models_before] == ["muq-mulan", "test-random"]

    assert await run_blocks(url, blocks) == []

    after = await book_rows(url)
    for table in BOOK_ROWS:
        # 예시 책의 행은 하나도 없고, 남길 책의 행은 그대로다.
        assert after[table] == {KEPT_BOOK_ID: before[table][KEPT_BOOK_ID]}, table
        # 어느 책에도 잇지 못하는 행도 남지 않는다.
        assert await fetch(url, f"SELECT count(*) FROM {table}") == [
            (len(before[table][KEPT_BOOK_ID]),)
        ], table
    tracks_after = await track_rows(url)
    for table in TRACK_ROWS:
        # 예시 곡의 행은 옛 버전까지 하나도 없고, 남길 곡의 행은 그대로다.
        assert tracks_after[table] == {KEPT_TRACK_ID: tracks_before[table][KEPT_TRACK_ID]}, table
        assert await fetch(url, f"SELECT count(*) FROM {table}") == [
            (len(tracks_before[table][KEPT_TRACK_ID]),)
        ], table
    # test-random만 없어지고, muq-mulan은 번호, 차원, 만든 시각까지 그대로다.
    assert await fetch(url, MODELS) == [row for row in models_before if row[1] != "test-random"]


@pytest.mark.integration
async def test_readme_sample_sql_removes_sample_books_tracks_and_test_random_only(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-3.7.2, TC-5.8.3."""
    await check_delete_section(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            r"\bFROM books\b", "FROM book", asyncpg.UndefinedTableError, id="wrong-table-name"
        ),
        pytest.param(
            r"^(DELETE FROM books\b.*)$((?:\n.*)*?)\n(DELETE FROM embedding_models\b.*)$",
            r"\3\n\1\2",
            asyncpg.ForeignKeyViolationError,
            id="model-before-books",
        ),
        pytest.param(
            r"^(DELETE FROM tracks\b.*)\n(DELETE FROM embedding_models\b.*)$",
            r"\2\n\1",
            asyncpg.ForeignKeyViolationError,
            id="model-before-tracks",
        ),
        pytest.param(
            r"^DELETE FROM tracks\b.*\n",
            "",
            asyncpg.ForeignKeyViolationError,
            id="sample-track-not-deleted",
        ),
        pytest.param(
            r"^DELETE FROM books\b.*$",
            "DELETE FROM books;",
            AssertionError,
            id="no-condition",
        ),
        pytest.param(
            r"^DELETE FROM books WHERE id\b",
            "DELETE FROM book_versions WHERE book_id",
            AssertionError,
            id="books-rows-remain",
        ),
        pytest.param(
            r"^DELETE FROM tracks\b.*$",
            "DELETE FROM tracks;",
            AssertionError,
            id="tracks-no-condition",
        ),
        pytest.param(
            r"^DELETE FROM tracks WHERE id\b",
            "DELETE FROM track_versions WHERE track_id",
            AssertionError,
            id="tracks-rows-remain",
        ),
    ],
)
async def test_delete_check_fails_on_wrong_readme(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    pattern: str,
    replacement: str,
    error: type[Exception],
) -> None:
    """README가 스키마나 의도와 어긋나면 TC-3.7.2와 TC-5.8.3의 확인이 실패한다."""
    markdown = mutate(read_readme(), DELETE_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_delete_section(clean_db, db_session_factory, markdown)


def test_readme_sample_sql_deletes_from_books_tracks_then_embedding_models_only() -> None:
    """책과 곡을 지우는 문장은 books와 tracks의 행만 지운다. 딸린 테이블은 ON DELETE CASCADE로
    지워진다(ADR-047, ADR-060). 모델은 그 벡터를 가진 책과 곡을 지운 뒤에 지운다.

    딸린 테이블을 하나씩 지우는 문장을 더해도 결과가 같아 위의 확인으로는 드러나지 않으므로,
    지우는 테이블과 그 순서를 따로 본다.
    """
    sql = "\n".join(section_sql(read_readme(), DELETE_SECTION))
    statements = re.findall(r"\bDELETE\s+FROM\s+(\w+)", sql, flags=re.IGNORECASE)

    assert statements == ["books", "tracks", "embedding_models"]


def test_sample_delete_section_tells_how_to_delete_the_sample_audio_file() -> None:
    """예시 곡의 음원은 SQL로 지워지지 않는다. 그 절은 음원을 지우는 방법(곡 지우기 절)을
    가리킨다."""
    text = "\n".join(section_lines(read_readme(), DELETE_SECTION))

    assert "audio/sample_moonlight_sonata.mp3" in text
    assert "(#곡-지우기)" in text


# --- 절을 찾지 못할 때 ------------------------------------------------------------------------


@pytest.mark.parametrize("title", [MODEL_SECTION, DELETE_SECTION])
def test_renamed_section_is_not_silently_skipped(title: str) -> None:
    """제목이 바뀌어 절을 찾지 못하면 아무것도 실행하지 않고 통과하지 않고, 실패한다."""
    markdown = read_readme()
    renamed = markdown.replace(f"### {title}\n", f"### {title} (바뀐 제목)\n")
    assert renamed != markdown

    with pytest.raises(ValueError):
        section_sql(renamed, title)


# --- 예시 묶음 만들고 올리기 ------------------------------------------------------------------

# 실제 값처럼 보이는 쿠키. 로그인 상태의 쿠키 값은 43자의 URL-safe base64다(docs/API.md의 예시).
# README는 `<diegesis_session 쿠키 값>` 같은 자리 표시만 쓴다.
REAL_LOOKING_COOKIE = re.compile(r"diegesis_session=[A-Za-z0-9_\-]{16,}")
PRODUCTION_HOST = "run.app"


def real_looking_cookies(markdown: str) -> list[str]:
    return REAL_LOOKING_COOKIE.findall(markdown)


def curl_blocks(markdown: str) -> list[str]:
    return [body for _, body in code_blocks(markdown.splitlines()) if "curl" in body]


def curl_blocks_with_production_url(markdown: str) -> list[str]:
    return [body for body in curl_blocks(markdown) if PRODUCTION_HOST in body]


def test_sample_section_is_the_one_the_script_points_to_and_runs_the_script() -> None:
    markdown = read_readme()
    # 스크립트는 입력 파일이 없을 때 이 제목의 절을 알린다. 그 절이 README에 하나 있어야 한다.
    assert make_sample_bundles.README_SECTION == SAMPLE_SECTION
    lines = section_lines(markdown, make_sample_bundles.README_SECTION)
    commands = [
        line.strip()
        for info, body in code_blocks(lines)
        if info == "bash"
        for line in body.splitlines()
        if "scripts.make_sample_bundles" in line
    ]

    assert commands, "스크립트를 돌리는 명령이 없습니다."
    for command in commands:
        words = shlex.split(command)
        assert words[:4] == ["uv", "run", "python", "-m"]
        assert words[4] == "scripts.make_sample_bundles"
        # README의 인자를 스크립트가 받는다. 받지 않으면 argparse가 SystemExit을 낸다.
        make_sample_bundles.parse_args(words[5:])
    # 본문 파일을 받는 곳이 스크립트가 읽는 기본 경로다.
    default_input = make_sample_bundles.DEFAULT_INPUT.relative_to(make_sample_bundles.REPO_ROOT)
    assert f"> {default_input.as_posix()}" in "\n".join(lines)


def test_sample_section_curl_sends_file_cookie_and_origin_to_the_bundle_endpoint() -> None:
    lines = section_lines(read_readme(), SAMPLE_SECTION)
    blocks = curl_blocks("\n".join(lines))

    assert blocks, "curl의 예시가 없습니다."
    for body in blocks:
        assert "file=@samples/" in body
        assert "Origin: " in body
        assert "diegesis_session=<" in body
        assert "/api/admin/bundles" in body
        assert "%{time_total}" in body


def test_sample_section_makes_the_sample_music_bundle_and_names_the_audio_key() -> None:
    """예시 음악 묶음(D-65)을 만드는 명령과, 올리기 전에 버킷에 있어야 할 음원의 키가 적혀 있다."""
    lines = section_lines(read_readme(), SAMPLE_SECTION)
    text = "\n".join(lines)
    commands = [
        shlex.split(line.strip())
        for info, body in code_blocks(lines)
        if info == "bash"
        for line in body.splitlines()
        if "make_sample_music_bundle" in line
    ]

    assert commands, "예시 음악 묶음을 만드는 명령이 없습니다."
    for words in commands:
        assert words[:5] == ["uv", "run", "python", "-m", "scripts.make_sample_music_bundle"]
        # README의 인자를 스크립트가 받는다. 받지 않으면 argparse가 SystemExit을 낸다.
        make_sample_music_bundle.parse_args(words[5:])
    # 스크립트가 만드는 파일을 올린다.
    default_out = make_sample_music_bundle.DEFAULT_OUT.relative_to(make_sample_bundles.REPO_ROOT)
    assert default_out.as_posix() == "samples/sample-music.zip"
    assert f"file=@{default_out.as_posix()}" in text
    # 음원이 없으면 422로 거부되므로, 확인할 키를 적는다(ADR-061, ADR-065).
    assert make_sample_music_bundle.SAMPLE_TRACK.id == SAMPLE_TRACK_ID
    assert f"`audio/{make_sample_music_bundle.SAMPLE_TRACK.audio_file}`" in text
    assert "`422`" in text


def test_readme_has_no_real_looking_cookie_and_no_production_url_in_curl() -> None:
    markdown = read_readme()

    assert real_looking_cookies(markdown) == []
    assert curl_blocks_with_production_url(markdown) == []


def test_cookie_and_production_url_detectors_find_them() -> None:
    # 위 테스트의 빈 목록이 검출기가 아무것도 찾지 못하기 때문이 아님을 확인한다.
    markdown = "\n".join(
        [
            "```bash",
            "curl -b 'diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM' \\",
            "  https://diegesis-be-abc123-as.a.run.app/api/admin/bundles",
            "```",
            "```bash",
            "curl -b 'diegesis_session=<diegesis_session 쿠키 값>' http://localhost:8080/api",
            "```",
        ]
    )

    assert real_looking_cookies(markdown) == [
        "diegesis_session=EViRNy6gNGLqNHYCTW4x_31HEbe5gZOm1Uf02Q0SiQM"
    ]
    assert len(curl_blocks_with_production_url(markdown)) == 1
