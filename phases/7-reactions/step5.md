# Step 5: reaction-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "못 박을 것 (Epic 전역)"(다른 사용자의 선곡 기록, `playback_events`는 넣기만, 한 트랜잭션, 서비스 이름, 의존 방향, 로그), S7.3의 T7.3.1과 "못 박을 것"
- `docs/backlog/epic-7/testcase.md` — 문서 머리의 "정상 상태"와 "대상(`rX`)"의 뜻, S7.3의 머리말(가짜가 하는 일), TC-7.3.1~TC-7.3.4, TC-7.3.14의 `service` 부분
- `docs/API.md` 4.8절 — 반응의 여섯 종류, 세 테이블에 반영되는 표, "대상"의 표, 동작 순서의 그림(대상 찾기 → `404` → 반응 행 → 상태)
- `docs/ADR.md` — **ADR-077**, **ADR-078**, **ADR-075**
- `docs/DECISIONS.md` — **D-46**, **D-74**, **D-75**
- `app/core/ports.py` — `ReactionType`, `ReactionTarget`, `ReactionTargetReader`, `ReactionStore`와 그 독스트링의 약속(step 2)
- `app/core/errors.py` — `NOT_FOUND`(`.error()`로 예외를 만든다)
- `app/recommendation/service.py` — **머리말과 `PositionNotice`, `PositionService.notify`를 읽는다.** `service`가 받는 입력을 레코드로 두는 방식, 머리말에 순서와 지키는 것을 적는 방식, 로그를 남기는 방식
- `tests/recommendation/test_service_keep.py` — 가짜 포트로 `service`를 시험하고 `calls`의 순서를 견주는 방식, 로그를 `caplog`로 보는 방식
- `tests/support/playback.py` — `normal_reaction_fakes`, `NormalReactionFakes`, `FakeReactionTargetReader`, `FakeReactionStore`, `fake_recommendation_id`, `REACTION_TYPES`(step 2)
- `tests/support/recommendation.py` — `READER_ID`, `OTHER_ID`
- `tests/support/streaming.py` — `ID1`, `fake_ref`(가짜 서비스의 쌍)
- `tests/support/imports.py` — `imported_modules`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

반응 기록의 규칙을 담은 `service`를 만든다. 선곡 기록에서 대상을 찾고, 없으면 `NOT_FOUND`를 올리며, 있으면 반응 행을 더하고 반응의 종류에 따라 상태를 바꾼다. 경로와 요청 형식은 step 6이 만든다.

이 step의 테스트는 모두 `unit`이다. 데이터베이스에 닿지 않고 step 2의 가짜를 끼운다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. `tests/playback/test_service.py`를 먼저 쓴다. import가 되도록 `app/playback/service.py`에 레코드와 클래스, 메서드의 시그니처만 두고 `record`의 몸통은 `raise NotImplementedError`로 둔다.
2. 테스트를 돌려 **기대한 이유로**(`NotImplementedError`나 단언의 실패) 실패하는 것을 눈으로 확인한다.
3. 그 상태를 `test(7-reactions): RED — 반응 기록의 규칙`으로 커밋한다. 이 커밋에는 `record`의 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `service` — `app/playback/service.py` (새 파일)

```python
@dataclass(frozen=True)
class Reaction:
    """반응 하나. 형식은 경로가 이미 검사했다."""
    type: ReactionType
    position_ms: int

class ReactionService:
    def __init__(self, *, targets: ReactionTargetReader, store: ReactionStore) -> None: ...

    async def record(self, recommendation_id: UUID, user_id: UUID, reaction: Reaction) -> None:
        """user_id의 사용자가 recommendation_id의 후보에 보낸 반응을 기록한다.

        그 사용자의 그런 선곡 기록이 없으면 NOT_FOUND를 올린다.
        """
```

순서와 규칙(API.md 4.8절의 그림):

1. **대상 찾기.** `targets.find_reaction_target(recommendation_id, user_id)`를 부른다. 사용자를 빼거나 다른 값으로 바꿔 넘기지 않는다.
2. **없으면 `NOT_FOUND`.** `None`이면 `NOT_FOUND.error()`를 올린다. 이때 `store`의 기능은 하나도 부르지 않는다. 없는 선곡 ID와 다른 사용자의 선곡 ID를 구별하지 않는다(ADR-077).
3. **반응 행.** `store.add_event(recommendation_id, reaction.type, reaction.position_ms)`를 부른다. 종류와 관계없이 언제나 부른다.
4. **상태.** 종류에 따라 아래의 기능을 `(user_id, 찾은 대상)`으로 한 번 부른다. 찾은 대상 객체를 그대로 넘기고, 고치거나 새로 만들지 않는다.

   | 종류 | 부르는 기능 |
   | --- | --- |
   | `started`, `completed` | 없음 |
   | `liked` | `store.add_like` |
   | `unliked` | `store.remove_like` |
   | `disliked` | `store.add_dislike` |
   | `undisliked` | `store.remove_dislike` |

   좋아요가 싫어요를, 싫어요가 좋아요를 지우지 않는다. 여섯 값 밖의 종류는 오지 않는다(경로와 타입이 막는다). 분기는 모든 값을 빠짐없이 다루게 적어 pyright가 빠진 값을 알리게 한다(예: `match`와 `assert_never`).
5. **로그.** 3과 4가 끝나면 한 줄을 `logger.info`로 남긴다. 사용자 ID, 선곡 ID, 반응의 종류다. 위치(`position_ms`)는 남겨도 된다. 대상의 곡 ID, 구간 ID, 쌍(지정 곡의 곡 ID), 곡의 제목은 남기지 않는다. `NOT_FOUND`일 때는 남기지 않아도 된다.

지키는 것:

- **포트 둘(`ReactionTargetReader`, `ReactionStore`)에만 기댄다.** `app/`에서는 `app/core/`만 import한다. SQLAlchemy, FastAPI, 다른 기능 폴더, `app/adapters/`, 이 폴더의 `repository`와 `models`를 모른다(ARCHITECTURE.md 8절, ADR-078).
- **저장소의 예외를 잡지 않는다.** 반응 행이나 상태의 변경이 실패하면 예외가 그대로 올라가고, 요청의 트랜잭션이 함께 되돌린다(ADR-072). 커밋이나 되돌리기를 하지 않는다.
- **상태를 담아 두지 않는다.** 직전의 반응을 기억해 같은 반응을 건너뛰거나 순서를 검사하지 않는다. `started` 없는 `completed`, 같은 반응의 반복, 지난 후보 목록의 반응을 모두 받는다(API.md 4.8절, D-46).
- **대상의 모양을 보고 가르지 않는다.** 곡, 구간, 쌍이 있는지, 뽑힌 이유가 무엇인지 보지 않고 찾은 대상을 그대로 넘긴다. 빈 대상(형식에 맞지 않는 저장값)도 그대로 넘긴다. 문장을 보낼지는 저장소가 정한다(ADR-078).
- **서비스의 이름을 모른다.** 쌍을 값으로만 넘기며, 서비스에 따라 거르거나 바꾸지 않는다. 이 파일에 `spotify`라는 글자가 없다(ADR-075).
- 모듈 독스트링에 형식과 순서가 있는 곳(API.md 4.8절), 위의 순서와 지키는 것을 `app/recommendation/service.py`의 머리말과 같은 방식으로 적는다.

### 테스트 — `tests/playback/test_service.py` (새 파일, `unit`)

`normal_reaction_fakes()`의 두 가짜로 `ReactionService(targets=…, store=…)`를 만든다. 호출은 두 가짜가 함께 남기는 `calls`로 순서까지 견준다. 선곡 ID는 `recommendation_ids`, 대상은 `target_of`에서 꺼낸다.

- **TC-7.3.1.** `REACTION_TYPES`의 여섯 종류마다 새 가짜로 `rb1`에 `reader`, 위치 `42000`을 보낸다. 호출의 목록 전체를 견준다. 상태의 기능이 받은 대상이 `target_of["rb1"]`과 **같은 객체**다(`is`).
- **TC-7.3.2.** `rd1`에 `liked`, `unliked`, `disliked`, `undisliked`를 보낸다. 상태의 기능이 받은 대상이 쌍 (`spotify`, `ID1`) 하나이고 곡과 구간이 없다. 그다음 가짜의 `records`에서 `rd1`의 대상을 가짜 서비스의 쌍(`fake_ref`로 만든 (`fake`, `f123`)) 하나로 바꾸고 `liked`를 보내면, `add_like`가 그 대상을 그대로 받는다. `app/playback/service.py`의 내용에 `spotify`라는 글자가 없다.
- **TC-7.3.3.** `ro1`과 `fake_recommendation_id`로 만든 없는 ID에 `reader`가 `liked`를 보낸다. 둘 다 `NOT_FOUND`의 `AppError`이고, 호출은 `find_reaction_target` 하나씩이며 받은 사용자가 `READER_ID`다.
- **TC-7.3.4.** `ra1`에 일곱 반응을 차례로 보낸다. 오류가 없고, 호출의 목록이 반응마다 `find_reaction_target`, `add_event`, (해당하면) 상태의 기능 순서로 이어진다. `add_event`가 받은 종류의 순서가 보낸 순서와 같다.
- **빈 대상.** 가짜의 `records`에 `ReactionTarget(None, None, ())`인 기록을 더하고 `liked`와 `undisliked`를 보내면, `add_event`와 `add_like`(또는 `remove_dislike`)가 그 빈 대상으로 불린다. `service`가 빈 대상을 걸러 상태의 기능을 건너뛰지 않는다.
- **예외를 잡지 않는다.** `FakeReactionStore(errors={"add_like": RuntimeError("x")})`로 `liked`를 보내면 그 예외가 그대로 올라온다. `errors={"add_event": …}`로 `started`를 보내도 같다. 예외가 난 뒤에 다른 기능을 부르지 않는다.
- **로그.** `caplog`로 `rd1`에 `liked`를 보낼 때의 기록을 모은다. 사용자 ID, 선곡 ID, `liked`가 든 줄이 한 줄 있고, 기록 전체에 `ID1`이 없다.
- **import(TC-7.3.14의 `service` 부분).** `imported_modules`로 `app/playback/service.py`의 import를 본다. `app`으로 시작하는 이름은 모두 `app.core.`으로 시작한다. 표준 라이브러리 밖의 패키지(`sqlalchemy`, `fastapi`, `pydantic`)가 없다.

## Acceptance Criteria

```bash
git log --oneline | grep "test(7-reactions): RED — 반응 기록의 규칙"
uv run pytest tests/playback/test_service.py tests/support/test_playback.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `started`나 `completed`에도 상태의 기능을 불러도, `liked`에 `add_dislike`를 불러도, `disliked`에 `remove_like`를 함께 불러도 초록이면 TC-7.3.1이 틀렸다(호출의 목록 전체를 견준다).
- 찾은 대상 대신 새로 만든 대상(예: `ReactionTarget(track_id=…, segment_id=None, refs=())`)을 넘겨도 초록이면 TC-7.3.1, TC-7.3.2가 틀렸다.
- 지정 곡의 쌍에서 서비스가 `spotify`인 것만 남기거나, 등록표에 없는 서비스의 쌍을 걸러도 초록이면 TC-7.3.2가 틀렸다.
- 대상이 없는데 `add_event`를 먼저 불러도, `find_reaction_target`에 사용자를 넘기지 않아도(가짜가 사용자를 보므로 `ro1`이 찾아진다) 초록이면 TC-7.3.3이 틀렸다.
- 직전의 반응을 기억해 같은 반응을 두 번째에 건너뛰어도, `started` 없는 `completed`를 오류로 내도 초록이면 TC-7.3.4가 틀렸다.
- 빈 대상이면 상태의 기능을 건너뛰어도 초록이면 "빈 대상"의 테스트가 틀렸다.
- 저장소의 예외를 잡아 삼키거나 다른 예외로 바꿔도 초록이면 "예외를 잡지 않는다"의 테스트가 틀렸다.
- 로그에 대상의 쌍(`ID1`)을 남겨도 초록이면 로그의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`Reaction`의 필드, `ReactionService`의 생성자 인자와 `record`의 시그니처, 부르는 순서와 종류별 기능, 로그 한 줄의 내용, 새 테스트 파일을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/playback/router.py`, `schemas.py`를 만들지 마라. `app/main.py`와 `app/recommendation/`의 파일을 고치지 마라. 이유: 경로와 요청 형식은 step 6, 위치 알림의 표시는 step 7의 일이며, 한 step은 한 층만 다룬다.
- `app/playback/service.py`에서 `app.playback.repository`, `app.playback.models`, 다른 기능 폴더, `app/adapters/`, `sqlalchemy`, `fastapi`를 import하지 마라. 이유: `service`는 포트에만 기대고 가짜로 데이터베이스 없이 시험한다(ARCHITECTURE.md 8절, ADR-078).
- 저장소의 예외를 `try`로 잡지 마라. 이유: 상태를 바꾸지 못했는데 반응 행만 남거나 `204`로 응답하면 안 된다(ADR-072, ADR-077).
- 반응의 순서나 중복을 검사하거나 직전의 반응을 담아 두지 마라. 이유: 모든 반응을 기록하며, 서버는 여러 프로세스로 돌 수 있다(API.md 4.8절).
- `service`에서 좋아요와 싫어요를 서로 지우지 마라. 이유: 두 상태는 따로 있다(API.md 4.8절의 표, D-75).
- 이 파일에 서비스의 이름을 적지 마라. 이유: 서비스를 더할 때 고칠 곳이 등록표와 선언으로 끝나야 한다(ADR-075).
- `app/core/ports.py`와 `tests/support/playback.py`의 가짜를 고치지 마라. 이유: 포트와 가짜는 step 2가 확정했다. 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- 테스트에서 데이터베이스, R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 이 step의 테스트는 모두 `unit`이다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
