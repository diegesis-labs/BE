# Step 6: reading-progress-core

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(관문이 본문의 검사보다 먼저라는 항목, 요청 본문의 정수 항목, 32비트와 64비트를 넘는 값의 항목, 앞 Epic의 테스트를 고칠 수 있는 목록), S6.2의 T6.2.2와 T6.2.3, S6.2의 "못 박을 것"(범위 위반의 `400`을 만드는 함수는 하나라는 항목)
- `docs/backlog/epic-6/testcase.md` — 문서의 머리, TC-6.2.6, TC-6.2.7, TC-6.2.8(이 step이 만드는 도구를 step 9가 이 케이스들에 쓴다), TC-6.4.30(위치 알림도 같은 도구를 쓴다)
- `docs/API.md` 2.3절(에러 응답, `VALIDATION_ERROR`의 `detail`), 2.4절(출처 확인), 4.7절(읽은 위치의 저장이 `400`으로 응답하는 두 경우)
- `docs/ADR.md` — **ADR-076**(JSON 본문을 받는 경로는 본문을 관문 뒤에 읽는다. 이 step의 `app/core/json_body.py`가 그 결정의 구현이다), **ADR-052**(OpenAPI 문서에 오류를 싣는 방법), **ADR-057**(검증이 실패할 수 없는 경로의 문서), **ADR-070**(읽기 포트 `BookReader`에 쓰기를 더하지 않는다), **ADR-072**(검증의 순서), **ADR-029**(core는 기능 폴더를 import하지 않는다)
- `app/core/errors.py` — `AppError`, `_VALIDATION_ERROR_MESSAGE`, `_handle_validation_error`와 `_field_of`(검증 실패가 `detail`의 `field`와 `reason`이 되는 방식), `raises`가 함수에 속성을 붙이는 방식, `_add_documented_errors`가 경로와 그 의존성을 도는 방식(`iter_route_contexts`, `_raised_on`), `_replace_fastapi_validation_responses`, `validation_error_openapi_response`
- `app/core/schemas.py`, `tests/core/test_schemas.py` — `PathInt`와 그 테스트(받는 표기와 거부하는 표기를 매개변수로 돌리고 OpenAPI의 타입을 보는 방식)
- `app/core/ports.py` — `BookReader`와 그 레코드, 독스트링에 약속을 적는 방식. step 1이 더한 선언은 그대로 둔다
- `tests/core/test_ports.py` — 포트의 목록, 공개 메서드, 레코드의 필드, "가짜가 포트를 만족한다"를 보는 방식, `PORTS_ALLOWED_IMPORTS`. step 1이 더한 단언은 그대로 둔다
- `tests/core/test_errors.py` — `build_app()`이 `create_app()`에 테스트용 경로를 붙이는 방식, 형식 검사의 `400`을 단언한 테스트(`test_invalid_query_value_returns_validation_error`), `SAME_ORIGIN`
- `app/admin/router.py`의 머리말 — 본문을 경로 함수의 매개변수로 받지 않는 선례와 그 이유
- `app/main.py` — `create_app()`이 `register_error_handlers(app)`를 부르는 자리
- `tests/support/books.py`의 `FakeBookReader`, `tests/support/test_books.py` — 가짜가 호출을 `calls`에 남기는 방식과 가짜의 약속을 확인하는 테스트의 관례

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

읽은 위치(S6.2)와 위치 알림(S6.4)이 함께 쓰는 공통 층의 도구 다섯을 만든다. 읽은 위치의 포트, 범위 위반의 오류, 본문의 정수 타입, JSON 본문을 관문 뒤에 읽는 의존성, 포트의 가짜다. 이 step은 `app/core/`, `app/main.py`의 한 줄, 그 테스트만 고친다. 모델, 저장소, `service`, 경로는 뒤의 step이 만든다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다(아래의 테스트 파일 전부와 가짜). import가 되도록 `app/core/ports.py`에 선언을 더하고, `app/core/errors.py`의 `range_validation_error`와 `app/core/json_body.py`의 세 함수는 시그니처만 두고 몸통을 `raise NotImplementedError`로 둔다. `BodyInt`는 제약이 없는 `int`로 둔다. `app/core/json_body.py`는 `tests/core/test_json_body.py`를 먼저 만든 뒤에 만든다(TDD 가드가 그 테스트 파일을 찾는다). **이때 `create_app()`은 `document_json_bodies`를 아직 부르지 않는다.** 몸통이 `NotImplementedError`인 함수를 앱 조립에서 부르면 이 step과 관계없는 테스트까지 모두 깨진다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`). 포트와 가짜의 테스트는 선언과 가짜가 함께 들어가므로 이때 이미 초록이어도 된다.
3. 그 상태를 `test(6-position): RED — 읽은 위치의 포트와 본문 검증의 공통 도구`로 커밋한다. 이 커밋에는 세 함수의 구현과 `BodyInt`의 제약이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/core/ports.py`에 더할 것

```python
@dataclass(frozen=True)
class ReadingPosition:
    chapter_no: int
    first_sentence_idx: int


class ReadingProgressStore(Protocol):
    async def save_position(
        self, user_id: UUID, book_id: str, position: ReadingPosition
    ) -> None: ...

    async def get_position(self, user_id: UUID, book_id: str) -> ReadingPosition | None: ...
```

독스트링에 아래의 약속을 적는다.

- 읽은 위치는 **사용자와 책의 쌍마다 하나**다. `save_position`은 그 쌍의 값이 없으면 넣고 있으면 바꾼다. 다른 사용자나 다른 책의 값은 건드리지 않는다.
- `get_position`은 그 쌍의 값을 돌려주고, 저장한 적이 없으면 `None`을 돌려준다. 예외를 던지지 않는다. 저장된 값을 그대로 돌려주며, 그 값이 책의 최신 버전의 범위 안인지는 가리지 않는다(가리는 일은 `service`가 한다).
- `save_position`은 검증을 마친 값만 받는다. 책이나 챕터가 있는지, 문장 인덱스가 범위 안인지를 포트가 다시 확인하지 않는다.
- 구현은 커밋하지 않는다. 트랜잭션은 요청마다의 세션이 끝낸다.
- 이 포트는 책을 읽는 포트 `BookReader`와 따로다. `BookReader`에 쓰는 기능을 더하지 않는다(ADR-070).
- `ports.py`가 import하는 모듈은 지금 그대로다(`PORTS_ALLOWED_IMPORTS`). 메서드의 이름이 `BookStore`, `BookReader`, `BookInspector`의 것과 겹치지 않아야 한다. 책 저장소 하나가 이 포트들을 함께 구현한다.

### `app/core/errors.py`에 더할 것

```python
@dataclass(frozen=True)
class FieldProblem:
    field: str    # 어긋난 요청 필드의 이름. 예: "first_sentence_idx"
    reason: str   # 사람이 읽는 이유

def range_validation_error(*problems: FieldProblem) -> AppError: ...
```

- 본문의 값이 형식에는 맞지만 범위를 벗어났을 때의 `400 VALIDATION_ERROR`를 만든다. **만들어 돌려준다. 던지지 않는다.** 부르는 쪽이 `raise range_validation_error(...)`로 쓴다.
- 돌려주는 `AppError`는 `status_code`가 `400`, `code`가 `"VALIDATION_ERROR"`, `message`가 형식 검사의 `400`과 같은 값(`_VALIDATION_ERROR_MESSAGE`. 문구를 다시 적지 않고 그 상수를 쓴다)이다. `detail`은 받은 순서대로의 `{"field": ..., "reason": ...}` 사전의 목록이다. 그래서 응답의 모양이 FastAPI의 형식 검사가 내는 `400`과 같다(API.md 2.3절).
- 문제를 하나도 받지 않으면 `ValueError`를 올린다. `detail`이 빈 검증 오류는 내지 않는다.
- `detail`에는 `FieldProblem` 객체가 아니라 사전을 담는다(JSON으로 바꿀 수 있어야 한다).
- **이 오류를 위한 `ErrorKind`를 만들지 않고, `raises`로 문서에 적게 하지도 않는다.** 이유: 문서의 `400`은 본문을 받는 경로에 이미 실린다(아래의 `json_body_openapi`와 문서를 고치는 코드). 같은 상태 코드를 `raises`로 또 적으면 `_add_documented_errors`가 `RuntimeError`를 낸다.
- 이 함수는 읽은 위치의 저장(step 8)과 위치 알림(step 16)이 함께 쓴다. 범위 위반의 `400`을 만드는 함수는 이것 하나다. 필드의 이름이나 범위의 규칙을 이 함수가 알지 않는다.

### `app/core/schemas.py`에 더할 것

```python
BodyInt = ...   # 요청 본문의 정수. JSON의 정수만 받는다
```

- JSON의 정수만 받는다. 문자열 `"1"`, `true`, `false`, `1.5`, `1.0`, `1e2`, `null`은 검증에 실패한다. Pydantic의 엄격한 정수(`Annotated[int, Field(strict=True)]`)가 이 동작이다.
- **범위의 제약을 두지 않는다.** `0`, `-1`, `2147483648`, `9223372036854775808`, 38자리의 정수를 모두 받는다. 이유: 없는 챕터의 번호는 `400`이 아니라 `404`이고(ADR-072), 그것을 가리는 곳은 `service`다. 여기서 "1 이상"이나 32비트의 상한을 걸면 `404`여야 할 요청이 `400`으로 끝난다.
- OpenAPI 문서에서 타입이 `integer`이고 `minimum`, `maximum`이 없다.
- 독스트링이나 주석에 `PathInt`와의 차이를 적는다. `PathInt`는 주소의 글자를 정수로 읽고, `BodyInt`는 JSON이 이미 정수인 값만 받는다.

### `app/core/json_body.py` (새 파일)

경로 함수가 Pydantic 모델을 본문 매개변수로 받으면, FastAPI는 의존성(관문)을 풀기 전에 본문을 JSON으로 해석한다. 그래서 로그인하지 않은 요청이 깨진 JSON을 보내면 `401`이 아니라 `400`이 나간다. 이 모듈은 본문을 의존성으로 읽어 관문 뒤에 검증하게 한다(ADR-076).

```python
def json_body[M: BaseModel](model: type[M]) -> Callable[[Request], Coroutine[Any, Any, M]]: ...
def json_body_openapi(model: type[BaseModel]) -> dict[str, Any]: ...
def document_json_bodies(app: FastAPI) -> None: ...
```

경로는 이렇게 쓴다(step 9와 위치 알림의 경로가 이 모양으로 쓴다. 이 step은 테스트용 경로에만 쓴다).

```python
@router.put("/{book_id}/last-position", status_code=204, openapi_extra=json_body_openapi(LastPositionRequest))
async def save(book_id: str, body: Annotated[LastPositionRequest, Depends(json_body(LastPositionRequest))]) -> None: ...
```

못 박을 것:

- **`json_body(model)`.** FastAPI의 의존성으로 쓸 함수를 만들어 돌려준다. 그 함수는 **`Request` 하나만** 매개변수로 받는다. Pydantic 모델, `Body`, `Form`을 매개변수로 받지 않는다(받으면 FastAPI가 다시 관문보다 먼저 본문을 해석한다).
  - 요청의 본문을 읽어(`await request.body()`) JSON으로 해석한다. **JSON으로 해석되지 않는 본문**(깨진 JSON `{not json`, 빈 본문, UTF-8이 아닌 바이트, 해석기가 감당하지 못하게 깊이 중첩된 본문)은 `fastapi.exceptions.RequestValidationError`로 올린다. 오류 항목의 `type`은 `json_invalid`, `loc`의 첫 요소는 `"body"`다. 그래서 응답은 `400 VALIDATION_ERROR`이고 `detail`의 `field`가 빈 문자열이다(`_field_of`가 `json_invalid`를 그렇게 다룬다).
  - 해석한 값을 `model.model_validate(값)`으로 검증한다. 실패하면 Pydantic의 오류 항목마다 `loc`의 맨 앞에 `"body"`를 붙여 `RequestValidationError`로 올린다. 그래서 필드가 빠졌거나 타입이 틀린 본문의 `detail`은 `field`가 그 필드의 이름이고, 객체가 아닌 본문(목록, `null`, 문자열)은 `field`가 빈 문자열이다.
  - 성공하면 `model`의 인스턴스를 돌려준다.
  - **응답을 직접 만들지 않는다.** `AppError`를 던지거나 `error_response`를 부르지 않는다. 예외를 응답으로 바꾸는 곳은 `_handle_validation_error` 하나다. 그래야 FastAPI의 형식 검사가 내는 `400`과 모양이 같다.
  - `Content-Type` 헤더를 보지 않는다. 다른 사이트에서 온 상태를 바꾸는 요청은 출처 확인이 관문보다도 먼저 거절한다(API.md 2.4절).
  - 본문이나 받은 값을 로그에 남기지 않는다.
- **형식 클래스의 제한.** `model.model_json_schema()`에 `$defs`가 생기는 형식(다른 모델을 품은 형식)은 받지 않는다. `json_body(model)`과 `json_body_openapi(model)`은 그런 형식을 받으면 **부르는 때에** `ValueError`를 올린다. 이유: 이번에 받는 본문은 정수 필드만 있는 평평한 형식이며, 쓰이지 않는 중첩의 처리는 검증되지 않은 채 남는다.
- **`json_body_openapi(model)`.** 경로의 `openapi_extra`에 넘길 사전을 만든다. 정확히 아래의 모양이다.

  ```python
  {
      "requestBody": {
          "required": True,
          "content": {"application/json": {"schema": {"$ref": "#/components/schemas/<model.__name__>"}}},
      },
      "responses": {"400": validation_error_openapi_response()},
  }
  ```

  - 요청 본문의 스키마를 이름 있는 `components` 스키마로 가리킨다. 프론트엔드가 이 문서에서 타입을 만들기 때문이다(API.md 1절).
  - `400`을 함께 싣는다. ADR-076은 `400`을 문서를 고치는 코드가 싣는다고 적으며, 경로 매개변수가 있는 경로에서는 그대로다(FastAPI가 실은 `422`를 그 코드가 `400`으로 바꾸고, 이미 있는 같은 내용의 `400`은 그대로 남는다). 이 함수가 `400`을 함께 주는 것은 경로 매개변수도 쿼리도 없는 경로에서 빠지지 않게 하기 위해서다. 그런 경로에는 FastAPI가 `422`를 싣지 않아 바꿀 것이 없다. ADR-076과 어긋나는 것이 아니므로 이것으로 멈추지 않는다.
- **`document_json_bodies(app)`.** `app.openapi`를 감싸, 문서에 실리는 경로가 거치는 의존성(의존성의 의존성 포함) 가운데 `json_body(model)`이 만든 것을 찾아 `components.schemas[model.__name__]`에 `model.model_json_schema()`를 넣는다.
  - 찾는 방법은 `raises`와 `_add_documented_errors`가 본보기다. `json_body`가 만든 함수에 형식 클래스를 속성으로 붙여 두고, `iter_route_contexts(app.routes)`로 경로를 돌며 `route.dependant`의 의존성을 따라간다. 모듈 수준의 등록표(전역 변수)에 형식 클래스를 모아 두지 않는다. 테스트가 만드는 앱의 형식이 다른 앱의 문서에 새어 들어간다.
  - `components`에 같은 이름의 **다른** 스키마가 이미 있으면 `RuntimeError`를 올린다. 조용히 덮지 않는다.
  - FastAPI는 문서를 한 번 만들어 같은 객체를 돌려주므로, 여러 번 불려도 결과가 같게 쓴다.
  - `json_body`를 쓰는 경로가 하나도 없는 앱의 문서는 이 함수가 바꾸지 않는다.
- 이 파일이 import하는 것은 표준 라이브러리, `fastapi`, `pydantic`, `app.core.errors`뿐이다. 기능 폴더와 `app/adapters/`, `app.core.config`를 import하지 않는다.
- 모듈의 독스트링에 이 모듈이 있는 이유(관문이 본문의 검사보다 먼저다, ADR-076), 쓰는 방법(위의 두 줄), "본문을 경로 함수의 매개변수로 선언하지 않는다"를 적는다.

### `app/main.py`

`create_app()`이 `register_error_handlers(app)` 다음에 `document_json_bodies(app)`를 한 번 부른다. 왜 부르는지를 그 줄 위에 주석으로 적는다. 이 파일에서 고치는 것은 이 한 줄과 import뿐이다.

### 가짜 — `tests/support/reading_progress.py` (새 파일)

```python
class FakeReadingProgressStore:
    positions: dict[tuple[UUID, str], ReadingPosition]   # (user_id, book_id) -> 값
    calls: list[tuple[Any, ...]]

    def __init__(self, positions: Mapping[tuple[UUID, str], ReadingPosition] | None = None) -> None: ...
    async def save_position(self, user_id: UUID, book_id: str, position: ReadingPosition) -> None: ...
    async def get_position(self, user_id: UUID, book_id: str) -> ReadingPosition | None: ...
```

- 받은 호출을 순서대로 `calls`에 남긴다. `("save_position", user_id, book_id, position)`, `("get_position", user_id, book_id)`의 꼴이다.
- 사용자와 책의 쌍마다 값 하나를 가진다. 저장하면 그 쌍의 값만 바뀐다. 없는 쌍을 읽으면 `None`이다.
- 생성자에 넘긴 사전을 그대로 쥐지 않고 복사한다.
- 가짜의 약속은 `tests/support/test_reading_progress.py`가 확인한다. 저장한 값이 읽히는 것, 같은 쌍에 다시 저장하면 바뀌는 것, 다른 사용자와 다른 책의 값이 서로 섞이지 않는 것, 없는 쌍이 `None`인 것, 호출이 순서대로 남는 것을 본다.

### 테스트

모두 `unit` 테스트다. 데이터베이스를 쓰지 않는다. 앱이 필요한 테스트는 `tests/core/test_errors.py`처럼 `create_app()`에 `/api/_test/` 아래의 테스트용 경로를 붙여 쓴다. 상태를 바꾸는 요청에는 `Origin` 헤더를 붙인다(`SAME_ORIGIN`).

**`tests/core/test_errors.py`에 더할 것 (T6.2.3)**

- `range_validation_error(FieldProblem("first_sentence_idx", "이유"))`가 돌려주는 값이 `AppError`이고, `status_code`가 `400`, `code`가 `"VALIDATION_ERROR"`, `detail`이 정확히 `[{"field": "first_sentence_idx", "reason": "이유"}]`다.
- 문제 둘을 넘기면 `detail`이 받은 순서의 항목 둘이다.
- 하나도 넘기지 않으면 `ValueError`다.
- **모양이 형식 검사의 `400`과 같다.** 테스트용 경로 둘을 둔다. 하나는 `range_validation_error(...)`를 던지고, 하나는 정수 쿼리 매개변수를 받는다. 앞의 경로를 부른 응답과, 뒤의 경로에 정수가 아닌 값을 준 응답을 견준다. 둘 다 상태가 `400`이고, 본문의 키가 정확히 `{code, message, detail}`이며, `code`와 `message`가 서로 같고, `detail`이 목록이며 항목마다 키가 정확히 `{field, reason}`이고 두 값이 문자열이다.

**`tests/core/test_schemas.py`에 더할 것 (`BodyInt`)**

`PathInt`의 테스트와 같은 방식이다. `BodyInt` 필드 하나(`value`)를 가진 형식을 `json_body`로 받는 테스트용 경로를 두고, 받은 값을 응답으로 되돌린다.

- 받는 표기(본문을 바이트로 보낸다): `{"value": 1}`, `0`, `-1`, `2147483648`, `9223372036854775808`, 38자리의 정수. 경로 함수가 받은 값이 보낸 정수와 같다.
- 거부하는 표기: `"1"`, `true`, `false`, `1.5`, `1.0`, `1e2`, `null`. 모두 `400 VALIDATION_ERROR`이고 `detail`의 `field`가 `value`이며, 경로 함수가 불리지 않는다.
- OpenAPI 문서에서 그 필드의 스키마가 `type`이 `integer`이고 `minimum`, `maximum`, `exclusiveMinimum`이 없다.

**`tests/core/test_json_body.py` (새 파일)**

테스트용 라우터에 **관문 구실을 하는 의존성**을 `dependencies`로 건다(정해 둔 헤더가 없는 요청에 `AppError(401, ...)`을 올리고, 불린 것을 기록한다). 그 아래에 정수 필드 둘을 가진 형식을 `json_body`로 받는 경로를 둔다. 경로 매개변수가 있는 경로 하나와 없는 경로 하나를 둔다.

- **관문이 먼저다.** 관문을 통과하지 못하는 요청으로 깨진 JSON(`{not json`)을 보내면 `401`이다. `400`이 아니다. 빈 본문, UTF-8이 아닌 바이트, 타입만 틀린 본문(`{"a": "1", "b": 0}`), 빈 객체에서도 `401`이다. 경로 함수가 불리지 않는다. **깨진 JSON의 경우를 빼지 않는다.** 타입만 틀린 본문은 본문을 매개변수로 받는 틀린 구현에서도 `401`이 나오므로, 그것만으로는 이 규칙을 확인하지 못한다.
- **관문을 통과한 뒤의 JSON이 아닌 본문.** `{not json`, 빈 본문, `b"\xff"`, `[`를 십만 번 이은 본문은 모두 `400 VALIDATION_ERROR`이고, `detail`이 항목 하나이며 그 `field`가 빈 문자열이고 `reason`이 비어 있지 않은 문자열이다. `500`이 아니다.
- **형식에 맞지 않는 본문.** 빈 객체는 `detail`의 `field`가 두 필드의 이름이다(선언한 순서). 필드 하나만 있는 본문은 빠진 필드의 이름이다. 타입이 틀린 본문은 그 필드의 이름이다. 목록 `[]`, `null`, `"1"`은 `field`가 빈 문자열이다. 모두 `400`이고 `422`가 아니며, 경로 함수가 불리지 않는다.
- **본문 매개변수와 같은 모양.** 같은 형식을 FastAPI의 본문 매개변수로 받는 견줄 경로를 관문 없이 하나 둔다. 빈 객체와 타입이 틀린 본문을 두 경로에 보내면 응답의 상태와 본문이 통째로 같다.
- **맞는 본문.** 경로 함수가 형식의 인스턴스를 받고 값이 보낸 것과 같다. `Content-Type` 헤더가 없거나 `text/plain`이어도 받는다.
- **문서.** `json_body_openapi(model)`을 `openapi_extra`로 준 두 경로 모두에서, 문서의 `requestBody`가 `required`이고 `application/json`의 스키마가 `#/components/schemas/<형식의 이름>`을 가리키며, `components.schemas`의 그 이름의 스키마가 `model.model_json_schema()`와 통째로 같다. 응답에 `400`이 있고 그것이 `ValidationErrorResponse`를 가리키며, `422`가 없다. 문서를 두 번 읽어도 같다. `json_body_openapi(model)`이 돌려준 사전의 키가 정확히 `requestBody`와 `responses`다.
- **이름이 겹치면 실패한다.** 이름이 같고 필드가 다른 클래스 둘을 만들어, 하나는 어느 경로의 `response_model`로, 하나는 `json_body`로 쓰는 앱의 문서를 만들면 `RuntimeError`가 올라온다.
- **중첩된 형식.** 다른 모델을 필드로 가진 형식을 `json_body`와 `json_body_openapi`에 넘기면 `ValueError`다.
- **실제 앱에 걸려 있다.** `create_app()`으로 만든 앱에 `json_body`를 쓰는 경로를 붙였을 때 위의 `components` 단언이 통과한다(테스트가 `document_json_bodies`를 따로 부르지 않는다). `json_body`를 쓰는 경로가 없는 앱에서는 문서가 바뀌지 않는다. 같은 경로를 가진 새 `FastAPI()` 앱 둘을 만들어 하나에만 `document_json_bodies`를 걸었을 때 두 문서가 같다.
- **의존.** `app/core/json_body.py`가 import하는 `app/`의 모듈이 `app.core.errors`뿐이다(`tests/support/imports.py`의 `imported_modules`).

**`tests/core/test_ports.py`에 더할 것 (T6.2.2의 선언)**

기존 단언은 고치지 않고 아래를 더한다. 이 파일은 앞 Epic의 테스트 가운데 고칠 수 있는 목록에 있다.

- 포트의 목록을 보는 테스트(`test_ports_module_declares_store_ports`)의 집합에 `ReadingProgressStore`를 더한다.
- `ReadingProgressStore`의 공개 메서드가 정확히 `save_position`, `get_position`이고, 둘 다 코루틴 함수이며, 매개변수의 이름이 순서대로 `user_id`, `book_id`, `position`과 `user_id`, `book_id`다.
- `ReadingPosition`의 필드가 순서대로 `chapter_no`, `first_sentence_idx`이고 타입이 둘 다 `int`이며, 값을 바꿀 수 없다(frozen).
- `FakeReadingProgressStore`가 `ReadingProgressStore`를 만족한다(이 파일이 다른 가짜에 쓰는 방식 그대로).
- `test_book_reader_has_only_the_three_reader_methods`는 그대로 둔다. 이 테스트가 "`BookReader`에 쓰는 기능이 없다"를 지킨다.
- `PORTS_ALLOWED_IMPORTS`는 그대로다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_errors.py tests/core/test_schemas.py tests/core/test_json_body.py tests/core/test_ports.py tests/support/test_reading_progress.py -v
git log --oneline | grep "test(6-position): RED — 읽은 위치의 포트와 본문 검증의 공통 도구"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 관문을 통과하지 못하는 요청이 깨진 JSON(`{not json`)을 보냈을 때 `400`이 나가도 초록이면 틀렸다. `json_body`가 돌려주는 함수가 Pydantic 모델을 매개변수로 받게 만들면 이렇게 된다.
- 관문보다 본문이 먼저인지를 타입만 틀린 본문으로만 시험해도 초록이면 틀렸다. 그 본문은 틀린 구현에서도 `401`이다.
- 관문을 통과한 뒤의 깨진 JSON, 빈 본문, UTF-8이 아닌 바이트가 `500`이거나 `422`여도, `detail`의 `field`가 빈 문자열이 아니어도 초록이면 틀렸다.
- `json_body`가 `AppError`를 직접 만들어 형식 검사의 `400`과 다른 모양(`detail`이 문자열이거나, 항목의 키가 `loc`과 `msg`)으로 응답해도 초록이면 틀렸다.
- `BodyInt`가 `"1"`이나 `true`를 정수로 받아도, `1.0`을 `1`로 받아도 초록이면 틀렸다. `BodyInt`에 "1 이상"이나 32비트의 상한이 걸려 `0`, `-1`, `9223372036854775808`을 거부해도 초록이면 틀렸다.
- 문서의 요청 본문이 형식 클래스와 다른 스키마를 가리켜도(필드가 빠졌거나 타입이 `string`), `$ref`가 가리키는 이름이 `components`에 없어도, `400`이 빠져 있어도(경로 매개변수가 없는 경로에서 드러난다), `422`가 남아 있어도 초록이면 틀렸다.
- `create_app()`이 `document_json_bodies`를 부르지 않아도 초록이면 틀렸다.
- `range_validation_error`가 `detail`을 사전 하나로(목록이 아니게) 담아도, `message`를 다른 문구로 적어도, 문제를 받은 순서와 다르게 담아도, 하나도 받지 않았을 때 빈 `detail`의 오류를 돌려줘도 초록이면 틀렸다.
- `FakeReadingProgressStore`가 사용자를 가리지 않고 책 ID로만 값을 쥐어도 초록이면 가짜의 테스트가 틀렸다.
- `BookReader`에 쓰는 메서드를 더해도 초록이면 `test_ports.py`가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`app/core/ports.py`의 `ReadingPosition`과 `ReadingProgressStore`의 두 메서드, `app/core/errors.py`의 `FieldProblem`과 `range_validation_error`(돌려주고 던지지 않는다는 것), `app/core/schemas.py`의 `BodyInt`, `app/core/json_body.py`의 세 함수와 경로에서 쓰는 두 줄의 모양, `create_app()`이 `document_json_bodies`를 부른다는 것, `tests/support/reading_progress.py`의 `FakeReadingProgressStore`와 `calls`의 모양, `tests/core/test_ports.py`에 더한 단언을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/books/`, `app/admin/`, `migrations/`를 고치지 마라. 이유: 모델, 저장소, `service`, 경로는 뒤의 step이며, 한 step은 한 층만 다룬다.
- `PUT /api/books/{book_id}/last-position` 경로나 그 요청 형식을 만들지 마라. 이유: step 9의 일이다. 이 step은 `json_body`를 테스트용 경로에만 쓴다.
- `BookReader`에 쓰는 기능을 더하지 마라. 이유: 읽기 포트와 쓰기 포트는 따로다(ADR-070).
- `BodyInt`에 범위의 제약(`ge`, `le`)을 걸지 마라. 이유: 없는 챕터의 번호는 `404`이고, 범위 밖의 문장 인덱스는 챕터를 찾은 뒤에 가린다(ADR-072).
- `json_body`가 만드는 함수가 Pydantic 모델, `Body`, `Form`을 매개변수로 받게 하지 마라. 이유: FastAPI가 관문보다 먼저 본문을 해석한다(ADR-076).
- FastAPI의 요청 클래스나 경로 클래스를 바꿔서(`route_class`, `Request`의 하위 클래스) 같은 일을 하지 마라. 이유: FastAPI가 본문을 다루는 내부 순서에 기대는 방식은 고르지 않았다(ADR-076).
- `range_validation_error`를 위한 `ErrorKind`를 만들거나 `raises`에 넘기지 마라. 이유: 문서의 `400`은 이미 실리며, 겹치면 문서를 만드는 코드가 실패한다.
- 형식 클래스를 모듈 수준의 등록표에 모으지 마라. 이유: 앱이 여럿인 테스트에서 한 앱의 형식이 다른 앱의 문서에 들어간다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약과 ADR-076은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 앞 Epic의 테스트는 `tests/core/test_ports.py`, `tests/core/test_errors.py`, `tests/core/test_schemas.py`에 단언을 **더하기만** 한다. 그 밖의 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춰라. 이유: 고칠 수 있는 테스트의 목록은 Epic 문서가 정한다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 본문을 통째로 견주던 것을 상태 코드만 보게). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
