# Step 4: deploy-workflow

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — "못 박을 것 (Epic 전역)", S2.3(T2.3.2와 "못 박을 것")
- `docs/backlog/epic-2/testcase.md` — TC-2.3.6
- `docs/ADR.md` — **ADR-034**의 "자동 반영"과 "반영의 순서", **ADR-014**
- `docs/DECISIONS.md` — D-36, D-37(CI의 트리거, 공개 저장소에 값을 적지 않는 이유)
- `.github/workflows/ci.yml` — 머리 주석의 규칙, `image` job, `DOCKERHUB_IMAGE 등록 확인` step
- `tests/infra/test_workflow.py` — 전부. 특히 `ALLOWED_SECRETS`/`ALLOWED_VARS`, `is_main_push_condition`, `test_main_push_runs_are_never_cancelled`, `test_top_level_permissions_are_contents_read_only`, `test_names_of_registered_values_are_never_assigned_literals`, `test_pull_request_steps_do_not_depend_on_secrets_or_vars`, `image_name_guard`와 `run_guard`, `test_actions_are_pinned_to_tags`, `test_image_is_built_for_linux_amd64_only`
- `scripts/cloud-run-deploy.sh` — 이전 step에서 만든 반영 스크립트(사용법, 상수)
- `scripts/prod_env.py` — 상수 `PROJECT`, `REGION`, `SERVICE`, `JOB`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

CI에 `deploy` job을 더한다. `main`의 push에서 이미지를 올린 뒤, Workload Identity Federation으로 배포용 서비스 계정이 되어 `scripts/cloud-run-deploy.sh`를 한 번 부른다.

### 1. `deploy` job — `.github/workflows/ci.yml`

```yaml
  deploy:
    needs: [image]
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    steps: ...
```

- step의 순서:
  1. `actions/checkout@v7`, `persist-credentials: false`. 반영 스크립트를 쓰려고 받는다.
  2. **GCP 등록 확인** — `GCP_WORKLOAD_IDENTITY_PROVIDER`와 `GCP_DEPLOY_SERVICE_ACCOUNT`를 step의 `env`로 받아, 하나라도 비어 있으면 무엇을 등록해야 하는지(두 이름과, 값을 얻는 절차가 README의 운영 절차에 있다는 것)를 출력하고 실패한다. `image` job의 `DOCKERHUB_IMAGE 등록 확인`과 같은 꼴로 쓴다. 스크립트 안에서 `${{ }}`를 직접 쓰지 않는다.
  3. `google-github-actions/auth@v3` — `workload_identity_provider: ${{ vars.GCP_WORKLOAD_IDENTITY_PROVIDER }}`, `service_account: ${{ vars.GCP_DEPLOY_SERVICE_ACCOUNT }}`.
  4. `google-github-actions/setup-gcloud@v3`.
  5. 반영 — `env`로 `DOCKERHUB_IMAGE: ${{ vars.DOCKERHUB_IMAGE }}`를 받고 `scripts/cloud-run-deploy.sh "docker.io/${DOCKERHUB_IMAGE}:sha-${GITHUB_SHA}"`를 부른다. `GITHUB_SHA`와 `GITHUB_REPOSITORY`는 Actions가 넣어 주는 기본 환경변수를 그대로 쓴다.
- job 수준의 `if`가 있으므로 step마다 같은 `if`를 다시 달지 않는다.
- 머리 주석의 마지막 줄("배포 환경에 새 이미지를 반영하는 단계는 배포할 곳이 정해진 뒤에 더한다")을 지금의 규칙으로 고친다: `deploy`는 `main`의 push에서 `image` 뒤에 돌고, 권한 `id-token: write`는 이 job에만 있으며, 서비스 계정의 키 없이 Workload Identity Federation으로 인증하고, 이미지만 바꾼다(ADR-034).

**지켜야 할 것**:

- `id-token: write`를 워크플로의 최상위나 다른 job에 두지 마라. 이유: 이 권한이 있는 job은 GCP의 배포 권한을 얻을 수 있다.
- `credentials_json`이나 서비스 계정의 키를 쓰지 마라. 이유: 공개 레포의 CI에 오래 쓰는 자격 증명을 두지 않는다(ADR-034).
- `latest` 태그로 반영하지 마라. 이유: 거의 동시에 두 번 합쳐지면 `latest`가 옛 커밋을 가리킬 수 있다(INFRA.md 3.7절).
- `deploy` job이나 워크플로에 고정된 concurrency 그룹을 더하지 마라. 이유: `main`의 push를 취소하지 않는다(ADR-014). 순서는 반영 스크립트의 최신 확인이 맡는다(ADR-034).
- `continue-on-error`를 쓰지 마라. `arm64`라는 글자를 쓰지 마라(`test_image_is_built_for_linux_amd64_only`가 워크플로 전체에서 찾는다).

### 2. 테스트 — `tests/infra/test_workflow.py`

기존 규칙을 `deploy` job에 맞게 고치고, TC-2.3.6의 새 규칙을 더한다.

- `ALLOWED_VARS`에 `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`를 더한다. `test_names_of_registered_values_are_never_assigned_literals`의 `expected`에도 두 이름과 식을 더한다.
- `test_top_level_permissions_are_contents_read_only`: 최상위는 그대로 `{"contents": "read"}`. job 가운데 `permissions`를 정할 수 있는 것은 `deploy` 하나이고, 그 값은 정확히 `{"contents": "read", "id-token": "write"}`다.
- `test_pull_request_steps_do_not_depend_on_secrets_or_vars`: job 수준의 `if`가 `is_main_push_condition`을 만족하면 그 job의 step도 `main`의 push에서만 돈다고 본다. 이 판단을 도우미 함수 하나로 두어, 다른 테스트도 같은 방법으로 판단하게 한다.
- 새 테스트(TC-2.3.6):
  - `deploy`의 `needs`가 `image`를 담고, job 수준의 `if`가 `is_main_push_condition`을 만족한다.
  - `google-github-actions/auth`를 쓰는 step이 `deploy`에만 하나 있고, `with`가 정확히 위의 두 입력이며, `credentials_json`이 워크플로 어디에도 없다.
  - GCP 등록 확인 step이 auth보다 앞에 있고, 두 variable이 비어 있으면 실패하며 두 이름을 출력하고, 둘 다 있으면 통과한다(`run_guard`처럼 실제로 bash로 돌린다).
  - 반영 step이 `deploy`의 마지막 step이고, `scripts/cloud-run-deploy.sh`를 한 번 부르며, 그 인자가 `docker.io/${DOCKERHUB_IMAGE}:sha-${GITHUB_SHA}`이고, `env`의 `DOCKERHUB_IMAGE`가 `${{ vars.DOCKERHUB_IMAGE }}`다. 워크플로 전체의 `run`에 `cloud-run-deploy.sh`가 나오는 곳은 이 하나다.
  - `deploy` job에서 `latest`라는 낱말이 나오지 않는다.
  - `scripts/prod_env.py`의 `PROJECT`, `REGION`, `SERVICE`, `JOB`과 `scripts/cloud-run-deploy.sh`의 같은 이름의 값이 같다. 셸 스크립트의 값은 `NAME="값"` 줄을 읽어서 얻는다. 네 이름 가운데 하나라도 찾지 못하면 실패한다.
- 기존의 다른 테스트와 actionlint는 그대로 통과해야 한다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_workflow.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `id-token: write`를 최상위에 두거나, `deploy` 말고 다른 job에도 두어도 초록이면 TC-2.3.6이 틀렸다.
- 반영 step의 인자를 `docker.io/${DOCKERHUB_IMAGE}:latest`로 바꿔도 초록이면 TC-2.3.6이 틀렸다.
- `deploy`의 `if`를 빼도(PR에서도 돌아도) 초록이면 TC-2.3.6이 틀렸다.
- `scripts/cloud-run-deploy.sh`의 `REGION`만 다른 값으로 바꿔도 초록이면 이름이 같은지를 보는 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/2-deploy/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `gh`로 레포의 variables나 secrets를 읽거나 바꾸지 마라. `gcloud`, `neon`으로 무엇이든 바꾸는 명령을 실행하지 마라. 이유: 무인 세션은 GitHub의 설정과 운영의 리소스를 바꾸지 않는다(Epic 전역의 못 박을 것). variables는 사람이 등록한다.
- 기존 테스트를 지우거나 단언을 약하게 만들지 마라. 이유: `deploy`를 위해 바꾸는 것은 권한, variables, PR의 step을 판단하는 세 곳뿐이다. 다른 규칙은 그대로 지켜야 한다.
- `scripts/cloud-run-deploy.sh`와 `scripts/prod_env.py`의 동작을 고치지 마라. 이유: 이 step은 워크플로만 다룬다. 이름이 다르면 고치지 말고 `blocked`로 적는다.
- `docs/`, `README.md`를 고치지 마라. 이유: 마지막 step의 일이다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
