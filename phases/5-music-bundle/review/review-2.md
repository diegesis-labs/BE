# Epic 5 코드 리뷰 — 2차

대상 `feat-5-music-bundle` · `main...HEAD` (107파일, +25374/-1094, 그 가운데 `app/` 19파일 +4127/-876) · 커밋 `abe0184..7dc1bb5`
1차 리뷰 뒤의 처분 커밋은 `2a31684`(RED) · `42870e4`(fix) · `b4b4c8d`(docs) · `7dc1bb5`(fix-1.md)이며, 25파일 +660/-58이다.
리뷰 일시 2026-12-06 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-5/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-060~066) · `docs/API.md` 4.7·4.9·4.12절 · `docs/AI_CONTRACT.md` · `docs/CONFIGURATION.md` · `docs/INFRA.md` 3.3절 · `phases/5-music-bundle/step*.md` · `phases/5-music-bundle/review/review-1.md`, `fix-1.md`

diff가 1,000줄을 넘고 서명된 주소, zip 묶음 적재, SQL, `app/core/ports.py`, `app/main.py`, `pyproject.toml`을 모두 건드린다. 그래서 1차와 같이 다섯 차원 모두 opus로 돌렸다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 0 | 0 | ✅ |
| security | 0 | 0 | 0 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 0 | 2 | ✅ |
| behavioral | 0 | 0 | 3 | ✅ |
| **합계** | **0** | **0** | **7** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: 가능하다. critical과 major가 없고, minor 7건은 처분으로 닫는다. 다만 1차의 BEH-3이 `fix-1.md`에서 "사람 판단 필요"로 남아 있으므로, 사람이 그것을 정해야 harness가 끝난다(아래 "이전 라운드 대조").

## 실측

orchestrator가 `scripts/check.sh --all`로 직접 돌렸다(146초).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 |
| `pyright` | exit 0 — 오류 0 |
| `pytest` | exit 0 — 3501개 통과, 건너뜀 0, xfail 0 (137.72s). 경고 1개(starlette의 httpx DeprecationWarning). testcontainers로 띄운 실제 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

1차의 3480개에서 처분이 21개를 더해 3501개가 됐다. sub-agent가 따로 실측한 것은 각 결함의 근거에 적었다. 틀린 구현을 넣어 보는 실험은 모두 `/tmp/claude-phase-review-5-music-bundle-r2/` 아래의 복사본에서 했고, 원본 레포는 바꾸지 않았다.

## 결함

### correctness

결함 없음. 이 차원이 찾은 COR-1은 behavioral의 BEH-1과 같은 결함이라 BEH-1에 합쳤다.

### security

결함 없음.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `README.md:57`, `README.md:229`, `README.md:148` | D-20 | README:57과 229가 CONFIGURATION.md:49(2절)의 "서버에 들어가는 값" 목록을, README:148이 CONFIGURATION.md:119의 음원 키 형식을 다시 적는다 | 57과 229는 값 목록을 빼고 CONFIGURATION 2절로 가는 링크만 둔다. 148은 키 형식 문장을 빼고 "`storage_key`로 확인해 둔다"만 남긴다 | — |
| ARC-2 | minor | `docs/INFRA.md:146` | D-42, CLAUDE.md "결정을 기록하는 규칙" | "R2의 접속 정보는 … E5에서 설정값으로 추가하며"라는 끝난 계획이 미래형으로 남아 있다. 최신 결정만 담아야 하는 문서다 | 줄을 지우거나 "다른 운영의 값과 같은 방법으로 보관합니다(CONFIGURATION 3.5·4.2절)"로 고친다 | — |

#### ARC-1 상세

- 1차 ARC-2가 README:62와 242만 집었기 때문에, 같은 종류인 이 줄들이 남았다.
  - README:229는 main에서 세 값(`FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`)만 적던 줄이다. 이 phase가 목록을 다섯 값 더 늘려 중복을 키웠다. 같은 줄이 이미 CONFIGURATION 2절로 링크한다.
  - README:57과 148은 이 phase에서 새로 들어온 줄이다.
- compose가 서버에 넘기는 값이 바뀌면 문서 세 곳을 함께 고쳐야 한다.
- architecture 리뷰어가 확인한 바로는 `tests/infra/test_readme_track_sql.py`에 이 줄들을 단언하는 테스트가 없다. 그래서 문장만 고치면 된다.

#### ARC-2 상세

- 이 줄은 Epic 2에서 들어왔다. 그런데 이 phase가 R2 설정값 넷을 추가했고, 같은 INFRA.md 3.3절의 다른 행도 고쳤다. CONFIGURATION 3.5절에 있던 같은 종류의 문장도 지웠다. INFRA의 이 줄만 남았다.
- 1차 ARC-3(CONFIGURATION:194의 "E5부터 필수")와 같은 종류다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | minor | `tests/music/test_repository.py:452-462`, `tests/music/test_repository.py:465-505`, `app/music/repository.py:531` | ADR-061 (1차 COR-1의 재현 테스트) | COR-1의 재현 테스트 둘이 모두 곡 하나만 저장한다. 그래서 `if refused:`를 `if not written:`(청크의 곡이 모두 거부됐을 때만 예외)으로 바꿔도 초록이다 | 키가 바뀐 곡을 새 곡과 함께 저장하는 경우를 하나 더하고, `RuntimeError`가 나며 그 곡의 버전이 늘지 않는지 단언한다 | — |
| TST-2 | minor | `tests/adapters/test_storage.py:588-595`, `app/adapters/storage.py:297` | 없음 (`UnusableObjectStorage`의 docstring, fix-1.md의 "로그에 이유가 남음") | 테스트는 ERROR 기록이 2개인지와 토큰이 없는지만 본다. 그래서 이유가 빈 값이거나, `UnconfiguredObjectStorage(["R2_ACCOUNT_ID"])`로 "비어 있다"는 거짓 로그를 남겨도 초록이다 | `caplog.text`에 예외의 종류(`ValueError`)가 있고 "비어 있"는 문구가 없는지를 단언한다 | BEH-3 |

#### TST-1 상세

- **근거(실측)**: test coverage 리뷰어가 복사본에서 `app/music/repository.py:531`의 `if refused:`를 `if not written:`으로 바꿨다.
  - 그래도 `tests/music`과 `tests/admin`이 모두 초록이었다(exit 0).
  - 리뷰어는 복사본에 스크래치 테스트를 하나 더해 봤다. 기존 곡 `track_a`를 다른 키로, 새 곡 `track_b`와 함께 한 번에 저장하는 테스트다. 이 테스트는 지금의 구현에서 초록이고 이 변형에서 빨갰다.
- **결과**: 실제 묶음에는 곡이 여럿 들어 있다. 이 변형이 들어가면, 경합하는 둘째 묶음이 1차 COR-1처럼 남의 음원에 구간을 현재 버전으로 다시 붙인다.
- **심각도**: 지금의 코드는 맞다. 이 틈은 변형과 경합이 함께 있어야 터지고, 어느 TC가 요구한 것을 보장하지 못하는 가짜 초록도 아니다. 그래서 minor로 둔다.
- **이 리뷰가 확인한 다른 변형**: 처분이 막겠다고 한 변형은 두 재현 테스트에서 모두 빨갛다. `where` 제거, 예외 제거, `storage_key` 덮어쓰기다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `app/admin/validation_common.py:603-613`, `app/adapters/bundle.py:41`, `app/adapters/bundle.py:116-129` | E5 못 박을 것(책 묶음의 적재 동작을 바꾸지 않는다), AI_CONTRACT §2 | 규격 밖 JSONL 키가 그 묶음 자신의 벡터 파일을 가리키면, 벡터로는 멀쩡히 읽힌 그 파일의 "JSONL로 읽다 난 오류"가 남는다. 그래서 규격을 지킨 묶음이 422가 된다. main에서는 같은 책 묶음이 200이다 | `spec_read_errors`가 규격 밖 JSONL 키와 규격 안 벡터 키만 가리키고 `bundle.vector_files`에 읽혀 있는 이름의 오류를 뺀다. 이 책 묶음을 200으로 고정하는 경로 테스트를 둔다 | COR-1 |
| BEH-2 | minor | `app/music/repository.py:526-536`, `docs/API.md:1010`, `docs/API.md:873`, `docs/backlog/epic-5/testcase.md:332` | API §4.9, ADR-065 | 1차 COR-1 처분 뒤로는, 같은 새 곡을 서로 다른 음원 파일로 담은 묶음 둘이 겹치면 뒤의 것이 500이 된다. 그런데 API.md:1010은 뒤의 요청이 "그다음 `version_no`를 받는다"고 적었고, 이 경합의 500은 어디에도 받아들인다고 기록되지 않았다 | API.md 4.9절 1010행 옆에 이 경우의 500을 한 문장으로 적고, testcase.md "판정하지 않는 것"에 한 줄을 더한다. 받아들인 경위는 ADR-065에 남긴다. 코드는 그대로 둔다 | — |
| BEH-3 | minor | `app/adapters/storage.py:99`, `app/adapters/storage.py:275-298`, `app/adapters/storage.py:326`, `docs/CONFIGURATION.md:117` | CONFIGURATION §3.5, ADR-064, E5 S5.2 | 1차 COR-3 처분 뒤의 동작을 맡은 문서(CONFIGURATION 3.5절)가 이 경우를 적지 않았다. 형식이 틀린 R2 값이어도 서버는 뜨고 음원을 쓰는 경로만 500이 되는데, 문서는 값이 "비어 있을 때"만 적었다. 이때 로그도 어느 값이 문제인지 이름을 남기지 않는다 | 3.5절에 "`R2_ACCOUNT_ID`가 접속 주소의 호스트로 쓸 수 없는 값이면 비었을 때와 같이 동작한다"를 한 문장으로 더한다. `UnusableObjectStorage`의 로그에는 값 없이 `R2_ACCOUNT_ID`라는 이름을 남긴다 | ARC-3(합침), TST-2 |

#### BEH-1 상세

- **근거(실측)**: correctness와 behavioral 리뷰어가 따로 재현했다.
  - 정상 책 묶음에 `files.tracks: "scene_embeddings.muq-mulan.parquet"`을 더했다. 그 묶음 자신의 벡터 파일 이름이다.
  - 브랜치의 `POST /api/admin/bundles`는 422를 낸다(`{"file": "scene_embeddings.muq-mulan.parquet", "reason": "UTF-8로 읽을 수 없는 바이트가 있습니다."}`). 그러면서 `files.tracks`를 무시한 필드로 셈한다.
  - main 스냅숏(`git archive main`)에 같은 묶음을 보내면 200이고, `ignored_fields`에 `files.tracks`가 실린다.
  - 음악 묶음의 `files.sentences`나 `files.scenes`에 자기 벡터 파일 이름을 적어도 422다.
- **왜 생기는가**:
  - 어댑터(`bundle.py:116-129`)는 같은 이름을 두 번 읽는다. 규격 밖 JSONL 키로 읽고, 규격 안 `files.embeddings`의 벡터 파일로도 읽는다. 오류에는 `file` 이름만 남고, 어느 쪽으로 읽다가 난 오류인지는 남지 않는다.
  - `spec_read_errors`는 `ignored = outside - in_spec`으로 거른다(`validation_common.py:612`). 벡터 파일의 이름은 `in_spec`에 들어 있으므로 그 오류가 남는다.
- **1차와의 관계**: 1차 BEH-1이 보고한 경우는 닫혔다. 그 경우는 규격 밖 키의 파일이 없거나 깨진 것이며, 책 묶음과 음악 묶음 모두 확인했다. 이 경우만 남았다(이전 라운드 대조의 "다르게 터짐").
- **심각도**: 규격 밖 키에 그 묶음 자신의 parquet 파일을 적는 manifest는 실제로 나올 가능성이 낮다. 그래서 두 리뷰어와 같이 minor로 둔다.
- **고칠 곳**: 어댑터는 그대로 둔다. step5.md와 ADR-048이 어댑터는 `bundle_type`을 보지 않는다고 정했다. 그리고 어댑터가 `files.embeddings`의 이름을 JSONL로 읽지 않게 하면, 규격 안 JSONL 키가 벡터 파일을 가리키는 묶음에서 지금의 오류가 사라진다. 그래서 `spec_read_errors`에서 가르는 쪽을 권한다.

#### BEH-2 상세

- **어긋나는 곳**:
  - API.md:1010은 "같은 곡이 든 묶음이 동시에 둘 올라오면 나중에 온 요청은 … 그다음 `version_no`를 받는다"고 적었다.
  - API.md:873은 이미 적재된 곡의 음원 파일 이름을 바꾸면 `BUNDLE_INVALID`라고 적었다.
  - 경합한 경우에는 둘 다 아니다. upsert의 `WHERE storage_key = excluded.storage_key`에 걸려 `RuntimeError`가 나고, 응답은 500이며 트랜잭션은 되돌려진다.
- **이 동작은 맞다**:
  - E5 S5.4의 "저장 중에 난 예외도 `BUNDLE_INVALID`로 바꾸지 않습니다"를 따른 결과다.
  - 데이터도 안전하다. repository 수준에서는 `test_concurrent_save_of_a_new_track_with_another_key_is_refused`가 확인한다.
  - 빠진 것은 이 500을 받아들인다는 기록뿐이다. testcase.md:332와 ADR-065가 받아들인 500은 다른 경합이다. 서로 다른 두 곡이 같은 음원 파일을 가리키는 경우다.
- **고칠 곳**: 1차 `fix-1.md`의 "새로 발견한 것" 1이 남긴 항목이다.
  - API.md에 더하는 것은 기존 동작을 설명하는 한 문장이다.
  - 경합의 500을 받아들이는 것은 기술적 결정이므로 경위는 ADR.md에만 남긴다(CLAUDE.md "결정을 기록하는 규칙").

#### BEH-3 상세

- **어긋나는 곳**:
  - CONFIGURATION.md:117은 "네 값 가운데 하나라도 비어 있어도 서버는 시작합니다 … 어느 값이 비어 있는지를 로그에 남깁니다"만 적었다.
  - 처분이 만든 `UnusableObjectStorage`의 로그는 "클라이언트를 만들지 못했다 (ValueError)"뿐이다. 운영자는 어느 값이 문제인지 알 수 없다. 실제로 `ValueError`가 나는 곳은 `R2_ACCOUNT_ID`로 만든 접속 주소뿐이다.
- **문장을 쓸 때 주의할 것** (architecture 리뷰어의 실측):
  - `bad id`, `계정아이디`, `[::1]`, `a..b`, `%`는 `UnusableObjectStorage`가 된다.
  - `a@b`, `a#b`, `a/b`는 `R2ObjectStorage`가 되어 서명이 성공한다. 다만 주소가 다른 호스트를 가리킨다.
  - 그러니 "형식이 틀리면 비었을 때와 같다"고 넓게 쓰면 그 문장도 틀린다. "접속 주소의 호스트로 쓸 수 없는 값"으로 좁혀 적는다.
  - 다른 호스트로 서명되는 것은 운영자의 설정 실수다. 서명된 주소가 R2에서 거부될 뿐 예외가 새지 않으므로(correctness의 판정) 결함으로 따로 올리지 않았다.
- 1차 `fix-1.md`의 "새로 발견한 것" 2가 남긴 항목이다. ARC-3(같은 공백을 architecture가 올린 것)은 여기에 합쳤다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | COR-1의 재현 테스트가 곡 하나만 저장해서 "모두 거부될 때만 예외"라는 변형을 막지 못함 | TST-1 | 테스트 하나(키가 바뀐 곡과 새 곡을 함께 저장) |
| 2 | 규격 밖 JSONL 키가 자기 벡터 파일을 가리키면 규격을 지킨 묶음이 422 | BEH-1 | `spec_read_errors` 몇 줄, 책 묶음과 음악 묶음의 경로 테스트 둘 |
| 3 | 같은 새 곡·다른 음원의 경합에서 나는 500이 API.md 4.9절과 어긋나고 기록되지 않음 | BEH-2 | API.md 한 문장, testcase.md 한 줄, ADR-065의 경위 |
| 4 | 형식이 틀린 R2 값의 동작이 CONFIGURATION 3.5절에 없고 로그에 값의 이름이 없음 | BEH-3, TST-2 | 문서 한 문장, 로그 메시지 한 줄, 로그 단언 두 줄 |
| 5 | README가 CONFIGURATION의 값 목록과 키 형식을 다시 적음 | ARC-1 | README 문장 셋 |
| 6 | INFRA.md에 끝난 계획 문장이 남음 | ARC-2 | 문서 한 줄 |

## 이전 라운드 대조

`review-1.md`의 11건과 `fix-1.md`의 처분을 코드에서 다시 확인했다.

| 1차 ID | 처분 | 2차 판정 | 근거 |
|---|---|---|---|
| BEH-1 (major) | 고침 | **다르게 터짐** | 보고된 경우는 실제 경로에서 모두 200이고 무시한 필드로 알린다. 책 묶음에서는 `files.tracks`가 없는 파일이나 깨진 파일, 폴더 안의 이름, UTF-8이 아닌 파일, NUL 줄을, 음악 묶음에서는 `files.sentences`·`files.scenes`가 없는 파일이나 깨진 파일을 확인했다. 규격 안 파일의 오류는 여전히 422다. 다만 규격 밖 키가 자기 벡터 파일을 가리키는 경우가 남았다 → 2차 BEH-1 |
| COR-1 (major) | 고침 | **닫힘** | upsert의 `where`와 `RETURNING id`를 확인했다. correctness 리뷰어가 실제 PostgreSQL에서 두 경우를 확인했다. 1,201곡 묶음의 둘째 청크에 있는 곡의 키가 다르면 예외가 나고 롤백된다. 새 곡과 같은 키의 기존 곡이 섞인 1,200곡 묶음은 성공한다. 재현 테스트가 막지 못하는 변형이 하나 있다 → 2차 TST-1. 경합의 500이 문서와 어긋난다 → 2차 BEH-2 |
| TST-1 (major) | 고침 | **닫힘** | 기록기를 되돌리면 `test_statements`가 빨갛다. 벡터 저장을 executemany나 행마다 넣는 반복문으로 바꾸면 TC-5.1.14가 빨갛다 |
| COR-3 (minor) | 고침 | **닫힘** | 계정 ID 24가지와 키·비밀값·버킷 6가지로 만들어 봤고, 만드는 시점에 예외가 나는 값은 없었다. 그 설정에서 책 묶음은 200, 곡 목록은 200, 음악 묶음은 500이다. 문서의 공백 → 2차 BEH-3. 로그 단언의 약함 → 2차 TST-2 |
| COR-4 (minor) | 고침 | **닫힘** | `service.py:226`이 `asyncio.to_thread(referenced_tracks, bundle)`다. `to_thread`를 빼면 재현 테스트가 빨갛다 |
| TST-2 (minor) | 고침 | **닫힘** | 곡 하나·목록·저장소에서 `is_excluded`를 False로 고정하면 라우터 단위와 통합 테스트가 빨갛다 |
| SEC-1 (minor) | 고침 | **닫힘** | `tests/infra/test_readme_track_sql.py:402`가 `"ab" * 16`이다. diff에 남은 32자리 16진수는 정해진 예시와 `review-1.md:72`의 인용뿐이다. 실제 값과는 값을 출력하지 않는 `grep -c`로 대조했다 |
| ARC-2 (minor) | 고침 | **닫힘** | 세 줄이 링크로 바뀌었고, 앵커 셋이 실제 제목과 맞는다. 같은 종류의 다른 줄이 남았다 → 2차 ARC-1 |
| ARC-3 (minor) | 고침 | **닫힘** | 문장이 지워졌다. 같은 종류의 INFRA:146이 남았다 → 2차 ARC-2 |
| TST-4 (minor) | 코드 변경 없음 | **닫힘** | 소급할 수 없다. `.claude/commands/harness.md`의 규칙 10에 보강이 들어갔다(`b4b4c8d`) |
| BEH-3 (minor) | 사람 판단 필요 | **미해결 — 사람 판단 대기** | `inspect_tracks`는 그대로다. `offset`이 64비트를 넘으면 `total_count`가 0이다. `fix-1.md`의 `needs-human=1`로 harness가 따로 추적하므로, 이 리포트의 표에는 다시 세지 않았다 |

- 처분의 RED 커밋 `2a31684`: 그 트리에서 새 테스트 20개를 돌렸고, 19개가 기대한 이유로 실패했다. 통과한 1개는 가드 테스트(`test_unread_book_file_is_reported_even_if_a_key_outside_the_spec_names_it_too`)로, 의도대로 초록이다. TST-2와 SEC-1은 테스트만 바꾼 처분이므로 RED가 성립하지 않는다.
- 처분이 기대를 바꾼 기존 테스트 둘은 약해지지 않았다.
  - `test_book_shaped_bundle_marked_music_is_checked_as_a_music_bundle`은 여전히 detail이 정확히 같은지로 견준다.
  - `test_saving_a_track_again_with_another_key_is_refused_and_keeps_its_key`는 예외가 나는지, 행과 버전이 그대로인지까지 본다.
  - 바뀐 기대는 E5 S5.1과 TC-5.1.9와도 어긋나지 않는다.

## 잘 된 것 (재검증 불필요)

- **BEH-1 처분의 돌연변이**(test coverage 리뷰어): 아래는 모두 빨갛다.
  - `spec_read_errors`를 바꾼 변형 넷: `tuple(bundle.errors)`를 돌려줌, `()`를 돌려줌, `ignored = outside`, `files.embeddings`의 가지를 지움
  - service가 `bundle.errors`를 다시 합치는 변형 여섯: 책과 음악 양쪽에 셋씩
  - 종류별 `files_fields`를 바꾼 변형 여섯
  - 읽기 오류만 있는 경로를 `if validation.errors:`로 바꾼 변형: 책과 음악 양쪽
- **1차가 덜 본 곳에 새로 넣은 돌연변이**: 모두 빨갛다.
  - S5.1 저장소 12가지: 잠그는 순서, `is_current`, 커밋, 찾기 조건, `is_excluded`, `created_at`, 제목 갱신 등
  - 마이그레이션 6가지
  - S5.3: 어댑터가 `bundle_type`을 봄, `referenced_tracks`, `complete` 판정, 정규화 허용치의 경계
  - S5.7 2가지
- **관문**(security 리뷰어의 실측): 공개 경로(health, 로그인, 로그아웃)를 뺀 13개 경로를 쿠키 없이 불렀고 모두 401이었다. `limit=0`, `versions/abc`, `%00`도 401이라 관문이 쿼리 검증보다 먼저다. 관리자 판정은 요청마다 DB의 역할로 한다.
- **비밀값의 로그 노출 없음**: 실제 진입점의 로그 설정(DEBUG)으로 아래 경로를 돌렸고, 액세스 키·비밀값·`X-Amz-Signature`·`Credential`은 한 번도 나오지 않았다.
  - 서명, 목록 실패, 처리되지 않은 예외의 로그
  - `UnusableObjectStorage`의 경로
  - boto3의 `ValueError` 메시지에는 계정 ID가 들어 있다. 하지만 어댑터는 예외의 종류만 옮기고, 원인 예외도 달지 않는다.
- **zip 상한**: 음악 묶음의 파일도 같은 추출 함수로 읽는다. 400MB `tracks.jsonl`을 bzip2(묶음 774바이트), LZMA, deflate로 담아 보았고, 모두 푼 크기 합 초과로 거부됐다.
- **COR-1 수정**:
  - 갱신하지 않은 행도 `ON CONFLICT DO UPDATE`가 잠근다. 그래서 잠근 뒤의 값으로 견준다.
  - `RETURNING`을 같은 문장에 붙여 문장의 수가 늘지 않는다.
  - 경합하지 않는 경로에서 잘못 거부되는 길은 없다. 검증한 곡 ID는 모두 `find_loaded_tracks`에 넘어가고, 앱은 `storage_key`를 바꾸지 않는다.
- **트랜잭션 경계**: `BUNDLE_INVALID`, `RuntimeError`, `ObjectStorageError`가 나면 모두 롤백되고, 일부만 저장되는 길이 없다. 같은 묶음을 동시에 두 번 올리면 둘째가 기다린 뒤 버전 2가 된다.
- **계약 대조**: 아래가 모두 맞다.
  - API.md 4.9절과 4.12절의 필드 이름·타입·nullable, 쿼리 규칙, 음악 적재의 동작 순서
  - AI_CONTRACT 5절의 음악 묶음 항목 전부와 6절의 재적재 규칙
  - CONFIGURATION 3.5·3.6절과 `config.py`의 기본값·범위
- **구조**:
  - OpenAPI의 경로 목록이 API.md 3절과 같다. 422, `HTTPValidationError`, `app__` 스키마가 없다.
  - 처분이 새로 넣은 `cast` 셋은 isinstance 뒤에 좁히는 기존 꼴과 같다. `# type: ignore`, `# noqa`, skip, xfail은 새로 들어오지 않았다.
- **Epic 3·4 테스트**: 처분 커밋은 단언을 더하기만 했다. phase 전체에서 지워진 단언 셋은 모두 E5가 요구한 변경이다. TC-3.5.7의 음악 묶음 기대, step 6이 허용한 import 단언, OpenAPI 200이 `oneOf`로 바뀐 것이다.

## 이 리뷰가 판정하지 않은 것

- `phases/5-music-bundle/MANUAL.md`의 점검(TC-5.6.14). compose로 띄운 서버에 Postman으로 요청하고, 실제 R2의 서명된 주소에 Range·CORS·서명 변조 요청을 보내는 점검이다. test coverage 리뷰어는 단언으로 적을 수 있는데 떠넘긴 항목이 없다고 판정했다.
- PR을 합친 뒤에 확인하는 TC-5.6.15(운영 확인), TC-5.6.16(measure), TC-5.6.17(프론트엔드 화면의 재생).
- testcase.md의 "이 Epic에서 판정하지 않는 것" 전부. 예를 들어 서로 다른 두 곡이 같은 음원을 가리키는 묶음 둘의 동시 적재에서 나는 500, `reason`의 문구, 실제 묶음의 적재 시간과 메모리가 여기에 든다.
- 1차 BEH-3. 사람 판단 대기이며 harness가 `fix-1.md`의 `needs-human`으로 추적한다.
- security 리뷰어가 공격 경로를 그릴 수 없어 스스로 버린 후보 둘. 운영 마이그레이션 Job도 R2 시크릿을 받는 것(이미 있던 설계)과, JSONL을 파싱할 때 메모리가 늘어나는 것(관리자 전용, E3부터 있던 것)이다.
- 기각한 sub-agent 지적 2건 (근거 불일치 0 · 범위 밖 0 · 중복 2)
  - 중복: correctness의 COR-1은 behavioral의 BEH-1에, architecture의 ARC-3은 behavioral의 BEH-3에 합쳤다.

<!-- verdict: critical=0 major=0 minor=7 -->
