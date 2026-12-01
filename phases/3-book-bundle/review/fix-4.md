# 3-book-bundle 리뷰 처분 — 4차

> `review-4.md`의 결함 16건(critical 0 · major 0 · minor 16)에 대한 처분. 2026-12-01.
> 고친 것 14건, 기각 0건, 사람 판단 필요 2건. 사람 판단 2건은 2026-12-01에 사람이 ARC-2는 B안(8절에 세 갈래를 적고 detail의 모양은 ErrorKind 옆에 둔다), BEH-1은 A안(AI_CONTRACT 2절을 5절의 범위로 좁힌다)으로 정해 고쳤다. 그래서 지금은 고친 것 16건, 기각 0건, 사람 판단 필요 0건이다. 아래 "새로 발견한 것" 두 가지도 사람이 정해 함께 고쳤다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-1 | minor | 200바이트를 넘는 장면 ID를 `too_long`으로 따로 둔다. 벡터 파일이 그 ID를 모두 그대로 가리키면 다른 행의 "없는 장면"을 견주고, 같은 긴 ID가 두 줄이면 2번째 줄의 중복으로 낸다. 재현: `tests/admin/test_validation.py`의 `test_scene_id_longer_than_200_bytes_does_not_hide_rows_pointing_to_missing_scenes`, `test_repeated_scene_id_longer_than_200_bytes_is_a_duplicate_not_a_vector_error` | `f88aa08` `aac91e9` |
| TST-2 | minor | 벡터 파일은 s1 그대로 두고 장면 ID만 201바이트(영문·한글)로 바꾼 케이스를 더했다. 기대는 COR-1에서 정한 "장면 줄의 오류 하나"다. `test_scene_id_longer_than_200_bytes_adds_no_errors_for_vectors_under_the_old_id` | `f88aa08` `8cf8e70` |
| ARC-1 | minor | `NOT_AUTHENTICATED`를 `app/core/errors.py`에 두고 관문과 `_HTTP_ERRORS[401]`이 함께 쓴다. 403의 낡은 주석을 고쳤다. 재현: `tests/core/test_errors.py`의 `test_http_401_takes_code_and_message_from_the_gate_error_kind` | `f88aa08` `aac91e9` |
| TST-6 | minor | 대조 도우미가 `type` 없이 `properties`·`required`·`items`를 적은 스키마에 예외를 낸다. 자기 테스트에 그 갈래 3개, null 값 4개, 문서에 없는 상태 1개를 더했다(`tests/support/test_openapi.py`) | `f88aa08` `aac91e9` `8cf8e70` |
| TST-4 | minor | TC-3.3.14의 11개 케이스마다 "n번째 글자(U+XXXX)", 넣은 값이 reason에 없음, 값의 나머지 토막이 reason에 없음을 단언한다(`test_text_that_cannot_be_stored_is_one_error_on_that_field`) | `8cf8e70` |
| TST-3 | minor | TC-3.2.13의 매개변수화에 벡터 파일(`data/x.parquet`)의 케이스를 더했다. 그 파일의 오류 하나, 열지 않음, 나머지는 읽음을 단언한다 | `8cf8e70` |
| TST-1 | minor | 항목의 표(`_Entries.by_name`)를 훑는 횟수를 세는 Mapping을 끼워, 없는 파일 500개·2000개에서 한 번 이하인지 단언한다(`test_missing_files_do_not_scan_the_entries_once_for_each`) | `8cf8e70` |
| TST-7 | minor | code `VALIDATION_ERROR`를 raises로 실어 `ValidationErrorResponse`와 이름이 겹치는 시험 앱에서 RuntimeError를 단언한다(`test_error_schema_named_like_another_schema_is_an_error`) | `8cf8e70` |
| TST-8 | minor | `test_chapter_model_reads_content_as_an_object_holding_paragraphs`에 `assert_type(contents, list[dict[str, Any]])`를 더했다 | `8cf8e70` |
| ARC-3 | minor | ADR-047의 상태를 "일부 대체 (`embedding_models.dim`의 범위는 ADR-050이 대체)"로 바꾸고, ADR-050의 결정에 대체 관계를 한 줄 더했다 | `2cfc7fb` |
| ARC-5 | minor | E3 T3.3.2와 TC-3.3.10의 문구를 "`{"paragraphs": [...]}`인 객체이며 그 배열이 API.md 4.6절의 `paragraphs`와 같다"로 고쳤다 | `2cfc7fb` |
| ARC-6 | minor | GLOSSARY의 "표기와 관련된 용어"에 "짝이 없는 서로게이트"를 정의하고, AI_CONTRACT 2절에서 한 문장으로 풀어 쓰며 GLOSSARY를 가리켰다 | `2cfc7fb` |
| BEH-4 | minor | fix-1.md의 "바뀐 기존 테스트"에 `insert_book_with_contents`의 본문 픽스처를, fix-3.md에 `test_embedding_models_rejects_zero_dim`의 제약 이름을 더했다 | `2cfc7fb` |
| TST-5 | minor | 되돌리지 않았다. fix-1.md의 그 줄 아래에 4.1의 예외가 아니었다는 것과, 새 이름을 쓰는 테스트는 별도 파일로 RED에 넣는다는 것을 적었다 | `2cfc7fb` |
| ARC-2 | minor | (사람이 정한 뒤, B안) ARCHITECTURE 8절에 오류를 적는 세 갈래(`raises`, 본문을 직접 검증하는 경로의 `responses` 400, `document_app_errors`)와 "detail의 모양은 `schemas.py`가 아니라 ErrorKind 옆", "같은 code는 ErrorKind 하나"를 적었다. 그 이유를 ADR-052에 더하고, 겹친 응답의 안내문(`app/core/errors.py`)을 400의 관례에 맞췄다 | `ffa0e0a` `a767af6` |
| BEH-1 | minor | (사람이 정한 뒤, A안) AI_CONTRACT 2절의 위치·압축 규칙을 "`manifest.json`과 거기에 적힌 파일"로, 글자 규칙을 "백엔드가 저장하는 문자열 값"으로 좁혔다. 검사하는 필드를 나열하고, 적히지 않은 파일과 저장하지 않는 값은 검사하지 않는다는 것과 크기 상한에는 모든 파일이 들어간다는 것을 적었다. 동작은 그대로다 | `a767af6` |

### COR-1 상세

- **정한 기대**: 리포트는 "긴 ID를 따로 세면 TST-2의 입력에서 '없는 장면(s1)'이 나온다. 어느 쪽을 따라 나오는 오류로 볼지 정하라"고 했다. 둘 다 지키는 조건을 골랐다.
  - 벡터 파일에 모든 긴 ID의 행이 있으면, 다른 행이 없는 장면을 가리키는지 견준다. 리포트의 재현 (a)에서 ghost의 오류가 나온다.
  - 긴 ID 가운데 하나라도 벡터 파일에 행이 없으면, 그 장면을 다른 ID로 가리켰을 수 있다. 그래서 견주지 않는다. TST-2의 입력(벡터는 s1)은 장면 줄의 오류 하나로 남는다.
  - 이렇게 하면 E3 S3.3의 "따라 나오는 오류를 만들지 않는다"와 fix-3.md COR-1의 "벡터 파일의 오류가 따라 나오지 않는다"를 함께 지킨다.
- **겹친 긴 ID(재현 (b))**: 두 줄의 길이 오류에 더해 2번째 줄에 중복 오류를 낸다. 길이 오류를 낸 뒤에도 중복 검사를 하도록 순서를 바꿨다(리포트가 든 :785). 중복은 길이와 따로인 결함이다. 두 ID를 같은 짧은 ID로 줄이면 중복은 남는다. 긴 ID는 `repeated`에도 들어가므로 벡터 파일의 "벡터가 2개 있다"는 나오지 않는다.
- **`complete`는 건드리지 않았다**: 리포트의 제안대로다. 저장할 수 없는 글자가 든 ID는 전과 같이 `complete`를 거짓으로 만든다.
- **남는 한계**: 벡터 파일에 긴 ID의 행이 없으면, 다른 행의 "없는 장면"은 ID를 고친 뒤에야 나온다. 저장할 수 없는 ID와 같은 처리다.

### ARC-1 상세

- 리포트의 두 안 가운데 옮기는 쪽을 골랐다. 401 행을 지우면 HTTP 예외 401의 code가 `UNAUTHORIZED`가 된다. 그러면 API.md 2.3절의 표와 기존 테스트(`test_http_exception_is_converted_to_error_format[401]`)를 어긴다.
- 관문은 `from app.core.errors import NOT_AUTHENTICATED`로 가져온다. `app.core.gate.NOT_AUTHENTICATED`를 쓰는 곳은 그대로 동작한다.
- RED는 `getattr(errors, "NOT_AUTHENTICATED", None) is gate.NOT_AUTHENTICATED`로 썼다. 직접 import하면 수집 오류로 빨개지는데, 그것은 재현이 아니다.

### TST-1 상세

- 리포트는 `__iter__`·`keys`를 세자고 했다. `collections.abc.Mapping`의 `keys()`·`values()`·`items()`는 모두 `__iter__`를 거친다. 그래서 `__iter__` 하나만 센다. `in`과 `get`은 이름으로 찾는 것이라 세지 않는다.
- 단언은 리포트보다 강하게 했다. "없는 이름 하나에 한 번"이 아니라 없는 이름의 수와 관계없이 전체 한 번 이하다. 올바른 구현은 0번이다.
- 기존의 이름 세기 테스트는 그대로 두었다.

### ARC-3·ARC-6에 관하여

- 두 결함 모두 결정을 맡은 문서(ADR.md, AI_CONTRACT.md)를 고친다. 그래도 규칙을 바꾸지 않는 수정이라 무인 처분으로 했다.
  - ARC-3은 ADR.md 머리말의 규칙대로 상태 표시만 고쳤다. 대체 자체는 사람이 ADR-050으로 정했다.
  - ARC-6은 D-17에 따라 용어를 풀어 쓴 문장 하나다. 같은 줄의 범위 문구("문자열 값에는")는 BEH-1의 대상이라 건드리지 않았다.

## 기각했다

없음

## 사람 판단 필요

없음

## 사람이 정한 것

| ID | 정한 것 | 기록 |
|---|---|---|
| ARC-2 | B: 8절에 세 갈래를 적고, detail의 모양은 지금처럼 ErrorKind 옆(service.py)에 둔다 | ADR-052의 결정과 근거에 한 줄씩 |
| BEH-1 | A: 2절의 세 줄을 5절의 범위로 좁힌다. 동작은 바꾸지 않는다 | 기록하지 않았다(아래 "BEH-1을 기록하지 않은 이유") |
| 새로 발견한 것 둘 | 함께 고친다. 경로 사이에서 덮이는 오류 스키마는 RED → fix로, TC-3.3.4의 표는 문서로 | 기록하지 않았다(ADR-052가 이미 "조용히 덮지 않는다"를 정했다) |

### ARC-2를 고친 방법

- A안이 아니라 B안을 고른 이유: A안처럼 detail의 모양을 `app/admin/schemas.py`의 모델로 옮기면, 오류를 내는 `service`가 `schemas`를 가져다 쓰게 된다. 8절은 `service`가 포트에만 기댄다고 적고 있어 새 충돌이 생긴다. C안은 FastAPI의 요청 검증까지 장치에 넣는 일이라 범위가 크다.
- 8절의 세 갈래는 지금의 코드가 하는 그대로다. `ORIGIN_MISMATCH`의 `applies_to`도 함께 적었다.
- "같은 code는 앱 전체에서 ErrorKind 하나"는 아래 "새로 발견한 것"을 고친 장치가 강제한다. 다르게 정의하면 문서를 만들 때 RuntimeError가 난다.
- 리포트와 fix-4가 가리킨 `errors.py:287`은 4차 처분 뒤에 줄이 밀려 :292의 RuntimeError 안내문이다.

### BEH-1을 기록하지 않은 이유

5절과 ADR-050이 정한 범위는 처음부터 "저장하는 문자열 값", "manifest.json과 거기에 적힌 파일"이었고 코드도 그대로다. 사람이 정한 것은 2절의 문구를 그 범위에 맞추는 것이라 결정이 바뀌지 않았다. 그래서 AI_CONTRACT 2절만 고쳤다(CLAUDE.md "사소한 변경은 기록하지 않는다"). 계약을 좁힌 것이 아니라 읽히는 범위를 동작에 맞춘 것이므로, 텍스트팀이 바꿀 것은 없다.

아래 표는 처분 세션이 사람에게 넘길 때 쓴 것이다.

| ID | 심각도 | 무엇을 정해야 하는가 | 선택지 |
|---|---|---|---|
| ARC-2 | minor | ARCHITECTURE 8절의 ErrorKind·raises 규칙이 덮지 못하는 것이 셋이다. 경로가 직접 던지는 400(`RequestValidationError`와 `responses={400: validation_error_openapi_response()}`), 앱 전체 오류의 `document_app_errors`, detail 스키마(`DetailItems`)를 둘 곳이다. 셋째는 파일 역할 표(형식은 `schemas.py`)와 새 규칙(ErrorKind는 오류를 내는 곳)이 부딪힌다. `errors.py:287`의 문구는 400의 관례와 반대로 안내한다 | A: 8절에 세 갈래를 적고, `BundleInvalidDetail`을 `app/admin/schemas.py`의 모델로 옮겨 그 JSON Schema를 쓰며, :287 문구를 맞춘다 — ARCHITECTURE 8절, service.py, schemas.py, errors.py가 바뀐다 / B: A와 같되 detail 스키마는 ErrorKind 옆(지금처럼 service.py)에 둔다고 8절에 적는다 — ARCHITECTURE 8절과 errors.py의 문구만 바뀐다 / C: 400도 ErrorKind와 raises로 옮기고, `_add_documented_errors`가 `responses`의 400과 겹치지 않게 한다 — errors.py의 장치와 적재 경로가 바뀐다 |
| BEH-1 | minor | AI_CONTRACT 2절의 세 줄(:37 최상위, :38 압축 방식, :44 저장할 수 없는 글자)은 묶음 전체에 거는 말로 읽힌다. 그런데 5절·ADR-050·코드가 보는 것은 저장하는 문자열과, manifest.json과 거기에 적힌 파일뿐이다. 그래서 `created_at`·규격 밖 필드의 NUL과 manifest에 없는 bzip2 파일은 200이다 | A: 2절의 세 줄을 5절의 범위("저장하는 문자열 값", "manifest.json과 거기에 적힌 파일")로 좁힌다 — 계약 문서의 문구만 바뀌고 동작은 그대로다 / B: 넓은 범위가 의도라면 코드를 넓힌다 — 모든 문자열 값과 zip의 모든 항목을 거부하는 새 거부 조건이 생기고 5절·ADR-050이 바뀐다 |

### 넘긴 이유

- ARC-2는 ARCHITECTURE 8절의 규칙을 더하는 일이다. 특히 셋째 갈래(detail 스키마의 자리)는 두 규칙 가운데 어느 쪽을 따를지 정해진 문서가 없다. 무인 처분은 결정을 맡은 문서의 규칙을 정하지 않는다. `errors.py:287`의 문구도 어느 안을 고르느냐에 따라 달라지므로 함께 넘겼다.
- BEH-1은 리포트가 "사람이 정한다"고 올렸다. 텍스트팀과의 계약 문서의 범위를 정하는 일이다.
- 급한 정도: 둘 다 지금의 응답과 동작은 맞다. ARC-2는 E4·E5가 8절을 근거로 경로를 더하기 전에, BEH-1은 E5(음악 묶음)가 2절·5절을 가져가기 전에 정하면 된다.

## 커밋

`f88aa08` RED(COR-1 · TST-2 · ARC-1 · TST-6) · `aac91e9` 코드(COR-1 · ARC-1 · TST-6) · `8cf8e70` 테스트 보강(TST-1 · TST-2 · TST-3 · TST-4 · TST-6 · TST-7 · TST-8) · `2cfc7fb` 문서와 처분 기록(ARC-3 · ARC-5 · ARC-6 · BEH-4 · TST-5)

사람이 정한 뒤(대화형 세션): `31d3d7a` RED(새로 발견한 것: 덮이는 오류 스키마) · `ffa0e0a` 코드(같은 것, ARC-2의 안내문) · `a767af6` 문서(ARC-2 · BEH-1 · TC-3.3.4)

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 141파일 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | 2139개 통과 (처분 전 2122개). 통합 테스트(testcontainers)도 돌았다. 늘어난 17개는 새 테스트의 수와 같다 |

- **RED 확인**: RED 커밋 `f88aa08`에서 새 테스트를 돌렸다. 7개가 기대한 이유로 실패했고, 1개는 처음부터 초록이었다.
  - COR-1 (a): ghost의 "없는 장면" 오류가 없었다(`Right contains 1 more item: ('scene_embeddings.muq-mulan.parquet', None)`).
  - COR-1 (b): 2번째 줄의 중복이 없었고, 벡터 파일의 "벡터가 2개" 오류가 있었다(`{('scenes.jsonl', 2): 1} != {('scenes.jsonl', 2): 2}`, `Left contains 1 more item: ('scene_embeddings.muq-mulan.parquet', None)`).
  - ARC-1: `getattr(errors, "NOT_AUTHENTICATED", None)`이 `None`이었다.
  - TST-6: type 없는 스키마 3개가 `DID NOT RAISE ValueError`였다.
  - 처음부터 초록: TST-2의 영문 201바이트 케이스다. 고친 뒤에 따라 나오는 오류를 만들지 않는지 지킨다. 한글 케이스는 `8cf8e70`에서 더했다.
- **돌연변이 반증**: 넣은 가짜는 모두 되돌렸다. 매번 `git checkout`한 뒤 `git diff --stat app/`이 비어 있었다.

  | 결함 | 넣은 가짜 | 결과 |
  |---|---|---|
  | TST-4 | reason에 값을 그대로 넣음 | 11개 실패 |
  | TST-4 | reason에 `_show(값)`(이스케이프한 값)을 넣음 | 11개 실패 |
  | TST-4 | 위치를 뺌 | 11개 실패 |
  | TST-2 | `_scene_ids`의 길이 검사를 지움 | 2개 실패(영문·한글) |
  | TST-2 | `_scene_ids`에서 길이를 글자 수로 셈 | 1개 실패(한글) |
  | TST-2 | 벡터 파일에 없는 긴 ID를 보지 않음 | 2개 실패 |
  | COR-1 | 긴 ID를 고치기 전처럼 `complete=False`로 둠 | 2개 실패 |
  | COR-1 | 길이 오류를 낸 뒤 ID를 버려 중복을 보지 않음 | 1개 실패 |
  | TST-3 | `/` 검사를 `.jsonl` 이름에만 걺 | 벡터 케이스 1개 실패 |
  | TST-1 | `_missing_reason`을 fnmatch로 모든 항목에 돌림 | 새 테스트 2개 실패. 기존 이름 세기 테스트는 초록(리포트의 진술과 같음) |
  | TST-1 | `_missing_reason`을 `re.fullmatch`로 모든 항목에 돌림 | 위와 같음 |
  | TST-7 | components 충돌 검사 두 줄을 지움 | 1개 실패(통합 테스트를 뺀 1,902개 가운데) |
  | TST-6 | `mismatches`가 null 값을 맞는 것으로 봄 | 4개 실패 |
  | TST-6 | 문서에 없는 상태를 건너뜀 | 1개 실패 |
  | TST-6 | type 없는 스키마를 건너뜀(고치기 전) | 3개 실패 |
  | TST-8 | `ChapterModel.content`를 `Mapped[Any]`로 | pyright 오류 1(`reportAssertTypeFailure`) |

- 처음에 고른 가짜 하나는 잘못이었다. `_check_scene` 끝의 `if too_long: scene_id = None`을 지우는 것이다. 그 줄에 오류가 있으면 장면을 만들지 않으므로, 이것을 지워도 동작이 같고 초록이었다. 그래서 중복 검사 앞에서 ID를 버리는 가짜로 다시 넣었다(위 표).
- **실행으로 확인한 것**:
  - 문서를 바꾼 뒤 문서를 읽는 테스트(`tests/infra`, 통합 테스트를 뺀 765개)가 통과했다.
  - 아래 "새로 발견한 것"을 레포 밖 스크립트로 확인했다.

## 사람이 정한 뒤의 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 |
| `pytest` | 2143개 통과 (고치기 전 2139개). 통합 테스트(testcontainers)도 돌았다. 늘어난 4개는 새 테스트의 수와 같다 |

- **RED 확인**(`31d3d7a`): 새 테스트 4개 가운데 3개가 기대한 이유(`DID NOT RAISE RuntimeError`)로 실패했다. 같은 code를 다른 detail로 정의한 두 경로(DetailItems의 이름이 같을 때와 다를 때), 그리고 다른 code가 같은 이름의 DetailItems를 다른 모양으로 정의한 경로다. 나머지 1개(같은 ErrorKind를 두 경로에 적으면 한 번 실린다)는 지나치게 거부하지 않는지 지키는 테스트라 처음부터 초록이다.
- **돌연변이 반증**: `_merge_schemas`가 같은 이름이 다시 오기만 해도 실패하게 하자(모양을 견주지 않음) 11개가 실패하고 10개가 오류였다(`test_same_error_kind_on_two_routes_is_documented_once`, 관문을 건 경로의 문서 테스트 등). 넣은 가짜는 되돌렸다(`git diff --stat app/` 비어 있음).
- **실행으로 확인한 것**: AI_CONTRACT 2절에 나열한 필드가 코드와 같은지 `app/admin/validation.py`에서 `_required_text`·`_storable`을 부르는 곳(책의 제목·저자·언어, 챕터의 제목, 문장의 `text`, 장면의 `id`·`caption`·`tags`, 곡의 `title`·`artist`)과 대조했다. 크기 상한이 zip의 모든 항목을 센다는 것은 `app/adapters/bundle.py:85`(`sum(info.file_size for info in infos)`)로 확인했다.

## 새로 발견한 것

- (사람이 정한 뒤) 아래 두 가지는 사람이 정해 고쳤다. 첫째는 경로마다 모으는 오류 스키마도 `_merge_schemas`를 거쳐, 같은 이름의 다른 스키마가 오면 RuntimeError를 낸다(`31d3d7a` `ffa0e0a`). 둘째는 TC-3.3.4의 표에 세 행을 더했다(`a767af6`).
- 서로 다른 경로가 같은 `code`의 오류를 다른 `detail_items`로 정의하면, 문서를 만들 때 오류 없이 뒤의 것으로 덮인다. `_by_status`는 한 경로 안의 같은 code만 견준다. 그리고 `_add_documented_errors`가 모으는 `schemas`는 `update`로 덮어쓰며, components의 충돌 검사는 FastAPI가 이미 넣은 스키마하고만 견준다.
  - 실측: `/one`과 `/two`에 code `TEST_SAME`을 `FirstItem`·`SecondItem`으로 실었다. RuntimeError가 나지 않았고, `/one`의 409도 `SecondItem`의 detail을 가리켰다.
  - 지금의 앱에는 같은 code를 두 번 정의한 곳이 없다. ADR-052의 "겹침을 조용히 덮지 않는다"에 어긋나므로 다음 리뷰나 사람이 볼 것으로 남긴다. 고치지 않았다.
- `testcase.md` TC-3.3.4의 표에는 이번에 정한 기대 세 가지가 없다. 긴 ID와 ghost 행, 같은 긴 ID 두 줄, 벡터 파일이 원래 ID를 쓰는 경우다. 테스트로는 고정했다(COR-1, TST-2). 표에 더할지는 사람이 정한다.
- 전례: 이번 라운드는 minor뿐이라 `.claude/skills/phase-review/references/dimensions.md`에 더하지 않았다.

<!-- disposition: fixed=16 rejected=0 needs-human=0 -->
