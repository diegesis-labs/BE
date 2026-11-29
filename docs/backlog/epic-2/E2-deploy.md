---
title: 배포
description: 백엔드를 GCP Cloud Run과 Neon에 배포하고, main에 합치면 자동으로 반영되게 하며, 운영의 백엔드에서 Epic 1의 Google 로그인, Secure 쿠키, 출처 확인이 동작하는지 점검 스크립트로 확인하는 Epic의 정의다.
---

# Epic 2: 배포

| 항목 | 값 |
| --- | --- |
| GitHub 이슈 | #12 |
| 마일스톤 | 3주차 초 |
| phase | `phases/2-deploy/` |

## 목표

백엔드를 GCP의 Cloud Run에, 데이터베이스를 Neon에 올립니다. 그리고 `main`에 코드가 합쳐지면 CI가 Docker Hub에 올린 이미지로 Neon의 마이그레이션과 Cloud Run의 서비스를 자동으로 바꿉니다. 운영의 값은 레포 최상위의 `.env.prod`를 원본으로 Secret Manager에 두며, 로컬의 환경변수 파일은 `.env.local`로 이름을 바꿔 둘을 나눕니다.

이 Epic이 끝나면 운영의 백엔드에서 Epic 1의 Google 로그인, `Secure` 쿠키, 상태를 바꾸는 요청의 출처 확인이 동작한다는 것이 확인되어 있습니다. 확인은 Epic 1의 로컬 로그인 점검 스크립트에 운영 모드를 더해서 합니다. 이 컴퓨터의 HTTPS 대역 서버가 운영의 백엔드 앞에 서고, 사람은 게스트 창에서 실제 Google 계정으로 로그인과 로그아웃을 합니다([ADR-035](../../ADR.md#adr-035-운영-로그인-점검)). 프론트엔드가 배포된 백엔드에 연결하는 일은 프론트엔드의 별도 작업입니다.

## 입력

- Epic 1이 만든 로그인과 허용 목록, 설정 클래스(`app/core/config.py`), 로컬 로그인 점검 스크립트(`scripts/login_check.py`)와 그 테스트(`tests/infra/test_login_check*.py`)가 있습니다.
- Epic 0이 만든 CI(`.github/workflows/ci.yml`)가 `main`의 이미지를 Docker Hub에 `sha-<커밋>` 태그로 올리고, `tests/infra/test_workflow.py`가 그 규칙을 확인합니다([ADR-014](../../ADR.md#adr-014-ci-검사와-컨테이너-이미지)).
- 배포의 구성은 [ADR-034](../../ADR.md#adr-034-배포-구성과-운영-설정값의-관리)에, 운영 로그인 점검의 방법은 ADR-035에 정해져 있습니다.
- phase를 돌리기 전에 사람이 아래를 준비합니다. 무인 세션은 운영과 GitHub의 자격 증명을 물려받지 않습니다. 남는 경로는 [HARNESS.md](../../HARNESS.md) 5절에 있습니다.
  - Neon의 PostgreSQL 프로젝트(싱가포르, 로컬과 같은 버전)
  - GCP 프로젝트 `diegesis-front`의 서비스 계정 `be-run`과 `be-deploy`, Workload Identity Federation, 필요한 API
  - GitHub의 Actions variable `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`
- MANUAL 점검(S2.4)에는 다음이 필요합니다.
  - 값을 채운 `.env.prod`. Google OAuth 클라이언트의 ID와 비밀값이 들어 있어야 합니다.
  - 그 클라이언트에 `https://localhost:5173/api/auth/google/callback`을 돌아올 주소로 등록한 것
  - mkcert로 만든 localhost의 인증서
  - 실제 Google 계정 두 개. 하나는 운영의 허용 목록에 넣고, 다른 하나는 넣지 않습니다.

## 끝나는 조건

이 Epic이 끝나면 다음이 있습니다.

| 만드는 것 | 하는 일 | 근거 |
| --- | --- | --- |
| `.env.local`과 `.env.prod` | 로컬의 값과 운영의 값을 나눕니다. 앱은 `.env.local`만 읽습니다. | ADR-034 |
| `scripts/prod_env.py` | `.env.prod`를 확인하고 Secret Manager에 올린 뒤, Cloud Run의 서비스와 마이그레이션 Job에 버전을 고정한 참조로 겁니다. 서비스나 Job이 없으면 정해진 설정으로 만들며, 처음 배포에서는 마이그레이션을 마친 뒤에 서비스를 만듭니다. | ADR-034, ADR-037 |
| `scripts/cloud-run-deploy.sh` | 최신 `main`인지 확인하고, 마이그레이션 Job을 실행하고, 성공하면 서비스의 이미지를 바꾸고 헬스체크를 합니다. | ADR-034 |
| CI의 `deploy` job | `main`의 push에서 이미지를 올린 뒤, Workload Identity Federation으로 인증해 위 스크립트를 부릅니다. | ADR-034 |
| 점검 스크립트의 운영 모드 | HTTPS 대역 서버를 운영의 백엔드 앞에 세우고, Neon을 읽기 전용으로 읽어 Epic 1과 같은 표로 판정합니다. `Secure`가 붙어야 합니다. | ADR-035 |
| README의 운영 절차 | 운영 환경을 처음 세우는 명령, 운영의 값을 바꾸는 법, 운영의 허용 목록을 다루는 법, 운영 로그인을 점검하는 법 | ADR-034 |

harness phase 안에서 확인하는 것은 다음과 같습니다.

- `phases/2-deploy/`의 모든 step이 완료되고, 리뷰와 처분이 닫히고, MANUAL 점검표가 모두 체크됩니다. 점검표에는 운영 모드의 점검 스크립트를 실제 Google 계정 두 개로 돌린 결과와, 시점마다의 테이블 상태를 [testcase.md](testcase.md#운영-로그인-점검의-테이블-상태)의 표와 대조한 결과가 남습니다.
- [testcase.md](testcase.md)의 `unit`과 `integration` 케이스가 `scripts/check.sh`에서 모두 통과합니다.

PR을 연 뒤와 `main`에 합친 뒤에 확인하는 것은 다음과 같습니다.

1. PR에서 CI의 검사가 모두 통과합니다.
2. PR을 `main`에 합친 커밋의 CI에서 `deploy` job이 성공하고, Cloud Run 서비스 `diegesis-be`가 쓰는 이미지가 `sha-<그 커밋>`입니다.
3. PR을 `main`에 합치면 이 Epic의 이슈가 닫힙니다.

## 범위 밖

| 하지 않는 것 | 맡는 곳 |
| --- | --- |
| 프론트엔드가 배포된 백엔드로 `/api`를 넘기는 설정, 그때 운영의 `FRONTEND_URL`을 프론트엔드의 주소로 바꾸는 일 | 프론트엔드의 연결 작업. 백엔드는 `.env.prod`를 고치고 `scripts/prod_env.py`를 돌립니다(ADR-035). |
| 프론트엔드의 호스팅이 `/api` 요청을 넘길 때 `Origin`을 그대로 두는지의 판정 | 프론트엔드의 연결 작업(ADR-035, ADR-027의 재검토 조건) |
| 도메인의 연결과 Cloudflare의 DNS | 정하지 않았습니다([INFRA.md](../../INFRA.md) 3.4절). |
| 평가 기록의 백업, 로그와 알림 | 정하지 않았습니다(INFRA.md 3.8절). |
| 데이터베이스까지 확인하는 준비 상태 엔드포인트 | 만들지 않습니다. Cloud Run은 요구하지 않습니다([ADR-015](../../ADR.md#adr-015-로컬-실행-구성과-헬스체크)). |
| Cloudflare R2와 묶음 적재의 요청 크기 제한 | 음악 묶음을 적재하는 Epic(E5)과 묶음 적재 Epic(E3) |
| 배포를 되돌리는 자동화 | 만들지 않습니다. 되돌릴 때에는 사람이 Cloud Run의 이전 리비전으로 트래픽을 옮기거나, 고친 코드를 다시 합칩니다. |
| `arm64` 이미지 | 만들지 않습니다. Cloud Run은 `linux/amd64` 이미지로 돕니다(ADR-014). |

## 닫은 결정

| 날짜 | 결정 | 기록된 곳 |
| --- | --- | --- |
| 2026-11-27 | 백엔드는 `diegesis-front`의 Cloud Run(asia-southeast1)에, 데이터베이스는 Neon(싱가포르, 로컬과 같은 버전의 PostgreSQL, 직접 연결)에 둡니다. 로컬의 환경변수 파일은 `.env.local`, 운영의 값은 `.env.prod`이며 앱은 `.env.local`만 읽습니다. 운영의 값은 `scripts/prod_env.py`로 Secret Manager에 올려 버전을 고정한 참조로 겁니다. `main`의 CI가 Workload Identity Federation으로 인증해, 마이그레이션 Job을 먼저 실행하고 성공하면 서비스의 이미지를 바꿉니다. 반영하기 직전에 최신 `main`인지 확인합니다. | ADR-034 |
| 2026-11-27 | 운영 로그인 점검은 이 컴퓨터의 HTTPS 대역 서버(`https://localhost:5173`, mkcert)를 운영의 백엔드 앞에 세워서 하며, 점검하는 동안 운영의 `FRONTEND_URL`은 `https://localhost:5173`입니다. | ADR-035 |

## 못 박을 것 (Epic 전역)

- 운영의 비밀값(`.env.prod`의 값)을 레포, Docker 이미지, GitHub의 secrets와 variables, 로그, 명령의 인자에 두지 않습니다. gcloud에는 표준 입력으로만 넘깁니다. 이유는 레포와 Docker Hub 저장소가 공개이고, 명령의 인자는 프로세스 목록과 셸의 기록에 남기 때문입니다(ADR-034).
- 앱이 `.env.prod`를 읽게 하지 않습니다. 설정 클래스가 읽는 파일은 `.env.local` 하나입니다. 이유는 `.env.prod`가 있는 개발자의 컴퓨터에서 로컬로 띄운 서버나 테스트가 운영의 데이터베이스에 붙으면 안 되기 때문입니다(ADR-034).
- CI가 서비스와 Job의 이미지 말고 다른 설정(시크릿의 참조, 서비스 계정, 인스턴스 수)을 바꾸지 않습니다. 이유는 설정을 정하는 곳이 `scripts/prod_env.py` 한 곳이어야 하기 때문입니다(ADR-034).
- 배포에 `latest` 태그를 쓰지 않고 `sha-<커밋>` 태그만 씁니다. 이유는 거의 동시에 두 번 합쳐지면 `latest`가 옛 커밋을 가리킬 수 있기 때문입니다([INFRA.md](../../INFRA.md) 3.7절).
- 마이그레이션이 실패하면 서비스의 이미지를 바꾸지 않습니다. 서비스가 없는 처음 배포에서도 마이그레이션이 성공하기 전에는 서비스를 만들지 않습니다. 이유는 새 코드가 옛 스키마 위에서 돌면 안 되기 때문입니다(ADR-034, [ADR-037](../../ADR.md#adr-037-처음-배포의-순서와-운영-자격-증명의-범위)).
- 운영 데이터베이스에는 서버의 인증서와 호스트 이름을 확인하며 접속합니다. 서버, 마이그레이션 Job, 점검 스크립트가 모두 같습니다. 이유는 asyncpg가 `channel_binding`을 지원하지 않아, 확인하지 않으면 중간자가 서버인 척 비밀번호를 받을 수 있기 때문입니다([ADR-036](../../ADR.md#adr-036-운영-데이터베이스에-접속하는-방법)).
- 서비스 계정의 키 파일을 만들거나 GitHub에 두지 않습니다. 이유는 공개 레포의 CI에 오래 쓰는 자격 증명을 두지 않기 위해서입니다(ADR-034).
- 무인 세션(harness의 step, 리뷰, 처분)은 `.env.local`과 `.env.prod`를 읽거나 만들지 않고, `gcloud`, `neon`, `gh`로 운영의 리소스나 GitHub의 설정을 바꾸지 않습니다. 이유는 무인 세션은 사람이 확인할 기회 없이 돌기 때문입니다([HARNESS.md](../../HARNESS.md) 5절). 운영 리소스를 다루는 스크립트의 테스트는 가짜 `gcloud`로 합니다.
- 점검 스크립트는 운영 모드에서도 데이터베이스를 읽기 전용 트랜잭션으로만 읽고, 쿠키의 값, 데이터베이스의 주소와 비밀번호를 출력하지 않습니다. 이유는 운영의 데이터를 바꾸거나 운영의 자격 증명을 터미널에 남기면 안 되기 때문입니다(ADR-026, ADR-035).

## Story

### S2.1 환경변수 파일의 분리

| Task | 내용 | 산출물 |
| --- | --- | --- |
| T2.1.1 | 설정 클래스가 읽는 파일을 `.env`에서 `.env.local`로 바꿉니다. `.env`와 `.env.prod`는 읽지 않습니다. `.env.example`의 안내를 고칩니다. | `app/core/config.py`, `.env.example`, `tests/core/test_config.py`, `tests/support/test_settings.py` |
| T2.1.2 | 로컬 로그인 점검 스크립트가 읽는 파일과 compose 명령의 안내를 `.env.local`로 바꾸고, compose 스모크가 이미지 안의 `.env.local`과 `.env.prod`도 찾게 합니다. README의 compose 명령에 `--env-file .env.local`을 붙입니다. | `scripts/login_check.py`, `scripts/compose-smoke.sh`, `tests/infra/`, `README.md` |
| T2.1.3 | 엔진을 만드는 함수가 TLS를 요구하는 주소(`ssl=require`)에는 서버의 인증서와 호스트 이름을 확인하는 `SSLContext`를 asyncpg에 넘기게 합니다. | `app/core/database.py`, `tests/core/test_database_tls.py` |

**대응**: ADR-034, ADR-036, CONFIGURATION.md 1절과 2절, 3.2절

**못 박을 것**:

- 설정 클래스의 `env_file`에 `.env.prod`를 넣지 않습니다. 묶음(튜플)으로도 넣지 않습니다.
- compose 스모크는 Google의 값과 `.env.local` 없이도 계속 통과해야 합니다. 이유는 CI에 그 파일이 없기 때문입니다.

### S2.2 운영의 값을 반영하는 스크립트

| Task | 내용 | 산출물 |
| --- | --- | --- |
| T2.2.1 | `.env.prod`를 읽어 확인하고, 키마다 Secret Manager의 시크릿 `diegesis-be-<키>`에 값을 올리고(바뀐 값만 새 버전), 런타임 서비스 계정 `be-run`에 읽기 권한을 주고, Cloud Run의 서비스 `diegesis-be`와 Job `diegesis-be-migrate`에 같은 참조 목록(버전 고정)을 겁니다. 서비스나 Job이 없으면 `--image`로 받은 이미지와 정해진 설정으로 만듭니다. 서비스가 없으면 Job을 그 이미지로 맞춰 실행하고, 성공한 뒤에 서비스를 만듭니다. | `scripts/prod_env.py`, `tests/infra/test_prod_env.py` |

**대응**: ADR-034, CONFIGURATION.md 3절

**못 박을 것**:

- 확인이 끝나기 전에는 gcloud로 아무것도 바꾸지 않습니다. 확인은 키의 누락과 빈 값, Cloud Run이 정하는 예약된 이름(`PORT`, `K_`로 시작하는 이름, `CLOUD_RUN_`으로 시작하는 이름), `DATABASE_URL`의 꼴, `FRONTEND_URL`이 https인지, 그리고 설정 클래스(`app.core.config.Settings`)가 그 값들을 받는지입니다. 서비스나 Job이 없는데 `--image`가 없는 경우도 바꾸기 전에 거절합니다.
- 값은 gcloud의 표준 입력으로만 넘기고, 명령의 인자, 출력, 예외의 메시지에 담지 않습니다.
- gcloud를 부르는 자리는 주입할 수 있는 실행기 하나로 모읍니다. 테스트는 가짜 실행기로 부르는 명령의 순서와 인자를 확인하며, 실제 gcloud를 부르지 않습니다.

### S2.3 자동 반영

| Task | 내용 | 산출물 |
| --- | --- | --- |
| T2.3.1 | 이미지를 받아 최신 `main`인지 확인하고 Docker Hub에서 그 태그의 linux/amd64 이미지의 digest를 읽은 뒤, 마이그레이션 Job의 이미지를 바꿔 실행하고(끝나기를 기다림), 성공하면 다시 최신인지와 실행이 그 digest로 돌았는지 확인한 뒤 서비스의 이미지를 바꾸고, `/api/health`, 서비스가 쓰는 이미지, 트래픽을 받는 리비전의 digest를 확인하는 스크립트를 만듭니다. | `scripts/cloud-run-deploy.sh`, `scripts/cloud-run-deploy.test.sh` |
| T2.3.2 | CI에 `deploy` job을 더합니다. `image` job 뒤에 `main`의 push에서만 돌며, Workload Identity Federation으로 인증하고 위 스크립트를 한 번 부릅니다. `tests/infra/test_workflow.py`의 권한과 variables의 규칙을 이 job에 맞게 고치고, 새 규칙의 테스트를 더합니다. | `.github/workflows/ci.yml`, `tests/infra/test_workflow.py` |

**대응**: ADR-034, ADR-014, INFRA.md 3.7절

**못 박을 것**:

- 서비스와 Job의 이름, 프로젝트, 리전은 `scripts/prod_env.py`와 `scripts/cloud-run-deploy.sh`가 같은 값을 쓰며, 테스트가 둘이 같은지 확인합니다.
- `id-token: write` 권한은 `deploy` job에만 둡니다. 다른 job과 워크플로의 최상위는 지금처럼 `contents: read`만 가집니다.
- 서비스 계정의 키(`credentials_json`)로 인증하지 않습니다.

### S2.4 운영 로그인 점검

| Task | 내용 | 산출물 |
| --- | --- | --- |
| T2.4.1 | 점검 스크립트에 운영 모드(`--prod`)를 더합니다. 운영 모드는 `--env-file`로 받은 `.env.prod`에서 `FRONTEND_URL`(`https://localhost:포트`나 `https://127.0.0.1:포트`만), `DATABASE_URL`, `LOGIN_SESSION_TTL_HOURS`(없으면 336)를 읽고, `--backend-url`로 운영 백엔드의 https 주소를 받습니다. 판정은 로컬의 표와 같되 두 쿠키에 `Secure`가 붙어야 합니다. 점검 전 확인이 보여 주는 고치는 방법도 운영에 맞게 바꿉니다. | `scripts/login_check.py`, `tests/infra/test_login_check*.py` |
| T2.4.2 | 운영 모드의 대역 서버가 `--tls-cert`와 `--tls-key`의 인증서로 HTTPS로 받고, `/api` 요청을 운영 백엔드로 HTTPS로(인증서를 확인하며) 넘기게 합니다. 점검 전 확인의 요청도 HTTPS로 보냅니다. | `scripts/login_check.py`, `tests/infra/test_login_check*.py` |

**대응**: ADR-035, ADR-026, ADR-031, ADR-032, ADR-027, Epic 1의 S1.7

**못 박을 것**:

- 로컬 모드의 동작과 판정은 바꾸지 않습니다. Epic 1의 테스트가 그대로 통과해야 합니다.
- 운영 모드에서 http의 `FRONTEND_URL`이나 http의 백엔드 주소를 받지 않습니다. 이유는 `Secure`와 HTTPS를 확인하는 것이 운영 점검의 목적이기 때문입니다.
- 운영 모드에서도 Epic 1 S1.7의 못 박을 것(브라우저를 자동화하지 않음, 게스트 창, 기록한 뒤 응답, 읽기 전용, 쿠키 값을 출력하지 않음, 검사와 CI에서 실행하지 않음)을 모두 지킵니다.

### S2.5 운영 문서

| Task | 내용 | 산출물 |
| --- | --- | --- |
| T2.5.1 | INFRA.md를 정해진 배포 구성에 맞게 고치고, CONFIGURATION.md에 두 환경변수 파일과 운영의 `DATABASE_URL`의 꼴을 적고, README에 운영 절차(처음 세우기, 값 바꾸기, 운영의 허용 목록, 운영 로그인 점검)를 적습니다. `.env`를 가리키던 나머지 문서를 고칩니다. | `docs/INFRA.md`, `docs/CONFIGURATION.md`, `README.md`, `docs/DEVELOPMENT.md`, `docs/HARNESS.md` |

**대응**: ADR-034, ADR-035, CLAUDE.md의 "결정을 기록하는 규칙"

**못 박을 것**: INFRA.md, CONFIGURATION.md, README에는 지금의 결정만 적습니다. 비교한 후보와 바뀐 경위는 ADR-034와 ADR-035에만 있습니다.

**MANUAL 점검표**: `phases/2-deploy/MANUAL.md`에는 TC-2.4.5와 TC-2.4.6을 옮기고, 운영 환경을 준비하는 순서(처음 배포까지)와 [testcase.md](testcase.md#운영-로그인-점검의-테이블-상태)의 두 표를 넣습니다.
