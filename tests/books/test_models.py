"""책 영역과 임베딩 모델의 테이블 제약과 마이그레이션 (TC-3.1.1 ~ TC-3.1.7).

스키마는 docs/ARCHITECTURE.md 6절에 있다. 이 step에는 repository가 없으므로 행은 SQL로 넣는다.
데이터베이스가 기본값을 주는 컬럼(`id`, `created_at`)은 적지 않는다.

TC-3.1.2 ~ TC-3.1.7은 마이그레이션을 끝까지 적용한 데이터베이스(`clean_db`)에서 한다. `clean_db`는
`embedding_models`에 마이그레이션이 넣은 두 모델만 남겨 둔다(tests/support/embedding_models.py).

거부될 때에는 예외가 났다는 것만 보지 않고, 데이터베이스가 알려 준 위반의 종류와 제약의 이름까지
확인한다. 그러지 않으면 다른 이유로 거부된 것도 통과한다.
"""

import asyncio
import json
import uuid
from typing import NamedTuple

import asyncpg
import pytest
from alembic import command
from asyncpg.exceptions import CheckViolationError, ForeignKeyViolationError, UniqueViolationError
from sqlalchemy import make_url, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testcontainers.community.postgres import PostgresContainer

from app.core.database import create_engine
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.postgres import alembic_config

pytestmark = pytest.mark.integration

# 이 Epic의 마이그레이션과 그 바로 앞의 리비전(Epic 1의 마이그레이션). head가 아니라 이름으로
# 가리킨다. 뒤의 Epic이 리비전을 더해도 이 Epic의 리비전만 되돌렸다가 올리기 위해서다.
BOOKS_REVISION = "e4251c1bcbc8"
AUTH_REVISION = "8bb879ed9e41"
BOOK_TABLES = frozenset(
    {"embedding_models", "books", "book_versions", "chapters", "scenes", "scene_embeddings"}
)
AUTH_TABLES = frozenset({"allowed_emails", "users", "login_sessions"})

INSERT_BOOK = (
    "INSERT INTO books (id, title, author, language, updated_at) "
    "VALUES (:id, '견본 소설', '견본 작가', 'ko', now())"
)
INSERT_VERSION = (
    "INSERT INTO book_versions (book_id, version_no, is_current) "
    "VALUES (:book_id, :version_no, :is_current)"
)
INSERT_CHAPTER = (
    "INSERT INTO chapters "
    "(book_version_id, chapter_no, title, first_sentence_idx, last_sentence_idx, content) "
    "VALUES (:book_version_id, :chapter_no, :title, :first_sentence_idx, :last_sentence_idx, "
    "CAST(:content AS jsonb))"
)
# 챕터의 본문(docs/ARCHITECTURE.md 6절). 이 파일의 테스트는 그 안을 보지 않는다.
CHAPTER_CONTENT = json.dumps({"paragraphs": [{"paragraph_idx": 0, "sentences": []}]})
INSERT_SCENE = (
    "INSERT INTO scenes "
    "(book_version_id, external_id, start_sentence_idx, end_sentence_idx, caption, "
    "mentioned_tracks) "
    "VALUES (:book_version_id, :external_id, :start_sentence_idx, :end_sentence_idx, "
    "'slow, melancholic solo piano', CAST('[]' AS jsonb))"
)
INSERT_SCENE_EMBEDDING = (
    "INSERT INTO scene_embeddings (scene_id, embedding_model_id, embedding) "
    "VALUES (:scene_id, (SELECT id FROM embedding_models WHERE name = :model), "
    "CAST(CAST(:embedding AS text) AS vector))"
)


async def execute(engine: AsyncEngine, statement: str, **params: object) -> None:
    """문장 하나를 한 트랜잭션으로 실행하고 커밋한다."""
    async with engine.begin() as connection:
        await connection.execute(text(statement), params)


class Violation(NamedTuple):
    """데이터베이스가 알려 준 제약 위반. kind는 위반의 종류에 대응하는 asyncpg의 예외 클래스다."""

    kind: type[asyncpg.PostgresError]
    constraint: str | None


async def rejection(engine: AsyncEngine, statement: str, **params: object) -> Violation:
    """문장이 무결성 제약 위반으로 거부되는지 보고, 데이터베이스가 알려 준 위반을 돌려준다."""
    with pytest.raises(IntegrityError) as caught:
        await execute(engine, statement, **params)
    # SQLAlchemy는 asyncpg의 예외를 DBAPI의 예외로 감싸고, 원래의 예외를 __cause__에 둔다.
    assert caught.value.orig is not None
    cause = caught.value.orig.__cause__
    assert isinstance(cause, asyncpg.PostgresError)
    return Violation(kind=type(cause), constraint=cause.as_dict().get("constraint_name"))


def unit_vector(dim: int, hot: int) -> str:
    """`hot`번째 값만 1인, 길이 1의 벡터를 pgvector의 텍스트 표현으로."""
    return "[" + ",".join("1" if i == hot else "0" for i in range(dim)) + "]"


async def insert_version(
    connection: AsyncConnection, book_id: str, version_no: int, *, is_current: bool
) -> uuid.UUID:
    version_id = await connection.scalar(
        text(f"{INSERT_VERSION} RETURNING id"),
        {"book_id": book_id, "version_no": version_no, "is_current": is_current},
    )
    assert isinstance(version_id, uuid.UUID)
    return version_id


async def insert_scene(
    connection: AsyncConnection, book_version_id: uuid.UUID, external_id: str
) -> uuid.UUID:
    scene_id = await connection.scalar(
        text(f"{INSERT_SCENE} RETURNING id"),
        {
            "book_version_id": book_version_id,
            "external_id": external_id,
            "start_sentence_idx": 0,
            "end_sentence_idx": 2,
        },
    )
    assert isinstance(scene_id, uuid.UUID)
    return scene_id


class StoredBook(NamedTuple):
    """insert_book_with_contents()가 넣은 책의 ID와, 그 책에 딸린 행의 ID."""

    book_id: str
    version_ids: list[uuid.UUID]
    scene_ids: list[uuid.UUID]


async def insert_book_with_contents(engine: AsyncEngine, book_id: str) -> StoredBook:
    """책 한 권을 버전 둘(옛 버전, 현재 버전), 버전마다 챕터 둘과 장면 둘, 장면마다 등록된 두 모델의
    벡터까지 넣는다. 그래서 책 한 권은 버전 2, 챕터 4, 장면 4, 벡터 8행이다.
    """
    version_ids: list[uuid.UUID] = []
    scene_ids: list[uuid.UUID] = []
    async with engine.begin() as connection:
        await connection.execute(text(INSERT_BOOK), {"id": book_id})
        for version_no in (1, 2):
            version_id = await insert_version(
                connection, book_id, version_no, is_current=version_no == 2
            )
            version_ids.append(version_id)
            await connection.execute(
                text(INSERT_CHAPTER),
                [
                    {
                        "book_version_id": version_id,
                        "chapter_no": 1,
                        "title": "제1장",
                        "first_sentence_idx": 0,
                        "last_sentence_idx": 5,
                        "content": CHAPTER_CONTENT,
                    },
                    {
                        "book_version_id": version_id,
                        "chapter_no": 2,
                        "title": "제2장",
                        "first_sentence_idx": 6,
                        "last_sentence_idx": 9,
                        "content": CHAPTER_CONTENT,
                    },
                ],
            )
            for external_id in ("s1", "s2"):
                scene_id = await insert_scene(connection, version_id, external_id)
                scene_ids.append(scene_id)
                await connection.execute(
                    text(INSERT_SCENE_EMBEDDING),
                    [
                        {"scene_id": scene_id, "model": name, "embedding": unit_vector(dim, hot)}
                        for hot, (name, dim) in enumerate(SEEDED_EMBEDDING_MODELS)
                    ],
                )
    return StoredBook(book_id, version_ids, scene_ids)


async def row_counts(engine: AsyncEngine, book: StoredBook) -> dict[str, int]:
    """그 책에 딸린 행의 수를 테이블마다 센다. 지우기 전에 기록해 둔 ID로 센다."""
    queries = {
        "books": ("SELECT count(*) FROM books WHERE id = :ids", book.book_id),
        "book_versions": (
            "SELECT count(*) FROM book_versions WHERE id = ANY(:ids)",
            book.version_ids,
        ),
        "chapters": (
            "SELECT count(*) FROM chapters WHERE book_version_id = ANY(:ids)",
            book.version_ids,
        ),
        "scenes": ("SELECT count(*) FROM scenes WHERE id = ANY(:ids)", book.scene_ids),
        "scene_embeddings": (
            "SELECT count(*) FROM scene_embeddings WHERE scene_id = ANY(:ids)",
            book.scene_ids,
        ),
    }
    async with engine.connect() as connection:
        return {
            table: int(await connection.scalar(text(query), {"ids": ids}) or 0)
            for table, (query, ids) in queries.items()
        }


async def embedding_model_rows(engine: AsyncEngine) -> list[tuple[int, str, int]]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT id, name, dim FROM embedding_models ORDER BY name")
        )
        return [(model_id, name, dim) for model_id, name, dim in rows]


# --- TC-3.1.1 ---------------------------------------------------------------


class SchemaState(NamedTuple):
    tables: frozenset[str]
    has_vector: bool
    embedding_models: tuple[tuple[str, int], ...]


async def schema_state(url: str) -> SchemaState:
    """책 영역과 Epic 1의 테이블 가운데 있는 것, vector 확장이 있는지, 등록된 임베딩 모델."""
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            tables = frozenset(
                (
                    await connection.execute(
                        text(
                            "SELECT tablename FROM pg_tables "
                            "WHERE schemaname = 'public' AND tablename = ANY(:names)"
                        ),
                        {"names": sorted(BOOK_TABLES | AUTH_TABLES)},
                    )
                ).scalars()
            )
            has_vector = await connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            models: tuple[tuple[str, int], ...] = ()
            if "embedding_models" in tables:
                rows = await connection.execute(
                    text("SELECT name, dim FROM embedding_models ORDER BY name")
                )
                models = tuple((name, dim) for name, dim in rows)
            return SchemaState(tables, bool(has_vector), models)
    finally:
        await engine.dispose()


async def execute_autocommit(url: str, statement: str) -> None:
    """트랜잭션 밖에서 실행해야 하는 문장(CREATE DATABASE, DROP DATABASE)을 실행한다."""
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:
            connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


def test_migration_creates_book_tables_with_seeded_models_and_downgrades_cleanly(
    postgres_container: PostgresContainer,
) -> None:
    """이 Epic의 마이그레이션을 올리고, 한 단계 되돌렸다가, 다시 올린다.

    `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. `clean_db`는 모델 두
    개를 다시 넣으므로, 그 위에서 보면 마이그레이션이 모델을 넣지 않아도 통과한다. 그리고 되돌리는
    도중에 실패하면 함께 쓰는 데이터베이스에 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨진다.

    동기 테스트로 둔다. migrations/env.py가 asyncio.run()을 부르므로, 이벤트 루프가 도는 비동기
    테스트 안에서는 Alembic 명령을 부를 수 없다.
    """
    admin_url = postgres_container.get_connection_url()
    database = f"books_migration_{uuid.uuid4().hex}"
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    config = alembic_config(url)

    asyncio.run(execute_autocommit(admin_url, f'CREATE DATABASE "{database}"'))
    try:
        command.upgrade(config, BOOKS_REVISION)
        after_first_upgrade = asyncio.run(schema_state(url))
        command.downgrade(config, AUTH_REVISION)
        after_downgrade = asyncio.run(schema_state(url))
        command.upgrade(config, BOOKS_REVISION)
        after_upgrade = asyncio.run(schema_state(url))
    finally:
        # 남은 연결이 있어도 지울 수 있게 FORCE를 붙인다.
        asyncio.run(
            execute_autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        )

    upgraded = SchemaState(BOOK_TABLES | AUTH_TABLES, True, SEEDED_EMBEDDING_MODELS)
    assert after_first_upgrade == upgraded
    assert after_downgrade == SchemaState(AUTH_TABLES, True, ())
    assert after_upgrade == upgraded


# --- TC-3.1.2 ---------------------------------------------------------------


@pytest.mark.parametrize(
    "book_id", ["unsu-joeun-nal", "a1", "a" * 64], ids=["hyphenated", "digit", "64-chars"]
)
async def test_books_accepts_well_formed_id(db_engine: AsyncEngine, book_id: str) -> None:
    await execute(db_engine, INSERT_BOOK, id=book_id)

    async with db_engine.connect() as connection:
        stored = (await connection.execute(text("SELECT id FROM books"))).scalars().all()
    assert stored == [book_id]


@pytest.mark.parametrize(
    "book_id",
    ["Sample", "a_b", "a--b", "-a", "a-", "", "a" * 65],
    ids=["uppercase", "underscore", "double-hyphen", "leading", "trailing", "empty", "65-chars"],
)
async def test_books_rejects_malformed_id(db_engine: AsyncEngine, book_id: str) -> None:
    violation = await rejection(db_engine, INSERT_BOOK, id=book_id)

    assert violation == Violation(CheckViolationError, "ck_books_id_format")


# --- TC-3.1.3 ---------------------------------------------------------------


async def test_book_versions_rejects_duplicate_version_no(db_engine: AsyncEngine) -> None:
    await execute(db_engine, INSERT_BOOK, id="sample-novel")
    await execute(db_engine, INSERT_VERSION, book_id="sample-novel", version_no=1, is_current=False)

    violation = await rejection(
        db_engine, INSERT_VERSION, book_id="sample-novel", version_no=1, is_current=False
    )

    assert violation == Violation(UniqueViolationError, "uq_book_versions_book_id_version_no")


async def test_book_versions_rejects_second_current_version(db_engine: AsyncEngine) -> None:
    await execute(db_engine, INSERT_BOOK, id="sample-novel")
    await execute(db_engine, INSERT_VERSION, book_id="sample-novel", version_no=1, is_current=True)

    violation = await rejection(
        db_engine, INSERT_VERSION, book_id="sample-novel", version_no=2, is_current=True
    )

    assert violation == Violation(UniqueViolationError, "uq_book_versions_book_id_where_current")


async def test_book_versions_accepts_old_versions_and_one_current_version_per_book(
    db_engine: AsyncEngine,
) -> None:
    await execute(db_engine, INSERT_BOOK, id="sample-novel")
    await execute(db_engine, INSERT_BOOK, id="other-novel")
    rows = [
        ("sample-novel", 1, False),
        ("sample-novel", 2, False),
        ("sample-novel", 3, True),
        ("other-novel", 1, True),
    ]
    for book_id, version_no, is_current in rows:
        await execute(
            db_engine,
            INSERT_VERSION,
            book_id=book_id,
            version_no=version_no,
            is_current=is_current,
        )

    async with db_engine.connect() as connection:
        stored = await connection.execute(
            text(
                "SELECT book_id, version_no, is_current FROM book_versions "
                "ORDER BY book_id DESC, version_no"
            )
        )
        assert [tuple(row) for row in stored] == rows


# --- TC-3.1.4 ---------------------------------------------------------------


async def test_scenes_rejects_duplicate_external_id_in_one_version(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.begin() as connection:
        await connection.execute(text(INSERT_BOOK), {"id": "sample-novel"})
        version_id = await insert_version(connection, "sample-novel", 1, is_current=True)
        await insert_scene(connection, version_id, "s1")

    violation = await rejection(
        db_engine,
        INSERT_SCENE,
        book_version_id=version_id,
        external_id="s1",
        start_sentence_idx=4,
        end_sentence_idx=5,
    )

    assert violation == Violation(UniqueViolationError, "uq_scenes_book_version_id_external_id")


async def test_scenes_accepts_same_external_id_in_different_versions(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.begin() as connection:
        await connection.execute(text(INSERT_BOOK), {"id": "sample-novel"})
        old_version_id = await insert_version(connection, "sample-novel", 1, is_current=False)
        new_version_id = await insert_version(connection, "sample-novel", 2, is_current=True)
        await insert_scene(connection, old_version_id, "s1")
        await insert_scene(connection, new_version_id, "s1")

    async with db_engine.connect() as connection:
        stored = await connection.execute(text("SELECT book_version_id, external_id FROM scenes"))
        assert set(map(tuple, stored)) == {(old_version_id, "s1"), (new_version_id, "s1")}


# --- TC-3.1.5 ---------------------------------------------------------------


async def test_embedding_models_rejects_duplicate_name(db_engine: AsyncEngine) -> None:
    violation = await rejection(
        db_engine, "INSERT INTO embedding_models (name, dim) VALUES ('muq-mulan', 512)"
    )

    assert violation == Violation(UniqueViolationError, "uq_embedding_models_name")


async def test_embedding_models_rejects_zero_dim(db_engine: AsyncEngine) -> None:
    violation = await rejection(
        db_engine, "INSERT INTO embedding_models (name, dim) VALUES ('zero-model', 0)"
    )

    assert violation == Violation(CheckViolationError, "ck_embedding_models_dim_range")
    # 차원이 1인 모델은 들어간다.
    await execute(db_engine, "INSERT INTO embedding_models (name, dim) VALUES ('one-model', 1)")


async def test_embedding_models_rejects_dim_that_pgvector_cannot_store(
    db_engine: AsyncEngine,
) -> None:
    """pgvector의 vector는 16000차원까지 담는다(ADR-050). 그보다 큰 차원의 모델은 등록되지 않는다.

    등록되면 그 모델의 묶음은 검증을 통과한 뒤 저장할 때마다 위치 없는 500이 된다.
    """
    violation = await rejection(
        db_engine, "INSERT INTO embedding_models (name, dim) VALUES ('huge-model', 16001)"
    )

    assert violation == Violation(CheckViolationError, "ck_embedding_models_dim_range")
    # 차원이 16000인 모델은 들어간다.
    await execute(
        db_engine, "INSERT INTO embedding_models (name, dim) VALUES ('largest-model', 16000)"
    )
    # 상한의 근거: pgvector는 16000차원의 벡터는 만들고 16001차원의 벡터는 만들지 못한다.
    to_vector = text("SELECT vector_dims(CAST(CAST(:embedding AS text) AS vector))")
    async with db_engine.connect() as connection:
        made = await connection.execute(to_vector, {"embedding": unit_vector(16000, 0)})
        assert made.scalar_one() == 16000
    with pytest.raises(DBAPIError):
        async with db_engine.connect() as connection:
            await connection.execute(to_vector, {"embedding": unit_vector(16001, 0)})


# --- TC-3.1.6 ---------------------------------------------------------------


async def test_deleting_book_deletes_its_versions_chapters_scenes_and_vectors(
    db_engine: AsyncEngine,
) -> None:
    deleted = await insert_book_with_contents(db_engine, "sample-novel")
    kept = await insert_book_with_contents(db_engine, "other-novel")
    full = {"books": 1, "book_versions": 2, "chapters": 4, "scenes": 4, "scene_embeddings": 8}
    assert await row_counts(db_engine, deleted) == full
    assert await row_counts(db_engine, kept) == full
    models_before = await embedding_model_rows(db_engine)

    await execute(db_engine, "DELETE FROM books WHERE id = :id", id="sample-novel")

    assert await row_counts(db_engine, deleted) == dict.fromkeys(full, 0)
    assert await row_counts(db_engine, kept) == full
    assert await embedding_model_rows(db_engine) == models_before


# --- TC-3.1.7 ---------------------------------------------------------------


async def test_model_with_vectors_cannot_be_deleted_until_the_book_is_gone(
    db_engine: AsyncEngine,
) -> None:
    book = await insert_book_with_contents(db_engine, "sample-novel")
    count_muq_vectors = (
        "SELECT count(*) FROM scene_embeddings e "
        "JOIN embedding_models m ON m.id = e.embedding_model_id WHERE m.name = 'muq-mulan'"
    )
    delete_muq = "DELETE FROM embedding_models WHERE name = 'muq-mulan'"

    violation = await rejection(db_engine, delete_muq)

    assert violation == Violation(
        ForeignKeyViolationError, "fk_scene_embeddings_embedding_model_id_embedding_models"
    )
    async with db_engine.connect() as connection:
        assert await connection.scalar(text(count_muq_vectors)) == 4
    assert (await row_counts(db_engine, book))["scene_embeddings"] == 8

    await execute(db_engine, "DELETE FROM books WHERE id = :id", id="sample-novel")
    await execute(db_engine, delete_muq)

    assert [name for _, name, _ in await embedding_model_rows(db_engine)] == ["test-random"]
