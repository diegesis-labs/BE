# 2-deploy 리뷰 처분 — 2차

> `review-2.md`의 결함 8건(critical 0 · major 0 · minor 8)에 대한 처분. 2026-11-27.
> 고친 것 8건, 기각 0건, 사람 판단 필요 0건.
> 1차 처분이 넘긴 사람 판단 4건(SEC-1 major, SEC-2·SEC-3·BEH-2 minor)은 이 라운드의 결함이 아니며, 이 처분을 쓸 때에는 `fix-1.md`의 「사람 판단 필요」에 열려 있었다. 같은 날 사람이 정해 `fix-1.md`에서 닫았다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| COR-1 | minor | `connect_read_only`가 `except ValueError` 앞에서 `asyncpg.InterfaceError`와 `OSError`를 그대로 다시 내, 인증서 확인 실패와 asyncpg의 설정 오류가 제 이름으로 보인다. 재현: `tests/infra/test_login_check_prod.py::TestConnectReadOnly::test_tls_and_client_errors_keep_their_own_name` | `3dc0291` `f7b75fa` |
| SEC-1 | minor | `prod_env.database_url_reasons`와 `login_check._database_host`가 주소 전체와 호스트 부분의 `@`가 모두 한 번인지 보고, 점검 스크립트는 그렇지 않은 주소를 값 없이 거절한다. 재현: `test_prod_env.py` INVALID_FILES의 "비밀번호에 인코딩하지 않은 @와 /", `test_login_check_prod.py`의 `test_rejects_database_url_with_unencoded_password`(@와 / · / · @)와 `test_unencoded_password_is_not_printed_as_the_host` | `3dc0291` `f7b75fa` |
| ARC-1 | minor | `docs/backlog/epic-2/E2-deploy.md` 26행과 76행의 "PostgreSQL 19"를 "로컬과 같은 버전"으로 바꿨다 | `7f45ae1` |
| ARC-2 | minor | DEVELOPMENT 1절 표의 PostgreSQL 행에 "README에서 Neon 프로젝트를 만드는 명령(`--pg-version`)도 같은 버전이어야 하며, 테스트가 이것을 확인합니다"를 더했다 | `7f45ae1` |
| TST-1 | minor | `FakeGcloud`가 반씩 나눈 트래픽, 준비된 최신 리비전이 없는 상태, JSON으로 읽지 못하는 출력, 객체가 아닌 JSON을 답하게 했다. `services describe`의 실패 케이스도 더했다. 다섯 케이스 모두 1로 끝나고 "반영했다"가 없음을 단언한다(`test_prod_env.py`) | `914831b` |
| TST-2 | minor | `fakes` 픽스처가 `asyncio.sleep`을 기록하는 가짜로 바꾼다. 시도 사이마다 `PROD_HEALTH_RETRY_SECONDS`(> 0)만큼 쉬는지 단언하며, 상수를 `raising=False`로 덮어쓰던 줄은 없앴다(`TestProdPreflightWaitsForColdStart`) | `914831b` |
| BEH-1 | minor | README "운영의 값을 바꾸기"의 "곧바로 새 값으로 돈다"를 트래픽이 최신 리비전으로 갈 때로 좁혔다. 트래픽이 고정되어 1로 끝나고 다시 돌려도 같은 경우는 INFRA 3.7절로 링크한다 | `7f45ae1` |
| BEH-2 | minor | 점검 스크립트의 독스트링, `--help` epilog, `MKCERT_FIX`가 `~/.diegesis-tls`에 인증서를 만들고 그 경로로 넘기게 안내한다. 재현: `TestHowToRunTheProdMode`(독스트링·help·README 대조), `TestTlsFilesOfTheStandIn::test_exits_3_with_mkcert_fix` | `3dc0291` `f7b75fa` |

### COR-1 상세

- 리포트는 "SEC-1(이월)을 정할 때 함께 고친다"고 적었다. 하지만 이 결함은 SEC-1과 상관없이 지금도 일어난다. `~/.postgresql/root.crt`나 `PGSSLROOTCERT`가 있으면 asyncpg는 `sslmode=require`에서도 인증서를 확인하기 때문이다. 그래서 이번에 고쳤다. 1차 SEC-1을 A안으로 정해도 이 분류는 더 손볼 것이 없다.
- 다시 내는 두 예외는 모두 `DATABASE_ERRORS`(`OSError`, `InterfaceError`)로 잡히고, 호출하는 쪽은 예외의 이름만 찍는다(`login_check.py`의 `preflight`와 `run_checks`). 그래서 1차 SEC-4가 막은 traceback 경로는 다시 열리지 않는다. 비밀번호에 `/`만 든 주소는 실제 asyncpg에서 여전히 `DatabaseUrlError`가 된다. 기존 `test_password_with_unencoded_slash_…`가 통과하는 것으로 확인했다.

### SEC-1 상세

- 리포트의 해결 제안대로 두 스크립트에 같은 기준을 둔다. 그런데 `login_check.py`는 `scripts/prod_env.py`를 import할 수 없다. `prod_env.py`는 `app.core.config`를 import하고, 점검 스크립트는 `app/`을 import하지 않기 때문이다(모듈 독스트링). 그래서 같은 두 줄의 확인을 각자 두고, 주석으로 서로를 가리킨다.
- 점검 스크립트는 리포트가 짚은 `@`와 `/` 함께인 경우 말고도 `/`만 든 경우를 거절한다(전에는 사용자 이름을 호스트로 찍었다). `@`만 든 경우도 `prod_env.py`와 같은 기준으로 거절한다. 퍼센트 인코딩한 비밀번호는 받는다(`test_accepts_percent_encoded_password`).

### BEH-2 상세

- RED 커밋이 기존 단언 `PROD_RUN_EXAMPLE`의 `--tls-cert localhost+1.pem --tls-key localhost+1-key.pem`을 `~/.diegesis-tls/…` 경로로 바꿨고, `PROD_NEEDS`의 `mkcert localhost 127.0.0.1`도 `mkdir -p ~/.diegesis-tls`와 `(cd ~/.diegesis-tls && mkcert localhost 127.0.0.1)`로 바꿨다. 약하게 고친 단언은 없다. 새 문자열이 옛 문자열을 포함하거나 더 구체적이다.
- 스크립트의 안내와 README가 다시 갈라지지 않도록 `test_tls_folder_is_that_of_the_readme`를 더했다. README에는 이미 그 문장들이 있어 이 테스트는 RED에서도 초록이었다.
- 로컬 모드의 문구는 건드리지 않았다(S2.4 못 박을 것). Epic 1의 테스트 파일(`test_login_check*.py`)은 바꾸지 않았다.

## 기각했다

없음

## 사람 판단 필요

없음

## 커밋

`914831b` 테스트(TST-1 · TST-2) · `3dc0291` RED(COR-1 · SEC-1 · BEH-2) · `f7b75fa` 코드(COR-1 · SEC-1 · BEH-2) · `7f45ae1` 문서(BEH-1 · ARC-1 · ARC-2)

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 109파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 1466개 통과(처분 전 1452개), 건너뜀 0, 경고 1(리포트와 같은 starlette deprecation). Docker가 켜져 있어 integration까지 돌았다 |

- RED 확인: `3dc0291` 시점에 새 테스트 12개가 기대한 이유로 실패했다.
  - COR-1: `DatabaseUrlError(...) is SSLCertVerificationError(...)`, `… is ClientConfigurationError(...)`
  - SEC-1: `DID NOT RAISE ValueError` 3건, 점검 스크립트 `0 == 3`, `prod_env` `0 == 2`
  - BEH-2: `~/.diegesis-tls`의 안내 문자열이 독스트링·help·오류 출력에 없음
- 돌연변이 반증(넣은 변이는 모두 되돌렸고, 되돌린 뒤 `git diff --stat scripts/`가 비어 있음을 확인했다):
  - TST-1(`_traffic_problem`): 비율을 보지 않는 변이(`any(name == ready …)`)는 "반씩 받는다"에서 빨개졌다. JSON을 읽지 못하면 None을 돌려주는 변이는 "JSON으로 읽지 못한다"와 "객체가 아니다"에서, `services describe`의 `CommandError`를 삼키는 변이는 조회 실패 케이스에서 빨개졌다. 준비된 리비전이 없어도 통과시키는 변이 두 꼴(`not ready or …`, `… if not ready or name == ready`)은 "준비된 최신 리비전이 없다"에서 빨개졌다. 리포트의 실측에서는 이 종류의 변이 넷이 처분 전 테스트를 모두 통과했다. 두 번째 꼴은 이번에 더 넣어 본 것이다.
  - TST-2(`_preflight_health`): `await asyncio.sleep(...)`을 지운 변이와 `sleep(0)` 변이는 콜드 스타트 테스트 둘에서 빨개졌다. `PROD_HEALTH_RETRY_SECONDS = 0` 변이는 `> 0` 단언에서 빨개졌다.
- 실행으로 확인한 것:
  - 리포트의 SEC-1 입력을 처분 전 코드에서 다시 돌렸다. `postgresql+asyncpg://neondb_owner:Zq1@xk9secretfrag/Wv7tail@ep-x.neon.tech/neondb?ssl=require`에 대해 `database_url_reasons`는 `[]`를, `_database_host`는 `xk9secretfrag`를 돌려줬다. `/`만 든 주소는 `_database_host`가 `neondb_owner`를 돌려줬다. 처분 뒤에는 새 테스트가 둘 다 거절됨을 확인한다.
  - asyncpg 0.32.0에서 두 예외의 MRO를 확인했다. `ClientConfigurationError`는 `InterfaceError`와 `ValueError`를, `SSLCertVerificationError`는 `SSLError`(`OSError`)와 `ValueError`를 상속한다. asyncpg의 `ClientConfigurationError` 메시지에는 `hostspec`을 담는 것(`connect_utils.py` 233행)이 있다. 하지만 호출하는 쪽이 이름만 찍으므로 출력에 닿지 않는다.
  - `uv run python scripts/login_check.py --help`의 epilog가 `~/.diegesis-tls`의 두 명령과 실행 예를 줄 바꿈이 맞게 보여 주는 것을 눈으로 확인했다.

## 새로 발견한 것

- `login_check.py`의 `--tls-cert` 도움말("mkcert localhost 127.0.0.1이 만든 localhost+1.pem")과 `parse_args`의 오류("mkcert localhost 127.0.0.1로 만든다")는 파일을 설명하는 문구다. 리포트가 짚은 세 안내처럼 작업 폴더를 가리키지는 않지만 `~/.diegesis-tls`도 말하지 않는다. 리포트에 없어서 고치지 않았다.
- `prod_env.database_url_reasons`와 `login_check._database_host`가 `@`의 개수를 각자 확인한다. 둘을 한 곳에 두려면 `app/`을 import하지 않는 공용 모듈이 필요하다. 지금은 주석으로 서로를 가리키기만 한다.
- `MANUAL.md`의 TC-2.4.5와 TC-2.4.6은 아직 체크되지 않았다. 사람이 운영 로그인 점검을 돌려 체크한다.

<!-- disposition: fixed=8 rejected=0 needs-human=0 -->
