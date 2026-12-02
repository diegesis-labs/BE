# Step 4: inspector-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.4(T4.4.1과 "못 박을 것"), S4.5(T4.5.1과 "못 박을 것")
- `docs/backlog/epic-4/testcase.md` — S4.5의 머리, TC-4.5.1, TC-4.5.12
- `docs/API.md` 4.11절 전체 — 관리자용 네 경로의 응답이 담는 값
- `docs/ADR.md` — **ADR-029**, **ADR-041**(평가 라벨), **ADR-042**(언급된 곡), **ADR-048**(묶음 적재의 코드 배치), **ADR-053**(관리자가 적재된 책을 조회하는 API), **ADR-054**, **ADR-056**
- `app/core/ports.py` — `BookReader`와 그 레코드(앞의 step), `MentionedTrack`, `SceneToStore`(장면이 저장되는 모양)
- `app/books/service.py` — 앞의 step이 만든 독자용 service. 같은 모양으로 만든다
- `app/admin/service.py` — `app/admin/`의 service가 포트에만 기대는 방식
- `tests/books/test_service.py` — 독자용 service의 테스트
- `tests/admin/test_service.py` — `app/admin/`의 service의 import를 확인하는 방식
- `tests/support/books.py`, `tests/support/test_books.py` — `FakeBookReader`
- `tests/core/test_ports.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

관리자용 조회의 읽기 포트와 레코드를 선언하고, 그 포트에만 기대는 조회 service와 테스트용 가짜를 만든다. 포트의 구현(repository)과 경로는 뒤의 step이 만든다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(4-books-reader): RED — 관리자용 조회 service`로 커밋한 뒤 service를 구현한다. `app/admin/books_service.py`는 RED 커밋에 없어야 한다.

### 1. 포트와 레코드 — `app/core/ports.py`

아래 이름과 모양으로 선언한다. 뒤의 step 파일들이 이 이름을 그대로 쓴다. 레코드는 모두 `@dataclass(frozen=True)`다. 시각은 시간대가 있는 `datetime`이다.

```python
@dataclass(frozen=True)
class InspectedBookEntry:
    """관리자용 책 목록의 항목 하나."""
    id: str
    title: str
    author: str | None
    language: str
    current_version_no: int   # is_current인 버전의 번호
    version_count: int        # 저장된 버전의 수
    created_at: datetime      # 처음 적재한 시각 (books.created_at)
    updated_at: datetime      # 마지막으로 적재한 시각 (books.updated_at)

@dataclass(frozen=True)
class InspectedVersionEntry:
    version_no: int
    is_current: bool
    created_at: datetime      # 그 버전을 적재한 시각 (book_versions.created_at)

@dataclass(frozen=True)
class InspectedBook:
    """책 한 권의 정보와 버전의 목록. versions는 version_no의 내림차순이다."""
    id: str
    title: str
    author: str | None
    language: str
    created_at: datetime
    updated_at: datetime
    versions: tuple[InspectedVersionEntry, ...]

@dataclass(frozen=True)
class InspectedChapterOutline:
    """버전의 챕터 하나. scene_count는 그 챕터의 문장 범위와 한 문장이라도 겹치는 장면의 수다."""
    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    scene_count: int

@dataclass(frozen=True)
class InspectedEmbeddingModel:
    """그 버전의 장면 벡터가 저장된 모델 하나. scene_count는 그 모델의 벡터가 있는 장면의 수다."""
    name: str
    dim: int
    scene_count: int

@dataclass(frozen=True)
class InspectedVersion:
    """버전 하나의 요약. chapters는 번호순, embedding_models는 이름의 오름차순이다."""
    book_id: str
    version_no: int
    is_current: bool
    created_at: datetime
    chapter_count: int
    sentence_count: int
    scene_count: int
    chapters: tuple[InspectedChapterOutline, ...]
    embedding_models: tuple[InspectedEmbeddingModel, ...]

@dataclass(frozen=True)
class InspectedScene:
    """저장된 장면 하나. 벡터의 값은 담지 않는다(ADR-053)."""
    external_id: str                             # 묶음의 장면 ID. 데이터베이스의 UUID가 아니다
    start_sentence_idx: int
    end_sentence_idx: int
    caption: str
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    mentioned_tracks: tuple[MentionedTrack, ...]
    embedding_models: tuple[str, ...]            # 이 장면의 벡터가 저장된 모델의 이름, 오름차순

@dataclass(frozen=True)
class InspectedChapter:
    """버전의 챕터 하나의 본문과, 그 챕터에 걸친 장면. scenes는 start_sentence_idx의 오름차순이다."""
    book_id: str
    version_no: int
    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    paragraphs: Sequence[Mapping[str, object]]
    scenes: tuple[InspectedScene, ...]

class BookInspector(Protocol):
    """관리자용 조회 service(app/admin/books_service.py)가 적재된 책을 읽는 곳(ADR-056)."""
    async def inspect_books(self) -> list[InspectedBookEntry]: ...
    async def inspect_book(self, book_id: str) -> InspectedBook | None: ...
    async def inspect_version(self, book_id: str, version_no: int) -> InspectedVersion | None: ...
    async def inspect_chapter(
        self, book_id: str, version_no: int, chapter_no: int
    ) -> InspectedChapter | None: ...
```

못 박을 것:

- **메서드의 이름은 `BookReader`의 것과 겹치지 않는다.** 이유: `BooksRepository` 하나가 두 포트를 함께 만족한다(ADR-056).
- **어느 레코드에도 벡터의 값을 담는 필드가 없다.** 벡터에 관해 담는 것은 모델의 이름과 장면의 수뿐이다(ADR-053).
- 장면의 ID는 묶음의 장면 ID(`scenes.external_id`)다. 데이터베이스의 `scenes.id`(UUID)를 담는 필드를 두지 않는다.
- 없는 평가 라벨과 없는 아티스트는 `None`이다. 빈 목록이나 빈 문자열과 구분한다(ADR-041, ADR-042).
- 없는 대상은 예외가 아니라 `None`이다.
- 순서의 약속(버전은 번호의 내림차순, 챕터는 번호순, 장면은 시작 문장순, 모델은 이름순)과 "걸친다"의 뜻을 포트와 레코드의 docstring에 적는다. 구현은 뒤의 step이 한다.
- `ports.py`의 import는 지금 그대로 둔다.

### 2. service — `app/admin/books_service.py`

```python
class BookInspectionService:
    def __init__(self, inspector: BookInspector) -> None: ...
    async def list_books(self) -> list[InspectedBookEntry]: ...
    async def get_book(self, book_id: str) -> InspectedBook: ...                                    # 없으면 NOT_FOUND
    async def get_version(self, book_id: str, version_no: int) -> InspectedVersion: ...             # 없으면 NOT_FOUND
    async def get_chapter(self, book_id: str, version_no: int, chapter_no: int) -> InspectedChapter: ...  # 없으면 NOT_FOUND
```

- 포트가 `None`을 돌려주면 `NOT_FOUND.error()`(`app/core/errors.py`)를 던진다. 값을 돌려주면 그대로 돌려준다.
- **`app/core/`만 import한다.** `sqlalchemy`, `app.adapters`, `app.books`, `fastapi`를 import하지 않는다(ADR-056).
- 묶음 적재의 service(`app/admin/service.py`)에 조회의 코드를 넣지 않는다. 조회는 이 파일에 둔다.
- 번호의 범위와 책 ID의 형식을 검사하지 않는다. 본문과 캡션을 로그에 남기지 않는다.

### 3. 가짜 — `tests/support/books.py`에 더한다

```python
class FakeBookInspector:
    """BookInspector의 가짜. 넘겨받은 값으로 답하고, 불린 내용을 calls에 기록한다."""
    def __init__(
        self,
        books: Sequence[InspectedBook] = (),
        versions: Sequence[InspectedVersion] = (),
        chapters: Sequence[InspectedChapter] = (),
    ) -> None: ...
    calls: list[tuple[object, ...]]
```

- `inspect_books`는 `books`에서 `InspectedBookEntry`를 만들어 받은 순서로 돌려준다(`current_version_no`는 `is_current`인 버전의 번호, `version_count`는 `versions`의 길이). 나머지는 책 ID, 버전 번호, 챕터 번호가 모두 같은 값을 돌려주고 없으면 `None`이다.
- 뒤의 step(경로의 단위 테스트)이 이 가짜와 `calls`를 쓴다. 도우미의 테스트는 `tests/support/test_books.py`에 더한다.

### 4. 테스트 — `tests/admin/test_books_service.py`

- **TC-4.5.1**: 가짜가 `None`을 돌려줄 때 `get_book`, `get_version`, `get_chapter`가 `NOT_FOUND`를 던진다. 값을 돌려줄 때에는 가짜가 돌려준 바로 그 값이 나온다. 가짜의 `calls`로 책 ID, 버전 번호, 챕터 번호가 그대로 넘어갔는지 본다.
- **TC-4.5.12** 가운데 이 파일에 관한 부분: `app/admin/books_service.py`가 `sqlalchemy`, `app.adapters`, `app.books`를 import하지 않는다(AST).
- `tests/core/test_ports.py`에 `BookInspector`의 선언 확인을 더하고, `FakeBookInspector`가 `BookInspector`를 구조적으로 만족하는지 본다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_books_service.py tests/core/test_ports.py tests/support -v
git log --oneline | grep "test(4-books-reader): RED — 관리자용 조회 service"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 없는 대상에 `None`을 그대로 돌려줘도 초록이면 TC-4.5.1이 틀렸다. 세 기능을 모두 본다.
- `get_chapter`가 `version_no`와 `chapter_no`를 바꿔 넘겨도 초록이면 TC-4.5.1이 틀렸다. 두 번호를 서로 다른 값으로 부르고 `calls`를 견준다.
- `get_version`이 버전 번호를 넘기지 않고 언제나 최신 버전을 읽어도 초록이면 TC-4.5.1이 틀렸다.
- service가 `app.books.repository`를 import해도 초록이면 TC-4.5.12가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. `scripts/check.sh`의 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? Protocol이 `app/core/ports.py`에만 있는가? `app/admin/books_service.py`가 `app/books/`를 import하지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (포트와 레코드의 이름, service의 클래스와 메서드, `FakeBookInspector`의 생성자와 `calls`의 모양을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/books/repository.py`를 고치지 마라. 이유: 포트의 선언과 구현은 서로 다른 step이다. 구현은 다음 step의 일이다.
- 경로(`app/admin/books_router.py`)와 응답 형식(`app/admin/books_schemas.py`)을 만들지 마라. 이유: 뒤의 step의 일이다.
- `BookReader`와 그 레코드, 독자용 service를 고치지 마라. 관리자용 필드를 독자용 레코드에 더하지 마라. 이유: 독자용 포트에는 장면과 옛 버전이 없어야 한다(ADR-056).
- 포트에 위에 적지 않은 메서드나 필드를 더하지 마라. 필요하다고 판단되면 더하지 말고 `blocked`로 적고 멈춘다. 이유: 뒤의 step 파일이 이 이름과 모양을 그대로 쓴다.
- `app/admin/router.py`, `service.py`, `schemas.py`, `validation.py`를 고치지 마라. 이유: 묶음 적재의 파일이다(ADR-056).
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
