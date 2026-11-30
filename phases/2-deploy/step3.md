# Step 3: deploy-script

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.3(T2.3.1과 "못 박을 것")
- `docs/backlog/epic-2/testcase.md` — S2.3 절의 머리말과 TC-2.3.1부터 TC-2.3.5
- `docs/ADR.md` — **ADR-034**의 "자동 반영"과 "반영의 순서", ADR-014
- `docs/INFRA.md` 3.7절 — `latest` 태그를 쓰지 않는 이유
- `scripts/prod_env.py` — 이전 step에서 만든 상수 `PROJECT`, `REGION`, `SERVICE`, `JOB`
- `app/health/router.py`, `app/health/schemas.py` — `/api/health`의 응답
- `scripts/harness-pr.test.sh` — 셸 테스트의 형식(가짜 명령을 `PATH`에 두는 법, `check`/`contains`/`lacks`, `HARNESS_*` 변수를 지우는 이유)
- `scripts/test_guards.py` — `*.test.sh`가 pytest에서 도는 방법과 `test_shell_tests_are_collected`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`main`의 CI가 부를 반영 스크립트 `scripts/cloud-run-deploy.sh`를 만든다. 이 스크립트는 서비스와 Job의 **이미지만** 바꾼다. 시크릿의 참조, 서비스 계정, 인스턴스 수 같은 설정은 `scripts/prod_env.py`가 정하며 이 스크립트는 건드리지 않는다.

### 1. 사용법

```bash
GITHUB_SHA=<40자리 16진수> GITHUB_REPOSITORY=<소유자>/<저장소> scripts/cloud-run-deploy.sh docker.io/<이름>/diegesis-be:sha-$GITHUB_SHA
```

- `GITHUB_SHA`와 `GITHUB_REPOSITORY`는 GitHub Actions가 넣어 주는 환경변수다. 사람이 로컬에서 처음 배포를 확인할 때에도 같은 변수를 직접 넣어 부른다.
- 파일 머리의 주석에 사용법, 순서, 종료 코드를 적는다.
- 상수 `PROJECT="diegesis-front"`, `REGION="asia-southeast1"`, `SERVICE="diegesis-be"`, `JOB="diegesis-be-migrate"`를 스크립트 머리에 둔다. 값은 `scripts/prod_env.py`와 같아야 한다. 둘이 같은지는 다음 step의 테스트가 확인하므로, 다음 step이 읽기 쉽게 `NAME="값"` 꼴의 한 줄씩으로 둔다.
- `set -euo pipefail`로 쓴다. `gcloud`, `git`, `curl`은 `PATH`에서 찾는다(절대 경로로 부르지 않는다). 이유: 테스트가 가짜 명령을 `PATH`에 둔다.

### 2. 순서

1. **입력 확인** — 아래 가운데 하나라도 틀리면 이유를 표준 오류에 쓰고, `gcloud`와 `git`을 부르지 않고 2로 끝난다.
   - 인자가 정확히 하나다.
   - `GITHUB_SHA`가 40자리 소문자 16진수다.
   - `GITHUB_REPOSITORY`가 `소유자/저장소` 꼴이다.
   - 이미지가 `docker.io/<이름>/<저장소>:sha-$GITHUB_SHA`다. 다른 커밋의 `sha-`와 `latest`는 받지 않는다.
2. **최신인지 확인** — `git ls-remote https://github.com/$GITHUB_REPOSITORY refs/heads/main`의 커밋이 `GITHUB_SHA`인지 본다. 다르면 "더 새 커밋이 `main`에 있어 반영하지 않는다"는 뜻을 출력하고 `gcloud`를 부르지 않고 0으로 끝난다. `git ls-remote`가 실패하거나 결과가 비면 1로 끝난다. 이유: 최신인지 모르면 옛 커밋이 새 커밋을 덮어쓸 수 있다.
3. **마이그레이션** — `gcloud run jobs update diegesis-be-migrate --image <이미지>`, 그다음 `gcloud run jobs execute diegesis-be-migrate --wait`. 실행이 실패하면 서비스를 바꾸지 않고 1로 끝난다.
4. **다시 최신인지 확인** — 2와 같다. 마이그레이션을 기다리는 사이에 새 커밋이 합쳐졌으면 서비스를 바꾸지 않고 0으로 끝난다. 이유: 그 커밋의 CI가 서비스를 바꾼다. 마이그레이션은 이미 앞으로만 갔으므로 되돌리지 않는다.
5. **서비스** — `gcloud run services update diegesis-be --image <이미지>`.
6. **확인** — `gcloud run services describe diegesis-be`로 주소(`status.url`)와 서비스가 쓰는 이미지(`spec.template.spec.containers[0].image`)를 읽는다. 이미지가 반영한 이미지와 다르면 1로 끝난다. 그리고 `curl`로 `<주소>/api/health`를 불러(시간 제한과 몇 번의 재시도를 둔다) 본문이 `{"status":"ok"}`가 아니면 1로 끝난다.
7. 반영한 이미지와 주소를 출력하고 0으로 끝난다.

- 모든 `gcloud` 명령에 `--project diegesis-front`, `--region asia-southeast1`, `--quiet`를 붙인다.
- `gcloud run jobs update`와 `gcloud run services update`에는 `--image` 말고 다른 설정 옵션(`--set-secrets`, `--set-env-vars`, `--service-account`, `--max-instances` 등)을 넘기지 마라. 이유: 설정을 정하는 곳은 `scripts/prod_env.py` 한 곳이다(Epic 전역의 못 박을 것).

### 3. 테스트 — `scripts/cloud-run-deploy.test.sh`

- `scripts/harness-pr.test.sh`의 형식을 따른다. 맨 앞에서 `HARNESS_*` 변수를 지우고, 임시 폴더에 가짜 `gcloud`, `git`, `curl`을 만들어 `PATH`의 맨 앞에 둔다.
- 가짜 `gcloud`는 받은 인자를 한 줄씩 기록하고, 환경변수나 상태 파일에 따라 `jobs execute`를 실패시키거나 `services describe`에 다른 이미지를 답한다. 가짜 `git`은 `ls-remote`에 상태 파일의 커밋을 답한다. "Job의 실행 뒤에 `main`의 최신이 바뀌는" 경우는 가짜 `gcloud`가 `jobs execute`를 받을 때 그 상태 파일을 바꾸는 식으로 만든다. 가짜 `curl`은 받은 주소를 기록하고 정해진 본문을 답하거나 실패한다.
- TC-2.3.1부터 TC-2.3.5를 모두 시험한다. TC-2.3.1은 기록된 `gcloud` 호출의 순서(Job 이미지 갱신 → `--wait`가 붙은 Job 실행 → 서비스 이미지 갱신 → 서비스 조회)와, 모든 호출에 같은 프로젝트와 리전이 쓰였는지, 갱신 명령에 `--image <이미지>`가 있는지, `curl`이 `<주소>/api/health`를 불렀는지를 단언한다.
- 실제 `gcloud`에 닿지 않도록 테스트 안에서 `CLOUDSDK_CONFIG`를 임시 폴더로 둔다.
- `scripts/test_guards.py`의 `test_shell_tests_are_collected`에 `cloud-run-deploy.test.sh`를 더한다.

### 4. 순서 — RED 커밋을 남긴다

1. `scripts/cloud-run-deploy.sh`를 사용법 주석과 상수, 그리고 `exit 1`만 있는 껍데기로 두고 테스트를 먼저 쓴다.
2. `bash scripts/cloud-run-deploy.test.sh`가 실패하는 것을 눈으로 확인한다.
3. `test(2-deploy): RED — 반영 스크립트가 마이그레이션 뒤에 서비스를 바꾼다`로 커밋한다.
4. 구현해서 초록으로 만든다.

## Acceptance Criteria

```bash
bash scripts/cloud-run-deploy.test.sh
uv run pytest scripts/test_guards.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 서비스의 이미지를 Job의 실행보다 먼저 바꾸거나, `jobs execute`에 `--wait`를 빼도 초록이면 TC-2.3.1이 틀렸다.
- Job의 실행이 실패해도 서비스를 바꾸면(`|| true`) 초록이면 TC-2.3.2가 틀렸다.
- 최신인지를 처음에 한 번만 확인해도 초록이면 TC-2.3.3이 틀렸다.
- 헬스체크의 실패나 다른 이미지를 무시해도 초록이면 TC-2.3.4가 틀렸다.
- `:latest`나 다른 커밋의 `sha-`를 받아도 초록이면 TC-2.3.5가 틀렸다.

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

- `scripts/cloud-run-deploy.sh`를 가짜 명령 없이 실행하지 마라. `gcloud`, `neon`, `gh`로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: 무인 세션은 운영의 리소스를 바꾸지 않는다(Epic 전역의 못 박을 것).
- 이 스크립트에서 `latest` 태그를 쓰거나 만들지 마라. 이유: 거의 동시에 두 번 합쳐지면 `latest`가 옛 커밋을 가리킬 수 있다(INFRA.md 3.7절).
- 반영의 순서를 concurrency 그룹이나 잠금으로 대신하지 마라. 이유: ADR-034는 반영 직전의 최신 확인으로 정했고, `main`의 push를 취소하지 않는다는 규칙(ADR-014)과 `tests/infra/test_workflow.py`가 고정된 concurrency 그룹을 막는다.
- `.github/workflows/`, `scripts/prod_env.py`, `docs/`, `README.md`를 고치지 마라. 이유: 다른 step의 일이다.
- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나 만들지 마라. 이유: 개발자의 비밀값이 든 파일이다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
