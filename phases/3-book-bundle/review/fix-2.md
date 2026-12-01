# 3-book-bundle 리뷰 처분 — 2차

> `review-2.md`의 결함 14건(critical 0 · major 1 · minor 13)에 대한 처분. 2026-12-01.
> 고친 것 12건, 기각 0건, 사람 판단 필요 2건. 사람 판단 2건은 2026-12-01에 사람이 정했다. BEH-1은 A안이라 대화형 세션이 계약 문서에 적어 "고쳤다"로 옮겼다. SEC-2는 C안(받아들인 위험, ADR-051)이라 고치지 않았으므로 "기각했다"로 옮겼으며, 리포트의 진술은 맞다(아래 "사람이 정한 것"). 그래서 지금은 고친 것 13건, 기각 1건, 사람 판단 필요 0건이다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| TST-1 | major | `VECTOR_FILE_CASES`에 null 행(`null-row`)을 더하고, null 행(s2)과 NaN 행(s3)이 든 실제 Parquet를 어댑터부터 검증까지 흘려 두 장면의 오류 하나씩을 단언한다(`tests/admin/test_validation_vectors.py`의 `test_null_and_nan_rows_of_a_real_parquet_are_one_error_each`) | `920525b` |
| COR-1 | minor | repository가 valence·arousal을 32비트 실수로 반올림해 넘긴다(`_as_real`). 0으로 떨어지는 값은 0으로 담긴다. 재현: `tests/books/test_repository.py`의 `test_labels_are_stored_as_32_bit_reals_even_when_they_round_to_zero`, `tests/admin/test_router_integration.py`의 `test_label_too_small_for_a_32_bit_real_is_loaded_as_zero` | `7590284` `be9a7b4` |
| COR-2 | minor | `_scene_ids`가 저장할 수 없는 글자가 든 장면 ID를 읽지 못한 ID로 친다(`complete=False`). 재현: `tests/admin/test_validation.py`의 `test_scene_id_that_cannot_be_stored_adds_no_vector_errors`(NUL, 서로게이트) | `7590284` `be9a7b4` |
| SEC-1 | minor | `_ModelList.unregistered`를 frozenset으로, `files.embeddings`와의 대조는 `named`의 집합으로, 읽기 오류가 난 파일은 `_BookChecker`를 만들 때 한 번 모은 집합으로 찾는다. 재현: `test_many_model_names_are_checked_without_comparing_every_pair`(견준 횟수) | `7590284` `be9a7b4` |
| SEC-3 | minor | `_extract`의 주석을 실제 동작에 맞췄다. zipfile이 목차 크기에서 잘라 돌려주고, 작게 적힌 크기는 CRC가 잡고, `!=`는 덜 풀린 경우를 잡는다 | `9411598` |
| ARC-1 | minor | OpenAPI 고치기의 깃발을 `removed_422`(FastAPI 스키마를 지움)와 `refers_to_error_format`(공통 형식 스키마를 넣음)으로 나눴다. 재현: `tests/core/test_errors.py`의 `test_openapi_drops_fastapi_validation_schemas_even_without_a_common_400` | `7590284` `be9a7b4` |
| ARC-2 | minor | `BundleLoadResult`의 docstring을 "서로게이트를 응답에 담을 수 있는 글자로 바꾼 값"으로 고쳤다 | `9411598` |
| TST-2 | minor | TC-3.2.8의 금지 목록에 `io.FileIO`·`pa.OSFile`·`pa.output_stream`·`pa.memory_map`·`pyarrow.fs.LocalFileSystem`·`os.remove`·`os.unlink`·`os.rmdir`·`shutil.rmtree`를 더했다 | `920525b` |
| TST-3 | minor | 폴더 안 항목 n개와 없는 파일 n개를 적은 zip을 `read()`로 읽고, 항목의 이름을 다루는 횟수(`==`, `in`, 메서드 호출)가 10n 미만인지 단언한다(`test_missing_files_are_reported_without_scanning_every_entry_for_each`) | `920525b` |
| TST-4 | minor | 폴더 안의 항목(`folder/padding.bin`) 때문에 상한을 1바이트 넘는 묶음에서 file이 `""`인 오류 하나와 open 0회를 단언한다(`test_size_check_counts_entries_inside_folders`) | `920525b` |
| TST-5 | minor | `files.scenes`와 한 모델의 벡터 파일이 같은 없는 이름을 가리키는 묶음에서 오류가 하나인지 단언한다(`test_name_missing_as_both_a_jsonl_and_a_vector_file_is_reported_once`) | `920525b` |
| BEH-2 | minor | 문단 하나씩 묶어도 장면이 셋에 못 미치면 첫 챕터의 첫 문단만 비워 두고 나머지 챕터의 첫 문단도 장면에 넣는다. 재현: `tests/infra/test_make_sample_bundles.py`의 짧은 책 테스트를 2챕터×2문단, 4챕터×1문단으로 넓혔다 | `7590284` `be9a7b4` |
| BEH-1 | minor | (사람이 정한 뒤) AI_CONTRACT 2절에 압축 방식(압축 없음과 deflate만)과 저장할 수 없는 글자(U+0000, 짝 없는 서로게이트)의 규칙을, 5절에 그 검사를 더했다. 경위는 ADR-050에 남겼다. 코드는 1차 처분이 이미 거부하므로 바꾸지 않았다 | `485a896` |

### COR-1 상세

- **어디서 고쳤는가**: 리포트는 검증에서 반올림하거나 거부하는 두 안을 제안했다. 이 처분은 셋째 자리인 repository에서 반올림했다. 이유는 셋이다.
  - REAL 컬럼이라는 사실은 저장 쪽이 아는 것이다. 검증의 모듈 설명도 "32비트 실수로 반올림하는 것은 저장할 때의 일"이라고 한다.
  - 거부하는 안은 계약에 없는 거부 조건을 하나 더 만든다. 이번 BEH-1이 바로 그 문제를 다룬다.
  - 벡터의 subnormal 성분은 pgvector의 strtof가 이미 0으로 받는다(리포트 COR-1 상세). 반올림하면 라벨도 같은 결과가 된다.
- **바뀌는 값**: 32비트 실수로 나타낼 수 있는 값은 데이터베이스가 담던 값과 같다. 절댓값이 약 7e-46 미만인 0 아닌 값만, 500 대신 0으로 담긴다. 반올림해도 0이 아닌 subnormal(1e-40, -3e-39)은 0으로 뭉개지지 않는다는 것도 같은 테스트가 본다.

### COR-2 상세

- **재현**: 장면 ID를 `s1\u0000`이나 `s1\ud800`으로 바꾸고, 벡터 파일은 원래 ID `s1`을 가리키게 했다. 오류가 3개였다. 장면 줄의 오류 하나에 "없는 장면(s1)"과 "장면의 벡터가 없음"이 따라 나왔다.
- **fix-1.md와 무엇이 달랐는가**: fix-1.md의 주장("따라 나오는 오류가 없다")은 벡터 파일도 같은 ID를 적은 경우에만 참이었다. 그런데 Parquet의 문자열은 UTF-8이라 짝 없는 서로게이트를 담지 못한다. 그래서 서로게이트일 때는 벡터 파일의 ID가 언제나 다르다.
- **대가**: 저장할 수 없는 ID가 하나라도 있으면, 그 묶음에서는 벡터 파일의 다른 대조 오류("없는 장면을 가리킨다", "벡터가 없다")도 내지 않는다. ID를 문자열로 읽지 못한 줄이 있을 때와 같은 처리다. 장면 ID를 고쳐 다시 올리면 그 대조가 돈다.

### BEH-2 상세

- **바꾼 기존 테스트**: `test_입력의_모양이_틀리면_…`의 `too-short` 케이스는 "2챕터×2문단인 책은 거부한다"고 단언하고 있었다. 이것은 리포트가 결함으로 든 바로 그 입력이다. E3 S3.6은 장면이 없는 구간을 "책마다 하나 이상" 요구하므로, 그 책은 만들 수 있어야 한다. 그래서 이 케이스는 결함을 고정하던 테스트다.
  - 단언(0이 아닌 종료 코드, 그 책의 ID가 출력에 있음, 어떤 zip도 만들지 않음)은 그대로 두었다.
  - 입력만 정말로 만들 수 없는 책(2챕터, 문단 모두 셋)으로 바꿨다. 문단 셋이 S3.6을 채울 수 없는 가장 큰 경우라서, 경계를 더 정확히 반증한다.
- **긴 책은 그대로다**: 새 단계는 앞의 세 단계(3·2·1문단씩, 챕터마다 첫 문단을 뺌)가 모두 장면 셋에 못 미칠 때에만 돈다. 그래서 견본 크기의 책은 처음 시도에서 멈춘다. 짧은 책 테스트는 다른 책의 zip이 바이트까지 같은지도 계속 본다.
- 짧은 책 테스트에 "장면이 챕터를 넘지 않음"(TC-3.6.3)의 단언을 더했다. 챕터가 여럿인 경우가 새로 생겼기 때문이다.
- **남은 것**: 실제 `samples/books.json`으로 돌려 보지 못했다. 로컬에 없다. TC-3.6.6 전에 한 번 돌려 보는 일은 남아 있다.

## 기각했다

| ID | 심각도 | 근거 |
|---|---|---|
| SEC-2 | minor | 리포트의 진술은 맞다. 사람이 C안(받아들인 위험으로 두고 실제로 문제가 생기면 고친다)으로 정해 고치지 않았다. ADR-051에 기록했다(`485a896`) |

## 사람 판단 필요

없음. 처분 세션이 넘긴 2건은 사람이 정해 BEH-1은 "고쳤다"로, SEC-2는 "기각했다"로 옮겼다.

## 사람이 정한 것

| ID | 정한 것 | 기록 |
|---|---|---|
| SEC-2 | C: 받아들인 위험으로 두고, 운영에서 실제로 문제가 생기면 그때 고친다. 1차 SEC-2, 3차 SEC-1·SEC-2와 함께 정했다 | ADR-051 |
| BEH-1 | A: AI_CONTRACT 2절에 두 규칙을, 5절에 그 검사를 더하고, 경위는 ADR 하나에 남긴다 | ADR-050 |

아래 상세는 처분 세션이 사람에게 넘길 때 쓴 것이다.

### SEC-2 상세

- **넘기는 이유**: 어느 안이든 ADR-044, 또는 E3의 "오류의 수를 자르지 않습니다"를 바꿔야 한다. A안은 API 계약까지 바뀌므로 프론트엔드의 리뷰가 필요하다(DEVELOPMENT.md 6.4절). 계약과 결정을 맡은 문서이므로 무인 처분이 고르지 않는다.
- **함께 정할 것**: 1차 SEC-2(Parquet 안쪽의 압축)도 같은 문제다. 둘 다 "푼 크기 상한이 메모리 상한을 대신하지 못한다". 리포트도 둘을 함께 정하라고 권했다. manifest의 모르는 키 100만 개가 `ignored_fields`를 키우는 경우(리포트 SEC-2 상세)도 같은 결정에 들어간다.

### BEH-1 상세

- **넘기는 이유**: 책 묶음의 규격은 텍스트팀과 합의해 확정한 계약이다(E3 "입력"). 계약을 바꾸는 일은 사람이 정한다. fix-1.md "새로 발견한 것"이 같은 어긋남을 적었다.
- **급한 정도**: E5(음악 묶음의 검증)가 AI_CONTRACT §5를 근거로 만들어지면 두 검사가 빠질 수 있다. 그래서 E5 전에 정해야 한다.
- **이번 처분과의 관계**: 이번 처분은 거부 조건을 새로 만들지 않았다. COR-1은 그래서 거부 대신 반올림을 골랐다(위의 COR-1 상세).

## 커밋

`7590284` RED(COR-1 · COR-2 · SEC-1 · ARC-1 · BEH-2) · `be9a7b4` 코드(같은 5건) · `920525b` 테스트 보강(TST-1 · TST-2 · TST-3 · TST-4 · TST-5) · `9411598` 주석과 docstring(ARC-2 · SEC-3)

사람이 정한 뒤(대화형 세션): `485a896` 문서(BEH-1 · SEC-2, ADR-050 · ADR-051)

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 138파일 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | 2061개 통과 (처분 전 2048개). 통합 테스트(testcontainers)도 돌았다 |

- **RED 확인**: RED 커밋에서 테스트 9개를 돌렸다. 새 테스트 8개와, 매개변수로 넓힌 기존 짧은 책 테스트의 1챕터 케이스다. 8개가 기대한 이유로 실패했고, 1개는 처음부터 초록이었다. 실패한 이유는 아래와 같다.
  - COR-2: 장면 줄의 오류에 벡터 파일의 오류 둘이 더해졌다(NUL, 서로게이트 각각).
  - SEC-1: 이름 1000개에 1,501,500번 견줬다.
  - ARC-1: components에 `HTTPValidationError`가 남았다.
  - BEH-2: 2챕터×2문단과 4챕터×1문단에서 종료 코드가 2였다.
  - COR-1: repository와 적재 경로가 실제 DB에서 `NumericValueOutOfRangeError: value out of range: underflow`를 냈다.
  - 처음부터 초록인 것: 짧은 책 테스트의 1챕터 케이스. 1차 BEH-4가 이미 고친 경우다.
- **돌연변이 반증**:
  - TST-1:
    - `_check_vector`의 "목록이 아님" 갈래를 지웠다. 두 테스트가 `TypeError: 'NoneType' object is not iterable`로 실패했다.
    - `_check_vector_file`이 None 행을 건너뛰게 했다. 두 테스트가 실패했다.
    - 헬퍼를 `null_vector`로 바꾼 뒤 둘 다 다시 확인했다.
  - TST-2: `_parse_vectors`가 `pa.OSFile`로, 또 `io.FileIO`로 `/tmp`에 썼다가 읽게 했다. TC-3.2.8의 두 테스트가 각각 실패했다(`['pyarrow.OSFile']` 등).
  - TST-3: `_missing_reason`을 1차 처분 전처럼 없는 이름마다 모든 항목을 훑게 되돌렸다. 503,511번(한도 5,000)으로 실패했다.
  - TST-4: 크기의 합을 최상위 항목만으로 세게 했다. 새 테스트가 실패했다.
  - TST-5: `dict.fromkeys`로 같은 오류를 줄이는 부분을 지웠다. 새 테스트가 실패했다.
  - 넣은 가짜는 모두 되돌렸다(매번 `git diff --stat app/`이 비어 있음).
- **실행으로 확인한 것**:
  - SEC-1: 리포트와 같은 입력(등록되지 않은 모델 n개, 저마다 읽지 못한 벡터 파일)을 고친 검증에 넣었다. n=8,000에서 0.021s, 16,000에서 0.056s, 32,000에서 0.088s였다. 리포트는 고치기 전을 0.9s, 3.3s, 13.4s로 쟀다. 견준 횟수는 n=1000에서 3,000번이다.
  - TST-3: 고친 어댑터에서 항목의 이름을 다루는 횟수는 n=250, 500, 1000에서 761, 1511, 3011번이었다.
  - SEC-3: 목차의 크기를 100바이트 작게 적으면 `BadZipFile: Bad CRC-32`가 났다. 크게 적으면 실제 크기(1260)만 풀려 `!=`가 잡았다. 주석은 이 결과대로 적었다.

## 새로 발견한 것

- 없음

<!-- disposition: fixed=13 rejected=1 needs-human=0 -->
