"""반응 기록 service(app/playback/service.py)의 규칙(E7 S7.3).

docs/backlog/epic-7/testcase.md의 TC-7.3.1~TC-7.3.4와 TC-7.3.14의 service 부분을 확인한다. 계약은
docs/API.md 4.8절(POST …/events)이고, service가 기대는 포트와 의존 방향은 ADR-078이 정한다.

- "정상 상태"를 담은 가짜 둘(tests/support/playback.py의 normal_reaction_fakes)을 끼운다.
  데이터베이스와 앱을 쓰지 않는다. 두 가짜는 한 목록(calls)에 받은 호출을 부른 순서대로 남긴다.
- 호출은 목록을 통째로 견준다. 그래서 부르면 안 되는 기능을 더 부르거나 순서를 바꾸면 실패한다.
- 상태의 기능이 받은 대상은 값만이 아니라 객체로 견준다(is). service는 찾은 대상을 고치거나 새로
  만들지 않고 그대로 넘기므로(ADR-078), 값이 같은 새 객체를 넘겨도 실패한다.
"""

import dataclasses
import inspect
import logging
import re
import sys
from pathlib import Path
from typing import get_args, get_type_hints
from uuid import UUID

import pytest

from app.core.errors import NOT_FOUND, AppError
from app.core.ports import (
    ReactionStore,
    ReactionTarget,
    ReactionTargetReader,
    ReactionType,
    StreamingTrackRef,
)
from app.playback.service import Reaction, ReactionService
from tests.support.imports import imported_modules
from tests.support.playback import (
    REACTION_TYPES,
    FakeReactionStore,
    NormalReactionFakes,
    fake_recommendation_id,
    normal_reaction_fakes,
)
from tests.support.recommendation import OTHER_ID, READER_ID
from tests.support.streaming import ID1, fake_ref

SERVICE_PATH = Path(__file__).resolve().parents[2] / "app" / "playback" / "service.py"
SERVICE_LOGGER = "app.playback.service"

POSITION_MS = 42000

# 반응의 종류마다 부르는 상태의 기능(API.md 4.8절의 표). started와 completed는 상태를 바꾸지 않는다.
STATE_FUNCTION: dict[ReactionType, str | None] = {
    "started": None,
    "completed": None,
    "liked": "add_like",
    "unliked": "remove_like",
    "disliked": "add_dislike",
    "undisliked": "remove_dislike",
}
STATE_TYPES: tuple[ReactionType, ...] = ("liked", "unliked", "disliked", "undisliked")

Call = tuple[object, ...]


# --- 도우미 ------------------------------------------------------------------------------------


def make_service(
    fakes: NormalReactionFakes, store: FakeReactionStore | None = None
) -> ReactionService:
    """정상 상태의 가짜를 끼운 service. store를 넘기면 가짜 저장소만 그것으로 바꾼다."""
    return ReactionService(targets=fakes.targets, store=fakes.store if store is None else store)


def expected_calls(
    recommendation_id: UUID,
    user_id: UUID,
    reaction_type: ReactionType,
    position_ms: int,
    target: ReactionTarget,
) -> list[Call]:
    """반응 하나에 service가 부르는 호출의 목록. 대상 찾기, 반응 더하기, (해당하면) 상태의 기능."""
    calls: list[Call] = [
        ("find_reaction_target", recommendation_id, user_id),
        ("add_event", recommendation_id, reaction_type, position_ms),
    ]
    state = STATE_FUNCTION[reaction_type]
    if state is not None:
        calls.append((state, user_id, target))
    return calls


def state_calls(calls: list[Call]) -> list[Call]:
    """호출 가운데 상태의 기능(add_like, remove_like, add_dislike, remove_dislike)만."""
    names = {name for name in STATE_FUNCTION.values() if name is not None}
    return [call for call in calls if call[0] in names]


def assert_not_found(error: AppError) -> None:
    assert (error.status_code, error.code, error.message, error.detail) == (
        404,
        NOT_FOUND.code,
        NOT_FOUND.message,
        None,
    )


def test_state_function_table_covers_exactly_the_six_reactions() -> None:
    # 전제: 이 파일의 표가 포트의 반응의 종류와 도우미의 REACTION_TYPES를 빠짐없이 다룬다.
    assert tuple(STATE_FUNCTION) == REACTION_TYPES
    assert set(STATE_FUNCTION) == set(get_args(ReactionType))
    assert STATE_TYPES == tuple(name for name, state in STATE_FUNCTION.items() if state)


# --- 레코드와 생성자 ------------------------------------------------------------------------------


def test_reaction_is_a_frozen_record_of_the_type_and_the_position() -> None:
    assert dataclasses.is_dataclass(Reaction)
    assert vars(Reaction)["__dataclass_params__"].frozen
    assert [field.name for field in dataclasses.fields(Reaction)] == ["type", "position_ms"]
    assert get_type_hints(Reaction) == {"type": ReactionType, "position_ms": int}


def test_constructor_takes_exactly_the_two_ports() -> None:
    # 포트 둘에만 기댄다(ADR-078). 상태를 읽는 ReactionStateReader는 받지 않는다.
    parameters = inspect.signature(ReactionService.__init__).parameters
    assert list(parameters) == ["self", "targets", "store"]
    assert all(
        parameter.kind is inspect.Parameter.KEYWORD_ONLY
        for name, parameter in parameters.items()
        if name != "self"
    )
    assert get_type_hints(ReactionService.__init__) == {
        "targets": ReactionTargetReader,
        "store": ReactionStore,
        "return": type(None),
    }
    assert inspect.iscoroutinefunction(ReactionService.record)
    assert list(inspect.signature(ReactionService.record).parameters) == [
        "self",
        "recommendation_id",
        "user_id",
        "reaction",
    ]
    assert get_type_hints(ReactionService.record) == {
        "recommendation_id": UUID,
        "user_id": UUID,
        "reaction": Reaction,
        "return": type(None),
    }


# --- TC-7.3.1 종류마다 부르는 기능 ----------------------------------------------------------------


@pytest.mark.parametrize("reaction_type", REACTION_TYPES)
async def test_each_reaction_calls_find_add_event_and_only_its_state_function(
    reaction_type: ReactionType,
) -> None:
    fakes = normal_reaction_fakes()
    rb1 = fakes.recommendation_ids["rb1"]
    target = fakes.target_of["rb1"]

    await make_service(fakes).record(rb1, READER_ID, Reaction(reaction_type, POSITION_MS))

    assert fakes.calls == expected_calls(rb1, READER_ID, reaction_type, POSITION_MS, target)
    states = state_calls(fakes.calls)
    if STATE_FUNCTION[reaction_type] is None:
        assert states == []
    else:
        # 찾은 대상 객체를 그대로 넘긴다. 값이 같은 새 객체도 안 된다.
        assert len(states) == 1
        assert states[0][2] is target


# --- TC-7.3.2 지정 곡의 대상 ---------------------------------------------------------------------


@pytest.mark.parametrize("reaction_type", STATE_TYPES)
async def test_designated_target_is_passed_as_the_pair_without_track_or_segment(
    reaction_type: ReactionType,
) -> None:
    fakes = normal_reaction_fakes()
    rd1 = fakes.recommendation_ids["rd1"]
    target = fakes.target_of["rd1"]
    # 전제: 대상(rd1)은 쌍 (spotify, ID1) 하나이고 곡과 구간이 없다.
    assert target == ReactionTarget(
        track_id=None,
        segment_id=None,
        refs=(StreamingTrackRef(service="spotify", track_id=ID1),),
    )

    await make_service(fakes).record(rd1, READER_ID, Reaction(reaction_type, POSITION_MS))

    assert fakes.calls == expected_calls(rd1, READER_ID, reaction_type, POSITION_MS, target)
    (state,) = state_calls(fakes.calls)
    passed = state[2]
    assert passed is target
    assert isinstance(passed, ReactionTarget)
    assert (passed.track_id, passed.segment_id) == (None, None)
    assert passed.refs == (StreamingTrackRef(service="spotify", track_id=ID1),)


async def test_pair_of_a_service_not_in_the_registry_is_passed_as_it_is() -> None:
    # 가짜 서비스를 등록표에 더하지 않는다. service는 등록표를 보지 않고 쌍을 값으로만
    # 넘긴다(ADR-075).
    fakes = normal_reaction_fakes()
    rd1 = fakes.recommendation_ids["rd1"]
    fake_target = ReactionTarget(track_id=None, segment_id=None, refs=(fake_ref("f123"),))
    fakes.targets.records[rd1] = (READER_ID, fake_target)

    await make_service(fakes).record(rd1, READER_ID, Reaction("liked", POSITION_MS))

    assert fakes.calls == [
        ("find_reaction_target", rd1, READER_ID),
        ("add_event", rd1, "liked", POSITION_MS),
        ("add_like", READER_ID, fake_target),
    ]
    assert fakes.calls[2][2] is fake_target


def test_service_does_not_know_the_service_name() -> None:
    """파일의 코드, 주석, 독스트링에 스트리밍 서비스의 이름이 없다(대소문자를 가리지 않는다)."""
    assert "spotify" not in SERVICE_PATH.read_text(encoding="utf-8").lower()


# --- TC-7.3.3 없는 기록과 다른 사용자의 기록 ------------------------------------------------


@pytest.mark.parametrize("record_name", ["ro1", "missing"])
async def test_record_of_another_user_or_unknown_id_is_not_found_without_touching_the_store(
    record_name: str,
) -> None:
    fakes = normal_reaction_fakes()
    if record_name == "missing":
        recommendation_id = fake_recommendation_id("no-such-record")
        # 전제: 정상 상태의 어느 선곡 ID와도 다르다.
        assert recommendation_id not in fakes.recommendation_ids.values()
    else:
        recommendation_id = fakes.recommendation_ids[record_name]
        # 전제: ro1은 other의 기록이다. 사용자를 보지 않고 찾으면 찾아진다.
        assert fakes.targets.records[recommendation_id][0] == OTHER_ID

    with pytest.raises(AppError) as raised:
        await make_service(fakes).record(
            recommendation_id, READER_ID, Reaction("liked", POSITION_MS)
        )

    assert_not_found(raised.value)
    assert fakes.calls == [("find_reaction_target", recommendation_id, READER_ID)]


# --- TC-7.3.4 순서와 중복을 검사하지 않는다 -------------------------------------------------


async def test_every_reaction_is_recorded_in_order_without_remembering_the_previous_one() -> None:
    fakes = normal_reaction_fakes()
    ra1 = fakes.recommendation_ids["ra1"]
    target = fakes.target_of["ra1"]
    service = make_service(fakes)
    sent: list[tuple[ReactionType, int]] = [
        ("completed", 1000),
        ("liked", 2000),
        ("liked", 3000),
        ("unliked", 4000),
        ("unliked", 5000),
        ("disliked", 6000),
        ("disliked", 7000),
    ]

    for reaction_type, position_ms in sent:
        await service.record(ra1, READER_ID, Reaction(reaction_type, position_ms))

    expected: list[Call] = []
    for reaction_type, position_ms in sent:
        expected += expected_calls(ra1, READER_ID, reaction_type, position_ms, target)
    assert fakes.calls == expected
    events = [call for call in fakes.calls if call[0] == "add_event"]
    assert [(call[2], call[3]) for call in events] == sent
    states = state_calls(fakes.calls)
    assert len(states) == 6
    assert all(call[2] is target for call in states)


# --- 빈 대상 ------------------------------------------------------------------------------------


@pytest.mark.parametrize("reaction_type", STATE_TYPES)
async def test_empty_target_is_passed_to_the_state_function_too(
    reaction_type: ReactionType,
) -> None:
    # 형식에 맞지 않는 저장값의 대상은 곡도 구간도 쌍도 없다. 문장을 보낼지는 저장소가
    # 정한다(ADR-078).
    fakes = normal_reaction_fakes()
    empty_id = fake_recommendation_id("empty-target")
    assert empty_id not in fakes.recommendation_ids.values()
    empty = ReactionTarget(track_id=None, segment_id=None, refs=())
    fakes.targets.records[empty_id] = (READER_ID, empty)

    await make_service(fakes).record(empty_id, READER_ID, Reaction(reaction_type, POSITION_MS))

    assert fakes.calls == expected_calls(empty_id, READER_ID, reaction_type, POSITION_MS, empty)
    (state,) = state_calls(fakes.calls)
    assert state[2] is empty


# --- 예외를 잡지 않는다 --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("failing", "reaction_type"),
    [
        ("add_event", "started"),
        ("add_event", "liked"),
        ("add_like", "liked"),
        ("remove_like", "unliked"),
        ("add_dislike", "disliked"),
        ("remove_dislike", "undisliked"),
    ],
)
async def test_store_error_goes_up_as_it_is_and_nothing_is_called_after_it(
    failing: str, reaction_type: ReactionType
) -> None:
    fakes = normal_reaction_fakes()
    rb1 = fakes.recommendation_ids["rb1"]
    error = RuntimeError("x")
    store = FakeReactionStore(errors={failing: error}, calls=fakes.calls)

    with pytest.raises(RuntimeError) as raised:
        await make_service(fakes, store).record(
            rb1, READER_ID, Reaction(reaction_type, POSITION_MS)
        )

    assert raised.value is error
    full = expected_calls(rb1, READER_ID, reaction_type, POSITION_MS, fakes.target_of["rb1"])
    failed_at = [call[0] for call in full].index(failing)
    assert fakes.calls == full[: failed_at + 1]


# --- 로그 ---------------------------------------------------------------------------------------


def reaction_word(reaction_type: str) -> re.Pattern[str]:
    """반응의 종류가 낱말로 든 것. liked가 unliked나 disliked 안에 든 것은 세지 않는다."""
    return re.compile(rf"(?<![A-Za-z_]){reaction_type}(?![A-Za-z_])")


async def test_one_line_with_user_record_and_type_and_no_pair(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fakes = normal_reaction_fakes()
    rd1 = fakes.recommendation_ids["rd1"]

    await make_service(fakes).record(rd1, READER_ID, Reaction("liked", POSITION_MS))

    messages = [record.getMessage() for record in caplog.records if record.name == SERVICE_LOGGER]
    assert len(messages) == 1, messages
    (line,) = messages
    assert str(READER_ID) in line
    assert str(rd1) in line
    assert reaction_word("liked").search(line), line
    assert not reaction_word("unliked").search(line), line
    assert not reaction_word("disliked").search(line), line
    assert ID1 not in caplog.text


async def test_log_has_no_track_or_segment_of_the_target(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fakes = normal_reaction_fakes()
    rb1 = fakes.recommendation_ids["rb1"]
    target = fakes.target_of["rb1"]
    assert target.track_id is not None and target.segment_id is not None

    await make_service(fakes).record(rb1, READER_ID, Reaction("disliked", POSITION_MS))

    messages = [record.getMessage() for record in caplog.records if record.name == SERVICE_LOGGER]
    assert len(messages) == 1, messages
    assert reaction_word("disliked").search(messages[0]), messages[0]
    assert target.track_id not in caplog.text
    assert str(target.segment_id) not in caplog.text


# --- TC-7.3.14 의존 (service 부분) ---------------------------------------------------------------


def test_service_imports_only_the_standard_library_and_app_core() -> None:
    """service.py가 import하는 것은 표준 라이브러리와 app.core뿐이다.

    SQLAlchemy, FastAPI, pydantic, 다른 기능 폴더, app/adapters/, 이 폴더의 repository와 models를
    import하지 않는다(ARCHITECTURE.md 8절, ADR-078).
    """
    modules = imported_modules(SERVICE_PATH)
    # 전제: 도우미가 import를 찾는다. 포트를 가져오지 못하면 service를 만들 수 없다.
    assert "app.core.ports" in modules

    top_level = {name.split(".")[0] for name in modules}
    assert top_level - sys.stdlib_module_names - {"app"} == set(), top_level
    assert not top_level & {"sqlalchemy", "fastapi", "pydantic"}
    app_modules = {name for name in modules if name == "app" or name.startswith("app.")}
    assert all(name.startswith("app.core.") for name in app_modules), app_modules


def test_service_raises_not_found_with_the_common_error_kind() -> None:
    # 없는 기록의 404는 app/core/errors.py의 NOT_FOUND로만 만든다. AppError를 직접 만들지 않는다.
    source = SERVICE_PATH.read_text(encoding="utf-8")
    modules = imported_modules(SERVICE_PATH)
    assert "app.core.errors.NOT_FOUND" in modules
    assert "app.core.errors.AppError" not in modules
    assert "AppError" not in source
