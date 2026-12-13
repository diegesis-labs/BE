"""선곡 기록의 저장소(app/recommendation/repository.py)의 통합 테스트 (TC-6.4.10 ~ TC-6.4.12).

포트의 약속은 app/core/ports.py의 RecommendationStore에, 결정은 docs/ADR.md의 ADR-043, ADR-070,
ADR-071, ADR-072, ADR-075에 있다.

- "정상 상태"(docs/backlog/epic-6/testcase.md 머리)는 tests/support/recommendation.py의
  save_normal_books, save_normal_tracks, add_normal_users로 만들어 커밋해 둔다. 장면, 구간, 모델의
  ID는 그 도우미가 돌려준 것을 쓴다.
- 저장된 값은 저장소를 거치지 않고 SQL로 읽는다. 저장소로 다시 읽어 견주면 저장과 읽기가 함께 틀려도
  초록이다.
- 보낸 문장과 커밋을 tests/support/statements.py로 기록한다. 저장은 후보의 수와 상관없이 한
  문장이고, 저장소는 커밋하지 않는다.
"""

import inspect
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import (
    CandidateToStore,
    DesignatedCandidate,
    EmbeddingCandidate,
    ReactionTargetReader,
    RecommendationStore,
    StreamingTrackRef,
)
from app.recommendation.repository import RecommendationRepository
from tests.support.imports import imported_modules
from tests.support.recommendation import (
    M4,
    OTHER_ID,
    READER_ID,
    StoredBooks,
    StoredTracks,
    add_embedding_models,
    add_normal_users,
    save_normal_books,
    save_normal_tracks,
)
from tests.support.statements import locks_rows, recorded_commits, recorded_statements
from tests.support.streaming import ID1, ID2, add_fake_service, fake_ref

pytestmark = pytest.mark.integration

REPOSITORY_PATH = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "repository.py"

# 저장소에 없는 선곡 ID. 값 자체에는 뜻이 없다.
UNKNOWN_RECOMMENDATION_ID = uuid.uuid5(uuid.NAMESPACE_URL, "diegesis-test/unknown-recommendation")
# users에 없는 사용자 ID.
MISSING_USER_ID = uuid.uuid5(uuid.NAMESPACE_URL, "diegesis-test/missing-user")

# 행을 읽는 열. 저장된 값은 이 열로 통째로 견준다.
ROW_COLUMNS = (
    "id, user_id, scene_id, candidate_list_id, rank_idx, selection_reason, embedding_model_id, "
    "track_id, segment_id, similarity, spotify_track_id"
)


@dataclass(frozen=True)
class Normal:
    """ "정상 상태"를 만든 뒤의 ID들."""

    users: dict[str, UUID]
    books: StoredBooks
    tracks: StoredTracks

    @property
    def m4(self) -> int:
        return self.books.model_ids[M4]

    def scene(self, name: str) -> UUID:
        return self.books.scene_ids[name]

    def segment(self, name: str) -> UUID:
        return self.tracks.segment_ids[name]


async def normal_state(session_factory: async_sessionmaker[AsyncSession]) -> Normal:
    books = await save_normal_books(session_factory)
    tracks = await save_normal_tracks(session_factory)
    users = await add_normal_users(session_factory)
    # 전제: 가짜를 쓰는 테스트와 같은 사용자 ID다.
    assert users == {"reader": READER_ID, "other": OTHER_ID}
    return Normal(users=users, books=books, tracks=tracks)


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def tc_6_4_10_candidates(normal: Normal) -> list[CandidateToStore]:
    """TC-6.4.10의 후보 넷. 지정 곡 둘, 임베딩 둘의 순서다."""
    return [
        DesignatedCandidate((spotify(ID1),)),
        DesignatedCandidate((spotify(ID2),)),
        EmbeddingCandidate("track_b", normal.segment("b1"), 1.0),
        EmbeddingCandidate("track_a", normal.segment("a2"), 0.8),
    ]


async def rows_by_id(session: AsyncSession) -> dict[UUID, Any]:
    """recommendations의 모든 행. 선곡 ID → 행."""
    rows = (await session.execute(text(f"SELECT {ROW_COLUMNS} FROM recommendations"))).all()
    return {row.id: row for row in rows}


async def recommendation_count(engine: AsyncEngine) -> int:
    """다른 연결에서 본 recommendations의 행의 수. 커밋한 것만 보인다."""
    async with engine.connect() as connection:
        return int(await connection.scalar(text("SELECT count(*) FROM recommendations")) or 0)


def expected_rows(
    ids: Sequence[UUID],
    candidate_list_id: UUID,
    *,
    user_id: UUID,
    scene_id: UUID,
    model_id: int,
    candidates: Sequence[CandidateToStore],
) -> dict[UUID, tuple[object, ...]]:
    """받은 순서의 후보와 돌려받은 선곡 ID로 만든, 저장되어야 하는 행. 열은 ROW_COLUMNS의 순서다.

    서비스의 열(spotify_track_id)은 테스트가 글자 그대로 기대를 적는다. 등록표의 함수로 기대를
    만들면 저장소와 함께 틀려도 초록이다.
    """
    rows: dict[UUID, tuple[object, ...]] = {}
    for rank_idx, (recommendation_id, candidate) in enumerate(zip(ids, candidates, strict=True)):
        common = (recommendation_id, user_id, scene_id, candidate_list_id, rank_idx)
        if isinstance(candidate, DesignatedCandidate):
            [ref] = candidate.refs
            assert ref.service == "spotify"
            rows[recommendation_id] = (
                *common,
                "designated",
                model_id,
                None,
                None,
                None,
                ref.track_id,
            )
        else:
            rows[recommendation_id] = (
                *common,
                "embedding",
                model_id,
                candidate.track_id,
                candidate.segment_id,
                candidate.similarity,
                None,
            )
    return rows


# --- TC-6.4.10: 저장 ----------------------------------------------------------------------


async def test_save_candidates_stores_one_candidate_list_per_call_in_one_statement(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """후보 넷을 두 번 저장한다. 한 번에 행이 넷이고, 선곡 ID는 rank_idx의 순서이며, 목록 ID가 같다.

    지정 곡의 행에도 모델이 있고 곡, 구간, 유사도가 없다. 임베딩의 행에는 서비스의 열이 없다. 저장은
    호출마다 한 문장이고 커밋하지 않는다. 되돌린 뒤 다른 세션에서 보면 행이 없다.
    """
    normal = await normal_state(db_session_factory)
    s2 = normal.scene("s2")
    candidates = tc_6_4_10_candidates(normal)

    async with db_session_factory() as session:
        repository = RecommendationRepository(session)
        async with recorded_commits(db_engine) as commits:
            async with recorded_statements(db_engine) as first_statements:
                first = await repository.save_candidates(
                    user_id=READER_ID,
                    scene_id=s2,
                    embedding_model_id=normal.m4,
                    candidates=candidates,
                )
            after_first = await rows_by_id(session)
            async with recorded_statements(db_engine) as second_statements:
                second = await repository.save_candidates(
                    user_id=READER_ID,
                    scene_id=s2,
                    embedding_model_id=normal.m4,
                    candidates=candidates,
                )
            after_second = await rows_by_id(session)
        await session.rollback()
    left_after_rollback = await recommendation_count(db_engine)

    assert type(first) is list
    assert len(first) == len(set(first)) == 4
    assert len(second) == len(set(second)) == 4
    assert set(first).isdisjoint(second)
    assert len(after_first) == 4
    assert len(after_second) == 8

    first_list = after_first[first[0]].candidate_list_id
    second_list = after_second[second[0]].candidate_list_id
    assert first_list != second_list
    expected_first = expected_rows(
        first,
        first_list,
        user_id=READER_ID,
        scene_id=s2,
        model_id=normal.m4,
        candidates=candidates,
    )
    expected_second = expected_rows(
        second,
        second_list,
        user_id=READER_ID,
        scene_id=s2,
        model_id=normal.m4,
        candidates=candidates,
    )
    assert {key: tuple(row) for key, row in after_first.items()} == expected_first
    assert {key: tuple(row) for key, row in after_second.items()} == {
        **expected_first,
        **expected_second,
    }
    # 글자 그대로의 기대: 지정 곡의 두 행은 ID1, ID2이고 임베딩의 두 행은 b1, a2다.
    assert [after_first[rid].spotify_track_id for rid in first] == [ID1, ID2, None, None]
    assert [after_first[rid].segment_id for rid in first] == [
        None,
        None,
        normal.segment("b1"),
        normal.segment("a2"),
    ]
    assert [after_first[rid].similarity for rid in first] == [None, None, 1.0, 0.8]

    for statements in (first_statements, second_statements):
        assert len(statements) == 1, statements
        assert "INSERT INTO recommendations" in statements[0], statements
    assert commits == []
    assert left_after_rollback == 0


async def test_rank_idx_is_the_position_the_candidate_was_given_in(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """임베딩, 지정 곡, 임베딩, 지정 곡의 순서로 넘기면 rank_idx와 돌려준 ID가 그 순서다.

    뽑힌 이유별로 모아 넣으면 rank_idx가 받은 자리와 달라진다.
    """
    normal = await normal_state(db_session_factory)
    candidates: list[CandidateToStore] = [
        EmbeddingCandidate("track_a", normal.segment("a1"), 0.25),
        DesignatedCandidate((spotify(ID1),)),
        EmbeddingCandidate("track_b", normal.segment("b1"), 0.5),
        DesignatedCandidate((spotify(ID2),)),
    ]

    async with db_session_factory() as session:
        ids = await RecommendationRepository(session).save_candidates(
            user_id=READER_ID,
            scene_id=normal.scene("s1"),
            embedding_model_id=normal.m4,
            candidates=candidates,
        )
        rows = await rows_by_id(session)

    [list_id] = {row.candidate_list_id for row in rows.values()}
    assert [rows[rid].rank_idx for rid in ids] == [0, 1, 2, 3]
    assert [rows[rid].selection_reason for rid in ids] == [
        "embedding",
        "designated",
        "embedding",
        "designated",
    ]
    assert {key: tuple(row) for key, row in rows.items()} == expected_rows(
        ids,
        list_id,
        user_id=READER_ID,
        scene_id=normal.scene("s1"),
        model_id=normal.m4,
        candidates=candidates,
    )


async def test_no_candidates_store_nothing_and_send_no_statement(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    normal = await normal_state(db_session_factory)

    async with db_session_factory() as session:
        async with recorded_statements(db_engine) as statements:
            ids = await RecommendationRepository(session).save_candidates(
                user_id=READER_ID,
                scene_id=normal.scene("s1"),
                embedding_model_id=normal.m4,
                candidates=[],
            )
        rows = await rows_by_id(session)

    assert ids == []
    assert statements == []
    assert rows == {}


@pytest.mark.parametrize("size", [1, 30])
async def test_save_is_one_statement_whatever_the_number_of_candidates(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession], size: int
) -> None:
    """후보가 하나일 때와 서른 개일 때에도 한 문장이다.

    서른 개는 같은 구간을 가리키는 후보를 되풀이해 만든다.
    """
    normal = await normal_state(db_session_factory)
    candidates = [
        EmbeddingCandidate("track_a", normal.segment("a1"), index / 100) for index in range(size)
    ]

    async with db_session_factory() as session:
        async with recorded_statements(db_engine) as statements:
            ids = await RecommendationRepository(session).save_candidates(
                user_id=READER_ID,
                scene_id=normal.scene("s1"),
                embedding_model_id=normal.m4,
                candidates=candidates,
            )
        rows = await rows_by_id(session)

    assert len(statements) == 1, statements
    assert "INSERT INTO recommendations" in statements[0]
    assert len(ids) == len(set(ids)) == size
    assert [rows[rid].rank_idx for rid in ids] == list(range(size))
    assert [rows[rid].similarity for rid in ids] == [index / 100 for index in range(size)]
    assert len({row.candidate_list_id for row in rows.values()}) == 1


# --- TC-6.4.11: 선곡 ID와 사용자로 장면 찾기 ----------------------------------------------------


async def test_find_scene_id_needs_both_the_recommendation_id_and_the_user(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """reader로 찾으면 그 기록의 장면이고, other로 찾은 것과 없는 선곡 ID는 둘 다 None이다(ADR-072).

    옛 버전의 장면(old)을 가리키는 기록도 그 장면 ID를 그대로 돌려준다. 찾기는 호출마다 행을 잠그지
    않는 SELECT 한 문장이다.
    """
    normal = await normal_state(db_session_factory)
    async with db_session_factory() as session:
        repository = RecommendationRepository(session)
        s2_ids = await repository.save_candidates(
            user_id=READER_ID,
            scene_id=normal.scene("s2"),
            embedding_model_id=normal.m4,
            candidates=tc_6_4_10_candidates(normal),
        )
        [s1_id] = await repository.save_candidates(
            user_id=READER_ID,
            scene_id=normal.scene("s1"),
            embedding_model_id=normal.m4,
            candidates=[EmbeddingCandidate("track_a", normal.segment("a1"), 1.0)],
        )
        [old_id] = await repository.save_candidates(
            user_id=READER_ID,
            scene_id=normal.scene("old"),
            embedding_model_id=normal.m4,
            candidates=[EmbeddingCandidate("track_a", normal.segment("a1"), 1.0)],
        )
        await session.commit()

    designated_id, embedding_id = s2_ids[0], s2_ids[2]
    lookups = [
        (designated_id, READER_ID),
        (embedding_id, READER_ID),
        (s1_id, READER_ID),
        (old_id, READER_ID),
        (designated_id, OTHER_ID),
        (embedding_id, OTHER_ID),
        (old_id, OTHER_ID),
        (UNKNOWN_RECOMMENDATION_ID, READER_ID),
    ]
    async with db_session_factory() as session:
        repository = RecommendationRepository(session)
        found: list[UUID | None] = []
        statement_lists: list[list[str]] = []
        for recommendation_id, user_id in lookups:
            async with recorded_statements(db_engine) as statements:
                found.append(await repository.find_scene_id(recommendation_id, user_id))
            statement_lists.append(statements)

    assert found == [
        normal.scene("s2"),
        normal.scene("s2"),
        normal.scene("s1"),
        normal.scene("old"),
        None,
        None,
        None,
        None,
    ]
    for statements in statement_lists:
        assert len(statements) == 1, statements
        assert statements[0].lstrip().upper().startswith("SELECT"), statements
        assert not locks_rows(statements[0]), statements


# --- TC-6.4.12: 이름으로 임베딩 모델 찾기 ---------------------------------------------------------


async def test_find_embedding_model_id_reads_the_table_on_every_call(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """같은 저장소 객체로 찾는다. 찾기 전에 없던 new4를 SQL로 넣으면 다음 호출에서 찾는다(ADR-043).

    이름은 글자 그대로 견준다. 데이터베이스가 담을 수 없는 이름은 문장을 보내지 않고 None이며, 그
    뒤에도 같은 세션으로 정상으로 찾는다.

    찾기는 호출마다 embedding_models를 읽는 한 문장이다. 처음 찾는 이름뿐 아니라 이미 찾은 이름을
    다시 찾는 호출(m4_again, after_unstorable)도 센다. 찾은 이름과 ID를 담아 두고 다음부터 질의 없이
    돌려주는 구현은 그 호출에 문장이 없어 드러난다. 그리고 찾은 모델을 SQL로 지우면 "없음"이고,
    같은 이름으로 다시 넣으면 새 ID를 찾는다. 담아 둔 ID를 돌려주는 구현은 지운 모델의 ID를 돌려주어
    드러난다(1차 리뷰 TST-2).
    """
    normal = await normal_state(db_session_factory)
    async with db_engine.connect() as connection:
        muq_mulan = await connection.scalar(
            text("SELECT id FROM embedding_models WHERE name = 'muq-mulan'")
        )

    async with db_session_factory() as session:
        repository = RecommendationRepository(session)
        statements_of: dict[str, list[str]] = {}

        async def find(label: str, name: str) -> int | None:
            """이름으로 찾고, 그 호출이 보낸 문장을 label로 담아 둔다."""
            async with recorded_statements(db_engine) as statements:
                found = await repository.find_embedding_model_id(name)
            assert label not in statements_of
            statements_of[label] = statements
            return found

        m4 = await find("m4", M4)
        none_model = await find("none_model", "none-model")
        new4_before = await find("new4_before", "new4")
        added = await add_embedding_models(db_session_factory, [("new4", 4)])
        new4_after = await find("new4_after", "new4")
        m4_again = await find("m4_again", M4)
        seeded = await find("seeded", "muq-mulan")
        upper = await find("upper", "M4")
        padded = await find("padded", " m4")
        async with recorded_statements(db_engine) as unstorable_statements:
            unstorable = await repository.find_embedding_model_id("m4\x00")
            surrogate = await repository.find_embedding_model_id("m4\ud800")
        after_unstorable = await find("after_unstorable", M4)
        # 찾은 적이 있는 new4를 지우고, 같은 이름으로 다시 넣는다. 새 행의 ID는 지운 행과 다르다.
        async with db_engine.begin() as connection:
            await connection.execute(text("DELETE FROM embedding_models WHERE name = 'new4'"))
        new4_deleted = await find("new4_deleted", "new4")
        added_again = await add_embedding_models(db_session_factory, [("new4", 4)])
        new4_again = await find("new4_again", "new4")

    assert m4 == normal.m4
    assert none_model is None
    assert new4_before is None
    assert new4_after == added["new4"]
    assert m4_again == normal.m4
    assert seeded == muq_mulan
    assert (upper, padded) == (None, None)
    assert (unstorable, surrogate) == (None, None)
    assert unstorable_statements == []
    assert after_unstorable == normal.m4
    # 전제: 다시 넣은 모델의 ID가 지운 모델의 ID와 달라야 아래의 단언이 담아 둔 ID를 가른다.
    assert added_again["new4"] != added["new4"]
    assert new4_deleted is None
    assert new4_again == added_again["new4"]
    assert list(statements_of) == [
        "m4",
        "none_model",
        "new4_before",
        "new4_after",
        "m4_again",
        "seeded",
        "upper",
        "padded",
        "after_unstorable",
        "new4_deleted",
        "new4_again",
    ]
    for label, statements in statements_of.items():
        assert len(statements) == 1, (label, statements)
        assert statements[0].lstrip().upper().startswith("SELECT"), (label, statements)
        assert "embedding_models" in statements[0], (label, statements)


# --- 등록표를 따른다 (ADR-075) ------------------------------------------------------------------


async def test_save_follows_the_registry_and_fails_for_a_field_without_a_column(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """표에 가짜 서비스를 더하면 그 필드의 열이 없으므로 저장이 실패하고 행이 생기지 않는다.

    키를 테이블의 열로 걸러 가짜 서비스의 ID를 조용히 버리면 저장이 성공하므로 드러난다. 표를 되돌린
    뒤에는 같은 후보가 들어가고, 표에 없는 서비스의 쌍은 담지 않는다.
    """
    normal = await normal_state(db_session_factory)
    candidate = DesignatedCandidate((spotify(ID1), fake_ref("f123")))

    with monkeypatch.context() as scoped:
        add_fake_service(scoped)
        async with db_session_factory() as session:
            with pytest.raises(SQLAlchemyError) as caught:
                await RecommendationRepository(session).save_candidates(
                    user_id=READER_ID,
                    scene_id=normal.scene("s2"),
                    embedding_model_id=normal.m4,
                    candidates=[candidate],
                )
    rows_after_failure = await recommendation_count(db_engine)

    async with db_session_factory() as session:
        [recommendation_id] = await RecommendationRepository(session).save_candidates(
            user_id=READER_ID,
            scene_id=normal.scene("s2"),
            embedding_model_id=normal.m4,
            candidates=[candidate],
        )
        rows = await rows_by_id(session)

    assert "fake_track_id" in str(caught.value)
    assert rows_after_failure == 0
    assert list(rows) == [recommendation_id]
    assert rows[recommendation_id].selection_reason == "designated"
    assert rows[recommendation_id].spotify_track_id == ID1


# --- 삼키지 않는다 ------------------------------------------------------------------------------


async def test_designated_candidate_without_refs_raises_the_integrity_error(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    normal = await normal_state(db_session_factory)

    async with db_session_factory() as session:
        with pytest.raises(IntegrityError):
            await RecommendationRepository(session).save_candidates(
                user_id=READER_ID,
                scene_id=normal.scene("s2"),
                embedding_model_id=normal.m4,
                candidates=[DesignatedCandidate(refs=())],
            )


async def test_unknown_user_raises_the_integrity_error(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    normal = await normal_state(db_session_factory)

    async with db_session_factory() as session:
        with pytest.raises(IntegrityError):
            await RecommendationRepository(session).save_candidates(
                user_id=MISSING_USER_ID,
                scene_id=normal.scene("s2"),
                embedding_model_id=normal.m4,
                candidates=[EmbeddingCandidate("track_a", normal.segment("a1"), 1.0)],
            )


# --- import와 글자 --------------------------------------------------------------------------

FORBIDDEN_PREFIXES = (
    "app.books",
    "app.music",
    "app.auth",
    "app.admin",
    "app.adapters",
    "app.spotify",
)


def test_repository_imports_only_the_common_layer_and_its_own_models() -> None:
    app_modules = {
        name for name in imported_modules(REPOSITORY_PATH) if name.split(".")[0] == "app"
    }

    assert app_modules
    assert all(
        name.startswith("app.core.") or name.startswith("app.recommendation.models")
        for name in app_modules
    ), app_modules
    assert not any(name.startswith(FORBIDDEN_PREFIXES) for name in app_modules), app_modules


def test_repository_does_not_name_any_streaming_service() -> None:
    """서비스의 필드 이름과 서비스의 이름은 등록표에만 있다(ADR-075). 주석과 독스트링도 센다."""
    assert "spotify" not in REPOSITORY_PATH.read_text(encoding="utf-8").lower()


def public_methods(cls: type) -> dict[str, list[str]]:
    """클래스가 선언한 공개 메서드와 그 매개변수의 이름(self 포함).

    tests/core/test_ports.py의 public_methods와 같다.
    """
    return {
        name: list(inspect.signature(value).parameters)
        for name, value in vars(cls).items()
        if not name.startswith("_") and inspect.isfunction(value)
    }


def test_repository_has_only_the_three_functions_of_the_port() -> None:
    port_methods = public_methods(RecommendationStore)

    assert set(port_methods) == {"find_embedding_model_id", "save_candidates", "find_scene_id"}
    # Epic 7에서 반응의 대상 찾기(ReactionTargetReader)를 함께 구현한다(ADR-078).
    assert public_methods(RecommendationRepository) == {
        **port_methods,
        **public_methods(ReactionTargetReader),
    }
