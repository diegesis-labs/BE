"""화면에 걸친 장면 가운데 하나를 고르는 순수 함수(app/recommendation/scene_choice.py)의 테스트.

TC-6.4.1~TC-6.4.6과, 규칙에서 따라 나오는 확인(경계의 문장, 겹치지 않는 장면, 받은 목록을 바꾸지
않음, 의존과 이름)을 본다. 케이스는 docs/backlog/epic-6/testcase.md S6.4에 있고, 규칙은
docs/ARCHITECTURE.md 3절의 3번과 ADR-072에 있다.

장면은 테스트가 SceneSpan으로 직접 만들어 넘긴다. 데이터베이스와 가짜 포트를 쓰지 않는다.

장면 ID는 testcase.md S6.4의 머리말대로, 먼저 시작하는 장면일수록 순서가 뒤가 되게 준다
(scene_span의 기본값). 그래야 "먼저 시작하는 장면" 대신 "ID가 앞선 장면"을 고르는 구현이 드러난다.
케이스마다 적힌 겹치는 문장의 수는 구현과 다른 방법(문장 인덱스 집합의 교집합)으로 세어 먼저
단언하고, 기대하는 장면은 testcase.md에 적힌 그 장면으로 직접 적는다. 결과는 is로 견준다.
"""

import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import pytest

from app.core.ports import MentionedTrack, SceneSpan, StreamingTrackRef
from app.recommendation.scene_choice import choose_scene
from tests.support.imports import imported_modules
from tests.support.streaming import ID1, ID2

SCENE_CHOICE_PATH = (
    Path(__file__).resolve().parents[2] / "app" / "recommendation" / "scene_choice.py"
)

# 장면 ID의 기본값은 ID_BASE에서 시작 문장 인덱스를 뺀 정수다. 먼저 시작하는 장면의 ID가 더 크다.
ID_BASE = 1_000_000


def scene_span(
    start: int,
    end: int,
    tracks: tuple[MentionedTrack, ...] = (),
    *,
    scene_id: UUID | None = None,
) -> SceneSpan:
    """문장 start~end(둘 다 장면에 든다)의 장면.

    scene_id를 넘기지 않으면 UUID(int=ID_BASE - start)다. 먼저 시작하는 장면일수록 ID의 순서가 뒤다
    (testcase.md S6.4의 머리말). 시작이 같은 두 장면에는 scene_id를 따로 준다.
    """
    return SceneSpan(
        id=scene_id if scene_id is not None else UUID(int=ID_BASE - start),
        start_sentence_idx=start,
        end_sentence_idx=end,
        mentioned_tracks=tracks,
    )


def overlap(scene: SceneSpan, first: int, last: int) -> int:
    """장면과 보이는 범위가 함께 덮는 문장의 수. 두 범위의 문장 인덱스 집합의 교집합으로 센다."""
    scene_sentences = set(range(scene.start_sentence_idx, scene.end_sentence_idx + 1))
    visible_sentences = set(range(first, last + 1))
    return len(scene_sentences & visible_sentences)


# --- 언급된 곡 -------------------------------------------------------------------------

SONG_A = MentionedTrack(
    title="Song A", artist="Artist A", refs=(StreamingTrackRef("spotify", ID1),)
)
SONG_B = MentionedTrack(title="Song B", artist=None)  # 쌍이 없는 곡
SONG_C = MentionedTrack(
    title="Song C", artist="Artist C", refs=(StreamingTrackRef("spotify", ID2),)
)
SONG_E = MentionedTrack(title="Song E", artist=None)  # 쌍이 없는 곡

# --- 정상 상태의 book_a 장면(testcase.md의 머리) -----------------------------------------

S1 = scene_span(10, 29)
S2 = scene_span(30, 49, (SONG_A, SONG_B, SONG_C))
S2_WITHOUT_REFS = scene_span(30, 49, (SONG_B,))  # 언급된 곡이 쌍이 없는 곡 하나뿐인 s2
S3 = scene_span(60, 79)


@dataclass(frozen=True)
class Case:
    """함수에 넘길 장면의 목록과 보이는 범위, 그리고 testcase.md에 적힌 것.

    overlaps는 scenes와 같은 순서로, 장면마다 testcase.md(또는 그 케이스의 설명)에 적힌 겹치는
    문장의 수다. expected는 testcase.md에 적힌, 골라야 하는 장면이다.
    """

    scenes: tuple[SceneSpan, ...]
    first: int
    last: int
    overlaps: tuple[int, ...]
    expected: SceneSpan | None


# TC-6.4.3: 언급된 곡이 있는 장면 둘과, 언급된 곡이 없고 겹치는 문장이 20개인 장면 하나.
# 첫 경우: 3개인 장면(범위 앞쪽 밖에서 시작해 장면 전체는 13문장)을 목록의 앞에 둔다.
MENTION_3 = scene_span(0, 12, (SONG_B,))
PLAIN_20_A = scene_span(13, 32)
MENTION_8 = scene_span(33, 40, (SONG_A,))
# 둘째 경우: 5개와 5개. 먼저 시작하는 장면(MENTION_5_EARLY)의 ID가 다른 장면의 ID보다 순서가 뒤다.
# 뒤에 시작하는 장면은 범위 뒤쪽 밖으로 길게 이어져 장면 전체는 25문장이다.
MENTION_5_EARLY = scene_span(8, 14, (SONG_E,))
PLAIN_20_B = scene_span(15, 34)
MENTION_5_LATE = scene_span(36, 60, (SONG_C,))

# TC-6.4.5: 언급된 곡이 없는 긴 장면과 짧은 장면.
LONG = scene_span(0, 39)
SHORT = scene_span(40, 44)

# 경계의 문장: 범위의 시작과 끝, 장면의 시작과 끝이 모두 수에 든다(규칙에서 따라 나오는 확인).
# 범위의 첫 문장이 승부를 가르는 경우: 둘 다 5개라 먼저 시작하는 장면이다. 범위의 첫 문장을 빼고
# 세면 4개와 5개가 되어 뒤의 장면이 나온다.
EDGE_FIRST_EARLY = scene_span(8, 14)
EDGE_FIRST_LATE = scene_span(15, 19)
# 범위의 끝 문장과 뒤 장면의 첫 문장이 승부를 가르는 경우: 5개와 6개라 뒤의 장면이다. 범위의 끝
# 문장이나 장면의 첫 문장을 빼고 세면 5개와 5개가 되어 먼저 시작하는 장면이 나온다.
EDGE_LAST_EARLY = scene_span(5, 14)
EDGE_LAST_LATE = scene_span(15, 20)

# TC-6.4.2~TC-6.4.5와 경계의 문장. TC-6.4.6이 이 모든 경우를 그대로와 뒤집어 함께 돌린다.
CHOICE_CASES = [
    pytest.param(
        Case((S1, S2), 10, 35, (20, 6), S2),
        id="TC-6.4.2-쌍이_있는_곡을_가진_s2",
    ),
    pytest.param(
        Case((S1, S2_WITHOUT_REFS), 10, 35, (20, 6), S2_WITHOUT_REFS),
        id="TC-6.4.2-쌍이_없는_곡만_가진_s2",
    ),
    pytest.param(
        Case((MENTION_3, PLAIN_20_A, MENTION_8), 10, 40, (3, 20, 8), MENTION_8),
        id="TC-6.4.3-3개와_8개",
    ),
    pytest.param(
        Case((MENTION_5_LATE, PLAIN_20_B, MENTION_5_EARLY), 10, 40, (5, 20, 5), MENTION_5_EARLY),
        id="TC-6.4.3-5개와_5개",
    ),
    pytest.param(Case((S1, S3), 28, 70, (2, 11), S3), id="TC-6.4.4-범위_28_70"),
    pytest.param(Case((S1, S3), 25, 64, (5, 5), S1), id="TC-6.4.4-범위_25_64"),
    pytest.param(Case((LONG, SHORT), 38, 44, (2, 5), SHORT), id="TC-6.4.5-범위_38_44"),
    pytest.param(Case((LONG, SHORT), 30, 41, (10, 2), LONG), id="TC-6.4.5-범위_30_41"),
    pytest.param(
        Case((EDGE_FIRST_EARLY, EDGE_FIRST_LATE), 10, 19, (5, 5), EDGE_FIRST_EARLY),
        id="경계-범위의_첫_문장",
    ),
    pytest.param(
        Case((EDGE_LAST_EARLY, EDGE_LAST_LATE), 10, 20, (5, 6), EDGE_LAST_LATE),
        id="경계-범위의_끝_문장과_장면의_첫_문장",
    ),
]

ORDERS = [pytest.param(False, id="그대로"), pytest.param(True, id="뒤집어")]


def in_order(scenes: tuple[SceneSpan, ...], reverse: bool) -> list[SceneSpan]:
    return list(reversed(scenes)) if reverse else list(scenes)


# --- 케이스의 전제 ----------------------------------------------------------------------


@pytest.mark.parametrize("case", CHOICE_CASES)
def test_each_case_overlaps_as_written(case: Case) -> None:
    """케이스에 적힌 겹치는 문장의 수가 장면의 범위와 맞는다. 범위를 잘못 적어 케이스가 다른 것을
    시험하게 되는 일을 막는다."""
    assert tuple(overlap(scene, case.first, case.last) for scene in case.scenes) == case.overlaps


@pytest.mark.parametrize("case", CHOICE_CASES)
def test_earlier_scenes_have_later_ids(case: Case) -> None:
    """먼저 시작하는 장면일수록 장면 ID의 순서가 뒤다(testcase.md S6.4의 머리말). 그래서 분량이
    같을 때 "ID가 앞선 장면"을 고르는 구현은 먼저 시작하는 장면을 고르지 못한다."""
    for earlier in case.scenes:
        for later in case.scenes:
            if earlier.start_sentence_idx < later.start_sentence_idx:
                assert earlier.id > later.id


def test_the_tied_cases_put_the_earlier_scene_after_by_id() -> None:
    """TC-6.4.3의 5개와 5개, TC-6.4.4에서 골라야 하는 먼저 시작하는 장면의 ID는 다른 장면의 ID보다
    순서가 뒤다."""
    assert MENTION_5_EARLY.start_sentence_idx < MENTION_5_LATE.start_sentence_idx
    assert MENTION_5_EARLY.id > MENTION_5_LATE.id
    assert S1.start_sentence_idx < S3.start_sentence_idx
    assert S1.id > S3.id


def test_the_mention_premises_hold() -> None:
    """TC-6.4.2의 두 s2는 둘 다 직접 언급 장면이며, 하나는 쌍이 있는 곡을 가지고 다른 하나는 쌍이
    없는 곡 하나만 가진다. s1, s3, TC-6.4.3의 20개인 장면, TC-6.4.5의 두 장면은 언급된 곡이 없다."""
    assert any(track.refs for track in S2.mentioned_tracks)
    assert len(S2_WITHOUT_REFS.mentioned_tracks) == 1
    assert S2_WITHOUT_REFS.mentioned_tracks[0].refs == ()
    for mention in (MENTION_3, MENTION_8, MENTION_5_EARLY, MENTION_5_LATE):
        assert mention.mentioned_tracks
    for plain in (S1, S3, PLAIN_20_A, PLAIN_20_B, LONG, SHORT):
        assert plain.mentioned_tracks == ()


# --- TC-6.4.1 ---------------------------------------------------------------------------


def test_empty_list_chooses_nothing() -> None:
    """TC-6.4.1: 빈 목록은 "없음"이다. 예외를 올리지 않는다."""
    assert choose_scene([], 10, 20) is None


def test_single_scene_is_chosen() -> None:
    """TC-6.4.1: 장면 s1 하나만 든 목록은 그 장면이다."""
    assert overlap(S1, 10, 20) == 11

    assert choose_scene([S1], 10, 20) is S1


# --- TC-6.4.2 ~ TC-6.4.6 ------------------------------------------------------------------


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize("case", CHOICE_CASES)
def test_chooses_the_written_scene_in_either_order(case: Case, reverse: bool) -> None:
    """TC-6.4.2~TC-6.4.5와 경계의 문장. TC-6.4.6: 목록의 순서를 뒤집어도 같은 장면을 고른다.

    직접 언급 장면이 먼저이고(쌍이 있는지는 보지 않는다), 그 가운데에서 보이는 범위와 겹치는 문장이
    가장 많은 장면, 같으면 먼저 시작하는 장면이다.
    """
    assert choose_scene(in_order(case.scenes, reverse), case.first, case.last) is case.expected


def test_tc_6_4_3_never_chooses_the_plain_scene() -> None:
    """TC-6.4.3: 언급된 곡이 없는 장면은 겹치는 문장이 20개여도 어느 경우에도 고르지 않는다."""
    for scenes in (
        (MENTION_3, PLAIN_20_A, MENTION_8),
        (MENTION_5_LATE, PLAIN_20_B, MENTION_5_EARLY),
    ):
        for reverse in (False, True):
            chosen = choose_scene(in_order(scenes, reverse), 10, 40)
            assert chosen is not None
            assert chosen.mentioned_tracks


SAME_SPAN_FRONT = scene_span(10, 29, scene_id=UUID(int=1))
SAME_SPAN_BACK = scene_span(10, 29, scene_id=UUID(int=2))


@pytest.mark.parametrize("reverse", ORDERS)
def test_same_start_and_end_chooses_the_earlier_id(reverse: bool) -> None:
    """TC-6.4.6: 시작과 끝이 같고 언급된 곡이 없는 장면 둘에서는 장면 ID가 앞선 것을 고르며, 순서를
    뒤집어도 같다."""
    assert SAME_SPAN_FRONT.id < SAME_SPAN_BACK.id
    assert overlap(SAME_SPAN_FRONT, 10, 20) == overlap(SAME_SPAN_BACK, 10, 20) == 11

    scenes = in_order((SAME_SPAN_FRONT, SAME_SPAN_BACK), reverse)

    assert choose_scene(scenes, 10, 20) is SAME_SPAN_FRONT


# --- 규칙에서 따라 나오는 것 ---------------------------------------------------------------

# 범위 (10, 20)과 한 문장도 겹치지 않는 직접 언급 장면 둘(바로 앞에 맞닿은 장면과 뒤에 떨어진 장면)
MENTION_BEFORE = scene_span(0, 9, (SONG_A,))
MENTION_AFTER = scene_span(30, 49, (SONG_B,))
PLAIN_INSIDE = scene_span(10, 29)
PLAIN_AFTER = scene_span(21, 25)


@pytest.mark.parametrize("reverse", ORDERS)
def test_mention_scene_outside_the_range_is_not_chosen(reverse: bool) -> None:
    """범위와 한 문장도 겹치지 않는 직접 언급 장면은 고르지 않는다. 겹치는 일반 장면이 있으면 그
    장면이다."""
    scenes = (MENTION_BEFORE, PLAIN_INSIDE, MENTION_AFTER)
    assert tuple(overlap(scene, 10, 20) for scene in scenes) == (0, 11, 0)

    assert choose_scene(in_order(scenes, reverse), 10, 20) is PLAIN_INSIDE


@pytest.mark.parametrize("reverse", ORDERS)
def test_only_scenes_outside_the_range_choose_nothing(reverse: bool) -> None:
    """범위와 겹치는 장면이 하나도 남지 않으면 "없음"이다."""
    scenes = (MENTION_BEFORE, PLAIN_AFTER, MENTION_AFTER)
    assert tuple(overlap(scene, 10, 20) for scene in scenes) == (0, 0, 0)

    assert choose_scene(in_order(scenes, reverse), 10, 20) is None


# 범위 (10, 20)과 한 문장만 겹치는 직접 언급 장면. 앞의 것은 범위의 첫 문장만, 뒤의 것은 범위의 끝
# 문장만 덮는다. 겹치는 문장을 하나씩 적게 세면 0개가 되어 겹치지 않는 장면으로 빠진다.
MENTION_ONE_AT_FIRST = scene_span(0, 10, (SONG_A,))
MENTION_ONE_AT_LAST = scene_span(20, 40, (SONG_B,))
PLAIN_MIDDLE = scene_span(11, 19)


@pytest.mark.parametrize("reverse", ORDERS)
@pytest.mark.parametrize(
    "mention", [MENTION_ONE_AT_FIRST, MENTION_ONE_AT_LAST], ids=["범위의_첫_문장", "범위의_끝_문장"]
)
def test_a_single_overlapping_sentence_counts(mention: SceneSpan, reverse: bool) -> None:
    """한 문장만 겹치는 장면도 겹치는 장면이다. 그 장면이 직접 언급 장면이면 겹치는 문장이 더 많은
    일반 장면보다 먼저이고, 혼자 넘기면 그 장면이다."""
    scenes = (mention, PLAIN_MIDDLE)
    assert tuple(overlap(scene, 10, 20) for scene in scenes) == (1, 9)

    assert choose_scene(in_order(scenes, reverse), 10, 20) is mention
    assert choose_scene([mention], 10, 20) is mention


def test_the_given_list_and_scenes_are_unchanged() -> None:
    """부른 뒤에도 넘긴 목록의 길이, 순서, 그 안의 장면 객체가 부르기 전과 같다.

    언급된 곡의 유무, 겹치는 문장의 수, 시작, ID 가운데 어느 것으로 보아도 정렬되어 있지 않은
    순서로 넘겨, 어떤 기준으로든 제자리에서 정렬하면 드러나게 한다.
    """
    plain_tail = scene_span(41, 50)
    scenes = [MENTION_8, PLAIN_20_A, MENTION_3, plain_tail]
    assert [overlap(scene, 10, 45) for scene in scenes] == [8, 20, 3, 5]
    before = list(scenes)
    before_values = [
        (scene.id, scene.start_sentence_idx, scene.end_sentence_idx, scene.mentioned_tracks)
        for scene in scenes
    ]

    assert choose_scene(scenes, 10, 45) is MENTION_8

    assert len(scenes) == len(before)
    assert all(after is original for after, original in zip(scenes, before, strict=True))
    assert [
        (scene.id, scene.start_sentence_idx, scene.end_sentence_idx, scene.mentioned_tracks)
        for scene in scenes
    ] == before_values


def test_accepts_a_tuple() -> None:
    """Sequence를 받는다. SceneReader가 주는 튜플을 그대로 넘길 수 있다."""
    assert choose_scene((S1, S2), 10, 35) is S2


# --- 의존과 이름(ADR-070, ADR-075) --------------------------------------------------------

FORBIDDEN_STDLIB = frozenset(
    {"random", "secrets", "time", "datetime", "os", "io", "pathlib", "socket", "sqlite3"}
)
FORBIDDEN_APP_CORE = frozenset({"app.core.streaming", "app.core.config", "app.core.database"})


def test_imports_only_the_standard_library_and_app_core() -> None:
    """scene_choice.py가 import하는 것은 표준 라이브러리와 app.core뿐이다. 시각, 난수, 파일, 설정,
    데이터베이스, 등록표에 닿는 모듈은 import하지 않는다."""
    modules = imported_modules(SCENE_CHOICE_PATH)
    # 전제: 도우미가 import를 찾는다. 장면의 타입을 가져오지 못하면 함수를 선언할 수 없다.
    assert "app.core.ports" in modules

    top_level = {name.split(".")[0] for name in modules}
    assert top_level - sys.stdlib_module_names - {"app"} == set()
    app_modules = {name for name in modules if name == "app" or name.startswith("app.")}
    assert all(name == "app.core" or name.startswith("app.core.") for name in app_modules), (
        app_modules
    )
    assert top_level.isdisjoint(FORBIDDEN_STDLIB), top_level & FORBIDDEN_STDLIB
    assert not {
        name
        for name in app_modules
        for forbidden in FORBIDDEN_APP_CORE
        if name == forbidden or name.startswith(f"{forbidden}.")
    }


def test_does_not_know_the_service_name() -> None:
    """파일의 코드, 주석, 독스트링에 서비스의 이름이 없다(대소문자를 가리지 않는다)."""
    assert "spotify" not in SCENE_CHOICE_PATH.read_text(encoding="utf-8").lower()
