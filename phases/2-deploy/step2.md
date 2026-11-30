# Step 2: prod-env-sync

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.2
- `docs/backlog/epic-2/testcase.md` — S2.2 절의 머리말("올바른 `.env.prod`")과 TC-2.2.1부터 TC-2.2.5
- `docs/ADR.md` — **ADR-034**의 "결정"(데이터베이스, 운영 값), ADR-015
- `docs/DECISIONS.md` — D-40(마이그레이션을 서버와 같은 이미지의 일회성 실행으로 둔다)
- `app/core/config.py` — 설정 클래스의 필드, `check_frontend_url`, `model_config`
- `compose.yaml` — `migrate` 서비스의 `command`와, 마이그레이션도 서버와 같은 값을 받는 이유(주석)
- `Dockerfile` — 이미지의 작업 폴더, `PATH`, 포트
- `scripts/login_check.py` — `parse_dotenv`(이 step에서 `.env.prod`를 읽는 데 그대로 쓴다)
- `tests/infra/test_login_check_main.py` — 스크립트를 import해서 시험하는 방법

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

운영의 값을 `.env.prod`에서 읽어 확인하고, Secret Manager에 올려 Cloud Run의 서비스와 마이그레이션 Job에 거는 스크립트 `scripts/prod_env.py`를 만든다. 사람이 자기 컴퓨터에서 실행하는 스크립트이며, CI와 무인 세션은 실행하지 않는다.

### 1. 실행하는 방법과 상수

```bash
uv run python -m scripts.prod_env                      # 레포 최상위의 .env.prod를 반영한다
uv run python -m scripts.prod_env --env-file PATH      # 다른 파일을 반영한다
uv run python -m scripts.prod_env --image docker.io/<이름>/diegesis-be:sha-<40자리 16진수>   # 서비스나 Job이 없을 때
```

- `python -m`으로 실행한다. 이유: `app.core.config`와 `scripts.login_check`를 import해야 하는데, `python scripts/prod_env.py`로 실행하면 레포 최상위가 import 경로에 없다. 모듈 독스트링에 이 실행 방법과 그 이유를 적는다.
- 운영의 리소스 이름은 모듈 최상위의 상수로 둔다. 다음 step의 `scripts/cloud-run-deploy.sh`가 같은 값을 쓰고, 그 뒤의 step이 둘이 같은지 시험한다.

```python
PROJECT = "diegesis-front"
REGION = "asia-southeast1"
SERVICE = "diegesis-be"
JOB = "diegesis-be-migrate"
RUNTIME_SERVICE_ACCOUNT = "be-run@diegesis-front.iam.gserviceaccount.com"
SECRET_PREFIX = "diegesis-be-"          # 시크릿의 이름은 SECRET_PREFIX + 키 (예: diegesis-be-DATABASE_URL)
DEFAULT_ENV_FILE = <레포 최상위>/".env.prod"
```

### 2. 실행기 — gcloud를 부르는 자리는 하나다

```python
@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str

class Runner(Protocol):
    def __call__(self, args: Sequence[str], *, stdin: str | None = None) -> CommandResult: ...

def subprocess_runner(args: Sequence[str], *, stdin: str | None = None) -> CommandResult: ...
def main(argv: Sequence[str] | None = None, *, runner: Runner = subprocess_runner) -> int: ...
```

- gcloud는 `runner`로만 부른다. `subprocess`를 부르는 곳은 `subprocess_runner` 하나다.
- 모든 gcloud 명령에 `--project` (`PROJECT`)를, Cloud Run 명령에는 `--region` (`REGION`)도 붙인다. 이유: 사람의 gcloud 기본 설정에 기대지 않는다.

### 3. 순서 — 확인이 끝나기 전에는 아무것도 부르지 않는다

1. **파일 확인** (실행기를 부르지 않는다). `--env-file`을 `scripts.login_check.parse_dotenv`로 읽고 아래를 모두 확인한다. 틀린 것이 하나라도 있으면 틀린 키의 이름과 이유를 모두 출력하고 2로 끝난다.
   - 필수 키(`DATABASE_URL`, `FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`)가 있고 값이 비어 있지 않다. 다른 키도 값이 비어 있으면 안 된다.
   - Cloud Run이 정하는 이름(`PORT`, `K_`로 시작하는 이름, `CLOUD_RUN_`으로 시작하는 이름)이 없다.
   - 모든 키가 설정 클래스의 필드에 대응하는 이름이다(`PORT`는 위에서 거절). 오타 난 키는 설정 클래스가 조용히 무시하므로(`extra="ignore"`) 여기서 잡는다.
   - `DATABASE_URL`은 `postgresql+asyncpg://`로 시작하고, 질의 문자열에 `ssl=require`가 있고, `sslmode`와 `channel_binding`이 없으며, 호스트에 `-pooler`가 없다. 이유는 ADR-034의 "데이터베이스"에 있다(asyncpg는 앞의 두 인자를 받지 않고, 연결 풀러를 거치지 않는다).
   - `FRONTEND_URL`은 `https://`로 시작한다.
   - 설정 클래스(`app.core.config.Settings`)가 그 값들을 받는다. 이때 설정 클래스는 **`.env.prod`의 값만** 보아야 한다. 프로세스의 환경변수와 작업 폴더의 `.env.local`이 확인의 결과를 바꾸면 안 된다. 설정 클래스 자체(`config.py`)는 고치지 말고, 이 스크립트 안에서 값을 읽는 곳을 init 인자 하나로 좁힌 하위 클래스 등으로 해결한다.
   - 검증 오류의 메시지를 그대로 출력하지 마라. 이유: pydantic의 오류에는 입력값이 들어갈 수 있다. 키의 이름과 이유만 출력한다.
2. **인자 확인** (실행기를 부르지 않는다). `--image`가 있으면 `docker.io/<이름>/<저장소>:sha-<40자리 소문자 16진수>` 꼴이어야 한다. 아니면 2로 끝난다. `latest`는 받지 않는다.
3. **현재 상태 조회** (읽기만 하는 명령). 서비스, Job, 시크릿이 있는지와 시크릿마다 최신 버전의 번호와 값을 조회한다.
   - "없음"은 성공한 조회의 빈 결과로만 판단한다(`gcloud run services list --filter=...`, `gcloud run jobs list --filter=...`, `gcloud secrets list --filter=...` 처럼). 조회 명령이 실패하면 그 명령(인자)과 표준 오류를 출력하고 1로 끝난다. 이유: 인증이 만료되어 실패한 조회를 "없음"으로 읽으면 이미 있는 서비스를 다시 만들려 든다.
   - 서비스나 Job 가운데 하나라도 없는데 `--image`가 없으면, 무엇이 없고 `--image`가 필요하다고 출력하고 2로 끝난다. 이 경우 바꾸는 명령은 하나도 부르지 않는다.
4. **시크릿** — 키마다:
   - 시크릿이 없으면 만든다(`gcloud secrets create <이름> --replication-policy=automatic`).
   - 최신 버전이 없거나 그 값이 `.env.prod`의 값과 다르면 새 버전을 올린다: `gcloud secrets versions add <이름> --data-file=-`, 값은 **실행기의 `stdin`으로만** 넘긴다.
   - 값이 같으면 새 버전을 올리지 않는다.
   - `RUNTIME_SERVICE_ACCOUNT`에 `roles/secretmanager.secretAccessor`를 준다(`gcloud secrets add-iam-policy-binding`). 이미 있어도 다시 불러도 된다(멱등).
   - 키마다 반영할 숫자 버전을 정한다(새로 올렸으면 그 버전, 아니면 최신 버전).
5. **서비스와 Job에 건다** — 참조 목록은 `.env.prod`의 모든 키를 `키=diegesis-be-키:<숫자 버전>`으로 이은 하나의 `--set-secrets` 값이다. `latest`를 참조하지 않는다. 서비스와 Job에 **같은** 목록을 건다. 이유: 마이그레이션도 설정 클래스로 값을 읽으므로 필수 값이 빠지면 실패한다(compose.yaml의 `migrate` 주석).
   - 있으면: `gcloud run services update diegesis-be --set-secrets=...`, `gcloud run jobs update diegesis-be-migrate --set-secrets=...`. 이미지는 바꾸지 않는다(`--image`를 넘기지 않는다). `--image`를 받았는데 둘 다 있으면 이미지를 바꾸지 않았다고 알린다. 이유: 이미지를 바꾸는 것은 `main`의 CI다.
   - 서비스가 없으면 `gcloud run deploy diegesis-be --image <이미지>`로 만든다. 설정: 서비스 계정 `RUNTIME_SERVICE_ACCOUNT`, 포트 8080, `--allow-unauthenticated`, 최소 인스턴스 0, 최대 인스턴스 3, CPU 1, 메모리 512Mi, 그리고 위의 `--set-secrets`.
   - Job이 없으면 `gcloud run jobs create diegesis-be-migrate --image <이미지>`로 만든다. 설정: 서비스 계정 `RUNTIME_SERVICE_ACCOUNT`, 명령 `alembic upgrade head`(compose의 `migrate`와 같다), `--max-retries 0`, `--task-timeout 300s`, 그리고 위의 `--set-secrets`. 만들기만 하고 실행하지 않는다.
6. 끝에 키마다 무엇을 했는지(새 버전 N / 그대로 버전 N)와 서비스와 Job에 무엇을 했는지(갱신 / 만듦)를 출력하고 0으로 끝난다.

바꾸는 명령이 실패하면 그 명령의 인자와 표준 오류를 출력하고 1로 끝난다. 같은 명령을 다시 돌리면 이어서 끝까지 반영되어야 한다(시크릿은 있는데 버전이 없는 상태, 서비스만 있고 Job이 없는 상태 포함).

### 4. 비밀값을 흘리지 않는다

- 값은 실행기의 `stdin`으로만 넘긴다. 명령의 인자, 임시 파일(`--data-file=<경로>`), 표준 출력, 표준 오류, 예외의 메시지, 로그에 담지 않는다.
- 최신 버전의 값을 조회한 명령의 표준 출력을 출력하거나 예외에 담지 마라. 실패한 명령을 알릴 때에도 그 명령의 표준 출력은 출력하지 않는다.

### 5. 테스트 — `tests/infra/test_prod_env.py`

- 가짜 실행기는 받은 명령의 인자와 `stdin`을 순서대로 기록하고, 시크릿(이름 → 버전마다의 값), 서비스와 Job이 있는지를 상태로 들고 그 상태대로 응답한다. 실제 gcloud를 부르지 않는다.
- 바꾸는 명령은 gcloud의 동사(`create`, `add`, `update`, `deploy`, `add-iam-policy-binding`, `execute`, `delete`)로 가린다. "아무것도 바꾸지 않는다"는 기록에 그런 명령이 없다는 뜻이다.
- `.env.prod`는 `tmp_path`에 만들고 `--env-file`로 넘긴다. 작업 폴더도 `tmp_path`의 빈 폴더로 옮기고(`monkeypatch.chdir`), TC-2.2.1의 환경변수 케이스는 `monkeypatch.setenv`로 준다.
- TC-2.2.1부터 TC-2.2.5를 모두 테스트로 만든다. TC-2.2.2는 기록된 모든 인자와 `capsys`의 출력에 `s3cr3t-db-password`와 `s3cr3t-google`이 없음을 단언하고, `versions add`의 `stdin`이 그 값임을 단언한다.
- 모듈 독스트링에 어느 TC를 시험하는지 적는다.

### 6. 순서 — RED 커밋을 남긴다

1. `scripts/prod_env.py`에 상수, `CommandResult`, `Runner`, 그리고 `main`의 빈 껍데기(예: `raise NotImplementedError`)만 두고 테스트를 먼저 쓴다.
2. 테스트가 실패하는 것을 눈으로 확인한다.
3. `test(2-deploy): RED — 운영의 값을 확인하고 Secret Manager에 반영한다`로 커밋한다.
4. 구현해서 초록으로 만든다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_prod_env.py -v
uv run python -m scripts.prod_env --help
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 시크릿을 올린 뒤에 파일을 확인해도 초록이면 TC-2.2.1이 틀렸다.
- 설정 클래스의 확인이 환경변수를 읽어서, 파일에 없는 `GOOGLE_CLIENT_SECRET`을 환경변수가 채워도 통과하면 TC-2.2.1이 틀렸다.
- 값을 `--data-file=/tmp/...`의 임시 파일이나 인자로 넘겨도 초록이면 TC-2.2.2가 틀렸다.
- 값이 같은 시크릿에도 새 버전을 올려도 초록이면 TC-2.2.3이 틀렸다.
- 서비스만 갱신하거나 `:latest`를 참조해도 초록이면 TC-2.2.4가 틀렸다.
- 조회가 실패했을 때 "없음"으로 보고 서비스를 만들어도 초록이면 테스트가 빠진 것이다. 이 경우의 테스트도 더한다.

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

- 이 스크립트를 실제 실행기로 실행하지 마라(`--help`만 된다). `gcloud`, `neon`, `gh`로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: 무인 세션은 운영의 리소스를 바꾸지 않는다(Epic 전역의 못 박을 것, HARNESS.md 5절).
- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나, 만들거나, 옮기거나, 지우지 마라. 이유: 개발자의 비밀값이 든 파일이다. 테스트의 파일은 `tmp_path`에만 만든다.
- `app/core/config.py`를 고치지 마라. 이유: 이 스크립트를 위해 설정 클래스의 동작을 바꾸면 서버의 설정이 바뀐다.
- 의존성을 더하지 마라. 이유: 표준 라이브러리(`subprocess`, `argparse`, `urllib.parse`)와 이미 있는 것으로 충분하다.
- 서비스 계정의 키 파일을 만들거나 다루는 코드를 쓰지 마라. 이유: Epic 전역의 못 박을 것.
- `.github/workflows/`, `docs/`, `README.md`를 고치지 마라. 이유: 뒤의 step들의 일이다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
