# Epic 4 코드 리뷰 — 1차

대상 `feat-4-books-reader` · `main...HEAD` (49파일, +10,986/-41; 그중 `app/` 11파일 +1,500/-15, `tests/` 18파일 +6,365/-17) · 커밋 `c873c8e..fdbf5a2`
리뷰 일시 2026-12-02 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-4/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-052~059) · `docs/API.md` 2절·3절·4.5·4.6·4.11 · `phases/4-books-reader/step*.md`

security는 diff가 본문을 내주는 경로와 SQL을 새로 열어서 opus로 올렸다. architecture는 `app/core/ports.py`와 `app/main.py`를 바꿔서 opus로 올렸다. 커밋 범위의 앞 두 개(`c873c8e`, `c30d630`)는 이미 origin/main에 합쳐진 PR #23의 것이다. 로컬 `main`이 뒤처져 있어 diff에 섞였을 뿐이므로 판정 대상에서 뺐다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 1 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 0 | 6 | ✅ |
| behavioral | 0 | 1 | 0 | ⚠️ |
| **합계** | **0** | **1** | **9** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: major 1건(BEH-1)을 닫은 뒤 가능

## 실측

`scripts/check.sh --all`, 전체 1분 59초. HARNESS_REVIEW=1인 헤드리스 세션에서 돌렸다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 (All checks passed) |
| `ruff format --check` | exit 0 — 161 files already formatted |
| `pyright` | exit 0 — 0 errors, 0 warnings, 0 informations |
| `pytest` | exit 0 — 2476개 통과, 건너뜀 0개, xfailed 0개, 경고 1개(Starlette의 httpx DeprecationWarning) (109.74s) |

통합 테스트는 testcontainers로 띄운 실제 PostgreSQL과 pgvector에서 돌았다.

## 결함

### correctness

결함 없음. COR-1은 BEH-1과 같은 결함이라 BEH-1에 합쳤다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | minor | `app/books/router.py:29`, `app/admin/books_router.py:28`, `phases/4-books-reader/step3.md:82`, `phases/4-books-reader/step6.md:92`, `app/core/log_config.py:22` | step3.md·step6.md 금지사항 | 두 라우터와 step은 "책 ID를 로그에 남기지 않는다"고 약속하지만, 운영의 uvicorn 접근 로그는 경로에 든 책 ID를 그대로 남긴다 | 책 ID를 가릴 이유가 없으면 약속을 "본문과 캡션"으로 좁히고, 있으면 접근 로그 필터가 경로 매개변수를 가리게 한 뒤 실제 uvicorn 출력으로 확인한다 | TST-5 |

#### SEC-1 상세

security 에이전트가 실측했다. 실제 진입점(`python -m app`)으로 띄운 서버에 쿠키 없이 두 경로를 불렀더니, 접근 로그에 `"GET /api/books/secret-book-slug/chapters/1 HTTP/1.1" 401`이 남았다. `AccessLogQueryFilter`는 쿼리(`?` 뒤)만 떼고 경로는 그대로 둔다. E4 "못 박을 것 (Epic 전역)"은 "책의 본문과 캡션"만 요구하고 그 규칙은 지켜지므로, 문서와 동작의 어긋남으로 보아 minor다. 저작권 본문, 캡션, 이메일, 쿠키는 어디로도 새지 않는다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `app/core/schemas.py:38`, `scripts/hooks/tdd-guard.sh:113`, `docs/DEVELOPMENT.md:133` | DEVELOPMENT.md 4.2절 | `_parse_path_int`는 400 여부를 정하는 판정인데, `*/schemas.py` 예외에 걸려 TDD 가드 없이 고칠 수 있는 파일에 들어 있다 | `app/core/database.py` 행처럼 4.2절에 "판정이 있으며 테스트를 먼저 쓴다"는 행을 더하거나, 가드가 `app/core/schemas.py`에 `tests/core/test_schemas.py`를 요구하게 한다 | |
| ARC-2 | minor | `docs/backlog/epic-4/E4-books-reader.md:94` | ADR-056, TC-4.5.12 | E4 전역 규칙은 `app/admin/`이 `app/books/`를 import하는 곳을 "의존성 함수 한 곳"이라 적었지만, ADR-056·TC-4.5.12·코드는 두 파일(`router.py`, `books_router.py`)이 `BooksRepository`와 의존성 함수를 가져온다 | E4:94의 문장을 ADR-056의 표현("적재 경로와 조회 경로의 이 의존성뿐")에 맞춘다 | |

#### ARC-1 상세

ADR-058과 ADR-059가 `PathInt`를 `app/core/schemas.py`에 두기로 정했다. 그러나 DEVELOPMENT.md 4.2절은 `schemas.py`를 "테스트를 먼저 쓰지 않아도 되는 대신 판정하는 로직을 넣지 않는" 파일로 분류하고, tdd-guard도 `*/schemas.py`를 통과시킨다. 이번 phase는 RED 커밋 `a1ec14b`에 `tests/core/test_schemas.py`를 먼저 넣었으므로 TDD를 실제로 어기지는 않았다. 다만 앞으로 `_parse_path_int`를 고칠 때 가드가 테스트를 요구하지 않는다. 가드를 고치면 `tdd-guard.test.sh`도 함께 고친다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/support/books.py:260`, `tests/books/test_repository_inspector.py:402`, `tests/admin/test_books_router_integration.py:453` | API §4.11, TC-4.4.5, TC-4.5.7 | 장면 ID의 사전 순서(s1<s2<s3)가 시작 문장 순서와 같아서, 장면을 ID 순으로 내는 구현도 초록이다 | 장면 ID의 사전 순서가 시작 문장 순서와 반대인 책을 저장해 순서를 견주는 경우를 더한다 | |
| TST-2 | minor | `tests/books/test_repository_reader.py:266`, `tests/support/books.py:254` | TC-4.2.4 | 모든 픽스처가 챕터를 번호순으로 넣어서, `get_book`의 `ORDER BY chapter_no`(`app/books/repository.py:240`)를 지워도 초록이다 | 챕터를 역순으로 저장한 책을 `get_book`으로 읽어 1, 2, 3 순인지 본다 | |
| TST-3 | minor | `tests/books/test_repository_reader.py:545`, `tests/books/test_repository_inspector.py:773` | TC-4.2.8, TC-4.4.10 | 잠금 검사가 `FOR UPDATE`·`FOR SHARE` 부분 문자열만 찾아서, `FOR NO KEY UPDATE`·`FOR KEY SHARE`를 붙인 읽기도 초록이다 | 네 잠금 세기를 모두 잡는 정규식으로 바꾸고, 검출기가 넷을 찾는지 보는 테스트를 둔다 | |
| TST-4 | minor | `tests/books/test_repository_inspector.py:683` | TC-4.4.10, ADR-053, step5.md 반증 조건 | 벡터 컬럼 검출 정규식 `\bscene_embeddings\.embedding\b`는 별칭이 붙은 읽기(`scene_embeddings_1.embedding`)를 놓친다 | 정규식을 `scene_embeddings(_\d+)?\.embedding`으로 넓히고 별칭 케이스를 검출기 테스트에 더한다 | |
| TST-5 | minor | `tests/books/test_service.py:235`, `tests/admin/test_books_service.py:469` | E4 못 박을 것(본문과 캡션을 로그에 남기지 않음) | 로그 단언이 로그를 남기는 코드가 없는 service 층에만 있어서, 경로가 본문이나 캡션을 로그에 남겨도 초록이다 | 경로 단위 테스트의 200 챕터 응답에서 caplog를 DEBUG로 두고 본문 문장과 캡션이 없는지 단언한다 | SEC-1 |
| TST-6 | minor | `tests/books/test_repository_reader.py:498` | E4 못 박을 것(독자용 경로는 장면을 조회하지 않음), ADR-005 | TC-4.2.8의 문장 검사가 SELECT·잠금·content만 보아서, 독자용 질의가 `scenes`를 읽어도 초록이다 | TC-4.2.8의 문장에 `scenes`와 `scene_embeddings`가 없는지 단언하고, 검출이 실제로 걸리는지도 확인한다 | |

#### test coverage 상세

여섯 건 모두 test-coverage 에이전트가 레포 복사본(`/tmp/claude-4br-review/test-coverage/repo`)에서 구현을 망가뜨려 초록인 것을 실측했다.

| ID | 망가뜨린 방법 | 초록이었던 테스트 |
|---|---|---|
| TST-1 | `order_by(external_id.collate("C"))`로 바꿈 | 43개 |
| TST-2 | `ORDER BY`를 지움 | 46개 |
| TST-3 | `with_for_update(key_share=True)` 등을 붙임 | 34개와 23개 |
| TST-4 | `aliased(SceneEmbeddingModel)`로 `embedding`을 읽게 함 | 23개 |
| TST-5 | 경로에 `logger.warning(paragraphs)`를 넣음 | 155개 |
| TST-6 | 독자용 질의에 `scenes.caption` 부질의를 넣음 | 155개 |

다만 지금의 구현은 여섯 자리 모두 올바르게 동작한다. 그래서 이것은 "요구가 안 지켜지는데 초록"이 아니라, 앞으로 생길 수 있는 퇴행을 막지 못하는 빈틈이다. 그래서 minor로 두었다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | major | `app/books/repository.py:522`, `app/books/repository.py:557`, `app/books/repository.py:558`, `app/admin/books_schemas.py:121` | API §4.11("평가 라벨 네 필드는 묶음에 적은 값"), ADR-053, TC-4.4.7, TC-4.5.8 | REAL 컬럼의 라벨을 float64로 넓혀 그대로 내서, 묶음에 `-0.6`으로 적은 `valence`가 관리자 응답에 `-0.6000000238418579`로 나간다 | 읽을 때 float32의 가장 짧은 십진 표기로 되돌리고(예: SQL에서 `valence::text::float8`), `-0.6`처럼 float32로 정확하지 않은 값으로 TC-4.4.7·4.5.8을 보강한다 | COR-1 |

#### BEH-1 상세

- **확인한 방법:** behavioral과 correctness 두 에이전트가 따로 실측했다. 정상 책의 `s1` 라벨을 `-0.6`과 `-0.35`로 바꿔 testcontainers DB에 저장한 뒤 `inspect_chapter`와 `GET /api/admin/books/sample-novel/versions/1/chapters/1`을 불렀다. 둘 다 `-0.6000000238418579`와 `-0.3499999940395355`를 돌려줬다.
- **원인:** asyncpg는 REAL(float4)을 받아 float64로 넓힌다. 저장할 때는 `_as_real`(`app/books/repository.py:670`)로 32비트로 맞추는데, 읽는 쪽에 그 짝이 되는 변환이 없다. orchestrator가 `struct`로 float32 왕복 값도 확인했다.
- **심각도를 major로 올린 이유:**
  1. 이 phase의 TC가 요구하는 "저장한 값과 같다"가 실제로는 지켜지지 않는데, TC-4.4.7과 TC-4.5.8은 초록이다. 픽스처의 `0.25`와 `-0.5`가 float32로 정확히 나타나는 값이기 때문이다.
  2. 발동 조건이 좁지 않다. 예시 묶음(`scripts/make_sample_bundles.py:161`)의 라벨 값 가운데 정확히 나타나는 것은 `0.5`뿐이고, 나머지(`-0.6`, `-0.35`, `0.4`, `-0.2`, `0.7`)는 모두 깨진다. 그래서 MANUAL A5와 운영 확인 TC-4.5.14에서 그대로 보인다. 그런데 MANUAL.md는 "넷 모두 값이 있음"만 적어 두어 사람의 점검으로도 잡히지 않는다.
  3. ADR-053이 이 경로를 둔 목적은 "라벨이 의도대로 저장됐는지"를 사람이 보는 것이다.
- **다음 Epic과의 관계:** API.md 4.10절의 평가 자료 내보내기도 `scene_valence`와 `scene_arousal`을 담는다. 그 Epic이 같은 컬럼을 읽을 때 같은 문제를 밟는다.
- **사람이 정할 것:** 코드를 고치는 대신 API.md 4.11에 "32비트 실수로 반올림한 값이 나온다"고 적는 길도 있다. 그 길은 계약 변경이므로 프론트엔드 담당자의 리뷰가 필요하다(DEVELOPMENT.md 6.4절).

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 관리자 응답의 평가 라벨이 float64로 넓혀져 묶음에 적은 값과 다르다 | BEH-1 | 저장소의 장면 질의에서 두 컬럼의 읽기를 바꾸고, TC 두 개에 float32로 정확하지 않은 값을 더한다 (수십 줄) |
| 2 | 장면 순서 테스트가 ID 순 구현을 걸러 내지 못한다 | TST-1 | 픽스처 하나와 단언 몇 줄 |
| 3 | 챕터 순서 테스트가 ORDER BY 없는 구현을 걸러 내지 못한다 | TST-2 | 테스트 하나 |
| 4 | 질의 문장 검사기의 빈틈(잠금 세기, 별칭이 붙은 벡터 컬럼, 장면 테이블) | TST-3, TST-4, TST-6 | 정규식 셋과 검출기 테스트 |
| 5 | 경로 층의 로그 단언 | TST-5 | 경로 테스트 둘에 caplog 단언 |
| 6 | 책 ID를 로그에 남기지 않는다는 약속과 접근 로그의 어긋남 | SEC-1 | 약속을 좁히는 문구 수정, 또는 필터 확장과 실제 서버 출력 테스트 |
| 7 | `app/core/schemas.py`의 판정과 DEVELOPMENT 4.2절·가드의 어긋남 | ARC-1 | 문서 한 행, 또는 가드 한 줄과 가드 테스트 |
| 8 | E4 전역 규칙의 import 문장과 ADR-056의 어긋남 | ARC-2 | 문서 한 문장 |

## 이전 라운드 대조

해당 없음 (1차).

## 잘 된 것 (재검증 불필요)

- **관문:** 일곱 경로 모두 라우터 단위로 `require_user`나 `require_admin`이 걸린다. 관문은 경로 매개변수 검증(`PathInt`)과 저장소보다 먼저 돈다(security 실측: 쿠키 없이 `chapters/abc`는 401, user의 `versions/abc`는 403 ADMIN_ONLY이며, 두 경우 모두 저장소를 부르지 않았다). 비관리자는 책이 있든 없든 언제나 403이고, `PUBLIC_ROUTES`는 바뀌지 않았다.
- **독자용 경로:** `is_current` 버전만 읽는다. 장면, 캡션, 라벨, 옛 버전이 응답, 에러 `detail`, OpenAPI 예시 어디에도 새지 않는다. 400의 `detail`은 입력값을 되돌려 싣지 않는다.
- **OpenAPI(architecture와 behavioral이 각각 실측):**
  - 400은 번호를 받는 세 경로에만, 404는 목록을 뺀 다섯 경로에만 있다(ADR-057).
  - 422와 `HTTPValidationError`가 없다.
  - `PathInt`는 integer, 시각은 date-time 문자열이다.
  - 두 챕터 응답의 `paragraphs`가 같은 `Paragraph` 스키마를 가리키고, `app__`로 시작하는 스키마 이름이 없다.
- **API.md 4.5·4.6·4.11과의 필드 대조:** 필드 이름, 타입, null 가능 여부, required, 순서가 모두 맞는다. 계약에 없는 필드가 없다.
- **`PathInt`(correctness 실측):** 전각 숫자, 아랍 숫자, 위첨자, 공백, `--1`, `-`, `+1`, `1_0`은 400이다. 4300자리를 넘는 수도 정수로 읽는다. h11의 요청 줄 상한 때문에 파싱 비용이 DoS 경로가 되지 않는다.
- **`UtcDateTime`(correctness 실측):** 버림, UTC 변환, 초 단위 오프셋, 시간대 없는 값의 거부가 모두 맞다. JSON 모드에서만 문자열로 바뀐다.
- **담을 수 없는 값:** `_storable_text`와 `_storable_integer`가 U+0000, 서로게이트, 32비트 밖의 번호를 질의 전에 가려 404로 만든다. 엔진의 `hide_parameters=True`로 바인딩 값이 로그에 남지 않는다.
- **SQL:** 모두 파라미터 바인딩이고 SELECT만 보낸다. 벡터의 값을 고르지 않는다. 질의 수는 책 크기와 상관없다(독자용 각 1, 관리자용 1·1·3·2). 겹침 조건 `_SCENE_SPANS_CHAPTER`를 요약과 챕터 조회가 함께 쓴다.
- **의존 방향과 배치:** 두 service는 `app.core`만 import한다. `app/admin/`에서 `app.books`를 import하는 곳은 `router.py`와 `books_router.py`의 `app.books.repository`뿐이다. `app/core/`는 기능 폴더를 import하지 않는다. 새 의존성, `type: ignore`, `noqa`가 없다.
- **Epic 3과 금지사항:** 저장 기능과 묶음 적재 파일은 바뀌지 않았다. step0~6의 금지사항이 커밋별 파일 목록과 맞는다.
- **TDD 순서:** 7개 step 모두 RED 커밋이 구현 커밋보다 먼저 있다. 구현 커밋에서 테스트를 고친 두 곳은 단언을 강화한 것이다.
- **반증 조건:** step 반증 조건 대부분이 실측으로 빨개진다(겹침 `<`, 사용자 관문만 걸기, 관문 빼기, 최신 버전 읽기, 서로게이트와 32비트 하한). 빈틈은 위 TST 여섯 건이다.
- **시크릿:** Postman 컬렉션과 MANUAL의 SQL에 실제 비밀값이나 운영 주소가 없다.

## 이 리뷰가 판정하지 않은 것

- `testcase.md`의 "이 Epic에서 판정하지 않는 것" 전부. `last_position`이 언제나 `null`인 것, 독자에게 장면과 옛 버전이 없는 것, 페이지네이션, 옛 버전의 책 정보가 최신 값인 것, 문구, 캐시, 조회 시간이 여기에 든다.
- correctness가 참고로 남긴 두 가지. 둘 다 "적재 경로로는 만들 수 없는 상태의 책"이라 판정하지 않았다.
  - (a) `inspect_version`의 첫 질의와 둘째 질의 사이에 D-58의 SQL `DELETE FROM books`가 커밋되면, 빈 챕터 목록에 `max()`를 불러 500이 된다(`app/books/repository.py:451`).
  - (b) SQL로 현재 버전을 없애면 `inspect_books`의 `current_version_no`가 NULL이 되어 관리자 목록 전체가 500이 된다.
  - 장편 규모와 운영 데이터를 다루는 Epic(E6, 평가 자료 내보내기)이 이 코드를 다시 열 때 `max(..., default=...)`와 NULL 처리를 볼 만하다.
- `MANUAL.md`의 TC-4.3.10, TC-4.5.15(R1~R13, A1~A16, G1~G10)와, 합친 뒤에 확인하는 TC-4.5.14. 사람이 확인할 항목이다. G1~G10은 자동 테스트(TC-4.3.6, 4.3.7, 4.5.2, 4.5.10)가 이미 단언하므로, 사람에게 떠넘긴 미커버 항목은 없다. 다만 BEH-1을 고치면 A5의 라벨 값도 확인할 수 있도록 MANUAL에 값을 적는 것이 좋다.
- 기각한 sub-agent 지적 1건 (근거 불일치 0 · 범위 밖 0 · 중복 1). COR-1이 BEH-1과 같은 결함이라 BEH-1에 합쳤다.

<!-- verdict: critical=0 major=1 minor=9 -->
