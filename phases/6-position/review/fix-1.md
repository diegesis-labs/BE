# 6-position 리뷰 처분 — 1차

> `review-1.md`의 결함 8건(critical 0 · major 2 · minor 6)에 대한 처분. 2026-12-11.
> 고친 것 8건, 기각 0건, 사람 판단 필요 0건. 무인 처분이 사람 판단으로 넘겼던 COR-1은 사용자가 같은 날 정했고, 그 결과를 "고쳤다"로 옮겼다.

## 고쳤다

| ID | 심각도 | 처분 | 커밋 |
|---|---|---|---|
| TST-3 | major | 경로 층의 TC-6.8.19 테스트 셋이 그 콜백에 쓴 `state`와 쿠키의 값을 로그에서 찾는다. `traced_callback`이 받은 두 값과 보낸 두 값을 돌려준다(`tests/spotify/test_router.py`). 구현은 그대로이며 돌연변이로 반증했다 | `c45663d` |
| TST-2 | major | 이름으로 모델을 찾는 호출마다 문장을 따로 세고, 찾은 모델을 SQL로 지우고 다시 넣은 뒤의 결과를 단언한다(`tests/recommendation/test_repository.py`의 TC-6.4.12 테스트). 구현은 그대로이며 돌연변이로 반증했다 | `c45663d` |
| TST-4 | minor | 잠금 테스트의 `holder.update_refresh_token`과 `first.commit()`을 `asyncio.wait_for(..., timeout=SAVE_TIMEOUT_SECONDS)`로 감쌌다(`tests/spotify/test_repository.py`). 틀린 구현에서 멈추지 않고 실패한다 | `c45663d` |
| ARC-2 | minor | `SPOTIFY_NOT_CONNECTED`와 `state` 쿠키의 상수 셋을 `app/spotify/router.py`로 옮기고, E6 문서의 T6.8.2와 T6.8.3을 같은 내용으로 맞췄다. 재현은 `tests/spotify/test_router.py::test_the_error_and_the_cookie_constants_are_defined_where_they_are_used` | `d834e9c` `673dfc3` `66e1409` |
| ARC-3 | minor | 공백 판정을 `app/core/default_embedding_model.py`의 `check_default_embedding_model`로 옮기고 validator는 부르기만 한다. 재현은 `tests/core/test_config.py::test_settings_class_does_not_judge_and_only_calls_the_core_functions`와 `tests/core/test_default_embedding_model.py` | `d834e9c` `673dfc3` |
| ARC-6 | minor | testcase.md의 TC-6.7.3, TC-6.7.4, TC-6.8.12에서 수식어 없이 쓴 "세션" 열한 곳을 "데이터베이스 세션"으로 바꿨다 | `66e1409` |
| TST-1 | minor | 커밋은 소급하지 않는다. `.claude/commands/harness.md`의 step 설계 규칙 10에 "저장소와 경로의 로직을 만들거나 바꾸는 step도 RED를 남기게 지시하고, RED를 빼는 사유는 DEVELOPMENT 4.1절의 계측 작업과 4.2절의 선언 전용 파일뿐이다"를 더했다 | `66e1409` |
| COR-1 | minor | 사용자가 A로 정했다(상한은 처음 1000, 같은 날 3640으로 다시 정했다). CONFIGURATION 3.4절을 "1 이상 3640 이하"로 고치고 설정 클래스에 `le=3640`을 뒀다. 재현은 `tests/core/test_config.py::test_recommendation_top_k_above_the_upper_bound_is_rejected` | `b35de58` `92fdaf0` `b14f76e` `b1473f0` `6e2042d` `8c29a93` |

### TST-3 상세

- 리포트의 진술대로였다. `run_callback`은 콜백에 쓴 `Started`를 돌려주지 않았고, `test_success_and_error_flows_log_no_secrets`가 찾던 `started`는 다른 클라이언트에서 따로 시작한 연결의 값이었다. 실패한 콜백의 두 테스트는 `SECRETS`만 봤다.
- `run_callback`을 `traced_callback`으로 옮기고, `run_callback`은 그 응답과 가짜만 돌려주는 얇은 함수로 남겼다. 로그를 보지 않는 테스트의 호출은 그대로다.
- 찾는 값은 넷이다. 연결을 시작할 때 받은 `state`와 쿠키의 값, 그리고 콜백에 실제로 보낸 쿼리의 `state`와 쿠키의 값이다. 케이스에 따라 보낸 값이 받은 값과 다르기 때문이다(한 글자 다른 `state`, 세 부분인 쿠키, `.{사용자 ID}`). 빈 값은 뺀다.
- 지운 단언은 없다. 세 테스트의 `assert_absent`에 값을 더하기만 했다.

### TST-2 상세

- 리포트의 진술대로였다. `recorded_statements`가 `m4`, `none-model`, `new4_before` 세 호출만 감쌌다.
- 리포트가 낸 두 방법을 모두 넣었다. 호출 열한 번을 하나씩 감싸 호출마다 `embedding_models`를 읽는 `SELECT` 한 문장인지 본다. 그리고 찾은 적이 있는 `new4`를 SQL로 지우면 "없음"이고, 같은 이름으로 다시 넣으면 새 ID를 찾는지 본다. 다시 넣은 모델의 ID가 지운 모델의 ID와 다르다는 것은 전제로 단언한다.
- 옛 단언 `len(statements) == 3`은 호출마다의 `len(statements) == 1`로 바뀌었다. 세 호출이 각각 한 문장이면 합이 3이므로 약해지지 않았다.

### TST-4 상세

- 리포트의 진술대로였다. 사용자 조건을 뺀 `UPDATE`를 넣고 고치기 전의 테스트 하나만 돌리니 끝나지 않아 45초 상한으로 끊었다(exit 124).
- 리포트의 첫째 방법(두 호출에 시간 상한)을 골랐다. 셋째 데이터베이스 세션을 먼저 커밋하는 방법은 쓰지 않았다. 그렇게 하면 틀린 구현이 `other`의 줄을 조용히 바꾸고 이 테스트는 초록이 되기 때문이다.

### ARC-2 상세

- 리포트의 진술대로였다. 네 이름을 쓰는 곳은 `app/spotify/router.py`뿐이고, service는 연결이 없음을 `None`으로만 알린다.
- 문서로 정해져 있어 사람 판단 없이 코드를 옮겼다. ARCHITECTURE.md 8절은 "기능 코드가 직접 내는 오류는 그 오류를 내는 모듈에 `ErrorKind`로 둔다"고 정했다. 앞 Epic의 배치도 같다. 경로가 내는 `CONTENT_TOO_LARGE`는 `app/admin/router.py`에, service가 던지는 `BUNDLE_INVALID`는 `app/admin/service.py`에 있고, Google 로그인의 `state` 쿠키 상수는 `app/auth/router.py`에 있다.
- service에 두라고 한 것은 E6 문서의 T6.8.2와 `step26.md`다. E6 문서는 최신 결정만 담는 문서이므로 T6.8.2의 그 문장을 빼고 T6.8.3에 적었다. `step26.md`는 닫힌 step의 기록이라 고치지 않았다.
- 상수의 값을 보던 두 테스트(`test_state_cookie_constants_are_the_contract_values`, `test_spotify_not_connected_is_the_contract_error`)는 `tests/spotify/test_service.py`에서 `tests/spotify/test_router.py`로 단언 그대로 옮겼다. 새 테스트는 네 이름에 값을 매긴 파일을 AST로 본다. 경로가 service에서 가져다 쓰면 이름이 경로 모듈에도 보이므로 속성으로는 가를 수 없기 때문이다.
- 응답, OpenAPI 문서, 쿠키는 바뀌지 않았다(`tests/spotify`, `tests/test_main_openapi.py` 초록).

### ARC-3 상세

- 리포트의 진술대로였다. `check_default_embedding_model`이 `if not value.strip(): raise`를 직접 했다.
- `check_frontend_url`과 같은 모양으로 옮겼다. 새 파일은 가드 예외가 아니므로 테스트(`tests/core/test_default_embedding_model.py`)를 먼저 썼고, RED 커밋에는 `NotImplementedError`를 내는 껍데기를 두었다. 결함 자체의 재현은 설정 클래스의 함수에 값을 가르는 구문(If, Raise, UnaryOp 등)이 없는지 보는 테스트다.
- 동작은 그대로다. 빈 값과 공백만 있는 값을 거부하고, 받은 값을 고치지 않고 돌려주며, 오류의 문구가 글자까지 같다(새 테스트가 문구를 단언한다). 설정 클래스가 이 판정을 거치는지는 기존의 `test_default_embedding_model_rejects_blank`와 `test_default_embedding_model_accepts_any_name`이 그대로 본다.

### TST-1 상세

- 리포트의 진술대로였다. `step3.md:29`, `step4.md:28`, `step14.md:35`, `step18.md:36`이 RED 커밋을 남기지 말라고 지시했고, 사유는 "저장소와 데이터베이스 사이의 변환이다", "실제 데이터베이스로 확인한다", "값을 옮기는 한 줄이다"였다. DEVELOPMENT.md 4.1절이 RED를 빼는 경우로 적은 것은 수치를 재는 작업뿐이다.
- 지난 커밋은 고쳐 쓰지 않았고, 닫힌 step 파일도 고치지 않았다.
- 원인은 step 설계 규칙 10의 범위였다. 규칙의 제목과 본문이 "순수 로직 step"만 말해, 저장소와 경로의 step이 규칙 밖으로 읽혔다. Epic 5의 1차 처분(TST-4)이 같은 규칙을 넓힌 전례를 따라 문장을 더했다.
- **다음 Epic의 step 설계에 남기는 말**: step 파일에 "RED 커밋을 남기지 않는다"고 적을 수 있는 것은 계측으로 닫는 step과 선언과 조립만 하는 파일(DEVELOPMENT.md 4.2절의 표)만 고치는 step뿐이다. 통합 테스트로 확인하는 저장소 step과 경로 step도 테스트를 먼저 쓰고 `test(scope): RED`로 커밋하게 지시한다.
- 통합 테스트로 닫는 step에서 RED를 빼는 것을 허용하려면 DEVELOPMENT.md 4.1절을 고쳐야 하며, 그것은 사람이 정한다. 이번 처분은 지금의 4.1절에 규칙 10을 맞췄다.
- 사용자가 2026-12-11에 규칙 10을 넓힌 대로 두기로 정했다(team-lead가 전했다). 더 고친 것은 없다.

## 기각했다

없음

## 사람 판단 필요

없음. 무인 처분이 넘긴 COR-1은 사용자가 2026-12-11에 A로 정했고(상한은 처음 1000, 같은 날 3640으로 다시 정했다. team-lead가 전했다), 위의 "고쳤다" 표로 옮겼다. 아래의 상세에서 앞의 넷은 처분한 결과이고, 그 뒤는 넘길 때의 기록이다.

### COR-1 상세

- **사용자가 정한 것.** A안이며 상한은 1000이다. 1000은 받고 1001은 설정을 만들 때 검증 오류다. 사용자가 정했으므로 결정을 맡은 문서인 CONFIGURATION.md 3.4절을 고쳤다. ADR.md와 DECISIONS.md는 고치지 않았다.
- **상한을 3640으로 다시 정했다.** 사용자가 같은 날, 상한은 1000이 아니라 asyncpg의 인자 상한에서 나오는 3640으로 두고, CONFIGURATION.md에는 그 이유 한 문장만 적고, ADR로는 기록하지 않기로 정했다. 문서(`b1473f0`: CONFIGURATION.md 3.4절, testcase.md의 TC-6.3.1, E6 문서 S6.3), RED(`6e2042d`: `3640`을 받는지 보는 케이스가 `Input should be less than or equal to 1000`으로 빨갰다), 수정(`8c29a93`: `le=3640`)의 순서로 고쳤다. 상한을 넘는 값의 테스트는 `3641`과 `2147483648` 둘이 됐다(`1001`은 뺐다. 이제 받는 값이다). CONFIGURATION.md 3.4절의 ADR-071 링크는 없앴다. 이 고침은 team-lead(대화형 세션)가 했다.
- **고친 순서.** 문서(`b35de58`)를 먼저 고쳤다. CONFIGURATION.md 3.4절, testcase.md의 TC-6.3.1(입력에 `1000`과 `1001`, 합격 기준과 반증 조건에 상한), E6 문서 S6.3의 못 박을 것이다. 그다음 RED(`92fdaf0`)에서 `1001`, `3641`, `2147483648`을 받는지 보는 테스트 3개가 `DID NOT RAISE ValidationError`로 빨갰고, 수정(`b14f76e`)에서 `Field(default=10, ge=1, le=1000)`으로 초록이 됐다.
- **기존 테스트.** 상한을 넘는 값을 받는다고 단언하던 케이스는 없었다. `("1000", 1000)` 케이스는 그대로 두고 주석만 "상한을 두지 않는다"에서 "받는 가장 큰 값"으로 고쳤다. TC-6.3.1 머리 주석의 "상한이 없다"도 같이 고쳤다.
- **고치지 않은 것.** `save_candidates`는 그대로 SQL 한 문장이다. 한 행의 매개변수가 9개이므로 임베딩 후보 1000개는 9,000개이고, 한 문장의 상한(32,767개, 3,640행)까지 지정 곡 2,640개의 여유가 있다. `search_segments`가 k를 32비트로 좁히는 코드도 그대로이며, 독스트링의 "설정에 상한이 없기 때문"만 "포트는 설정의 범위와 상관없이 어떤 k든 받기 때문"으로 고쳤다. `app/music/repository.py` 모듈 독스트링 40행은 "검색의 k는 32비트의 상한으로 좁혀 보낸다"뿐이라 지금도 맞아서 그대로 두었다. 닫힌 step 파일(`step10.md` 등)은 고치지 않았다.

아래는 넘길 때의 기록이다.

- **무엇이 어긋나 있는가.** 리포트의 진술대로다. `save_candidates`(`app/recommendation/repository.py:103`)는 후보를 모두 한 `INSERT`로 넣고, 한 행의 매개변수는 9개다. 문장을 컴파일해 세어 보니 후보 3,640개는 매개변수 32,760개, 3,641개는 32,769개로 asyncpg의 상한(32,767)을 넘는다. 실제 데이터베이스에서 나는 `InterfaceError`는 리뷰어가 쟀고, 이번에 다시 재현하지는 않았다. 지정 곡 후보는 k에 세지 않으므로, 넘는 기준은 k가 아니라 지정 곡과 임베딩 후보를 더한 수다.
- **무인 처분이 고치지 않은 이유.** 어느 쪽으로 닫아도 결정을 맡은 문서를 고쳐야 한다. CONFIGURATION.md 3.4절은 이 값을 "1 이상의 정수"로만 정했고, `app/core/config.py:64`의 주석과 `tests/core/test_config.py`의 `("1000", 1000)` 케이스는 "상한을 두지 않는다"를 따른다. 상한을 둘지는 사용자가 정한 적이 없다.
- **A(권장): 상한을 둔다.** CONFIGURATION.md 3.4절에 "1 이상 N 이하"를 적고 `Field(default=10, ge=1, le=N)`으로 바꾼다. 함께 바뀌는 것은 `config.py`의 주석, `tests/core/test_config.py`의 상한 케이스, testcase.md의 TC-6.3.1, `search_segments`의 독스트링(`app/music/repository.py:513`의 "설정에 상한이 없기 때문")이다. N은 지정 곡 후보를 더해도 3,640행을 넘지 않게 여유를 둔 값이어야 한다(예: 100이나 1,000). 3.4절이 적었듯 사용자가 k번 싫어요를 눌러야 그 페이지의 음악이 멈추므로, 큰 값은 쓸 일이 없다.
- **B: 상한 없이 한계만 적는다.** CONFIGURATION.md 3.4절에 "한 번에 저장하는 후보가 3,640개를 넘으면 위치 알림의 `play`가 `500 INTERNAL_ERROR`"를 적는다. 코드와 테스트는 그대로다. 값을 잘못 넣은 것을 서버가 시작할 때가 아니라 위치 알림을 받을 때 알게 된다.
- **C: 저장을 여러 문장으로 나눈다.** 묶음 적재(`app/music/repository.py:105`의 `_ROWS_PER_STATEMENT`)처럼 행을 나눠 넣는다. ADR-071의 한 문장 `INSERT`와 "`play`가 보내는 문장의 수는 후보의 수와 상관없다"(TC-6.4.33)를 바꾸는 기술 결정이므로 ADR을 먼저 고쳐야 한다. `candidate_list_id`를 문장 사이에 넘기는 방법도 새로 정해야 한다.

## 커밋

`c45663d` 테스트(TST-3 · TST-2 · TST-4) · `d834e9c` RED(ARC-2 · ARC-3) · `673dfc3` 코드(ARC-2 · ARC-3) · `66e1409` 문서(ARC-2 · ARC-6 · TST-1) · `b35de58` 문서(COR-1) · `92fdaf0` RED(COR-1) · `b14f76e` 코드(COR-1) · `b1473f0` 문서(COR-1, 상한 3640) · `6e2042d` RED(COR-1, 상한 3640) · `8c29a93` 코드(COR-1, 상한 3640)

- 테스트 커밋 `c45663d`는 고치기 전의 코드에서도 초록이다. 구현이 맞고 테스트가 약한 결함이라 RED가 없으며, 아래의 돌연변이 반증이 증거다.
- RED 커밋 `d834e9c`에서는 14개가 기대한 이유로 빨갰다. ARC-2의 자리 테스트 1개는 네 이름이 `router.py`에 없고 `service.py`에 있어서, ARC-3의 구조 테스트 1개는 `{'check_default_embedding_model': ['If', 'Raise', 'UnaryOp']}`로, 새 함수의 테스트 12개는 `NotImplementedError`로 빨갰다. 옮긴 상수의 값 테스트 2개는 RED 커밋에서도 초록이다.
- COR-1은 계약 문서가 먼저다. 문서 커밋 `b35de58` 뒤의 RED 커밋 `92fdaf0`에서 새 테스트 3개가 `DID NOT RAISE ValidationError`로 빨갰다. 1000을 받는 기존 케이스는 그때도 초록이다.

## 검증

`scripts/check.sh --all`을 COR-1의 마지막 코드 커밋(`8c29a93`) 뒤에 돌렸다. COR-1을 고치기 전에는 문서 커밋(`66e1409`)과 처분 기록 커밋(`b09b13a`) 뒤에 한 번씩 돌렸고, 둘 다 네 검사가 exit 0에 5036개 통과였다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | 5039개 통과 (처분 전 5021개). testcontainers로 띄운 PostgreSQL의 통합 테스트를 포함한다. 180.79초 |

늘어난 18개는 새 함수의 테스트 12개, 설정 클래스의 구조 테스트 1개, 상수의 자리 테스트 1개, `app/core/`의 파일마다 도는 `test_core_module_imports_nothing_outside_core`의 새 파일 몫 1개, 그리고 COR-1의 상한 테스트 3개다.

- 돌연변이 반증 (모두 `app/`에 넣어 본 뒤 `git restore`로 되돌렸고, 커밋마다 `git diff -- app/`가 비어 있는 것을 확인했다):
  - TST-3: `finish_connect`의 첫머리에서 쿼리의 `state`와 `diegesis_spotify_state` 쿠키의 값을 `logger.warning`으로 남겼다. `tests/spotify/test_router.py`의 TC-6.8.19 테스트 13개(`test_success_and_error_flows_log_no_secrets` 1, `test_failed_callback_logs_the_kind_of_failure_without_secrets` 10, `test_spotify_failure_in_callback_logs_the_kind_without_the_exception_text` 2)가 `assert_absent`에서 그 값을 로그에서 찾아 빨갰다. 쿠키가 없는 케이스는 쿼리의 `state`로, 두 `state`가 모두 빈 케이스는 보낸 쿠키의 값으로 잡혔다. 같은 돌연변이에서 고치기 전의 테스트 파일은 76개가 모두 초록이었다.
  - TST-2: `find_embedding_model_id`에 모듈 수준의 사전을 두고, 찾은 이름과 ID를 담아 다음부터 질의 없이 돌려주게 했다. TC-6.4.12 테스트가 `assert new4_deleted is None`에서 `assert 7 is None`으로 빨갰다(지운 모델의 ID를 돌려줌). 그 두 단언을 잠깐 빼고 돌리니 문장 수의 단언이 `('m4_again', [])`, `assert 0 == 1`로 빨갰다. 같은 돌연변이에서 고치기 전의 테스트 파일은 13개가 모두 초록이었다.
  - TST-4: `update_refresh_token`에서 `.where(SpotifyConnectionModel.user_id == user_id)`를 뺐다. 잠금 테스트 하나만 `timeout 120`으로 돌리니 12.83초에 `TimeoutError`(`holder.update_refresh_token`을 감싼 `wait_for`)로 실패하고 pytest가 끝났다. 같은 돌연변이에서 고치기 전의 테스트는 45초 상한까지 끝나지 않았다(exit 124).
- 실행으로 확인한 것:
  - COR-1: 후보 1개, 3,640개, 3,641개의 `INSERT`를 asyncpg 방언으로 컴파일해 매개변수를 셌다. 9개, 32,760개, 32,769개다. 데이터베이스에는 보내지 않았다. 상한 3640은 임베딩 후보만 있을 때 한 문장에 들어가는 가장 큰 수다. 지정 곡 후보는 k에 세지 않고 같은 문장으로 저장하므로, k가 3640이고 지정 곡 후보가 하나라도 있는 장면에서는 3,641행이 되어 여전히 실패한다. 후보 3,640개를 실제 데이터베이스에 저장하는 통합 테스트는 더하지 않았다.
  - ARC-6: 고친 뒤 testcase.md에서 "데이터베이스 세션"이 아닌 "세션"을 찾으니 0줄이다.

## 새로 발견한 것

- 취소한 콜백(TC-6.8.4)과 등록되지 않은 계정의 콜백(TC-6.8.7)의 로그에서 `state`와 쿠키를 찾는 테스트는 경로 층에도 service 층에도 없다. TC-6.8.19가 나열한 흐름(TC-6.8.3, 5, 6, 9, 12, 13)에 이 둘이 없어서다. 그 갈래에서만 `state`를 로그에 남기는 구현은 지금도 초록일 것이다(돌려 보지는 않았다). 고치지 않았다.
- E6 문서의 T6.3.1 산출물에는 새 파일 `app/core/default_embedding_model.py`가 없다. Epic 1의 문서도 `app/core/frontend_url.py`를 산출물로 적지 않아 그대로 두었다.
- `step26.md`는 네 상수를 service에 두라고 적은 채다. 닫힌 step의 기록이라 고치지 않았고, 지금의 자리는 E6 문서의 T6.8.3과 `app/spotify/router.py`가 기준이다.
- 상한의 기록: 사용자가 ADR로 기록하지 않기로 정했다. CONFIGURATION.md 3.4절이 asyncpg의 인자 상한 때문이라는 한 문장으로 적는다.
- `RECOMMENDATION_TOP_K`가 3640에 가깝고 장면에 지정 곡 후보가 있으면 한 문장의 인자가 상한을 넘는다(위 "실행으로 확인한 것"의 COR-1). 고치지 않았다.

<!-- disposition: fixed=8 rejected=0 needs-human=0 -->
