# 3-book-bundle 리뷰 처분 — 3차

> `review-3.md`의 결함 11건(critical 0 · major 0 · minor 11)에 대한 처분. 2026-12-01.
> 고친 것 6건, 기각 0건, 사람 판단 필요 5건. 사람 판단 5건은 2026-12-01에 사람이 정했다. COR-1·COR-3·BEH-3은 A안이라 대화형 세션이 고쳐 "고쳤다"로 옮겼다. SEC-1·SEC-2는 C안(받아들인 위험, ADR-051)이라 고치지 않았으므로 "기각했다"로 옮겼으며, 리포트의 진술은 맞다(아래 "사람이 정한 것"). 그래서 지금은 고친 것 9건, 기각 2건, 사람 판단 필요 0건이다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-2 | minor | 장면의 ID를 다 알 수 없어도(`complete`가 거짓) ID를 읽은 장면에 벡터가 없다는 것은 견준다. `complete`는 "없는 장면을 가리킨다"만 막는다. 재현: `tests/admin/test_validation_vectors.py`의 `test_unknown_scene_ids_skip_only_the_check_for_rows_of_missing_scenes`(NUL·서로게이트·숫자 ID 등 10개) | `4abc929` `f925d69` |
| COR-4 | minor | 예시 묶음 스크립트가 제목·저자·언어·챕터 제목·문장의 U+0000과 짝 없는 서로게이트를 위치와 코드 포인트로 알리고 종료 코드 2로 끝난다. 재현: `tests/infra/test_make_sample_bundles.py`의 `test_입력에_저장할_수_없는_글자가_있으면_…`(6개) | `4abc929` `f925d69` |
| SEC-3 | minor | `.dockerignore`의 "이미지에서 쓰지 않는 것"에 `samples`를 더했다. 재현: `tests/infra/test_dockerignore.py`의 `test_local_only_folders_are_excluded_from_build_context[samples]` | `4abc929` `f925d69` |
| TST-1 | minor | 세 계산량 테스트의 세는 이름이 해시·글자 꺼내기·`str()`·`__class__`를 포함한 모든 속성 접근까지 세고, 4배 입력에서 다룬 횟수가 6배 미만인지 단언한다(`tests/admin/test_validation.py`, `tests/adapters/test_bundle.py`) | `223d142` |
| TST-2 | minor | `test_labels_are_stored_as_32_bit_reals_even_when_they_round_to_zero`에 float32 경계(2^-150) 양쪽 값 ±7.0e-46 → 0, ±7.1e-46 → ±2^-149를 더했다 | `223d142` |
| ARC-2 | minor | ARCHITECTURE.md 6절 임베딩 영역의 이름표를 `**임베딩 모델의 허용 목록:**`으로 바꿨다 | `0a4be6b` |
| COR-1 | minor | (사람이 정한 뒤) 장면 ID는 UTF-8로 200바이트 이하다(AI_CONTRACT 4.3절·5절, ADR-050). 넘으면 그 줄의 오류이고, `_scene_ids`가 그 ID를 읽지 못한 ID로 쳐 벡터 파일의 오류가 따라 나오지 않는다. 재현: `tests/admin/test_validation.py`의 `test_scene_id_longer_than_200_bytes_is_one_error_on_that_line`(영문 201자, 한글 67자), `test_scene_id_of_200_bytes_is_accepted` | `485a896` `1b38632` `23c68af` |
| COR-3 | minor | (사람이 정한 뒤) 아직 main에 없는 리비전 `e4251c1bcbc8`과 모델의 CHECK를 `dim BETWEEN 1 AND 16000`(`ck_embedding_models_dim_range`)으로 바꾸고 ARCHITECTURE 6절에 적었다(ADR-050). 재현: `tests/books/test_models.py`의 `test_embedding_models_rejects_dim_that_pgvector_cannot_store`(16001 거부, 16000 등록, pgvector가 16000차원은 만들고 16001차원은 만들지 못함) | `485a896` `1b38632` `23c68af` |
| BEH-3 | minor | (사람이 정한 뒤) 어댑터가 manifest.json에 `/`가 든 파일 이름을 읽지 않고 그 파일의 오류로 둔다(AI_CONTRACT 2절·5절, ADR-050, TC-3.2.13). 재현: `tests/adapters/test_bundle.py`의 `test_file_name_with_a_folder_in_manifest_is_not_read`(`data/`, `./`, `/`) | `485a896` `1b38632` `23c68af` |

### COR-2 상세

- **바꾼 기존 테스트**: `test_unknown_scene_ids_skip_the_reference_checks`는 "다른 줄의 ID를 모르면, s3의 행을 빼도 벡터 파일의 오류가 없다"고 단언하고 있었다. 이것은 리포트가 결함으로 든 동작 그대로다. 그래서 이 테스트는 결함을 고정하던 테스트다.
  - 그대로 둔 것: 입력(ghost 행을 더하고 s3의 행을 뺌), 모든 케이스에서 ghost 행이 오류가 아니라는 것, 책이 없다는 것.
  - 바꾼 것: s3의 줄을 읽은 케이스 4개(id-missing, id-number, line-is-list, line-unread-by-adapter)의 기대에 s3의 벡터 누락 오류를 더했다. 벡터 파일의 오류는 모두 s3를 가리키고 ghost를 가리키지 않는다는 단언도 더했다.
  - 더한 것: 리포트의 재현인 저장할 수 없는 ID 케이스 3개(id-nul, 벡터 행도 같은 ID인 id-nul-in-both, id-surrogate).
  - 처음부터 초록인 케이스 3개(file-unread-by-adapter, file-name-unknown, no-scenes)는 ID를 읽은 장면이 없는 경우다. 고친 뒤에 오류를 지나치게 내지 않는지 지킨다.
- **2차 COR-2의 따라 나오는 오류는 다시 생기지 않는다**: `test_scene_id_that_cannot_be_stored_adds_no_vector_errors`와 `UNSTORABLE_CASES`의 scene-id 케이스가 그대로 초록이다. 저장할 수 없는 ID는 여전히 `known`에 들지 않기 때문이다.
- **`complete`를 둘로 나누지 않았다**: 리포트는 깃발을 둘로 나누자고 했다. "벡터가 없다"는 `known`의 장면에 대해서만 견주므로 두 번째 깃발이 판정할 것이 없다. 그래서 조건만 바꿨다. 이 판정을 끄는 조건은 하나만 남는다. 벡터 파일에 id를 읽을 수 없는 행이 있으면, 그 행이 그 장면의 벡터일 수 있으므로 견주지 않는다.

### COR-4 상세

- 책 ID는 거르지 않는다. 형식 검사가 이미 영소문자·숫자·하이픈만 받는다.
- 알리는 문장에 그 글자 자체는 적지 않는다. 짝 없는 서로게이트는 출력할 수 없고, U+0000은 보이지 않는다. 대신 백엔드의 reason과 같은 형식으로 위치와 코드 포인트를 적는다(예: `books[1].title: 3번째 글자(U+0000)는 백엔드가 저장할 수 없다.`).
- 새 거부 조건이 아니다. 이 스크립트의 일은 백엔드가 받는 묶음을 만드는 것이다(E3 S3.6). 그리고 거르는 글자는 백엔드가 이미 거부한다. 그 백엔드 규칙이 계약 문서에 없는 문제는 2차 BEH-1(사람 판단 대기)에 들어 있다.

### TST-1 상세

- **리포트와 다른 점**: 리포트는 `__hash__`·`__str__`·`__getitem__`을 세자고 했다. 그런데 Python 3.14에서 `PurePosixPath(이름).name`이 str 하위 클래스에 남기는 흔적은 `__class__` 읽기 하나뿐이다. pathlib이 이름을 C에서 나누기 때문이다(실측). 그래서 세 메서드만 세면 세 번째 돌연변이(`_missing_reason`을 pathlib으로)를 놓친다. 그 돌연변이는 기존 `CountingEntryName`도 놓쳤다. `__`로 시작하는 속성을 세지 않았기 때문이다. 그래서 `__getattribute__`가 모든 이름을 세게 했다.
- **단언을 약하게 하지 않았다**: `==` 횟수의 단언(`comparisons < len(names)`, `comparisons < 5 * count`)과 `uses < 10 * count`는 그대로 두었다. 새 횟수(`uses`)에는 비율(4배 입력에서 6배 미만)과 절대 상한(`_unique_names` 3n, `_missing_reason` 10n)을 더했다. `CountingEntryName`은 세는 대상이 늘었지만 기존 상한 10n 안에 있다(500개에 2,015번).
- **올바른 구현에서 센 횟수**: `_unique_names`는 n+1번(500 → 501, 2000 → 2001)이다. `_missing_reason` 경로는 약 4n+15번(250 → 1,015, 500 → 2,015, 1000 → 4,015)이다. 검증은 20n번(250 → 5,000, 1000 → 20,000)이다.

## 기각했다

| ID | 심각도 | 근거 |
|---|---|---|
| SEC-1 | minor | 리포트의 진술은 맞다. 사람이 C안(받아들인 위험으로 두고 실제로 문제가 생기면 고친다)으로 정해 고치지 않았다. ADR-051에 기록했다(`485a896`) |
| SEC-2 | minor | 리포트의 진술은 맞다. 사람이 C안으로 정해 고치지 않았다. ADR-051에 기록했다(`485a896`) |

## 사람 판단 필요

없음. 처분 세션이 넘긴 5건은 사람이 정해 COR-1·COR-3·BEH-3은 "고쳤다"로, SEC-1·SEC-2는 "기각했다"로 옮겼다.

## 사람이 정한 것

| ID | 정한 것 | 기록 |
|---|---|---|
| COR-1 | A: 장면 ID에 UTF-8 200바이트의 상한을 두고 그 줄의 오류로 낸다. 계약에는 짧게 한 줄만 적는다 | ADR-050 |
| COR-3 | A: 지금의 리비전에서 CHECK를 `dim BETWEEN 1 AND 16000`으로 고친다. 검증은 이미 manifest의 차원과 벡터의 값의 수를 등록된 차원과 견준다 | ADR-050 |
| SEC-1 | C: 받아들인 위험으로 두고, 운영에서 실제로 문제가 생기면 그때 고친다 | ADR-051 |
| SEC-2 | C: SEC-1과 같다 | ADR-051 |
| BEH-3 | A: `/`가 든 이름을 그 파일의 읽기 오류로 두고 5절에 더한다 | ADR-050 |

아래는 처분 세션이 사람에게 넘길 때 쓴 표와 상세다.

| ID | 심각도 | 무엇을 정해야 하는가 | 선택지 |
|---|---|---|---|
| COR-1 | minor | 장면 ID의 길이 상한. 검증은 길이를 보지 않는다. 그런데 `(book_version_id, external_id)` 유니크 btree 인덱스가 압축 뒤 약 2.7KB를 넘는 키를 받지 못해, 저장에서 위치 없는 500이 된다. 상한을 두면 계약에 없는 새 거부 조건이 생긴다 | A: AI_CONTRACT §4에 장면 ID의 바이트 길이 상한을 두고, 검증이 그 줄의 오류로 낸다 — 계약과 ADR이 바뀌고 텍스트팀에 알린다 / B: 인덱스를 `md5(external_id)` 같은 식으로 바꾼다 — ARCHITECTURE §6의 스키마와 마이그레이션이 바뀐다 / C: 받아들인 위험으로 적는다 |
| COR-3 | minor | `embedding_models.dim`의 상한. CHECK가 `dim > 0`뿐이다. 그래서 pgvector가 담지 못하는 16000 초과 차원의 모델을 SQL로 등록할 수 있고, 그 모델의 묶음은 검증을 통과한 뒤 저장에서 500이 된다. 고치려면 마이그레이션과 ARCHITECTURE §6의 제약이 바뀐다 | A: main에 없는 리비전 `e4251c1bcbc8`의 CHECK를 `dim BETWEEN 1 AND 16000`으로 고치고, 모델과 §6도 함께 고친다(리포트의 제안) — 그 리비전을 이미 적용한 로컬 DB는 다시 만들어야 한다 / B: 새 리비전으로 CHECK를 바꾼다 — 마이그레이션이 하나 늘어난다 / C: README의 모델 넣기 SQL에 상한을 적고, 받아들인 위험으로 둔다 |
| SEC-1 | minor | Parquet 꼬리 메타데이터의 상한. pyarrow는 파일을 열 때 모든 열과 행 그룹의 메타데이터를 해석하며, 그 단계는 어떤 상한에도 걸리지 않는다. 그래서 두 상한 안의 묶음 하나가 RSS를 1GB 넘게 올린다. 상한을 두면 열이나 행 그룹이 아주 많은 Parquet가 "읽을 수 없는 파일"이 된다. 이것은 새 거부 조건이다 | A: `pq.ParquetFile`에 `thrift_container_size_limit`·`thrift_string_size_limit`을 실제 묶음이 닿지 않을 값으로 건다 — 그 값과 규칙을 AI_CONTRACT·ADR에 적는다 / B: 파일 끝 8바이트에서 꼬리 길이를 읽고, 상한을 넘으면 그 파일의 오류로 둔다 — A와 같은 문서가 바뀐다 / C: 1차·2차 SEC-2와 함께 받아들인 위험으로 적는다 |
| SEC-2 | minor | JSON 파싱의 메모리 증폭. `json.loads`는 작은 컨테이너를 펼치며 바이트당 약 25배의 메모리를 쓴다. 그래서 manifest.json의 모르는 키 하나에 빈 객체 1,000만 개를 담은 39KB zip이 RSS를 900MB 넘게 올린다. 2차 SEC-2의 선택지 A·B(오류 목록이나 줄 단위 오류에 상한)로는 막히지 않는다 | A: manifest.json과 JSONL 한 줄의 길이에 상한을 둔다 — 새 설정값이나 계약이 생긴다 / B: 증폭률을 감안해 `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB`를 정한다 — CONFIGURATION이 바뀐다 / C: 받아들인 위험으로 적는다 |
| BEH-3 | minor | zip 안 폴더에 든 파일. manifest에 `data/sentences.jsonl`처럼 폴더를 포함한 이름을 적으면 그 파일을 그대로 읽어 적재한다. AI_CONTRACT §2는 "파일들은 zip의 최상위에 둡니다"라고 하지만, §5의 검사 목록에는 이 검사가 없다 | A: `/`가 든 이름을 그 파일의 읽기 오류로 두고 §5에 더한다 — 새 거부 조건이며, E5의 음악 묶음에도 적용된다 / B: §2의 문구와 `_extract`의 docstring을 "manifest에 적힌 이름 그대로 찾는다"로 맞춘다 |

### 넘긴 이유

- COR-1, SEC-2, BEH-3은 리포트가 "사람이 정한다"고 올렸다. 셋 다 계약 문서(AI_CONTRACT·CONFIGURATION)나 ADR을 바꿔야 고칠 수 있다.
- COR-3은 리포트가 수정안을 냈지만, 그 길이 이미 커밋된 마이그레이션과 ARCHITECTURE §6의 스키마 규격을 지난다. 무인 처분은 커밋된 마이그레이션을 고치지 않는다. 새 리비전이 맞는지도 사람이 정한다.
- SEC-1도 리포트가 수정안을 냈지만, 리포트 스스로 "새 거부 조건으로 볼지는 사람과 확인"이라고 적었다. 2차 처분이 COR-1에서 거부 대신 반올림을 고른 것과 같은 이유로, 이번 처분도 거부 조건을 새로 만들지 않았다. 다만 "다른 열은 읽지 않는다"는 주석은 어느 안을 고르든 사실과 다르다. 그래서 주석만 값에 한정해 고쳤다(`0a4be6b`).

### 함께 정할 묶음

- **메모리 상한**: 1차 SEC-2, 2차 SEC-2, 이번 SEC-1·SEC-2. 넷 다 "푼 크기 상한이 메모리 상한을 대신하지 못한다"는 문제다.
- **계약에 없는 거부 조건**: 2차 BEH-1, 이번 COR-1·BEH-3. SEC-1을 A나 B로 고르면 SEC-1도 여기에 든다.
- **급한 정도**: E5(음악 묶음의 적재)가 같은 어댑터와 AI_CONTRACT §5를 쓴다. 그래서 거부 조건 묶음은 E5 전에 정해야 한다. 1차 ARC-1(`chapters.content`의 모양)은 TC-3.6.6 전에 정해야 한다.

## 커밋

`4abc929` RED(COR-2 · COR-4 · SEC-3) · `f925d69` 코드(같은 3건) · `223d142` 테스트 보강(TST-1 · TST-2) · `0a4be6b` 문서와 주석(ARC-2 · SEC-1의 주석)

사람이 정한 뒤(대화형 세션): `485a896` 문서(COR-1 · COR-3 · BEH-3 · SEC-1 · SEC-2, ADR-050 · ADR-051) · `1b38632` RED(COR-1 · COR-3 · BEH-3) · `23c68af` 코드(같은 3건)

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 138파일 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | 2071개 통과 (처분 전 2061개). 통합 테스트(testcontainers)도 돌았다 |
| `scripts/compose-smoke.sh` | exit 0 — 다섯 가지 확인 통과(`.dockerignore`를 바꿨으므로 DEVELOPMENT.md 2절대로 돌렸다) |

- **RED 확인**: RED 커밋 `4abc929`에서 새 테스트와 바꾼 테스트 17개를 돌렸다. 14개가 기대한 이유로 실패했고, 3개는 처음부터 초록이었다. 실패한 이유는 아래와 같다.
  - COR-2(7개): 오류 목록에 s3의 벡터 누락 오류가 없었다(`Right contains one more item: ('scene_embeddings.muq-mulan.parquet', None)`).
  - COR-4: NUL 케이스 3개는 종료 코드 0으로 zip을 만들었다(`assert 0 == 2`). 서로게이트 케이스 3개는 `UnicodeEncodeError` traceback으로 끝났다(`scripts/make_sample_bundles.py:400`, `:464`).
  - SEC-3: `samples가 빌드 맥락에 들어간다`.
  - 처음부터 초록인 것: COR-2의 file-unread-by-adapter, file-name-unknown, no-scenes. ID를 읽은 장면이 없는 경우로, 지나치게 내지 않는지 지킨다.
- **돌연변이 반증**:
  - TST-2:
    - `_as_real`을 `0.0 if abs(value) < 3e-46 else value`로 바꿨다(리포트의 임의 문턱). s6(7.0e-46)에서 `NumericValueOutOfRangeError: value out of range: underflow`로 실패했다.
    - 문턱을 `1e-45`로 바꿨다. s7에서 `(0.0, 0.0) == (1.401…e-45, -1.401…e-45)`로 실패했다.
  - TST-1: 리포트의 돌연변이 넷을 넣었다. 넷 모두 실패했다.
    - M1 `_report_if_unread_silently`가 `{e.file for e in self._bundle.errors}`를 매번 만듦: 1,020,000 < 6×67,500에서 실패.
    - M2 `_check_files`의 `frozenset(models.named)`를 루프 안으로: 1,019,000 < 6×67,250에서 실패.
    - M3 `_missing_reason`을 `any(PurePosixPath(e).name == name for e in entries.by_name)`로: 254,015 < 10×500에서 실패.
    - M4 `_unique_names`를 `value not in set(found)`로: 2,003,001 < 3×2000에서 실패.
  - 넣은 가짜는 모두 되돌렸다(매번 `git diff --stat app/`이 비어 있음).
- **실행으로 확인한 것**:
  - TST-1: str 하위 클래스로 `PurePosixPath(e).name`, `{e}`, `e.rsplit()`이 부르는 것을 찍었다. 각각 `__class__` 읽기, `__hash__`, `rsplit` 속성 하나였다.
  - SEC-3: compose 스모크로 이미지 빌드와 다섯 가지 확인이 그대로 통과하는 것을 봤다. Dockerfile은 `pyproject.toml`·`uv.lock`·`.python-version`·`app`·`migrations`·`alembic.ini`만 복사한다.

## 새로 발견한 것

- 없음

## 사람이 정한 뒤의 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 |
| `pytest` | 2079개 통과 (고치기 전 2071개). 통합 테스트(testcontainers)도 돌았다 |

- RED 확인: 새 테스트 가운데 실패해야 할 것이 모두 기대한 이유로 실패했다. 폴더 이름(`data/`, `./`, `/`)의 파일이 오류 없이 읽혔고, 201바이트 장면 ID가 오류 없이 통과했으며, 16001차원 모델이 등록됐고 0차원의 위반 이름이 `ck_embedding_models_dim_positive`였다. 200바이트를 받는 테스트 2개는 지나치게 거부하지 않는지 지키는 것이라 처음부터 초록이다.
- 바뀐 기존 테스트 셋(셋째는 4차 리뷰 BEH-4가 찾은 누락이라 뒤에 더했다):
  - `test_manifest_naming_a_path_outside_reads_it_only_as_a_key_in_the_zip` → `test_manifest_naming_a_path_outside_never_reads_it`. `../outside.jsonl`을 zip 안에서 읽는다는 단언이 사람이 금지한 동작(BEH-3)이라, 두 이름이 모두 그 파일의 오류이고 읽은 값이 없다는 단언으로 바꿨다. 디스크의 파일을 열지 않는다는 단언(`file_calls == []`)은 그대로다.
  - `test_reads_files_under_the_names_written_in_manifest`가 자유로운 이름의 예로 `text/lines.jsonl`을 썼다. 예시만 `lines.jsonl`로 바꿨다. 이름이 정해져 있지 않다는 단언은 그대로다.
  - `tests/books/test_models.py`의 `test_embedding_models_rejects_zero_dim`: 0차원을 거부하는 제약의 이름을 `ck_embedding_models_dim_positive`에서 `ck_embedding_models_dim_range`로 바꿨다. 사람이 정한 CHECK(`dim BETWEEN 1 AND 16000`, COR-3)의 이름이다. 0차원을 거부하고 1차원을 받는다는 단언은 그대로다.
- 로컬에서 리비전 `e4251c1bcbc8`을 이미 적용한 개발 데이터베이스는 CHECK가 옛것으로 남는다. 다시 만들거나(`alembic downgrade 8bb879ed9e41` 뒤 `upgrade head`) 그대로 두어도 된다. 운영에는 아직 이 리비전이 없다.

<!-- disposition: fixed=9 rejected=2 needs-human=0 -->
