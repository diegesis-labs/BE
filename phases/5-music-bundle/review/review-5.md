# Epic 5 코드 리뷰 — 5차

대상 `feat-5-music-bundle` · `main...HEAD` (114파일, +27076/-1109, 그 가운데 `app/` 19파일 +4188/-876) · 커밋 `abe0184..0fa51a2`
4차 리뷰(HEAD `a380a43`) 뒤의 커밋은 10개이며 16파일 +402/-73이다(`app/`는 `app/adapters/storage.py` 한 파일 +4/-9). 모두 4차 처분이다.
- 코드와 테스트: `2837a8f`(TST-1) · `472a337`(RED, TST-2) · `0dbf1e9`(TST-2) · `dc0269b`(TST-2 docstring)
- 문서: `cce6bb8`(ARC-2) · `10aa70c`(ARC-1, 사용자가 A로 정함) · `06cd16f`(TST-3, 사용자가 A로 정함)
- 기록: `1c2c50b`(4차 리포트) · `fa6655e`(4차 처분) · `0fa51a2`(phase를 completed로 표시)

리뷰 일시 2026-12-07 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-5/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-061, ADR-064, ADR-067) · `docs/DECISIONS.md`(머리말, D-62, D-66) · `docs/AI_CONTRACT.md` 3.2절 · `docs/CONFIGURATION.md` 3.5절 · `CLAUDE.md`(결정을 기록하는 규칙) · `phases/5-music-bundle/step*.md` · `phases/5-music-bundle/MANUAL.md` · `phases/5-music-bundle/review/review-4.md`, `fix-4.md`

모델은 1~4차와 같이 다섯 차원 모두 opus로 돌렸다. diff가 1,000줄을 넘어서 내리지 않았다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 0 | ✅ |
| test coverage | 0 | 0 | 0 | ✅ |
| behavioral | 0 | 0 | 1 | ✅ |
| **합계** | **0** | **0** | **2** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: 가능하다.
- 4차 결함 5건이 모두 닫혔다. 다섯 차원이 각자 코드와 문서, 돌연변이로 확인했다(아래 "이전 라운드 대조").
- 남은 것은 minor 둘이다.
  - COR-1: 호스트의 AWS 설정 파일이 깨져 있으면, 음원을 쓰지 않는 경로까지 `500`이 된다. compose와 Cloud Run 밖에서만 닿는다.
  - BEH-1: Postman 컬렉션의 설명 한 줄이 스크립트, MANUAL과 어긋난다.
- **사람에게 알릴 것**:
  - MANUAL의 S1~S3 항목은 `[x]`인데, 같은 항목의 "표와 다른 응답"에 S3이 `403`이 아니라 `400`이었다고 적혀 있다.
  - MANUAL 276행은 표와 다른 응답이 있으면 체크하지 말라고 한다. 그래서 TC-5.6.14의 "서명을 바꾼 주소는 `403`"은 아직 한 번도 관찰되지 않았다.
  - 세 차원이 따로 확인한 결과, 백엔드 코드의 결함은 아니다. 다시 볼지는 사람이 정한다(아래 "이 리뷰가 판정하지 않은 것").

## 실측

orchestrator가 HEAD `0fa51a2`에서 `scripts/check.sh --all`로 직접 돌렸다(135초). worktree는 깨끗했다.

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 200파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3610개 통과, 건너뜀 0, xfail 0 (125.69s). 경고 1개(starlette의 httpx DeprecationWarning). testcontainers로 띄운 실제 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- 4차 처분 기록이 적은 개수(3610개)와 같다.
- 틀린 구현을 넣어 보는 실험은 모두 `/tmp/claude-phase-review-5mb-r5/` 아래의 `.git` 없는 복사본에서 했다. 원본 레포는 바꾸지 않았다.
- COR-1의 재현은 orchestrator가 레포 밖에서 직접 했다. `/tmp/claude-phase-review-5mb-r5/orch/repro.py`에서 레포의 `.venv` Python으로 boto3를 불렀다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `app/adapters/storage.py:109`, `app/adapters/storage.py:337`, `app/adapters/storage.py:316`, `app/core/storage.py:64` | ADR-064(음원을 쓰지 않는 기능은 R2 때문에 멈추지 않는다), `object_storage_from_settings` docstring | AWS 설정 파일이 깨져 있으면 boto3가 `AttributeError`를 던진다. 이 예외는 두 `except`를 빠져나가, 곡 목록과 책 묶음 적재까지 요청마다 `500`이 된다 | `_create_client`가 클라이언트를 만들다 난 예외를 모두 포트의 예외로 바꾼다(메시지에는 예외의 종류만). `AWS_CONFIG_FILE`에 `s3 =`를 둔 테스트로 고정한다 | 4차 TST-2 |

#### COR-1 상세

- **재현(실측)**:
  - orchestrator가 직접 확인했다. `AWS_CONFIG_FILE`이 `[default]` 아래 `s3 =`(빈 값)를 담은 파일을 가리키게 했다.
  - 그 상태에서 `_create_client`와 같은 인자로 `boto3.session.Session().client("s3", …)`를 불렀다. 계정 ID는 예시 값, 키는 가짜다.
  - 결과는 `AttributeError: 'str' object has no attribute 'copy'`였다. `s3 = foo`에서는 `… has no attribute 'get'`이었다.
  - `AttributeError`는 `BotoCoreError`도 `ValueError`도 아니다.
- **번지는 길(코드 판독, correctness 실측)**:
  - 예외가 `_create_client`의 `except (BotoCoreError, ValueError)`(109행)를 빠져나간다.
  - `object_storage_from_settings`의 `except ObjectStorageError`(337행)도 빠져나간다.
  - `get_object_storage`(`app/core/storage.py:64`)는 실패한 결과를 담아 두지 않는다. 그래서 요청마다 전역 `_LOCK` 안에서 다시 만들다 다시 실패한다.
  - 이 의존성을 먼저 푸는 경로는 둘이다. 적재 경로(`app/admin/router.py:118`)와 관리자 조회 세 경로(`app/admin/tracks_router.py:71`)다.
  - correctness 리뷰어가 `create_app()`으로 `GET /api/admin/tracks`를 두 번 불렀다. 깨진 설정 파일에서는 둘 다 `500`이었고, 정상 설정 파일에서는 `200`이었다.
  - 다른 설정 파일 29가지는 `UnusableObjectStorage`가 되거나, 부를 때 포트의 예외로 바뀌었다(`InvalidConfigError`, `ConfigParseError` 등). 샌 것은 위 두 가지뿐이다.
- **어긋나는 약속**:
  - docstring(316행)은 "설정이 어떻든 만드는 일은 실패하지 않는다. 음원을 쓰지 않는 경로(책 묶음의 적재, 곡 목록)도 이 의존성을 먼저 풀기 때문이다(ADR-064)"라고 한다.
  - 4차 처분(`fix-4.md` TST-2 상세)은 `ValueError` 가지를 남긴 이유로 "앞으로의 boto3가 `ValueError`를 던지면 그 경로들이 500이 된다"를 들었다. 같은 일이 지금의 boto3에서 다른 예외 타입으로 일어난다.
- **심각도**: minor로 둔다.
  - 이 phase가 만든 경로(재적재, 재시작)가 아니라, 서버를 띄운 호스트의 `~/.aws/config`가 깨져 있을 때만 닿는다.
  - compose와 Cloud Run의 컨테이너에는 AWS 설정 파일이 없다. README가 안내하는 로컬 실행도 compose다.
  - 같은 꼴의 방어는 `app/adapters/bundle.py:78`에 있다(`except Exception`, zipfile이 여러 예외를 내기 때문).

### security

결함 없음.

### architecture

결함 없음.

### test coverage

결함 없음.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `phases/5-music-bundle/manual.postman_collection.json:1270`, `phases/5-music-bundle/manual.postman_collection.json:432`, `phases/5-music-bundle/MANUAL.md:115`, `phases/5-music-bundle/MANUAL.md:243` | TC-5.6.14(S3의 정의) | S3 요청의 설명은 "서명의 마지막 글자를 바꾼 주소"라고 적는다. 그런데 스크립트(432행)와 MANUAL 표(115·243행)는 서명의 **첫** 글자를 바꾼다 | 1270행의 설명을 "서명(`X-Amz-Signature`)의 첫 글자를 바꾼 주소다"로 고친다 | 4차 범위의 `a380a43` |

#### BEH-1 상세

- **경위**:
  - `4c94a74`의 스크립트는 `u.slice(0,-1)`로 마지막 글자를 바꿨다. 1270행의 설명도 그때 쓴 것이다.
  - `a380a43`이 스크립트를 "`X-Amz-Signature=` 뒤의 첫 16진 글자를 바꾼다"로 고쳤고, MANUAL 표도 "첫 글자"로 고쳤다. 그런데 설명은 그대로 두었다.
  - `a380a43`은 4차의 HEAD였지만 4차는 이것을 올리지 않았다.
- **실측(behavioral, security, correctness)**: 세 리뷰어가 따로 실제 `R2ObjectStorage.sign_get_url`로 주소를 만들었다. 계정 ID는 예시 값이고, 키는 가짜이며, 네트워크는 쓰지 않았다. 그 주소에 432행의 정규식을 그대로 걸었다.
  - 바뀌는 쿼리는 `X-Amz-Signature`의 첫 글자 하나였다.
  - `X-Amz-Credential`의 액세스 키는 32자 그대로였다.
- **심각도**: 점검 도구 안의 문서와 코드의 불일치라 minor다. 사람이 겪는 결과는 없다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 깨진 AWS 설정 파일에서 boto3의 `AttributeError`가 새어 음원을 쓰지 않는 경로까지 `500` | COR-1 | `except` 한 줄과 테스트 하나(`AWS_CONFIG_FILE`을 임시 파일로) |
| 2 | Postman S3 요청의 설명이 스크립트·MANUAL과 어긋남 | BEH-1 | 설명 한 줄 |

## 이전 라운드 대조

`review-4.md`의 5건과 `fix-4.md`의 처분을 코드와 문서에서 다시 확인했다.

| ID | 처분 | 5차 판정 | 근거 |
|---|---|---|---|
| 4차 TST-1 (major) | 고침 | **닫힘** | 세 리뷰어가 따로 실측했다. (1) 마이그레이션의 `CHECK`에만 `'CC-BY-3.5'`나 `'GPL-3.0-only'`를 더하자 `tests/music/test_models.py:538`의 새 테스트 하나만 빨갰다(39개 중 1개, `Extra items in the left set`). (2) test coverage: 값 집합은 그대로 두고 식만 넓히는 그럴듯한 변형 여섯 가지가 모두 빨갰다. `upper(license) IN`, `ILIKE ANY`, 앵커 없는 `~ ANY`, `OR license LIKE 'CC-%'`, `OR license ~ '^CC-BY…'`, 소문자 리터럴에 `lower(license) IN`이다. 제약 이름을 바꾸면 12개 이상이 빨갰다. TC-5.1.16의 굵은 반증 조건("한쪽에만 값을 더하거나 빼면 실패")을 마이그레이션 쪽에서도 지킨다 |
| 4차 TST-2 (minor) | 고침 | **닫힘** | (1) correctness: 복사본에 `a380a43`의 `storage.py`를 넣으면 새 테스트 하나만 빨갰다(75 통과, 1 실패). (2) test coverage: `fix-4.md`가 적은 돌연변이 셋이 각각 빨갰다. 다른 변형 일곱 가지도 모두 빨갰다. `ValueError`를 먼저 받아 `R2_ACCOUNT_ID`를 적음, 타입 이름을 뺌, `logger.exception`, `logger.warning(…, exc)`, `{exc!r}`, 부모 클래스 이름, `TypeError` 오타가 여기에 든다. 살아남은 것은 `except Exception`뿐이다. 동작을 같은 쪽으로 넓힌 것이고, COR-1의 해결 제안이기도 하다. (3) security: 세 값을 담은 예외 다섯 가지를 던지게 하고 DEBUG 로그와 traceback까지 봤다. 세 값은 0회 나왔다. `object_storage_from_settings`가 `str(exc)`만 남기고 원인 예외를 버리기 때문이다. (4) TDD: `472a337` 트리에서 기대한 이유로 빨갰다. 같은 실패 경로에서 다른 예외 타입이 새는 것 → 5차 COR-1 |
| 4차 TST-3 (minor) | 사람이 A | **닫힘** | MANUAL과 Postman 컬렉션에서 U5와 `bad-license`가 0회다. 컬렉션 JSON은 파싱되고, 체크 항목은 다섯이며 MANUAL 끝의 "다섯 항목"과 같다. 같은 내용은 `tests/admin/test_router_music_integration.py:486`이 단언한다 |
| 4차 ARC-1 (minor) | 사람이 A | **닫힘** | (1) D-66(`DECISIONS.md:169-175`)은 D-65 절과 같은 꼴로 새 절에 있고, "D-62의 첫 문장을 대체합니다"를 적어 머리말을 지킨다. (2) D-62(157행)가 main과 다른 곳은 "(첫 문장은 2026-12-07에 D-66이 대체했습니다.)" 하나뿐이다. (3) ADR-067은 범위를 정하지 않고 D-66으로 링크한다(2944·2961·2963행). 표기, 서른두 값, 막는 자리, 응답의 타입만 맡는다. (4) ADR-067을 제자리에서 고친 것은 허용된다. `git grep ADR-067 main -- docs/`가 0건이다. 결정의 내용은 그대로이고 범위의 출처만 옮겼다. 3차 ARC-1이 ADR-064를 제자리에서 보강한 전례와 같다 |
| 4차 ARC-2 (minor) | 고침 | **닫힘** | E5 102행에서 "라이선스와 관계없이"가 빠졌다. 107행에 2026-12-07의 "ADR-067, D-66" 행이 있다. 최신 결정만 담는 문서에서 옛 범위를 말하는 곳은 0이다(behavioral의 전수 grep) |

- **TDD 순서**:
  - TST-2의 RED `472a337`은 tests만, `0dbf1e9`은 app만 고쳤다. `dc0269b`는 docstring만 고쳤고, 지운 단언이 없다.
  - TST-1의 `2837a8f`는 맞는 코드를 지키는 테스트라 RED를 만들 수 없다. 1~4차의 관례와 같고, 위 돌연변이로 반증했다.
- **4차 "잘 된 것"**: 4차 뒤의 `app/` 변경은 `_create_client`의 `except` 하나뿐이다. 4차가 확인한 라이선스 경로, 세 목록, `ACCOUNT_ID_PATTERN`, 보안, 구조는 그대로다.

## 잘 된 것 (재검증 불필요)

- **책 검증을 옮긴 리팩터의 동치**(correctness 실측): 변이를 넣은 책 묶음 2,860개를 main과 HEAD의 실제 `ZipBundleReader`·`validate_book_bundle`에 같은 입력으로 넣었다. 비교한 것은 결과의 종류(ok 117 / rejected 2,574 / stopped 169), 오류의 순서와 `reason`, `ignored_fields`, `normalized_embeddings`, 저장할 책이다. 2,860개 모두 같았다.
- **음악 검증의 퍼징**(correctness 실측):
  - 변이를 넣은 음악 묶음 6,000개에서 예외 0, 입력 변형 0, 비결정 0이었다.
  - 통과한 313개는 DB 제약과 적재 규칙을 모두 지켰다.
  - 그 가운데 이미 적재된 곡 없이 통과한 588개를 pgvector 0.8.7에 alembic head까지 적용한 스크래치 DB에 저장했다. 저장과 조회 세 기능 모두 실패 0이었다.
- **D-66과 ADR-067의 분담**(architecture): D-66의 결정 칸에는 범위만 있다. ADR-067은 표기, 목록의 값, 막는 자리를 맡는다. 같은 결정을 두 기록 문서에 함께 적지 않았다. ADR-061 요약 행(ADR.md:78)의 "`license`의 값은 ADR-067이 대체" 표시는 다른 행과 같은 꼴이다.
- **같은 범위의 일곱 곳**(behavioral): 모두 같은 범위를 말한다. D-66, ADR-067(6×5+2=32), AI_CONTRACT 3.2절의 표, `ALLOWED_LICENSES`, `models._LICENSES`, 마이그레이션의 `CHECK`(DB의 `pg_get_constraintdef`까지), GLOSSARY의 "서른두 개"다.
- **시크릿**(security 실측): 메인 체크아웃 `.env.local`·`.env.prod`의 R2·Google·운영 DB 값을 개수만 셌다. 센 곳은 HEAD 트리, `git log -p main..HEAD`, `git diff a380a43..HEAD`, untracked 파일, 리뷰 스크래치다. 모두 0회였다. 10자 조각으로도 0회였다. MANUAL에 새로 적힌 관찰 값에는 주소, 토큰, RequestId가 없다.
- **서명된 주소의 만료 시각**(correctness): 응답에서 초 아래를 버리므로, 응답의 만료 시각이 실제 만료보다 늦지 않다.
- **목록 요청의 실패 경로**(correctness 실측): 연결 오류, `ClientError`, `ParamValidationError`, `HTTPClientError`가 모두 `ObjectStorageError`가 되어 `500`으로 간다. 빈 목록이나 "모두 없음"으로 바뀌는 경로가 없다.

## 이 리뷰가 판정하지 않은 것

- `phases/5-music-bundle/MANUAL.md`의 점검 결과(TC-5.6.14). BEH-1은 점검의 결과가 아니라 점검 도구 안의 불일치라서 올렸다.
  - **MANUAL S3 (사람이 정할 것)**: S1~S3 항목은 `[x]`이고 "표와 다른 응답"에 `400`(`Credential access key has length 31, should be 32`)이 적혀 있다. MANUAL 276행은 이런 경우 체크하지 말라고 한다.
  - correctness, security, behavioral이 따로 판단했고, 백엔드 코드의 결함은 아니다. 근거는 셋이다.
    - 같은 서버, 같은 설정의 S1이 `206`이었다. 백엔드가 만든 Credential과 서명을 R2가 받아들였다는 뜻이다.
    - 바꾼 주소는 백엔드를 지나지 않는다.
    - 지금의 스크립트(432행)와 옛 스크립트(`u.slice(0,-1)`) 모두 서명의 글자 하나만 바꾸고 Credential은 건드리지 않는다(실측). 그래서 "access key has length 31"은 컬렉션의 스크립트로는 나올 수 없다. 주소를 손으로 고치는 등 점검 절차에서 생긴 것으로 추정한다.
  - S3의 관찰 값은 `cfaf3bf`(옛 스크립트)에 적혔고, `a380a43`이 스크립트를 고친 뒤에는 다시 보지 않았다.
  - 그래서 TC-5.6.14의 "서명을 바꾼 주소는 `403`"은 아직 관찰되지 않았다. 지금의 스크립트로 S3를 다시 볼지는 사람이 정한다.
- PR을 합친 뒤에 확인하는 TC-5.6.15(운영 확인), TC-5.6.16(measure), TC-5.6.17(프론트엔드 화면의 재생).
- testcase.md의 "이 Epic에서 판정하지 않는 것" 전부.
- 1~4차가 판정하지 않은 것으로 둔 항목은 그대로 판정하지 않았다. `fix-2.md`의 중복 오류, `step11.md:106`·`step12.md:47`, pydantic `input_value`, 4,301자리를 넘는 `offset`의 400, 3차 이전 로컬 볼륨의 `CHECK` 부재, `prod_env.py`가 계정 ID 형식을 보지 않는 것, E5 T5.2.3, API.md:722·E5:18·E5:118이 여기에 든다.
- `phases/index.json`과 `phases/5-music-bundle/index.json`의 completed 표시. `scripts/execute.py`의 `_finalize`가 "모든 step 완료, MANUAL에 `- [ ]` 없음"일 때 쓰는 값이다. 리뷰가 닫혔다는 뜻이 아니다(`scripts/harness-run.sh` 29-34행). 하네스가 설계한 대로이고, 이 diff의 결함이 아니다.
- sub-agent가 스스로 결함으로 올리지 않은 관찰:
  - **correctness**: R2 액세스 키 ID에 줄바꿈이나 CR이 있으면, 목록 요청이 실패할 때 원인 예외(`HTTPClientError`)의 메시지에 Authorization 헤더가 실린다. 그 헤더에는 액세스 키 ID가 있고, `raise … from exc` 때문에 전역 처리기의 traceback에 남는다(로컬 HTTP 서버로 실측). orchestrator도 결함으로 올리지 않았다. 이유는 셋이다. 운영자가 자기 설정에 그 값을 넣어야만 닿고, 공격자가 그 값을 조종할 길이 없다. 비밀 키가 아니라 키 ID다. 지원하는 설정 경로(python-dotenv, compose env-file, `prod_env.py`)는 끝의 공백을 뗀다. 나중에 COR-1을 고치면서 원인 예외를 다루는 방식을 함께 볼 수 있다.
  - **test coverage**: 4차 TST-1의 새 테스트에서 살아남은 변형이 셋 있다. `normalize(license, NFKC) IN`(전각 글자가 저장됨), `… OR is_excluded`, `… OR length(license) > 20`이다. TC-5.1.16과 ADR-067이 요구하는 것은 "한쪽에만 값을 더하거나 빼는 것"이고, 그것은 덮였다. 그리고 이 셋은 누구도 쓰지 않을 꼴이라 올리지 않았다. 더 굳히려면 `pg_get_constraintdef`의 전체 문자열을 기대 문자열과 견주면 된다.
  - **architecture**: 개발 의존성 `boto3-stubs[s3]`는 ADR에 없다. 다만 `step4.md:27`이 허용했고, 보조 패키지를 ADR에 적지 않는 것이 이 레포의 관행이다. "Creative Commons"와 "퍼블릭 도메인"은 GLOSSARY에 없지만, main의 문서도 써 온 말이다.
- 기각한 sub-agent 지적은 0건이다(근거 불일치 0 · 범위 밖 0 · 중복 0). 올라온 결함은 둘(COR-1, BEH-1)이고, 둘 다 orchestrator가 코드에서 확인했다. COR-1은 직접 재현했다. 심각도는 둘 다 리뷰어가 올린 minor 그대로다.

<!-- verdict: critical=0 major=0 minor=2 -->
