# Step 4: playback-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "못 박을 것 (Epic 전역)"(`playback_events`는 넣기만, 멱등한 상태 변경, 한 트랜잭션, 후보를 고르는 데 쓰지 않음, 문장의 수, 서비스 이름, 의존 방향), S7.2의 T7.2.3과 "못 박을 것"
- `docs/backlog/epic-7/testcase.md` — 문서 머리의 "정상 상태"와 "대상(`rX`)"의 뜻, TC-7.2.2~TC-7.2.7, TC-7.2.8, TC-7.2.9
- `docs/API.md` 4.7절 — `track`의 `liked`, `disliked` 표(상태를 무엇과 견주는지), 4.8절 — 반응이 세 테이블에 반영되는 표와 "대상"의 표
- `docs/ADR.md` — **ADR-077**(멱등한 상태 변경, `playback_events`는 넣기만), **ADR-078**(포트를 구현하는 곳, 문장의 수, 빈 대상), **ADR-075**(쌍), **ADR-072**(트랜잭션의 끝), **ADR-022**(구간)
- `app/core/ports.py` — step 2가 선언한 `ReactionType`, `ReactionTarget`, `ReactionStore`, `ReactionStates`, `ReactionStateReader`와 그 독스트링의 약속, `StreamingTrackRef`(필드 `service`, `track_id`)
- `app/playback/models.py` — step 0이 만든 `PlaybackEventModel`, `LikeModel`, `DislikeModel`과 그 제약
- `app/recommendation/repository.py` — 저장소의 머리말이 지키는 것을 적는 방식, 문장 하나로 여러 행을 넣는 방식, `get_recommendation_repository`(의존성 함수의 꼴)
- `app/core/database.py` — `DbSession`, `get_db_session`(트랜잭션의 경계)
- `tests/recommendation/test_repository.py` — 저장소를 실제 데이터베이스로 시험하고 문장과 커밋을 세는 방식
- `tests/recommendation/test_repository_reaction_target.py` — step 3이 "정상 상태"를 만들어 쓰는 방식
- `tests/support/playback.py` — `StoredReactions`, `save_normal_reactions`(step 3), 가짜 셋과 `RECORD_NAMES`(step 2)
- `tests/support/statements.py` — `recorded_statements`, `recorded_commits`, `locks_rows`
- `tests/support/streaming.py` — `ID1`, `ID2`
- `tests/support/imports.py` — `imported_modules`
- `tests/core/test_ports.py` — 저장소가 포트를 만족하는지 보는 테스트(`test_recommendation_repository_satisfies_recommendation_store_port`와 step 3이 더한 것)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

반응과 상태의 저장소 `PlaybackRepository`와 그 의존성 함수 `get_playback_repository`를 만든다. `ReactionStore`(반응 기록 `service`가 쓴다)와 `ReactionStateReader`(위치 알림 `service`가 쓴다)를 구조적으로 만족한다. `service`와 경로는 뒤의 step이 만든다.

이 step의 테스트는 통합 테스트다(`@pytest.mark.integration`). testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. `tests/playback/test_repository.py`를 먼저 쓴다. import가 되도록 `app/playback/repository.py`에 클래스와 메서드의 시그니처만 두고 몸통은 `raise NotImplementedError`로 둔다. `get_playback_repository`는 저장소를 만들어 돌려주기만 하면 되므로 이때 함께 만들어도 된다.
2. 테스트를 돌려 저장소의 테스트가 **기대한 이유로**(`NotImplementedError`나 단언의 실패) 실패하는 것을 눈으로 확인한다.
3. 그 상태를 `test(7-reactions): RED — 반응과 좋아요, 싫어요의 저장소`로 커밋한다. 이 커밋에는 메서드의 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### 저장소 — `app/playback/repository.py` (새 파일)

```python
class PlaybackRepository:   # ReactionStore와 ReactionStateReader를 구조적으로 만족한다
    def __init__(self, session: AsyncSession) -> None: ...

    async def add_event(
        self, recommendation_id: UUID, reaction_type: ReactionType, position_ms: int
    ) -> None: ...
    async def add_like(self, user_id: UUID, target: ReactionTarget) -> None: ...
    async def remove_like(self, user_id: UUID, target: ReactionTarget) -> None: ...
    async def add_dislike(self, user_id: UUID, target: ReactionTarget) -> None: ...
    async def remove_dislike(self, user_id: UUID, target: ReactionTarget) -> None: ...

    async def find_reaction_states(
        self,
        user_id: UUID,
        *,
        track_ids: Sequence[str],
        segment_ids: Sequence[UUID],
        refs: Sequence[StreamingTrackRef],
    ) -> ReactionStates: ...

def get_playback_repository(session: DbSession) -> PlaybackRepository: ...
```

시그니처는 포트 그대로다. 공개 메서드는 이 여섯뿐이다. 못 박을 것:

- **커밋하지 않는다.** `commit`, `rollback`, `begin`을 부르지 않는다. 트랜잭션의 경계는 `get_db_session`이 정한다. 반응의 행과 상태의 변경이 함께 저장되거나 함께 저장되지 않아야 하기 때문이다(ADR-072, ADR-078).
- **`add_event`는 `INSERT` 한 문장이다.** 받은 선곡 ID, 종류, 위치를 그대로 넣는다. `id`와 `created_at`은 데이터베이스가 채운다. 선곡 기록이 있는지 먼저 읽지 않는다(대상을 찾은 뒤에 불린다). 같은 반응을 두 번 받으면 두 행이다. `ON CONFLICT`를 쓰지 않는다.
- **`playback_events`를 고치거나 지우는 문장이 이 파일에 없다.** 이 테이블은 평가 자료의 원본이다(ADR-077). 이 저장소는 `playback_events`를 읽지도 않는다.
- **좋아요의 대상은 곡과 쌍, 싫어요의 대상은 구간과 쌍이다.** `add_like`와 `remove_like`는 `target.track_id`와 `target.refs`만 보고 `segment_id`는 보지 않는다. `add_dislike`와 `remove_dislike`는 `target.segment_id`와 `target.refs`만 보고 `track_id`는 보지 않는다. 같은 곡의 다른 구간에 누른 좋아요는 같은 행이고, 싫어요는 구간마다 다른 행이다.
- **상태를 넣는 기능은 `INSERT … ON CONFLICT DO NOTHING` 한 문장이다.** 곡(또는 구간)이 있으면 그 행 하나, 쌍마다 행 하나를 한 문장에 넣는다. 행이 있는지 먼저 읽지 않는다. 같은 것을 두 번 넣어도, 두 트랜잭션이 동시에 넣어도 오류 없이 한 행이다(ADR-077). 쌍은 `streaming_service`와 `streaming_track_id`의 두 열에 `StreamingTrackRef`의 `service`와 `track_id`를 그대로 담는다.
- **상태를 지우는 기능은 `DELETE` 한 문장이다.** 조건은 `user_id`가 받은 사용자이고, 대상이 받은 곡(또는 구간)이거나 받은 쌍 가운데 하나인 행이다. 없는 행을 지워도 오류가 없다. 다른 사용자의 행과 다른 대상의 행을 지우지 않는다. 행이 있는지 먼저 읽지 않는다.
- **넣거나 지울 것이 없는 대상이면 문장을 보내지 않는다.** 좋아요의 기능이 받은 대상에 곡도 쌍도 없거나, 싫어요의 기능이 받은 대상에 구간도 쌍도 없으면 아무것도 하지 않고 돌아간다. 선곡 기록의 서비스 열이 형식에 맞지 않아 대상이 비는 경우가 있다(ADR-078). 특히 조건이 빈 채로 `DELETE`를 보내 그 사용자의 행을 모두 지우는 일이 없어야 한다.
- **`find_reaction_states`는 SQL 한 문장이다.** 좋아요한 곡, 좋아요한 쌍, 싫어요한 구간, 싫어요한 쌍의 네 가지를 한 문장으로 함께 읽는다(예: 두 테이블을 읽는 `SELECT`를 `UNION ALL`로 잇고 행마다 어느 것인지 표시한다. 방법은 맡긴다). 받은 값의 수만큼 문장을 보내지 않으며, 문장의 수는 받은 값의 수와 테이블의 행 수에 상관없다. 행을 잠그지 않는다.
  - 받은 곡, 구간, 쌍 가운데 그 사용자의 행이 있는 것만 돌려준다. 다른 사용자의 행과 받지 않은 값의 행은 돌려주지 않는다. `likes`의 쌍은 `liked_refs`로, `dislikes`의 쌍은 `disliked_refs`로만 간다.
  - 쌍은 읽은 두 열로 `StreamingTrackRef`를 만들어 돌려준다. 같은 서비스와 같은 곡 ID의 쌍끼리만 맞는다고 본다.
  - 셋 가운데 일부만 비어 있어도 한 문장이다(빈 목록의 조건은 거짓으로 다룬다). 셋이 모두 비어 있으면 문장을 보내지 않고 `ReactionStates()`를 돌려준다.
  - 장면, 책, 선곡 기록을 받지 않고 읽지 않는다. 상태는 장면과 관계없다(D-74).
- **이 저장소는 `recommendations`를 읽지 않는다**(ADR-078). 대상은 `ReactionTargetReader`가 찾아 `service`가 넘긴다. 이 저장소가 보내는 문장에 `recommendations` 테이블이 나오지 않는다(`playback_events.recommendation_id`의 열 이름은 괜찮다). `app/recommendation/`을 import하지 않는다.
- **서비스의 이름을 적지 않는다.** 이 파일에 `spotify`라는 글자가 없다. 쌍을 서비스에 따라 가르거나 거르지 않는다. 등록표(`app/core/streaming.py`)도 쓸 일이 없다. 쌍의 형식이 맞는지는 다시 검사하지 않는다. `streaming_service`의 `CHECK`가 등록표에 없는 서비스를 거부하며, 그 예외는 그대로 올라간다.
- **import.** `app/core/`(`database`, `ports`)와 `app.playback.models`만 import한다. 다른 기능 폴더, `app/spotify/`, `app/adapters/`를 import하지 않는다.
- 모듈 독스트링에 스키마가 있는 곳(ARCHITECTURE.md 6절), 포트의 약속이 있는 곳, 이 저장소가 두 포트를 함께 만족하고 반응 기록과 위치 알림의 경로가 각각 이 의존성 함수로 넣는다는 것(ADR-078), 그리고 위의 약속을 `app/recommendation/repository.py`의 머리말과 같은 방식으로 적는다.
- `get_playback_repository(session: DbSession)`은 `get_recommendation_repository`와 같은 꼴이다. 요청마다 새 저장소를 만들어 돌려준다.

### 테스트 — `tests/playback/test_repository.py` (새 파일, `integration`)

`PlaybackRepository(session)`을 `db_session_factory`의 세션으로 만들어 부른다. "정상 상태"는 `save_normal_reactions`로 만들고 커밋해 둔다. 대상은 `ReactionTarget`을 테스트에서 직접 만들되, 값은 `StoredReactions`의 곡 ID, 구간 ID(`tracks.segment_ids`)와 `ID1`, `ID2`로 채워 testcase.md의 "대상(`rX`)"과 같게 한다. 대상(`rd1`)과 대상(`rd1x`)은 같은 값이다. 문장은 `recorded_statements`로, 커밋은 `recorded_commits`로 센다. 테이블은 SQL로 읽어 `(user_id, track_id 또는 segment_id, streaming_service, streaming_track_id)`의 집합으로 견준다.

- **TC-7.2.2 — 반응 더하기.** 넷을 더하고 행과 문장을 본 뒤, 커밋하지 않고 `rollback`하면 행이 없다. 호출마다 `INSERT` 한 문장이고 그 문장에 `recommendations`가 없다. 호출하는 동안 커밋이 없다.
- **TC-7.2.3 — 좋아요.** 여섯 단계를 차례로 하고 단계마다 `likes`의 집합을 견준다. (3)에서 대상(`rd1`)과 대상(`rd1x`)을 넣은 뒤 쌍의 행이 하나다. (6)의 `rd2`는 지운 것이 없다. 호출마다 한 문장이고, 행을 읽는 `SELECT`가 없다.
- **TC-7.2.4 — 싫어요.** 다섯 단계를 차례로 하고 단계마다 `dislikes`와 `likes`를 견준다. `likes`는 내내 비어 있다.
- **TC-7.2.5 — 동시에 같은 것을 넣기.** 엔진에서 두 연결(또는 두 세션)을 연다. 첫째가 대상(`rb1`)의 좋아요를 넣고 커밋하기 전에, 둘째가 같은 것을 넣는다. 둘째의 `INSERT`는 첫째가 끝날 때까지 기다리므로, 둘째를 `asyncio` 태스크로 띄우고, 둘째가 실제로 기다리는 중인지 확인한 뒤(예: `pg_stat_activity`의 `wait_event_type`이 `Lock`인 연결이 생길 때까지 짧게 기다림) 첫째를 커밋하고 둘째를 기다려 커밋한다. 두 쪽 모두 오류가 없고 행이 하나다. 대상(`ra1`)의 싫어요로도 같다. 테스트가 영원히 기다리지 않게 `asyncio.wait_for`로 상한(예: 10초)을 둔다. 둘째가 기다리지 않고 끝났다면(경합이 일어나지 않았다면) 테스트는 그 사실을 알리고 실패한다. 경합 없이 통과하는 테스트는 아무것도 보지 않은 것이다.
- **TC-7.2.6 — 상태 읽기.** testcase.md의 상태를 SQL로 넣고 세 번 읽어 `ReactionStates`를 통째로 견준다.
- **TC-7.2.7 — 상태 읽기의 문장 수.** 넷의 경우(작은 입력과 행 없음, 작은 입력과 채움 행, 큰 입력과 행 없음, 큰 입력과 채움 행)에 모두 한 문장이다. 모두 빈 목록이면 문장이 없고 `ReactionStates()`다. 셋 가운데 하나만 비운 경우(예: 곡만 빈 목록)도 한 문장이다.
  - 큰 입력의 곡 300개는 `track_a`, `track_b`와 겹치지 않는 문자열, 구간 300개는 `uuid.uuid5`로 만든 값, 쌍 300개는 서비스 `spotify`와 아래의 채움 값이다.
  - 채움 행은 `reader`의 `likes`와 `dislikes`에 쌍의 행을 500개씩 SQL로 넣는다. 곡 ID는 `filler-000`~`filler-499`처럼 **실제 Spotify 곡을 가리킬 수 없는 값**으로 만든다(Spotify 트랙 ID의 형식에 맞지 않는다. 테이블에는 형식의 `CHECK`가 없다). `ID1`, `ID2`와 겹치지 않는다. 이 값을 만드는 작은 함수는 이 테스트 파일에 둔다.
- **TC-7.2.9 — 빈 대상.** testcase.md의 상태를 넣고, `ReactionTarget(None, None, ())`로 네 기능을 부른다. 문장이 하나도 없고, 오류가 없으며, 두 테이블이 처음과 같다. 곡만 있는 대상으로 `add_dislike`를 부르는 경우(싫어요에는 구간도 쌍도 없음)와 구간만 있는 대상으로 `remove_like`를 부르는 경우도 문장이 없고 테이블이 그대로다.
- **잠그지 않음.** 위에서 센 문장 가운데 `locks_rows`가 참인 것이 없다.
- **포트의 약속을 한 번 더.** `PlaybackRepository`의 공개 메서드가 `ReactionStore`와 `ReactionStateReader`의 메서드를 합친 여섯과 같다.
- **import와 글자.** `imported_modules`로 `app/playback/repository.py`의 import를 본다. `app`으로 시작하는 이름이 모두 `app.core.`이나 `app.playback.models`로 시작한다. 파일의 내용에 `spotify`라는 글자가 없다. 이 파일의 테스트가 기록한 모든 문장에 `recommendations`라는 글자가 없다(`recommendation_id`와 구별되게 단어의 경계로 찾는다). 독스트링에는 "`recommendations`를 읽지 않는다"처럼 테이블 이름을 적어도 된다. 파일의 SQL을 만드는 코드에 `playback_events`의 `update`나 `delete`가 없다(파일의 글자에서 `update(PlaybackEventModel`, `delete(PlaybackEventModel` 같은 꼴을 찾는다. `app/` 전체를 보는 검사는 step 6의 TC-7.3.14가 한다).

### `tests/core/test_ports.py`에 더할 것

- `PlaybackRepository`가 `ReactionStore`와 `ReactionStateReader`를 만족한다(타입을 적은 대입 둘). 여섯 메서드가 코루틴 함수다. 기존 단언은 고치지 않는다.

## Acceptance Criteria

```bash
git log --oneline | grep "test(7-reactions): RED — 반응과 좋아요, 싫어요의 저장소"
uv run pytest tests/playback tests/core/test_ports.py tests/support/test_playback.py -v
uv run pytest tests/recommendation -v   # 앞 Epic의 선곡 기록 테스트가 고치지 않은 채 통과하는지
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `add_event`가 `ON CONFLICT DO NOTHING`이나 같은 행을 찾아 고치는 방식이어서 같은 반응이 한 행이 되어도 초록이면 TC-7.2.2가 틀렸다.
- `add_event`가 선곡 기록을 먼저 읽어(문장 둘) 있는지 확인해도, 저장소가 `commit()`을 불러도 초록이면 TC-7.2.2가 틀렸다.
- 좋아요를 `segment_id`로 넣거나 싫어요를 `track_id`로 넣어도 초록이면 TC-7.2.3, TC-7.2.4가 틀렸다.
- `remove_like`가 `user_id` 조건을 빼 `other`의 행까지 지워도, `remove_dislike`가 구간 대신 같은 곡의 모든 구간을 지워도 초록이면 TC-7.2.3, TC-7.2.4가 틀렸다.
- 넣기가 "먼저 `SELECT`로 있는지 보고 없으면 `INSERT`"여도 초록이면 TC-7.2.3(문장 수)과 TC-7.2.5(유니크 위반)가 틀렸다. 특히 TC-7.2.5에서 둘째 트랜잭션이 실제로 기다리지 않은 채 통과했다면 그 테스트는 경합을 보지 않은 것이다.
- `ON CONFLICT (user_id, track_id) DO NOTHING`처럼 한 유니크에만 충돌 대상을 걸어, 쌍의 행을 두 번 넣으면 유니크 위반이 나는데도 초록이면 TC-7.2.3의 (3)이 틀렸다(대상(`rd1`)과 대상(`rd1x`)을 넣는 단계가 이것을 본다).
- 빈 대상에 `DELETE FROM likes WHERE user_id = …`를 보내 그 사용자의 행을 모두 지워도, 빈 `VALUES`로 `INSERT`를 보내 오류가 나도 초록이면 TC-7.2.9가 틀렸다.
- `find_reaction_states`가 `user_id` 조건을 빼도, 받지 않은 곡의 상태까지 돌려줘도, `likes`의 쌍을 `disliked_refs`에 담아도 초록이면 TC-7.2.6이 틀렸다.
- `find_reaction_states`가 좋아요와 싫어요를 두 문장으로 읽어도, 받은 값마다 문장을 보내도, 모두 빈 목록에 문장을 보내도 초록이면 TC-7.2.7이 틀렸다.
- `PlaybackRepository`가 `recommendations`를 조인해 읽어도 초록이면 문장의 테스트가 틀렸다. 파일에 `spotify`를 적어도 초록이면 글자의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`PlaybackRepository`의 여섯 메서드가 보내는 문장의 모양, 빈 대상과 빈 입력의 처리, `get_playback_repository`, 새 테스트 파일과 채움 행을 만드는 방법, `tests/core/test_ports.py`에 더한 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/playback/service.py`, `router.py`, `schemas.py`를 만들지 마라. `app/main.py`와 `app/recommendation/`의 파일을 고치지 마라. 이유: `service`와 경로, 위치 알림의 표시는 뒤의 step의 일이며, 한 step은 한 층만 다룬다.
- `playback_events`를 고치거나 지우는 기능이나 문장을 만들지 마라. 이유: 이 테이블은 평가 자료의 원본이고 넣기만 한다(ADR-077).
- 상태를 바꾸기 전에 행을 읽지 마라. 넣기에 충돌 대상을 한 유니크로 좁히지 마라. 이유: 같은 반응이 동시에 와도 오류 없이 같은 상태가 되어야 하고, 한 테이블에 유니크가 둘이다(ADR-077).
- 저장소에서 `commit()`이나 `rollback()`을 부르지 마라. 이유: 반응의 행과 상태의 변경이 한 트랜잭션이어야 한다(ADR-072, ADR-078).
- `recommendations`를 읽거나 `app/recommendation/`을 import하지 마라. 이유: 대상은 `ReactionTargetReader`가 찾고, 두 기능 폴더는 포트로만 서로를 쓴다(ADR-078).
- `app/playback/repository.py`에 `spotify`나 `spotify_track_id`를 적지 마라. 이유: `app/playback/`에서 `spotify`라는 글자가 있는 파일은 `models.py` 하나다(ADR-075, Epic 문서 "못 박을 것").
- `app/core/ports.py`와 `app/playback/models.py`를 고치지 마라. 이유: 포트와 테이블은 앞의 step이 확정했다. 선언이 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- `playback_events`, `likes`, `dislikes`에 인덱스를 더하지 마라. 이유: 기본 키와 유니크 말고는 두지 않기로 했다(ADR-077의 재검토 조건).
- 실제 곡을 가리킬 수 있는 Spotify 트랙 ID를 지어내지 마라. 채움 행에는 형식에 맞지 않는 값을 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
