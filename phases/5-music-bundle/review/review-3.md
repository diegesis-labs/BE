# Epic 5 코드 리뷰 — 3차

대상 `feat-5-music-bundle` · `main...HEAD` (109파일, +25808/-1096, 그 가운데 `app/` 19파일 +4142/-876) · 커밋 `abe0184..c4fcaa3`
2차 리뷰 뒤의 커밋은 `c8fad10`(RED) · `81ac48f`(fix) · `03c139c`(docs) · `9b51ada`(fix-2.md) · `b8903e6`(RED) · `6a51de0`(fix) · `1d9590c`(docs) · `c4fcaa3`(처분 기록)이며, 19파일 +257/-34이다.
리뷰 일시 2026-12-06 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-5/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-054, ADR-060~066) · `docs/API.md` 4.9·4.12절 · `docs/CONFIGURATION.md` 3.5절 · `docs/INFRA.md` 3.3·3.6절 · `phases/5-music-bundle/step*.md` · `phases/5-music-bundle/review/review-1.md`, `fix-1.md`, `review-2.md`, `fix-2.md`

diff가 1,000줄을 넘고 서명된 주소, zip 묶음 적재, SQL, `app/core/ports.py`, `app/main.py`, `pyproject.toml`을 모두 건드린다. 그래서 1·2차와 같이 다섯 차원 모두 opus로 돌렸다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 0 | 3 | ✅ |
| behavioral | 0 | 0 | 1 | ✅ |
| **합계** | **0** | **0** | **6** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: 가능하다. critical과 major가 없고, 2차 뒤에 바뀐 코드 넷은 모두 맞게 동작한다. minor 6건은 처분으로 닫는다. 그 가운데 BEH-1과 ARC-1은 2차 BEH-3에서 사람이 고른 결정에 딸린 것이다. 그래서 문장을 어디까지 좁힐지, 결정을 ADR에 남길지는 사람이 정해야 할 수 있다.

## 실측

orchestrator가 `scripts/check.sh --all`로 직접 돌렸다(121초).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 200파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3508개 통과, 건너뜀 0, xfail 0 (112.68s). 경고 1개(starlette의 httpx DeprecationWarning). testcontainers로 띄운 실제 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

2차의 3501개에서 2차 처분이 7개를 더해 3508개가 됐다. 1차 BEH-3의 처분은 기존 테스트 둘의 기대를 바꿨고 개수는 늘리지 않았다. sub-agent가 따로 실측한 것은 각 결함의 근거에 적었다. 틀린 구현을 넣어 보는 실험은 모두 `/tmp/claude-phase-review-5-music-bundle-r3/` 아래의 복사본에서 했고, 원본 레포는 바꾸지 않았다.

## 결함

### correctness

결함 없음.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `docs/ADR.md:2794`, `docs/CONFIGURATION.md:117`, `app/adapters/storage.py:285-291` | D-42, CLAUDE.md "결정을 기록하는 규칙" | 2차 BEH-3에서 사람이 두 후보 가운데 고른 기술 결정이 어느 기록 문서에도 없다. 후보는 A(형식이 틀린 `R2_ACCOUNT_ID`여도 서버가 뜸)와 B(시작을 막음)였다. 이유와 대안은 `fix-2.md`에만 있다 | ADR-064의 근거에 한 줄을 더한다. 형식이 틀린 계정 ID도 빈 값과 같이 다룬다는 것, B를 고르지 않은 이유, 2026-12-06에 사용자가 정했다는 것이다. ADR-065에 2차 BEH-2의 경위를 남긴 것과 같은 방식이다 | BEH-1 |
| ARC-2 | minor | `README.md:54`, `docs/CONFIGURATION.md:107`, `docs/INFRA.md:96`, `docs/ARCHITECTURE.md:512` | D-20 | "로컬에서 띄운 서버도 운영과 같은 버킷을 읽는다"는 같은 사실을, 최신 결정만 담는 문서 네 곳이 따로 적는다 | 버킷의 사실은 INFRA 3.3절 한 곳에 둔다. 나머지 셋은 그 문장을 빼고 INFRA 3.3절이나 ADR-064로 링크한다 | — |

#### ARC-1 상세

- **어긋나는 곳**:
  - ADR-064의 "값이 비어 있을 때" 후보 비교와 결정(ADR.md:2780-2794)이 다루는 것은 값이 **비어 있을 때**뿐이다.
  - 형식이 틀린 값은 1차 COR-3의 처분이 처음 `UnusableObjectStorage`로 다뤘다.
  - 2차 BEH-3에서 `fix-2.md`가 이것을 A와 B로 사람에게 넘겼다. 그리고 "연장으로 보면 경위를 ADR-064에 한 줄 남긴다"고 적었다.
  - 사용자가 A를 골랐지만, 커밋 `1d9590c`는 CONFIGURATION 3.5절에 최신 규칙 한 문장만 더했다.
- **같은 계열의 전례는 반대쪽이다**: 둘 다 서버가 시작하지 않는다.
  - `FRONTEND_URL`의 형식 검사(ADR-027)
  - 같은 3.5절의 `AUDIO_URL_TTL_SECONDS` 범위(E5 S5.2)
  - 그래서 A는 그냥 따라 하는 기본값이 아니라 고른 결정이다.
- **추정**: 사용자가 "ADR-064의 연장이 아니라 사소한 변경"으로 보고 기록하지 않기로 따로 정했을 수 있다. 그런 기록은 찾지 못했다. 처분 세션이 확인해, 그렇게 정했다면 기각한다.

#### ARC-2 상세

- 네 곳 모두 이 phase에서 들어왔다.
  - README:54는 "로컬에서 음원 기능 쓰기" 절의 첫 문단이다.
  - CONFIGURATION:107은 3.5절의 머리 문장이다.
  - INFRA:96은 3.3절 표의 "버킷" 행이다.
  - ARCHITECTURE:512는 8절 포트 표의 `ObjectStorage` 행이다.
- 1차 ARC-2와 2차 ARC-1은 같은 README 절에서 CONFIGURATION의 값 목록과 키 형식을 다시 적은 줄만 집었다. 그래서 이 줄이 남았다.
- ADR-064의 재검토 조건에 따라 개발용 버킷을 두게 되면 네 문서를 함께 고쳐야 한다.
- architecture 리뷰어는 세 곳을 들었고, orchestrator가 ARCHITECTURE:512를 더 찾았다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/admin/test_validation.py:922`, `app/admin/validation_common.py:617-619` | 없음 (`spec_read_errors` docstring, `fix-2.md` BEH-1 처분) | 같은 이름을 규격 안 JSONL 키, `files.embeddings`, 규격 밖 키가 함께 가리키는 경우를 아무 테스트도 보지 않는다(그 파일은 벡터로는 읽힌다). 그래서 이 경우의 422를 500으로 바꾸는 그럴듯한 변형 둘이 초록이다 | 책의 `files.scenes`(음악은 `files.segments`)와 규격 밖 키가 함께 자기 벡터 파일을 가리키는 묶음을 만든다. 그 파일의 읽기 오류로 422인지 단언한다. 단위 테스트 하나와 실제 어댑터를 지나는 경로 테스트 하나를 둔다 | 2차 BEH-1 |
| TST-2 | minor | `tests/music/test_repository_inspector.py:840-843`, `tests/music/test_repository_inspector.py:792-794`, `app/music/repository.py:256-260` | API §4.12, E5 S5.5 (1차 BEH-3 처분) | 담을 수 없는 `offset`의 두 테스트가 `query=None`과 `query="track"`만 쓴다. `"track"`은 세 곡 모두에 맞는다. 그래서 그 가지에서 찾을 말 없이 곡 전체를 세는 변형이 초록이다 | `offset` 루프에 일부 곡에만 맞는 찾을 말(예: `"quiet"`, 1곡)의 경우를 더한다. 그리고 `total_count=1`을 단언한다 | 1차 BEH-3 |
| TST-3 | minor | `app/adapters/storage.py:101-110`, `tests/adapters/test_storage.py:563` | 없음 (`fix-2.md` TST-2 상세, `storage.py:102`의 주석) | 2차 처분이 나눈 `BotoCoreError` 가지와 `except`의 순서를 지나는 테스트가 없다. 순서를 거꾸로 하거나, 가지를 합치거나 지우는 변형 넷이 모두 초록이다 | `boto3.session.Session.client`가 `InvalidRegionError`를 던지게 바꾼다. 그리고 이유에 `InvalidRegionError`가 있고 `R2_ACCOUNT_ID`가 없는지, 결과가 `UnusableObjectStorage`인지 단언한다 | 2차 BEH-3 |

#### TST-1 상세

- **근거(실측)**: test coverage 리뷰어가 복사본에 두 변형을 넣었다.
  - ① `in_spec`에 벡터 이름을 다시 합치고 `ignored = outside - (in_spec - bundle.vector_files.keys())`로 바꿨다.
  - ② `ignored = (outside - in_spec - unread_vectors) | (in_spec_vectors & bundle.vector_files.keys())`로 바꿨다. 읽힌 벡터 이름은 늘 빼는 꼴이다.
  - 두 변형 모두 전체 스위트가 초록이었다.
- **실제 어댑터로 본 경로**: 리뷰어가 `ZipBundleReader`를 지나는 스크래치 경로 테스트로 세 경우를 봤다.
  - 책 묶음의 `files.scenes`가 자기 벡터 파일을 가리킴
  - 위에 `files.tracks`까지 같은 이름을 가리킴
  - 음악 묶음의 `files.segments`가 자기 벡터 파일을 가리킴
  - 지금의 코드에서는 셋 다 422("UTF-8로 읽을 수 없는 바이트")다.
  - 변형을 넣으면 검증이 오류를 내지 않는데 책이나 곡이 `None`이 된다. 그래서 service의 `RuntimeError`로 500이 된다.
- **가드가 보는 것**: `test_read_errors_keep_the_book_files_even_if_a_key_outside_the_spec_names_them_too`는 규격 안 JSONL 파일이 없는 경우와 벡터 파일을 읽지 못한 경우만 본다.
- **심각도**: 지금의 코드는 맞다. correctness·security·behavioral이 이 집합 연산을 따로 확인했다. 어느 TC가 요구한 것을 보장하지 못하는 가짜 초록도 아니다. 그래서 minor로 둔다.

#### TST-2 상세

- **근거(실측)**: 담을 수 없는 `offset`의 가지에 변형을 넣었다. `_matching_tracks`를 거치지 않고 `select(func.count()).select_from(TrackModel)`로 세는 꼴이다.
  - inspector와 tracks의 service·router·통합 테스트 151개가 초록이었다.
  - `query="quiet"`, `offset=2**63`이면 지금의 코드는 `total_count=1`이고 변형은 3이다.
- orchestrator가 두 테스트의 인자를 직접 확인했다. 793행은 `query=None`, 842행은 `query="track"`이고, 정상 묶음의 곡 ID는 셋 모두 `track_`로 시작한다.

#### TST-3 상세

- **근거(실측)**: 아래 네 변형 모두 테스트 92개가 초록이었다. 돌린 것은 `tests/adapters/test_storage.py`, `tests/core/test_storage.py`, 음악·곡 통합 테스트, `tests/test_main.py`다.
  - `except`의 순서를 거꾸로 함
  - 두 가지를 `R2_ACCOUNT_ID` 문구로 합침
  - `BotoCoreError` 가지에도 `R2_ACCOUNT_ID`를 넣음
  - `BotoCoreError` 가지를 지움
- **왜 테스트가 못 잡는가**: 테스트의 입력은 모두 boto3가 순수한 `ValueError`를 내는 계정 ID다. `test_storage.py`의 `BotoCoreError`는 목록 요청의 실패에만 쓰인다(394행).
- **영향(추정)**: 리전이 상수이고 접속 주소를 명시하므로, 설정값으로는 이 가지에 닿지 않는다. 틀려도 설정과 상관없는 실패에서 로그 문구가 틀리거나 예외가 새는 정도다. 그런 실패의 예는 `InvalidRegionError`, `UnknownEndpointError`, 망가진 설치의 `DataNotFoundError`다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `docs/CONFIGURATION.md:117`, `app/adapters/storage.py:101-110`, `app/adapters/storage.py:204-207`, `app/adapters/storage.py:328-336`, `app/core/errors.py:517` | CONFIGURATION §3.5 (2차 BEH-3 처분) | 문서는 "`R2_ACCOUNT_ID`가 접속 주소로 쓸 수 없는 값"이면 비었을 때와 같고 로그에 이름만 남는다고 적는다. 코드가 그렇게 하는 것은 클라이언트를 만들 때 `ValueError`가 나는 값뿐이다. `a:80`은 로그에 값이 남고, `a/b`나 전체 주소를 넣은 값은 다른 호스트로 서명돼 곡 조회가 200이다 | 사람이 고른다. (A) 문장을 실제 범위로 좁힌다. 예: "호스트 이름에 쓸 수 없는 글자가 들었거나 너무 길어 클라이언트를 만들 수 없는 값". (B) `object_storage_from_settings`가 계정 ID를 호스트 이름 한 마디로 검사하고, 어긋나면 `UnusableObjectStorage`를 돌려준다 | ARC-1, TST-3 |

#### BEH-1 상세

- **근거(실측)**: behavioral 리뷰어가 계정 ID 25가지를 넣어 봤다. 그 가운데 넷은 실제 경로 `POST /api/admin/bundles`로 로그까지 받았다. orchestrator도 네트워크를 막은 채로 네 값을 다시 돌렸다.
  - `bad id`: 문서대로다. 결과가 `UnusableObjectStorage`이고, 메시지에 `R2_ACCOUNT_ID`가 있으며 값은 없다. 원인 예외도 달리지 않는다.
  - `a:80`: 결과가 `R2ObjectStorage`이고, 서명할 때 `ObjectStorageError(EndpointResolutionError)`가 난다.
    - 원인 예외의 메시지가 "Custom endpoint `https://a:80.r2.cloudflarestorage.com` was not a valid URI"다.
    - `errors.py:517`의 `logger.exception`이 이 연쇄를 찍으므로, 로그에 값은 남고 `R2_ACCOUNT_ID`라는 이름은 없다.
  - `a/b`: 결과가 `R2ObjectStorage`이고, 호스트 `a`로 서명이 성공한다.
  - `https://<계정 ID>.r2.cloudflarestorage.com`(전체 주소를 넣는 흔한 실수): 결과가 `R2ObjectStorage`이고, 호스트 `https:`로 서명이 성공한다.
  - 마지막 둘은 곡 하나 조회가 500이 아니라 200이고, 음악 묶음 적재는 네트워크에 요청한다(behavioral 리뷰어의 소켓 감시에 `getaddrinfo 'a'`가 남았다).
- **어긋남이 생긴 경위**:
  - 2차 리포트는 "형식이 틀리면 비었을 때와 같다고 넓게 쓰면 그 문장도 틀린다"고 경고했다.
  - `fix-2.md`도 "접속 주소의 **호스트로** 쓸 수 없는 값"으로 좁혀 적자고 했다.
  - 커밋된 문장(`1d9590c`)은 "의 호스트로"마저 빠져서 더 넓다.
- **올리는 것과 올리지 않는 것**:
  - 다른 호스트로 서명되는 코드 동작은 2차가 결함이 아니라고 정했다. 그 동작은 다시 올리지 않는다.
  - 올리는 것은 문서가 그 경우까지 "비었을 때와 같고 값은 로그에 없다"고 약속하는 어긋남이다.
  - E5 116행이 금지한 것은 토큰과 서명 쿼리이고, 계정 ID가 로그에 남는 것은 금지 대상이 아니다(security의 판정).
- **심각도**: 사용자가 겪는 것은 운영자가 설정을 잘못 넣었을 때 문서와 다른 동작을 보는 것이다. 이 경우는 MANUAL 점검과 TC-5.6.15에서 드러난다. 그래서 minor로 둔다.
- **고칠 곳**: A는 문서 한 문장이다. B는 코드 변경이며 ARC-1의 기록과 함께 사람이 정한다. 2차 BEH-3에서 사람이 A(빈 값과 같이 다룬다)를 고른 범위가 어디까지였는지에 기대므로, 처분 세션이 사람에게 넘길 수 있다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | CONFIGURATION 3.5절의 "접속 주소로 쓸 수 없는 값" 문장이 코드보다 넓음 | BEH-1 | 문서 한 문장(A), 또는 계정 ID 검사 몇 줄과 테스트(B) |
| 2 | 2차 BEH-3에서 사람이 고른 결정이 ADR에 없음 | ARC-1 | ADR-064 근거 한 줄 |
| 3 | 규격 안 JSONL 키·벡터 키·규격 밖 키가 함께 가리키는 경우의 테스트가 없음 | TST-1 | 단위 테스트 하나, 경로 테스트 하나 |
| 4 | 담을 수 없는 `offset`의 테스트가 모든 곡에 맞는 찾을 말만 씀 | TST-2 | 테스트에 경우 하나 |
| 5 | `_create_client`의 `BotoCoreError` 가지가 테스트되지 않음 | TST-3 | 테스트 하나 |
| 6 | "로컬도 같은 버킷을 읽는다"가 네 문서에 적힘 | ARC-2 | 문서 세 곳의 문장을 링크로 |

## 이전 라운드 대조

`review-2.md`의 7건과 `fix-2.md`의 처분, 그리고 1차 BEH-3(2차에서 사람 판단 대기)을 코드에서 다시 확인했다.

| ID | 처분 | 3차 판정 | 근거 |
|---|---|---|---|
| 2차 BEH-1 (minor) | 고침 | **닫힘** | behavioral이 실제 경로로 확인했다. 책 묶음 23조합 가운데 22조합이 main 스냅숏과 status·본문·행 수가 같다. 나머지 1건은 `fix-2.md` "새로 발견한 것"의 중복 오류로 범위 밖이다. 음악 묶음 15조합도 모두 기대대로다. correctness·security는 빠지는 이름이 `(outside ∩ in_spec_vectors ∩ vector_files) − in_spec`뿐이고 규격 안 오류가 빠지는 길은 없음을 확인했다. `vector_files`의 키와 `BundleError.file`은 manifest의 문자열을 그대로 쓴다. 규격 안 JSONL 키 쪽의 테스트 틈 → 3차 TST-1 |
| 2차 TST-1 (minor) | 고침 | **닫힘** | `if refused:`를 `if refused and not written:`으로 바꾸면 새 테스트가 빨갛다 |
| 2차 TST-2 (minor) | 고침 | **닫힘** | 네 변형이 모두 빨갛다. 네 변형은 `UnconfiguredObjectStorage(["R2_ACCOUNT_ID"])`로 바꿈, 빈 이유, 원인의 본문을 이유에 넣음, 로그를 WARNING으로 낮춤이다. `c8fad10`에서 네 매개변수가 `R2_ACCOUNT_ID` 단언으로 빨갰다 |
| 2차 BEH-2 (minor) | 고침(사람이 A) | **닫힘** | API.md:1010, ADR-065 근거(ADR.md:2855), testcase.md:333의 문장이 `repository.py:515-535`의 동작과 맞다. 맞는 동작은 `WHERE storage_key = excluded`, `RuntimeError`, 롤백 뒤 500, 앞 요청의 키 유지다. 경위는 ADR-065 한 곳에만 있다 |
| 2차 BEH-3 (minor) | 고침(사람이 A) | **다르게 터짐** | 로그와 예외에 이름을 남기는 부분은 닫혔다(security가 실제 진입점의 로그 설정으로 확인했다. 값 0회, 원인 예외 없음). 그런데 CONFIGURATION 문장이 코드보다 넓다 → 3차 BEH-1. 결정의 기록이 없다 → 3차 ARC-1. 새로 나눈 `BotoCoreError` 가지가 테스트되지 않는다 → 3차 TST-3 |
| 2차 ARC-1 (minor) | 고침 | **닫힘** | README 57·229행은 CONFIGURATION 2절로 링크하고 앵커가 맞다. 148행의 키 형식 문장은 빠졌다. 같은 절에 남은 다른 중복 → 3차 ARC-2 |
| 2차 ARC-2 (minor) | 고침 | **닫힘** | INFRA:146은 현재형이고 CONFIGURATION 3.5절로 링크한다 |
| 1차 BEH-3 (minor) | 고침(사람이 A) | **닫힘** | behavioral이 `GET /api/admin/tracks`로 실측했다. `offset`이 2^31, 2^63−1, 2^63, 30자리, 4300자리이면 모두 200, `total_count` 3, `tracks` []다. `sort=recent`와 `q=track`에서도 같고, `q=%00`이면 `total_count` 0이다. API.md 4.12절, E5 S5.5, `ports.py:903-908`과 맞다. `b8903e6`에서 두 테스트가 `total_count: 0 != 3`으로 빨갰다. 바뀐 기대는 0에서 정확한 3으로 강해졌다. 이 결정은 기존 계약을 따른 버그 수정이므로 기록 문서에 경위가 없어도 된다(architecture의 판정). 찾을 말이 곡을 거르는 경우의 테스트 틈 → 3차 TST-2 |

- 2차 처분의 RED 커밋 `c8fad10`: 그 트리에서 새 테스트 10개가 기대한 이유로 빨갰다.
  - BEH-1의 6개는 경로가 422였고, 단위 테스트에서는 `book`과 `tracks`가 `None`이었다.
  - 저장소의 4개는 `R2_ACCOUNT_ID` 단언에서 빨갰다.
  - 2차 TST-1의 테스트는 지금의 코드에서 초록이어야 하는 테스트라 fix 커밋에 들어갔다. 규칙과 맞다.
- 1·2차가 닫힘으로 본 1차 COR-1·COR-3·COR-4·TST-1·TST-2·SEC-1·ARC-2·ARC-3·TST-4는 2차 뒤에도 그대로다. 2차 뒤에 `app/`에서 바뀐 곳은 아래 넷뿐이고, 저장 경로·service·router는 바뀌지 않았다.
  - `spec_read_errors`
  - `_create_client`
  - `inspect_tracks`
  - `TrackInspector`의 docstring

## 잘 된 것 (재검증 불필요)

- **2차 뒤의 코드 넷**(correctness의 실측):
  - `spec_read_errors`: 실제 zip 어댑터와 검증기로 14가지 조합을 넣었다.
  - `_create_client`: 계정 ID 21가지와 틀린 AWS 환경변수 16가지로 만들었다. 순수한 `ValueError`는 계정 ID에서만 나왔다. botocore 1.44.19에서 `BotoCoreError`이면서 `ValueError`인 둘(`UnknownEndpointError`, `InvalidRegionError`)은 첫 `except`가 받는다.
  - `inspect_tracks`: 담을 수 있는 찾을 말이나 `None`일 때만 count 문장 하나를 보내고, 세션이 깨지지 않는다.
- **비밀값과 계정 ID**(security의 실측): 실제 진입점의 로그 설정(DEBUG)으로 곡 조회와 음악 적재를 불렀다. 계정 ID는 공백, 줄바꿈, 300자로 넣었다.
  - 로그에 계정 ID·액세스 키·비밀값·버킷이 0회 나왔다.
  - `object_storage_from_settings`가 원인 예외를 버리므로 traceback에도 값이 없다.
  - 메인 체크아웃의 실제 R2·Google 값과 대조했다. 대조한 곳은 HEAD 트리, `git log -p main..HEAD`, worktree의 파일(리뷰·처분 기록 포함)이고, 값을 출력하지 않는 `grep -c`로 셌다. 모두 0이다.
- **관문**: 실제로 등록된 라우트를 모두 펼쳐 봤다. health와 auth 셋을 뺀 모든 경로에 관문이 있다. 새 세 경로와 적재 경로는 `require_admin`이 첫 의존성이다. 쿠키 없이 잘못된 쿼리·경로·큰 번호를 보내면 모두 401이다.
- **돌연변이**(test coverage): 아래는 모두 빨갛다.
  - `spec_read_errors`의 S1·S2·S3·S6
  - `_create_client`의 C2·C3b
  - `inspect_tracks`의 I1·I2·I3·I5·I7
  - 1·2차가 덜 본 곳에 새로 넣은 것:
    - 음악 service의 V1~V5: 읽기 오류만 있는 경로, 검증 전에 저장소 호출, 없는 음원을 첫 하나만, 저장소 예외를 없는 음원으로, 이벤트 루프에서 저장소 호출
    - 설정의 K1~K5
    - `prod_env.py`의 P1·P2
- **32비트 실수**(behavioral): 구간 라벨 `-0.6`과 `0.1`을 실제 경로로 적재했고, 조회하니 적은 그대로 나왔다.
- **구조**(architecture):
  - 2차 뒤에 import, `cast`, `# type: ignore`, `# noqa`, `Any`의 변화가 없다.
  - OpenAPI의 경로 16개가 API.md 3절과 같다. 422는 적재 경로의 `BUNDLE_INVALID`에만 있다.
  - 상대 링크와 앵커를 GitHub 슬러그 규칙으로 모두 대조했고, 틀린 것은 0개다.
- **TC 대조**: testcase.md의 TC 가운데 테스트에 없는 것은 TC-5.6.14~17(사람이 보는 것과 배포 뒤의 것)뿐이다.

## 이 리뷰가 판정하지 않은 것

- `phases/5-music-bundle/MANUAL.md`의 점검(TC-5.6.14). test coverage 리뷰어는 단언으로 적을 수 있는데 떠넘긴 항목이 없다고 판정했다.
- PR을 합친 뒤에 확인하는 TC-5.6.15(운영 확인), TC-5.6.16(measure), TC-5.6.17(프론트엔드 화면의 재생).
- testcase.md의 "이 Epic에서 판정하지 않는 것" 전부. 두 경합의 `500`, `reason`의 문구, 실제 묶음의 적재 시간과 메모리가 여기에 든다.
- `fix-2.md` "새로 발견한 것". 규격 밖 키가 깨진 자기 벡터 파일을 가리키면 422의 detail에 같은 파일의 오류가 둘 실린다. behavioral도 같은 결과를 냈지만, 묶음은 맞게 거부된다.
- `step11.md:106`과 `step12.md:47`의 "전체의 수 0". 1차 BEH-3 처분 앞의 지시이고, 닫힌 step 파일은 실행 기록이라 고치지 않는다.
- sub-agent가 스스로 결함으로 올리지 않은 관찰:
  - 설정에서 필수 값이 빠졌을 때 pydantic 오류의 `input_value`에 환경변수 꼬리가 실리는 것. 운영과 compose에서는 일어날 길이 없고, main의 `GOOGLE_CLIENT_SECRET`과 같은 구조다.
  - Parquet 안쪽의 메모리. E3에서 사람이 판단했다.
  - 4,301자리를 넘는 `offset`이 pydantic의 정수 상한으로 400이 되는 것. 500이 아니다.
- 기각한 sub-agent 지적 0건 (근거 불일치 0 · 범위 밖 0 · 중복 0). 진술을 정정한 것이 1건 있다. ARC-2의 위치를 세 곳에서 네 곳으로 고쳤고(ARCHITECTURE:512 추가), CONFIGURATION의 줄 번호를 104에서 107로 고쳤다.

<!-- verdict: critical=0 major=0 minor=6 -->
