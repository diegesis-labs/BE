# Epic 2 코드 리뷰 — 1차

대상 `feat-2-deploy` · `main...HEAD` (48파일, +6642/-274) · 커밋 `3e67d4b..ebf8ee3`
리뷰 일시 2026-11-27 · 차원별 모델 correctness=opus, security=opus, architecture=sonnet, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-2/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-034, ADR-035) · `docs/CONFIGURATION.md` · `docs/INFRA.md` · `phases/2-deploy/step*.md` · `phases/2-deploy/MANUAL.md`

security를 opus로 올렸다. 이번 diff가 운영 비밀값(`scripts/prod_env.py`), CI의 클라우드 권한(`id-token: write`), TLS 확인(`scripts/login_check.py`)을 새로 다루기 때문이다. architecture는 `app/core/`의 포트, `app/main.py`, `pyproject.toml`을 건드리지 않아 기본값인 sonnet으로 두었다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 1 | 3 | ⚠️ |
| security | 0 | 1 | 3 | ⚠️ |
| architecture | 0 | 0 | 4 | ✅ |
| test coverage | 0 | 0 | 3 | ✅ |
| behavioral | 0 | 0 | 4 | ✅ |
| **합계** | **0** | **2** | **17** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: major 2건(SEC-1, COR-1)을 닫은 뒤 가능하다. 그와 별개로 `MANUAL.md`의 TC-2.4.5와 TC-2.4.6이 아직 체크되지 않았다.

## 실측

`scripts/check.sh --all`, 총 1분 19초. Docker 28.3.2가 켜져 있어 integration 테스트까지 돌았다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 107파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 1433개 통과, 건너뜀 0, xfail 0, 경고 1(starlette TestClient deprecation) (73.3s) |

- `scripts/cloud-run-deploy.test.sh`의 단언 145개는 `scripts/test_guards.py`를 거쳐 pytest 안에서 돈다. actionlint는 dev 의존성으로 `tests/infra/test_workflow.py` 안에서 돈다.
- test-coverage 차원이 별도 worktree에서 각 step의 반증 조건(step0 2, step1 2, step2 6, step3 5, step4 4, step5 5, step6 3)을 변이 테스트로 돌렸다. 모두 빨갛게 됐다. 반증 조건 밖에서 초록이 남은 변이는 TST-1·2·3에 있다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | major | `scripts/cloud-run-deploy.sh:144-165`, `scripts/prod_env.py:405` | ADR-034 자동 반영 4 | 확인 단계가 트래픽을 받는 리비전이 아니라 템플릿의 이미지(`spec.template`)를 본다. 그래서 문서에 적힌 되돌리기(이전 리비전으로 트래픽 이동)를 한 뒤에는 반영이 초록이어도 새 코드가 서빙되지 않는다 | 갱신 뒤 `status.traffic`과 `latestReadyRevisionName`을 조회해 새 리비전이 트래픽 100%를 받는지 확인하고, 아니면 `update-traffic --to-latest`를 안내하며 실패로 끝낸다. `prod_env.py`의 갱신에도 같은 확인을 둔다 | — |
| COR-2 | minor | `scripts/cloud-run-deploy.sh:128-135`, `.github/workflows/ci.yml:120-128` | ADR-034 반영의 순서 | `jobs update --image`와 `jobs execute`가 원자적이지 않고 deploy job끼리 겹칠 수 있다. 연달아 합치면 두 `alembic upgrade`가 동시에 돌거나, 한 커밋의 실행이 다른 커밋의 이미지로 돌 수 있다 (추정) | `--wait`가 끝난 뒤 그 실행의 이미지가 `$IMAGE`인지 확인한다. 아니면 이 경합을 받아들인다고 ADR-034에 남긴다 | — |
| COR-3 | minor | `scripts/prod_env.py:404-410` | ADR-034(인증 없이 부를 수 있게) | 서비스를 만들 때 `--allow-unauthenticated`의 IAM 바인딩이 실패해도 gcloud는 경고만 내고 0으로 끝난다. 재실행은 `services update` 경로라 바인딩을 다시 걸지 않는다 (추정) | 만든 뒤 `get-iam-policy`로 `allUsers`의 `roles/run.invoker`를 확인하고, 없으면 `add-iam-policy-binding`을 하거나 실패로 끝낸다 | — |
| COR-4 | minor | `scripts/login_check.py:756`, `scripts/login_check.py:2327-2334` | 없음 | 운영 모드의 점검 전 헬스체크가 로컬용 5초 제한을 재시도 없이 쓴다. 최소 인스턴스 0의 Cloud Run이 콜드 스타트로 5초를 넘기면 "백엔드에 닿지 못함"과 잘못된 고치는 방법을 보이고 3으로 끝난다 (추정) | 운영 모드에서는 제한 시간을 늘리거나 몇 번 다시 시도한 뒤에 판정한다 | — |

#### COR-1 상세

- INFRA.md 162행과 E2의 "범위 밖" 표는 배포를 되돌리는 방법으로 "Cloud Run의 이전 리비전으로 트래픽을 옮긴다"를 안내한다. 이렇게 하면 트래픽이 특정 리비전에 고정된다.
- 고정된 뒤에 고친 코드를 합치면 CI의 `services update --image`가 새 리비전을 만들지만, 그 리비전은 트래픽을 받지 않는다.
- 그래도 `services describe`의 `spec.template.spec.containers[0].image`는 새 이미지이고, `/api/health`는 옛 리비전이 받아 통과한다. 결과는 초록이지만 서빙되는 코드는 옛것이다.
- `prod_env.py`의 `services update --set-secrets`도 같은 상태에서 "갱신"을 출력한다. 그런데 새 값은 서빙되지 않는다. README 295행의 "곧바로 새 값으로 돌고"도 이 상태에서는 틀린 말이 된다.
- 발동 조건은 이 phase가 문서로 정한 되돌리기 절차 그 자체다. 그래서 major로 둔다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | major | `scripts/login_check.py:1408-1431`, `scripts/prod_env.py:211-212`, `app/core/database.py:38-39`, `docs/ADR.md`(ADR-034 데이터베이스) | ARCHITECTURE §1, E2 전역 못 박을 것 8 | 운영 DB 연결이 `ssl=require`(asyncpg에서 `sslmode=require`)이고 `~/.postgresql/root.crt`가 없으면 인증서를 확인하지 않는다(`CERT_NONE`). 중간자가 Neon 소유자의 비밀번호를 평문으로 받을 수 있는데, `prod_env.py`는 더 강한 설정(`verify-full`)을 거절한다 | 점검 스크립트는 `asyncpg.connect(..., ssl=<확인하는 SSLContext>)`로, 앱은 `connect_args={"ssl": ssl.create_default_context()}` 등으로 인증서와 호스트 이름을 확인하게 한다. `prod_env.py`의 `ssl=require` 강제와 ADR-034를 함께 고친다 | — |
| SEC-2 | minor | `README.md:241-243`, `.github/workflows/ci.yml:152-157`, `docs/ADR.md`(ADR-034 후보 비교 "CI가 아는 것") | ADR-034 | `be-deploy`가 공유 프로젝트 전체의 `roles/run.developer`와 `be-run`에 대한 `serviceAccountUser`를 가진다. 그래서 deploy job이 침해되면 임의 이미지를 `be-run`으로 돌려 모든 시크릿을 빼낼 수 있다. "CI가 아는 것: 이미지뿐"은 정상 흐름에서만 맞다 | `run.developer`를 `diegesis-be`와 `diegesis-be-migrate`의 리소스 수준 IAM으로 좁히거나, 이 한계를 ADR-034와 INFRA에 적는다 | — |
| SEC-3 | minor | `.claude/settings.json:8-9`, `phases/2-deploy/MANUAL.md:11`, `docs/HARNESS.md:190-196` | E2 전역 못 박을 것 7 | deny 규칙 `Read(./.env.prod)`는 작업 폴더 기준이다. 그런데 MANUAL은 `.env.prod`를 메인 체크아웃(`<MAIN>`)에 두게 하므로 worktree에서 도는 무인 세션에는 그 규칙이 걸리지 않는다. 또 `neon`과 `gh`의 자격 증명은 격리하지 않는다 (추정) | 홈 기준의 deny 패턴을 더하고, HARNESS 5절에 `neon`·`gh` 자격 증명의 격리 방법을 적는다. "빠져 있다"는 문장은 실제 적용 범위에 맞게 고친다 | — |
| SEC-4 | minor | `scripts/login_check.py:1401-1406`, `scripts/prod_env.py:205-219` | step5.md 금지사항(비밀번호를 예외에 담지 않음) | 비밀번호에 인코딩하지 않은 `/`가 든 주소는 `prod_env.py`를 통과한다. 그런데 asyncpg는 비밀번호 조각을 포트로 읽어 `ValueError`를 내고, 이 예외는 `DATABASE_ERRORS` 밖이라 traceback으로 터미널에 찍힌다. Neon의 비밀번호는 영숫자라 발동 조건이 좁다 | `prod_env.py`가 비밀번호를 담지 않은 채로 호스트를 두 방법으로 읽어 대조하고, 점검 스크립트는 asyncpg의 `ValueError`도 이름만 보인다 | — |

#### SEC-1 상세

- security 차원이 실측했다(`/tmp/claude-review-2deploy/sec/mitm_pg.py`). `CN=evil.example` 자체 서명 인증서를 내는 가짜 PostgreSQL에 `connect_read_only("…?ssl=require")`와 앱의 `create_engine(…?ssl=require)`로 붙자, 두 경우 모두 핸드셰이크가 성공했고 서버가 요청한 평문 비밀번호를 그대로 보냈다.
- orchestrator가 코드로 재확인했다. asyncpg 0.32의 `connect_utils.py` 700-744행은 `sslmode=require`이고 `root.crt`가 없으면 `verify_mode=CERT_NONE`, `check_hostname=False`다. 이 컴퓨터에는 `~/.postgresql/root.crt`가 없다. `prod_env.py:211`은 `query.get("ssl") != ["require"]`이면 거절하므로 `ssl=verify-full`을 쓸 수 없다.
- Neon이 주는 `channel_binding=require`는 SCRAM이 아닌 인증을 거부해서 이 공격을 막는다. 그런데 asyncpg가 그 인자를 받지 않아 ADR-034가 뺐다. 그 결과 확인이 없는 TLS만 남았다.
- 경로는 이렇다. MANUAL대로 `login_check.py --prod`를 공용 네트워크에서 돌리면 중간자가 Neon 소유자 역할의 비밀번호를 받는다. 그 비밀번호로 `allowed_emails`에 자기 이메일을 넣으면 본문에 닿는다(ARCHITECTURE §1). 다만 능동적인 중간자 위치가 전제이므로 critical이 아니라 major로 둔다.
- 백엔드로 가는 HTTPS는 인증서를 확인하면서(step6), 더 강한 자격 증명이 오가는 DB 연결은 확인하지 않는다.
- ADR-034의 결정을 바꾸는 일이라 처분에서 사람의 판단이 필요하다. Neon의 인증서가 시스템 CA로 확인되는지는 고치는 쪽에서 실측해야 한다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/GLOSSARY.md:79`, `README.md:309`, `docs/INFRA.md:171`, `.github/workflows/ci.yml:146` | D-17 | GLOSSARY에 "운영 로그인 점검", Workload Identity Federation, Secret Manager가 없다. "대역 서버"의 정의는 로컬 모드만 담는다. WIF의 provider를 ci.yml은 "공급자", README와 INFRA는 "제공자"로 부른다 | GLOSSARY에 세 용어를 더하고 "대역 서버"의 정의를 두 모드를 담게 고친다. provider의 번역어를 하나로 맞춘다 | BEH-4(병합) |
| ARC-2 | minor | `docs/INFRA.md:8`, `docs/INFRA.md:21`, `docs/INFRA.md:75`, `README.md:218` | DEVELOPMENT.md 1절(버전은 정해진 파일에만) | INFRA에 "PostgreSQL 19"가 세 번 적혔다. compose.yaml의 이미지를 올리면 어긋난다. Neon 서버의 버전이라 이 규칙의 대상이 아니라는 해석도 있다 (추정) | INFRA에서는 숫자를 빼고 "로컬과 같은 버전"으로 쓴다. README의 `--pg-version`은 compose.yaml과 같은지 테스트로 대조한다 | — |
| ARC-3 | minor | `docs/INFRA.md:113`, `README.md:352` | D-20 | "점검 뒤에도 운영 `FRONTEND_URL`을 그대로 두고 프론트엔드를 연결할 때 바꾼다"가 INFRA 3.5절과 README 운영 절에 거의 같은 문장으로 있다 | README 쪽은 INFRA 3.5절로 링크만 건다 | — |
| ARC-5 | minor | `docs/DEVELOPMENT.md:120`, `scripts/cloud-run-deploy.test.sh`, `scripts/test_guards.py:27` | DEVELOPMENT.md 4.2절 | 4.2절은 `app/` 밖의 실행 환경 파일을 `tests/infra/`에서 테스트한다고 적었다. 그런데 `cloud-run-deploy.sh`의 테스트는 `scripts/*.test.sh`에 있고, 문서는 이 위치를 정하지 않았다 | 4.2절에 배포 스크립트의 테스트 위치(`prod_env.py`는 `tests/infra/`, 셸 스크립트는 `scripts/*.test.sh`이며 `test_guards`가 수집)를 한 줄로 적는다 | — |

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `scripts/cloud-run-deploy.test.sh:73-80`, `scripts/cloud-run-deploy.sh:128` | E2 전역 못 박을 것 5 | 가짜 gcloud의 `run jobs update`는 언제나 성공한다. 그래서 `jobs update`에 `|| true`를 붙인 변이(옛 이미지로 마이그레이션한 뒤 서비스만 새 이미지)도 145개가 모두 통과한다(실측) | 가짜에 `JOB_UPDATE_FAIL` 스위치를 두고, 그때 1로 끝나며 `jobs execute`·`services update`·curl이 불리지 않는지 단언한다 | — |
| TST-2 | minor | `tests/infra/test_prod_env.py:136`, `tests/infra/test_prod_env.py:420`, `scripts/prod_env.py:330-341` | TC-2.2.3 | 값 비교를 `.strip()`으로 바꾼 변이와 `--filter=state=ENABLED`를 지운 변이에서 56개가 모두 통과한다(실측). 끝 개행만 다른 시크릿과 비활성인 최신 버전을 픽스처가 주지 않는다 | TC-2.2.3에 최신 값이 `값 + "\n"`인 시크릿을 더하고, `FakeGcloud`가 버전마다 상태를 들고 필터를 흉내 내게 한다 | — |
| TST-3 | minor | `tests/infra/test_login_check_prod.py:1069-1081`, `tests/infra/test_login_check_prod.py:1175` | TC-2.4.4 | TC-2.4.4는 "쿠키의 값"이 출력에 없어야 한다고 요구하지만 `assert_no_credentials`는 DB 자격 증명과 Google 비밀값만 본다. 가짜 Location의 `state`·`nonce`가 한 글자라, 운영 안내에 Location을 덧붙인 변이도 138개가 모두 통과한다(실측) | `google_location`의 `state`·`nonce`를 찾기 쉬운 표지값으로 바꾸고 그 값을 `assert_no_credentials`의 목록에 더한다 | — |

TST-3은 major로 올리지 않았다. 점검 전 확인의 `_http_get`이 응답의 `Set-Cookie`를 읽고 버리기 때문이다(`scripts/login_check.py:2314-2343`). 그래서 TC-2.4.4가 다루는 세 출력에 쿠키 값이 닿을 구조적 경로가 없고, 요구 자체는 코드에서 지켜진다. 단언되지 않은 것은 Location에 실린 `state`와 `nonce`뿐이다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `scripts/prod_env.py:94-110`, `scripts/prod_env.py:403-412`, `docs/INFRA.md:152` | ADR-034 운영 값("설정은 이 스크립트 한 곳에서 정한다") | 이미 있는 서비스와 Job은 `--set-secrets`로만 갱신하고 `SERVICE_SETTINGS`와 `JOB_SETTINGS`를 다시 걸지 않는다. 그래서 그 상수를 고치고 다시 돌려도 운영은 그대로인데 출력은 "갱신"이다 | 갱신 경로에도 update가 받는 설정을 함께 넘긴다. 아니면 문서와 독스트링을 "만들 때 정한다"로 좁힌다(사람의 판단이 필요하다) | — |
| BEH-2 | minor | `scripts/prod_env.py:404-416`, `README.md:275-283`, `phases/2-deploy/MANUAL.md:19-24` | E2 전역 못 박을 것 5 | 처음 배포할 때 `prod_env.py`가 새 이미지의 서비스를 인증 없이 부를 수 있게 먼저 띄운다. Job은 만들기만 하고 마이그레이션은 하지 않는다. 그래서 그 사이와 뒤따르는 마이그레이션이 실패한 경우에 새 코드가 빈 스키마나 옛 스키마 위에서 돈다 | 처음 만들 때는 Job을 만들고 마이그레이션을 실행한 뒤 서비스를 만들게 순서를 바꾼다. 아니면 README 6번에 이 위험을 적는다 | — |
| BEH-3 | minor | `phases/2-deploy/MANUAL.md:28-41`, `README.md:317-323`, `.gitignore:1-4`, `scripts/execute.py:129-158` | step6.md 금지사항(인증서·개인 키를 커밋하지 않음) | MANUAL 6·7번은 mkcert 인증서와 개인 키를 worktree 최상위에 만들고 상대 경로로 넘기게 한다. README는 레포 밖의 `~/.diegesis-tls`에 둔다. 그 키는 `.gitignore`가 무시하지 않으며, `execute.py`의 깨끗한 작업 트리 확인은 "커밋하거나 stash하라"고 안내한다 | MANUAL 6·7번을 README처럼 `~/.diegesis-tls`와 절대 경로로 고치고, `.gitignore`에 `*.pem`을 더한다 | SEC-6(병합) |
| BEH-5 | minor | `docs/ARCHITECTURE.md:451`, `docs/ARCHITECTURE.md:486-488` | CLAUDE.md "결정을 기록하는 규칙"(D-42, D-43) | ARCHITECTURE §9의 "배포 인프라" 행은 ADR-023만 가리키고 ADR-034의 선택(Cloud Run, Neon, Secret Manager, WIF)이 없다. §8의 `scripts/` 설명도 "로컬 개발용 예시 데이터 만들기 등"으로 남아 있다. S2.5의 산출물 목록에서 ARCHITECTURE가 빠졌다 | §9에 ADR-034의 선택과 링크를 더하고, §8의 `scripts/` 설명에 운영 반영 스크립트와 점검 스크립트를 더한다 | — |

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 운영 DB 연결이 인증서를 확인하지 않음 | SEC-1 | 중간: 점검 스크립트와 앱 엔진의 SSLContext, `prod_env.py`의 `ssl` 규칙, ADR-034와 CONFIGURATION 3.2절, 테스트. 사람의 판단 필요(ADR 변경) |
| 2 | 반영 확인이 트래픽을 받는 리비전을 보지 않음 | COR-1 | 작음: `cloud-run-deploy.sh`의 describe에 traffic 확인, 셸 테스트 케이스, `prod_env.py`에도 같은 확인 |
| 3 | 테스트가 Job 이미지 갱신 실패, 값의 끝 개행·비활성 버전, TC-2.4.4의 쿠키 쪽을 반증하지 못함 | TST-1, TST-2, TST-3 | 작음: 가짜 스위치 하나, 픽스처 둘, 표지값 |
| 4 | MANUAL이 개인 키를 worktree에 만들게 함 | BEH-3 | 한두 줄: MANUAL 6·7번, `.gitignore` |
| 5 | 처음 배포에서 서비스가 마이그레이션보다 먼저 뜸 | BEH-2 | 중간: `prod_env.py`의 생성 순서 또는 README·MANUAL의 순서 |
| 6 | 갱신 경로가 서비스·Job 설정을 다시 걸지 않음 | BEH-1 | 작음: update 인자, 또는 문서 문구. 사람의 판단 필요 |
| 7 | 허용 바인딩 확인, 콜드 스타트 제한 시간, 마이그레이션 경합 | COR-3, COR-4, COR-2 | 작음 |
| 8 | CI 권한 범위, deny 규칙의 범위, 비밀번호의 `/` | SEC-2, SEC-3, SEC-4 | 작음: 문서와 규칙 몇 줄, 예외 처리 |
| 9 | 문서 정리(GLOSSARY, 버전 표기, 중복, 4.2절, ARCHITECTURE) | ARC-1, ARC-2, ARC-3, ARC-5, BEH-5 | 문서만 |

## 이전 라운드 대조

1차라 해당 없음.

## 잘 된 것 (재검증 불필요)

- step0~step6의 반증 조건 27개를 별도 worktree에서 변이로 넣어 보았고 모두 빨갛게 됐다. 반증 조건 밖의 변이(서비스 생성의 설정 누락, IAM 바인딩 생략, 헬스체크 무시, 배선의 `prod`·`tls`·`backend_https` 누락, 운영 DSN의 read-only 누락, `Max-Age=0`을 심은 것으로 세기, hostname 확인만 끄기 등)도 빨갛다.
- RED 커밋은 step0~6 모두 구현보다 먼저 있다(`55cf105`, `390af49`, `239d785`, `4d3f134`, `4707514`, `17272f2`, `88e16f9`). step2와 step3의 RED 커밋에 든 구현 파일은 껍데기뿐이다.
- Epic 1 테스트의 diff에는 `CheckSettings.local`로 바꾼 줄, 파일 이름(`.env.local`), 주석만 있다. 지워지거나 약해진 단언이 없다.
- `prod_env.py`는 확인이 끝나기 전에 실행기를 부르지 않는다. 비밀값은 `versions add --data-file=-`의 표준 입력으로만 넘어간다. 각 명령을 차례로 실패시킨 80회와 검증 오류 7가지에서 값이 인자·출력·예외에 나가지 않았다(security 실측). pydantic 오류는 `include_input=False`로 받는다.
- `prod_env.py`의 설정 클래스 검증은 init 인자만 본다. 환경변수와 작업 폴더의 `.env.local`이 결과를 바꾸지 않는다(실측).
- `cloud-run-deploy.sh`는 `if ! out="$(…)"`로 종료 코드를 지키며 각 gcloud 실패를 1로 끝낸다. 최신 확인은 두 번이고 메인 셸에서 끝난다. 갱신에는 `--image`만 넘긴다. 입력은 정규식으로 엄격히 확인한다.
- `ci.yml`의 `deploy`는 `needs: [image]`이고, job 수준 `if`로 main의 push에서만 돈다. `id-token: write`는 이 job에만 있고, `credentials_json`은 없다. 인증 전에 등록을 확인하며, `run:`에 `${{ }}`를 직접 넣지 않는다. 테스트는 YAML 구조를 보고 등록 확인 step을 실제 bash로 돌린다.
- 점검 스크립트의 운영 모드는 환경변수를 보지 않는다. `https://localhost|127.0.0.1:포트`와 https 백엔드만 받는다. 대역 서버는 loopback에만 바인드하고 고정된 백엔드 하나로만 넘긴다(열린 프록시 없음). 백엔드 인증서는 기본 컨텍스트로 확인하고 확인을 끄는 옵션이 없다. 핸드셰이크는 연결마다의 스레드에서 한다(유휴 연결이 있어도 응답하는 것을 실측). `app/`을 import하지 않는다.
- `asyncpg_dsn`의 `ssl=`→`sslmode=` 변환은 퍼센트 인코딩된 비밀번호와 다른 질의 인자를 바꾸지 않는다(asyncpg로 실측).
- 설정 클래스의 `env_file`은 `.env.local` 하나이고 `.env.prod`는 묶음으로도 들어 있지 않다. 스모크 (5)는 세 이름을 찾고, `.gitignore`와 `.dockerignore`는 두 파일을 뺀다.
- index.json의 step 0~7 summary에 적힌 테스트 수(56, 145, 43, 138, 10)와 함수·배선이 코드와 맞는다.
- INFRA, CONFIGURATION, README에 비교한 후보나 바뀐 경위가 없다. 기존 ADR의 상태 칸은 괄호로 보충하는 관행대로 고쳤다. `INFRA.md#…` 앵커가 모두 맞는다.
- 새 의존성이 없고(`pyproject.toml`·`uv.lock` 변경 없음), `# type: ignore`·`# noqa`·`cast`도 새로 들어오지 않았다.

## 이 리뷰가 판정하지 않은 것

- `testcase.md`의 "이 Epic에서 판정하지 않는 것"에 따라 다음은 판정하지 않았다.
  - `deploy` job이 실제 GCP에서 성공하는지(머지 후 그 커밋의 CI로 확인)
  - README의 운영 환경을 처음 세우는 명령의 실제 실행 결과
  - 프론트엔드 호스팅의 `/api` 넘김과 `Origin` 보존
  - Cloud Run·Neon의 응답 시간
  - 점검 스크립트의 출력 형식
- `MANUAL.md`의 TC-2.4.5(계정 A의 운영 로그인·로그아웃)와 TC-2.4.6(계정 B의 거절)은 사람이 확인할 항목이며, 아직 체크되지 않았다.
- `scripts/compose-smoke.sh`는 orchestrator도 sub-agent도 실행하지 않았다(이미지 빌드가 필요하다). (5) 검사의 변경은 코드 판독과 `tests/infra/test_compose_smoke.py`의 가짜 스택 테스트로만 확인했다. shellcheck는 이 컴퓨터에 없어 돌리지 않았다.
- SEC-5(Cloud Run의 요청 로그가 `/api/auth/google/callback`의 쿼리, 곧 `code`와 `state`를 남긴다)는 범위 밖으로 기각했다. E2가 "로그와 알림"을 INFRA.md 3.8절의 미정 항목으로 남겼기 때문이다. 3.8절에서 로그를 정할 때 이 경로를 로그에서 빼는 필터를 함께 정해야 한다. Epic 1의 "못 박을 것"이 앱의 접근 로그에서만 쿼리를 뗀다.
- 기각한 sub-agent 지적 4건 (근거 불일치 1 · 범위 밖 1 · 중복 2)
  - ARC-4(새 `Any`): `finish_request`의 `client_address: Any`는 typeshed의 기반 시그니처(`_RetAddress = Any`)를 그대로 옮긴 재정의다. 같은 파일에 전례(`log_message(*args: Any)`)도 있어 검사 후퇴로 보지 않았다.
  - SEC-5: 위와 같이 범위 밖이다.
  - BEH-4는 ARC-1에, SEC-6은 BEH-3에 병합했다.

<!-- verdict: critical=0 major=2 minor=17 -->
