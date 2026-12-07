# Step 6: validation-common

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — S5.3의 T5.3.2와 "못 박을 것"의 첫 항목
- `docs/backlog/epic-5/testcase.md` — TC-5.3.3
- `docs/ADR.md` — **ADR-048**, **ADR-066**(검증: A안)
- `docs/AI_CONTRACT.md` 2절(공통 규칙), 5절
- `app/admin/validation.py` — **전체를 읽는다.** 책 묶음 검증의 순수 로직이다
- `app/admin/service.py` — `validation.py`에서 가져다 쓰는 이름
- `tests/admin/test_validation.py`, `tests/admin/test_validation_vectors.py` — 책 묶음 검증의 테스트. 이 step에서 고치지 않는다(아래의 한 군데만 예외)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

책 묶음의 검증(`app/admin/validation.py`)에서 음악 묶음도 똑같이 쓰는 검사를 공통 모듈로 옮긴다. **동작을 바꾸지 않는 리팩터링이다.** 음악 묶음의 검증은 다음 step이 이 공통 모듈을 써서 만든다.

### `app/admin/validation_common.py` (새 파일)

`validation.py`에서 아래에 해당하는 것을 옮긴다. 옮긴 것은 다음 step이 import해서 쓰므로 이름 앞의 밑줄을 떼고 공개 이름으로 둔다.

- 오류를 모으는 도구(`Report`와 그것을 만드는 방법), `reason`에 값을 보여 주는 도구(`_show`, `_show_many`, `_type_mismatch`)
- 타입을 가리는 도구(`_Kind`와 `_STRING`, `_INTEGER`, `_OBJECT`, `_LIST` 등, `_is_integer`, `_is_number`)와 필수 필드를 읽는 도구(`_required`, `_required_str`, `_required_text`, `_required_int`, `_required_object`, `_required_list`, `_as_object`)
- 저장할 수 없는 글자의 검사(`_UNSTORABLE_CHARACTER`, `_storable`)
- 평가 라벨의 검사(`GEMS_DIMENSIONS`, `_optional_unit_interval`, `_optional_tags`, `_optional_gems`, `_optional_non_empty_list`)
- 벡터의 값과 정규화(`NORM_TOLERANCE`, `_check_vector`, `_as_float`)
- 결과의 레코드 `IgnoredField`, `NormalizedEmbeddings`
- 종류와 규격 버전 번호의 확인(`_kind_or_version_error`). 기대하는 `bundle_type`을 인자로 받게 넓힌다
- 두 묶음에서 로직이 같은 것: `manifest.json`의 `embedding_models`를 등록된 모델과 대조하는 검사, `files.embeddings`와 `embedding_models`의 짝, 벡터 파일 하나를 검사하는 로직(차원, 값, 빠진 벡터, 없는 ID를 가리키는 벡터, 중복, 정규화한 수), 무시한 필드를 모으는 일, 읽지 못한 파일과 줄을 다루는 일. 지금은 `_BookChecker`의 메서드로 있다. **"장면"이라는 낱말과 파일의 키만 다르고 로직이 같은 것은 옮겨서 두 묶음이 함께 쓰게 한다.** 문구에 "장면"이 들어가는 `reason`은 부르는 쪽이 낱말을 넘기게 하되, 책 묶음의 `reason`은 글자 하나까지 지금과 같아야 한다.

책에만 있는 검사(책 ID, 문장, 챕터, 장면의 범위와 겹침, 직접 언급된 곡, 챕터 본문의 조립)는 `validation.py`에 남긴다.

못 박을 것:

- **책 묶음 검증의 동작은 바뀌지 않는다.** 같은 묶음에 대한 오류의 목록과 순서, `reason`의 글자, 무시한 필드, 정규화한 수, 검증을 마친 책이 옮기기 전과 같다. `tests/admin/test_validation.py`와 `tests/admin/test_validation_vectors.py`를 **고치지 않은 채** 통과해야 한다.
  - 예외는 한 군데다. `tests/admin/test_validation.py`에는 `validation.py`가 import하는 `app/`의 모듈이 `app.core.ports`뿐이라는 단언이 있다. 그 단언만 `{app.core.ports, app.admin.validation_common}`으로 고친다.
- `app.admin.validation`에서 지금 import할 수 있는 공개 이름(`validate_book_bundle`, `BookValidation`, `IgnoredField`, `NormalizedEmbeddings`, `MANIFEST_FILE`, `BOOK_BUNDLE_TYPE`, `GEMS_DIMENSIONS`, `NORM_TOLERANCE` 등)은 옮긴 뒤에도 그 모듈에서 그대로 import된다. `app/admin/service.py`와 기존 테스트가 그 경로로 가져다 쓴다.
- 공통 모듈은 순수하다. `app/`에서 import해도 되는 것은 `app.core.ports`뿐이고, SQLAlchemy, pyarrow, FastAPI, `app/books/`, `app/music/`, `app/adapters/`, `app/admin/validation.py`를 import하지 않는다. 데이터베이스, 파일, 네트워크, 시각, 난수를 쓰지 않는다.
- 같은 규칙을 두 파일에 남기지 않는다. 옮긴 함수는 `validation.py`에서 지우고 import해서 쓴다.

### 테스트 — `tests/admin/test_validation_common.py` (새 파일)

TDD 가드는 `app/admin/validation_common.py`를 쓰기 전에 이 테스트 파일이 있기를 요구하므로 먼저 만든다.

- 공통 모듈이 import하는 `app/`의 모듈이 `app.core.ports`뿐임을 AST로 확인한다(`tests/support/imports.py`의 `imported_modules`).
- 평가 라벨, 벡터의 값과 정규화, 저장할 수 없는 글자를 검사하는 함수가 **공통 모듈에만 정의되어 있고** `validation.py`에는 정의가 없음을 AST로 확인한다(TC-5.3.3의 일부).
- 옮긴 공개 함수의 대표적인 동작을 직접 부르는 테스트를 둔다. 평가 라벨의 경계값(`-1`, `1`, `1.5`, `true`), `gems`의 허용 값, 길이가 `1.0009`와 `1.0011`인 벡터, NaN, 종류와 버전의 확인(기대하는 종류를 `book`과 `music`으로 각각)을 본다.

리팩터링 전에 `uv run pytest tests/admin/test_validation.py tests/admin/test_validation_vectors.py -q`가 초록인 것을 먼저 확인하고, 옮기는 중간중간 다시 돌린다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_validation_common.py tests/admin/test_validation.py tests/admin/test_validation_vectors.py tests/admin/test_service.py -v
git diff --stat HEAD -- tests/admin/test_validation_vectors.py   # 출력이 없어야 한다
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 평가 라벨이나 벡터의 검사 함수가 `validation.py`에 그대로 남아 있어도(복사만 해도) 초록이면 TC-5.3.3이 틀렸다(정의가 있는 파일을 AST로 본다).
- 공통 모듈이 `app.admin.validation`을 import해도(순환) 초록이면 틀렸다.
- 책 묶음 검증의 `reason`이나 오류의 순서가 바뀌었는데 기존 테스트를 고쳐서 초록으로 만들었으면 이 step은 끝난 것이 아니다. 고쳐도 되는 기존 단언은 위의 import 단언 한 군데뿐이다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (공통 모듈로 옮긴 공개 이름의 목록(함수와 클래스, 시그니처), `validation.py`에 남은 것, 벡터 파일 검사와 모델 대조를 음악 검증이 어떻게 부르면 되는지를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 음악 묶음의 검증(`music_validation.py`)을 만들지 마라. 이유: 다음 step의 일이며 RED 커밋을 따로 남겨야 한다.
- 책 묶음 검증의 규칙, `reason`의 문구, 오류의 순서를 바꾸지 마라. 이유: 이 step은 코드를 옮기기만 한다. Epic 3의 테스트가 그대로 통과해야 한다(ADR-066).
- `tests/admin/test_validation.py`와 `tests/admin/test_validation_vectors.py`의 케이스를 고치거나 지우지 마라(위의 import 단언 한 군데만 예외). 이유: 동작이 바뀌지 않았다는 증거가 이 테스트들이다.
- 공통 모듈에 음악에만 있는 규칙(곡 ID의 형식, 음원 파일 이름, 구간의 범위)을 미리 넣지 마라. 이유: 쓰는 곳이 아직 없다.
- `app/admin/service.py`의 동작을 바꾸지 마라. 이유: 적재의 분기는 이후 step의 일이다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
