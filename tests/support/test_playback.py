"""반응 기록의 도우미(tests/support/playback.py)가 지키는 약속.

가짜가 틀리면 그 가짜를 끼운 service와 경로의 테스트가 함께 틀려도 초록이 된다. 예를 들어 가짜 대상
찾기가 사용자를 보지 않으면, 다른 사용자의 선곡 기록에 반응을 남기는 service도 초록이 된다. 가짜
상태 읽기가 받지 않은 값의 상태까지 돌려주거나 좋아요한 쌍과 싫어요한 쌍을 섞으면, 후보를 잘못
견주는 service도 초록이 된다. 그래서 가짜가 포트의 약속(app/core/ports.py의 ReactionTargetReader,
ReactionStore, ReactionStateReader)을 지키는지를 여기서 본다.

"정상 상태"의 대상도 여기서 본다. 값이 docs/backlog/epic-7/testcase.md의 머리와 다르면, 그 상태를
전제로 쓴 케이스가 엉뚱한 값으로 초록이 된다. 그래서 대상을 testcase.md의 글자 그대로 견준다.

가짜와 상수는 데이터베이스와 네트워크 없이 본다. "정상 상태"의 선곡 기록을 실제 데이터베이스에
만드는 도우미(save_normal_reactions, store_normal_reactions)는 실제 데이터베이스로 보며, 이
테스트들에만 integration 표시가 있다. 저장된 행은 도우미와 저장소를 거치지 않고 SQL로 읽는다.
"""

import ast
import asyncio
import dataclasses
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, async_sessionmaker

from app.core.database import create_engine
from app.core.ports import (
    CandidateToStore,
    DesignatedCandidate,
    EmbeddingCandidate,
    ReactionStates,
    ReactionTarget,
    ReactionType,
    StreamingTrackRef,
)
from app.recommendation.repository import RecommendationRepository
from tests.support import recommendation, streaming
from tests.support.playback import (
    REACTION_TYPES,
    RECORD_NAMES,
    FakeReactionStateReader,
    FakeReactionStore,
    FakeReactionTargetReader,
    NormalReactionFakes,
    StoredReactions,
    fake_recommendation_id,
    normal_reaction_fakes,
    save_normal_reactions,
    store_normal_reactions,
)
from tests.support.recommendation import (
    M4,
    OTHER_ID,
    READER_ID,
    FakeRecommendationStore,
    fake_segment_id,
    normal_fakes,
)
from tests.support.streaming import ID1, ID2, fake_ref

PLAYBACK_PATH = Path(__file__).with_name("playback.py")

STORE_FUNCTIONS = ("add_event", "add_like", "remove_like", "add_dislike", "remove_dislike")


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


def ours(track_id: str, segment: str) -> ReactionTarget:
    """우리 곡의 대상. 구간의 ID는 가짜의 구간 ID다."""
    return ReactionTarget(track_id=track_id, segment_id=fake_segment_id(track_id, segment), refs=())


def designated(*track_ids: str) -> ReactionTarget:
    """지정 곡의 대상. 쌍은 Spotify의 쌍이다."""
    return ReactionTarget(track_id=None, segment_id=None, refs=tuple(spotify(i) for i in track_ids))


# --- 상수 -------------------------------------------------------------------------------------


def test_reaction_types_are_the_six_of_the_port_in_the_api_order() -> None:
    # API.md 4.8절의 순서다. 포트의 타입과 같은 값이어야 service의 테스트가 모든 종류를 돈다.
    assert REACTION_TYPES == (
        "started",
        "completed",
        "liked",
        "unliked",
        "disliked",
        "undisliked",
    )
    assert REACTION_TYPES == get_args(ReactionType)


def test_record_names_are_the_testcase_records() -> None:
    assert RECORD_NAMES == ("rd1", "rd2", "rb1", "ra2", "ra1", "rd1x", "ro1")


def test_ids_of_users_tracks_and_segments_are_imported_not_written_again() -> None:
    """ID1, ID2, READER_ID, OTHER_ID, fake_segment_id는 원래의 파일에서 가져온 것이다.

    같은 값을 두 곳에 적으면 한쪽만 고쳤을 때 테스트끼리 어긋난다. 파일의 내용에 그 값의 글자열이
    없는지와, 그 이름에 값을 대입하거나 그 이름의 함수를 다시 정의하는 문장이 없는지를 본다.
    """
    source = PLAYBACK_PATH.read_text(encoding="utf-8")

    for value in (
        ID1,
        ID2,
        str(READER_ID),
        READER_ID.hex,
        str(OTHER_ID),
        OTHER_ID.hex,
    ):
        assert value not in source
    tree = ast.parse(source)
    assigned = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Name)
    }
    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    names = {"ID1", "ID2", "READER_ID", "OTHER_ID", "fake_segment_id"}
    assert assigned.isdisjoint(names)
    assert defined.isdisjoint(names)
    # 전제: 위의 검사가 보는 값이 원래 파일의 값이다.
    assert (ID1, ID2) == (streaming.ID1, streaming.ID2)
    assert (READER_ID, OTHER_ID) == (recommendation.READER_ID, recommendation.OTHER_ID)


# --- FakeReactionTargetReader -----------------------------------------------------------------


async def test_target_reader_returns_the_target_only_to_the_user_of_the_record() -> None:
    record_id = uuid4()
    target = ours("track_b", "b1")
    reader = FakeReactionTargetReader({record_id: (READER_ID, target)})

    found = await reader.find_reaction_target(record_id, READER_ID)

    assert found is target
    assert await reader.find_reaction_target(record_id, OTHER_ID) is None
    assert await reader.find_reaction_target(uuid4(), READER_ID) is None


async def test_target_reader_without_records_finds_nothing() -> None:
    reader = FakeReactionTargetReader()

    assert reader.records == {}
    assert await reader.find_reaction_target(uuid4(), READER_ID) is None


async def test_target_reader_records_can_be_added_and_changed_by_the_test() -> None:
    first, second = uuid4(), uuid4()
    given = {first: (READER_ID, ours("track_a", "a1"))}
    reader = FakeReactionTargetReader(given)

    reader.records[second] = (OTHER_ID, designated(ID2))
    reader.records[first] = (READER_ID, designated(ID1))

    assert await reader.find_reaction_target(first, READER_ID) == designated(ID1)
    assert await reader.find_reaction_target(second, OTHER_ID) == designated(ID2)
    # 넘긴 사전은 복사해서 쥔다. 테스트가 가짜를 고쳐도 넘긴 사전은 그대로다.
    assert given == {first: (READER_ID, ours("track_a", "a1"))}


async def test_target_reader_records_every_call_in_order() -> None:
    record_id, unknown = uuid4(), uuid4()
    reader = FakeReactionTargetReader({record_id: (READER_ID, ours("track_a", "a2"))})

    await reader.find_reaction_target(record_id, READER_ID)
    await reader.find_reaction_target(record_id, OTHER_ID)
    await reader.find_reaction_target(unknown, READER_ID)

    assert reader.calls == [
        ("find_reaction_target", record_id, READER_ID),
        ("find_reaction_target", record_id, OTHER_ID),
        ("find_reaction_target", unknown, READER_ID),
    ]


# --- FakeReactionStore ------------------------------------------------------------------------


async def test_store_records_the_five_functions_with_their_arguments_in_order() -> None:
    store = FakeReactionStore()
    record_id = uuid4()
    target = ours("track_b", "b1")
    other_target = designated(ID1)

    assert await store.add_event(record_id, "liked", 42000) is None
    assert await store.add_like(READER_ID, target) is None
    assert await store.remove_like(OTHER_ID, other_target) is None
    assert await store.add_dislike(READER_ID, other_target) is None
    assert await store.remove_dislike(OTHER_ID, target) is None
    await store.add_event(record_id, "started", 0)

    assert store.calls == [
        ("add_event", record_id, "liked", 42000),
        ("add_like", READER_ID, target),
        ("remove_like", OTHER_ID, other_target),
        ("add_dislike", READER_ID, other_target),
        ("remove_dislike", OTHER_ID, target),
        ("add_event", record_id, "started", 0),
    ]
    # 받은 대상 객체를 그대로 남긴다.
    assert store.calls[1][2] is target


async def call_store(store: FakeReactionStore, name: str) -> None:
    """이름의 기능 하나를 정해 둔 인자로 부른다."""
    target = ours("track_a", "a1")
    if name == "add_event":
        await store.add_event(fake_recommendation_id("ra1"), "completed", 7)
    elif name == "add_like":
        await store.add_like(READER_ID, target)
    elif name == "remove_like":
        await store.remove_like(READER_ID, target)
    elif name == "add_dislike":
        await store.add_dislike(READER_ID, target)
    else:
        await store.remove_dislike(READER_ID, target)


@pytest.mark.parametrize("failing", STORE_FUNCTIONS)
async def test_store_raises_the_error_of_that_function_after_recording_the_call(
    failing: str,
) -> None:
    error = RuntimeError(f"{failing} 실패")
    store = FakeReactionStore(errors={failing: error})

    for name in STORE_FUNCTIONS:
        if name == failing:
            with pytest.raises(RuntimeError) as raised:
                await call_store(store, name)
            assert raised.value is error
        else:
            await call_store(store, name)

    # 예외를 던진 호출도 남고, 다른 기능은 던지지 않는다.
    assert [call[0] for call in store.calls] == list(STORE_FUNCTIONS)


async def test_store_without_errors_raises_nothing() -> None:
    store = FakeReactionStore()

    for name in STORE_FUNCTIONS:
        await call_store(store, name)

    assert [call[0] for call in store.calls] == list(STORE_FUNCTIONS)


# --- FakeReactionStateReader ------------------------------------------------------------------

A1 = fake_segment_id("track_a", "a1")
A2 = fake_segment_id("track_a", "a2")
B1 = fake_segment_id("track_b", "b1")

# 좋아요한 곡 둘, 좋아요한 쌍 ID1, 싫어요한 구간 둘, 싫어요한 쌍 ID2.
STATES = ReactionStates(
    liked_track_ids=frozenset({"track_a", "track_b"}),
    liked_refs=frozenset({spotify(ID1)}),
    disliked_segment_ids=frozenset({A2, B1}),
    disliked_refs=frozenset({spotify(ID2)}),
)


async def test_state_reader_returns_only_the_states_of_the_received_values() -> None:
    reader = FakeReactionStateReader(STATES)

    # 받은 값의 일부만 상태가 있다. track_b, b1, ID2는 상태가 있지만 받지 않았다.
    found = await reader.find_reaction_states(
        READER_ID, track_ids=["track_a", "track_c"], segment_ids=[A2, A1], refs=[spotify(ID1)]
    )

    assert found == ReactionStates(
        liked_track_ids=frozenset({"track_a"}),
        liked_refs=frozenset({spotify(ID1)}),
        disliked_segment_ids=frozenset({A2}),
        disliked_refs=frozenset(),
    )


async def test_state_reader_does_not_mix_liked_and_disliked_refs() -> None:
    reader = FakeReactionStateReader(STATES)

    only_id2 = await reader.find_reaction_states(
        READER_ID, track_ids=[], segment_ids=[], refs=[spotify(ID2)]
    )
    both = await reader.find_reaction_states(
        READER_ID, track_ids=[], segment_ids=[], refs=[spotify(ID1), spotify(ID2)]
    )

    assert only_id2 == ReactionStates(disliked_refs=frozenset({spotify(ID2)}))
    assert both == ReactionStates(
        liked_refs=frozenset({spotify(ID1)}), disliked_refs=frozenset({spotify(ID2)})
    )


async def test_state_reader_compares_each_state_with_its_own_kind_of_values() -> None:
    # 곡의 좋아요는 받은 곡과, 구간의 싫어요는 받은 구간과만 견준다. 곡을 받지 않으면 좋아요한 곡이
    # 없고, 구간을 받지 않으면 싫어요한 구간이 없다.
    reader = FakeReactionStateReader(STATES)

    no_tracks = await reader.find_reaction_states(
        READER_ID, track_ids=[], segment_ids=[A2, B1], refs=[]
    )
    no_segments = await reader.find_reaction_states(
        READER_ID, track_ids=["track_a", "track_b"], segment_ids=[], refs=[]
    )

    assert no_tracks == ReactionStates(disliked_segment_ids=frozenset({A2, B1}))
    assert no_segments == ReactionStates(liked_track_ids=frozenset({"track_a", "track_b"}))


async def test_state_reader_without_states_returns_empty_states() -> None:
    reader = FakeReactionStateReader()

    found = await reader.find_reaction_states(
        READER_ID, track_ids=["track_a"], segment_ids=[A1], refs=[spotify(ID1)]
    )

    assert reader.states == ReactionStates()
    assert found == ReactionStates()


async def test_state_reader_records_the_user_but_does_not_filter_by_it() -> None:
    # 사용자를 가리는 것은 저장소의 통합 테스트가 본다. 가짜는 정해 둔 상태를 누구에게나 준다.
    reader = FakeReactionStateReader(STATES)

    found = await reader.find_reaction_states(
        OTHER_ID, track_ids=["track_b"], segment_ids=[], refs=[]
    )

    assert found == ReactionStates(liked_track_ids=frozenset({"track_b"}))
    assert reader.calls == [("find_reaction_states", OTHER_ID, ("track_b",), (), ())]


async def test_state_reader_states_can_be_changed_by_the_test() -> None:
    reader = FakeReactionStateReader()

    reader.states = ReactionStates(disliked_refs=frozenset({fake_ref("f123")}))
    found = await reader.find_reaction_states(
        READER_ID, track_ids=[], segment_ids=[], refs=[fake_ref("f123"), spotify(ID1)]
    )

    assert found == ReactionStates(disliked_refs=frozenset({fake_ref("f123")}))


async def test_state_reader_records_the_received_values_as_tuples_in_order() -> None:
    reader = FakeReactionStateReader(STATES)

    await reader.find_reaction_states(
        READER_ID, track_ids=["track_b", "track_a"], segment_ids=[B1, A1], refs=[spotify(ID2)]
    )
    await reader.find_reaction_states(OTHER_ID, track_ids=(), segment_ids=(), refs=())

    assert reader.calls == [
        ("find_reaction_states", READER_ID, ("track_b", "track_a"), (B1, A1), (spotify(ID2),)),
        ("find_reaction_states", OTHER_ID, (), (), ()),
    ]


async def test_state_reader_raises_the_error_after_recording_the_call() -> None:
    error = RuntimeError("상태 읽기 실패")
    reader = FakeReactionStateReader(STATES, error=error)

    with pytest.raises(RuntimeError) as raised:
        await reader.find_reaction_states(READER_ID, track_ids=["track_a"], segment_ids=[], refs=[])

    assert raised.value is error
    assert reader.calls == [("find_reaction_states", READER_ID, ("track_a",), (), ())]


# --- 함께 쓰는 기록 ---------------------------------------------------------------------------


async def test_fakes_given_the_same_list_record_into_it_in_order() -> None:
    # 위치 알림의 가짜(tests/support/recommendation.py)와 같은 목록을 넘기면, 가짜들에 걸친 호출의
    # 순서를 한 목록에서 본다.
    shared: list[tuple[object, ...]] = []
    record_id = uuid4()
    target = ours("track_b", "b1")
    targets = FakeReactionTargetReader({record_id: (READER_ID, target)}, calls=shared)
    store = FakeReactionStore(calls=shared)
    states = FakeReactionStateReader(calls=shared)
    recommendations = FakeRecommendationStore(calls=shared)

    await recommendations.find_scene_id(record_id, READER_ID)
    await targets.find_reaction_target(record_id, READER_ID)
    await store.add_event(record_id, "disliked", 10)
    await states.find_reaction_states(READER_ID, track_ids=["track_b"], segment_ids=[], refs=[])
    await store.add_dislike(READER_ID, target)

    assert shared == [
        ("find_scene_id", record_id, READER_ID),
        ("find_reaction_target", record_id, READER_ID),
        ("add_event", record_id, "disliked", 10),
        ("find_reaction_states", READER_ID, ("track_b",), (), ()),
        ("add_dislike", READER_ID, target),
    ]
    assert targets.calls is shared and store.calls is shared and states.calls is shared


async def test_failing_calls_are_recorded_into_the_shared_list() -> None:
    shared: list[tuple[object, ...]] = []
    error = RuntimeError("실패")
    store = FakeReactionStore(errors={"add_like": error}, calls=shared)
    states = FakeReactionStateReader(error=error, calls=shared)
    target = designated(ID1)

    with pytest.raises(RuntimeError):
        await store.add_like(READER_ID, target)
    with pytest.raises(RuntimeError):
        await states.find_reaction_states(READER_ID, track_ids=[], segment_ids=[], refs=[])

    assert shared == [
        ("add_like", READER_ID, target),
        ("find_reaction_states", READER_ID, (), (), ()),
    ]


def test_fakes_without_a_list_each_record_into_their_own() -> None:
    targets, store, states = (
        FakeReactionTargetReader(),
        FakeReactionStore(),
        FakeReactionStateReader(),
    )

    assert targets.calls == store.calls == states.calls == []
    assert targets.calls is not store.calls
    assert store.calls is not states.calls
    assert targets.calls is not states.calls
    assert FakeReactionStore().calls is not store.calls


# --- fake_recommendation_id -------------------------------------------------------------------


def test_fake_recommendation_id_is_the_same_for_the_same_name_only() -> None:
    assert fake_recommendation_id("rd1") == fake_recommendation_id("rd1")
    ids = {fake_recommendation_id(name) for name in (*RECORD_NAMES, "rd", "rd1 ", "")}
    assert len(ids) == len(RECORD_NAMES) + 3
    assert all(isinstance(i, UUID) for i in ids)


# --- normal_reaction_fakes --------------------------------------------------------------------

# testcase.md 머리의 "정상 상태"의 선곡 기록마다 (사용자, 대상). 대상은 "대상(rX)"의 뜻 그대로이며,
# 도우미 함수(ours, designated)를 거치지 않고 글자 그대로 적는다.
EXPECTED_RECORDS: dict[str, tuple[UUID, ReactionTarget]] = {
    "rd1": (
        READER_ID,
        ReactionTarget(
            track_id=None,
            segment_id=None,
            refs=(StreamingTrackRef(service="spotify", track_id=ID1),),
        ),
    ),
    "rd2": (
        READER_ID,
        ReactionTarget(
            track_id=None,
            segment_id=None,
            refs=(StreamingTrackRef(service="spotify", track_id=ID2),),
        ),
    ),
    "rb1": (
        READER_ID,
        ReactionTarget(track_id="track_b", segment_id=fake_segment_id("track_b", "b1"), refs=()),
    ),
    "ra2": (
        READER_ID,
        ReactionTarget(track_id="track_a", segment_id=fake_segment_id("track_a", "a2"), refs=()),
    ),
    "ra1": (
        READER_ID,
        ReactionTarget(track_id="track_a", segment_id=fake_segment_id("track_a", "a1"), refs=()),
    ),
    "rd1x": (
        READER_ID,
        ReactionTarget(
            track_id=None,
            segment_id=None,
            refs=(StreamingTrackRef(service="spotify", track_id=ID1),),
        ),
    ),
    "ro1": (
        OTHER_ID,
        ReactionTarget(track_id="track_a", segment_id=fake_segment_id("track_a", "a1"), refs=()),
    ),
}


def test_normal_reaction_fakes_share_one_empty_list() -> None:
    fakes = normal_reaction_fakes()

    assert isinstance(fakes, NormalReactionFakes)
    assert fakes.calls == []
    assert fakes.targets.calls is fakes.calls
    assert fakes.store.calls is fakes.calls
    assert [field.name for field in dataclasses.fields(fakes)] == [
        "targets",
        "store",
        "calls",
        "recommendation_ids",
        "target_of",
    ]


def test_normal_reaction_fakes_name_the_records_by_the_testcase_names() -> None:
    fakes = normal_reaction_fakes()

    assert list(fakes.recommendation_ids) == list(RECORD_NAMES)
    assert dict(fakes.recommendation_ids) == {
        name: fake_recommendation_id(name) for name in RECORD_NAMES
    }
    assert len(set(fakes.recommendation_ids.values())) == len(RECORD_NAMES)


def test_normal_reaction_fakes_hold_the_testcase_targets() -> None:
    fakes = normal_reaction_fakes()

    assert list(fakes.target_of) == list(RECORD_NAMES)
    assert dict(fakes.target_of) == {name: target for name, (_, target) in EXPECTED_RECORDS.items()}


def test_normal_reaction_fakes_use_the_segment_ids_of_the_position_fakes() -> None:
    # 위치 알림의 가짜와 같은 구간 ID다. 그래서 두 Epic의 가짜를 함께 끼운 테스트가 구간을 견줄 수
    # 있다.
    segment_ids = normal_fakes().segment_ids
    target_of = normal_reaction_fakes().target_of

    assert target_of["rb1"].segment_id == segment_ids["b1"]
    assert target_of["ra2"].segment_id == segment_ids["a2"]
    assert target_of["ra1"].segment_id == segment_ids["a1"]
    assert target_of["ro1"].segment_id == segment_ids["a1"]


async def test_normal_reaction_fakes_find_each_target_only_for_its_user() -> None:
    fakes = normal_reaction_fakes()

    for name, (user_id, target) in EXPECTED_RECORDS.items():
        other_user = OTHER_ID if user_id == READER_ID else READER_ID
        record_id = fakes.recommendation_ids[name]
        assert await fakes.targets.find_reaction_target(record_id, user_id) == target, name
        assert await fakes.targets.find_reaction_target(record_id, other_user) is None, name
    assert set(fakes.targets.records) == set(fakes.recommendation_ids.values())
    assert len(fakes.calls) == 2 * len(EXPECTED_RECORDS)


async def test_normal_reaction_fakes_store_raises_nothing() -> None:
    fakes = normal_reaction_fakes()

    for name in STORE_FUNCTIONS:
        await call_store(fakes.store, name)

    assert [call[0] for call in fakes.calls] == list(STORE_FUNCTIONS)


async def test_normal_reaction_fakes_are_new_objects_on_every_call() -> None:
    first, second = normal_reaction_fakes(), normal_reaction_fakes()

    assert first.targets is not second.targets
    assert first.store is not second.store
    assert first.calls is not second.calls
    first.targets.records.clear()
    await first.store.add_event(uuid4(), "started", 0)

    assert second.calls == []
    assert await second.targets.find_reaction_target(
        second.recommendation_ids["rb1"], READER_ID
    ) == ours("track_b", "b1")


# --- 정상 상태를 데이터베이스에 만드는 도우미 -------------------------------------------------

# testcase.md 머리의 "정상 상태"의 선곡 기록마다 저장되어야 하는 값. 장면, 구간은 이름이며, 테스트가
# 도우미가 돌려준 ID로 바꾼다. 값은 testcase.md의 글자 그대로다.
# (사용자, 장면, rank_idx, selection_reason, 곡, 구간, 유사도, 서비스 열)
EXPECTED_STORED_RECORDS: dict[
    str, tuple[UUID, str, int, str, str | None, str | None, float | None, str | None]
] = {
    "rd1": (READER_ID, "s2", 0, "designated", None, None, None, ID1),
    "rd2": (READER_ID, "s2", 1, "designated", None, None, None, ID2),
    "rb1": (READER_ID, "s2", 2, "embedding", "track_b", "b1", 1.0, None),
    "ra2": (READER_ID, "s2", 3, "embedding", "track_a", "a2", 0.8, None),
    "ra1": (READER_ID, "s2", 4, "embedding", "track_a", "a1", 0.0, None),
    "rd1x": (READER_ID, "t1", 0, "designated", None, None, None, ID1),
    "ro1": (OTHER_ID, "s1", 0, "embedding", "track_a", "a1", 1.0, None),
}


async def stored_records(connection: AsyncConnection) -> dict[UUID, Any]:
    """recommendations의 모든 행을 도우미와 저장소를 거치지 않고 SQL로 읽는다. 선곡 ID → 행."""
    rows = await connection.execute(
        text(
            "SELECT id, user_id, scene_id, candidate_list_id, rank_idx, selection_reason, "
            "embedding_model_id, track_id, segment_id, similarity, spotify_track_id "
            "FROM recommendations"
        )
    )
    return {row.id: row for row in rows}


async def reaction_table_counts(connection: AsyncConnection) -> dict[str, int]:
    return {
        table: int(await connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0)
        for table in ("playback_events", "likes", "dislikes")
    }


def check_stored_records(stored: StoredReactions, rows: Mapping[UUID, Any]) -> None:
    """저장된 일곱 행이 testcase.md의 선곡 기록과 같은지 본다. 이름마다 값을 견주고, 세 목록의
    candidate_list_id가 목록 안에서 같고 목록끼리 다른지 본다."""
    ids = stored.recommendation_ids
    m4 = stored.books.model_ids[M4]

    assert list(ids) == list(RECORD_NAMES)
    assert len(set(ids.values())) == len(RECORD_NAMES)
    assert set(rows) == set(ids.values())
    for name, expected in EXPECTED_STORED_RECORDS.items():
        user_id, scene, rank_idx, reason, track, segment, similarity, service = expected
        row = rows[ids[name]]
        assert (
            row.user_id,
            row.scene_id,
            row.rank_idx,
            row.selection_reason,
            row.embedding_model_id,
            row.track_id,
            row.segment_id,
            row.similarity,
            row.spotify_track_id,
        ) == (
            user_id,
            stored.books.scene_ids[scene],
            rank_idx,
            reason,
            m4,
            track,
            None if segment is None else stored.tracks.segment_ids[segment],
            similarity,
            service,
        ), name
    lists = [
        {rows[ids[name]].candidate_list_id for name in names}
        for names in (("rd1", "rd2", "rb1", "ra2", "ra1"), ("rd1x",), ("ro1",))
    ]
    assert [len(candidate_list) for candidate_list in lists] == [1, 1, 1]
    assert len(set().union(*lists)) == 3


@pytest.mark.integration
async def test_save_normal_reactions_stores_the_normal_records_through_save_candidates(
    db_engine: AsyncEngine,
    db_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """선곡 기록 셋은 위치 알림의 저장 기능(save_candidates)으로 목록마다 한 번씩 넣는다.

    저장 기능을 감싸 받은 인자를 기록한다. SQL로 직접 넣으면 기록이 비어 드러난다. 목록의 순서나
    유사도가 testcase.md와 다르면, 기록한 인자와 저장된 행이 함께 어긋나 드러난다. 저장된 행은 다른
    연결에서 SQL로 읽으므로, 커밋하지 않았으면 보이지 않는다. 반응과 상태의 세 테이블은 비어 있다.
    """
    saved: list[tuple[object, ...]] = []
    original = RecommendationRepository.save_candidates

    async def recording_save_candidates(
        self: RecommendationRepository,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]:
        ids = await original(
            self,
            user_id=user_id,
            scene_id=scene_id,
            embedding_model_id=embedding_model_id,
            candidates=candidates,
        )
        saved.append((user_id, scene_id, embedding_model_id, tuple(candidates), tuple(ids)))
        return ids

    monkeypatch.setattr(RecommendationRepository, "save_candidates", recording_save_candidates)

    stored = await save_normal_reactions(db_session_factory)

    async with db_engine.connect() as connection:
        rows = await stored_records(connection)
        counts = await reaction_table_counts(connection)

    assert isinstance(stored, StoredReactions)
    assert [field.name for field in dataclasses.fields(stored)] == [
        "books",
        "tracks",
        "recommendation_ids",
    ]
    ids = stored.recommendation_ids
    scenes = stored.books.scene_ids
    segments = stored.tracks.segment_ids
    m4 = stored.books.model_ids[M4]
    assert stored.tracks.model_ids[M4] == m4
    assert saved == [
        (
            READER_ID,
            scenes["s2"],
            m4,
            (
                DesignatedCandidate((spotify(ID1),)),
                DesignatedCandidate((spotify(ID2),)),
                EmbeddingCandidate("track_b", segments["b1"], 1.0),
                EmbeddingCandidate("track_a", segments["a2"], 0.8),
                EmbeddingCandidate("track_a", segments["a1"], 0.0),
            ),
            (ids["rd1"], ids["rd2"], ids["rb1"], ids["ra2"], ids["ra1"]),
        ),
        (
            READER_ID,
            scenes["t1"],
            m4,
            (DesignatedCandidate((spotify(ID1),)),),
            (ids["rd1x"],),
        ),
        (
            OTHER_ID,
            scenes["s1"],
            m4,
            (EmbeddingCandidate("track_a", segments["a1"], 1.0),),
            (ids["ro1"],),
        ),
    ]
    check_stored_records(stored, rows)
    assert counts == {"playback_events": 0, "likes": 0, "dislikes": 0}


@pytest.mark.integration
def test_store_normal_reactions_stores_the_normal_records_with_its_own_engine(
    clean_db: str,
) -> None:
    """동기 테스트에서 부른다. 저장한 것이 다른 엔진에서 보여야 커밋한 것이다."""
    stored = store_normal_reactions(clean_db)

    async def read() -> tuple[dict[UUID, Any], dict[str, int]]:
        engine = create_engine(clean_db)
        try:
            async with engine.connect() as connection:
                return await stored_records(connection), await reaction_table_counts(connection)
        finally:
            await engine.dispose()

    rows, counts = asyncio.run(read())
    check_stored_records(stored, rows)
    assert counts == {"playback_events": 0, "likes": 0, "dislikes": 0}
