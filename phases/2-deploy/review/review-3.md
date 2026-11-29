# Epic 2 코드 리뷰 — 3차

대상 `feat-2-deploy` · `main...HEAD` (62파일, +8686/-287) · 커밋 `3e67d4b..331681c` (2차 리뷰 뒤에 들어온 것은 `914831b..331681c`. 그 가운데 `89aa61c`는 main을 받은 머지라 `main...HEAD`에 내용이 없다)
리뷰 일시 2026-11-29 · 차원별 모델 correctness=opus, security=opus, architecture=sonnet, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-2/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-034~038) · `docs/CONFIGURATION.md` · `docs/INFRA.md` · `docs/HARNESS.md` · `phases/2-deploy/step*.md` · `phases/2-deploy/MANUAL.md` · `phases/2-deploy/review/review-1.md`·`fix-1.md`·`review-2.md`·`fix-2.md`

security는 1·2차와 같이 opus로 두었다. 2차 뒤에 들어온 코드가 운영 DB의 TLS 확인(ADR-036), 무인 세션의 격리(ADR-037), Docker Hub의 토큰 취급(ADR-038)을 새로 다루기 때문이다. architecture는 `app/core/`의 포트, `app/main.py`, `pyproject.toml`을 건드리지 않아 sonnet으로 두었다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 1 | 1 | ⚠️ |
| architecture | 0 | 0 | 3 | ✅ |
| test coverage | 0 | 0 | 4 | ✅ |
| behavioral | 0 | 0 | 2 | ✅ |
| **합계** | **0** | **1** | **11** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

1차의 사람 판단 4건과 2차의 8건은 모두 처분 기록대로 고쳐졌다. 다만 1차 SEC-1과 SEC-3은 정상 경로에서는 닫혔고, 같은 결정이 막으려던 다른 경로가 남았다(「이전 라운드 대조」). 남은 경로는 SEC-1·SEC-2(3차)로 새로 셌다.

**phase를 닫아도 되는가**: major 1건(SEC-1)을 닫은 뒤 가능하다. 그와 별개로 `MANUAL.md`의 TC-2.4.5와 TC-2.4.6이 아직 체크되지 않았다.

## 실측

`scripts/check.sh --all`, 총 83초. Docker 28.3.2가 켜져 있어 integration 테스트까지 돌았다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 110파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 1479개 통과(2차 1452개), 건너뜀 0, xfail 0, 경고 1(starlette TestClient deprecation) (77.0s) |

- `scripts/cloud-run-deploy.test.sh`의 단언 199개가 모두 통과한다. correctness 차원이 macOS의 `/bin/bash` 3.2.57로도 돌렸다. pytest 안에서는 `scripts/test_guards.py`를 거쳐 돈다.
- test-coverage 차원이 레포 밖 복사본에서 2차 뒤의 코드와 그 주변에 변이 72개를 넣었다. 56개가 빨갰다. 초록으로 남은 16개는 다음과 같다.
  - 8개는 TST-1·2·3·4의 근거다.
  - 6개는 같은 결과를 내거나 실패 쪽으로 틀리는 변이다.
  - 1개는 이번 변경 전부터 있던 줄이고, 1개는 TC 밖이다.
- security 차원이 가짜 PostgreSQL을 띄워 실측했다. 하나는 자체 서명 인증서를 내고, 하나는 TLS 요청에 `N`으로 답한다.
  - `?ssl=require`이면 앱의 `create_engine`, 마이그레이션(`alembic upgrade`), 점검 스크립트의 `connect_read_only`가 모두 연결을 끊는다.
  - 점검 스크립트의 운영 모드에 다른 꼴의 주소를 주면 비밀번호가 확인하지 않는 연결로 나간다(SEC-1).
- correctness 차원은 진짜 asyncpg 0.32.0을 자기 서명 TLS 서버에 붙여, 인증서 확인의 실패가 제 이름으로 보이는 것을 확인했다(2차 COR-1).

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `scripts/cloud-run-deploy.sh:161`, `scripts/cloud-run-deploy.sh:168-171`, `README.md:209-213` | 없음 | jq가 없거나 jq를 실행하지 못하면 `2>/dev/null`이 그 오류를 지워, "Docker Hub의 토큰 응답에서 토큰을 읽지 못했다"로 잘못 알린다. jq는 README의 준비 목록에 없다 | 입력을 확인한 뒤 `command -v jq`로 확인해 없으면 그 이름을 들어 알리고, README 준비 목록에 jq를 더한다 | BEH-3(병합) |

- correctness 차원이 PATH에서 jq를 빼고 가짜 curl이 정상 토큰을 돌려주게 해서 실측했다. 결과는 위의 잘못된 문구와 종료 코드 1이었다.
- gcloud를 부르기 전이라 운영은 바뀌지 않는다. macOS 15부터는 `/usr/bin/jq`가 들어 있어서, 그보다 옛 macOS에서 README 6번과 MANUAL 4번을 따를 때만 생긴다. CI의 ubuntu 러너에는 jq가 있다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | major | `scripts/login_check.py:975`, `scripts/login_check.py:1036-1051`, `scripts/login_check.py:1455`, `scripts/login_check.py:1486` | E2 전역 못 박을 것 6, ADR-036, TC-2.4.1 | 점검 스크립트의 운영 모드는 `.env.prod`의 `DATABASE_URL`이 TLS 확인을 요구하는 꼴인지 보지 않는다. Neon이 주는 원본 주소(`?sslmode=require&channel_binding=require`), `ssl`이 없는 주소, `ssl=prefer`를 받으면 확인하지 않는 TLS나 평문으로 Neon 소유자의 비밀번호를 보낸다 | `resolve_prod_settings`가 `ssl`이 `TLS_REQUIRED` 가운데 하나이고 `sslmode`가 없을 때만 받고, 아니면 값 없이 거절한다(`prod_env.database_url_reasons`와 같은 기준). TC-2.4.1에 세 꼴의 케이스를 더한다 | 1차 SEC-1 |
| SEC-2 | minor | `docs/ADR.md:1574`, `scripts/harness-run.sh:264`, `scripts/harness-run.sh:296`, `docs/HARNESS.md:81`, `.claude/commands/harness.md:225` | ADR-037, E2 전역 못 박을 것 8 | ADR-037은 무인 실행(`scripts/harness-run.sh`)이 세 도구의 설정 폴더를 비우고 토큰 변수를 지운 채 띄운다고 적었다. 그런데 스크립트에는 그 코드가 없고, HARNESS 2.3절과 `/harness`의 실행 예도 래퍼 없이 띄운다 | `harness-run.sh`가 `execute.py`와 `claude -p`를 부를 때 세 폴더를 `mktemp -d`로 두고 토큰 변수를 지운다. 코드로 하지 않으면 ADR-037과 HARNESS의 실행 예를 실제 절차에 맞춘다 | BEH-1(병합) |

#### SEC-1 상세

- orchestrator가 다시 실측했다. 다음 세 주소를 `resolve_prod_settings`가 모두 받았고, `asyncpg_target`은 확인하는 컨텍스트 없이(`None`) 넘겼다. `?ssl=require`일 때만 `SSLContext`가 넘어갔다.
  - `postgresql://…?sslmode=require&channel_binding=require`
  - `postgresql+asyncpg://…`(질의 문자열 없음)
  - `postgresql+asyncpg://…?ssl=prefer`
- security 차원의 가짜 서버 실측(`prod_preflight_mitm.py`)에서도 같았다.
  - 첫째 주소에서는 비밀번호가 확인하지 않는 TLS로 갔다. `channel_binding`은 asyncpg가 서버 설정으로 넘길 뿐 막지 않는다.
  - 둘째와 셋째에서는 평문으로 내려가 비밀번호가 갔다.
  - 화면에는 `InvalidPasswordError`만 보였다.
- 왜 major인가.
  - TC-2.4.1은 조건 없이 이렇게 요구한다. "데이터베이스는 `.env.prod`의 `DATABASE_URL`로, 서버의 인증서와 호스트 이름을 확인하는 TLS로 접속". E2 못 박을 것 6도 점검 스크립트를 이름으로 든다. 그런데 코드는 이 확인을 입력의 꼴에 맡기고, 테스트는 초록이다.
  - 첫째 꼴은 Neon이 내주는 연결 문자열 그대로다(CONFIGURATION 3.2절의 변환 표). 바꾸지 않은 채 넣거나 비밀번호를 바꾸며 다시 붙여 넣는 것은 이 phase가 만든 운영 절차 위의 일이다.
  - 그 비밀번호로 `allowed_emails`를 고치면 본문에 닿는다(ARCHITECTURE 1절). 1차 SEC-1과 같은 결과다.
- security 차원은 minor를 붙였다. README와 MANUAL의 순서에서는 `prod_env.py`가 이런 주소를 먼저 거절한다는 이유였다. 그러나 점검 스크립트는 `.env.prod`를 직접 읽고 `prod_env.py`를 거치지 않는다.
- critical이 아닌 이유는 1차 SEC-1과 같다. 능동적인 중간자 위치가 있어야 한다.

#### SEC-2 상세

- `grep`으로 확인했다. `scripts/harness-run.sh`와 `scripts/execute.py`에는 `CLOUDSDK_CONFIG`, `GH_CONFIG_DIR`, `NEON_CONFIG_DIR`, `GH_TOKEN`, `GITHUB_TOKEN`, `NEON_API_KEY`를 다루는 줄이 없다.
- 격리는 HARNESS 5절의 `env -u … scripts/harness-run.sh` 예 하나에만 있다. 이 리뷰 세션은 그 래퍼로 띄워져 세 폴더가 임시 폴더였다.
- security 차원이 그 래퍼가 실제로 격리하는 것을 읽기 전용 명령으로 확인했다. gh는 로그인하지 않은 것으로, neon은 저장된 자격 증명이 없는 것으로, gcloud는 자격 증명이 있는 계정이 없는 것으로 나왔다.
- 래퍼 없이 띄우면 `--dangerously-skip-permissions` 세션이 사람의 gcloud(프로젝트 관리자), gh, neon 로그인을 물려받는다. 그때 E2 못 박을 것 8은 지시문으로만 지켜진다. 실제로 벌어지려면 에이전트의 오동작이나 프롬프트 주입이 있어야 해서 minor로 둔다.
- 참고로 security 차원은 Claude Code 문서에서 이것을 확인했다. `.claude/settings.json`의 Read deny는 Python 하위 프로세스가 직접 여는 파일에는 걸리지 않는다. 고칠 때 HARNESS 5절에 함께 적는다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/ADR.md:51`, `docs/ADR.md:1414-1478` | ADR.md 머리말, 결정 한눈에 보기의 관행 | ADR-036·037·038이 ADR-034의 DB 연결, 처음 배포와 자격 증명, 자동 반영의 확인을 보강했는데, 034행의 상태는 괄호 표시 없이 `확정`이다 | 034행을 015행·026행처럼 `확정 (DB 접속 방법은 ADR-036, 처음 배포와 자격 증명의 범위는 ADR-037, 반영한 이미지의 확인은 ADR-038)`로 고친다 | — |
| ARC-2 | minor | `docs/INFRA.md:148`, `docs/INFRA.md:151`, `docs/INFRA.md:159`, `docs/backlog/epic-2/E2-deploy.md:126`, `docs/backlog/epic-2/testcase.md`(TC-2.3.1·2.3.4·2.3.7), `docs/GLOSSARY.md` | D-17 | 2차 뒤에 새로 들어온 용어 digest가 GLOSSARY에 없다. INFRA·E2·testcase가 여러 번 쓰지만 정의가 없다 | GLOSSARY에 digest를 더한다. 이미지의 내용으로 정해지는 `sha256:…` 식별자이며, 태그와 달리 가리키는 이미지가 바뀌지 않는다(ADR-038) | — |
| ARC-3 | minor | `app/core/database.py:46-50`, `tests/core/test_database_tls.py:1`, `docs/DEVELOPMENT.md`(4.2절 표) | DEVELOPMENT 4.2절, ADR-036 | `database.py`에 TLS를 요구하는 주소의 판정이 들어갔는데, 4.2절은 이 파일을 판정 없는 조립 파일로 둔다. 독스트링과 테스트 머리말은 ADR-036이 아니라 ADR-034를 가리키고, 테스트에 TC-2.1.5가 없다 | 4.2절 표의 `database.py` 설명에 TLS 설정의 조립을 명시하거나 판정을 다른 파일로 옮긴다. 두 머리말을 ADR-036과 TC-2.1.5로 고친다 | TST-5(병합) |

ARC-1은 문구를 정정해 실었다. architecture 차원은 ADR-038만 짚고 "ADR-034를 바꿨다"고 적었다. 그런데 세 ADR 모두 ADR-034의 결정을 뒤집지 않고 보강한다. 표의 015행("배포 환경의 마이그레이션 시점은 ADR-034")과 026행("운영에서 점검하는 방법은 ADR-035")은 이런 보강도 괄호로 가리킨다. 그래서 세 ADR을 함께 적었다.

ARC-3에서 판정이 들어간 것 자체는 ADR-036이 그 자리를 결정으로 정했고, 테스트도 먼저 썼다. 그래서 위반이 아니라 문서와 코드의 어긋남으로 둔다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/infra/test_login_check_prod.py:497-506`, `scripts/login_check.py:1493` | TC-2.4.1, ADR-036 | 가짜 연결(`FakeNeonConnection`)이 시작 파라미터 `options`의 `-c` 설정을 적용한다. 그래서 `SET`을 빼고 `server_settings={"options": "-c default_transaction_read_only=on"}`으로 거는 변이도 336개가 모두 통과한다(실측) | 가짜가 `execute`한 문장을 기록하고, 접속 뒤에 `SET default_transaction_read_only = on`이 실행됐는지와 `server_settings`가 없는지를 단언한다 | — |
| TST-2 | minor | `scripts/cloud-run-deploy.test.sh:213-238`, `scripts/cloud-run-deploy.test.sh:351-366`, `scripts/cloud-run-deploy.sh:161-174` | TC-2.3.7, ADR-038 | 가짜 curl이 표준 입력과 헤더를 읽지 않고 토큰 응답은 늘 정상이다. 그래서 `resolve_digest`의 변이 5개가 단언 199개를 모두 통과한다(실측). 토큰 확인 삭제, 토큰 미전송, 토큰을 인자로, amd64 여럿 중 첫 것, digest 꼴 확인 삭제다 | 가짜 curl은 표준 입력에 그 토큰의 `Authorization`이 없으면 401로 실패하게 한다. `lacks "fake-registry-token" "$(curl_calls)"`를 더한다. 토큰 응답이 JSON이 아님, 빈 토큰, amd64 둘, 꼴이 틀린 digest의 케이스에서 1로 끝나고 gcloud를 부르지 않는지 단언한다 | — |
| TST-3 | minor | `migrations/env.py:56`, `tests/core/test_database_tls.py:44-53` | E2 전역 못 박을 것 6, ADR-036 | 마이그레이션 Job이 인증서를 확인하는 엔진으로 접속하는지를 지키는 테스트가 없다. `env.py`가 `create_engine` 대신 `create_async_engine(database_url())`를 쓰는 변이도 integration 밖 테스트가 모두 통과한다(실측). 통합 테스트는 `ssl`이 없는 주소라 구조상 잡지 못한다 | TLS 주소로 `run_async_migrations`를 돌리고, 가짜 `asyncpg.connect`가 받은 `ssl`이 `CERT_REQUIRED`인 `SSLContext`인지 단언한다 | — |
| TST-4 | minor | `tests/infra/test_login_check_prod.py:638-665`, `scripts/login_check.py:1489` | 없음(2차 COR-1을 지키는 테스트의 범위) | `except ValueError`를 `except Exception`으로 바꾼 변이가 336개를 모두 통과한다(실측). 그러면 비밀번호가 틀려 나는 `InvalidPasswordError`도 "주소를 읽지 못했다"가 된다. 2차 COR-1과 같은 종류의 오진이다 | `test_tls_and_client_errors_keep_their_own_name`의 parametrize에 `asyncpg.InvalidPasswordError`를 더한다 | 2차 COR-1 |

TST-1의 변이는 실제 Neon에서도 읽기 전용으로 동작할 수 있다. ADR-036의 맥락은 Neon의 프록시가 `options`를 넘긴다고 적는다. 그래서 동작이 깨지는 가짜 초록은 아니고, TC-2.4.1의 굵은 문장("시작 파라미터로만 걸면 실패해야")과 ADR-036의 결정("시작 파라미터에 기대지 않는다")을 테스트가 지키지 못하는 것이다. 그래서 minor로 둔다.

TST-2의 변이 가운데 "amd64 여럿 중 첫 것"과 "digest 꼴 확인 삭제"는 마이그레이션을 실행한 뒤에야 digest 대조에서 멈춘다. 스크립트 머리 주석 2와 ADR-038의 "읽지 못하면 아무것도 바꾸지 않는다"를 테스트가 지키지 못한다. 실제로는 실패 쪽으로 틀리므로 minor로 둔다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-2 | minor | `scripts/prod_env.py:558-559`, `scripts/prod_env.py:22` | ADR-037, TC-2.2.5 | `--image`의 도움말은 "있는 것의 이미지는 바꾸지 않는다"이고 독스트링 22행은 "만들어야 할 때만 쓰인다"다. 그런데 서비스가 없고 Job이 있으면 있는 Job의 이미지를 `--image`로 바꾼다 | 도움말과 22행을 고친다. 서비스나 Job을 만들 때 쓰고, 서비스가 없으면 있는 Job도 이 이미지로 바꿔 마이그레이션하며, 서비스가 있으면 이미지를 바꾸지 않는다 | 1차 BEH-2 |
| BEH-4 | minor | `scripts/login_check.py:1150-1156`, `scripts/login_check.py:1188-1191` | 없음(README 운영 로그인 점검, MANUAL 6번, `MKCERT_FIX`와 어긋남) | `--tls-cert`의 도움말과 `--prod`에서 인증서를 빠뜨렸을 때의 오류는 `mkcert localhost 127.0.0.1`만 안내한다. README는 명령을 레포 최상위에서 실행하게 하므로, 이대로 따르면 개인 키가 작업 폴더에 생긴다 | 두 문구가 `~/.diegesis-tls`의 두 명령을 말하거나 `MKCERT_FIX`를 쓰게 한다. 로컬 모드의 문구는 건드리지 않는다(S2.4 못 박을 것) | 2차 BEH-2 |

BEH-4는 `fix-2.md`의 「새로 발견한 것」에 처분 세션이 스스로 적어 두고 고치지 않은 자리다. `.gitignore`의 `*.pem`이 커밋은 막는다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 점검 스크립트의 운영 모드가 TLS 확인을 요구하지 않는 DB 주소를 받음 | SEC-1 | 작음: `resolve_prod_settings`의 검사 몇 줄, 오류 문구, TC-2.4.1 케이스 셋 |
| 2 | 무인 실행의 자격 증명 격리를 실행 진입점이 하지 않음 | SEC-2 | 작음: `harness-run.sh`가 자식 프로세스에 거는 환경 몇 줄과 셸 테스트, 또는 ADR-037·HARNESS의 문구. 어느 쪽인지는 사람이 정할 수 있다 |
| 3 | 테스트가 읽기 전용의 방식, digest 조회의 실패 분기와 토큰 전달, 마이그레이션의 TLS, 예외 분류의 범위를 반증하지 못함 | TST-1, TST-2, TST-3, TST-4 | 작음: 가짜 연결의 기록, 가짜 curl의 헤더 확인과 케이스 넷, env.py 테스트 하나, parametrize 한 줄 |
| 4 | jq가 없을 때의 오진과 README 준비 목록 | COR-1 | 한두 줄 |
| 5 | `--image`의 도움말, 인증서 위치의 안내 두 곳 | BEH-2, BEH-4 | 문구 몇 줄 |
| 6 | ADR 표의 표시, GLOSSARY의 digest, `database.py`의 문서 대응 | ARC-1, ARC-2, ARC-3 | 문서만 |

## 이전 라운드 대조

`fix-1.md`의 사람 판단 4건(지금은 "고쳤다")과 `fix-2.md`의 8건을 코드와 실측으로 다시 확인했다. 1차의 나머지 15건은 2차에서 닫혔고, 그 자리가 2차 뒤에 다시 바뀐 곳은 아래에 함께 적었다.

| 라운드·ID | 심각도 | 판정 | 확인한 것 |
|---|---|---|---|
| 1차 SEC-1 | major | 다르게 터짐 | 정상 주소(`ssl=require`·`verify-ca`·`verify-full`)에서는 앱 엔진, 마이그레이션, 점검 스크립트가 모두 인증서와 호스트 이름을 확인한다. 가짜 PG로 실측했다. 자체 서명이면 `SSLCertVerificationError`이고, TLS를 거절하면 평문으로 내려가지 않고 끊긴다. 운영 값은 `prod_env.py`의 `ssl=require` 검사를 거쳐야 Secret Manager에 들어가므로 서버 쪽은 닫혔다. 그런데 점검 스크립트의 운영 모드는 다른 꼴의 주소를 받는다 → SEC-1(3차) |
| 1차 SEC-2 | minor | 닫힘 | README 3번에서 프로젝트 수준 `roles/run.developer`가 빠졌고, 7번에서 서비스와 Job에만 준다. INFRA 3.7절과 ADR-037이 같다. 실제 GCP의 바인딩은 범위 밖이라 확인하지 않았다(`fix-1.md`가 2026-11-29에 적용했다고 적었다) |
| 1차 SEC-3 | minor | 다르게 터짐 | `deny`에 `~/**/.env`·`.env.local`·`.env.prod`의 Read와 Edit가 들어갔다. HARNESS 5절의 래퍼는 실제로 세 도구를 격리한다(실측). 그런데 ADR-037이 그 격리를 한다고 적은 `harness-run.sh`는 하지 않는다 → SEC-2(3차) |
| 1차 BEH-2 | minor | 닫힘 | 서비스가 없으면 Job을 `--image`로 만들거나 바꾸고 `jobs execute --wait`가 성공한 뒤에만 `deploy`를 부른다(`prod_env.py:473-507`). 실패하면 서비스를 만들지 않고, 다시 돌리면 실행부터 한다. README 6·7번, MANUAL 4번, INFRA 3.7절, E2, TC-2.2.5, ADR-037이 같다. 변이 8개(먼저 만듦, 만들기만 함, 실패를 삼킴 등)가 모두 빨갰다. `--image`의 도움말이 옛 동작을 말한다 → BEH-2(3차) |
| 2차 COR-1 | minor | 닫힘 | `except asyncpg.InterfaceError, OSError: raise`가 `except ValueError`보다 앞에 있다(`login_check.py:1487-1490`). 진짜 asyncpg를 자기 서명 TLS 서버에 붙였더니 `SSLCertVerificationError`가 제 이름으로 나왔다. 변이(되돌림)도 빨갰다. 더 넓게 바꾸는 변이는 잡지 못한다 → TST-4(3차) |
| 2차 SEC-1 | minor | 닫힘 | 비밀번호 15가지로 실측했다. 두 스크립트가 같은 입력을 거절하고, 이유에 조각이 없으며, 통과한 입력은 SQLAlchemy도 같은 호스트로 읽는다 |
| 2차 ARC-1 | minor | 닫힘 | E2·README·INFRA에 "PostgreSQL 19"가 없다. ADR의 숫자는 결정 기록이라 그대로다 |
| 2차 ARC-2 | minor | 닫힘 | DEVELOPMENT 1절 표의 PostgreSQL 행에 README의 `--pg-version`이 들어갔고 `test_readme_prod.py`가 지킨다 |
| 2차 TST-1 | minor | 닫힘 | `_traffic_problem`의 변이 7개가 모두 빨갰다. fix-2가 말한 넷에 `>= 50`, 모든 대상의 합, 호출 삭제를 더한 것이다 |
| 2차 TST-2 | minor | 닫힘 | sleep 삭제, `sleep(0)`, 상수 0이 모두 빨갰다. `raising=False`로 덮어쓰는 줄이 없다 |
| 2차 BEH-1 | minor | 닫힘 | README "운영의 값을 바꾸기"가 트래픽 조건을 붙이고 INFRA 3.7절로 링크한다. 코드의 순서와 같다 |
| 2차 BEH-2 | minor | 닫힘 | 짚은 세 곳(독스트링, epilog, `MKCERT_FIX`)이 `~/.diegesis-tls`를 쓰고 README와 대조하는 테스트가 있다. 같은 종류의 두 곳이 남았다 → BEH-4(3차) |
| fix-1 새로 발견: 읽기 전용 | — | 닫힘 | 접속 뒤 `SET`으로 건다. `read_db_state`도 `readonly=True` 트랜잭션이다. 시작 파라미터로 되돌리는 변이는 빨갰다. `options` 꼴의 변이는 잡지 못한다 → TST-1(3차) |
| fix-1 새로 발견: digest | — | 닫힘 | digest만 보거나 저장소만 보는 변이(TC-2.3.7의 굵은 문장)가 빨갰다. step3의 반증 조건 다섯도 digest 변경 뒤에 모두 빨갛다. 실패 분기 일부는 잡지 못한다 → TST-2(3차) |

2차 뒤의 TDD 순서도 확인했다.

- RED 커밋은 모두 구현보다 먼저이고, 그 시점에 기대한 이유로 빨갰다. 복사본에서 다시 돌렸다.
  - `3dc0291` → `f7b75fa`
  - `904bedd` → `2b9d4ab`
  - `8cc1dc6` → `9acca00`
  - `b6d8ed6` → `97318a5`
  - `b0def0e` → `00b4999`
  - `ee3817a` → `331681c`
- 구현 커밋이 테스트를 바꾼 곳은 두 군데뿐이고, 둘 다 같은 뜻이다.
  - `2b9d4ab`는 `"ssl" not in kwargs`를 `kwargs.get("ssl") is None`으로 바꿨다. asyncpg의 기본값이 None이다.
  - `00b4999`는 출력 문구만 바꿨다.
- 약해진 단언은 없다.
- `914831b`와 `c674374`는 이미 맞는 구현에 대한 보강 테스트다.
- `15583b6`은 설정과 문서만 바꿨다.

## 잘 된 것 (재검증 불필요)

- 앱 엔진(`create_engine`)과 점검 스크립트(`asyncpg_target`)는 `require`·`verify-ca`·`verify-full`에서 `CERT_REQUIRED`와 `check_hostname=True`인 컨텍스트를 넘긴다. 마이그레이션도 같은 `create_engine`을 쓴다(`migrations/env.py:56`). 가짜 PG로 세 경로 모두 실측했다. 퍼센트 인코딩한 비밀번호와 다른 질의 인자는 그대로 간다.
- 점검 스크립트의 읽기 전용은 접속 뒤의 `SET`과 `readonly=True` 트랜잭션 두 겹이다. 레포 어디에도 `server_settings`가 남지 않았다.
- `prod_env.py`의 처음 배포 경로는 순서, 실패, 재실행이 모두 맞다. 처음 배포의 변이 8개와 트래픽 확인의 변이 7개가 모두 빨갰다. 처음 배포 경로가 새로 내보내는 출력과 인자에도 비밀값이 없다. 인자에는 시크릿의 참조만 있고, 값은 표준 입력으로만 넘긴다.
- `cloud-run-deploy.sh`의 digest 대조는 다음이 맞다.
  - `resolve_digest`는 하위 셸에서 돌고, 모든 실패가 gcloud를 부르기 전에 1로 끝난다.
  - 토큰은 `--header @-`의 표준 입력으로만 넘긴다. 진짜 curl 8.7.1로 실측했다.
  - 리디렉션을 따라가지 않는다.
  - 저장소 이름은 정확히 같은지로 비교하고, 예상 밖의 기록 꼴은 실패로 끝난다.
  - 겹친 반영과 트래픽 고정을 가려낸다.
  - bash 3.2에서도 199개가 통과한다.
- `harness-run.sh`의 새 기준점(`--diff-filter=A`)은 처분 세션의 커밋 순서와 맞다. 기준점의 변이 5개가 빨갰고, 기록이 커밋되지 않았으면 안전한 쪽(다시 리뷰)으로 간다.
- 비밀값을 다시 찾았다. diff 전체에서 실제 자격 증명의 패턴(`npg_`, 토큰, 실제 Neon 엔드포인트, 프로젝트 번호)이 없고 테스트용 가짜 값만 있다. `env_file`은 `.env.local` 하나다.
- 문서 규칙: INFRA, README, HARNESS, CONFIGURATION, GLOSSARY, E2, testcase에 변경 경위, 비교 후보, 리뷰 ID가 들어가지 않았다. ADR-036·037·038은 결정 한눈에 보기 표에 있고, 앵커가 모두 맞는다. 2차 뒤 문서에 새 버전 숫자가 없다.
- `fix-1.md`와 `fix-2.md`가 적은 재현 테스트의 이름이 모두 실제 테스트에 있다.
- README와 MANUAL의 명령(`prod_env --image`, `GITHUB_SHA=… cloud-run-deploy.sh`, `login_check.py --prod …`)은 지금 스크립트의 인자 규칙과 출력에 그대로 맞는다.
- 새 의존성이 없다(`pyproject.toml`·`uv.lock` 변경 없음). 새 `# type: ignore`·`# noqa`·`cast`도 없다.

## 이 리뷰가 판정하지 않은 것

- `testcase.md`의 "이 Epic에서 판정하지 않는 것"에 따라 다음은 판정하지 않았다.
  - `deploy` job이 실제 GCP에서 성공하는지
  - README의 운영 환경을 처음 세우는 명령의 실제 결과
  - 프론트엔드 호스팅의 `/api` 넘김과 `Origin` 보존
  - Cloud Run·Neon의 응답 시간
  - 점검 스크립트의 출력 형식
- 리소스 수준의 `roles/run.developer`만으로 CI의 반영이 되는지는 머지한 커밋의 `deploy` job이 처음 확인한다. 반영 스크립트가 CI에서 Docker Hub의 익명 조회로 digest를 읽는지도 그렇다. 미러의 `mirror.gcr.io/…: not found`는 원인을 모르며, ADR-038의 재검토 조건이 다룬다.
- `MANUAL.md`의 TC-2.4.5와 TC-2.4.6은 사람이 확인할 항목이며, 아직 체크되지 않았다.
- `scripts/compose-smoke.sh`는 돌리지 않았다(이미지 빌드가 필요하다). 2차 뒤에 이 스크립트는 바뀌지 않았다.
- `89aa61c` 머지로 들어온 main의 변경(`scripts/harness-worktree.sh` 등)은 `main...HEAD`에 없어 판정하지 않았다.
- 1차에서 범위 밖으로 기각한 SEC-5(Cloud Run의 요청 로그가 OAuth 콜백의 쿼리를 남김)는 INFRA 3.8절에서 로그를 정할 때 다룬다. 2차가 참고로 남긴 외부 action의 주 버전 태그 고정도 그대로다.
- `step2.md`의 "Job은 만들기만 하고 실행하지 않는다"는 ADR-037이 대체했다. 닫힌 step 지시와 지금 코드가 다른 것은 결함으로 세지 않았다.
- 기각한 sub-agent 지적 3건 (근거 불일치 0 · 범위 밖 0 · 중복 3)
  - BEH-1(ADR-037의 격리를 `harness-run.sh`가 하지 않음)은 SEC-2에 병합했다.
  - BEH-3(README 준비 목록에 jq 없음)은 COR-1에 병합했다.
  - TST-5(TLS 테스트의 TC 번호와 ADR 번호)는 ARC-3에 병합했다.
- 문구를 정정해 실은 것이 2건이다.
  - ARC-1: ADR-038만이 아니라 ADR-036·037도 가리키게 했고, "바꿨다"를 "보강했다"로 고쳤다.
  - ARC-3: 판정이 들어간 것은 위반이 아니라 문서와 코드의 어긋남으로 고쳤다.
- 심각도를 올린 것이 1건이다. SEC-1을 minor에서 major로 올렸다(「SEC-1 상세」).
- test-coverage 차원은 차원 밖의 관찰로 `connect_read_only`가 `SET`이 실패하면 연결을 닫지 않는다는 것을 넘겼다. correctness 차원은 그 실패가 연결이 이미 끊긴 경우에만 생기고 프로세스가 곧 끝나므로 영향이 없다고 판정했다. 그래서 결함으로 세지 않았다.

<!-- verdict: critical=0 major=1 minor=11 -->
