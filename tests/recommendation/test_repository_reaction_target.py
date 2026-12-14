"""선곡 기록의 저장소(app/recommendation/repository.py)가 반응의 대상을 찾는 기능의 통합 테스트
(TC-7.2.1).

포트의 약속은 app/core/ports.py의 ReactionTargetReader에, 결정은 docs/ADR.md의 ADR-075, ADR-077,
ADR-078에 있다.

- "정상 상태"(docs/backlog/epic-7/testcase.md 머리)는 tests/support/playback.py의
  save_normal_reactions로 만들어 커밋해 둔다. 선곡 기록은 위치 알림이 쓰는 저장 기능
  (save_candidates)으로 넣은 것이므로, 저장된 행의 모양이 위치 알림이 남기는 것과 같다.
- 찾은 대상은 기대를 글자 그대로 적어 통째로 견준다. 등록표의 함수로 기대를 만들면 저장소와 함께
  틀려도 초록이다. 서비스의 열의 이름만은 테스트에 적지 않고 등록표(streaming_fields)에서 읽는다.
- 보낸 문장과 커밋을 tests/support/statements.py로 기록한다. 찾기는 호출마다 행을 잠그지 않는 SELECT
  한 문장이고, 반응과 상태의 세 테이블(playback_events, likes, dislikes)에 닿지 않으며, 커밋하지
  않는다.
- 앞 Epic의 세 기능(find_embedding_model_id, save_candidates, find_scene_id)은 여기서 다시 보지
  않는다. tests/recommendation/test_repository.py가 본다.
"""

import inspect
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.ports import (
    ReactionTarget,
    ReactionTargetReader,
    RecommendationStore,
    StreamingTrackRef,
)
from app.core.streaming import streaming_fields
from app.recommendation.repository import RecommendationRepository
from tests.support.imports import imported_modules
from tests.support.playback import save_normal_reactions
from tests.support.recommendation import OTHER_ID, READER_ID
from tests.support.statements import locks_rows, recorded_commits, recorded_statements
from tests.support.streaming import ID1, ID2, add_fake_service

pytestmark = pytest.mark.integration

REPOSITORY_PATH = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "repository.py"

# 저장소에 없는 선곡 ID. 값 자체에는 뜻이 없다.
UNKNOWN_RECOMMENDATION_ID = uuid.uuid5(uuid.NAMESPACE_URL, "diegesis-test/unknown-reaction-target")

# 반응과 상태의 테이블. 선곡 기록의 저장소는 이 테이블을 읽거나 쓰지 않는다(ADR-078). "likes"는
# "dislikes"의 일부이기도 하므로 셋을 따로 찾는다.
REACTION_TABLES = ("playback_events", "likes", "dislikes")


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


# --- TC-7.2.1: 선곡 ID와 사용자로 대상 찾기 -------------------------------------------------------


async def test_find_reaction_target_reads_the_target_by_the_recommendation_id_and_the_user(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """rb1은 곡과 구간만, rd1과 rd2는 쌍 하나만 있는 대상이다. 대상을 통째로 견준다.

    ro1을 reader로, rb1을 other로 찾은 것과 없는 선곡 ID는 모두 None이다. 사용자를 조건에서
    빼면 앞의 둘이 대상을 돌려주어 드러난다. ro1을 그 기록의 사용자(other)로 찾으면 대상이
    나오므로, 사용자를 reader로 고정한 구현도 드러난다. 찾기는 호출마다 행을 잠그지 않는 SELECT
    한 문장이고, 반응과 상태의 세 테이블이 문장에 없으며, 커밋하지 않는다.
    """
    stored = await save_normal_reactions(db_session_factory)
    ids = stored.recommendation_ids
    segments = stored.tracks.segment_ids
    lookups = [
        (ids["rb1"], READER_ID),
        (ids["rd1"], READER_ID),
        (ids["rd2"], READER_ID),
        (ids["ro1"], READER_ID),
        (ids["rb1"], OTHER_ID),
        (UNKNOWN_RECOMMENDATION_ID, READER_ID),
        (ids["ro1"], OTHER_ID),
    ]

    async with db_session_factory() as session:
        repository = RecommendationRepository(session)
        found: list[ReactionTarget | None] = []
        statement_lists: list[list[str]] = []
        async with recorded_commits(db_engine) as commits:
            for recommendation_id, user_id in lookups:
                async with recorded_statements(db_engine) as statements:
                    found.append(await repository.find_reaction_target(recommendation_id, user_id))
                statement_lists.append(statements)

    assert found == [
        ReactionTarget(track_id="track_b", segment_id=segments["b1"], refs=()),
        ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID1),)),
        ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID2),)),
        None,
        None,
        None,
        ReactionTarget(track_id="track_a", segment_id=segments["a1"], refs=()),
    ]
    # 대상의 refs는 튜플이다. 목록이면 포트의 레코드와 모양이 다르다.
    assert all(type(target.refs) is tuple for target in found if target is not None)
    for statements in statement_lists:
        assert len(statements) == 1, statements
        assert statements[0].lstrip().upper().startswith("SELECT"), statements
        assert "recommendations" in statements[0], statements
        assert not locks_rows(statements[0]), statements
        for table in REACTION_TABLES:
            assert table not in statements[0].lower(), (table, statements)
    assert commits == []


async def test_service_column_out_of_the_registry_format_reads_as_no_ref(
    db_engine: AsyncEngine, db_session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """rd2의 서비스 열을 형식에 맞지 않는 abc로 바꾸면, rd2의 대상은 곡, 구간, 쌍이 모두
    없다(ADR-078).

    None(기록 없음)이 아니고 예외도 없으며, 한 문장이다. 형식을 보지 않고 쌍을 만들면
    (spotify, abc)의 쌍이, 형식이 틀린 값에서 예외를 올리면 예외가, 그 기록을 없는 것으로 다루면
    None이 나와 드러난다. 서비스의 열의 이름은 등록표에서 읽는다.
    """
    fields = streaming_fields()
    assert len(fields) == 1, (
        f"등록표의 필드가 하나가 아니다({fields}). 이 테스트는 필드 하나를 바꾼다. 필드마다 보도록 "
        "고친다."
    )
    [field] = fields
    stored = await save_normal_reactions(db_session_factory)
    rd2 = stored.recommendation_ids["rd2"]
    async with db_engine.begin() as connection:
        await connection.execute(
            text(f"UPDATE recommendations SET {field} = 'abc' WHERE id = :id"), {"id": rd2}
        )
    async with db_engine.connect() as connection:
        changed = await connection.scalar(
            text(f"SELECT {field} FROM recommendations WHERE id = :id"), {"id": rd2}
        )

    async with db_session_factory() as session:
        async with recorded_statements(db_engine) as statements:
            found = await RecommendationRepository(session).find_reaction_target(rd2, READER_ID)

    # 전제: 바꾼 값이 커밋되어 다른 연결에서 보인다.
    assert changed == "abc"
    assert found == ReactionTarget(track_id=None, segment_id=None, refs=())
    assert len(statements) == 1, statements
    assert statements[0].lstrip().upper().startswith("SELECT"), statements


# --- 등록표를 따른다 (ADR-075) ------------------------------------------------------------------


async def test_find_reaction_target_follows_the_registry_and_fails_for_a_field_without_a_column(
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """표에 가짜 서비스를 더하면 그 필드의 열이 이 테이블에 없으므로 찾기가 예외로 실패한다.

    열을 이름으로 직접 적어 읽으면(등록표를 거치지 않으면), 또는 표의 필드 가운데 열이 없는 것을
    걸러 내면 찾기가 성공하므로 드러난다. 표가 되돌려진 뒤에는 같은 기록의 대상을 찾는다.
    """
    stored = await save_normal_reactions(db_session_factory)
    rd1 = stored.recommendation_ids["rd1"]

    with monkeypatch.context() as scoped:
        add_fake_service(scoped)
        async with db_session_factory() as session:
            with pytest.raises(Exception, match="fake_track_id"):
                await RecommendationRepository(session).find_reaction_target(rd1, READER_ID)

    async with db_session_factory() as session:
        found = await RecommendationRepository(session).find_reaction_target(rd1, READER_ID)

    assert found == ReactionTarget(track_id=None, segment_id=None, refs=(spotify(ID1),))


# --- import와 글자 --------------------------------------------------------------------------


def test_repository_imports_only_the_common_layer_and_its_own_models_and_not_playback() -> None:
    """상태 테이블은 app/playback/의 저장소만 다룬다(ADR-078). 선곡 기록의 저장소는 그 폴더를
    import하지 않는다."""
    app_modules = {
        name for name in imported_modules(REPOSITORY_PATH) if name.split(".")[0] == "app"
    }

    assert app_modules
    assert all(
        name.startswith("app.core.") or name.startswith("app.recommendation.models")
        for name in app_modules
    ), app_modules
    assert not any(name.startswith("app.playback") for name in app_modules), app_modules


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


def test_repository_has_only_the_functions_of_its_two_ports() -> None:
    """RecommendationStore의 셋과 ReactionTargetReader의 하나, 넷뿐이다.

    사용자 없이 선곡 ID만으로 찾는 기능이나 선곡 기록을 나열하는 기능이 더해지면 드러난다.
    """
    expected = {**public_methods(RecommendationStore), **public_methods(ReactionTargetReader)}

    assert set(expected) == {
        "find_embedding_model_id",
        "save_candidates",
        "find_scene_id",
        "find_reaction_target",
    }
    assert public_methods(RecommendationRepository) == expected
