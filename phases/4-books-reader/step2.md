# Step 2: reader-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.2(T4.2.2와 "못 박을 것")
- `docs/backlog/epic-4/testcase.md` — 문서 머리의 "정상 책", "옛 책", "다른 책", TC-4.2.1 ~ TC-4.2.8, "이 Epic에서 판정하지 않는 것"
- `docs/API.md` 4.5절, 4.6절 — 조회하는 대상과 순서
- `docs/ADR.md` — **ADR-012**(본문의 저장 방식), **ADR-013**(이전 버전의 보존), **ADR-047**(책 영역 테이블의 제약), **ADR-054**, **ADR-056**
- `app/core/ports.py` — 이전 step이 선언한 `BookReader`, `BookListEntry`, `ChapterOutline`, `BookOutline`, `ChapterBody`
- `app/books/repository.py` 전체 — `BooksRepository`가 문장을 실행하고 포트의 레코드를 돌려주는 방식, 커밋하지 않는다는 것
- `app/books/models.py`, `app/core/models.py` — 테이블 선언
- `tests/books/test_repository.py` — repository를 실제 데이터베이스에서 시험하는 방식. 특히 `save_and_commit`과, 보낸 SQL 문장을 세는 테스트(`test_saving_more_scenes_does_not_send_more_statements`)
- `tests/conftest.py` — `clean_db`, `db_engine`, `db_session_factory`
- `tests/support/bundles.py` — `normal_book_to_store`, `unit_vector`(저장할 책과 벡터를 만드는 방식)
- `tests/support/books.py` — 이전 step이 만든 `FakeBookReader`
- `tests/core/test_ports.py` — repository가 포트를 구조적으로 만족하는지 확인하는 방식

스키마는 프롬프트에 주입되는 `docs/ARCHITECTURE.md` 6절에 있다. 이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`BooksRepository`에 `BookReader`의 세 기능을 구현한다. 저장 기능은 건드리지 않고 읽기를 더하기만 한다.

### 1. `app/books/repository.py`

```python
class BooksRepository:
    ...  # 기존의 list_embedding_models, save_book_version은 그대로 둔다
    async def list_books(self) -> list[BookListEntry]: ...
    async def get_book(self, book_id: str) -> BookOutline | None: ...
    async def get_chapter(self, book_id: str, chapter_no: int) -> ChapterBody | None: ...
```

못 박을 것:

- **읽는 버전은 `is_current`가 참인 버전 하나다.** 챕터의 수, 챕터 목록, 본문에 옛 버전의 행이 섞이지 않는다. 버전을 고르는 인자를 받지 않는다.
- **`list_books`의 순서는 `books.created_at`의 오름차순이고, 같으면 `id`의 오름차순이다.** `updated_at`이나 버전의 시각으로 정렬하지 않는다. 이유: 같은 책을 다시 적재해도 목록의 순서가 바뀌면 안 된다(ADR-054).
- `list_books`는 **질의 하나**로 읽는다. 책마다 챕터를 세는 질의를 따로 보내지 않는다.
- `get_book`의 챕터 목록은 `chapter_no`의 오름차순이다. **`chapters.content`를 읽어 오지 않는다.** 필요한 것은 번호, 제목, 문장 범위뿐이다. ORM 객체를 통째로 읽으면 `content`가 따라오므로, 필요한 컬럼만 골라 읽는다.
- `get_chapter`의 `paragraphs`는 `chapters.content`의 `paragraphs` 그대로다. 문단이나 문장을 다시 나누거나, 세거나, 정렬하지 않는다(ADR-012).
- 질의를 둘로 나누면, 뒤의 질의는 앞의 질의가 읽은 **그 버전의 `id`** 로 읽는다. `is_current`를 두 번 따로 조회하지 않는다. 이유: 두 질의 사이에 같은 책이 다시 적재되면 서로 다른 버전의 값이 섞인다.
- 한 기능이 보내는 질의의 수는 책의 챕터 수와 상관없이 같다.
- **없는 대상은 예외가 아니라 `None`이다.** 없는 책, 그 책의 최신 버전에 없는 챕터 번호(`0`, 음수, 마지막 번호보다 큰 수)가 모두 `None`이다.
- **데이터베이스가 담을 수 없는 값은 질의를 보내기 전에 가려 `None`을 돌려준다.** U+0000이 든 `book_id`, 32비트 정수의 범위를 넘는 `chapter_no`가 그렇다. **질의의 예외를 잡아서 `None`으로 바꾸지 마라.** 이유: 실패한 문장은 그 트랜잭션의 뒤 문장을 모두 실패시키고, 예외를 넓게 잡으면 다른 오류까지 `404`로 숨긴다.
- 값은 언제나 바인드 매개변수로 넘긴다. 문자열을 SQL에 이어 붙이지 않는다.
- **읽기만 한다.** `INSERT`, `UPDATE`, `DELETE`를 보내지 않고, 커밋하지 않는다. `SELECT ... FOR UPDATE`처럼 행을 잠그는 읽기도 쓰지 않는다.
- 포트의 레코드를 돌려준다. ORM 객체나 `Row`를 밖으로 내보내지 않는다.
- 본문을 로그에 남기지 않는다.

SQL로 현재 버전을 없앤 책처럼 적재 경로로는 만들 수 없는 상태는 판정하지 않는다(testcase.md의 "판정하지 않는 것"). 그런 상태를 위한 분기를 만들지 않는다.

### 2. 테스트용 책 — `tests/support/books.py`에 더한다

testcase.md 머리에 적힌 책을 `BookToStore`로 만드는 도우미를 둔다. 뒤의 step들도 이것을 쓴다.

```python
def normal_book() -> BookToStore: ...    # "정상 책"
def old_book() -> BookToStore: ...       # "옛 책"
def another_book() -> BookToStore: ...   # "다른 책"
```

- 값은 testcase.md의 머리를 그대로 따른다. 챕터의 문장 범위, 문단의 나뉨, 장면 `s1`·`s2`·`s3`의 범위와 라벨과 언급된 곡, 캡션(장면마다 다른 영어 문장), 두 모델의 벡터(넣는 순서는 `test-random`이 먼저)를 하나도 빼지 않는다. 옛 책의 문장 `text`는 정상 책과 달라야 한다.
- 벡터는 `tests/support/bundles.py`의 `unit_vector`로 만들고, 장면과 모델마다 다른 값으로 둔다.
- 책을 따로 커밋해 저장하는 도우미와, 챕터와 장면의 수를 정해 큰 책을 만드는 도우미(TC-4.2.8의 챕터 40개, 뒤의 step의 장면 400개)도 여기에 둔다. 이름과 시그니처는 정해서 `summary`에 적는다.
- 도우미의 테스트는 `tests/support/test_books.py`에 더한다. 정상 책이 testcase.md가 기대하는 수(챕터 3, 문장 12, 장면 3)와 맞는지 본다.

### 3. 테스트 — `tests/books/test_repository_reader.py` (새 파일)

`integration` 테스트다. TC-4.2.1 ~ TC-4.2.8을 testcase.md의 합격 기준 그대로 확인한다.

- 책은 `BooksRepository.save_book_version`으로 넣는다. 기대하는 값은 위 도우미가 만든 책에서 꺼낸다.
- **TC-4.2.2**: 옛 책, 다른 책, 정상 책을 이 순서로 **따로 커밋**한다. `created_at`은 트랜잭션이 시작한 시각이므로, 따로 커밋해야 서로 다르다.
- **TC-4.2.3**: 두 책을 **한 트랜잭션**에서 저장해 `created_at`이 같게 만든다. SQL로 두 값이 같음을 먼저 확인한다.
- **TC-4.2.6, TC-4.2.7**: 한 세션으로 이어서 부른다. 앞의 호출이 트랜잭션을 망가뜨리면 뒤의 호출이 실패하므로 드러난다.
- **TC-4.2.8**: 보낸 문장을 엔진의 이벤트로 기록해 수와 내용을 본다(기존 `tests/books/test_repository.py`의 방식). 챕터가 3개인 책과 40개인 책에서 세 기능의 문장 수가 각각 같고, `list_books`는 하나다. `get_book`이 보낸 문장에 `content`가 없다. 모든 문장이 `SELECT`로 시작한다.
- `tests/core/test_ports.py`에 `BooksRepository`가 `BookReader`를 구조적으로 만족한다는 확인을 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/books tests/core/test_ports.py tests/support -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 목록을 `updated_at`이나 `id`로만 정렬해도 초록이면 TC-4.2.2가 틀렸다. 옛 책 → 다른 책 → 정상 책의 순서로 저장하면 `updated_at` 순서는 `another-book`, `sample-novel`이고 `id` 순서도 `another-book`, `sample-novel`이다. 기대하는 순서는 `sample-novel`, `another-book`이다.
- `created_at`이 같을 때의 순서를 정하지 않아도 초록이면 TC-4.2.3이 틀렸다.
- 챕터 수를 모든 버전에서 세어 `5`를 내도, 버전마다 책이 한 줄씩 나와도 초록이면 TC-4.2.2가 틀렸다.
- `is_current`를 보지 않고 `version_no`가 가장 작은 버전이나 아무 버전을 읽어도 초록이면 TC-4.2.4와 TC-4.2.5가 틀렸다.
- 본문을 옛 버전에서 읽어도 초록이면 TC-4.2.5가 틀렸다. 옛 책과 정상 책의 문장 `text`가 달라야 드러난다.
- 큰 번호나 U+0000을 그대로 질의에 넘겨 데이터베이스의 오류가 올라와도 초록이면 TC-4.2.6과 TC-4.2.7이 틀렸다.
- 질의의 예외를 잡아 `None`을 돌려줘도 초록이면 TC-4.2.7이 틀렸다. 같은 세션의 다음 호출(`sample-novel`을 읽음)이 성공하는지 본다.
- `get_book`이 챕터를 ORM 객체로 읽어 `content`까지 가져와도, 챕터마다 질의를 보내도 초록이면 TC-4.2.8이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/books/`가 `app/admin/`이나 `app/adapters/`를 import하지 않는가?
   - Epic 3의 저장 기능(`save_book_version`, `list_embedding_models`)의 동작이 그대로인가? 기존 `tests/books/test_repository.py`를 고치지 않고 통과하는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (세 메서드가 보내는 질의의 수, 담을 수 없는 값을 가리는 방법, `tests/support/books.py`에 더한 도우미의 이름과 시그니처를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 장면이나 벡터를 읽는 메서드, 버전을 골라 읽는 메서드를 만들지 마라. 이유: 관리자용 읽기는 뒤의 step의 일이고, 독자용 포트에는 그 기능이 없어야 한다(ADR-056).
- `save_book_version`과 `list_embedding_models`를 고치지 마라. 이유: Epic 3이 확정한 저장의 동작이다.
- 모델이나 마이그레이션을 고치지 마라. 인덱스가 필요해 보여도 더하지 말고, 꼭 필요하면 `blocked`로 적고 멈춘다. 이유: 이 Epic에는 새 테이블과 마이그레이션이 없다(E4 문서의 "목표").
- 읽은 결과를 메모리에 담아 두지 마라(모듈 수준의 캐시, `functools.cache`). 이유: 다시 적재한 책이 다음 요청부터 보여야 한다.
- service, 경로, 응답 형식을 만들거나 고치지 마라. 이유: 이 step은 repository 층만 다룬다.
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
