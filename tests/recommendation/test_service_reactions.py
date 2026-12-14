"""위치 알림 service(app/recommendation/service.py)가 후보에 담는 좋아요와 싫어요의 표시(E7 S7.4).

docs/backlog/epic-7/testcase.md의 TC-7.4.1 ~ TC-7.4.4를 확인한다. 표시의 규칙은 docs/API.md 4.7절의
track 표이고, 상태를 읽는 때와 문장의 수는 ADR-078, 순서와 트랜잭션은 ADR-072, 좋아요와 싫어요를
후보를 고르는 데 쓰지 않는 것은 D-75가 정한다.

- "정상 상태"를 담은 세 가짜(tests/support/recommendation.py의 normal_fakes), 가짜 ObjectStorage
  (tests/support/music.py), 가짜 ReactionStateReader(tests/support/playback.py)를 끼운다. 다섯
  가짜는 한 목록(calls)에 받은 호출을 부른 순서대로 남긴다. 데이터베이스와 앱을 쓰지 않는다.
- 가짜 ReactionStateReader는 정해 둔 상태 가운데 받은 곡, 구간, 쌍에 든 것만 돌려준다. 그래서
  service가 상태를 엉뚱한 값으로 물으면 표시도 틀린다.
- 후보는 (뽑힌 이유, 제목, 쌍, 곡 ID, 구간)으로 가리키고, 표시 (liked, disliked)를 글자 그대로의
  기대값과 견준다.
"""

import dataclasses
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

import pytest

from app.core.ports import BookToStore, MentionedTrack, ReactionStates, StreamingTrackRef
from app.recommendation.service import (
    Candidate,
    CandidateSegment,
    Keep,
    Play,
    PositionNotice,
    PositionResult,
    PositionService,
)
from tests.support.music import FakeObjectStorage
from tests.support.playback import FakeReactionStateReader
from tests.support.recommendation import (
    BOOK_A,
    BOOK_B,
    M4,
    READER_ID,
    NormalFakes,
    normal_fakes,
    normal_state_books,
    replace_scene,
)
from tests.support.streaming import ID1, ID2, add_fake_service, fake_ref

SERVICE_LOGGER = "app.recommendation.service"

TOP_K = 10

# 선곡 ID를 빼고 후보를 견줄 때 대신 넣는 값.
NO_ID = UUID(int=0)


def spotify(track_id: str) -> StreamingTrackRef:
    return StreamingTrackRef(service="spotify", track_id=track_id)


# s2의 범위 (30, 40)의 다섯 후보를 가리키는 값. TC-6.4.20의 순서다.
# (뽑힌 이유, 제목, 쌍, 곡 ID, 구간)
SONG_A = ("designated", "Song A", (spotify(ID1),), None, None)
SONG_C = ("designated", "Song C", (spotify(ID2),), None, None)
B1 = ("embedding", "Moonlight Sonata", (), "track_b", CandidateSegment(10000, 70000))
A2 = ("embedding", "Quiet Streets", (), "track_a", CandidateSegment(40000, 95000))
A1 = ("embedding", "Quiet Streets", (), "track_a", CandidateSegment(0, 40000))
S2_ORDER = [SONG_A, SONG_C, B1, A2, A1]


# --- 도우미 ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Env:
    """service 하나와 그것에 끼운 다섯 가짜."""

    service: PositionService
    fakes: NormalFakes
    reactions: FakeReactionStateReader
    calls: list[tuple[object, ...]]  # 다섯 가짜가 함께 남기는 기록


def make_env(
    states: ReactionStates | None = None,
    *,
    error: Exception | None = None,
    books: Sequence[BookToStore] | None = None,
) -> Env:
    """정상 상태를 담은 가짜 넷과, states를 돌려주는(또는 error를 던지는) 상태 읽기의 가짜.

    books를 넘기면 정상 상태의 책 대신 그 책들을 담는다.
    """
    fakes = normal_fakes(books=books)
    storage = FakeObjectStorage(calls=fakes.calls)
    reactions = FakeReactionStateReader(states, error=error, calls=fakes.calls)
    service = PositionService(
        scenes=fakes.scenes,
        search=fakes.search,
        store=fakes.store,
        storage=storage,
        reactions=reactions,
        default_embedding_model=M4,
        top_k=TOP_K,
    )
    return Env(service=service, fakes=fakes, reactions=reactions, calls=fakes.calls)


def notice(chapter_no: int, first: int, last: int, current: UUID | None = None) -> PositionNotice:
    return PositionNotice(
        chapter_no=chapter_no,
        first_sentence_idx=first,
        last_sentence_idx=last,
        current_recommendation_id=current,
    )


def candidates_of(result: PositionResult) -> tuple[Candidate, ...]:
    assert isinstance(result, Play), result
    return result.candidates


def identity(candidate: Candidate) -> tuple[object, ...]:
    """후보를 가리키는 값. (뽑힌 이유, 제목, 쌍, 곡 ID, 구간)이다."""
    return (
        candidate.selection_reason,
        candidate.title,
        candidate.refs,
        candidate.track_id,
        candidate.segment,
    )


def marks(result: PositionResult) -> list[tuple[tuple[object, ...], bool, bool]]:
    """후보마다 (가리키는 값, liked, disliked). 후보의 순서다."""
    return [(identity(c), c.liked, c.disliked) for c in candidates_of(result)]


def state_calls(env: Env) -> list[tuple[object, ...]]:
    return [call for call in env.calls if call[0] == "find_reaction_states"]


def call_names(env: Env) -> list[object]:
    return [call[0] for call in env.calls]


def without_marks(candidates: Sequence[Candidate]) -> list[Candidate]:
    """선곡 ID와 두 표시를 같은 값으로 맞춘 후보. 표시를 빼고 견줄 때 쓴다."""
    return [
        dataclasses.replace(c, recommendation_id=NO_ID, liked=False, disliked=False)
        for c in candidates
    ]


def all_states(env: Env) -> ReactionStates:
    """s2의 다섯 후보의 곡, 구간, 쌍을 모두 좋아요하고 싫어요한 상태."""
    segments = env.fakes.segment_ids
    return ReactionStates(
        liked_track_ids=frozenset({"track_a", "track_b"}),
        liked_refs=frozenset({spotify(ID1), spotify(ID2)}),
        disliked_segment_ids=frozenset({segments["a1"], segments["a2"], segments["b1"]}),
        disliked_refs=frozenset({spotify(ID1), spotify(ID2)}),
    )


# --- TC-7.4.1 표시의 규칙 ------------------------------------------------------------------------


async def test_marks_follow_the_track_table_for_each_reason() -> None:
    """TC-7.4.1. 임베딩 후보는 곡의 좋아요와 구간의 싫어요, 지정 곡 후보는 쌍의 두 상태다.

    같은 곡 track_a의 a2와 a1은 liked가 같고 disliked가 다르다. 상태는 한 번 읽는다.
    """
    fakes = normal_fakes()
    states = ReactionStates(
        liked_track_ids=frozenset({"track_a"}),
        liked_refs=frozenset({spotify(ID2)}),
        disliked_segment_ids=frozenset({fakes.segment_ids["a2"]}),
        disliked_refs=frozenset({spotify(ID1)}),
    )
    env = make_env(states)

    result = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    assert marks(result) == [
        (SONG_A, False, True),
        (SONG_C, True, False),
        (B1, False, False),
        (A2, True, True),
        (A1, True, False),
    ]
    [call] = state_calls(env)
    _, user_id, track_ids, segment_ids, refs = call
    segments = env.fakes.segment_ids
    assert user_id == READER_ID
    assert isinstance(track_ids, tuple) and isinstance(segment_ids, tuple)
    assert isinstance(refs, tuple)
    assert set(track_ids) == {"track_a", "track_b"}
    assert set(segment_ids) == {segments["b1"], segments["a2"], segments["a1"]}
    assert set(refs) == {spotify(ID1), spotify(ID2)}


async def test_states_of_the_other_kind_do_not_mark_a_candidate() -> None:
    """TC-7.4.1. 우리 곡의 상태와 지정 곡의 상태는 섞이지 않는다.

    좋아요한 쌍과 싫어요한 쌍만 있으면 임베딩 후보는 표시가 없고, 좋아요한 곡과 싫어요한 구간만
    있으면 지정 곡 후보는 표시가 없다.
    """
    fakes = normal_fakes()
    refs_only = make_env(
        ReactionStates(
            liked_refs=frozenset({spotify(ID1), spotify(ID2)}),
            disliked_refs=frozenset({spotify(ID1), spotify(ID2)}),
        )
    )
    ours_only = make_env(
        ReactionStates(
            liked_track_ids=frozenset({"track_a", "track_b"}),
            disliked_segment_ids=frozenset(fakes.segment_ids.values()),
        )
    )

    by_refs = await refs_only.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))
    by_ours = await ours_only.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    assert marks(by_refs) == [
        (SONG_A, True, True),
        (SONG_C, True, True),
        (B1, False, False),
        (A2, False, False),
        (A1, False, False),
    ]
    assert marks(by_ours) == [
        (SONG_A, False, False),
        (SONG_C, False, False),
        (B1, True, True),
        (A2, True, True),
        (A1, True, True),
    ]


# 쌍이 둘인 지정 곡. t1의 Song D에 가짜 서비스의 쌍을 더한 것이다.
SONG_D_REFS = (spotify(ID1), fake_ref("f123"))
SONG_D = ("designated", "Song D", SONG_D_REFS, None, None)


@pytest.mark.parametrize(
    ("liked_refs", "disliked_refs", "expected"),
    [
        ({spotify(ID1)}, {spotify(ID1)}, (True, True)),
        ({fake_ref("f123")}, {fake_ref("f123")}, (True, True)),
        ({spotify(ID1)}, {fake_ref("f123")}, (True, True)),
        ({spotify(ID2)}, {spotify(ID2)}, (False, False)),
    ],
    ids=["first-pair", "second-pair", "liked-first-disliked-second", "other-pair"],
)
async def test_a_designated_candidate_with_several_pairs_is_marked_if_any_pair_has_the_state(
    monkeypatch: pytest.MonkeyPatch,
    liked_refs: set[StreamingTrackRef],
    disliked_refs: set[StreamingTrackRef],
    expected: tuple[bool, bool],
) -> None:
    """TC-7.4.1. 쌍이 여럿인 지정 곡 후보는 쌍 가운데 하나라도 상태가 있으면 true다(1차 리뷰 TST-3).

    등록표에 가짜 서비스를 더하고 t1의 Song D를 쌍 둘로 바꾼다. 상태를 첫 쌍에만, 둘째 쌍에만,
    좋아요는 첫 쌍에 싫어요는 둘째 쌍에 두어 본다. 첫 쌍만 보면 둘째 쌍에만 있는 상태를 놓치고,
    모든 쌍에 상태가 있어야 true로 보면(issuperset) 한쪽에만 있는 상태를 놓친다. 후보의 쌍이 아닌
    쌍의 상태는 표시되지 않는다. 상태를 읽을 때에는 두 쌍을 모두 넘긴다.
    """
    add_fake_service(monkeypatch)
    books = replace_scene(
        normal_state_books(),
        "t1",
        mentioned_tracks=(MentionedTrack(title="Song D", artist="Artist D", refs=SONG_D_REFS),),
    )
    env = make_env(
        ReactionStates(liked_refs=frozenset(liked_refs), disliked_refs=frozenset(disliked_refs)),
        books=books,
    )

    result = await env.service.notify(BOOK_B, READER_ID, notice(1, 0, 10))

    assert state_calls(env) == [("find_reaction_states", READER_ID, (), (), SONG_D_REFS)]
    assert marks(result) == [(SONG_D, *expected)]


# --- TC-7.4.2 상태를 읽지 않는 때 ----------------------------------------------------------------


async def test_keep_and_an_empty_list_do_not_read_the_states() -> None:
    """TC-7.4.2. 장면이 없는 keep, 같은 장면의 keep, 후보가 없는 t2는 상태를 읽지 않는다."""
    env = make_env()
    playing = env.fakes.store.add_record(user_id=READER_ID, scene_id=env.fakes.scene_ids["s2"])

    no_scene = await env.service.notify(BOOK_A, READER_ID, notice(1, 50, 59))
    same_scene = await env.service.notify(BOOK_A, READER_ID, notice(1, 30, 40, playing))
    empty = await env.service.notify(BOOK_B, READER_ID, notice(1, 20, 30))

    assert no_scene == Keep()
    assert same_scene == Keep()
    assert empty == Play(candidates=())
    # 전제: 세 요청이 끝까지 갔다(같은 장면의 keep은 재생 중인 후보의 장면을 찾았다).
    assert ("find_scene_id", playing, READER_ID) in env.calls
    assert state_calls(env) == []


async def test_a_designated_only_list_reads_the_states_once_with_its_ref() -> None:
    """TC-7.4.2. 지정 곡 하나뿐인 t1은 한 번 읽고, 곡과 구간은 빈 목록이며 쌍은 ID1 하나다."""
    env = make_env(ReactionStates(liked_refs=frozenset({spotify(ID1)})))

    result = await env.service.notify(BOOK_B, READER_ID, notice(1, 0, 10))

    assert state_calls(env) == [("find_reaction_states", READER_ID, (), (), (spotify(ID1),))]
    assert marks(result) == [(("designated", "Song D", (spotify(ID1),), None, None), True, False)]


# --- TC-7.4.3 읽는 때와 실패 ---------------------------------------------------------------------


class StateReadFailure(Exception):
    """가짜 상태 읽기가 던지는 예외."""


async def test_a_failing_state_read_propagates_and_nothing_is_signed_or_saved() -> None:
    """TC-7.4.3. 예외가 그대로 올라가고, 서명과 저장을 부르지 않는다. 모두 false로 바꾸지 않는다."""
    error = StateReadFailure("state-read-failure-5d2c")
    env = make_env(error=error)

    with pytest.raises(StateReadFailure) as raised:
        await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    assert raised.value is error
    # 전제: 상태를 읽으려 했다.
    assert len(state_calls(env)) == 1
    assert "save_candidates" not in call_names(env)
    assert "sign_get_url" not in call_names(env)
    assert env.fakes.store.issued == []


async def test_states_are_read_after_the_search_and_before_signing_and_saving() -> None:
    """TC-7.4.3. 벡터 검색 → 상태 읽기 → 서명 → 저장의 순서다(API.md 4.7절의 그림)."""
    env = make_env()

    await env.service.notify(BOOK_A, READER_ID, notice(1, 10, 20))

    assert call_names(env) == [
        "find_scenes",
        "find_embedding_model_id",
        "get_scene_vector",
        "search_segments",
        "find_reaction_states",
        "sign_get_url",
        "sign_get_url",
        "sign_get_url",
        "save_candidates",
    ]


# --- TC-7.4.4 후보의 목록과 순서는 상태와 관계없다 -----------------------------------------------


async def test_states_change_only_the_marks_not_the_candidates() -> None:
    """TC-7.4.4. 상태가 없을 때와 모두 좋아요하고 싫어요했을 때, 표시를 빼면 결과가 같다.

    후보의 개수, 순서, 곡, 구간, 쌍, 저장에 넘긴 후보, 벡터 검색이 받은 벡터와 모델과 k가 같다.
    """
    plain = make_env()
    marked = make_env()
    marked.reactions.states = all_states(marked)

    plain_result = await plain.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))
    marked_result = await marked.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))

    plain_candidates = candidates_of(plain_result)
    marked_candidates = candidates_of(marked_result)
    assert [identity(c) for c in plain_candidates] == S2_ORDER
    assert without_marks(marked_candidates) == without_marks(plain_candidates)
    assert [(c.liked, c.disliked) for c in plain_candidates] == [(False, False)] * 5
    assert [(c.liked, c.disliked) for c in marked_candidates] == [(True, True)] * 5

    def calls_without_states(env: Env) -> list[tuple[object, ...]]:
        return [call for call in env.calls if call[0] != "find_reaction_states"]

    # 저장에 넘긴 후보, 벡터 검색의 인자, 서명의 순서가 모두 같다. 상태 읽기만 다르다.
    assert calls_without_states(marked) == calls_without_states(plain)
    assert len(state_calls(plain)) == len(state_calls(marked)) == 1


async def test_the_log_does_not_change_with_the_states(caplog: pytest.LogCaptureFixture) -> None:
    """위치 알림의 로그는 상태와 관계없이 같다. 좋아요와 싫어요의 수를 더하지 않는다."""
    caplog.set_level(logging.INFO, logger=SERVICE_LOGGER)
    plain = make_env()
    marked = make_env()
    marked.reactions.states = all_states(marked)

    await plain.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))
    plain_messages = [r.getMessage() for r in caplog.records if r.name == SERVICE_LOGGER]
    caplog.clear()
    await marked.service.notify(BOOK_A, READER_ID, notice(1, 30, 40))
    marked_messages = [r.getMessage() for r in caplog.records if r.name == SERVICE_LOGGER]

    assert len(plain_messages) == 1
    assert marked_messages == plain_messages
