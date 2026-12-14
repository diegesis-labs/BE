"""반응 기록과 좋아요, 싫어요의 테이블(playback_events, likes, dislikes)의 컬럼, 제약, 지우기,
마이그레이션 (TC-7.1.1 ~ TC-7.1.4).

스키마는 docs/ARCHITECTURE.md 6절의 기록 영역("반응 기록", "좋아요와 싫어요")에, 그렇게 정한 이유는
docs/ADR.md의 ADR-077에 있다. 저장소는 아직 없으므로 행을 SQL로 넣는다. 모델의 테스트가 저장소의
결함에 가려지지 않게 하기 위해서다.

- 컬럼, 제약, 지우기의 테스트는 마이그레이션을 끝까지 적용한 데이터베이스(`clean_db`)에서 한다.
  "정상 상태"(docs/backlog/epic-7/testcase.md 머리)의 사용자, 책, 곡은
  tests/support/recommendation.py의 도우미로 만들고(tests/recommendation/test_models.py의
  normal_state), 선곡 기록 rb1과 ra1은 recommendations에 SQL로 넣는다.
- 되돌리기의 테스트는 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 되돌리는 도중에 실패하면 함께
  쓰는 데이터베이스에 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨지기 때문이다.
- 거부될 때에는 예외가 났다는 것만 보지 않고, 데이터베이스가 알려 준 위반의 종류와 제약의 이름까지
  확인한다. 그러지 않으면 다른 이유로 거부된 것도 통과한다. 그래서 케이스마다 실제로 있는 사용자,
  선곡 기록, 곡, 구간을 가리키고, 케이스가 말한 한 곳만 바꾼다.
- Spotify 트랙 ID는 tests/support/streaming.py의 ID1, ID2만 쓴다(D-68). "등록표의 서비스마다"인
  케이스는 서비스의 이름을 적지 않고 등록표(app/core/streaming.py)에서 읽는다. 등록표에 서비스를
  더하고 streaming_service의 CHECK를 고치지 않으면 그 케이스가 빨개져야 하기 때문이다(ADR-075).
"""

import ast
import asyncio
import io
import re
import tokenize
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, get_args

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from asyncpg.exceptions import (
    CheckViolationError,
    ForeignKeyViolationError,
    UniqueViolationError,
)
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from testcontainers.community.postgres import PostgresContainer

from app.core.database import create_engine
from app.core.ports import ReactionType
from app.core.streaming import streaming_services
from tests.books.test_models import Violation, execute, execute_autocommit, rejection
from tests.recommendation.test_models import (
    INSERT_RECOMMENDATION,
    MISSING_TRACK_ID,
    MISSING_UUID,
    Normal,
    embedding_row,
    insert_reader_book_progress_and_record,
    normal_state,
)
from tests.spotify.test_models import SPOTIFY_CONNECTIONS_REVISION, insert_reader_connection
from tests.support.embedding_models import SEEDED_EMBEDDING_MODELS
from tests.support.imports import imported_modules
from tests.support.postgres import alembic_config
from tests.support.streaming import ID1, ID2

pytestmark = pytest.mark.integration

# 이 세 테이블을 만든 리비전. head가 아니라 이름으로 가리킨다. 뒤에 리비전이 더해져도 이 테스트를
# 고치지 않기 위해서다. 뒤의 step의 마이그레이션 테스트가 가져다 쓸 수 있다.
PLAYBACK_REVISION = "28b0e1c5802c"

REVISION_PATH = (
    Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / f"{PLAYBACK_REVISION}_create_playback_tables.py"
)

TABLES = ("playback_events", "likes", "dislikes")

# 테이블 → 컬럼 → (타입, NOT NULL). docs/ARCHITECTURE.md 6절의 그림과 ADR-077 그대로이며, 순서도
# 같다.
COLUMNS: dict[str, dict[str, tuple[str, bool]]] = {
    "playback_events": {
        "id": ("uuid", True),
        "recommendation_id": ("uuid", True),
        "type": ("text", True),
        "position_ms": ("integer", True),
        "created_at": ("timestamp with time zone", True),
    },
    "likes": {
        "id": ("uuid", True),
        "user_id": ("uuid", True),
        "track_id": ("text", False),
        "streaming_service": ("text", False),
        "streaming_track_id": ("text", False),
        "created_at": ("timestamp with time zone", True),
    },
    "dislikes": {
        "id": ("uuid", True),
        "user_id": ("uuid", True),
        "segment_id": ("uuid", False),
        "streaming_service": ("text", False),
        "streaming_track_id": ("text", False),
        "created_at": ("timestamp with time zone", True),
    },
}
# NULL을 받는 컬럼은 세 테이블을 통틀어 이 여섯뿐이다.
NULLABLE_COLUMNS = {
    ("likes", "track_id"),
    ("likes", "streaming_service"),
    ("likes", "streaming_track_id"),
    ("dislikes", "segment_id"),
    ("dislikes", "streaming_service"),
    ("dislikes", "streaming_track_id"),
}

TYPE_CHECK = "ck_playback_events_type_allowed"
POSITION_CHECK = "ck_playback_events_position_ms_nonnegative"
RECOMMENDATION_FK = "fk_playback_events_recommendation_id_recommendations"

EVENT_TYPES = ("started", "completed", "liked", "unliked", "disliked", "undisliked")
MAX_POSITION_MS = 2147483647  # integer의 상한

INSERT_EVENT = (
    "INSERT INTO playback_events (recommendation_id, type, position_ms) "
    "VALUES (:recommendation_id, :type, :position_ms)"
)

# 등록표에 없는 서비스의 이름. streaming_service의 CHECK가 거부해야 한다.
UNREGISTERED_SERVICE = "apple"
# 등록표의 Spotify 줄의 이름. testcase.md가 Spotify의 쌍으로 적은 케이스에 쓴다.
SPOTIFY = "spotify"


@dataclass(frozen=True)
class StateTable:
    """좋아요(likes)와 싫어요(dislikes)의 차이. 두 테이블은 대상의 열 하나만 다르다."""

    name: str
    target_column: str  # 우리 곡(likes)이나 구간(dislikes)의 열
    missing_target: object  # 아무 행도 가리키지 않는 대상의 값

    @property
    def one_target(self) -> str:
        return f"ck_{self.name}_one_target"

    @property
    def service_check(self) -> str:
        return f"ck_{self.name}_streaming_service_allowed"

    @property
    def target_unique(self) -> str:
        return f"uq_{self.name}_user_id_{self.target_column}"

    @property
    def pair_unique(self) -> str:
        return f"uq_{self.name}_user_id_streaming_service_streaming_track_id"

    @property
    def user_fk(self) -> str:
        return f"fk_{self.name}_user_id_users"

    @property
    def target_fk(self) -> str:
        referred = "tracks" if self.target_column == "track_id" else "track_segments"
        return f"fk_{self.name}_{self.target_column}_{referred}"

    @property
    def insert(self) -> str:
        return (
            f"INSERT INTO {self.name} "
            f"(user_id, {self.target_column}, streaming_service, streaming_track_id) "
            f"VALUES (:user_id, :target, :streaming_service, :streaming_track_id)"
        )


LIKES = StateTable(name="likes", target_column="track_id", missing_target=MISSING_TRACK_ID)
DISLIKES = StateTable(name="dislikes", target_column="segment_id", missing_target=MISSING_UUID)
STATE_TABLES = [LIKES, DISLIKES]


def first_target(table: StateTable, normal: Normal) -> object:
    """케이스가 대상으로 쓰는 우리 곡(track_a)이나 구간(a1)의 값."""
    return "track_a" if table is LIKES else normal.tracks.segment_ids["a1"]


# (user_id, 대상, streaming_service, streaming_track_id)
StateRow = tuple[uuid.UUID, object, str | None, str | None]


def target_row(user_id: uuid.UUID, target: object) -> StateRow:
    return (user_id, target, None, None)


def pair_row(user_id: uuid.UUID, service: str, track_id: str) -> StateRow:
    return (user_id, None, service, track_id)


def params(row: StateRow) -> dict[str, object]:
    user_id, target, service, track_id = row
    return {
        "user_id": user_id,
        "target": target,
        "streaming_service": service,
        "streaming_track_id": track_id,
    }


async def insert_state(engine: AsyncEngine, table: StateTable, row: StateRow) -> None:
    await execute(engine, table.insert, **params(row))


async def state_rows(engine: AsyncEngine, table: StateTable) -> list[StateRow]:
    """테이블의 행 전체. 새 연결로 읽고, 견주기 쉽게 정렬한다."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                f"SELECT user_id, {table.target_column} AS target, streaming_service, "
                f"streaming_track_id FROM {table.name}"
            )
        )
        return sorted(
            (
                (row.user_id, row.target, row.streaming_service, row.streaming_track_id)
                for row in rows
            ),
            key=repr,
        )


def same_rows(rows: list[StateRow], expected: list[StateRow]) -> bool:
    return rows == sorted(expected, key=repr)


async def insert_returning_id(engine: AsyncEngine, statement: str, **values: object) -> uuid.UUID:
    """문장 하나를 한 트랜잭션으로 실행하고 커밋한 뒤, 넣은 행의 id를 돌려준다."""
    async with engine.begin() as connection:
        value = await connection.scalar(text(f"{statement} RETURNING id"), values)
    assert isinstance(value, uuid.UUID)
    return value


class Records(NamedTuple):
    """reader가 s2에서 m4로 받은 목록 가운데 두 기록의 선곡 ID."""

    rb1: uuid.UUID
    ra1: uuid.UUID


async def insert_rb1_and_ra1(engine: AsyncEngine, normal: Normal) -> Records:
    """testcase.md의 rb1(track_b, b1, 1.0, 순서 2)과 ra1(track_a, a1, 0.0, 순서 4)을 넣는다.

    두 기록은 같은 후보 목록에 있다. 선곡 기록을 만드는 도우미는 뒤의 step이 만들므로, 여기에서는
    열을 직접 적는다.
    """
    candidate_list_id = uuid.uuid4()
    scene_id = normal.books.scene_ids["s2"]
    rb1 = await insert_returning_id(
        engine,
        INSERT_RECOMMENDATION,
        **embedding_row(
            normal,
            scene_id=scene_id,
            candidate_list_id=candidate_list_id,
            rank_idx=2,
            track_id="track_b",
            segment_id=normal.tracks.segment_ids["b1"],
            similarity=1.0,
        ),
    )
    ra1 = await insert_returning_id(
        engine,
        INSERT_RECOMMENDATION,
        **embedding_row(
            normal,
            scene_id=scene_id,
            candidate_list_id=candidate_list_id,
            rank_idx=4,
            track_id="track_a",
            segment_id=normal.tracks.segment_ids["a1"],
            similarity=0.0,
        ),
    )
    return Records(rb1=rb1, ra1=ra1)


async def insert_event(
    engine: AsyncEngine, recommendation_id: uuid.UUID, type_: str, position_ms: int
) -> None:
    await execute(
        engine,
        INSERT_EVENT,
        recommendation_id=recommendation_id,
        type=type_,
        position_ms=position_ms,
    )


async def event_rows(engine: AsyncEngine) -> list[tuple[uuid.UUID, str, int]]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            text("SELECT recommendation_id, type, position_ms FROM playback_events")
        )
        return sorted(
            ((row.recommendation_id, row.type, row.position_ms) for row in rows), key=repr
        )


# --- TC-7.1.1: 컬럼과 인덱스 ---------------------------------------------------------------


async def test_the_three_tables_have_the_columns_of_the_architecture_document(
    db_engine: AsyncEngine,
) -> None:
    """세 테이블의 컬럼과 그 순서와 타입이 그림과 같다. NULL을 받는 컬럼은 세 테이블을 통틀어
    여섯이다.

    데이터베이스의 기본값은 세 테이블 모두 id(gen_random_uuid())와 created_at(now())에만 있다.
    """
    async with db_engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT table_name, column_name, data_type, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = ANY(:tables) "
                    "ORDER BY table_name, ordinal_position"
                ),
                {"tables": list(TABLES)},
            )
        ).all()

    for table, columns in COLUMNS.items():
        table_rows = [row for row in rows if row.table_name == table]
        assert [row.column_name for row in table_rows] == list(columns), table
        assert {
            row.column_name: (row.data_type, row.is_nullable == "NO") for row in table_rows
        } == columns, table
        assert {row.column_name: row.column_default for row in table_rows} == {
            **dict.fromkeys(columns),
            "id": "gen_random_uuid()",
            "created_at": "now()",
        }, table
    assert {row.table_name for row in rows} == set(TABLES)
    assert {(row.table_name, row.column_name) for row in rows if row.is_nullable == "YES"} == (
        NULLABLE_COLUMNS
    )


async def test_only_the_primary_keys_and_the_unique_constraints_make_indexes(
    db_engine: AsyncEngine,
) -> None:
    """playback_events는 기본 키 하나, likes와 dislikes는 기본 키와 유니크 둘씩이다.

    인덱스의 정의를 글자 그대로 견주므로 컬럼과 그 순서도 본다. 유니크에 NULLS NOT DISTINCT를
    붙이면 정의의 끝에 그 말이 붙어 여기에서도 드러난다.
    """
    async with db_engine.connect() as connection:
        indexes = {
            row.indexname: row.indexdef
            for row in await connection.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' AND tablename = ANY(:tables)"
                ),
                {"tables": list(TABLES)},
            )
        }

    assert indexes == {
        "pk_playback_events": (
            "CREATE UNIQUE INDEX pk_playback_events ON public.playback_events USING btree (id)"
        ),
        "pk_likes": "CREATE UNIQUE INDEX pk_likes ON public.likes USING btree (id)",
        LIKES.target_unique: (
            f"CREATE UNIQUE INDEX {LIKES.target_unique} ON public.likes "
            "USING btree (user_id, track_id)"
        ),
        LIKES.pair_unique: (
            f"CREATE UNIQUE INDEX {LIKES.pair_unique} ON public.likes "
            "USING btree (user_id, streaming_service, streaming_track_id)"
        ),
        "pk_dislikes": "CREATE UNIQUE INDEX pk_dislikes ON public.dislikes USING btree (id)",
        DISLIKES.target_unique: (
            f"CREATE UNIQUE INDEX {DISLIKES.target_unique} ON public.dislikes "
            "USING btree (user_id, segment_id)"
        ),
        DISLIKES.pair_unique: (
            f"CREATE UNIQUE INDEX {DISLIKES.pair_unique} ON public.dislikes "
            "USING btree (user_id, streaming_service, streaming_track_id)"
        ),
    }


async def test_keys_and_foreign_keys_are_as_designed_and_every_foreign_key_cascades(
    db_engine: AsyncEngine,
) -> None:
    """기본 키, 유니크, 외래 키의 이름과 정의. 외래 키 다섯은 모두 ON DELETE CASCADE다.

    CHECK는 아래의 테스트가 이름으로 보고, 동작은 제약의 테스트가 본다. PostgreSQL 18은 NOT NULL도
    pg_constraint에 contype 'n'으로 싣는데, NOT NULL은 컬럼의 테스트가 보므로 여기에서는 뺀다.
    """
    async with db_engine.connect() as connection:
        constraints = {
            row.conname: (row.contype, row.definition)
            for row in await connection.execute(
                text(
                    "SELECT conname, contype::text AS contype, "
                    "pg_get_constraintdef(oid) AS definition "
                    "FROM pg_constraint "
                    "WHERE conrelid IN ('public.playback_events'::regclass, "
                    "'public.likes'::regclass, 'public.dislikes'::regclass) "
                    "AND contype NOT IN ('n', 'c')"
                )
            )
        }

    assert constraints == {
        "pk_playback_events": ("p", "PRIMARY KEY (id)"),
        RECOMMENDATION_FK: (
            "f",
            "FOREIGN KEY (recommendation_id) REFERENCES recommendations(id) ON DELETE CASCADE",
        ),
        "pk_likes": ("p", "PRIMARY KEY (id)"),
        LIKES.target_unique: ("u", "UNIQUE (user_id, track_id)"),
        LIKES.pair_unique: ("u", "UNIQUE (user_id, streaming_service, streaming_track_id)"),
        LIKES.user_fk: ("f", "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"),
        LIKES.target_fk: ("f", "FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE"),
        "pk_dislikes": ("p", "PRIMARY KEY (id)"),
        DISLIKES.target_unique: ("u", "UNIQUE (user_id, segment_id)"),
        DISLIKES.pair_unique: ("u", "UNIQUE (user_id, streaming_service, streaming_track_id)"),
        DISLIKES.user_fk: ("f", "FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE"),
        DISLIKES.target_fk: (
            "f",
            "FOREIGN KEY (segment_id) REFERENCES track_segments(id) ON DELETE CASCADE",
        ),
    }


async def test_there_are_exactly_six_check_constraints(db_engine: AsyncEngine) -> None:
    async with db_engine.connect() as connection:
        names = set(
            (
                await connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid IN ('public.playback_events'::regclass, "
                        "'public.likes'::regclass, 'public.dislikes'::regclass) "
                        "AND contype = 'c'"
                    )
                )
            ).scalars()
        )

    assert names == {
        TYPE_CHECK,
        POSITION_CHECK,
        LIKES.one_target,
        LIKES.service_check,
        DISLIKES.one_target,
        DISLIKES.service_check,
    }


# 값 목록의 CHECK를 pg_get_constraintdef가 적는 꼴. 값이 여럿인 IN은 = ANY (ARRAY['a'::text, …])로,
# 값이 하나인 IN은 = 'a'::text로 적힌다. 다른 꼴(OR로 잇거나 다른 열을 보는 것)이면 맞지 않는다.
_VALUE_LIST_CHECK = re.compile(
    r"CHECK \(\((?P<column>\w+) = "
    r"(?:ANY \(ARRAY\[(?P<values>'[^']*'::text(?:, '[^']*'::text)*)\]\)|(?P<value>'[^']*'::text))"
    r"\)\)"
)
_TEXT_LITERAL = re.compile(r"'([^']*)'::text")


def allowed_values(definition: str) -> tuple[str, set[str]]:
    """값 목록의 CHECK 정의에서 (열, 받는 값의 집합)을 읽는다. 꼴이 다르면 실패한다."""
    match = _VALUE_LIST_CHECK.fullmatch(definition)
    assert match is not None, definition
    literals = match.group("values") or match.group("value")
    return match.group("column"), set(_TEXT_LITERAL.findall(literals))


def test_allowed_values_reads_both_forms_and_rejects_other_shapes() -> None:
    """판정 함수가 두 꼴을 읽고 다른 꼴을 거부한다. 놓치면 아래의 비교가 아무것도 보지 않는다."""
    assert allowed_values("CHECK ((type = ANY (ARRAY['a'::text, 'b'::text])))") == (
        "type",
        {"a", "b"},
    )
    assert allowed_values("CHECK ((streaming_service = 'spotify'::text))") == (
        "streaming_service",
        {"spotify"},
    )
    for other in (
        "CHECK ((position_ms >= 0))",
        "CHECK (((type = 'a'::text) OR (type = 'b'::text)))",
    ):
        with pytest.raises(AssertionError):
            allowed_values(other)


async def test_value_lists_of_the_checks_match_the_reaction_type_and_the_registry(
    db_engine: AsyncEngine,
) -> None:
    """TC-7.1.2, TC-7.1.3: 마이그레이션이 만든 값 목록의 CHECK가 받는 값은 ReactionType의 여섯 값,
    등록표의 서비스와 같다(1차 리뷰 TST-1).

    값을 넣어 받는지와 목록 밖의 몇 값을 거부하는지만 보면, CHECK의 목록에 값을 더해도 초록이다.
    alembic check도 CHECK의 내용을 견주지 않는다. 그래서 데이터베이스에 실린 정의를 읽어 견준다.
    """
    async with db_engine.connect() as connection:
        definitions = {
            row.conname: row.definition
            for row in await connection.execute(
                text(
                    "SELECT conname, pg_get_constraintdef(oid) AS definition "
                    "FROM pg_constraint "
                    "WHERE conrelid IN ('public.playback_events'::regclass, "
                    "'public.likes'::regclass, 'public.dislikes'::regclass) "
                    "AND contype = 'c'"
                )
            )
        }

    assert allowed_values(definitions[TYPE_CHECK]) == ("type", set(get_args(ReactionType)))
    registered = {entry.service for entry in streaming_services()}
    for table in STATE_TABLES:
        assert allowed_values(definitions[table.service_check]) == (
            "streaming_service",
            registered,
        ), table.name


async def test_the_database_fills_the_id_and_created_at_of_the_three_tables(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    records = await insert_rb1_and_ra1(db_engine, normal)
    reader = normal.users["reader"]
    await insert_event(db_engine, records.rb1, "started", 0)
    await insert_state(db_engine, LIKES, target_row(reader, first_target(LIKES, normal)))
    await insert_state(db_engine, DISLIKES, target_row(reader, first_target(DISLIKES, normal)))

    async with db_engine.connect() as connection:
        rows = {
            table: (await connection.execute(text(f"SELECT id, created_at FROM {table}"))).one()
            for table in TABLES
        }

    for table, row in rows.items():
        assert isinstance(row.id, uuid.UUID), table
        assert row.created_at is not None, table
        assert row.created_at.tzinfo is not None, table


# --- TC-7.1.1: 되돌리기 ---------------------------------------------------------------


class SchemaState(NamedTuple):
    """되돌리기의 앞뒤에 견주는 상태."""

    tables: frozenset[str]  # public 스키마의 테이블 전체
    playback_columns: tuple[tuple[str, str, str, bool], ...]  # (테이블, 컬럼, 타입, NOT NULL)
    playback_row_counts: tuple[int, ...] | None  # TABLES의 순서. 세 테이블이 없으면 None
    embedding_models: tuple[tuple[str, int], ...]
    user_emails: tuple[str, ...]
    book_ids: tuple[str, ...]
    scene_count: int
    progress_count: int
    recommendation_count: int
    connection_count: int  # spotify_connections
    has_vector: bool


async def schema_state(url: str) -> SchemaState:
    engine = create_engine(url)
    try:
        async with engine.connect() as connection:

            async def count_rows(table: str) -> int:
                return int(await connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)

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
                        "SELECT table_name, column_name, data_type, is_nullable "
                        "FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ANY(:tables) "
                        "ORDER BY table_name, ordinal_position"
                    ),
                    {"tables": list(TABLES)},
                )
            ).all()
            row_counts = None
            if set(TABLES) <= tables:
                row_counts = tuple([await count_rows(table) for table in TABLES])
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
            has_vector = await connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            return SchemaState(
                tables=tables,
                playback_columns=tuple(
                    (row.table_name, row.column_name, row.data_type, row.is_nullable == "NO")
                    for row in columns
                ),
                playback_row_counts=row_counts,
                embedding_models=models,
                user_emails=emails,
                book_ids=book_ids,
                scene_count=await count_rows("scenes"),
                progress_count=await count_rows("reading_progress"),
                recommendation_count=await count_rows("recommendations"),
                connection_count=await count_rows("spotify_connections"),
                has_vector=bool(has_vector),
            )
    finally:
        await engine.dispose()


async def insert_reactions(url: str) -> None:
    """insert_reader_book_progress_and_record가 넣은 선곡 기록에 반응 하나를, reader에게 지정 곡의
    좋아요 하나와 싫어요 하나를 SQL로 넣는다."""
    engine = create_engine(url)
    try:
        await execute(
            engine,
            "INSERT INTO playback_events (recommendation_id, type, position_ms) "
            "SELECT id, 'started', 0 FROM recommendations",
        )
        for table, track_id in (("likes", ID1), ("dislikes", ID2)):
            await execute(
                engine,
                f"INSERT INTO {table} (user_id, streaming_service, streaming_track_id) "
                "SELECT id, :service, :track_id FROM users WHERE email = 'reader@example.com'",
                service=SPOTIFY,
                track_id=track_id,
            )
    finally:
        await engine.dispose()


def expected_columns() -> tuple[tuple[str, str, str, bool], ...]:
    return tuple(
        (table, name, kind, not_null)
        for table in sorted(COLUMNS)
        for name, (kind, not_null) in COLUMNS[table].items()
    )


def test_migration_creates_the_three_tables_and_downgrade_removes_only_them(
    postgres_container: PostgresContainer,
) -> None:
    """끝까지 올리고, 세 테이블을 만든 리비전까지 내린 뒤 한 단계 더 되돌렸다가, 다시 끝까지 올린다.

    `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 동기 테스트로 둔다.
    migrations/env.py가 asyncio.run()을 부르기 때문이다. 올린 상태에 사용자, 책, 읽은 위치, 선곡
    기록, Spotify 연결, 반응, 좋아요, 싫어요를 하나씩 넣어 두고, 되돌리기가 세 테이블 말고는 행
    하나도 건드리지 않는지 본다.

    head가 이 리비전이라고 단언하지 않고, head의 테이블 집합을 글자로 적지 않는다. 뒤에 리비전과
    테이블이 더해져도 이 테스트를 고치지 않기 위해서다.
    """
    admin_url = postgres_container.get_connection_url()
    database = f"playback_migration_{uuid.uuid4().hex}"
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    config = alembic_config(url)
    three = frozenset(TABLES)

    asyncio.run(execute_autocommit(admin_url, f'CREATE DATABASE "{database}"'))
    try:
        command.upgrade(config, "head")
        asyncio.run(insert_reader_book_progress_and_record(url))
        asyncio.run(insert_reader_connection(url))
        asyncio.run(insert_reactions(url))
        after_first_upgrade = asyncio.run(schema_state(url))
        command.downgrade(config, PLAYBACK_REVISION)
        at_this_revision = asyncio.run(schema_state(url))
        command.downgrade(config, SPOTIFY_CONNECTIONS_REVISION)
        after_downgrade = asyncio.run(schema_state(url))
        command.upgrade(config, "head")
        after_upgrade = asyncio.run(schema_state(url))
    finally:
        # 남은 연결이 있어도 지울 수 있게 FORCE를 붙인다.
        asyncio.run(
            execute_autocommit(admin_url, f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        )

    # 전제: 올린 상태에 세 테이블과 넣은 행들이 있다. 행을 넣지 못한 채로 견주면 되돌리기가 행을
    # 지워도 드러나지 않는다.
    assert three <= after_first_upgrade.tables
    assert after_first_upgrade.playback_columns == expected_columns()
    assert after_first_upgrade.playback_row_counts == (1, 1, 1)
    assert after_first_upgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_first_upgrade.user_emails == ("reader@example.com",)
    assert after_first_upgrade.book_ids == ("sample-novel",)
    assert after_first_upgrade.scene_count == 4
    assert after_first_upgrade.progress_count == 1
    assert after_first_upgrade.recommendation_count == 1
    assert after_first_upgrade.connection_count == 1
    assert after_first_upgrade.has_vector
    assert three <= at_this_revision.tables

    # 한 단계 더 되돌리면 그 직전과 견주어 세 테이블만 없어진다.
    assert not three & after_downgrade.tables
    assert after_downgrade.tables == at_this_revision.tables - three
    assert after_downgrade == at_this_revision._replace(
        tables=at_this_revision.tables - three,
        playback_columns=(),
        playback_row_counts=None,
    )
    assert {"spotify_connections", "recommendations", "users", "tracks", "embedding_models"} <= (
        after_downgrade.tables
    )
    assert after_downgrade.embedding_models == SEEDED_EMBEDDING_MODELS
    assert after_downgrade.user_emails == ("reader@example.com",)
    assert after_downgrade.book_ids == ("sample-novel",)
    assert after_downgrade.scene_count == 4
    assert after_downgrade.progress_count == 1
    assert after_downgrade.recommendation_count == 1
    assert after_downgrade.connection_count == 1
    assert after_downgrade.has_vector

    # 다시 올리면 테이블과 컬럼이 처음과 같고, 앞에서 넣은 다른 테이블의 행이 그대로다.
    assert after_upgrade.tables == after_first_upgrade.tables
    assert after_upgrade.playback_columns == after_first_upgrade.playback_columns
    assert after_upgrade.playback_row_counts == (0, 0, 0)
    assert after_upgrade._replace(playback_row_counts=None) == after_first_upgrade._replace(
        playback_row_counts=None
    )


def test_the_revision_that_creates_the_three_tables_follows_the_spotify_connections_revision() -> (
    None
):
    script = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused/unused"))
    revision = script.get_revision(PLAYBACK_REVISION)

    assert revision is not None
    assert revision.down_revision == SPOTIFY_CONNECTIONS_REVISION


def test_the_revision_does_not_import_the_models() -> None:
    """리비전은 테이블을 스스로 적는다. 모델이 바뀌어도 이 리비전의 뜻이 달라지지 않게 한다."""
    modules = imported_modules(REVISION_PATH)

    assert "alembic" in modules
    assert not any(name.split(".")[0] == "app" for name in modules), modules


# --- TC-7.1.2: playback_events의 제약 -------------------------------------------------------


async def test_events_of_the_six_types_and_the_edge_positions_are_accepted(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    records = await insert_rb1_and_ra1(db_engine, normal)
    expected = [(records.rb1, type_, 1000) for type_ in EVENT_TYPES] + [
        (records.rb1, "started", 0),
        (records.rb1, "completed", MAX_POSITION_MS),
    ]

    for recommendation_id, type_, position_ms in expected:
        await insert_event(db_engine, recommendation_id, type_, position_ms)

    assert await event_rows(db_engine) == sorted(expected, key=repr)


@pytest.mark.parametrize("type_", ["paused", "LIKED", ""])
async def test_type_outside_the_six_values_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], type_: str
) -> None:
    """여섯 값을 글자 그대로 견준다. 대문자와 빈 문자열도 거부한다."""
    normal = await normal_state(db_session_factory)
    records = await insert_rb1_and_ra1(db_engine, normal)

    violation = await rejection(
        db_engine, INSERT_EVENT, recommendation_id=records.rb1, type=type_, position_ms=0
    )

    assert violation == Violation(CheckViolationError, TYPE_CHECK)
    assert await event_rows(db_engine) == []


async def test_negative_position_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    records = await insert_rb1_and_ra1(db_engine, normal)

    violation = await rejection(
        db_engine, INSERT_EVENT, recommendation_id=records.rb1, type="started", position_ms=-1
    )

    assert violation == Violation(CheckViolationError, POSITION_CHECK)
    assert await event_rows(db_engine) == []


async def test_event_of_a_missing_recommendation_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)
    await insert_rb1_and_ra1(db_engine, normal)

    violation = await rejection(
        db_engine, INSERT_EVENT, recommendation_id=MISSING_UUID, type="started", position_ms=0
    )

    assert violation == Violation(ForeignKeyViolationError, RECOMMENDATION_FK)
    assert await event_rows(db_engine) == []


async def test_deleting_a_recommendation_deletes_only_its_events(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """rb1을 지우면 rb1의 반응이 모두 함께 지워지고 ra1의 반응은 남는다.

    외래 키에 ON DELETE CASCADE가 없으면 rb1을 지우는 문장이 외래 키 위반으로 실패한다.
    """
    normal = await normal_state(db_session_factory)
    records = await insert_rb1_and_ra1(db_engine, normal)
    await insert_event(db_engine, records.rb1, "started", 0)
    await insert_event(db_engine, records.rb1, "liked", 5000)
    await insert_event(db_engine, records.ra1, "started", 0)

    await execute(db_engine, "DELETE FROM recommendations WHERE id = :id", id=records.rb1)

    assert await event_rows(db_engine) == [(records.ra1, "started", 0)]
    async with db_engine.connect() as connection:
        remaining = set(
            (await connection.execute(text("SELECT id FROM recommendations"))).scalars()
        )
    assert remaining == {records.ra1}


# --- TC-7.1.3, TC-7.1.4: likes와 dislikes에 함께 걸리는 제약 -------------------------------------

# 대상이 정확히 하나가 아닌 다섯 행. (이름, 대상이 있는지, streaming_service, streaming_track_id)
NOT_ONE_TARGET_ROWS: list[tuple[str, bool, str | None, str | None]] = [
    ("no_target", False, None, None),
    ("target_and_pair", True, SPOTIFY, ID1),
    ("target_and_service_only", True, SPOTIFY, None),
    ("service_only", False, SPOTIFY, None),
    ("streaming_track_id_only", False, None, ID1),
]


@pytest.mark.parametrize("table", STATE_TABLES, ids=lambda table: table.name)
@pytest.mark.parametrize(
    ("has_target", "service", "track_id"),
    [(has_target, service, track_id) for _, has_target, service, track_id in NOT_ONE_TARGET_ROWS],
    ids=[name for name, _, _, _ in NOT_ONE_TARGET_ROWS],
)
async def test_row_without_exactly_one_target_is_rejected(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    table: StateTable,
    has_target: bool,
    service: str | None,
    track_id: str | None,
) -> None:
    """대상은 우리 곡(구간)의 열만 있거나 쌍의 두 열만 있어야 한다. "없어야 한다"도 지킨다.

    대상의 열에는 실제로 있는 곡(구간)을, 서비스에는 등록표에 있는 이름을 넣는다. 그러지 않으면
    외래 키나 서비스의 CHECK로 거부되어, 대상의 CHECK가 없어도 이 케이스가 초록이 되기 때문이다.
    """
    normal = await normal_state(db_session_factory)
    target = first_target(table, normal) if has_target else None
    row: StateRow = (normal.users["reader"], target, service, track_id)

    violation = await rejection(db_engine, table.insert, **params(row))

    assert violation == Violation(CheckViolationError, table.one_target)
    assert await state_rows(db_engine, table) == []


@pytest.mark.parametrize("table", STATE_TABLES, ids=lambda table: table.name)
async def test_service_outside_the_registry_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], table: StateTable
) -> None:
    normal = await normal_state(db_session_factory)
    # 전제: 이 이름은 등록표에 없다.
    assert UNREGISTERED_SERVICE not in {entry.service for entry in streaming_services()}

    violation = await rejection(
        db_engine,
        table.insert,
        **params(pair_row(normal.users["reader"], UNREGISTERED_SERVICE, ID1)),
    )

    assert violation == Violation(CheckViolationError, table.service_check)
    assert await state_rows(db_engine, table) == []


@pytest.mark.parametrize("table", STATE_TABLES, ids=lambda table: table.name)
async def test_same_user_and_target_twice_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], table: StateTable
) -> None:
    normal = await normal_state(db_session_factory)
    row = target_row(normal.users["reader"], first_target(table, normal))
    await insert_state(db_engine, table, row)

    violation = await rejection(db_engine, table.insert, **params(row))

    assert violation == Violation(UniqueViolationError, table.target_unique)
    assert await state_rows(db_engine, table) == [row]


@pytest.mark.parametrize("table", STATE_TABLES, ids=lambda table: table.name)
async def test_same_user_and_pair_twice_is_rejected(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], table: StateTable
) -> None:
    """(reader, spotify, ID1)을 두 번 넣으면 첫 행은 들어가고 둘째는 쌍의 유니크 위반이다."""
    normal = await normal_state(db_session_factory)
    row = pair_row(normal.users["reader"], SPOTIFY, ID1)
    await insert_state(db_engine, table, row)

    violation = await rejection(db_engine, table.insert, **params(row))

    assert violation == Violation(UniqueViolationError, table.pair_unique)
    assert await state_rows(db_engine, table) == [row]


@pytest.mark.parametrize("table", STATE_TABLES, ids=lambda table: table.name)
@pytest.mark.parametrize("missing", ["user", "target"])
async def test_row_pointing_at_nothing_is_rejected(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    table: StateTable,
    missing: str,
) -> None:
    normal = await normal_state(db_session_factory)
    if missing == "user":
        row = target_row(MISSING_UUID, first_target(table, normal))
        constraint = table.user_fk
    else:
        row = target_row(normal.users["reader"], table.missing_target)
        constraint = table.target_fk

    violation = await rejection(db_engine, table.insert, **params(row))

    assert violation == Violation(ForeignKeyViolationError, constraint)
    assert await state_rows(db_engine, table) == []


# --- TC-7.1.3: likes ------------------------------------------------------------------


def registry_pairs(user_id: uuid.UUID) -> list[StateRow]:
    """등록표의 서비스마다 그 서비스의 쌍 하나. 곡 ID는 ID2다(Spotify의 쌍은 (spotify, ID2)).

    서비스의 이름을 적지 않고 등록표에서 읽는다. 데이터베이스는 곡 ID의 형식을 검사하지 않는다.
    """
    return [pair_row(user_id, entry.service, ID2) for entry in streaming_services()]


async def test_likes_accepts_well_formed_rows_of_both_kinds_for_the_same_user(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """우리 곡의 행과 쌍의 행이 같은 사용자에게 함께 있다. 유니크가 NULL끼리 부딪치지 않는다.

    reader에게 우리 곡의 행 둘(track_a, track_b)과 쌍의 행 둘 이상((spotify, ID2)와
    (spotify, ID1))을 넣는다. 유니크에 NULLS NOT DISTINCT를 쓰면 둘째 행부터 거부된다.
    """
    normal = await normal_state(db_session_factory)
    reader, other = normal.users["reader"], normal.users["other"]
    rows = [
        target_row(reader, "track_a"),
        *registry_pairs(reader),
        pair_row(reader, SPOTIFY, ID1),
        target_row(other, "track_a"),
        target_row(reader, "track_b"),
    ]
    # 전제: 등록표에 Spotify가 있다. 그래서 (reader, spotify, ID2)가 rows에 있다.
    assert pair_row(reader, SPOTIFY, ID2) in rows

    for row in rows:
        await insert_state(db_engine, LIKES, row)

    assert same_rows(await state_rows(db_engine, LIKES), rows)


async def test_deleting_a_user_or_a_track_deletes_only_their_likes(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """other를 지우면 other의 행이, track_b를 지우면 그 곡의 행이 함께 지워지고 나머지는 남는다."""
    normal = await normal_state(db_session_factory)
    reader, other = normal.users["reader"], normal.users["other"]
    kept = [
        target_row(reader, "track_a"),
        pair_row(reader, SPOTIFY, ID2),
        pair_row(reader, SPOTIFY, ID1),
    ]
    for row in [
        *kept,
        target_row(other, "track_a"),
        pair_row(other, SPOTIFY, ID1),
        target_row(reader, "track_b"),
    ]:
        await insert_state(db_engine, LIKES, row)

    await execute(db_engine, "DELETE FROM users WHERE id = :id", id=other)
    await execute(db_engine, "DELETE FROM tracks WHERE id = 'track_b'")

    assert same_rows(await state_rows(db_engine, LIKES), kept)


# --- TC-7.1.4: dislikes ---------------------------------------------------------------


async def test_dislikes_accepts_well_formed_rows_of_both_kinds_for_the_same_user(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """같은 곡의 두 구간 a1과 a2의 행이 함께 있고, 우리 구간의 행과 쌍의 행이 같은 사용자에게
    함께 있다."""
    normal = await normal_state(db_session_factory)
    reader, other = normal.users["reader"], normal.users["other"]
    segments = normal.tracks.segment_ids
    rows = [
        target_row(reader, segments["a1"]),
        target_row(reader, segments["a2"]),
        *registry_pairs(reader),
        pair_row(reader, SPOTIFY, ID1),
        target_row(other, segments["a1"]),
        target_row(reader, segments["b1"]),
    ]
    assert pair_row(reader, SPOTIFY, ID2) in rows

    for row in rows:
        await insert_state(db_engine, DISLIKES, row)

    assert same_rows(await state_rows(db_engine, DISLIKES), rows)


async def test_deleting_a_user_or_a_track_deletes_only_their_dislikes(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """track_a를 지우면 그 곡의 구간이 지워지면서 a1과 a2의 행이 함께 지워지고, b1의 행과 쌍의 행은
    남는다. other를 지우면 other의 행이 모두 지워진다."""
    normal = await normal_state(db_session_factory)
    reader, other = normal.users["reader"], normal.users["other"]
    segments = normal.tracks.segment_ids
    kept = [
        target_row(reader, segments["b1"]),
        pair_row(reader, SPOTIFY, ID2),
        pair_row(reader, SPOTIFY, ID1),
    ]
    for row in [
        *kept,
        target_row(reader, segments["a1"]),
        target_row(reader, segments["a2"]),
        target_row(other, segments["a1"]),
        target_row(other, segments["b1"]),
        pair_row(other, SPOTIFY, ID1),
    ]:
        await insert_state(db_engine, DISLIKES, row)

    await execute(db_engine, "DELETE FROM users WHERE id = :id", id=other)
    await execute(db_engine, "DELETE FROM tracks WHERE id = 'track_a'")

    assert same_rows(await state_rows(db_engine, DISLIKES), kept)


# --- TC-7.3.14 models.py의 import, 서비스의 이름, playback_events를 고치는 코드 -----------------
#
# 이 절의 단언 가운데 서비스의 이름과 playback_events를 고치는 코드는 한 파일이 아니라
# app/playback/과 app/ 전체를 훑는다. 나중에 더해지는 파일도 잡기 위해서다. 그래서 대상 파일을
# 하나로 정할 수 없어, spotify를 적어도 되는 유일한 파일이고 playback_events를 선언하는 이 폴더의
# models.py의 테스트에 붙인다. 의존 방향은 docs/ARCHITECTURE.md 8절과 ADR-078이, 서비스의 이름을
# 적는 곳은 ADR-075가, playback_events를 넣기만 하는 것은 ADR-077이 정한다.

APP_DIR = Path(__file__).resolve().parents[2] / "app"
PLAYBACK_DIR = APP_DIR / "playback"
MODELS_PATH = PLAYBACK_DIR / "models.py"

# app/playback/의 models.py와 schemas.py가 import하지 않는 다른 기능 폴더와 어댑터.
OTHER_FOLDERS = (
    "app.auth",
    "app.books",
    "app.music",
    "app.recommendation",
    "app.admin",
    "app.spotify",
    "app.adapters",
)

# playback_events의 행을 고치거나 지우는 코드의 꼴. 공백과 줄바꿈이 끼어도 잡는다.
_CHANGES_PLAYBACK_EVENTS = re.compile(
    r"\b(?:update|delete)\s*\(\s*PlaybackEventModel\b"
    r"|\bPlaybackEventModel\s*\.\s*__table__\s*\.\s*(?:update|delete)\b"
    r"|\bUPDATE\s+playback_events\b"
    r"|\bDELETE\s+FROM\s+playback_events\b",
    re.IGNORECASE,
)


def is_within(name: str, package: str) -> bool:
    return name == package or name.startswith(f"{package}.")


def other_folders_imported_by(path: Path) -> list[str]:
    """파일이 import하는 모듈 가운데 OTHER_FOLDERS에 드는 것."""
    return sorted(
        name
        for name in imported_modules(path)
        if any(is_within(name, folder) for folder in OTHER_FOLDERS)
    )


def test_models_file_does_not_import_other_folders() -> None:
    """TC-7.3.14. app/playback/models.py는 다른 기능 폴더, app/spotify/, app/adapters/를 import하지
    않는다."""
    # 전제: 도우미가 이 파일의 import를 찾는다.
    assert "app.core.models" in imported_modules(MODELS_PATH)
    assert other_folders_imported_by(MODELS_PATH) == []


def test_only_the_models_file_in_playback_names_spotify() -> None:
    """TC-7.3.14. app/playback/에서 spotify라는 글자가 있는 파일은 models.py뿐이다.

    대소문자를 가리지 않고, 주석과 독스트링도 본다. 폴더 전체를 훑으므로 나중에 더해지는 파일도
    잡는다.
    """
    files = sorted(path.relative_to(PLAYBACK_DIR).as_posix() for path in PLAYBACK_DIR.rglob("*.py"))
    naming = [
        name
        for name in files
        if "spotify" in (PLAYBACK_DIR / name).read_text(encoding="utf-8").lower()
    ]

    # 전제: 이 폴더의 다섯 파일이 모두 있다.
    assert {"models.py", "repository.py", "router.py", "schemas.py", "service.py"} <= set(files)
    assert naming == ["models.py"]


def _docstring_starts(tree: ast.Module) -> set[tuple[int, int]]:
    """모듈, 클래스, 함수의 독스트링이 시작하는 (줄, 칸)."""
    starts: set[tuple[int, int]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            starts.add((first.lineno, first.col_offset))
    return starts


def code_without_docs(source: str) -> str:
    """독스트링과 주석을 뺀 코드. 토큰을 공백 하나로 잇는다.

    독스트링의 위치는 ast로, 주석은 tokenize로 찾는다. 독스트링이 아닌 문자열(text("…")에 담은 SQL
    등)은 그대로 남긴다.
    """
    docstrings = _docstring_starts(ast.parse(source))
    kept: list[str] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            continue
        if token.type == tokenize.STRING and token.start in docstrings:
            continue
        kept.append(token.string)
    return " ".join(kept)


def changes_playback_events(source: str) -> list[str]:
    """source의 코드(독스트링과 주석 제외)에서 playback_events를 고치거나 지우는 꼴을 찾는다."""
    return [
        match.group(0) for match in _CHANGES_PLAYBACK_EVENTS.finditer(code_without_docs(source))
    ]


def test_changes_playback_events_finds_the_code_and_skips_docs() -> None:
    """판정 함수가 고치는 코드를 잡고, 독스트링과 주석은 보지 않는다.

    이 함수가 꼴을 놓치면 아래의 app/ 검사는 그런 코드가 있어도 초록이 된다.
    """
    caught = [
        "stmt = delete(PlaybackEventModel).where(PlaybackEventModel.id == event_id)\n",
        "stmt = update(\n    PlaybackEventModel\n).values(type='x')\n",
        "stmt = PlaybackEventModel.__table__.update().values(type='x')\n",
        "stmt = PlaybackEventModel.__table__.delete()\n",
        'await session.execute(text("UPDATE playback_events SET type = :t"))\n',
        "await session.execute(text('delete from playback_events where id = :id'))\n",
        'def remove():\n    """지운다."""\n    return text("DELETE FROM playback_events")\n',
        'sql = f"UPDATE playback_events SET position_ms = {value}"\n',
    ]
    skipped = [
        '"""UPDATE playback_events와 delete(PlaybackEventModel)를 하지 않는다."""\n',
        "# delete(PlaybackEventModel)도 UPDATE playback_events도 쓰지 않는다.\nx = 1\n",
        'class Repo:\n    """PlaybackEventModel.__table__.delete()를 부르지 않는다."""\n',
        (
            "async def add(self):\n"
            '    """DELETE FROM playback_events는 보내지 않는다."""\n'
            "    await self._session.execute(insert(PlaybackEventModel).values())\n"
        ),
        "stmt = insert(PlaybackEventModel).values(type='liked')\n",
        "stmt = delete(LikeModel).where(LikeModel.user_id == user_id)\n",
        'await session.execute(text("DELETE FROM likes WHERE user_id = :u"))\n',
    ]

    for source in caught:
        assert changes_playback_events(source), source
    for source in skipped:
        assert changes_playback_events(source) == [], source


def test_app_has_no_code_that_changes_playback_events() -> None:
    """TC-7.3.14. app/ 아래의 파이썬 파일 어디에도 playback_events의 행을 고치거나 지우는 코드가
    없다.

    playback_events는 넣기만 한다(ADR-077).
    """
    paths = sorted(APP_DIR.rglob("*.py"))
    # 전제: 반응을 넣는 저장소가 검사 대상에 있고, 그 파일의 독스트링이 이 테이블을 고치지 않는다는
    # 약속을 적고 있다. 독스트링을 빼지 않으면 그 약속이 걸린다.
    repository = PLAYBACK_DIR / "repository.py"
    assert repository in paths
    assert "playback_events를 고치거나 지우는" in repository.read_text(encoding="utf-8")

    found = {
        path.relative_to(APP_DIR).as_posix(): changes
        for path in paths
        if (changes := changes_playback_events(path.read_text(encoding="utf-8")))
    }

    assert found == {}
