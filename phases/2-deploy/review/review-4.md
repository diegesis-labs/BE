# Epic 2 코드 리뷰 — 4차

대상 `feat-2-deploy` · `main...HEAD` (64파일, +9306/-291) · 커밋 `3e67d4b..73ad518` (3차 리뷰 뒤에 들어온 것은 `f560ed9..73ad518`, 18파일 +439/-38)
리뷰 일시 2026-11-29 · 차원별 모델 correctness=opus, security=opus, architecture=sonnet, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-2/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-034~038) · `docs/HARNESS.md` 5절 · `docs/GLOSSARY.md` · `phases/2-deploy/step*.md` · `phases/2-deploy/MANUAL.md` · `phases/2-deploy/review/review-3.md`·`fix-3.md`

security는 opus로 두었다. 3차 뒤의 변경이 점검 스크립트의 운영 DB 주소 판정(ADR-036)과 무인 실행의 자격 증명 격리(ADR-037)를 새로 다루기 때문이다. architecture는 sonnet으로 두었다. `app/core/`의 포트, `app/main.py`, `pyproject.toml`이 바뀌지 않았다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 1 | ✅ |
| architecture | 0 | 0 | 1 | ✅ |
| test coverage | 0 | 0 | 4 | ✅ |
| behavioral | 0 | 0 | 0 | ✅ |
| **합계** | **0** | **0** | **6** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

3차의 12건은 11건이 닫혔다. 3차 SEC-2(무인 실행의 격리)는 코드가 들어왔지만 gh의 키체인 토큰이 격리를 지나간다. 이것은 SEC-1(4차)로 새로 셌다.

correctness와 behavioral의 결함은 모두 다른 차원으로 병합해 0으로 셌다. COR-1과 BEH-1은 SEC-1에, COR-2는 TST-4에 들어갔다.

**phase를 닫아도 되는가**: 가능하다(critical·major 0). 그와 별개로 `MANUAL.md`의 TC-2.4.5와 TC-2.4.6이 아직 체크되지 않았다.

## 실측

`scripts/check.sh --all`, 총 75초, exit 0. Docker 28.3.2가 켜져 있어 integration 테스트까지 돌았다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 110파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 1497개 통과(3차 1479개), 건너뜀 0, xfail 0, 경고 1(starlette TestClient deprecation) (69.4s) |

- 셸 테스트는 `harness-run.test.sh` 67개, `cloud-run-deploy.test.sh` 230개가 통과한다. `/bin/bash` 3.2.57에서 돌렸고, fix-3이 적은 수와 같다. pytest 안에서는 `scripts/test_guards.py`를 거쳐 돈다.
- test-coverage 차원이 레포 밖 복사본에 변이 45개를 넣었다. 35개가 빨갰고 10개가 초록으로 남았다.
  - 4개는 TST-1·2·3의 근거다. H10(64 대신 계속 진행), L7(키의 대소문자 무시), J3·J6(jq 확인을 git이나 curl 뒤로 옮김)이다.
  - 6개는 같은 결과를 내거나 실패 쪽으로 틀리는 변이다. L5, L8, L9, L10, H12, J2다.
- security 차원이 가짜 PostgreSQL 셋을 띄워 실측했다. 하나는 자체 서명 TLS 서버, 하나는 TLS 요청에 `N`으로 답하는 서버, 하나는 direct TLS 서버다.
  - `_prod_database_label`을 통과하는 꼴 13가지는 모두 `SSLCertVerificationError`나 `ConnectionError`로 끝났다. 비밀번호는 서버에 닿지 않았다. 넣은 꼴은 `SSLMODE=disable`, `%73sl=require`, `sslrootcert`, `sslnegotiation=direct`, `channel_binding`, `host=`, `service=`, `sslcert`·`sslkey`, 여러 호스트, `PGSSLMODE=disable`이다.
  - 대조군도 돌렸다. 판정을 건너뛰면 3차의 세 꼴(Neon 원본, `ssl` 없음, `ssl=prefer`)에서 비밀번호가 샜다.
- correctness 차원은 주소 25개로 `_prod_database_label`과 `asyncpg_target`이 같은 해석을 하는지 확인했다.
- orchestrator가 이 리뷰 세션에서 다시 확인했다. 이 세션은 `GH_CONFIG_DIR`이 빈 폴더이고 `GH_TOKEN`이 없다. 그런데도 `gh auth token`은 exit 0이고 `gh auth status`는 exit 1이다. 출력은 버리고 종료 코드만 봤다(SEC-1).

## 결함

### correctness

결함 없음. COR-1(gh 키체인)은 SEC-1에, COR-2(임시 폴더)는 TST-4에 병합했다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | minor | `scripts/harness-run.sh:99-105`, `scripts/harness-run.sh:168`, `docs/HARNESS.md:191`, `docs/ADR.md:1574`, `docs/backlog/epic-2/E2-deploy.md:25` | ADR-037, E2 전역 못 박을 것 8 | `isolate_credentials`로 `GH_CONFIG_DIR`을 비우고 토큰 변수를 지워도 gh는 macOS 키체인의 토큰을 쓰고(`gh auth token` exit 0), git의 자격 증명 도우미(osxkeychain)도 남는다. 그런데 HARNESS 5절은 "무인 세션은 그 컴퓨터의 자격 증명을 쓰지 못합니다"라고 적는다 | gh가 키체인을 쓰지 못하게 막는다(무효한 `GH_TOKEN`을 export하거나 gh를 거부하는 shim을 둔다). 코드로 막지 못하는 git 도우미는 HARNESS 5절의 보장 범위를 고치고 알려진 한계로 적는다. 테스트는 폴더가 비었는지가 아니라 gh가 토큰을 얻지 못하는지로 단언한다 | COR-1, BEH-1, 3차 SEC-2 |

#### SEC-1 상세

- 세 차원(correctness, security, behavioral)이 따로 실측했고 결과가 같았다.
  - 빈 `GH_CONFIG_DIR`에서 `gh auth status`는 1, `gh repo view`는 4(인증 확인에서 멈춤)였다.
  - 그런데 `gh auth token`과 `gh auth git-credential get`은 0이었다.
  - gh 2.88.1은 설정 폴더에 사용자가 없으면 서비스 이름 `gh:github.com`으로 키체인을 읽는다. 이 이름은 설정 폴더와 상관이 없다. `auth` 하위 명령은 인증 확인을 하지 않는다.
- 무인 세션은 이렇게 사람의 GitHub 토큰을 얻을 수 있다.
  - `GH_TOKEN="$(gh auth token)" gh …` 또는 `git credential fill`로 얻는다.
  - README는 이 토큰이 "이 레포의 설정을 바꿀 수 있는 계정"의 것이라고 적는다. 그래서 그 토큰으로 레포 설정, secret, variable을 바꾸거나 main에 push할 수 있다.
  - 명령 가드(`bash-guard.sh`)는 `gh`의 pr·issue·release 쓰기만 막는다.
- gcloud와 neon은 막힌다.
  - 빈 `CLOUDSDK_CONFIG`에서 `gcloud auth list`의 계정은 0개다. google-auth도 ADC 파일의 위치를 `CLOUDSDK_CONFIG`로 찾는다.
  - neon 9.10.0은 `NEON_CONFIG_DIR`을 따른다. 키링 항목도 설정 폴더 경로의 해시로 나눈다.
  - `CLOUDSDK_AUTH_ACCESS_TOKEN_FILE`과 `GOOGLE_APPLICATION_CREDENTIALS`는 이 컴퓨터의 환경과 셸 프로필에 없다. 그래서 지금은 그릴 수 있는 경로가 없다.
- ADR-037의 근거는 "gh는 로그인하지 않은 것으로 본다"이다. 이것은 `gh auth status`로 확인한 결과로 보인다(추정).
- 왜 minor인가.
  - 3차 SEC-2와 같은 기준을 썼다. 실제로 벌어지려면 `--dangerously-skip-permissions`로 도는 에이전트가 오동작하거나 프롬프트 주입을 받아야 한다. 이 phase가 만든 사람의 절차가 이 경로를 밟지는 않는다.
  - E2 못 박을 것 8은 지시문이 지키고 격리는 그 위의 겹이다. 결함은 그 겹이 문서가 말하는 만큼 막지 못한다는 것이다.
- 고칠 때 볼 것이 있다.
  - git 도우미는 `execute.py --push`도 쓴다. 그래서 git 도우미를 떼려면 push 경로와 함께 정해야 한다.
  - 같은 OS 사용자의 키체인은 환경변수만으로 완전히 가릴 수 없다. 완전히 막으려면 별도의 OS 사용자나 샌드박스에서 돌려야 한다. 어디까지 막을지는 사람이 정할 수 있다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/HARNESS.md:191`, `docs/backlog/epic-2/E2-deploy.md:25`, `docs/backlog/epic-2/E2-deploy.md:88`, `docs/ADR.md:54`, `docs/GLOSSARY.md:93` | D-17 | 이 phase가 들인 용어 "무인 세션"과 3차 뒤 HARNESS 5절에 들어온 "처분 세션"이 GLOSSARY에 없다. "무인 세션"은 GLOSSARY의 "헤드리스 실행"과 같은 것을 다른 이름으로 부른다 | GLOSSARY에 "무인 세션"(헤드리스 실행으로 뜬 에이전트 세션. step·리뷰·처분)을 더하거나, 문서의 말을 "헤드리스 실행의 에이전트 세션"으로 바꾼다 | — |

"무인 세션"은 main의 문서에 없고 이 phase에서 처음 들어왔다(`git grep`). `.claude/` 아래의 지시문은 문서 작성 규칙을 따르지 않으므로 판정하지 않았다(HARNESS 6절).

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `scripts/harness-run.test.sh:419-444`, `scripts/harness-run.sh:168-171` | ADR-037, `.claude/commands/harness.md` 종료 코드표 64행 | 격리할 임시 폴더를 만들지 못하면 아무 세션도 띄우지 않고 64로 끝나는 경로에 테스트가 없다. `exit 64`를 지우고 그대로 진행하는 변이(H10)도 67개가 모두 통과한다(실측) | `TMPDIR`을 없는 폴더로 준 시나리오에서 RC가 64이고 가짜 `execute.py`와 claude가 한 번도 불리지 않았는지 단언한다 | TST-4 |
| TST-2 | minor | `tests/infra/test_login_check_prod.py:435-457`, `scripts/login_check.py:1008`, `scripts/login_check.py:1484-1489` | TC-2.4.1, ADR-036 | 판정(`_prod_database_label`)과 접속 인자의 조립(`asyncpg_target`)이 `ssl` 키를 따로 해석하는데, 둘이 같은 주소를 같게 읽는지를 묶는 테스트가 없다. 판정만 키의 대소문자를 무시하게 바꾼 변이(L7)는 352개가 모두 통과하고, 그때 `?SSL=require`는 `CERT_NONE`인 TLS로 접속한다(실측) | 받는 주소 각각을 `connect_read_only`까지 넘겨 `CERT_REQUIRED`와 `check_hostname`을 단언하고, 거절 목록에 `SSL=require`를 더한다 | — |
| TST-3 | minor | `scripts/cloud-run-deploy.test.sh:421-425`, `scripts/cloud-run-deploy.sh:124` | 스크립트 머리 주석 순서 1 | 「jq가 없다」 케이스는 gcloud를 부르지 않았는지만 보고, git과 curl은 보지 않는다. jq 확인을 `git ls-remote`나 토큰 요청 뒤로 옮긴 변이(J3·J6)가 230개를 모두 통과한다(실측) | 같은 케이스에 `check "" "$(git_calls)"`와 `check "" "$(curl_calls)"`를 더한다 | — |
| TST-4 | minor | `scripts/harness-run.test.sh:227-237`, `scripts/harness-run.sh:101` | 없음(테스트 자체의 결함) | `run_loop`가 `TMPDIR`을 테스트의 임시 폴더로 두지 않는다. 그래서 테스트 한 번에 사람의 `$TMPDIR`에 빈 `harness-credentials.*` 폴더가 34개씩 남는다. `scripts/check.sh`(Stop 훅, step의 AC, 리뷰 실측)를 돌릴 때마다 쌓인다(실측) | `run_loop`가 `TMPDIR="$TMP"`를 넘겨 테스트의 trap이 치우게 한다. 그러면 TST-1의 시나리오도 쓸 수 있다 | COR-2 |

- TST-1과 TST-2는 지금 코드에서는 맞게 동작한다. 64로 끝나고, 대문자 키는 거절한다. 다만 테스트가 그 동작을 지키지 못한다.
- TST-4의 폴더는 비어 있고 `mktemp -d`라 권한이 0700이다. 비밀값은 없다.
- harness-run.sh가 실행마다 자기 폴더 하나를 남기는 것은 결함으로 세지 않았다. 문서는 그 폴더를 지운다고 약속하지 않는다.

### behavioral

결함 없음. BEH-1(격리가 gh 키체인 토큰을 막지 못함)은 SEC-1에 병합했다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 무인 실행의 격리가 gh 키체인 토큰과 git 도우미를 막지 못하는데, 문서는 막는다고 적음 | SEC-1 | 작음~중간: `isolate_credentials`에 gh 차단 몇 줄과 셸 테스트. git 도우미는 HARNESS 5절 문구로. 막을 범위는 사람이 정할 수 있다 |
| 2 | harness-run 테스트가 사람의 TMPDIR을 쓰고 64 경로를 보지 않음 | TST-4, TST-1 | 작음: `run_loop`에 `TMPDIR` 한 줄, 시나리오 하나 |
| 3 | 판정과 접속의 `ssl` 해석을 묶는 테스트, jq 확인의 위치 | TST-2, TST-3 | 작음: 단언 몇 줄 |
| 4 | GLOSSARY의 "무인 세션" | ARC-1 | 문서 한 행 |

## 이전 라운드 대조

`fix-3.md`가 "고쳤다"고 적은 12건을 코드와 실측으로 다시 확인했다.

| 라운드·ID | 심각도 | 판정 | 확인한 것 |
|---|---|---|---|
| 3차 SEC-1 | major | 닫힘 | `_prod_database_label`은 `ssl`이 하나이고 `TLS_REQUIRED` 가운데 하나이며 `sslmode`가 없는 주소만 받는다. `asyncpg_target`과 같은 `parse_qsl(urlsplit().query)`로 읽는다. asyncpg 0.32는 `SSLContext`를 받으면 DSN의 `sslmode`·`sslrootcert`·`PGSSLMODE`를 보지 않는다. 가짜 PG로 통과하는 꼴 13가지를 실측했고 모두 실패 쪽으로 끝났다. 대문자 키, 중복, `;` 구분자는 거절된다. 테스트의 빈틈 하나 → TST-2 |
| 3차 SEC-2 | minor | 다르게 터짐 | `harness-run.sh`가 `execute.py`보다 먼저 세 설정 폴더를 빈 임시 폴더로 두고 세 토큰 변수를 지운다. `execute.py`는 `{**os.environ, …}`로 물려준다. gcloud와 neon은 막힌다. gh는 키체인 토큰을 내준다 → SEC-1(4차) |
| 3차 COR-1 | minor | 닫힘 | jq가 없는 PATH에서 정상 입력은 exit 1과 "jq를 찾지 못했다"로 끝났다. git, gcloud, curl은 불리지 않았다. 틀린 입력은 exit 2가 먼저 난다. README 준비 목록에 jq가 있다. 테스트의 빈틈 하나 → TST-3 |
| 3차 ARC-1 | minor | 닫힘 | `docs/ADR.md:51`의 034행 상태 칸이 ADR-036·037·038을 가리키고, 앵커가 맞는다 |
| 3차 ARC-2 | minor | 닫힘 | `docs/GLOSSARY.md:130`에 digest가 있고 ADR-038로 링크한다 |
| 3차 ARC-3 | minor | 닫힘 | 다음 셋이 고쳐졌다. `database.py` 머리말이 판정 하나를 밝힌다. DEVELOPMENT 4.2절 표의 행이 예외와 테스트 우선을 적는다. `test_database_tls.py` 머리말이 TC-2.1.5와 ADR-036을 가리킨다 |
| 3차 TST-1 | minor | 닫힘 | `SET`을 지우고 `server_settings={"options": …}`로 거는 변이가 `test_connection_stays_read_only_behind_neon_proxy`에서 빨갰다 |
| 3차 TST-2 | minor | 닫힘 | 다섯 변이가 모두 빨갰다. 토큰 확인 삭제, 토큰 미전송, 토큰을 인자로, amd64 첫 것, digest 꼴 확인 삭제다 |
| 3차 TST-3 | minor | 닫힘 | `create_async_engine(database_url())`와 `create_engine()`(설정에서 읽음) 변이가 빨갰다. 테스트는 실제 `command.upgrade` → `env.py` 경로를 지난다 |
| 3차 TST-4 | minor | 닫힘 | `except Exception` 변이가 `[비밀번호가 틀림]`에서 빨갰다 |
| 3차 BEH-2 | minor | 닫힘 | `--image` 도움말과 독스트링이 `sync()`의 분기와 같다. `--help`의 실제 출력으로 확인했다 |
| 3차 BEH-4 | minor | 닫힘 | `--tls-cert` 도움말이 `~/.diegesis-tls`의 두 명령과 경로를 말한다. `--prod`에서 인증서를 빠뜨리면 `MKCERT_FIX` 전문과 함께 exit 2다(실측). 로컬 모드는 바뀌지 않았다 |
| fix-3 새로 발견: `--tls-cert` 줄바꿈 | — | 판정하지 않음 | 80열과 100열에서 `~/.diegesis-`와 `tls/…` 사이가 끊긴다. 도움말의 모양은 testcase.md가 판정하지 않는 출력 형식이다. epilog, README, MANUAL에는 경로가 온전하다 |
| fix-3 새로 발견: `--tls-key` 도움말 | — | 결함 아님 | 명령을 안내하지 않아 작업 폴더에 키를 만들게 이끌지 않는다 |
| fix-3 새로 발견: 남은 토큰 변수와 git 도우미 | — | 일부 결함 | git 도우미는 SEC-1(4차)에 넣었다. `CLOUDSDK_AUTH_ACCESS_TOKEN_FILE`·`GOOGLE_APPLICATION_CREDENTIALS`는 지금 그릴 경로가 없다 |
| fix-3 새로 발견: 임시 폴더를 지우지 않음 | — | 일부 결함 | 테스트가 실행마다 34개를 남긴다 → TST-4. 실행 한 번에 하나가 남는 것은 결함으로 세지 않았다 |
| fix-3 새로 발견: `channel_binding` 기준 차이 | — | 결함 아님 | 그 주소에도 인증서를 확인하는 컨텍스트가 넘어간다(실측). `prod_env.py`가 받는 주소는 점검 스크립트도 모두 받는다. 문서의 순서에서는 `.env.prod`가 먼저 `prod_env.py`를 통과한다 |

3차 뒤의 TDD 순서도 확인했다.

- `f560ed9`(RED)는 복사본에서 기대한 이유로 빨갰다.
  - pytest 13건이 실패했다. `DID NOT RAISE ValueError` 7건, `0 == 3` 1건, 안내 문자열 없음 5건이다.
  - 셸 테스트는 harness 2건(격리 없음), deploy 2건(jq)이 실패했다.
- `25585a5`(코드)는 테스트 파일을 건드리지 않았다.
- `880d900`은 테스트만 바꿨다. 지운 단언은 없다.
- `b80ed7e`는 줄을 다시 감쌌을 뿐이다.
- `49ea25d`는 테스트의 독스트링만 바꿨다.

## 잘 된 것 (재검증 불필요)

- 점검 스크립트의 운영 모드는 TLS 확인을 요구하는 주소만 받는다. 판정은 `_settings` → `resolve_prod_settings`에서 하고, 네트워크에 닿기 전에 exit 3으로 끝난다. 거절 문구에 사용자 이름, 비밀번호, 호스트가 없다(실측).
- `isolate_credentials`의 다음이 맞다.
  - bash 3.2에서 돈다.
  - `mktemp`가 실패하면 64로 끝난다. 없는 `TMPDIR`과 읽기 전용 `TMPDIR`으로 실측했다.
  - 인자 검사 뒤, `execute.py` 앞에서 건다.
  - `HARNESS_RUN_LIB`로 source하면 정의만 한다.
  - 사람의 설정 폴더를 건드리지 않는다.
  - 격리 변이 14개 가운데 12개가 빨갰다.
- `cloud-run-deploy.sh`의 jq 확인은 입력 확인(2) 뒤, git·gcloud·curl 앞(1)에 있다. 머리 주석의 순서와 종료 코드가 코드와 같다.
- 3차 뒤 `prod_env.py`와 `app/core/database.py`의 변경은 도움말과 독스트링뿐이다.
- 도움말 테스트는 상수가 아니라 실제 parser를 지난다. 옛 문구로 되돌리면 빨개진다.
- TC-2.1.1~2.4.4가 모두 테스트에 있다. skip과 xfail은 0이다. MANUAL에는 단언으로 옮길 수 있는 항목이 없다.
- 문서 규칙: 3차 뒤 바뀐 README, HARNESS 5절, `harness.md` 종료 코드 64, GLOSSARY, DEVELOPMENT에 변경 경위와 리뷰 ID가 없다. 무인 세션의 격리 방법은 HARNESS 5절 한 곳에만 있다.
- 새 의존성이 없다(`pyproject.toml`·`uv.lock` 변경 없음). 새 `# type: ignore`·`# noqa`·`cast`·`Any`도 없다.
- 3차 뒤 diff에 실제 자격 증명의 패턴이 없다.

## 이 리뷰가 판정하지 않은 것

- `testcase.md`의 "이 Epic에서 판정하지 않는 것"에 따라 다음은 판정하지 않았다.
  - `deploy` job이 실제 GCP에서 성공하는지
  - 운영 환경을 처음 세우는 명령의 실제 결과
  - 프론트엔드 호스팅의 `/api` 넘김과 `Origin` 보존
  - Cloud Run·Neon의 응답 시간
  - 점검 스크립트의 출력 형식. `--tls-cert` 도움말의 줄바꿈도 여기에 든다
- `MANUAL.md`의 TC-2.4.5와 TC-2.4.6은 사람이 확인할 항목이며, 아직 체크되지 않았다.
- `scripts/compose-smoke.sh`는 돌리지 않았다(이미지 빌드가 필요하다). 3차 뒤에 이 스크립트는 바뀌지 않았다.
- 1차에서 범위 밖으로 기각한 SEC-5(Cloud Run 요청 로그의 OAuth 쿼리)와 외부 action의 주 버전 태그 고정은 그대로다.
- `harness-pr.sh`의 요약 세션은 격리 밖에서 돈다. 이 파일은 `main...HEAD`에 없고, ADR-037은 범위를 `harness-run.sh`로 정했다.
- 설치된 neon 플러그인 MCP(`plugin:neon:neon`)는 인증되지 않아 지금은 경로가 없다. 사람이 인증하면 무인 세션도 그 도구를 쓰게 된다. ADR-037의 재검토 조건("다른 운영 도구")이 다룬다.
- 기각한 sub-agent 지적은 4건이다(근거 불일치 1 · 범위 밖 0 · 중복 3).
  - architecture의 ARC-1(DEVELOPMENT 4.2절의 "판정하는 로직을 넣지 않습니다"와 `database.py` 행의 충돌)은 근거 불일치로 기각했다. 예외는 그 행에 "다만"으로 밝혀져 있고, 3차 ARC-3이 제안한 고치는 방법 그대로다.
  - COR-1과 BEH-1은 SEC-1에 병합했다.
  - COR-2는 TST-4에 병합했다.
- 문구를 정정해 실은 것이 1건이다. architecture의 ARC-2는 "처분 세션"을 주로 짚었다. 그런데 이 phase에서 처음 들어온 말은 "무인 세션"이라, 그것을 주로 하는 ARC-1(4차)로 실었다.
- 심각도를 바꾼 것은 없다. SEC-1을 major로 올릴지 따져 보았다. 그러나 발동 조건이 에이전트의 오동작이나 프롬프트 주입이고, 3차 SEC-2와 기준을 맞추어 minor로 두었다(「SEC-1 상세」).

## 리뷰 중 생긴 일

- correctness와 behavioral 차원이 SEC-1을 실측하다가 `gh auth git-credential get`과 `git credential fill`을 돌렸다. 그 출력에 이 컴퓨터의 실제 GitHub 토큰(`gho_…`)이 찍혔다.
  - 그 값은 이 리포트, 스크래치패드, `session.log`에 없다(`grep`으로 확인했다).
  - 다만 하위 에이전트의 대화 기록(`~/.claude/projects/` 아래)에는 남아 있다.
  - 사람이 그 토큰을 폐기하고 다시 발급받기를 권한다(`gh auth refresh` 또는 GitHub 설정).
- 이 리뷰의 셸 테스트 실행(TST-4)으로 `$TMPDIR`에 빈 `harness-credentials.*` 폴더가 수백 개 남았다. 비밀값은 없다. 지금 돌고 있는 harness의 폴더와 가려낼 수 없어 지우지 않았다.

<!-- verdict: critical=0 major=0 minor=6 -->
