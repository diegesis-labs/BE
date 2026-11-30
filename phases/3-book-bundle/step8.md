# Step 8: admin-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.5(T3.5.1과 "못 박을 것"), S3.2의 T3.2.2(`create_app()`이 어댑터를 넣는다)
- `docs/backlog/epic-3/testcase.md` — 문서 머리, TC-3.5.1 ~ TC-3.5.11, TC-3.5.13
- `docs/API.md` 2.2절(로그인 상태), 2.3절(에러의 형식), 2.4절(출처 확인), 3절(엔드포인트 목록), 4.9절 전체
- `docs/ADR.md` — **ADR-019**, **ADR-033**(다른 기능의 저장소를 넣는 방식), **ADR-044**, **ADR-048**, **ADR-049**
- `app/admin/service.py` — `BundleService`, `BundleLoadResult`
- `app/adapters/bundle.py` — `ZipBundleReader.from_settings`
- `app/books/repository.py` — `BooksRepository`, `get_books_repository`
- `app/core/gate.py` — `require_admin`, `CurrentUser`
- `app/core/errors.py` — `AppError`, 검증 실패를 `400 VALIDATION_ERROR`로 바꾸는 처리기와 그 `detail`의 모양, 표에 없는 HTTP 상태의 `code`를 정하는 방식(`413` → `CONTENT_TOO_LARGE`), 잡히지 않은 예외의 `500`
- `app/core/database.py` — `DbSession`(경로가 끝나면 커밋, 예외가 나면 되돌림)
- `app/core/origin.py` — 출처 확인 미들웨어
- `app/auth/router.py` — 어댑터를 만드는 함수를 앱에 넣어 두는 방식(`set_identity_provider_factory`, `get_identity_provider`)과 service를 조립하는 의존성(`get_auth_service`)
- `app/main.py` — 라우터와 어댑터를 조립하는 곳
- `tests/auth/test_router.py`, `tests/auth/test_router_integration.py` — 경로의 `unit` 테스트와 `integration` 테스트를 쓰는 방식, 로그인 상태를 만드는 방식, 앱과 다른 엔진으로 준비하고 확인하는 방식
- `tests/core/test_gate_integration.py`, `tests/support/gated_app.py` — 역할별 사용자를 만드는 방식
- `tests/test_main_routes.py` — 공개 경로의 목록과 경로 관문 테스트(TC-1.5.2, TC-1.5.4)
- `tests/support/bundles.py` — `normal_bundle()`, `to_zip_bytes()`, `FakeBundleReader`, `FakeBookStore`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`POST /api/admin/bundles`를 만들어 앱에 등록한다. 계약은 API.md 4.9절이며, 이 step 파일은 그 형식을 옮겨 적지 않는다. 4.9절을 그대로 따른다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(3-book-bundle): RED — 묶음 적재 경로`로 커밋한 뒤 구현한다.

### 1. 응답의 형식 — `app/admin/schemas.py`

`200` 응답의 형식(`bundle_type`, `book`의 `id`와 `version_no`, `ignored_fields`, `normalized_embeddings`)을 선언한다. `ignored_fields`와 `normalized_embeddings`는 없을 때 빈 목록이며 필드를 빼지 않는다. 선언만 두고 판정하는 함수를 넣지 않는다.

### 2. 경로 — `app/admin/router.py`

```python
router = APIRouter(prefix="/api/admin", tags=["admin"])

BundleReaderFactory = Callable[[Settings], BundleReader]
def set_bundle_reader_factory(app: FastAPI, factory: BundleReaderFactory) -> None: ...
def get_bundle_reader(request: Request) -> BundleReader: ...            # 이 요청에서 읽은 설정으로 만든다
def get_bundle_service(
    reader: Annotated[BundleReader, Depends(get_bundle_reader)],
    store: Annotated[BooksRepository, Depends(get_books_repository)],
) -> BundleService: ...                                                  # book_schema_version_no는 설정에서 읽어 넘긴다

@router.post("/bundles", response_model=...)
async def load_bundle(...) -> ...: ...
```

경로가 하는 일의 순서:

1. 관리자 관문(`require_admin`)을 통과한다.
2. 요청 본문에서 `file` 필드의 파일을 꺼낸다. 없으면 `400 VALIDATION_ERROR`다.
3. 파일의 바이트 수가 `BUNDLE_MAX_SIZE_MB × 1024 × 1024`보다 크면 `413 CONTENT_TOO_LARGE`(`message`는 `묶음이 너무 큽니다.`)다.
4. 바이트를 `BundleService.load`에 넘기고, 결과를 응답의 형식으로 바꿔 `200`으로 돌려준다.

못 박을 것:

- **관문이 본문보다 먼저다.** 관리자가 아닌 사람이 올린 본문을 읽거나 검증하지 않는다. FastAPI는 경로 함수의 인자로 `UploadFile`이나 `Form`을 선언하면 의존성(관문)을 풀기 **전에** 본문을 읽는다. 그러니 `file`을 경로 함수의 인자로 선언하지 말고, 관문을 통과한 뒤 경로 함수 안에서 `Request`로 본문을 읽는다(`request.form()` 등). OpenAPI 문서에는 요청 본문이 `multipart/form-data`의 `file`(binary)로 나오도록 `openapi_extra` 등으로 적는다. 프론트엔드가 이 문서에서 타입을 만든다(API.md 1절).
- **크기의 판정 기준은 `file` 필드에 담긴 파일의 실제 바이트 수다.** `Content-Length` 헤더가 없거나(chunked) 실제보다 작게 적혀 있어도 판정이 같아야 한다. 파일의 크기가 상한과 **같으면 받는다.** 1MB는 1024×1024바이트다. `Content-Length`가 상한을 크게 넘는 요청은 본문을 읽기 전에 `413`으로 거절해도 된다(multipart의 경계와 헤더만큼의 여유를 둔다).
- **상태 코드를 섞지 않는다.** `file` 필드가 없으면 `400`, 크기 초과는 `413`, 묶음 자체의 문제는 `422`다. multipart가 아닌 본문(JSON)과 깨진 multipart도 `file`이 없는 것과 같이 `400 VALIDATION_ERROR`다. 올린 파일이 zip이 아닌 것은 `400`이 아니라 `422 BUNDLE_INVALID`다(service가 올린다).
- `400`의 본문은 API.md 2.3절의 `VALIDATION_ERROR` 형식이다(`code`, `message`, `detail`의 `field`와 `reason`). `app/core/errors.py`가 내는 것과 같은 `message`와 모양을 쓴다.
- **파일의 이름(`filename`)과 `Content-Type`으로 묶음의 종류를 판단하지 않는다.** 판단의 근거는 `manifest.json`뿐이다. `filename`이 `.zip`이 아니어도 받는다.
- **공개 경로의 목록에 더하지 않는다.** `tests/test_main_routes.py`의 `PUBLIC_ROUTES`를 고치지 마라. 이유: 책을 올리는 일은 관리자만의 권한이다.
- **설정은 요청을 받았을 때 읽는다.** `create_app()`과 모듈의 import가 설정을 읽으면 안 된다(`tests/test_main.py`).
- **경로는 커밋하지 않는다.** 저장은 `DbSession`의 트랜잭션 안에서 일어나며, 경로가 정상으로 끝나면 커밋되고 예외가 나면 되돌려진다. service가 `BUNDLE_INVALID`를 올리거나 저장 중에 예외가 나면 아무것도 남지 않아야 한다.
- 올린 파일을 서버의 디스크에 이름을 지어 저장하지 않는다. 받은 바이트는 메모리에서 service로 넘긴다.
- 응답의 `line_no`는 service가 만든 `detail`을 그대로 내보낸다(없으면 키가 없다).

### 3. 조립 — `app/main.py`

- `admin`의 라우터를 앱에 등록한다.
- `set_bundle_reader_factory(app, ZipBundleReader.from_settings)`로 어댑터를 넣는다. 어댑터를 아는 곳은 이 파일뿐이다(ARCHITECTURE.md 8절).
- 책 저장 포트의 구현체는 `app/admin/router.py`가 `app/books/repository.py`의 의존성 함수(`get_books_repository`)로 받는다(ADR-033, ADR-048). `app/admin/service.py`와 `app/admin/validation.py`는 여전히 `app/books/`를 import하지 않는다.

### 4. 테스트

**`tests/admin/test_router.py`** (`unit`. 가짜 reader와 가짜 저장소를 `app.dependency_overrides`로 끼우고, 로그인 상태는 기존 경로 테스트의 방식으로 만든다. 데이터베이스를 쓰지 않는다.)

- **TC-3.5.5**: `file`이 아닌 이름의 필드, JSON 본문.
- **TC-3.5.6**: `BUNDLE_MAX_SIZE_MB`를 `1`로 둔다. 1,048,577바이트의 파일, 같은 파일을 `Content-Length` 없이(본문을 제너레이터로 넘겨 chunked로) 올린 것, 정확히 1,048,576바이트의 파일. 가짜 reader가 불린 횟수를 센다.
- **TC-3.5.11**: `/api/openapi.json`에 `POST /api/admin/bundles`가 있고 그 경로에 다른 메서드가 없다. 요청 본문이 `multipart/form-data`의 `file`로 적혀 있다.
- 관문이 본문보다 먼저임을 본다. 쿠키 없이 `file` 없는 본문을 보내면 `400`이 아니라 `401`이다.
- `filename`이 `.txt`이고 `Content-Type`이 `text/plain`인 정상 묶음도 가짜 reader에 그대로 넘어간다.

**`tests/admin/test_router_integration.py`** (`integration`. `create_app()`의 실제 어댑터와 실제 repository, testcontainers의 데이터베이스를 쓴다.)

- **TC-3.5.1, TC-3.5.2, TC-3.5.3, TC-3.5.7, TC-3.5.9, TC-3.5.13**: `to_zip_bytes()`로 만든 zip을 올리고, 응답과 데이터베이스(앱과 다른 엔진의 SQL)를 확인한다. 응답의 본문은 키까지 정확히 견준다.
- **TC-3.5.4**: 쿠키 없음, 허용 목록에서 빠진 사람, 역할이 `user`인 사람, 관리자의 쿠키에 `Origin: https://evil.example`. `BundleReader`를 불린 횟수를 세는 가짜로 바꾸고, 네 경우 모두 불리지 않았고 데이터베이스에 책이 없음을 본다.
- **TC-3.5.8**: `get_books_repository`를, 실제 repository로 저장한 뒤 예외를 던지는 것으로 바꾼다. `500`이고 본문에 예외의 내용이 없으며, 다섯 테이블에 행이 없다.
- **TC-3.5.10**: 앱과 `TestClient`를 다시 만들지 않은 채 SQL로 모델을 넣고 뺀다.
- **TC-3.5.13**: `BOOK_BUNDLE_SCHEMA_VERSION_NO`를 `2`로 둔 환경에서 한다.

**`tests/test_main_routes.py`** — `PUBLIC_ROUTES`를 고치지 않은 채 기존의 두 테스트(로그인을 요구하는지, 출처를 확인하는지)가 그대로 통과해야 한다. `EXPECTED_ROUTES`에는 새 경로를 더해도 된다.

## Acceptance Criteria

```bash
uv run pytest tests/admin tests/test_main_routes.py tests/test_main.py -v
git log --oneline | grep "test(3-book-bundle): RED — 묶음 적재 경로"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 경로에 `require_admin`을 걸지 않거나 `require_user`만 걸어도 초록이면 TC-3.5.4가 틀렸다. 역할이 `user`인 사람이 `403 ADMIN_ONLY`를 받는지 본다.
- 권한을 확인하기 전에 묶음을 읽어도 초록이면 TC-3.5.4가 틀렸다(reader가 불린 횟수 0).
- `Content-Length` 헤더만 보고 크기를 판정해도 초록이면 TC-3.5.6이 틀렸다(chunked의 경우가 `413`이어야 한다).
- 상한과 같은 크기를 거부해도, 1MB를 1,000,000바이트로 세어도 초록이면 TC-3.5.6이 틀렸다.
- 빈 `ignored_fields`나 `normalized_embeddings`를 응답에서 빼도 초록이면 TC-3.5.1이 틀렸다.
- `line_no`를 `null`로 담아도 초록이면 TC-3.5.3이 틀렸다(`"line_no" not in 항목`).
- 오류가 있는 묶음에서 `books`의 행만 남아도 초록이면 TC-3.5.3이 틀렸다. 다섯 테이블을 모두 센다.
- 저장 중에 실패했을 때 일부가 남아도(경로나 repository가 중간에 커밋) 초록이면 TC-3.5.8이 틀렸다.
- 정규화하지 않고 저장해도 초록이면 TC-3.5.9가 틀렸다. 저장된 벡터의 길이를 SQL로 읽어 잰다.
- 모델의 목록을 앱이 시작할 때 한 번 읽어도 초록이면 TC-3.5.10이 틀렸다.
- 경로가 설정값 `BOOK_BUNDLE_SCHEMA_VERSION_NO`를 넘기지 않고 `1`을 넘겨도 초록이면 TC-3.5.13이 틀렸다.
- zip이 아닌 파일에 `400`을 응답해도, 음악 묶음을 적재하려다 `500`이 나도 초록이면 TC-3.5.7이 틀렸다.
- 적재 경로를 `PUBLIC_ROUTES`에 넣어야만 `tests/test_main_routes.py`가 초록이면 관문이 빠진 것이다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? 어댑터를 import하는 곳이 `app/main.py`뿐인가? `app/admin/`에서 `app/books/`를 import하는 곳이 `router.py`뿐인가?
   - `docs/API.md` 4.9절의 요청, 응답, 에러와 한 글자도 다르지 않은가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (경로, 의존성 함수의 이름, 통합 테스트에서 관리자의 쿠키를 만드는 도우미의 이름과 위치를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `docs/API.md`에 없는 경로, 쿼리 매개변수, 응답 필드를 더하지 마라(`dry_run`, 적재 결과 조회, 책 지우기, 임베딩 모델 조회). 이유: 범위 밖이다(E3 문서의 "범위 밖").
- 계약(API.md 4.9절)과 구현이 맞지 않으면 문서를 고치지 말고 `blocked`로 적고 멈춘다. 이유: 프론트엔드가 이 계약으로 이미 화면을 만들었다.
- `app/core/errors.py`의 에러 형식과 `app/core/gate.py`의 관문을 고치지 마라. 이유: Epic 1이 확정했고 다른 경로가 기댄다. 필요한 것이 없으면 `blocked`로 적는다.
- 검증 규칙이나 저장 로직을 경로에 넣지 마라. 이유: 각각 `validation.py`와 repository의 일이다.
- 요청 본문의 크기 제한을 `app/main.py`의 미들웨어로 앱 전체에 걸지 마라. 이유: 이 상한은 이 경로의 것이다.
- 기존 테스트를 깨뜨리지 마라
