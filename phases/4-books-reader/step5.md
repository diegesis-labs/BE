# Step 5: inspector-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.2의 "못 박을 것"(없음, 담을 수 없는 값, 질의 수), S4.4(T4.4.2와 "못 박을 것")
- `docs/backlog/epic-4/testcase.md` — 문서 머리의 "정상 책", "옛 책", "다른 책"과 기대하는 수, TC-4.4.1 ~ TC-4.4.10, "이 Epic에서 판정하지 않는 것"
- `docs/API.md` 4.11절 전체 — 응답 필드의 뜻. 특히 버전 요약의 표와 챕터 조회의 "설명"
- `docs/ADR.md` — **ADR-013**, **ADR-041**, **ADR-042**, **ADR-047**(책 정보는 `books`의 값), **ADR-053**, **ADR-054**, **ADR-056**
- `app/core/ports.py` — 앞의 step이 선언한 `BookInspector`와 `Inspected…` 레코드, `MentionedTrack`
- `app/books/repository.py` 전체 — 저장 기능과, 앞의 step이 더한 독자용 읽기(`list_books`, `get_book`, `get_chapter`). 담을 수 없는 값을 가리는 방식을 그대로 쓴다
- `app/books/models.py`, `app/core/models.py` — 테이블 선언(`SceneEmbeddingModel`, `EmbeddingModelModel` 포함)
- `tests/books/test_repository_reader.py` — 독자용 읽기의 통합 테스트. 책을 넣는 방식, 보낸 문장을 세는 방식
- `tests/support/books.py` — `normal_book`, `old_book`, `another_book`, 책을 따로 커밋해 저장하는 도우미, 큰 책을 만드는 도우미
- `tests/core/test_ports.py`

스키마는 프롬프트에 주입되는 `docs/ARCHITECTURE.md` 6절에 있다. 이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`BooksRepository`에 `BookInspector`의 네 기능을 구현한다. 저장 기능과 독자용 읽기는 건드리지 않고 더하기만 한다.

### 1. `app/books/repository.py`

```python
class BooksRepository:
    ...  # 기존의 저장 기능과 독자용 읽기는 그대로 둔다
    async def inspect_books(self) -> list[InspectedBookEntry]: ...
    async def inspect_book(self, book_id: str) -> InspectedBook | None: ...
    async def inspect_version(self, book_id: str, version_no: int) -> InspectedVersion | None: ...
    async def inspect_chapter(
        self, book_id: str, version_no: int, chapter_no: int
    ) -> InspectedChapter | None: ...
```

못 박을 것:

- **읽는 버전은 요청한 `version_no`의 버전이다.** 최신 버전으로 바꿔 읽지 않는다. 다른 책의 버전, 같은 책의 다른 버전의 챕터와 장면이 섞이지 않는다.
- **책 정보(제목, 저자, 언어, 두 시각)는 어느 버전을 읽든 `books`의 값이다**(ADR-047).
- `inspect_books`의 순서는 독자용 목록과 같다(`books.created_at`의 오름차순, 같으면 `id`). `current_version_no`는 `is_current`인 버전의 번호이고 `version_count`는 그 책의 버전 수다.
- `inspect_book`의 `versions`는 `version_no`의 **내림차순**이다.
- **"장면이 챕터에 걸친다"는 `scene.start_sentence_idx <= chapter.last_sentence_idx`이고 `scene.end_sentence_idx >= chapter.first_sentence_idx`라는 뜻이다.** 양 끝의 문장도 범위에 든다. 장면의 시작만으로, 또는 장면이 챕터 안에 완전히 드는지로 판단하지 않는다.
- **`inspect_version`의 챕터별 `scene_count`와 `inspect_chapter`의 `scenes`는 위의 같은 기준을 쓴다.** 조건을 두 곳에 따로 적지 말고 한 곳에 두어 함께 쓴다. 이유: 요약의 수와 조회의 목록 길이가 언제나 같아야 한다(API.md 4.11절).
- 경계를 넘는 장면은 걸친 챕터마다 센다. 그래서 챕터별 `scene_count`의 합은 버전의 `scene_count`보다 클 수 있다. 버전의 `scene_count`는 그 버전의 장면 수 그대로다.
- 장면이 없는 챕터도 `inspect_version`의 `chapters`에 `scene_count` `0`으로 나오고, `inspect_chapter`는 `None`이 아니라 빈 `scenes`를 돌려준다.
- `inspect_chapter`의 장면은 `start_sentence_idx`의 오름차순이다. **장면의 범위를 챕터에 맞춰 자르지 않는다.** 저장된 값 그대로 돌려준다(ADR-053).
- `sentence_count`는 그 버전의 챕터들의 `last_sentence_idx` 가운데 가장 큰 값에 1을 더한 값이다. 본문(`content`)을 읽어서 세지 않는다.
- `inspect_version`의 `embedding_models`에는 **그 버전의 장면에 벡터가 하나라도 있는 모델만** 담는다. 등록만 되고 그 버전에 벡터가 없는 모델을 `scene_count` `0`으로 담지 않는다. 순서는 모델 이름의 오름차순이고, `dim`은 `embedding_models.dim`이다. 장면의 `embedding_models`(이름의 목록)도 이름의 오름차순이다.
- **벡터의 값(`scene_embeddings.embedding`)을 읽어 오지 않는다.** 읽는 것은 어느 장면에 어느 모델의 행이 있는지뿐이다. ORM 객체를 통째로 읽으면 벡터가 따라오므로, 필요한 컬럼만 골라 읽는다. 이유: 응답에 담지 않는 512개의 실수를 장면마다 읽으면 느려지기만 한다(ADR-053).
- `inspect_version`은 `chapters.content`를 읽어 오지 않는다.
- 장면의 ID는 `scenes.external_id`다. 평가 라벨의 `tags`와 `gems`는 저장된 값이 SQL의 `NULL`이면 `None`이고, 목록이면 튜플이다. `mentioned_tracks`는 저장된 순서대로 `MentionedTrack`으로 담고, `artist`가 없거나 `null`이면 `None`이다. 빈 목록이나 빈 문자열로 바꾸지 않는다.
- **한 기능이 보내는 질의의 수는 챕터와 장면의 수와 상관없이 같다.** 챕터마다 장면을 세는 질의, 장면마다 모델을 읽는 질의를 보내지 않는다.
- 질의를 여럿으로 나누면, 뒤의 질의는 앞의 질의가 읽은 그 버전의 `id`로 읽는다.
- 없는 대상(없는 책, 그 책에 없는 버전 번호, 그 버전에 없는 챕터 번호)은 `None`이다. 데이터베이스가 담을 수 없는 값(U+0000이 든 책 ID, 32비트 정수를 넘는 번호)은 독자용 읽기와 같은 방식으로 질의를 보내기 전에 가려 `None`을 돌려준다. 질의의 예외를 잡아 `None`으로 바꾸지 않는다.
- 읽기만 한다. 커밋하지 않고, 행을 잠그는 읽기를 쓰지 않는다. 포트의 레코드를 돌려준다. 본문과 캡션을 로그에 남기지 않는다.

SQL로 현재 버전을 없앤 책, 챕터가 없는 버전처럼 적재 경로로는 만들 수 없는 상태는 판정하지 않는다. 그런 상태를 위한 분기를 만들지 않는다.

### 2. 테스트 — `tests/books/test_repository_inspector.py` (새 파일)

`integration` 테스트다. TC-4.4.1 ~ TC-4.4.10을 testcase.md의 합격 기준 그대로 확인한다.

- 책은 `tests/support/books.py`의 도우미와 `save_book_version`으로 넣는다. 시각의 기대값은 SQL로 `books`와 `book_versions`에서 직접 읽어 견준다.
- **TC-4.4.3, TC-4.4.4**: 정상 책의 벡터는 `test-random`을 먼저 넣는다(도우미가 그렇게 만든다). 결과의 순서가 `muq-mulan`, `test-random`인지 본다. 버전 1에는 `test-random`이 아예 나오지 않아야 한다.
- **TC-4.4.7**: 돌려준 레코드를 통째로 견준다. 벡터의 값이 어느 필드에도 없음을 레코드의 필드 이름으로 확인한다.
- **TC-4.4.8**: 정상 책의 챕터는 그대로 두고 장면을 하나로 바꿔 다섯 경우를 각각 저장한다(책 ID를 경우마다 다르게 하거나 데이터베이스를 비운다). 경우마다 `inspect_version`의 2챕터 `scene_count`와 `inspect_chapter`의 2챕터 `scenes` 길이를 **둘 다** 읽어 기대값과 견주고, 서로 같은지도 본다.
- **TC-4.4.9**: 한 세션으로 이어서 부른다. 요약과 챕터 조회 둘 다 본다.
- **TC-4.4.10**: 챕터 3개에 장면 3개인 책과 챕터 40개에 장면 400개인 책에서 네 기능의 문장 수가 각각 같다. 보낸 문장이 모두 `SELECT`로 시작하고, 어느 문장도 `scene_embeddings.embedding` 컬럼을 고르지 않는다. 문장의 글자에서 그 컬럼을 찾는 확인이 실제로 찾아내는지(벡터를 읽는 문장을 넣어 보아) 함께 확인한다.
- `tests/core/test_ports.py`에 `BooksRepository`가 `BookInspector`를 구조적으로 만족한다는 확인을 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/books tests/core/test_ports.py tests/support -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 버전 수를 세지 않고 `1`을 내도, 최신 버전 번호 대신 가장 작은 번호를 내도 초록이면 TC-4.4.1이 틀렸다.
- 버전을 번호의 오름차순으로 내도 초록이면 TC-4.4.2가 틀렸다.
- 요청한 `version_no`를 무시하고 최신 버전을 읽어도 초록이면 TC-4.4.4가 틀렸다(챕터 제목 `첫 장`, 장면 `old1`).
- 경계를 넘는 장면을 시작 문장이 든 챕터에만 세어 챕터별 수가 `2`, `1`, `0`이 되어도 초록이면 TC-4.4.3이 틀렸다.
- 장면이 없는 챕터를 `chapters`에서 빼도(안쪽 조인) 초록이면 TC-4.4.3이 틀렸다.
- 모델을 넣은 순서나 `id` 순서로 내도 초록이면 TC-4.4.3과 TC-4.4.7이 틀렸다. 넣는 순서가 `test-random` 먼저여야 드러난다.
- 등록된 모든 모델을 내서 버전 1에 `test-random`이 `0`으로 나와도 초록이면 TC-4.4.4가 틀렸다.
- `s2`의 범위를 챕터에 맞춰 `4~5`나 `6~7`로 잘라도 초록이면 TC-4.4.5가 틀렸다.
- 장면이 없는 챕터에 `None`을 돌려줘도 초록이면 TC-4.4.6이 틀렸다.
- 없는 `tags`를 빈 튜플로, 없는 `artist`를 빈 문자열로, 장면 ID를 UUID로 내도 초록이면 TC-4.4.7이 틀렸다.
- 겹침의 비교에서 `<=`를 `<`로 써도(양 끝을 뺌) 초록이면 TC-4.4.8이 틀렸다(`5~6`과 `9~10`이 `1`개여야 한다).
- 장면이 챕터 안에 완전히 들 때에만 세어도 초록이면 TC-4.4.8이 틀렸다(`0~11`이 `1`개여야 한다).
- 요약과 조회가 서로 다른 기준을 써도 초록이면 TC-4.4.8이 틀렸다.
- 버전 1의 3챕터를 버전 2에서 찾아 돌려줘도, `another-book`의 버전 `2`를 `sample-novel`의 것으로 돌려줘도 초록이면 TC-4.4.9가 틀렸다.
- 챕터마다 또는 장면마다 질의를 보내도, 벡터의 값을 읽어 와도 초록이면 TC-4.4.10이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/books/`가 `app/admin/`이나 `app/adapters/`를 import하지 않는가?
   - 저장 기능과 독자용 읽기의 동작이 그대로인가? 기존 `tests/books/`의 테스트를 고치지 않고 통과하는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (네 메서드가 보내는 질의의 수, 겹침의 조건을 둔 곳, `tests/support/books.py`에 더한 도우미가 있으면 그 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 벡터의 값을 돌려주는 메서드나 필드를 만들지 마라. 이유: 벡터의 값은 어느 경로로도 내주지 않는다(ADR-053).
- 읽은 위치로 장면을 찾는 메서드, 벡터를 검색하는 메서드를 만들지 마라. 이유: 위치 알림 Epic(E6)의 일이다.
- 저장 기능과 독자용 읽기(`list_books`, `get_book`, `get_chapter`)를 고치지 마라. 이유: 앞의 step과 Epic 3이 확정했다. 함께 쓰는 작은 도우미를 뽑는 것은 되지만 동작이 달라지면 안 된다.
- 모델이나 마이그레이션을 고치지 마라. 인덱스가 필요해 보여도 더하지 말고, 꼭 필요하면 `blocked`로 적고 멈춘다. 이유: 이 Epic에는 새 테이블과 마이그레이션이 없다.
- 읽은 결과를 메모리에 담아 두지 마라.
- service, 경로, 응답 형식을 만들거나 고치지 마라. 이유: 이 step은 repository 층만 다룬다.
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
