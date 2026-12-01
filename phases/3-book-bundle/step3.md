# Step 3: books-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.1(T3.1.3과 "못 박을 것")
- `docs/backlog/epic-3/testcase.md` — 문서 머리의 "정상 묶음", TC-3.1.8 ~ TC-3.1.12
- `docs/API.md` 4.9절 — 동작 순서(시퀀스 다이어그램)에서 저장하는 부분
- `docs/AI_CONTRACT.md` 6절 — 같은 것을 다시 올릴 때
- `docs/ADR.md` — **ADR-012**, **ADR-013**, **ADR-019**(동기 적재, 한 트랜잭션), **ADR-033**(다른 기능의 저장소를 넣는 방식), **ADR-043**, **ADR-047**, **ADR-048**
- `app/core/ports.py` — 이전 step이 선언한 `BookStore`, `BookToStore`, `ChapterToStore`, `SceneToStore`, `MentionedTrack`, `EmbeddingModelInfo`
- `app/core/models.py`, `app/books/models.py` — 테이블 선언
- `app/auth/repository.py` — repository를 쓰는 방식(커밋하지 않음, ORM 객체가 아니라 문장을 실행함)과 의존성 함수 `get_auth_repository`
- `app/core/database.py` — `DbSession`, `get_db_session`(트랜잭션의 경계)
- `tests/auth/test_repository.py` — repository를 실제 데이터베이스에서 시험하는 방식
- `tests/conftest.py` — `clean_db`, `db_engine`, `db_session_factory`
- `tests/support/bundles.py` — 이전 step이 만든 도우미
- `tests/core/test_ports.py` — repository가 포트를 구조적으로 만족하는지 확인하는 방식

스키마는 프롬프트에 주입되는 `docs/ARCHITECTURE.md` 6절에 있다.

## 작업

`BookStore` 포트를 구현하는 repository와, 요청의 데이터베이스 세션으로 그것을 만드는 의존성 함수를 만든다.

### `app/books/repository.py`

```python
class BooksRepository:
    """BookStore(app/core/ports.py)를 구조적으로 만족한다."""
    def __init__(self, session: AsyncSession) -> None: ...
    async def list_embedding_models(self) -> list[EmbeddingModelInfo]: ...
    async def save_book_version(self, book: BookToStore) -> int: ...

def get_books_repository(session: DbSession) -> BooksRepository: ...
```

`save_book_version`의 순서(API.md 4.9절의 동작 순서와 같다):

1. `books`의 행을 넣거나 갱신해서 **잠근다**. `INSERT ... ON CONFLICT (id) DO UPDATE`로 제목, 저자, 언어를 새 값으로 덮어쓰고 `updated_at`을 지금으로 바꾼다. `created_at`은 바꾸지 않는다.
2. 그 책의 가장 큰 `version_no`를 읽어 1을 더한다. 버전이 없으면 1이다.
3. 그 책의 현재 버전의 `is_current`를 내린다.
4. 새 버전을 `is_current`가 참으로 넣는다.
5. 챕터, 장면, 장면의 벡터를 넣는다.
6. 새 `version_no`를 돌려준다.

못 박을 것:

- **1번이 2번보다 먼저다.** 순서를 바꾸면 같은 책의 동시 적재 둘이 같은 번호를 계산한다(ADR-047). 1번의 문장이 그 행의 잠금을 트랜잭션이 끝날 때까지 쥐므로, 뒤에 온 적재는 앞의 적재가 커밋할 때까지 1번에서 기다린다.
- **3번이 4번보다 먼저다.** 책마다 현재 버전이 하나라는 부분 유니크 인덱스를 어기지 않기 위해서다.
- 이전 버전의 행을 지우거나 고치지 않는다. 바꾸는 것은 `is_current` 하나다(ADR-013).
- **커밋하지 않는다.** `commit()`, `begin()`을 부르지 않는다. 트랜잭션의 끝은 요청의 데이터베이스 세션(`get_db_session`)이 정한다. 그래야 저장 중에 문제가 생겼을 때 전부 되돌려진다(ADR-019).
- 등록된 모델을 메모리에 담아 두지 않는다. `list_embedding_models`는 부를 때마다 `SELECT`한다. 모듈 수준의 캐시, `functools.cache`, 클래스 속성에 담아 두지 마라(ADR-043).
- `list_embedding_models`가 돌려주는 순서는 이름순으로 고정한다.
- 벡터는 받은 값 그대로 넣는다. 정규화하거나 차원을 맞추지 않는다. 그것은 검증 로직이 끝낸 일이다. 모델의 이름이 `embedding_models`에 없으면 외래 키 위반이 나며, 그 예외를 삼키지 않는다.
- 평가 라벨이 없는 장면의 네 컬럼은 `NULL`이다. `mentioned_tracks`는 언급된 곡이 없으면 빈 목록(`[]`)이며 `NULL`이 아니다. `mentioned_tracks`의 항목은 `{"title": ..., "artist": ...}`의 모양으로 받은 순서대로 담는다.
- `chapters.content`에는 `ChapterToStore.content`를 그대로 담는다.
- 장면과 벡터는 행마다 왕복하지 않고 여러 행을 한 번에 넣는다. 이유: 장편은 장면이 수천 개이고, 적재는 한 요청 안에서 끝나야 한다(ADR-019). 장면의 `id`가 벡터의 외래 키로 필요하므로 `INSERT ... RETURNING`을 쓰는 것이 자연스럽다.
- repository는 `app/core/ports.py`의 레코드를 받고 돌려준다. ORM 객체를 밖으로 내보내지 않는다.

`app/main.py`에는 아직 아무것도 잇지 않는다. 이 repository를 쓰는 경로는 뒤의 step이 만든다.

### 테스트 — `tests/books/test_repository.py`

`integration` 테스트다. TC-3.1.8 ~ TC-3.1.12를 testcase.md의 합격 기준 그대로 확인한다.

- 저장할 `BookToStore`는 테스트 안에서 직접 만든다(검증 로직은 아직 없다). testcase.md의 "정상 묶음"에 해당하는 책을 만드는 도우미를 `tests/support/`에 두면 뒤의 step도 쓸 수 있다(예: `tests/support/bundles.py`의 `normal_book_to_store()`와 그 테스트).
- 확인은 repository가 아니라 SQL로 한다. repository가 저장한 것을 repository로 읽어 확인하면 둘이 같이 틀려도 초록이다.
- **TC-3.1.10**: 서로 다른 두 세션으로 한다. 첫 세션이 저장을 끝내고 커밋하지 않은 상태에서 둘째 세션의 저장을 태스크로 띄우고, 잠깐 기다린 뒤에도 그 태스크가 끝나지 않았음을 단언한다. 그다음 첫 세션을 커밋하고 둘째 태스크가 끝나기를 기다린다. 버전 번호가 1과 2이고 `is_current`가 참인 버전이 하나임을 SQL로 확인한다. 교착에 빠져 테스트가 영원히 멈추지 않도록 기다림에 시간 제한을 둔다.
- **TC-3.1.11**: 저장한 세션을 `rollback()`한 뒤, 다른 연결로 다섯 테이블에 행이 없음을 확인한다.
- **TC-3.1.12**: 같은 repository 인스턴스로 두 번 읽는다. 4차원 벡터와 512차원 벡터가 한 테이블에 함께 저장되는지 확인한다.
- `tests/core/test_ports.py`에 `BooksRepository`가 `BookStore`를 구조적으로 만족한다는 확인을 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_repository.py tests/core/test_ports.py tests/support -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `books`의 행을 잠그지 않고 `SELECT max(version_no)`부터 해도 초록이면 TC-3.1.10이 틀렸다. (둘째 저장이 첫 세션의 커밋 전에 끝나 버리는지를 단언해야 한다.)
- 다시 저장할 때 이전 버전의 챕터나 장면을 지우거나, `is_current`를 내리지 않거나, `books.title`을 덮어쓰지 않거나, `created_at`을 바꿔도 초록이면 TC-3.1.9가 틀렸다.
- repository가 스스로 `commit()`해도 초록이면 TC-3.1.11이 틀렸다.
- 모델의 목록을 처음 읽은 값으로 담아 두어도 초록이면 TC-3.1.12가 틀렸다.
- 평가 라벨이 없는 장면에 `0`이나 `[]`를 넣어도, 언급된 곡이 없는 장면의 `mentioned_tracks`를 `NULL`로 넣어도 초록이면 TC-3.1.8이 틀렸다.
- `chapters.last_sentence_idx`를 넘긴 값이 아닌 것으로 넣어도, `content`를 비워도 초록이면 TC-3.1.8이 틀렸다.
- 벡터를 장면마다 같은 값으로 넣어도 초록이면 TC-3.1.8이 틀렸다. 장면마다 서로 다른 벡터를 넘기고 장면별로 견준다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/books/`가 `app/admin/`이나 `app/adapters/`를 import하지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (클래스와 의존성 함수의 이름, `tests/support/`에 더한 도우미의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 책을 읽는 메서드(책 목록, 챕터 본문, 장면 찾기)를 만들지 마라. 이유: 책을 조회하는 Epic(E4)의 일이다. 이 repository가 가지는 것은 포트의 두 기능뿐이다.
- 책이나 버전을 지우는 메서드, 임베딩 모델을 넣고 빼는 메서드를 만들지 마라. 이유: 그 일은 SQL로만 한다(ADR-043, D-58).
- 묶음의 규격을 검사하지 마라(벡터의 길이, 책 ID의 형식 등). 이유: 검증 로직의 일이며, 두 곳에 있으면 서로 어긋난다. 데이터베이스의 제약이 마지막 방어선이다.
- 모델이나 마이그레이션을 고쳐야 할 것 같으면 고치지 말고 `blocked`로 적고 멈춘다. 이유: 스키마는 앞의 step에서 6절대로 확정했다.
- 기존 테스트를 깨뜨리지 마라
