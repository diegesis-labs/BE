# Step 7: reading-progress-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(테이블과 마이그레이션의 항목, 저장소는 커밋하지 않는다는 항목), S6.2의 T6.2.1과 T6.2.2, S6.2의 "못 박을 것"(저장은 문장 하나, `updated_at`, 재적재해도 지우지 않는다)
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태"의 사용자와 책), TC-6.2.1, TC-6.2.2, TC-6.2.3
- `docs/ADR.md` — **ADR-071**(`reading_progress`의 기본 키, 외래 키, `CHECK`, 넣거나 바꾸는 문장), **ADR-047**(책 영역 테이블의 제약을 정한 원칙), **ADR-033**(저장소 포트의 구현체는 그 폴더가 가진다)
- `app/core/ports.py` — step 6이 더한 `ReadingPosition`, `ReadingProgressStore`와 그 독스트링의 약속
- `app/books/models.py` — 책 영역의 모델이 컬럼, 외래 키(`ondelete="CASCADE"`), `CheckConstraint`, 시각 컬럼을 적는 방식. `SceneEmbeddingModel`이 다른 모듈의 테이블(`embedding_models`)을 이름으로 가리키는 방식
- `app/core/models.py` — `Base`와 제약의 이름을 짓는 규칙
- `app/books/repository.py` — `_upsert_and_lock_book`(`pg_insert(...).on_conflict_do_update(...)`와 `updated_at`을 `func.now()`로 적는 방식), `_storable_text`(담을 수 없는 값을 질의 전에 가리는 방식), 커밋하지 않는다는 머리말
- `migrations/versions/7ef6be8f2470_create_music_tables.py`, `migrations/versions/e4251c1bcbc8_create_book_tables.py` — 리비전 파일의 모양과 `downgrade`
- `migrations/env.py`, `tests/conftest.py`의 `MODEL_MODULES` — 모델 모듈의 목록
- `tests/music/test_models.py`의 `test_migration_creates_music_tables_and_downgrade_leaves_earlier_epics_alone`와 `MUSIC_COLUMNS`의 테스트 — 새 데이터베이스에서 마이그레이션을 올리고 내리는 방식, 컬럼의 타입과 `NOT NULL`을 보는 방식
- `tests/books/test_models.py` — `execute`, `rejection`(제약 위반을 종류와 이름으로 보는 방식), `insert_book_with_contents`, 행을 지우면 함께 지워지는지 보는 테스트
- `tests/books/test_repository_real.py`, `tests/books/test_repository_reader.py` — 실제 데이터베이스로 저장소를 시험하는 방식
- `tests/support/statements.py`(`recorded_statements`, `recorded_commits`), `tests/support/books.py`(`_chapter`, `sized_book`, `save_and_commit`), `tests/support/reading_progress.py`(step 6이 만든다)
- `tests/core/test_ports.py` — "저장소가 포트를 만족한다"를 보는 방식

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`reading_progress` 테이블의 모델과 마이그레이션을 만들고, 책 저장소 `BooksRepository`에 `ReadingProgressStore` 포트의 두 기능을 구현한다. `service`와 경로는 고치지 않는다(step 8, 9).

이 step의 테스트는 통합 테스트다(`@pytest.mark.integration`). testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

### 모델 — `app/books/models.py`

```python
class ReadingProgressModel(Base):
    __tablename__ = "reading_progress"
```

스키마는 `docs/ARCHITECTURE.md` 6절의 그림과 ADR-071 그대로다.

| 컬럼 | 타입 | 제약 |
| --- | --- | --- |
| `user_id` | `uuid` | 기본 키의 첫 컬럼. `users.id`로 가는 외래 키, `ON DELETE CASCADE` |
| `book_id` | `text` | 기본 키의 둘째 컬럼. `books.id`로 가는 외래 키, `ON DELETE CASCADE` |
| `chapter_no` | `integer` | `NOT NULL`, `CHECK (chapter_no >= 1)` |
| `first_sentence_idx` | `integer` | `NOT NULL`, `CHECK (first_sentence_idx >= 0)` |
| `updated_at` | `timestamptz` | `NOT NULL` |

- 컬럼은 모두 `NOT NULL`이다. 기본 키는 `(user_id, book_id)`다.
- **인덱스를 더하지 않는다.** 기본 키가 만드는 인덱스 하나뿐이다.
- `updated_at`에 데이터베이스의 기본값을 두지 않는다. `books.updated_at`과 같이, 저장소가 넣을 때와 바꿀 때 모두 `now()`를 적는다.
- `users.id`로 가는 외래 키는 **테이블 이름의 문자열**(`"users.id"`)로 적는다. `app/auth/`를 import하지 않는다. `user_id` 컬럼의 타입(`Uuid`)을 직접 적어, 외래 키에서 타입을 추론하게 두지 않는다. 이유: `users` 테이블의 모델을 불러오지 않은 채로도 이 모델로 문장을 만들 수 있어야 한다.
- 책의 버전을 가리키지 않는다. `book_versions`나 `chapters`로 가는 외래 키를 두지 않는다. 이유: 책이 다시 적재되어도 이 행은 그대로 남고, 저장된 위치가 최신 버전의 범위 안인지는 응답할 때 `service`가 가린다.
- 제약의 이름은 `Base`의 이름 규칙을 따른다.

### 마이그레이션 — `migrations/versions/`

- 리비전 파일을 하나 더한다. `down_revision`은 지금의 head인 `7ef6be8f2470`이다. `uv run alembic heads`로 head가 하나이고 그 값인지 먼저 확인한다. 다르면 `blocked`로 적고 멈춘다.
- `upgrade`는 `reading_progress` 테이블 하나를 만든다. `downgrade`는 **그 테이블만** 지운다. 다른 테이블, 확장, `embedding_models`의 행을 건드리지 않는다.
- 자동 생성(`alembic revision --autogenerate`)에 쓸 데이터베이스가 없으면, 앞의 리비전 파일을 본보기로 손으로 쓴다. 어느 쪽이든 만들어진 파일의 내용이 위의 표와 같은지 읽어서 확인한다.
- `app/books/models`는 이미 `migrations/env.py`와 `tests/conftest.py`의 `MODEL_MODULES`에 들어 있다. 새 모듈을 만들지 않으므로 목록을 고치지 않고, 들어 있는지만 확인한다.

### 저장소 — `app/books/repository.py`

`BooksRepository`에 두 메서드를 더한다. 시그니처는 포트 그대로다.

```python
async def save_position(self, user_id: UUID, book_id: str, position: ReadingPosition) -> None: ...
async def get_position(self, user_id: UUID, book_id: str) -> ReadingPosition | None: ...
```

못 박을 것:

- **`save_position`은 SQL 한 문장이다.** `INSERT ... ON CONFLICT (user_id, book_id) DO UPDATE`로 그 사용자와 그 책의 한 줄을 넣거나 바꾼다. 먼저 읽고 나서 넣거나 바꾸는 두 문장으로 쓰지 않는다. 동시에 온 두 요청이 둘 다 넣으려다 하나가 실패한다.
- **그 사용자와 그 책의 줄만 바꾼다.** 다른 사용자의 줄, 같은 사용자의 다른 책의 줄은 그대로다.
- **`updated_at`은 저장할 때마다 그 시각이다.** 넣을 때에도, 바꿀 때에도 `now()`를 적는다. 바꾸는 쪽(`DO UPDATE SET`)에서 `updated_at`을 빼면 처음 저장한 시각이 남는다.
- **`get_position`은 SQL 한 문장이다.** 그 쌍의 줄이 있으면 `ReadingPosition(chapter_no, first_sentence_idx)`를, 없으면 `None`을 돌려준다. 저장된 값을 그대로 돌려주며, 책의 최신 버전의 범위로 가리지 않는다. `books`, `book_versions`, `chapters`를 함께 읽지 않는다.
- `get_position`은 데이터베이스가 담을 수 없는 `book_id`(U+0000이 든 문자열)를 받으면 문장을 보내지 않고 `None`을 돌려준다. 이 파일의 다른 읽기가 쓰는 `_storable_text`를 쓴다.
- `save_position`은 검증을 마친 값만 받는다(포트의 약속). 책이나 챕터가 있는지, 범위 안인지를 다시 확인하지 않는다. 없는 사용자나 없는 책을 받으면 외래 키 위반이 그대로 올라간다. 잡아서 삼키지 않는다.
- **커밋하지 않는다.** `commit`, `rollback`, `begin`을 부르지 않는다. 트랜잭션은 요청마다의 세션이 끝낸다.
- 이 파일의 머리말과 클래스의 독스트링에 이 저장소가 `ReadingProgressStore`도 구현한다는 것을 지금의 사실로 적는다.

### 테스트 도우미 — `tests/support/reading_progress.py`에 더할 것

step 6이 만든 파일에 실제 데이터베이스의 테스트가 쓸 도우미를 더한다. step 8과 9의 테스트도 이것을 쓴다.

```python
BOOK_A = "book-a"   # testcase.md가 book_a라고 부르는 책의 ID
BOOK_B = "book-b"   # testcase.md가 book_b라고 부르는 책의 ID

def book_with_chapters(book_id: str, ranges: Sequence[tuple[int, int]]) -> BookToStore: ...
```

- testcase.md의 `book_a`, `book_b`는 케이스가 책을 부르는 이름이다. `books.id`의 `CHECK`(`^[a-z0-9]+(-[a-z0-9]+)*$`)가 밑줄을 받지 않으므로 책 ID는 `book-a`, `book-b`로 둔다.
- `book_with_chapters(book_id, ranges)`는 n번째 챕터(번호 n)가 `ranges[n-1]`의 문장 범위(첫 문장과 마지막 문장의 인덱스, 둘 다 포함)를 가진 책을 만든다. 장면과 벡터는 없다. 챕터의 본문은 그 범위의 문장을 가진다(`tests/support/books.py`가 챕터를 만드는 방식을 따른다). 예를 들어 `book_with_chapters(BOOK_A, [(0, 99), (100, 149)])`가 "정상 상태"의 `book_a`의 최신 버전이다.
- 같은 ID의 책을 다시 저장하면 저장소가 새 버전을 만든다. 그래서 `[(0, 199)]`를 먼저, `[(0, 99), (100, 149)]`를 다음에 저장하면 testcase.md의 버전 1과 버전 2가 된다.
- 도우미의 약속은 `tests/support/test_reading_progress.py`에 더해 확인한다. 챕터의 수, 챕터마다의 번호와 문장 범위, 장면이 없다는 것을 본다(데이터베이스 없이 본다).

### 테스트

**`tests/books/test_models_reading_progress.py` (새 파일, `integration`)**

`tests/music/test_models.py`와 `tests/books/test_models.py`의 방식을 따른다. 그 파일들의 도우미(`execute`, `rejection`, `execute_autocommit` 등)는 import해서 쓴다.

- **TC-6.2.1 — 컬럼.** `reading_progress`의 컬럼이 위 표의 다섯이고, 타입이 `uuid`, `text`, `integer`, `integer`, `timestamp with time zone`이며, 모두 `NOT NULL`이다(`information_schema.columns`). 기본 키가 `(user_id, book_id)`의 순서다. 이 테이블의 인덱스가 기본 키의 것 하나뿐이다(`pg_indexes`).
- **TC-6.2.1 — 되돌리기.** `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 동기 테스트로 둔다(Alembic 명령이 `asyncio.run()`을 부른다).
  1. 끝까지 올린다(`head`). 사용자 하나, 책 하나(챕터와 장면이 있는 것), 그 둘의 `reading_progress` 행 하나를 넣고 상태를 읽는다.
  2. 이 테이블을 만든 리비전까지 내리고, 한 단계 더(`7ef6be8f2470`으로) 되돌린 뒤 상태를 읽는다.
  3. 다시 끝까지 올리고 상태를 읽는다.
  - 되돌린 상태에서는 `reading_progress`만 없다. 앞 Epic의 테이블(인증, 책, 음악 영역)은 모두 있고, 넣어 둔 사용자와 책의 행, `embedding_models`의 행이 그대로다.
  - 다시 올린 상태는 처음과 같다(`reading_progress`가 있고, 컬럼이 같고, 앞 Epic의 테이블과 행이 그대로다).
  - **상태는 이름을 정한 테이블로만 본다**(`reading_progress`와 앞 Epic의 테이블). 이 Epic의 뒤의 step이 더하는 테이블(`recommendations` 등)이 생겨도 이 테스트를 고치지 않고 통과해야 한다. 같은 이유로 리비전의 ID를 상수로 적고, "head가 이 리비전이다"라고 단언하지 않는다.
  - 이 테이블을 만든 리비전의 `down_revision`이 `7ef6be8f2470`인지 본다.
- **TC-6.2.2 — 제약.** SQL로 행을 직접 넣어 본다(`updated_at`에는 `now()`를 적는다).
  - 같은 사용자와 같은 책의 행을 둘 넣으면 둘째가 기본 키 위반으로 거부된다. 같은 사용자의 다른 책, 다른 사용자의 같은 책은 받는다.
  - `chapter_no`가 `0`이면 `CHECK` 위반으로 거부되고 `1`은 받는다. `first_sentence_idx`가 `-1`이면 거부되고 `0`은 받는다. 위반의 종류(`CheckViolationError`)와 제약의 이름을 본다.
  - 없는 사용자나 없는 책을 가리키는 행은 외래 키 위반으로 거부된다.
  - 사용자의 `users` 행을 지우면 그 사용자의 `reading_progress` 행이 함께 없어지고 다른 사용자의 행은 남는다. 책의 `books` 행을 지우면 그 책의 행이 함께 없어지고 다른 책의 행은 남는다.
  - 컬럼 하나를 `NULL`로 넣으면 거부된다(다섯 컬럼 모두).

**`tests/books/test_repository_progress.py` (새 파일, `integration`)**

사용자 `reader`와 `other`(`users`에 SQL로 넣는다. 이메일은 `reader@example.com`, `other@example.com`), 책 `book-a`(버전 1은 `[(0, 199)]`, 최신 버전 2는 `[(0, 99), (100, 149)]`)와 `book-b`(`[(0, 39)]`)를 먼저 저장하고 커밋해 둔다.

- **TC-6.2.3.** 한 세션에서 차례로 한다.
  1. (`reader`, `book-a`)에 `(1, 50)`을 저장한다.
  2. SQL로 그 행의 `updated_at`을 하루 전으로 바꾼다.
  3. 같은 쌍에 `(2, 110)`을 다시 저장한다.
  4. (`reader`, `book-b`)에 `(1, 5)`, (`other`, `book-a`)에 `(1, 7)`을 저장한다.
  5. 세 쌍과 저장한 적 없는 (`other`, `book-b`)를 읽는다.
  - 테이블의 행이 셋이다. (`reader`, `book-a`)는 `(2, 110)`이고 `updated_at`이 하루 전의 값이 아니다(지금과 한 시간 안쪽이다). 나머지 둘은 저장한 값 그대로다. 없는 쌍은 `None`이다.
  - 저장은 호출마다 SQL 한 문장이고, 그 문장에 `ON CONFLICT`가 있다. 읽기도 호출마다 한 문장이다(`recorded_statements`).
  - 이 동안 커밋이 한 번도 없다(`recorded_commits`). 커밋하지 않고 세션을 되돌린(`rollback`) 뒤 다른 세션으로 보면 `reading_progress`에 행이 없다.
- **재적재.** `(1, 50)`을 저장하고 커밋한 뒤 `book-a`를 `[(0, 39)]`로 다시 저장하면(버전 3) `reading_progress`의 행이 `(1, 50)` 그대로 남아 있고, `get_position`도 `(1, 50)`을 돌려준다(저장소는 범위로 가리지 않는다).
- **담을 수 없는 책 ID.** U+0000이 든 `book_id`로 `get_position`을 부르면 `None`이고 보낸 문장이 없다.
- **없는 대상.** 없는 책의 ID로 `save_position`을 부르면 무결성 오류(`IntegrityError`)가 올라온다.

**`tests/core/test_ports.py`에 더할 것**

- `BooksRepository`가 `ReadingProgressStore`를 만족한다(이 파일이 `BooksRepository`와 다른 포트에 쓰는 방식 그대로). 기존 단언은 고치지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_models_reading_progress.py tests/books/test_repository_progress.py tests/core/test_ports.py tests/support/test_reading_progress.py -v
uv run pytest tests/books tests/music/test_models.py -v
scripts/compose-smoke.sh
scripts/check.sh
```

셋째 줄은 마이그레이션을 바꾸는 step이 돌리는 compose 스모크다(`docs/DEVELOPMENT.md` 2절). 새 리비전이 compose의 `migrate` 서비스에서 끝까지 올라가는지 본다. 이미지를 빌드하느라 몇 분이 걸린다.

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 마이그레이션을 되돌릴 수 없어도(`downgrade`가 비어 있거나 실패), `downgrade`가 다른 테이블을 지우거나 `embedding_models`의 행을 지워도, `NULL`을 받는 컬럼이 하나라도 있어도 초록이면 TC-6.2.1이 틀렸다.
- 인덱스를 하나 더해도, `user_id`나 `book_id`의 타입이 다르거나 기본 키의 컬럼이 하나뿐이어도 초록이면 TC-6.2.1이 틀렸다.
- 두 `CHECK` 가운데 하나를 빼도, 두 외래 키 가운데 하나에서 `ON DELETE CASCADE`를 빼도 초록이면 TC-6.2.2가 틀렸다. 사용자를 지우는 경우와 책을 지우는 경우를 따로 본다.
- 저장하는 문장의 조건이나 충돌의 대상에서 사용자나 책을 빼 다른 줄을 덮어도 초록이면 TC-6.2.3이 틀렸다(다른 사용자의 같은 책, 같은 사용자의 다른 책이 그대로인지 본다).
- 다시 저장할 때 `updated_at`을 그대로 둬도 초록이면 TC-6.2.3이 틀렸다(하루 전으로 바꾼 값이 남으면 실패해야 한다).
- 저장소가 스스로 커밋해도 초록이면 TC-6.2.3이 틀렸다(되돌린 뒤에 행이 남으면 실패해야 한다).
- 저장을 "읽고 나서 넣거나 바꾸는" 두 문장으로 써도 초록이면 TC-6.2.3이 틀렸다.
- `get_position`이 책의 최신 버전의 범위로 값을 가려 `None`을 돌려줘도, 책을 다시 적재할 때 `reading_progress`의 행이 지워지거나 바뀌어도 초록이면 재적재의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (모델 클래스의 이름, 마이그레이션 파일의 이름과 revision과 `down_revision`, `BooksRepository.save_position`과 `get_position`, `tests/support/reading_progress.py`의 `BOOK_A`, `BOOK_B`, `book_with_chapters`, 테스트가 사용자의 행을 넣는 방법, 새 테스트 파일의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/books/service.py`, `app/books/router.py`, `app/books/schemas.py`를 고치지 마라. 이유: `service`와 경로는 step 8과 9의 일이며, 한 step은 한 층만 다룬다.
- `reading_progress`에 인덱스, 버전을 가리키는 컬럼, 표에 없는 컬럼을 더하지 마라. 이유: 테이블은 `docs/ARCHITECTURE.md` 6절과 ADR-071 그대로다.
- 책을 저장하는 코드(`save_book_version`)가 `reading_progress`를 지우거나 고치게 하지 마라. 이유: 재적재해도 읽은 위치는 남기고, 응답할 때 범위로 가린다(S6.2 "못 박을 것").
- 저장소에서 커밋하지 마라. 이유: 트랜잭션은 요청마다의 세션이 끝낸다.
- 저장소에서 책이나 챕터를 찾거나 문장 인덱스의 범위를 검사하지 마라. 이유: 검증은 `service`가 `BookReader`로 한다(ADR-070, ADR-072). 저장소가 다시 하면 저장의 문장이 늘고 규칙이 두 곳에 생긴다.
- `app/books/models.py`에서 `app/auth/`를 import하지 마라. 이유: 기능 폴더는 서로 import하지 않는다(`docs/ARCHITECTURE.md` 8절). 외래 키는 테이블의 이름으로 적는다.
- 이미 있는 리비전 파일을 고치지 마라. 이유: 적용된 마이그레이션은 바꾸지 않는다. 새 리비전을 더한다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- 앞 Epic의 테스트는 `tests/core/test_ports.py`에 단언을 더하는 것 말고는 고치지 마라. 그 밖의 앞 Epic의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춰라. 이유: 고칠 수 있는 테스트의 목록은 Epic 문서가 정한다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 행을 통째로 견주던 것을 "행이 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
