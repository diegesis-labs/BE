# Step 16: position-service-keep

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.4 전체("못 박을 것"의 판단의 순서, 범위의 검사, 재생 중인 후보의 장면에 관한 항목), S6.2 "못 박을 것"의 범위 위반 `400`을 만드는 함수에 관한 항목
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태"의 사용자, `book_a`, `book_b`), S6.4의 머리말, TC-6.4.14 ~ TC-6.4.18
- `docs/API.md` 2.3절, 4.7절 — `POST …/position`의 `404`와 `400`의 경우, "설명"의 `current_recommendation_id`에 관한 항목, "동작 순서"의 그림
- `docs/ADR.md` — **ADR-054**(없는 대상은 `404`), **ADR-070**(`service`가 기대는 포트), **ADR-072**("결정" 전체)
- `docs/DECISIONS.md` — **D-73**(끝난 지정 곡의 선곡 ID를 계속 보낸다)
- `app/recommendation/scene_choice.py`, `tests/recommendation/test_scene_choice.py` — step 15의 `choose_scene`
- `app/core/ports.py` — `SceneReader`, `ChapterScenes`, `SceneSpan`, `VectorSearch`, `RecommendationStore`, `ObjectStorage`, `StreamingTrackRef`(step 1, step 11이 선언했다)
- `app/core/errors.py` — `NOT_FOUND`, step 6이 만든 `FieldProblem`과 `range_validation_error`, 그리고 `tests/core/test_errors.py`에서 그 오류의 `detail`이 어떤 모양인지
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — step 11이 만든 `FakeSceneReader`, `FakeVectorSearch`, `FakeRecommendationStore`(`add_record`), "정상 상태"를 세 가짜에 담아 주는 `normal_fakes`와 `NormalFakes`(`scenes`, `search`, `store`, `calls`, `model_ids`, `scene_ids`, `segment_ids`), 상수 `BOOK_A`, `BOOK_B`, `M4`, `READER_ID`, `OTHER_ID`. **받는 인자와 호출을 기록하는 모양을 여기서 확인한다.**
- `tests/support/music.py` — `FakeObjectStorage`
- `app/books/service.py`, `tests/books/test_service.py` — 포트에만 기대는 `service`와 그 테스트의 본보기(step 8이 읽은 위치의 범위 검사를 `range_validation_error`로 낸 방식, import를 확인하는 테스트)
- `tests/admin/test_service.py`의 `share_calls` — 여러 가짜의 호출 순서를 한 목록에 남기는 방법

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

위치 알림의 `service`를 만든다. 이 step은 **검증의 순서, 범위 위반의 `detail`, 장면 선택, `keep`의 판단**까지 만든다. 새 후보 목록(`play`)을 조립하는 일은 다음 step(step 17)의 일이다. 경로와 응답 형식은 step 18의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다. import가 되도록 아래의 선언만 있고 `notify`의 몸통이 `raise NotImplementedError`인 구현 파일을 함께 둔다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(6-position): RED — 위치 알림의 검증과 keep 판단`으로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/recommendation/service.py` (새 파일)

아래의 선언은 이 step에서 **모두** 둔다. 다음 step은 생성자와 레코드의 모양을 바꾸지 않고 `play`의 자리만 채운다.

```python
@dataclass(frozen=True)
class PositionNotice:
    chapter_no: int
    first_sentence_idx: int
    last_sentence_idx: int
    current_recommendation_id: UUID | None

@dataclass(frozen=True)
class CandidateSegment:
    start_ms: int
    end_ms: int

@dataclass(frozen=True)
class Candidate:
    recommendation_id: UUID
    selection_reason: Literal["designated", "embedding"]
    track_id: str | None
    title: str
    artist: str | None
    refs: tuple[StreamingTrackRef, ...]      # 임베딩 후보는 빈 튜플
    audio_url: str | None
    audio_url_expires_at: datetime | None
    duration_ms: int | None
    segment: CandidateSegment | None
    license: str | None
    attribution: str | None
    liked: bool                              # 이 Epic에서는 언제나 False

@dataclass(frozen=True)
class Keep: ...

@dataclass(frozen=True)
class Play:
    candidates: tuple[Candidate, ...]

PositionResult = Keep | Play

class PositionService:
    def __init__(
        self,
        *,
        scenes: SceneReader,
        search: VectorSearch,
        store: RecommendationStore,
        storage: ObjectStorage,
        default_embedding_model: str,
        top_k: int,
    ) -> None: ...

    async def notify(self, book_id: str, user_id: UUID, notice: PositionNotice) -> PositionResult: ...
```

`notify`의 순서(API.md 4.7절의 그림). 형식의 검사(`400`)는 경로가 이미 끝낸 뒤다.

1. **책과 챕터.** `scenes.find_scenes(book_id, notice.chapter_no, notice.first_sentence_idx, notice.last_sentence_idx)`를 부른다. `None`이면 `NOT_FOUND`를 올린다.
2. **범위.** 돌려받은 `ChapterScenes`의 `first_sentence_idx`와 `last_sentence_idx`(그 챕터의 문장 범위)로 요청의 두 값을 검사한다. 어긋나면 `range_validation_error`로 만든 오류를 올린다.
3. **장면 선택.** `choose_scene(chapter.scenes, notice.first_sentence_idx, notice.last_sentence_idx)`를 부른다. `None`이면 `Keep()`을 돌려준다.
4. **재생 중인 후보의 장면.** `notice.current_recommendation_id`가 `None`이 아니면 `store.find_scene_id(notice.current_recommendation_id, user_id)`를 부른다. 돌려받은 장면 ID가 3번에서 고른 장면의 `id`와 같으면 `Keep()`을 돌려준다.
5. **`play`의 자리.** 그 밖의 경우(선곡 ID가 `None`, 기록이 없음, 다른 장면)는 새 후보 목록을 내는 자리다. **이 step에서는 `Play(candidates=())`를 돌려준다.** 이 자리에서 `store.find_embedding_model_id`, `scenes.get_scene_vector`, `search.search_segments`, `storage.sign_get_url`, `store.save_candidates`를 부르지 않는다. 다음 step(step 17)이 이 자리를 임베딩 모델 찾기, 지정 곡 후보, 벡터 검색, 서명, 저장, 로그로 채운다. 그 자리를 코드에서 찾기 쉽게 한 곳에(예: 장면과 사용자를 받는 비공개 메서드 하나에) 둔다.

못 박을 것:

- **검증의 순서는 책과 챕터(`404`)가 먼저, 범위(`400`)가 그다음이다.** `find_scenes`를 부르기 전에 요청의 값을 검사하지 않는다. 없는 책이나 없는 챕터에 뒤바뀐 범위나 범위 밖의 문장을 보낸 요청도 `NOT_FOUND`다. `chapter_no`가 `0`이든 음수이든 아주 큰 수이든 그대로 `find_scenes`에 넘기며, 없다는 판단은 저장소가 `None`으로 알린다(ADR-054, ADR-072).
- **범위의 검사와 `detail`.**
  - `first_sentence_idx`가 챕터의 범위(챕터의 첫 문장 인덱스 이상, 마지막 문장 인덱스 이하) 밖이면 `field`가 `first_sentence_idx`인 항목 하나를 낸다.
  - `last_sentence_idx`가 챕터의 범위 밖이면 `field`가 `last_sentence_idx`인 항목 하나를 낸다.
  - 두 값이 모두 범위 밖이면 항목은 둘이고, 순서는 `first_sentence_idx`, `last_sentence_idx`다.
  - 두 값이 **모두 범위 안인데** `first_sentence_idx`가 `last_sentence_idx`보다 크면 `field`가 `last_sentence_idx`인 항목 하나를 낸다. 어느 한 값이라도 범위 밖이면 순서가 뒤바뀌었다는 항목을 더하지 않는다.
  - 경계의 값은 받는다. 챕터의 첫 문장 인덱스와 마지막 문장 인덱스는 범위 안이고, 두 값이 같은 요청도 받는다.
  - 범위는 **그 챕터의** 범위다. 책 전체의 범위나 다른 챕터의 범위로 가리지 않는다.
  - 오류는 `app/core/errors.py`의 `range_validation_error(FieldProblem(field, reason), ...)`로만 만든다. 이 파일에서 `AppError`를 직접 만들거나 `detail`의 모양을 다시 적지 않는다. 읽은 위치의 저장과 같은 함수를 써야 응답의 모양이 형식 검사의 `400`과 같다(API.md 2.3절). `reason`은 어긋난 값과 챕터의 범위를 담은 한국어 문장이다.
- **`find_scenes`는 한 요청에 한 번만 부른다.** 챕터의 범위와 겹치는 장면을 한 번에 돌려받는다. 책 정보를 읽는 `BookReader`를 쓰지 않고, 이 `service`의 포트에 더하지 않는다(ADR-070).
- **겹치는 장면이 없으면 재생 중인 후보의 장면을 찾지 않는다.** `choose_scene`이 `None`을 돌려주면 `store`의 어느 기능도 부르지 않고 `Keep()`을 돌려준다. 빈 후보 목록의 `Play`를 돌려주지 않는다(ADR-072).
- **`keep`의 판단은 "재생 중인 후보의 장면이 방금 고른 장면과 같은가"다.** 재생 중인 후보의 장면이 화면에 걸쳐 있기만 한 것으로는 `keep`이 아니다. 고른 장면은 언제나 `choose_scene`의 결과다.
- **재생 중인 후보의 장면은 선곡 ID와 `user_id`를 함께 넘겨 찾는다.** 넘기는 사용자는 `notify`가 받은 `user_id`다. `find_scene_id`가 `None`을 돌려주면(없는 선곡 ID, 다른 사용자의 선곡 ID) `current_recommendation_id`가 `None`인 것과 똑같이 다루며, 오류를 올리지 않는다. 옛 버전의 장면을 가리키는 기록은 고른 장면과 ID가 다르므로 `keep`이 아니다.
- **`keep`을 돌려주는 요청은 `store.find_embedding_model_id`, `scenes.get_scene_vector`, `search.search_segments`, `storage.sign_get_url`, `store.save_candidates`를 부르지 않는다.**
- **`service`에 상태를 담아 두지 않는다.** 직전에 어느 장면의 곡을 냈는지를 기억하지 않는다. 판단에 쓰는 것은 요청과 선곡 기록뿐이다. `current_recommendation_id`가 `None`인 같은 요청을 두 번 받으면 두 번 모두 `play`의 자리로 간다.
- **포트의 기능마다 한 요청에 한 번까지만 부른다.** 이유: 위치 알림이 보내는 SQL 문장은 `keep`이면 두 개 이하여야 한다(E6 "못 박을 것").
- **의존 방향.** 이 파일이 import하는 것은 표준 라이브러리와 `app.core`, 그리고 같은 폴더의 순수 함수 모듈 `app.recommendation.scene_choice`뿐이다. SQLAlchemy, FastAPI, `app/books/`, `app/music/`, `app/adapters/`, `app/spotify/`, 이 폴더의 `repository`와 `models`를 import하지 않는다(ADR-070). 같은 폴더의 순수 로직을 `service`가 불러 쓰는 것은 `app/admin/service.py`가 같은 폴더의 검증 로직을 쓰는 것과 같은 구조다.
- **서비스의 이름을 모른다.** 이 파일의 코드, 주석, 독스트링에 `spotify`라는 글자를 적지 않는다(대소문자를 가리지 않는다). 지정 곡은 쌍(`StreamingTrackRef`)으로만 다룬다(ADR-075).
- **읽은 위치를 읽거나 쓰지 않는다.** `ReadingProgressStore`를 받지 않는다(ADR-072).
- 이 step에서는 로그를 남기지 않는다. 위치 알림의 로그는 다음 step이 `keep`과 `play`의 것을 함께 만든다.

### 테스트 — `tests/recommendation/test_service_keep.py` (새 파일)

`unit` 테스트다. step 11의 `normal_fakes()`가 "정상 상태"를 담아 돌려준 가짜 셋(`NormalFakes`의 `scenes`, `search`, `store`)과 `tests/support/music.py`의 `FakeObjectStorage`를 끼운다. `default_embedding_model`은 `m4`(`M4`), `top_k`는 `10`이다. 데이터베이스를 쓰지 않는다.

- **이름.** 책 ID는 `tests/support/recommendation.py`의 `BOOK_A`(`book-a`), `BOOK_B`(`book-b`)를 쓴다. testcase.md와 아래 케이스의 `book_a`, `book_b`는 책을 부르는 이름이고, `books.id`는 밑줄을 받지 않는다. 사용자 `reader`와 `other`는 `READER_ID`, `OTHER_ID`이고, 장면의 ID는 `NormalFakes.scene_ids`(`old`, `s1` ~ `s4`, `t1`, `t2`)에서 꺼낸다. 세 가짜가 받은 호출은 `NormalFakes.calls` 한 목록에 순서대로 남는다. 이 값과 도우미를 테스트 파일에서 다시 만들지 않는다.
- **재생 중인 후보의 선곡 ID는 가짜 저장소에 기록을 미리 심어 만든다.** `reader`가 `s1`에서 받은 기록, `reader`가 `s2`에서 받은 기록 둘(testcase.md가 말하는 지정 곡 기록과 임베딩 기록. `keep`의 판단은 기록의 장면만 보므로 둘 다 `s2`의 기록이다), `other`가 `s1`에서 받은 기록, `reader`가 옛 버전의 장면 `old`에서 받은 기록이 필요하다. 모두 `store.add_record(user_id=…, scene_id=…)`로 심고 돌려받은 선곡 ID를 쓴다. `add_record`는 포트의 기능이 아니어서 `calls`에 남지 않으므로(step 11이 정한 호출의 모양 여섯에 없다) `service`를 부른 뒤의 `calls`를 그대로 견줄 수 있다. 실제 가짜가 그 호출을 남기는 모양이면 `service`를 부르기 전의 길이를 기억해 그 뒤의 호출만 견준다. 가짜의 `save_candidates`를 테스트가 직접 불러 기록을 만들지 않는다.
- **`play`인 결과는 종류만 단언한다.** 이 step의 테스트는 `play`의 결과를 `isinstance(result, Play)`로만 확인하고, **`candidates`의 내용이나 길이, `play`인 요청에서 모델 찾기·벡터 검색·서명·저장이 불렸는지를 단언하지 않는다.** 이유: 다음 step이 그 자리를 채우면 후보가 생기고 그 기능들이 불리며, 그때 이 파일의 테스트는 고치지 않은 채 초록이어야 한다. "불리지 않았다"는 단언은 오류와 `keep`인 요청에만 적는다.
- **`keep`인 결과와 오류는 끝까지 단언한다.** 결과가 `Keep()`인지, 올라간 오류의 상태와 `code`, `detail`의 `field`가 차례로 무엇인지, 네 가짜가 받은 호출이 정확히 무엇인지를 본다. `detail`의 `reason`은 글자 그대로 견주지 않는다.

옮기는 케이스:

- **TC-6.4.14**
  - 없는 책에 범위 (10, 20), `book_a`의 챕터 `3`에 범위 (10, 20) → `NOT_FOUND`(상태 `404`).
  - 없는 책에 뒤바뀐 범위 (30, 20) → `NOT_FOUND`. 검증 오류가 아니다.
  - `book_a`의 1장(문장 0~99)에 범위 (30, 20) → 검증 오류(상태 `400`, `code`가 `VALIDATION_ERROR`)이고 `detail`의 `field`가 차례로 `["last_sentence_idx"]`다.
  - 1장에 (-1, 5) → `["first_sentence_idx"]`. 1장에 (90, 100) → `["last_sentence_idx"]`. 1장에 (100, 110) → `["first_sentence_idx", "last_sentence_idx"]`.
  - 위의 모든 경우에 `FakeRecommendationStore`, `FakeVectorSearch`, `FakeObjectStorage`가 한 번도 불리지 않았다.
  - 1장에 (0, 0), (99, 99), (0, 99) → 오류가 아니다. (0, 0)과 (99, 99)는 겹치는 장면이 없으므로 `Keep()`이고, (0, 99)는 `Play`다.
  - 규칙에서 따라 나오는 경우를 함께 둔다. 2장(문장 100~149)에 (90, 110) → `["first_sentence_idx"]`. 1장에 (120, 110)(둘 다 범위 밖이고 순서도 뒤바뀜) → 항목이 정확히 둘이다. 1장에 (100, 50)(첫 값만 범위 밖이고 순서도 뒤바뀜) → `["first_sentence_idx"]` 하나다. `book_a`의 챕터 `0`, `-1`, `9223372036854775808` → `NOT_FOUND`.
- **TC-6.4.15**: 1장에 범위 (50, 59)를 `current_recommendation_id`가 `None`인 경우와 `reader`가 `s1`에서 받은 선곡 ID인 경우로 넘긴다 → 두 경우 모두 `Keep()`이다. `FakeRecommendationStore`의 세 기능(`find_embedding_model_id`, `save_candidates`, `find_scene_id`), `FakeVectorSearch`, `FakeObjectStorage`가 한 번도 불리지 않았다.
- **TC-6.4.16**: `reader`가 `s2`에서 받은 선곡 ID를 `current_recommendation_id`로 두고 범위 (30, 40), (45, 55), (20, 32)를 넘긴다. 지정 곡 기록의 ID와 임베딩 기록의 ID로 각각 한다 → 여섯 경우 모두 `Keep()`이다. 가짜 저장소가 받은 호출은 `find_scene_id` 하나뿐이고(받은 선곡 ID와 사용자가 넘긴 값이다), `find_embedding_model_id`와 `save_candidates`가 불리지 않았으며, `FakeSceneReader`의 `get_scene_vector`, `FakeVectorSearch`, `FakeObjectStorage`가 불리지 않았다. 범위 (20, 32)에는 `s1`의 문장 10개와 `s2`의 문장 3개가 걸치며, 이 전제를 테스트에 적어 둔다.
- **TC-6.4.17**(이 step의 범위): 1장에 범위 (10, 20)을 `current_recommendation_id`가 `None`인 채로 같은 `service` 객체에 두 번 넘긴다 → 두 번 모두 `Play`이고, `find_scene_id`가 불리지 않았다. "두 번 모두 저장이 불리고 두 응답의 선곡 ID가 서로 다르다"는 단언은 다음 step이 더한다.
- **TC-6.4.18**(이 step의 범위): 범위 (10, 20)에 `current_recommendation_id`를 바꿔 가며 넘긴다. `reader`가 `s2`에서 받은 ID, 가짜 저장소에 없는 UUID, `other`가 `s1`에서 받은 ID, `reader`가 옛 버전의 장면 `old`에서 받은 ID다 → 네 경우 모두 `Play`이고 오류가 없다. 범위 (20, 32)에 `reader`가 `s1`에서 받은 ID를 넘겨도 `Play`다. 다섯 경우 모두 가짜 저장소가 `find_scene_id`에서 받은 사용자는 `reader`이고, 받은 선곡 ID는 넘긴 값이다. "앞의 네 경우의 후보가 같다", "범위 (20, 32)의 후보가 `s2`의 다섯이다", "없는 UUID와 `other`의 ID에 대한 응답이 선곡 ID를 빼면 같다"는 단언은 다음 step이 더한다.
- **이 파일의 import와 내용**: `app/recommendation/service.py`가 import하는 것이 표준 라이브러리, `app.core`, `app.recommendation.scene_choice`뿐이고, 파일의 내용에 `spotify`라는 글자가 없다(소문자로 바꿔 찾는다). 다음 step이 TC-6.4.27로 같은 것을 다시 확인한다.

## Acceptance Criteria

```bash
uv run pytest tests/recommendation/test_service_keep.py -v
git log --oneline | grep "test(6-position): RED — 위치 알림의 검증과 keep 판단"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 범위를 책보다 먼저 검사해 없는 책의 (30, 20)에 검증 오류를 내도 초록이면 TC-6.4.14가 틀렸다.
- 책 전체의 범위(`book_a`는 문장 0~149)로 가려 1장의 (100, 110)이나 (90, 100)을 받아도 초록이면 TC-6.4.14가 틀렸다. 1장의 범위로 2장의 (90, 110)을 가려 두 항목을 내도 틀렸다.
- 경계의 값을 거부해도(`<=` 대신 `<`) 초록이면 TC-6.4.14가 틀렸다((0, 0), (99, 99), (0, 99)).
- 뒤바뀐 범위 (30, 20)에 `first_sentence_idx`의 항목을 내거나 두 항목을 내도 초록이면 TC-6.4.14가 틀렸다(`field`의 목록을 통째로 견준다).
- (100, 110)에 항목을 하나만 내거나 순서를 `last_sentence_idx`, `first_sentence_idx`로 내도 초록이면 TC-6.4.14가 틀렸다.
- (120, 110)에 순서가 뒤바뀌었다는 항목까지 더해 셋을 내도 초록이면 틀렸다.
- 검증 오류를 `range_validation_error`가 아닌 다른 모양으로 만들어도 초록이면 틀렸다(상태 `400`, `code` `VALIDATION_ERROR`, `detail`의 항목의 모양을 step 6의 테스트가 본 것과 같게 견준다).
- 오류를 올리기 전에 `store`, `search`, `storage`를 불러도 초록이면 TC-6.4.14가 틀렸다.
- 겹치는 장면이 없을 때 `Play(candidates=())`를 돌려줘도 초록이면 TC-6.4.15가 틀렸다(결과가 `Keep()`과 같은지 본다).
- 겹치는 장면이 없는데 `find_scene_id`를 불러도 초록이면 TC-6.4.15가 틀렸다(가짜 저장소의 호출 기록이 비어 있다).
- 장면이 같은데 `Play`를 돌려줘도 초록이면 TC-6.4.16이 틀렸다.
- `choose_scene`을 거치지 않고 화면에 문장이 더 많이 걸친 `s1`을 고른 장면으로 삼아도 초록이면 TC-6.4.16이 틀렸다(범위 (20, 32)에 `s2`의 선곡 ID를 넘기면 `Keep()`이어야 하고, TC-6.4.18에서 `s1`의 선곡 ID를 넘기면 `Play`여야 한다).
- 재생 중인 후보의 장면이 화면에 걸쳐 있기만 하면 `keep`을 내도 초록이면 TC-6.4.18이 틀렸다(범위 (20, 32)에 `s1`의 선곡 ID).
- `find_scene_id`에 사용자를 넘기지 않거나 다른 값을 넘겨도 초록이면 TC-6.4.18이 틀렸다(가짜가 받은 사용자를 견준다). `other`의 선곡 ID로 `Keep()`이 나와도 틀렸다.
- 없는 선곡 ID에 오류를 올려도, 옛 버전의 장면 `old`의 기록으로 `Keep()`을 내도 초록이면 TC-6.4.18이 틀렸다.
- 직전의 요청을 `service` 객체에 기억해 `None`인 둘째 요청에 `Keep()`을 내도 초록이면 TC-6.4.17이 틀렸다(같은 객체로 두 번 부른다).
- `keep`을 돌려주기 전에 임베딩 모델을 찾거나 장면의 벡터를 읽어도 초록이면 TC-6.4.16이 틀렸다. 이 단언은 다음 step이 `play`를 채운 뒤에 뜻을 가지므로, 지금 초록이라는 것만으로 넘어가지 말고 가짜가 받은 호출의 목록을 통째로 견주게 적는다.
- 테스트가 `play`인 결과의 `candidates`가 비어 있다고 단언하면 이 step은 끝난 것이 아니다. 다음 step이 그 테스트를 고쳐야 하게 된다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`PositionService`의 생성자 인자와 레코드의 이름, `play`의 자리가 코드의 어디인지(메서드 이름), 테스트 파일의 이름과 `service`와 가짜를 만드는 도우미의 이름, 가짜 저장소에 기록을 미리 넣은 방법, TC-6.4.17과 TC-6.4.18에서 다음 step에 남긴 단언, `tests/support/recommendation.py`를 넓혔으면 그 내용을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `play`의 자리에서 임베딩 모델 찾기, 지정 곡 후보의 조립, 벡터 검색, 서명, 선곡 기록의 저장, 로그를 만들지 마라. 이유: 다음 step의 일이며, 지정 곡 후보의 조립은 순수 로직이라 그 step이 RED 커밋을 따로 남겨야 한다.
- 경로(`app/recommendation/router.py`), 응답 형식(`schemas.py`), `app/main.py`를 이 step에서 만들거나 고치지 마라. 이유: step 18의 일이다. 이 step의 `service`는 아직 어느 경로에도 이어지지 않는다.
- `service`에서 `sqlalchemy`, `fastapi`, `app.books`, `app.music`, `app.adapters`, `app.spotify`, `app.recommendation.repository`를 import하지 마라. 이유: `service`는 포트에만 기대며, 가짜 포트로 데이터베이스 없이 시험한다(ADR-070).
- 책과 챕터를 찾으려고 `BookReader`의 책 정보 조회나 새 포트를 쓰지 마라. 이유: `SceneReader.find_scenes`가 챕터의 범위와 겹치는 장면을 한 번에 돌려주며, 조회를 더하면 `keep`의 SQL 문장이 두 개를 넘는다.
- 요청의 정수에 "1 이상" 같은 범위 제약을 `service`에 더해 없는 챕터를 검증 오류로 끝내지 마라. 이유: 없는 챕터는 `404`다(ADR-054).
- 범위 위반의 오류를 이 파일에서 직접 조립하지 마라. 이유: 그 `400`을 만드는 함수는 `app/core/errors.py`에 하나만 둔다(E6 S6.2 "못 박을 것").
- 다른 사용자의 선곡 ID와 없는 선곡 ID를 구별해 다르게 응답하지 마라. 이유: 그 기록이 있는지를 응답으로 알 수 있게 된다(ADR-072).
- 직전에 낸 장면이나 후보를 `service`나 모듈의 변수에 담아 두지 마라. 이유: 판단에 필요한 것은 요청과 선곡 기록에 모두 있고, 서버는 여러 프로세스로 돌 수 있다.
- 이 파일에 `spotify`라는 글자를 적지 마라(주석과 독스트링도 같다). 이유: 가운데의 코드는 서비스의 이름을 모른다(ADR-075).
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 `tests/support/streaming.py`의 `ID1`과 `ID2`만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: `detail`의 `field` 목록을 통째로 견주던 것을 "들어 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
