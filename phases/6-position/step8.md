# Step 8: last-position-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(의존의 방향, 32비트와 64비트를 넘는 값, 앞 Epic의 테스트를 고칠 수 있는 목록), S6.2의 T6.2.4와 T6.2.5, S6.2의 "못 박을 것" 전부
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태"의 `book_a`와 `book_b`), TC-6.2.4, TC-6.2.5
- `docs/API.md` 4.5절(책 정보의 `last_position`), 4.6절(챕터를 찾는 규칙), 4.7절(읽은 위치의 저장: `404`와 `400`의 경우, 동작 순서)
- `docs/ADR.md` — **ADR-072**(검증의 순서: 형식, 책과 챕터, 범위), **ADR-070**(검증에 `BookReader`의 책 정보 조회를 쓰고, 읽기 포트에 쓰기를 더하지 않는다), **ADR-056**(독자용 `service`는 포트에만 기댄다), **ADR-054**(없는 대상과 범위 밖의 번호는 `404`), **ADR-033**(저장소 포트의 구현체는 그 폴더의 경로가 의존성으로 넣는다)
- `app/books/service.py` — 지금의 `BookReadService`와 머리말의 "지키는 것"
- `app/books/router.py` — `get_book_read_service`, 책 정보의 경로(`get_book`), 머리말
- `app/core/ports.py` — `BookReader.get_book`, `BookOutline`, `ChapterOutline`, step 6이 더한 `ReadingPosition`과 `ReadingProgressStore`
- `app/core/errors.py` — `NOT_FOUND`, step 6이 더한 `FieldProblem`과 `range_validation_error`
- `app/core/gate.py` — `require_user`, `CurrentUser`
- `app/books/repository.py` — step 7이 더한 `save_position`, `get_position`, 그리고 `get_books_repository`
- `tests/books/test_service.py` — 가짜 `FakeBookReader`로 `service`를 시험하는 방식, `assert_not_found`, import를 확인하는 테스트(`test_service_imports_only_core_from_app_and_no_storage_or_framework`)
- `tests/books/test_router.py` — `app` fixture가 `dependency_overrides`로 가짜를 끼우는 방식, `outline_of`, `auth_store` fixture
- `tests/support/books.py`의 `FakeBookReader`, `tests/support/reading_progress.py`(step 6과 7이 만든 `FakeReadingProgressStore`, `BOOK_A`, `BOOK_B`, `book_with_chapters`)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

독자용 `service`에 읽은 위치를 저장하는 기능을 더하고, 책 정보를 돌려줄 때 그 사용자의 읽은 위치를 최신 버전의 범위로 가려 함께 돌려주게 한다. 경로는 **새 시그니처로 부르도록 최소한만** 고친다. `PUT` 경로, 요청 형식, 경로 수준의 테스트는 step 9의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다(`tests/books/test_service_last_position.py`). import와 호출이 되도록 시그니처를 맞추는 변경을 함께 둔다: `BookWithPosition`, `BookReadService`의 생성자와 `get_book`의 인자와 반환, 아래의 경로 쪽 변경, 기존 테스트의 호출. 이때 `get_book`은 `last_position`을 언제나 `None`으로 돌려주고, `save_last_position`의 몸통은 `raise NotImplementedError`다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`). 기존 테스트는 이때에도 초록이어야 한다.
3. 그 상태를 `test(6-position): RED — 읽은 위치의 저장과 책 정보의 last_position`으로 커밋한다. 이 커밋에는 규칙의 구현(저장을 검증하는 코드, 읽은 위치를 범위로 가리는 코드)이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/books/service.py`

```python
@dataclass(frozen=True)
class BookWithPosition:
    book: BookOutline
    last_position: ReadingPosition | None


class BookReadService:
    def __init__(self, reader: BookReader, progress: ReadingProgressStore) -> None: ...

    async def list_books(self) -> ...                                  # 그대로
    async def get_book(self, book_id: str, user_id: UUID) -> BookWithPosition: ...
    async def get_chapter(self, book_id: str, chapter_no: int) -> ...  # 그대로
    async def save_last_position(
        self, book_id: str, user_id: UUID, position: ReadingPosition
    ) -> None: ...
```

**`save_last_position` — 검증의 순서는 책과 챕터(`404`), 범위(`400`)다(ADR-072).** 형식(`400`)은 경로가 이보다 먼저 가린다.

1. `reader.get_book(book_id)`로 책의 최신 버전을 읽는다. `None`이면 `NOT_FOUND`를 올린다. **책이 없으면 문장 인덱스가 무엇이든 `404`다.**
2. 돌려받은 `BookOutline.chapters`에서 `chapter_no`가 같은 챕터를 찾는다. 없으면 `NOT_FOUND`를 올린다. 최신 버전에 없는 번호는 `0`, 음수, 아주 큰 수(`2147483648`, `9223372036854775808`)까지 모두 `404`다. `400`이나 `500`이 아니다.
3. `first_sentence_idx`가 그 챕터의 `first_sentence_idx`보다 작거나 `last_sentence_idx`보다 크면 `range_validation_error(FieldProblem("first_sentence_idx", 이유))`를 올린다. **두 경계의 값은 받는다.** 범위는 책 전체가 아니라 **그 챕터**의 범위다.
4. 모두 통과하면 `progress.save_position(user_id, book_id, position)`을 한 번 부른다.

못 박을 것:

- **검증에 통과하지 못한 요청은 저장소의 쓰기를 부르지 않는다.** 검증 전에 저장하고 나서 오류를 올리지 않는다.
- **책과 챕터를 찾는 데 `reader.get_book` 하나만 쓴다.** `reader.get_chapter`를 부르지 않고, 포트에 새 조회를 더하지 않는다(ADR-070). 저장 한 번에 `reader`가 받는 호출은 `get_book` 한 번이다. 이유: 챕터의 범위는 책 정보에 이미 있고, 챕터 본문까지 읽으면 쓸데없이 본문을 가져온다.
- 챕터를 찾는 규칙은 챕터 본문의 조회와 같다. 최신 버전의 챕터 목록에 그 번호가 있는가만 본다. `chapter_no`의 범위를 따로 검사해 `400`으로 끝내지 않는다.
- 범위 위반의 오류는 `range_validation_error`로만 만든다. 이 파일에서 `AppError`를 직접 만들거나 `detail`의 모양을 다시 적지 않는다. `detail`은 `field`가 `first_sentence_idx`인 항목 **하나**다. `reason`은 비어 있지 않은 사람이 읽는 문장으로 적는다(문구는 계약이 아니다).
- 저장소에 넘기는 값은 받은 사용자, 책 ID, 위치 그대로다.

**`get_book` — 읽은 위치를 범위로 가려 함께 돌려준다.**

1. `reader.get_book(book_id)`가 `None`이면 `NOT_FOUND`를 올린다. **이때 읽은 위치의 저장소를 부르지 않는다.**
2. `progress.get_position(user_id, book_id)`를 한 번 부른다.
3. 값이 없으면 `last_position`은 `None`이다. 값이 있어도, 저장한 `chapter_no`의 챕터가 최신 버전에 없거나 `first_sentence_idx`가 그 챕터의 범위 밖이면 `None`이다. 범위 안이면 저장된 값 그대로다.
4. `BookWithPosition(book=읽은 책, last_position=...)`을 돌려준다. `book`은 저장소가 돌려준 값을 바꾸지 않고 그대로 담는다.

못 박을 것:

- **응답할 때마다 가린다.** 저장된 값을 지우거나 고치지 않는다. 그래서 책이 다시 적재되어 범위가 다시 넓어지면 같은 값이 다시 나온다.
- 저장소에 넘기는 사용자는 받은 `user_id`다. 다른 사용자의 값을 읽지 않는다.
- 저장과 가리기가 "이 위치가 최신 버전의 범위 안인가"를 같은 규칙으로 본다. 그 판단을 이 파일의 비공개 함수 하나에 두고 둘이 함께 쓴다.
- 장면을 읽지 않는다. 이 `service`가 받는 포트는 `BookReader`와 `ReadingProgressStore` 둘뿐이다.

**의존.** 이 파일은 `app/`에서 `app/core/`만 import한다. SQLAlchemy, FastAPI, 이 폴더의 `repository`와 `models`, `schemas`를 import하지 않는다. `list_books`와 `get_chapter`의 동작은 바꾸지 않는다. 머리말의 "지키는 것"을 지금의 사실로 고쳐 쓴다(받는 포트가 둘이라는 것, 읽은 위치의 규칙, 근거 ADR-070과 ADR-072). 이전에 어땠는지는 적지 않는다.

### `app/books/router.py` — 최소한의 변경

```python
def get_reading_progress_store(
    repository: Annotated[BooksRepository, Depends(get_books_repository)],
) -> ReadingProgressStore:
    return repository


def get_book_read_service(
    reader: Annotated[BooksRepository, Depends(get_books_repository)],
    progress: Annotated[ReadingProgressStore, Depends(get_reading_progress_store)],
) -> BookReadService:
    return BookReadService(reader, progress)
```

- 읽은 위치의 저장소를 받는 의존성 함수 `get_reading_progress_store`를 따로 둔다. 운영에서는 FastAPI가 한 요청 안에서 `get_books_repository`의 결과를 한 번만 만들므로, 같은 `BooksRepository` 객체가 두 포트로 들어간다. 테스트는 `app.dependency_overrides[get_reading_progress_store]`로 가짜를 따로 끼운다. 이유: 기존 테스트는 `get_books_repository`를 `FakeBookReader`로 덮어쓰며, 그 가짜에는 읽은 위치의 기능이 없다.
- 책 정보의 경로 함수가 로그인한 사용자를 받는다(`user: Annotated[CurrentUser, Depends(require_user)]`). 라우터의 `dependencies`에 건 관문과 같은 함수이므로 한 요청에서 한 번만 돈다. `service.get_book(book_id, user.id)`를 부르고, 돌려받은 `last_position`이 있으면 `LastPosition(chapter_no=..., first_sentence_idx=...)`로, 없으면 `None`으로 응답에 담는다. 필드를 빼지 않는다.
- 이 step이 경로에서 고치는 것은 여기까지다. `PUT` 경로와 요청 형식을 더하지 않는다. 머리말과 독스트링에서 지금의 사실과 어긋나게 된 문장("`last_position`은 언제나 null이다")만 고친다.

### 테스트 — `tests/books/test_service_last_position.py` (새 파일)

`unit` 테스트다. `FakeBookReader`와 `FakeReadingProgressStore`를 끼운 `BookReadService`를 쓴다. 데이터베이스와 앱을 쓰지 않는다.

- 책은 `book-a` 하나다. 최신 버전(`version_no` 2)의 1장이 문장 0~99, 2장이 문장 100~149다. `book_with_chapters(BOOK_A, [(0, 99), (100, 149)])`에서 `BookOutline`을 만든다(`tests/books/test_router.py`의 `outline_of`를 import해서 쓴다). testcase.md의 `book_a`는 책을 부르는 이름이고, 책 ID는 `book-a`다.
- 사용자 `reader`와 `other`는 서로 다른 `UUID` 둘이다.

**TC-6.2.4 — 저장**

- 없는 책(`no-such-book`)에 `(1, 0)` → `NOT_FOUND`.
- `book-a`에 챕터 번호 `3`, `0`, `-1`, `2147483648`, `9223372036854775808`(문장 인덱스는 `0`) → 모두 `NOT_FOUND`. 매개변수로 돌린다.
- 1장에 문장 인덱스 `100`, `-1`, 2장에 `99`, `150` → 네 경우 모두 올라온 오류가 `AppError`이고 `status_code`가 `400`, `code`가 `VALIDATION_ERROR`이며, `detail`이 항목 하나이고 그 `field`가 `first_sentence_idx`, `reason`이 비어 있지 않은 문자열이다.
- 위의 모든 경우에 가짜 저장소의 `calls`가 비어 있다.
- 1장에 `0`, `99`, 2장에 `100`, `149` → 오류 없이 끝나고, 가짜 저장소의 `calls`가 정확히 `[("save_position", reader, "book-a", ReadingPosition(챕터, 인덱스))]`다. 사용자, 책, 챕터 번호, 문장 인덱스를 모두 견준다.
- 어느 경우에도 `FakeBookReader`가 받은 호출은 `("get_book", 책 ID)` 하나뿐이다(`get_chapter`가 없다).

**TC-6.2.5 — 책 정보의 `last_position`**

- 가짜 저장소에 `reader`의 `book-a` 값을 없음, `(1, 50)`, `(2, 100)`, `(3, 0)`, `(1, 150)`, `(2, 99)`로 바꿔 가며 `get_book("book-a", reader)`를 부르면 `last_position`이 차례로 `None`, `(1, 50)`, `(2, 100)`, `None`, `None`, `None`이다. 매개변수로 돌린다.
- 경계도 본다. `(1, 0)`, `(1, 99)`, `(2, 149)`는 그대로 나오고, `(1, 100)`, `(2, 150)`, `(0, 0)`은 `None`이다.
- `other`의 `book-a` 값만 `(1, 7)`일 때 `reader`로 읽으면 `None`이고, 가짜 저장소가 받은 호출이 정확히 `[("get_position", reader, "book-a")]`다.
- 돌려받은 `book`이 가짜가 준 `BookOutline`과 같다(바꾸지 않는다).
- 가린 뒤에도 가짜 저장소의 값이 그대로다(`positions`가 바뀌지 않고, `save_position` 호출이 없다).
- 없는 책 → `NOT_FOUND`이고 가짜 저장소의 `calls`가 비어 있다.

### 고치는 기존 테스트

Epic 문서의 목록에 있는 것만, 아래만큼만 고친다. **기대값은 바꾸지 않는다.**

- `tests/books/test_service.py`: `BookReadService(reader)`를 `BookReadService(reader, FakeReadingProgressStore())`로, `get_book(책 ID)`를 `get_book(책 ID, 사용자 ID)`로 바꾸고, 돌려받은 값에서 `.book`을 꺼내 지금의 단언에 넘긴다. import를 확인하는 테스트는 고치지 않은 채 통과해야 한다.
- `tests/books/test_router.py`: `app` fixture에 `app.dependency_overrides[get_reading_progress_store] = lambda: <빈 FakeReadingProgressStore>` 한 줄을 더한다(필요하면 그 가짜를 주는 fixture를 하나 둔다). 저장한 위치가 없으므로 `last_position`이 `null`이라는 지금의 기대값은 그대로 통과한다.
- `tests/books/test_router_integration.py`: 고치지 않는다. 저장한 위치가 없는 책의 `last_position`은 실제 데이터베이스에서도 `null`이다.
- 이 셋 말고 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_service_last_position.py tests/books/test_service.py tests/books/test_router.py -v
uv run pytest tests/books tests/test_main_routes.py tests/test_main_openapi.py -v
git log --oneline | grep "test(6-position): RED — 읽은 위치의 저장과 책 정보의 last_position"
git diff --exit-code HEAD -- tests/books/test_router_integration.py
scripts/check.sh
```

둘째 줄의 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다. 넷째 줄은 step을 커밋하기 전의 작업 트리에서 그 파일이 바뀌지 않았는지 본다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 검증하기 전에 저장소에 쓰고 나서 오류를 올려도 초록이면 TC-6.2.4가 틀렸다(실패한 모든 경우에 `calls`가 비어 있어야 한다).
- 문장 인덱스를 그 챕터가 아니라 책 전체의 범위(0~149)로 가려 1장에 `100`을 받아도 초록이면 TC-6.2.4가 틀렸다.
- 경계의 값(`0`, `99`, `100`, `149`)을 거부해도 초록이면 TC-6.2.4가 틀렸다.
- 책을 찾기 전에 범위를 검사해 없는 책에 `400`을 내도, 없는 챕터(`0`, `-1`, `9223372036854775808`)에 `400`이나 다른 예외를 내도 초록이면 TC-6.2.4가 틀렸다.
- 저장소에 다른 사용자나 다른 책 ID, 뒤바뀐 챕터 번호와 문장 인덱스를 넘겨도 초록이면 TC-6.2.4가 틀렸다.
- `last_position`이 언제나 `None`이어도 초록이면 TC-6.2.5가 틀렸다. 범위를 가리지 않고 저장된 값을 그대로 돌려줘도(`(3, 0)`, `(1, 150)`, `(2, 99)`가 나와도) 틀렸다.
- 사용자를 가리지 않아 `other`의 값이 `reader`의 응답에 나와도 초록이면 TC-6.2.5가 틀렸다.
- 범위 밖의 값을 가리면서 저장소의 값을 지워도, 없는 책에서 읽은 위치의 저장소를 불러도 초록이면 TC-6.2.5가 틀렸다.
- `service`가 `app/books/repository`나 SQLAlchemy를 import해도 초록이면 `tests/books/test_service.py`의 import 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`BookWithPosition`, `BookReadService`의 생성자와 `get_book`, `save_last_position`의 시그니처, `app/books/router.py`의 `get_reading_progress_store`와 테스트가 그것을 덮어쓰는 방법, 책 정보의 경로가 사용자를 넘기게 됐다는 것, 고친 기존 테스트와 고친 내용, `PUT` 경로는 아직 없다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `PUT /api/books/{book_id}/last-position` 경로, 요청 형식 `LastPositionRequest`, 그 경로의 테스트를 만들지 마라. 이유: step 9의 일이다. 이 step에서 경로는 새 시그니처로 부르게만 고친다.
- `BookReader`에 메서드를 더하거나, `service`에서 `reader.get_chapter`로 챕터를 찾지 마라. 이유: 책과 챕터를 찾고 범위를 가리는 데에는 책 정보의 조회 하나를 쓴다(ADR-070).
- `service`에서 `app/core/` 밖의 `app/` 모듈, SQLAlchemy, FastAPI를 import하지 마라. 이유: 독자용 `service`는 포트에만 기대며 가짜로 시험한다(ADR-056).
- `service`에서 `AppError`를 직접 만들어 범위 위반을 알리지 마라. 이유: 범위 위반의 `400`을 만드는 함수는 `range_validation_error` 하나이고, 위치 알림이 같은 함수를 쓴다.
- `chapter_no`에 "1 이상" 같은 범위 검사를 두어 `400`으로 끝내지 마라. 이유: 최신 버전에 없는 번호는 `404`다(ADR-072).
- 범위 밖이 된 읽은 위치를 지우거나 고치지 마라. 이유: 응답할 때마다 가리며, 범위가 다시 넓어지면 다시 나와야 한다.
- `app/books/repository.py`, `app/books/models.py`, `app/core/`를 고치지 마라. 이유: 앞 step이 끝낸 층이다. 고쳐야 통과한다면 `blocked`로 멈춘다.
- 기존 테스트의 기대값을 바꾸지 마라. 이유: 바꾸는 것은 호출하는 모양뿐이다. 책 목록과 챕터 본문, 저장한 위치가 없는 책 정보의 응답은 그대로다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: `calls`를 통째로 견주던 것을 "불렸다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
