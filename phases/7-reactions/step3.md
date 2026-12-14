# Step 3: reaction-target-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "못 박을 것 (Epic 전역)"(다른 사용자의 선곡 기록, `spotify_track_id`를 적는 곳, 의존 방향), S7.2의 T7.2.2와 "못 박을 것"(대상은 뽑힌 이유로 정해진다, 형식에 맞지 않는 저장값, 선곡 ID와 사용자를 함께 조건으로, 저장소는 커밋하지 않는다, `RecommendationRepository`는 세 테이블을 읽거나 쓰지 않는다, 앞 Epic의 `RecommendationStore`는 바꾸지 않는다)
- `docs/backlog/epic-7/testcase.md` — 문서 머리의 "정상 상태"(선곡 기록 셋의 목록과 순서)와 "대상(`rX`)"의 뜻, TC-7.2.1, TC-7.2.8
- `docs/API.md` 4.8절 — "대상"의 표, 404의 조건
- `docs/ADR.md` — **ADR-078**("대상을 찾는 곳", "지정 곡의 쌍", "형식에 맞지 않는 저장값"), **ADR-075**(등록표와 선곡 기록의 서비스 열), **ADR-077**, **ADR-071**
- `app/core/ports.py` — step 2가 선언한 `ReactionTarget`, `ReactionTargetReader`와 그 독스트링의 약속
- `app/core/streaming.py` — `streaming_fields`, `read_refs`(형식에 맞지 않는 값은 `invalid_fields`로 가고 쌍을 만들지 않는다)와 모듈 독스트링의 약속(표의 변수를 직접 가져가지 않는다)
- `app/recommendation/repository.py` — **전체를 읽는다.** 머리말, `find_scene_id`(선곡 ID와 사용자를 함께 조건으로 찾는 방식), `_columns_of`(쌍을 열로 옮길 때 등록표만 쓰는 방식)
- `app/recommendation/models.py` — `RecommendationModel`의 열
- `app/books/repository.py`의 `_mentioned_tracks_from_json` — 저장된 값을 `read_refs(...).refs`로 읽고 `invalid_fields`를 보지 않는 선례
- `tests/recommendation/test_repository.py` — **전체를 읽는다.** 저장소를 실제 데이터베이스로 시험하는 방식, 문장을 세는 방식(`recorded_statements`, `locks_rows`), 등록표를 따르는지 보는 방식(`add_fake_service`, `monkeypatch.context()`), import와 글자를 보는 테스트
- `tests/support/playback.py`, `tests/support/test_playback.py` — step 2가 만든 상수(`RECORD_NAMES`)와 가짜
- `tests/support/recommendation.py` — `save_normal_books`, `save_normal_tracks`, `add_normal_users`, `StoredBooks`, `StoredTracks`, `store_normal_books`(동기 함수로 감싸는 방식), `M4`
- `tests/support/statements.py`, `tests/support/streaming.py`(`ID1`, `ID2`, `add_fake_service`, `fake_ref`), `tests/support/imports.py`
- `tests/core/test_ports.py` — `test_recommendation_repository_satisfies_recommendation_store_port`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

선곡 기록의 저장소 `RecommendationRepository`에 `ReactionTargetReader`의 기능 `find_reaction_target`을 구현한다. 그리고 뒤의 step의 통합 테스트가 쓸 "정상 상태"의 선곡 기록을 실제 데이터베이스에 만드는 도우미를 더한다. 반응과 상태의 저장소, `service`, 경로는 뒤의 step이 만든다.

이 step의 테스트는 통합 테스트다(`@pytest.mark.integration`). testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 도우미의 테스트와 저장소의 테스트를 먼저 쓴다. 그다음 도우미를 만든다(도우미는 `app/`의 파일이 아니며, 저장소의 테스트가 쓸 상태를 만든다). import가 되도록 `find_reaction_target`은 시그니처만 있고 몸통이 `raise NotImplementedError`인 채로 둔다.
2. 테스트를 돌려 저장소의 테스트가 **기대한 이유로**(`NotImplementedError`나 단언의 실패) 실패하고, 도우미의 테스트는 통과하는 것을 눈으로 확인한다.
3. 그 상태를 `test(7-reactions): RED — 선곡 기록에서 반응의 대상 찾기`로 커밋한다. 이 커밋에는 `find_reaction_target`의 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### 저장소 — `app/recommendation/repository.py`

```python
class RecommendationRepository:   # RecommendationStore와 ReactionTargetReader를 구조적으로 만족한다
    async def find_reaction_target(
        self, recommendation_id: UUID, user_id: UUID
    ) -> ReactionTarget | None: ...
```

시그니처는 포트 그대로다. 못 박을 것:

- **SQL 한 문장이다.** `recommendations`에서 `id`가 받은 선곡 ID이고 **`user_id`가 받은 사용자인** 행의 `track_id`, `segment_id`, 서비스의 열을 읽는다. 그런 행이 없으면 `None`이다. 없는 선곡 ID와 다른 사용자의 선곡 ID는 둘 다 `None`이며 구별되지 않는다. 조건에서 사용자를 빼지 않는다. 행을 잠그지 않는다.
- **서비스의 열은 등록표로 읽는다.** 읽을 열은 `streaming_fields()`가 돌려준 필드 이름마다 `RecommendationModel.__table__.c[<필드>]`로 고른다. 읽은 값은 `{필드: 값}`의 사전으로 모아 `read_refs(...)`에 넘기고, 그 `refs`를 대상의 `refs`로 담는다. 서비스의 이름이나 필드 이름을 이 파일에 적지 않는다(기존 머리말의 약속과 TC-6.1.13).
- **`invalid_fields`는 보지 않는다.** 형식에 맞지 않는 저장값은 쌍이 없는 것으로 읽고 예외를 올리지 않는다(ADR-078). `app/books/repository.py`의 `_mentioned_tracks_from_json`과 같은 방식이다. 이 경우 지정 곡의 기록이면 곡, 구간, 쌍이 모두 없는 대상이 된다. `None`(기록 없음)으로 바꾸지 않는다.
- **표의 필드 가운데 이 테이블에 열이 없는 것을 조용히 빼지 않는다.** 등록표에 줄을 더하면서 열을 더하지 않았다면 읽기가 예외로 실패해야 한다. 저장(`save_candidates`)이 실패하는 것과 같은 약속이다(ADR-075). 열을 `__table__.c`에서 이름으로 찾으면 그렇게 된다.
- **대상의 모양은 저장된 열 그대로다.** `track_id`와 `segment_id`는 저장된 값이고, 뽑힌 이유(`selection_reason`)를 보고 값을 지우거나 채우지 않는다. 테이블의 `CHECK`가 임베딩의 행에는 곡과 구간만, 지정 곡의 행에는 서비스의 열만 있게 지킨다.
- **이 저장소는 `playback_events`, `likes`, `dislikes`를 읽거나 쓰지 않는다**(ADR-078). `app/playback/`을 import하지 않는다.
- **앞 Epic의 세 기능(`find_embedding_model_id`, `save_candidates`, `find_scene_id`)과 그 동작을 바꾸지 않는다.**
- 공개 메서드는 앞의 셋과 이것을 더한 넷뿐이다.
- 모듈 독스트링과 클래스 독스트링을 이 뒤의 사실로 고친다. `ReactionTargetReader`도 만족하며, 그 기능이 지키는 것(위의 항목)을 적는다.
- import는 지금의 것에 `app.core.ports`의 `ReactionTarget`과 `app.core.streaming`의 `read_refs`, `streaming_fields`를 더하는 만큼이다.

### 테스트 도우미 — `tests/support/playback.py`에 더할 것

```python
@dataclass(frozen=True)
class StoredReactions:
    books: StoredBooks
    tracks: StoredTracks
    recommendation_ids: Mapping[str, UUID]   # "rd1" … "ro1" → recommendations.id

async def save_normal_reactions(
    session_factory: async_sessionmaker[AsyncSession],
) -> StoredReactions: ...

def store_normal_reactions(url: str) -> StoredReactions: ...   # 앱과 다른 엔진으로 부르는 동기 함수
```

- testcase.md 머리의 "정상 상태"를 실제 데이터베이스에 만든다. 모델, 책, 곡, 사용자는 `save_normal_books`, `save_normal_tracks`, `add_normal_users`로 만든다. 같은 값을 이 파일에서 다시 만들지 않는다.
- 선곡 기록 셋은 **실제 저장소의 `RecommendationRepository.save_candidates`로** 목록마다 한 번씩 넣고 커밋한다. SQL로 직접 넣지 않는다. 저장된 행의 모양이 위치 알림이 남기는 것과 같아야 대상 찾기의 테스트가 뜻이 있다.
  - `reader`, 장면 `s2`, `m4`: 후보를 순서대로 `DesignatedCandidate((spotify, ID1))`, `DesignatedCandidate((spotify, ID2))`, `EmbeddingCandidate("track_b", b1, 1.0)`, `EmbeddingCandidate("track_a", a2, 0.8)`, `EmbeddingCandidate("track_a", a1, 0.0)`. 돌려받은 선곡 ID가 차례로 `rd1`, `rd2`, `rb1`, `ra2`, `ra1`이다.
  - `reader`, 장면 `t1`, `m4`: `DesignatedCandidate((spotify, ID1))` 하나. `rd1x`다.
  - `other`, 장면 `s1`, `m4`: `EmbeddingCandidate("track_a", a1, 1.0)` 하나. `ro1`이다.
- 장면의 ID는 `StoredBooks.scene_ids`, 구간의 ID는 `StoredTracks.segment_ids`, 모델의 ID는 `model_ids`에서 꺼낸다. `recommendation_ids`의 키는 `RECORD_NAMES`와 같다.
- `playback_events`, `likes`, `dislikes`에는 아무것도 넣지 않는다.
- `store_normal_reactions`는 `store_normal_books`와 같이 새 엔진을 만들어 부르고 엔진을 닫는다. TestClient로 경로를 부르는 테스트가 쓴다.
- 도우미의 약속은 `tests/support/test_playback.py`에 더해 확인한다(`@pytest.mark.integration`). `recommendations`에 일곱 행이 있고, 이름마다 사용자, 장면, `selection_reason`, 곡, 구간, 유사도, 서비스 열이 위와 같은지, 세 목록이 서로 다른 `candidate_list_id`인지를 SQL로 읽어 본다.

### 테스트 — `tests/recommendation/test_repository_reaction_target.py` (새 파일, `integration`)

`RecommendationRepository(session)`을 `db_session_factory`의 세션으로 만들어 부른다. "정상 상태"는 `save_normal_reactions`로 만들어 커밋해 둔다. 곡 ID는 `tests/support/streaming.py`의 `ID1`, `ID2`를 쓴다.

- **TC-7.2.1.** (`rb1`, `reader`), (`rd1`, `reader`), (`rd2`, `reader`), (`ro1`, `reader`), (`rb1`, `other`), (없는 UUID, `reader`)를 찾는다.
  - `rb1`은 `ReactionTarget(track_id="track_b", segment_id=<b1의 ID>, refs=())`다. `rd1`은 `ReactionTarget(None, None, (StreamingTrackRef("spotify", ID1),))`이고 `rd2`는 `ID2`의 같은 꼴이다. 대상을 통째로 견준다.
  - 나머지 셋은 모두 `None`이다. 없는 UUID는 `uuid.uuid5` 같은 고정한 값을 쓴다.
  - 찾기는 호출마다 SQL 한 문장이고, `SELECT`이며 행을 잠그지 않는다(`recorded_statements`, `locks_rows`). 그 문장에 `playback_events`, `likes`, `dislikes`가 없다.
- **TC-7.2.1 — 형식에 맞지 않는 저장값.** SQL로 `rd2`의 서비스 열을 `abc`로 바꾸고 커밋한 뒤 (`rd2`, `reader`)를 찾는다. 결과는 `None`이 아니라 `ReactionTarget(None, None, ())`이고 예외가 없다. 문장은 한 문장이다. 서비스 열의 이름은 테스트에 적지 않고 `streaming_fields()`에서 읽는다(지금은 하나다. 하나가 아니면 테스트가 그 사실을 알리고 실패한다).
- **등록표를 따른다.** `with monkeypatch.context() as scoped:` 안에서 `add_fake_service(scoped)`로 표에 가짜 서비스를 더한 채 (`rd1`, `reader`)를 찾으면 예외가 나고, 예외의 문구에 `fake_track_id`가 있다(이 테이블에 그 열이 없다). 블록을 나와 표가 되돌려진 뒤 다시 찾으면 `rd1`의 대상이다. `monkeypatch.undo()`는 쓰지 않는다.
- **앞 Epic의 기능은 그대로다.** 이 파일에서 `find_scene_id`와 `save_candidates`를 다시 시험하지 않는다. 그 테스트(`tests/recommendation/test_repository.py`)가 고치지 않은 채 통과해야 한다.
- **import와 글자.** `imported_modules`로 `app/recommendation/repository.py`의 import를 본다. `app`으로 시작하는 이름이 모두 `app.core.`이나 `app.recommendation.models`로 시작하고, `app.playback`으로 시작하는 이름이 없다. 파일의 내용에 `spotify`라는 글자가 없다. 세 테이블(`playback_events`, `likes`, `dislikes`)을 다루지 않는다는 것은 파일의 글자가 아니라 위의 TC-7.2.1이 기록한 문장으로 본다. 독스트링에는 그 약속을 테이블 이름으로 적어도 된다. `RecommendationRepository`의 공개 메서드가 `RecommendationStore`와 `ReactionTargetReader`의 메서드를 합친 넷과 같다. 기존 `tests/recommendation/test_repository.py`의 `test_repository_has_only_the_three_functions_of_the_port`는 이 step에서 빨개진다. 그 테스트의 마지막 단언(`public_methods(RecommendationRepository) == port_methods`)만 `RecommendationStore`와 `ReactionTargetReader`의 메서드를 합친 것과 견주게 고친다. `RecommendationStore`의 세 이름을 고정한 단언은 그대로 둔다. Epic 문서의 "고쳐도 되는 앞 Epic의 테스트" 목록에 이 테스트가 이 범위로 올라 있다. 그 밖의 단언은 고치지 않는다.

### `tests/core/test_ports.py`에 더할 것

- `RecommendationRepository`가 `ReactionTargetReader`를 만족한다(타입을 적은 대입). `find_reaction_target`이 코루틴 함수다. 기존의 `test_recommendation_repository_satisfies_recommendation_store_port`는 고치지 않는다.

## Acceptance Criteria

```bash
git log --oneline | grep "test(7-reactions): RED — 선곡 기록에서 반응의 대상 찾기"
uv run pytest tests/recommendation/test_repository_reaction_target.py tests/support/test_playback.py tests/core/test_ports.py -v
uv run pytest tests/recommendation tests/core/test_streaming.py tests/core/test_security.py -v   # 앞 Epic의 선곡 기록과 등록표의 테스트가 고치지 않은 채 통과하는지
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 사용자를 조건에 넣지 않아 `ro1`을 `reader`에게 돌려줘도, `rb1`을 `other`에게 돌려줘도 초록이면 TC-7.2.1이 틀렸다.
- 지정 곡의 대상에 곡이나 구간을 채워도, 임베딩의 대상에 쌍을 채워도(서비스 열이 `NULL`인데 빈 문자열의 쌍을 만듦) 초록이면 TC-7.2.1이 틀렸다(대상을 통째로 견준다).
- 형식에 맞지 않는 저장값으로 쌍을 만들어도(`StreamingTrackRef("spotify", "abc")`), 그 값에서 예외를 올려도, 그 기록을 `None`으로 돌려줘도 초록이면 TC-7.2.1이 틀렸다.
- 서비스의 열을 이름으로 직접 적어 읽어도(등록표를 거치지 않음), 표의 필드 가운데 열이 없는 것을 걸러 가짜 서비스를 조용히 넘겨도 초록이면 "등록표를 따른다"의 테스트가 틀렸다. `app/recommendation/repository.py`에 `spotify_track_id`를 주석으로라도 적었는데 초록이면 TC-6.1.13이 틀렸다. 그 테스트를 고치지 말고 `blocked`로 멈춘다.
- 선곡 기록과 함께 `likes`나 `dislikes`를 읽어도 초록이면 문장의 테스트가 틀렸다(문장의 글자에 두 테이블의 이름이 없어야 한다).
- 찾기가 두 문장(예: 기록이 있는지 먼저 읽고 다시 읽음)이어도, 행을 잠가도(`FOR UPDATE`) 초록이면 TC-7.2.1이 틀렸다.
- 도우미가 선곡 기록을 SQL로 직접 넣어도, 목록의 순서나 유사도가 testcase.md와 달라도 초록이면 도우미의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`find_reaction_target`이 보내는 문장의 모양과 서비스 열을 읽는 방법, 형식에 맞지 않는 저장값의 결과, `tests/support/playback.py`에 더한 `StoredReactions`, `save_normal_reactions`, `store_normal_reactions`, 새 테스트 파일의 이름, 고친 기존 단언이 있으면 그 내용을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/playback/`에 파일을 만들지 마라. `app/recommendation/service.py`, `router.py`, `schemas.py`, `models.py`를 고치지 마라. 이유: 반응과 상태의 저장소는 step 4, `service`와 경로는 그 뒤의 step의 일이며, 한 step은 한 층만 다룬다.
- `find_reaction_target`의 조건에서 사용자를 빼거나, 사용자 없이 선곡 ID만으로 찾는 기능을 더하지 마라. 이유: 다른 사용자의 선곡 ID는 없는 것과 구별되지 않아야 한다(ADR-077).
- `app/recommendation/repository.py`에 `spotify_track_id`나 서비스의 이름을 적지 마라(주석과 독스트링도). 등록표의 변수 `STREAMING_SERVICES`를 직접 가져오거나 표에서 만든 값을 모듈의 변수에 담아 두지 마라. 이유: 필드 이름은 등록표, `schemas` 파일, `models` 파일에만 적고, 표는 부를 때마다 읽는다(ADR-075).
- 형식에 맞지 않는 저장값을 예외로 바꾸거나 `None`으로 돌려주지 마라. 이유: 그 기록의 반응을 평가 자료로 남기기로 했다(ADR-078).
- `RecommendationRepository`가 `playback_events`, `likes`, `dislikes`를 읽거나 쓰게 하지 마라. `app/playback/`을 import하지 마라. 이유: 상태 테이블은 `app/playback/`의 저장소만 다룬다(ADR-078).
- 저장소에서 `commit()`이나 `rollback()`을 부르지 마라. 이유: 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다.
- `app/core/ports.py`를 고치지 마라. 이유: 포트는 step 2가 선언했고, 뒤의 step의 가짜와 `service`가 그 선언에 맞춰져 있다. 선언이 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- `tests/recommendation/test_repository.py`의 단언은 위에 적은 `test_repository_has_only_the_three_functions_of_the_port`의 마지막 단언 하나 말고는 고치지 마라. `tests/support/recommendation.py`를 고치지 마라. 이유: 앞 Epic의 테스트는 그 Epic의 계약을 지키는 장치다.
- `docs/` 아래의 문서와 `README.md`를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- Spotify 트랙 ID를 지어내지 마라. 테스트에는 `ID1`, `ID2`만 쓰고 그 값을 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
