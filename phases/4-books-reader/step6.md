# Step 6: inspector-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.5(T4.5.2와 "못 박을 것"), "범위 밖"
- `docs/backlog/epic-4/testcase.md` — 문서 머리, S4.5의 머리, TC-4.5.2 ~ TC-4.5.13, "이 Epic에서 판정하지 않는 것". TC-4.5.14는 사람이 PR을 합친 뒤에 하는 확인이며 이 step의 일이 아니다
- `docs/backlog/epic-3/testcase.md` — 문서 머리의 "정상 묶음"(TC-4.5.13이 쓴다)
- `docs/API.md` 2.1절(시각), 2.2절(로그인 상태), 2.3절(에러의 형식), 3절(엔드포인트 목록), 4.11절 전체
- `docs/ADR.md` — **ADR-033**, **ADR-048**, **ADR-052**, **ADR-053**, **ADR-054**, **ADR-055**, **ADR-056**, **ADR-057**, **ADR-058**, **ADR-059**
- `app/admin/books_service.py` — `BookInspectionService`
- `app/books/repository.py` — `BooksRepository`의 관리자용 읽기, `get_books_repository`
- `app/books/router.py`, `app/books/schemas.py` — 앞의 step이 만든 독자용 경로. 같은 모양으로 만든다
- `app/core/schemas.py` — `UtcDateTime`, `PathInt`, `Paragraph`
- `app/core/errors.py` — `NOT_FOUND`, `raises`
- `app/core/gate.py` — `require_admin`
- `app/admin/router.py`, `app/admin/schemas.py` — 묶음 적재의 경로와 응답 형식. 이 파일들은 고치지 않는다
- `app/main.py`
- `tests/books/test_router.py`, `tests/books/test_router_integration.py` — 독자용 경로의 테스트
- `tests/admin/test_router.py`, `tests/admin/test_router_integration.py` — 관리자의 쿠키를 만드는 방식(`add_login`, `add_admin_login`), 묶음을 올리는 도우미(`upload`), `app/admin/`의 import를 AST로 확인하는 방식
- `tests/support/books.py` — `FakeBookInspector`, 테스트용 책과 저장 도우미
- `tests/support/bundles.py` — `normal_bundle`, `to_zip_bytes`
- `tests/support/openapi.py`, `tests/test_main_routes.py`, `tests/test_main_openapi.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

관리자용 네 경로를 만들어 앱에 등록한다. 계약은 API.md 4.11절이며, 이 step 파일은 그 형식을 옮겨 적지 않는다. 4.11절을 그대로 따른다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(4-books-reader): RED — 관리자용 조회 경로`로 커밋한 뒤 구현한다.

### 1. 응답의 형식 — `app/admin/books_schemas.py`

```python
class AdminBookListItem(BaseModel): ...          # id, title, author, language, current_version_no, version_count, created_at, updated_at
class AdminBookListResponse(BaseModel): ...      # books
class AdminBookVersionItem(BaseModel): ...       # version_no, is_current, created_at
class AdminBookResponse(BaseModel): ...          # id, title, author, language, created_at, updated_at, versions
class AdminVersionChapterItem(BaseModel): ...    # chapter_no, title, first_sentence_idx, last_sentence_idx, scene_count
class AdminVersionEmbeddingModel(BaseModel): ... # name, dim, scene_count
class AdminVersionResponse(BaseModel): ...       # book_id, version_no, is_current, created_at, chapter_count, sentence_count, scene_count, chapters, embedding_models
class AdminMentionedTrack(BaseModel): ...        # title, artist
class AdminScene(BaseModel): ...                 # id, start_sentence_idx, end_sentence_idx, caption, valence, arousal, tags, gems, mentioned_tracks, embedding_models
class AdminChapterResponse(BaseModel): ...       # book_id, version_no, chapter_no, title, first_sentence_idx, last_sentence_idx, paragraphs, scenes
```

- 필드의 이름과 타입은 API.md 4.11절의 예시 그대로다. 계약에 없는 필드를 더하지 않는다.
- **시각 필드는 모두 `UtcDateTime`(`app/core/schemas.py`)이다.** 경로나 이 파일에서 시각을 따로 다듬지 않는다(ADR-055).
- **`paragraphs`는 `list[Paragraph]`이며, `Paragraph`는 `app/core/schemas.py`의 것을 가져다 쓴다.** 문단과 문장의 형식을 이 파일에 다시 선언하지 않고, `app/books/schemas.py`에서 가져오지도 않는다(ADR-059).
- `author`, `valence`, `arousal`, `tags`, `gems`, `AdminMentionedTrack.artist`는 `null`이 될 수 있다. **기본값을 두지 않는다.** 값이 없으면 필드를 빼지 않고 `null`로 담는다. `mentioned_tracks`, `scenes`, `embedding_models`는 없으면 빈 목록이다.
- **클래스의 이름은 위의 것을 그대로 쓴다.** 다른 폴더의 응답 형식(`BookListItem`, `BookResponse`, `ChapterItem`, `ChapterResponse`, `LoadedBook` 등)과 같은 이름을 쓰지 않는다. 이유: 이름이 겹치면 FastAPI가 OpenAPI 문서의 타입 이름에 모듈 경로를 붙이고(`app__admin__…`), 프론트엔드가 만든 타입의 이름이 그렇게 된다.
- 선언만 둔다. 판정하는 함수를 넣지 않는다. 이 파일은 TDD 가드의 개별 예외에 들어 있다(`scripts/hooks/tdd-guard.sh`).

### 2. 경로 — `app/admin/books_router.py`

```python
router = APIRouter(prefix="/api/admin/books", tags=["admin"], dependencies=[Depends(require_admin)])

def get_book_inspection_service(
    inspector: Annotated[BooksRepository, Depends(get_books_repository)],
) -> BookInspectionService: ...

@router.get("")
async def list_books(...) -> AdminBookListResponse: ...

@router.get("/{book_id}")
@raises(NOT_FOUND)
async def get_book(book_id: str, ...) -> AdminBookResponse: ...

@router.get("/{book_id}/versions/{version_no}")
@raises(NOT_FOUND)
async def get_version(book_id: str, version_no: PathInt, ...) -> AdminVersionResponse: ...

@router.get("/{book_id}/versions/{version_no}/chapters/{chapter_no}")
@raises(NOT_FOUND)
async def get_chapter(book_id: str, version_no: PathInt, chapter_no: PathInt, ...) -> AdminChapterResponse: ...
```

못 박을 것:

- **네 경로 모두 관리자 관문(`require_admin`)을 건다.** 관문은 다른 의존성보다 먼저 풀리게 건다. 관리자가 아닌 사람의 요청은 저장소를 부르지 않는다.
- **관문이 조회와 번호의 검사보다 먼저다.** 역할이 `user`인 사람이 없는 책을 조회하면 `404`가 아니라 `403 ADMIN_ONLY`이고, `versions/abc`를 부르면 `400`이 아니라 `403 ADMIN_ONLY`다. 이유: 관리자가 아닌 사람이 책이 있는지 없는지를 응답으로 알 수 없어야 한다.
- `book_id`는 제약 없는 문자열로, `version_no`와 `chapter_no`는 `PathInt`로 받는다. 범위 제약을 걸지 않는다. 정수가 아닌 표기는 `400 VALIDATION_ERROR`이고, `0`, 음수, 아주 큰 수는 `404`다(ADR-054, ADR-058).
- **응답의 어디에도 벡터의 값이 없다.** 장면의 `embedding_models`는 모델 이름의 목록이다(ADR-053).
- 장면의 `id`는 묶음의 장면 ID(`InspectedScene.external_id`)다.
- service가 던지는 `NOT_FOUND`는 그 service를 부르는 경로 함수에 `raises`로 적는다. `GET /api/admin/books`에는 적지 않는다(ADR-052).
- 경로는 service의 레코드를 응답 형식으로 바꾸기만 한다. 순서를 다시 정하거나, 장면을 고르거나, 수를 세지 않는다. 그것은 repository가 끝낸 일이다.
- **`app/admin/`에서 `app/books/`를 import하는 것은 이 파일이 `app.books.repository`에서 `BooksRepository`와 `get_books_repository`를 가져오는 것뿐이다**(묶음 적재의 `router.py`가 이미 가져오는 것은 그대로다). `app/books/schemas.py`, `app/books/service.py`, `app/books/router.py`를 import하지 않는다(ADR-056).
- **묶음 적재의 파일(`app/admin/router.py`, `service.py`, `schemas.py`, `validation.py`)에 조회의 코드를 넣지 않는다.** 라우터도 따로 만들어 `app/main.py`에 따로 등록한다.
- 설정은 요청을 받았을 때 읽는다. 본문, 캡션, 책 ID를 로그에 남기지 않는다.

### 3. 조립 — `app/main.py`

- `app/admin/books_router.py`의 라우터를 앱에 등록한다. 어댑터를 더 잇지 않는다.

### 4. 테스트

**`tests/admin/test_books_router.py`** (`unit`. 앱은 `create_app()`으로 만들고, `FakeBookInspector`를 `get_books_repository`에, `FakeAuthStore`를 관문에 끼운다. 데이터베이스를 쓰지 않는다.)

- **TC-4.5.2**: 네 경로 × 세 가지 사람. 주소의 책은 가짜에 없는 책이다. 세 경우 모두 `calls`가 비어 있다.
- **TC-4.5.10**: 정수가 아닌 여섯 표기와, 역할이 `user`인 사람이 부른 `versions/abc`.
- **TC-4.5.11**(문서): 네 경로의 메서드, 오류 응답, 시각과 `null`이 될 수 있는 필드의 스키마, 두 챕터 응답의 `paragraphs`가 같은 스키마를 가리킨다는 것, `app__`로 시작하는 스키마 이름이 없다는 것, `POST /api/admin/bundles`의 문서가 그대로라는 것.
- **TC-4.5.12**: `app/admin/` 아래의 모든 Python 파일의 import를 AST로 읽는다. 묶음 적재의 네 파일에 `/books`로 시작하는 `GET` 경로가 없는지도 본다.

**`tests/admin/test_books_router_integration.py`** (`integration`. `create_app()`의 실제 repository와 testcontainers의 데이터베이스를 쓴다.)

- **TC-4.5.3 ~ TC-4.5.9**: 응답의 본문은 키까지 정확히 견준다. 시각은 정규식 `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$`에 맞고, SQL로 읽은 값에서 소수 초를 버린 것과 같다.
- **TC-4.5.7**: 같은 책의 `GET /api/books/sample-novel/chapters/1`도 불러 `paragraphs`가 같은지 본다. 세 챕터의 `scenes` 길이를 버전 요약의 챕터별 `scene_count`와 견준다.
- **TC-4.5.8**: 응답의 JSON을 끝까지 훑어 길이가 512인 숫자 목록과 `embedding`이라는 키가 없음을 본다.
- **TC-4.5.13**: Epic 3의 정상 묶음을 `POST /api/admin/bundles`로 올린 뒤(기존 통합 테스트의 도우미를 쓴다), 응답의 `book.id`와 `version_no`로 조회한다.
- **TC-4.5.11**(응답 대조): 위 케이스들의 실제 응답(`200`, `404`, `400`)을 문서의 스키마에 `mismatches`로 대어 본다.

**`tests/test_main_routes.py`** — `PUBLIC_ROUTES`를 고치지 않은 채 기존의 두 테스트가 그대로 통과해야 한다. `EXPECTED_ROUTES`에 네 경로를 더한다.

**`tests/test_main_openapi.py`** — `EXPECTED_ERRORS`에 네 경로를 더한다. 책 목록은 `401`, `403`(`NOT_ALLOWED`, `ADMIN_ONLY`), `500`. 책 정보는 거기에 `404`. `version_no`를 받는 두 경로는 거기에 `400`까지다. `POST /api/admin/bundles`의 항목은 고치지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/admin tests/books tests/test_main_routes.py tests/test_main_openapi.py tests/test_main.py -v
git log --oneline | grep "test(4-books-reader): RED — 관리자용 조회 경로"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 경로에 `require_user`만 걸어도 초록이면 TC-4.5.2가 틀렸다. 역할이 `user`인 사람이 `403 ADMIN_ONLY`를 받는지 본다.
- 관문보다 먼저 책을 읽어 일반 사용자에게 `404`를 응답해도 초록이면 TC-4.5.2가 틀렸다(`calls`가 비어 있어야 한다).
- 시각을 `datetime` 그대로 내어 소수 초나 `+00:00`이 붙어도 초록이면 TC-4.5.3이 틀렸다.
- `versions`를 번호의 오름차순으로 내도 초록이면 TC-4.5.4가 틀렸다.
- 경로가 `version_no`를 무시하고 최신 버전을 내도 초록이면 TC-4.5.6이 틀렸다.
- 장면이 없는 챕터에서 `scenes`를 빼거나 `404`를 응답해도 초록이면 TC-4.5.7이 틀렸다.
- `null`인 평가 라벨이나 `artist`를 응답에서 빼도(`exclude_none`) 초록이면 TC-4.5.8이 틀렸다. 키의 집합을 견준다.
- 장면의 `id`로 데이터베이스의 UUID를 내도 초록이면 TC-4.5.8이 틀렸다.
- `version_no`에 `ge=1`을 걸어 `versions/0`을 `400`으로 응답해도 초록이면 TC-4.5.9가 틀렸다.
- `version_no`를 `int`로 받아 `versions/+1`에 `200`이나 `404`를 응답해도 초록이면 TC-4.5.10이 틀렸다.
- 문단의 형식을 `app/admin/books_schemas.py`에 다시 선언해 문서에 문단의 스키마가 둘이 되어도 초록이면 TC-4.5.11과 TC-4.5.12가 틀렸다.
- 조회 경로를 `app/admin/router.py`에 넣어도, 응답 형식을 `app/books/schemas.py`에서 가져와도 초록이면 TC-4.5.12가 틀렸다.
- 적재가 저장한 장면의 범위나 문장을 조회가 다르게 내도 초록이면 TC-4.5.13이 틀렸다.
- 네 경로를 `PUBLIC_ROUTES`에 넣어야만 `tests/test_main_routes.py`가 초록이면 관문이 빠진 것이다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/admin/`에서 `app/books/`를 import하는 곳이 `router.py`와 `books_router.py`의 `app.books.repository`뿐인가? 어댑터를 import하는 곳이 `app/main.py`뿐인가?
   - `docs/API.md` 4.11절의 응답, 에러와 필드 하나도 다르지 않은가?
   - 묶음 적재 경로의 동작과 문서가 그대로인가? 기존 `tests/admin/test_router*.py`를 고치지 않고 통과하는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (네 경로, 의존성 함수의 이름, 응답 형식의 클래스 이름, 통합 테스트의 파일을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `docs/API.md`에 없는 경로, 쿼리 매개변수, 응답 필드를 더하지 마라(책이나 버전을 지우는 경로, 현재 버전을 바꾸는 경로, 벡터의 값, 적재 기록, 페이지네이션). 이유: 범위 밖이다(E4 문서의 "범위 밖").
- 계약(API.md 4.11절)과 구현이 맞지 않으면 문서를 고치지 말고 `blocked`로 적고 멈춘다. 이유: 프론트엔드 담당자의 리뷰를 받은 계약이다.
- `app/core/errors.py`, `app/core/gate.py`, `app/core/schemas.py`, `app/books/`의 파일을 고치지 마라. 이유: 앞의 step이 확정했고 다른 경로가 기댄다. 필요한 것이 없으면 `blocked`로 적는다.
- 묶음 적재의 파일(`app/admin/router.py`, `service.py`, `schemas.py`, `validation.py`)을 고치지 마라. 이유: Epic 3의 동작을 바꾸지 않는다.
- 운영의 백엔드를 부르거나 `gcloud`, `neon`으로 운영을 바꾸지 마라. 이유: 운영 확인(TC-4.5.14)은 PR을 합친 뒤에 사람이 한다.
- `scripts/hooks/tdd-guard.sh`를 고치지 마라. `app/admin/books_schemas.py`의 예외는 이미 들어 있다. 가드가 다른 파일을 막으면 테스트를 먼저 쓴다.
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
