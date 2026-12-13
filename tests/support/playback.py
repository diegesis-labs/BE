"""반응 기록의 테스트가 함께 쓰는 도우미.

- FakeReactionTargetReader, FakeReactionStore, FakeReactionStateReader: ReactionTargetReader,
  ReactionStore, ReactionStateReader 포트(app/core/ports.py)의 가짜. 데이터베이스와 네트워크에 닿지
  않고, 불린 기능과 받은 인자를 calls에 부른 순서대로 남긴다. 예외를 던진 호출도 남긴다. 생성자에
  같은 목록을 넘기면 가짜들에 걸친 호출의 순서를 한 목록에서 볼 수 있다. 위치 알림의 가짜
  (tests/support/recommendation.py)와 같은 목록을 넘겨도 된다.
- fake_recommendation_id(): 가짜의 선곡 ID. 같은 이름에는 같은 UUID를, 다른 이름에는 다른 UUID를
  돌려준다.
- normal_reaction_fakes(): docs/backlog/epic-7/testcase.md 머리의 "정상 상태"의 선곡 기록을 가짜
  대상 찾기에 담고, 받은 호출만 기록하는 가짜 저장소와 함께 돌려준다. 선곡 ID와 대상을 testcase.md의
  이름(rd1, rd2, rb1, ra2, ra1, rd1x, ro1)으로 찾을 수 있다. 부를 때마다 새 객체를 돌려준다.
- REACTION_TYPES, RECORD_NAMES: API.md 4.8절의 순서로 늘어놓은 반응의 종류와, testcase.md의 선곡
  기록의 이름.

사용자 ID(READER_ID, OTHER_ID)와 구간 ID(fake_segment_id)는 tests/support/recommendation.py에서,
Spotify 트랙 ID(ID1, ID2)는 tests/support/streaming.py에서 가져온 것이며, 이 파일에 같은 값을 다시
적지 않는다. 그래서 대상의 구간 ID는 위치 알림의 가짜(normal_fakes().segment_ids)의 것과 같다.

testcase.md의 "대상(rX)"은 normal_reaction_fakes().target_of["rX"]다. 반응 기록의 service, 경로와
위치 알림의 service의 테스트가 이 도우미를 쓴다. 도우미가 지키는 약속은
tests/support/test_playback.py가 본다.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from app.core.ports import ReactionStates, ReactionTarget, ReactionType, StreamingTrackRef
from tests.support.recommendation import OTHER_ID, READER_ID, fake_segment_id
from tests.support.streaming import ID1, ID2

# API.md 4.8절의 순서로 늘어놓은 반응의 종류. 포트의 ReactionType과 같은 값이다.
REACTION_TYPES: tuple[ReactionType, ...] = (
    "started",
    "completed",
    "liked",
    "unliked",
    "disliked",
    "undisliked",
)

# testcase.md 머리의 "정상 상태"의 선곡 기록의 이름. 그 기록의 선곡 ID를 가리킨다.
RECORD_NAMES: tuple[str, ...] = ("rd1", "rd2", "rb1", "ra2", "ra1", "rd1x", "ro1")

# 가짜의 선곡 ID를 만드는 이름공간. 값 자체에는 뜻이 없다.
_FAKE_RECOMMENDATION_NAMESPACE = UUID("9b2e4f71-3c8a-4d05-8e6f-0a7c1d5b3e29")


# --- 가짜 셋 ------------------------------------------------------------------------------------


class FakeReactionTargetReader:
    """ReactionTargetReader의 가짜. 데이터베이스에 닿지 않는다.

    - records: 선곡 ID에서 (그 기록의 사용자 ID, 대상)으로 간다. 생성자에 넘긴 사전을 복사해 쥐며,
      테스트가 더하고 바꿀 수 있다.
    - calls: ("find_reaction_target", recommendation_id, user_id)의 모양으로 부른 순서대로 남긴다.
      생성자에 목록을 넘기면 그 목록에 남긴다.

    find_reaction_target은 records에서 선곡 ID로 찾고, 그 기록의 사용자가 받은 사용자와 같으면 쥐고
    있는 대상 객체를 그대로, 아니면 None을 돌려준다. 없는 선곡 ID도 None이다.
    """

    def __init__(
        self,
        records: Mapping[UUID, tuple[UUID, ReactionTarget]] | None = None,
        *,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.records: dict[UUID, tuple[UUID, ReactionTarget]] = dict(records or {})
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls

    async def find_reaction_target(
        self, recommendation_id: UUID, user_id: UUID
    ) -> ReactionTarget | None:
        self.calls.append(("find_reaction_target", recommendation_id, user_id))
        record = self.records.get(recommendation_id)
        if record is None:
            return None
        owner, target = record
        return target if owner == user_id else None


class FakeReactionStore:
    """ReactionStore의 가짜. 데이터베이스에 닿지 않는다.

    - errors: 기능의 이름("add_event", "add_like", "remove_like", "add_dislike",
      "remove_dislike")에서 그 기능이 던질 예외로 간다. 그 기능은 호출을 기록한 뒤 그 예외를 던진다.
    - calls: 불린 기능과 받은 인자를 부른 순서대로 남긴다. ("add_event", recommendation_id,
      reaction_type, position_ms)와 ("add_like", user_id, target)의 모양이며, 상태의 나머지 셋도
      add_like와 같은 모양이다. 생성자에 목록을 넘기면 그 목록에 남긴다.

    상태를 흉내 내지 않는다. 무엇이 불렸는지만 남기고 아무것도 돌려주지 않는다.
    """

    def __init__(
        self,
        *,
        errors: Mapping[str, Exception] | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.errors: dict[str, Exception] = dict(errors or {})
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls

    def _record(self, name: str, *arguments: object) -> None:
        """호출을 남기고, 그 기능의 예외가 정해져 있으면 던진다."""
        self.calls.append((name, *arguments))
        error = self.errors.get(name)
        if error is not None:
            raise error

    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None:
        self._record("add_event", recommendation_id, reaction_type, position_ms)

    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None:
        self._record("add_like", user_id, target)

    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None:
        self._record("remove_like", user_id, target)

    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        self._record("add_dislike", user_id, target)

    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None:
        self._record("remove_dislike", user_id, target)


class FakeReactionStateReader:
    """ReactionStateReader의 가짜. 데이터베이스에 닿지 않는다.

    - states: 정해 둔 상태. 넘기지 않으면 빈 ReactionStates()이며, 테스트가 바꿀 수 있다.
    - error: 있으면 호출을 기록한 뒤 그 예외를 던진다.
    - calls: ("find_reaction_states", user_id, tuple(track_ids), tuple(segment_ids), tuple(refs))의
      모양으로 부른 순서대로 남긴다. 생성자에 목록을 넘기면 그 목록에 남긴다.

    find_reaction_states는 states의 네 집합 가운데 받은 값에 든 것만 담아 돌려준다. 좋아요한 곡은
    받은 track_ids와, 싫어요한 구간은 받은 segment_ids와, 좋아요한 쌍과 싫어요한 쌍은 받은 refs와
    견주며, 두 쌍의 집합을 섞지 않는다. 사용자는 기록만 하고 가리지 않는다. 사용자를 가리는 것은
    저장소의 통합 테스트가 본다.
    """

    def __init__(
        self,
        states: ReactionStates | None = None,
        *,
        error: Exception | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None:
        self.states: ReactionStates = ReactionStates() if states is None else states
        self.error = error
        self.calls: list[tuple[object, ...]] = [] if calls is None else calls

    async def find_reaction_states(
        self,
        user_id: UUID,
        *,
        track_ids: Sequence[str],
        segment_ids: Sequence[UUID],
        refs: Sequence[StreamingTrackRef],
    ) -> ReactionStates:
        received_tracks, received_segments, received_refs = (
            tuple(track_ids),
            tuple(segment_ids),
            tuple(refs),
        )
        self.calls.append(
            ("find_reaction_states", user_id, received_tracks, received_segments, received_refs)
        )
        if self.error is not None:
            raise self.error
        return ReactionStates(
            liked_track_ids=self.states.liked_track_ids & frozenset(received_tracks),
            liked_refs=self.states.liked_refs & frozenset(received_refs),
            disliked_segment_ids=self.states.disliked_segment_ids & frozenset(received_segments),
            disliked_refs=self.states.disliked_refs & frozenset(received_refs),
        )


# --- 정상 상태를 담은 가짜 ----------------------------------------------------------------------


def fake_recommendation_id(name: str) -> UUID:
    """가짜의 선곡 ID. 같은 이름에는 같은 UUID를, 다른 이름에는 다른 UUID를 돌려준다."""
    return uuid.uuid5(_FAKE_RECOMMENDATION_NAMESPACE, name)


def _ours(track_id: str, segment: str) -> ReactionTarget:
    """임베딩 후보의 대상. 곡과 구간이 있고 쌍이 없다."""
    return ReactionTarget(track_id=track_id, segment_id=fake_segment_id(track_id, segment), refs=())


def _designated(track_id: str) -> ReactionTarget:
    """지정 곡 후보의 대상. Spotify의 쌍 하나가 있고 곡과 구간이 없다."""
    return ReactionTarget(
        track_id=None,
        segment_id=None,
        refs=(StreamingTrackRef(service="spotify", track_id=track_id),),
    )


@dataclass(frozen=True)
class NormalReactionFakes:
    """normal_reaction_fakes가 돌려주는 두 가짜와, testcase.md의 이름으로 찾는 선곡 ID와 대상."""

    targets: FakeReactionTargetReader
    store: FakeReactionStore
    calls: list[tuple[object, ...]]  # 두 가짜가 함께 남기는 기록
    recommendation_ids: Mapping[str, UUID]  # "rd1" … "ro1" → 가짜의 선곡 ID
    target_of: Mapping[str, ReactionTarget]  # "rd1" … "ro1" → testcase.md의 "대상(rX)"


def normal_reaction_fakes() -> NormalReactionFakes:
    """testcase.md 머리의 "정상 상태"의 선곡 기록을 담은 가짜 대상 찾기와, 받은 호출만 기록하는 가짜
    저장소.

    - 선곡 기록마다 (사용자, 대상)은 다음과 같다. rb1은 reader의 곡 track_b와 구간 b1, ra2와 ra1은
      reader의 곡 track_a와 구간 a2, a1이며 셋 다 쌍이 없다. rd1과 rd1x는 reader의 쌍 (spotify, ID1)
      하나, rd2는 reader의 쌍 (spotify, ID2) 하나이며 곡과 구간이 없다. ro1은 other의 곡 track_a와
      구간 a1이다.
    - 구간의 ID는 fake_segment_id로 만들며, 선곡 ID는 fake_recommendation_id(이름)이다.
    - 두 가짜는 같은 calls 목록(처음에는 비어 있음)을 쓰고, 가짜 저장소는 예외를 던지지 않는다.
    """
    records: dict[str, tuple[UUID, ReactionTarget]] = {
        "rd1": (READER_ID, _designated(ID1)),
        "rd2": (READER_ID, _designated(ID2)),
        "rb1": (READER_ID, _ours("track_b", "b1")),
        "ra2": (READER_ID, _ours("track_a", "a2")),
        "ra1": (READER_ID, _ours("track_a", "a1")),
        "rd1x": (READER_ID, _designated(ID1)),
        "ro1": (OTHER_ID, _ours("track_a", "a1")),
    }
    recommendation_ids = {name: fake_recommendation_id(name) for name in RECORD_NAMES}
    calls: list[tuple[object, ...]] = []
    return NormalReactionFakes(
        targets=FakeReactionTargetReader(
            {recommendation_ids[name]: records[name] for name in RECORD_NAMES}, calls=calls
        ),
        store=FakeReactionStore(calls=calls),
        calls=calls,
        recommendation_ids=recommendation_ids,
        target_of={name: records[name][1] for name in RECORD_NAMES},
    )
