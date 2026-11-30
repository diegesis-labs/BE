# 2-deploy 리뷰 처분 — 3차

> `review-3.md`의 결함 12건(critical 0 · major 1 · minor 11)에 대한 처분. 2026-11-29.
> 고친 것 12건, 기각 0건, 사람 판단 필요 0건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| SEC-1 | major | 점검 스크립트의 운영 모드(`resolve_prod_settings` → `_prod_database_label`)가 질의 문자열에 `ssl`이 하나만 있고 그 값이 `require`·`verify-ca`·`verify-full`이며 `sslmode`가 없는 주소만 받고, 아니면 값 없이 거절한다. 재현: `test_login_check_prod.py`의 `TestResolveProdSettings::test_rejects_database_url_that_does_not_verify_the_server`(7가지)와 `test_invalid_env_prod_exits_3_before_any_check`의 Neon 원본 주소 | `f560ed9` `25585a5` |
| SEC-2 | minor | ADR-037대로 `harness-run.sh`가 `execute.py`를 부르기 전에 세 도구의 설정 폴더를 `mktemp -d` 아래의 빈 폴더로 두고 `GH_TOKEN`·`GITHUB_TOKEN`·`NEON_API_KEY`를 지운다. HARNESS 5절의 래퍼를 지우고 실제 절차와 Read deny의 한계를 적었다. 재현: `scripts/harness-run.test.sh`의 「자격 증명 격리」 | `f560ed9` `25585a5` |
| COR-1 | minor | 반영 스크립트가 입력을 확인한 직후, git과 gcloud를 부르기 전에 `command -v jq`로 확인하고 없으면 그 이름을 들어 1로 끝난다. README 준비 목록에 jq를 더했다. 재현: `scripts/cloud-run-deploy.test.sh`의 「jq가 없다」 | `f560ed9` `25585a5` |
| BEH-2 | minor | `prod_env.py`의 `--image` 도움말과 독스트링이 "서비스가 없으면 있는 Job도 이 이미지로 바꿔 마이그레이션하고, 서비스가 있으면 이미지를 바꾸지 않는다"를 말한다. 재현: `test_prod_env.py::test_image의_도움말과_독스트링은_처음_배포에서_있는_Job의_이미지도_바꾼다고_알린다` | `f560ed9` `25585a5` |
| BEH-4 | minor | `--tls-cert` 도움말이 `~/.diegesis-tls`의 두 명령과 경로를, 인증서가 빠졌을 때의 오류가 `MKCERT_FIX`를 말한다. 로컬 모드의 문구는 건드리지 않았다. 재현: `TestHowToRunTheProdMode`의 `test_tls_cert_help_…`와 `test_missing_tls_files_error_…`(3가지) | `f560ed9` `25585a5` |
| TST-1 | minor | `FakeNeonConnection`이 받은 문장을 기록하고, `server_settings` 없이 접속한 뒤 `SET`으로 읽기 전용을 걸었는지 단언한다(`test_connection_stays_read_only_behind_neon_proxy`) | `880d900` |
| TST-2 | minor | 가짜 curl은 가짜 토큰의 `Authorization`이 헤더(인자, `@-`이면 표준 입력)에 없으면 401로 실패한다. 토큰이 인자에 없는지, 토큰 응답이 틀린 네 경우·amd64 둘·digest 꼴이 틀린 세 경우에 1로 끝나고 gcloud를 부르지 않는지 단언한다 | `880d900` |
| TST-3 | minor | TLS 주소로 `command.upgrade`를 돌려 마이그레이션의 첫 접속이 `CERT_REQUIRED`·`check_hostname`인 `SSLContext`를 받는지 단언한다(`test_database_tls.py::test_migration_connects_with_a_context_that_verifies_the_server`) | `880d900` |
| TST-4 | minor | `test_tls_and_client_errors_keep_their_own_name`의 parametrize에 `asyncpg.InvalidPasswordError`를 더했다 | `880d900` |
| ARC-1 | minor | ADR 표 034행의 상태를 `확정 (DB 접속 방법은 ADR-036, 처음 배포와 자격 증명의 범위는 ADR-037, 반영한 이미지의 확인은 ADR-038)`로 고쳤다 | `49ea25d` |
| ARC-2 | minor | GLOSSARY 「실행 환경과 관련된 용어」에 digest를 더했다(ADR-038로 링크) | `49ea25d` |
| ARC-3 | minor | DEVELOPMENT 4.2절 표의 `database.py`에 TLS 판정과 그 판정은 테스트를 먼저 쓴다는 것을 적었다. 모듈·`create_engine` 독스트링과 TLS 테스트의 머리말이 ADR-036·TC-2.1.5를 가리킨다 | `49ea25d` |

### SEC-1 상세

- 리포트의 세 꼴(Neon 원본, `ssl` 없음, `ssl=prefer`)에 `ssl=disable`, `ssl=`(빈 값), `ssl=require&sslmode=require`, `ssl=require&ssl=prefer`를 더해 거절한다. 뒤의 둘은 확인하는 값과 확인하지 않는 값이 함께 있어, 주소만으로는 asyncpg가 어느 쪽으로 접속할지 정해지지 않는다.
- 판정은 `_database_host`의 꼴 검사(스킴, `@`의 개수, 호스트) 뒤에 둔다. `_database_host`는 고치지 않았다. 로컬 모드는 `resolve_settings`를 쓰므로 Epic 1과 같다(`TestLocalSettingsStayAsInEpic1` 통과).
- 오류 문구에는 주소의 값을 담지 않고 고치는 방법(`?ssl=require`, README 1번)을 담는다. 테스트가 사용자 이름과 비밀번호가 없음을 단언한다.
- `ssl=verify-ca`·`verify-full`과 다른 질의 인자가 붙은 주소는 받는다(`test_accepts_database_url_that_verifies_the_server`).

### SEC-2 상세

- 리포트는 코드로 고치거나 ADR-037·HARNESS를 실제 절차에 맞추는 두 길을 들었다. ADR-037은 결정 기록이고 `harness-run.sh`가 그 결정과 어긋난 것이므로 코드를 고쳤다. `harness-run.sh`는 무인 실행이 고치지 못하는 가드(`scripts/hooks/`, `scripts/check.sh`, `.claude/settings.json`)가 아니다.
- 격리는 `execute.py`보다 먼저 이 셸에 건다. 그래서 step 세션, 리뷰 세션, 처분 세션이 모두 물려받는다. 테스트는 사람의 설정 폴더(파일이 든)와 토큰을 준 경우, 그리고 변수가 아예 없는 경우 모두에서 가짜 `execute.py`와 가짜 claude가 빈 폴더와 토큰 없음을 본다고 단언한다. 사람의 설정 폴더가 그대로인지도 본다.
- 임시 폴더를 만들지 못하면 아무 세션도 띄우지 않고 64로 끝난다. `.claude/commands/harness.md`의 종료 코드표 64행에 이 경우를 더했다.
- 이 처분 세션은 바로 그 `harness-run.sh`(pid 11714) 아래에서 돈다. bash는 스크립트를 읽어 가며 실행하므로, 파일을 제자리에서 고치지 않고 새 파일을 쓴 뒤 `os.replace`로 바꿨다(inode 234860541 → 235020899). 지금 돌고 있는 harness는 옛 내용을 끝까지 읽는다. 이 실행은 HARNESS 5절의 래퍼로 띄워져 이미 격리되어 있었다(세션의 `CLOUDSDK_CONFIG` 등이 `$CLAUDE_JOB_DIR/tmp` 아래).

### COR-1 상세

- jq가 없는 것은 입력의 오류(2)가 아니라 실행 환경의 문제라 1로 끝낸다. 머리 주석의 순서 1과 종료 코드 1의 설명을 함께 고쳤다.
- 테스트는 가짜 명령과 셸 도구(bash, cat, awk 등)만 링크한 PATH로 돌리고, 그 PATH에 jq가 없음을 먼저 단언한다.

## 기각했다

없음

## 사람 판단 필요

없음

## 커밋

`f560ed9` RED(SEC-1 · SEC-2 · COR-1 · BEH-2 · BEH-4) · `25585a5` 코드(SEC-1 · SEC-2 · COR-1 · BEH-2 · BEH-4, README·HARNESS·harness.md 포함) · `880d900` 테스트(TST-1 · TST-2 · TST-3 · TST-4) · `b80ed7e` 줄 길이 · `49ea25d` 문서(ARC-1 · ARC-2 · ARC-3)

- `b80ed7e`는 앞의 세 커밋이 넣은 문자열과 주석을 100자 안으로 다시 감싼 것이다. 뜻은 바뀌지 않는다. 커밋 사이에 Stop 훅이 돌지 않아 처분 끝의 `check.sh --all`에서 찾았다. 그래서 중간 커밋에서는 `ruff check`가 E501로 빨갛다. 커밋마다 센 수는 `f560ed9` 2건, `25585a5` 7건, `880d900` 9건, `b80ed7e` 1건이다. 마지막 1건(`test_database_tls.py`의 독스트링)은 같은 파일의 ARC-3과 함께 `49ea25d`에서 고쳤다.

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 110파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 1497개 통과(처분 전 1479개), 건너뜀 0, 경고 1(리포트와 같은 starlette deprecation). Docker가 켜져 있어 integration까지 돌았다 |

- 셸 테스트: `harness-run.test.sh` 67개(처분 전 65개), `cloud-run-deploy.test.sh` 230개(처분 전 199개) 통과. pytest 안에서는 `scripts/test_guards.py`를 거쳐 돈다.
- RED 확인: `f560ed9` 시점에 새 테스트가 기대한 이유로 실패했다.
  - SEC-1: `DID NOT RAISE ValueError` 7건, 끝까지 도는 경우 `0 == 3`
  - SEC-2: 가짜 `execute.py`와 세 세션이 `gcloud=nonempty gh=nonempty neon=nonempty tokens=GH_TOKEN,GITHUB_TOKEN,NEON_API_KEY`를, 변수가 없을 때 `unset`을 봤다
  - COR-1: 오류에 `jq`가 없고 `토큰 응답`이 있다
  - BEH-2·BEH-4: 안내 문자열이 도움말·독스트링·오류에 없다
- 돌연변이 반증(넣은 변이는 모두 되돌렸고, 되돌린 뒤 `git status`에 대상 파일이 없음을 확인했다). 리포트가 든 변이 8개가 모두 빨개졌다.
  - TST-2 토큰 확인 삭제(`jq -r '.token'`만): 이미지 목록을 요청함, 오류에 `토큰` 없음
  - TST-2 토큰 미전송: 정상 반영이 1로 끝남(가짜 레지스트리의 401)
  - TST-2 토큰을 인자로: `fake-registry-token`이 curl 인자에 있음
  - TST-2 amd64 여럿 중 첫 것: amd64 둘에서 0으로 끝남, gcloud를 부름
  - TST-2 digest 꼴 확인 삭제: 꼴이 틀린 세 경우에 gcloud를 부름
  - TST-1 `SET`을 지우고 `server_settings={"options": "-c default_transaction_read_only=on"}`: `server_settings is None`에서 실패
  - TST-3 `env.py`가 `create_async_engine(database_url())`: `ssl`이 문자열 `'require'`
  - TST-4 `except Exception`: `InvalidPasswordError`가 `DatabaseUrlError`로 바뀜
- 실행으로 확인한 것:
  - `python -m scripts.prod_env --help`와 `login_check.py --help`의 새 문구, `--prod`에서 인증서를 빠뜨렸을 때의 오류를 눈으로 확인했다.
  - `harness-run.sh`를 바꾼 뒤에도 pid 11714가 그대로 돌고, 새 파일이 `bash -n`을 통과함을 확인했다.

## 새로 발견한 것

- `--tls-cert` 도움말은 argparse가 터미널 폭에 맞춰 감싸며 `~/.diegesis-` 뒤의 하이픈에서 줄을 바꾼다. 그 줄을 복사하면 경로가 끊긴다. 바로 아래 epilog(「운영 모드에 필요한 것」)에는 두 명령이 그대로 있다. 고치지 않았다.
- `--tls-key` 도움말은 `(localhost+1-key.pem)`만 말한다. mkcert를 실행하라고 하지 않아 리포트의 결함과는 다르지만 `~/.diegesis-tls`도 말하지 않는다. 리포트에 없어 고치지 않았다.
- `harness-run.sh`가 지우는 토큰 변수는 ADR-037과 HARNESS가 든 셋이다. gcloud가 읽는 `CLOUDSDK_AUTH_ACCESS_TOKEN_FILE`, 클라이언트 라이브러리가 읽는 `GOOGLE_APPLICATION_CREDENTIALS`는 지우지 않는다. git의 자격 증명 도우미(osxkeychain)도 그대로라, 무인 세션의 git은 GitHub 자격 증명을 쓸 수 있다(push는 명령 가드가 막는다).
- `harness-run.sh`가 만든 임시 폴더는 실행이 끝나도 지우지 않는다. 전의 HARNESS 5절 래퍼(`mktemp -d`)와 같다.
- 점검 스크립트는 `ssl=require&channel_binding=require`를 받는다. `prod_env.py`는 `channel_binding`을 asyncpg가 받지 않는 인자로 거절한다. 인증서 확인과는 상관없고(그 주소에도 `SSLContext`가 넘어간다), asyncpg가 그 값을 서버 설정으로 넘겼을 때 Neon이 어떻게 하는지는 확인하지 않았다.
- `MANUAL.md`의 TC-2.4.5와 TC-2.4.6은 아직 체크되지 않았다. 사람이 운영 로그인 점검을 돌려 체크한다.

<!-- disposition: fixed=12 rejected=0 needs-human=0 -->
