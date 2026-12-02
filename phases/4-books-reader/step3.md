# Step 3: reader-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.3(T4.3.2와 "못 박을 것"), "범위 밖"
- `docs/backlog/epic-4/testcase.md` — 문서 머리, S4.3의 머리, TC-4.3.2 ~ TC-4.3.8, "이 Epic에서 판정하지 않는 것"
- `docs/API.md` 2.2절(로그인 상태), 2.3절(에러의 형식), 3절(엔드포인트 목록), 4.5절과 4.6절 전체
- `docs/ADR.md` — **ADR-005**, **ADR-033**(기능 폴더 안의 저장소 포트를 넣는 곳), **ADR-052**, **ADR-054**, **ADR-056**, **ADR-057**, **ADR-058**, **ADR-059**
- `app/books/service.py` — `BookReadService`
- `app/books/repository.py` — `BooksRepository`의 읽기 기능, `get_books_repository`
- `app/core/schemas.py` — `PathInt`, `Paragraph`, `Sentence`
- `app/core/errors.py` — `NOT_FOUND`, `raises`
- `app/core/gate.py` — `require_user`, `CurrentUser`
- `app/admin/router.py`, `app/admin/schemas.py` — 관문을 경로의 `dependencies`로 거는 방식, service를 조립하는 의존성, `raises`를 적는 자리, 응답 형식을 선언하는 방식
- `app/auth/router.py` — 같은 폴더의 저장소를 의존성으로 받는 방식
- `app/main.py` — 라우터를 조립하는 곳
- `tests/admin/test_router.py` — 경로의 `unit` 테스트 방식(`create_app()`, `app.dependency_overrides`, `FakeAuthStore`로 로그인 상태 만들기, 쿠키 붙이기)
- `tests/admin/test_router_integration.py` — `integration` 테스트 방식(`clean_db`, `add_login`, 앱과 다른 연결로 준비하고 확인하기)
- `tests/support/books.py` — `FakeBookReader`, `normal_book`, `old_book`, `another_book`, 책을 따로 커밋해 저장하는 도우미
- `tests/support/openapi.py` — `documented_errors`, `response_schema`, `resolve`, `mismatches`
- `tests/test_main_routes.py`, `tests/test_main_openapi.py` — `PUBLIC_ROUTES`, `EXPECTED_ROUTES`, `EXPECTED_ERRORS`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

독자용 세 경로를 만들어 앱에 등록한다. 계약은 API.md 4.5절과 4.6절이며, 이 step 파일은 그 형식을 옮겨 적지 않는다. 두 절을 그대로 따른다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(4-books-reader): RED — 독자용 조회 경로`로 커밋한 뒤 구현한다.

### 1. 응답의 형식 — `app/books/schemas.py`

```python
class BookListItem(BaseModel): ...      # id, title, author, language, chapter_count
class BookListResponse(BaseModel): ...  # books
class ChapterItem(BaseModel): ...       # chapter_no, title, first_sentence_idx, last_sentence_idx
class LastPosition(BaseModel): ...      # chapter_no, first_sentence_idx
class BookResponse(BaseModel): ...      # id, title, author, language, version_no, chapters, last_position
class ChapterResponse(BaseModel): ...   # book_id, version_no, chapter_no, title, paragraphs
```

- 필드의 이름과 타입은 API.md 4.5절, 4.6절의 예시 그대로다. 계약에 없는 필드를 더하지 않는다.
- `author`는 문자열이거나 `null`이고, `last_position`은 `LastPosition`이거나 `null`이다. **두 필드에 기본값을 두지 않는다.** 이유: 기본값이 있으면 문서에서 "없어도 되는 필드"가 되고, 프론트엔드가 만든 타입에서 `undefined`가 될 수 있는 필드가 된다. 값이 없으면 필드를 빼지 않고 `null`로 담는다.
- `ChapterResponse.paragraphs`는 `list[Paragraph]`이며, `Paragraph`는 `app/core/schemas.py`의 것을 가져다 쓴다. 문단과 문장의 형식을 이 파일에 다시 선언하지 않는다(ADR-059).
- 선언만 둔다. 판정하는 함수를 넣지 않는다.

### 2. 경로 — `app/books/router.py`

```python
router = APIRouter(prefix="/api/books", tags=["books"], dependencies=[Depends(require_user)])

def get_book_read_service(
    reader: Annotated[BooksRepository, Depends(get_books_repository)],
) -> BookReadService: ...

@router.get("")
async def list_books(...) -> BookListResponse: ...

@router.get("/{book_id}")
@raises(NOT_FOUND)
async def get_book(book_id: str, ...) -> BookResponse: ...

@router.get("/{book_id}/chapters/{chapter_no}")
@raises(NOT_FOUND)
async def get_chapter(book_id: str, chapter_no: PathInt, ...) -> ChapterResponse: ...
```

못 박을 것:

- **세 경로 모두 사용자 관문(`require_user`)을 건다.** 관문은 다른 의존성보다 먼저 풀리게 건다. 관문을 통과하지 못한 요청은 저장소를 부르지 않는다. 역할이 `user`인 사람과 `admin`인 사람이 같은 응답을 받는다.
- **관문이 번호의 검사보다 먼저다.** 쿠키 없이 `chapters/abc`를 부르면 `400`이 아니라 `401`이다.
- **`book_id`는 제약 없는 문자열로 받는다.** 길이, 패턴을 걸지 않고 형식을 검사하지 않는다. 이유: 형식에 맞지 않는 값도 "그런 책이 없다"이며 `404`다(ADR-054). 제약을 걸면 `400`이 되고, 책 정보 경로의 문서에 `400`이 실린다(ADR-057).
- **`chapter_no`는 `PathInt`로 받는다.** `int`로 받거나 범위 제약을 걸지 않는다. 정수가 아닌 표기는 `400 VALIDATION_ERROR`이고, `0`, 음수, 아주 큰 수는 저장소가 "없음"으로 알려 `404`다(ADR-054, ADR-058).
- **`last_position`은 언제나 `null`이다.** 경로가 `None`을 넣는다. 읽은 위치를 저장하는 테이블, 포트, 조회를 만들지 않는다. 문서의 타입(`LastPosition`이거나 `null`)만 지금 정해 둔다(E6에서 값을 채운다).
- **응답에 장면을 담지 않는다.** 장면의 범위, 캡션, 라벨, 언급된 곡, 챕터별 장면 수 같은 필드가 어느 응답에도 없다(ADR-005).
- service가 던지는 `NOT_FOUND`는 그 service를 부르는 경로 함수에 `raises`로 적는다. `GET /api/books`에는 적지 않는다(ADR-052).
- 경로는 service의 레코드를 응답 형식으로 바꾸기만 한다. 저장소의 `paragraphs`는 `Paragraph`로 검증해 담는다. 문단을 다시 나누거나 정렬하지 않는다.
- 저장소는 같은 폴더의 의존성 함수 `get_books_repository`로 받는다(ADR-033). 테스트는 `app.dependency_overrides[get_books_repository]`로 가짜를 끼운다.
- 설정은 요청을 받았을 때 읽는다. 모듈의 import와 `create_app()`이 설정을 읽으면 안 된다(`tests/test_main.py`).
- 본문과 책 ID를 로그에 남기지 않는다.

### 3. 조립 — `app/main.py`

- `app/books/router.py`의 라우터를 앱에 등록한다. 어댑터를 더 잇지 않는다.

### 4. 테스트

**`tests/books/test_router.py`** (`unit`. 앱은 `create_app()`으로 만들고, `FakeBookReader`를 `get_books_repository`에, `FakeAuthStore`를 관문에 끼운다. 데이터베이스를 쓰지 않는다.)

- **TC-4.3.6**: 정수가 아닌 여섯 표기와, 쿠키 없이 부른 `chapters/abc`. 가짜의 `calls`가 비어 있음을 본다.
- **TC-4.3.7**: 세 경로 × 네 가지 사람. 앞의 두 경우에 `calls`가 비어 있고, `user`와 `admin`의 응답 본문이 같다.
- **TC-4.3.8**(문서): 세 경로의 메서드, 오류 응답, `author`와 `last_position`의 스키마.

**`tests/books/test_router_integration.py`** (`integration`. `create_app()`의 실제 repository와 testcontainers의 데이터베이스를 쓴다. 책은 `tests/support/books.py`의 도우미로 넣는다.)

- **TC-4.3.2 ~ TC-4.3.5**: 응답의 본문은 키까지 정확히 견준다(`set(body) == {...}`를 항목과 문장까지). 기대하는 값은 `normal_book()` 등에서 꺼낸다.
- **TC-4.3.4**: 응답의 JSON 글자에서 장면의 키와 캡션의 문장이 없음을 본다.
- **TC-4.3.5**: `%00`과 `99999999999999999999`가 `500`이 아니라 `404`다.
- **TC-4.3.8**(응답 대조): 위 케이스들의 실제 응답(`200`, `404`, `400`)을 문서의 스키마에 `mismatches`로 대어 본다.

**`tests/test_main_routes.py`** — `PUBLIC_ROUTES`를 고치지 않은 채 기존의 두 테스트가 그대로 통과해야 한다. `EXPECTED_ROUTES`에 세 경로를 더한다.

**`tests/test_main_openapi.py`** — `EXPECTED_ERRORS`에 세 경로를 더한다. `GET /api/books`는 `401`, `403 NOT_ALLOWED`, `500`. 책 정보는 거기에 `404 NOT_FOUND`. 챕터 본문은 거기에 `400 VALIDATION_ERROR`까지다.

## Acceptance Criteria

```bash
uv run pytest tests/books tests/test_main_routes.py tests/test_main_openapi.py tests/test_main.py -v
git log --oneline | grep "test(4-books-reader): RED — 독자용 조회 경로"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 경로에 관문을 걸지 않아도, 관문보다 먼저 저장소를 불러도 초록이면 TC-4.3.7이 틀렸다(`calls`가 비어 있어야 한다).
- `require_admin`을 걸어 일반 사용자를 막아도 초록이면 TC-4.3.7이 틀렸다.
- `author`가 없을 때 필드를 빼거나 빈 문자열로 내도 초록이면 TC-4.3.2가 틀렸다. `"author" in 항목`과 `항목["author"] is None`을 함께 본다.
- `last_position`을 응답에서 빼도 초록이면 TC-4.3.3이 틀렸다.
- 챕터 항목에 `scene_count` 같은 필드를 더해도 초록이면 TC-4.3.3이 틀렸다(키의 집합을 견준다).
- 챕터 본문에 `scenes`를 담아도 초록이면 TC-4.3.4가 틀렸다.
- 다시 적재한 뒤에도 버전 1을 응답해도 초록이면 TC-4.3.3과 TC-4.3.4가 틀렸다.
- `book_id`에 패턴을 걸어 `Sample%20Novel`을 `400`으로 응답해도, `chapter_no`에 `ge=1`을 걸어 `0`을 `400`으로 응답해도 초록이면 TC-4.3.5가 틀렸다.
- `chapter_no`를 `int`로 받아 `chapters/+1`과 `chapters/1.0`에 `200`을 응답해도 초록이면 TC-4.3.6이 틀렸다.
- `last_position`의 타입을 `None`만으로, 또는 아무 값(`Any`, `dict`)으로 선언해도 초록이면 TC-4.3.8이 틀렸다. 문서에서 `chapter_no`와 `first_sentence_idx`를 가진 객체의 스키마를 가리키는지 본다.
- 책 정보 경로의 문서에 `400`이 실려도 초록이면 TC-4.3.8이 틀렸다.
- 세 경로를 `PUBLIC_ROUTES`에 넣어야만 `tests/test_main_routes.py`가 초록이면 관문이 빠진 것이다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/books/`가 `app/admin/`이나 `app/adapters/`를 import하지 않는가? `app/books/service.py`의 import가 그대로인가(TC-4.3.9)?
   - `docs/API.md` 4.5절, 4.6절의 응답, 에러와 필드 하나도 다르지 않은가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (세 경로, 의존성 함수의 이름, 응답 형식의 클래스 이름, 통합 테스트에서 사용자의 쿠키를 만들고 책을 넣는 도우미의 이름과 위치를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `docs/API.md`에 없는 경로, 쿼리 매개변수, 응답 필드를 더하지 마라(페이지네이션, 검색, 정렬, 버전을 고르는 매개변수, 읽은 위치의 저장). 이유: 범위 밖이다(E4 문서의 "범위 밖").
- 계약(API.md 4.5절, 4.6절)과 구현이 맞지 않으면 문서를 고치지 말고 `blocked`로 적고 멈춘다. 이유: 프론트엔드가 이 계약으로 이미 화면을 만들었다.
- `app/core/errors.py`, `app/core/gate.py`, `app/core/schemas.py`를 고치지 마라. 이유: 앞의 step과 Epic 1이 확정했고 다른 경로가 기댄다. 필요한 것이 없으면 `blocked`로 적는다.
- 조회의 규칙이나 질의를 경로에 넣지 마라. 이유: 각각 service와 repository의 일이다.
- 관리자용 경로(`/api/admin/books`)를 만들지 마라. 이유: 뒤의 step의 일이며, `app/admin/`에 둔다(ADR-056).
- 응답에 캐시 헤더(`Cache-Control`, `ETag`)를 더하지 마라. 이유: 계약에 없다.
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
