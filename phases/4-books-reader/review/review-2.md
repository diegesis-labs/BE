# Epic 4 코드 리뷰 — 2차

대상 `feat-4-books-reader` · `main...HEAD` (52파일, +11,539/-43; 그중 `app/` 11파일 +1,525/-15, `tests/` 18파일 +6,660/-17) · 커밋 `c873c8e..c138c8e`
리뷰 일시 2026-12-02 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-4/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-052~059) · `docs/API.md` 2절·3절·4.5·4.6·4.11 · `docs/AI_CONTRACT.md` 2절 · `phases/4-books-reader/step*.md` · `review-1.md` · `fix-1.md`

- **모델:** diff가 1,000줄을 넘으므로 어느 차원도 내리지 않았다. security는 본문을 내주는 경로와 SQL을, architecture는 `app/core/ports.py`와 `app/main.py`를 건드리므로 opus로 올렸다.
- **판정 대상에서 뺀 커밋:** 커밋 범위의 앞 두 개(`c873c8e`, `c30d630`)는 이미 origin/main에 합쳐진 PR #23의 것이다. 1차와 같은 이유로 판정 대상에서 뺐다.
- **리뷰 도중 들어온 커밋:** 다섯 차원은 `b3c07a2`에서 리뷰를 시작했다. 리뷰가 도는 동안 사람의 커밋 `c138c8e`가 들어왔다. 이 커밋은 `docs/API.md` 4.11절의 한 줄만 고친다(32비트 실수의 자릿수를 넘는 라벨이 어떻게 나오는지). orchestrator가 이 커밋을 대상에 넣었다. 실측을 `c138c8e`에서 다시 돌렸고, 그 문구에 걸리는 결함(behavioral의 BEH-1, correctness의 COR-1)은 새 문구에 맞춰 다시 판정했다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 1 | ✅ |
| test coverage | 0 | 0 | 4 | ✅ |
| behavioral | 0 | 0 | 0 | ✅ |
| **합계** | **0** | **0** | **6** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: 가능하다. 1차의 major(BEH-1)는 닫혔고, 남은 6건은 모두 minor다. 다만 `c138c8e`가 `docs/API.md`를 고쳤으므로, 이 브랜치의 PR은 프론트엔드 담당자에게 리뷰를 받아야 한다(DEVELOPMENT.md 6.3절·6.4절).

## 실측

`scripts/check.sh --all`을 HEAD `c138c8e`에서 돌렸고, 전체 1분 47초가 걸렸다. HARNESS_REVIEW로 Stop 훅을 건너뛰는 헤드리스 세션이다. 같은 명령을 `b3c07a2`에서도 돌렸고 결과가 같았다(2498 통과, 89.48s).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 (All checks passed) |
| `ruff format --check` | exit 0 — 161 files already formatted |
| `pyright` | exit 0 — 0 errors, 0 warnings, 0 informations |
| `pytest` | exit 0 — 2498개 통과, 건너뜀 0개, xfailed 0개, 경고 1개(Starlette의 httpx DeprecationWarning) (99.97s) |

통합 테스트는 testcontainers로 띄운 실제 PostgreSQL과 pgvector에서 돌았다. 돌연변이 실험은 모두 레포 복사본(`/tmp/claude-4br-review2/*/repo`)에서 했다. 원본 레포의 `git status --short`는 리뷰 전후 모두 비어 있다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `app/books/repository.py:697`, `app/books/repository.py:698`, `app/books/repository.py:701` | API §4.11(`c138c8e`의 "가장 짧은 십진 표기"), `_from_real` docstring | `_from_real`이 자릿수마다 가장 가까운 후보만 시험한다. 그래서 2^-96에서는 8자리 `1.2621775e-29`가 있는데도 9자리 `1.26217745e-29`를 낸다 | 자릿수마다 반대 방향의 후보(내림과 올림)도 시험하거나, 문서와 docstring의 "가장 짧은"을 좁힌다 | TST-1 |

#### COR-1 상세

- **확인한 방법:**
  - correctness 에이전트가 같은 알고리즘을 C로 옮겼다. 그리고 [0, 1]의 float32 1,065,353,217개를 전부 돌렸다. 부호는 서식에 영향이 없으므로 [-1, 1] 전체를 본 것과 같다.
  - 옮긴 C 코드가 Python 구현과 같은지는 표본 300,516개로 대조했고, 어긋난 것은 0개였다.
  - orchestrator가 Python에서 다시 확인했다. `_from_real(_as_real(2**-96))`는 `1.26217745e-29`이고, `struct.pack("f", 1.2621775e-29)`는 같은 float32 바이트다.
- **결과:**
  - 같은 float32로 돌아오지 않은 값은 0개다. BEH-1의 수정 자체는 맞다.
  - 더 짧은 표기를 놓친 값은 `0x0f800000`(2^-96) 하나뿐이다. 원인은 2의 거듭제곱에서 아래쪽 반올림 구간이 위쪽의 절반이라는 데 있다. 그래서 가장 가까운 8자리 후보는 구간 밖에 떨어지고, 반대쪽 후보는 시험하지 않는다.
- **심각도를 minor로 둔 이유:** 라벨 값이 1e-29 크기일 일은 사실상 없다. 다만 리뷰 도중 `c138c8e`가 API.md 4.11에 "가장 짧은 십진 표기로 나온다"를 적었으므로, 이제는 코드 docstring만이 아니라 계약 문구와도 어긋난다.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `tests/admin/test_books_router_integration.py:33`, `tests/admin/test_books_router_integration.py:34`, `tests/books/test_repository_inspector.py:44`, `tests/books/test_repository_inspector.py:444`, `tests/books/test_repository_reader.py:532`, `tests/admin/test_books_router.py:37`, `tests/admin/test_books_router.py:38` | DEVELOPMENT.md 4.2절("여러 테스트가 함께 쓰는 도우미는 `tests/support/`에 두고, 그 도우미의 테스트도 같은 폴더에") | 여러 테스트가 함께 쓰는 도우미(`with_reversed_scene_ids`, `locks_rows`, `store_book`, `full_inspector` 등)가 테스트 모듈 안에 있고, 다른 폴더의 테스트가 그 모듈을 import한다 | 책 변형 도우미는 `tests/support/books.py`로, 질의 문장 검출기와 그 검출기 테스트는 `tests/support/`로 옮긴다 | |

#### ARC-1 상세

- **처분 전과 처분 뒤:**
  - 처분이 새로 만든 `with_reversed_scene_ids`(`tests/books/test_repository_inspector.py:444`)를 `tests/admin/`의 통합 테스트가 폴더를 건너 가져온다.
  - 처분 전에도 이 phase는 같은 방식을 썼다. `store_book`, `full_inspector`, `sample_chapter`, `sample_version`, `imported_modules`, `recorded_statements`, `recorded_commits`를 다른 테스트 모듈에서 가져온다. 1차가 놓친 자리다.
- **이 phase가 규칙을 알고 있었다는 근거:** 같은 phase가 `tests/support/books.py`를 "독자용과 관리자용 책 조회의 테스트가 함께 쓰는 도우미"로 이미 만들었다.
- **main의 전례:** 비슷한 교차 import가 main에도 있다(`tests/infra/test_make_sample_bundles.py:50`, `tests/admin/test_validation_vectors.py:29`). 그래서 minor로 두었다. 기존의 교차 import까지 함께 정리할지는 사람이 정한다.
- **실행에 주는 영향:** test-coverage가 실측했다. 단독 실행과 전체 실행에서 수집 수가 같고(admin 통합 22개, inspector 30개), 실행 순서를 바꿔도, `--import-mode=importlib`으로 돌려도 문제가 없다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/books/test_repository_inspector.py:590`, `tests/books/test_repository_inspector.py:600`, `tests/admin/test_books_router_integration.py:507`, `app/books/repository.py:686` | API §4.11, TC-4.4.7, TC-4.5.8 | BEH-1의 재현 테스트가 쓰는 값이 모두 유효 숫자 3자리 이하라서, `_from_real`을 `round(value, 3)`이나 `float(f"{value:.7g}")`로 바꿔도 초록이다 | 4~9자리가 필요한 값(`0.1234`, `0.1234567`, `0.12345679`, `0.99999994`)을 더하고, `_from_real`을 직접 부르는 고정 시드 단위 테스트로 같은 float32로 돌아오는지와 가장 짧은 표기인지를 단언한다 | COR-1 |
| TST-2 | minor | `app/books/repository.py:321`, `tests/books/test_repository_inspector.py:174`, `tests/admin/test_books_router_integration.py:235` | ADR-054("관리자의 책 목록도 같습니다"), API §4.11, TC-4.4.1, TC-4.5.3 | 관리자 목록 테스트는 `created_at`이 서로 다른 두 권만 저장한다. 그래서 `inspect_books`의 `ORDER BY`를 통째로 지워도, 같은 시각일 때의 id 순서나 `COLLATE "C"`를 빼도 초록이다 | TC-4.2.3의 세 경우(b-book/a-book, ab/a-c, 여섯 권)를 `inspect_books`에도 돌린다 | |
| TST-3 | minor | `tests/books/test_repository_inspector.py:766`, `tests/books/test_repository_inspector.py:794`, `tests/books/test_repository_inspector.py:872` | E4 못 박을 것(벡터 값을 읽어 오지 않음), ADR-053, TC-4.4.10, step5.md 반증 조건 | 넓힌 정규식도 `scene_embeddings[_N].embedding`이라는 글자만 찾는다. 그래서 이름을 준 별칭(`aliased(..., name="vec")`)이나 따옴표 친 식별자로 벡터를 읽으면 초록이다 | FROM 절에서 `scene_embeddings`의 별칭을 모아 그 별칭의 `.embedding`도 찾거나, 결과 컬럼의 타입에 vector가 없는지 본다. 그리고 이름 준 별칭을 검출기 테스트에 더한다 | |
| TST-4 | minor | `tests/books/test_router.py:314`, `tests/admin/test_books_router.py:395`, `app/books/repository.py:266`, `app/books/repository.py:472` | E4 못 박을 것(본문과 캡션을 로그에 남기지 않음) | caplog 단언이 가짜 service를 낀 경로 단위 테스트와 service 단위 테스트에만 있다. 그래서 본문과 캡션을 실제로 읽는 repository가 그것을 로그에 남겨도 초록이다 | 두 통합 테스트 파일의 200 챕터 응답에 caplog(DEBUG) 단언을 더해 router, service, repository를 한 번에 덮는다 | |

#### test coverage 상세

네 건 모두 test-coverage 에이전트가 레포 복사본에서 구현을 망가뜨려 초록인 것을 실측했다. TST-2는 orchestrator가 같은 복사본에서 다시 확인했다(`inspect_books`의 `ORDER BY` 삭제 → TC-4.4.1과 관리자 목록 경로 테스트 4개 통과).

| ID | 망가뜨린 방법 | 초록이었던 테스트 |
|---|---|---|
| TST-1 | `_from_real`을 `round(value, 3)`, `float(f"{value:.3g}")`, `float(f"{value:.6g}")`, `round(value, 6)`, `float(f"{value:.7g}")`로 바꿈 | 다섯 경우 모두 `tests/books`·`tests/admin` 625개. `round(value, 3)`은 전체 2498개도 초록 |
| TST-2 | `inspect_books`의 `.order_by(*_FIRST_LOADED_ORDER)` 삭제 / `created_at`만 남김 / `COLLATE "C"`를 뺌 | 세 경우 모두 625개(삭제는 5회 반복해도 초록) |
| TST-3 | `inspect_chapter`에 `aliased(SceneEmbeddingModel, name="v")`의 `count(v.embedding)` 부질의를 넣음 / `name="vec"` 엔티티로 벡터를 통째로 읽는 셋째 질의를 넣음 | 두 경우 모두 625개 |
| TST-4 | 저장소의 `get_chapter`에 `row.content`를, `inspect_chapter`에 캡션과 본문을 WARNING으로 남기는 줄을 넣음 | 두 경우 모두 `tests`의 2405개 |

- **TST-1이 막지 못하는 틀린 출력의 예:** 이 틀린 구현들은 모두 저장된 float32로 돌아오지 않는 값을 낸다.
  - `0.1234`가 `round3`과 `.3g`에서 `0.123`이 된다.
  - `0.1234567`이 `.6g`와 `round6`에서 `0.123457`이 된다.
  - `0.12345679`가 `.7g`에서 `0.1234568`이 된다.
  - [-1, 1]의 무작위 float32 10만 개 가운데 정답과 다른 비율은 `.7g`가 55.8%, `round6`이 96%다.
  - fix-1.md가 적은 "무작위 200,000개에서 0건"은 처분 세션이 한 번 돌린 것이고, 커밋된 테스트가 아니다.
- **TST-2의 대조군:** 같은 세 돌연변이를 독자용 `list_books`에 넣으면 TC-4.2.3이 빨개진다. 그리고 TC-4.2.3과 같은 모양의 책들을 `inspect_books`에 돌리면 세 돌연변이가 모두 빨갛다.
- **심각도를 minor로 둔 이유:** 1차의 TST-1~6과 같은 판단이다. 지금의 구현은 네 자리 모두 올바르게 동작한다.
  - `_from_real`: [-1, 1]의 float32 전수 검사에서 왕복 실패가 0개다(COR-1 상세).
  - `inspect_books`: `ORDER BY`가 있다.
  - 벡터와 로그: 코드에 벡터를 읽는 문장이나 logger 호출이 없다.
  - 그래서 이것은 "요구가 안 지켜지는데 초록"이 아니라, 앞으로 생길 수 있는 퇴행을 막지 못하는 빈틈이다.

### behavioral

결함 없음. behavioral 에이전트가 올린 BEH-1은 리뷰 도중 `c138c8e`가 닫았다. 근거는 "이 리뷰가 판정하지 않은 것"에 적었다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 1차 major(BEH-1)의 재현 테스트가 유효 숫자 3자리 이하의 값만 써서 단순한 반올림 구현도 초록이다 | TST-1 | `INEXACT_LABELS`에 값 넷을 더하고, `_from_real`의 고정 시드 단위 테스트 하나 (수십 줄) |
| 2 | 벡터 컬럼 검출이 이름 준 별칭과 따옴표 친 식별자를 놓친다 | TST-3 | 검출 로직 수정과 검출기 테스트 몇 경우 |
| 3 | 본문과 캡션을 로그에 남기지 않는다는 단언이 repository 층을 지나지 않는다 | TST-4 | 통합 테스트 두 곳에 caplog 단언 |
| 4 | 관리자 목록의 순서를 테스트가 지키지 못한다 | TST-2 | TC-4.2.3의 parametrize를 `inspect_books`에 재사용 |
| 5 | `_from_real`이 2^-96에서 가장 짧은 표기를 놓친다 | COR-1 | 루프에 반대 방향 후보를 더하는 몇 줄. 1번의 단위 테스트에 2^-96을 넣으면 함께 지켜진다 |
| 6 | 여러 테스트가 함께 쓰는 도우미가 `tests/support/` 밖에 있다 | ARC-1 | 도우미 이동과 import 수정. 기존 교차 import까지 정리할지는 사람이 정한다 |

## 이전 라운드 대조

1차 결함 10건과 처분(`fix-1.md`)의 주장을 코드와 실측으로 대조했다.

| 1차 ID | 1차 심각도 | 결과 | 근거 |
|---|---|---|---|
| BEH-1 | major | 닫힘 | 세 차원이 따로 실측했다(아래 목록). 남은 빈틈은 TST-1(재현 테스트의 반증력)과 COR-1(2^-96 하나) |
| SEC-1 | minor | 닫힘 | security가 실제 진입점(`python -m app`, INFO)으로 띄운 서버의 접근 로그를 확인했다. 쿼리는 떼고 경로의 책 ID는 남는다. 이것이 두 라우터 docstring의 새 문구(`app/books/router.py:29`, `app/admin/books_router.py:28`)와 맞는다. `%0A`는 인코딩된 채 남아 로그 줄을 꾸며 넣을 수 없다. E3:112, E4:97과도 모순이 없다 |
| ARC-1 | minor | 닫힘 | `docs/DEVELOPMENT.md:134` 행이 `app/core/database.py` 행과 같은 형식이다. ADR-058·059로는 링크만 하고, 테스트 순서 규칙만 담아 D-20에 걸리지 않는다. `tests/core/test_schemas.py`가 있어서 가드와도 모순이 없다 |
| ARC-2 | minor | 닫힘 | 다음이 모두 일치한다: `E4-books-reader.md:94`, ADR-056("적재 경로와 조회 경로의 이 의존성뿐"), TC-4.5.12, 실제 import(`app/admin/router.py:50`, `app/admin/books_router.py:50`) |
| TST-1 | minor | 닫힘 | 장면 정렬을 `external_id.collate("C")`만으로 바꾸면 새 테스트 2개가 빨갛다 |
| TST-2 | minor | 닫힘 | `get_book`의 `ORDER BY`를 지우면 새 테스트가 빨갛다(5회 반복) |
| TST-3 | minor | 닫힘 | `FOR NO KEY UPDATE`와 `FOR KEY SHARE`를 넣은 세 돌연변이가 모두 `assert not any(locks_rows(...))`에서 빨갛다 |
| TST-4 | minor | 다르게 터짐 | 1차의 돌연변이(기본 별칭 `scene_embeddings_1`)는 이제 빨갛다. 그러나 이름 준 별칭은 초록이다 → TST-3 |
| TST-5 | minor | 다르게 터짐 | 경로 층의 돌연변이 둘은 각각 빨갛다. 그러나 본문을 실제로 읽는 repository 층은 단언이 지나지 않는다 → TST-4 |
| TST-6 | minor | 닫힘 | 독자용 `get_chapter`에 `scenes.caption` 부질의를 넣으면 빨갛다. 이름 준 별칭(`aliased(SceneModel, name="sc")`)도 FROM 절에 테이블 이름이 남아 잡힌다 |

BEH-1을 세 차원이 따로 실측한 내용:

- **behavioral:**
  - `scripts/make_sample_bundles.py`로 장면 13개짜리 묶음을 만들어 적재 경로(`POST /api/admin/bundles`)로 올렸다. 그 뒤 관리자 챕터 경로를 불렀다.
  - `LABELS` 세 쌍과 tags, gems, null 라벨, 언급된 곡이 묶음의 `scenes.jsonl`과 모두 같았다(불일치 0). JSON 원문도 `"valence":-0.6,"arousal":-0.35`였다.
  - AI_CONTRACT.md 4.3절의 예시 값도 적재 경로를 거쳐 그대로 나왔다.
- **correctness:** [-1, 1]의 float32를 전수 검사해 왕복 실패가 0개였다. 소수 6자리 이하의 십진수 2,000,001개도 모두 적은 그대로 나왔다.
- **test-coverage:** RED 커밋 `d6b4941`을 체크아웃해 돌리면 재현 테스트 5개가 모두 빨갛고(`-0.600000023…` 등), HEAD에서는 초록이다.

처분 기록의 다른 주장도 확인했다.

- **MANUAL A5의 라벨 값:** `scene_0002`는 `LABELS[0]`, `scene_0005`는 `LABELS[1]`이다. behavioral이 `_scene_line`(`scripts/make_sample_bundles.py:437-450`)의 생성 로직과 실측 묶음으로 확인했다.
- **TC-4.4.7과 TC-4.5.8의 고친 문구:** 실제 테스트의 단언과 같다.
- **처분 커밋의 구성:** `d6b4941`은 테스트만, `3ae1614`는 `app/books/repository.py`만 고쳤다. 처분이 테스트에서 지운 단언은 `FOR UPDATE`와 `FOR SHARE` 두 줄뿐이고, 둘 다 `locks_rows`로 강화됐다.

처분 기록이 "새로 발견한 것"으로 남긴 두 가지는 다음과 같다.

- **`inspect_version`의 `.order_by(ChapterModel.chapter_no)`(`app/books/repository.py:429`):** 결함으로 올리지 않았다.
  - 지워도 초록인 것은 사실이다.
  - 그러나 test-coverage가 챕터를 역순(3개)이나 무작위 순서(40개)로 저장해 봐도 초록이었다. PostgreSQL이 `GROUP BY (book_version_id, chapter_no)`를 정렬 집계로 처리해 번호순으로 내기 때문이다.
  - 그래서 지금의 플래너에서는 테스트로 가를 수 없는 동치 돌연변이에 가깝다. 코드에는 `ORDER BY`가 있다.
- **float32의 자릿수를 넘는 라벨:** 리뷰 도중 `c138c8e`가 API.md 4.11에 그 표기를 적어 닫혔다. 아래 "이 리뷰가 판정하지 않은 것"의 BEH-1 항목에 적었다.

## 잘 된 것 (재검증 불필요)

- **`_from_real`(correctness 실측):**
  - [-1, 1]의 float32 전수에서 같은 float32로 돌아온다.
  - `-0.0`은 부호를 유지하고, `±1.0`, 서브노멀, `None`이 맞게 나온다.
  - 지수 표기가 나와도 pydantic JSON에 숫자로 나간다.
  - 묶음 경로로는 [-1, 1] 밖의 값, NaN, 무한대가 들어오지 못한다(`app/admin/validation.py:1281`, `app/adapters/bundle.py:243`).
  - REAL을 읽는 경로는 `inspect_chapter` 하나이고, 그 경로는 `require_admin` 뒤에만 있다.
- **처분이 바꾼 `app/`:**
  - `_REAL_ROUND_TRIP_DIGITS`, `_from_real`, `inspect_chapter`의 두 줄, 두 라우터의 docstring뿐이다.
  - 저장(`_as_real`, `save_book_version`)과 독자용 읽기는 바뀌지 않았다.
  - `_from_real`이 repository 층에 있는 것이 ARCHITECTURE 8절에 맞는다. 64비트로 넓히는 것은 저장 기술의 세부이기 때문이다.
- **관문(security 실측):**
  - 새 일곱 경로 가운데 독자용 셋은 `require_user`, 관리자용 넷은 `require_admin`이다.
  - 관문 없이 열린 경로는 health, google login, callback, logout 넷뿐이다.
  - `require_user`는 요청마다 허용 목록의 행에서 역할을 읽는다.
  - 처분 뒤에도 관련 단위 테스트 54개가 통과한다.
- **본문이 새는 옆길:**
  - 400의 `detail`은 입력값을 싣지 않고, 404에는 `detail`이 없다.
  - 응답 스키마에 `examples`, `extra="allow"`가 없다.
  - 엔진은 `hide_parameters=True`다.
  - 새 테스트, MANUAL, testcase.md, Postman 컬렉션에 비밀값이나 운영 주소가 없다.
- **OpenAPI(architecture 재실측):**
  - 경로는 7개다. 400은 번호를 받는 세 경로에만, 404는 목록을 뺀 다섯 경로에만 있다.
  - 422는 `POST /api/admin/bundles`에만 있다.
  - `HTTPValidationError`와 `app__`로 시작하는 스키마 이름이 없다.
  - 두 챕터 응답의 `paragraphs`가 같은 `Paragraph` 스키마를 가리킨다.
- **예시 묶음을 적재 경로로 올린 뒤의 일곱 응답(behavioral 실측):** API §4.5·4.6·4.11의 예시와 같은 모양이다.
  - `author: null`과 `last_position: null`이 빠지지 않는다.
  - 버전 요약의 수와 `embedding_models`가 묶음과 맞는다.
  - 시각은 초 단위이고 `Z`로 끝난다.
- **의존 방향(HEAD에서 다시 확인):**
  - 두 service는 `app.core`만 import한다.
  - `app/admin/`에서 `app.books`를 import하는 것은 `router.py`와 `books_router.py`의 `app.books.repository`뿐이다.
  - 새 의존성, `type: ignore`, `noqa`가 없다.
  - 설정값이 바뀌지 않았다.
- **문서 규칙(D-42, D-43):**
  - 처분이 고친 `testcase.md`, `MANUAL.md`, `dimensions.md`는 변경 경위를 적지 않았다.
  - ADR.md와 DECISIONS.md에는 아무것도 더하지 않았다.
  - `c138c8e`가 고친 API.md 4.11의 문장도 지금의 동작만 적는다.
- **검출기의 변형 내성(test-coverage 실측):**
  - `locks_rows`는 `FOR UPDATE OF … NOWAIT`, 여러 공백, 줄바꿈, 소문자를 잡는다.
  - `reads_scenes`는 따옴표 친 `"scenes"`, `public.scenes`, 이름 준 별칭을 잡는다.
  - 다른 정렬 질의의 돌연변이는 모두 빨갛다. 대상은 `inspect_book`의 버전 순서, `list_books`, `inspect_chapter`의 모델 이름 순서, `inspect_version`의 모델 순서, 장면 순서다.

## 이 리뷰가 판정하지 않은 것

- **`testcase.md`의 "이 Epic에서 판정하지 않는 것" 전부:**
  - `last_position`이 언제나 `null`인 것
  - 독자에게 장면과 옛 버전이 없는 것
  - 페이지네이션
  - 옛 버전의 책 정보가 최신 값인 것
  - SQL로만 만들 수 있는 상태의 책(1차가 참고로 남긴 `inspect_version`의 빈 `max()`, `inspect_books`의 NULL)
  - 문구, 캐시, 조회 시간
- **사람이 확인할 항목:** `MANUAL.md`의 TC-4.3.10, TC-4.5.15(R1~R13, A1~A16, G1~G10)와, 합친 뒤에 확인하는 TC-4.5.14다. 처분이 A5에 적은 라벨 값(`-0.6`, `-0.35`)은 자동 테스트가 이미 단언하므로, 사람에게 새로 떠넘긴 항목은 없다.
- **behavioral BEH-1(리뷰 중 닫힘):** API §4.11("묶음에 적은 값"), AI_CONTRACT §2(자릿수 제한 없음), ARCHITECTURE §6(REAL)이 서로 맞지 않는다는 지적이었다.
  - **에이전트가 실측한 것(`b3c07a2`):** `0.123456789` → `0.12345679`, `0.30000001192092896` → `0.3`, `-0.6000000238418579` → `-0.6`. 앞의 두 값 형식은 numpy float32를 `float()`로 바꿔 JSON에 쓰면 나오는 표기다.
  - **`c138c8e`가 닫은 것:** 리뷰 도중 `c138c8e`가 API.md 4.11에 "32비트 실수가 담는 자릿수보다 길게 적은 값은 그 32비트 실수가 되는 가장 짧은 십진 표기로 나온다"를 적었다. 위 실측값은 모두 이 문장대로 나온다.
  - **남은 것:** float32가 0으로 내리는 크기(|v| < 약 7e-46)의 값과 COR-1의 2^-96뿐이다. 앞의 것은 Epic 3의 `_as_real`이 정한 저장 동작이고, 라벨로 나올 일이 없어 올리지 않았다.
  - **절차:** 이 문장은 계약을 바꾸는 것이므로 PR에서 프론트엔드 담당자의 리뷰가 필요하다(DEVELOPMENT.md 6.3절·6.4절).
- **architecture ARC-2(근거 불일치로 기각):** "라벨을 묶음에 적은 값으로 돌려준다는 약속이 포트 `InspectedScene`(`app/core/ports.py:499`)의 docstring에 없다"는 지적이었다(에이전트가 추정으로 표시).
  - 포트 docstring에 저장소의 모든 성질을 적으라는 문서 규칙은 없다. 그 약속은 계약(API.md 4.11)과 구현(`_from_real`)에 있다.
  - 다만 평가 자료 내보내기(API.md 4.10의 `scene_valence`, `scene_arousal`)를 만드는 Epic이 같은 REAL 컬럼을 읽을 때, 이 약속을 포트에 적고 `_from_real`을 함께 쓰는 것이 좋다.
- **참고로 남긴 것 (결함으로 올리지 않음):**
  - `scripts/hooks/tdd-guard.sh:104-105`의 주석("schemas.py … 판정은 service.py에 둬라")은 ADR-058과 DEVELOPMENT.md 4.2절의 새 행과 반대로 말한다. 무인 처분이 고치지 않는 가드 파일이므로 사람이 가드를 손볼 때 함께 고친다.
  - `phases/4-books-reader/step3.md:82`와 `step6.md:92`의 "책 ID를 로그에 남기지 않는다"는 닫힌 step이라 남아 있다. 그 step이 만든 코드에는 logger 호출이 없어 금지사항을 어기지 않는다.
  - `_MODEL_NAME_ORDER`에서 `collate("C")`를 지워도 초록이다. API §4.11은 "이름의 오름차순"만 정했고 코드 포인트 순서를 정한 문서가 없다.
  - 장면 정렬의 둘째 키(`external_id`)는 장면이 겹치지 않으므로(AI_CONTRACT §5) 동치 돌연변이다.
  - 처분이 테스트에 넣은 `cast(Mapping[str, str], sentence)`는 `idx`가 int라 엄밀한 타입이 아니다. `text`만 읽고 문서 근거가 없어 올리지 않았다.
- **기각과 병합의 수:** 기각한 sub-agent 지적은 2건이다. 근거 불일치 1(ARC-2), 범위 밖 0, 중복 0, 리뷰 중 닫힘 1(BEH-1)이다. 그 밖에 에이전트가 참고로 남긴 메모 두 개는 해당 결함에 합쳤다. test-coverage가 남긴 `-0.6000000238418579` 해석은 BEH-1에, behavioral이 남긴 2^-96은 COR-1에 들어갔다.

<!-- verdict: critical=0 major=0 minor=6 -->
