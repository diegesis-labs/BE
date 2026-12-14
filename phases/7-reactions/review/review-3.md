# Epic 7 코드 리뷰 — 3차

대상 `feat-7-reactions` · `main...HEAD` (66파일, +12093/-97) · 커밋 `c77b4e7..b04c468`
리뷰 일시 2026-12-14 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-7/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-033, 052, 054, 070, 072, 075~078) · `docs/API.md` 2.2~2.4·4.7·4.8절 · `phases/7-reactions/step*.md` · `phases/7-reactions/review/review-1.md`, `fix-1.md`, `review-2.md`, `fix-2.md`

모델은 배정 조건에 따라 모두 opus로 두었다. diff가 1,000줄을 넘고, `app/core/ports.py`의 포트 정의와 `app/main.py`의 조립을 바꿨으며, 새 SQL과 새 상태 변경 경로를 더했기 때문이다. 다섯 차원의 결과는 Agent 도구의 반환값과 SendMessage로 받았다.

`app/`, `migrations/`, `README.md`는 1차 리포트(`6b25b14`) 뒤로 바뀌지 않았다. 2차 리포트(`f2cc41f`) 뒤의 변경은 처분 커밋 다섯 개다(`7c95035`, `046bcc3`, `063582f`, `917b259`, `8affc88`). 1차의 사람 판단 3건(COR-1, BEH-1, ARC-4)과 2차의 2건(ARC-1, BEH-1)을 고친 것이며, 문서와 테스트만 바뀌었다. 그래서 이번 라운드는 두 가지를 했다. 하나는 이 처분들의 실효 확인이고, 다른 하나는 diff 전체를 차원마다 새로 보는 것이다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 0 | ✅ |
| test coverage | 0 | 0 | 0 | ✅ |
| behavioral | 0 | 0 | 1 | ✅ |
| **합계** | **0** | **0** | **1** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: 가능하다. critical과 major가 없다. 남은 minor 1건(BEH-1)은 2차 BEH-1의 처분이 API.md와 testcase.md만 고치고, 같은 규칙을 적은 E7 문서의 한 줄과 경로 파일의 독스트링을 남긴 것이다. 동작은 사람이 정한 그대로이며, 고칠 것은 문장 두 곳이다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 (All checks passed) |
| `ruff format --check` | exit 0 — 289파일 서식 일치 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 5328개 통과, 건너뜀 0, xfail 0 (185.51s). testcontainers의 PostgreSQL로 통합 테스트까지 돌았다. 경고 1건은 `.venv`의 `fastapi/testclient.py`가 내는 `StarletteDeprecationWarning`이다 |

`scripts/check.sh --all`의 전체 소요 시간은 198초다. 테스트 수는 2차 처분이 끝났을 때의 5328개와 같다.

## 결함

### correctness

결함 없음.

### security

결함 없음.

### architecture

결함 없음. architecture가 올린 ARC-1은 behavioral의 BEH-1과 같은 결함이라 BEH-1에 합쳤다.

### test coverage

결함 없음.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `docs/backlog/epic-7/E7-reactions.md:194`, `app/playback/router.py:16-17` | API §4.8(`8affc88`이 더한 문장), CLAUDE.md "결정을 기록하는 규칙"(Epic 문서는 최신 결정만), D-20 | E7 S7.3 못 박을 것과 경로의 독스트링은 아직 "UUID가 아닌 `id`는 `detail`의 `field`가 `id`"라고 예외 없이 적는다. 그래서 `id`와 본문이 함께 틀린 경우에 API.md 4.8절, TC-7.3.6, 실제 응답과 어긋난다 | E7:194에 "본문도 틀리면 `detail`에는 본문의 항목만 담깁니다(API.md 4.8절)"를 더하거나 4.8절 링크로 바꾸고, `router.py:16-17`의 독스트링에도 같은 예외를 적는다 | ARC-1(합침), 2차 BEH-1 |

#### BEH-1 상세

orchestrator가 세 자리를 직접 읽었다.

- **`docs/API.md:947`** (2차 처분이 더함): "경로의 `id`와 본문이 함께 틀리면 `detail`에는 본문의 항목만 담기고 `id`의 항목은 담기지 않습니다."
- **`docs/backlog/epic-7/E7-reactions.md:194`**: "경로의 `id`는 UUID로 받고, UUID가 아니면 `400`이며 `detail`의 `field`는 `id`입니다."
- **`app/playback/router.py:16-17`**: "FastAPI가 UUID로 검증하므로 UUID가 아닌 id는 400 VALIDATION_ERROR이고 detail의 field가 id다."

behavioral이 별도 worktree에서 실측했다. 틀린 본문 16가지와 UUID가 아닌 `id` 5가지를 곱해 85개 요청을 보냈다. 본문이 틀린 요청에서는 하나도 빠짐없이 `detail`에 `id` 항목이 없었다. 맞는 본문에 틀린 `id`를 보내면 `field`는 정확히 `["id"]`였다. 즉 API.md 4.8절의 새 문장은 실제 동작과 맞고, E7:194와 독스트링이 그 예외를 담지 못한 것이다.

2차 리포트의 BEH-1은 위반 대상으로 API §4.8과 함께 E7 S7.3 못 박을 것(당시 193행, 1차 처분이 129행에 한 줄을 더해 지금은 194행)을 들었다. 처분 A는 API.md와 testcase.md만 고쳤다. 사람이 정한 동작(코드는 그대로)은 다시 열 대상이 아니다. 남은 일은 E7 문서 한 문장과 독스트링 한 문장을 맞추는 것이다. 닫힌 `step6.md`의 81행과 106행은 그 step의 지시 기록이므로 고치지 않는다.

minor로 둔 이유가 있다. TC-7.3.6이 실제 동작을 단언하므로 가짜 초록이 아니다. 또 E7만 읽고 판정하면 지금의 동작이 못 박을 것을 어긴 것처럼 보이지만, 사용자가 겪는 결과는 없다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | E7 S7.3 못 박을 것과 경로 독스트링에 `id`와 본문이 함께 틀린 경우의 예외가 없음 | BEH-1 | 문서 한 문장(`E7-reactions.md:194`)과 독스트링 한 문장(`app/playback/router.py:16-17`). 로직이 아니므로 RED 커밋은 필요 없다 |

## 이전 라운드 대조

| 라운드·ID | 심각도 | 판정 | 근거 |
|---|---|---|---|
| 2차 ARC-1 | minor | 닫힘 | `7c95035`. `E6-position.md:144`는 "일곱 개 이하"를, `epic-6/testcase.md:128`(TC-6.4.29)은 열두 필드와 "`liked`, `disliked`를 뺀 필드가 `null`"을, `:132`(TC-6.4.33)는 "일곱 문장 이하"를 적는다. 셋 모두 ADR 링크만 두고 "E7이 더해 ~가 됩니다"라는 경위는 없다(architecture·behavioral 확인, orchestrator가 diff로 재확인) |
| 2차 BEH-1 | minor | 미해결(일부) | `917b259`·`8affc88`. API.md 4.8절의 문장은 실측한 모든 경우에 맞다. JSON이 아닌 본문, 필드가 빠진 본문, 형식은 맞지만 범위 밖인 본문을 모두 보냈다. TC-7.3.6의 새 단언은 `field` 목록을 정확히 같음으로 견주므로, `id`가 섞이거나 본문을 경로 함수의 매개변수로 받게 바꾸면 실패한다(test-coverage 실측). 같은 `json_body`를 쓰는 다른 경로(`position`, `last-position`)는 경로 매개변수가 `str`이라 영향이 없다. 다만 E7:194와 경로의 독스트링이 남아 이번 BEH-1이 되었다 |
| 1차 COR-1 | minor | 닫힘 | `063582f`. 사람이 A(알려진 한계)로 정했다. 결정과 비교한 세 방식, 경위는 ADR-078에만 있고, E7:172는 지금의 동작과 ADR-078 링크만 담는다. 코드는 그대로다. correctness가 다시 확인한 바로는 첫 쓰기(`add_event`)에서 외래 키 위반이 나고, `get_db_session`이 되돌리므로 반응의 행과 상태는 남지 않는다. `app/`에는 `recommendations`를 지우는 문장이 없다. 그 500의 로그에는 UUID만 남는다(security 확인) |
| 1차 BEH-1 | minor | 닫힘 | `063582f`. E7:129의 항목은 "`get_playback_repository`를 덮어쓰는 줄과 그 import만큼"이다. 이 범위는 `3de5b30`이 `tests/spotify/test_router.py`에 더한 것과 같다. import 두 줄과 override 한 줄이며, 단언은 바뀌지 않았다(behavioral 확인) |
| 1차 ARC-4 | minor | 닫힘 | `046bcc3`. 옮긴 곳은 DEVELOPMENT.md 4.2절에 맞는다. `tests/playback/test_schemas.py`는 `app/playback/schemas.py`에 대응한다. 폴더나 `app/` 전체를 훑는 단언은 그 폴더의 `models.py` 테스트에 붙였으며, main에 같은 전례가 있다. 반증력은 세 차원이 따로 실측했다. test-coverage는 지운 파일과 `tests/playback/test_models.py`를 AST로 견줬고, 판정 함수, 그 메타 테스트, 판정 꼴 여덟과 넘길 꼴 일곱이 글자까지 같았다. 검출기 돌연변이 8개는 모두 메타 테스트를 빨갛게 했다. architecture는 돌연변이 10종을 넣었고, 이미 있던 단언이라 옮기지 않은 6건도 따로 넣었다. 모두 빨개졌다. 옮기지 않은 단언은 허용 목록 방식이라 원래 것보다 넓다 |
| 1차 TST-1·TST-2·TST-3 | major·major·minor | 닫힘 유지 | 2차에서 닫혔다. 해당 코드와 테스트는 2차 뒤로 바뀌지 않았다. test-coverage가 step 0과 step 4의 반증 조건을 다시 넣었을 때도 같은 테스트가 빨개졌다 |
| 1차 ARC-1·ARC-3·BEH-3 | minor | 닫힘 유지 | `docs/ADR.md:87`의 ADR-070 행, ADR-078의 "요청의 데이터베이스 세션 하나", E7:35가 그대로다 |

2차와 이번 처분에 RED 커밋이 없는 것은 타당하다. 고친 것이 문서와 테스트뿐이었다. DEVELOPMENT.md 4.1절은 RED를 `app/` 아래의 로직에만 요구한다.

## 잘 된 것 (재검증 불필요)

- **반증 조건 전체의 돌연변이 실측**: test-coverage가 별도 사본에 가짜 구현 79개를 넣었고, 모두 해당 테스트가 빨개졌다. 내역은 다음과 같다.
  - 마이그레이션 8개: 인덱스 추가, CASCADE 제거, `NULLS NOT DISTINCT`, BigInteger, downgrade가 일부만 지움, CHECK 제거와 변형
  - 대상 찾기 3개: 사용자 조건 제거, `FOR UPDATE`, 먼저 읽는 문장
  - 저장소 9개
  - 반응 `service` 7개
  - 경로와 요청 형식 7개
  - 위치 알림 11개
  - 가짜 6개
  - 검출기 8개
  - 1차 ARC-4와 2차 BEH-1 처분의 확인용 돌연변이
- **사용자 조건**: 사용자 조건은 다섯 곳에 있다. `find_reaction_target`의 SELECT, 두 DELETE, `find_reaction_states`의 두 SELECT다. security가 이 다섯을 하나씩 지우는 돌연변이를 넣었고, 다섯 번 모두 기존 테스트가 실패했다.
- **관문과 출처 확인**: 관문은 요청마다 DB에서 로그인 상태와 허용 목록을 확인하며, 경로의 `id`와 본문을 검사하기 전에 돈다. 출처 확인 미들웨어는 POST인 새 경로에도 걸린다. 요청 본문은 대상이나 사용자를 주장할 수 없다(security 판독).
- **SQL**: 모두 파라미터 바인딩이다. 동적으로 고르는 열 이름은 `RecommendationModel.__table__.c[field]` 하나뿐인데, 그 이름은 요청이 아니라 등록표에서 온다.
- **트랜잭션과 커밋 시점**: 두 저장소가 요청의 데이터베이스 세션 하나를 쓴다. 커밋은 응답을 보내기 전에 일어나므로, 커밋이 실패했는데 204가 나가는 경로가 없다(correctness·behavioral 판독).
- **경합과 교착**: 넣기는 충돌 대상 없는 `ON CONFLICT DO NOTHING`이고, 동시에 넣는 경우는 TC-7.2.5가 `pg_stat_activity`로 실제 대기까지 확인한다. 한 요청이 배타 잠금을 기다릴 수 있는 곳은 유니크 키 하나뿐이라 교착이 없다. asyncpg의 인자 수는 `top_k`가 최댓값이어도 약 7,300개로, 상한 32,767개보다 한참 작다(correctness 판독).
- **요청 형식의 경계값**: 중첩된 `Annotated`에서도 `BodyInt`의 strict와 범위가 합쳐진다. `"1"`, `true`, `1.0`, `-1`, `2147483648`, `"LIKED"`는 거부되고, `0`과 `2147483647`은 통과한다(correctness 실측).
- **의존 방향**: architecture가 `app/` 전체를 AST로 훑었다. 기능 폴더 사이의 import 8건은 모두 경로 파일이 다른 폴더의 저장소 의존성 함수를 가져오는 것이다. core에서 기능 폴더로, 기능 폴더에서 adapters로, 폴더 안에서 거꾸로 가는 import는 0건이다.
- **OpenAPI**: 새 경로에는 204, 400, 401, 403, 404, 500만 실린다. `HTTPValidationError`와 `app__` 접두는 없다. 문서의 422는 main에 이미 있던 `/api/admin/bundles`의 것이다(architecture 실측).
- **선택 로직 불변(D-75)**: `app/music`, `app/books`, `scene_choice.py`, `recommendation/models.py`는 main 대비 diff가 없다. CONFIGURATION, AI_CONTRACT, GLOSSARY, DECISIONS도 마찬가지다.
- **TDD 순서**: step 1, 3~7의 RED 커밋이 구현보다 먼저 있고, RED 커밋의 `app/` 변경은 스텁이나 배선뿐이다. 지운 단언은 근거가 있는 문장 수 상한 변경과 테스트를 옮긴 것뿐이다.

## 이 리뷰가 판정하지 않은 것

- `docs/backlog/epic-7/testcase.md`의 "이 Epic에서 판정하지 않는 것"은 판정하지 않았다.
  - 프론트엔드가 반응을 보내는 때와 재생 규칙
  - `position_ms`가 실제 재생 위치와 맞는지
  - CSV 내보내기의 형식(E9)
  - 서로 반대인 반응이 동시에 왔을 때 어느 쪽이 남는지
  - 응답 시간
  - 실제 Spotify로 재생하며 보내는 반응
- `phases/7-reactions/MANUAL.md`의 TC-7.4.10은 사람이 확인한다. TC-7.4.11은 PR을 `main`에 합친 뒤의 일이다. 리뷰를 하는 동안 작업 트리의 `MANUAL.md`에 커밋하지 않은 변경이 있었다. 사람이 진행 중인 TC-7.4.10 점검 기록(첫 항목의 체크와 관찰한 값, 표의 열 맞춤)이며, 이 리뷰는 그 파일을 판정하거나 고치지 않았다.
- 참고로 남기며, 결함으로 올리지 않은 것은 다음과 같다.
  - **TC-7.3.14의 테스트 표시**: testcase.md는 `unit`으로 적지만, 1차 ARC-4가 옮긴 단언 가운데 일부는 `pytestmark = integration`인 모듈에 들어갔다. `scripts/check.sh`와 CI는 표시로 테스트를 고르지 않으므로 실행에는 영향이 없다. 정적 검사를 통합 테스트 모듈에 둔 전례도 main에 있다(`tests/spotify/test_models.py`).
  - **2차 BEH-1의 근거가 놓인 곳**: 사람이 고른 A의 근거는 `fix-2.md`에만 있고 ADR에는 없다. 결정을 바꾼 것이 아니라 ADR-076이 낳은 지금의 동작을 설명하는 한 문장이므로, 사소한 계약 보충으로 다룬 처분과 맞다.
  - **`app/playback/`의 새 파일**: 이 폴더에 새로 만든 파일이 다른 기능 폴더를 import하는 것은 지금의 테스트가 잡지 못한다. 지운 `test_structure.py`도 고정 목록이었으므로, 이번 처분으로 약해진 것은 아니다.
  - **`fix-1.md` ARC-4 표의 줄 번호**: 지금과 다르다(`test_repository.py:844`·`:858`은 지금 `:912`·`:926`). 처분 때의 기록이다.
  - **`docs/ARCHITECTURE.md` 8절 ADR-075 문단**: 폴더 목록에 `app/playback/`이 없다. 1·2차의 참고 그대로이며, 다음에 8절을 고치는 Epic이 볼 일이다.
- architecture가 참고로 적은 "`tests/test_main_routes.py:309`의 주석이 경로 넷을 '세 경로'라고 센다"는 기각했다. 그 "세 경로"는 바로 앞의 "Spotify 연결"을 꾸미며, 실제로 그 세 경로(`connect`, `token`, `connection`)를 가리킨다.
- 기각한 sub-agent 지적은 2건이다(근거 불일치 1 · 범위 밖 0 · 중복 1). 중복은 ARC-1로, BEH-1과 같은 결함이라 behavioral에 합쳤다. 근거 불일치는 위의 "세 경로" 참고다.

<!-- verdict: critical=0 major=0 minor=1 -->
