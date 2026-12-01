# 3-book-bundle 리뷰 처분 — 1차

> `review-1.md`의 결함 16건(critical 0 · major 4 · minor 12)에 대한 처분. 2026-12-01.
> 고친 것 13건, 기각 0건, 사람 판단 필요 3건. 사람 판단 3건 가운데 SEC-2는 2026-12-01에 사람이 C안(받아들인 위험, ADR-051)으로 정했다. 고치지 않았으므로 "기각했다"로 옮겼으며, 리포트의 진술은 맞다(아래 "사람이 정한 것"). ARC-1과 ARC-2도 같은 날 사람이 각각 A안(객체로 확정)과 C안(모든 경로에 오류 응답을 싣는다)으로 정해 고쳤다. 그래서 지금은 고친 것 15건, 기각 1건, 사람 판단 필요 0건이다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| SEC-1 | major | `_extract`가 STORED·DEFLATED가 아닌 항목을 열기 전에 그 파일의 오류로 둔다. 재현: `tests/adapters/test_bundle.py`의 `test_entry_compressed_with_a_method_that_cannot_be_bounded_is_not_opened`(bzip2·LZMA·Zstandard), `test_bzip2_entry_declaring_a_small_size_is_never_decompressed` | `59c4981` `4a66ad3` |
| COR-1 | major | 저장하는 문자열(제목·저자·언어·챕터 제목·문장·장면 ID·캡션·tags·곡의 제목과 아티스트)의 U+0000과 짝 없는 서로게이트를 그 자리의 BUNDLE_INVALID로 거른다. 재현: `tests/admin/test_validation.py`의 `test_text_that_cannot_be_stored_is_one_error_on_that_field`(11개), `tests/admin/test_router_integration.py`의 `test_text_that_cannot_be_stored_is_bundle_invalid_and_leaves_nothing` | `59c4981` `4a66ad3` |
| TST-1 | major | TC-3.2.8의 두 테스트가 read() 동안 `open`·`os.open`·`os.mkdir`·tempfile의 생성 함수를 부르면 실패한다(`files_cannot_be_created`) | `e2e56f5` |
| TST-2 | major | manifest는 읽었고 읽기 오류만 있는 묶음의 service 케이스 2개(`test_read_errors_alone_after_the_manifest_was_read_are_bundle_invalid`)와 통합 케이스 1개(`test_bundle_missing_a_named_file_is_bundle_invalid_naming_that_file`)를 더했다 | `e2e56f5` |
| COR-2 | minor | service가 응답에 담는 file·reason·field를 backslashreplace로 바꿔 담는다(`_displayable`). 재현: `tests/admin/test_router.py`의 서로게이트 테스트 2개(422, 200) | `59c4981` `4a66ad3` |
| COR-3 | minor | 어댑터가 embedding이 null인 행을 `embedding=None`으로 넘기고, 포트 `VectorRow.embedding`을 None까지 넓혔다. 재현: `test_row_whose_embedding_is_null_is_passed_through_as_none` | `59c4981` `4a66ad3` |
| SEC-4 | minor | `_unique_names`를 `dict.fromkeys`로, 폴더 안의 이름은 읽을 때 한 번만 모은다. 재현: `test_collecting_named_files_does_not_compare_every_pair_of_names`(견준 횟수) | `59c4981` `4a66ad3` |
| BEH-1 | minor | 검증이 종류·버전에서 멈췄으면(`BookValidation.stopped`) service가 읽기 오류를 버리고 그 오류 하나로 거부한다. 재현: `test_unacceptable_kind_or_version_is_the_one_manifest_error_without_read_errors` | `59c4981` `4a66ad3` |
| TST-3 | minor | `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB=1`인 조립된 앱에 1MiB+1(422, `file: ""`)과 1MiB(200) 묶음을 올리는 통합 테스트를 더했다 | `e2e56f5` |
| TST-4 | minor | service 경로에 읽기·검증 오류 2300개, 검증에 1500개를 지나가게 해 자르지 않는지 본다 | `e2e56f5` |
| ARC-3 | minor | ARCHITECTURE.md 8절의 포트 표에 `BookStore` 행을 더하고 묶음 적재 설명에서 그 이름으로 부른다. "나중에 바꿀 수 있는 것" 칸은 정해진 것이 없어 비웠다 | `80ffa90` |
| ARC-4 | minor | testcase.md TC-3.1.10·TC-3.1.11의 "세션"을 "데이터베이스 세션"으로 한정했다 | `80ffa90` |
| BEH-4 | minor | (추정) 문단 4개인 책으로 재현했다(종료 코드 2). 장면이 셋에 못 미치면 장면에 묶는 문단 수를 3→2→1로 줄인다. 재현: `tests/infra/test_make_sample_bundles.py`의 `test_문단이_넷뿐인_짧은_책도_…` | `59c4981` `4a66ad3` |
| ARC-1 | minor | (사람이 정한 뒤) `ChapterModel.content`를 `Mapped[dict[str, Any]]`로, ARCHITECTURE §6을 "`{"paragraphs": [...]}`인 객체이며 그 배열이 4.6절의 `paragraphs`와 같다"로 고쳤다. 재현: `tests/books/test_repository.py`의 `test_chapter_model_reads_content_as_an_object_holding_paragraphs`(pyright) | `1e6765a` `704e9a4` `e03a561` |
| ARC-2 | minor | (사람이 정한 뒤) 422만이 아니라 모든 경로가 내는 오류를 상태 코드별로 싣는다(ADR-052). 400은 처분 세션이 고쳤다(`4a66ad3`). 재현: `tests/test_main_openapi.py`, 적재 경로와 `/api/me`·로그아웃의 실제 응답을 문서 스키마로 대조하는 테스트 | `1e6765a` `704e9a4` `e03a561` `089c695` |

### COR-1 상세

- reason에는 값 대신 글자의 위치와 코드 포인트를 적는다(예: `text의 2번째 글자(U+0000)는 저장할 수 없습니다.`). 문장과 캡션을 reason에 싣지 않으면서 긴 문장에서 고칠 곳을 찾게 하려는 것이다.
- 짝이 맞는 BMP 밖의 글자(이모지)는 받는다(`test_characters_outside_the_basic_plane_are_stored_as_they_are`).
- 장면 ID가 걸려도 `_scene_ids`는 원래 값으로 장면을 알므로, 같은 ID를 가리키는 벡터에 따라 나오는 오류가 없다.
- 합쳐진 SEC-3(asyncpg 오류에 실린 캡션이 로그에 남음)은 이 글자들이 DB에 닿지 않으므로 함께 닫힌다.
- 이 변경으로 새로 거부되는 묶음은 없다. 원래 저장 단계에서 500으로 끝나던 묶음이 그 자리의 422로 바뀐 것이다.

### COR-3 상세

null 행만 넘긴다. embedding 열 자체가 목록 타입이 아닌 파일(예: 문자열 열)은 원래대로 파일 하나의 오류다(기존 `embedding-is-not-a-list` 케이스). 열의 타입이 틀린 근원 하나가 장면마다의 오류 수천 개로 번지지 않게 하려는 것이다.

### BEH-4 상세

실제 `samples/books.json`은 로컬에 없어 돌려 보지 못했다. 고친 스크립트는 문단이 넷 이상인 책이면 세 종류의 장면과 빈 구간을 갖춘 묶음을 만들고, 이미 충분히 긴 책의 zip은 바이트까지 그대로다(같은 테스트가 확인한다). TC-3.6.6 전에 실제 견본으로 한 번 돌려 보는 일은 남아 있다.

## 기각했다

| ID | 심각도 | 근거 |
|---|---|---|
| SEC-2 | minor | 리포트의 진술은 맞다. 사람이 C안(받아들인 위험으로 두고 실제로 문제가 생기면 고친다)으로 정해 고치지 않았다. ADR-051에 기록했다(`485a896`) |

## 사람 판단 필요

없음

## 사람이 정한 것

| ID | 정한 것 | 기록 |
|---|---|---|
| SEC-2 | C: 받아들인 위험으로 두고, 운영에서 실제로 문제가 생기면 그때 고친다. 2차 SEC-2, 3차 SEC-1·SEC-2와 함께 정했다 | ADR-051 |
| ARC-1 | A: 객체(`{"paragraphs": [...]}`)로 확정한다. 모델의 타입과 ARCHITECTURE §6의 문구를 그 모양에 맞춘다 | 기록하지 않았다(아래 "ARC-1을 기록하지 않은 이유") |
| ARC-2 | C: 모든 경로에 그 경로가 직접 내는 오류를 싣는다. Epic 1의 경로도 고친다 | ADR-052 |

### ARC-1을 기록하지 않은 이유

ADR-012가 정한 저장 방식("챕터마다 JSON 하나") 안의 세부 모양이고, 값은 처음부터 객체로 저장됐으며 step 2·6의 지시도 객체였다. 사람이 정한 것은 그 값을 그대로 두는 것이라 결정이 바뀌지 않았다. 그래서 데이터 모델을 맡은 ARCHITECTURE §6만 고쳤다(CLAUDE.md "사소한 변경은 기록하지 않는다").

### ARC-2를 고친 방법

- 오류 한 가지는 `ErrorKind`(상태, `code`, `message`, 언제 나가는지, `detail`의 모양)다. 응답(`error()`, `response()`)과 문서가 같은 값을 쓴다(`app/core/errors.py`).
- 경로 함수와 의존성은 자신이 내는 오류를 `raises`로 적는다. 문서를 만들 때 경로마다 경로 함수와 그 경로가 거치는 모든 의존성(의존성의 의존성 포함)에 적힌 오류를 모은다. 관문(`require_user`: 401·403 `NOT_ALLOWED`, `require_admin`: 403 `ADMIN_ONLY`)에 한 번 적었으므로, 관문을 건 경로는 따로 적지 않아도 실린다.
- 경로 밖의 오류는 `document_app_errors`로 앱에 등록한다. 처리기의 500은 모든 경로에, 출처 확인의 403 `ORIGIN_MISMATCH`는 `checks_origin`이 참인 메서드의 경로에 실린다. 미들웨어도 같은 `checks_origin`으로 판정한다.
- 같은 상태의 `code`가 여럿이면 `anyOf`로 묶고, `code`마다 스키마(`{Code}Response`, `code`는 `const`)를 하나 둔다. 응답의 설명에 `code`마다 언제 나가는지를 적는다. `BUNDLE_INVALID`는 `detail` 항목(`BundleInvalidDetail`: `file`·`reason` 필수, `line_no` 정수 선택)까지 싣는다.
- FastAPI의 422를 지우는 처리는 `HTTPValidationError`를 가리키는 422로 좁혔다. 문서를 다시 고칠 때 `raises`로 실은 422를 지우고 일어날 수 없는 400을 싣지 않게 하기 위해서다.
- 이미 있는 응답과 상태가 겹치는데 내용이 다르거나, 같은 `code`가 다르게 정의되면 문서를 만들 때 실패한다. 조용히 덮으면 문서가 실제 응답과 어긋난다.
- 싣지 않는 것: 없는 경로의 404, 경로에 없는 메서드의 405(어느 경로의 응답도 아니다).

아래 상세는 처분 세션이 사람에게 넘길 때 쓴 것이다.

### SEC-2 상세

- **넘기는 이유**: CONFIGURATION.md 3.6절과 ADR-045의 상한은 "zip의 목차에 적힌 파일 크기의 합"이다. Parquet 안쪽에서 풀린 크기를 어디에 셀지는 정해진 것이 없다. 어느 선택지든 CONFIGURATION·ADR·AI_CONTRACT 가운데 하나의 규격이 바뀐다.
- **A를 고를 때 알아 둘 것**: 실수 열은 메타데이터의 값 수(`num_values`)와 압축 전 크기로 읽기 전에 잴 수 있다. 하지만 문자열 열(`id`)의 사전 인코딩은 메타데이터로 잴 수 없다. 긴 문자열 하나를 여러 행이 가리키면 Arrow로 읽는 순간 펼쳐지므로, `id`를 DictionaryArray로 읽어 길이를 재는 코드가 더 필요하다.
- **기본값으로 본 크기**: 상한이 100MB이면 A안으로도 32비트 실수 약 2,600만 개까지 받는다. `to_pylist`가 Python 실수로 바꾸면 수백 MB다. 다만 압축하지 않은 정직한 100MB 묶음도 메모리를 그만큼 쓴다. A안이 막는 것은 그 상한을 우회하는 경로다.

### ARC-1 상세

리뷰가 "사람이 정한다"고 올린 항목이다. 데이터 모델의 결정이므로, 고르면 ADR.md에 기록할지도 함께 정한다. PR을 합친 뒤 TC-3.6.6으로 운영에 예시 책을 올리면 지금의 모양(객체)이 데이터로 굳으므로 그 전에 정해야 한다.

### ARC-2 상세

- **400**: file 필드가 없을 때의 400을 경로의 `responses`에 싣고(`validation_error_openapi_response()`), 그 400이 가리키는 `ValidationErrorResponse`를 훅이 components에 넣도록 넓혔다. 재현: `test_openapi_documents_the_missing_file_as_400_in_error_format`. 리포트는 "다른 입력 경로에는 있는 400"이라고 했지만, `create_app()`의 실제 문서에는 400이 있는 경로가 하나도 없었다(400은 `tests/core/test_errors.py`의 시험용 경로에만 있다). 그래도 이 경로의 400은 FastAPI의 본문 검증과 같은 `RequestValidationError`라서, 본문을 매개변수로 받았다면 훅이 실었을 응답이다. 그래서 고쳤다.
- **422를 넘기는 이유**: `app/core/errors.py`의 훅은 문서의 모든 422를 지우고, `tests/core/test_errors.py:400`은 "어느 경로에도 422가 없다"고 단언한다. 422를 실으려면 그 단언을 "FastAPI의 검증 실패 422가 없다"로 좁혀야 한다. 무인 처분은 기존 단언을 약하게 바꾸지 않는다. 그리고 401·403도 문서에 없는 지금의 관례를 바꾸는 일이다.

## 커밋

`59c4981` RED(SEC-1 · COR-1 · COR-2 · COR-3 · BEH-1 · SEC-4 · ARC-2 · BEH-4) · `4a66ad3` 코드(같은 8건, ARC-2는 400만) · `e2e56f5` 테스트 보강(TST-1 · TST-2 · TST-3 · TST-4) · `80ffa90` 문서(ARC-3 · ARC-4)

사람이 정한 뒤(대화형 세션): `485a896` 문서(SEC-2, ADR-051) · `1e6765a` 문서(ARC-1 · ARC-2, ADR-052) · `704e9a4` RED(ARC-1 · ARC-2) · `e03a561` 코드(ARC-1 · ARC-2) · `089c695` 문서(ARC-2, ARCHITECTURE §8)

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 138파일 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | 2048개 통과 (처분 전 2015개). 통합 테스트(testcontainers)도 돌았다 |

- RED 확인: RED 커밋의 새 테스트 27개 가운데 24개가 기대한 이유로 실패했다. 나머지 3개(STORED·DEFLATED 항목은 읽는다, BMP 밖의 글자는 받는다)는 고치면서 지나치게 거부하지 않는지 지키는 테스트라 처음부터 초록이다. 실패한 이유는 이렇다. bzip2·LZMA·Zstandard 항목이 오류 없이 읽혔고, bzip2 압축 해제기가 만들어졌다. null 행 하나가 파일 전체의 오류가 됐고, 이름 2000개를 모으는 데 1,999,000번 견줬다. 검증은 오류 없이 책을 돌려줬고, 통합 테스트는 실제 DB에서 `\u0000 cannot be converted to text`로 500이 됐다. 서로게이트는 `UnicodeEncodeError`·`PydanticSerializationError`, BEH-1은 읽기 오류가 앞에 붙었고, ARC-2는 `KeyError: '400'`, BEH-4는 종료 코드 2였다.
- 돌연변이 반증:
  - TST-1: `_extract`가 항목을 `TemporaryDirectory`에 썼다가 읽게 하자 두 테스트가 실패했다. `_parse_vectors`가 `NamedTemporaryFile`로 읽게 해도 실패했다.
  - TST-2: service를 `if validation.errors:`로 바꾸자 service 2개와 통합 1개가 실패했다.
  - TST-3: `from_settings`가 상한을 `2**62`로 두게 하자 통합 테스트가 실패했다.
  - TST-4: service에서 `[:1000]`으로 자르자 새 service 테스트가, 검증에서 자르자 새 검증 테스트가 실패했다. 기존의 150개·300개 테스트는 둘 다 초록이었다.
  - 넣은 가짜는 모두 되돌렸다(`git diff app/` 비어 있음).
- 실행으로 확인한 것:
  - SEC-4의 `_missing_reason`: 폴더 안에 항목 n개가 있고 manifest에 없는 이름 n개를 적은 zip을 썼다. 고치기 전(`59c4981`의 어댑터)에는 n=5000에서 2.11s, n=10000에서 8.17s였고, 고친 뒤에는 0.01s와 0.03s였다.
  - ARC-2: `create_app().openapi()`의 이 경로에 400(`ValidationErrorResponse` 참조)이 실렸고, 그 스키마가 components에 등록된 것을 출력으로 확인했다.

## 사람이 정한 뒤의 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 |
| `pytest` | 2122개 통과 (고치기 전 2079개). 통합 테스트(testcontainers)도 돌았다 |

- RED 확인(`704e9a4`):
  - ARC-1: 실행은 통과하고(값은 처음부터 객체), pyright가 `content["paragraphs"]`를 `reportCallIssue`와 `reportArgumentType`으로 거부했다.
  - ARC-2: 문서를 보는 새 테스트가 모두 오류가 문서에 없어서 실패했다(`{} == {500: {'INTERNAL_ERROR'}}`, `KeyError: '422'`, "문서에 401가 없다" 등). 실제 응답의 상태는 모두 기대와 같았다. FastAPI의 기본 422 스키마가 없다는 테스트와 대조 도우미의 테스트 13개는 처음부터 초록이다.
- 바뀐 기존 테스트 넷: 앞의 셋은 이전 관례(직접 내는 오류를 싣지 않음)를 박아 둔 단언이라 사람이 정한 관례로 바꿨다. 넷째는 4차 리뷰 BEH-4가 찾은 누락이라 뒤에 더했다.
  - `tests/core/test_errors.py`의 `test_openapi_documents_validation_failure_as_400_in_error_format`: "어느 경로에도 422가 없다"를 "422가 있으면 `BUNDLE_INVALID`뿐이다"로 바꿨다. FastAPI의 422가 실리면 여전히 실패한다.
  - 같은 파일의 `test_openapi_does_not_add_400_to_operations_without_input`: 헬스체크의 응답이 `{"200"}`에서 `{"200", "500"}`이다. 400이 없다는 뜻은 그대로다.
  - `tests/auth/test_router.py`의 `test_openapi_documents_callback_as_redirect_only`: 로그인 두 경로의 응답이 `{"302"}`에서 `{"302", "500"}`이다. 400이 없다는 뜻은 그대로다.
  - `tests/books/test_models.py`의 `insert_book_with_contents`: 표의 제약 테스트가 넣던 챕터의 본문을 배열(`[{"paragraph_idx": 0, "sentences": []}]`)에서 객체(`CHAPTER_CONTENT`, `{"paragraphs": [...]}`)로 바꿨다. 사람이 정한 본문의 모양(ARC-1)에 맞춘 것이다. 그 테스트들은 본문의 안을 보지 않으므로 단언은 약해지지 않았다.
- 장치의 단위 테스트(`tests/core/test_errors.py`, 8개)는 고치는 커밋에 함께 넣었다. 새 이름(`ErrorKind`, `raises`)을 import하므로 RED에 넣으면 그 파일 전체가 수집되지 않는다. 대신 돌연변이로 확인했다.
  - (4차 리뷰 TST-5) 이것은 DEVELOPMENT.md 4.1의 예외가 아니다. 커밋은 되돌리지 않는다. 앞으로 새 이름을 쓰는 테스트는 기존 파일의 수집을 막지 않도록 별도 파일로 RED 커밋에 넣는다. 그 이름을 모듈의 속성으로 찾으면(`getattr(errors, "이름", None)`) import 오류가 아니라 단언으로 빨개진다.
- 돌연변이 반증(`app/core/errors.py`에 넣고 되돌렸다):
  - 422를 지우는 처리를 FastAPI의 것으로 좁히지 않으면 1개가 실패했다.
  - 의존성의 의존성을 보지 않으면(관문 `require_admin` → `require_user`) 3개가 실패했다.
  - `code`가 같은 오류를 한 번만 두지 않으면 2개가 실패했다.
  - 앱 전체 오류의 메서드 조건을 무시하면(GET에도 `ORIGIN_MISMATCH`) 8개가 실패했다.
  - 겹치는 응답을 조용히 덮으면 1개가 실패했다.

## 새로 발견한 것

- AI_CONTRACT.md에 이번 처분으로 생긴 거부 조건 두 가지가 적혀 있지 않다. 하나는 2절에 zip 항목의 압축 방식(압축하지 않거나 deflate만 받음, SEC-1)이고, 다른 하나는 5절에 저장하는 문자열의 U+0000과 짝 없는 서로게이트(COR-1)다. 텍스트팀은 계약 문서로 이것을 알 수 없다. 계약 문서라서 고치지 않았다. 사람이 더할지 정한다.
  - (사람이 정한 뒤) 2차 BEH-1로 정해 AI_CONTRACT 2절·5절과 ADR-050에 적었다(`485a896`).

<!-- disposition: fixed=15 rejected=1 needs-human=0 -->
