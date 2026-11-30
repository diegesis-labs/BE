# Step 0: settings-env-file

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.1(T2.1.1과 "못 박을 것")
- `docs/backlog/epic-2/testcase.md` — TC-2.1.1, TC-2.1.2
- `docs/ADR.md` — **ADR-034**의 "환경변수 파일"
- `app/core/config.py` — 설정 클래스와 그 주석
- `tests/core/test_config.py` — `write_dotenv`와 `.env`를 쓰는 테스트들
- `tests/support/test_settings.py`, `tests/support/settings.py`, `tests/conftest.py` — `app_env` fixture가 개발자의 `.env`를 가리는 방법
- `.env.example`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

로컬의 환경변수 파일의 이름을 `.env`에서 `.env.local`로 바꾼다. 운영의 값은 `.env.prod`에 따로 두며, 앱은 이 파일을 절대 읽지 않는다(ADR-034).

### 1. 설정 클래스 — `app/core/config.py`

- `model_config`의 `env_file`을 `".env.local"` **하나**로 바꾼다.
- 주석을 고친다. 작업 경로의 `.env.local`을 읽는다는 것, 그리고 `.env.prod`(운영의 값)는 읽지 않는다는 것과 그 이유(개발자의 컴퓨터에서 로컬로 띄운 서버나 테스트가 운영의 데이터베이스에 붙으면 안 된다)를 적는다. `get_settings()`의 주석에 있는 `.env`도 `.env.local`로 고친다.

### 2. 견본 — `.env.example`

- 둘째 줄의 안내를 "이 파일을 `.env.local`로 복사한 다음 비어 있는 값을 채운다"로 고친다. 그리고 운영의 값은 `.env.prod`에 두며 그 형식은 `docs/CONFIGURATION.md`에 있다는 한 줄을 더한다. 값의 줄은 바꾸지 않는다.

### 3. 테스트 — `tests/core/test_config.py`, `tests/support/test_settings.py`

- `write_dotenv`가 `.env.local`에 쓰게 바꾸고, 모듈 독스트링과 주석의 `.env`를 `.env.local`로 고친다. 기존 테스트(`.env.example`을 복사해 읽는 테스트 포함)는 `.env.local`로 그대로 통과해야 한다.
- **TC-2.1.1**: 작업 폴더에 필수 값을 모두 담은 `.env.local`만 두고 `get_settings()`가 그 값을 가지는지 단언하는 테스트를 더한다. 기존 테스트가 이미 이것을 보면 그 테스트의 이름이나 독스트링에 TC-2.1.1을 적어 연결해도 된다.
- **TC-2.1.2**: 작업 폴더에 필수 값을 모두 담은 `.env`와 `.env.prod`를 두고(`.env.local`은 두지 않는다) `get_settings()`가 `database_url`이 없다는 `ValidationError`로 실패하는지 단언한다. 두 파일에 서로 다른 `PORT`를 적어, 어느 쪽 값도 읽히지 않았음을 오류의 내용(빠진 값이 `database_url`, `frontend_url`, `google_client_id`, `google_client_secret`임)으로 확인한다.
- `tests/support/test_settings.py`의 `developer_checkout`은 개발자의 파일을 `.env.local`로 만든다. "개발자의 파일이 읽힌다"는 전제의 단언이 그대로 성립해야 한다. `test_app_env_working_directory_is_empty`도 `.env.local`을 쓰게 고친다.
- 다른 테스트의 주석에 있는 `.env`(예: `tests/conftest.py`, `tests/test___main__.py`, `tests/test_main.py`, `tests/core/test_origin.py`, `tests/core/test_database.py`, `app/core/database.py`)도 `.env.local`로 고친다. 동작은 바꾸지 않는다.

### 4. 순서 — RED 커밋을 남긴다

1. TC-2.1.1과 TC-2.1.2의 테스트, `write_dotenv`의 변경을 먼저 하고, `config.py`는 그대로 둔다.
2. 테스트가 실패하는 것을 눈으로 확인한다.
3. `test(2-deploy): RED — 설정 클래스가 .env.local만 읽는다`로 커밋한다.
4. `config.py`를 고쳐 초록으로 만든다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_config.py tests/support/test_settings.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `env_file`이 `".env"`로 남아 있어도 초록이면 TC-2.1.1이 틀렸다.
- `env_file=(".env.local", ".env.prod")`나 `(".env", ".env.local")`로 해도 초록이면 TC-2.1.2가 틀렸다.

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

- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나, 만들거나, 옮기거나, 지우지 마라. 이유: 개발자의 비밀값이 든 파일이며, 무인 세션은 비밀값에 닿지 않는다(HARNESS.md 5절). 테스트의 파일은 임시 폴더에만 만든다.
- `compose.yaml`, `scripts/`, `README.md`, `docs/`를 고치지 마라. 이유: 다음 step들의 일이다.
- 설정값을 더하거나 빼지 마라. 이유: 이 step은 읽는 파일의 이름만 바꾼다.
- `gcloud`, `neon`, `gh`로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: Epic 전역의 못 박을 것.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
