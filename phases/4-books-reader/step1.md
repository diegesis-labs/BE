# Step 1: reader-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.2(T4.2.1), S4.3(T4.3.1과 "못 박을 것")
- `docs/backlog/epic-4/testcase.md` — S4.3의 머리, TC-4.3.1, TC-4.3.9
- `docs/API.md` 4.5절, 4.6절 — 독자용 세 경로의 응답이 담는 값
- `docs/ADR.md` — **ADR-005**(독자에게 장면을 내주지 않는다), **ADR-013**(최신 버전만), **ADR-029**(포트를 선언하는 곳), **ADR-054**, **ADR-056**(책 조회의 코드 배치와 읽기 포트)
- `app/core/ports.py` — 지금 있는 포트와 레코드를 선언하는 방식. 특히 `BookStore`, `ChapterToStore`(저장된 본문 `content`의 모양)
- `app/core/errors.py` — 이전 step이 더한 `NOT_FOUND`
- `app/admin/service.py` — service가 포트에만 기대고 `ErrorKind`로 오류를 던지는 방식
- `tests/admin/test_service.py` — service를 가짜 저장소로 시험하는 방식, service의 import를 AST로 확인하는 방식
- `tests/support/bundles.py`의 `FakeBookStore`, `tests/support/test_bundles.py` — 가짜 구현을 두는 방식과 그 테스트
- `tests/core/test_ports.py` — 포트 선언을 확인하는 테스트

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

독자용 조회의 읽기 포트와 레코드를 선언하고, 그 포트에만 기대는 service와 테스트용 가짜를 만든다. 포트의 구현(repository)과 경로는 뒤의 step이 만든다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(4-books-reader): RED — 독자용 조회 service`로 커밋한 뒤 service를 구현한다. 포트의 선언과 가짜는 RED 커밋에 들어가도 된다. `app/books/service.py`는 RED 커밋에 없어야 한다.

### 1. 포트와 레코드 — `app/core/ports.py`

아래 이름과 모양으로 선언한다. 뒤의 step 파일들이 이 이름을 그대로 쓴다. 레코드는 모두 `@dataclass(frozen=True)`다.

```python
@dataclass(frozen=True)
class BookListEntry:
    """책 목록의 항목 하나. chapter_count는 최신 버전의 챕터 수다."""
    id: str
    title: str
    author: str | None
    language: str
    chapter_count: int

@dataclass(frozen=True)
class ChapterOutline:
    """챕터의 번호, 제목, 문장 범위. 본문은 담지 않는다."""
    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int

@dataclass(frozen=True)
class BookOutline:
    """책 한 권의 정보와 최신 버전의 챕터 목록. chapters는 chapter_no의 오름차순이다."""
    id: str
    title: str
    author: str | None
    language: str
    version_no: int
    chapters: tuple[ChapterOutline, ...]

@dataclass(frozen=True)
class ChapterBody:
    """최신 버전의 챕터 하나의 본문.

    paragraphs는 저장된 chapters.content의 paragraphs 그대로이며, docs/API.md 4.6절 응답의
    paragraphs와 같은 모양이다.
    """
    book_id: str
    version_no: int
    chapter_no: int
    title: str
    paragraphs: Sequence[Mapping[str, object]]

class BookReader(Protocol):
    """독자용 조회 service(app/books/service.py)가 책을 읽는 곳(ADR-056)."""
    async def list_books(self) -> list[BookListEntry]: ...
    async def get_book(self, book_id: str) -> BookOutline | None: ...
    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody | None: ...
```

못 박을 것:

- **이 포트에는 장면과 버전을 고르는 기능이 없다.** 장면의 범위, 캡션, 라벨, 벡터에 관한 필드와, `version_no`를 받는 메서드를 더하지 않는다. 이유: 독자용 service가 장면과 옛 버전을 읽는 길을 구조로 막는다(ADR-005, ADR-013, ADR-056).
- 없는 대상은 예외가 아니라 `None`이다. `404`로 바꾸는 것은 service의 일이다.
- `list_books`는 처음 적재한 순서, `chapters`는 번호순이라는 약속을 포트의 docstring에 적는다. 구현은 다음 step이 한다.
- 읽은 위치(`last_position`)에 관한 필드나 메서드를 더하지 않는다. 이유: 위치 알림 Epic(E6)의 일이다.
- `ports.py`의 import는 지금 그대로 둔다(`tests/core/test_ports.py`가 확인한다).

### 2. service — `app/books/service.py`

```python
class BookReadService:
    def __init__(self, reader: BookReader) -> None: ...
    async def list_books(self) -> list[BookListEntry]: ...
    async def get_book(self, book_id: str) -> BookOutline: ...                       # 없으면 NOT_FOUND
    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody: ...   # 없으면 NOT_FOUND
```

- 포트가 `None`을 돌려주면 `NOT_FOUND.error()`(`app/core/errors.py`)를 던진다. 값을 돌려주면 그 값을 그대로 돌려준다.
- **`app/core/`만 import한다.** `sqlalchemy`, `app.adapters`, `app.books.repository`, `app.books.models`, `fastapi`를 import하지 않는다. 이유: 가짜 저장소로 데이터베이스 없이 시험한다(ADR-056).
- `book_id`의 형식과 `chapter_no`의 범위를 검사하지 않는다. 이유: 형식에 맞지 않는 값도 "그런 책이 없다"로 다루며(ADR-054), 그 판단은 저장소가 "없음"으로 알린다.
- 본문을 로그에 남기지 않는다.

### 3. 가짜 — `tests/support/books.py` (새 파일)

```python
class FakeBookReader:
    """BookReader의 가짜. 넘겨받은 값으로 답하고, 불린 내용을 calls에 기록한다."""
    def __init__(
        self,
        books: Sequence[BookOutline] = (),
        chapters: Sequence[ChapterBody] = (),
    ) -> None: ...
    calls: list[tuple[object, ...]]   # 예: ("list_books",), ("get_book", "sample-novel"), ("get_chapter", "sample-novel", 1)
```

- `list_books`는 `books`에서 `BookListEntry`를 만들어 받은 순서로 돌려준다(`chapter_count`는 `chapters`의 길이). `get_book`은 `id`가 같은 책을, `get_chapter`는 `book_id`와 `chapter_no`가 같은 챕터를 돌려주고, 없으면 `None`이다.
- 뒤의 step(경로의 단위 테스트)이 이 가짜와 `calls`를 쓴다. 도우미의 테스트는 `tests/support/test_books.py`에 둔다.

### 4. 테스트 — `tests/books/test_service.py`

- **TC-4.3.1**: 가짜가 `None`을 돌려줄 때 `get_book`과 `get_chapter`가 `NOT_FOUND`(상태 `404`, `code` `NOT_FOUND`)를 던진다. 값을 돌려줄 때에는 가짜가 돌려준 바로 그 값이 나온다. `list_books`는 빈 목록과 두 권일 때를 본다.
- **TC-4.3.9**: `app/books/service.py`가 import하는 모듈을 AST로 읽는다.
- `tests/core/test_ports.py`에 `BookReader`의 선언 확인을 더하고, `FakeBookReader`가 `BookReader`를 구조적으로 만족하는지 본다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_service.py tests/core/test_ports.py tests/support -v
git log --oneline | grep "test(4-books-reader): RED — 독자용 조회 service"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 없는 책에 `None`을 그대로 돌려주거나 다른 오류(`ValueError`, `500`)를 던져도 초록이면 TC-4.3.1이 틀렸다.
- service가 저장소의 값을 다른 값으로 바꿔 돌려줘도(예: 챕터 목록을 비움) 초록이면 TC-4.3.1이 틀렸다. 가짜가 돌려준 값과 통째로 견준다.
- `get_chapter`가 `chapter_no`를 저장소에 넘기지 않거나 다른 값을 넘겨도 초록이면 TC-4.3.1이 틀렸다. 가짜의 `calls`를 본다.
- service가 `app.books.repository`를 import해도 초록이면 TC-4.3.9가 틀렸다. import를 찾는 함수가 그런 소스에서 실제로 찾아내는지도 확인한다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. `scripts/check.sh`의 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? Protocol이 `app/core/ports.py`에만 있는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (포트와 레코드의 이름, service의 클래스와 메서드, `FakeBookReader`의 생성자와 `calls`의 모양을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/books/repository.py`를 고치지 마라. 이유: 포트의 선언과 구현은 서로 다른 step이다. 구현은 다음 step의 일이다.
- 경로(`app/books/router.py`)와 응답 형식(`app/books/schemas.py`)을 만들지 마라. 이유: 뒤의 step의 일이다.
- 관리자용 포트(`BookInspector`)와 그 레코드를 선언하지 마라. 이유: 뒤의 step의 일이다.
- 포트에 위에 적지 않은 메서드나 필드를 더하지 마라. 필요하다고 판단되면 더하지 말고 `blocked`로 적고 멈춘다. 이유: 뒤의 step 파일이 이 이름과 모양을 그대로 쓴다.
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
