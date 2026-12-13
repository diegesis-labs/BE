"""README의 임베딩 모델 SQL과 예시 책과 예시 음악을 지우는 SQL이 마이그레이션한 스키마에서 도는지
본다.

docs/backlog/epic-3/testcase.md의 TC-3.7.1과 TC-3.7.2, docs/backlog/epic-5/testcase.md의 TC-5.8.3,
docs/backlog/epic-6/testcase.md의 TC-6.5.1과 TC-6.5.2, docs/backlog/epic-7/testcase.md의 TC-7.1.5와
TC-7.1.6을 확인하고, README의 "예시 묶음 만들고 올리기" 절과 "로컬에서 위치 알림 쓰기" 절에서 단언할
수 있는 것을 본다. TC-3.7.2와 TC-5.8.3은 같은 절("예시 책과 예시 음악 지우기")을 한 번에 확인한다.
예시 책과 예시 곡을 함께 저장한 뒤 그 절을 실행하기 때문이다. TC-6.5.1과 TC-6.5.2는 같은 절을 선곡
기록이 있는 상태에서 실행한다. 선곡 기록이 가리키는 장면, 곡, 모델은 지워지지 않기 때문이다
(ADR-071). TC-6.5.2의 "곡 지우기" 절의 확인도 이 파일에 둔다. test_readme_track_sql.py는 이 파일을
import하지 못하고, 선곡 기록을 넣는 도우미(save_recommendation)가 이 파일에 있기 때문이다.
TC-7.1.5는 같은 절을 TC-6.5.1의 상태에 반응(playback_events)과 좋아요(likes), 싫어요(dislikes)를
더한 상태에서 실행한다. 지워지는 선곡 기록의 반응과 예시 곡의 좋아요와 싫어요는 ON DELETE
CASCADE로 함께 지워지고, 지정 곡의 좋아요와 싫어요는 남아야 하기 때문이다(ADR-077). TC-7.1.6은 그
절의 글이 이것을 알리는지 본다.

README의 SQL은 사람이 운영에서도 그대로 실행한다. 그래서 테스트는 SQL을 자기 안에 옮겨 적지 않고,
README의 절을 제목으로 찾아 그 `sql` 블록을 적힌 그대로, 적힌 순서대로 실행한다(E3 S3.7, E6 S6.5
"못 박을 것"). 절을 찾고 블록을 뽑아 실행하는 규칙은 tests/support/readme.py에 있다.

README를 일부러 틀리게 바꾼 문서로 같은 확인을 돌려, 확인이 실패하는지도 본다. 테이블의 이름이
틀렸을 때, 모델을 책이나 곡보다 먼저 지울 때, 책이나 곡을 지우는 문장에 조건이 없을 때, 선곡 기록을
한 조건으로만 지우거나 조건 없이 지울 때처럼 README가 스키마나 의도와 어긋나면 이 테스트가
빨개져야 하기 때문이다.
"""

import re
import shlex
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any
from uuid import UUID

import asyncpg
import pytest
from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.books.repository import BooksRepository
from app.core.ports import (
    BookToStore,
    CandidateToStore,
    DesignatedCandidate,
    EmbeddingCandidate,
    StreamingTrackRef,
)
from app.recommendation.repository import RecommendationRepository
from scripts import make_sample_bundles, make_sample_music_bundle
from tests.infra.test_readme_track_sql import DELETE_SECTION as TRACK_DELETE_SECTION
from tests.infra.test_readme_track_sql import (
    LOCAL_AUDIO_SECTION,
    TRACK_ROWS,
    TrackRows,
    example_track_id,
    save_tracks,
    track_rows,
)
from tests.support.bundles import normal_book_to_store, unit_vector
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.readme import (
    FENCE,
    HEADING,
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
    BOOK_B,
    M4,
    OTHER4,
    READER_ID,
    add_normal_users,
    normal_state_books,
    replace_scene,
    save_normal_books,
    save_normal_tracks,
)
from tests.support.streaming import ID1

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


def test_readme_sample_sql_deletes_records_then_books_tracks_then_models_only() -> None:
    """선곡 기록을 먼저 지우고, 그다음에 책과 곡을, 마지막에 모델을 지운다.

    선곡 기록은 장면, 곡, 모델의 조건마다 한 문장씩 셋으로 지운다. 선곡 기록이 가리키는 것은
    지워지지 않기 때문이다(ADR-071). 책과 곡을 지우는 문장은 books와 tracks의 행만 지운다. 딸린
    테이블은 ON DELETE CASCADE로 지워진다(ADR-047, ADR-060). 모델은 그 벡터를 가진 책과 곡을 지운
    뒤에 지운다. users와 reading_progress는 지우지 않는다.

    딸린 테이블을 하나씩 지우는 문장을 더해도 결과가 같아 위의 확인으로는 드러나지 않으므로,
    지우는 테이블과 그 순서를 따로 본다.
    """
    sql = "\n".join(section_sql(read_readme(), DELETE_SECTION))
    statements = re.findall(r"\bDELETE\s+FROM\s+(\w+)", sql, flags=re.IGNORECASE)

    assert statements == [
        "recommendations",
        "recommendations",
        "recommendations",
        "books",
        "tracks",
        "embedding_models",
    ]


def test_sample_delete_section_tells_how_to_delete_the_sample_audio_file() -> None:
    """예시 곡의 음원은 SQL로 지워지지 않는다. 그 절은 음원을 지우는 방법(곡 지우기 절)을
    가리킨다."""
    text = "\n".join(section_lines(read_readme(), DELETE_SECTION))

    assert "audio/sample_moonlight_sonata.mp3" in text
    assert "(#곡-지우기)" in text


# --- TC-6.5.1, TC-6.5.2 선곡 기록이 있는 데이터베이스에서 예시 지우기 ----------------------------

# testcase.md "정상 상태"의 곡 ID다(tests/support/recommendation.py의 normal_state_tracks).
TRACK_A = "track_a"
TRACK_B = "track_b"
# 예시를 지운 뒤에도 그대로 남아야 하는 책과 곡. "정상 상태"의 책과 곡, 그리고 save_books와
# save_tracks가 저장하는 남길 책과 남길 곡이다.
KEPT_BOOK_IDS = (BOOK_A, BOOK_B, KEPT_BOOK_ID)
KEPT_TRACK_IDS = (TRACK_A, TRACK_B, KEPT_TRACK_ID)

RECOMMENDATIONS = "SELECT * FROM recommendations ORDER BY id"
USERS = "SELECT * FROM users ORDER BY id"
# 기록마다 지우는 SQL의 세 조건에 걸리는지를 보는 데 쓰는 열.
RECOMMENDATION_TARGETS = "SELECT id, scene_id, track_id, embedding_model_id FROM recommendations"
# 두 번 올린 예시 책의 옛 버전(버전 1)의 장면 하나.
OLD_SAMPLE_SCENE = (
    "SELECT s.id FROM scenes s JOIN book_versions v ON v.id = s.book_version_id "
    "WHERE v.book_id = :book_id AND v.version_no = 1 AND NOT v.is_current "
    "ORDER BY s.external_id LIMIT 1"
)
# 예시 곡의 현재 버전의 구간 하나.
SAMPLE_SEGMENT = (
    "SELECT s.id FROM track_segments s JOIN track_versions v ON v.id = s.track_version_id "
    "WHERE v.track_id = :track_id AND v.is_current ORDER BY s.external_id LIMIT 1"
)
MODEL_ID = "SELECT id FROM embedding_models WHERE name = :name"

# README의 지우는 절에서 선곡 기록을 지우는 문장 하나의 머리. 문장은 여러 줄에 걸칠 수 있으므로
# 변형의 정규식은 문장의 끝(;)까지를 [^;]*로 읽는다.
RECORD_DELETE = r"^DELETE FROM recommendations\b[^;]*"
NO_MODEL_CONDITION = rf"{RECORD_DELETE}\bembedding_model_id\b[^;]*;\n"


@dataclass(frozen=True)
class Snapshot:
    """지우는 SQL을 실행하기 전과 뒤에 견주는 데이터베이스의 행."""

    books: BookRows
    tracks: TrackRows
    models: list[Row]
    recommendations: list[Row]
    users: list[Row]


async def snapshot(url: str) -> Snapshot:
    return Snapshot(
        books=await book_rows(url),
        tracks=await track_rows(url),
        models=await fetch(url, MODELS),
        recommendations=await fetch(url, RECOMMENDATIONS),
        users=await fetch(url, USERS),
    )


async def scalar(
    session_factory: async_sessionmaker[AsyncSession], sql: str, **params: object
) -> Any:
    """SQL의 결과가 정확히 한 행 한 값이어야 한다. 아니면 SQLAlchemy의 예외가 오른다."""
    async with session_factory() as session:
        return (await session.execute(sql_text(sql), params)).scalar_one()


async def foreign_key_name(url: str, table: str, referred: str) -> str:
    """table에서 referred를 가리키는 외래 키의 이름. 실패한 문장이 무엇인지 가리는 데 쓴다."""
    [(name,)] = await fetch(
        url,
        "SELECT conname FROM pg_constraint WHERE contype = 'f' "
        f"AND conrelid = '{table}'::regclass AND confrelid = '{referred}'::regclass",
    )
    assert isinstance(name, str)
    return name


async def save_recommendation(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    scene_id: UUID,
    embedding_model_id: int,
    candidate: CandidateToStore,
) -> UUID:
    """후보 하나의 선곡 기록을 실제 저장소(RecommendationRepository.save_candidates)로 넣고 커밋한
    뒤, 저장소가 돌려준 선곡 ID를 돌려준다.

    SQL로 직접 넣지 않으며, 선곡 ID는 데이터베이스가 만든다(step 14). 저장된 행의 모양이 위치 알림이
    남기는 것과 같아야 지우는 SQL의 테스트가 뜻이 있다.
    """
    async with session_factory() as session:
        [recommendation_id] = await RecommendationRepository(session).save_candidates(
            user_id=user_id,
            scene_id=scene_id,
            embedding_model_id=embedding_model_id,
            candidates=[candidate],
        )
        await session.commit()
    return recommendation_id


async def save_recorded_state(
    session_factory: async_sessionmaker[AsyncSession],
    books: Sequence[BookToStore] | None = None,
) -> dict[str, UUID]:
    """TC-6.5.1의 상태를 만들고, 선곡 기록 넷의 선곡 ID를 testcase.md의 이름((가)~(라))으로
    돌려준다.

    - 예시 책 세 권과 남길 책(save_books), 예시 곡과 남길 곡(save_tracks)을 저장한다. 예시 책 한
      권과 예시 곡은 버전이 둘이다.
    - "정상 상태"의 책(books, 넘기지 않으면 normal_state_books()), 곡, 사용자는
      tests/support/recommendation.py의 도우미로 더한다. 이 파일에서 다시 만들지 않는다.
    - 선곡 기록 넷을 save_recommendation으로 넣는다. 사용자는 모두 reader다. 넷은 지우는 SQL의 세
      조건(예시 책의 장면, 예시 곡, test-random) 가운데 저마다 하나에만 걸리거나 하나에도 걸리지
      않는다. 그래야 한 조건으로만 지우거나 조건을 AND로 묶은 SQL이 드러난다.
      - (가) 두 번 올린 예시 책의 옛 버전의 장면에서 m4로 받은 지정 곡(ID1). 장면의 조건에만 걸린다.
      - (나) book_a의 s1에서 예시 곡의 구간을 m4로 받은 임베딩. 곡의 조건에만 걸린다.
      - (다) book_a의 s1에서 track_a의 a1을 test-random으로 받은 임베딩. 모델의 조건에만 걸린다.
      - (라) book_a의 s1에서 track_a의 a1을 m4로 받은 임베딩. 어느 조건에도 걸리지 않아 남는다.
    """
    await save_books(session_factory)
    await save_tracks(
        session_factory,
        removed=(SAMPLE_TRACK_ID, "test-random"),
        kept=(KEPT_TRACK_ID, "muq-mulan"),
    )
    stored_books = await save_normal_books(session_factory, books)
    stored_tracks = await save_normal_tracks(session_factory)
    reader = (await add_normal_users(session_factory))["reader"]
    assert reader == READER_ID
    m4 = stored_books.model_ids[M4]
    s1 = stored_books.scene_ids["s1"]
    a1 = stored_tracks.segment_ids["a1"]
    test_random = await scalar(session_factory, MODEL_ID, name="test-random")
    old_sample_scene = await scalar(session_factory, OLD_SAMPLE_SCENE, book_id=SAMPLE_BOOK_IDS[0])
    sample_segment = await scalar(session_factory, SAMPLE_SEGMENT, track_id=SAMPLE_TRACK_ID)

    async def record(scene_id: UUID, embedding_model_id: int, candidate: CandidateToStore) -> UUID:
        return await save_recommendation(
            session_factory,
            user_id=reader,
            scene_id=scene_id,
            embedding_model_id=embedding_model_id,
            candidate=candidate,
        )

    return {
        "가": await record(
            old_sample_scene, m4, DesignatedCandidate(refs=(StreamingTrackRef("spotify", ID1),))
        ),
        "나": await record(
            s1,
            m4,
            EmbeddingCandidate(track_id=SAMPLE_TRACK_ID, segment_id=sample_segment, similarity=0.5),
        ),
        "다": await record(
            s1, test_random, EmbeddingCandidate(track_id=TRACK_A, segment_id=a1, similarity=1.0)
        ),
        "라": await record(
            s1, m4, EmbeddingCandidate(track_id=TRACK_A, segment_id=a1, similarity=1.0)
        ),
    }


async def assert_recorded_state(url: str, before: Snapshot, records: Mapping[str, UUID]) -> None:
    """전제: TC-6.5.1의 상태다. 그래야 "하나도 없다"와 "그대로다"가 빈 검사로 통과하지 않는다.

    - 선곡 기록이 정확히 넷이고, 넷이 저마다 지우는 SQL의 한 조건에만 걸리거나((가)~(다)) 하나에도
      걸리지 않는다((라)).
    - 지울 책과 곡, 남길 책과 곡이 모두 각 테이블에 행을 가진다. 예시 책 한 권과 예시 곡은 버전이
      둘이다.
    - 모델은 마이그레이션이 넣은 둘과 m4, other4이고, 사용자는 둘이다.
    """
    assert sorted(str(row[0]) for row in before.recommendations) == sorted(
        str(record) for record in records.values()
    )
    for table in BOOK_ROWS:
        assert set(before.books[table]) == {*SAMPLE_BOOK_IDS, *KEPT_BOOK_IDS}, table
    for table in TRACK_ROWS:
        assert set(before.tracks[table]) == {SAMPLE_TRACK_ID, *KEPT_TRACK_IDS}, table
    assert len(before.books["book_versions"][SAMPLE_BOOK_IDS[0]]) == 2
    assert len(before.tracks["track_versions"][SAMPLE_TRACK_ID]) == 2
    assert sorted(str(row[1]) for row in before.models) == sorted(
        ["muq-mulan", "test-random", M4, OTHER4]
    )
    assert len(before.users) == 2

    # 기록마다 (예시 책의 장면을 가리키는가, 예시 곡을 가리키는가, test-random을 가리키는가).
    # 예시 책의 장면은 모든 버전의 것이다. BOOK_ROWS의 scenes는 책의 ID 뒤에 장면의 id가 온다.
    sample_scenes = {
        str(row[0]) for book_id in SAMPLE_BOOK_IDS for row in before.books["scenes"][book_id]
    }
    [test_random] = [str(row[0]) for row in before.models if row[1] == "test-random"]
    targets = {
        str(record_id): (
            str(scene_id) in sample_scenes,
            track_id == SAMPLE_TRACK_ID,
            str(model_id) == test_random,
        )
        for record_id, scene_id, track_id, model_id in await fetch(url, RECOMMENDATION_TARGETS)
    }
    assert targets == {
        str(records["가"]): (True, False, False),
        str(records["나"]): (False, True, False),
        str(records["다"]): (False, False, True),
        str(records["라"]): (False, False, False),
    }
    # (가)가 가리키는 장면은 최신 버전이 아닌 버전의 것이다(OLD_SAMPLE_SCENE).


async def check_delete_section_with_recommendations(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> None:
    """TC-6.5.1의 상태를 만든 뒤 "예시 책과 예시 음악 지우기" 절의 `sql` 블록을 실행하고 남은 것을
    본다.

    예시 책 세 권, 예시 곡, test-random과 그것들을 가리키는 기록 (가), (나), (다)는 없어지고, "정상
    상태"의 책과 곡, 남길 책과 곡, 그 밖의 모델, 기록 (라), 사용자는 실행하기 전과 같아야 한다.
    어긋나면 AssertionError를, SQL이 실패하면 asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, DELETE_SECTION)
    records = await save_recorded_state(session_factory)
    before = await snapshot(url)
    await assert_recorded_state(url, before, records)

    assert await run_blocks(url, blocks) == []

    after = await snapshot(url)
    for table in BOOK_ROWS:
        # 예시 책의 행은 옛 버전까지 하나도 없고, 남길 책들의 행은 그대로다.
        assert after.books[table] == {
            book_id: before.books[table][book_id] for book_id in KEPT_BOOK_IDS
        }, table
        # 어느 책에도 잇지 못하는 행도 남지 않는다.
        assert await fetch(url, f"SELECT count(*) FROM {table}") == [
            (sum(len(before.books[table][book_id]) for book_id in KEPT_BOOK_IDS),)
        ], table
    for table in TRACK_ROWS:
        # 예시 곡의 행은 옛 버전까지 하나도 없고, 남길 곡들의 행은 그대로다.
        assert after.tracks[table] == {
            track_id: before.tracks[table][track_id] for track_id in KEPT_TRACK_IDS
        }, table
        assert await fetch(url, f"SELECT count(*) FROM {table}") == [
            (sum(len(before.tracks[table][track_id]) for track_id in KEPT_TRACK_IDS),)
        ], table
    # test-random만 없어지고, muq-mulan, m4, other4는 번호, 차원, 만든 시각까지 그대로다.
    assert after.models == [row for row in before.models if row[1] != "test-random"]
    # 기록은 (라) 하나만 남고, 그 행의 모든 열이 그대로다.
    assert after.recommendations == [
        row for row in before.recommendations if str(row[0]) == str(records["라"])
    ]
    assert after.users == before.users


@pytest.mark.integration
async def test_readme_sample_sql_removes_records_pointing_at_samples_first(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.5.1."""
    await check_delete_section_with_recommendations(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            rf"{RECORD_DELETE}\bscene_id\b[^;]*;\n",
            "",
            asyncpg.ForeignKeyViolationError,
            id="no-scene-condition",
        ),
        pytest.param(
            rf"{RECORD_DELETE}\btrack_id\b[^;]*;\n",
            "",
            asyncpg.ForeignKeyViolationError,
            id="no-track-condition",
        ),
        pytest.param(
            NO_MODEL_CONDITION, "", asyncpg.ForeignKeyViolationError, id="no-model-condition"
        ),
        pytest.param(
            r"\bWHERE v\.book_id IN\b",
            "WHERE v.is_current AND v.book_id IN",
            asyncpg.ForeignKeyViolationError,
            id="current-version-scenes-only",
        ),
        pytest.param(
            r"^((?:DELETE FROM recommendations\b[^;]*;\n)+)(DELETE FROM books\b.*\n)",
            r"\2\1",
            asyncpg.ForeignKeyViolationError,
            id="records-after-books",
        ),
        pytest.param(
            r"(?<!BEGIN);\nDELETE FROM recommendations\s+WHERE\b",
            " AND",
            asyncpg.ForeignKeyViolationError,
            id="conditions-joined-by-and",
        ),
        pytest.param(
            r"^(?:DELETE FROM recommendations\b[^;]*;\n)+",
            "DELETE FROM recommendations;\n",
            AssertionError,
            id="records-no-condition",
        ),
        pytest.param(
            r"^DELETE FROM books WHERE id IN \(",
            f"DELETE FROM books WHERE id IN ('{BOOK_A}', ",
            asyncpg.ForeignKeyViolationError,
            id="deletes-book-a-too",
        ),
    ],
)
async def test_delete_with_recommendations_check_fails_on_wrong_readme(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    pattern: str,
    replacement: str,
    error: type[Exception],
) -> None:
    """README가 스키마나 의도와 어긋나면 TC-6.5.1의 확인이 실패한다.

    선곡 기록을 장면, 곡, 모델 가운데 한 조건으로 지우는 문장이 빠지거나, 장면의 조건이 최신
    버전의 장면만 가리거나, 기록을 책보다 늦게 지우거나, 세 조건을 AND로 묶으면 뒤의 문장이 외래
    키 위반으로 실패한다. 기록을 조건 없이 지우면 (라)까지 지워진다. 남길 책(book_a)을 지우려 하면
    (라)가 그 책의 장면을 가리키므로 실패한다.
    """
    markdown = mutate(read_readme(), DELETE_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_delete_section_with_recommendations(clean_db, db_session_factory, markdown)


async def check_nothing_deleted_on_failure(
    url: str,
    session_factory: async_sessionmaker[AsyncSession],
    markdown: str,
    *,
    books: Sequence[BookToStore] | None = None,
    referencing_table: str,
) -> None:
    """TC-6.5.1의 상태(책은 books)에서 지우는 절의 `sql` 블록이 모델을 지우는 문장에서 외래 키
    위반으로 실패하고, 그 뒤에 모든 행이 실행하기 전과 통째로 같은지 본다.

    referencing_table은 지우지 못한 test-random을 가리키는 테이블이다. 앞의 문장들이 기록, 책, 곡을
    지운 뒤에 마지막 문장이 실패하므로, 앞의 삭제가 남지 않는지를 볼 수 있다.
    """
    blocks = section_sql(markdown, DELETE_SECTION)
    records = await save_recorded_state(session_factory, books)
    before = await snapshot(url)
    await assert_recorded_state(url, before, records)

    with pytest.raises(asyncpg.ForeignKeyViolationError) as failure:
        await run_blocks(url, blocks)

    # 실패한 것은 모델을 지우는 문장이다(referencing_table에서 embedding_models로 가는 외래 키).
    assert failure.value.as_dict().get("constraint_name") == await foreign_key_name(
        url, referencing_table, "embedding_models"
    )
    # 예시 책, 예시 곡, test-random, 선곡 기록 넷이 실행하기 전과 통째로 같다.
    assert await snapshot(url) == before


def books_with_a_test_random_scene_vector() -> tuple[BookToStore, ...]:
    """ "정상 상태"의 책에서 book_a의 s3만 test-random의 벡터(512차원)를 더 가진 책들."""
    books = normal_state_books()
    [s3] = [scene for book in books for scene in book.scenes if scene.external_id == "s3"]
    return replace_scene(
        books, "s3", embeddings={**s3.embeddings, "test-random": unit_vector(512, seed=6520)}
    )


@pytest.mark.integration
async def test_readme_sample_sql_deletes_nothing_when_the_model_statement_fails(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.5.2. book_a의 장면 하나가 test-random의 벡터를 가지면, README 그대로의 SQL은 모델을
    지우는 문장에서 실패하고 아무것도 지우지 않는다."""
    await check_nothing_deleted_on_failure(
        clean_db,
        db_session_factory,
        read_readme(),
        books=books_with_a_test_random_scene_vector(),
        referencing_table="scene_embeddings",
    )


@pytest.mark.integration
async def test_failed_variant_of_the_sample_sql_deletes_nothing(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.5.1의 변형 가운데 모델의 조건으로 기록을 지우는 문장을 뺀 문서는, 기록과 책과 곡을 지운
    뒤 모델을 지우는 문장에서 실패한다((다)가 test-random을 가리킨다). 그 뒤에 아무것도 지워지지
    않았다."""
    markdown = mutate(read_readme(), DELETE_SECTION, NO_MODEL_CONDITION, "")
    await check_nothing_deleted_on_failure(
        clean_db, db_session_factory, markdown, referencing_table="recommendations"
    )


def sql_statements(block: str) -> list[str]:
    """주석을 뺀 블록을 `;`로 나눈 문장들. 공백은 하나로 줄이고 빈 문장은 뺀다."""
    without_comments = re.sub(r"--[^\n]*", "", block)
    return [
        " ".join(statement.split())
        for statement in without_comments.split(";")
        if statement.strip()
    ]


def check_delete_section_is_one_transaction(markdown: str) -> None:
    """지우는 절의 `sql` 블록이 하나이고, 주석을 뺀 첫 문장이 BEGIN, 마지막 문장이 COMMIT이다.

    run_blocks는 블록 하나를 한 번에 보내고 PostgreSQL은 그것을 한 트랜잭션으로 실행하므로, 두 줄을
    빼도 위의 실행 결과는 같다. 그러나 사람은 SQL Editor에서 실행하며, 거기에서는 두 줄이 없으면
    앞의 삭제가 남는다. 그래서 글자로 본다(TC-6.5.2).
    """
    blocks = section_sql(markdown, DELETE_SECTION)
    assert len(blocks) == 1, blocks
    statements = sql_statements(blocks[0])
    assert statements[0] == "BEGIN", statements
    assert statements[-1] == "COMMIT", statements
    assert statements.count("COMMIT") == 1, statements


def test_sample_delete_sql_runs_from_begin_to_commit() -> None:
    """TC-6.5.2."""
    check_delete_section_is_one_transaction(read_readme())


@pytest.mark.parametrize(
    ("pattern", "replacement"),
    [
        pytest.param(r"^BEGIN;\n", "", id="no-begin"),
        pytest.param(r"^COMMIT;$", "", id="no-commit"),
        pytest.param(r"^BEGIN;\n", "BEGIN;\n```\n\n```sql\n", id="split-into-two-blocks"),
        pytest.param(
            r"^(DELETE FROM books\b.*)$", r"COMMIT;\n\1", id="commit-before-the-last-statements"
        ),
    ],
)
def test_transaction_check_fails_on_wrong_readme(pattern: str, replacement: str) -> None:
    markdown = mutate(read_readme(), DELETE_SECTION, pattern, replacement)

    with pytest.raises(AssertionError):
        check_delete_section_is_one_transaction(markdown)


async def check_delete_track_with_recommendation(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> None:
    """선곡 기록이 가리키는 track_a에 README의 "곡 지우기" 절의 `sql` 블록을 곡 ID만 바꿔 실행한다.

    기록이 있는 동안에는 외래 키 위반으로 실패해 track_a가 그대로 남아야 하고, 테스트가 그 기록을
    지운 뒤에는 track_a를 지우고 track_b를 남겨야 한다. 어긋나면 AssertionError를, 그 밖의 SQL의
    실패는 asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, TRACK_DELETE_SECTION)
    example = example_track_id(blocks)
    # 바꾸는 것은 곡 ID의 글자뿐이다.
    replaced = [block.replace(f"'{example}'", f"'{TRACK_A}'") for block in blocks]
    assert replaced != list(blocks)
    stored_books = await save_normal_books(session_factory)
    stored_tracks = await save_normal_tracks(session_factory)
    reader = (await add_normal_users(session_factory))["reader"]
    record = await save_recommendation(
        session_factory,
        user_id=reader,
        scene_id=stored_books.scene_ids["s1"],
        embedding_model_id=stored_books.model_ids[M4],
        candidate=EmbeddingCandidate(
            track_id=TRACK_A, segment_id=stored_tracks.segment_ids["a1"], similarity=1.0
        ),
    )
    before = await track_rows(url)
    records_before = await fetch(url, RECOMMENDATIONS)
    # 전제: 두 곡 모두 네 테이블에 행이 있고, 기록은 track_a를 가리키는 하나다.
    for table in TRACK_ROWS:
        assert set(before[table]) == {TRACK_A, TRACK_B}, table
    assert [str(row[0]) for row in records_before] == [str(record)]

    # pytest.raises는 예외가 나지 않으면 AssertionError가 아닌 것을 올리므로 직접 잡는다.
    refused: asyncpg.ForeignKeyViolationError | None = None
    try:
        await run_blocks(url, replaced)
    except asyncpg.ForeignKeyViolationError as error:
        refused = error
    assert refused is not None, "선곡 기록이 가리키는 곡이 지워졌습니다."
    # 실패한 것은 선곡 기록이 곡을 가리키는 외래 키 때문이다.
    assert refused.as_dict().get("constraint_name") == await foreign_key_name(
        url, "recommendations", "tracks"
    )
    assert await track_rows(url) == before
    assert await fetch(url, RECOMMENDATIONS) == records_before

    # 테스트가 그 기록을 지운 뒤 같은 블록을 다시 실행한다.
    async with session_factory() as session:
        await session.execute(
            sql_text("DELETE FROM recommendations WHERE id = :id"), {"id": record}
        )
        await session.commit()

    assert await run_blocks(url, replaced) == []

    after = await track_rows(url)
    for table in TRACK_ROWS:
        assert after[table] == {TRACK_B: before[table][TRACK_B]}, table
        assert await fetch(url, f"SELECT count(*) FROM {table}") == [
            (len(before[table][TRACK_B]),)
        ], table


@pytest.mark.integration
async def test_readme_delete_track_sql_does_not_delete_a_recorded_track(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-6.5.2."""
    await check_delete_track_with_recommendation(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
@pytest.mark.parametrize(
    ("pattern", "replacement", "error"),
    [
        pytest.param(
            r"^(DELETE FROM tracks WHERE id = ('[^']*');)$",
            r"DELETE FROM recommendations WHERE track_id = \2;\n\1",
            AssertionError,
            id="deletes-records-first",
        ),
        pytest.param(
            r"\bFROM tracks\b", "FROM track", asyncpg.UndefinedTableError, id="wrong-table-name"
        ),
    ],
)
async def test_delete_recorded_track_check_fails_on_wrong_readme(
    clean_db: str,
    db_session_factory: async_sessionmaker[AsyncSession],
    pattern: str,
    replacement: str,
    error: type[Exception],
) -> None:
    """README가 의도와 어긋나면 TC-6.5.2의 "곡 지우기" 확인이 실패한다.

    "곡 지우기"의 SQL이 선곡 기록을 먼저 지우면 곡이 조용히 지워진다. 테이블의 이름이 틀린 문서로
    실패하는 것은 확인이 README의 블록을 읽어 실행한다는 뜻이다.
    """
    markdown = mutate(read_readme(), TRACK_DELETE_SECTION, pattern, replacement)

    with pytest.raises(error):
        await check_delete_track_with_recommendation(clean_db, db_session_factory, markdown)


# --- TC-7.1.5, TC-7.1.6 반응과 상태가 있는 데이터베이스에서 예시 지우기 ------------------------

# 반응과 상태의 세 테이블. 테이블마다 (행을 가르는 열의 수, SQL)이다. 행마다 맨 앞에 그 행을 가르는
# 열(반응은 선곡 ID, 좋아요와 싫어요는 사용자와 대상)을 붙이고, 그 뒤에 모든 열을 붙여 읽는다.
REACTION_ROWS = {
    "playback_events": (
        1,
        "SELECT e.recommendation_id, e.* FROM playback_events e ORDER BY e.id",
    ),
    "likes": (
        4,
        "SELECT l.user_id, l.track_id, l.streaming_service, l.streaming_track_id, l.* "
        "FROM likes l ORDER BY l.id",
    ),
    "dislikes": (
        4,
        "SELECT d.user_id, d.segment_id, d.streaming_service, d.streaming_track_id, d.* "
        "FROM dislikes d ORDER BY d.id",
    ),
}

INSERT_EVENT = (
    "INSERT INTO playback_events (recommendation_id, type, position_ms) "
    "VALUES (:recommendation_id, :type, :position_ms)"
)
INSERT_TRACK_LIKE = "INSERT INTO likes (user_id, track_id) VALUES (:user_id, :track_id)"
INSERT_STREAMING_LIKE = (
    "INSERT INTO likes (user_id, streaming_service, streaming_track_id) "
    "VALUES (:user_id, :service, :track_id)"
)
INSERT_SEGMENT_DISLIKE = "INSERT INTO dislikes (user_id, segment_id) VALUES (:user_id, :segment_id)"
INSERT_STREAMING_DISLIKE = (
    "INSERT INTO dislikes (user_id, streaming_service, streaming_track_id) "
    "VALUES (:user_id, :service, :track_id)"
)

type ReactionRows = dict[str, list[Row]]  # 테이블 → 행
type Key = tuple[str | None, ...]


async def reaction_rows(url: str) -> ReactionRows:
    return {table: await fetch(url, sql) for table, (_, sql) in REACTION_ROWS.items()}


def row_key(table: str, row: Row) -> Key:
    """행을 가르는 맨 앞의 열들. UUID는 글자로 바꾸고, NULL은 None으로 둔다."""
    width, _ = REACTION_ROWS[table]
    return tuple(None if value is None else str(value) for value in row[:width])


async def save_reactions(
    session_factory: async_sessionmaker[AsyncSession], records: Mapping[str, UUID]
) -> UUID:
    """TC-6.5.1의 상태(save_recorded_state) 위에 반응과 상태를 SQL로 더하고 커밋한다. 싫어요한 예시
    곡의 구간의 ID를 돌려준다.

    - playback_events: (가)에 하나, (라)에 하나. (가)는 예시 책의 장면을 가리켜 지워지는 기록이고,
      (라)는 남는 기록이다.
    - likes: reader의 예시 곡, reader의 (spotify, ID1), reader의 track_a.
    - dislikes: reader의 예시 곡 구간 하나, reader의 (spotify, ID1).

    (spotify, ID1)은 (가)의 지정 곡과 같은 쌍이다. 예시 책의 지정 곡을 좋아요하고 싫어요한 상태다.
    """
    sample_segment = await scalar(session_factory, SAMPLE_SEGMENT, track_id=SAMPLE_TRACK_ID)
    assert isinstance(sample_segment, UUID)
    designated: dict[str, object] = {"user_id": READER_ID, "service": "spotify", "track_id": ID1}
    statements: list[tuple[str, dict[str, object]]] = [
        (INSERT_EVENT, {"recommendation_id": records["가"], "type": "liked", "position_ms": 0}),
        (
            INSERT_EVENT,
            {"recommendation_id": records["라"], "type": "started", "position_ms": 10000},
        ),
        (INSERT_TRACK_LIKE, {"user_id": READER_ID, "track_id": SAMPLE_TRACK_ID}),
        (INSERT_STREAMING_LIKE, designated),
        (INSERT_TRACK_LIKE, {"user_id": READER_ID, "track_id": TRACK_A}),
        (INSERT_SEGMENT_DISLIKE, {"user_id": READER_ID, "segment_id": sample_segment}),
        (INSERT_STREAMING_DISLIKE, designated),
    ]
    async with session_factory() as session:
        for statement, params in statements:
            await session.execute(sql_text(statement), params)
        await session.commit()
    return sample_segment


async def check_delete_section_with_reactions(
    url: str, session_factory: async_sessionmaker[AsyncSession], markdown: str
) -> None:
    """TC-6.5.1의 상태에 반응과 상태를 더한 뒤 "예시 책과 예시 음악 지우기" 절의 `sql` 블록을
    실행하고, 반응과 상태의 세 테이블을 통째로 본다.

    (가)의 반응, 예시 곡의 좋아요, 예시 곡 구간의 싫어요는 없어지고, (라)의 반응, 지정 곡 쌍의
    좋아요와 싫어요, track_a의 좋아요는 모든 열이 실행하기 전과 같아야 한다. 책, 곡, 모델, 선곡
    기록, 사용자는 check_delete_section_with_recommendations가 본다. 어긋나면 AssertionError를,
    SQL이 실패하면 asyncpg.PostgresError를 올린다.
    """
    blocks = section_sql(markdown, DELETE_SECTION)
    records = await save_recorded_state(session_factory)
    await assert_recorded_state(url, await snapshot(url), records)
    sample_segment = await save_reactions(session_factory, records)
    before = await reaction_rows(url)

    reader = str(READER_ID)
    designated: Key = (reader, None, "spotify", ID1)
    # 전제: 반응 둘, 좋아요 셋, 싫어요 둘을 넣었고, 행마다 대상이 다르다. 그래야 "없어졌다"와
    # "그대로다"가 빈 검사로 통과하지 않는다.
    inserted: dict[str, list[Key]] = {
        "playback_events": [(str(records["가"]),), (str(records["라"]),)],
        "likes": [(reader, SAMPLE_TRACK_ID, None, None), designated, (reader, TRACK_A, None, None)],
        "dislikes": [(reader, str(sample_segment), None, None), designated],
    }
    for table, keys in inserted.items():
        assert Counter(row_key(table, row) for row in before[table]) == Counter(keys), table

    assert await run_blocks(url, blocks) == []

    after = await reaction_rows(url)
    kept: dict[str, set[Key]] = {
        "playback_events": {(str(records["라"]),)},
        "likes": {designated, (reader, TRACK_A, None, None)},
        "dislikes": {designated},
    }
    for table, keys in kept.items():
        # 남는 행만 있고, 그 행의 모든 열이 실행하기 전과 같다.
        expected = [row for row in before[table] if row_key(table, row) in keys]
        assert len(expected) == len(keys), table
        assert after[table] == expected, table


@pytest.mark.integration
async def test_readme_sample_sql_removes_reactions_and_states_of_samples_only(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """TC-7.1.5. README의 SQL은 고치지 않았다. 세 테이블의 외래 키가 ON DELETE CASCADE이므로 지금의
    SQL이 그대로 동작해야 한다."""
    await check_delete_section_with_reactions(clean_db, db_session_factory, read_readme())


@pytest.mark.integration
async def test_delete_with_reactions_check_fails_on_wrong_readme(
    clean_db: str, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """선곡 기록을 조건 없이 지우는 문서로는 (라)의 반응까지 지워져 TC-7.1.5의 확인이 실패한다.
    확인이 README의 블록을 읽어 실행한다는 뜻이다."""
    markdown = mutate(
        read_readme(),
        DELETE_SECTION,
        r"^(?:DELETE FROM recommendations\b[^;]*;\n)+",
        "DELETE FROM recommendations;\n",
    )

    with pytest.raises(AssertionError):
        await check_delete_section_with_reactions(clean_db, db_session_factory, markdown)


# 지정 곡을 가리키는 말. 한 문장 안에 이 가운데 하나와 REMAIN_WORD가 함께 있으면 지정 곡의 좋아요와
# 싫어요가 남는다는 문장으로 본다.
DESIGNATED_WORDS = ("Spotify", "지정 곡")
REMAIN_WORD = "남"
REACTION_TABLES = ("playback_events", "likes", "dislikes")
ADR_077_LINK = ("docs/ADR.md", "adr-077-반응-기록의-계약과-테이블")


def prose(lines: Sequence[str]) -> str:
    """코드 블록 밖의 줄들. 코드 블록 안의 SQL 주석은 사람에게 알리는 글로 보지 않는다."""
    kept: list[str] = []
    in_code = False
    for line in lines:
        if line.strip().startswith(FENCE):
            in_code = not in_code
            continue
        if not in_code:
            kept.append(line)
    return "\n".join(kept)


def sentences(text: str) -> list[str]:
    """글을 문장으로 나눈다. 마침표, 물음표, 느낌표 뒤의 공백과 줄바꿈에서 끊는다."""
    return [sentence for sentence in re.split(r"(?<=[.!?])\s+|\n", text) if sentence.strip()]


def tells_designated_states_remain(text: str) -> bool:
    """글 안에 지정 곡을 가리키는 말과 "남"이 함께 있는 문장이 있는가."""
    return any(
        any(word in sentence for word in DESIGNATED_WORDS) and REMAIN_WORD in sentence
        for sentence in sentences(text)
    )


def check_delete_section_tells_reactions(markdown: str) -> None:
    """README의 "예시 책과 예시 음악 지우기" 절의 글이 반응과 상태가 어떻게 되는지 알리는지 본다.
    어긋나면 AssertionError다. 절을 찾지 못하면 ValueError다.

    - 절의 글(코드 블록 밖)에 `playback_events`, `likes`, `dislikes`가 있다. 백틱까지 보므로
      `dislikes`가 `likes`로 세어지지 않는다.
    - 지정 곡(Spotify 곡)의 좋아요와 싫어요가 남는다는 문장이 있다.
    - 그 이유를 ADR-077로 링크하고, 링크가 가리키는 제목이 docs/ADR.md에 있다.
    """
    text = prose(section_lines(markdown, DELETE_SECTION))
    for table in REACTION_TABLES:
        assert f"`{table}`" in text, table
    assert tells_designated_states_remain(text), sentences(text)
    path, fragment = ADR_077_LINK
    link = f"({path}#{fragment})"
    assert link in text, link
    target = (README.parent / path).read_text(encoding="utf-8")
    assert fragment in {anchor(title) for _, title in headings(target)}, link


def test_sample_delete_section_tells_what_happens_to_reactions_and_states() -> None:
    """TC-7.1.6."""
    check_delete_section_tells_reactions(read_readme())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "지정 곡(Spotify 곡)의 좋아요와 싫어요는 책이나 곡을 가리키지 않으므로 남습니다.",
            True,
            id="designated-remain",
        ),
        pytest.param("Spotify 곡의 좋아요와 싫어요는 남습니다.", True, id="spotify-remain"),
        pytest.param(
            "반응도 함께 지워집니다. 지정 곡의 좋아요와 싫어요는 남습니다.",
            True,
            id="second-sentence",
        ),
        pytest.param("", False, id="empty"),
        pytest.param("반응과 좋아요, 싫어요도 함께 지워집니다.", False, id="no-designated"),
        pytest.param(
            "지정 곡(Spotify 곡)의 좋아요와 싫어요도 함께 지워집니다.",
            False,
            id="designated-deleted",
        ),
        pytest.param(
            "지정 곡의 좋아요와 싫어요도 지워집니다. 그 밖의 기록은 남습니다.",
            False,
            id="remain-in-another-sentence",
        ),
        pytest.param(
            "지정 곡의 좋아요와 싫어요도 지워집니다.\n그 밖의 기록은 남습니다",
            False,
            id="remain-on-another-line",
        ),
    ],
)
def test_designated_states_remain_detector(text: str, expected: bool) -> None:
    """판정 함수가 언제나 참이거나 언제나 거짓이 아니고, 문장 단위로 본다."""
    assert tells_designated_states_remain(text) is expected


@pytest.mark.parametrize(
    ("pattern", "replacement"),
    [
        pytest.param(r"^[^\n]*`playback_events`[^\n]*\n", "", id="no-reaction-sentences"),
        pytest.param(r" ?지정 곡\(Spotify 곡\)[^\n]*", "", id="no-remain-sentence"),
        pytest.param(r"(지정 곡\(Spotify 곡\)[^\n]*?)남습니다", r"\1지워집니다", id="deleted"),
        pytest.param(r"`dislikes`", "싫어요", id="no-dislikes"),
    ],
)
def test_reactions_text_check_fails_on_wrong_readme(pattern: str, replacement: str) -> None:
    """README의 그 절에서 반응과 상태의 문장을 지우거나 틀리게 바꾸면 TC-7.1.6의 확인이 실패한다."""
    markdown = mutate(read_readme(), DELETE_SECTION, pattern, replacement)

    with pytest.raises(AssertionError):
        check_delete_section_tells_reactions(markdown)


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


# --- 로컬에서 위치 알림 쓰기 (T6.5.2) ---------------------------------------------------------

LOCAL_POSITION_SECTION = "로컬에서 위치 알림 쓰기"
# 새 절의 바로 뒤에 있지 않아도 되지만, 이 절보다 앞에 오면 안 되는 절.
ALLOWLIST_SECTION = "허용 목록에 사람 넣고 빼기"
# 새 절이 옮겨 적지 않고 가리키는 곳. (링크의 대상 문서, 앵커)이며, 대상 문서가 빈 문자열이면
# README다.
LOCAL_POSITION_LINKS = (
    ("docs/API.md", "47-위치-알림"),
    ("docs/CONFIGURATION.md", "34-선곡"),
    ("", "로컬에서-음원-기능-쓰기"),
    ("", "예시-묶음-만들고-올리기"),
    ("", "예시-책과-예시-음악-지우기"),
)


def headings(markdown: str) -> list[tuple[int, str]]:
    """코드 블록 밖의 제목. (수준, 제목)을 적힌 순서대로 돌려준다.

    tests/support/readme.py의 section_lines가 제목을 찾는 규칙과 같다. 코드 블록 안에서 `#`으로
    시작하는 줄(셸의 주석)은 제목으로 보지 않는다.
    """
    found: list[tuple[int, str]] = []
    in_code = False
    for line in markdown.splitlines():
        if line.strip().startswith(FENCE):
            in_code = not in_code
            continue
        if in_code:
            continue
        match = HEADING.match(line)
        if match:
            found.append((len(match.group(1)), match.group(2)))
    return found


def anchor(title: str) -> str:
    """GitHub가 제목에 붙이는 앵커. 소문자로 바꾸고, 글자, 숫자, 밑줄, 하이픈, 공백이 아닌 것을 뺀
    뒤 공백을 하이픈으로 바꾼다. 예: "4.7 위치 알림" → "47-위치-알림"."""
    return re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")


def check_local_position_section(markdown: str) -> None:
    """README의 "로컬에서 위치 알림 쓰기" 절이 자리와 내용을 지키는지 본다. 어긋나면
    AssertionError다.

    - README의 제목들을 차례로 읽었을 때 "로컬에서 음원 기능 쓰기"의 바로 다음의 같은 단계의 제목이
      이 절이다. 그래서 "허용 목록에 사람 넣고 빼기"보다 앞에 있다.
    - `.env.local`의 `DEFAULT_EMBEDDING_MODEL`을 `test-random`으로 둔다.
    - compose로 띄우는 명령마다 `--env-file` 바로 뒤가 `.env.local`이다.
    - 위치 알림의 계약, 설정값, 음원 기능, 예시 묶음, 예시를 지우는 절을 옮겨 적지 않고 링크한다.
    """
    order = headings(markdown)
    audio_at = [index for index, (_, title) in enumerate(order) if title == LOCAL_AUDIO_SECTION]
    assert len(audio_at) == 1, audio_at
    level = order[audio_at[0]][0]
    following = next((heading for heading in order[audio_at[0] + 1 :] if heading[0] <= level), None)
    assert following == (level, LOCAL_POSITION_SECTION), following

    lines = section_lines(markdown, LOCAL_POSITION_SECTION)
    text = "\n".join(lines)
    assert "`DEFAULT_EMBEDDING_MODEL`" in text
    assert "test-random" in text
    assert ".env.local" in text

    commands = [
        line.strip()
        for info, body in code_blocks(lines)
        if info == "bash"
        for line in body.splitlines()
        if line.strip().startswith("docker compose")
    ]
    assert commands, "compose로 띄우는 명령이 없습니다."
    for command in commands:
        words = shlex.split(command)
        assert "--env-file" in words, command
        assert words[words.index("--env-file") + 1] == ".env.local", command

    for path, fragment in LOCAL_POSITION_LINKS:
        link = f"({path}#{fragment})"
        assert link in text, link
        # 링크가 가리키는 제목이 그 문서에 실제로 있다.
        target = (README.parent / path).read_text(encoding="utf-8") if path else markdown
        assert fragment in {anchor(title) for _, title in headings(target)}, link


def test_local_position_section_follows_the_local_audio_section_and_sets_the_model() -> None:
    """T6.5.2."""
    check_local_position_section(read_readme())


def move_section_before(markdown: str, title: str, next_title: str) -> str:
    """제목이 title인 `###` 절을 떼어 제목이 next_title인 `###` 절의 바로 앞에 옮긴 문서."""
    section = "\n".join([f"### {title}", *section_lines(markdown, title)]) + "\n"
    assert markdown.count(section) == 1
    without = markdown.replace(section, "")
    target = f"### {next_title}\n"
    assert without.count(target) == 1
    return without.replace(target, section + target)


def test_local_position_check_fails_when_the_section_moves_after_the_allowlist() -> None:
    markdown = read_readme()
    following_allowlist = headings(markdown)[headings(markdown).index((3, ALLOWLIST_SECTION)) + 1][
        1
    ]
    moved = move_section_before(markdown, LOCAL_POSITION_SECTION, following_allowlist)
    assert moved != markdown

    with pytest.raises(AssertionError):
        check_local_position_section(moved)


@pytest.mark.parametrize(
    ("pattern", "replacement"),
    [
        pytest.param(r"`DEFAULT_EMBEDDING_MODEL`", "`DEFAULT_MODEL`", id="no-setting-name"),
        pytest.param(r"\btest-random\b", "muq-mulan", id="no-test-random"),
        pytest.param(r" --env-file \.env\.local\b", "", id="no-env-file"),
        pytest.param(r"--env-file \.env\.local\b", "--env-file .env", id="other-env-file"),
        pytest.param(r"\(docs/API\.md#47-위치-알림\)", "(docs/API.md)", id="no-api-link"),
        pytest.param(
            r"\(docs/CONFIGURATION\.md#34-선곡\)",
            "(docs/CONFIGURATION.md#35-음원-저장소)",
            id="no-configuration-link",
        ),
        pytest.param(r"\(#예시-묶음-만들고-올리기\)", "", id="no-sample-link"),
        pytest.param(r"\(#예시-책과-예시-음악-지우기\)", "", id="no-delete-link"),
    ],
)
def test_local_position_check_fails_on_wrong_readme(pattern: str, replacement: str) -> None:
    markdown = mutate(read_readme(), LOCAL_POSITION_SECTION, pattern, replacement)

    with pytest.raises(AssertionError):
        check_local_position_section(markdown)


def test_renamed_local_position_section_is_not_silently_skipped() -> None:
    """제목이 바뀌면 절을 찾지 못해 실패한다. 이 절에는 `sql` 블록이 없으므로 section_lines로
    본다."""
    markdown = read_readme()
    renamed = markdown.replace(
        f"### {LOCAL_POSITION_SECTION}\n", f"### {LOCAL_POSITION_SECTION} (바뀐 제목)\n"
    )
    assert renamed != markdown

    with pytest.raises(ValueError):
        section_lines(renamed, LOCAL_POSITION_SECTION)
