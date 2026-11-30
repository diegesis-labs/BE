---
title: Epic 2 테스트 케이스
description: Epic 2의 Story가 지켜야 하는 것을 확인하는 테스트 케이스의 목록이다.
---

# Epic 2 테스트 케이스

운영의 리소스를 다루는 스크립트(`scripts/prod_env.py`, `scripts/cloud-run-deploy.sh`)의 테스트는 실제 `gcloud`, `git`, `curl`을 부르지 않습니다. 가짜 실행기나 `PATH`에 둔 가짜 명령이 받은 인자와 표준 입력을 기록하고, 테스트는 그 기록을 봅니다. 테스트에 쓰는 비밀값은 `s3cr3t-db-password`처럼 출력에서 찾기 쉬운 가짜 값입니다.

## S2.1 환경변수 파일의 분리

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-2.1.1 | S2.1 | unit | 작업 폴더에 `DATABASE_URL`과 나머지 필수 값을 담은 `.env.local`만 두고 설정을 읽습니다. | 설정이 `.env.local`의 값을 가집니다. **설정 클래스가 여전히 `.env`를 읽으면 실패해야 합니다.** | ADR-034 |
| TC-2.1.2 | S2.1 | unit | 작업 폴더에 필수 값을 담은 `.env`와 `.env.prod`를 두고(`.env.local`은 없음), 환경변수 없이 설정을 읽습니다. | `DATABASE_URL`이 없다는 검증 오류로 실패합니다. 두 파일의 값이 하나도 읽히지 않습니다. **`env_file`에 `.env.prod`나 `.env`를 (묶음으로라도) 넣으면 실패해야 합니다.** | ADR-034 |
| TC-2.1.3 | S2.1 | unit | 로컬 로그인 점검 스크립트가 값을 읽는 파일과, 서버를 띄우라는 안내의 명령을 봅니다. | 읽는 파일의 이름이 레포 최상위의 `.env.local`이고, 안내하는 compose 명령에 `--env-file .env.local`이 들어 있습니다. | ADR-034 |
| TC-2.1.4 | S2.1 | integration | compose 스모크의 이미지 검사에, 이미지 안에 `.env.local`이나 `.env.prod`가 있는 경우를 줍니다. | 두 경우 모두 스모크가 실패합니다. `.dockerignore`는 `.env.prod`를 뺍니다. **`.env`라는 이름만 찾으면 실패해야 합니다.** | ADR-034, ADR-014 |
| TC-2.1.5 | S2.1 | unit | 엔진을 만드는 함수에 `ssl`이 `require`, `verify-ca`, `verify-full`인 Neon의 주소와 `ssl`이 없는 로컬의 주소를 주고, 첫 접속에서 asyncpg가 받는 인자를 봅니다. | 앞의 셋은 인증서를 확인하고(`CERT_REQUIRED`) 호스트 이름도 확인하는 `SSLContext`를 `ssl`로 받고, 호스트와 데이터베이스와 사용자는 주소 그대로입니다. 로컬의 주소에는 `ssl`이 없습니다. **문자열 `require`를 그대로 넘기면 실패해야 합니다.** | ADR-036 |

## S2.2 운영의 값을 반영하는 스크립트

이 절의 "올바른 `.env.prod`"는 `DATABASE_URL=postgresql+asyncpg://u:s3cr3t-db-password@ep-x.ap-southeast-1.aws.neon.tech/neondb?ssl=require`, `FRONTEND_URL=https://localhost:5173`, `GOOGLE_CLIENT_ID=id.apps.googleusercontent.com`, `GOOGLE_CLIENT_SECRET=s3cr3t-google`을 담은 파일입니다. 각 케이스는 적힌 것만 바꿉니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-2.2.1 | S2.2 | unit | 올바른 `.env.prod`에서 하나씩 바꿉니다. 필수 키를 빼거나, 값을 비우거나, `PORT`·`K_SERVICE`·`CLOUD_RUN_JOB` 같은 예약된 이름을 넣거나, 설정 클래스에 없는 키(`GOOGLE_CLIENT_SECRT`)를 넣거나, `DATABASE_URL`을 `postgresql://`로 시작하게 하거나 `sslmode`나 `channel_binding`을 붙이거나 `ssl`을 빼거나 호스트를 `-pooler`가 붙은 주소로 두거나, `FRONTEND_URL`을 `http://localhost:5173`으로 둡니다. 그리고 설정 클래스가 받지 않는 값(`FRONTEND_URL`의 끝에 `/`)을 넣습니다. 마지막으로 `GOOGLE_CLIENT_SECRET`을 파일에서 빼고 같은 이름의 환경변수에 넣습니다. | 모두 0이 아닌 종료 코드로 끝나며, 무엇이 잘못됐는지(키의 이름)를 출력하고, 가짜 실행기는 한 번도 불리지 않습니다. **값을 올린 뒤에 확인하도록 구현하거나, 확인이 환경변수나 작업 폴더의 `.env.local`을 읽으면 실패해야 합니다.** | ADR-034, CONFIGURATION.md 3절 |
| TC-2.2.2 | S2.2 | unit | 올바른 `.env.prod`로, 시크릿이 하나도 없는 상태에서 반영합니다. | 키마다 시크릿 `diegesis-be-<키>`를 만들고 값을 새 버전으로 올립니다. 값은 그 명령의 표준 입력으로만 넘어갑니다. 가짜 실행기가 받은 모든 명령의 인자, 스크립트의 표준 출력과 표준 오류에 `s3cr3t-db-password`와 `s3cr3t-google`이 없습니다. **값을 `--data-file`의 임시 파일이나 인자로 넘기면 실패해야 합니다.** | ADR-034 |
| TC-2.2.3 | S2.2 | unit | 최신 버전의 값이 `.env.prod`와 같은 시크릿 하나와 다른 시크릿 하나가 있는 상태에서 반영합니다. | 값이 다른 시크릿에만 새 버전을 올리고, 같은 시크릿에는 올리지 않습니다. 두 시크릿 모두 `be-run@diegesis-front.iam.gserviceaccount.com`에 `roles/secretmanager.secretAccessor`를 줍니다. | ADR-034 |
| TC-2.2.4 | S2.2 | unit | 서비스와 Job이 모두 있는 상태에서 반영합니다. | 서비스와 Job에 똑같은 `--set-secrets` 목록을 겁니다. 목록은 `.env.prod`의 모든 키를 담고, 각 참조는 그 시크릿의 숫자 버전을 가리킵니다(`latest`가 아님). 이미지는 바꾸지 않습니다. **서비스만 갱신하거나, `latest`를 참조하면 실패해야 합니다.** | ADR-034 |
| TC-2.2.5 | S2.2 | unit | 서비스와 Job이 없는 상태에서 `--image asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub/x/diegesis-be:sha-<40자리 16진수>`로 반영하고, 같은 상태에서 `--image` 없이 반영하고, `--image …:latest`로 반영합니다. | 첫째는 Job을 그 이미지와 서비스 계정 `be-run`으로 `alembic upgrade head`를 실행하며 다시 시도하지 않게 만들어 실행하고(`--wait`), 그 뒤에 서비스를 같은 이미지로 asia-southeast1, 서비스 계정 `be-run`, 포트 8080, 인증 없이 부를 수 있게, 최소 0개와 최대 3개의 인스턴스, 1 vCPU와 512Mi로 만듭니다. Job만 있으면 Job의 이미지를 그 이미지로 바꿔 실행합니다. Job의 실행이 실패하면 서비스를 만들지 않고 1로 끝나며, 다시 돌리면 실행부터 다시 합니다. 서비스가 있으면 Job을 실행하지 않습니다. **서비스를 마이그레이션보다 먼저 만들거나, Job을 만들기만 하고 실행하지 않으면 실패해야 합니다.** 둘째와 셋째는 아무것도 바꾸지 않고(가짜 실행기에 바꾸는 명령이 없음) 0이 아닌 종료 코드로 끝납니다. | ADR-034, ADR-037, ADR-040 |

## S2.3 자동 반영

TC-2.3.1부터 TC-2.3.5까지와 TC-2.3.7은 `scripts/cloud-run-deploy.test.sh`의 셸 테스트입니다. 가짜 `gcloud`, `git`, `curl`을 `PATH`에 두고, `GITHUB_SHA`와 `GITHUB_REPOSITORY`를 줍니다. 가짜 `curl`은 헬스체크와 Docker Hub의 토큰과 이미지 목록에 답하고, 가짜 `gcloud`는 Cloud Run처럼 Job의 실행과 리비전의 이미지를 `<원격 저장소>/<이름>/<저장소>@<digest>`로 답합니다. `<원격 저장소>`는 `asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub`입니다.

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-2.3.1 | S2.3 | unit | `main`의 최신이 `GITHUB_SHA`이고, 모든 명령이 성공하는 상태에서 `<원격 저장소>/x/diegesis-be:sha-$GITHUB_SHA`로 반영합니다. | 가짜 `gcloud`가 받은 순서가 Job의 이미지 갱신, Job의 실행(`--wait`), 서비스의 이미지 갱신, 서비스의 조회입니다. 모든 명령에 그 이미지와 같은 프로젝트와 리전이 쓰이고, 헬스체크가 불리며, 종료 코드는 0입니다. 그 전에 Docker Hub에서 그 저장소의 익명 토큰과 그 태그의 이미지 목록을 시간 제한을 두고 읽습니다. **서비스를 마이그레이션보다 먼저 바꾸거나 `--wait` 없이 실행하면 실패해야 합니다.** | ADR-034, ADR-038, ADR-040 |
| TC-2.3.2 | S2.3 | unit | Job의 실행이 실패합니다. | 서비스의 이미지를 바꾸는 명령이 불리지 않고, 종료 코드는 0이 아닙니다. **실패를 무시하고 이어 가면 실패해야 합니다.** | ADR-034 |
| TC-2.3.3 | S2.3 | unit | `main`의 최신이 `GITHUB_SHA`가 아닙니다. 그리고 Job의 실행 뒤에 `main`의 최신이 바뀝니다. | 첫째는 `gcloud`를 한 번도 부르지 않고 종료 코드 0으로 끝납니다. 둘째는 서비스의 이미지를 바꾸지 않고 종료 코드 0으로 끝납니다. 둘 다 건너뛴 이유를 출력합니다. **최신인지를 한 번만 확인하면 둘째에서 실패해야 합니다.** | ADR-034 |
| TC-2.3.4 | S2.3 | unit | 헬스체크가 실패하거나, 서비스가 쓰는 이미지가 반영한 이미지와 다르거나, 트래픽을 모두 받는 리비전이 다른 digest의 이미지로 돕니다. | 종료 코드가 0이 아닙니다. | ADR-034, ADR-038 |
| TC-2.3.5 | S2.3 | unit | 이미지의 태그가 `latest`이거나 `sha-<다른 커밋>`이거나, 이미지가 원격 저장소 밖(`docker.io`, 다른 레지스트리, 같은 프로젝트의 다른 저장소)에 있거나, 인자가 없습니다. | `gcloud`를 부르지 않고 0이 아닌 종료 코드로 끝납니다. | ADR-034, ADR-040, INFRA.md 3.7절 |
| TC-2.3.6 | S2.3 | unit | `.github/workflows/ci.yml`을 읽습니다. | `deploy` job은 `image`를 기다리고 `main`의 push에서만 돌며, 권한은 정확히 `contents: read`와 `id-token: write`입니다. 다른 job과 최상위의 권한은 `contents: read`뿐입니다. 인증은 `google-github-actions/auth`에 `workload_identity_provider`와 `service_account`를 variables로 주며, `credentials_json`이 없습니다. 인증하기 전에 두 variable이 비어 있으면 등록할 것을 알리고 실패합니다. 반영 스크립트를 한 번 부르며, 이미지는 원격 저장소의 주소(`asia-southeast1-docker.pkg.dev/diegesis-front/dockerhub/`), `vars.DOCKERHUB_IMAGE`, `:sha-`, 그 커밋(`github.sha`)을 이은 것이고(variable은 step의 `env`로 넘깁니다), `latest`를 쓰지 않습니다. `scripts/prod_env.py`와 `scripts/cloud-run-deploy.sh`의 프로젝트, 리전, 서비스, Job, 원격 저장소의 이름이 같고, 워크플로의 이미지가 그 원격 저장소 아래에 있습니다. 기존의 워크플로 테스트와 actionlint가 통과합니다. **`id-token: write`를 최상위에 두거나, 이미지를 `latest`로 반영하면 실패해야 합니다.** | ADR-034, ADR-014, ADR-040 |
| TC-2.3.7 | S2.3 | unit | Docker Hub에서 digest를 읽지 못합니다(토큰이나 이미지 목록의 조회가 실패, 목록에 linux/amd64 이미지가 없음, 응답이 JSON이 아님). 그리고 마이그레이션 실행이 태그 그대로, `<원격 저장소>/x/diegesis-be@<그 digest>`, `mirror.gcr.io`나 `docker.io`의 같은 저장소에 붙은 그 digest, 다른 저장소의 같은 digest, 같은 저장소의 다른 digest로 기록됩니다. | 첫째는 `gcloud`를 부르지 않고 1로 끝나며 이유를 알립니다. 둘째는 앞의 둘이 0으로 끝나고, 나머지는 서비스의 이미지를 바꾸지 않고 1로 끝나며 반영할 digest를 알립니다. **digest만 보거나 저장소만 보면 실패해야 합니다.** | ADR-038, ADR-040 |

## S2.4 운영 로그인 점검

| TC | Story | 방식 | 케이스 | 합격 기준 | 대응 |
| --- | --- | --- | --- | --- | --- |
| TC-2.4.1 | S2.4 | unit | 운영 모드의 설정을 정합니다. `.env.prod`의 `FRONTEND_URL`을 `https://localhost:5173`, `http://localhost:5173`, `https://diegesis.example`로, `--backend-url`을 `https://be.example.run.app`, `http://be.example.run.app`, 경로가 붙은 주소로, `LOGIN_SESSION_TTL_HOURS`를 있게 또는 없게 둡니다. | `https://localhost:포트`와 https의 백엔드만 받고 나머지는 이유와 함께 거절합니다. 세션의 수명은 `.env.prod`의 값이고 없으면 336시간입니다. 데이터베이스는 `.env.prod`의 `DATABASE_URL`로, 서버의 인증서와 호스트 이름을 확인하는 TLS로 접속하며, 그 연결은 Neon의 프록시를 거쳐도 읽기 전용입니다. 로컬 모드의 설정은 Epic 1과 같습니다. **운영 모드가 http의 `FRONTEND_URL`을 받거나, 인증서를 확인하지 않는 TLS(`sslmode=require`)로 접속하거나, 읽기 전용을 시작 파라미터로만 걸면 실패해야 합니다.** | ADR-035, ADR-036 |
| TC-2.4.2 | S2.4 | unit | 로그인 후의 판정에 `Secure`가 붙은 `diegesis_session`과 붙지 않은 것을 각각 운영 모드와 로컬 모드로 주고, 로그인 시작이 심은 `diegesis_oauth_state`에도 같은 두 경우를 줍니다. | 운영 모드에서는 `Secure`가 없는 쿠키를, 로컬 모드에서는 `Secure`가 있는 쿠키를 표와 다른 것으로 보고합니다. **모드를 보지 않고 판정하면(언제나 `Secure`를 요구하거나 언제나 받아들이면) 실패해야 합니다.** | ADR-035, ADR-027 |
| TC-2.4.3 | S2.4 | unit | openssl로 만든 임시 인증서로 운영 모드의 대역 서버를 띄우고, 같은 방법으로 띄운 HTTPS 가짜 백엔드로 넘기게 합니다. 대역 서버에 TC-1.7.1과 같은 요청을 보냅니다. | 대역 서버가 HTTPS로 응답하고, 가짜 백엔드가 받은 `Host`는 가짜 백엔드의 주소이며, `Origin`, `Referer`, `Cookie`, 본문, 모든 `Set-Cookie`는 TC-1.7.1처럼 보존됩니다. 대역 서버는 백엔드의 인증서를 확인하며, 믿을 수 없는 인증서의 백엔드로는 넘기지 않습니다. **인증서의 확인을 끄고 넘기면 실패해야 합니다.** | ADR-035, ADR-026 |
| TC-2.4.4 | S2.4 | unit | 운영 모드의 설정 출력, 점검 전 확인의 출력, 데이터베이스에 닿지 못했을 때의 출력을 봅니다. | 어느 출력에도 `DATABASE_URL`의 비밀번호와 쿠키의 값이 없습니다. | ADR-035, ADR-026 |
| TC-2.4.5 | S2.4 | manual | 실제 Google 계정 A(운영의 허용 목록에 `user`로 넣은 계정)로, 운영 모드의 점검 스크립트를 따라 게스트 창에서 로그인과 로그아웃을 합니다. | 아래 "점검 1"의 네 시점에서 표와 같습니다. 스크립트가 종료 코드 0으로 끝나고, `display_name`은 사람이 A의 Google 이름과 대조합니다. | ADR-035 |
| TC-2.4.6 | S2.4 | manual | 실제 Google 계정 B(운영의 허용 목록에 없는 계정)로 로그인을 시도합니다. | 아래 "점검 2"의 두 시점에서 표와 같습니다. | ADR-035 |

### 운영 로그인 점검의 테이블 상태

표는 Epic 1의 "로컬 로그인 점검의 테이블 상태"와 같으며, 다른 곳은 굵게 적었습니다. 테이블은 Neon의 운영 데이터베이스이고, `FRONTEND_URL`은 `.env.prod`의 값(`https://localhost:5173`)입니다. 표를 읽는 법(행은 두 계정의 것만 본다, "그대로"는 바로 앞 시점과 같다, 브라우저의 상태는 대역 서버를 지난 요청과 응답으로 본다)은 Epic 1의 것과 같습니다.

**점검 1: 허용된 계정 A의 로그인과 로그아웃 (TC-2.4.5)**

| 시점 | `allowed_emails` | `users` | `login_sessions` | 브라우저 |
| --- | --- | --- | --- | --- |
| 로그인 전 | A의 행이 하나 있고, `role`은 `user`입니다. | A의 행이 없습니다. | A의 행이 없습니다. | 쿠키가 없습니다. `GET /api/me`는 `401`입니다. |
| 로그인 후 | 그대로입니다. | A의 행이 하나 생깁니다. `email`은 소문자이고, `google_sub`는 비어 있지 않으며, `display_name`은 A의 Google 이름이고, `created_at`은 방금입니다. | A의 행이 하나 생깁니다. `token_hash`는 쿠키 값의 SHA-256과 같습니다. `expires_at`은 로그인한 시각에 **`.env.prod`의** `LOGIN_SESSION_TTL_HOURS`(없으면 336시간)를 더한 시각과 1분 안에서 같습니다. | 주소가 `FRONTEND_URL`의 `/`입니다. `diegesis_session` 쿠키에 `HttpOnly`, `SameSite=Lax`, `Path=/`, **`Secure`가 붙습니다.** **로그인을 시작할 때 심은 `diegesis_oauth_state` 쿠키에도 `Secure`가 붙어 있었고,** 지금은 없습니다. |
| 로그아웃 전 | 그대로입니다. | 그대로입니다. | 그대로입니다. `GET /api/me`를 불러도 행이 늘거나 바뀌지 않습니다. | `GET /api/me`가 `200`이고, 본문의 `email`은 A, `role`은 `user`, `display_name`은 A의 Google 이름입니다. |
| 로그아웃 후 | 그대로입니다. | 그대로입니다. 로그아웃은 `users` 행을 지우지 않습니다. | A의 행이 없습니다. | 로그아웃의 응답이 `204`입니다. 이것은 **운영의 서버가** 대역 서버를 거친 요청의 출처 확인을 통과시켰다는 뜻이기도 합니다. `diegesis_session` 쿠키가 없고, `GET /api/me`는 `401`입니다. |

**점검 2: 허용 목록 밖 계정 B의 로그인 시도 (TC-2.4.6)**

| 시점 | `allowed_emails` | `users` | `login_sessions` | 브라우저 |
| --- | --- | --- | --- | --- |
| 로그인 전 | B의 행이 없습니다. | B의 행이 없습니다. | 전체 행의 수를 기록합니다. | 쿠키가 없습니다. |
| 로그인 시도 후 | 그대로입니다. B가 들어가지 않습니다. | 그대로입니다. 허용 목록에 없는 계정의 행을 만들지 않습니다. | 전체 행의 수가 로그인 전과 같습니다. | 주소가 `FRONTEND_URL`의 `/login?error=NOT_ALLOWED`입니다. `diegesis_session`과 `diegesis_oauth_state` 쿠키가 없고, `GET /api/me`는 `401`입니다. |

## 이 Epic에서 판정하지 않는 것

- 프론트엔드의 호스팅이 `/api` 요청을 백엔드로 넘기는지, 그때 `Origin`을 그대로 두는지는 프론트엔드를 연결할 때 판정합니다(ADR-035).
- `deploy` job이 실제 GCP에서 성공하는지는 phase 안에서 판정하지 않습니다. PR을 `main`에 합친 뒤에 그 커밋의 CI로 확인합니다([E2-deploy.md](E2-deploy.md)의 "끝나는 조건").
- 운영 환경을 처음 세우는 명령(서비스 계정, Workload Identity Federation, Neon 프로젝트)은 사람이 실행하며, 테스트로 판정하지 않습니다. 그 결과는 MANUAL 점검의 첫 배포와 운영 로그인 점검이 함께 확인합니다.
- Cloud Run과 Neon의 응답 시간, 잠들었다 깨어나는 시간은 이 Epic에서 재지 않습니다. 위치 알림을 만드는 Epic에서 잽니다.
- 점검 스크립트가 출력하는 형식(표의 모양, 문구)은 판정하지 않습니다. 판정하는 것은 출력된 상태가 위의 표와 같은지입니다.
