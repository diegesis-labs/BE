# Step 1: env-local-tooling

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.1(T2.1.2와 "못 박을 것")
- `docs/backlog/epic-2/testcase.md` — TC-2.1.3, TC-2.1.4
- `docs/ADR.md` — **ADR-034**의 "환경변수 파일"
- `app/core/config.py` — 이전 step에서 `env_file`이 `.env.local`이 되었다
- `scripts/login_check.py` — `DOTENV_PATH`, `COMPOSE_UP`, `PSQL`, 그리고 `.env`를 말하는 안내 문구(모듈 독스트링, `_parser()`의 epilog, 점검 전 확인의 `fix` 문구들)
- `tests/infra/test_login_check_main.py`, `tests/infra/test_login_check_run.py` — `DOTENV_PATH`를 바꿔 끼우는 방법
- `scripts/compose-smoke.sh` — `ENV_FILE_SEARCH`와 (5) 검사
- `tests/infra/test_compose_smoke.py` — 가짜 스택으로 (5) 검사를 시험하는 테스트들
- `tests/infra/test_dockerignore.py`, `.dockerignore`
- `compose.yaml` — `${...}`의 값을 compose가 어디서 읽는지(주석)
- `README.md` — "로컬에서 서버 띄우기", "알아 둘 것", "로컬에서 Google 로그인 점검하기"

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

compose는 이름이 정확히 `.env`인 파일만 저절로 읽는다. 로컬의 파일이 `.env.local`이 되었으므로, compose를 쓰는 명령과 그 명령을 안내하는 곳에 `--env-file .env.local`을 붙이고, compose처럼 값을 정하는 점검 스크립트도 `.env.local`을 읽게 한다. 그리고 이미지에 비밀값 파일이 들어가지 않았는지 보는 스모크의 검사를 `.env.local`과 `.env.prod`까지 넓힌다.

### 1. 점검 스크립트 — `scripts/login_check.py`

- `DOTENV_PATH`를 레포 최상위의 `.env.local`로 바꾼다. 상수의 주석도 고친다(compose에 `--env-file .env.local`로 넘기는 파일).
- `COMPOSE_UP`을 `docker compose --env-file .env.local up --build -d --wait`로 바꾼다. `PSQL`은 `.env.local`이 없어도 동작하므로 바꾸지 않아도 된다. 다만 compose가 `.env.local`의 `DB_PORT`를 알아야 하는 명령이면 같은 옵션을 붙인다.
- 사람에게 보이는 문구에서 `.env`를 `.env.local`로 고친다. 예: `cp .env.example .env` → `cp .env.example .env.local`, "compose는 이 두 값을 .env에서 서버에 넘긴다" → `--env-file .env.local`로 넘긴다는 뜻으로.
- 판정과 동작은 바꾸지 않는다.
- **TC-2.1.3**: `DOTENV_PATH`가 레포 최상위의 `.env.local`인지(이름과 위치), 그리고 서버를 띄우라는 안내(`health_problems`의 `fix` 등 `COMPOSE_UP`을 쓰는 곳)에 `--env-file .env.local`이 들어 있는지 단언하는 테스트를 `tests/infra/test_login_check_main.py`(또는 알맞은 기존 파일)에 더한다.

### 2. compose 스모크 — `scripts/compose-smoke.sh`

- `ENV_FILE_SEARCH`가 `.env`뿐 아니라 `.env.local`과 `.env.prod`라는 이름의 파일도 찾게 한다. 이 세 이름만 찾는다. `.env.`로 시작하는 모든 파일로 넓히지 마라. 이유: 설치된 라이브러리 안에 `.env.example` 같은 견본이 들어 있을 수 있고, 그것은 비밀값이 아니다.
- (5) 검사의 주석과 메시지를 세 이름에 맞게 고친다. 스모크가 확인하는 것은 여전히 다섯 가지다.
- **TC-2.1.4**: `tests/infra/test_compose_smoke.py`의 `test_script_fails_when_env_file_is_anywhere_in_image`(또는 새 테스트)에 `.env.local`과 `.env.prod`를 이미지의 여러 위치에 둔 경우를 더하고, 스모크가 실패하며 찾은 위치를 알리는지 단언한다.
- `tests/infra/test_dockerignore.py`의 `test_env_files_are_excluded_from_build_context` 매개변수에 `.env.prod`를 더한다. `.dockerignore`는 이미 `.env.*`를 빼므로 고치지 않아도 된다.

### 3. README — `README.md`

- "로컬에서 서버 띄우기"와 "로컬에서 Google 로그인 점검하기"의 compose 명령에 `--env-file .env.local`을 붙인다. `.env.local`이 없을 때에는 그 옵션 없이 띄운다는 것(compose는 없는 `--env-file`에서 실패하며, 옵션 없이 띄우면 기본값으로 뜬다)을 한 문장으로 적는다.
- `cp .env.example .env`와 `.env`를 가리키는 문장을 `.env.local`로 고친다. "알아 둘 것"에서 compose가 `.env`의 세 값을 넘긴다는 문장도 `--env-file .env.local`로 넘긴다는 뜻으로 고친다.
- 운영 절차는 이 step에서 쓰지 않는다(마지막 step의 일).

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_login_check_main.py tests/infra/test_compose_smoke.py tests/infra/test_dockerignore.py -v
scripts/compose-smoke.sh
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `ENV_FILE_SEARCH`가 `.env`라는 이름만 찾아도 초록이면 TC-2.1.4가 틀렸다.
- `DOTENV_PATH`가 `.env`로 남아 있어도 초록이면 TC-2.1.3이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. `scripts/compose-smoke.sh`는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/2-deploy/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나, 만들거나, 옮기거나, 지우지 마라. 이유: 개발자의 비밀값이 든 파일이며, 무인 세션은 비밀값에 닿지 않는다(HARNESS.md 5절).
- `compose.yaml`에 `env_file:`을 더하지 마라. 이유: `tests/infra/test_compose.py`가 금지하며, 개발자의 `DATABASE_URL`(localhost)이 컨테이너 안의 주소를 덮어쓴다.
- compose 스모크가 `--env-file /dev/null`로 도는 것을 바꾸지 마라. 이유: CI에는 `.env.local`이 없고, 스모크는 Google의 값 없이도 통과해야 한다.
- 점검 스크립트의 판정, 대역 서버, 운영 모드를 건드리지 마라. 이유: 운영 모드는 뒤의 step의 일이다.
- `gcloud`, `neon`, `gh`로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: Epic 전역의 못 박을 것.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
