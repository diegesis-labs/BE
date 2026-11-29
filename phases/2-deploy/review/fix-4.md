# 2-deploy 리뷰 처분 — 4차

> `review-4.md`의 결함 6건(critical 0 · major 0 · minor 6)에 대한 처분. 2026-11-29.
> 고친 것 5건, 기각 0건, 사람 판단 필요 1건.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| TST-4 | minor | `run_loop`가 `TMPDIR="$TMP"`를 넘겨, harness-run.sh의 격리 폴더가 테스트의 임시 폴더에 생기고 trap이 지운다. 재현: `scripts/harness-run.test.sh` 「자격 증명 격리」의 「격리 폴더는 이 테스트의 임시 폴더 안에 만든다」 | `21bec2e` `323f515` |
| TST-1 | minor | `LOOP_TMPDIR`로 없는 폴더를 TMPDIR로 준 시나리오에서 RC 64, 리뷰·처분 호출 없음, 가짜 `execute.py` 호출 없음, 안내 문구를 단언한다(`harness-run.test.sh` 「자격 증명 격리」 끝) | `bcc68e3` |
| TST-2 | minor | 거절 목록에 `SSL=require`(대문자 키)를 더하고, 판정이 받는 주소 5가지를 `resolve_prod_settings` → `connect_read_only`로 넘겨 `CERT_REQUIRED`·`check_hostname`을 단언한다(`test_login_check_prod.py`의 `test_every_url_the_prod_settings_accept_connects_with_a_context_that_verifies`) | `bcc68e3` |
| TST-3 | minor | 「jq가 없다」 케이스에 `git_calls`와 `curl_calls`가 비었는지를 더했다(`cloud-run-deploy.test.sh`) | `bcc68e3` |
| ARC-1 | minor | GLOSSARY 「개발 절차와 관련된 용어」의 헤드리스 실행 아래에 무인 세션을 더했다. step·리뷰·처분의 에이전트 세션이고, 뒤의 둘을 리뷰 세션·처분 세션이라고도 부른다는 것과 한계는 HARNESS 5절에 있다는 것을 적었다 | `aab0f9b` |

### TST-4 상세

- 리포트의 해결 제안대로 `run_loop` 한 줄을 고쳤다. harness-run.sh는 고치지 않았다. 실행마다 폴더 하나를 남기는 것은 리포트가 결함으로 세지 않았다.
- TST-1의 시나리오가 TMPDIR을 바꿔야 해서, `bcc68e3`에서 `run_loop`가 `LOOP_TMPDIR`을 받게 했다. 주지 않으면 `$TMP`다.

### ARC-1 상세

- 리포트의 두 안 가운데 GLOSSARY에 더하는 쪽을 골랐다. "무인 세션"은 ADR.md(054행, ADR-037의 맥락·결정·재검토 조건)에도 쓰인다. 문서의 말을 바꾸는 안은 ADR을 고쳐야 하고, 이것은 무인 처분이 하지 않는 일이다.
- 무인 세션은 헤드리스 실행과 같은 뜻이 아니라, 그 방식으로 띄운 에이전트 세션이다. 그래서 헤드리스 실행 행을 고치지 않고 따로 정의했다.
- 정의에 격리가 무엇을 막는지는 적지 않았다. 그것은 SEC-1에서 사람이 정하는 HARNESS 5절의 문구가 맡는다.

## 기각했다

없음

## 사람 판단 필요

| ID | 심각도 | 무엇을 정해야 하는가 | 선택지 |
|---|---|---|---|
| SEC-1 | minor | ADR-037의 격리 방법(빈 설정 폴더, 토큰 변수 삭제)은 코드에 그대로 들어가 있으나, gh는 키체인의 토큰을, git은 osxkeychain 도우미를 계속 쓴다. 그런데 HARNESS 5절은 "그 컴퓨터의 자격 증명을 쓰지 못합니다"라고 적는다. 막을 범위와 방법을 바꾸는 것은 ADR-037을 바꾸는 결정이다 | A: gh 차단을 더하고 git 도우미는 세션에만 떼거나 한계로 적는다 / B: 코드는 두고 HARNESS 5절의 보장 범위를 사실대로 고친다 / C: 별도 OS 사용자나 샌드박스에서 돌린다 (「SEC-1 상세」) |

### SEC-1 상세

**왜 무인 처분이 고치지 않았는가**

- 리포트가 제안한 두 방법은 모두 ADR-037의 결정 문구와 어긋나거나 그 결정을 넓힌다.
  - 무효한 `GH_TOKEN`을 export하면 "세 도구의 토큰 환경변수를 지운 채로 띄웁니다"(`docs/ADR.md:1574`)와 반대가 된다.
  - gh를 거부하는 shim을 두면 격리 방법이 하나 더 생긴다.
  - 어느 쪽이든 ADR에 기록해야 하는데, 결정 문서를 고치는 것은 무인 처분이 하지 않는 일이다(review-fix 스킬 5절).
- 리포트도 "어디까지 막을지는 사람이 정할 수 있다", "git 도우미는 push 경로와 함께 정해야 한다"고 적었다.
- HARNESS 5절의 문구만 먼저 고치지 않았다. 어떤 문구가 맞는지가 아래 선택지에 따라 달라진다. 그래서 지금 그 문장은 사실과 다른 채로 남아 있다.

**이 처분 세션이 확인한 것** (토큰은 출력하지 않았다)

- gh 2.88.1의 `gh help environment`: `GH_TOKEN`·`GITHUB_TOKEN`은 저장된 자격 증명보다 우선한다. 이 도움말에 키링을 끄는 변수는 없다.
- git의 `credential.helper`는 `osxkeychain`이다. `/opt/homebrew/etc/gitconfig`와 `~/.gitconfig` 두 곳에 걸려 있다. gh의 도우미가 아니므로 gh를 막아도 git 도우미는 그대로다.
- `execute.py`는 step 세션에 `{**os.environ, "HARNESS_RUN": "1"}`을 물려주고(`scripts/execute.py:350`), push는 자기 프로세스에서 `git push`로 한다(`scripts/execute.py:574`). 그래서 harness-run.sh의 셸에서 git 도우미를 떼면 `execute.py --push`의 push도 실패한다.

**선택지**

- **A. gh 차단을 더한다**
  - harness-run.sh가 무효한 값의 `GH_TOKEN`을 export한다. 그러면 `gh auth token`과 `gh auth git-credential`이 사람의 토큰 대신 그 값을 내고, gh의 API 호출은 인증에 실패한다.
  - git 도우미는 둘 가운데 하나를 고른다. 하나는 리뷰·처분 세션과 step 세션에만 `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0=`(빈 값이 도우미 목록을 비운다)를 주고, `execute.py`의 push에는 주지 않는 것이다. step 세션에 주려면 `execute.py`가 claude를 띄우는 환경을 고쳐야 한다. 다른 하나는 HARNESS 5절에 한계로 적는 것이다.
  - ADR-037의 결정 문구, HARNESS 5절, 셸 테스트(gh가 사람의 토큰을 얻지 못하는지)를 함께 고친다.
  - 남는 길이 있다. 에이전트가 변수를 지우거나, `/usr/bin/security`로 키체인을 직접 읽을 수 있다. `gh auth token --user <login>`도 env 토큰을 거치지 않고 키링을 읽을 것이다(추정, 확인하지 않음).
- **B. 문구만 사실대로 고친다**
  - 코드는 그대로 둔다.
  - HARNESS 5절을 고친다. 격리는 세 도구의 평소 명령이 사람의 로그인으로 돌지 않게 하는 겹이고, gh의 키체인 토큰(`gh auth token`)과 git의 osxkeychain 도우미는 남는다고 적는다.
  - E2 25행의 "운영의 자격 증명에 닿지 않습니다"는 gcloud·neon에 대해서는 맞다. GitHub도 포함하는지 문구를 정한다.
  - ADR-037의 근거("빈 설정 폴더를 주면 gh는 로그인하지 않은 것으로 본다")가 키체인을 빠뜨렸다는 것을 기록한다.
- **C. 키체인까지 가린다**
  - 무인 실행을 별도의 OS 사용자나 샌드박스에서 돌린다. 같은 OS 사용자의 키체인은 환경변수로 완전히 가릴 수 없기 때문이다.
  - `execute.py --push`에 쓸 자격 증명을 따로 정해야 한다. 새 ADR이 필요하다.

**별도로 급한 것**: `review-4.md`의 「리뷰 중 생긴 일」대로, 리뷰의 하위 에이전트 대화 기록(`~/.claude/projects/` 아래)에 이 컴퓨터의 실제 GitHub 토큰이 남았다. 어느 선택지를 고르든 그 토큰은 폐기하고 다시 발급받는 것이 맞다(`gh auth refresh` 또는 GitHub 설정).

## 커밋

`21bec2e` RED(TST-4) · `323f515` 테스트 수정(TST-4) · `bcc68e3` 테스트(TST-1 · TST-2 · TST-3) · `aab0f9b` 문서(ARC-1)

- TST-4는 테스트 자체의 결함이라, 수정도 테스트 파일만 바꿨다. 그래서 `fix`가 아니라 `test`로 커밋했다(DEVELOPMENT 6.1).
- 전례: 이번 라운드는 minor뿐이라 `phase-review/references/dimensions.md`에 더하지 않았다.

## 검증

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 — 110파일 |
| `pyright` | exit 0 |
| `pytest` | exit 0 — 1503개 통과(처분 전 1497개), 경고 1(리포트와 같은 starlette deprecation). Docker가 켜져 있어 integration까지 돌았다 |

- 셸 테스트: `harness-run.test.sh` 71개(처분 전 67개), `cloud-run-deploy.test.sh` 232개(처분 전 230개)가 통과했다. pytest 안에서는 `scripts/test_guards.py`를 거쳐 돈다.
- RED 확인: `21bec2e` 시점에 새 단언이 `want=[yes] got=[no]`로 실패했다. 그 실행에서 바깥 `$TMPDIR`의 `harness-credentials.*`가 884개에서 918개로 34개 늘었다.
- 돌연변이 반증: 넣은 변이는 모두 되돌렸고, 되돌린 뒤 `git status`에 대상 파일이 없음을 확인했다.
  - TST-1 H10(`exit 64` 삭제): `want=[64:] got=[0:review]`가 나왔고, 가짜 `execute.py`가 불렸다.
  - TST-2 L7(판정만 `name.lower()`로 `ssl`·`sslmode`를 읽음): `test_rejects_database_url_that_does_not_verify_the_server[대문자 키]`가 실패했다.
  - TST-2 접속이 `require`만 TLS로 봄: 새 묶음 테스트의 verify-ca와 verify-full이 실패했다. 기존 `test_tls_url_connects_…`도 실패했다.
  - TST-3 J3(jq 확인을 첫 `ensure_latest` 뒤로 옮김): 「그때 git을 부르지 않는다」가 실패했다.
  - TST-3 J6(jq 확인을 토큰 요청 뒤로 옮김): git과 curl 단언이 모두 실패했다.
- 실행으로 확인한 것: 수정 뒤 `harness-run.test.sh` 한 번과 `scripts/check.sh --all` 한 번에서 바깥 `$TMPDIR`의 `harness-credentials.*` 수가 918개로 그대로였다(TST-4).

## 새로 발견한 것

- 바깥 `$TMPDIR`에 이전 테스트 실행이 남긴 빈 `harness-credentials.*` 폴더가 918개 있다. 이번 수정은 새로 쌓이는 것만 막는다. 실행 중인 harness가 쓰는 폴더와 가려낼 수 없어 지우지 않았다. harness가 돌지 않을 때 사람이 지우면 된다.

<!-- disposition: fixed=5 rejected=0 needs-human=1 -->
