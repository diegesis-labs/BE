# Step 7: admin-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.4(T3.4.1과 "못 박을 것")
- `docs/backlog/epic-3/testcase.md` — 문서 머리, TC-3.4.1 ~ TC-3.4.8
- `docs/API.md` 2.3절(에러의 형식), 4.9절(응답, `BUNDLE_INVALID`의 `detail`, 동작 순서)
- `docs/ADR.md` — **ADR-019**(동기 적재, 한 트랜잭션), **ADR-043**, **ADR-044**, **ADR-048**, **ADR-049**
- `app/core/ports.py` — `BundleReader`, `ReadBundle`, `BundleError`, `BookStore`, `EmbeddingModelInfo`, `BookToStore`
- `app/admin/validation.py` — `validate_book_bundle`, `BookValidation`, `IgnoredField`, `NormalizedEmbeddings`
- `app/core/errors.py` — `AppError(status_code, code, message, detail)`
- `app/auth/service.py`, `tests/auth/test_service.py` — service를 쓰는 방식과, 가짜 저장소를 끼워 시험하는 방식. 로그를 남기고 확인하는 방식
- `app/core/log_config.py` — 로그의 설정
- `tests/support/bundles.py` — `normal_bundle()`, `to_read_bundle()`, `FakeBundleReader`, `FakeBookStore`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

zip 파일의 바이트를 받아 읽고, 검증하고, 저장하는 service를 만든다. service는 포트(`BundleReader`, `BookStore`)와 검증 로직에만 기댄다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(3-book-bundle): RED — 묶음 적재 service`로 커밋한 뒤 구현한다.

### `app/admin/service.py`

```python
@dataclass(frozen=True)
class BundleLoadResult:
    bundle_type: str                                  # "book"
    book_id: str
    version_no: int
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]

class BundleService:
    def __init__(
        self, *, reader: BundleReader, store: BookStore, book_schema_version_no: int
    ) -> None: ...

    async def load(self, data: bytes) -> BundleLoadResult: ...
```

`load`의 순서:

1. `reader.read(data)`로 묶음을 읽는다. **스레드에서 돌린다.**
2. `manifest.json`을 읽지 못했으면(`manifest_read`가 거짓) 읽기의 오류로 `BUNDLE_INVALID`를 올리고 끝낸다. 검증하지 않고, 저장소도 부르지 않는다.
3. `store.list_embedding_models()`로 등록된 모델을 읽는다.
4. `validate_book_bundle(bundle, registered_models=..., accepted_schema_version_no=book_schema_version_no)`로 검증한다. **스레드에서 돌린다.**
5. 읽기의 오류(`bundle.errors`)와 검증의 오류를 합친다. 하나라도 있으면 `BUNDLE_INVALID`를 올린다. 저장소의 저장 기능을 부르지 않는다.
6. 오류가 없으면 `store.save_book_version(book)`으로 저장하고, 결과를 돌려준다.

`BUNDLE_INVALID`는 `AppError(422, "BUNDLE_INVALID", "묶음이 규격에 맞지 않습니다.", detail=[...])`다. `detail`의 항목은 `{"file": ..., "reason": ...}`이고, `line_no`는 **있을 때만** 키를 넣는다(`"line_no": null`을 넣지 않는다. API.md 4.9절의 예시).

못 박을 것:

- **오류가 하나라도 있으면 저장하지 않는다.** 묶음의 일부만 저장하는 경로가 없어야 한다(ADR-019).
- **읽기의 오류가 있어도 읽은 부분은 검증한다.** 한 번 올려서 고칠 곳을 모두 알 수 있어야 한다(ADR-044). 건너뛰는 것은 `manifest.json`을 읽지 못했을 때뿐이다.
- **읽기와 검증은 이벤트 루프를 막지 않게 스레드에서 돌린다**(`asyncio.to_thread` 등). 이유: 큰 묶음을 읽는 몇 초 동안 다른 요청이 멈추면 안 된다. 저장소의 호출은 이벤트 루프에서 한다(데이터베이스 세션은 스레드를 넘지 않는다).
- **저장 중에 난 예외를 잡아서 `BUNDLE_INVALID`로 바꾸지 않는다.** 그대로 올린다. 경로에서 `500 INTERNAL_ERROR`가 되고 트랜잭션이 되돌려진다. `except Exception`으로 감싸지 마라.
- **등록된 모델을 담아 두지 않는다.** `load`를 부를 때마다 저장소에서 읽는다. service의 속성이나 모듈 변수에 담지 마라(ADR-043).
- **받는 규격 버전 번호를 코드에 적지 않는다.** 생성자가 받은 `book_schema_version_no`를 그대로 넘긴다. service는 설정(`get_settings`)을 읽지 않는다(ADR-049).
- **커밋하지 않는다.** 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
- **이 파일이 import해도 되는 `app/`의 모듈은 `app/core/`와 `app/admin/validation.py`뿐이다.** SQLAlchemy, `app/books/`, `app/adapters/`를 import하지 않는다(ADR-048).
- **로그.** 적재가 끝나면 책의 ID, 버전 번호, 장면의 수, 무시한 필드의 수, 정규화한 벡터의 수를 `INFO`로 남긴다. 거부했으면 오류의 수를 남긴다. **문장의 본문, 캡션, 오류의 `reason`을 로그에 남기지 않는다.** 이유: 로그가 책의 본문으로 채워지면 안 된다. `reason`에는 묶음의 값이 들어 있을 수 있다.
- 오류 목록의 순서는 읽기의 오류가 먼저, 검증의 오류가 다음이다. 오류의 수를 자르지 않는다.

### 테스트 — `tests/admin/test_service.py`

`unit` 테스트다. 가짜 reader와 가짜 저장소를 끼운다. 데이터베이스와 zip을 쓰지 않는다. TC-3.4.1 ~ TC-3.4.8을 testcase.md의 합격 기준 그대로 확인한다.

- **TC-3.4.1**: 저장소가 받은 `BookToStore`가 같은 입력으로 `validate_book_bundle`을 직접 부른 결과의 `book`과 같다.
- **TC-3.4.3**: 가짜 reader가 `scenes.jsonl`의 3번째 줄의 읽기 오류를 `errors`에 담고, 그 줄을 뺀 나머지(1번째 줄의 `valence`가 `1.5`)를 돌려준다. `detail`에 두 오류가 모두 있다.
- **TC-3.4.6**: 같은 service 인스턴스로 두 번 적재한다.
- **TC-3.4.7**: 가짜 reader가 불린 스레드의 ID를 기록하고, 테스트의 이벤트 루프가 도는 스레드의 ID와 다름을 단언한다.
- **TC-3.4.8**: `caplog`으로 로그를 모은다. 정상 묶음의 문장 본문과 캡션, 거부한 묶음의 문장 본문과 캡션이 로그의 어느 줄에도 없음을 단언한다. 본문과 캡션은 다른 글자와 겹치지 않는 눈에 띄는 문자열로 넣는다.
- `detail`의 항목에 `line_no`가 없는 오류는 키 자체가 없음을 단언한다.
- 이 파일이 import하는 `app/`의 모듈을 AST로 확인하는 테스트를 둔다(`app.core.*`와 `app.admin.validation`만).

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_service.py -v
git log --oneline | grep "test(3-book-bundle): RED — 묶음 적재 service"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 오류가 있는데 저장소의 저장을 불러도 초록이면 TC-3.4.2가 틀렸다. 저장이 불린 횟수가 0임을 단언한다.
- 읽기의 오류가 있을 때 검증을 건너뛰어도 초록이면 TC-3.4.3이 틀렸다.
- `manifest.json`을 읽지 못했을 때 예외(`AttributeError` 등)로 끝나도 초록이면 TC-3.4.4가 틀렸다.
- 저장의 예외를 `BUNDLE_INVALID`로 바꿔도 초록이면 TC-3.4.5가 틀렸다. 올라온 예외가 가짜가 던진 바로 그 예외임을 단언한다.
- 모델의 목록을 첫 호출에서 읽어 service에 담아 두어도 초록이면 TC-3.4.6이 틀렸다.
- `reader.read`를 이벤트 루프에서 바로 불러도 초록이면 TC-3.4.7이 틀렸다.
- 받는 번호를 `1`로 적어 두어도 초록이면 틀렸다. `book_schema_version_no=2`로 만든 service가 `schema_version_no` 1인 정상 묶음을 거부하고 2인 묶음을 받는지 본다.
- 로그에 캡션을 남겨도 초록이면 TC-3.4.8이 틀렸다.
- `detail`에 `"line_no": None`을 넣어도 초록이면 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? service가 포트에만 기대는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (service와 결과 레코드의 이름, 생성자의 인자를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 검증 규칙을 service에 넣지 마라(예: `bundle_type`을 service에서 따로 확인). 이유: 검증은 `validate_book_bundle` 하나가 하며, 두 곳에 있으면 서로 어긋난다.
- 묶음의 크기(`BUNDLE_MAX_SIZE_MB`)를 service에서 확인하지 마라. 이유: 요청의 크기는 경로의 일이다(다음 step).
- router, schemas, `app/main.py`를 이 step에서 만들거나 고치지 마라. 이유: 다음 step의 일이다.
- 적재하지 않고 검증만 하는 기능(`dry_run`)을 만들지 마라. 이유: 범위 밖이다(E3 문서의 "범위 밖").
- `validation.py`를 고쳐야 할 결함을 발견하면 그 결함을 드러내는 테스트를 `tests/admin/`의 검증 테스트에 먼저 더한 뒤 고친다. 테스트를 느슨하게 고쳐서 맞추지 마라.
- 기존 테스트를 깨뜨리지 마라
