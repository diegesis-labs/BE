"""선곡 기록의 테이블(recommendations)의 컬럼, 제약, 지우기, 마이그레이션 (TC-6.4.7 ~ TC-6.4.9).

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역에, 제약을 그렇게 정한 이유는 docs/ADR.md의 ADR-071에
있다. 저장소(app/recommendation/repository.py)를 거치지 않고 선곡 기록의 행을 SQL로 넣는다. 모델의
테스트가 저장소의 결함에 가려지지 않게 하기 위해서다. 저장소의 테스트는
tests/recommendation/test_repository.py에 있다.

- 컬럼, 제약, 지우기의 테스트는 마이그레이션을 끝까지 적용한 데이터베이스(`clean_db`)에서 한다.
  "정상 상태"(docs/backlog/epic-6/testcase.md 머리)의 책, 곡, 사용자는
  tests/support/recommendation.py의 도우미로 만든다.
- 되돌리기의 테스트는 같은 컨테이너에 새로 만든 데이터베이스에서 한다.
- 거부될 때에는 예외가 났다는 것만 보지 않고, 데이터베이스가 알려 준 위반의 종류와 제약(또는 컬럼)의
  이름까지 확인한다. 그러지 않으면 다른 이유로 거부된 것도 통과한다. 그래서 케이스마다 실제로 있는
  사용자, 장면, 모델, 곡, 구간을 가리키고, 케이스가 말한 한 곳만 바꾼다.
"""

import asyncio
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import asyncpg
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from asyncpg.exceptions import (
    CheckViolationError,
    ForeignKeyViolationError,
    NotNullViolationError,
    UniqueViolationError,
)
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.core.database import create_engine
from tests.books.test_models import (
    Violation,
    execute,
    execute_autocommit,
    insert_book_with_contents,
    rejection,
)
from tests.books.test_models_reading_progress import READING_PROGRESS_REVISION
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.imports import imported_modules
from tests.support.postgres import alembic_config
from tests.support.recommendation import (
    BOOK_A,
    M4,
    StoredBooks,
    StoredTracks,
    add_embedding_models,
    add_normal_users,
    save_normal_books,
    save_normal_tracks,
)
from tests.support.streaming import ID1

pytestmark = pytest.mark.integration

# 이 테이블을 만든 리비전. head가 아니라 이름으로 가리킨다. 뒤의 step의 마이그레이션 테스트가 가져다
# 쓴다.
RECOMMENDATIONS_REVISION = "d659ba6d81f2"

TABLE = "recommendations"

# 컬럼 → (타입, NOT NULL). docs/ARCHITECTURE.md 6절의 그림과 ADR-071 그대로이며, 순서도 같다.
RECOMMENDATION_COLUMNS = {
    "id": ("uuid", True),
    "user_id": ("uuid", True),
    "scene_id": ("uuid", True),
    "candidate_list_id": ("uuid", True),
    "rank_idx": ("integer", True),
    "selection_reason": ("text", True),
    "embedding_model_id": ("integer", True),
    "track_id": ("text", False),
    "segment_id": ("uuid", False),
    "similarity": ("double precision", False),
    "spotify_track_id": ("text", False),
    "created_at": ("timestamp with time zone", True),
}
NULLABLE_COLUMNS = {"track_id", "segment_id", "similarity", "spotify_track_id"}

PK = "pk_recommendations"
UNIQUE = "uq_recommendations_candidate_list_id_rank_idx"
RANK_IDX_CHECK = "ck_recommendations_rank_idx_nonnegative"
SELECTION_REASON_CHECK = "ck_recommendations_selection_reason_allowed"
COLUMNS_CHECK = "ck_recommendations_columns_by_selection_reason"
USER_FK = "fk_recommendations_user_id_users"
SCENE_FK = "fk_recommendations_scene_id_scenes"
MODEL_FK = "fk_recommendations_embedding_model_id_embedding_models"
TRACK_FK = "fk_recommendations_track_id_tracks"
SEGMENT_FK = "fk_recommendations_segment_id_track_segments"

# 값을 모두 매개변수로 받는 문장. id와 created_at은 적지 않는다(데이터베이스가 채운다).
INSERT_RECOMMENDATION = (
    "INSERT INTO recommendations "
    "(user_id, scene_id, candidate_list_id, rank_idx, selection_reason, embedding_model_id, "
    "track_id, segment_id, similarity, spotify_track_id) "
    "VALUES (:user_id, :scene_id, :candidate_list_id, :rank_idx, :selection_reason, "
    ":embedding_model_id, :track_id, :segment_id, :similarity, :spotify_track_id)"
)

# 아무 행도 가리키지 않는 값. 외래 키 위반을 보는 케이스가 쓴다.
MISSING_UUID = uuid.UUID("00000000-0000-4000-8000-0000000000ff")
MISSING_MODEL_ID = 999_999
MISSING_TRACK_ID = "track_missing"


@dataclass(frozen=True)
class Normal:
    """ "정상 상태"를 만든 뒤의 ID들."""

    users: dict[str, uuid.UUID]
    books: StoredBooks
    tracks: StoredTracks

    @property
    def m4(self) -> int:
        return self.books.model_ids[M4]


async def normal_state(session_factory: async_sessionmaker[AsyncSession]) -> Normal:
    books = await save_normal_books(session_factory)
    tracks = await save_normal_tracks(session_factory)
    users = await add_normal_users(session_factory)
    return Normal(users=users, books=books, tracks=tracks)


def embedding_row(normal: Normal, **changes: object) -> dict[str, object]:
    """reader가 s1에서 track_a의 a1을 m4로 받은 맞는 embedding 행. changes의 열만 바꾼다.

    candidate_list_id는 부를 때마다 새 값이다. 유니크 제약이 다른 케이스의 거부 이유가 되지 않게
    한다.
    """
    return {
        "user_id": normal.users["reader"],
        "scene_id": normal.books.scene_ids["s1"],
        "candidate_list_id": uuid.uuid4(),
        "rank_idx": 0,
        "selection_reason": "embedding",
        "embedding_model_id": normal.m4,
        "track_id": "track_a",
        "segment_id": normal.tracks.segment_ids["a1"],
        "similarity": 1.0,
        "spotify_track_id": None,
    } | changes


def designated_row(normal: Normal, **changes: object) -> dict[str, object]:
    """reader가 s1에서 m4로 받은 맞는 designated 행(spotify_track_id가 ID1).

    changes의 열만 바꾼다.
    """
    return {
        "user_id": normal.users["reader"],
        "scene_id": normal.books.scene_ids["s1"],
        "candidate_list_id": uuid.uuid4(),
        "rank_idx": 0,
        "selection_reason": "designated",
        "embedding_model_id": normal.m4,
        "track_id": None,
        "segment_id": None,
        "similarity": None,
        "spotify_track_id": ID1,
    } | changes


async def insert_recommendation(engine: AsyncEngine, row: dict[str, object]) -> None:
    await execute(engine, INSERT_RECOMMENDATION, **row)


async def recommendation_count(engine: AsyncEngine) -> int:
    async with engine.connect() as connection:
        return int(await connection.scalar(text("SELECT count(*) FROM recommendations")) or 0)


async def not_null_violation(engine: AsyncEngine, row: dict[str, object]) -> tuple[type, str]:
    """행이 NOT NULL 위반으로 거부되는지 보고, (위반의 종류, 컬럼의 이름)을 돌려준다."""
    with pytest.raises(IntegrityError) as caught:
        await insert_recommendation(engine, row)
    assert caught.value.orig is not None
    cause = caught.value.orig.__cause__
    assert isinstance(cause, asyncpg.PostgresError)
    return type(cause), str(cause.as_dict().get("column_name"))


# --- TC-6.4.7: 컬럼과 인덱스 ---------------------------------------------------------------


async def test_recommendations_has_the_columns_of_the_architecture_document(
    db_engine: AsyncEngine,
) -> None:
    """컬럼은 열둘이고 그 순서와 타입이 그림과 같다. NULL을 받는 컬럼은 정확히 넷이다.

    데이터베이스의 기본값은 id(gen_random_uuid())와 created_at(now())에만 있다.
    candidate_list_id에는 기본값이 없다.
    """
    async with db_engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :table "
                    "ORDER BY ordinal_position"
                ),
                {"table": TABLE},
            )
        ).all()

    assert [row.column_name for row in rows] == list(RECOMMENDATION_COLUMNS)
    assert {row.column_name: (row.data_type, row.is_nullable == "NO") for row in rows} == (
        RECOMMENDATION_COLUMNS
    )
    assert {row.column_name for row in rows if row.is_nullable == "YES"} == NULLABLE_COLUMNS
    assert {row.column_name: row.column_default for row in rows} == {
        **dict.fromkeys(RECOMMENDATION_COLUMNS),
        "id": "gen_random_uuid()",
        "created_at": "now()",
    }


async def test_only_the_primary_key_and_the_unique_constraint_make_indexes(
    db_engine: AsyncEngine,
) -> None:
    """인덱스는 기본 키(id)와 (candidate_list_id, rank_idx)의 유니크 둘뿐이다. 컬럼 순서도 본다."""
    async with db_engine.connect() as connection:
        indexes = {
            row.indexname: row.indexdef
            for row in await connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND tablename = :table"
                ),
                {"table": TABLE},
            )
        }

    assert indexes == {
        PK: f"CREATE UNIQUE INDEX {PK} ON public.recommendations USING btree (id)",
        UNIQUE: (
            f"CREATE UNIQUE INDEX {UNIQUE} ON public.recommendations "
            "USING btree (candidate_list_id, rank_idx)"
        ),
    }


async def test_the_database_fills_the_id_and_created_at(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    await insert_recommendation(db_engine, designated_row(normal))

    async with db_engine.connect() as connection:
        row = (await connection.execute(text("SELECT id, created_at FROM recommendations"))).one()

    assert isinstance(row.id, uuid.UUID)
    assert row.created_at is not None
    assert row.created_at.tzinfo is not None


# --- TC-6.4.7: 되돌리기 ---------------------------------------------------------------


class SchemaState(NamedTuple):
    """되돌리기의 앞뒤에 견주는 상태."""

    tables: frozenset[str]  # public 스키마의 테이블 전체
    recommendations_columns: tuple[tuple[str, str, bool], ...]
    recommendation_count: int | None  # 테이블이 없으면 None
    embedding_models: tuple[tuple[str, int], ...]
    user_emails: tuple[str, ...]
    book_ids: tuple[str, ...]
    scene_count: int
    progress_rows: tuple[tuple[str, int, int], ...]  # (책 ID, 챕터 번호, 첫 문장 인덱스)
    has_vector: bool


async def schema_state(url: str) -> SchemaState:
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            tables = frozenset(
                (
                    await connection.execute(
                        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                    )
                ).scalars()
            )
            columns = (
                await connection.execute(
                    text(
                        "SELECT column_name, data_type, is_nullable "
                        "FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :table "
                        "ORDER BY ordinal_position"
                    ),
                    {"table": TABLE},
                )
            ).all()
            count = None
            if TABLE in tables:
                count = int(await connection.scalar(text(f"SELECT count(*) FROM {TABLE}")) or 0)
            models = tuple(
                (name, dim)
                for name, dim in await connection.execute(
                    text("SELECT name, dim FROM embedding_models ORDER BY name")
                )
            )
            emails = tuple(
                (await connection.execute(text("SELECT email FROM users ORDER BY email"))).scalars()
            )
            book_ids = tuple(
                (await connection.execute(text("SELECT id FROM books ORDER BY id"))).scalars()
            )
            scene_count = int(await connection.scalar(text("SELECT count(*) FROM scenes")) or 0)
            progress = tuple(
                (row.book_id, row.chapter_no, row.first_sentence_idx)
                for row in await connection.execute(
                    text(
                        "SELECT book_id, chapter_no, first_sentence_idx FROM reading_progress "
                        "ORDER BY book_id"
                    )
                )
            )
            has_vector = await connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            return SchemaState(
                tables=tables,
                recommendations_columns=tuple(
                    (row.column_name, row.data_type, row.is_nullable == "NO") for row in columns
                ),
                recommendation_count=count,
                embedding_models=models,
                user_emails=emails,
                book_ids=book_ids,
                scene_count=scene_count,
                progress_rows=progress,
                has_vector=bool(has_vector),
            )
    finally:
        await engine.dispose()


async def insert_reader_book_progress_and_record(url: str) -> None:
    """사용자 하나, 장면이 있는 책 하나, 그 둘의 읽은 위치 하나, 그 장면의 designated 기록 하나."""
    engine = create_engine(url)
    try:
        async with engine.begin() as connection:
            user_id = await connection.scalar(
                text(
                    "INSERT INTO users (email, google_sub) "
                    "VALUES ('reader@example.com', 'sub-reader') RETURNING id"
                )
            )
        book = await insert_book_with_contents(engine, "sample-novel")
        await execute(
            engine,
            "INSERT INTO reading_progress "
            "(user_id, book_id, chapter_no, first_sentence_idx, updated_at) "
            "VALUES (:user_id, 'sample-novel', 2, 6, now())",
            user_id=user_id,
        )
        await execute(
            engine,
            INSERT_RECOMMENDATION.replace(
                ":embedding_model_id",
                "(SELECT id FROM embedding_models WHERE name = 'muq-mulan')",
            ),
            user_id=user_id,
            scene_id=book.scene_ids[-1],
            candidate_list_id=uuid.uuid4(),
            rank_idx=0,
            selection_reason="designated",
            track_id=None,
            segment_id=None,
            similarity=None,
            spotify_track_id=ID1,
        )
    finally:
        await engine.dispose()


def test_migration_creates_recommendations_and_downgrade_removes_only_that_table(
    postgres_container: PostgresContainer,
) -> None:
    """끝까지 올리고, 이 테이블을 만든 리비전까지 내린 뒤 한 단계 더 되돌렸다가, 다시 끝까지 올린다.

    `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 되돌리는 도중에
    실패하면 함께 쓰는 데이터베이스에 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨지기 때문이다.
    동기 테스트로 둔다. migrations/env.py가 asyncio.run()을 부르기 때문이다.

    head가 이 리비전이라고 단언하지 않고, head의 테이블 집합을 글자로 적지 않는다. 뒤의 step이
    리비전과 테이블을 더해도 이 테스트를 고치지 않기 위해서다.
    """
    admin_url = postgres_container.get_connection_url()
    database = f"recommendations_migration_{uuid.uuid4().hex}"
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    config = alembic_config(url)

    asyncio.run(execute_autocommit(admin_url, f'CREATE DATABASE "{database}"'))
    try:
        command.upgrade(config, "head")
        asyncio.run(insert_reader_book_progress_and_record(url))
        after_first_upgrade = asyncio.run(schema_state(url))
        command.downgrade(config, RECOMMENDATIONS_REVISION)
        at_this_revision = asyncio.run(schema_state(url))
        command.downgrade(config, READING_PROGRESS_REVISION)
        after_downgrade = asyncio.run(schema_state(url))
        command.upgrade(config, "head")
        after_upgrade = asyncio.run(schema_state(url))
    finally:
        # 남은 연결이 있어도 지울 수 있게 FORCE를 붙인다.
        asyncio.run(
            execute_autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        )

    # 전제: 올린 상태에 이 테이블과 넣은 행이 있다. 행을 넣지 못한 채로 견주면 되돌리기가 행을
    # 지워도 드러나지 않는다.
    assert TABLE in after_first_upgrade.tables
    assert after_first_upgrade.recommendations_columns == tuple(
        (name, kind, not_null) for name, (kind, not_null) in RECOMMENDATION_COLUMNS.items()
    )
    assert after_first_upgrade.recommendation_count == 1
    assert after_first_upgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_first_upgrade.user_emails == ("reader@example.com",)
    assert after_first_upgrade.book_ids == ("sample-novel",)
    assert after_first_upgrade.scene_count == 4
    assert after_first_upgrade.progress_rows == (("sample-novel", 2, 6),)
    assert after_first_upgrade.has_vector
    assert TABLE in at_this_revision.tables

    # 한 단계 더 되돌리면 그 직전과 견주어 이 테이블 하나만 없어진다.
    assert TABLE not in after_downgrade.tables
    assert at_this_revision.tables == after_downgrade.tables | {TABLE}
    assert after_downgrade == at_this_revision._replace(
        tables=at_this_revision.tables - {TABLE},
        recommendations_columns=(),
        recommendation_count=None,
    )
    assert {"reading_progress", "users", "books", "scenes", "tracks", "embedding_models"} <= (
        after_downgrade.tables
    )
    assert after_downgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_downgrade.user_emails == ("reader@example.com",)
    assert after_downgrade.book_ids == ("sample-novel",)
    assert after_downgrade.scene_count == 4
    assert after_downgrade.progress_rows == (("sample-novel", 2, 6),)
    assert after_downgrade.has_vector

    # 다시 올리면 테이블과 컬럼이 처음과 같고, 앞에서 넣은 행이 그대로다.
    assert after_upgrade.tables == after_first_upgrade.tables
    assert after_upgrade.recommendations_columns == after_first_upgrade.recommendations_columns
    assert after_upgrade.embedding_models == after_first_upgrade.embedding_models
    assert after_upgrade.user_emails == after_first_upgrade.user_emails
    assert after_upgrade.book_ids == after_first_upgrade.book_ids
    assert after_upgrade.scene_count == after_first_upgrade.scene_count
    assert after_upgrade.progress_rows == after_first_upgrade.progress_rows


def test_the_revision_that_creates_recommendations_follows_the_reading_progress_revision() -> None:
    script = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused/unused"))
    revision = script.get_revision(RECOMMENDATIONS_REVISION)

    assert revision is not None
    assert revision.down_revision == READING_PROGRESS_REVISION


# --- TC-6.4.8: 제약 -------------------------------------------------------------------


async def test_well_formed_embedding_and_designated_rows_are_accepted(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    embedding = embedding_row(normal)
    designated = designated_row(normal)

    await insert_recommendation(db_engine, embedding)
    await insert_recommendation(db_engine, designated)

    async with db_engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT user_id, scene_id, candidate_list_id, rank_idx, selection_reason, "
                    "embedding_model_id, track_id, segment_id, similarity, spotify_track_id "
                    "FROM recommendations"
                )
            )
        ).all()
    assert embedding["candidate_list_id"] != designated["candidate_list_id"]
    assert {tuple(row) for row in rows} == {
        tuple(embedding.values()),
        tuple(designated.values()),
    }


async def test_selection_reason_outside_the_two_values_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)

    violation = await rejection(
        db_engine, INSERT_RECOMMENDATION, **embedding_row(normal, selection_reason="random")
    )

    # 값의 제약과 뽑힌 이유별 제약이 함께 걸리므로 이름은 둘 가운데 하나다.
    assert violation.kind is CheckViolationError
    assert violation.constraint in {SELECTION_REASON_CHECK, COLUMNS_CHECK}
    assert await recommendation_count(db_engine) == 0


async def test_rank_idx_minus_one_is_rejected_and_zero_is_accepted(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)

    violation = await rejection(
        db_engine, INSERT_RECOMMENDATION, **embedding_row(normal, rank_idx=-1)
    )
    await insert_recommendation(db_engine, embedding_row(normal, rank_idx=0))

    assert violation == Violation(CheckViolationError, RANK_IDX_CHECK)
    assert await recommendation_count(db_engine) == 1


async def test_same_candidate_list_and_rank_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    list_a, list_b = uuid.uuid4(), uuid.uuid4()
    await insert_recommendation(db_engine, embedding_row(normal, candidate_list_id=list_a))

    violation = await rejection(
        db_engine,
        INSERT_RECOMMENDATION,
        **designated_row(normal, candidate_list_id=list_a, rank_idx=0),
    )
    # 목록이 같고 순서가 다른 행, 순서가 같고 목록이 다른 행은 받는다.
    await insert_recommendation(
        db_engine, designated_row(normal, candidate_list_id=list_a, rank_idx=1)
    )
    await insert_recommendation(
        db_engine, designated_row(normal, candidate_list_id=list_b, rank_idx=0)
    )

    assert violation == Violation(UniqueViolationError, UNIQUE)
    assert await recommendation_count(db_engine) == 3


@pytest.mark.parametrize("reason", ["embedding", "designated"])
async def test_embedding_model_id_is_required_in_both_kinds_of_rows(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], reason: str
) -> None:
    """지정 곡의 행에도 모델이 있어야 한다(ADR-071)."""
    normal = await normal_state(db_session_factory)
    make_row = embedding_row if reason == "embedding" else designated_row

    violation = await not_null_violation(db_engine, make_row(normal, embedding_model_id=None))

    assert violation == (NotNullViolationError, "embedding_model_id")
    assert await recommendation_count(db_engine) == 0


@pytest.mark.parametrize(
    "column", ["user_id", "scene_id", "candidate_list_id", "rank_idx", "selection_reason"]
)
async def test_other_required_columns_reject_null(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], column: str
) -> None:
    normal = await normal_state(db_session_factory)

    violation = await not_null_violation(db_engine, embedding_row(normal, **{column: None}))

    assert violation == (NotNullViolationError, column)
    assert await recommendation_count(db_engine) == 0


# 뽑힌 이유별 CHECK가 막아야 하는 열 가지 행. (이름, 바꿀 열). 나머지는 맞는 행 그대로다.
WRONG_COLUMN_ROWS: list[tuple[str, str, dict[str, object]]] = [
    ("embedding_without_track", "embedding", {"track_id": None}),
    ("embedding_without_segment", "embedding", {"segment_id": None}),
    ("embedding_without_similarity", "embedding", {"similarity": None}),
    ("embedding_with_spotify_track_id", "embedding", {"spotify_track_id": ID1}),
    ("designated_without_spotify_track_id", "designated", {"spotify_track_id": None}),
    ("designated_with_track", "designated", {"track_id": "track_a"}),
    ("designated_with_segment", "designated", {"segment_id": "a1"}),
    ("designated_with_similarity", "designated", {"similarity": 0.5}),
    (
        "designated_with_track_and_segment",
        "designated",
        {"track_id": "track_a", "segment_id": "a1"},
    ),
    (
        "embedding_with_nothing",
        "embedding",
        {"track_id": None, "segment_id": None, "similarity": None},
    ),
]


@pytest.mark.parametrize(
    ("reason", "changes"),
    [(reason, changes) for _, reason, changes in WRONG_COLUMN_ROWS],
    ids=[name for name, _, _ in WRONG_COLUMN_ROWS],
)
async def test_columns_that_do_not_match_the_selection_reason_are_rejected(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    reason: str,
    changes: dict[str, object],
) -> None:
    """embedding인 행은 곡, 구간, 유사도가 모두 있고 서비스의 열이 없어야 한다. designated는 반대다.

    구간 열에는 이름("a1") 대신 실제 구간의 ID를 넣는다. 없는 구간을 가리키면 외래 키 위반으로
    거부되어, CHECK가 없어도 이 케이스가 초록이 되기 때문이다.
    """
    normal = await normal_state(db_session_factory)
    if changes.get("segment_id") == "a1":
        changes = {**changes, "segment_id": normal.tracks.segment_ids["a1"]}
    make_row = embedding_row if reason == "embedding" else designated_row

    violation = await rejection(db_engine, INSERT_RECOMMENDATION, **make_row(normal, **changes))

    assert violation == Violation(CheckViolationError, COLUMNS_CHECK)
    assert await recommendation_count(db_engine) == 0


async def test_there_are_exactly_three_check_constraints(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        names = set(
            (
                await connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'public.recommendations'::regclass AND contype = 'c'"
                    )
                )
            ).scalars()
        )

    assert names == {RANK_IDX_CHECK, SELECTION_REASON_CHECK, COLUMNS_CHECK}


@pytest.mark.parametrize(
    ("column", "constraint"),
    [
        ("user_id", USER_FK),
        ("scene_id", SCENE_FK),
        ("embedding_model_id", MODEL_FK),
        ("track_id", TRACK_FK),
        ("segment_id", SEGMENT_FK),
    ],
)
async def test_rows_pointing_at_nothing_are_rejected(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    column: str,
    constraint: str,
) -> None:
    normal = await normal_state(db_session_factory)
    missing: dict[str, object] = {
        "user_id": MISSING_UUID,
        "scene_id": MISSING_UUID,
        "embedding_model_id": MISSING_MODEL_ID,
        "track_id": MISSING_TRACK_ID,
        "segment_id": MISSING_UUID,
    }

    violation = await rejection(
        db_engine, INSERT_RECOMMENDATION, **embedding_row(normal, **{column: missing[column]})
    )

    assert violation == Violation(ForeignKeyViolationError, constraint)
    assert await recommendation_count(db_engine) == 0


async def test_similarity_is_double_precision(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """0.8을 넣고 읽으면 정확히 0.8이다. real이면 0.800000011920929가 읽힌다."""
    normal = await normal_state(db_session_factory)
    await insert_recommendation(db_engine, embedding_row(normal, similarity=0.8))

    async with db_engine.connect() as connection:
        similarity = await connection.scalar(text("SELECT similarity FROM recommendations"))

    assert similarity == 0.8


# --- TC-6.4.9: 지우기 ---------------------------------------------------------------------

# (지우는 문장, 위반할 수 있는 제약). 곡을 지우면 그 구간도 함께 지워지려 하므로 구간의 외래 키가
# 먼저 걸려도 된다.
DELETES: list[tuple[str, frozenset[str]]] = [
    ("DELETE FROM users WHERE id = :reader", frozenset({USER_FK})),
    ("DELETE FROM books WHERE id = :book_a", frozenset({SCENE_FK})),
    ("DELETE FROM tracks WHERE id = 'track_a'", frozenset({TRACK_FK, SEGMENT_FK})),
    ("DELETE FROM track_segments WHERE id = :a1", frozenset({SEGMENT_FK})),
    ("DELETE FROM embedding_models WHERE name = 'new4'", frozenset({MODEL_FK})),
]
COUNTED_TABLES = (
    "users",
    "books",
    "scenes",
    "tracks",
    "track_segments",
    "embedding_models",
    "recommendations",
)


async def table_counts(engine: AsyncEngine) -> dict[str, int]:
    async with engine.connect() as connection:
        return {
            table: int(await connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)
            for table in COUNTED_TABLES
        }


async def test_records_keep_what_they_point_at_until_they_are_deleted(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """선곡 기록이 남아 있는 사용자, 책(장면), 곡, 구간, 모델은 지워지지 않는다(ADR-071).

    모델은 벡터가 하나도 없는 new4로 시험한다. 벡터가 있는 m4로 하면 벡터의 외래 키가 대신 막아
    주므로, 선곡 기록의 외래 키에 CASCADE가 걸려 있어도 실패해서 이 케이스가 되지 않는다.
    """
    normal = await normal_state(db_session_factory)
    new4 = (await add_embedding_models(db_session_factory, [("new4", 4)]))["new4"]
    a1 = normal.tracks.segment_ids["a1"]
    await insert_recommendation(db_engine, embedding_row(normal))
    await insert_recommendation(
        db_engine,
        designated_row(normal, scene_id=normal.books.scene_ids["t1"], embedding_model_id=new4),
    )
    params = {"reader": normal.users["reader"], "book_a": BOOK_A, "a1": a1}
    before = await table_counts(db_engine)

    violations = [await rejection(db_engine, statement, **params) for statement, _ in DELETES]
    after_rejections = await table_counts(db_engine)
    await execute(db_engine, "DELETE FROM recommendations")
    for statement, _ in DELETES:
        await execute(db_engine, statement, **params)

    async with db_engine.connect() as connection:
        left = {
            "reader": await connection.scalar(
                text("SELECT count(*) FROM users WHERE id = :id"), {"id": normal.users["reader"]}
            ),
            "book_a": await connection.scalar(
                text("SELECT count(*) FROM books WHERE id = :id"), {"id": BOOK_A}
            ),
            "track_a": await connection.scalar(
                text("SELECT count(*) FROM tracks WHERE id = 'track_a'")
            ),
            "a1": await connection.scalar(
                text("SELECT count(*) FROM track_segments WHERE id = :id"), {"id": a1}
            ),
            "new4": await connection.scalar(
                text("SELECT count(*) FROM embedding_models WHERE name = 'new4'")
            ),
        }

    # 전제: 기록 둘이 있고, 지울 대상이 모두 있다.
    assert before["recommendations"] == 2
    for violation, (statement, constraints) in zip(violations, DELETES, strict=True):
        assert violation.kind is ForeignKeyViolationError, statement
        assert violation.constraint in constraints, (statement, violation)
    assert after_rejections == before
    assert left == dict.fromkeys(left, 0)


# --- TC-7.3.14 의존 방향 ------------------------------------------------------------------


def test_models_file_does_not_import_playback() -> None:
    """TC-7.3.14. app/recommendation/models.py는 app/playback/을 import하지 않는다.

    선곡 기록과 반응 기록은 포트로만 서로를 쓴다(docs/ARCHITECTURE.md 8절, ADR-078).
    """
    path = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "models.py"
    imported = imported_modules(path)

    # 전제: 도우미가 이 파일의 import를 찾는다.
    assert "app.core.models" in imported
    assert sorted(name for name in imported if name.split(".")[:2] == ["app", "playback"]) == []
