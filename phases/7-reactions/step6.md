# Step 6: reaction-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "끝나는 조건"의 엔드포인트 표, "못 박을 것 (Epic 전역)" 전체(특히 관문과 본문, 정수, 문장의 수, 서비스 이름, 의존 방향, 로그, 고쳐도 되는 앞 Epic의 테스트 목록), S7.3의 T7.3.2와 "못 박을 것"
- `docs/backlog/epic-7/testcase.md` — 문서 머리(Origin 헤더, "정상 상태", "본문이 정확히 ~이다", 문장을 세는 방법), S7.3의 머리말, TC-7.3.5~TC-7.3.15
- `docs/API.md` — 2.2절(관문), 2.3절(오류 형식, `VALIDATION_ERROR`의 `detail`), 2.4절(출처 확인), **4.8절 전체**(요청, 응답, 오류의 조건, 동작 순서의 그림)
- `docs/ADR.md` — **ADR-076**(본문을 관문 뒤에 읽는다), **ADR-052**(오류 응답을 문서에 싣는다), **ADR-077**, **ADR-078**, **ADR-072**(트랜잭션), **ADR-054**(정수와 범위)
- `docs/DECISIONS.md` — **D-46**, **D-74**, **D-75**
- `app/playback/service.py`, `app/playback/repository.py` — step 4, 5가 만든 `ReactionService`, `Reaction`, `PlaybackRepository`, `get_playback_repository`
- `app/recommendation/repository.py` — `get_recommendation_repository`, `find_reaction_target`(step 3)
- `app/recommendation/router.py`, `app/recommendation/schemas.py` — **전체를 읽는다.** 머리말에 지키는 것을 적는 방식, 라우터의 `dependencies`에 관문을 거는 방식, `json_body`와 `json_body_openapi`, `raises`, service를 요청마다 만드는 의존성 함수
- `app/books/router.py` — 본문 없는 `204`를 돌려주는 경로(`PUT …/last-position`)의 `status_code=204`와 `-> None`
- `app/core/json_body.py`, `app/core/schemas.py`(`BodyInt`), `app/core/errors.py`(`NOT_FOUND`, `raises`, 검증 실패의 `field`를 만드는 방식), `app/core/gate.py`(`require_user`, `CurrentUser`)
- `app/main.py` — 경로를 등록하는 곳과 그 설명 주석
- `tests/recommendation/test_router.py` — **머리말과 픽스처를 읽는다.** `FakeAuthStore`로 관문을 데이터베이스 없이 통과시키는 방식, `RecordingService`, 본문을 바이트로 보내는 방식, OpenAPI를 보는 방식, `ALLOWED_APP_MODULES`와 import의 테스트
- `tests/recommendation/test_router_integration.py` — **머리말과 픽스처를 읽는다.** 실제 데이터베이스와 `TestClient(app, raise_server_exceptions=False)`, `store_normal_logins`, 문장을 세려고 `get_position_service(...)`를 테스트의 이벤트 루프에서 직접 부르는 방식, 저장소를 실패하게 감싸 의존성으로 끼우는 방식, 로그를 모으는 방식
- `tests/test_main_routes.py`(`EXPECTED_ROUTES`, `PUBLIC_ROUTES`, `test_origin_check_detector_reports_routes_without_origin_check`), `tests/test_main_openapi.py`(`EXPECTED_ERRORS`, `USER_GATE_ERRORS`)
- `tests/support/playback.py` — 가짜, `normal_reaction_fakes`, `store_normal_reactions`, `StoredReactions`(step 2, 3)
- `tests/support/recommendation.py` — `store_normal_logins`, `READER_ID`, `OTHER_ID`
- `tests/support/openapi.py`, `tests/support/imports.py`, `tests/support/statements.py`, `tests/support/streaming.py`
- `tests/core/test_streaming.py` — TC-6.1.13(`spotify_track_id`를 적는 곳)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`POST /api/recommendations/{id}/events`의 경로와 요청 형식을 만들어 앱에 등록하고, 경로의 단위 테스트, 실제 데이터베이스의 통합 테스트, 폴더의 구조를 보는 정적 테스트를 쓴다. 위치 알림의 `liked`, `disliked` 표시는 step 7이 한다.

통합 테스트(`@pytest.mark.integration`)는 testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 아래의 테스트를 먼저 쓴다. import가 되도록 `app/playback/schemas.py`(선언 파일)를 만들고, `app/playback/router.py`에는 `router`, `get_reaction_service`, 경로 함수의 시그니처만 두고 경로 함수의 몸통은 `raise NotImplementedError`로 둔다. `app/main.py`에는 아직 등록하지 않아도 된다.
2. 테스트를 돌려 경로의 테스트가 **기대한 이유로**(등록되지 않은 경로의 `404`, `NotImplementedError`의 `500`, 단언의 실패) 실패하는 것을 눈으로 확인한다.
3. 그 상태를 `test(7-reactions): RED — 반응 기록의 경로`로 커밋한다. 이 커밋에는 동작하는 경로가 없어야 한다.
4. 구현하고 앱에 등록해 초록으로 만든다.

### 요청 형식 — `app/playback/schemas.py` (새 파일)

```python
class ReactionRequest(BaseModel):
    type: ReactionType                                              # app.core.ports의 여섯 값
    position_ms: Annotated[BodyInt, Field(ge=0, le=2147483647)]
```

- 두 필드 모두 기본값이 없다. 빠지면 `400`이다.
- `type`은 `ReactionType`을 그대로 쓴다. 대소문자가 다른 값, 계약에 없는 값, 빈 문자열, `null`, 문자열이 아닌 값은 `400`이다. 값을 소문자로 바꾸거나 다듬지 않는다.
- `position_ms`는 공통 층의 `BodyInt`(JSON의 정수만)에 범위를 더한다. `"1"`, `true`, `1.5`, `null`, `-1`, `2147483648`은 `400`이다. OpenAPI 문서에 `minimum: 0`, `maximum: 2147483647`로 실린다. 상한은 `playback_events.position_ms`의 `integer`가 담을 수 있는 가장 큰 값이다(ADR-078). 이 형식은 `json_body`로 읽으므로 다른 모델을 품지 않는다(ADR-076).
- 모르는 필드는 다른 경로처럼 무시한다.
- 클래스 이름은 다른 폴더의 형식과 겹치지 않게 둔다(겹치면 OpenAPI의 이름에 모듈 경로가 붙는다).
- 선언만 둔다. 모듈 독스트링에 형식이 있는 곳(API.md 4.8절)과 위의 약속을 `app/recommendation/schemas.py`의 머리말과 같은 방식으로 적는다. `spotify`라는 글자를 적지 않는다.

### 경로 — `app/playback/router.py` (새 파일)

```python
router = APIRouter(
    prefix="/api/recommendations", tags=["playback"], dependencies=[Depends(require_user)]
)

def get_reaction_service(
    targets: Annotated[RecommendationRepository, Depends(get_recommendation_repository)],
    store: Annotated[PlaybackRepository, Depends(get_playback_repository)],
) -> ReactionService: ...

@router.post("/{id}/events", status_code=204, openapi_extra=json_body_openapi(ReactionRequest))
@raises(NOT_FOUND)
async def record_reaction(
    <경로의 id: UUID>,
    body: Annotated[ReactionRequest, Depends(json_body(ReactionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: <ReactionService 의존성>,
) -> None: ...
```

못 박을 것:

- **관문과 출처 확인이 먼저다.** 관문은 라우터의 `dependencies`에 건다. 본문은 경로 함수의 매개변수로 선언하지 않고 `json_body(ReactionRequest)`로 읽는다. 그래서 쿠키가 없으면 `id`가 UUID가 아니어도, 본문이 JSON이 아니어도 `401`이다(ADR-076). 출처 확인은 앱 전체에 이미 걸려 있으므로 이 경로에 따로 걸지 않는다.
- **경로의 매개변수 이름은 `id`다**(API.md 4.8절). FastAPI가 UUID로 검증하므로 UUID가 아니면 `400 VALIDATION_ERROR`이고 `detail`의 `field`가 `id`다. 경로 함수의 파이썬 이름이 내장 이름과 겹쳐 ruff가 막으면 `Path(alias="id")`처럼 별칭을 써서 문서와 오류의 이름을 `id`로 지킨다. UUID가 아닌 `id`를 "없는 기록"으로 보아 `404`를 내지 않는다.
- **형식이 기록보다 먼저다.** 형식(경로와 본문)이 틀리면 선곡 기록을 찾지 않고 `400`이다. 경로는 선곡 기록을 찾지 않는다. `service.record(…, user.id, Reaction(type=body.type, position_ms=body.position_ms))`를 부르기만 한다. 사용자의 ID는 `require_user`로 받고 본문이나 주소에서 받지 않는다.
- **성공은 본문이 없는 `204`다.** `service`가 올리는 `NOT_FOUND`는 `raises`로 문서에 적는다. 문서의 오류는 `400`, `401`, `403`(`NOT_ALLOWED`, `ORIGIN_MISMATCH`), `404`, `500`이다.
- **`get_reaction_service`는 요청마다 `ReactionService`를 만든다.** 대상 찾기는 `get_recommendation_repository`의, 반응과 상태는 `get_playback_repository`의 구현체를 넣는다(ADR-078). 두 저장소의 세션은 요청의 세션 하나이므로, 반응의 행과 상태의 변경은 함께 저장되거나 함께 되돌려진다. 경로는 커밋하지 않고 세션을 열지 않는다. 테스트는 `app.dependency_overrides`로 두 저장소나 `get_reaction_service`를 바꾼다.
- **`service`가 올린 예외를 잡지 않는다.** 상태를 바꾸다 실패하면 앱의 처리기가 `500 INTERNAL_ERROR`로 답하고 반응의 행도 되돌려진다.
- **로그는 `service`가 남긴다.** 경로는 로그를 남기지 않는다.
- **import.** `app/core/`, `app.recommendation.repository`, `app.playback.repository`, `app.playback.schemas`, `app.playback.service`만 import한다. `app/spotify/`, `app/adapters/`, `app.recommendation.service`를 import하지 않는다. 이 파일에 `spotify`라는 글자가 없다.
- 모듈 독스트링에 위의 약속을 `app/recommendation/router.py`의 머리말과 같은 방식으로 적는다.

### 등록 — `app/main.py`

`app.include_router(playback_router)`를 위치 알림의 경로 다음에 더하고, 다른 경로처럼 무엇을 하는 경로이고 구현체를 어디서 받는지를 주석 한두 줄로 적는다(로그인한 사용자, 두 포트의 구현체는 경로가 두 폴더의 의존성 함수로 받는다, ADR-078). 그 밖의 줄은 고치지 않는다.

### 앞 Epic의 테스트 가운데 고칠 것

Epic 문서가 고칠 수 있게 한 것만, 이 경로를 더하는 만큼만 고친다.

- `tests/test_main_routes.py`: `EXPECTED_ROUTES`에 `("POST", "/api/recommendations/{id}/events")`를 더한다. `PUBLIC_ROUTES`에는 더하지 않는다. `test_origin_check_detector_reports_routes_without_origin_check`의 기대 목록에 이 경로를 더하고, 출처 확인이 없을 때 관문에서 `401`이 된다는 단언을 더한다. 그 밖의 단언은 고치지 않는다.
- `tests/test_main_openapi.py`: `EXPECTED_ERRORS`에 이 경로를 `{**USER_GATE_ERRORS, 400: {"VALIDATION_ERROR"}, 403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"}, 404: {"NOT_FOUND"}}`로 더하고, 위치 알림처럼 한 줄 주석(API.md 4.8절)을 단다.

### 단위 테스트 — `tests/playback/test_router.py` (새 파일, `unit`)

`tests/recommendation/test_router.py`의 방식을 따른다. 앱은 `create_app()`, 관문은 `FakeAuthStore`, 가짜 `service`는 `app.dependency_overrides[get_reaction_service]`로 끼운다. 가짜 `service`는 `record`가 받은 (선곡 ID, 사용자 ID, `Reaction`)을 기록하고, 테스트가 정하면 `NOT_FOUND.error()`를 올린다. 본문은 바이트로 적어 보낸다. 상태를 바꾸는 요청이므로 `Origin: TEST_FRONTEND_URL`을 붙인다.

- **TC-7.3.5.** testcase.md의 틀린 본문 열여덟(본문의 모양 다섯, `type` 여섯, `position_ms` 일곱)과 맞는 본문(여섯 종류 × `0`, `2147483647`, 그리고 모르는 필드를 더한 것)을 매개변수로 나눈다. 틀린 본문은 `400`, `code`가 `VALIDATION_ERROR`이며, 필드를 가리킬 수 있는 경우(`type`, `position_ms`가 틀리거나 빠진 경우) `detail`의 `field`가 그 이름이다. 가짜 `service`가 불리지 않는다. 맞는 본문은 `204`, 응답 본문이 비어 있고, 가짜가 받은 값이 보낸 값 그대로다(`Reaction(type=…, position_ms=…)`, 사용자 ID는 쿠키의 사용자).
- **TC-7.3.6.** `id`가 `abc`, `123`, UUID에서 끝 글자를 뺀 것, UUID 뒤에 `x`를 붙인 것이면 `400`, `field`가 `id`이고 가짜가 불리지 않는다. `id`가 `abc`이고 본문도 JSON이 아니면 `400`이다. 가짜가 `NOT_FOUND`를 올리면 `404`이고 본문이 2.3절의 형식(`code`, `message`, `detail`)이다.
- **TC-7.3.7.** 쿠키 없음 `401 NOT_AUTHENTICATED`, 허용 목록 밖 `403 NOT_ALLOWED`, `Origin` 없음과 `Origin: https://evil.example`은 `403 ORIGIN_MISMATCH`이다. 쿠키 없이 `id`가 `abc`인 요청과 쿠키 없이 본문이 JSON이 아닌 요청도 `401`이다. 이 경우 모두 가짜가 불리지 않는다. `admin`의 쿠키는 `204`다.
- **TC-7.3.8.** OpenAPI 문서에서 이 경로를 본다. 성공의 응답은 `204`이고 내용(`content`)이 없다. `documented_errors`가 위의 `EXPECTED_ERRORS`와 같다. 경로의 매개변수 `id`가 `format: uuid`인 문자열이고 필수다. 요청 본문의 스키마는 두 필드가 모두 `required`이고, `type`은 여섯 값의 `enum`, `position_ms`는 `minimum: 0`, `maximum: 2147483647`의 `integer`다. 스키마의 이름에 `app__`가 없다.
- **조립.** `get_reaction_service`를 덮어쓰지 않고, `get_recommendation_repository`와 `get_playback_repository`를 `normal_reaction_fakes()`의 두 가짜로 덮어쓴다. `rb1`에 `liked`를 보내면 `204`이고, `calls`가 `find_reaction_target`(`READER_ID`), `add_event`, `add_like`의 순서다. `ro1`에 보내면 `404`다. 대상 찾기가 `get_recommendation_repository`의 구현체로, 반응과 상태가 `get_playback_repository`의 구현체로 가는 것을 본다.
- **import.** `imported_modules`로 `app/playback/router.py`의 import를 본다. `app`으로 시작하는 이름은 `app.core`, `app.recommendation.repository`, `app.playback.repository`, `app.playback.schemas`, `app.playback.service` 안에 있다. `app.adapters`, `app.spotify`, `app.recommendation.service`, `sqlalchemy`가 없다.

### 통합 테스트 — `tests/playback/test_router_integration.py` (새 파일, `integration`)

`tests/recommendation/test_router_integration.py`의 방식을 따른다. 앱은 `create_app()`, `TestClient(app, raise_server_exceptions=False)`이고, 저장소와 트랜잭션은 실제의 것이다. "정상 상태"는 `store_normal_reactions(url)`로, 로그인 상태는 `store_normal_logins(url)`로 만든다. 세 테이블의 행은 SQL로 읽는 작은 도우미로 본다. 위치 알림을 부르지 않으므로 음원 저장소는 끼우지 않아도 된다.

- **TC-7.3.9.** 여덟 단계를 차례로 보내고 단계마다 세 테이블을 견준다. `position_ms`는 요청마다 다른 값이다. 마지막에 `playback_events`는 열세 행이고, 행마다 (선곡 ID, 종류, 위치)가 보낸 순서의 값이며, 단계마다 앞서 쌓인 행(`id`, `created_at` 포함)이 그대로다.
- **TC-7.3.10.** 세 `404`의 응답 본문이 바이트까지 같다. JSON이 아닌 본문은 `400`이다. 세 테이블에 행이 없다.
- **TC-7.3.11.** `get_playback_repository`를 실제 `PlaybackRepository`를 감싸 한 기능만 예외를 던지는 것으로 덮어쓴다(감싼 것도 `ReactionStore`를 만족한다). 세 경우 모두 `500 INTERNAL_ERROR`이고, 응답 본문에 예외의 문구가 없으며, 세 테이블에 행이 없다.
- **TC-7.3.12.** 문장은 관문을 빼고 센다. 그래서 HTTP 요청이 아니라, 테스트의 세션으로 만든 두 저장소를 `get_reaction_service(...)`에 넘겨 조립한 `service`의 `record`를 테스트의 이벤트 루프에서 부르며 `recorded_statements`로 센다. 여섯 종류마다 센다. `started`와 `completed`는 두 문장, 나머지는 세 문장 이하다. `reader`의 `likes`와 `dislikes`에 쌍의 행을 500개씩(곡 ID는 `filler-000`~`filler-499`처럼 실제 곡을 가리킬 수 없는 값) 넣은 뒤 다시 세어도 같다. 어느 문장에도 `UPDATE playback_events`나 `DELETE FROM playback_events`가 없고, 행을 잠그는 문장이 없다.
- **TC-7.3.13.** `caplog`로 `rd1`에 `liked`, `ra1`에 `disliked`를 보낼 때의 기록을 모은다. 요청마다 사용자 ID, 선곡 ID, 종류가 든 줄이 있다. 기록 전체에 `ID1`, `Song A`, `Quiet Streets`, 쿠키의 값이 없다.
- **TC-7.3.15.** SQL로 `rd2`의 서비스 열을 `abc`로 바꾼다(열 이름은 `streaming_fields()`에서 읽는다). `liked`, `disliked`, `unliked`, `undisliked`가 모두 `204`이고, `playback_events`에 네 행, `likes`와 `dislikes`에 행이 없다.

### 정적 테스트 — `tests/playback/test_structure.py` (새 파일, `unit`)

- **TC-7.3.14.** `imported_modules`와 파일의 내용을 읽어 본다.
  - `app/playback/service.py`가 import하는 `app`의 모듈은 모두 `app.core.` 아래다.
  - `app/playback/`의 `models.py`, `repository.py`, `service.py`, `schemas.py`는 다른 기능 폴더(`app.auth`, `app.books`, `app.music`, `app.recommendation`, `app.admin`, `app.spotify`)와 `app.adapters`를 import하지 않는다.
  - `app/recommendation/`의 `models.py`, `repository.py`, `service.py`, `scene_choice.py`와 `app/music/`의 모든 파일은 `app.playback`을 import하지 않는다. (`app/recommendation/router.py`는 step 7에서 `app.playback.repository`를 import하게 되므로 이 목록에 넣지 않는다.)
  - `app/playback/`에서 `spotify`라는 글자가 있는 파일은 `models.py`뿐이다.
  - `app/` 아래의 파이썬 파일 어디에도 `playback_events`의 행을 고치거나 지우는 코드가 없다. `update(PlaybackEventModel`, `delete(PlaybackEventModel`, `PlaybackEventModel.__table__.update`, `.delete`, 그리고 SQL 글자 `UPDATE playback_events`, `DELETE FROM playback_events`(대소문자 무시)를 찾는다. 독스트링과 주석은 보지 않는다(`ast`로 모듈, 클래스, 함수의 독스트링을 빼고 `tokenize`로 주석을 뺀 코드에서 찾는다). 약속을 적은 독스트링이 걸리지 않게 하되, `text("…")`에 담은 SQL 문자열은 그대로 본다. 이 검사가 실제로 잡는지, 그런 코드를 담은 임시 문자열로 판정 함수를 한 번 시험한다.
  - Epic 6의 TC-6.1.13(`tests/core/test_streaming.py`)은 고치지 않고 함께 돌린다.

## Acceptance Criteria

```bash
git log --oneline | grep "test(7-reactions): RED — 반응 기록의 경로"
uv run pytest tests/playback tests/test_main_routes.py tests/test_main_openapi.py tests/core/test_streaming.py -v
uv run pytest tests/recommendation tests/books -v   # 앞 Epic의 경로가 그대로인지
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 본문을 경로 함수의 매개변수로 받아(FastAPI가 관문보다 먼저 해석) 쿠키 없는 깨진 본문이 `400`이어도 초록이면 TC-7.3.7이 틀렸다.
- `position_ms`에 `BodyInt`를 쓰지 않아 `"1"`이나 `true`를 받아도, 상한을 빼서 `2147483648`이 `service`에 닿아도 초록이면 TC-7.3.5가 틀렸다. FastAPI의 기본 처리로 `422`가 나가도 초록이면 TC-7.3.5가 틀렸다.
- `type`을 `str`로 받고 `service`에서 소문자로 바꿔도 초록이면 TC-7.3.5가 틀렸다.
- `id`를 `str`로 받아 UUID가 아닌 값을 `404`로 내도 초록이면 TC-7.3.6이 틀렸다.
- 성공을 `200`과 빈 JSON(`null`)으로 내도, 문서의 오류에서 `404`나 `ORIGIN_MISMATCH`가 빠져도, 본문의 범위가 문서에 없어도 초록이면 TC-7.3.8이 틀렸다.
- `get_reaction_service`가 대상 찾기에 `PlaybackRepository`를 쓰거나 두 저장소를 바꿔 넣어도 초록이면 "조립"의 테스트가 틀렸다.
- 반응의 행을 따로 커밋하는 세션으로 넣어, 상태를 바꾸지 못했는데 반응의 행이 남아도 초록이면 TC-7.3.11이 틀렸다.
- 상태를 바꾸기 전에 `likes`나 `dislikes`를 읽어 문장이 넷이 되어도, 채움 행의 수에 따라 문장이 늘어도 초록이면 TC-7.3.12가 틀렸다.
- 형식에 맞지 않는 저장값 때문에 `500`이나 `404`가 나도 초록이면 TC-7.3.15가 틀렸다.
- `app/playback/service.py`가 `app.playback.repository`를 import해도, `app/playback/schemas.py`에 `spotify`를 적어도 초록이면 TC-7.3.14가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`ReactionRequest`의 필드와 제약, 경로 함수와 `get_reaction_service`의 의존성, `app/main.py`의 등록, 고친 앞 Epic의 테스트와 그 내용, 새 테스트 파일 셋과 문장을 세는 방법을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/recommendation/`의 `service.py`, `schemas.py`, `router.py`를 고치지 마라. 이유: 위치 알림의 표시는 step 7의 일이며, 한 step은 한 기능 폴더의 한 층만 다룬다.
- JSON 본문을 경로 함수의 매개변수로 선언하지 마라. 이유: FastAPI가 관문보다 먼저 본문을 해석해, 로그인하지 않은 요청의 깨진 본문에 `400`이 나간다(ADR-076).
- 경로에서 선곡 기록을 찾거나 상태를 판단하지 마라. 이유: 대상과 `404`는 `service`가 정한다. 경로는 형식을 받아 넘기기만 한다.
- 경로나 `service`에서 `try`로 예외를 잡아 `204`로 답하지 마라. 이유: 상태를 바꾸지 못했는데 성공으로 보이면 안 된다(ADR-072, ADR-077).
- 이 경로를 `PUBLIC_ROUTES`에 넣거나 관문을 빼지 마라. 이유: 반응은 로그인한 사용자의 것이다(API.md 2.2절).
- `app/playback/`의 `router.py`, `schemas.py`, `service.py`, `repository.py`에 `spotify`나 `spotify_track_id`를 적지 마라. 이유: `app/playback/`에서 `spotify`라는 글자가 있는 파일은 `models.py` 하나다(ADR-075, TC-7.3.14).
- `app/core/ports.py`, `app/playback/service.py`, `app/playback/repository.py`, `app/recommendation/repository.py`를 고치지 마라. 이유: 포트, `service`, 저장소는 앞의 step이 확정했다. 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- `tests/test_main_routes.py`, `tests/test_main_openapi.py`에서 이 경로를 더하는 것 말고 다른 단언을 고치지 마라. 이유: 앞 Epic의 테스트는 그 Epic의 계약을 지키는 장치다(Epic 문서 "못 박을 것").
- `docs/` 아래의 문서와 `README.md`를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 실제 곡을 가리킬 수 있는 Spotify 트랙 ID를 지어내지 마라. 테스트에는 `ID1`, `ID2`와 형식에 맞지 않는 채움 값만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
