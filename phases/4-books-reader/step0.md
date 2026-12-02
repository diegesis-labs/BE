# Step 0: core-prep

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-4/E4-books-reader.md` — "못 박을 것 (Epic 전역)", S4.1(T4.1.1 ~ T4.1.5와 "못 박을 것")
- `docs/backlog/epic-4/testcase.md` — TC-4.1.1 ~ TC-4.1.5, "이 Epic에서 판정하지 않는 것"
- `docs/API.md` 2.1절(시각의 형식), 2.3절(에러의 형식), 4.6절(`paragraphs`의 모양)
- `docs/ADR.md` — **ADR-052**(오류를 문서에 싣는 방법), **ADR-054**(없는 대상은 `404`, 정수가 아닌 번호만 `400`), **ADR-055**(시각의 정밀도), **ADR-057**(검증이 실패할 수 없는 경로의 `400`), **ADR-058**(경로의 번호), **ADR-059**(공통 타입을 두는 곳)
- `app/core/errors.py` 전체 — `ErrorKind`, `NOT_AUTHENTICATED`가 상태별 표(`_HTTP_ERRORS`)와 값을 함께 쓰는 방식, `_replace_fastapi_validation_responses`, `_add_documented_errors`
- `tests/core/test_errors.py` — 에러 형식과 문서를 시험하는 방식
- `tests/test_main_openapi.py`, `tests/support/openapi.py` — 문서에서 경로의 오류를 뽑는 도우미(`documented_errors`, `operations`, `resolve`, `response_schema`, `mismatches`)
- `tests/support/gated_app.py` — 시험용 경로를 `create_app()`의 앱에 붙이는 방식
- `app/admin/schemas.py` — 응답 형식을 선언하는 방식
- `app/core/ports.py`의 `ChapterToStore` — 저장된 본문(`content`)의 모양

## 작업

책을 조회하는 일곱 경로가 함께 쓸 것을 공통 층에 만든다. 이 step은 `app/core/`만 다루며, 경로를 앱에 더하지 않는다.

DEVELOPMENT.md 4.1절대로 테스트를 먼저 쓰고, 실패를 확인하고, `test(4-books-reader): RED — 공통 준비`로 커밋한 뒤 구현한다. 이 커밋에는 구현이 없어야 한다.

### 1. `NOT_FOUND` — `app/core/errors.py`

```python
NOT_FOUND = ErrorKind(404, "NOT_FOUND", ..., when=...)
```

- `code`와 `message`는 지금 상태별 표(`_HTTP_ERRORS`)의 `404`가 쓰는 값 그대로다. **같은 문자열을 두 곳에 적지 않는다.** `NOT_AUTHENTICATED`와 표의 `401`처럼, 표의 `404`가 `NOT_FOUND`의 값을 가져다 쓰게 한다. 이유: 없는 경로의 `404`와 기능 코드가 내는 `404`를 프론트엔드가 같은 모양으로 받아야 한다.
- 이 step은 `NOT_FOUND`를 던지는 경로를 만들지 않는다. 뒤의 step의 service가 던진다.

### 2. 검증이 실패할 수 없는 경로의 `400` — `app/core/errors.py`

지금의 문서 고치기는 FastAPI가 붙인 검증 실패(`422`)를 모두 `400 VALIDATION_ERROR`로 바꾼다. FastAPI는 경로에 매개변수가 하나라도 있으면 `422`를 붙이므로, 문자열 경로 매개변수 하나만 받는 경로의 문서에도 `400`이 실린다. 그런 경로는 `400`을 응답할 수 없다(ADR-057).

규칙: **그 경로의 매개변수가 모두 "제약 없는 문자열 경로 매개변수"이고 요청 본문이 없으면, FastAPI가 붙인 `422`를 `400`으로 바꾸지 않고 지운다.**

- "제약 없는 문자열 경로 매개변수"는 문서에서 위치가 `path`이고, 스키마의 타입이 문자열이며, 값을 제한하는 키(길이, 패턴, `enum`, `format` 등)가 없는 매개변수다.
- 판단은 문서를 만들 때 그 경로(operation)의 `parameters`와 `requestBody`를 보고 한다. **경로의 이름이나 목록을 코드에 적지 않는다.** 이유: 나중에 그 경로에 정수 매개변수나 쿼리 매개변수가 더해지면 `400`이 저절로 다시 실려야 한다.
- 정수 매개변수, 쿼리·헤더·쿠키 매개변수, 제약이 있는 문자열, 요청 본문이 하나라도 있으면 지금처럼 `400`으로 바꾼다.
- 경로가 `responses`에 직접 실은 `400`(`validation_error_openapi_response()`)과 `raises`로 적은 오류는 건드리지 않는다. `POST /api/admin/bundles`의 문서는 그대로여야 한다.
- FastAPI의 기본 검증 실패 스키마(`HTTPValidationError`, `ValidationError`)가 문서에 남지 않는 것, 공통 형식의 스키마가 `400`을 싣는 경로가 있을 때에만 components에 들어가는 것은 지금과 같다.

### 3. 공통 타입 — `app/core/schemas.py` (새 파일)

```python
UtcDateTime = Annotated[datetime, ...]   # 응답에 담는 시각
PathInt = Annotated[int, ...]            # 경로의 번호

class Sentence(BaseModel):
    idx: int
    text: str

class Paragraph(BaseModel):
    paragraph_idx: int
    sentences: list[Sentence]
```

뒤의 step 파일들이 이 네 이름을 그대로 쓴다.

**`UtcDateTime`** (ADR-055)

- 응답 형식의 필드 타입으로 쓴다. JSON으로 낼 때 UTC로 바꾸고, 초보다 작은 값을 **버리고**, `Z`로 끝나는 `YYYY-MM-DDTHH:MM:SSZ`로 낸다. 반올림하지 않는다. `02:14:07.999999`는 `02:14:07`이다.
- 시간대가 있는 시각만 받는다. UTC가 아닌 시간대는 UTC로 바꿔서 낸다. **시간대가 없는 시각은 값을 담을 때 오류로 거부한다.** 이유: 어느 시간대인지 모르는 값을 UTC인 것처럼 내면 안 된다.
- OpenAPI 문서에서 `date-time` 형식의 문자열이다. FastAPI는 응답의 스키마를 직렬화 기준으로 만드므로, 직렬화 기준의 JSON 스키마에서도 `{"type": "string", "format": "date-time"}`이어야 한다.

**`PathInt`** (ADR-058)

- 경로 함수의 매개변수 타입으로 쓴다(`chapter_no: PathInt`). 경로의 문자열이 ASCII 숫자(`0`~`9`)와 맨 앞의 `-` 하나로만 된 표기일 때에만 정수로 받는다.
- 그 밖의 표기(`+1`, `1.0`, `1_0`, `1e2`, 앞뒤에 공백이 붙은 값, 전각 숫자, `--1`, `-`)는 검증 실패다. `app/core/errors.py`의 처리기가 `400 VALIDATION_ERROR`로 바꾸며, `detail`의 `field`는 그 매개변수의 이름이다. 이 타입이 직접 응답을 만들거나 `AppError`를 던지지 않는다.
- **값의 범위를 보지 않는다.** `0`, 음수, `99999999999999999999`도 정수로 받는다. 이유: 그런 번호는 "정수가 아닌 값"이 아니라 "없는 대상"이며 `404`다(ADR-054).
- OpenAPI 문서에서 정수(`integer`)다. 2번의 규칙에서 "제약 없는 문자열"이 아니므로, 이 타입을 받는 경로의 문서에는 `400`이 실린다.

**`Sentence`, `Paragraph`** (ADR-059)

- API.md 4.6절의 `paragraphs`의 항목과 같은 모양이다. 선언만 둔다. 저장된 본문을 다시 나누거나 세는 함수를 넣지 않는다.

### 4. 테스트

- **`tests/core/test_errors.py`** 에 더한다.
  - **TC-4.1.1**: `NOT_FOUND.error()`를 던지고 `raises(NOT_FOUND)`를 적은 시험용 경로와, 등록되지 않은 경로를 부른다. 두 응답의 본문을 통째로 견준다.
  - **TC-4.1.4**: testcase.md에 적힌 여섯 경로를 시험용 앱에 붙이고 문서를 본다. `create_app()`의 문서도 본다.
- **`tests/core/test_schemas.py`** (새 파일)
  - **TC-4.1.2, TC-4.1.3**: `UtcDateTime` 필드를 가진 응답 형식을 테스트 안에 선언해서 쓴다. JSON으로 낸 글자를 그대로 견준다. 그 형식을 응답으로 쓰는 시험용 경로의 OpenAPI 문서에서도 `date-time` 형식의 문자열인지 본다.
  - **TC-4.1.5**: `PathInt`로 경로 매개변수를 받는 시험용 경로를 부른다. testcase.md에 적힌 값을 하나도 빼지 않는다.
- 시험용 경로는 테스트 안에서 앱에 붙인다. `app/` 아래에 두지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_errors.py tests/core/test_schemas.py tests/test_main_openapi.py -v
git log --oneline | grep "test(4-books-reader): RED — 공통 준비"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `NOT_FOUND`의 `message`를 표의 `404`와 다른 문자열로 따로 적어도 초록이면 TC-4.1.1이 틀렸다. 두 응답의 본문을 서로 견준다.
- 시각을 반올림해서 `08`초를 내도, 소수 초를 남겨도, `+00:00`으로 끝내도, `+09:00`의 시각을 UTC로 바꾸지 않고 `11:14:07Z`로 내도 초록이면 TC-4.1.2가 틀렸다.
- 시간대가 없는 시각을 UTC로 여겨 그대로 내도 초록이면 TC-4.1.3이 틀렸다.
- 경로 매개변수만 있으면 타입을 보지 않고 `400`을 빼도 초록이면 TC-4.1.4가 틀렸다((다)와 (마)의 문서에 `400`이 있어야 한다).
- 매개변수의 위치를 보지 않고 문자열이면 빼도 초록이면 TC-4.1.4가 틀렸다((라)의 문서에 `400`이 있어야 한다).
- 어느 경로에서도 빼지 않아도 초록이면 TC-4.1.4가 틀렸다((가)의 문서에 `400`이 없어야 한다).
- `PathInt`를 그냥 `int`로 두어도(FastAPI의 기본 해석) 초록이면 TC-4.1.5가 틀렸다(`+1`, `1.0`, `1_0`, `%201`이 `400`이어야 한다).
- 음수나 32비트를 넘는 수를 `400`으로 거부해도 초록이면 TC-4.1.5가 틀렸다.
- 전각 숫자를 받아도 초록이면 TC-4.1.5가 틀렸다. Python의 `str.isdigit()`와 정규식의 `\d`는 전각 숫자도 숫자로 본다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다. `scripts/check.sh`의 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/core/`가 기능 폴더와 `app/adapters/`를 import하지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가? 새 의존성을 더하지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/4-books-reader/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`NOT_FOUND`의 위치, `app/core/schemas.py`의 네 이름과 쓰는 방법, `400`을 빼는 규칙을 한 문장으로 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/core/errors.py`의 처리기, `raises`, `document_app_errors`, 기존 `ErrorKind`의 동작을 바꾸지 마라. 이유: Epic 1과 Epic 3의 경로가 기댄다. 더하는 것은 `NOT_FOUND`와 `400`을 빼는 규칙뿐이다.
- 기존 경로의 문서가 달라지면(`tests/test_main_openapi.py`의 `EXPECTED_ERRORS`를 고쳐야 초록이 되면) 규칙이 틀린 것이다. `EXPECTED_ERRORS`를 고치지 마라.
- 책 조회의 응답 형식(책 목록, 책 정보, 장면 등)을 `app/core/schemas.py`에 넣지 마라. 이유: 한 기능 폴더만 쓰는 형식은 그 폴더의 `schemas.py`에 둔다(ADR-059). 뒤의 step의 일이다.
- 경로를 `app/` 아래에 만들거나 `app/main.py`를 고치지 마라. 이유: 이 step은 공통 층만 다룬다.
- `PathInt`에 범위 제약(`ge=1` 등)을 걸지 마라. 이유: `0`과 음수는 `400`이 아니라 `404`다(ADR-054).
- `docs/API.md`를 고치지 마라. 계약과 구현이 맞지 않으면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `phases/4-books-reader/MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
