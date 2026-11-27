# Epic 2 코드 리뷰 — 2차

대상 `feat-2-deploy` · `main...HEAD` (56파일, +7549/-280) · 커밋 `3e67d4b..0df77f0` (1차 처분분은 `9c76634..0df77f0`, 18파일 +814/-66)
리뷰 일시 2026-11-27 · 차원별 모델 correctness=opus, security=opus, architecture=sonnet, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-2/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-034, ADR-035) · `docs/CONFIGURATION.md` · `docs/INFRA.md` · `phases/2-deploy/step*.md` · `phases/2-deploy/MANUAL.md` · `phases/2-deploy/review/review-1.md` · `phases/2-deploy/review/fix-1.md`

security는 1차와 같이 opus로 두었다. diff가 운영 비밀값, CI의 클라우드 권한, DB와 백엔드의 TLS를 다루고, 처분이 비밀번호 검사와 예외 변환을 새로 넣었기 때문이다. architecture는 `app/core/`의 포트, `app/main.py`, `pyproject.toml`을 건드리지 않아 sonnet으로 두었다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 0 | 1 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 0 | 2 | ✅ |
| behavioral | 0 | 0 | 2 | ✅ |
| **합계** | **0** | **0** | **8** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

이 표는 이번 라운드에 새로 나온 결함만 센다. 1차 처분이 "사람 판단 필요"로 넘긴 4건(SEC-1 major, SEC-2·SEC-3·BEH-2 minor)은 코드가 1차와 같아 아직 열려 있다. harness는 이 4건을 `fix-1.md`의 `needs-human=4`로 추적하므로 여기서 다시 세지 않았다. 다섯 차원이 모두 각자 이 4건의 현재 상태를 확인했다(「이전 라운드 대조」).

**phase를 닫아도 되는가**: 아직 닫을 수 없다. 먼저 1차의 사람 판단 4건을 정해야 하고, 특히 SEC-1(major, 운영 DB 연결이 인증서를 확인하지 않음)은 ADR-034를 바꿀지 정하는 일이다. 그다음 이번 라운드의 minor 8건을 처분하고, `MANUAL.md`의 TC-2.4.5와 TC-2.4.6을 체크하면 닫을 수 있다.

## 실측

`scripts/check.sh --all`, 총 1분 19초. Docker가 켜져 있어 integration 테스트까지 돌았다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 109파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 1452개 통과(1차 1433개), 건너뜀 0, xfail 0, 경고 1(starlette TestClient deprecation) (72.6s) |

- `scripts/cloud-run-deploy.test.sh`는 `scripts/test_guards.py`를 거쳐 pytest 안에서 돈다. behavioral 차원이 따로 돌려 단언 177개가 모두 통과했다(1차 145개).
- test-coverage 차원이 레포 밖의 복사본에서 처분 코드에 변이 40개를 넣었다. 31개가 빨갰다. 초록으로 남은 9개 가운데 3개는 같은 결과를 내는 변이(동치)이고, 6개는 TST-1·TST-2의 근거다(「잘 된 것」).
- correctness 차원이 gcloud SDK 594.0.1의 소스와 `resource_printer`를 오프라인으로 돌려 처분이 쓴 필드 경로와 출력 형식을 확인했다. 실제 GCP에는 닿지 않았다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `scripts/login_check.py:1451-1452`, `scripts/login_check.py:1402-1416` | 없음 | 1차 SEC-4를 고치며 넣은 `except ValueError`가 TLS 인증서 확인 실패(`ssl.SSLCertVerificationError`)와 asyncpg의 설정 오류(`ClientConfigurationError`)까지 "주소를 읽지 못했다"(`DatabaseUrlError`)로 바꾼다 | `except ValueError` 앞에 `except (asyncpg.InterfaceError, OSError): raise`를 두어, 주소를 읽다 난 순수한 `ValueError`만 바꾼다 | 1차 SEC-4, 이월 SEC-1 |

#### COR-1 상세

- orchestrator가 MRO를 다시 확인했다. `ClientConfigurationError`는 `InterfaceError`와 `ValueError`를, `SSLCertVerificationError`는 `SSLError`(`OSError`)와 `ValueError`를 함께 상속한다. 두 예외는 처분 전에는 `DATABASE_ERRORS`의 `InterfaceError`와 `OSError`로 잡혀 제 이름이 보였다.
- 사람이 보는 진단은 예외의 이름 하나뿐이다(`login_check.py:2404`, `:2704`). 그래서 인증서 확인이 실패하면 사람은 엉뚱한 안내를 받는다. 주소를 고치라는 안내다.
- 지금도 일어날 수 있다. asyncpg는 `sslmode=require`이더라도 `~/.postgresql/root.crt`나 `PGSSLROOTCERT`가 있으면 인증서를 확인한다(asyncpg 0.32 `connect_utils.py` 700-708행).
- 이월된 SEC-1을 선택지 A(확인하는 SSLContext)로 고치면, 인증서 확인이 실패할 때마다 이렇게 잘못 분류된다. SEC-1을 정할 때 함께 고친다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | minor | `scripts/prod_env.py:228-232`, `scripts/login_check.py:969-976`, `scripts/login_check.py:1034` | E2 전역 못 박을 것 8, step5.md 금지사항(사용자 이름과 비밀번호 미출력), TC-2.4.4 | 1차 SEC-4의 `@` 검사는 `netloc`만 센다. 그래서 비밀번호에 `@`와 인코딩하지 않은 `/`가 함께 있으면 통과하고, 점검 스크립트는 비밀번호의 조각을 "호스트"로 터미널에 찍는다 | `prod_env`는 주소 전체의 `@`가 한 번인지 보고, `login_check._database_host`도 같은 확인을 통과한 경우에만 호스트를 돌려준다. `@`와 `/`가 함께 든 테스트 케이스를 더한다 | 1차 SEC-4 |

#### SEC-1 상세

orchestrator가 같은 입력으로 다시 실측했다.

- `postgresql+asyncpg://neondb_owner:Zq1@xk9secretfrag/Wv7tail@ep-x…/neondb?ssl=require`의 경우
  - `urlsplit`의 `netloc`은 `neondb_owner:Zq1@xk9secretfrag`이고 `@`가 하나다.
  - 그래서 `prod_env.database_url_reasons`는 빈 목록을 돌려준다(통과한다).
  - `login_check._database_host`는 `xk9secretfrag`, 곧 비밀번호의 조각을 돌려준다. 이 값이 운영 모드의 설정 줄(`데이터베이스=…`)과 점검 전 확인의 "운영의 데이터베이스(…)를 읽지 못했다"에 찍힌다.
- 비밀번호에 `/`만 든 `neondb_owner:Zq1/Xk9secretfrag@…`의 경우
  - `prod_env`는 거절한다.
  - 그런데 점검 스크립트는 이 검사를 거치지 않아, 사용자 이름 `neondb_owner`를 호스트로 찍는다.
- 같은 주소가 Secret Manager에 올라가면 앱과 마이그레이션은 비밀번호의 조각을 호스트로 읽고 DNS를 조회한다.
- Neon이 만드는 비밀번호는 영숫자라 이 일은 사람이 비밀번호를 직접 정한 경우에만 생긴다. 1차 SEC-4와 같은 이유로 minor로 둔다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/backlog/epic-2/E2-deploy.md:26`, `docs/backlog/epic-2/E2-deploy.md:76` | DEVELOPMENT.md 1절(버전은 정해진 파일에만) | Epic 문서에 "PostgreSQL 19"가 두 번 남았다. 1차 ARC-2는 INFRA와 README만 고쳤다. 이 자리는 fix-1의 "새로 발견한 것"이 스스로 적었다 | 두 곳을 "로컬과 같은 버전"으로 바꾼다. ADR-034의 숫자는 결정 기록이라 그대로 둔다 | 1차 ARC-2 |
| ARC-2 | minor | `README.md:218`, `docs/DEVELOPMENT.md:31` | DEVELOPMENT.md 1절 | README의 `--pg-version 19`가 버전이 적힌 세 번째 자리가 됐고 `tests/infra/test_readme_prod.py`가 지킨다. 그런데 1절 표의 PostgreSQL 행에는 이 자리가 없다. 그래서 표만 보고 버전을 올리면 테스트가 빨개진 뒤에야 README를 안다 | 1절 표의 PostgreSQL 행에 "README의 Neon 프로젝트를 만드는 명령도 같은 버전이어야 하며, 테스트가 이것을 확인합니다"를 더한다 | 1차 ARC-2 |

ARC-2는 문구를 정정해 실었다. architecture 차원은 4.2절의 `tests/infra/` 대상 목록에 README와 `.gitignore`가 없다는 것도 함께 짚었다. 그런데 README를 보는 테스트는 Epic 1의 `test_readme_allowlist.py` 때부터 그 목록 밖에 있었고, 그 목록은 "실행 환경의 파일"을 든 것이다. 그래서 그 부분은 뺐다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/infra/test_prod_env.py:205-216`, `tests/infra/test_prod_env.py:740-766`, `scripts/prod_env.py:382-400` | step2.md 반증 조건(조회 실패를 성공으로 읽는 구현) | `FakeGcloud._describe`가 답하는 상태는 "이전 리비전 100%"와 "최신 리비전 100%" 둘뿐이고, `services describe`가 실패하는 케이스가 없다. 그래서 `_traffic_problem`의 변이 넷이 67개 테스트를 모두 통과한다(실측). 비율을 보지 않는 변이, JSON을 읽지 못하면 None을 돌려주는 변이, 조회 실패를 삼키는 변이, 준비된 리비전이 없어도 통과시키는 변이다 | 가짜가 50/50 분할, 깨진 JSON, `latestReadyRevisionName`이 없는 상태를 답하게 한다. `failing_on("run","services","describe")` 케이스를 더해 넷 모두 1로 끝나고 "반영했다"가 없는지 단언한다 | 1차 COR-1 |
| TST-2 | minor | `tests/infra/test_login_check_prod.py:1179`, `scripts/login_check.py:2375` | 없음 | 운영 모드 헬스체크의 "3초씩 쉰다"가 단언되지 않는다. 픽스처가 쉬는 시간을 0으로 덮어쓰고 가짜 백엔드는 시간과 상관없이 세 번째에 깨어나서, `sleep`을 지운 변이와 `sleep(0)` 변이가 324개를 모두 통과한다(실측) | `asyncio.sleep`을 기록하는 가짜를 끼워 시도 사이마다 `PROD_HEALTH_RETRY_SECONDS`만큼 쉬는지 단언한다. 1179행의 `raising=False`를 지워 상수 이름이 바뀌면 빨개지게 한다 | 1차 COR-4 |

#### TST-1 상세

- 같은 확인을 하는 셸 쪽(`cloud-run-deploy.test.sh`)은 `TRAFFIC_PERCENT=50`, `TRAFFIC_PERCENT=""`, `TRAFFIC_REVISION=""`을 단언한다. `prod_env` 쪽에는 이에 해당하는 케이스가 없다.
- 지금의 구현은 맞다. correctness 차원이 확인했고, 변이 P1(언제나 None)과 P12(아무 대상이든 100%면 통과)는 빨갰다. 그래서 major로 올리지 않았다. 다만 이 테스트는 1차 major(COR-1)를 고친 자리를 지킨다. 그런데 트래픽을 나눠 받는 상태에서 "반영했다"를 찍는 구현을 걸러 내지 못한다.
- 조회 실패의 케이스는 이미 바꾸는 명령이 돈 뒤의 일이다. 그래서 `mutating()==[]`를 보는 `QUERY_FAILURES`에 넣을 수 없고, 별도 테스트로 둔다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `README.md:295`, `scripts/prod_env.py:468`, `scripts/prod_env.py:477-486` | 없음(문서와 코드의 어긋남) | README "운영의 값을 바꾸기"는 "곧바로 새 값으로 돌고"를 조건 없이 적고, 실패하면 "같은 명령을 다시 실행하면 이어서 반영"한다고만 안내한다. 그런데 트래픽이 고정된 상태에서는 스크립트가 1로 끝나고, 다시 돌려도 같다. 1차 COR-1 상세가 짚은 문장인데 처분은 INFRA 3.7절만 고쳤다 | 이 문장을 "트래픽이 최신 리비전으로 갈 때"로 좁히고, 트래픽이 고정되어 1로 끝나는 경우는 INFRA 3.7절로 링크한다 | 1차 COR-1 |
| BEH-2 | minor | `scripts/login_check.py:30-37`, `scripts/login_check.py:994-998`, `scripts/login_check.py:1085-1092` | 없음(README 317-323행, MANUAL 28-43행과 어긋남) | 점검 스크립트의 독스트링, 인증서 오류의 고치는 방법(`MKCERT_FIX`), `--help` epilog는 작업 폴더에서 `mkcert localhost 127.0.0.1`을 돌리고 상대 경로로 넘기게 안내한다. README와 MANUAL은 레포 밖의 `~/.diegesis-tls`를 쓴다. `.gitignore`의 `*.pem`이 커밋은 막는다 | 세 안내를 `~/.diegesis-tls`와 그 경로로 맞추거나, README의 "운영 로그인 점검하기"를 가리키게 한다 | 1차 BEH-3 |

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 0 | (이월) 운영 DB 연결이 인증서를 확인하지 않음 외 사람 판단 3건 | 1차 SEC-1 · SEC-2 · SEC-3 · BEH-2 | 사람이 정한다. 선택지는 `fix-1.md`의 「사람 판단 필요」에 있다. SEC-1을 A로 정하면 COR-1을 함께 고친다 |
| 1 | `@`와 `/`가 함께 든 비밀번호가 검사를 지나고 점검 스크립트가 그 조각을 찍음 | SEC-1 | 작음: `database_url_reasons`의 검사 한 줄, `_database_host`의 확인, 테스트 케이스 두셋 |
| 2 | `except ValueError`가 TLS·설정 오류를 주소 오류로 바꿈 | COR-1 | 한두 줄과 테스트 하나(`SSLCertVerificationError`의 이름이 보이는지) |
| 3 | `prod_env`의 트래픽 확인 분기와 헬스체크의 쉼을 테스트가 반증하지 못함 | TST-1, TST-2 | 작음: `FakeGcloud`의 상태 셋과 실패 케이스 하나, sleep 기록 가짜 |
| 4 | README의 값 바꾸기 문장, 점검 스크립트의 인증서 위치 안내 | BEH-1, BEH-2 | 문장 몇 개. BEH-2는 운영 모드의 안내만 바꾸며 로컬 모드의 문구는 건드리지 않는다(S2.4 못 박을 것) |
| 5 | 버전 표기 규칙(Epic 문서, DEVELOPMENT 1절 표) | ARC-1, ARC-2 | 문서 세 줄 |

## 이전 라운드 대조

`fix-1.md`는 15건을 "고쳤다", 4건을 "사람 판단 필요"로 적었다. 각 항목을 코드와 실측으로 다시 확인했다.

| 1차 ID | 심각도 | 판정 | 확인한 것 |
|---|---|---|---|
| COR-1 | major | 닫힘(코드) | 셸은 `status.traffic[0]`이 100%인지 보고, 그 리비전의 이미지를 `revisions describe`로 읽어 대조한다(`cloud-run-deploy.sh:169-196`). `prod_env`는 준비된 최신 리비전이 받는 트래픽의 합이 100인지 본다(`prod_env.py:382-400`). 필드 경로는 SDK 594.0.1의 메시지 정의와 printer로 확인했다. 트래픽 대상의 순서는 gcloud가 percent가 있는 대상을 앞에 둔다(`api_lib/run/traffic.py` 452-471행). 다른 순서이면 실패 쪽으로 틀린다. 1차 상세가 함께 짚은 README 295행은 남았다 → BEH-1 |
| COR-2 | minor | 닫힘 | `jobs execute --wait --format 'value(spec.template.spec.containers[0].image)'`가 실행 객체의 이미지를 찍는다. 진행 표시는 stderr로 나간다. 두 `alembic upgrade`가 겹치는 경우는 `migrations/env.py:45,51`이 업그레이드 전체를 트랜잭션 하나로 돌린다. 그래서 한쪽이 실패하고 그 반영은 서비스를 바꾸지 않는다. 조용히 깨지지 않는다 |
| COR-3 | minor | 닫힘 | 만들 때와 갱신할 때 모두 `add-iam-policy-binding allUsers roles/run.invoker`를 `_call`로 건다(`prod_env.py:465-467`). 실패하면 1이다 |
| COR-4 | minor | 닫힘 | 운영 모드에서만 닿지 못했을 때 4번 묻고, 로컬 모드는 1번이다(`login_check.py:2363-2376`). "쉰다"의 테스트 빈틈은 TST-2로 올렸다 |
| SEC-1 | major | 미해결 — 사람 판단 대기 | `prod_env.py:234`의 `ssl=require` 강제, `connect_read_only`의 `sslmode=require`, `app/core/database.py`가 1차와 같다. SEC-4의 try/except는 TLS 동작을 바꾸지 않는다. 다만 A안을 고르면 COR-1(2차)을 함께 고쳐야 한다 |
| SEC-2 | minor | 미해결 — 사람 판단 대기 | README 240-246행의 권한이 1차와 같다. 처분이 더한 `revisions describe`와 `jobs execute --format`은 `run.developer` 안의 조회라 권한 범위를 넓히지 않는다 |
| SEC-3 | minor | 미해결 — 사람 판단 대기 | `.claude/settings.json`의 deny와 HARNESS 5절이 처분에서 바뀌지 않았고, MANUAL은 여전히 `<MAIN>/.env.prod`를 쓴다. 정할 때 참고할 것이 있다. security 차원이 Claude Code 문서로 확인한 바로는, Read deny는 Bash의 `cat` 같은 명령에는 걸리지만 파일을 스스로 여는 Python 하위 프로세스에는 걸리지 않는다 |
| SEC-4 | minor | 다르게 터짐 | `/`, `?`, `#`, `@`가 하나씩 든 주소는 거절하고, asyncpg의 `ValueError`도 `DatabaseUrlError`로 바꾼다. 둘 다 실측으로 확인했다. 그런데 `@`와 `/`가 함께 든 비밀번호는 지나간다 → SEC-1(2차). 그리고 바꾸는 범위가 TLS 오류까지 넓다 → COR-1(2차) |
| ARC-1 | minor | 닫힘 | GLOSSARY에 Secret Manager, Workload Identity Federation, 운영 로그인 점검이 있고, 대역 서버는 두 모드를 담는다. `ci.yml`은 "제공자"로 맞췄다. 정의에 변경 경위가 없다 |
| ARC-2 | minor | 다르게 터짐 | INFRA의 세 곳이 "로컬과 같은 버전"으로 바뀌었고, `test_readme_prod.py`가 README의 `--pg-version`을 compose.yaml과 대조한다. 그런데 Epic 문서의 숫자(ARC-1(2차))와 1절 표의 누락(ARC-2(2차))이 남았다 |
| ARC-3 | minor | 닫힘 | README는 `FRONTEND_URL` 안내를 INFRA 3.5절 링크로 바꿨다 |
| ARC-5 | minor | 닫힘 | DEVELOPMENT 4.2절에 `scripts/`의 테스트 위치가 들어갔고, 실제 파일과 맞는다 |
| TST-1 | minor | 닫힘 | `jobs update`에 `|| true`를 붙인 변이에서 셸 단언 3개가 빨갰다 |
| TST-2 | minor | 닫힘 | `.strip()` 비교 변이와 ENABLED 필터를 지운 변이에서 각각 해당 케이스가 빨갰다 |
| TST-3 | minor | 닫힘 | Location을 운영 안내 세 곳에 덧붙인 변이가 모두 `test_preflight_problems_show_prod_fixes`에서 빨갰다 |
| BEH-1 | minor | 닫힘 | 갱신 경로에 `SERVICE_SETTINGS`(`prod_env.py:449`)와 `JOB_SETTINGS`(`:470`)를 건다. ADR-034와 INFRA 3.7절에 맞는다. CI(`cloud-run-deploy.sh`)는 여전히 `--image`만 넘기므로 E2 전역 못 박을 것 3과 부딪히지 않는다 |
| BEH-2 | minor | 미해결 — 사람 판단 대기 | 처음 배포의 순서가 1차와 같다. `prod_env.py:448-475`에서 서비스를 공개로 만들고, 권한을 건 뒤, Job은 만들기만 한다. README 275-285행과 MANUAL 19-24행도 바뀌지 않았다 |
| BEH-3 | minor | 다르게 터짐 | MANUAL 6·7번은 `~/.diegesis-tls`를 쓰고, `.gitignore`에 `*.pem`이 있으며 `test_gitignore.py`가 지킨다. 그런데 점검 스크립트 자신의 안내 세 곳이 여전히 작업 폴더를 가리킨다 → BEH-2(2차) |
| BEH-5 | minor | 닫힘 | ARCHITECTURE 8절의 `scripts/` 설명과 9절의 "백엔드 운영 환경" 행이 ADR-034와 INFRA 링크와 함께 들어갔다 |

처분 커밋의 TDD 순서도 확인했다.

- 순서는 `f727ea4`(테스트 보강) → `48d0d31`(RED) → `6cfc294`(fix) → `cce9c2a`(docs)다.
- `f727ea4`는 이미 있던 동작에 대한 테스트다. 그래서 그 커밋 시점에 초록이다(셸 151개, pytest 197개). RED가 필요 없는 자리다.
- `48d0d31`을 복사본에서 돌렸다. 셸 18개, pytest 14개가 실패했고, COR-1·2·3·4, SEC-4, BEH-1, BEH-3이 저마다 하나 이상 빨갰다.
- `6cfc294`가 RED 커밋의 테스트를 고친 내용은 다음과 같다. 지운 단언은 구현이 더 이상 읽지 않는 키에 관한 것뿐이다.
  - 지운 단언 `contains "status.latestReadyRevisionName"`은 같은 케이스의 `lacks "latest"`와 모순이었다. 그래서 RED 상태에서는 어떤 구현으로도 초록이 될 수 없었다.
  - 호출 수는 4에서 5로 바꿨다.
  - `FakeGcloud._describe`는 value()에서 json으로 바꿨다.
  - 종료 코드, 헬스체크를 부르지 않음, `update-traffic --to-latest` 안내, 트래픽을 옮기지 않음의 단언은 RED 그대로다. 약해진 단언은 없다.

## 잘 된 것 (재검증 불필요)

- 처분 코드의 변이 40개 가운데 31개가 빨갰다.
  - `cloud-run-deploy.sh`: 트래픽 확인 삭제, 리비전 이미지 대조 삭제, `executed_image` 대조 삭제와 순서 바꾸기, `|| true`, execute 출력 버리기
  - `prod_env.py`: 트래픽 확인이 언제나 None, 권한 바인딩을 만들 때만 걸기와 그 실패를 삼키기, 갱신에서 설정 빼기, `@` 검사 삭제·`>1`·`<1`, 아무 대상이든 100%면 통과
  - `login_check.py`: 재시도를 로컬에 걸기와 운영에서 빼기, `DatabaseUrlError` 변환 삭제, `from None` 삭제, `from e`, `DATABASE_ERRORS`에서 빼기
- 초록으로 남은 9개는 둘로 나뉜다.
  - 셸의 탭 개수 판정 삭제, 빈 리비전 확인 삭제, `revisions describe` 실패 무시의 3개는 동치다. 뒤따르는 대조가 결국 실패한다.
  - 나머지 6개는 TST-1·TST-2의 근거다.
- TC-2.2.4의 "인자에 latest가 없다"와 TC-2.3.1의 `lacks "latest"`가 처분 뒤에도 같은 문장이고 모든 호출을 본다. 새로 생긴 조회에도 걸리므로 덮는 범위는 오히려 넓어졌다.
- 셸 가짜 gcloud의 `print_value`는 모르는 키를 받으면 3으로 끝난다. 그래서 빈 칸이 조용히 지나가지 않는다. 가짜가 답하는 리비전과 실행의 이미지는 스크립트가 `--image`로 넘긴 값에서 나온다.
- `value()`는 값이 비어도 탭 세 개로 자리를 지킨다(printer로 확인). `IFS=$'\x1f' read -r`도 빈 칸을 당기지 않는다. 둘 다 macOS의 bash 3.2로 실측했다.
- 처분이 더한 출력에는 비밀값이 닿지 않는다.
  - `_traffic_problem`은 describe의 JSON을 파싱에만 쓰고 찍지 않는다.
  - `CommandError`는 표준 오류만 담는다.
  - 셸이 새로 찍는 메시지에는 이미지, 리비전, 퍼센트, 상수만 들어간다.
  - `add-iam-policy-binding`이 성공하면 표준 출력에 정책이 나오지만, 그것도 찍지 않는다.
- `database_url_reasons`의 새 거절 이유는 고정 문구다. 11가지 비밀번호로 실측했고, 이유에 비밀번호의 조각이 들어간 경우는 없었다.
- `DatabaseUrlError`는 `from None`으로 원래의 예외를 숨긴다. 기본 excepthook과 `traceback.format_exception`의 출력에도 주소의 조각이 없다.
- `secrets versions access`는 기본 출력이 `value[terminator=""]`라 끝에 개행이 붙지 않는다(`command_lib/secrets/fmt.py:30-33`). 그래서 값 비교가 정확하다.
- `ci.yml`의 `deploy`는 권한, `if`, env를 거쳐 넘기기, `persist-credentials: false`를 1차 때와 같이 지킨다. README의 WIF 조건이 `refs/heads/main`으로 묶여 있어 PR은 토큰을 받지 못한다.
- 처분은 step3·5·6의 금지사항을 어기지 않았다. 갱신에는 `--image`만 넘기고, `latest`와 concurrency를 쓰지 않으며, 인증서 확인을 끄는 옵션이 없고, 로컬 모드의 판정과 안내는 그대로다.
- 새 의존성이 없다. 새 `# type: ignore`·`# noqa`·`cast`도 없다. `pyproject.toml`은 바뀌지 않았다. 처분의 문서 수정(INFRA 3.7절, ARCHITECTURE 9절, GLOSSARY)에는 변경 경위나 비교 후보가 없다.
- fix-1이 적은 재현 테스트 이름은 모두 실제 테스트에 있다.

## 이 리뷰가 판정하지 않은 것

- `testcase.md`의 "이 Epic에서 판정하지 않는 것"에 따라 아래는 판정하지 않았다.
  - `deploy` job이 실제 GCP에서 성공하는지
  - README의 운영 환경을 처음 세우는 명령의 실제 결과
  - 프론트엔드 호스팅의 `/api` 넘김과 `Origin` 보존
  - Cloud Run·Neon의 응답 시간
  - 점검 스크립트의 출력 형식
- 처분이 쓰는 gcloud 기능(`jobs execute --format`, `revisions describe`, `add-iam-policy-binding`, `services describe --format=json`)은 SDK 소스로만 확인했다. 실제 GCP의 응답으로는 확인하지 않았다. 머지한 커밋의 CI와 다음 `prod_env.py` 실행에서 확인된다.
- `MANUAL.md`의 TC-2.4.5와 TC-2.4.6은 사람이 확인할 항목이며, 아직 체크되지 않았다.
- `scripts/compose-smoke.sh`는 돌리지 않았다(이미지 빌드가 필요하다). 처분이 이 스크립트를 바꾸지 않았다.
- 1차 처분이 넘긴 사람 판단 4건(SEC-1·SEC-2·SEC-3·BEH-2)은 새 결함으로 다시 세지 않았다. 「이전 라운드 대조」에 현재 상태를 적었다.
- 참고로만 남긴다. `deploy` job의 외부 action은 주 버전 태그(`google-github-actions/auth@v3`, `setup-gcloud@v3`)로 고정되어 있다. 레포 전체의 관례와 같고, SHA로 고정하라는 규칙은 문서에 없어 결함으로 세지 않았다. 다만 권한이 가장 큰 job이다.
- 기각한 sub-agent 지적 0건 (근거 불일치 0 · 범위 밖 0 · 중복 0). ARC-2는 근거의 일부(4.2절)를 빼고 문구를 정정해 실었다.

<!-- verdict: critical=0 major=0 minor=8 -->
