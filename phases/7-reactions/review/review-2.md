# Epic 7 코드 리뷰 — 2차

대상 `feat-7-reactions` · `main...HEAD` (62파일, +11806/-97) · 커밋 `c77b4e7..4b4fdb9`
리뷰 일시 2026-12-14 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-7/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-033, 052, 054, 070, 072, 075~078) · `docs/API.md` 2.3·4.7·4.8절 · `phases/7-reactions/step*.md` · `phases/7-reactions/review/review-1.md`, `fix-1.md`

모델은 배정 조건에 따라 모두 opus로 두었다. diff가 1,000줄을 넘고, `app/core/ports.py`의 포트 정의와 `app/main.py`의 조립을 바꿨으며, 새 SQL과 새 상태 변경 경로를 더했기 때문이다. 다섯 차원의 결과는 Agent 도구의 반환값으로 받았다.

1차 리뷰 뒤(`6b25b14..HEAD`)의 변경은 테스트 세 파일(`7ca71ab`), 문서(`2f487bf`), 처분 기록(`4b4fdb9`)이다. `app/`과 `migrations/`는 바뀌지 않았다. 그래서 이번 라운드는 두 가지를 했다. 하나는 처분이 고쳤다는 것의 실효 확인이고, 다른 하나는 diff 전체를 새로 보는 것이다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 1 | ✅ |
| test coverage | 0 | 0 | 0 | ✅ |
| behavioral | 0 | 0 | 1 | ✅ |
| **합계** | **0** | **0** | **2** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: 가능하다. critical과 major가 없다. 1차의 major 2건(TST-1, TST-2)은 돌연변이 실측으로 닫힌 것을 확인했다. 다만 1차에서 사람 판단으로 넘긴 3건(COR-1, BEH-1, ARC-4)은 아직 정해지지 않았다. 이 3건은 이번 표에 다시 세지 않았다(아래 "이전 라운드 대조"). 그중 BEH-1은 승인하면 E7 문서의 목록을 고쳐야 하므로, PR을 올리기 전에 사람이 정하는 것이 좋다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 (All checks passed) |
| `ruff format --check` | exit 0 — 289파일 서식 일치 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 5326개 통과, 건너뜀 0, xfail 0 (181.69s). testcontainers의 PostgreSQL로 통합 테스트까지 돌았다. 경고 1건은 `.venv`의 `fastapi/testclient.py`가 내는 `StarletteDeprecationWarning`이다 |

`scripts/check.sh --all`의 전체 소요 시간은 192초다. 1차 때 5319개였던 테스트가 처분으로 7개 늘었다.

## 결함

### correctness

결함 없음.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/backlog/epic-6/E6-position.md:144`, `docs/backlog/epic-6/testcase.md:128`, `docs/backlog/epic-6/testcase.md:132` | CLAUDE.md "결정을 기록하는 규칙"(Epic 문서는 최신 결정만, 변경 경위 금지), D-42 | 1차 BEH-2의 처분이 낡은 값("여섯 개 이하", 11필드)을 규칙으로 남기고, 그 뒤에 "E7이 더해 ~가 됩니다"라는 경위를 붙였다. TC-6.4.29의 "`liked`를 뺀 필드가 `null`"도 `disliked`가 빠져 낡았다 | 세 자리를 그 자리에서 최신 값으로 고쳐 쓰고(일곱 문장, 열두 필드, `liked`와 `disliked`를 뺀 필드가 `null`), 이유는 ADR-077·078 링크로만 둔다 | 1차 BEH-2 |

#### ARC-1 상세

orchestrator가 세 자리를 직접 읽었다.

- **E6-position.md:144** — "`play`이면 여섯 개 이하이며 … 반응 기록 Epic(E7)이 … 한 문장을 더하므로, `play`는 일곱 개 이하가 됩니다"
- **testcase.md:128 (TC-6.4.29)** — "`track`은 … 정확히 … `liked`입니다. 반응 기록 Epic(E7)이 `null`이 아닌 `disliked`를 더해 열두 필드가 됩니다. 지정 곡 후보는 `title`, `artist`, `spotify_track_id`, `liked`를 뺀 필드가 `null`이고"
- **testcase.md:132 (TC-6.4.33)** — 144행과 같은 꼴

세 문장은 "E6에서는 X였고 E7이 Y로 바꿨다"는 변경 경위다. 같은 꼴을 1차 BEH-3("그 뒤에 ADR-078이 보충했습니다")과 Epic 5 1차 ARC-3이 경위로 판정했다. TC-6.4.29의 null 문장은 경위를 덧붙이는 방식 때문에 최신 상태(`disliked`는 `null`이 아님)와 어긋나게 되었다.

같은 브랜치의 다른 자리는 최신 값만 적는다. 예를 들어 `tests/recommendation/test_router.py:120`의 `TRACK_FIELDS`와 `tests/recommendation/test_router_integration.py:446`이 그렇다.

이 처분은 1차 리포트의 BEH-2가 제안한 대로 한 것이다. 1차 제안이 본보기로 든 E6:279의 `liked` 문장은 "이 Epic에서는 X, 실제 값은 E7이"처럼 Epic의 범위를 나누는 문장이었다. 그 꼴을 지금도 유효한 규칙(못 박을 것, TC의 합격 기준)에 옮기면서 경위가 되었다. 따라서 원인은 1차 리포트의 제안에 있다.

### test coverage

결함 없음. 1차 처분이 더한 테스트의 실효는 아래 "이전 라운드 대조"에 적었다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `app/playback/router.py:80-81`, `app/playback/router.py:16-17`, `app/core/json_body.py:72-84` | API §4.8(400: "경로의 `id`가 UUID가 아니면 `detail`의 `field`는 `id`"), E7 S7.3 못 박을 것(E7-reactions.md:193) | `id`가 UUID가 아닌데 본문도 틀리면, 400의 `detail`에 본문의 항목만 있고 `id` 항목이 없다 | 사람이 둘 가운데 하나를 고른다. API §4.8에 "본문도 틀리면 본문의 항목만 담길 수 있다"를 적거나, `json_body`가 경로의 오류도 함께 담도록 공통 층을 고친다(ADR-076의 범위) | — |

#### BEH-1 상세

sub-agent가 사본에서 실측한 결과다. 앱에는 실제 service와 가짜 포트를 끼웠다.

| 요청 (`POST /api/recommendations/abc/events`) | `detail` |
|---|---|
| 맞는 본문 | `[{field: "id"}]` |
| `position_ms: -1` | `[{field: "position_ms"}]` |
| `{"type": 1}` | `[type, position_ms]` |

세 응답 모두 400이다. 비교를 위해 본문을 경로 함수의 매개변수로 받는 FastAPI 앱에 같은 요청을 보냈더니, `id`와 본문의 항목이 함께 실렸다.

orchestrator가 코드로 원인을 확인했다. `json_body`의 `read_json_body`(`app/core/json_body.py:72`, `:81`)는 의존성 안에서 `RequestValidationError`를 바로 올린다. FastAPI는 하위 의존성을 먼저 풀고 그다음에 경로 매개변수를 검증하므로, `id`의 오류는 모이기 전에 버려진다.

이 일은 이 phase에서 처음 생긴다. 앞 Epic에서 `json_body`를 쓰는 경로(`position`, `last-position`)는 경로 매개변수가 `str`이라 경로 검증에서 실패하는 일이 없었다. UUID 경로 매개변수와 `json_body`를 함께 쓰는 경로는 이번이 처음이다.

그런데 TC-7.3.6은 "둘 다 틀린 요청도 `400`"이라고 상태 코드만 요구한다. 그래서 테스트는 초록이다. 결과도 상태 코드는 맞고 `detail`의 내용만 덜 담긴 것이며, 프론트엔드가 UUID가 아닌 `id`를 보내는 것은 프로그램의 실수일 때뿐이다. 그래서 minor로 두었다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | E6 문서 세 자리의 변경 경위를 최신 값으로 고쳐 씀 | ARC-1 | 문서 세 문장 |
| 2 | `id`와 본문이 함께 틀린 400의 `detail`에 `id`가 빠짐 | BEH-1 | 사람 판단. 계약에 한 문장을 적거나, `app/core/json_body.py`를 고치고 TC-7.3.6에 `detail` 단언을 더함 |
| 3 | (1차) 허용 목록 밖 앞 Epic 테스트의 수정을 승인하고 E7 목록에 기록 | 1차 BEH-1 | 사람 판단, E7 문서 한 줄 |
| 4 | (1차) 대상을 찾은 뒤 선곡 기록이 지워지면 500 | 1차 COR-1 | 사람 판단 |
| 5 | (1차) 대응하는 `app/` 파일이 없는 구조 테스트 파일 | 1차 ARC-4 | 사람 판단 |

## 이전 라운드 대조

| 1차 ID | 심각도 | 판정 | 근거 |
|---|---|---|---|
| TST-1 | major | 닫힘 | test-coverage가 사본에서 돌연변이를 넣어 실측했다. 마이그레이션의 `type` CHECK에 `'skipped'`를 더하면 `test_value_lists_of_the_checks_match_the_reaction_type_and_the_registry`(`tests/playback/test_models.py:496`)가 빨갛다. `likes`나 `dislikes` 한쪽에만 `'youtube'`를 더해도, CHECK를 `… OR type = 'skipped'`로 고쳐 써도 빨갛다. 판정 함수 `allowed_values`가 빈 집합을 돌려주게 하면 메타 테스트(`:478`)와 본 테스트가 함께 빨갛다. 비교는 `(열, 값 집합)`의 같음이다 |
| TST-2 | major | 닫힘 | `remove_dislike`의 쌍 조건이 곡 ID를 보지 않게 바꾸면, TC-7.2.4가 (6)에서 빨갛다(`tests/playback/test_repository.py:398-414`, 실측). 같은 고장을 `remove_like`에 넣으면 TC-7.2.3 (6)이 잡는다 |
| TST-3 | minor | 닫힘 | 실측: 저장소에서 첫 쌍만 넣거나 지우게 하면 TC-7.2.10(`test_repository.py:424`)이 빨갛다. 상태 넣기를 executemany로 바꿔도 TC-7.2.10이 빨갛다. service에서 `isdisjoint`를 `issuperset`이나 첫 쌍만 보는 것으로 바꾸면 TC-7.4.1의 쌍이 둘인 매개변수가 빨갛다 |
| ARC-1 | minor | 닫힘 | `docs/ADR.md:87`의 ADR-070 행이 `확정 (… ADR-078)`이다. `docs/ARCHITECTURE.md:611`에 ADR-078 링크가 있다 |
| ARC-3 | minor | 닫힘 | `docs/ADR.md:3609`가 "요청의 데이터베이스 세션 하나"로 고쳐졌다 |
| BEH-2 | minor | 다르게 터짐 | 처분이 E6 문서 세 자리에 "E7이 더해 ~가 됩니다"를 덧붙여, 낡은 값과 변경 경위가 남았다. 이번 ARC-1이다 |
| BEH-3 | minor | 닫힘 | `docs/backlog/epic-7/E7-reactions.md:35`가 "`position_ms`의 범위는 ADR-078에 있습니다"로 고쳐졌다 |
| COR-1 | minor | 미해결 (사람 판단 대기) | `app/`이 1차 뒤로 바뀌지 않았으므로 모양이 그대로다 |
| BEH-1 | minor | 미해결 (사람 판단 대기) | `tests/spotify/test_router.py`의 마지막 변경은 `3de5b30`(step 7) 그대로다. E7-reactions.md 120~128행의 목록에도 아직 이 파일이 없다 |
| ARC-4 | minor | 미해결 (사람 판단 대기) | `tests/playback/test_structure.py`가 그대로다 |

1차 처분에 RED 커밋이 없는 것은 타당하다. 고친 것이 모두 테스트의 결함(가짜 초록)이었고, `7ca71ab`은 `tests/`의 세 파일만 바꿨다. DEVELOPMENT.md 4.1절은 RED를 `app/` 아래의 로직에만 요구한다. 또 review-fix 스킬은 테스트의 결함을 돌연변이 반증으로 닫는다고 정한다.

fix-1의 "새로 발견한 것"은 모델의 `CheckConstraint` 글자를 마이그레이션과 견주는 테스트가 없다는 지적이었다. 이번 리뷰는 이것을 결함으로 올리지 않았다. DB는 마이그레이션으로만 만들고(`create_all` 없음), E7 문서와 testcase.md도 모델과 마이그레이션의 글자가 같기를 요구하지 않는다. DB의 CHECK와 코드의 목록은 TST-1의 새 테스트가 지킨다.

## 잘 된 것 (재검증 불필요)

- **1차 처분의 테스트**: TST-1, TST-2, TST-3을 고친 테스트는 모두 해당 가짜 구현에서 빨개진다(위 표, 실측). 대칭인 두 기능의 테스트에서 한쪽에만 빠진 단계가 남아 있지 않다. 곡은 TC-7.2.3 (5), 구간은 TC-7.2.4 (5), 쌍은 TC-7.2.3 (6)과 TC-7.2.4 (6)에서, 같은 종류의 다른 행이 남은 채로 지운다.
- **여러 행 `INSERT … ON CONFLICT DO NOTHING`**: 한 문장 안에 같은 쌍이 두 번 있어도 오류 없이 한 행이다(correctness 실측). CHECK `one_target` 때문에 한 행이 두 유니크에 함께 걸리는 일은 없다.
- **`find_reaction_states`의 `UNION ALL`**: likes의 곡과 쌍, dislikes의 구간과 쌍이 정확히 갈리고, 셋 가운데 둘이 빈 목록이어도 한 문장으로 맞게 읽는다. DB가 돌려주는 UUID와 `uuid.UUID`의 비교도 맞다(correctness 실측).
- **한 세션, 한 트랜잭션**: 반응 기록 경로의 두 저장소는 같은 데이터베이스 세션을 받는다(`targets._session is store._session`, correctness 실측). `add_event` 뒤에 커밋을 넣으면 TC-7.2.2, TC-7.3.11, TC-7.3.12가 빨개진다(test-coverage 실측).
- **관문, 출처 확인, 사용자 조건**: 1차의 판정이 그대로다. 관문은 경로와 본문의 검사보다 먼저 돈다. 다른 사용자의 기록과 없는 기록은 같은 404다. 두 DELETE와 상태 읽기에는 언제나 사용자 조건이 붙는다(security 재확인, 사본에서 112개 통과).
- **OpenAPI**: 새 경로에는 204, 400, 401, 403, 404, 500만 실리고, 422와 `HTTPValidationError`, `app__`가 붙은 스키마 이름이 없다. `PositionTrack.disliked`는 필수 boolean이다(architecture·behavioral 실측).
- **의존 방향**: `app/` 전체의 import를 AST로 훑었다. 기능 폴더 사이의 import는 모두 경로 파일이 다른 폴더의 저장소 의존성 함수를 가져오는 것이다(ADR-078).
- **선언과 실제**: index.json의 step summary가 적은 이름은 모두 있다. fix-1이 주장한 7건도 사실이다(behavioral 확인).
- **1차 리포트 표현의 정정**: 1차 "잘 된 것"의 "500의 추적에도 바인딩 값이 실리지 않는다"는 범위를 너무 넓게 잡았다. `hide_parameters=True`는 바인딩 값만 가리고, asyncpg 예외 문자열에 붙는 DB의 DETAIL은 가리지 않는다. 다만 E7의 문장이 낼 수 있는 DB 오류는 1차 COR-1의 외래 키 위반뿐이고, 그 DETAIL에는 UUID만 실린다(security 판독). 그래서 결함은 아니다.

## 이 리뷰가 판정하지 않은 것

- `docs/backlog/epic-7/testcase.md`의 "이 Epic에서 판정하지 않는 것"은 판정하지 않았다. 해당 항목은 다음과 같다.
  - 프론트엔드가 반응을 보내는 때와 재생 규칙
  - `position_ms`가 실제 재생 위치와 맞는지
  - CSV 내보내기의 형식(E9)
  - 서로 반대인 반응이 동시에 왔을 때 어느 쪽이 남는지
  - 응답 시간
  - 실제 Spotify로 재생하며 보내는 반응
- `phases/7-reactions/MANUAL.md`의 TC-7.4.10은 사람이 확인한다. 두 항목 모두 "테스트로 덮을 수 없는 이유"가 적혀 있다. TC-7.4.11(운영 확인)은 PR을 `main`에 합친 뒤의 일이다.
- 참고로 남기며, 결함으로 올리지 않은 것이 셋이다.
  - **`allowed_values`의 판정 방식**: `fullmatch`를 `search`로 바꿔도 메타 테스트가 초록이다. 다만 `pg_get_constraintdef`가 내는 실제 정의 가운데 이 차이에 걸리는 꼴이 없다(test-coverage).
  - **반응 기록의 로그**: 위치(`position_ms`)도 남긴다. E7 문서 119행의 목록에는 없지만 step5.md가 허용했고, 민감한 값이 아니다(behavioral).
  - **경로 `id`의 표기**: 대문자, 하이픈 없음, 중괄호, `urn:uuid:` 같은 변형도 같은 기록으로 받아 204다. 계약이 표기를 좁히지 않는다(behavioral).
- 1차가 참고로 남긴 `docs/ARCHITECTURE.md` 8절 ADR-075 문단의 폴더 목록(`app/playback/` 없음)은 그대로다. 다음에 8절을 고치는 Epic이 볼 일이다.
- 기각한 sub-agent 지적은 0건이다(근거 불일치 0 · 범위 밖 0 · 중복 0). 1차의 사람 판단 대기 3건은 sub-agent가 다시 올리지 않았고, 위 대조표에만 적었다.

<!-- verdict: critical=0 major=0 minor=2 -->
