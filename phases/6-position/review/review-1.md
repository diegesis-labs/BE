# Epic 6 코드 리뷰 — 1차

대상 `feat-6-position` · `main...HEAD` (154파일, +36,796/-194) · 커밋 `3178701..8faa58f` (91커밋)
리뷰 일시 2026-12-11 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
(diff가 1,000줄을 넘어 기본 배정을 낮추지 않았다. security는 새 경로의 관문, 쿠키, OAuth `state`, 토큰을 건드려서, architecture는 `app/core/ports.py`, `app/main.py`, `pyproject.toml`을 바꿔서 opus로 올렸다.)
근거 문서: `docs/backlog/epic-6/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-019, 033, 052, 054, 057, 068~076) · `docs/API.md`(2절, 4.5, 4.7, 4.11, 4.13절) · `docs/CONFIGURATION.md`(3.4, 3.7절) · `phases/6-position/step*.md`

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 3 | ✅ |
| test coverage | 0 | 2 | 2 | ⚠️ |
| behavioral | 0 | 0 | 0 | ✅ |
| **합계** | **0** | **2** | **6** | |

판정 기준: critical이 있으면 ❌, major만 있으면 ⚠️, minor 이하면 ✅, 돌지 않은 차원은 `미완`이다.

**phase를 닫아도 되는가**: critical은 없다. major 2건(TST-3, TST-2)을 닫은 뒤에 닫을 수 있다. 둘 다 구현은 맞고, 그 구현을 지켜야 할 테스트가 TC가 요구한 만큼 지키지 못하는 결함이다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0. 위반 0건(All checks passed) |
| `ruff format --check` | exit 0. 266파일 서식 맞음 |
| `pyright` | exit 0. 오류 0, 경고 0 |
| `pytest` | exit 0. 5,021개 통과, 건너뜀 0, xfail 0 (137.07s). testcontainers의 PostgreSQL로 통합 테스트도 실제로 돌았다. 경고 1건은 starlette TestClient의 httpx 지원 중단 경고로, 이 phase와 무관하다 |

`scripts/check.sh --all` 전체는 2분 27초 걸렸다.

orchestrator가 따로 잰 것도 있다. 임시 worktree에서 TST-2와 TST-3의 가짜 구현 두 개를 함께 넣고 `tests/` 전체를 돌렸다. **4,928개가 모두 통과했다**(134.70s). 같은 조건에서 `tests/recommendation`과 `tests/spotify`의 471개(통합 테스트 88개 포함)도 모두 통과했다. 임시 worktree는 지웠고, 원래 worktree는 바꾸지 않았다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `app/recommendation/repository.py:104`, `app/core/config.py:64` | 없음 | `RECOMMENDATION_TOP_K`에는 상한이 없는데, 선곡 기록은 한 문장의 INSERT(행마다 인자 9개)로 넣는다. 그래서 후보가 3,641개를 넘으면 asyncpg의 인자 상한(32,767)에 걸려 `play`가 언제나 500이 된다 | CONFIGURATION 3.4절과 설정 클래스에 현실적인 상한(`le=`)을 정한다. 상한을 두지 않기로 하면 그 한계를 문서에 적는다(사람 판단) | — |

### COR-1 상세

- correctness 리뷰어가 testcontainers의 PostgreSQL에서 `save_candidates`를 직접 불러 확인했다. 임베딩 후보 3,640개는 들어가고, 3,641개는 `$32769`까지 가서 `InterfaceError`로 실패한다.
- `search_segments`(`app/music/repository.py:513`)는 "설정에 상한이 없기 때문"이라며 큰 k를 32비트로 좁혀 받는다. 그런데 저장하는 쪽은 같은 k를 받지 못한다.
- 같은 레포의 묶음 적재(`app/music/repository.py:102`)는 이 상한을 알고 행을 나눠 넣는다.
- 실제로는 k와 구간 수가 모두 수천이어야 생기는 일이라 영향은 작다.
- CONFIGURATION 3.4절은 이 값을 "1 이상의 정수"로만 정했다. 그래서 상한을 두려면 문서를 먼저 고쳐야 한다. ADR-071의 한 문장 INSERT 규칙은 그대로 둔다.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-2 | minor | `app/spotify/service.py:59`, `app/spotify/service.py:65`, `app/spotify/router.py:180` | ARCHITECTURE §8(오류 배치) | `SPOTIFY_NOT_CONNECTED`와 쿠키 상수 셋이 service에 있다. 그런데 오류를 내는 것도 쿠키를 다루는 것도 router뿐이다. E6 T6.8.2가 이렇게 지시했고, 이 배치는 ARCHITECTURE 8절의 "오류는 그 오류를 내는 모듈에 둔다"와 어긋난다 | 상수와 `ErrorKind`를 router로 옮긴다. 지금 배치를 유지하려면 그 예외를 ARCHITECTURE 8절에 적는다 | — |
| ARC-3 | minor | `app/core/config.py:89-97` | DEVELOPMENT §4.2(선언 전용 파일) | 선언 전용 파일인 `config.py`의 `check_default_embedding_model`이 공백 판정(`if not value.strip(): raise`)을 직접 한다. 기존 `check_frontend_url`은 판정을 `app/core/frontend_url.py`에 맡긴다 | 판정을 `app/core/` 아래의 함수로 옮기고, validator는 그 함수를 부르기만 하게 한다 | — |
| ARC-6 | minor | `docs/backlog/epic-6/testcase.md:169`, `:168`, `:189` | D-17 / GLOSSARY("세션"을 단독으로 쓰지 않는다) | 169줄 TC-6.7.4는 수식어 없이 "지운 세션"이라고 썼다. 168줄과 189줄도 "데이터베이스 세션"을 한 번 쓴 뒤 "첫 세션", "새 세션"으로 줄여 썼다 | "데이터베이스 세션"으로 바꿔 쓴다 | — |

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-3 | major | `tests/spotify/test_router.py:340`, `:1283-1314`, `:1318-1346` (대상 `app/spotify/router.py:143`) | TC-6.8.19, DEVELOPMENT §3 규칙 7 | 경로 층의 TC-6.8.19 테스트는 콜백이 받은 `state`와 쿠키 값을 로그 검사에 넣지 않는다. 그래서 콜백 경로가 `state`와 쿠키를 로그에 남겨도 초록이다(실측) | `run_callback`이 콜백에 쓴 `Started`도 돌려주게 한다. 그리고 경로 층 TC-6.8.19 테스트의 `assert_absent`에 그 `state`와 쿠키를 넣는다 | — |
| TST-2 | major | `tests/recommendation/test_repository.py:436`, `:455` (대상 `app/recommendation/repository.py:69`) | TC-6.4.12, S6.4 못 박을 것 | 문장 수는 처음 세 호출만 센다. 그래서 찾은 모델의 이름과 ID를 메모리에 담아 두는 구현도 초록이다(실측). TC-6.4.12는 "모델의 목록을 메모리에 담아 두면 실패해야 합니다"라고 요구한다 | 같은 이름을 다시 찾는 호출도 문장 하나를 보내는지 센다. 아니면 모델을 지우고 다시 넣은 뒤 새 ID를 돌려주는지 단언한다 | — |
| TST-1 | minor | `phases/6-position/step3.md:29`, `step4.md:28`, `step14.md:35`, `step18.md:36` (커밋 `4a0693c`, `e6d6a0f`, `8c2ab33`, `6b5ded2`) | DEVELOPMENT §4.1 | step 3, 4, 14, 18은 `app/`의 로직(책 저장소, 관리자 라우터, 선곡 기록 저장소, 위치 알림 라우터)을 바꿨는데 RED 커밋이 없다. step 파일이 "RED 커밋을 따로 남기지 않는다"고 지시했다 | 소급해서 고치지 않는다. 다음 Epic의 step 설계부터 4.1절에 없는 사유로 RED를 빼지 않게 한다 | ARC-5 |
| TST-4 | minor | `tests/spotify/test_repository.py:305-306` | TC-6.7.3(테스트 자체의 결함) | 셋째 데이터베이스 세션이 `other`의 줄을 잠근 채로 `holder.update_refresh_token`과 `first.commit()`을 시간 상한 없이 기다린다. 그래서 `WHERE`를 뺀 틀린 구현이 들어오면 pytest 전체가 멈춘다(실측) | 두 호출을 `asyncio.wait_for(..., timeout=SAVE_TIMEOUT_SECONDS)`로 감싼다. 아니면 셋째 데이터베이스 세션을 먼저 커밋한다 | — |

### TST-3 상세

- **재현**: orchestrator가 임시 worktree에서 `finish_connect`(`app/spotify/router.py:143`)의 첫머리에 아래 한 줄을 넣고 돌렸다. `tests/` 전체 4,928개가 통과했다.

  ```python
  logger.warning("callback state=%s cookie=%s", query.get("state"), request.cookies.get(SPOTIFY_STATE_COOKIE))
  ```

- **원인**:
  - `run_callback`(`tests/spotify/test_router.py:340`)은 콜백에 쓴 `Started`(state와 쿠키)를 돌려주지 않는다.
  - `test_success_and_error_flows_log_no_secrets`가 `assert_absent`에 넣는 `started`는 다른 클라이언트에서 시작한 연결의 값이다.
  - `test_failed_callback_logs_the_kind_of_failure_without_secrets`는 `SECRETS`만 본다.
  - service 층의 테스트는 state를 보지만, 경로 층에는 지키는 테스트가 없다.
- **현재 코드**: security 리뷰어가 코드를 읽고 실제 서버(`python -m app`)로 띄워 확인했다. 지금의 콜백 경로는 이 값들을 로그에 남기지 않는다. 결함은 테스트가 이 상태를 지키지 못한다는 것이다.
- **major로 올린 이유**: TC-6.8.19의 합격 기준은 "로그와 본문에 … 쿠키의 `state` … 가 없습니다"이다. 이 TC를 단 테스트가 초록인데, 그 요구를 실제로는 보장하지 않는다. 그리고 지키지 못하는 것이 "반드시 지킬 규칙"(쿠키 값을 로그에 남기지 않는다)이다.

### TST-2 상세

- **재현**: orchestrator가 임시 worktree에서 `find_embedding_model_id`에 모듈 수준의 사전 캐시를 넣었다. 찾은 이름과 ID만 담고, 다음 호출부터는 질의 없이 그 값을 돌려주는 구현이다. `tests/recommendation`, `tests/spotify`, `tests/` 전체가 모두 통과했다.
- **원인**:
  - `recorded_statements`는 `m4`, `none-model`, `new4_before` 세 호출만 감싼다(`:455`의 `len(statements) == 3`).
  - 다시 부르는 `m4_again`(`:436`), `seeded`, `after_unstorable`은 세지 않는다.
  - 테스트의 독스트링은 "찾기는 호출마다 한 문장이다"라고 적었지만, 단언은 그만큼을 보지 않는다.
- **이런 구현이 들어왔을 때 터지는 경우**: README의 SQL로 예시 모델(`test-random`)을 지우고 다시 넣으면 모델의 ID가 바뀐다. 캐시는 낡은 ID를 돌려주고, `recommendations`의 외래 키에 걸려 서버를 다시 띄울 때까지 그 모델의 `play`가 모두 500이 된다.
- **major로 올린 이유**: S6.4는 "등록된 모델의 목록을 메모리에 담아 두지 않습니다"라고 못 박았고, TC-6.4.12는 그 위반을 실패로 잡으라고 요구한다. 그런데 TC를 단 테스트가 그럴듯한 위반 구현 하나를 통과시킨다. 처음 한 번에 목록 전체를 읽어 두는 캐시는 `new4_before`와 `new4_after`로 잡힌다.

### behavioral

결함 없음.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 경로 층의 TC-6.8.19 로그 검사에 콜백의 `state`와 쿠키를 넣는다 | TST-3 | 테스트 도우미의 반환값 하나와 `assert_absent` 몇 곳 |
| 2 | 모델을 이름으로 찾을 때 캐시가 들어오면 빨개지게 한다 | TST-2 | 테스트 한 곳에 `recorded_statements` 하나, 또는 지우고 다시 넣는 단언 몇 줄 |
| 3 | 잠금 테스트가 틀린 구현에서 멈추지 않게 시간 상한을 둔다 | TST-4 | 테스트 두 줄 |
| 4 | `RECOMMENDATION_TOP_K`의 상한을 정하거나 그 한계를 문서에 적는다 | COR-1 | CONFIGURATION 3.4절, 설정 클래스, 테스트 각각 몇 줄. 상한을 둘지는 사람이 정한다 |
| 5 | `config.py`의 공백 판정을 `app/core/`의 함수로 옮긴다 | ARC-3 | 함수 하나 옮기기 |
| 6 | `SPOTIFY_NOT_CONNECTED`와 쿠키 상수를 router로 옮기거나, 그 예외를 문서에 적는다 | ARC-2 | 상수 넷 옮기기, 또는 ARCHITECTURE 8절 한 문장 |
| 7 | testcase.md의 단독 "세션"을 "데이터베이스 세션"으로 바꾼다 | ARC-6 | 문서 세 줄 |
| 8 | RED를 빼는 step 설계를 다음 Epic부터 막는다(소급하지 않음) | TST-1 | 처분 기록에 한 줄 |

## 이전 라운드 대조

1차 리뷰라 대조할 라운드가 없다.

## 잘 된 것 (재검증 불필요)

- **관문과 출처 확인**: 새 경로 6개가 모두 관문(`require_user`)을 거치고, 공개 경로는 늘지 않았다. 쿠키 없이 깨진 JSON을 보내면 5경로 모두 `401`이고, `Origin`이 없는 `PUT`은 `403 ORIGIN_MISMATCH`이다. 순서는 출처 확인, 관문, 본문 읽기다(ADR-076, security 실측).
- **콜백의 쿼리**: Spotify 콜백의 `code`와 `state`는 uvicorn 접근 로그에서 쿼리가 떼어진 채 남는다. 500의 스택에도 남지 않는다(`python -m app`으로 띄워 실측, Epic 1 SEC-1 전례).
- **쿠키와 리디렉션**: state 쿠키는 `HttpOnly`, `SameSite=Lax`, `Path=/api/spotify`, `Max-Age=600`이고 `Secure`는 `FRONTEND_URL`의 스킴으로 정한다. `secure_equals`로 견주고 쿠키의 사용자와 현재 사용자를 대조한다. 리디렉션 주소는 `FRONTEND_URL`과 고정된 네 값으로만 만든다.
- **비밀값이 새는 길**: 어댑터는 httpx와 cryptography의 예외를 원인 체인 없이 포트의 예외로 바꾼다. 토큰 레코드는 `repr=False`이고, 엔진은 `hide_parameters=True`다. 실제 비밀값이나 실제 Client ID, 계정 ID가 diff에 없다.
- **ADR-075 경계**: import 금지를 전수 확인했다. `spotify_track_id`는 등록표, `*schemas.py`, `models.py`에만 있다. service 셋은 `app/core/`만 import한다.
- **테이블과 마이그레이션**: 모델 셋과 마이그레이션 셋이 ARCHITECTURE 6절, ADR-071, ADR-073과 컬럼, 타입, NULL, CHECK, FK, 인덱스까지 같다. downgrade는 자기 테이블만 지운다. DB 제약 테스트는 마이그레이션을 적용한 DB의 카탈로그를 읽는다. 마이그레이션만 바꾼 변이 7개가 모두 빨개졌다(Epic 5 4차 TST-1 전례).
- **문장 수**: 문장 수 기록기가 executemany를 매개변수 묶음마다 센다. 위치 알림은 `keep`이 2문장 이하, `play`가 6문장 이하다. 후보마다 INSERT하는 변이는 빨개졌다(Epic 5 TST-1 전례).
- **서명과 기록의 순서**: 서명이 기록보다 먼저 돈다. 서명이나 저장이 실패하면 실제 DB에 기록이 0행이다(TC-6.4.25, TC-6.4.34). 커밋은 응답 전에 일어나므로 기록 없이 후보가 나가는 길이 없다(ARCHITECTURE 1절).
- **토큰 경로의 잠금**: `FOR UPDATE`로 잠근다. 끊어진 연결은 지운 뒤 404를 응답으로 돌려주어 삭제가 커밋된다. 그 밖의 실패는 502이고 연결은 그대로다. 실제 데이터베이스 세션 두 개를 겹쳐서 확인했다(TC-6.8.12, TC-6.8.14).
- **장면 선택**: 겹친 문장 수, 직접 언급 장면, 시작 위치, 장면 ID 순으로 고르며 입력의 순서와 상관없다. 테스트는 장면 ID를 일부러 거꾸로 주며, 변이 6개가 모두 빨개졌다.
- **OpenAPI**: `play`와 `keep`은 `action`으로 갈래를 가르는 oneOf이고, 오류 응답의 목록이 S6.2, S6.4, S6.8과 같다. 새 경로에 422가 없고, 콜백의 쿼리는 `openapi_extra`로만 실렸다(실측).
- **앞 Epic의 테스트와 MANUAL**: 앞 Epic 테스트의 변경은 E6 문서 152~158줄의 허용 목록 안이고, 지운 단언은 더 강하게 바뀌었다. MANUAL.md의 다섯 항목은 모두 실제 R2, 실제 Spotify 계정, 사람의 귀가 있어야 볼 수 있다.

## 이 리뷰가 판정하지 않은 것

- **판정하지 않는 것**: `testcase.md`의 "이 Epic에서 판정하지 않는 것"에 든 항목이다.
  - 곡이 장면에 어울리는지
  - 프론트엔드의 재생 규칙, Premium이 아닌 계정, 자동 재생
  - 싫어요와 `liked`(E7), 사용자별 모델(E8)
  - 트랙 ID가 실제 곡인지
  - 같은 사용자의 위치 알림이 겹칠 때 후보 목록이 둘 생기는 것
  - 토큰의 실제 만료
  - 콘솔 설정 자체
  - 다른 스트리밍 서비스의 인증과 재생
  - 연결 여부 조회 경로, pgvector 어댑터, Embed가 없는 것
- **사람이 보는 것**: `MANUAL.md`의 TC-6.4.37(실제 R2로 위치 알림, 읽은 위치, 서명된 주소로 음원 듣기)과 TC-6.9.4(실제 Spotify 계정으로 연결, 재생, 끊기). PR을 합친 뒤에 보는 TC-6.9.5, TC-6.9.6(measure), TC-6.9.7도 판정하지 않았다.
- **응답 시간**: 측정 항목(TC-6.9.6)이므로 재지 않았다.
- **기각한 sub-agent 지적 3건**(근거 불일치 2, 범위 밖 0, 중복 1):
  - ARC-1(근거 불일치): `app/books/router.py:75`의 `get_reading_progress_store`가 ADR-033과 어긋난다는 지적이었다. 그러나 저장소의 구현체를 세션에서 만드는 의존성 함수 `get_books_repository`는 규칙대로 `app/books/repository.py:904`에 있다. 지적한 함수는 그 결과를 포트의 타입으로 좁혀 넘기기만 한다.
  - ARC-4(근거 불일치): `scripts/prod_env.py`가 `cryptography`를 import해서 ARCHITECTURE 8절과 어긋난다는 지적이었다. 그러나 E6 S6.6은 이 제약을 "`app/` 안에서"로 한정했고, `prod_env.py`가 `Fernet`으로 키를 가리도록 직접 지시했다. 두 `is_fernet_key`는 모두 같은 `Fernet(value)`에 판정을 맡기므로 기준이 갈라지지 않는다.
  - ARC-5(중복): RED 커밋 누락이다. TST-1에 합쳤다.
- **결과를 받은 방식**: 헤드리스 세션이라 sub-agent 다섯을 포그라운드로 띄웠고, 결과는 Agent 도구의 반환값으로 받았다. 다섯 차원이 모두 결과를 냈다.

<!-- verdict: critical=0 major=2 minor=6 -->
