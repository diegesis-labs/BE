# Epic 5 코드 리뷰 — 4차

대상 `feat-5-music-bundle` · `main...HEAD` (112파일, +26747/-1109, 그 가운데 `app/` 19파일 +4193/-876) · 커밋 `abe0184..a380a43`
3차 리뷰 뒤의 커밋은 13개이며 35파일 +913/-208이다(`app/`는 3파일 +57/-6). 두 덩어리로 나뉜다.
- 3차 처분: `0c093eb` · `e7741a9` · `4676cc4` · `44f4c3b`(RED) · `fee9dec` · `904ef98` · `5d1eb14`
- ADR-067(곡의 `license`를 라이선스 목록으로 받음): `ae68ccf` · `036f8df`(RED) · `5f4ea11` · `cfaf3bf` · `f9903aa` · `a380a43`. 리뷰에서 나온 것이 아니라 사용자가 3차 뒤에 정한 새 결정이며, step 파일 없이 커밋됐다.

리뷰 일시 2026-12-07 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-5/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-061, ADR-064, ADR-067) · `docs/AI_CONTRACT.md` 3.2·5절 · `docs/CONFIGURATION.md` 3.5절 · `docs/DECISIONS.md`(머리말, D-62) · `CLAUDE.md`(결정을 기록하는 규칙) · `.claude/commands/harness.md` D-4 · `phases/5-music-bundle/step*.md` · `phases/5-music-bundle/review/review-3.md`, `fix-3.md`

모델은 1~3차와 같이 다섯 차원 모두 opus로 돌렸다. diff가 1,000줄을 넘어서 내리지 않았다. 게다가 이번 변경은 zip 묶음의 검증, SQL의 `CHECK` 제약, 저장소 어댑터를 건드린다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 1 | 2 | ⚠️ |
| behavioral | 0 | 0 | 0 | ✅ |
| **합계** | **0** | **1** | **4** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: major 1건(TST-1)을 닫은 뒤 가능하다.
- 지금의 코드는 맞다. 검증, 모델, 마이그레이션의 라이선스 목록은 실제 DB에서도 서른두 값으로 같다(실측).
- 문제는 TC-5.1.16이 요구한 반증 하나를 테스트가 지키지 못하는 것이다. "제약의 목록에만 값을 더하면 실패해야 한다"는 요구가 마이그레이션 쪽에서 빠져 있다.
- 고치는 데 드는 것은 통합 테스트 하나다.
- minor 넷 가운데 ARC-1은 받는 라이선스를 좁힌 결정이 기술적 결정인지 비기술적 결정인지 사람이 정해야 할 수 있다.

## 실측

orchestrator가 HEAD `a380a43`에서 `scripts/check.sh --all`로 직접 돌렸다(129초).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 200파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3608개 통과, 건너뜀 0, xfail 0 (119.47s). 경고 1개(starlette의 httpx DeprecationWarning). testcontainers로 띄운 실제 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

- 3차 처분 기록이 적은 처분 뒤의 개수는 3519개다. 그 뒤 3차 BEH-1 처분(B)과 ADR-067이 89개를 더했다.
- 틀린 구현을 넣어 보는 실험은 모두 `/tmp/claude-phase-review-5mb-r4/` 아래의 복사본에서 했고, 원본 레포는 바꾸지 않았다.
- 복사본에는 `.git`이 없어서 `tests/infra`의 git 검사 7개가 늘 실패한다. 아래에서 "초록"은 이 7개 말고는 실패가 없다는 뜻이다.

## 결함

### correctness

결함 없음.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/DECISIONS.md:157`, `docs/DECISIONS.md:10`, `docs/ADR.md:2944`, `docs/ADR.md:2961` | D-42, CLAUDE.md "결정을 기록하는 규칙", DECISIONS.md 머리말 | 받는 라이선스를 좁힌 결정이 새 기록 없이 D-62 안에 날짜를 단 괄호 문장으로 들어갔다. 같은 범위의 결정이 ADR-067에도 있다 | 사람이 결정의 종류를 정한다. 비기술적이면 새 D-번호가 D-62의 해당 부분을 대체하고, D-62에는 "(날짜에 D-xx가 대체했습니다.)"만 남긴다. 기술적이면 D-62의 괄호 문장을 되돌린다 | ARC-2 |
| ARC-2 | minor | `docs/backlog/epic-5/E5-music-bundle.md:102` | D-42, CLAUDE.md "두 문서를 제외한 모든 문서는 가장 최신의 결정만" | E5 "닫은 결정"의 D-62 행이 여전히 "음원은 라이선스와 관계없이 받고"라고 적고, ADR-067의 행이 없다. 같은 문서의 144·220행은 ADR-067에 맞게 고쳤다 | 102행을 "라이선스 목록에 있는 음원을 받고 … \| D-62, ADR-067"처럼 최신으로 고친다. 또는 2026-12-07의 ADR-067 행을 더한다. ARC-1에서 새 D-번호를 만들면 그 번호도 적는다 | ARC-1 |

#### ARC-1 상세

- **어긋나는 곳**:
  - DECISIONS.md 머리말(10행): 이전 결정을 뒤집을 때에는 기존 기록을 지우지 않고, 새 기록에 "어떤 결정을 대체하는지"를 적는다.
  - 이 문서의 앞선 대체 표시는 모두 "(날짜에 D-xx가 대체했습니다.)"의 꼴로 새 D-번호를 가리킨다(37·38·41·42·43·54·110행).
  - D-62(157행)만 "(2026-12-07: 받는 라이선스는 CC 계열과 퍼블릭 도메인의 목록으로 좁혔고 …)"처럼 바뀐 내용을 제자리에 담았다. orchestrator가 직접 대조했다.
  - 그래서 같은 칸 안에서 첫 문장("라이선스의 종류와 관계없이 받습니다")과 괄호 문장이 서로 반대로 읽힌다.
- **두 기록 문서에 함께 있음**: ADR-067의 결정(2944행 "라이선스 목록")과 재검토 조건(2961행 "CC가 아닌 라이선스의 곡 …")도 받는 범위를 정한다. CLAUDE.md는 "한 결정은 둘 가운데 한 문서에만 기록하며, 두 문서에 함께 적지 않는다"고 한다.
- **어느 쪽이든 맞지 않음**:
  - 받는 음원의 범위를 제품의 범위(D-22·D-57·D-62와 같은 종류)로 보면, DECISIONS 머리말대로 새 기록을 써야 했다.
  - 기술적 결정으로 보면, "기술적 결정이 바뀌어도 `DECISIONS.md`는 고치지 않는다"를 어겼다.
- **심각도**: 사용자가 겪는 결과는 없다. 1~3차의 문서 규칙 위반(3차 ARC-1·ARC-2)과 같이 minor로 둔다.
- **추정**: 사용자가 ADR-067을 정할 때 D-62를 이렇게 적기로 따로 정했을 수 있다. 그런 기록은 찾지 못했다. 처분 세션이 확인해서, 그렇게 정했다면 사람에게 넘긴다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | major | `tests/music/test_models.py:522`, `tests/music/test_models.py:500`, `tests/music/test_models.py:511`, `migrations/versions/7ef6be8f2470_create_music_tables.py:53-67`, `app/admin/music_validation.py:97-98`, `app/music/models.py:37-39` | TC-5.1.16(굵은 반증 조건), ADR-067 결정 "두 목록이 같다는 것은 테스트가 지킵니다", E5 S5.1 못 박을 것 | 실제 DB의 `CHECK`는 마이그레이션이 만든다. 그런데 목록 전체를 견주는 테스트는 모델의 `CheckConstraint` 글자만 본다. 그래서 마이그레이션의 제약에만 값을 더해도 전체 스위트가 초록이다 | 마이그레이션을 끝까지 적용한 testcontainers DB에서 `pg_get_constraintdef`로 `ck_tracks_license_allowed`를 읽는다. 따옴표 안의 값 집합이 `ALLOWED_LICENSES`, `EXPECTED_LICENSES`와 같은지 단언한다 | 4차 behavioral의 BEH-1(중복으로 병합) |
| TST-2 | minor | `app/adapters/storage.py:113-117`, `app/adapters/storage.py:91-93`, `tests/adapters/test_storage.py:666` | 없음 (`_create_client` docstring) | 3차 BEH-1 처분이 16진수 32자 검사를 앞에 두었다. 그 뒤로 `except ValueError` 가지를 지나는 테스트가 없다. 가지를 지우거나 메시지에 값을 넣어도 초록이다 | 닿지 않는 가지라면 가지와 docstring의 그 문장을 지운다. 남기려면 `Session.client`가 32자 계정 ID에서 순수한 `ValueError`를 던지게 하는 테스트를 둔다 | 3차 BEH-1, 3차 TST-3 |
| TST-3 | minor | `phases/5-music-bundle/MANUAL.md:160-161`, `tests/admin/test_router_music_integration.py:486` | `.claude/commands/harness.md` D-4("혹시 모르니 넣는 재확인") | U5는 통합 테스트가 이미 실제 경로와 실제 DB에서 단언하는 것을 사람에게 다시 보게 한다. 이유로 든 "고친 마이그레이션의 제약"은 `422`로는 관찰되지 않는다. 검증이 저장 전에 거부하기 때문이다 | U5를 뺀다. 남기려면 이유에서 제약에 관한 말을 지우고, E·G 항목처럼 "실제로 띄운 서버에서의 종단 확인"으로 고친다 | ADR-067 |

#### TST-1 상세

- **근거(실측)**: test coverage와 behavioral 리뷰어가 따로 복사본에 변형을 넣었다.
  - 마이그레이션의 `CHECK`에만 `'CC-BY-3.5'`, `'GPL-3.0-only'`, `'CC-BY-6.0'`을 하나씩 더했다. 세 경우 모두 전체 스위트가 초록이었다.
  - behavioral의 스크래치 대조에서는 그 값이 실제 DB의 `pg_get_constraintdef`까지 가 있었다.
  - 대조군은 모두 빨갰다. 마이그레이션에서 값을 빼면 25개, 모델 목록에만 더하면 1개, 검증 목록에만 더하면 2개, 검증 목록에서 빼면 125개가 빨갰다.
  - 같은 목록인지 보는 테스트(522행)는 모델 sqltext의 따옴표 안 글자만 정규식으로 뽑는다. 그래서 모델의 식을 `lower(license) IN (…)`으로 바꿔도 초록이었다.
- **왜 못 잡는가**: orchestrator가 테스트를 직접 읽었다.
  - DB 쪽 테스트는 두 가지만 본다. 서른두 값이 모두 들어가는지(500행)와, 정해 둔 거부 값 열세 개가 막히는지(511행)다.
  - `test_models_match_migrations`(alembic check, `tests/core/test_database.py:187`)는 `CHECK`의 내용을 비교하지 않는다.
  - 그래서 DB의 제약이 검증보다 **넓어지는** 방향은 아무 테스트도 보지 않는다. 마이그레이션에만 값을 더하거나, 나중에 목록을 넓히는 새 마이그레이션이 검증과 모델을 빠뜨리는 경우다.
  - 테스트의 docstring은 이 경우의 피해를 스스로 적었다. "검증이 거부하는 값을 SQL로는 넣을 수 있게 된다."
- **어긋나는 약속**:
  - TC-5.1.16의 굵은 문장: "검증의 목록과 제약의 목록 가운데 한쪽에만 값을 더하거나 빼면 실패해야 합니다."
  - `music_validation.py:97-98`의 주석: "세 목록이 같다는 것은 tests/music/test_models.py가 지킨다."
  - ADR-067의 재검토 조건은 목록을 넓힐 때 "제약을 고치는 마이그레이션을 만듭니다"라고 한다. 바로 그 작업에서 이 틈이 열린다.
- **심각도**: 지금의 동작은 맞다. 실제 DB 제약의 값 집합이 `ALLOWED_LICENSES`, AI_CONTRACT 3.2절 표와 같다(behavioral 실측). 그래도 이 phase의 TC가 요구한 반증을 테스트가 보장하지 못하는 가짜 초록이므로 major로 올렸다. 리뷰어 둘은 minor로 올려 보냈다.

#### TST-2 상세

- **근거(실측)**: 복사본에서 `except ValueError` 가지(113-117행)를 통째로 지웠다. 따로, 그 가지의 메시지에 계정 ID, 액세스 키, 원래 예외를 넣었다. 두 경우 모두 전체 스위트가 초록이었다.
- **경위**:
  - 이 가지를 지나던 입력(공백, 줄바꿈, 300자)은 이제 95행의 패턴 검사가 모두 먼저 거른다.
  - RED 커밋 `44f4c3b`는 `assert "ValueError" in message`를 지웠다(새 경로에 맞춘 것이다). 그 결과 이 가지를 지나는 테스트가 하나도 남지 않았다.
- **영향(추정)**:
  - correctness는 "형식 검사 뒤에는 설정값으로 닿을 수 없는 방어 코드"로 판단했다.
  - 닿는다면 메시지가 원인을 "R2_ACCOUNT_ID를 호스트로 쓸 수 없다"로 잘못 적는다.
  - docstring(91-93행)은 "그 뒤에 boto3가 던지는 ValueError도 포트의 예외로 바꾼다"고 약속하지만, 그 약속을 지키는 테스트가 없다.

#### TST-3 상세

- **단언이 이미 있음**: `test_license_outside_the_allowed_list_is_bundle_invalid_and_nothing_is_saved`가 U5가 보는 것을 실제 경로와 마이그레이션을 적용한 PostgreSQL에서 단언한다. 단언하는 것은 `422 BUNDLE_INVALID`, 그 줄의 오류, `reason`의 `license`, 곡이 바뀌지 않음이다. `036f8df`(RED)에서 실제로 빨갰다.
- **이유가 틀림**: MANUAL 161행의 이유는 "compose로 빌드한 서버가 **고친 마이그레이션의 제약**과 검증으로 이 묶음을 `422`로 거부"하는 것을 사람이 본다고 적는다.
  - 422는 검증이 저장 전에 낸다. 그래서 제약이 있든 없든 응답은 같다.
  - `7ef6be8f2470`을 제자리에서 고쳤으므로, 옛 리비전이 적용된 볼륨이라면 `CHECK`가 없어도 U5는 통과한다.
- **U1~U4, E, G와의 차이**:
  - 1~3차는 E·G 항목("실제로 띄운 서버에서 직접 본다")을 받아들였다. 그래서 "테스트와 겹친다"는 것만으로는 결함으로 보지 않는다.
  - U1~U4는 실제 R2의 키 목록을 지나지만, U5는 저장소에 묻지 않는 경로다.
  - U5를 결함으로 올리는 이유는 둘이다. 이유로 든 대상을 관찰할 수 없다는 것, 그리고 `- [ ]`로 남아 있어 phase의 완료를 막는다는 것이다(D-4).
- **추정**: 사람이 직접 더하기로 정한 항목일 수 있다(이유가 "보기로 했다"로 끝난다). 처분 세션은 빼기 전에 사람에게 확인한다.

### behavioral

결함 없음. behavioral 리뷰어가 올린 BEH-1(마이그레이션의 `CHECK`와 검증 목록의 대조가 빠짐)은 TST-1과 같은 결함이라 TST-1에 합쳤다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 마이그레이션이 만든 실제 `CHECK`의 목록을 검증 목록과 견주는 테스트가 없음 | TST-1 | 통합 테스트 하나(`pg_get_constraintdef`를 읽어 집합 비교) |
| 2 | 받는 라이선스를 좁힌 결정이 D-62 안의 괄호 문장과 ADR-067에 함께 있음 | ARC-1 | 사람이 결정의 종류를 정한 뒤 문서 한두 곳 |
| 3 | E5 "닫은 결정"의 D-62 행이 ADR-067 이전의 내용 | ARC-2 | 표 한 행 |
| 4 | `_create_client`의 `except ValueError` 가지가 테스트되지 않음 | TST-2 | 가지와 docstring 한 문장을 지우거나, 테스트 하나 |
| 5 | MANUAL U5가 통합 테스트와 겹치고, 이유가 관찰할 수 없는 것을 듦 | TST-3 | 항목 하나를 빼거나 이유 한 줄 |

## 이전 라운드 대조

`review-3.md`의 6건과 `fix-3.md`의 처분을 코드에서 다시 확인했다.

| ID | 처분 | 4차 판정 | 근거 |
|---|---|---|---|
| 3차 BEH-1 (minor) | 고침(사람이 B) | **닫힘** | 셋 모두 실측이다. (1) behavioral: 네트워크를 막고 실제 `create_app()`과 `object_storage_from_settings`에 계정 ID 14가지를 넣었다. 형식이 틀린 13가지는 health·책 적재·곡 목록·버전 조회가 200이었다. 검증 오류가 있는 음악 묶음은 422였고 저장소에 묻지 않았다. 곡 하나 조회와 정상 음악 적재만 500이었고 소켓 시도는 0이었다. 로그에는 이름만 있고 값은 0회였다. 2차가 결함이 아니라고 둔 "다른 호스트로 서명"(`a/b`, 전체 주소)도 이제 서명하지 않는다. (2) security: 11가지 값을 DEBUG 로그로 넣었다. 계정 ID·액세스 키·비밀값이 0회, 네트워크 요청이 0이었다. 3차에서 `a:80`이 원인 예외로 값을 남기던 길도 막혔다. (3) correctness: 대문자 16진수도 받는다. botocore가 SigV4 host를 `urlsplit().hostname`으로 소문자로 만들므로 서명이 어긋나지 않는다. CONFIGURATION.md:111·117, ADR.md:2796과 맞다. 처분의 부작용 → 4차 TST-2 |
| 3차 ARC-1 (minor) | 고침(사람이 B를 고름) | **닫힘** | ADR-064의 결정(ADR.md:2796)에 "계정 ID의 형식이 틀렸을 때"를, 근거(2806행)에 경위를 더했다. 코드의 동작과 같다. ADR-065에 리뷰의 경위를 제자리에 보강한 전례와 같은 방식이다 |
| 3차 ARC-2 (minor) | 고침 | **닫힘** | README:54와 CONFIGURATION:107은 INFRA 3.3절로, ARCHITECTURE:512는 ADR-064로 링크한다. 사실은 INFRA:96 "버킷" 행에만 있다. `fix-3.md`가 스스로 밝힌 나머지 셋(API.md:722, E5:18, E5:118)은 ADR-064를 이유로 들며 링크하는 문장이라 다시 올리지 않았다 |
| 3차 TST-1 (minor) | 고침 | **닫힘** | 리포트의 변형 ①에서 6개, ②에서 8개가 빨갰다. 새로 넣은 변형 셋도 각각 8·1·6개가 빨갰다. `[none]`이 ①에서 초록인 것은 처분 기록대로이고, 그 경우에는 ①도 맞게 동작한다 |
| 3차 TST-2 (minor) | 고침 | **닫힘** | 담을 수 없는 `offset`에서 찾을 말 없이 세는 변형을 넣으면, `(2**63, "quiet")` 경우의 단언이 빨갰다 |
| 3차 TST-3 (minor) | 고침 | **닫힘** | 네 변형(순서를 거꾸로, 합침, 이름을 넣음, 지움)에서 각각 2·3·3·3개가 빨갰다. 바로 옆의 `except ValueError` 가지는 3차 BEH-1 처분으로 무방비가 됐다 → 4차 TST-2 |

- **TDD 순서**:
  - 3차 BEH-1의 RED `44f4c3b` → `fee9dec`: 그 트리에서 22개가 기대한 이유로 빨갰다.
  - ADR-067의 RED `036f8df` → `5f4ea11`: 경로 테스트 3개와 예시 묶음 테스트 1개는 동작 때문에 빨갰다. 검증과 모델의 테스트 모듈은 `ALLOWED_LICENSES`의 ImportError로 수집 단계에서 빨갰다.
  - 3차 TST의 `0c093eb`는 맞는 코드에 대한 가짜 초록을 고친 것이라 RED를 만들 수 없다. 대신 돌연변이 근거를 이번에 다시 돌려 확인했다.
- **3차 "잘 된 것"**: 이번 변경이 건드리지 않은 곳은 그대로다. `spec_read_errors`, `inspect_tracks`, 저장 경로의 upsert `where`(1차 COR-1), 적재 흐름의 순서가 여기에 든다.

## 잘 된 것 (재검증 불필요)

- **라이선스 목록의 실제 경로**(behavioral 실측): `POST /api/admin/bundles`, 실제 `ZipBundleReader`, 실제 검증, testcontainers의 실제 `CHECK`로 확인했다.
  - 서른두 값: 모두 200이었다. DB와 곡 하나·목록 조회의 `license`가 받은 값 그대로였다.
  - 거부할 값 18가지: 대소문자, 앞뒤 공백, U+2010 하이픈, 줄바꿈, U+0000, `""`, `null`, 숫자, 목록, 필드 없음 등이다. 모두 422였고, detail은 그 줄의 오류 정확히 하나였다. 음악 행은 0, 저장소 호출도 0이었다.
  - TC-5.3.18의 마지막 경우는 두 줄의 오류가 함께 나왔다.
  - 목록 안의 값으로 다시 올리면 값이 바뀌었고, 목록 밖의 값으로 다시 올리면 422였으며 값은 그대로였다.
- **세 목록과 같은 판정 기준**(correctness):
  - 마이그레이션의 32개, `ALLOWED_LICENSES`, `models._LICENSES`가 같다.
  - 제약 이름은 naming convention으로 `ck_tracks_license_allowed`가 되어 모델과 마이그레이션이 같다.
  - Python의 `in frozenset`과 PostgreSQL의 deterministic collation `IN`은 둘 다 바이트가 같은지로 판정한다. 그래서 "검증은 통과했는데 CHECK에 걸려 500"이 되는 값은 없다.
  - 라이선스 오류는 그 필드의 오류 하나뿐이고, 그 줄의 구간에 "없는 곡" 오류가 따라 나오지 않는다.
- **`ACCOUNT_ID_PATTERN`의 돌연변이**(test coverage): 열 가지 변형이 모두 빨갰다. `fullmatch`를 `match`나 `search`로, 검사 전 `strip()`, `[0-9a-f]`, `[0-9a-zA-Z]`, `{31,33}`, `{32,}`, `{1,32}`, 호스트 이름 한 마디 패턴, `$`+`match`가 여기에 든다. 살아남은 것은 동치 변형(`.lower()`)과 그럴듯하지 않은 하이픈 허용뿐이다.
- **license 검증의 돌연변이**(test coverage): `casefold` 비교, `strip()` 비교, 마이그레이션의 `btrim(license) IN`이 모두 빨갰다.
- **보안**(security 실측):
  - OpenAPI의 16개 경로에 쿠키 없이, 그리고 빈 쿠키로 요청했다. health와 auth 셋을 뺀 12개가 모두 401이었다.
  - 메인 체크아웃의 실제 R2·Google·운영 DB 값을 HEAD 트리, `git log -p main..HEAD`, worktree에서 `grep -c`로 셌다. 모두 0이다.
  - `CHECK`의 SQL은 상수로만 조립된다.
  - boto3를 쓰는 진입점은 `app/adapters/storage.py` 하나라서 계정 ID 검사를 건너뛰는 길이 없다.
- **구조**(architecture):
  - 바뀐 `app/` 세 파일의 import는 정해진 방향을 지킨다.
  - 목록을 `app/admin`과 `app/music/models`에 따로 둔 것은 기능 폴더 사이의 import를 피한 것이며, ADR-067대로다.
  - 새 설정값, 새 의존성, `# type: ignore`, `# noqa`가 없다.
  - 새 용어 둘(SPDX 식별자, 라이선스 목록)은 GLOSSARY에 있고, 사람의 "허용 목록"과 구별된다.
  - 서른두 값의 주인은 AI_CONTRACT 3.2절 하나이고, 나머지 문서는 그 절로 링크한다.
- **마이그레이션을 제자리에서 고친 것**: `7ef6be8f2470`은 main에 없다. Epic 3의 `23c68af`와 같은 꼴이며, ADR-067의 맥락("마이그레이션도 반영되기 전")에 맞다.

## 이 리뷰가 판정하지 않은 것

- `phases/5-music-bundle/MANUAL.md`의 점검(TC-5.6.14). 예외는 U5의 이유가 틀린 것(TST-3)뿐이다.
- PR을 합친 뒤에 확인하는 TC-5.6.15(운영 확인), TC-5.6.16(measure), TC-5.6.17(프론트엔드 화면의 재생).
- testcase.md의 "이 Epic에서 판정하지 않는 것" 전부. `license`가 그 곡의 실제 라이선스와 맞는지, 두 경합의 `500`, `reason`의 문구, 실제 묶음의 적재 시간과 메모리가 여기에 든다.
- 리뷰하는 동안 worktree에 생긴 커밋하지 않은 변경. `phases/5-music-bundle/MANUAL.md` 262행의 S1 관찰 값 한 줄이며, 11:06에 바뀌었다. 이 리뷰 세션과 sub-agent가 만든 것이 아니고 MANUAL은 범위 밖이라 그대로 두었다. 판정 대상은 HEAD `a380a43`이다.
- sub-agent가 스스로 결함으로 올리지 않은 관찰:
  - 3차 이전에 이 브랜치로 띄운 로컬 compose 볼륨에는 `CHECK`가 없다. compose의 migrate는 `alembic upgrade head`뿐이라 이미 head인 볼륨에 다시 돌지 않는다. 이런 볼륨은 `docker compose down -v`가 필요하다. MANUAL은 `down -v`로 시작한다.
  - `scripts/prod_env.py`는 `R2_ACCOUNT_ID`가 있는지만 보고 형식은 보지 않는다. CONFIGURATION 3.5절과 ADR-064가 그렇게 적었으므로 문서대로다. 틀린 값이어도 500으로 안전한 쪽으로 실패한다.
  - E5 T5.2.3(E5:162)은 형식이 틀린 계정 ID의 경우를 적지 않았다. 2차 BEH-3 처분이 CONFIGURATION만 고치기로 한 뒤로 그대로이고, 동작은 CONFIGURATION 3.5절, ADR-064와 맞다.
  - `fix-3.md` "새로 발견한 것"의 세 곳(API.md:722, E5:18, E5:118). 위 "이전 라운드 대조"의 3차 ARC-2 행에 적었다.
- 3차가 판정하지 않은 것으로 둔 항목은 그대로 판정하지 않았다. `fix-2.md`의 중복 오류, `step11.md:106`·`step12.md:47`, pydantic `input_value`, 4,301자리를 넘는 `offset`의 400이 여기에 든다.
- 기각한 sub-agent 지적은 1건이다(근거 불일치 0 · 범위 밖 0 · 중복 1). 중복은 BEH-1이 TST-1과 같은 결함이라 합친 것이다. 정정한 것은 셋이다.
  - TST-1의 심각도를 minor에서 major로 올렸다.
  - ARC-2에 ADR-067 행이 없다는 것을 더했다.
  - TST-3에서는 "테스트와 겹친다"만으로는 올리지 않았다. 1~3차가 E·G를 받아들인 것과 맞추기 위해서다. 그 대신 이유가 관찰할 수 없는 것을 든다는 점을 근거로 삼았다.

<!-- verdict: critical=0 major=1 minor=4 -->
