# Step 5: login-check-prod-settings

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.4(T2.4.1과 "못 박을 것")
- `docs/backlog/epic-2/testcase.md` — TC-2.4.1, TC-2.4.2, TC-2.4.4, 그리고 "운영 로그인 점검의 테이블 상태"
- `docs/ADR.md` — **ADR-035**, ADR-026, ADR-027(쿠키의 `Secure`를 `FRONTEND_URL`로 정하는 것), ADR-031, ADR-032
- `docs/backlog/epic-1/E1-login-allowlist.md` — S1.7의 "못 박을 것"
- `docs/backlog/epic-1/testcase.md` — "로컬 로그인 점검의 테이블 상태"
- `scripts/login_check.py` — 전부. 특히 모듈 독스트링의 "지키는 것", `CheckSettings`, `resolve_settings`, `parse_dotenv`, `Args`/`_parser`/`parse_args`, `health_problems`, `login_redirect_problems`, `preflight`, `connect_read_only`, `LOGIN_SESSION_TTL`, `judge_allowed_after_login`, `BrowserWatch`, `_check_allowed`, `main`
- `tests/infra/test_login_check_judge.py`, `tests/infra/test_login_check_main.py`, `tests/infra/test_login_check_run.py` — 지금의 테스트가 `CheckSettings`와 판정 함수를 부르는 방법
- `app/core/config.py` — `login_session_ttl_hours`의 기본값과 `cookie_secure`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

로컬 로그인 점검 스크립트에 운영 모드(`--prod`)의 설정과 판정을 더한다. 대역 서버와 점검 전 확인의 요청을 HTTPS로 하는 일은 다음 step이 한다. 이 step이 끝나면 운영 모드의 설정을 정하고, 판정하고, 안내하는 순수 함수가 준비되어 있다.

### 1. 명령의 인자

- `--prod`: 운영 모드. 없으면 지금의 로컬 모드다.
- `--env-file PATH`: 운영 모드에서 읽을 파일. 기본값은 레포 최상위의 `.env.prod`.
- `--backend-url URL`: 운영 모드의 백엔드 주소(Cloud Run 서비스의 `https://…run.app`). 운영 모드에서 반드시 필요하다.
- `--env-file`이나 `--backend-url`을 `--prod` 없이 주면 인자 오류(종료 코드 2)다.
- `Args`에 모드와 두 값을 담는다.

### 2. 설정 — `CheckSettings`와 `resolve_prod_settings`

- `CheckSettings`가 운영 모드도 담도록 일반화한다. 점검이 쓰는 값은 대역 서버의 주소(`frontend_url`), 백엔드의 주소, 데이터베이스의 주소, 세션의 수명, 모드(운영인지)다. 사람에게 보여 줄 데이터베이스의 이름(로컬은 `localhost:포트`, 운영은 호스트 이름만)도 담는다.
- 로컬 모드의 값은 지금과 같아야 한다: 백엔드 `http://localhost:API_PORT`, 데이터베이스 `postgresql://diegesis:diegesis@localhost:DB_PORT/diegesis`, 수명 336시간. `resolve_settings`의 동작은 바꾸지 않는다.
- 새 함수 `resolve_prod_settings(dotenv: Mapping[str, str], *, backend_url: str) -> CheckSettings`:
  - **환경변수를 보지 않고** `dotenv`(`--env-file`을 `parse_dotenv`로 읽은 것)만 본다. 이유: 로컬의 셸에 남은 `FRONTEND_URL`이 운영의 값을 덮으면 운영의 서버와 다른 주소에 대역 서버가 뜬다.
  - `FRONTEND_URL`은 `https://localhost:포트`나 `https://127.0.0.1:포트`만 받는다(포트를 반드시 적는다). 경로, 쿼리, 사용자 정보가 붙으면 거절한다.
  - `backend_url`은 `https://호스트[:포트]`만 받는다. http, 경로, 쿼리, 사용자 정보가 붙으면 거절한다.
  - `DATABASE_URL`은 있어야 한다. `postgresql+asyncpg://`나 `postgresql://`로 시작해야 한다.
  - `LOGIN_SESSION_TTL_HOURS`가 있으면 양의 정수여야 하고 그 시간이 수명이다. 없으면 336시간이다.
  - 틀리면 키의 이름과 이유를 담은 `ValueError`. 메시지에 `DATABASE_URL`의 값(특히 비밀번호)을 담지 마라. `FRONTEND_URL`과 `backend_url`의 값은 담아도 된다.

### 3. 데이터베이스 — `connect_read_only`

- 읽기 전용 트랜잭션(`default_transaction_read_only=on`)은 그대로 둔다.
- 주소의 질의 문자열에 `ssl=<모드>`가 있으면 asyncpg가 알아듣는 `sslmode=<모드>`로 바꿔서 접속한다. 이유: asyncpg는 주소의 `ssl`을 TLS 설정이 아니라 서버 설정으로 넘긴다(실측: `postgresql://u:p@h/db?ssl=require`를 넘기면 `server_settings={'ssl': 'require'}`가 된다). 앱의 `DATABASE_URL`은 SQLAlchemy가 `ssl`을 asyncpg의 인자로 바꿔 주므로 `ssl=require` 꼴이다(ADR-034).
- 로컬의 주소(질의 문자열이 없음)는 지금처럼 접속한다.

### 4. 판정 — 모드를 받는다

- 세션의 수명은 모듈 상수가 아니라 설정의 값을 판정 함수에 넘겨 쓴다. 표와 다를 때의 문구의 "336시간"도 그 값으로 적는다. `LOGIN_SESSION_TTL` 상수는 로컬의 기본값으로 남겨도 된다(기존 테스트가 import한다).
- `judge_allowed_after_login`이 모드를 인자로 받는다(전역을 읽지 않는 순수 함수로 둔다).
  - `diegesis_session`: 운영 모드에서는 `Secure`가 **없으면**, 로컬 모드에서는 `Secure`가 **있으면** 표와 다른 것으로 보고한다.
  - `diegesis_oauth_state`: 이 점검에서 로그인 시작(`GET /api/auth/google/login`)의 응답이 이 쿠키를 심은 `Set-Cookie`의 `Secure`를 같은 규칙으로 판정한다. `BrowserWatch`가 이 점검에서 본, 그 쿠키를 심는(지우지 않는) `Set-Cookie`의 속성을 판정에 넘기는 식으로 한다. 운영 모드에서 그런 `Set-Cookie`를 보지 못했으면 표와 다른 것으로 보고한다. 로컬 모드에서 보지 못한 경우는 지금처럼 보고하지 않는다.
- 다른 시점과 점검 2의 판정은 바꾸지 않는다.

### 5. 점검 전 확인의 안내 — 운영 모드의 고치는 방법

운영 모드에서는 compose의 명령 대신 운영에 맞는 고치는 방법을 보여 준다. 판정은 같다.

- 백엔드가 응답하지 않음: `--backend-url`이 Cloud Run 서비스 `diegesis-be`의 주소인지, 서비스가 반영되었는지(README의 운영 절차) 확인하라는 안내.
- `redirect_uri`가 다름: `.env.prod`의 `FRONTEND_URL`을 고치고 `uv run python -m scripts.prod_env`로 반영하라는 안내. 이 스크립트가 읽은 파일과 운영의 서버가 다른 값을 쓰고 있다는 뜻이다.
- `client_id`가 비어 있음: `.env.prod`에 Google 클라이언트의 값을 넣고 `scripts.prod_env`로 반영하라는 안내.
- 데이터베이스를 읽지 못함: "운영의 데이터베이스(<호스트>)를 읽지 못했다: <예외의 이름>"과, `.env.prod`의 `DATABASE_URL`과 Neon 프로젝트를 확인하라는 안내. 예외의 메시지는 출력하지 않는다(지금처럼 이름만).
- 상태를 맞추는 SQL: 접속 방법을 compose의 `psql` 대신 "Neon 콘솔의 SQL Editor"로 안내한다. SQL은 보여 주기만 하고 실행하지 않는다.
- 안내의 문구를 만드는 함수에 모드를 넘긴다. 로컬 모드의 문구는 바꾸지 않는다.

### 6. `main`

- `--prod`이면 `--env-file`을 읽어 `resolve_prod_settings`로 설정을 정한다. 파일이 없거나 설정이 틀리면 지금처럼 "설정을 읽지 못했다"와 이유를 출력하고 3으로 끝난다.
- 처음에 출력하는 설정 줄은 운영 모드에서 `FRONTEND_URL`, 백엔드의 주소, 데이터베이스의 호스트 이름, 세션의 수명을 보여 준다. `DATABASE_URL` 전체나 사용자 이름과 비밀번호는 보여 주지 않는다.
- 그 뒤의 흐름(점검 전 확인 → 점검)은 로컬과 같다. 백엔드와 대역 서버를 HTTPS로 하는 것은 다음 step이 한다.

### 7. 테스트

- 운영 모드의 테스트는 새 파일 `tests/infra/test_login_check_prod.py`에 둔다. 이유: Epic 1의 테스트 파일은 단언을 바꾸지 않고 그대로 통과해야 하며, 그것을 눈으로 확인하기 쉽게 한다.
- **TC-2.4.1**: `resolve_prod_settings`에 testcase.md의 값들을 준다. `https://localhost:5173`과 https의 백엔드만 받고 나머지는 `ValueError`(이유에 키의 이름)다. 수명은 값이 있으면 그 값, 없으면 336시간이다. 환경변수(`monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")`)가 결과를 바꾸지 않는다. 그리고 `connect_read_only`가 `ssl=require`를 `sslmode=require`로 바꿔 넘기는지(`asyncpg.connect`를 가짜로 바꿔 받은 DSN과 `server_settings`를 기록), 읽기 전용 설정이 그대로인지 단언한다. 로컬 모드의 설정(`resolve_settings`)이 Epic 1과 같은지도 단언한다.
- **TC-2.4.2**: 로그인 후의 판정에 `Secure`가 있는 것과 없는 `diegesis_session`, 그리고 로그인 시작이 심은 `diegesis_oauth_state`의 같은 두 경우를 운영 모드와 로컬 모드로 준다. 네 조합마다 보고하는지 안 하는지를 단언한다. 운영 모드에서 로그인 시작의 `Set-Cookie`를 보지 못한 경우도 단언한다.
- **TC-2.4.4**: 운영 모드에서 `main`의 설정 출력, 점검 전 확인이 어긋났을 때의 출력, 데이터베이스에 닿지 못했을 때의 출력(`precheck`가 `asyncpg`의 예외를 내게 한다)을 `capsys`로 받아, `DATABASE_URL`의 비밀번호(`s3cr3t-db-password` 같은 찾기 쉬운 가짜 값)와 사용자 이름이 없음을 단언한다. 네트워크와 데이터베이스에 닿는 함수는 `tests/infra/test_login_check_main.py`처럼 monkeypatch로 가짜로 바꾼다. `.env.prod`는 `tmp_path`에 만들어 `--env-file`로 넘긴다.
- 기존 테스트가 `CheckSettings`를 만드는 곳이 바뀐 생성 방법 때문에 고쳐야 하면 그 줄만 고친다. 단언은 바꾸지 않는다.

### 8. 순서 — RED 커밋을 남긴다

1. 인자와 `resolve_prod_settings`의 시그니처, 판정 함수의 새 인자만 두고(본문은 `NotImplementedError`나 지금의 동작), TC-2.4.1, TC-2.4.2, TC-2.4.4의 테스트를 먼저 쓴다.
2. 테스트가 실패하는 것을 눈으로 확인한다.
3. `test(2-deploy): RED — 점검 스크립트가 운영 모드의 설정과 Secure를 판정한다`로 커밋한다.
4. 구현해서 초록으로 만든다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_login_check_prod.py tests/infra/test_login_check.py tests/infra/test_login_check_judge.py tests/infra/test_login_check_main.py tests/infra/test_login_check_observe.py tests/infra/test_login_check_precheck.py tests/infra/test_login_check_run.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 운영 모드가 `http://localhost:5173`의 `FRONTEND_URL`을 받아도 초록이면 TC-2.4.1이 틀렸다.
- 운영 모드가 환경변수의 `FRONTEND_URL`을 읽어도 초록이면 TC-2.4.1이 틀렸다.
- 판정이 모드를 보지 않고 언제나 `Secure`를 요구하거나 언제나 받아들여도 초록이면 TC-2.4.2가 틀렸다.
- `diegesis_oauth_state`의 `Secure`를 보지 않아도 초록이면 TC-2.4.2가 틀렸다.
- 설정 줄에 `DATABASE_URL` 전체를 출력해도 초록이면 TC-2.4.4가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. `git log --oneline`에 RED 커밋이 구현 커밋보다 먼저 있는지 확인한다.
3. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
4. 결과에 따라 `phases/2-deploy/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 점검 스크립트를 실행하지 마라(`--help` 제외). 운영의 백엔드나 Neon에 접속하지 마라. 이유: 실제 Google 계정과 사람이 필요한 점검이며, 무인 세션은 운영의 자격 증명에 닿지 않는다.
- 점검 스크립트가 `app/`을 import하게 하지 마라. 이유: 모듈 독스트링의 "지키는 것"이다. 서버의 코드를 끌어오면 서버를 거치지 않은 것을 확인하게 된다.
- 데이터베이스에 쓰는 SQL을 실행하는 코드를 쓰지 마라. 읽기 전용 연결을 바꾸지 마라. 이유: 운영의 데이터를 바꾸면 안 된다(Epic 전역의 못 박을 것).
- 쿠키의 값, `DATABASE_URL`의 사용자 이름과 비밀번호를 출력하거나 예외의 메시지에 담지 마라. 이유: 운영의 자격 증명이 터미널과 기록에 남는다.
- 브라우저를 자동화하는 도구를 쓰거나 의존성을 더하지 마라. 이유: ADR-031.
- 로컬 모드의 판정과 안내의 문구를 바꾸지 마라. Epic 1의 테스트의 단언을 바꾸지 마라. 이유: S2.4의 못 박을 것.
- 대역 서버와 `_http_get`, `_Backend`를 HTTPS로 바꾸지 마라. 이유: 다음 step의 일이다.
- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나 만들지 마라. `gcloud`, `neon`, `gh`로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: Epic 전역의 못 박을 것.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
