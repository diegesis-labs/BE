# Epic 3 코드 리뷰 — 2차

대상 `feat-3-book-bundle` · `main...HEAD` (70파일, +15078/-302) · 커밋 `5e108f8..43df992`. 이번 라운드에 새로 들어온 1차 처분은 `7dbc455..43df992`(17파일, +914/-64)이다.
리뷰 일시 2026-12-01 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus. diff가 1,000줄을 넘어 모델을 내리지 않았다. security는 zip 적재·관리자 관문·SQL을 건드려 opus로 올렸다. architecture는 `app/core/ports.py`·`app/core/errors.py`·`app/main.py`·`pyproject.toml`을 건드려 opus로 올렸다.
근거 문서: `docs/backlog/epic-3/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-041~049) · `docs/API.md` 4.9절 · `docs/AI_CONTRACT.md` 2·4·5·6절 · `docs/CONFIGURATION.md` 3.6절 · `phases/3-book-bundle/step*.md` · `phases/3-book-bundle/review/review-1.md` · `phases/3-book-bundle/review/fix-1.md`

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 2 | ✅ |
| security | 0 | 0 | 3 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 1 | 4 | ⚠️ |
| behavioral | 0 | 0 | 2 | ✅ |
| **합계** | **0** | **1** | **13** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: major 1건(TST-1)을 닫은 뒤에 닫을 수 있다. 다만 1차 처분이 사람에게 넘긴 3건(ARC-1, ARC-2의 422, SEC-2)이 아직 결정을 기다린다. 이번 라운드의 SEC-2와 BEH-1도 사람이 정해야 고칠 수 있다.

1차의 major 4건 가운데 SEC-1, COR-1, TST-2는 닫혔다. TST-1은 좁아졌지만 다 닫히지는 않았다(이번 TST-2, minor). 처분이 새로 연 경로 하나(검증에 닿는 null 벡터)에 테스트가 없다. 이것이 이번 라운드의 major다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 138파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 2048개 통과, 건너뜀 0, xfail 0 (75.14s). 통합 테스트(testcontainers)도 실제로 돌았다. 경고 1(starlette TestClient의 deprecation) |

orchestrator가 직접 재현한 것은 셋이다.

- **COR-1**: `create_app()`과 testcontainers DB에 valence가 `5e-324`, `1e-50`, `1e-46`인 묶음을 올렸다. 세 경우 모두 `500 INTERNAL_ERROR`였다(`asyncpg ... NumericValueOutOfRangeError: value out of range: underflow`). 행은 하나도 남지 않았다.
- **SEC-2**: `sentences.jsonl` 뒤에 JSON이 아닌 줄 30만 개를 붙였다(zip 10,664B). `BundleService.load`와 `error_response`를 거치자 최대 RSS가 104MB에서 411MB로 올랐고, 응답 본문은 30MB였다.
- **SEC-1**: 등록되지 않은 모델 8,000개를 적은 묶음(zip 70KB)에서 검증에 0.9s가 걸렸다. security agent는 16,000개에서 3.3s, 32,000개에서 13.4s를 쟀다. 이름 수가 두 배가 되면 시간은 네 배가 된다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `app/admin/validation.py:1224`, `app/admin/validation.py:1227`, `app/books/repository.py:186`, `app/books/repository.py:187`, `app/books/models.py:121` | AI_CONTRACT §2(라벨 규칙) | 0이 아닌 아주 작은 valence·arousal(절댓값이 약 7e-46 미만)은 검증을 통과한다. 그런데 REAL 컬럼으로 바꾸다가 0으로 떨어지면 PostgreSQL이 저장을 거부해 위치 없는 500이 된다(실측) | 검증에서 float32로 반올림한 값을 넘기거나, 0으로 떨어지는 0 아닌 값을 그 줄과 필드의 BUNDLE_INVALID로 거부한다 | |
| COR-2 | minor | `app/admin/validation.py:768`, `app/admin/validation.py:1014`, `app/admin/validation.py:928` | E3 S3.3 못 박을 것(따라 나오는 오류를 만들지 않음) | 장면 ID에 U+0000이나 서로게이트가 있으면 그 줄의 오류에 더해 벡터 파일에 "없는 장면"과 "벡터가 없음" 오류가 따라 나온다(실측: 오류 3개). fix-1.md COR-1 상세의 "따라 나오는 오류가 없다"와 어긋난다 | `_scene_ids`가 저장할 수 없는 글자가 든 ID를 문자열이 아닌 ID처럼 다룬다(`complete=False`) | |

#### COR-1 상세

- **원인**: `_optional_unit_interval`은 범위만 보고 float64 값을 그대로 넘긴다. `scenes.valence`·`arousal`은 REAL이며, float8을 float4로 바꿀 때 0이 아닌 값이 0이 되면 PostgreSQL은 underflow 오류를 낸다.
- **같은 계열이다**: 1차 COR-1(검증은 통과하는데 DB가 거부함)과 원인의 계열이 같고, 대상만 문자열에서 수로 바뀌었다. 트랜잭션은 되돌려지고 DB 오류에 값은 실리지 않는다.
- **심각도**: 실제 라벨링에서 이런 값이 나올 가능성이 낮아 minor로 둔다.
- **벡터는 해당하지 않는다**: correctness agent의 실측에서, 벡터의 subnormal 성분은 pgvector의 strtof가 0으로 받아 저장했다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | minor | `app/admin/validation.py:551`, `app/admin/validation.py:564`, `app/admin/validation.py:1002` | 없음(1차 SEC-4와 같은 성격) | `models.named`와 `models.unregistered`가 목록이어서 `in`이 선형으로 훑는다. 읽지 못한 벡터 파일마다 `bundle.errors` 전체를 훑는다. 그래서 수백 KB 묶음 하나로 검증 스레드가 수십 초 돈다(실측) | `named`와 `unregistered`를 set이나 dict로 두고, 읽기 오류가 있는 파일 이름의 집합은 `_BookChecker`를 만들 때 한 번만 모은다 | 1차 SEC-4 |
| SEC-2 | minor | `app/adapters/bundle.py:252`, `app/adapters/bundle.py:259`, `app/admin/service.py:129`, `app/admin/service.py:140`, `app/admin/validation.py:945` | ADR-045의 취지(푼 크기 상한으로 메모리 부족을 막음). ADR-044의 "오류 목록에 상한을 두지 않음"과 충돌 | 2바이트짜리 줄 하나가 오류 항목 하나가 된다. 그래서 푼 크기 상한 안에서도 수십 KB 묶음 하나가 최대 RSS를 GB 단위로 올리고 응답이 수백 MB가 된다(실측) | 사람이 정한다. ADR-044를 바꿔 오류 수나 응답 크기에 상한을 두고 잘린 사실과 전체 수를 알리거나, 파일마다 줄 단위 JSON 오류를 정한 수까지만 모은다 | 1차 SEC-2 |
| SEC-3 | minor | `app/adapters/bundle.py:191`, `app/adapters/bundle.py:192`, `app/adapters/bundle.py:199` | 없음 | 주석은 "1바이트 더 읽어 더 풀리면 목차가 크기를 작게 적은 것"이라고 하지만, zipfile이 목차의 크기에서 잘라 돌려주므로 그 판정은 일어나지 않는다. 메모리는 그 크기로 묶이고, 내용이 다르면 CRC가 잡는다 | 주석을 실제 동작(zipfile이 목차 크기로 자름, `!=`는 실제로 덜 풀린 경우를 잡음)에 맞게 고친다 | |

#### SEC-2 상세

- **실측**:
  - security agent: 줄 100만 개(푼 크기 2MB, zip 12KB)에서 최대 RSS가 105MB에서 1,146MB로 올랐고, 응답 본문은 102MB였다. 300만 줄(zip 16KB)에서는 RSS 2,037MB, 본문 308MB, 23s였다.
  - security agent: manifest에 모르는 키 100만 개를 넣은 묶음은 200으로 저장됐다. `ignored_fields`가 100만 개였고, RSS가 약 965MB 늘었다.
  - orchestrator: 30만 줄에서 +307MB를 재현했다.
- **운영에서의 의미**: 운영 인스턴스는 `--memory=512Mi`다. 그래서 수십 KB 묶음 하나로 메모리 부족이 되어 재시작될 수 있다(추정: 잰 값은 macOS의 최대 RSS다). 수십만 개를 넘는 오류 목록은 Cloud Run의 응답 크기 제한에도 걸려, 어차피 관리자에게 닿지 않는다(추정).
- **심각도를 minor로 둔 이유**: 효과의 규모는 1차 SEC-1(major)과 같다. 하지만 이 phase가 만든 방어(푼 크기 상한)를 우회하는 것이 아니라, 상한 안에서 결과가 불어나는 것이다. 이것은 1차 SEC-2(Parquet 안쪽의 압축, minor, 사람 판단 대기)와 같은 계열이다. 그리고 고치려면 ADR-044와 E3 "못 박을 것"의 "오류의 수를 자르지 않습니다"를 바꿔야 한다. 관리자만 발동할 수 있다는 점도 1차 판정과 같다.
- **함께 정할 것**: 1차 SEC-2와 이 항목은 둘 다 "푼 크기 상한이 메모리 상한을 대신하지 못한다"는 문제다. 사람이 함께 정하는 것이 좋다. 관리자가 실수로 올린 묶음 하나로 운영이 재시작되는 것을 major로 본다면, 둘을 함께 올려 잡는다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `app/core/errors.py:132`, `app/core/errors.py:135`, `app/core/errors.py:137` | API §1(프론트엔드는 OpenAPI로 타입을 만든다), 전례 Epic 0 ARC-2 | 처분이 `replaced`의 조건을 "422를 지웠다"에서 "400이 공통 형식을 가리킨다"로 바꿨다. 그래서 422를 지운 경로의 400이 다른 모델이고 공통 형식의 400이 없으면, 가리키는 곳 없는 `HTTPValidationError`·`ValidationError`가 문서에 남는다(실측, 스크래치 앱). 지금의 `create_app()` 문서에는 영향이 없다 | 깃발을 둘로 나눈다. 422를 지웠으면 FastAPI 스키마를 지우고, 공통 형식 400이 있으면 스키마를 넣는다. 이 경우를 `tests/core/test_errors.py`에서 단언한다 | 1차 ARC-2 |
| ARC-2 | minor | `app/admin/service.py:56` | 없음(코드의 설명과 동작의 어긋남) | `BundleLoadResult`의 docstring은 "ignored_fields와 normalized_embeddings는 검증이 돌려준 그대로"라고 한다. 처분 뒤에는 `_displayable`로 바꿔 담는다 | docstring을 "응답에 담을 수 있게 서로게이트를 바꾼 값"으로 고친다 | 1차 COR-2 |

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | major | `app/admin/validation.py:1063`, `app/admin/validation.py:922`, `tests/adapters/test_bundle.py:735`, `tests/admin/test_validation_vectors.py:203` | TC-3.3.5, AI_CONTRACT §5, DEVELOPMENT.md 반드시 지킬 규칙 5 | COR-3 처분으로 embedding이 null인 행이 검증까지 오게 됐다. 그런데 null을 검증에 넣는 테스트가 없다. 그래서 null 행을 건너뛰어 벡터 없는 장면을 받아들이거나 TypeError로 500이 되는 구현도 2048개 모두 초록이다(실측) | `VECTOR_FILE_CASES`에 `edit_vector("s2", lambda _: None)`을 더한다. null 행과 NaN 행이 함께 든 실제 Parquet를 어댑터에서 검증까지 흘려 s2와 s3의 오류 두 개를 단언한다 | 1차 COR-3 |
| TST-2 | minor | `tests/adapters/test_bundle.py:798`, `tests/adapters/test_bundle.py:876`, `app/adapters/bundle.py:275` | TC-3.2.8, E3 못 박을 것(디스크에 풀지 않음) | 금지 가짜가 막는 것은 `open`·`os.open`·`os.mkdir`·tempfile의 생성 함수뿐이다. 그래서 `io.FileIO`나 `pa.OSFile`로 임시 파일에 썼다가 지우는 구현이 여전히 초록이다(실측) | 금지 목록에 `io.FileIO`·`pa.OSFile`·`pa.output_stream`·`pa.memory_map`·`pyarrow.fs.LocalFileSystem`과 `os.remove`·`os.unlink`·`os.rmdir`·`shutil.rmtree`를 더한다 | 1차 TST-1 |
| TST-3 | minor | `app/adapters/bundle.py:208`, `tests/adapters/test_bundle.py:998` | DEVELOPMENT.md 4.1(RED를 먼저) | SEC-4 처분의 `_missing_reason` 변경에는 RED도 재현 테스트도 없다. 처분 전처럼 이름마다 모든 항목을 훑게 되돌려도 초록이다(실측). 있는 테스트는 private 도우미 `_unique_names`만 직접 부른다 | 폴더 안 항목 n개와 없는 이름 n개를 적은 zip을 `read()`로 읽고, 이름을 견주는 횟수가 n에 비례하는지 단언한다 | 1차 SEC-4 |
| TST-4 | minor | `app/adapters/bundle.py:84`, `tests/adapters/test_bundle.py:239`, `tests/adapters/test_bundle.py:256` | TC-3.2.3, ADR-045, E3 못 박을 것(푼 크기를 확인하기 전에 풀지 않음) | 상한을 보는 테스트의 묶음은 모두 최상위 파일이다. 그래서 크기의 합을 최상위 항목만으로 세는 구현도 초록이다. 그 구현에서는 manifest가 가리킨 폴더 안의 2MiB 항목이 상한 1MiB를 지나 메모리로 읽혔다(실측) | 폴더 안 항목 때문에 상한을 1바이트 넘는 케이스를 TC-3.2.3 옆에 더하고, file이 `""`인 오류와 open 0회를 단언한다 | |
| TST-5 | minor | `app/adapters/bundle.py:133`, `tests/adapters/test_bundle.py:971` | E3 S3.3 못 박을 것(따라 나오는 오류를 만들지 않음) | 어댑터가 같은 오류를 하나로 줄이는 분기(`dict.fromkeys(errors)`)에 테스트가 없다. 이 분기를 지워 같은 오류가 두 번 나와도 초록이다(실측) | `files.scenes`와 `files.embeddings`의 한 모델이 같은 없는 이름을 가리키는 묶음으로 오류가 하나인지 단언한다 | |

#### TST-1 상세

- **두 돌연변이의 결과(test-coverage agent가 따로 만든 worktree에서 실측)**:
  - `_check_vector`의 "목록이 아님" 갈래를 지우면 None에서 TypeError가 나 500이 된다.
  - 922줄 앞에서 None 행을 건너뛰면 `counts`에는 s2가 있으므로 "벡터가 없음"도 나오지 않는다. 그래서 s2에 벡터가 없는 책이 `errors=()`로 통과한다. 이대로 저장되면 장면 하나에 벡터가 없는 책이 적재된다. 이것은 AI_CONTRACT §5가 막는 일이다.
- **지금의 코드는 맞게 동작한다**: correctness agent가 null 행 변형 17가지를 실제 어댑터와 검증에 흘렸다. 예외는 0건이었고, null 행마다 장면 ID가 든 오류 하나가 됐다.
- **major로 둔 이유**: 문제는 테스트다. COR-3 재현 테스트(`test_row_whose_embedding_is_null_is_passed_through_as_none`)는 어댑터가 None을 넘기는지만 본다. 1차 COR-3이 요구한 결과(장면 ID가 든 오류 하나, 같은 파일의 다른 오류를 가리지 않음)는 어디에서도 단언하지 않는다. 이것은 1차 TST-2(major)와 같은 유형이다. 처분이 연 분기에 테스트가 없어서, 그 분기를 망가뜨려 422가 500이 되거나 벡터 없는 장면이 통과해도 초록이다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `app/adapters/bundle.py:44`, `app/adapters/bundle.py:184`, `app/admin/validation.py:33`, `app/admin/validation.py:107`, `docs/AI_CONTRACT.md:37`, `docs/AI_CONTRACT.md:43`, `docs/AI_CONTRACT.md:288` | AI_CONTRACT §2·§5, DEVELOPMENT.md 반드시 지킬 규칙 9(D-42), ADR-044·ADR-045 | 처분이 거부 조건 두 가지를 새로 만들었다. zip 항목의 압축 방식(STORED·DEFLATED만 받음)과 저장하는 문자열의 U+0000·짝 없는 서로게이트다. 그런데 AI_CONTRACT, API §4.9, ADR 어디에도 이 조건이 없다. 코드의 주석은 이 규칙이 담기지 않은 AI_CONTRACT 2절을 근거로 든다 | 사람이 정한다. AI_CONTRACT §2에 두 규칙을, §5에 그 검사를 더하고, 결정의 경위는 ADR 한 곳에만 남긴 뒤 텍스트팀에 알린다 | 1차 SEC-1, 1차 COR-1 |
| BEH-2 | minor | `scripts/make_sample_bundles.py:336`, `scripts/make_sample_bundles.py:540` | E3 S3.6 못 박을 것(장면이 없는 구간은 "책마다 하나 이상"), TC-3.6.6이 막힐 위험 | 모든 챕터의 첫 문단을 장면에서 뺀다. 그래서 챕터마다 문단이 1~2개인 책(2챕터×2문단, 4챕터×1문단)은 장면이 셋이 되지 않고 입력 전체가 만들어지지 않는다(실측). 실제 견본의 챕터 모양은 확인하지 못했다 (추정) | 문단 하나씩 묶어도 장면이 셋에 못 미치면 첫 챕터를 뺀 나머지 챕터의 첫 문단도 장면에 넣거나, 머지 전에 실제 `samples/books.json`으로 한 번 돌린다 | 1차 BEH-4 |

#### BEH-1 상세

- **문서를 grep한 결과**: `docs/`와 README에서 "deflate", "압축 방식", "U+0000", "서로게이트", "bzip", "STORED"는 0건이다. AI_CONTRACT §2의 "모든 글자는 UTF-8로 인코딩합니다"는 짝 없는 서로게이트를 간접적으로만 막는다. U+0000은 올바른 UTF-8이라 이 문장으로 막히지 않는다.
- **실제 도구로 만든 묶음(behavioral agent, 실제 reader와 service로 실측)**: 아래는 모두 200이었다. 그래서 텍스트팀이 기본 도구를 쓰면 새 조건에 걸리지 않는다.
  - Python `zipfile`의 기본값과 DEFLATED, `shutil.make_archive`
  - `zip` 명령(기본값, `-9`, `-0`), `ditto -c -k`와 Finder 압축과 같은 플래그
  - pandas `to_parquet`(float32, float64, zstd)
  - `json.dumps(ensure_ascii=True)`에 이모지를 넣은 경우
- **실제로 걸리는 경우**: bzip2·LZMA·Zstandard를 명시해 압축한 묶음, 그리고 PDF나 OCR에서 NUL이 섞인 본문이다.
- **사람이 정할 일인 이유**: 1차 처분 기록(fix-1.md "새로 발견한 것")이 이 어긋남을 스스로 적었지만, 계약 문서라서 고치지 않았다. 책 묶음의 규격은 텍스트팀과 합의해 확정한 것이다(E3 "입력"). 그래서 계약을 바꾸는 일은 사람이 정한다. 음악 묶음의 검증(E5)이 AI_CONTRACT §5를 근거로 만들어지면 이 두 검사를 빠뜨릴 수 있다. 그래서 E5 전에는 정해야 한다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 검증에 닿는 null 벡터 행에 테스트가 없음 | TST-1 | 검증 케이스 하나와, 어댑터부터 검증까지 흘리는 테스트 하나 |
| 2 | 아주 작은 valence·arousal이 500 | COR-1 | `_optional_unit_interval`에 float32 반올림이나 거부 몇 줄과 테스트 |
| 3 | 저장할 수 없는 장면 ID에 따라 나오는 벡터 오류 | COR-2 | `_scene_ids`에 조건 한 줄과 테스트 |
| 4 | 짧은 챕터가 여러 개인 책은 예시 묶음을 만들지 못함 | BEH-2 | `plan_scenes`의 마지막 단계 하나와 테스트. TC-3.6.6 전에 끝낸다 |
| 5 | 새 거부 조건이 계약 문서에 없음 | BEH-1 | 사람이 정한 뒤 AI_CONTRACT 두 줄씩과 ADR 하나 |
| 6 | 오류 목록이 메모리를 키움 | SEC-2 | 사람이 1차 SEC-2와 함께 정한다 |
| 7 | 모델 이름이 많을 때 검증의 이차 복잡도 | SEC-1 | 목록 둘을 set으로 바꾸고 집합 하나를 미리 모은다 |
| 8 | OpenAPI 고치기의 깃발 하나가 두 일을 맡음 | ARC-1 | 깃발 둘로 나누기와 테스트 하나 |
| 9 | `_missing_reason`, 폴더 안 항목의 크기, 같은 오류 줄이기, 디스크 금지 목록의 테스트 | TST-3, TST-4, TST-5, TST-2 | 테스트 각 하나 |
| 10 | 사실과 어긋난 docstring과 주석 | ARC-2, SEC-3 | 각 한두 줄 |

## 이전 라운드 대조

1차 결함 16건(fix-1.md: 고친 것 13, 사람 판단 필요 3)을 코드와 실행으로 대조했다.

| 1차 ID | 처분 | 2차 판정 | 근거 |
|---|---|---|---|
| SEC-1 | 고쳤다 | **닫힘** | `_extract`가 보는 `compress_type`은 목차의 값이다. CPython 3.14.7의 `ZipExtFile`도 같은 값으로 압축 해제기를 고르고, `ZipFile.open`은 로컬 헤더의 압축 방식을 읽지 않는다. 아래 경우 모두 최대 RSS가 63MB 그대로였다(security agent 실측). 같은 bzip2 zip을 처분 전 어댑터에 넣으면 1,030MB다.<br>· 목차는 DEFLATED이고 로컬은 bzip2·LZMA인 것<br>· Deflate64<br>· CRC까지 맞춘 512MiB deflate 폭탄 |
| COR-1 (SEC-3 포함) | 고쳤다 | **닫힘** | 문자열 값과 키 101곳에 NUL과 서로게이트를 넣어 303가지를 올렸다. 500은 0건, 로그에 남은 것도 0건이었다(security agent 실측). 글자 13종을 필드 10개에 넣어 지나치게 거부하는 경우도 없음을 확인했다(correctness agent 실측). 같은 계열이 수에서 다시 나왔다(이번 COR-1) |
| TST-1 | 고쳤다 | **미해결**(좁아짐) | `TemporaryDirectory`와 `open`으로 쓰는 구현은 이제 실패한다. `io.FileIO`와 `pa.OSFile`로 쓰는 구현은 여전히 초록이다 → 이번 TST-2 |
| TST-2 | 고쳤다 | **닫힘** | `if validation.errors:`로 바꾸면 service 테스트 2개와 통합 테스트 1개가 실패한다(실측) |
| COR-2 | 고쳤다 | **닫힘** | 422의 file·reason과 200의 file·field가 모두 `_displayable`을 거친다. 서로게이트가 든 키는 200이고 field가 `"x\\ud800"`이다(실측). docstring이 그대로 남은 것은 이번 ARC-2 |
| COR-3 | 고쳤다 | **닫힘**, 다만 새 경로에 테스트가 없음 | 동작은 맞다. null 행 변형 17가지에서 예외 0건이었다. 처분이 연 "None이 검증에 닿는 경로"에 테스트가 없다 → 이번 TST-1 |
| SEC-4 | 고쳤다 | **다르게 터짐** | 어댑터의 두 자리는 선형이 됐다(이름 32,000개에 0.06s). 같은 입력이 검증의 세 자리에서 여전히 이차로 는다 → 이번 SEC-1. `_missing_reason` 변경은 재현 테스트가 없다 → 이번 TST-3 |
| BEH-1 | 고쳤다 | **닫힘** | 받을 수 없는 종류나 버전에 읽기 오류가 함께 있는 네 경우가 모두 manifest.json의 오류 하나다(실측) |
| TST-3 | 고쳤다 | **닫힘** | 상한을 `2**62`로 두거나 비교를 `>=`로 바꾸면 통합 테스트가 실패한다(실측). 최상위 항목만 세는 구현은 다른 구멍이다 → 이번 TST-4 |
| TST-4 | 고쳤다 | **닫힘** | service를 `[:2000]`으로, 검증을 `[:1200]`으로 자르면 각각의 새 테스트가 실패한다(실측) |
| ARC-3 | 고쳤다 | **닫힘** | ARCHITECTURE.md 8절의 포트 표에 `BookStore` 행이 있고, `ports.py`의 Protocol 다섯 개가 모두 표에 있다 |
| ARC-4 | 고쳤다 | **닫힘** | TC-3.1.10·3.1.11이 "데이터베이스 세션"이다. diff가 docs/·README에 더한 줄에 단독 "세션"은 0건이다 |
| BEH-4 | 고쳤다 | **미해결**(부분) | 챕터가 하나인 4문단 책은 닫혔다. 짧은 챕터가 여러 개인 책은 여전히 입력 전체를 거부한다 → 이번 BEH-2 |
| ARC-1 | 사람 판단 필요 | **미해결**(사람 판단 대기) | 처분이 건드리지 않았고 더 나빠지지 않았다 |
| ARC-2 | 400은 고쳤고 422는 사람 판단 필요 | 400 **닫힘**, 422 **미해결**(사람 판단 대기) | 적재 경로에 400 → `ValidationErrorResponse`가 실렸다. 처분 전·후 문서의 차이는 그 400과 components의 두 스키마뿐이다(실측). 다만 고치는 과정에서 잠재 회귀가 생겼다 → 이번 ARC-1 |
| SEC-2 | 사람 판단 필요 | **미해결**(사람 판단 대기) | `to_pylist`로 펼치는 경로가 그대로이고 더 나빠지지 않았다. 같은 계열이 오류 목록에서 다시 나왔다 → 이번 SEC-2 |

처분 기록(fix-1.md)의 선언과 실제를 대조했다.

- **일치한다**:
  - 커밋 네 개의 내용
  - 테스트 이름 13개
  - COR-1의 매개변수 11개
  - "RED 27개 가운데 24개 실패". `59c4981` 트리에서 다시 돌렸고, 통과한 3개는 지나친 거부를 막는 테스트였다.
  - TST-4의 2300개·1500개
  - "2048 passed"
  - ARC-2의 "`create_app()` 문서에 400이 있는 경로가 없었다"
  - 지워지거나 약해진 단언은 없다.
- **사실이 아니다**:
  - COR-1 상세의 "장면 ID가 걸려도 따라 나오는 오류가 없다" → 이번 COR-2
  - BEH-4 상세의 "문단이 넷 이상인 책이면 묶음을 만든다". 챕터가 하나일 때만 참이다 → 이번 BEH-2
- **근거가 약하다**: BEH-4 상세의 "이미 충분히 긴 책의 zip은 바이트까지 그대로다(같은 테스트가 확인한다)". 코드로 보면 참이다. 장면이 셋 이상이면 처음 시도(문단 3개씩)에서 멈추기 때문이다. 하지만 그 테스트는 처분 전과 견주지 않고, 같은 코드에서 짧은 책이 있을 때와 없을 때만 견준다.

## 잘 된 것 (재검증 불필요)

- **SEC-1 처분은 우회되지 않는다**: 목차와 로컬 헤더의 압축 방식이 다른 zip, Deflate64, CRC까지 맞춘 deflate 폭탄, 목차 크기를 속인 512MiB 항목이 모두 오류 항목으로 끝났다. 최대 RSS는 63MB 그대로였다.
- **COR-1 처분은 빠짐없이 덮는다**: BookToStore가 DB에 넣는 문자열을 모두 덮고, JSONB의 키는 모두 상수다. 303가지 퍼징에서 500, 로그 누출, 저장소에 닿은 금지 글자가 모두 0건이었다. 짝이 맞는 BMP 밖 글자(이모지), U+FFFE, U+10FFFF는 받는다.
- **처분의 재현 테스트는 되돌리면 실패한다**: SEC-1(확인 지우기, `open` 뒤로 옮기기, bzip2만 막기), COR-1(정규식의 NUL과 서로게이트, 필드 11곳 각각), COR-2(detail과 ignored_fields), BEH-1(stopped 지우기와 유지), BEH-4(줄이기 지우기), ARC-2(400 지우기와 components 조건).
- **BEH-1 처분**: service는 검증의 `stopped` 깃발만 보고 `bundle_type`을 다시 보지 않는다. 그래서 step7 금지사항(검증 규칙을 service에 넣지 않음)을 지킨다.
- **OpenAPI**: 처분 전·후의 `create_app()` 문서는 적재 경로의 400과 components의 두 스키마만 다르다. `openapi()`를 두 번 불러도 결과가 같다.
- **의존 방향과 검사 후퇴**: admin service와 검증은 처분 뒤에도 `app.core.ports`, `app.core.errors`, 같은 폴더의 검증만 import한다. 새 `cast`는 `isinstance`로 좁힌 뒤의 하나뿐이고, `noqa`와 `type: ignore`는 0건이다.
- **실제 도구로 만든 정상 묶음은 새 조건에 걸리지 않는다**: zipfile, `zip`, `ditto`, Finder, pandas `to_parquet`, `ensure_ascii`로 만든 묶음이 모두 200이었다.
- **응답의 모양**: 200(bundle_type, book, ignored_fields, normalized_embeddings)과 422(code, message, detail, line_no는 없을 때 뺌)가 API §4.9의 예시와 같다(실측).
- **TDD 순서**: 처분의 RED(`59c4981`)가 코드(`4a66ad3`)보다 앞에 있다. 테스트만 보강한 `e2e56f5`는 DEVELOPMENT.md 4.1의 RED 대상이 아니다. 예외는 TST-3 하나다.
- **1차의 "잘 된 것"**: 트랜잭션 경계, 관리자 관문, 동시 적재, 커밋하지 않는 repository, 모델과 마이그레이션은 처분이 건드리지 않았다. 관문 경로에는 `responses=` 한 줄만 더해졌다.

## 이 리뷰가 판정하지 않은 것

- **범위 밖**: `testcase.md`의 "이 Epic에서 판정하지 않는 것"이다. 음악 묶음 적재(E5), 적재된 책의 조회(E4), `mentioned_tracks`의 실재, 캡션과 장면 분할의 품질, reason의 문구, 목록 안의 순서, Parquet의 여분 열, 적히지 않은 여분 파일, 빈 제목과 빈 캡션, 장편 적재의 시간과 메모리, 프론트엔드, 삭제·모델·dry_run API가 없는 것이 여기에 든다.
- **PR을 합친 뒤에 볼 것**: TC-3.6.6(manual)과 TC-3.6.7(measure)은 운영에서 사람이 확인한다. 이 phase에는 `MANUAL.md`가 없다.
- **사람 판단 대기라 다시 세지 않은 것**: 1차 처분의 ARC-1, ARC-2의 422, SEC-2는 fix-1.md의 `needs-human`으로 세어지고 있다. 그래서 이번 표에 다시 넣지 않았다.
- **측정 항목으로 넘긴 것**:
  - 목차에 상한 그대로(100MiB)를 적은 정직한 deflate 묶음은 zipfile이 바이트를 세 번 복사해 최대 RSS가 378MB였다(security agent 실측). 512Mi 인스턴스와 견주는 일은 TC-3.6.7이다.
  - 30MB zip에 목차 항목 59만 개를 넣으면 RSS가 360MB 늘었다. 업로드 상한에 묶여 있고, 정직한 100MB 묶음의 경로보다 작다.
- **결함이 아닌 돌연변이**:
  - `normalized_embeddings.file`에서 `_displayable`을 빼도 초록이다. 하지만 zipfile은 서로게이트 이름이 든 zip을 열지 못하므로, 실제 reader로는 닿을 수 없는 경로다.
  - 경계 비교 `<=`를 `<`로 바꾸는 돌연변이는 TC-3.3.8이 정확한 경계값을 요구하지 않는다.
  - `read(file_size+1)[:file_size]`는 원래 코드와 같다(SEC-3에서 주석만 다룬다).
- **문서 규칙의 대상이 아닌 것**: `phases/3-book-bundle/step3.md`의 단독 "세션"은 step 지시문이다. Epic 0·1의 step 파일에도 같은 표기가 있다.
- **확인하지 못한 것**: BEH-2의 실제 영향이다. 로컬에 견본 본문이 없고 `gh api`가 401이었다.
- **기각한 sub-agent 지적 0건** (근거 불일치 0 · 범위 밖 0 · 중복 0). sub-agent가 결함으로 올린 12건은 모두 인용된 코드에서 확인했다. ARC-2와 SEC-3은 sub-agent가 결함 목록 밖에 적어 둔 관찰("참고", "확인했고 문제 없는 것")을 orchestrator가 코드로 확인해 올린 것이다.

<!-- verdict: critical=0 major=1 minor=13 -->
