# Epic 3 코드 리뷰 — 4차

대상 `feat-3-book-bundle` · `main...HEAD` (83파일, +17753/-356) · 커밋 `5e108f8..bd7797f`. 이번 라운드에 새로 들어온 것은 `3bbe291..bd7797f`(35파일, +1904/-193)다. 두 덩어리로 나뉜다. 하나는 3차 처분 `4abc929..2ac3a10`이고, 다른 하나는 사람이 정한 뒤의 대화형 세션 `485a896..bd7797f`(ADR-050·051·052, 1차 ARC-1·ARC-2)다.
리뷰 일시 2026-12-01 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus. diff가 1,000줄을 넘어 모델을 내리지 않았다. security는 관문(`app/core/gate.py`)·출처 확인(`app/core/origin.py`)·zip 적재를 건드려 opus로 올렸다. architecture는 `app/core/errors.py`·`app/main.py`를 건드려 opus로 올렸다.
근거 문서: `docs/backlog/epic-3/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md`(6·8절) · `docs/ADR.md`(ADR-041~052) · `docs/API.md` 2.3·4.9절 · `docs/AI_CONTRACT.md` 2·4.3·5절 · `docs/CONFIGURATION.md` 3.6절 · `docs/DECISIONS.md` D-17·D-20·D-42 · `CLAUDE.md`의 결정을 기록하는 규칙 · `phases/3-book-bundle/step*.md` · `phases/3-book-bundle/review/review-3.md` · `fix-1.md`·`fix-2.md`·`fix-3.md`

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 1 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 5 | ✅ |
| test coverage | 0 | 0 | 8 | ✅ |
| behavioral | 0 | 0 | 2 | ✅ |
| **합계** | **0** | **0** | **16** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: 닫을 수 있다. critical과 major가 없다. 앞 라운드에서 사람 판단을 기다리던 8건(1차 ARC-1·ARC-2·SEC-2, 2차 SEC-2·BEH-1, 3차 COR-1·COR-3·BEH-3)은 모두 정해졌고 코드와 문서에 반영됐다. 남은 minor 가운데 BEH-1(AI_CONTRACT 2절 문구의 범위)은 계약 문서라서 사람이 정한다.

새 장치(ADR-052)는 실제 응답과 맞는다. behavioral이 여섯 operation에 요청 22건을 보냈는데, 모든 응답 본문이 그 상태의 문서 스키마에 맞았다. 실제로 날 수 있는데 문서에 없는 상태나, 문서에는 있는데 나지 않는 상태도 없었다. 남은 것은 ARCHITECTURE 8절에 새로 적은 규칙이 400과 앱 전체 오류를 덮지 못한다는 것(ARC-2)뿐이다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 141파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 2122개 통과, 건너뜀 0, xfail 0 (82.27s). 통합 테스트(testcontainers)도 실제로 돌았다. 경고 1(starlette TestClient의 deprecation) |

`scripts/check.sh --all`은 1:28.86에 끝났다. 2122는 fix-1.md "사람이 정한 뒤의 검증"의 수와 같다.

sub-agent가 실측한 것은 각 상세 절에 적었다. 실측 스크립트는 레포 밖(`/tmp/phase-review-3bb-r4/{cor,sec,arc,beh}/`)에 두었다. 돌연변이는 별도 worktree에서 넣고 지웠다. 레포의 작업 트리는 바꾸지 않았다(`git status` 깨끗함).

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | minor | `app/admin/validation.py:1049`, `app/admin/validation.py:1051`, `app/admin/validation.py:785`, `app/admin/validation.py:920`, `app/admin/validation.py:935` | E3 못 박을 것(Epic 전역, 찾을 수 있는 오류를 모두 모음), `_SceneIds` docstring(:307-308) | `_scene_ids`가 200바이트를 넘는 장면 ID를 "읽지 못한 ID"로 친다. 그래서 다른 행의 "없는 장면" 검사가 모든 벡터 파일에서 꺼지고, 겹친 긴 ID에서는 "벡터가 2개 있습니다"가 따라 나온다(실측) | 긴 ID는 "알지만 잘못된 ID"로 따로 세어 그 ID를 가리키는 행만 견주지 않고, 두 줄 이상이면 `repeated`에 넣는다. `complete`는 건드리지 않는다 | BEH-2, TST-2, 3차 COR-1 |

#### COR-1 상세

- **재현(correctness, behavioral 두 agent의 실측)**:
  - (a) 정상 묶음의 벡터 파일에 `ghost` 행을 더하면 "없는 장면(ghost)" 오류 1개다. 여기에 s1의 ID를 201바이트로 바꾸고 벡터 행도 같은 ID로 바꾼다. 그러면 오류는 scenes.jsonl 1번째 줄의 것 하나만 남고, ghost 오류는 사라진다. ID를 200바이트로 줄여 다시 올려야 ghost 오류가 나온다.
  - (b) s1·s2의 ID를 같은 `"a"*201`로 바꾸고 벡터 행도 같은 ID로 둔다. 그러면 오류가 3개다. 두 줄의 길이 오류에 더해 벡터 파일의 "장면 aaa…의 벡터가 2개 있습니다"가 나온다. 같은 입력에서 ID만 저장할 수 있는 `"s9"`로 겹치게 하면, 오류는 2번째 줄의 "중복" 하나뿐이다.
- **원인**:
  - :1049-1053의 `if`가 길이를 넘는 ID를 `complete=False`로 보내고, `repeated`를 세는 :1054보다 앞에 있다.
  - :785는 그 ID를 None으로 바꿔 "중복" 검사(:786)도 건너뛴다.
  - docstring(:1035-1040)은 "Parquet의 문자열은 짝이 없는 서로게이트를 담지 못한다"는 이유로 읽지 못한 ID를 다룬다. 그런데 긴 ID는 Parquet에 그대로 담기는 문자열이라 이 이유가 맞지 않는다.
- **이번 라운드가 넓혔다**: U+0000·서로게이트 ID는 2차 처분부터 이 모양이었다. `23c68af`(3차 COR-1의 처분)가 같은 처리를 201바이트부터 약 2.7KB까지의 ID로 넓혔다.
- **결과**: 텍스트팀은 ID를 고쳐 다시 올린 뒤에야 다른 오류를 안다. 책이 잘못 저장되는 경로는 없다. 검사가 꺼질 때는 언제나 그 줄의 오류가 함께 남아 적재가 거부된다.
- **고칠 때 볼 것**:
  - 벡터 파일이 원래 ID(s1)를 그대로 쓴 경우가 있다(TST-2의 입력). 이때 ghost가 따라 나오지 않게 하려고 지금의 처리가 생겼다.
  - 긴 ID를 따로 세면 이 경우에 "없는 장면(s1)"이 나온다. 어느 쪽을 따라 나오는 오류로 볼지 정하고, 그 기대를 TST-2의 테스트로 고정한다.

### security

결함 없음.

- SEC-1(JSONL 읽기의 메모리 증폭)은 ADR-051의 범위로 보고 기각했다. 아래 "이 리뷰가 판정하지 않은 것"에 실측값과 함께 남겼다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-2 | minor | `docs/ARCHITECTURE.md:542`, `app/admin/router.py:150`, `app/admin/router.py:207`, `app/core/errors.py:287`, `app/admin/service.py:47` | ARCHITECTURE §8(이번에 더한 ErrorKind·raises 규칙), ADR-052 | §8의 새 규칙이 세 가지를 덮지 못한다. 적재 경로의 400 VALIDATION_ERROR는 ErrorKind도 raises도 아니고 `responses=`로 실린다. 경로 밖의 오류를 등록하는 `document_app_errors`도 §8에 없다. detail 스키마가 service.py에 있다. :287의 오류 문구는 그 관례와 반대로 안내한다 | §8에 400(RequestValidationError + `validation_error_openapi_response()`)과 `document_app_errors`의 두 갈래, detail 스키마를 둘 곳을 한 문장씩 적고 :287의 문구를 맞춘다 | BEH-3, ARC-7 |
| ARC-3 | minor | `docs/ADR.md:64`, `docs/ADR.md:2026`, `docs/ADR.md:2154` | ADR.md 머리말("기존 기록의 상태를 '대체됨'으로 바꾸고"), CLAUDE.md 결정 기록 규칙 | ADR-050이 ADR-047의 `CHECK (dim > 0)`을 `1~16000`으로 바꿨다. 그런데 ADR-047의 상태는 "확정" 그대로이고, ADR-050 본문은 ADR-047을 언급하지 않는다. 같은 커밋에서 ADR-045는 표시를 고쳤다 | ADR-047의 상태를 "일부 대체 (`dim`의 상한은 ADR-050이 대체)"로 바꾸고, ADR-050에 대체 관계를 한 줄 더한다 | 3차 COR-3 |
| ARC-5 | minor | `docs/backlog/epic-3/E3-book-bundle.md:158`, `docs/backlog/epic-3/testcase.md:71` | D-42(기록 문서 밖은 최신 결정만), 1차 ARC-1 | 1차 ARC-1이 "배열로 읽힌다"고 지적한 문구("4.6절의 `paragraphs`와 같은 모양")를 §6에서는 고쳤다. 그런데 E3 T3.3.2와 TC-3.3.10에는 그대로 남았다 | 두 곳을 "`{"paragraphs": [...]}` 객체이며 그 배열이 4.6절의 `paragraphs`와 같다"로 고치거나 §6을 가리키게 한다 | 1차 ARC-1 |
| ARC-1 | minor | `app/core/errors.py:80`, `app/core/gate.py:43`, `app/core/errors.py:75` | ADR-052("상태 코드, code, message를 한곳에 두고") | `_HTTP_ERRORS[401]`이 gate의 `NOT_AUTHENTICATED`와 같은 code·message를 따로 들고 있다(500은 이번에 `INTERNAL_ERROR`로 합쳤다). :75 주석의 "403은 두 가지 … AppError로 던진다"도 낡았다 | `NOT_AUTHENTICATED`를 errors.py로 옮겨 두 곳이 함께 참조하게 하거나 쓰이지 않는 401 행을 지우고, :75 주석을 고친다 | BEH-3 |
| ARC-6 | minor | `docs/AI_CONTRACT.md:44`, `docs/AI_CONTRACT.md:296` | D-17 | "짝이 없는 서로게이트"는 이번에 계약 문서에 처음 들어온 전문 용어다. 그런데 AI_CONTRACT에도 GLOSSARY에도 정의나 풀이가 없다 | GLOSSARY에 정의(U+D800–U+DFFF, 하나만 있으면 UTF-8로 나타낼 수 없음)를 더하고, AI_CONTRACT 2절에서 한 줄로 풀어 쓴다(예: JSON의 `\ud800`) | |

#### ARC-2 상세

- **400**: file 필드가 없을 때 경로는 `RequestValidationError`를 던지고(`router.py:207`), 문서에는 `responses={400: validation_error_openapi_response()}`로 싣는다(:150). §8을 그대로 따라 이 400을 ErrorKind와 raises로 옮기면 어떻게 될까. `responses`의 400과 겹쳐 `_add_documented_errors`가 RuntimeError를 내고, `/api/openapi.json`이 깨진다(correctness 확인). `VALIDATION_ERROR` 문자열은 errors.py에 따로 네 번 적혀 있다(79·106·196·396).
- **앱 전체 오류**: ORIGIN_MISMATCH와 INTERNAL_ERROR는 `document_app_errors`로 등록한다. 이 길은 ADR-052와 errors.py의 docstring에만 있고 §8에는 없다.
- **detail 스키마의 자리(architecture ARC-7을 합침)**: `BUNDLE_INVALID`의 `BundleInvalidDetail` JSON Schema를 service.py에 손으로 쓴 dict로 두었다(:47-67). §8의 파일 역할 표는 응답의 형식을 schemas.py에 둔다. 그런데 새 규칙은 ErrorKind를 오류를 내는 곳에 둔다. 두 규칙이 부딪히는 자리를 §8이 정하지 않았다.
- **지금의 문서와 응답은 맞다**(behavioral 실측). 그래서 결과는 다음 Epic(E4·E5)이 §8을 근거로 경로를 더할 때 생긴다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-4 | minor | `tests/admin/test_validation.py:1089`, `tests/admin/test_validation.py:1147` | TC-3.3.14("reason에 받은 값 대신 글자의 위치와 코드 포인트") | 11개 케이스 가운데 코드 포인트를 보는 것은 4개다. 위치와 "받은 값이 없음"을 보는 케이스는 없다. 그래서 reason에 값 자체를 넣거나 위치를 뺀 구현이 초록이다(실측, 340개 통과) | 모든 케이스에 "넣은 값이 reason에 없음"과 "n번째 글자(U+XXXX)" 단언을 더한다 | |
| TST-2 | minor | `tests/admin/test_validation.py:1181`, `app/admin/validation.py:1051` | TC-3.3.4(200바이트 행), fix-3.md COR-1의 "벡터 파일의 오류가 따라 나오지 않는다" | 200바이트 테스트가 벡터의 ID도 같은 긴 ID로 바꾼다. 그래서 `_scene_ids`의 길이 검사를 지우거나 글자 수로 바꿔도 292개가 초록이다. 지운 코드에 벡터는 s1으로 둔 묶음을 넣으면 오류가 1개에서 3개가 됐다(실측) | 벡터 파일은 s1 그대로 두고 장면 ID만 201바이트로 바꾼 케이스를 더한다. 기대는 COR-1을 고치며 정한 것으로 둔다 | COR-1 |
| TST-3 | minor | `tests/adapters/test_bundle.py:563`, `app/adapters/bundle.py:186` | AI_CONTRACT §2·§5(`/`가 든 이름은 그 파일의 오류), ADR-050, TC-3.2.13 | TC-3.2.13 테스트가 `files.scenes`만 바꾼다. 그래서 `/` 검사를 JSONL에만 거는 구현에서도 241개가 초록이다(실측) | 같은 매개변수화에 벡터 파일 케이스(`data/x.parquet`)를 더해, 그 파일의 오류 하나, 열지 않음, 나머지는 읽음을 단언한다 | 3차 BEH-3 |
| TST-1 | minor | `tests/adapters/test_bundle.py:1135`, `tests/adapters/test_bundle.py:1172`, `tests/adapters/test_bundle.py:1197`, `app/adapters/bundle.py:218` | DEVELOPMENT.md 4.4, 3차 TST-1, 1차 SEC-4 | 세는 이름 클래스는 객체 프로토콜을 거치는 이차 구현만 잡는다. `_missing_reason`을 fnmatch·re로 모든 항목에 돌리는 구현은 71개가 초록이다. 항목 4,000개에서 3.3s·8.2s가 걸렸다(원래 0.013s, 실측) | 이름 대신 `_Entries.by_name`을 훑는 횟수(`__iter__`·`keys`)를 세어, 없는 이름 하나에 한 번 넘게 훑지 않는지 단언한다 | 3차 TST-1 |
| TST-7 | minor | `app/core/errors.py:298` | ADR-052(겹침을 조용히 덮지 않음) | 겹침을 막는 장치 셋 가운데 components 이름 충돌 검사만 테스트가 없다. 두 줄을 지워도 495개가 초록이다(실측) | 같은 이름의 다른 스키마를 만드는 시험 앱(예: code `VALIDATION_ERROR`를 raises로 실음)에서 RuntimeError를 단언한다 | |
| TST-6 | minor | `tests/support/openapi.py:96`, `tests/support/openapi.py:139`, `tests/support/test_openapi.py:89` | DEVELOPMENT.md 4.4, 도우미 자신의 docstring | 대조 도우미가 `type` 없는 스키마의 properties·required를 말없이 건너뛴다. 도우미 테스트는 이 갈래, 문서에 없는 상태, None 값의 고장을 잡지 못한다(실측). 지금의 문서에는 모두 type이 있어 가짜 초록은 아직 없다 | `type` 없이 properties가 있으면 예외를 내고, 세 갈래의 자기 테스트를 더한다 | |
| TST-8 | minor | `tests/books/test_repository.py:323`, `app/books/models.py:95` | 1차 ARC-1의 처분 | pyright는 `Mapped[list[...]]`를 거부하지만 `Mapped[Any]`는 0 errors로 통과시킨다. 그래서 타입을 Any로 풀어 버리는 가짜를 걸러 내지 못한다(실측) | 테스트에 `typing.assert_type(chapter.content, dict[str, Any])`를 더한다 | |
| TST-5 | minor | `tests/core/test_errors.py:502`, `tests/core/test_errors.py:556`, `tests/core/test_errors.py:618`, `tests/core/test_errors.py:638`, `tests/core/test_errors.py:652` | DEVELOPMENT.md 4.1 | ADR-052 장치의 단위 테스트 8개가 구현 커밋 `e03a561`에 들어 있다. code 중복 제거, 겹친 응답, 같은 code 충돌, 두 번째 고치기의 422 좁히기는 이 8개만 지킨다. "새 이름을 import하므로 수집 실패"는 4.1의 예외가 아니다 | 되돌리지 않는다. 새 이름을 쓰는 장치 테스트는 별도 파일로 RED에 넣는다는 것을 처분 기록에 남긴다 | |

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `docs/AI_CONTRACT.md:37`, `docs/AI_CONTRACT.md:38`, `docs/AI_CONTRACT.md:44`, `docs/AI_CONTRACT.md:294`, `docs/AI_CONTRACT.md:296` | AI_CONTRACT §2 ↔ §5·ADR-050 | §2의 새 규칙 세 줄은 묶음 전체에 거는 말로 읽힌다(모든 문자열 값, zip 안의 모든 파일, 최상위). 그런데 §5·ADR-050과 코드가 보는 것은 저장하는 문자열, 그리고 manifest.json과 거기 적힌 파일뿐이다(실측: `created_at`·규격 밖 필드의 NUL, manifest에 없는 bzip2 파일은 200) | 사람이 정한다. §2를 §5의 범위("저장하는 문자열 값", "manifest.json과 거기에 적힌 파일")로 좁히거나, 넓은 범위가 의도라면 코드를 넓힌다 | 2차 BEH-1 |
| BEH-4 | minor | `phases/3-book-bundle/review/fix-1.md:129`, `phases/3-book-bundle/review/fix-3.md:134` | 없음(처분 기록의 선언과 실제 커밋) | fix-1.md의 "바뀐 기존 테스트 셋"에 `e03a561`이 바꾼 `tests/books/test_models.py`의 본문 픽스처(배열 → 객체)가 없다. fix-3.md의 "둘"에도 `1b38632`가 바꾼 `ck_embedding_models_dim_positive` → `dim_range` 단언이 없다. 둘 다 약화는 아니다 | 두 기록의 목록에 한 줄씩 더한다 | |

- BEH-2(긴 장면 ID가 다른 오류를 가림)는 COR-1로 합쳤다.
- BEH-3(400과 401이 §8 규칙 밖)은 ARC-2와 ARC-1로 합쳤다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 200바이트를 넘는 장면 ID가 다른 장면의 "없는 장면" 오류를 가리고, 겹치면 따라 나오는 오류를 만듦 | COR-1 (+TST-2) | `_scene_ids`에 집합 하나와 :1049-1055의 조건, :785의 순서. 테스트 둘(TST-2의 입력, 겹친 긴 ID) |
| 2 | TC-3.3.14의 reason 내용(값 대신 위치와 코드 포인트)이 단언되지 않음 | TST-4 | 기존 매개변수화에 단언 두 줄 |
| 3 | `/` 든 이름의 테스트가 벡터 파일을 보지 않음 | TST-3 | 매개변수 하나 |
| 4 | §8의 새 규칙이 400·앱 전체 오류·detail 스키마의 자리를 덮지 못함 | ARC-2 | §8 몇 문장과 errors.py:287의 문구 한 줄 |
| 5 | ADR-047의 상태가 ADR-050의 대체를 표시하지 않음 | ARC-3 | ADR 색인 한 칸과 본문 한 줄 |
| 6 | 챕터 본문의 모양 문구가 E3·testcase에 옛 채로 남음 | ARC-5 | 문서 두 줄 |
| 7 | `_HTTP_ERRORS[401]`이 NOT_AUTHENTICATED와 이중, 낡은 주석 | ARC-1 | 몇 줄 |
| 8 | 계산량 테스트가 C 수준의 이차 구현을 놓침 | TST-1 | 세는 Mapping 감싸개와 단언 |
| 9 | components 충돌 검사·대조 도우미·content 타입의 테스트 빈 곳 | TST-7, TST-6, TST-8 | 시험 앱 하나, 도우미 예외와 자기 테스트 셋, `assert_type` 한 줄 |
| 10 | "짝이 없는 서로게이트"가 정의되지 않음 | ARC-6 | GLOSSARY 한 행과 AI_CONTRACT 한 줄 |
| 11 | AI_CONTRACT 2절 문구가 5절·코드보다 넓음 | BEH-1 | 사람이 정한 뒤 문구 세 줄 또는 코드 |
| 12 | 처분 기록의 목록 누락, 장치 단위 테스트의 TDD 순서 | BEH-4, TST-5 | 기록만 |

## 이전 라운드 대조

3차 결함 11건과, 앞 라운드에서 사람 판단을 기다리던 5건을 코드와 실행으로 대조했다.

| 항목 | 처분 | 4차 판정 | 근거 |
|---|---|---|---|
| 3차 COR-2 | 고쳤다 | **닫힘** | s2의 벡터를 빼고 s1의 ID를 다섯 가지로 바꿨다(`"s1\0"`(벡터도 같은 ID), `"s1\ud800"`, `7`, 201바이트, 목록인 줄). 다섯 경우 모두 "장면 s2의 벡터가 없습니다"가 남았다(correctness 실측). 판정 조건을 되돌리는 돌연변이 둘이 각각 실패한다(test-coverage) |
| 3차 COR-4 | 고쳤다 | **닫힘** | 다섯 필드에 NUL과 짝 없는 `\ud800`·`\udc00`·`\ud83d`를 넣었다. traceback 없이 위치와 코드 포인트가 모였고, exit 2였으며, 출력 폴더는 만들지 않았다. 짝이 맞는 이모지는 통과했다(correctness 실측) |
| 3차 COR-1 | 사람이 A안 → 200바이트 상한 | **다르게 터짐** | 500은 닫혔다. testcontainers DB에 압축되지 않는 200바이트 ID 둘을 저장했다(`octet_length` 200). 그러나 새 상한이 긴 ID를 "읽지 못한 ID"로 다뤄 다른 오류를 가린다 → 이번 COR-1 |
| 3차 COR-3 | 사람이 A안 → CHECK `1~16000` | **닫힘** | 실제 DB에서 dim 16000 모델을 등록하고 16000차원 벡터를 저장했다(`vector_dims` 16000). 16001은 거부됐다. 모델과 리비전의 이름·식이 같다. 커밋된 마이그레이션을 고친 것은 대화형 세션에서 사람이 정한 것이고, 리비전은 main에 없다. 이를 막는 규칙은 review-fix 스킬(무인 처분)에만 있다. ADR-047의 표시만 남았다 → 이번 ARC-3 |
| 3차 SEC-3 | 고쳤다 | **닫힘** | 레포의 `.dockerignore`로 빌드 맥락을 탐침했다. `samples/` 아래 파일은 빠졌다(security 실측). TC-0.5.2 매개변수에도 있다 |
| 3차 SEC-1·SEC-2, 1차 SEC-2, 2차 SEC-2 | 사람이 C안 → ADR-051 | **닫힘**(받아들인 위험) | 코드는 바뀌지 않았다. ADR-051의 진술을 확인했다. "관리자만 부를 수 있다"는 출처 확인 → 관문 → 본문 순서로 확인했다(40MB 본문을 쿠키 없이 보내면 본문을 읽지 않고 401). "커밋되지 않는다"는 커밋이 경로가 끝난 뒤 한 번뿐인 것으로 확인했다(security). 같은 계열의 다섯 번째 경로가 나왔다 → 기각한 SEC-1 |
| 3차 ARC-2 | 고쳤다 | **닫힘** | ARCHITECTURE.md:415의 이름표가 `**임베딩 모델의 허용 목록:**`이다 |
| 3차 TST-1 | 고쳤다 | **미해결**(좁아짐) | fix-3.md의 M1~M4는 이제 잡힌다. fnmatch·re 이차 구현은 초록이다 → 이번 TST-1 |
| 3차 TST-2 | 고쳤다 | **닫힘** | 문턱 `abs ≤ 7.0e-46 → 0`은 아직 초록이다. 하지만 남는 500 구간이 (7.0e-46, 2^-150), 폭 약 6.5e-49라 실용상 의미가 없다(test-coverage) |
| 3차 BEH-3 | 사람이 A안 → `/` 든 이름은 그 파일의 오류 | **닫힘** | `data/scenes.jsonl`, `data/sentences.jsonl`, `v/…parquet`이 각각 그 파일의 오류 하나이고, 나머지는 읽힌다. 경로에서도 422다(behavioral 실측). 벡터 파일 쪽 테스트가 없다 → 이번 TST-3 |
| 1차 ARC-1 | 사람이 A안 → 객체로 확정 | **다르게 터짐**(경미) | 모델(`models.py:95`), §6, 포트, `_chapter_content`가 모두 객체로 맞는다. 같은 모호한 문구가 E3·testcase에 남았다 → 이번 ARC-5. pyright 테스트가 `Mapped[Any]`를 놓친다 → 이번 TST-8 |
| 1차 ARC-2 | 사람이 C안 → ADR-052 | **닫힘** | 실제 문서 내용: 적재 경로는 400·401·403(AdminOnly·NotAllowed·OriginMismatch의 anyOf)·413·422(BundleInvalidDetail: file·reason 필수, line_no 선택)·500이다. `/api/me`는 401·403·500, logout은 403 ORIGIN_MISMATCH·500, 나머지는 500만 있다. HTTPValidationError·404·405는 없다. 실제 응답 22건이 모두 문서 스키마에 맞았다(behavioral). 출처를 하나씩 뺀 돌연변이 14가지가 모두 실패한다(test-coverage). §8 규칙의 빈 곳 → 이번 ARC-2 |
| 2차 BEH-1 | 사람이 A안 → AI_CONTRACT 2·5절 | **다르게 터짐**(경미) | 두 규칙이 2절과 5절에 들어갔고 경위는 ADR-050에 있다. 그러나 2절의 문구가 5절과 코드보다 넓다 → 이번 BEH-1 |

처분 기록(fix-1.md·fix-2.md·fix-3.md)의 선언과 실제를 대조했다.

- **일치한다**:
  - RED 커밋이 구현보다 먼저다. 각 RED 트리에서 다시 돌린 결과는 이렇다.
    - `4abc929` → `f925d69`: 14개 실패
    - `1b38632` → `23c68af`: 새 테스트 7개 실패, 200바이트를 받는 테스트는 처음부터 초록
    - `704e9a4` → `e03a561`: 20개 실패, pyright 오류 2
  - "2122 passed"는 orchestrator의 실측과 같다.
  - 커밋 해시가 처분 기록과 일치한다.
  - 바뀐 기존 테스트는 모두 약화가 아니다(test-coverage, behavioral).
    - 422 단언은 "있으면 BUNDLE_INVALID뿐"으로 좁혔다. 422 좁히기를 끄면 실패한다.
    - health·로그인의 응답 집합에 500을 더했다. 400이 없다는 뜻은 그대로다.
    - `../`를 읽지 않음으로 바꿨다. `file_calls == []`는 그대로다.
  - fix-1.md의 돌연변이 수(의존성의 의존성 3, 메서드 조건 8, 422 좁히기 1, 덮어쓰기 1)는 test-coverage의 재현과 같다. 중복 제거만 2와 1로 다르다(돌연변이의 모양 차이).
- **스스로 적었지만 규칙과 부딪힌다**: 장치 단위 테스트를 구현 커밋에 넣은 이유 → 이번 TST-5
- **목록에서 빠졌다**: 바뀐 기존 테스트 두 개 → 이번 BEH-4

## 잘 된 것 (재검증 불필요)

- **관문·출처 확인의 리팩터링은 동작을 바꾸지 않았다(실측)**:
  - main과 `3bbe291`의 리터럴(401 NOT_AUTHENTICATED, 403 NOT_ALLOWED·ADMIN_ONLY·ORIGIN_MISMATCH, 413, 422, 500)과 ErrorKind의 값이 글자 하나까지 같고, detail 유무도 그대로다.
  - 판정 순서(쿠키 → 로그인 상태 → 허용 목록 → 허용 시각 → 역할)가 같다.
  - 바뀌지 않은 `tests/core/test_gate.py`·`test_origin.py`가 그대로 통과한다.
  - 미들웨어와 문서가 같은 `checks_origin`을 쓴다.
- **ADR-052 장치가 경로 구성의 변형에서 맞게 모은다(correctness 실측)**: 아래 경우 모두 맞게 모였다.
  - `raises`를 `@router.post`의 위·아래나 등록 뒤에 붙인 경우
  - 라우터 수준 `dependencies`, `include_router(dependencies=...)`, 의존성의 의존성, 같은 의존성의 반복
  - `api_route(GET, POST)`(POST에만 ORIGIN_MISMATCH가 실림), HEAD 경로, include_in_schema=False
  - `create_app()`을 두 번 부르고 `openapi()`를 두 번 부른 경우: 같은 문서가 나오고 앱끼리 상태가 섞이지 않는다
- **새 거부 조건이 계약과 맞는다(behavioral 실측)**:
  - TC-3.2.12: bzip2·LZMA·Zstandard는 열지 않고 오류 하나다.
  - TC-3.2.13: 합격 기준대로다.
  - TC-3.3.14: 11개 필드가 각각 오류 하나다.
  - TC-3.3.4의 200바이트 두 줄: 이모지 200·201바이트도 경계가 같다.
  - TC-3.1.5: 0·16001은 거부되고 1·16000은 등록된다.
  - TC-3.5.14: 시험용 관문 경로까지 기준대로다.
- **본문이 새지 않는다**: 긴 장면 ID의 reason에는 바이트 수만, NUL·서로게이트에는 위치와 코드 포인트만 실린다. 로그에는 수만 남는다. OpenAPI 문서의 description과 스키마에 본문·DB 주소·비밀값이 없다(security).
- **`/` 든 이름의 변형**(security 실측, 감사 훅):
  - `../../etc/passwd`, `/etc/passwd`, `./s.jsonl`은 거부된다.
  - `..`·백슬래시·빈 이름은 zip 안의 dict 열쇠로만 쓰인다.
  - 읽는 동안 디스크를 열거나 쓰지 않는다.
- **의존 방향과 검사 후퇴**:
  - service가 직접 import하는 것은 validation·core.errors·core.ports뿐이다. import해도 sqlalchemy·app.books·app.adapters가 로드되지 않는다.
  - `app/core/`는 기능 폴더를 import하지 않는다.
  - pyproject의 검사 설정이 그대로이고, 새 `type: ignore`·`noqa`가 없다.
  - `tests/test_main_openapi.py`와 `tests/support/openapi.py`의 자리가 4.2절에 맞다.
- **ADR-052의 출처를 하나씩 뺀 돌연변이 14가지가 모두 실패한다(test-coverage)**: 경로 함수의 raises, 의존성, 의존성의 의존성, 앱 전체 오류의 필터, 메서드 대소문자, 메서드 조건, detail required, 여분 속성, 겹친 응답, 같은 code 충돌, 422 좁히기, 중복 제거 등이다.
- **기본 실행에서 빠지는 테스트가 없다**: skip·xfail이 0건이고, 통합 테스트는 실제 PostgreSQL·pgvector에서 돈다.

## 이 리뷰가 판정하지 않은 것

- **범위 밖(`testcase.md` "이 Epic에서 판정하지 않는 것")**:
  - 음악 묶음 적재(E5), 적재된 책의 조회(E4)
  - `mentioned_tracks`의 실재, 캡션과 장면 분할의 품질
  - reason의 문구, 목록 안의 순서
  - Parquet의 여분 열, manifest에 적히지 않은 여분 파일, 빈 제목과 빈 캡션
  - 장편 적재의 시간과 메모리, 프론트엔드
  - 삭제·모델·dry_run API가 없는 것
- **PR을 합친 뒤에 볼 것**: TC-3.6.6(manual)과 TC-3.6.7(measure)은 운영에서 사람이 확인한다. 이 phase에는 `MANUAL.md`가 없다.
- **ADR-051로 받아들인 메모리 위험**: 1차 SEC-2, 2차 SEC-2, 3차 SEC-1·SEC-2의 네 경로는 다시 세지 않았다.
- **결함으로 올리지 않은 관찰**:
  - 문서 생성이 RuntimeError로 깨지는 조합은 두 가지다. 하나는 경로가 `responses`로 적은 상태를 관문이 raises로도 내는 경우이고, 다른 하나는 400 ErrorKind를 raises로 적는 경우다. 둘 다 설계대로 조용히 덮지 않는 실패다. 지금의 경로에는 없고, 생기면 `tests/test_main_openapi.py`가 잡는다(correctness). 두 번째 조합이 생기는 원인은 ARC-2에 적었다.
  - main.py의 문서 필터만 `m != "GET"`으로 바꾸면 초록이다. 지금은 HEAD·OPTIONS 경로가 없어 문서가 같기 때문이다. 그런 경로가 생기면 모든 operation을 도는 테스트가 잡는다(test-coverage).
  - 리비전 `e4251c1bcbc8`을 이미 적용한 로컬 개발 DB에는 옛 CHECK가 남는다. fix-3.md가 스스로 적었고, 운영에는 아직 없다.
  - 백슬래시가 든 이름은 폴더로 보지 않는다. ADR-050이 폴더 이름의 거부는 보안 목적이 아니라고 적었으므로 보안 영향은 없다.
- **기각한 sub-agent 지적 5건** (근거 불일치 1 · 범위 밖 1 · 중복 3)
  - SEC-1(범위 밖, ADR-051): JSONL 읽기의 메모리 증폭이다.
    - security 실측(102KB zip, 기본 상한, 적재 경로 끝까지):
      - 100MB가 `\n`뿐인 sentences.jsonl은 RSS +874MB였다.
      - ASCII 100MB 끝에 BMP 밖 글자 하나를 넣으면 +1,002MB였다.
      - 정직한 100MB 한 줄은 +390MB였다.
    - 원인은 `app/adapters/bundle.py:227`·`:264`의 파일 전체 디코딩과 `split("\n")`이다. step4부터 있던 코드다.
    - 기각한 이유: ADR-051의 결정은 색인 기준으로 "묶음이 푼 크기의 상한 안에서 메모리를 크게 쓰는 경로"를 받아들인 위험으로 둔다. 근거에도 "리뷰할 때마다 새 경로가 나왔으므로 경로마다 막는 A안은 언제 끝날지 정할 수 없다"고 적었다.
    - 다만 ADR-051의 맥락 절은 네 경로만 나열한다. 사람이 이 경로를 그 목록에 더할지 정하면 된다.
  - ARC-4(근거 불일치): 1차 ARC-1(챕터 본문을 객체로 확정)을 ADR에 기록하지 않은 것이 결정 기록 규칙 위반이라는 지적이다. ADR-012가 정한 것은 "문단과 문장으로 묶은 JSON 하나"까지이고, 최상위 모양은 그 안의 세부다. 값은 처음부터 객체였고 step 2·6의 지시도 객체였다. fix-1.md는 CLAUDE.md의 "사소한 변경은 기록하지 않는다"를 근거로 기록하지 않은 이유를 적었다. 규칙 위반으로 단정할 근거가 없다. 기록을 원하면 사람이 ADR을 더하면 된다.
  - BEH-2 → COR-1(중복)
  - BEH-3 → ARC-2, ARC-1(중복)
  - ARC-7(detail 스키마가 service.py에 있음) → ARC-2(중복)

<!-- verdict: critical=0 major=0 minor=16 -->
