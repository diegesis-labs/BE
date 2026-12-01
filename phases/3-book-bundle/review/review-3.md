# Epic 3 코드 리뷰 — 3차

대상 `feat-3-book-bundle` · `main...HEAD` (73파일, +15758/-309) · 커밋 `5e108f8..a146de3`. 이번 라운드에 새로 들어온 2차 처분은 `6d4ff81..a146de3`(15파일, +536/-62)이다.
리뷰 일시 2026-12-01 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus. diff가 1,000줄을 넘어 모델을 내리지 않았다. security는 zip 적재·관리자 관문·SQL을 건드려 opus로, architecture는 `app/core/ports.py`·`app/core/errors.py`·`app/main.py`·`pyproject.toml`을 건드려 opus로 올렸다.
근거 문서: `docs/backlog/epic-3/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-041~049) · `docs/API.md` 4.9절 · `docs/AI_CONTRACT.md` 2·4·5절 · `docs/CONFIGURATION.md` 3.6절 · `phases/3-book-bundle/step*.md` · `phases/3-book-bundle/review/review-2.md` · `phases/3-book-bundle/review/fix-2.md`

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 4 | ✅ |
| security | 0 | 0 | 3 | ✅ |
| architecture | 0 | 0 | 1 | ✅ |
| test coverage | 0 | 0 | 2 | ✅ |
| behavioral | 0 | 0 | 1 | ✅ |
| **합계** | **0** | **0** | **11** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: 닫을 수 있다. critical과 major가 없다. 다만 사람이 정할 일이 남아 있다.

- 앞 라운드에서 넘어온 사람 판단 대기 5건(1차 ARC-1, 1차 ARC-2의 422, 1차 SEC-2, 2차 SEC-2, 2차 BEH-1)은 아직 정해지지 않았다.
- 이번 결함 가운데 COR-1, SEC-2, BEH-3도 계약 문서를 바꿔야 고칠 수 있다. 그래서 위 결정과 함께 정하는 것이 좋다.
- 1차 ARC-1(`chapters.content`의 모양)은 TC-3.6.6으로 운영에 예시 책을 올리기 전에 정해야 한다.

2차의 major 1건(TST-1)은 닫혔다. 2차 처분 12건 가운데 10건은 닫혔다. COR-2는 다르게 터졌고(이번 COR-2), TST-3은 좁아졌지만 같은 기능의 다른 이차 구현을 놓친다(이번 TST-1).

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 138파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 2061개 통과, 건너뜀 0, xfail 0 (80.35s). 통합 테스트(testcontainers)도 실제로 돌았다. 경고 1(starlette TestClient의 deprecation) |

orchestrator가 직접 재현한 것은 SEC-1 하나다. 등록되지 않은 null 열을 많이 담은 Parquet를 `_parse_vectors`에 넣었다.

| 열 수 | Parquet | zip(deflate) | 최대 RSS |
|---|---|---|---|
| 5만 | 9.2MB | 1.05MB | 70MB → 207MB (+137MB) |
| 10만 | 18.4MB | 2.08MB | 84MB → 361MB (+277MB) |

두 경우 모두 결과는 행 1개였다. security agent는 실제 서버(`python -m app`)에서 열 40만 개(Parquet 74.4MB, zip 8.24MB)를 재현했다. 200으로 저장됐고 최대 RSS는 1,155MB였다.

sub-agent가 실측한 것은 상세 절에 적었다. 실측에 쓴 스크립트는 레포 밖(`/tmp/phase-review-3bb-r3/`)에 두었고, 레포의 작업 트리는 바꾸지 않았다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-2 | minor | `app/admin/validation.py:1036`, `app/admin/validation.py:935`, `app/admin/validation.py:909` | E3 못 박을 것(Epic 전역, 찾을 수 있는 오류를 모두 모음), E3 S3.3 | 장면 ID 하나를 읽지 못하거나 저장할 수 없으면 `complete=False`가 된다. 그러면 ID를 제대로 읽은 다른 장면의 "벡터가 없다" 검사도 모든 벡터 파일에서 꺼진다. 2차 처분이 저장할 수 없는 ID까지 이 조건에 넣어 범위가 넓어졌다(실측) | `complete`를 둘로 나눈다. "모든 ID를 안다"는 "없는 장면을 가리킨다"만 막고, "벡터가 없다"는 `known`의 장면에 대해 계속 판정한다 | BEH-1, 2차 COR-2 |
| COR-1 | minor | `app/admin/validation.py:775`, `app/books/models.py:102`, `migrations/versions/e4251c1bcbc8_create_book_tables.py:133` | AI_CONTRACT §4(장면 `id`), ADR-044 | 장면 ID는 길이에 관계없이 검증을 통과한다. 그런데 `(book_version_id, external_id)` 유니크 btree 인덱스는 압축한 뒤 약 2.7KB를 넘는 키를 받지 못한다. 그래서 저장하다가 위치 없는 500이 된다(실측) | 사람이 정한다. 장면 ID의 바이트 길이 상한을 AI_CONTRACT에 두고 검증에서 그 줄의 오류로 낸다. 2차 BEH-1과 함께 정한다 | 1차 COR-1, 2차 COR-1 |
| COR-3 | minor | `migrations/versions/e4251c1bcbc8_create_book_tables.py:44`, `app/core/models.py:36`, `app/admin/validation.py:527` | 없음 | `embedding_models.dim`의 제약이 `dim > 0`뿐이다. 그래서 pgvector가 담지 못하는 16000 초과 차원의 모델을 SQL로 등록할 수 있다. 그 모델의 묶음은 검증을 통과한 뒤 저장할 때마다 위치 없는 500이 된다(실측) | CHECK를 `dim BETWEEN 1 AND 16000`으로 바꾼다. 리비전이 아직 main에 없으므로 마이그레이션, 모델, ARCHITECTURE §6을 함께 고친다 | |
| COR-4 | minor | `scripts/make_sample_bundles.py:285`, `scripts/make_sample_bundles.py:297`, `scripts/make_sample_bundles.py:400`, `scripts/make_sample_bundles.py:464` | E3 S3.6 못 박을 것(만든 묶음은 검증을 오류 없이 통과함) | 스크립트는 U+0000과 짝 없는 서로게이트를 거르지 않는다. U+0000이 든 입력에서는 백엔드가 거부할 zip을 exit 0으로 만든다. 서로게이트가 든 입력에서는 traceback과 함께 exit 1로 끝난다(실측) | 입력 검사에서 두 글자를 찾아 problem으로 모으고 exit 2로 끝낸다 | |

#### COR-2 상세

- **재현(correctness, behavioral 두 agent의 실측)**: 정상 묶음에서 `s2`의 벡터 행을 뺐다. 그러면 오류는 1개("장면 s2의 벡터가 없습니다")다. 여기에 `s1`의 ID를 아래처럼 바꾸면 오류가 scenes.jsonl 그 줄의 것 하나만 남는다. s2의 오류는 사라진다.
  - `"s1\u0000"`(벡터 행도 같은 ID)
  - `"s1\ud800"`
  - 숫자 `7`
- **2차 처분 전후의 차이**: U+0000 ID에 벡터 행이 같은 ID를 가리키는 경우, 처분 전에는 오류가 2개로 맞게 나왔다. 처분 뒤에는 1개다. 숫자 ID의 경우는 step6부터 있던 모양이다.
- **따라 나오는 오류가 아니다**: s2의 벡터가 없다는 것은 s1의 ID와 관계없이 판정할 수 있다. 그리고 원래 ID를 모른다는 같은 불확실성이 있는 `repeated`(ID가 겹침)의 경우에는 :935가 이 검사를 그대로 한다. 두 경우의 처리가 맞지 않는다.
- **결과**: 텍스트팀은 ID를 고쳐 다시 올린 뒤에야 빠진 벡터를 안다. 벡터가 빠진 책이 저장되는 경로는 없다. 검사가 꺼지는 조건에서는 언제나 다른 오류가 함께 남아 book이 None이 된다(correctness 확인).
- **fix-2.md와의 관계**: fix-2.md COR-2 상세의 "대가"가 이 동작을 스스로 적었다. 하지만 E3 Epic 전역의 "찾을 수 있는 오류를 모두 모아 한 번에 응답"과 부딪힌다.

#### COR-1 상세

- **실측(correctness, 별도 worktree에서 `create_app()`과 testcontainers DB 사용)**: `s1`을 무작위 16진 4000자로 바꾸자 500 INTERNAL_ERROR였다. 오류는 `index row size 4032 exceeds btree version 4 maximum 2704 for index "uq_scenes_book_version_id_external_id"`였다. 압축이 잘 되는 `"a"*10000`은 200이었다. 한글 ID는 약 900자부터 걸린다.
- **같은 계열의 세 번째다**: 검증은 통과하는데 DB가 거부해 위치 없는 500이 된다. 1차(문자열의 U+0000)와 2차(REAL의 underflow)와 같은 계열이다. 트랜잭션은 되돌려지고, PostgreSQL의 오류에 값은 실리지 않는다.
- **심각도를 minor로 둔 이유**: 실제 장면 ID가 수백 자가 될 가능성이 낮다. 2차 COR-1과 같은 기준이다.
- **사람에게 넘기는 이유**: 길이 상한은 계약에 없는 새 거부 조건이다. 2차 BEH-1(처분이 만든 거부 조건이 계약에 없음)과 같은 결정에 넣어야 한다. 인덱스를 `md5(external_id)`로 바꾸는 안도 있지만, ARCHITECTURE §6의 스키마를 바꾼다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | minor | `app/adapters/bundle.py:277`, `app/adapters/bundle.py:278`, `app/adapters/bundle.py:40` | ADR-045의 취지(푼 크기 상한으로 메모리 부족을 막음) | pyarrow가 Parquet 꼬리의 메타데이터를 펼치는 단계가 어떤 상한에도 걸리지 않는다. 그래서 두 상한 안의 묶음 하나가 Parquet 크기의 약 15배 RSS를 쓰고, 그 묶음이 200으로 저장된다(실측) | `pq.ParquetFile`에 `thrift_container_size_limit`·`thrift_string_size_limit`을 걸거나, 파일 끝 8바이트에서 꼬리 길이를 읽어 상한을 넘으면 그 파일의 오류로 둔다 | 1차 SEC-2 |
| SEC-2 | minor | `app/adapters/bundle.py:233`, `app/adapters/bundle.py:105`, `app/adapters/bundle.py:257` | ADR-045의 취지 | `json.loads`는 작은 컨테이너를 펼치면서 바이트당 약 25배의 메모리를 쓴다. 그래서 manifest.json의 모르는 키 하나에 빈 객체 1,000만 개를 담은 39KB zip이 RSS를 900MB 넘게 올리고, 200으로 저장된다(실측) | 사람이 정한다. 2차 SEC-2와 1차 SEC-2의 결정에 이 경로를 넣는다. manifest와 JSONL 한 줄의 길이에 상한을 두거나, 증폭률을 감안해 `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB`를 정한다 | 2차 SEC-2, 1차 SEC-2 |
| SEC-3 | minor | `.dockerignore:21`, `.dockerignore:26`, `.gitignore:25`, `tests/infra/test_dockerignore.py:60` | ARCHITECTURE §1의 취지, `.dockerignore:1-2`의 규칙 | 이 phase가 만든 `samples/`에는 저작권이 있는 견본 본문이 놓인다. 그런데 `.gitignore`에만 있고 `.dockerignore`에는 없다. 그래서 compose 빌드 맥락에 들어간다. 지금은 Dockerfile이 골라서 복사하므로 이미지에 들어가는 경로가 없다 (추정) | `.dockerignore`의 "이미지에서 쓰지 않는 것"에 `samples`를 더하고, TC-0.5.2 매개변수에도 더한다 | ARC-1 |

#### SEC-1 상세

- **실측**:
  - security agent: `python -m app`으로 띄운 서버에 관리자로 올렸다. 꼬리에 null 열 40만 개를 적은 74.4MB Parquet(zip 8.24MB, 두 상한 안)였다. 200으로 저장됐다. RSS는 107MB에서 최대 1,155MB까지 올랐고, 요청이 끝난 뒤에도 1,074MB였다.
    - 단계별로 보면 `pq.ParquetFile()`에서 +860MB, `schema_arrow`에서 +150MB였다.
    - 행 그룹 30만 개를 넣은 파일(zip 4.76MB)은 최대 886MB였다.
  - orchestrator: 위 "실측" 절의 표대로 같은 비율을 재현했다.
- **1차 SEC-2와 다른 경로다**: 1차 SEC-2는 Parquet 데이터 페이지의 압축과 사전 인코딩이 `to_pylist`로 펼쳐지는 경로다. 이 경로는 압축도 `to_pylist`도 거치지 않는다. 1차 SEC-2의 선택지 A(Parquet에서 풀린 크기를 상한에 넣음)를 구현하려면 오히려 이 메타데이터부터 읽어야 한다.
- **주석이 실제와 다르다**: :40의 "다른 열은 읽지 않는다"는 값만 그렇다. 모든 열의 메타데이터는 해석한다.
- **심각도를 minor로 둔 이유**: 2차 SEC-2(오류 목록이 RSS를 GB 단위로 키움)와 같은 기준이다. 상한 안에서 결과가 불어나는 것이고, 관리자만 발동할 수 있으며, 정상 도구로 만든 묶음에서는 일어나지 않는다. 운영 인스턴스(`--memory=512Mi`)라면 이 묶음 하나로 재시작될 수 있다(추정). 그래서 사람이 1차·2차 SEC-2를 major로 올려 정한다면 이것도 함께 올린다.
- **고칠 때 볼 것**: `thrift_container_size_limit=10000`이면 위 두 파일이 모두 거절되고 RSS는 +1MB였다(security agent 실측). 다만 열이 아주 많은 Parquet가 "Parquet로 읽을 수 없는 파일"이 된다. testcase.md는 여분 열을 오류로 보지 않는다. 그래서 상한을 실제 묶음이 닿지 않을 만큼 크게 잡아야 한다. 그래도 새 거부 조건으로 본다면, 2차 BEH-1의 결정에 함께 적는다.

#### SEC-2 상세

- **실측(security agent)**: 실제 서버에 올렸다. 200으로 저장됐다(ignored_fields 1개, 오류 0개). RSS는 107MB에서 최대 903MB까지 올랐다. 어댑터만 따로 돌려도 +769MB였다.
- **2차 SEC-2와 다른 점**: 2차 SEC-2는 오류 항목이나 무시한 필드의 수가 불어나는 경로다. 이 경로는 오류도 무시한 필드도 하나뿐이다. 그래서 2차 SEC-2의 선택지(오류 목록에 상한, 줄 단위 오류에 상한, 받아들인 위험으로 적기) 가운데 앞의 둘로는 막히지 않는다.
- **같은 결정이다**: 셋 다 "푼 크기 상한이 메모리 상한을 대신하지 못한다"는 문제다. 1차 SEC-2, 2차 SEC-2, 이번 SEC-1·SEC-2를 한 번에 정하는 것이 좋다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-2 | minor | `docs/ARCHITECTURE.md:415`, `docs/ARCHITECTURE.md:355`, `docs/GLOSSARY.md:71` | D-17 | 이 브랜치가 §6을 하위 목록으로 다시 쓰면서 `**허용 목록:**` 이름표를 `allowed_emails`(355행)와 `embedding_models`(415행)에 함께 붙였다. GLOSSARY의 "허용 목록"은 이메일 목록 하나로만 정의돼 있다 | 415행의 이름표를 `**임베딩 모델의 허용 목록:**`으로 바꾼다 | |

ARC-1(`samples/`가 `.dockerignore`에 없음)은 SEC-3으로 합쳤다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-2 | minor | `tests/books/test_repository.py:534`, `tests/admin/test_router_integration.py:473`, `tests/admin/test_router_integration.py:474`, `app/books/repository.py:213` | AI_CONTRACT §2(라벨 규칙), 2차 COR-1 | 재현 값(5e-324, -1e-46)이 float32가 0으로 떨어지는 경계(2^-150, 약 7.006e-46)보다 7배 넘게 작다. 그래서 `abs(x) < 3e-46 → 0` 같은 임의 문턱 구현이 초록이다. 그 구현은 5e-46~7e-46을 여전히 500으로 만든다(실측) | 경계 양쪽 값(±7.0e-46 → 0, ±7.1e-46 → ±1.401298464324817e-45)을 repository 테스트에 더한다 | 2차 COR-1 |
| TST-1 | minor | `tests/admin/test_validation.py:987`, `tests/admin/test_validation.py:1024`, `tests/adapters/test_bundle.py:1035`, `tests/adapters/test_bundle.py:1064`, `tests/adapters/test_bundle.py:1120` | 2차 SEC-1·TST-3, 1차 SEC-4의 재현 테스트 | 계산량을 보는 세 테스트가 이름 객체의 `__eq__`와 dunder가 아닌 메서드 호출만 센다. 그래서 조회마다 집합을 새로 만들거나 pathlib으로 견주는 이차 구현이 초록이다. 그 구현에서 이름 16,000개가 4.8s, 항목 4,000개가 14.4s 걸렸다(실측) | 세는 이름 클래스가 `__hash__`·`__str__`·`__getitem__`도 세게 하고, n과 4n의 횟수 비가 선형 범위인지 단언한다 | 2차 SEC-1, 2차 TST-3 |

#### TST-1 상세

test-coverage agent가 별도 worktree에서 넣은 돌연변이 4개다. 넷 모두 해당 테스트 파일 전체가 초록이었다. 시간을 잰 셋은 이름 수가 두 배가 되면 시간이 네 배가 됐다.

| 돌연변이 | 결과 |
|---|---|
| `_report_if_unread_silently`를 `name not in {e.file for e in self._bundle.errors}`로 | 285 passed. 이름 16,000개에서 4.8s(원래 0.042s) |
| `_check_files`의 `frozenset(models.named)`를 루프 안으로 | 285 passed. 16,000개에서 3.5s |
| `_missing_reason`을 `any(PurePosixPath(e).name == name for e in entries.by_name)`로 | 161 passed. 항목·없는 파일 4,000개(zip 507KB)에서 14.4s(원래 0.012s) |
| `_unique_names`를 `value not in set(found)`로 | 161 passed |

처분이 막으려던 "수백 KB 묶음 하나로 검증 스레드를 수십 초 붙잡음"이 다시 생겨도 2061개 테스트가 모두 초록이다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-3 | minor | `app/adapters/bundle.py:96`, `app/adapters/bundle.py:180`, `app/adapters/bundle.py:209`, `docs/AI_CONTRACT.md:37` | AI_CONTRACT §2("파일들은 zip의 최상위에 둡니다") | manifest에 `data/sentences.jsonl`처럼 폴더를 포함한 이름을 적으면, 폴더 안의 파일을 그대로 읽어 책이 적재된다(실측). 이름만 적으면 "최상위에 두어야 합니다"로 거부한다. `_extract`의 docstring("최상위에서 꺼낸다")도 실제와 다르다 | 사람이 정한다. 규칙을 지키게 하려면 `/`가 든 이름을 그 파일의 읽기 오류로 두고 §5에 더한다. 두지 않으려면 §2의 문구와 docstring을 "manifest에 적힌 이름 그대로 찾는다"로 맞춘다 | |

- BEH-1(저장할 수 없는 장면 ID가 다른 장면의 "벡터 없음"을 가림)은 COR-2로 합쳤다.
- BEH-2는 기각했다(아래 "이 리뷰가 판정하지 않은 것").
- BEH-3은 AI_CONTRACT §5의 검사 목록에 최상위 검사가 없어서 계약 위반으로 단정하지 않았다. 다만 E5의 음악 묶음이 같은 어댑터를 쓰므로 어긋남 자체를 올렸다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 저장할 수 없는 장면 ID 하나가 다른 장면의 "벡터 없음" 오류를 가림 | COR-2 | `_SceneIds`에 깃발 하나와 :935의 조건, 테스트 하나 |
| 2 | Parquet 꼬리의 메타데이터가 상한 없이 메모리를 키움 | SEC-1 | `pq.ParquetFile`에 인자 둘이나 꼬리 길이 확인 몇 줄, 테스트 하나. 새 거부 조건으로 볼지는 사람과 확인 |
| 3 | 견본 본문이 놓이는 `samples/`가 빌드 맥락에 들어감 | SEC-3 | `.dockerignore` 한 줄과 테스트 매개변수 하나 |
| 4 | `_as_real`의 재현 테스트가 경계를 보지 않음 | TST-2 | 테스트 값 넷 |
| 5 | 계산량 테스트가 해시와 다른 str 비교를 세지 않음 | TST-1 | 세는 클래스 보강과 비율 단언 |
| 6 | pgvector가 담지 못하는 차원의 모델을 등록할 수 있음 | COR-3 | 마이그레이션·모델의 CHECK 한 줄씩과 ARCHITECTURE §6 한 줄 |
| 7 | 예시 묶음 스크립트가 저장할 수 없는 글자를 거르지 않음 | COR-4 | 입력 검사 몇 줄과 테스트 |
| 8 | §6 데이터 모델 설명의 이름표가 GLOSSARY 용어와 어긋남 | ARC-2 | 한 단어 |
| 9 | 긴 장면 ID가 500, 폴더 안 파일 이름을 받음, JSON 파싱 증폭 | COR-1, BEH-3, SEC-2 | 사람이 2차 BEH-1·SEC-2와 함께 정한 뒤 AI_CONTRACT와 검사 몇 줄씩 |

## 이전 라운드 대조

2차 결함 14건(fix-2.md: 고친 것 12, 사람 판단 필요 2)을 코드와 실행으로 대조했다.

| 2차 ID | 처분 | 3차 판정 | 근거 |
|---|---|---|---|
| TST-1 (major) | 고쳤다 | **닫힘** | `_check_vector_file`이 `row.embedding is None`인 행을 건너뛰게 하면 `[null-row]`와 `test_null_and_nan_rows_of_a_real_parquet_are_one_error_each`가 실패한다(test-coverage 실측). fix-2.md의 두 돌연변이와 다른 돌연변이다 |
| COR-1 | 고쳤다 | **닫힘**. 재현 테스트의 경계에 구멍이 있음 | `struct.pack("f")`는 PostgreSQL의 float8→float4와 같은 반올림이다. 1e-40, -1.4e-45, -1.0, 0.99999999999가 실제 DB에서 모두 200이었다(correctness 실측). 검증이 [-1, 1]만 넘기므로 OverflowError에는 닿지 않는다. 0이 아닌 값이 0으로 저장되는 것이 계약과 어긋나지 않음을 확인했다(behavioral: AI_CONTRACT §2는 범위만 정하고, ARCHITECTURE §6이 `real`로 확정함). 임의 문턱 구현이 초록이다 → 이번 TST-2. 같은 계열이 다른 컬럼에서 다시 나왔다 → 이번 COR-1·COR-3 |
| COR-2 | 고쳤다 | **다르게 터짐** | 따라 나오는 오류 2개는 없어졌다(NUL만 보게 하거나 서로게이트만 보게 하면 각각 실패한다). 그러나 처분이 `complete=False`의 범위를 넓혀, 다른 장면의 "벡터 없음"까지 가린다 → 이번 COR-2 |
| SEC-1 | 고쳤다 | **닫힘** | 등록되지 않은 모델 1.6만·3.2만·6.4만 개에서 검증이 0.03s·0.06s·0.13s였다. 2차에서는 3.2만 개에 13.4s였다(security 실측). list로 되돌리는 돌연변이 셋은 모두 실패한다. 다른 모양의 이차 구현을 잡지 못한다 → 이번 TST-1 |
| SEC-3 | 고쳤다 | **닫힘** | 주석의 메모리 주장이 맞다. 참고로, 목차가 크기를 작게 적으면서 CRC까지 잘린 내용에 맞춘 항목은 BadZipFile 없이 그 크기만큼 읽힌다(security 실측). 하지만 이것은 일관된 짧은 항목이고 메모리는 목차 크기로 묶이므로 결함이 아니다 |
| ARC-1 | 고쳤다 | **닫힘** | 스크래치 앱 넷(422 경로에 다른 400 모델, 400만 직접 실음, 둘이 섞임, 둘 다 없음)에서 가리키는 곳 없는 `$ref`가 0개였다. 실제 `create_app()` 문서에 `"422"`·`HTTPValidationError`·`ValidationError`가 없고, `$ref` 8개가 모두 해소된다(architecture 실측). 깃발 하나로 되돌리는 돌연변이 넷이 모두 실패한다(test-coverage 실측) |
| ARC-2 | 고쳤다 | **닫힘** | `service.py:56-57`의 docstring이 `_displayable` 적용과 맞는다 |
| TST-2 | 고쳤다 | **닫힘** | `pq.write_table(str)`은 `LocalFileSystem` 가짜에, `Path.write_bytes`는 `io.open`에 걸린다. 걸리지 않는 것은 `pa.ipc.new_file(str)` 하나인데, Parquet를 Arrow IPC로 디스크에 다시 써야만 탈 수 있는 경로라 올리지 않았다 |
| TST-3 | 고쳤다 | **미해결**(좁아짐) | 처분 전 코드로 되돌리면 실패한다. pathlib으로 basename을 견주는 같은 기능의 이차 구현은 초록이다 → 이번 TST-1 |
| TST-4 | 고쳤다 | **닫힘** | 폴더 안 항목으로 상한을 1바이트 넘기고, 오류 `("", None)`과 open 0회를 단언한다 |
| TST-5 | 고쳤다 | **닫힘** | 같은 없는 이름 하나가 오류 하나이고, jsonl과 벡터의 결과까지 단언한다 |
| BEH-2 | 고쳤다 | **닫힘** | 챕터 1~5개, 문단 1~5개인 무작위 책 2만 권을 퍼징했다(behavioral). 문단이 4개 이상인 16,983권은 모두 아래를 지켰고, 문단 3개 이하는 모두 거부됐다. 위반은 0건이다.<br>· 장면 3개 이상<br>· 문단 경계<br>· 챕터 안<br>· 겹치지 않음<br>· 장면 밖 문장 있음<br>새 단계가 첫 챕터의 첫 문단도 넣게 하거나 새 단계를 지우면 테스트가 실패한다. 바뀐 `too-short` 입력(2챕터, 문단 모두 셋)은 정말로 만들 수 없는 책이라 약화가 아니다 |
| SEC-2 | 사람 판단 필요 | **미해결**(사람 판단 대기) | 처분이 건드리지 않았고 나빠지지 않았다. 같은 계열의 새 경로가 나왔다 → 이번 SEC-1·SEC-2 |
| BEH-1 | 사람 판단 필요 | **미해결**(사람 판단 대기) | 2차 처분은 새 거부 조건을 만들지 않았다. COR-1은 반올림을, COR-2는 검사 건너뛰기를 골랐다. 같은 결정이 필요한 새 항목이 나왔다 → 이번 COR-1·BEH-3 |

1차에서 사람 판단 대기로 넘어온 3건(ARC-1, ARC-2의 422, SEC-2)은 모두 **미해결**(사람 판단 대기)이다. 2차 처분이 건드리지 않았고 더 나빠지지 않았다(architecture 확인). 1차 SEC-2와 같은 계열의 새 경로가 이번 SEC-1이다.

처분 기록(fix-2.md)의 선언과 실제를 대조했다.

- **일치한다**:
  - 커밋 네 개의 내용과 순서. RED `7590284`가 코드 `be9a7b4`보다 앞에 있다
  - "RED 9개 가운데 8개 실패, 1개(1챕터 케이스) 처음부터 초록". test-coverage와 behavioral이 각각 `7590284` 트리에서 다시 돌려 같은 결과와 같은 실패 이유를 얻었다
  - "2061 passed". orchestrator의 실측과 같다
  - TST-3의 761·1511·3011번. behavioral이 재현했다
  - 지워지거나 약해진 단언은 없다. `-` 줄은 매개변수화와 docstring·import뿐이다
- **스스로 적었지만 문서와 부딪힌다**: COR-2 상세의 "대가"(저장할 수 없는 ID가 있으면 다른 대조 오류를 내지 않음)가 E3 Epic 전역의 "찾을 수 있는 오류를 모두 모음"과 부딪힌다 → 이번 COR-2
- **표에 없는 변경**: `a146de3`이 `.claude/skills/phase-review/references/dimensions.md`에 전례 한 줄을 더했다. review-fix 스킬이 시키는 일이라 결함이 아니다.

## 잘 된 것 (재검증 불필요)

- **관문이 본문보다 먼저다(실측)**: 실제 서버에 원시 소켓으로 본문 1KB만 보냈다. chunked와 Content-Length(30MB로 선언) 모두 0.001~0.023s 안에 응답했다. 쿠키가 없거나 가짜이면 401, 허용 목록 밖이면 403 NOT_ALLOWED, 일반 사용자이면 403 ADMIN_ONLY였다. 같은 쿠키로 DB의 role을 바꾸면 다음 요청부터 반영된다.
- **multipart 단계의 메모리는 본문 상한에 묶인다(실측)**: chunked로 보낸 40MB는 413(+5MB)이었다. 정확히 30MB는 최대 +33MB, 일반 필드 1,000개는 +33MB였다. 임시 파일은 service로 넘어가기 전에 닫힌다.
- **로그에 본문·캡션·이메일·쿠키가 남지 않는다(실측, 실제 서버 출력)**: 정상·깨진·모델 이름에 본문 표지를 넣은 묶음을 올려도 표지는 0건이었다. 값 타입 변이 1,764가지와 Parquet 열 타입 20가지에서 처리되지 않은 예외는 0건이었다.
- **SQL과 zip slip**: 모든 값을 바인딩하고 동적 식별자가 없다. 엔진은 `hide_parameters=True`다. zip 안의 이름은 dict 키로만 쓴다.
- **AI_CONTRACT §5의 책 묶음 항목 18개가 빠짐없이 구현됐다**: §4의 필수와 선택이 같고, API §4.9의 동작 순서(출처 확인 → 관문 → 본문과 400·413 → 읽기 → 모델 조회 → 검증 → 저장)와 코드의 순서가 같다. 200·422·413의 응답 모양도 §4.9와 같다.
- **TC가 실제로 반증한다**: 아래 TC가 모두 실제 PostgreSQL·pgvector에서 돌고, 굵은 "실패해야 합니다"가 모두 단언으로 있다.
  - S3.1(TC-3.1.1~3.1.12). 마이그레이션 돌연변이 셋(길이 CHECK 제거, CASCADE 제거, downgrade가 테이블을 남김)이 모두 실패한다
  - S3.5(TC-3.5.1~3.5.13)
  - S3.7(TC-3.7.1~3.7.2). README를 틀리게 바꾼 문서 8가지로 확인이 실패한다
- **2차 처분의 재현 테스트는 되돌리면 실패한다**: fix-2.md에 없는 돌연변이로 확인했다.
  - COR-2: NUL만 보거나 서로게이트만 봄
  - SEC-1: list로 되돌림
  - ARC-1: 깃발 하나로 되돌리는 넷
  - BEH-2: 첫 문단까지 넣음, 단계 지움
  - TST-1: None 건너뜀
- **의존 방향과 검사 후퇴**: admin의 service와 검증은 포트와 같은 폴더만 import한다. 포트 다섯 개가 모두 `app/core/ports.py`에 있다. 설정값 셋이 세 곳에 모두 있다. `noqa`와 `type: ignore`는 0건이고, pyproject의 검사 설정은 그대로다. `_as_real`을 repository에 둔 것은 ARCHITECTURE §8과 step 금지사항에 맞다.
- **저장 경로**: 장면 2,500개와 모델 2개를 0.48s에 저장했고, RETURNING의 external_id→id 매핑이 모두 맞았다. 입력의 정수가 int4 컬럼에 그대로 들어가는 자리가 없다(모두 문장 수나 목록 위치로 묶인다).
- **기본 실행에서 빠지는 테스트가 없다**: skip·xfail·importorskip이 0건이고, Docker가 없으면 건너뛰지 않고 실패한다.

## 이 리뷰가 판정하지 않은 것

- **범위 밖(`testcase.md` "이 Epic에서 판정하지 않는 것")**:
  - 음악 묶음 적재(E5), 적재된 책의 조회(E4)
  - `mentioned_tracks`의 실재, 캡션과 장면 분할의 품질
  - reason의 문구, 목록 안의 순서
  - Parquet의 여분 열, 적히지 않은 여분 파일, 빈 제목과 빈 캡션
  - 장편 적재의 시간과 메모리
  - 프론트엔드
  - 삭제·모델·dry_run API가 없는 것
- **PR을 합친 뒤에 볼 것**: TC-3.6.6(manual)과 TC-3.6.7(measure)은 운영에서 사람이 확인한다. 이 phase에는 `MANUAL.md`가 없다. 예시 묶음 스크립트를 실제 `samples/books.json`으로 돌려 보는 일도 남아 있다(fix-2.md BEH-2 상세).
- **사람 판단 대기라 다시 세지 않은 것**: 1차 ARC-1, 1차 ARC-2의 422, 1차 SEC-2, 2차 SEC-2, 2차 BEH-1이다. 각 처분 기록의 `needs-human`으로 세어지고 있다.
- **결함으로 올리지 않은 관찰**:
  - 두 모델이 같은 벡터 파일을 가리키고 하나의 dim이 틀리면 "없는 장면" 오류가 두 번 나온다(correctness 실측). 상황이 너무 인위적이다.
  - `files.scenes`가 문장 파일을 가리키면 줄마다 오류가 난다. 규격이 두 파일이 달라야 한다고 정하지 않았다.
  - BOM이 붙은 manifest.json은 "JSON으로 읽을 수 없습니다"다. RFC 8259가 거부를 허용한다.
  - `file` 필드가 둘이면 뒤의 것을 쓴다. 계약이 정하지 않은 경우다.
  - 적재 경로의 413이 OpenAPI 문서에 없다. 다른 경로의 401·403처럼 손으로 던지는 오류를 싣지 않는 같은 부류로, 1차 ARC-2(사람 판단 대기)의 선택지 C에 든다.
  - 벡터 성분의 subnormal을 DB까지 흘리는 테스트는 없다. 지금 이미지에서는 pgvector가 0이나 근사값으로 받는 것을 실측했다.
  - README의 curl 예시는 `-b`로 쿠키를 넘긴다. 그래서 셸 기록에 남을 수 있다. 같은 계정에 접근할 수 있어야 쓸 수 있으므로 올리지 않았다.
  - ARCHITECTURE.md:517의 `scripts/` 주석에 예시 묶음 스크립트가 빠져 있다. 예시를 드는 주석이다.
  - CONFIGURATION.md:126의 "0이나 음수면 서버가 시작하지 않습니다"는 아직 클래스에 없는 `MUSIC_BUNDLE_SCHEMA_VERSION_NO`에는 지금 참이 아니다. E5에서 넣으면 참이 된다.
- **기각한 sub-agent 지적 3건** (근거 불일치 1 · 범위 밖 0 · 중복 2)
  - BEH-2(근거 불일치): 지적은 본문 전체가 상한+64KiB를 넘으면 413을 내므로, 상한 크기의 file에 70KiB 글자 필드를 더하면 413이고 file 없이 큰 필드만 보내면 400이 아니라 413이라는 것이다. 그런데 E3 S3.5와 `step8.md:64`가 "상한을 크게 넘는 요청은 본문을 읽기 전에 413으로 거절해도 된다(multipart의 경계와 헤더만큼의 여유를 둔다)"를 명시적으로 허용한다. 실측한 두 경우는 그 허용 안이다(`app/admin/router.py:61-63`의 여유 64KiB).
  - BEH-1 → COR-2(중복)
  - ARC-1 → SEC-3(중복)

<!-- verdict: critical=0 major=0 minor=11 -->
