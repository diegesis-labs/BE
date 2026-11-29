# 2-deploy 리뷰 처분 — 1차

> `review-1.md`의 결함 19건(critical 0 · major 2 · minor 17)에 대한 처분. 2026-11-27.
> 고친 것 15건, 기각 0건, 사람 판단 필요 4건. 사람 판단 4건은 2026-11-27에 사람이 모두 A안으로 정했고, 대화형 세션이 고쳐 "고쳤다"로 옮겼다(아래 "사람이 정한 것"). 그래서 지금은 고친 것 19건, 기각 0건, 사람 판단 필요 0건이다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-1 | major | 반영 스크립트는 트래픽 100%를 받는 리비전의 이미지를 `revisions describe`로, `prod_env.py`는 갱신 뒤 준비된 최신 리비전이 트래픽을 모두 받는지를 `--format=json`으로 확인한다. 아니면 트래픽을 옮기지 않고 `update-traffic --to-latest`를 알린 뒤 1로 끝낸다. 재현: `scripts/cloud-run-deploy.test.sh` TC-2.3.4의 트래픽 케이스, `tests/infra/test_prod_env.py::test_트래픽이_이전_리비전에_고정되어_있으면_…` | `48d0d31` `6cfc294` `cce9c2a` |
| COR-2 | minor | `jobs execute --wait --format 'value(spec.template.spec.containers[0].image)'`로 실행이 돈 이미지를 읽고, 두 번째 최신 확인 뒤에도 반영할 이미지와 다르면 서비스를 바꾸지 않고 1로 끝낸다. 재현: `scripts/cloud-run-deploy.test.sh`의 "마이그레이션이 반영할 이미지가 아닌 이미지로 돌았다" | `48d0d31` `6cfc294` |
| COR-3 | minor | 서비스를 만들 때와 갱신할 때 모두 `gcloud run services add-iam-policy-binding diegesis-be --member=allUsers --role=roles/run.invoker`를 따로 건다(실패하면 1). 재현: `tests/infra/test_prod_env.py::test_서비스를_인증_없이_부를_수_있는_권한을_언제나_건다`, `…걸지_못하면_알리고_1로_끝난다` | `48d0d31` `6cfc294` |
| COR-4 | minor | 운영 모드의 점검 전 헬스체크는 닿지 못하면 3초씩 쉬며 모두 4번 묻는다. 로컬 모드는 그대로 한 번이다. 재현: `tests/infra/test_login_check_prod.py::TestProdPreflightWaitsForColdStart` | `48d0d31` `6cfc294` |
| SEC-4 | minor | `prod_env.py`는 주소의 호스트 부분에 `@`가 한 번이 아니면 거절하고(`/`·`?`·`#`는 `@`를 없애고, `@`는 둘로 만든다), 점검 스크립트는 asyncpg의 `ValueError`를 `DatabaseUrlError`로 바꿔 이어 붙이지 않는다. 재현: `test_prod_env.py`의 INVALID_FILES 두 케이스, `test_login_check_prod.py::TestConnectReadOnly::test_password_with_unencoded_slash_…` | `48d0d31` `6cfc294` |
| TST-1 | minor | 가짜 gcloud에 `JOB_UPDATE_FAIL`을 두고, Job 갱신이 실패하면 1이며 실행·서비스 갱신·헬스체크를 부르지 않는지 단언한다(`scripts/cloud-run-deploy.test.sh` TC-2.3.2) | `f727ea4` |
| TST-2 | minor | `FakeGcloud`가 버전마다 비활성 상태를 들고 `--filter=state=ENABLED`를 흉내 내며, 끝의 개행만 다른 값과 비활성인 최신 버전의 케이스를 더했다(`tests/infra/test_prod_env.py` TC-2.2.3) | `f727ea4` |
| TST-3 | minor | 가짜 Location의 `state`·`nonce`를 표지값으로 바꾸고 `assert_no_credentials`에 더했다. 두 값은 실제로 `diegesis_oauth_state` 쿠키 값의 일부다(`app/auth/service.py:36`, `:89`) | `f727ea4` |
| ARC-1 | minor | GLOSSARY에 운영 로그인 점검·Secret Manager·Workload Identity Federation을 더하고 대역 서버를 두 모드로 정의했다. `ci.yml`의 "공급자"를 문서의 "제공자"로 맞췄다 | `cce9c2a` |
| ARC-2 | minor | INFRA의 "PostgreSQL 19" 세 곳을 "로컬과 같은 버전"으로 바꾸고, README의 `--pg-version`을 compose.yaml의 db 이미지와 대조하는 `tests/infra/test_readme_prod.py`를 더했다 | `f727ea4` `cce9c2a` |
| ARC-3 | minor | README 운영 로그인 점검 끝의 `FRONTEND_URL` 문장을 INFRA 3.5절 링크로 바꿨다 | `cce9c2a` |
| ARC-5 | minor | DEVELOPMENT 4.2절에 `scripts/`의 Python 스크립트는 `tests/infra/`, 셸 스크립트는 같은 폴더의 `*.test.sh`이며 `scripts/test_guards.py`가 모은다고 적었다 | `cce9c2a` |
| BEH-1 | minor | 있는 서비스와 Job의 갱신에도 `SERVICE_SETTINGS`와 `JOB_SETTINGS`를 건다. `--allow-unauthenticated`는 `services update`가 받지 않아 만들 때만 주고, 권한은 COR-3의 바인딩이 건다. 재현: `test_prod_env.py::test_있는_서비스와_Job에도_만들_때와_같은_설정을_다시_건다` | `48d0d31` `6cfc294` |
| BEH-3 | minor | MANUAL 6·7번을 README처럼 `~/.diegesis-tls`와 그 경로로 고치고 `.gitignore`에 `*.pem`을 더했다. 재현: `tests/infra/test_gitignore.py` | `48d0d31` `6cfc294` `cce9c2a` |
| BEH-5 | minor | ARCHITECTURE 9절에 ADR-034의 운영 환경(Cloud Run, Neon, Secret Manager, WIF) 행을, 8절의 `scripts/` 설명에 운영 반영·점검 스크립트를 더했다 | `cce9c2a` |
| SEC-1 | major | (사람: A안) 주소는 `?ssl=require` 그대로 두고, `ssl`이 `require`·`verify-ca`·`verify-full`이면 그 값을 빼고 `ssl.create_default_context()`의 `SSLContext`를 asyncpg에 넘긴다. 서버와 마이그레이션 Job은 `app/core/database.py`의 `create_engine`, 점검 스크립트는 `connect_read_only`(`asyncpg_target`)가 한다. 재현: `tests/core/test_database_tls.py`, `tests/infra/test_login_check_prod.py::TestConnectReadOnly::test_tls_url_connects_with_a_context_that_verifies_the_server` | `904bedd` `2b9d4ab` `dbaca16` |
| SEC-2 | minor | (사람: A안) README 3번에서 프로젝트 수준의 `roles/run.developer`를 빼고, 처음 배포 뒤의 7번에서 서비스 `diegesis-be`와 Job `diegesis-be-migrate`에만 준다. INFRA 3.7절에 규칙을 더했다. 실제 GCP의 바인딩은 아래 상세의 순서로 처음 배포 뒤에 바꾼다 | `dbaca16` |
| SEC-3 | minor | (사람: A안) `.claude/settings.json`의 `deny`에 `~/**/.env`·`.env.local`·`.env.prod`의 읽기와 쓰기를 더하고, HARNESS 5절에 `GH_CONFIG_DIR`·`NEON_CONFIG_DIR`를 빈 폴더로 두고 토큰 환경변수를 지운 채 띄우는 명령을 적었다 | `15583b6` |
| BEH-2 | minor | (사람: A안) 서비스가 없으면 `prod_env.py`가 Job을 `--image`의 이미지로 만들거나 바꾸고 `jobs execute --wait`로 마이그레이션한 뒤에야 서비스를 만든다. 실패하면 서비스를 만들지 않고 1로 끝나며, 다시 돌리면 마이그레이션부터 한다. 재현: `tests/infra/test_prod_env.py::test_처음_배포에서는_반영할_이미지로_마이그레이션을_마친_뒤에_서비스를_만든다`, `…Job만_있고_서비스가_없으면_…`, `…마이그레이션이_실패하면_서비스를_만들지_않고_1로_끝난다` | `b6d8ed6` `97318a5` `dbaca16` |

### COR-1 상세

- 처음에는 `status.latestReadyRevisionName`과 `status.traffic[0]`을 비교하게 고쳤다. 그런데 그 키 이름이 기존 단언 "latest를 쓰지 않는다"(`cloud-run-deploy.test.sh` TC-2.3.1)와 TC-2.2.4의 "인자에 latest가 없다"에 걸렸다. 기존 단언을 느슨하게 고치지 않으려고 조회 방법을 바꿨다. 셸은 트래픽 100%를 받는 리비전의 이미지를 `gcloud run revisions describe`로 읽어 반영한 이미지와 대조하고, `prod_env.py`는 `services describe --format=json`을 파싱해 준비된 최신 리비전이 받는 트래픽의 합이 100인지 본다.
- 그래서 fix 커밋(`6cfc294`)이 RED 커밋의 테스트 가운데 조회 형식에 관한 부분을 고쳤다. 셸 테스트의 gcloud 호출 수(4→5), describe가 읽는 키, 가짜의 `revisions describe`, `FakeGcloud._describe`의 JSON 응답이 그것이다. 종료 코드, 헬스체크를 부르지 않음, `update-traffic diegesis-be --to-latest`의 안내, 트래픽을 스스로 옮기지 않음의 단언은 RED 커밋 그대로다.
- `prod_env.py`는 시크릿과 Job까지 반영한 뒤 1로 끝난다. 그래서 사람은 트래픽만 돌리면 되고 다시 돌리지 않아도 된다.
- INFRA 3.7절의 되돌리기 안내에, 트래픽을 옮겨 두면 두 스크립트가 실패하고 그 명령을 알린다는 것을 더했다.

### BEH-1 상세

- 리포트는 "갱신 경로에 설정을 넘긴다"와 "문서를 '만들 때 정한다'로 좁힌다" 가운데 사람이 고를 일로 적었다. 그런데 문서가 이미 앞쪽을 정하고 있다. ADR-034는 "서비스와 Job의 설정(서비스 계정, 포트, 인스턴스 수, 시크릿의 참조)은 이 스크립트 한 곳에서 정합니다"라고 하고, INFRA 3.7절은 "시크릿의 참조, 서비스 계정, 인스턴스 수 같은 설정은 `scripts/prod_env.py`에서만 바꿉니다"라고 한다. 뒤쪽은 ADR과 INFRA의 문구를 바꾸는 일이라 결정이다. 그래서 코드를 문서에 맞췄다.
- `phases/2-deploy/step2.md`는 갱신 명령을 `--set-secrets`만으로 적었다. 닫힌 step의 지시라 고치지 않았다.
- 오프라인 `gcloud run services update --help`와 `gcloud run jobs update --help`(SDK 594.0.1)로 두 갱신 명령이 넘기는 옵션을 모두 받는 것을 확인했다. `services update`는 `--allow-unauthenticated`를 받지 않는다.

## 기각했다

없음

## 사람 판단 필요

없음. 처분 세션이 넘긴 4건은 사람이 정해 위의 "고쳤다"로 옮겼다.

## 사람이 정한 것

| ID | 정한 것 | 기록 |
|---|---|---|
| SEC-1 | A: 주소는 그대로 두고 앱과 점검 스크립트가 시스템 CA로 확인하는 SSLContext를 넘긴다 | ADR-036 |
| SEC-2 | A: `be-deploy`의 `run.developer`를 백엔드의 서비스와 Job으로 좁힌다 | ADR-037 |
| SEC-3 | A: 홈 기준의 deny와 HARNESS 5절의 `neon`·`gh` 격리 안내를 더한다 | ADR-037 |
| BEH-2 | A: 처음 배포에서도 마이그레이션을 먼저 실행한다 | ADR-037 |

아래 상세는 처분 세션이 사람에게 넘길 때 쓴 것이다. 고친 뒤에 알게 된 것은 각 상세의 "고친 뒤" 항목에 더했다.

### SEC-1 상세

- asyncpg 0.32의 `connect_utils.py` 700-744행을 다시 읽었다. `sslmode=require`이고 `~/.postgresql/root.crt`가 없으면 `CERT_NONE`, `check_hostname=False`다. `verify-ca`와 `verify-full`은 `root.crt`가 없으면 시스템 CA로 대신하지 않고 `ClientConfigurationError`를 낸다. libpq의 `sslrootcert=system`도 모른다. 이와 달리 `ssl=True`나 `SSLContext`를 넘기면 `create_default_context()`(시스템 CA와 호스트 이름 확인)를 쓴다(821-828행).
- A: 바뀌는 것은 ADR-034와 CONFIGURATION 3.2절의 `ssl=require`의 뜻, `app/core/database.py`의 엔진 생성(`connect_args`), `scripts/login_check.py`의 `connect_read_only`, 테스트다. 먼저 Neon의 인증서가 이미지의 CA 묶음과 macOS의 시스템 CA로 확인되는지 실측해야 한다. 무인 세션은 Neon에 닿지 않는다.
- B: 운영 값이 CA 묶음의 경로에 묶인다. Cloud Run 컨테이너와 사람의 Mac에서 경로가 다르다. ADR-034, CONFIGURATION 3.2절, `prod_env.py`의 `ssl` 규칙, README 1번의 sed를 바꾼다.
- C: 능동적인 중간자 위치가 있어야 하고, asyncpg가 `channel_binding`을 받지 않는다는 한계를 ADR-034의 결정이나 재검토 조건에 남긴다.
- 고친 뒤: Neon의 인증서는 Mac(uv의 Python)과 운영 이미지(`sha-1e80154…`)의 컨테이너 안에서 모두 시스템 CA로 확인됐고, 빈 CA 저장소로는 `SSLCertVerificationError`로 실패했다. 새 코드로 `create_engine`과 `connect_read_only`가 실제 Neon에 접속되는 것도 확인했다. 연결 문자열은 `neon connection-string`의 파이프로만 넘기고 출력하지 않았다.

### SEC-2 상세

- A는 같은 프로젝트의 다른 Cloud Run 리소스(프론트엔드)에 닿는 범위를 없앤다. 그래도 "이미지를 바꿀 수 있으면 `be-run`으로 코드를 돌린다"는 경로는 남는다. 리소스 수준의 바인딩은 서비스와 Job이 있어야 걸 수 있으므로 README의 순서가 처음 배포(6번) 뒤로 바뀐다. `jobs execute --wait`와 `services describe`가 리소스 수준 권한으로 되는지는 실제 GCP에서 확인해야 한다.
- B를 고르면 ADR-034 후보 비교의 "CI가 아는 것: 이미지뿐이다"에 "정상 흐름에서"라는 한계를 붙인다. A와 B를 함께 할 수도 있다.
- 고친 뒤: 지금의 운영 환경은 이미 README의 옛 3번대로 세워져 `be-deploy`가 프로젝트 수준의 `roles/run.developer`를 가진다. 처음 배포(README 6번) 뒤에 사람이 README 7번의 두 바인딩을 걸고, 프로젝트 수준의 바인딩을 뺀다(`gcloud projects remove-iam-policy-binding diegesis-front --member serviceAccount:be-deploy@diegesis-front.iam.gserviceaccount.com --role roles/run.developer --condition=None`). 그다음 `be-deploy`의 권한으로 `jobs execute --wait`·`services describe`·`revisions describe`가 되는지 확인한다. 머지한 커밋의 `deploy` job도 그것을 확인한다.
- 적용(2026-11-29): 처음 배포를 마친 뒤 README 7번의 두 바인딩을 걸고 프로젝트 수준의 바인딩을 뺐다. 이제 `be-deploy`가 가진 Cloud Run 권한은 서비스 `diegesis-be`와 Job `diegesis-be-migrate`의 `roles/run.developer`뿐이다. Policy Troubleshooter로 반영 스크립트가 쓰는 권한이 두 리소스에서는 허용되고 다른 리전의 리소스에서는 거부됨을 확인했다. `be-deploy`를 가장해 실제로 부르는 확인은 하지 않았다. 그러려면 사람의 계정에 `getAccessToken` 권한을 더 줘야 하기 때문이다. 실제 호출은 머지한 커밋의 `deploy` job이 확인한다.

### SEC-3 상세

- A는 `.claude/settings.json`의 `deny`에 `Read(~/**/.env.prod)`, `Edit(~/**/.env.prod)` 같은 홈 기준 패턴(`.env.local`도)을 더하는 일이다. 그리고 HARNESS 5절의 `CLOUDSDK_CONFIG` 예처럼 `gh`(`GH_CONFIG_DIR`)와 `neon`(`--config-dir`)에도 빈 폴더를 주는 방법을 적는다.
- B를 고르면 HARNESS 5절의 "`.env.local`과 `.env.prod`는 Claude Code의 읽기와 쓰기에서 빠져 있습니다"를 "작업 폴더 안의 두 파일만 막습니다"로 좁힌다.

### BEH-2 상세

- A는 `step2.md`가 정한 "Job은 만들기만 하고 실행하지 않는다"와 S2.2의 `prod_env.py`의 역할을 넓힌다. Job은 이미 있는데 서비스만 없는 경우에 어느 이미지로 마이그레이션할지도 정해야 한다.
- 고친 뒤: Job은 있는데 서비스가 없으면 Job의 이미지를 `--image`로 바꿔 실행한다. 있는 Job의 이미지는 반영할 이미지보다 옛것일 수 있기 때문이다. 서비스가 있으면 지금처럼 실행하지 않는다.
- B는 E2의 "새 코드가 옛 스키마 위에서 돌면 안 된다"를 처음 배포에서는 받아들이는 결정이다. 처음 배포는 데이터도 허용 목록도 비어 있고 프론트엔드도 연결되지 않은 때다. 받아들인다면 README 6번과 MANUAL 4번에 "마이그레이션이 실패하면 고친 뒤 `scripts/cloud-run-deploy.sh`를 다시 돌린다"를 적고, 그 결정은 ADR-034에 남긴다.

## 커밋

`f727ea4` 테스트(TST-1 · TST-2 · TST-3 · ARC-2) · `48d0d31` RED(COR-1 · COR-2 · COR-3 · COR-4 · SEC-4 · BEH-1 · BEH-3) · `6cfc294` 코드(COR-1 · COR-2 · COR-3 · COR-4 · SEC-4 · BEH-1 · BEH-3) · `cce9c2a` 문서(ARC-1 · ARC-2 · ARC-3 · ARC-5 · BEH-3 · BEH-5 · COR-1)

사람이 정한 뒤(대화형 세션): `904bedd` RED(SEC-1) · `2b9d4ab` 코드(SEC-1) · `8cc1dc6` RED(읽기 전용) · `9acca00` 코드(읽기 전용) · `b6d8ed6` RED(BEH-2) · `97318a5` 코드(BEH-2) · `15583b6` 가드와 HARNESS(SEC-3) · `dbaca16` 문서(SEC-1 · SEC-2 · BEH-2 · SEC-3, ADR-036 · ADR-037)

처음 배포 뒤(대화형 세션): `b0def0e` RED(digest) · `00b4999` 코드(digest) · `c674374` 테스트(digest, 돌연변이로 찾은 빈틈) · 이 문서와 같은 커밋에 문서(ADR-038, INFRA 3.7절, testcase TC-2.3.1 · TC-2.3.4 · TC-2.3.7, E2 T2.3.1)

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 109파일 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | 1452개 통과 (처분 전 1433개), 건너뜀 0, 경고 1(리포트와 같은 starlette deprecation). `cloud-run-deploy.test.sh`의 단언은 145개에서 177개 |

- 돌연변이 반증:
  - TST-1: `jobs update`에 `|| true`를 붙이자 새 케이스의 6개 단언이 빨개졌다.
  - TST-2: 값 비교를 `.strip()`으로 바꾸자 끝의 개행 케이스가, `--filter=state=ENABLED`를 지우자 비활성 버전 케이스가 빨개졌다.
  - TST-3: 운영 모드의 redirect_uri 안내에 Location을 덧붙이자 `test_preflight_problems_show_prod_fixes`가 빨개졌다.
  - ARC-2: README의 `--pg-version 19`를 18로 바꾸자 `test_readme_prod.py`가 빨개졌다.
  - 넣었던 변이는 모두 되돌렸다(`git diff`가 비어 있음을 확인).
- 실행으로 확인한 것:
  - gcloud SDK 594.0.1의 소스를 읽어 확인했다. `run deploy --allow-unauthenticated`는 IAM 바인딩이 실패해도 `CompleteStageWithWarning`으로 끝난다(`command_lib/run/serverless_operations.py` 1239-1270행, COR-3). `run jobs execute`는 기본 출력이 `none`이고 `--format`으로 바꿀 수 있으며, 실행 객체를 돌려준다(`surface/run/jobs/execute.py` 97·222행, COR-2).
  - `resource_printer`를 오프라인으로 돌려, `value()`가 빈 값도 자리를 지키는 탭 구분으로 찍는 것을 확인했다(COR-1).
  - 반영 스크립트의 테스트를 macOS의 bash 3.2로도 돌렸다. 177개가 통과했다.
  - asyncpg로 `/`가 든 비밀번호의 주소를 열자 `ValueError("invalid literal for int() with base 10: 'pa'")`가 났다. 고치기 전의 `prod_env.check_values`는 그 주소를 통과시켰다(SEC-4).
  - 실제 GCP에서의 `jobs execute --format`·`revisions describe`·`add-iam-policy-binding`의 동작은 확인하지 못했다. 무인 세션은 운영에 닿지 않는다. 머지한 커밋의 CI(`deploy` job)와 다음 `prod_env.py` 실행에서 확인된다.
  - 처음 배포 뒤(2026-11-29): `jobs execute --format`과 `revisions describe`는 이미지를 돌려주지만, 그 값이 태그가 아니라 `mirror.gcr.io/…@sha256:…`였다(아래 "새로 발견한 것"). `add-iam-policy-binding`은 SEC-2의 적용에서 확인했다.
- 처음 배포 뒤의 검사(2026-11-29): `scripts/check.sh` exit 0, pytest 1479개 통과. `cloud-run-deploy.test.sh`의 단언은 199개이며 macOS의 bash 3.2로도 통과했다.
  - 돌연변이 반증: digest 대조에서 저장소를 보지 않게 하자 2개, digest를 보지 않게 하자 10개, 리비전의 확인을 태그 비교로 되돌리자 6개의 단언이 빨개졌다. 이미지 목록의 첫 항목을 고르게 하자 처음에는 초록이어서 테스트를 더했고(`c674374`), 그 뒤로는 1개가 빨개진다. 넣었던 변이는 모두 되돌렸다.

## 새로 발견한 것

- `docs/backlog/epic-2/E2-deploy.md`의 26행과 76행에도 "PostgreSQL 19"가 있다. DEVELOPMENT 1절의 버전 규칙에 같은 방식으로 걸린다. 리포트는 INFRA와 README만 짚어서 고치지 않았다.
- `MANUAL.md`의 TC-2.4.5와 TC-2.4.6은 아직 체크되지 않았다. 리포트가 적은 그대로이며, 사람이 운영 로그인 점검을 돌려 체크한다.
- (사람이 정한 뒤, 고쳤다) SEC-1을 실제 Neon에서 확인하다가, 점검 스크립트의 연결이 운영에서는 읽기 전용이 아님을 찾았다. asyncpg의 `server_settings`로 넘긴 `default_transaction_read_only=on`을 Neon의 프록시가 버려(`application_name`과 `options`만 넘긴다), 그 연결로 임시 테이블이 만들어졌다. 로컬의 PostgreSQL은 시작 파라미터를 받으므로 통합 테스트(`test_connection_is_read_only`)는 이것을 잡지 못했다. 접속한 뒤 `SET default_transaction_read_only = on`으로 걸게 고쳤고, 실제 Neon에서 그 연결이 쓰기를 거부함을 확인했다. 재현: `tests/infra/test_login_check_prod.py::TestConnectReadOnly::test_connection_stays_read_only_behind_neon_proxy`(가짜 연결이 그 프록시를 흉내 낸다). 기록은 ADR-036. 커밋 `8cc1dc6` `9acca00`.
- (처음 배포에서, 고쳤다) 반영 스크립트를 실제 운영에 돌리자 마이그레이션을 마친 뒤 1로 끝났다(서비스는 바뀌지 않았다). Cloud Run은 서비스와 Job의 정의에는 태그를 그대로 두지만, Job의 실행과 리비전에는 `mirror.gcr.io/<이름>/<저장소>@sha256:<linux/amd64 이미지의 digest>`를 기록한다. 스크립트는 그 값을 태그와 문자열로 비교했다. 가짜 `gcloud`가 넘긴 태그를 그대로 돌려줬으므로 셸 테스트는 이것을 잡지 못했다. 사람이 "digest로 비교한다"를 골랐고, 스크립트가 Docker Hub에서 그 태그의 linux/amd64 digest를 읽어 대조하게 고쳤다. 실제 Docker Hub에서 읽은 `sha-1e80154…`의 digest가 운영 리비전과 마이그레이션 실행 두 개의 기록과 같았다. 재현: `scripts/cloud-run-deploy.test.sh`의 TC-2.3.7(가짜 `gcloud`가 Cloud Run처럼 digest로 답한다). 기록은 ADR-038. 커밋 `b0def0e` `00b4999` `c674374`.
- (처음 배포에서, 원인 모름) 처음 배포를 준비하는 동안 몇 개의 태그에서 Cloud Run이 `mirror.gcr.io/…: not found`로 이미지를 받지 못했다. `sha-1e80154…`는 11-27에 두 번 실패하고 11-29에 받아졌으며, `sha-9cecb29…`는 끝내 받지 못했고, 전에 요청한 적이 없는 `sha-07ef4bd…`는 처음 시도에 받아졌다. 모든 태그의 이미지 목록은 같은 구조였다(linux/amd64와 빌드 증명). 머지한 커밋의 `deploy` job에서 되풀이되면 ADR-038의 재검토 조건대로 Artifact Registry의 원격 저장소를 다시 검토한다. 그 시험에 쓰려고 만든 원격 저장소 `dockerhub`(asia-southeast1, 비어 있음)는 아직 남아 있다.

<!-- disposition: fixed=19 rejected=0 needs-human=0 -->
