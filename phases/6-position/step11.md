# Step 11: position-ports

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.3의 T6.3.2, T6.3.3과 "못 박을 것", S6.4의 T6.4.2와 "못 박을 것" 가운데 선곡 기록과 재생 중인 후보의 장면에 관한 항목
- `docs/backlog/epic-6/testcase.md` — 문서 머리("정상 상태", `ID1`, `ID2`), TC-6.3.14, S6.4의 머리말(가짜 `RecommendationStore`가 하는 일)
- `docs/ADR.md` — **ADR-029**(포트를 두는 곳), **ADR-070**(위치 알림의 포트와 구현하는 곳), **ADR-071**(유사도의 뜻, 선곡 기록의 열), **ADR-072**(장면의 범위, 모르는 선곡 ID), **ADR-075**(서비스와 곡 ID의 쌍)
- `app/core/ports.py` — step 1이 더한 `StreamingService`, `StreamingTrackRef`, `MentionedTrack`의 `refs`, step 6이 더한 `ReadingPosition`, `ReadingProgressStore`. 그리고 `BookReader`, `TrackInspector`가 독스트링에 약속을 적는 방식
- `app/music/models.py` — `tracks`의 열과 타입(`SegmentMatch`의 필드 타입의 근거)
- `app/books/repository.py`의 `_SCENE_SPANS_CHAPTER` — 장면이 범위에 걸쳤는지를 가리는 조건의 모양
- `tests/core/test_ports.py` — 포트의 목록, 메서드, 레코드의 필드, 가짜의 대입을 확인하는 방식
- `tests/support/music.py`, `tests/support/books.py`, `tests/support/reading_progress.py`(step 6이 만든다) — 가짜가 호출을 `calls`에 남기는 방식, 저장할 책과 곡을 만드는 방식
- `tests/support/streaming.py`(step 1이 만든다)의 `ID1`, `ID2`, `tests/support/reading_progress.py`에 step 7이 더한 `BOOK_A`, `BOOK_B` — 이 step의 도우미가 가져다 쓰는 값
- `tests/support/test_music.py`, `tests/support/test_books.py` — 도우미의 약속을 테스트하는 방식

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

위치 알림의 `service`가 기댈 세 포트 `SceneReader`, `VectorSearch`, `RecommendationStore`와 그 레코드를 선언하고, 이후 step의 테스트가 쓸 가짜 셋과 testcase.md의 "정상 상태"를 만든다. 구현체(저장소의 메서드, 모델, 마이그레이션)는 만들지 않는다.

### `app/core/ports.py`에 더할 것

```python
@dataclass(frozen=True)
class SceneSpan:
    id: UUID                                       # scenes.id
    start_sentence_idx: int
    end_sentence_idx: int
    mentioned_tracks: tuple[MentionedTrack, ...]   # 묶음에 적힌 순서, 쌍(refs)과 함께

@dataclass(frozen=True)
class ChapterScenes:
    first_sentence_idx: int                        # 그 챕터의 문장 범위
    last_sentence_idx: int
    scenes: tuple[SceneSpan, ...]                  # 받은 범위와 겹치는 최신 버전의 장면

class SceneReader(Protocol):
    async def find_scenes(
        self, book_id: str, chapter_no: int, first_sentence_idx: int, last_sentence_idx: int
    ) -> ChapterScenes | None: ...
    async def get_scene_vector(
        self, scene_id: UUID, embedding_model_id: int
    ) -> Sequence[float] | None: ...

@dataclass(frozen=True)
class SegmentMatch:
    track_id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    audio_key: str                                 # tracks.storage_key
    segment_id: UUID                               # track_segments.id
    start_ms: int
    end_ms: int
    similarity: float                              # 1 − 코사인 거리

class VectorSearch(Protocol):
    async def search_segments(
        self, vector: Sequence[float], embedding_model_id: int, k: int
    ) -> list[SegmentMatch]: ...

@dataclass(frozen=True)
class DesignatedCandidate:
    refs: tuple[StreamingTrackRef, ...]            # 하나 이상

@dataclass(frozen=True)
class EmbeddingCandidate:
    track_id: str
    segment_id: UUID
    similarity: float

CandidateToStore = DesignatedCandidate | EmbeddingCandidate

class RecommendationStore(Protocol):
    async def find_embedding_model_id(self, name: str) -> int | None: ...
    async def save_candidates(
        self,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]: ...
    async def find_scene_id(self, recommendation_id: UUID, user_id: UUID) -> UUID | None: ...
```

`SegmentMatch`의 `artist`, `license`, `attribution`은 `str`이다. `app/music/models.py`의 `tracks`에서 세 열이 모두 `NOT NULL`인 `Text`이기 때문이다. 모델을 읽어 그대로인지 확인하고, 다르면 모델의 타입을 따른다.

독스트링에 아래의 약속을 적는다. 구현하는 step(12, 13, 14)과 가짜가 이 약속을 근거로 삼는다. 파일 맨 위의 독스트링에도 세 포트를 더한다.

- **`SceneReader`** — `app/books/repository.py`의 `BooksRepository`가 구조적으로 만족하고, `app/recommendation/router.py`가 그 의존성 함수로 넣는다(ADR-070).
  - 언제나 `is_current`인 버전에서만 챕터와 장면을 찾는다. 옛 버전의 장면과 다른 책의 장면은 나오지 않는다(ADR-072).
  - `find_scenes`: 그 책의 최신 버전에 `chapter_no`의 챕터가 있으면 그 챕터의 문장 범위와, 받은 범위와 겹치는 장면을 돌려준다. 책이나 챕터가 없으면 `None`이다.
  - 겹침의 조건은 "장면의 `start_sentence_idx`가 받은 `last_sentence_idx` 이하이고, 장면의 `end_sentence_idx`가 받은 `first_sentence_idx` 이상"이다. 한 문장만 겹쳐도 겹치는 것이고, 맞닿기만 한 장면은 겹치지 않는다.
  - 받은 범위가 그 챕터 안에 있는지, 순서가 뒤바뀌었는지는 검사하지 않는다. 그것은 돌려받은 챕터의 범위로 `service`가 가린다. 장면을 챕터의 범위로 다시 자르지도 않는다.
  - `scenes`는 `start_sentence_idx`의 오름차순이고, 같으면 장면 ID의 순서다. 장면이 없으면 빈 튜플이다.
  - `mentioned_tracks`는 묶음에 적힌 순서 그대로이고 쌍(`refs`)을 함께 담는다.
  - 데이터베이스가 담을 수 없는 값을 받아도 데이터베이스의 오류를 올리지 않는다(ADR-054). U+0000이 든 책 ID와 32비트 정수를 넘는 챕터 번호는 `None`이다. 32비트나 64비트 정수를 넘는 문장 인덱스는 오류 없이 챕터의 범위를 돌려주며, 그때의 `scenes`의 내용은 정하지 않는다(`service`가 범위 위반으로 끝내므로 쓰이지 않는다).
  - `get_scene_vector`: 그 장면에 그 모델의 벡터가 있으면 그 값을, 없으면 `None`을 돌려준다. 없는 장면, 다른 모델의 벡터만 있는 장면이 모두 `None`이다. 다른 모델의 벡터를 대신 돌려주지 않는다.
  - 두 기능은 각각 SQL 한 문장으로 읽는다. 읽기만 하고, 사용자 ID를 받지 않는다.
- **`VectorSearch`** — `app/music/repository.py`의 `MusicRepository`가 구조적으로 만족한다(ADR-070). `app/adapters/`에 어댑터를 두지 않는다.
  - 대상은 곡마다 현재 버전(`is_current`)의 구간 가운데 그 모델의 벡터가 있는 것이다. `is_excluded`인 곡의 구간, 옛 버전의 구간, 다른 모델의 벡터만 있는 구간은 나오지 않는다(ADR-060).
  - 코사인 거리가 가까운 순서로 `k`개까지 돌려준다. 거리가 같으면 구간 ID(`track_segments.id`)의 순서다. 그래서 같은 입력에는 언제나 같은 결과다. 조건에 맞는 구간이 `k`개보다 적으면 있는 만큼, 하나도 없으면 빈 목록이다.
  - `similarity`는 `1 − 코사인 거리`다. 1에 가까울수록 가깝다(ADR-071).
  - 한 곡에서 나온 여러 구간이 함께 나올 수 있으며 걸러 내지 않는다(ARCHITECTURE.md 4절).
  - 곡의 정보(곡 ID, 제목, 아티스트, 길이, 라이선스, 저작자 표기, 음원의 키)는 `tracks`의 값이며 검색과 같은 문장으로 읽는다. 검색은 `k`와 구간의 수에 상관없이 SQL 한 문장이다.
  - 사용자 ID를 받지 않는다. 싫어요한 구간을 빼는 조건은 반응 기록 Epic이 이 포트를 고치며 넣는다.
  - `k`는 1 이상의 값으로 부른다(설정 `RECOMMENDATION_TOP_K`가 지킨다).
- **`RecommendationStore`** — `app/recommendation/repository.py`의 `RecommendationRepository`가 구조적으로 만족한다(ADR-070). 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
  - `find_embedding_model_id`: 그 이름의 임베딩 모델의 ID를 돌려주고, 등록되어 있지 않으면 `None`이다. 부를 때마다 저장소에서 읽고 담아 두지 않는다(ADR-043).
  - `save_candidates`: 받은 후보들을 한 후보 목록의 선곡 기록으로 저장하고, 선곡 ID를 **받은 순서대로** 돌려준다. `rank_idx`는 받은 순서대로 0부터이고, 한 번의 호출로 저장한 행은 같은 `candidate_list_id`를 가진다. 이 두 값은 저장소가 만든다. 지정 곡의 행에도 `embedding_model_id`를 남긴다(ADR-071). `DesignatedCandidate`는 쌍을, `EmbeddingCandidate`는 곡과 구간과 유사도를 남긴다. 빈 목록을 받으면 아무것도 저장하지 않고 빈 목록을 돌려준다.
  - `find_scene_id`: 선곡 ID와 사용자가 **모두** 맞는 기록의 장면 ID를 돌려준다. 그런 기록이 없으면 `None`이며, 없는 선곡 ID와 다른 사용자의 선곡 ID는 구별되지 않는다(ADR-072).
- **`DesignatedCandidate`** — 쌍은 하나 이상이다. 쌍이 없는 곡은 후보가 되지 않으므로, 부르는 쪽이 빈 `refs`로 만들지 않는다.

`ports.py`는 선언만 두는 파일이다. 검증하는 코드(`__post_init__` 등)를 넣지 않는다.

### `tests/core/test_ports.py`에 더할 것

이 파일은 앞 Epic의 테스트 가운데 이 Epic이 고칠 수 있는 것이다(Epic 문서 "못 박을 것 (Epic 전역)"의 마지막 항목). 있는 단언을 지우거나 약하게 고치지 않고 더하기만 한다.

- `test_ports_module_declares_store_ports`의 이름 집합에 `SceneReader`, `VectorSearch`, `RecommendationStore`를 더한다.
- 세 포트의 메서드와 매개변수의 이름을 `public_methods`로 고정한다. `SceneReader`는 `find_scenes`와 `get_scene_vector` 둘, `VectorSearch`는 `search_segments` 하나(`["self", "vector", "embedding_model_id", "k"]`), `RecommendationStore`는 셋이다. 모두 코루틴 함수이고, `save_candidates`의 네 인자는 이름으로만 받는다(`KEYWORD_ONLY`).
- **TC-6.3.14**: `VectorSearch`와 `SceneReader`의 어느 메서드에도 `user_id`라는 매개변수가 없다. `app/adapters/pgvector.py`가 없다.
- 새 레코드 여섯(`SceneSpan`, `ChapterScenes`, `SegmentMatch`, `DesignatedCandidate`, `EmbeddingCandidate`와 `CandidateToStore`의 두 갈래)의 필드 이름과 타입(`get_type_hints`)을 고정하고, 얼려 있는지(`FrozenInstanceError`) 본다. 이 파일의 `_TRACK_INSPECTOR_RECORDS`가 쓰는 방식과 같다.
- 한 저장소가 여러 포트를 함께 만족하므로 메서드의 이름이 겹치면 안 된다. `SceneReader`의 메서드 이름이 `BookStore`, `BookReader`, `BookInspector`, `ReadingProgressStore`의 것과 겹치지 않고, `VectorSearch`의 것이 `MusicStore`, `TrackInspector`의 것과 겹치지 않는지 본다.
- 가짜 셋이 각 포트에 대입되는지 본다(pyright가 구조적으로 확인한다). 저장소가 포트를 만족한다는 확인은 구현하는 step(12, 13, 14)이 더한다.

### 가짜와 "정상 상태" — `tests/support/recommendation.py` (새 파일)

데이터베이스와 네트워크에 닿지 않는다. 이 파일의 약속은 `tests/support/test_recommendation.py`(새 파일)가 본다. 테스트를 먼저 쓴다.

**상수.**

```python
from tests.support.reading_progress import BOOK_A, BOOK_B   # "book-a", "book-b". step 7이 둔 값
from tests.support.streaming import ID1, ID2                # testcase.md의 ID1, ID2. step 1이 둔 값

M4 = "m4"
OTHER4 = "other4"
NORMAL_MODELS = ((M4, 4), (OTHER4, 4))   # (이름, 차원)
READER_ID: UUID                          # 가짜에 쓰는 사용자 reader의 ID. 고정한 값
OTHER_ID: UUID                           # 가짜에 쓰는 사용자 other의 ID. 고정한 값
```

`ID1`, `ID2`, `BOOK_A`, `BOOK_B`는 **이 파일에서 다시 선언하지 않고** 위의 두 파일에서 import해서 쓴다. 같은 값을 두 곳에 적으면 한쪽만 고쳤을 때 테스트끼리 어긋난다. 이 파일이 import한 이름은 뒤의 step이 `tests/support/recommendation.py`에서 그대로 가져다 써도 된다. 두 파일에 그 이름이 없으면 값을 여기에 적지 말고 `blocked`로 적고 멈춘다.

testcase.md의 `book_a`, `book_b`는 케이스가 책을 부르는 이름이다. `books.id`의 `CHECK`(`^[a-z0-9]+(-[a-z0-9]+)*$`)가 밑줄을 받지 않으므로 책 ID는 `BOOK_A`(`book-a`), `BOOK_B`(`book-b`)다. 곡 ID `track_a`, `track_b`와 장면, 구간의 ID(`s1`, `a1` 등)는 testcase.md 그대로 쓴다.

**"정상 상태"의 책과 곡.**

```python
def normal_state_books() -> tuple[BookToStore, ...]: ...    # 저장하는 순서: book_a의 버전 1, book_a의 버전 2, book_b
def normal_state_tracks() -> tuple[TrackToStore, ...]: ...  # track_a, track_b
```

- 값은 testcase.md 머리의 "정상 상태" 그대로다. 챕터의 문장 범위, 장면의 범위와 언급된 곡(순서, 제목, 아티스트, 쌍), 장면과 구간의 벡터, 곡의 제목부터 음원의 키까지를 한 글자도 바꾸지 않는다. 언급된 곡의 쌍은 `StreamingTrackRef("spotify", ID1)`의 꼴이고, ID가 없는 곡은 `refs`가 빈 튜플이다.
- `book_a`의 버전 1과 버전 2는 ID가 같은 `BookToStore` 둘이다. 저장소는 같은 ID의 책을 저장할 때마다 새 버전을 만들므로, 이 순서로 저장하면 testcase.md의 버전 1(옛 버전)과 버전 2(최신)가 된다.
- testcase.md가 정하지 않은 값은 여기서 정한다. 책의 제목과 언어, 챕터의 제목, 문장의 본문(문장마다 다른 글, 챕터마다 문단 하나면 된다), 장면의 캡션은 아무 값이나 두고, 평가 라벨은 모두 `None`이다. `book_b`의 두 장면은 `other4`의 벡터만 가지며 값은 `t1`이 `[1, 0, 0, 0]`, `t2`가 `[0, 1, 0, 0]`이다.
- 장면의 벡터는 `embeddings`에 모델의 이름으로 담는다(`{"m4": [1.0, 0.0, 0.0, 0.0]}`). 벡터는 모두 길이가 1이다.
- 부를 때마다 새 객체를 돌려준다. 케이스가 "적힌 곳만 바꾸고" 쓸 수 있도록, 테스트는 `dataclasses.replace`로 바꾼 책이나 곡을 가짜와 저장 도우미에 넘긴다. 장면 하나의 값을 바꾼 책들을 돌려주는 작은 도우미를 더해도 된다.
- `tests/support/music.py`의 `normal_tracks()`는 Epic 5의 "정상 묶음"(512차원, `track_c` 포함)이다. 이름과 곡 정보가 비슷하지만 다른 것이므로 고치거나 대신 쓰지 않는다.

**가짜 셋.**

```python
def fake_scene_id(book_id: str, version_no: int, external_id: str) -> UUID: ...
def fake_segment_id(track_id: str, external_id: str) -> UUID: ...

class FakeSceneReader:
    def __init__(
        self,
        books: Sequence[BookToStore] = (),
        *,
        model_ids: Mapping[str, int] | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    calls: list[tuple[object, ...]]

class FakeVectorSearch:
    def __init__(
        self,
        tracks: Sequence[TrackToStore] = (),
        *,
        model_ids: Mapping[str, int] | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    calls: list[tuple[object, ...]]

class FakeRecommendationStore:
    def __init__(
        self,
        *,
        model_ids: Mapping[str, int] | None = None,
        save_error: Exception | None = None,
        calls: list[tuple[object, ...]] | None = None,
    ) -> None: ...
    calls: list[tuple[object, ...]]
    models: dict[str, int]              # 테스트가 더하고 뺄 수 있다
    issued: list[tuple[UUID, ...]]      # save_candidates가 호출마다 돌려준 선곡 ID
    def add_record(self, *, user_id: UUID, scene_id: UUID) -> UUID: ...
```

- **ID.** `fake_scene_id`와 `fake_segment_id`는 같은 인자에 같은 UUID를, 다른 인자에 다른 UUID를 돌려준다(`uuid.uuid5` 등). 가짜는 장면과 구간의 ID를 이 함수로 붙인다. 버전 번호는 같은 ID의 책이 `books`에 나온 순서대로 1부터다.
- **호출의 기록.** 세 가짜는 불린 기능과 받은 인자를 부른 순서대로 `calls`에 남긴다. 예외를 던진 호출도 남긴다. 생성자에 `calls`로 목록을 넘기면 그 목록에 남기므로, 세 가짜에 같은 목록을 넘기면 가짜들에 걸친 호출의 순서를 한 목록에서 볼 수 있다. 넘기지 않으면 가짜마다 새 목록이다. 모양은 다음과 같다.
  - `("find_scenes", book_id, chapter_no, first_sentence_idx, last_sentence_idx)`
  - `("get_scene_vector", scene_id, embedding_model_id)`
  - `("search_segments", tuple(vector), embedding_model_id, k)`
  - `("find_embedding_model_id", name)`
  - `("save_candidates", user_id, scene_id, embedding_model_id, tuple(candidates))`
  - `("find_scene_id", recommendation_id, user_id)`
- **`FakeSceneReader`.** `books`는 저장하는 순서의 책들이고, 같은 ID의 책 가운데 뒤에 온 것이 최신 버전이다.
  - `find_scenes`는 최신 버전의 챕터와 장면만 본다. 책이나 그 번호의 챕터가 없으면 `None`이다. 장면은 포트의 겹침 조건 그대로 가리고, 포트가 정한 순서(`start_sentence_idx`, 같으면 장면 ID)로 돌려준다. 받은 범위가 챕터 안인지는 보지 않는다.
  - `get_scene_vector`는 `books`에 든 모든 버전의 장면에서 찾는다. 그 장면의 `embeddings`에 그 ID의 모델(`model_ids`로 이름을 찾는다)의 벡터가 있으면 그 값을, 없으면 `None`을 돌려준다.
- **`FakeVectorSearch`.** `tracks`의 모든 구간이 "현재 버전이고 검색에서 빼지 않은 곡의 구간"이다. **순서와 유사도를 실제 구현과 같은 규칙으로 낸다.**
  - 그 ID의 모델의 벡터가 있는 구간만 대상이다.
  - 유사도는 받은 벡터와 구간의 벡터의 코사인 유사도(내적을 두 길이의 곱으로 나눈 값)를 계산해서 낸다. 정해 둔 답을 돌려주거나 반올림하지 않는다.
  - 유사도가 큰 순서(거리가 가까운 순서)이고, 같으면 구간 ID의 순서(Python의 `UUID` 비교)다. `k`개까지만 돌려준다.
  - 그래서 "정상 상태"에서 `s1`의 벡터 `[1, 0, 0, 0]`로 찾으면 `a1`(1.0), `a2`(0.6), `b1`(0.0)의 순서이고, `s2`의 벡터 `[0, 1, 0, 0]`로 찾으면 `b1`(1.0), `a2`(0.8), `a1`(0.0)의 순서다.
  - `SegmentMatch`의 곡 정보는 그 구간이 든 곡의 값이고, `audio_key`는 그 곡의 `storage_key`다.
- **`FakeRecommendationStore`.**
  - `find_embedding_model_id`는 `models`에서 찾고, 없으면 `None`이다.
  - `save_candidates`는 호출을 기록한 뒤, `save_error`가 있으면 그 예외를 던진다. 없으면 후보마다 새 UUID를 만들어 받은 순서대로 돌려주고, 그 튜플을 `issued`에 더하며, 선곡 ID마다 받은 사용자와 장면을 기억한다. 부를 때마다 다른 ID다.
  - `add_record`는 이미 있는 선곡 기록 하나를 심고 그 선곡 ID를 돌려준다("`other`가 `s1`에서 받은 ID", "옛 버전의 장면 `old`에서 받은 ID" 같은 케이스에 쓴다).
  - `find_scene_id`는 `save_candidates`나 `add_record`로 기억한 기록 가운데 선곡 ID와 사용자가 모두 같은 것의 장면 ID를 돌려준다. 선곡 ID가 없거나 사용자가 다르면 `None`이다.

**"정상 상태"를 가짜에 담는 도우미.**

```python
@dataclass(frozen=True)
class NormalFakes:
    scenes: FakeSceneReader
    search: FakeVectorSearch
    store: FakeRecommendationStore
    calls: list[tuple[object, ...]]    # 세 가짜가 함께 남기는 기록
    model_ids: Mapping[str, int]       # "m4", "other4" → 가짜의 모델 ID
    scene_ids: Mapping[str, UUID]      # "old", "s1", "s2", "s3", "s4", "t1", "t2" → 장면 ID
    segment_ids: Mapping[str, UUID]    # "a1", "a2", "b1" → 구간 ID

def normal_fakes(
    *,
    books: Sequence[BookToStore] | None = None,
    tracks: Sequence[TrackToStore] | None = None,
) -> NormalFakes: ...
```

- `books`와 `tracks`를 넘기지 않으면 `normal_state_books()`와 `normal_state_tracks()`를 쓴다. 넘기면 그 값으로 만든다(케이스가 한 곳을 바꾼 상태).
- 세 가짜는 같은 `calls` 목록과 같은 `model_ids`를 쓴다. 모델의 ID는 서로 다른 임의의 정수다. `store.models`에는 `m4`와 `other4`가 있다.
- `scene_ids`와 `segment_ids`는 장면과 구간의 `external_id`에서 가짜의 ID로 간다. `old`는 옛 버전의 장면이어서 `find_scenes`에는 나오지 않지만 ID는 있다. `external_id`가 책과 버전에 걸쳐 겹치면 `ValueError`를 올린다.
- 선곡 기록은 하나도 없는 상태로 돌려준다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_ports.py tests/support/test_recommendation.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `VectorSearch.search_segments`나 `SceneReader`의 메서드에 `user_id` 매개변수를 더해도, `app/adapters/pgvector.py`를 만들어도 초록이면 TC-6.3.14가 틀렸다.
- 가짜의 메서드 시그니처가 포트와 달라도(인자의 이름, 반환 타입) `scripts/check.sh`의 pyright가 통과하면 대입 확인이 틀렸다(`reader: SceneReader = FakeSceneReader()`의 꼴로 대입해야 pyright가 본다).
- `FakeVectorSearch`가 정해 둔 순서를 돌려주거나, 먼 것부터 돌려주거나, 유사도 자리에 거리를 담아도 초록이면 가짜의 테스트가 틀렸다. `s1`의 벡터와 `s2`의 벡터로 각각 찾아 순서와 값(오차 `1e-6`)을 모두 본다.
- `FakeVectorSearch`가 `k`를 넘겨 돌려줘도, 다른 모델의 벡터만 가진 구간을 돌려줘도, 유사도가 같은 구간의 순서가 넣은 순서여도 초록이면 틀렸다. `k`를 `1`, `2`, `10`으로 바꿔 보고, `other4`의 벡터만 가진 곡을 더해 보고, `[0, 0, 1, 0]`으로 찾아(세 구간 모두 `0.0`) 순서가 구간 ID의 순서인지 본다.
- `FakeSceneReader.find_scenes`가 옛 버전의 장면 `old`나 다른 책의 장면을 돌려줘도, `book_a` 1장의 범위로 옛 버전의 `(0, 199)`를 돌려줘도, 맞닿기만 한 장면을 겹친다고 봐도 초록이면 틀렸다. 범위 `(29, 30)`, `(30, 30)`, `(50, 59)`, `(49, 60)`, `(0, 99)`의 결과가 차례로 `s1`과 `s2`, `s2`, 없음, `s2`와 `s3`, `s1`과 `s2`와 `s3`인지 본다.
- `FakeSceneReader.get_scene_vector`가 모델을 가리지 않아 `(t1, m4)`에 `other4`의 벡터를 돌려줘도 초록이면 틀렸다.
- `FakeRecommendationStore.find_scene_id`가 사용자를 보지 않아도, `save_candidates`가 두 번의 호출에 같은 ID를 돌려줘도, 돌려준 ID의 수나 순서가 받은 후보와 달라도 초록이면 틀렸다.
- 세 가짜에 같은 `calls`를 넘겼는데 가짜마다 따로 기록해도 초록이면 틀렸다. 세 가짜를 번갈아 부른 뒤 한 목록의 순서를 본다.
- `normal_state_books()`의 `s2`에서 언급된 곡의 순서나 쌍이 testcase.md와 달라도(예: `Song B`에 쌍이 있음) 초록이면 틀렸다. 값을 testcase.md의 글자 그대로 견준다.
- `tests/support/recommendation.py`가 `ID1`, `ID2`의 값을 다시 적어도 초록이면 틀렸다. 그 파일의 내용을 읽어 `tests/support/streaming.py`의 `ID1`, `ID2`의 글자열이 들어 있지 않은지 본다(문자열은 값이 같으면 같은 객체일 수 있어 `is`로는 가려지지 않는다). `BOOK_A`, `BOOK_B`는 `tests/support/reading_progress.py`의 값과 같은지 본다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (세 포트의 메서드와 레코드의 필드, `tests/support/recommendation.py`의 상수와 `normal_state_books`, `normal_state_tracks`, 가짜 셋의 생성자 인자와 `calls`의 모양, `normal_fakes`와 `NormalFakes`의 필드, `tests/core/test_ports.py`에 더한 테스트를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/books/repository.py`, `app/music/repository.py`에 포트의 구현을 더하지 마라. 이유: 구현은 step 12와 13의 일이며, 포트 선언과 구현은 서로 다른 step이다.
- `app/recommendation/`에 파일을 만들지 마라. 이유: 모델과 저장소는 step 14가, 장면 선택과 `service`는 그 뒤의 step이 만든다.
- `app/adapters/pgvector.py`를 만들지 마라. 이유: 벡터 검색은 음악 저장소가 구현한다(ADR-070).
- `SceneReader`와 `VectorSearch`에 사용자 ID를 받는 인자를 넣지 마라. 이유: 싫어요한 구간을 빼는 일은 반응 기록 Epic이 포트를 고치며 넣는다.
- `BookReader`에 장면을 읽는 기능을 더하지 마라. 이유: 독자용 조회는 장면을 모른다(ADR-005, ADR-056). 장면은 `SceneReader`로만 읽는다.
- `app/core/ports.py`에 `spotify_track_id`라는 이름을 적지 마라. 이유: 이 이름은 등록표(`app/core/streaming.py`), `schemas` 파일, `models` 파일에만 적는다(ADR-075). 포트는 쌍(`StreamingTrackRef`)만 안다.
- `app/core/ports.py`에 검증이나 판정하는 코드를 넣지 마라. 이유: 선언만 두는 파일이어서 가드가 테스트 없이 통과시킨다.
- `tests/support/music.py`의 `FakeObjectStorage`와 `normal_tracks()`, `tests/support/books.py`의 도우미를 고치지 마라. 이유: 앞 Epic의 테스트가 그 값과 동작에 기댄다. 음원 저장소의 가짜를 넓히는 일은 위치 알림의 `service`를 만드는 step의 일이다.
- Spotify 트랙 ID를 지어내지 마라. 테스트와 도우미에는 `tests/support/streaming.py`의 `ID1`, `ID2`만 쓰고, 그 값을 다른 파일에 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68). 같은 값을 여러 곳에 적으면 한쪽만 바뀐다.
- 테스트에서 데이터베이스, R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 이 step의 테스트는 모두 `unit`이고, 검사는 자격 증명이 없는 CI에서 돈다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
