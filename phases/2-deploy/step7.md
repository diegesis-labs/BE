# Step 7: deploy-docs

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-2/E2-deploy.md` — 전부. 특히 "입력", "끝나는 조건", S2.5
- `docs/ADR.md` — **ADR-034**, **ADR-035**, ADR-023, ADR-014, ADR-015
- `docs/DECISIONS.md` — D-55(Google 콘솔에 테스터를 등록하지 않음)
- `docs/INFRA.md` — 전부
- `docs/HARNESS.md` — 5절
- `README.md` — 전부. 특히 "로컬에서 서버 띄우기", "허용 목록에 사람 넣고 빼기", "로컬에서 Google 로그인 점검하기", "문서", "폴더 구조"
- `tests/infra/test_readme_allowlist.py` — README의 허용 목록 SQL을 제목으로 찾아 실행하는 테스트
- 이전 step들이 만든 것: `scripts/prod_env.py`(모듈 독스트링, 상수), `scripts/cloud-run-deploy.sh`(머리 주석), `.github/workflows/ci.yml`의 `deploy` job, `scripts/login_check.py`의 운영 모드(모듈 독스트링, `--help`)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

정해진 배포 구성과 운영 절차를 문서에 적는다. 코드는 바꾸지 않는다.

**모든 문서에 지키는 규칙** (CLAUDE.md의 "결정을 기록하는 규칙"): INFRA.md, CONFIGURATION.md, README, DEVELOPMENT.md, HARNESS.md에는 지금의 결정만 적는다. 비교한 후보, "처음에는 ~였다", 바뀐 경위를 적지 않고, 이유는 ADR-034나 ADR-035로 링크한다. `docs/ADR.md`와 `docs/DECISIONS.md`는 고치지 않는다.

### 1. `docs/INFRA.md`

- **절의 번호와 제목은 바꾸지 마라.** 이유: `docs/ADR.md`, `docs/DECISIONS.md`, `docs/API.md`, `docs/ARCHITECTURE.md`, Epic 문서가 `INFRA.md#31-…`, `#37-자동-배포` 같은 앵커와 "3.7절" 같은 번호로 가리키며, 기록 문서는 링크를 고치려고 손대지 않는다.
- 머리말과 1절의 표를 지금의 결정으로 고친다: 백엔드는 `diegesis-front`의 Cloud Run 서비스 `diegesis-be`(asia-southeast1), 데이터베이스는 Neon(싱가포르, PostgreSQL 19, 직접 연결), 운영 값은 `.env.prod`를 원본으로 Secret Manager, 자동 반영은 `main`의 CI의 `deploy` job(ADR-034). 프론트엔드는 같은 프로젝트의 Cloud Run(asia-northeast3)에 있다(ADR-034의 맥락). "로그인이 동작하는 곳"의 행은 운영의 로그인을 ADR-035의 방법으로 확인한다는 것으로 고친다.
- 3절의 머리에 3.1, 3.2, 3.6, 3.7은 정해졌으며 정해진 내용과 남은 고려사항을 적는다는 한 문장을 둔다.
- 3.1: 선택지의 표를 지우고 Cloud Run에 올린다는 것(ADR-034)을 적는다. 요청 본문의 크기와 요청 시간의 제한은 묶음 적재를 만들 때 확인할 고려사항으로 남긴다. "Firebase Hosting"을 가리키는 문장은 프론트엔드의 호스팅이 `/api`를 넘긴다는 일반적인 말로 고친다(프론트엔드가 그것을 어떻게 넘길지는 프론트엔드의 연결 작업이 정한다).
- 3.2: 선택지의 표를 지우고 Neon의 무료 등급(리전, 버전, pgvector, 한계: 저장 1GB, 한 달 100 CU-hours, 5분 뒤 잠듦, 되돌릴 수 있는 기간 6시간)을 적는다. 운영의 데이터베이스에 SQL을 실행하는 방법(Neon 콘솔의 SQL Editor)도 적는다.
- 3.5: "PostgreSQL을 둘 곳(3.2절)을 정할 때 접속하는 방법도 함께 정합니다"를 지금의 방법(README의 운영 절차)으로 고친다. 운영의 돌아올 주소와 `FRONTEND_URL`은 운영 점검 동안 `https://localhost:5173`이고, 프론트엔드를 연결할 때 프론트엔드의 주소로 바꾼다는 것(ADR-035)을 적는다.
- 3.6: 값을 보관하는 곳(Secret Manager의 `diegesis-be-<키>`, 읽는 것은 `be-run`뿐)과 바꾸는 법(`.env.prod`를 고치고 `scripts/prod_env.py`)을 적는다.
- 3.7: 그림의 "(E2에서 추가)"를 지우고 `deploy`(Workload Identity Federation → 마이그레이션 Job → 서비스의 이미지 → 헬스체크)를 그린다. "아직 남아 있습니다"의 목록을 지금의 결정(sha 태그로 반영, 마이그레이션은 서비스보다 먼저 Job으로, 준비 상태 엔드포인트는 만들지 않음, `linux/amd64` 하나, 반영 직전의 최신 확인)으로 바꾼다. GitHub에 등록하는 값의 표에 variable `GCP_WORKLOAD_IDENTITY_PROVIDER`와 `GCP_DEPLOY_SERVICE_ACCOUNT`를 더한다(값을 얻는 법은 README의 운영 절차로 링크).
- 3.3, 3.4, 3.8, 3.9와 4절은 정해지지 않은 것이므로 그대로 둔다. 다만 3.9의 "서울 리전" 같은 문장이 지금의 결정과 어긋나면 사실에 맞게 고친다.

### 2. `docs/CONFIGURATION.md`

- 1절: 로컬에서는 레포 최상위의 `.env.local`을 설정 클래스가 읽는다. 운영의 값은 `.env.prod`에 두며, 설정 클래스는 이 파일을 읽지 않는다. 운영에서는 `scripts/prod_env.py`가 그 값을 Secret Manager를 거쳐 Cloud Run의 환경변수로 넘긴다(ADR-034). 그림과 목록의 `.env`를 고친다. 두 파일 모두 커밋하지 않는다.
- 2절: `cp .env.example .env.local`, compose는 `.env`만 저절로 읽으므로 `--env-file .env.local`을 붙인다는 것, 그리고 지금의 세 값 설명을 `.env.local`로 고친다.
- 3.2절: 운영의 `DATABASE_URL`의 꼴(`postgresql+asyncpg://<사용자>:<비밀번호>@<Neon의 직접 연결 호스트>/<데이터베이스>?ssl=require`)과, Neon이 주는 주소에서 무엇을 바꾸는지(`postgresql://` → `postgresql+asyncpg://`, `sslmode`와 `channel_binding`을 빼고 `ssl=require`, `-pooler`가 붙지 않은 호스트)를 적는다.
- 3.1절이나 알맞은 곳에, 운영에서 `PORT`는 Cloud Run이 정하므로 `.env.prod`에 넣지 않는다는 것을 적는다.
- 4절: 제목을 `.env.local` 파일의 예시로 고치고, `.env.prod` 파일의 예시를 더한다(값은 모두 자리표시자. 실제처럼 보이는 비밀값을 적지 마라).

### 3. `README.md` — "운영" 절을 더한다

"로컬에서 Google 로그인 점검하기" 다음에 운영 절을 두고, "문서"와 "폴더 구조"에 새 스크립트를 더한다. 운영 절의 하위 절은 넷이다. 명령은 그대로 따라 할 수 있게 코드 블록으로 쓰고, 사람마다 다른 값은 `<…>` 자리표시자로 쓴다. 비밀값, Neon의 조직 ID와 프로젝트 ID, GCP의 프로젝트 번호를 적지 마라(프로젝트 번호는 `gcloud projects describe diegesis-front --format='value(projectNumber)'`로 얻게 한다).

1. **운영 환경을 처음 세우기** — 한 번만 하는 일. 순서:
   - Neon: `neon projects create --name diegesis --region-id aws-ap-southeast-1 --pg-version 19 --org-id <Neon 조직 ID>`. 연결 문자열은 `neon connection-string --project-id <프로젝트 ID>`로 얻고, 화면에 띄우지 말고 3.2절의 꼴로 바꿔 `.env.prod`에 넣는다는 것.
   - GCP API: `gcloud services enable run.googleapis.com secretmanager.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project diegesis-front`.
   - 서비스 계정: `be-run`(서버와 마이그레이션 Job이 쓴다. 역할은 시크릿마다 `scripts/prod_env.py`가 준다), `be-deploy`(CI가 쓴다). `be-deploy`에 프로젝트의 `roles/run.developer`와, `be-run`에 대한 `roles/iam.serviceAccountUser`를 준다.
   - Workload Identity Federation: 풀 `github`, OIDC 제공자 `diegesis-be`(발급자 `https://token.actions.githubusercontent.com`, 속성 매핑 `google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref`, 조건 `assertion.repository=='diegesis-labs/BE' && assertion.ref=='refs/heads/main'`). `be-deploy`에 `principalSet://iam.googleapis.com/projects/<프로젝트 번호>/locations/global/workloadIdentityPools/github/attribute.repository/diegesis-labs/BE`의 `roles/iam.workloadIdentityUser`를 준다.
   - GitHub의 Actions variable: `gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --body projects/<프로젝트 번호>/locations/global/workloadIdentityPools/github/providers/diegesis-be`, `gh variable set GCP_DEPLOY_SERVICE_ACCOUNT --body be-deploy@diegesis-front.iam.gserviceaccount.com`.
   - 처음 배포: `.env.prod`를 채운 뒤(형식은 CONFIGURATION.md) `uv run python -m scripts.prod_env --image docker.io/<DOCKERHUB_IMAGE>:sha-<main의 최신 커밋>`로 서비스와 Job을 만들고, `GITHUB_SHA=<그 커밋> GITHUB_REPOSITORY=diegesis-labs/BE scripts/cloud-run-deploy.sh docker.io/<DOCKERHUB_IMAGE>:sha-<그 커밋>`로 마이그레이션과 헬스체크를 한다. 이후에는 `main`에 합칠 때마다 CI가 반영한다.
2. **운영의 값을 바꾸기** — `.env.prod`를 고치고 `uv run python -m scripts.prod_env`. 바뀐 값만 새 버전이 되고, 서비스와 Job이 새 버전을 가리키는 새 리비전으로 바뀐다는 것. CI는 값을 바꾸지 않는다는 것.
3. **운영의 허용 목록** — "허용 목록에 사람 넣고 빼기"의 SQL을 Neon 콘솔의 SQL Editor에서 그대로 실행한다. SQL을 운영 절에 옮겨 적지 말고 그 절로 링크한다. 이유: `tests/infra/test_readme_allowlist.py`가 그 절의 SQL을 실행해서 확인하며, 옮겨 적으면 둘이 어긋난다.
4. **운영 로그인 점검하기** — 준비할 것(`.env.prod`의 `FRONTEND_URL=https://localhost:5173`, Google 콘솔에 `https://localhost:5173/api/auth/google/callback` 등록, `brew install mkcert`, `mkcert -install`, `mkcert localhost 127.0.0.1`, 허용 목록에 계정 A), 실행하는 명령(`scripts/login_check.py --prod …`), 결과를 읽는 법(로컬과 같으며 표는 `docs/backlog/epic-2/testcase.md`의 "운영 로그인 점검의 테이블 상태", `Secure`가 붙어야 한다는 것). 점검이 끝난 뒤에도 운영의 `FRONTEND_URL`은 프론트엔드를 연결할 때까지 그대로 둔다는 것(ADR-035).

"허용 목록에 사람 넣고 빼기" 절의 제목과 그 절의 `sql` 블록은 바꾸지 마라. 이유: 위의 테스트가 제목으로 그 절을 찾는다.

### 4. 나머지 문서

- `docs/DEVELOPMENT.md`: 개발자의 `.env`를 가리키는 곳을 `.env.local`로 고친다(예: 통합 테스트는 개발자의 `.env.local`에 접속하지 않는다).
- `docs/HARNESS.md` 5절: 무인 실행은 운영의 자격 증명이 없는 환경에서 돌린다는 문장 뒤에, gcloud에 로그인한 컴퓨터에서 `scripts/harness-run.sh`를 띄울 때에는 `CLOUDSDK_CONFIG`를 빈 임시 폴더로 두어 무인 세션의 gcloud가 그 자격 증명을 쓰지 못하게 한다는 것과 그 명령의 예(`CLOUDSDK_CONFIG="$(mktemp -d)" scripts/harness-run.sh <task>`)를 적는다. 그리고 `.env.local`과 `.env.prod`는 Claude Code의 읽기와 쓰기에서 빠져 있다(`.claude/settings.json`의 deny)는 것을 적는다.
- 위 문서와 `docs/ARCHITECTURE.md`, `docs/GLOSSARY.md`, `.claude/skills/` 아래에서 로컬의 `.env` 파일을 가리키는 곳이 더 있으면 `.env.local`로 고친다. compose가 저절로 읽는 파일의 이름으로서의 `.env`, `.gitignore`와 `.dockerignore`의 규칙은 그대로 둔다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_readme_allowlist.py -v
scripts/check.sh
```

**반증 조건** — 없음. 이 step은 문서만 고친다. README의 허용 목록 절이 깨지는 것은 위의 테스트가 잡는다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아래를 직접 확인한다:
   - `grep -rn "INFRA.md#" docs README.md`의 앵커가 모두 지금의 INFRA.md의 제목과 맞는가?
   - INFRA.md, CONFIGURATION.md, README에 비교한 후보나 바뀐 경위가 남아 있지 않은가?
   - README의 명령에 비밀값, Neon의 조직 ID와 프로젝트 ID, GCP의 프로젝트 번호가 없는가?
3. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
4. 결과에 따라 `phases/2-deploy/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `docs/ADR.md`와 `docs/DECISIONS.md`를 고치지 마라. 이유: 이 Epic의 결정은 이미 ADR-034와 ADR-035에 기록되어 있고, 기록 문서는 그 머리말의 방법으로만 바꾼다.
- 코드(`app/`, `scripts/`, `tests/`, `.github/`)를 고치지 마라. 이유: 이 step은 문서만 다룬다. 코드의 안내 문구가 문서와 어긋나면 고치지 말고 summary에 적는다.
- README의 명령을 실행하지 마라(`gcloud`, `neon`, `gh`, `mkcert`, `scripts.prod_env`, `cloud-run-deploy.sh`, `login_check.py`). 이유: 무인 세션은 운영의 리소스와 GitHub의 설정을 바꾸지 않는다(Epic 전역의 못 박을 것).
- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나 만들지 마라. 이유: 개발자의 비밀값이 든 파일이다.
- `.claude/settings.json`을 고치지 마라. 이유: 무인 세션은 이 파일을 고칠 수 없고, deny 규칙은 사람이 이미 더했다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
