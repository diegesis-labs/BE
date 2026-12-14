# Step 2: reaction-ports

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "끝나는 조건"의 포트 항목, "못 박을 것 (Epic 전역)", S7.2 전체(T7.2.1과 "못 박을 것"), S7.3과 S7.4의 "못 박을 것" 가운데 `service`가 포트로 무엇을 넘기고 받는지에 관한 항목
- `docs/backlog/epic-7/testcase.md` — 문서 머리의 "정상 상태"(선곡 기록 `rd1`, `rd2`, `rb1`, `ra2`, `ra1`, `rd1x`, `ro1`과 "대상(`rX`)"의 뜻), TC-7.2.8, S7.3과 S7.4의 머리말(가짜가 하는 일)
- `docs/API.md` 4.8절 — 반응의 여섯 종류, 세 테이블에 반영되는 표, "대상"의 표
- `docs/ADR.md` — **ADR-078**(세 포트, 구현하는 곳, 쌍을 다루는 방법, 형식에 맞지 않는 저장값), **ADR-077**, **ADR-075**(쌍 `StreamingTrackRef`), **ADR-029**(포트를 두는 곳)
- `docs/DECISIONS.md` — **D-74**, **D-75**
- `app/core/ports.py` — 머리말, `StreamingService`, `StreamingTrackRef`, 그리고 위치 알림의 포트(`VectorSearch`, `RecommendationStore`, `DesignatedCandidate`, `EmbeddingCandidate`)가 독스트링에 약속을 적는 방식
- `tests/core/test_ports.py` — `protocol_classes`, `test_ports_module_declares_store_ports`, `public_methods`, 레코드의 필드와 타입을 고정하는 방식(`_TRACK_INSPECTOR_RECORDS`와 위치 알림의 레코드), 가짜의 대입을 보는 방식, `test_vector_search_and_scene_reader_take_no_user_and_there_is_no_pgvector_adapter`
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — 가짜가 호출을 `calls`에 남기는 방식, `fake_segment_id`, `READER_ID`, `OTHER_ID`
- `tests/support/streaming.py` — `ID1`, `ID2`, `fake_ref`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

반응 기록과 위치 알림의 `service`가 기댈 세 포트 `ReactionTargetReader`, `ReactionStore`, `ReactionStateReader`와 그 레코드를 선언하고, 뒤의 step의 테스트가 쓸 가짜 셋과 "정상 상태"의 대상을 만든다. 구현체(저장소의 메서드)는 만들지 않는다.

이 step은 RED 커밋을 남기지 않는다. `app/`에서 고치는 파일이 포트의 선언 파일(`app/core/ports.py`, `docs/DEVELOPMENT.md` 4.2절) 하나이기 때문이다. 가짜의 테스트(`tests/support/test_playback.py`)는 가짜보다 먼저 쓴다.

### `app/core/ports.py`에 더할 것

```python
ReactionType = Literal["started", "completed", "liked", "unliked", "disliked", "undisliked"]

@dataclass(frozen=True)
class ReactionTarget:
    track_id: str | None                  # 우리 곡의 ID(tracks.id). 좋아요의 대상
    segment_id: UUID | None               # 우리 구간의 ID(track_segments.id). 싫어요의 대상
    refs: tuple[StreamingTrackRef, ...]   # 지정 곡의 쌍들. 좋아요와 싫어요의 대상

class ReactionTargetReader(Protocol):
    async def find_reaction_target(
        self, recommendation_id: UUID, user_id: UUID
    ) -> ReactionTarget | None: ...

class ReactionStore(Protocol):
    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None: ...
    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None: ...
    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None: ...
    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None: ...
    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None: ...

@dataclass(frozen=True)
class ReactionStates:
    liked_track_ids: frozenset[str] = frozenset()
    liked_refs: frozenset[StreamingTrackRef] = frozenset()
    disliked_segment_ids: frozenset[UUID] = frozenset()
    disliked_refs: frozenset[StreamingTrackRef] = frozenset()

class ReactionStateReader(Protocol):
    async def find_reaction_states(
        self,
        user_id: UUID,
        *,
        track_ids: Sequence[str],
        segment_ids: Sequence[UUID],
        refs: Sequence[StreamingTrackRef],
    ) -> ReactionStates: ...
```

새 import는 더하지 않는다(`frozenset`은 내장이고, 나머지는 이미 import되어 있다). 독스트링에 아래의 약속을 적는다. 구현하는 step(3, 4)과 가짜, 그리고 `service`가 이 약속을 근거로 삼는다. 파일 맨 위의 독스트링에도 세 포트를 더한다(반응 기록 service의 `ReactionTargetReader`와 `ReactionStore`, 위치 알림 service의 `ReactionStateReader`).

- **`ReactionType`** — API.md 4.8절의 여섯 값이다. 요청 형식과 `playback_events.type`의 `CHECK`가 같은 값을 쓴다.
- **`ReactionTarget`** — 선곡 기록 하나가 가리키는 반응의 대상. 뽑힌 이유로 정해진다(API.md 4.8절의 "대상" 표).
  - 임베딩 후보의 기록이면 `track_id`와 `segment_id`가 있고 `refs`가 빈 튜플이다.
  - 지정 곡 후보의 기록이면 `refs`가 그 곡의 쌍들(등록표의 순서)이고 `track_id`와 `segment_id`가 `None`이다.
  - 선곡 기록의 서비스 열이 등록표의 형식에 맞지 않으면 그 열은 쌍이 없는 것으로 읽으므로, 셋이 모두 없는 대상도 있다(ADR-078). 상태를 바꾸는 기능은 이 대상을 받아도 오류를 올리지 않는다.
  - 이 레코드는 서비스의 이름이 붙은 필드를 알지 못한다(ADR-075).
- **`ReactionTargetReader`** — 반응 기록 service(`app/playback/service.py`)가 반응의 대상을 찾는 곳. `app/recommendation/repository.py`의 `RecommendationRepository`가 `RecommendationStore`와 함께 구조적으로 만족하고, `app/playback/router.py`가 그 의존성 함수로 넣는다(ADR-078). 그래서 메서드의 이름이 `RecommendationStore`의 것과 겹치지 않는다.
  - 선곡 ID와 사용자가 **모두** 맞는 선곡 기록의 대상을 돌려준다. 그런 기록이 없으면 `None`이며, 없는 선곡 ID와 다른 사용자의 선곡 ID는 구별되지 않는다(ADR-077).
  - SQL 한 문장으로 읽고, 행을 잠그지 않는다. 읽기만 한다.
- **`ReactionStore`** — 반응 기록 service가 반응과 상태를 쓰는 곳. `app/playback/repository.py`의 `PlaybackRepository`가 `ReactionStateReader`와 함께 구조적으로 만족하고, `app/playback/router.py`가 그 의존성 함수로 넣는다(ADR-078). 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정하므로, 같은 요청에서 부른 기능들은 함께 저장되거나 함께 저장되지 않는다.
  - `add_event`: `playback_events`에 행 하나를 더한다. `INSERT` 한 문장이며, 선곡 기록이 있는지 먼저 읽지 않는다(대상을 찾은 뒤에 부른다). 같은 반응을 두 번 받으면 두 행이다. 이 테이블의 행을 고치거나 지우는 기능은 없다.
  - `add_like`: 대상의 곡(`track_id`)과 쌍마다 그 사용자의 `likes` 행을 넣는다. 이미 있으면 그대로 둔다. `segment_id`는 보지 않는다.
  - `remove_like`: 대상의 곡과 쌍의 그 사용자의 `likes` 행을 지운다. 없으면 아무것도 하지 않는다. `segment_id`는 보지 않는다.
  - `add_dislike`, `remove_dislike`: 위의 둘과 같되 `dislikes`의 구간(`segment_id`)과 쌍이다. `track_id`는 보지 않는다.
  - 상태의 네 기능은 각각 SQL 한 문장이다. 넣을 때는 `INSERT … ON CONFLICT DO NOTHING`, 지울 때는 `DELETE`이며, 행이 있는지 먼저 읽지 않는다(ADR-077). 쌍이 여럿이면 쌍마다 한 행이지만 그래도 한 문장이다. 넣거나 지울 행이 없는 대상(곡이나 구간도 쌍도 없음)을 받으면 문장을 보내지 않는다(ADR-078).
  - 그 사용자의 그 대상의 행만 다룬다. 다른 사용자의 행과 다른 대상의 행을 건드리지 않는다.
- **`ReactionStates`** — 상태를 읽은 결과. 받은 곡, 구간, 쌍 가운데 그 사용자가 좋아요한 곡과 쌍, 싫어요한 구간과 쌍이다. 기본값은 모두 빈 집합이다.
- **`ReactionStateReader`** — 위치 알림 service(`app/recommendation/service.py`)가 후보의 `liked`와 `disliked`를 채울 때 상태를 읽는 곳. `PlaybackRepository`가 구조적으로 만족하고, `app/recommendation/router.py`가 그 의존성 함수로 넣는다(ADR-078). 그래서 메서드의 이름이 `ReactionStore`의 것과 겹치지 않는다.
  - 받은 곡, 구간, 쌍 가운데 그 사용자의 상태가 있는 것만 돌려준다. 받지 않은 것과 다른 사용자의 상태는 돌려주지 않는다. 좋아요한 쌍과 싫어요한 쌍을 섞지 않는다.
  - 네 가지를 SQL 한 문장으로 함께 읽는다. 문장의 수는 받은 값의 수와 상관없다. 받은 셋이 모두 비어 있으면 문장을 보내지 않고 빈 `ReactionStates()`를 돌려준다. 읽기만 한다.
  - 장면을 받지 않는다. 상태는 장면과 관계없다(D-74).

같은 파일의 **`VectorSearch` 독스트링**에 남은 "사용자 ID를 받지 않는다. 싫어요한 구간을 빼는 조건은 반응 기록 Epic이 이 포트를 고치며 넣는다."는 지금의 결정과 다르다. "사용자 ID를 받지 않는다. 좋아요와 싫어요는 후보를 고르는 데 쓰지 않으므로 검색은 두 상태를 읽지 않는다(D-75). 후보의 표시는 `ReactionStateReader`가 따로 읽는다."의 뜻으로 고친다. `VectorSearch`의 시그니처는 고치지 않는다.

`ports.py`는 선언만 두는 파일이다. 검증하는 코드(`__post_init__` 등)를 넣지 않는다. `spotify_track_id`라는 이름을 적지 않는다.

### `tests/core/test_ports.py`에 더할 것

이 파일은 앞 Epic의 테스트 가운데 이 Epic이 고칠 수 있는 것이다. 있는 단언을 지우거나 약하게 고치지 않고 더하기만 한다. 예외로 `test_vector_search_and_scene_reader_take_no_user_and_there_is_no_pgvector_adapter`의 독스트링에 남은 "싫어요한 구간을 빼는 조건은 반응 기록 Epic이 포트를 고치며 넣는다."를 지금의 결정(D-75, 싫어요를 후보를 고르는 데 쓰지 않는다)으로 고친다. 그 테스트의 단언은 고치지 않는다.

- `test_ports_module_declares_store_ports`의 이름 집합에 `ReactionTargetReader`, `ReactionStore`, `ReactionStateReader`를 더한다.
- 세 포트의 메서드와 매개변수의 이름을 `public_methods`로 고정한다. `ReactionTargetReader`는 `find_reaction_target` 하나, `ReactionStore`는 다섯, `ReactionStateReader`는 `find_reaction_states` 하나다. 모두 코루틴 함수이고, `find_reaction_states`의 `track_ids`, `segment_ids`, `refs`는 이름으로만 받는다(`KEYWORD_ONLY`).
- 메서드의 인자와 반환의 타입을 `get_type_hints`로 고정한다(위치 알림의 포트를 보는 `test_position_port_methods_take_and_return_the_declared_types`와 같은 방식).
- **TC-7.2.8 — 반응의 종류.** `typing.get_args(ReactionType)`이 정확히 `("started", "completed", "liked", "unliked", "disliked", "undisliked")`이다.
- 새 레코드 둘(`ReactionTarget`, `ReactionStates`)의 필드 이름과 타입을 고정하고, 얼려 있는지(`FrozenInstanceError`) 본다. `ReactionStates()`의 네 필드가 빈 `frozenset`이다.
- **메서드의 이름이 겹치지 않는다.** 한 저장소가 여러 포트를 함께 만족하기 때문이다. `ReactionTargetReader`의 메서드 이름이 `RecommendationStore`의 것과 겹치지 않고, `ReactionStore`의 것과 `ReactionStateReader`의 것이 서로 겹치지 않는다.
- **TC-7.2.8 — 앞 Epic의 포트.** `RecommendationStore`의 메서드가 앞 Epic의 셋 그대로이고 `VectorSearch`가 사용자를 받지 않는다는 것은 지금의 테스트(`test_recommendation_store_has_the_three_record_methods`, `test_vector_search_and_scene_reader_take_no_user_and_there_is_no_pgvector_adapter`)가 이미 본다. 그 단언을 고치지 않는다. 더해서 `SceneReader`, `VectorSearch`, `RecommendationStore`의 메서드 가운데 이름이나 매개변수에 `reaction`, `like`, `dislike`가 들어간 것이 없다.
- **가짜의 대입.** 아래의 가짜 셋이 각 포트에 대입되는지 본다(`reader: ReactionTargetReader = FakeReactionTargetReader()`의 꼴. pyright가 구조적으로 확인한다). 저장소가 포트를 만족한다는 확인은 구현하는 step(3, 4)이 더한다.

### 가짜와 "정상 상태"의 대상 — `tests/support/playback.py` (새 파일)

데이터베이스와 네트워크에 닿지 않는다. 이 파일의 약속은 `tests/support/test_playback.py`(새 파일, `unit`)가 본다. 테스트를 먼저 쓴다. 모듈 독스트링에 이 파일이 담는 것과 그 약속을 `tests/support/recommendation.py`의 머리말과 같은 방식으로 적는다.

**상수.**

```python
REACTION_TYPES: tuple[ReactionType, ...]   # API.md 4.8절의 순서: started, completed, liked, unliked, disliked, undisliked
RECORD_NAMES: tuple[str, ...]              # ("rd1", "rd2", "rb1", "ra2", "ra1", "rd1x", "ro1")
```

`READER_ID`, `OTHER_ID`, `fake_segment_id`는 `tests/support/recommendation.py`에서, `ID1`, `ID2`는 `tests/support/streaming.py`에서 import해서 쓴다. **같은 값을 이 파일에 다시 적지 않는다.**

**가짜 셋.**

```python
class FakeReactionTargetReader:
    def __init__(
        self,
        records: Mapping[UUID, tuple[UUID, ReactionTarget]] | None = None,   # 선곡 ID → (사용자 ID, 대상)
        *,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    records: dict[UUID, tuple[UUID, ReactionTarget]]   # 테스트가 더하고 바꿀 수 있다
    calls: list[tuple[object, ...]]

class FakeReactionStore:
    def __init__(
        self,
        *,
        errors: Mapping[str, Exception] | None = None,   # 기능의 이름 → 그 기능이 던질 예외
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    calls: list[tuple[object, ...]]

class FakeReactionStateReader:
    def __init__(
        self,
        states: ReactionStates | None = None,
        *,
        error: Exception | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    states: ReactionStates   # 테스트가 바꿀 수 있다
    calls: list[tuple[object, ...]]
```

- **호출의 기록.** 세 가짜는 불린 기능과 받은 인자를 부른 순서대로 `calls`에 남긴다. 예외를 던진 호출도 남긴다. 생성자에 `calls`로 목록을 넘기면 그 목록에 남긴다. `tests/support/recommendation.py`의 가짜들과 같은 목록을 넘기면, 위치 알림의 가짜들에 걸친 호출의 순서를 한 목록에서 볼 수 있다. 모양은 다음과 같다.
  - `("find_reaction_target", recommendation_id, user_id)`
  - `("add_event", recommendation_id, reaction_type, position_ms)`
  - `("add_like", user_id, target)`, `("remove_like", user_id, target)`, `("add_dislike", user_id, target)`, `("remove_dislike", user_id, target)`
  - `("find_reaction_states", user_id, tuple(track_ids), tuple(segment_ids), tuple(refs))`
- **`FakeReactionTargetReader`.** `records`에서 선곡 ID로 찾고, 그 기록의 사용자가 받은 사용자와 같으면 대상을, 아니면 `None`을 돌려준다. 받은 대상 객체를 그대로 돌려준다.
- **`FakeReactionStore`.** 다섯 기능은 호출을 기록한 뒤, `errors`에 그 기능의 이름이 있으면 그 예외를 던진다. 없으면 아무것도 하지 않는다. 상태를 흉내 내지 않는다. 무엇이 불렸는지만 남긴다.
- **`FakeReactionStateReader`.** 호출을 기록한 뒤, `error`가 있으면 그 예외를 던진다. 없으면 `states`의 네 집합 가운데 **받은 값에 든 것만** 담은 `ReactionStates`를 돌려준다(포트의 약속과 같다). 좋아요한 곡은 받은 `track_ids`와, 좋아요한 쌍과 싫어요한 쌍은 받은 `refs`와, 싫어요한 구간은 받은 `segment_ids`와 견준다. 사용자는 기록만 하고 가리지 않는다. 사용자를 가리는 것은 저장소의 통합 테스트가 본다.

**"정상 상태"의 대상을 담은 가짜.**

```python
def fake_recommendation_id(name: str) -> UUID: ...   # 같은 이름에 같은 UUID, 다른 이름에 다른 UUID(uuid.uuid5)

@dataclass(frozen=True)
class NormalReactionFakes:
    targets: FakeReactionTargetReader
    store: FakeReactionStore
    calls: list[tuple[object, ...]]              # 두 가짜가 함께 남기는 기록
    recommendation_ids: Mapping[str, UUID]       # "rd1" … "ro1" → 가짜의 선곡 ID
    target_of: Mapping[str, ReactionTarget]      # "rd1" … "ro1" → testcase.md의 "대상(rX)"

def normal_reaction_fakes() -> NormalReactionFakes: ...
```

- 값은 testcase.md 머리의 "정상 상태"와 "대상(`rX`)"의 뜻 그대로다.
  - `rb1`: 사용자 `reader`, 대상은 곡 `track_b`, 구간 `fake_segment_id("track_b", "b1")`, 쌍 없음
  - `ra2`, `ra1`: 사용자 `reader`, 곡 `track_a`, 구간 `a2`, `a1`의 가짜 ID
  - `rd1`, `rd1x`: 사용자 `reader`, 쌍 (`spotify`, `ID1`) 하나, 곡과 구간 없음
  - `rd2`: 사용자 `reader`, 쌍 (`spotify`, `ID2`) 하나
  - `ro1`: 사용자 `other`, 곡 `track_a`, 구간 `a1`의 가짜 ID
- 구간의 ID는 `fake_segment_id`로 만든다. 그래서 `normal_fakes().segment_ids["a1"]`과 같다.
- 두 가짜는 같은 `calls` 목록(처음에는 비어 있음)을 쓴다. 부를 때마다 새 객체를 돌려준다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_ports.py tests/support/test_playback.py -v
uv run pytest tests/recommendation tests/support/test_recommendation.py -v   # 포트의 독스트링만 고쳤으므로 위치 알림의 테스트가 그대로 통과해야 한다
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `ReactionType`에 `paused`를 더하거나 `undisliked`를 빼도 초록이면 TC-7.2.8이 틀렸다(값의 튜플을 정확히 견준다).
- `VectorSearch.search_segments`에 `user_id`나 싫어요를 받는 매개변수를 더해도, `RecommendationStore`에 반응의 기능을 더해도 초록이면 TC-7.2.8이 틀렸다.
- `ReactionTargetReader`와 `RecommendationStore`, 또는 `ReactionStore`와 `ReactionStateReader`의 메서드 이름이 겹쳐도 초록이면 이름의 테스트가 틀렸다.
- 가짜의 메서드 시그니처가 포트와 달라도(인자의 이름, 이름으로만 받는 인자, 반환 타입) `scripts/check.sh`의 pyright가 통과하면 대입 확인이 틀렸다.
- `FakeReactionTargetReader`가 사용자를 보지 않아 `ro1`을 `reader`에게 돌려줘도 초록이면 가짜의 테스트가 틀렸다.
- `FakeReactionStateReader`가 받지 않은 값의 상태까지 돌려줘도, 좋아요한 쌍과 싫어요한 쌍을 섞어도 초록이면 가짜의 테스트가 틀렸다. 받은 값의 일부만 상태가 있는 경우를 본다.
- 가짜에 같은 `calls`를 넘겼는데 가짜마다 따로 기록해도, 예외를 던진 호출을 기록하지 않아도 초록이면 가짜의 테스트가 틀렸다.
- `normal_reaction_fakes()`의 대상이 testcase.md와 달라도(예: `rd1`에 곡이 있음, `ro1`의 사용자가 `reader`, `rb1`의 구간이 `b1`이 아님) 초록이면 틀렸다. 대상을 글자 그대로의 값으로 견준다.
- `tests/support/playback.py`가 `ID1`, `ID2`, `READER_ID`, `OTHER_ID`의 값을 다시 적어도 초록이면 틀렸다. 파일의 내용을 읽어 그 값의 글자열이 들어 있지 않은지 본다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`ReactionType`, 두 레코드의 필드, 세 포트의 메서드와 매개변수, `tests/support/playback.py`의 상수와 가짜 셋의 생성자 인자와 `calls`의 모양, `normal_reaction_fakes`와 `NormalReactionFakes`의 필드, `tests/core/test_ports.py`에 더한 테스트를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/recommendation/repository.py`에 구현을 더하지 마라. `app/playback/repository.py`, `service.py`, `router.py`, `schemas.py`를 만들지 마라. 이유: 구현은 뒤의 step의 일이며, 포트 선언과 구현은 서로 다른 step이다.
- `VectorSearch`, `SceneReader`, `RecommendationStore`의 시그니처를 고치지 마라. 이유: 좋아요와 싫어요는 후보를 고르는 데 쓰지 않는다(D-75). 앞 Epic의 포트에 기능을 더하지 않는다(TC-7.2.8).
- `ReactionTarget`에 장면, 뽑힌 이유, 서비스의 이름이 붙은 필드를 더하지 마라. `ReactionStateReader`가 장면을 받게 하지 마라. 이유: 상태는 장면과 관계없고(D-74), 쌍은 `StreamingTrackRef`로만 다룬다(ADR-075).
- `app/core/ports.py`에 `spotify_track_id`라는 이름을 적지 마라. 이유: 이 이름은 등록표, `schemas` 파일, `models` 파일에만 적는다(ADR-075, TC-6.1.13).
- `app/core/ports.py`에 검증이나 판정하는 코드를 넣지 마라. 새 모듈을 import하지 마라. 이유: 선언만 두는 파일이어서 가드가 테스트 없이 통과시키고, `tests/core/test_ports.py`가 import를 선언용 모듈로 묶어 두었다.
- `tests/support/recommendation.py`의 가짜와 도우미를 고치지 마라. 이유: 위치 알림의 가짜에 상태 읽기를 더하는 일은 step 7이 한다.
- Spotify 트랙 ID와 사용자 ID를 지어내지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있고(D-68), 같은 값을 여러 곳에 적으면 한쪽만 바뀐다.
- 테스트에서 데이터베이스, R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 이 step의 테스트는 모두 `unit`이다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
