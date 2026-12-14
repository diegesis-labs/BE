"""음악 영역의 테이블 제약과 마이그레이션 (TC-5.1.1 ~ TC-5.1.7).

스키마는 docs/ARCHITECTURE.md 6절의 음악 영역에 있다. 이 step에는 저장소(repository)가 없으므로 행은
SQL로 넣는다. 데이터베이스가 기본값을 주는 컬럼(`id`, `created_at`, `is_excluded`)은 적지 않는다.

TC-5.1.2 ~ TC-5.1.7은 마이그레이션을 끝까지 적용한 데이터베이스(`clean_db`)에서 한다. `clean_db`는
`embedding_models`에 마이그레이션이 넣은 두 모델만 남겨 둔다(tests/support/embedding_models.py).

거부될 때에는 예외가 났다는 것만 보지 않고, 데이터베이스가 알려 준 위반의 종류와 제약의 이름까지
확인한다. 그러지 않으면 다른 이유로 거부된 것도 통과한다.
"""

import asyncio
import json
import re
import uuid
from pathlib import Path
from typing import NamedTuple, cast

import asyncpg
import pytest
from alembic import command
from asyncpg.exceptions import CheckViolationError, ForeignKeyViolationError, UniqueViolationError
from sqlalchemy import Table, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testcontainers.community.postgres import PostgresContainer

from app.admin.music_validation import ALLOWED_LICENSES
from app.core.database import create_engine
from app.music.models import TrackModel
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.imports import imported_modules
from tests.support.postgres import alembic_config

pytestmark = pytest.mark.integration

# 이 Epic의 마이그레이션과 그 바로 앞의 리비전(Epic 3의 마이그레이션). head가 아니라 이름으로
# 가리킨다. 뒤의 Epic이 리비전을 더해도 이 Epic의 리비전만 되돌렸다가 올리기 위해서다.
MUSIC_REVISION = "7ef6be8f2470"
BOOKS_REVISION = "e4251c1bcbc8"
MUSIC_TABLES = frozenset({"tracks", "track_versions", "track_segments", "segment_embeddings"})
BOOK_TABLES = frozenset(
    {"embedding_models", "books", "book_versions", "chapters", "scenes", "scene_embeddings"}
)
AUTH_TABLES = frozenset({"allowed_emails", "users", "login_sessions"})

INSERT_TRACK = (
    "INSERT INTO tracks "
    "(id, title, artist, duration_ms, license, attribution, storage_key, updated_at) "
    "VALUES (:id, :title, :artist, :duration_ms, :license, :attribution, :storage_key, now())"
)
INSERT_VERSION = (
    "INSERT INTO track_versions (track_id, version_no, is_current) "
    "VALUES (:track_id, :version_no, :is_current)"
)
INSERT_SEGMENT = (
    "INSERT INTO track_segments "
    "(track_version_id, external_id, start_ms, end_ms, valence, arousal, tags, gems) "
    "VALUES (:track_version_id, :external_id, :start_ms, :end_ms, :valence, :arousal, "
    "CAST(:tags AS jsonb), CAST(:gems AS jsonb))"
)
INSERT_SEGMENT_EMBEDDING = (
    "INSERT INTO segment_embeddings (segment_id, embedding_model_id, embedding) "
    "VALUES (:segment_id, (SELECT id FROM embedding_models WHERE name = :model), "
    "CAST(CAST(:embedding AS text) AS vector))"
)


def track_params(track_id: str, **overrides: object) -> dict[str, object]:
    """`tracks`에 넣을 한 행의 값. 음원 키는 곡 ID에서 만든다(ADR-062)."""
    params: dict[str, object] = {
        "id": track_id,
        "title": "Quiet Streets",
        "artist": "Example Artist",
        "duration_ms": 180000,
        "license": "CC-BY-4.0",
        "attribution": "Quiet Streets by Example Artist, CC BY 4.0",
        "storage_key": f"audio/{track_id}.mp3",
    }
    params.update(overrides)
    return params


def segment_params(
    track_version_id: uuid.UUID, external_id: str, start_ms: int, end_ms: int
) -> dict[str, object]:
    """`track_segments`에 넣을 한 행의 값. 평가 라벨 네 컬럼은 비워 둔다."""
    return {
        "track_version_id": track_version_id,
        "external_id": external_id,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "valence": None,
        "arousal": None,
        "tags": None,
        "gems": None,
    }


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
    connection: AsyncConnection, track_id: str, version_no: int, *, is_current: bool
) -> uuid.UUID:
    version_id = await connection.scalar(
        text(f"{INSERT_VERSION} RETURNING id"),
        {"track_id": track_id, "version_no": version_no, "is_current": is_current},
    )
    assert isinstance(version_id, uuid.UUID)
    return version_id


async def insert_segment(connection: AsyncConnection, params: dict[str, object]) -> uuid.UUID:
    segment_id = await connection.scalar(text(f"{INSERT_SEGMENT} RETURNING id"), params)
    assert isinstance(segment_id, uuid.UUID)
    return segment_id


class SampleSegment(NamedTuple):
    external_id: str
    start_ms: int
    end_ms: int
    valence: float | None = None
    arousal: float | None = None
    tags: list[str] | None = None
    gems: list[str] | None = None


class SampleTrack(NamedTuple):
    track_id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    segments: tuple[SampleSegment, ...]


# 정상 묶음의 곡(docs/backlog/epic-5/testcase.md의 머리). track_c에는 구간이 없다.
TRACK_A = SampleTrack(
    "track_a",
    "Quiet Streets",
    "Example Artist",
    180000,
    "CC-BY-4.0",
    "Quiet Streets by Example Artist, CC BY 4.0",
    (
        SampleSegment("a1", 0, 40000),
        SampleSegment("a2", 40000, 95000, 0.25, -0.5, ["calm", "soft"], ["peacefulness"]),
    ),
)
TRACK_B = SampleTrack(
    "track_b",
    "Moonlight Sonata",
    "Example Pianist",
    240000,
    "CC-PDM-1.0",
    "Moonlight Sonata, performed by Example Pianist",
    (SampleSegment("b1", 10000, 70000),),
)
TRACK_C = SampleTrack(
    "track_c",
    "Empty Room",
    "Example Artist",
    60000,
    "CC0-1.0",
    "Empty Room by Example Artist",
    (),
)
NORMAL_BUNDLE_TRACKS = (TRACK_A, TRACK_B, TRACK_C)


class StoredTrack(NamedTuple):
    """insert_track_with_contents()가 넣은 곡의 ID와, 그 곡에 딸린 행의 ID."""

    track_id: str
    version_ids: list[uuid.UUID]
    segment_ids: list[uuid.UUID]


async def insert_track_with_contents(engine: AsyncEngine, track: SampleTrack) -> StoredTrack:
    """곡 하나를 버전 1(현재 버전)과 그 구간, 구간마다 `muq-mulan`의 512차원 벡터까지 넣는다."""
    segment_ids: list[uuid.UUID] = []
    async with engine.begin() as connection:
        await connection.execute(
            text(INSERT_TRACK),
            track_params(
                track.track_id,
                title=track.title,
                artist=track.artist,
                duration_ms=track.duration_ms,
                license=track.license,
                attribution=track.attribution,
            ),
        )
        version_id = await insert_version(connection, track.track_id, 1, is_current=True)
        for hot, segment in enumerate(track.segments):
            params = segment_params(
                version_id, segment.external_id, segment.start_ms, segment.end_ms
            )
            params.update(
                valence=segment.valence,
                arousal=segment.arousal,
                tags=None if segment.tags is None else json.dumps(segment.tags),
                gems=None if segment.gems is None else json.dumps(segment.gems),
            )
            segment_id = await insert_segment(connection, params)
            segment_ids.append(segment_id)
            await connection.execute(
                text(INSERT_SEGMENT_EMBEDDING),
                {
                    "segment_id": segment_id,
                    "model": "muq-mulan",
                    "embedding": unit_vector(512, hot),
                },
            )
    return StoredTrack(track.track_id, [version_id], segment_ids)


async def row_counts(engine: AsyncEngine, track: StoredTrack) -> dict[str, int]:
    """그 곡에 딸린 행의 수를 테이블마다 센다. 지우기 전에 기록해 둔 ID로 센다."""
    queries = {
        "tracks": ("SELECT count(*) FROM tracks WHERE id = :ids", track.track_id),
        "track_versions": (
            "SELECT count(*) FROM track_versions WHERE id = ANY(:ids)",
            track.version_ids,
        ),
        "track_segments": (
            "SELECT count(*) FROM track_segments WHERE id = ANY(:ids)",
            track.segment_ids,
        ),
        "segment_embeddings": (
            "SELECT count(*) FROM segment_embeddings WHERE segment_id = ANY(:ids)",
            track.segment_ids,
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


# --- TC-5.1.1 ---------------------------------------------------------------


class SchemaState(NamedTuple):
    tables: frozenset[str]
    has_vector: bool
    embedding_models: tuple[tuple[str, int], ...]
    book_ids: tuple[str, ...]


async def schema_state(url: str) -> SchemaState:
    """음악, 책, Epic 1의 테이블 가운데 있는 것, vector 확장이 있는지, 등록된 임베딩 모델, 책의 ID.

    책의 ID는 되돌리기가 책 영역의 행을 건드리지 않았는지 보려고 함께 읽는다.
    """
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
                        {"names": sorted(MUSIC_TABLES | BOOK_TABLES | AUTH_TABLES)},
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
            book_ids: tuple[str, ...] = ()
            if "books" in tables:
                ids = await connection.execute(text("SELECT id FROM books ORDER BY id"))
                book_ids = tuple(ids.scalars())
            return SchemaState(tables, bool(has_vector), models, book_ids)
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


async def insert_book(url: str, book_id: str) -> None:
    engine = create_engine(url)
    try:
        await execute(
            engine,
            "INSERT INTO books (id, title, author, language, updated_at) "
            "VALUES (:id, '견본 소설', '견본 작가', 'ko', now())",
            id=book_id,
        )
    finally:
        await engine.dispose()


def test_migration_creates_music_tables_and_downgrade_leaves_earlier_epics_alone(
    postgres_container: PostgresContainer,
) -> None:
    """이 Epic의 마이그레이션을 올리고, 한 단계 되돌렸다가, 다시 올린다.

    `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 되돌리는 도중에
    실패하면 함께 쓰는 데이터베이스에 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨지기 때문이다.

    올린 뒤에 책을 한 권 넣어 둔다. 되돌리기가 책 영역의 테이블을 지우거나 비우면 드러난다.

    동기 테스트로 둔다. migrations/env.py가 asyncio.run()을 부르므로, 이벤트 루프가 도는 비동기
    테스트 안에서는 Alembic 명령을 부를 수 없다.
    """
    admin_url = postgres_container.get_connection_url()
    database = f"music_migration_{uuid.uuid4().hex}"
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    config = alembic_config(url)

    asyncio.run(execute_autocommit(admin_url, f'CREATE DATABASE "{database}"'))
    try:
        command.upgrade(config, MUSIC_REVISION)
        asyncio.run(insert_book(url, "sample-novel"))
        after_first_upgrade = asyncio.run(schema_state(url))
        command.downgrade(config, BOOKS_REVISION)
        after_downgrade = asyncio.run(schema_state(url))
        command.upgrade(config, MUSIC_REVISION)
        after_upgrade = asyncio.run(schema_state(url))
    finally:
        # 남은 연결이 있어도 지울 수 있게 FORCE를 붙인다.
        asyncio.run(
            execute_autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        )

    upgraded = SchemaState(
        MUSIC_TABLES | BOOK_TABLES | AUTH_TABLES, True, SEEDED_EMBEDDING_MODELS, ("sample-novel",)
    )
    assert after_first_upgrade == upgraded
    assert after_downgrade == SchemaState(
        BOOK_TABLES | AUTH_TABLES, True, SEEDED_EMBEDDING_MODELS, ("sample-novel",)
    )
    assert after_upgrade == upgraded


# 음악 영역의 컬럼: (테이블, 컬럼) → (타입, NOT NULL). docs/ARCHITECTURE.md 6절의 그림과 같다.
# 벡터 컬럼은 차원을 고정하지 않으므로 `vector(512)`가 아니라 `vector`다.
MUSIC_COLUMNS = {
    ("tracks", "id"): ("text", True),
    ("tracks", "title"): ("text", True),
    ("tracks", "artist"): ("text", True),
    ("tracks", "duration_ms"): ("integer", True),
    ("tracks", "license"): ("text", True),
    ("tracks", "attribution"): ("text", True),
    ("tracks", "storage_key"): ("text", True),
    ("tracks", "is_excluded"): ("boolean", True),
    ("tracks", "created_at"): ("timestamp with time zone", True),
    ("tracks", "updated_at"): ("timestamp with time zone", True),
    ("track_versions", "id"): ("uuid", True),
    ("track_versions", "track_id"): ("text", True),
    ("track_versions", "version_no"): ("integer", True),
    ("track_versions", "is_current"): ("boolean", True),
    ("track_versions", "created_at"): ("timestamp with time zone", True),
    ("track_segments", "id"): ("uuid", True),
    ("track_segments", "track_version_id"): ("uuid", True),
    ("track_segments", "external_id"): ("text", True),
    ("track_segments", "start_ms"): ("integer", True),
    ("track_segments", "end_ms"): ("integer", True),
    ("track_segments", "valence"): ("real", False),
    ("track_segments", "arousal"): ("real", False),
    ("track_segments", "tags"): ("jsonb", False),
    ("track_segments", "gems"): ("jsonb", False),
    ("segment_embeddings", "segment_id"): ("uuid", True),
    ("segment_embeddings", "embedding_model_id"): ("integer", True),
    ("segment_embeddings", "embedding"): ("vector", True),
}


async def test_music_tables_have_the_columns_of_the_architecture_document(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull "
                "FROM pg_attribute a "
                "JOIN pg_class c ON c.oid = a.attrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = ANY(:names) "
                "AND a.attnum > 0 AND NOT a.attisdropped"
            ),
            {"names": sorted(MUSIC_TABLES)},
        )
        columns = {(table, column): (kind, not_null) for table, column, kind, not_null in rows}

    assert columns == MUSIC_COLUMNS


# --- TC-5.1.2 ---------------------------------------------------------------


@pytest.mark.parametrize(
    "track_id",
    ["track_0001100", "a", "a-b_c", "a" * 64],
    ids=["catalog-id", "one-char", "hyphen-underscore", "64-chars"],
)
async def test_tracks_accepts_well_formed_id_and_is_not_excluded_by_default(
    db_engine: AsyncEngine, track_id: str
) -> None:
    await execute(db_engine, INSERT_TRACK, **track_params(track_id))

    async with db_engine.connect() as connection:
        stored = await connection.execute(text("SELECT id, is_excluded FROM tracks"))
        assert [tuple(row) for row in stored] == [(track_id, False)]


@pytest.mark.parametrize(
    "track_id",
    ["Track", "a.b", "a b", "", "a" * 65],
    ids=["uppercase", "dot", "space", "empty", "65-chars"],
)
async def test_tracks_rejects_malformed_id(db_engine: AsyncEngine, track_id: str) -> None:
    violation = await rejection(db_engine, INSERT_TRACK, **track_params(track_id))

    assert violation == Violation(CheckViolationError, "ck_tracks_id_format")


# --- TC-5.1.16 --------------------------------------------------------------

# docs/AI_CONTRACT.md 3.2절의 라이선스 목록. 구현의 상수를 가져오지 않고 여기에 따로 적는다. 그래야
# 구현의 목록에서 값을 빼거나 더했을 때 테스트가 빨개진다(ADR-067).
EXPECTED_LICENSES = [
    f"CC-{kind}-{version}"
    for kind in ("BY", "BY-SA", "BY-NC", "BY-NC-SA", "BY-ND", "BY-NC-ND")
    for version in ("1.0", "2.0", "2.5", "3.0", "4.0")
] + ["CC0-1.0", "CC-PDM-1.0"]
# 라이선스 목록에 없는 표기. 대소문자, 공백, 없는 버전, 유형의 이름, CC가 아닌 라이선스.
REFUSED_LICENSES = [
    "CC BY 4.0",
    "cc-by-4.0",
    "CC-BY-5.0",
    "CC-BY-4.0 ",
    " CC-BY-4.0",
    "CC-BY",
    "CC-BY-NC-SA-2.0-FR",
    "Public Domain",
    "All Rights Reserved",
    "CC0",
    "MIT",
    "아무 말",
]


async def test_tracks_accepts_every_license_of_the_allowed_list(db_engine: AsyncEngine) -> None:
    """TC-5.1.16: 라이선스 목록의 서른두 값은 모두 들어간다."""
    for no, license_name in enumerate(EXPECTED_LICENSES):
        await execute(db_engine, INSERT_TRACK, **track_params(f"t{no}", license=license_name))

    async with db_engine.connect() as connection:
        stored = await connection.execute(text("SELECT license FROM tracks ORDER BY created_at"))
        assert sorted(row[0] for row in stored) == sorted(EXPECTED_LICENSES)


@pytest.mark.parametrize("license_name", [*REFUSED_LICENSES, ""])
async def test_tracks_rejects_license_outside_the_allowed_list(
    db_engine: AsyncEngine, license_name: str
) -> None:
    """TC-5.1.16: 라이선스 목록에 없는 값은 CHECK 제약 위반이다. SQL로 직접 넣어도 막힌다."""
    violation = await rejection(
        db_engine, INSERT_TRACK, **track_params("track_a", license=license_name)
    )

    assert violation == Violation(CheckViolationError, "ck_tracks_license_allowed")


def test_the_validation_and_the_constraint_allow_the_same_licenses() -> None:
    """TC-5.1.16: 검증의 목록과 모델의 CHECK 제약이 받는 값이 같다.

    한쪽에만 값을 더하거나 빼면 검증을 통과한 묶음이 저장에서 500이 되거나, 검증이 거부하는 값을
    SQL로는 넣을 수 있게 된다(ADR-067).
    """
    constraint = next(
        constraint
        for constraint in cast(Table, TrackModel.__table__).constraints
        if constraint.name is not None and str(constraint.name).endswith("license_allowed")
    )
    in_constraint = set(re.findall(r"'([^']*)'", str(getattr(constraint, "sqltext", ""))))

    assert in_constraint == ALLOWED_LICENSES == set(EXPECTED_LICENSES)


async def test_the_migrated_constraint_allows_the_same_licenses_as_the_validation(
    db_engine: AsyncEngine,
) -> None:
    """TC-5.1.16, 4차 리뷰 TST-1: 마이그레이션이 데이터베이스에 만든 CHECK 제약의 목록이 검증의
    목록과 같다.

    데이터베이스의 제약은 모델이 아니라 마이그레이션이 만든다. 그리고 alembic check
    (tests/core/test_database.py)는 CHECK의 내용을 견주지 않는다. 그래서 마이그레이션의 목록에만
    값을 더하면 위의 테스트들은 모두 초록이고, 검증이 거부하는 값을 SQL로는 넣을 수 있게 된다.
    """
    async with db_engine.connect() as connection:
        definition = await connection.scalar(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'tracks'::regclass AND conname = 'ck_tracks_license_allowed'"
            )
        )
    assert isinstance(definition, str)
    in_constraint = set(re.findall(r"'([^']*)'", definition))

    assert in_constraint == ALLOWED_LICENSES == set(EXPECTED_LICENSES)


async def test_tracks_rejects_zero_duration_and_accepts_one(db_engine: AsyncEngine) -> None:
    violation = await rejection(db_engine, INSERT_TRACK, **track_params("track_a", duration_ms=0))

    assert violation == Violation(CheckViolationError, "ck_tracks_duration_ms_positive")
    await execute(db_engine, INSERT_TRACK, **track_params("track_a", duration_ms=1))
    async with db_engine.connect() as connection:
        stored = await connection.execute(text("SELECT id, duration_ms FROM tracks"))
        assert [tuple(row) for row in stored] == [("track_a", 1)]


# --- TC-5.1.3 ---------------------------------------------------------------


async def test_track_versions_rejects_duplicate_version_no(db_engine: AsyncEngine) -> None:
    await execute(db_engine, INSERT_TRACK, **track_params("track_a"))
    await execute(db_engine, INSERT_VERSION, track_id="track_a", version_no=1, is_current=False)

    violation = await rejection(
        db_engine, INSERT_VERSION, track_id="track_a", version_no=1, is_current=False
    )

    assert violation == Violation(UniqueViolationError, "uq_track_versions_track_id_version_no")


async def test_track_versions_rejects_second_current_version(db_engine: AsyncEngine) -> None:
    await execute(db_engine, INSERT_TRACK, **track_params("track_a"))
    await execute(db_engine, INSERT_VERSION, track_id="track_a", version_no=1, is_current=True)

    violation = await rejection(
        db_engine, INSERT_VERSION, track_id="track_a", version_no=2, is_current=True
    )

    assert violation == Violation(UniqueViolationError, "uq_track_versions_track_id_where_current")


async def test_track_versions_accepts_old_versions_and_one_current_version_per_track(
    db_engine: AsyncEngine,
) -> None:
    await execute(db_engine, INSERT_TRACK, **track_params("track_a"))
    await execute(db_engine, INSERT_TRACK, **track_params("track_b"))
    rows = [
        ("track_a", 1, False),
        ("track_a", 2, False),
        ("track_a", 3, True),
        ("track_b", 1, True),
    ]
    for track_id, version_no, is_current in rows:
        await execute(
            db_engine,
            INSERT_VERSION,
            track_id=track_id,
            version_no=version_no,
            is_current=is_current,
        )

    async with db_engine.connect() as connection:
        stored = await connection.execute(
            text(
                "SELECT track_id, version_no, is_current FROM track_versions "
                "ORDER BY track_id, version_no"
            )
        )
        assert [tuple(row) for row in stored] == rows


# --- TC-5.1.4 ---------------------------------------------------------------


async def test_track_segments_rejects_duplicate_external_id_in_one_version(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.begin() as connection:
        await connection.execute(text(INSERT_TRACK), track_params("track_a"))
        version_id = await insert_version(connection, "track_a", 1, is_current=True)
        await insert_segment(connection, segment_params(version_id, "a1", 0, 40000))

    violation = await rejection(
        db_engine, INSERT_SEGMENT, **segment_params(version_id, "a1", 40000, 95000)
    )

    assert violation == Violation(
        UniqueViolationError, "uq_track_segments_track_version_id_external_id"
    )


async def test_track_segments_accepts_same_external_id_in_different_versions(
    db_engine: AsyncEngine,
) -> None:
    async with db_engine.begin() as connection:
        await connection.execute(text(INSERT_TRACK), track_params("track_a"))
        old_version_id = await insert_version(connection, "track_a", 1, is_current=False)
        new_version_id = await insert_version(connection, "track_a", 2, is_current=True)
        await insert_segment(connection, segment_params(old_version_id, "a1", 0, 30000))
        await insert_segment(connection, segment_params(new_version_id, "a1", 0, 40000))

    async with db_engine.connect() as connection:
        stored = await connection.execute(
            text("SELECT track_version_id, external_id FROM track_segments")
        )
        assert set(map(tuple, stored)) == {(old_version_id, "a1"), (new_version_id, "a1")}


@pytest.mark.parametrize(
    ("start_ms", "end_ms", "constraint"),
    [
        (40000, 40000, "ck_track_segments_end_ms_after_start_ms"),
        (40000, 39999, "ck_track_segments_end_ms_after_start_ms"),
        (-1, 40000, "ck_track_segments_start_ms_nonnegative"),
    ],
    ids=["empty", "reversed", "negative-start"],
)
async def test_track_segments_rejects_range_out_of_order(
    db_engine: AsyncEngine, start_ms: int, end_ms: int, constraint: str
) -> None:
    async with db_engine.begin() as connection:
        await connection.execute(text(INSERT_TRACK), track_params("track_a"))
        version_id = await insert_version(connection, "track_a", 1, is_current=True)

    violation = await rejection(
        db_engine, INSERT_SEGMENT, **segment_params(version_id, "a1", start_ms, end_ms)
    )

    assert violation == Violation(CheckViolationError, constraint)
    # 0에서 시작해 1ms인 구간은 들어간다.
    await execute(db_engine, INSERT_SEGMENT, **segment_params(version_id, "a1", 0, 1))


# --- TC-5.1.5 ---------------------------------------------------------------


async def test_tracks_rejects_two_tracks_with_the_same_storage_key(
    db_engine: AsyncEngine,
) -> None:
    await execute(db_engine, INSERT_TRACK, **track_params("track_a"))

    violation = await rejection(
        db_engine, INSERT_TRACK, **track_params("track_b", storage_key="audio/track_a.mp3")
    )

    assert violation == Violation(UniqueViolationError, "uq_tracks_storage_key")


# --- TC-5.1.6 ---------------------------------------------------------------


async def test_deleting_track_deletes_its_versions_segments_and_vectors(
    db_engine: AsyncEngine,
) -> None:
    track_a, track_b, track_c = [
        await insert_track_with_contents(db_engine, track) for track in NORMAL_BUNDLE_TRACKS
    ]
    counts_a = {"tracks": 1, "track_versions": 1, "track_segments": 2, "segment_embeddings": 2}
    counts_b = {"tracks": 1, "track_versions": 1, "track_segments": 1, "segment_embeddings": 1}
    counts_c = {"tracks": 1, "track_versions": 1, "track_segments": 0, "segment_embeddings": 0}
    assert await row_counts(db_engine, track_a) == counts_a
    assert await row_counts(db_engine, track_b) == counts_b
    assert await row_counts(db_engine, track_c) == counts_c
    models_before = await embedding_model_rows(db_engine)

    await execute(db_engine, "DELETE FROM tracks WHERE id = 'track_a'")

    assert await row_counts(db_engine, track_a) == dict.fromkeys(counts_a, 0)
    assert await row_counts(db_engine, track_b) == counts_b
    assert await row_counts(db_engine, track_c) == counts_c
    assert await embedding_model_rows(db_engine) == models_before


# --- TC-5.1.7 ---------------------------------------------------------------


async def test_model_with_segment_vectors_cannot_be_deleted_until_the_track_is_gone(
    db_engine: AsyncEngine,
) -> None:
    track = await insert_track_with_contents(db_engine, TRACK_A)
    count_muq_vectors = (
        "SELECT count(*) FROM segment_embeddings e "
        "JOIN embedding_models m ON m.id = e.embedding_model_id WHERE m.name = 'muq-mulan'"
    )
    delete_muq = "DELETE FROM embedding_models WHERE name = 'muq-mulan'"

    violation = await rejection(db_engine, delete_muq)

    assert violation == Violation(
        ForeignKeyViolationError, "fk_segment_embeddings_embedding_model_id_embedding_models"
    )
    async with db_engine.connect() as connection:
        assert await connection.scalar(text(count_muq_vectors)) == 2
    assert (await row_counts(db_engine, track))["segment_embeddings"] == 2

    await execute(db_engine, "DELETE FROM tracks WHERE id = 'track_a'")
    await execute(db_engine, delete_muq)

    assert [name for _, name, _ in await embedding_model_rows(db_engine)] == ["test-random"]


# --- TC-7.3.14 의존 방향 ------------------------------------------------------------------


def test_music_folder_does_not_import_playback() -> None:
    """TC-7.3.14. app/music/의 모든 파일은 app/playback/을 import하지 않는다.

    의존 방향은 docs/ARCHITECTURE.md 8절과 ADR-078이 정한다.

    폴더 전체를 훑으므로 나중에 더해지는 파일도 잡는다. 대상 파일을 하나로 정할 수 없어 이 폴더의
    models.py의 테스트에 붙인다.
    """
    music_dir = Path(__file__).resolve().parents[2] / "app" / "music"
    paths = sorted(music_dir.rglob("*.py"))

    # 전제: 볼 파일이 있고, 도우미가 import를 찾는다.
    assert music_dir / "repository.py" in paths
    assert "app.music.models" in imported_modules(music_dir / "repository.py")
    found = {
        path.relative_to(music_dir).as_posix(): names
        for path in paths
        if (
            names := sorted(
                name
                for name in imported_modules(path)
                if name.split(".")[:2] == ["app", "playback"]
            )
        )
    }
    assert found == {}
