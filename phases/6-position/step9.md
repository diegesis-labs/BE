# Step 9: last-position-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(새 경로를 관문 없이 열지 않는다, 관문과 출처 확인은 본문을 검사하거나 다른 테이블을 읽기 전에 끝난다, 값이 없는 필드는 `null`로 담는다, 32비트와 64비트를 넘는 값과 U+0000이 든 `book_id`, 요청 본문의 정수, 앞 Epic의 테스트를 고칠 수 있는 목록), S6.2의 T6.2.5, S6.2의 "못 박을 것" 전부
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태", "문장의 수를 세는 케이스는 관문이 보내는 문장을 빼고 센다", 상태를 바꾸는 요청의 `Origin`), TC-6.2.6, TC-6.2.7, TC-6.2.8, TC-6.2.9, TC-6.2.10, TC-6.2.11
- `docs/API.md` 2.2절(로그인 상태와 `401`, `403`), 2.3절(에러 응답, `VALIDATION_ERROR`의 `detail`), 2.4절(출처 확인), 4.5절(책 정보의 `last_position`), 4.7절(`PUT /api/books/{book_id}/last-position`의 요청, 응답, 동작 순서)
- `docs/ADR.md` — **ADR-076**(JSON 본문을 받는 경로는 본문을 관문 뒤에 읽는다), **ADR-072**(검증의 순서), **ADR-070**(코드의 배치), **ADR-052**(문서에 오류를 싣는 방법), **ADR-054**(없는 대상과 담을 수 없는 값은 `404`), **ADR-027**(출처 확인)
- `app/core/json_body.py`, `tests/core/test_json_body.py` — step 6이 만든 `json_body`, `json_body_openapi`와 그것을 경로에 쓰는 모양, 관문이 먼저임을 본 테스트
- `app/core/schemas.py`의 `BodyInt`, `app/core/errors.py`의 `raises`, `NOT_FOUND`, `range_validation_error`(step 6)
- `app/books/service.py` — step 8이 만든 `BookWithPosition`, `get_book(book_id, user_id)`, `save_last_position`
- `app/books/router.py` — step 8이 고친 `get_reading_progress_store`, `get_book_read_service`, 책 정보의 경로, 머리말
- `app/books/schemas.py` — `LastPosition`, `BookResponse`, 머리말의 규칙(기본값을 두지 않는다)
- `app/books/repository.py` — step 7이 만든 `save_position`, `get_position`
- `tests/books/test_router.py` — 가짜 저장소와 `FakeAuthStore`를 끼운 앱, 토큰과 `auth_store` fixture, `assert_error`, 관문이 검사보다 먼저임을 본 테스트(`test_gate_comes_before_the_chapter_no_check`), 문서를 본 테스트
- `tests/books/test_router_integration.py` — `execute`, `add_login`, `client` fixture, `get`, `book_body`, 문서와 실제 응답을 견준 테스트
- `tests/admin/test_router.py` — 상태를 바꾸는 요청에 `Origin`을 붙이는 방식과 출처가 다른 요청을 시험하는 방식
- `tests/test_main_routes.py` — `EXPECTED_ROUTES`, `PUBLIC_ROUTES`, `test_origin_check_detector_reports_routes_without_origin_check`
- `tests/test_main_openapi.py` — `EXPECTED_ERRORS`, `USER_GATE_ERRORS`
- `tests/support/openapi.py`(`operation`, `documented_errors`, `resolve`, `conforms_to_documented_error`), `tests/support/statements.py`(`recorded_statements`), `tests/support/settings.py`(`TEST_FRONTEND_URL`), `tests/support/books.py`(`store_book`, `FakeBookReader`), `tests/support/reading_progress.py`(step 6과 7이 만든 가짜와 `BOOK_A`, `BOOK_B`, `book_with_chapters`)
- `tests/books/test_service_last_position.py` — step 8이 `service`의 규칙을 본 테스트(같은 값을 경로에서 다시 본다)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

읽은 위치를 저장하는 경로 `PUT /api/books/{book_id}/last-position`과 그 요청 형식을 만들고, 경로와 OpenAPI 문서의 테스트를 쓴다. `service`의 규칙(step 8)과 저장소(step 7)는 고치지 않는다.

이 step의 테스트에는 통합 테스트가 있다. testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

### `app/books/schemas.py`

```python
class LastPositionRequest(BaseModel):
    chapter_no: BodyInt
    first_sentence_idx: BodyInt
```

- 두 필드는 `app/core/schemas.py`의 `BodyInt`다. JSON의 정수만 받고(`"1"`, `true`, `1.5`, `null`은 검증 실패), **범위의 제약이 없다.** `0`, `-1`, `2147483648`, `9223372036854775808`은 형식에 맞는 값이다. 없는 챕터는 `service`가 `404`로 가린다.
- 두 필드 모두 필수이고 기본값이 없다.
- 다른 모델을 품지 않는다(`json_body`가 중첩된 형식을 받지 않는다).
- `LastPosition`의 독스트링처럼 지금의 사실과 어긋난 설명이 있으면 지금의 사실로 고친다(읽은 위치는 `PUT /api/books/{book_id}/last-position`으로 저장한 값이다). 이전에 어땠는지는 적지 않는다.

### `app/books/router.py`

```python
@router.put(
    "/{book_id}/last-position",
    status_code=204,
    openapi_extra=json_body_openapi(LastPositionRequest),
)
@raises(NOT_FOUND)
async def save_last_position(
    book_id: str,
    body: Annotated[LastPositionRequest, Depends(json_body(LastPositionRequest))],
    user: Annotated[CurrentUser, Depends(require_user)],
    service: BookReadServiceDependency,
) -> None: ...
```

못 박을 것:

- **관문과 출처 확인이 본문보다 먼저다.** 관문은 지금처럼 라우터의 `dependencies`가 건다. 본문은 **경로 함수의 매개변수로 직접 받지 않고** `json_body(LastPositionRequest)`를 의존성으로 받는다(ADR-076). `body: LastPositionRequest`로 적으면 FastAPI가 관문보다 먼저 본문을 JSON으로 해석해, 로그인하지 않은 요청의 깨진 JSON에 `401`이 아니라 `400`이 나간다.
- **검증의 순서는 형식(`400`), 책과 챕터(`404`), 범위(`400`)다**(ADR-072). 형식은 `json_body`가, 나머지는 `service.save_last_position`이 가린다. 경로 함수는 본문의 두 값을 `ReadingPosition`에 담아 `service.save_last_position(book_id, user.id, position)`을 부르기만 한다. 책을 찾거나 범위를 검사하는 코드를 경로에 두지 않는다.
- **성공 응답은 `204`이고 본문이 없다.** 저장한 값을 되돌려 주지 않는다.
- **문서.** 이 경로의 문서에 `204`, `400`, `401`, `403`(`NOT_ALLOWED`, `ORIGIN_MISMATCH`), `404`, `500`이 실린다. `404`는 `@raises(NOT_FOUND)`가, `401`과 `403`의 `NOT_ALLOWED`는 관문이, `403`의 `ORIGIN_MISMATCH`와 `500`은 앱에 등록된 것이, `400`과 요청 본문은 `json_body_openapi`가 싣는다. **범위 위반의 `400`을 `raises`나 `responses`로 또 적지 않는다.** 형식의 `400`과 같은 응답이며, 겹쳐 적으면 문서를 만드는 코드가 `RuntimeError`를 낸다.
- 로그인한 사용자는 `Depends(require_user)`로 받는다. 라우터의 `dependencies`에 건 것과 같은 함수이므로 한 요청에서 한 번만 돈다. 사용자의 ID를 본문이나 주소에서 받지 않는다.
- `book_id`는 형식을 검사하지 않는다. 형식에 맞지 않는 값과 U+0000이 든 값은 저장소가 "없음"으로 알려 `404`가 된다(ADR-054).
- 저장소는 step 8의 의존성 함수로 받는다. 어댑터와 `app/main.py`를 고치지 않는다.
- 머리말을 지금의 사실로 고친다. 이 라우터는 읽은 위치를 저장한다("데이터베이스에 쓰지 않는다"는 이제 사실이 아니다). 쓰는 것은 `reading_progress` 한 줄뿐이라는 것, 본문을 `json_body`로 받는 이유(ADR-076), 검증의 순서(ADR-072)를 적는다. 이전에 어땠는지는 적지 않는다.

### 테스트 — `tests/books/test_router_last_position.py` (새 파일, `unit`)

`tests/books/test_router.py`와 같은 방법으로 앱을 만든다(`create_app()`, `get_login_lookup`을 `FakeAuthStore`로 덮어쓴다). 그 파일의 상수와 도우미는 import해서 쓰고, fixture는 이 파일에 둔다. 상태를 바꾸는 요청에는 `Origin: TEST_FRONTEND_URL`을 붙인다. 책은 `book-a`(최신 버전의 1장이 문장 0~99, 2장이 100~149)다. testcase.md의 `book_a`는 책을 부르는 이름이고 책 ID는 `book-a`다.

"가짜 `service`"는 `app.dependency_overrides[get_book_read_service]`로 끼우는, 받은 호출을 기록하는 객체다. "실제 `service`"는 `get_books_repository`를 `FakeBookReader`로, `get_reading_progress_store`를 `FakeReadingProgressStore`로 덮어써서 만든다.

**TC-6.2.6 — 형식 (가짜 `service`)**

- 형식이 틀린 본문은 모두 `400 VALIDATION_ERROR`이고 가짜 `service`가 불리지 않는다. 매개변수로 돌린다. `detail`의 `field`를 함께 본다.
  - JSON이 아닌 본문(`{not json`) → `field`가 빈 문자열
  - 빈 객체 → `chapter_no`와 `first_sentence_idx`
  - `chapter_no`만 있는 본문 → `first_sentence_idx`
  - 목록(`[]`) → 빈 문자열
  - `chapter_no`가 `"1"`, `true`, `1.5`, `null` → `chapter_no`
  - `first_sentence_idx`가 `"0"`, `true`, `0.5`, `null` → `first_sentence_idx`
  - 응답의 상태가 `422`가 아니다. 본문의 키가 `{code, message, detail}`이고 `detail`의 항목마다 키가 `{field, reason}`이다.
- 형식이 맞는 본문은 가짜 `service`에 보낸 값 그대로 닿는다. `{"chapter_no": 1, "first_sentence_idx": 50}`, 그리고 `chapter_no`가 `0`, `-1`, `2147483648`, `9223372036854775808`인 본문, `first_sentence_idx`가 `-1`인 본문이다. 가짜가 받은 호출이 `(책 ID, 쿠키의 사용자의 ID, ReadingPosition(보낸 chapter_no, 보낸 first_sentence_idx))`와 같다. 큰 정수는 본문을 바이트로 적어 보낸다.
- 첫 본문의 응답은 `204`이고 응답의 본문이 비어 있다(`response.content == b""`).

**TC-6.2.7 — 검증의 순서 (실제 `service`와 가짜 포트)**

- 없는 책에 범위 밖의 문장 인덱스(`{"chapter_no": 1, "first_sentence_idx": 99999}`) → `404 NOT_FOUND`. `400`이 아니다.
- 없는 책에 `chapter_no`가 `"1"` → `400`. `404`가 아니다.
- `book-a`에 `chapter_no`가 `0`, `-1`, `9223372036854775808` → 세 번 모두 `404 NOT_FOUND`.
- `book-a`의 1장에 문장 인덱스 `100` → `400 VALIDATION_ERROR`이고 `detail`이 항목 하나이며 그 `field`가 `first_sentence_idx`다. **본문의 모양이 형식 검사의 `400`과 같다.** 같은 경로에 `chapter_no`를 `"1"`로 보낸 응답과 견주어 본문의 키, `code`, `message`가 같고 `detail`의 항목의 키가 같은지 본다. 문서에 실린 `400`의 스키마에도 맞는지 본다(`conforms_to_documented_error`).
- U+0000이 든 `book_id`(주소에 `%00`)에 맞는 본문 → `404`. `500`이 아니다.
- 위의 모든 요청 뒤에 가짜 저장소가 받은 `save_position`이 없다.
- 1장에 `0`과 `99`, 2장에 `100`과 `149` → `204`이고 가짜 저장소가 그 값을 받았다.

**TC-6.2.8 — 관문과 출처 확인 (가짜 `service`)**

- 맞는 본문으로: 쿠키 없이 → `401 NOT_AUTHENTICATED`. 허용 목록에서 빠진 사람의 쿠키 → `403 NOT_ALLOWED`. `Origin` 없이(쿠키는 맞다) → `403 ORIGIN_MISMATCH`. `Origin: https://evil.example` → `403 ORIGIN_MISMATCH`.
- 없는 책의 주소도 쿠키 없이 `401`이다(`404`가 아니다).
- **형식이 틀린 본문도 쿠키 없이 `401`이다(`400`이 아니다).** 깨진 JSON(`{not json`), 빈 본문, 타입만 틀린 본문(`{"chapter_no": "1", "first_sentence_idx": 0}`), 빈 객체를 모두 본다. **깨진 JSON을 빼지 않는다.** 타입만 틀린 본문은 본문을 매개변수로 받는 틀린 구현에서도 `401`이 나오므로, 그것만으로는 이 규칙을 확인하지 못한다. 허용 목록에서 빠진 사람의 쿠키로 깨진 JSON을 보내면 `403 NOT_ALLOWED`다.
- 이 모든 경우에 가짜 `service`가 불리지 않는다. 책 저장소의 가짜를 함께 끼운 앱에서도 본다. 관문에서 거절된 요청 뒤에 `FakeBookReader`와 `FakeReadingProgressStore`의 `calls`가 비어 있다.
- `user`인 사람과 `admin`인 사람이 모두 저장할 수 있다(둘 다 `204`).

**책 정보의 `last_position` (T6.2.5, 실제 `service`와 가짜 포트)**

- 가짜 저장소에 쿠키의 사용자의 `book-a` 값을 `(1, 50)`으로 넣고 책 정보를 읽으면 `last_position`이 정확히 `{"chapter_no": 1, "first_sentence_idx": 50}`이다. 가짜 저장소가 받은 호출이 `[("get_position", 쿠키의 사용자의 ID, "book-a")]`다.
- 같은 가짜에 다른 사용자(`admin`인 사람)의 쿠키로 읽으면 `last_position`이 `null`이고, 필드가 빠지지 않는다.
- 범위 밖의 값 `(1, 150)`이 저장되어 있으면 `null`이다.

**TC-6.2.11 — 문서 (가짜 `service`)**

- `PUT /api/books/{book_id}/last-position`의 문서에서 응답의 상태 코드가 정확히 `204`, `400`, `401`, `403`, `404`, `500`이다. `200`과 `422`가 없다. `204`의 응답에 본문(`content`)이 없다.
- 오류의 `code`가 `documented_errors`로 읽어 정확히 `{400: {VALIDATION_ERROR}, 401: {NOT_AUTHENTICATED}, 403: {NOT_ALLOWED, ORIGIN_MISMATCH}, 404: {NOT_FOUND}, 500: {INTERNAL_ERROR}}`다.
- 요청 본문이 필수이고, `application/json`의 스키마가 `#/components/schemas/LastPositionRequest`를 가리키며, `components.schemas`의 그 스키마가 `LastPositionRequest.model_json_schema()`와 통째로 같다. 두 필드가 `required`이고 타입이 `integer`이며 `minimum`이 없다.
- 이 경로의 메서드가 `PUT` 하나다.
- `BookReader`에 쓰는 기능이 없다. `tests/core/test_ports.py`의 `test_book_reader_has_only_the_three_reader_methods`가 이것을 지키므로, 그 테스트가 고쳐지지 않은 채 통과하는지를 AC에서 본다.

### 테스트 — `tests/books/test_router_last_position_integration.py` (새 파일, `integration`)

실제 데이터베이스를 쓴다. `tests/books/test_router_integration.py`의 `execute`, `add_login`, `client` fixture의 방식을 따른다(도우미는 import해서 쓴다). 사용자 `reader`(`reader@example.com`)와 `other`(`other@example.com`)의 로그인 상태를 만든다. 책은 `store_book(clean_db, book_with_chapters(...))`으로 저장한다. `book-a`는 `[(0, 199)]`(버전 1)를 먼저, `[(0, 99), (100, 149)]`(버전 2)를 다음에 저장한다. `book-b`는 `[(0, 39)]`다.

**TC-6.2.9 — 저장과 다시 읽기, 재적재**

1. `reader`가 `book-a`에 `(1, 50)`을 저장한다(`204`). 책 정보의 `last_position`이 `{"chapter_no": 1, "first_sentence_idx": 50}`이다.
2. 범위 밖의 값(`(1, 100)`)과 없는 챕터(`(3, 0)`)로 저장을 시도한다(`400`, `404`). 그 뒤에도 책 정보의 `last_position`이 `(1, 50)` 그대로다.
3. 이때 `other`가 읽은 `book-a`의 `last_position`과 `reader`가 읽은 `book-b`의 `last_position`은 `null`이다.
4. `book-a`를 1장이 문장 0~39인 책(`[(0, 39)]`)으로 다시 저장한다(버전 3). 책 정보의 `last_position`이 `null`이다. SQL로 본 `reading_progress`의 행은 `(1, 50)` 그대로이고 `updated_at`도 바뀌지 않았다.
5. `book-a`를 1장이 문장 0~99인 책(`[(0, 99)]`)으로 다시 저장한다(버전 4). 책 정보의 `last_position`이 다시 `(1, 50)`이다.
6. `(1, 60)`을 저장하면 책 정보가 `(1, 60)`이고, `reading_progress`에 그 사용자와 그 책의 행이 하나다.
- 실제 저장소에서도 담을 수 없는 값이 `500`이 되지 않는다. U+0000이 든 책 ID(주소에 `%00`)에 맞는 본문을 보내면 `404`이고, `book-a`에 `chapter_no`가 `2147483648`, `9223372036854775808`인 본문을 보내면 `404`다. 그 뒤에도 저장된 값은 그대로다.
- 실제 응답이 문서의 스키마에 맞는지도 본다(`204`의 빈 본문, `400`과 `404`의 본문). `tests/books/test_router_integration.py`가 문서와 실제 응답을 견준 방식을 따른다.

**TC-6.2.10 — 문장의 수**

testcase.md는 관문이 보내는 문장을 빼고 센다. 그래서 HTTP 요청이 아니라, **경로가 쓰는 것과 같은 방법으로 조립한 `service`**를 비동기 테스트에서 직접 부르며 센다. 테스트의 세션(`db_session_factory`)으로 `BooksRepository`를 만들고 `get_book_read_service(저장소, 저장소)`를 함수로 불러 `service`를 얻은 뒤, `recorded_statements(db_engine)`으로 보낸 문장을 모은다. `recorded_statements`는 테스트 자신의 이벤트 루프에 있는 엔진에만 쓸 수 있으므로 `TestClient`로 띄운 앱에는 쓰지 못한다.

- **책 정보.** `BooksRepository.get_book("book-a")`만 불렀을 때의 문장(Epic 4의 문장)을 먼저 모은다. `service.get_book("book-a", 사용자)`가 보낸 문장은 그것에 문장 **하나**가 더해진 것이고, 더해진 문장에 `reading_progress`가 있다. 어느 문장에도 `scenes`와 `scene_embeddings`가 없다.
- **저장.** `service.save_last_position("book-a", 사용자, ReadingPosition(1, 50))`이 보낸 문장이 **두 문장 이하**다. 그 가운데 `reading_progress`에 넣는 문장이 하나이고 `ON CONFLICT`가 있다. 어느 문장에도 `scenes`가 없다.
- 저장한 값이 있을 때와 없을 때 책 정보의 문장 수가 같다.
- 세는 대상이 비어 있지 않다는 것을 먼저 단언한다(문장을 하나도 모으지 못하면 이 검사는 언제나 초록이다).

### 고치는 기존 테스트

Epic 문서의 목록에 있는 것만, 아래만큼만 고친다.

- `tests/test_main_routes.py`
  - `EXPECTED_ROUTES`에 `("PUT", "/api/books/{book_id}/last-position")`을 더한다. **`PUBLIC_ROUTES`는 고치지 않는다.** 그래야 "공개 경로가 아닌 경로는 모두 로그인을 요구한다"와 "상태를 바꾸는 경로는 모두 출처를 확인한다"의 두 검사가 이 경로를 저절로 본다.
  - `test_origin_check_detector_reports_routes_without_origin_check`가 보고된 경로의 집합을 정확히 견준다. 그 집합에 `("PUT", "/api/books/{book_id}/last-position")`을 더하고, `statuses.pop(("PUT", "/api/books/{book_id}/last-position")) == 401` 한 줄을 더한다(출처 확인이 없어도 관문에서 `401`이다). 주석도 지금의 사실에 맞춘다.
- `tests/test_main_openapi.py`: `EXPECTED_ERRORS`에 아래를 더한다.

  ```python
  ("PUT", "/api/books/{book_id}/last-position"): {
      **USER_GATE_ERRORS,
      400: {"VALIDATION_ERROR"},
      403: {"NOT_ALLOWED", "ORIGIN_MISMATCH"},
      404: {"NOT_FOUND"},
  },
  ```

- `tests/books/test_router.py`, `tests/books/test_router_integration.py`: "`last_position`은 언제나 null이다"라고 적은 독스트링과 주석을 "저장한 위치가 없으면 null이다"로 고친다. **기대값과 단언은 바꾸지 않는다.** 저장한 위치가 없는 책의 `last_position`은 지금도 `null`이다.
- `tests/admin/test_tracks_router.py`의 경로 목록은 공개 경로를 견주는 것이라 고칠 것이 없다. 깨지면 `PUBLIC_ROUTES`를 건드린 것이다.
- 이 밖의 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_router_last_position.py tests/books/test_router_last_position_integration.py -v
uv run pytest tests/books tests/core/test_ports.py tests/core/test_json_body.py tests/test_main_routes.py tests/test_main_openapi.py tests/admin/test_tracks_router.py -v
git diff --exit-code HEAD -- tests/core/test_ports.py tests/admin/test_tracks_router.py app/books/service.py app/books/repository.py app/core/
scripts/check.sh
```

셋째 줄은 step을 커밋하기 전의 작업 트리에서, 이 step이 고치면 안 되는 파일이 바뀌지 않았는지 본다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 문자열 `"1"`이나 `true`를 정수로 받아도, `1.5`를 받아도 초록이면 TC-6.2.6이 틀렸다.
- 형식이 틀린 본문에 `422`로 응답해도 초록이면 TC-6.2.6이 틀렸다.
- 요청 형식에 "1 이상"의 제약을 걸어 `chapter_no`가 `0`이나 `-1`인 요청을 `400`으로 끝내도 초록이면 TC-6.2.6이 틀렸다(그 값이 가짜 `service`에 닿아야 한다).
- 성공 응답이 `200`이거나 본문이 있어도 초록이면 TC-6.2.6이 틀렸다.
- 가짜 `service`에 다른 사용자의 ID(예: 본문이나 주소에서 읽은 값)가 넘어가도 초록이면 TC-6.2.6이 틀렸다.
- 범위를 책보다 먼저 검사해 없는 책에 `400`을 내도, 책을 형식보다 먼저 찾아 형식이 틀린 본문에 `404`를 내도, 없는 챕터를 `400`이나 `500`으로 응답해도 초록이면 TC-6.2.7이 틀렸다.
- 범위 위반의 `400`이 형식 검사의 `400`과 다른 모양(`detail`이 문자열이거나 항목이 둘 이상)이어도 초록이면 TC-6.2.7이 틀렸다.
- 쿠키 없이 깨진 JSON(`{not json`)을 보냈을 때 `400`이 나가도 초록이면 TC-6.2.8이 틀렸다. 본문을 경로 함수의 매개변수로 직접 받으면 이렇게 된다.
- 관문보다 본문이 먼저인지를 타입만 틀린 본문으로만 시험해도 초록이면 TC-6.2.8이 틀렸다. 그 본문은 틀린 구현에서도 `401`이다.
- 라우터에서 관문을 빼도, 출처 확인을 거치지 않게 해도 초록이면 TC-6.2.8과 `tests/test_main_routes.py`가 틀렸다. `PUBLIC_ROUTES`에 이 경로를 넣어야 통과한다면 구현이 틀린 것이다.
- 실패한 요청(`400`, `404`)이 저장된 값을 바꿔도, 책을 다시 적재할 때 `reading_progress`의 행이 지워지거나 고쳐져도, 범위가 다시 넓어졌을 때 값이 다시 나오지 않아도 초록이면 TC-6.2.9가 틀렸다.
- 다른 사용자가 저장한 값이 내 책 정보에 나와도 초록이면 TC-6.2.9가 틀렸다.
- 독자용 조회가 `scenes`를 읽어도, 저장이 책을 찾는 조회를 따로 더 보내 문장이 셋 이상이어도, 책 정보의 조회가 읽은 위치를 두 번 읽어도 초록이면 TC-6.2.10이 틀렸다.
- 문서에 성공이 `200`으로 실려도, 오류가 하나라도 빠져도(`ORIGIN_MISMATCH`, `404`, `400`), `422`가 남아도, 요청 본문의 스키마가 `LastPositionRequest`와 달라도 초록이면 TC-6.2.11이 틀렸다.
- `BookReader`에 쓰는 기능을 더해도 초록이면 TC-6.2.11이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`LastPositionRequest`, `PUT /api/books/{book_id}/last-position`의 경로 함수와 본문을 `json_body`로 받은 모양, 새 테스트 파일 둘과 그 안의 "가짜 `service`"와 로그인 도우미의 이름, `tests/test_main_routes.py`와 `tests/test_main_openapi.py`에 더한 줄, 문장의 수를 `service`를 직접 불러 센 방법을 적는다. 위치 알림의 경로가 같은 방식으로 쓴다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 본문을 경로 함수의 매개변수로 직접 선언하지 마라(`body: LastPositionRequest`, `Body(...)`). 이유: FastAPI가 관문보다 먼저 본문을 해석한다(ADR-076).
- `PUBLIC_ROUTES`에 이 경로를 더하지 마라. 이유: 새 경로를 관문 없이 열지 않는다. 공개 경로의 목록은 그 하나뿐이다.
- 요청 형식의 필드에 범위의 제약을 걸지 마라. 이유: 없는 챕터는 `404`이고 범위 밖의 문장 인덱스는 챕터를 찾은 뒤에 가린다(ADR-072).
- 범위 위반의 `400`을 `raises`나 `responses`로 문서에 또 적지 마라. 이유: 형식의 `400`과 같은 응답이 이미 실리며, 겹치면 문서를 만드는 코드가 실패한다.
- 경로 함수에서 책을 찾거나 범위를 검사하지 마라. 저장소를 직접 부르지 마라. 이유: 규칙은 `service`에 있고(step 8), 경로는 형식과 사용자를 넘기기만 한다.
- `app/books/service.py`, `app/books/repository.py`, `app/books/models.py`, `app/core/`를 고치지 마라. 이유: 앞 step이 끝낸 층이다. 고쳐야 통과한다면 `blocked`로 멈춘다.
- 성공 응답에 저장한 값을 담지 마라. 이유: 계약이 `204`이고 본문이 없다(API.md 4.7절).
- 위치 알림의 경로(`POST /api/books/{book_id}/position`)나 `app/recommendation/`을 만들지 마라. 이유: 뒤의 step의 일이다. 읽은 위치의 저장은 선곡 기록을 읽거나 쓰지 않는다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 기존 테스트의 기대값을 바꾸지 마라. 이유: 고치는 것은 위에 적은 목록의 줄과 독스트링뿐이다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: `documented_errors`를 통째로 견주던 것을 "404가 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
