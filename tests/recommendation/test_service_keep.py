"""위치 알림 service(app/recommendation/service.py)의 검증과 keep 판단(E6 S6.4).

docs/backlog/epic-6/testcase.md의 TC-6.4.14, TC-6.4.15, TC-6.4.16과, TC-6.4.17, TC-6.4.18 가운데
"어느 종류의 응답인가"와 "재생 중인 후보의 장면을 어떻게 찾는가"를 확인한다. 계약은 docs/API.md
4.7절(POST …/position)이고, 판단의 순서는 ADR-072, service가 기대는 포트는 ADR-070이 정한다.

- "정상 상태"를 담은 가짜 셋(tests/support/recommendation.py의 normal_fakes)과 가짜 ObjectStorage
  (tests/support/music.py)를 끼운다. 데이터베이스와 앱을 쓰지 않는다. 네 가짜는 한 목록(calls)에
  받은 호출을 부른 순서대로 남긴다.
- 재생 중인 후보의 선곡 ID는 가짜 저장소에 기록을 미리 심어(add_record) 만든다. add_record는 포트의
  기능이 아니어서 calls에 남지 않는다.
- keep인 결과와 오류는 끝까지 단언한다. 결과가 Keep()과 같은지, 오류의 상태와 code와 detail의
  field의 목록, 네 가짜가 받은 호출의 목록을 통째로 견준다. detail의 reason은 글자 그대로 견주지
  않는다.
- play인 결과는 종류(Play)만 단언한다. 후보의 내용과 수, play인 요청에서 모델 찾기, 벡터 검색,
  서명, 저장이 불렸는지는 이 파일에서 보지 않는다(다음 step이 그 자리를 채운 뒤에도 이 파일은 고치지
  않은 채 초록이어야 한다). play인 요청에서는 첫 호출이 장면 찾기이고, 재생 중인 후보의 장면을
  찾았다면 그것이 둘째 호출이라는 것까지만 본다.
"""

import dataclasses
import inspect
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, get_type_hints
from uuid import UUID

import pytest

from app.core.errors import NOT_FOUND, AppError, FieldProblem, range_validation_error
from app.core.ports import (
    ObjectStorage,
    ReactionStateReader,
    RecommendationStore,
    SceneReader,
    SceneToStore,
    StreamingTrackRef,
    VectorSearch,
)
from app.recommendation.service import (
    Candidate,
    CandidateSegment,
    Keep,
    Play,
    PositionNotice,
    PositionResult,
    PositionService,
)
from tests.support.imports import imported_modules
from tests.support.music import FakeObjectStorage
from tests.support.playback import FakeReactionStateReader
from tests.support.recommendation import (
    BOOK_A,
    M4,
    OTHER_ID,
    READER_ID,
    NormalFakes,
    normal_fakes,
    normal_state_books,
)

SERVICE_PATH = Path(__file__).resolve().parents[2] / "app" / "recommendation" / "service.py"

TOP_K = 10
MISSING_BOOK = "no-such-book"
# 가짜 저장소에 기록이 없는 선곡 ID.
UNKNOWN_RECOMMENDATION_ID = UUID("9e8d7c6b-5a49-4382-a716-5544332211ff")

HANGUL = re.compile(r"[가-힣]")


# --- 도우미 ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Env:
    """service 하나와 그것에 끼운 네 가짜."""

    service: PositionService
    fakes: NormalFakes
    storage: FakeObjectStorage
    calls: list[tuple[object, ...]]  # 네 가짜가 함께 남기는 기록


def make_env() -> Env:
    """정상 상태를 담은 가짜 넷을 끼운 service. 기본 모델은 m4, k는 10이다."""
    fakes = normal_fakes()
    storage = FakeObjectStorage()
    # 저장소의 호출도 세 가짜와 같은 목록에 남게 한다. 그래서 calls 하나로 네 가짜를 모두 본다.
    storage.calls = fakes.calls
    service = PositionService(
        scenes=fakes.scenes,
        search=fakes.search,
        store=fakes.store,
        storage=storage,
        # 상태 읽기의 가짜는 calls와 따로 기록한다. 이 파일이 견주는 호출의 목록은 E6의 것 그대로다.
        reactions=FakeReactionStateReader(),
        default_embedding_model=M4,
        top_k=TOP_K,
    )
    return Env(service=service, fakes=fakes, storage=storage, calls=fakes.calls)


@pytest.fixture
def env() -> Env:
    return make_env()


def notice(chapter_no: int, first: int, last: int, current: UUID | None = None) -> PositionNotice:
    return PositionNotice(
        chapter_no=chapter_no,
        first_sentence_idx=first,
        last_sentence_idx=last,
        current_recommendation_id=current,
    )


def find_scenes_call(book_id: str, chapter_no: int, first: int, last: int) -> tuple[object, ...]:
    return ("find_scenes", book_id, chapter_no, first, last)


def find_scene_id_call(recommendation_id: UUID, user_id: UUID) -> tuple[object, ...]:
    return ("find_scene_id", recommendation_id, user_id)


def record(env: Env, user_id: UUID, scene: str) -> UUID:
    """user_id가 장면 scene(testcase.md의 이름)에서 받은 후보의 기록을 심고 선곡 ID를 돌려준다."""
    return env.fakes.store.add_record(user_id=user_id, scene_id=env.fakes.scene_ids[scene])


# 재생 중인 후보의 선곡 ID를 정하는 방법. None이면 재생 중인 곡이 없다.
CurrentFactory = tuple[str, UUID] | None


def current_id(env: Env, current: CurrentFactory) -> UUID | None:
    """(사용자 이름, 장면 이름)이면 그 기록을 심고 선곡 ID를, None이면 None을 돌려준다."""
    if current is None:
        return None
    scene, user_id = current
    return record(env, user_id, scene)


def assert_not_found(error: AppError) -> None:
    assert (error.status_code, error.code, error.message, error.detail) == (
        404,
        NOT_FOUND.code,
        NOT_FOUND.message,
        None,
    )


def assert_range_error(error: AppError, fields: list[str]) -> None:
    """범위 위반의 400 VALIDATION_ERROR이고, detail의 field가 차례로 fields인지 본다.

    공통 함수 range_validation_error가 같은 항목으로 만든 오류와 상태, code, message, detail이 모두
    같아야 한다. 그래서 detail의 모양이나 message를 직접 만들면 실패한다.
    """
    assert (error.status_code, error.code) == (400, "VALIDATION_ERROR")
    assert isinstance(error.detail, list)
    items: list[dict[str, str]] = []
    for item in error.detail:
        assert isinstance(item, dict)
        assert set(item) == {"field", "reason"}
        field, reason = item["field"], item["reason"]
        assert isinstance(field, str)
        assert isinstance(reason, str) and HANGUL.search(reason), reason
        items.append({"field": field, "reason": reason})
    assert [item["field"] for item in items] == fields
    expected = range_validation_error(
        *(FieldProblem(item["field"], item["reason"]) for item in items)
    )
    assert (error.status_code, error.code, error.message, error.detail) == (
        expected.status_code,
        expected.code,
        expected.message,
        expected.detail,
    )


def normal_scene(external_id: str) -> SceneToStore:
    """정상 상태의 book_a 최신 버전에서 그 이름의 장면."""
    *_, latest = (book for book in normal_state_books() if book.id == BOOK_A)
    [scene] = [scene for scene in latest.scenes if scene.external_id == external_id]
    return scene


def overlap(scene: SceneToStore, first: int, last: int) -> int:
    """장면과 보이는 범위가 함께 덮는 문장의 수. 두 범위의 문장 인덱스 집합의 교집합으로 센다."""
    scene_sentences = set(range(scene.start_sentence_idx, scene.end_sentence_idx + 1))
    return len(scene_sentences & set(range(first, last + 1)))


# 오류인 요청에 함께 넘기는 재생 중인 후보. 없음, 그리고 reader가 s2에서 받은 기록이다. 오류를
# 올리기 전에 재생 중인 후보의 장면을 찾는 구현이 드러나게 한다.
ERROR_CURRENTS: list[CurrentFactory] = [None, ("s2", READER_ID)]


# --- TC-6.4.14 책과 챕터(404) ------------------------------------------------------------------


@pytest.mark.parametrize("current", ERROR_CURRENTS, ids=["current-none", "current-s2"])
@pytest.mark.parametrize(
    ("book_id", "chapter_no", "first", "last"),
    [
        (MISSING_BOOK, 1, 10, 20),
        (BOOK_A, 3, 10, 20),
        # 없는 책에 뒤바뀐 범위, 범위 밖의 문장. 범위를 책보다 먼저 검사하면 400이 된다.
        (MISSING_BOOK, 1, 30, 20),
        (MISSING_BOOK, 1, -1, 500),
        # 없는 챕터에 뒤바뀐 범위, 범위 밖의 문장.
        (BOOK_A, 3, 30, 20),
        (BOOK_A, 3, 100, 110),
        # 0, 음수, 64비트 정수를 넘는 챕터 번호도 저장소에 그대로 넘기며, 없다는 판단은 저장소가
        # 한다.
        (BOOK_A, 0, 10, 20),
        (BOOK_A, -1, 10, 20),
        (BOOK_A, 9223372036854775808, 10, 20),
    ],
)
async def test_missing_book_or_chapter_is_not_found_before_the_range_is_checked(
    env: Env,
    book_id: str,
    chapter_no: int,
    first: int,
    last: int,
    current: CurrentFactory,
) -> None:
    current_recommendation_id = current_id(env, current)

    with pytest.raises(AppError) as raised:
        await env.service.notify(
            book_id, READER_ID, notice(chapter_no, first, last, current_recommendation_id)
        )

    assert_not_found(raised.value)
    # 장면 찾기 하나만 받은 값 그대로 불렸다. 선곡 기록, 벡터 검색, 음원 저장소는 불리지 않았다.
    assert env.calls == [find_scenes_call(book_id, chapter_no, first, last)]


# --- TC-6.4.14 범위(400) -----------------------------------------------------------------------


@pytest.mark.parametrize("current", ERROR_CURRENTS, ids=["current-none", "current-s2"])
@pytest.mark.parametrize(
    ("chapter_no", "first", "last", "fields"),
    [
        # testcase.md의 네 범위. 1장은 문장 0~99다.
        (1, 30, 20, ["last_sentence_idx"]),  # 둘 다 범위 안이고 순서만 뒤바뀜
        (1, -1, 5, ["first_sentence_idx"]),
        (1, 90, 100, ["last_sentence_idx"]),  # 100은 책 전체(0~149)로는 범위 안이다
        (1, 100, 110, ["first_sentence_idx", "last_sentence_idx"]),
        # 규칙에서 따라 나오는 경우. 2장은 문장 100~149다.
        (2, 90, 110, ["first_sentence_idx"]),  # 90은 1장의 문장이다
        (1, 120, 110, ["first_sentence_idx", "last_sentence_idx"]),  # 순서 항목을 더하지 않음
        (1, 100, 50, ["first_sentence_idx"]),  # 첫 값만 범위 밖이고 순서도 뒤바뀜
        (1, 5, -1, ["last_sentence_idx"]),  # 끝 값만 범위 밖이고 순서도 뒤바뀜
        (2, 149, 150, ["last_sentence_idx"]),
        # 64비트 정수를 넘는 문장 인덱스도 범위 위반이다.
        (1, 0, 9223372036854775808, ["last_sentence_idx"]),
        (1, -9223372036854775809, 9223372036854775808, ["first_sentence_idx", "last_sentence_idx"]),
    ],
)
async def test_out_of_chapter_range_is_a_validation_error_with_a_field_per_problem(
    env: Env,
    chapter_no: int,
    first: int,
    last: int,
    fields: list[str],
    current: CurrentFactory,
) -> None:
    current_recommendation_id = current_id(env, current)

    with pytest.raises(AppError) as raised:
        await env.service.notify(
            BOOK_A, READER_ID, notice(chapter_no, first, last, current_recommendation_id)
        )

    assert_range_error(raised.value, fields)
    assert env.calls == [find_scenes_call(BOOK_A, chapter_no, first, last)]


@pytest.mark.parametrize(
    ("chapter_no", "first", "last"),
    [
        (1, 0, 0),  # 1장의 첫 문장. 장면이 없다(문장 0~9).
        (1, 99, 99),  # 1장의 마지막 문장. 장면이 없다(문장 80~99).
        (2, 149, 149),  # 2장의 마지막 문장.
        (2, 120, 149),
    ],
)
async def test_boundary_values_are_accepted_and_no_overlapping_scene_keeps(
    env: Env, chapter_no: int, first: int, last: int
) -> None:
    result = await env.service.notify(BOOK_A, READER_ID, notice(chapter_no, first, last))

    assert result == Keep()
    assert isinstance(result, Keep)
    assert env.calls == [find_scenes_call(BOOK_A, chapter_no, first, last)]


@pytest.mark.parametrize(
    ("chapter_no", "first", "last"),
    [
        (1, 0, 99),  # 1장 전체
        (2, 100, 100),  # 2장의 첫 문장. s4가 걸친다.
        (2, 100, 149),
    ],
)
async def test_whole_chapter_range_is_accepted(
    env: Env, chapter_no: int, first: int, last: int
) -> None:
    result = await env.service.notify(BOOK_A, READER_ID, notice(chapter_no, first, last))

    assert isinstance(result, Play)
    assert env.calls[0] == find_scenes_call(BOOK_A, chapter_no, first, last)
    assert [call for call in env.calls if call[0] == "find_scenes"] == [env.calls[0]]
    # 재생 중인 곡이 없으므로 재생 중인 후보의 장면을 찾지 않는다.
    assert not [call for call in env.calls if call[0] == "find_scene_id"]


# --- TC-6.4.15 겹치는 장면이 없으면 keep ----------------------------------------------------------


@pytest.mark.parametrize("current", [None, ("s1", READER_ID)], ids=["current-none", "current-s1"])
async def test_no_overlapping_scene_keeps_without_touching_the_other_ports(
    env: Env, current: CurrentFactory
) -> None:
    current_recommendation_id = current_id(env, current)

    result = await env.service.notify(
        BOOK_A, READER_ID, notice(1, 50, 59, current_recommendation_id)
    )

    assert result == Keep()
    assert isinstance(result, Keep)
    # 재생 중인 후보의 장면도 찾지 않는다. 선곡 기록의 세 기능, 벡터 검색, 음원 저장소가 불리지
    # 않았다.
    assert env.calls == [find_scenes_call(BOOK_A, 1, 50, 59)]


# --- TC-6.4.16 재생 중인 후보의 장면이 고른 장면과 같으면 keep ------------------------------------


def test_range_20_32_overlaps_s1_more_but_s2_is_the_directly_mentioned_scene() -> None:
    # 전제: 범위 (20, 32)에는 s1의 문장 10개와 s2의 문장 3개가 걸친다. s1은 화면에 더 많이 걸치지만
    # 언급된 곡이 없고, s2는 언급된 곡이 있다. 그래서 장면 선택의 규칙으로는 s2가 고른 장면이다.
    s1, s2 = normal_scene("s1"), normal_scene("s2")
    assert (overlap(s1, 20, 32), overlap(s2, 20, 32)) == (10, 3)
    assert not s1.mentioned_tracks
    assert s2.mentioned_tracks


# testcase.md의 지정 곡 기록과 임베딩 기록. keep의 판단은 기록의 장면만 보므로 둘 다 s2의 기록이다.
S2_RECORDS = ["designated", "embedding"]


@pytest.mark.parametrize("kind", S2_RECORDS)
@pytest.mark.parametrize(("first", "last"), [(30, 40), (45, 55), (20, 32)])
async def test_current_candidate_of_the_chosen_scene_keeps(
    env: Env, first: int, last: int, kind: str
) -> None:
    designated = record(env, READER_ID, "s2")
    embedding = record(env, READER_ID, "s2")
    current = {"designated": designated, "embedding": embedding}[kind]

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, first, last, current))

    assert result == Keep()
    assert isinstance(result, Keep)
    # 가짜 저장소가 받은 호출은 장면 찾기 하나뿐이다. 모델을 찾지 않고, 장면의 벡터를 읽지 않으며,
    # 검색하지 않고, 서명하지 않고, 저장하지 않는다.
    assert env.calls == [
        find_scenes_call(BOOK_A, 1, first, last),
        find_scene_id_call(current, READER_ID),
    ]


async def test_the_user_passed_to_find_scene_id_is_the_notifying_user(env: Env) -> None:
    # other가 s1에서 받은 기록을 other가 보내면 그 사람의 기록이므로 keep이다. service가 사용자를
    # 정해 두고 넘기지 않는다는 것을 본다.
    others = record(env, OTHER_ID, "s1")

    result = await env.service.notify(BOOK_A, OTHER_ID, notice(1, 10, 20, others))

    assert result == Keep()
    assert env.calls == [
        find_scenes_call(BOOK_A, 1, 10, 20),
        find_scene_id_call(others, OTHER_ID),
    ]


# --- TC-6.4.17 직전의 요청을 기억하지 않는다 ------------------------------------------------------


async def test_same_request_without_a_current_candidate_plays_twice(env: Env) -> None:
    first = await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))
    second = await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    assert isinstance(first, Play)
    assert isinstance(second, Play)
    assert not [call for call in env.calls if call[0] == "find_scene_id"]
    assert [call for call in env.calls if call[0] == "find_scenes"] == [
        find_scenes_call(BOOK_A, 1, 10, 20)
    ] * 2


async def test_a_keep_is_not_remembered_for_the_next_request(env: Env) -> None:
    # 같은 service에 s2의 기록으로 keep을 받은 뒤, 같은 범위를 재생 중인 곡 없이 보내면 play다.
    current = record(env, READER_ID, "s2")

    kept = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40, current))
    calls_after_keep = len(env.calls)
    played = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    assert kept == Keep()
    assert isinstance(played, Play)
    later = env.calls[calls_after_keep:]
    assert later[0] == find_scenes_call(BOOK_A, 1, 30, 40)
    assert not [call for call in later if call[0] == "find_scene_id"]


# --- TC-6.4.18 재생 중인 후보의 장면이 고른 장면과 다르면 play ---------------------------------


@pytest.mark.parametrize(
    ("first", "last", "current"),
    [
        (10, 20, ("reader", "s2")),  # 다른 장면의 기록
        (10, 20, "unknown"),  # 저장소에 없는 선곡 ID
        (10, 20, ("other", "s1")),  # 다른 사용자의 기록. 장면은 고른 장면과 같다
        (10, 20, ("reader", "old")),  # 옛 버전의 장면의 기록
        (20, 32, ("reader", "s1")),  # 화면에 걸쳐 있지만 고른 장면(s2)이 아닌 장면의 기록
    ],
    ids=["reader-s2", "unknown", "other-s1", "reader-old", "reader-s1-on-20-32"],
)
async def test_current_candidate_of_another_scene_or_unknown_plays(
    env: Env, first: int, last: int, current: tuple[str, str] | str
) -> None:
    if current == "unknown":
        current_recommendation_id = UNKNOWN_RECOMMENDATION_ID
    else:
        assert isinstance(current, tuple)
        user, scene = current
        user_id = {"reader": READER_ID, "other": OTHER_ID}[user]
        current_recommendation_id = record(env, user_id, scene)

    result = await env.service.notify(
        BOOK_A, READER_ID, notice(1, first, last, current_recommendation_id)
    )

    # 오류가 없고 play다. 재생 중인 후보의 장면은 받은 선곡 ID와 알린 사용자(reader)로 찾았다.
    assert isinstance(result, Play)
    assert env.calls[:2] == [
        find_scenes_call(BOOK_A, 1, first, last),
        find_scene_id_call(current_recommendation_id, READER_ID),
    ]
    assert [call for call in env.calls if call[0] == "find_scene_id"] == [env.calls[1]]


# --- 생성자와 레코드의 모양 --------------------------------------------------------------------


def test_constructor_takes_exactly_the_four_ports_and_two_settings() -> None:
    # 책 정보(BookReader)나 읽은 위치(ReadingProgressStore)를 받지 않는다(ADR-070, ADR-072).
    parameters = inspect.signature(PositionService.__init__).parameters
    assert list(parameters) == [
        "self",
        "scenes",
        "search",
        "store",
        "storage",
        "reactions",
        "default_embedding_model",
        "top_k",
    ]
    assert all(
        parameter.kind is inspect.Parameter.KEYWORD_ONLY
        for name, parameter in parameters.items()
        if name != "self"
    )
    hints = get_type_hints(PositionService.__init__)
    assert hints == {
        "scenes": SceneReader,
        "search": VectorSearch,
        "store": RecommendationStore,
        "storage": ObjectStorage,
        "reactions": ReactionStateReader,
        "default_embedding_model": str,
        "top_k": int,
        "return": type(None),
    }
    assert inspect.iscoroutinefunction(PositionService.notify)
    assert list(inspect.signature(PositionService.notify).parameters) == [
        "self",
        "book_id",
        "user_id",
        "notice",
    ]
    assert get_type_hints(PositionService.notify) == {
        "book_id": str,
        "user_id": UUID,
        "notice": PositionNotice,
        "return": PositionResult,
    }


@pytest.mark.parametrize(
    ("record_type", "expected"),
    [
        (
            PositionNotice,
            {
                "chapter_no": int,
                "first_sentence_idx": int,
                "last_sentence_idx": int,
                "current_recommendation_id": UUID | None,
            },
        ),
        (CandidateSegment, {"start_ms": int, "end_ms": int}),
        (
            Candidate,
            {
                "recommendation_id": UUID,
                "selection_reason": Literal["designated", "embedding"],
                "track_id": str | None,
                "title": str,
                "artist": str | None,
                "refs": tuple[StreamingTrackRef, ...],
                "audio_url": str | None,
                "audio_url_expires_at": datetime | None,
                "duration_ms": int | None,
                "segment": CandidateSegment | None,
                "license": str | None,
                "attribution": str | None,
                "liked": bool,
                "disliked": bool,
            },
        ),
        (Keep, {}),
        (Play, {"candidates": tuple[Candidate, ...]}),
    ],
)
def test_records_have_the_declared_fields_and_are_frozen(
    record_type: type, expected: dict[str, object]
) -> None:
    assert dataclasses.is_dataclass(record_type)
    assert vars(record_type)["__dataclass_params__"].frozen
    assert [field.name for field in dataclasses.fields(record_type)] == list(expected)
    assert get_type_hints(record_type) == expected


def test_position_result_is_keep_or_play() -> None:
    assert PositionResult == Keep | Play


# --- 의존과 이름 ---------------------------------------------------------------------------------


def test_service_imports_only_the_standard_library_app_core_and_scene_choice() -> None:
    """service.py가 import하는 것은 표준 라이브러리, app.core, 같은 폴더의 scene_choice뿐이다.

    SQLAlchemy, FastAPI, app/books/, app/music/, app/adapters/, app/spotify/, 이 폴더의 repository와
    models를 import하지 않는다(ADR-070).
    """
    modules = imported_modules(SERVICE_PATH)
    # 전제: 도우미가 import를 찾는다. 포트와 장면 선택을 가져오지 못하면 service를 만들 수 없다.
    assert "app.core.ports" in modules
    assert "app.recommendation.scene_choice" in modules

    top_level = {name.split(".")[0] for name in modules}
    assert top_level - sys.stdlib_module_names - {"app"} == set(), top_level
    app_modules = {name for name in modules if name == "app" or name.startswith("app.")}
    allowed = ("app.core", "app.recommendation.scene_choice")
    assert all(
        any(name == prefix or name.startswith(f"{prefix}.") for prefix in allowed)
        for name in app_modules
    ), app_modules


def test_service_builds_the_range_error_only_with_the_common_function() -> None:
    # 범위 위반의 오류는 app/core/errors.py의 range_validation_error로만 만든다. 이 파일에서
    # AppError를 직접 만들지 않는다(E6 S6.2).
    source = SERVICE_PATH.read_text(encoding="utf-8")
    modules = imported_modules(SERVICE_PATH)
    assert "app.core.errors.range_validation_error" in modules
    assert "app.core.errors.AppError" not in modules
    assert "AppError" not in source


def test_service_does_not_know_the_service_name() -> None:
    """파일의 코드, 주석, 독스트링에 스트리밍 서비스의 이름이 없다(대소문자를 가리지 않는다)."""
    assert "spotify" not in SERVICE_PATH.read_text(encoding="utf-8").lower()
