# Epic 5 코드 리뷰 — 1차

대상 `feat-5-music-bundle` · `main...HEAD` (102파일, +24598/-1084, 그 가운데 `app/` 19파일 +4018/-871) · 커밋 `abe0184..489bf69`
리뷰 일시 2026-12-06 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus
근거 문서: `docs/backlog/epic-5/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-060~066) · `docs/API.md` 4.7·4.9·4.12절 · `docs/AI_CONTRACT.md` · `docs/CONFIGURATION.md` · `phases/5-music-bundle/step*.md`

diff가 1,000줄을 넘고 서명된 주소, zip 묶음 적재, SQL, `app/core/ports.py`, `app/main.py`, `pyproject.toml`을 모두 건드리므로, 다섯 차원 모두 opus로 돌렸다.

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 1 | 2 | ⚠️ |
| security | 0 | 0 | 1 | ✅ |
| architecture | 0 | 0 | 2 | ✅ |
| test coverage | 0 | 1 | 2 | ⚠️ |
| behavioral | 0 | 1 | 1 | ⚠️ |
| **합계** | **0** | **3** | **8** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅

**phase를 닫아도 되는가**: critical은 없다. major 3건(BEH-1, COR-1, TST-1)을 닫은 뒤에 닫을 수 있다.

## 실측

orchestrator가 `scripts/check.sh --all`로 직접 돌렸다(2분 14초).

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 200파일 서식 맞음 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 3480개 통과, 건너뜀 0, xfail 0 (125.72s). testcontainers로 띄운 실제 PostgreSQL+pgvector의 통합 테스트를 포함한다 |

sub-agent가 따로 실측한 것은 각 결함의 근거 칸에 적었다. 틀린 구현을 넣어 보는 실험은 모두 `/tmp/claude-phase-review-5-music-bundle/` 아래의 복사본에서 했고, 원본 레포는 바꾸지 않았다.

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | major | `app/music/repository.py:507-519`, `app/admin/service.py:221-223` | ADR-061(음원의 불변), ADR-060 | 같은 새 곡 ID를 서로 다른 `audio_file`로 담은 묶음 둘이 겹쳐 올라오면, 뒤의 묶음이 거부되지 않고 남의 음원에 구간과 벡터를 현재 버전으로 붙인다 | upsert의 `on_conflict_do_update`에 `where=storage_key == excluded.storage_key`를 걸고, 갱신되지 않은 곡이 있으면 예외를 올려 트랜잭션을 되돌린다 | — |
| COR-3 | minor | `app/adapters/storage.py:96`, `app/core/storage.py:64`, `app/admin/router.py:118`, `app/admin/tracks_router.py:71` | ADR-064, `app/core/ports.py`의 `ObjectStorage` 약속 | R2 값이 비어 있지는 않지만 호스트로 쓸 수 없으면 boto3가 `ValueError`를 던진다. 이 예외는 포트의 예외로 바뀌지 않아, 책 묶음 적재와 곡 목록·버전 조회까지 요청마다 500이 된다 | 클라이언트를 만들다 난 예외를 모두 받아 `UnconfiguredObjectStorage`처럼 부를 때 실패하는 구현체로 대신하고, 그 설정에서 책 묶음이 200인 테스트를 둔다 | ARC-1, BEH-2, TST-3 |
| COR-4 | minor | `app/admin/service.py:221` | E5 S5.4 못 박을 것(읽기·검증은 스레드에서) | `referenced_tracks`가 곡 파일 전체를 이벤트 루프에서 훑는다. 100만 줄에 0.54초가 걸렸으므로, 푼 크기 상한에 가까운 묶음이면 1초 넘게 루프가 멈춘다 | `referenced_tracks`를 `asyncio.to_thread`로 돌리거나, 검증 스레드 안에서 함께 계산한다 | — |

#### COR-1 상세

- **근거(실측)**: correctness 리뷰어가 실제 PostgreSQL에서 재현했다(`/tmp/claude-phase-review-5-music-bundle/cor/exp/test_race_storage_key.py`).
  - 두 세션이 새 곡 `track_a`를 저장한다. 첫 세션의 음원 키는 `audio/track_a.mp3`, 둘째 세션의 음원 키는 `audio/other.mp3`이다. 둘 다 `find_loaded_tracks`에서 아무것도 보지 못한 상태다.
  - 둘째 저장은 첫 세션이 커밋할 때까지 기다린 뒤, 오류 없이 `version_no=2, is_new=False`로 끝났다.
  - 결과는 다음과 같다. `tracks`의 행은 제목이 둘째 묶음의 값이고 `storage_key`는 `audio/track_a.mp3` 그대로다. 그리고 둘째 묶음이 `other.mp3`를 기준으로 만든 구간이 현재 버전이다.
- **왜 생기는가**: "이미 적재된 곡의 음원 파일 이름이 바뀌었는가"는 잠그지 않고 먼저 읽은 값(`find_loaded_tracks`)으로 검증에서 판정한다. 그런데 저장의 upsert(`ON CONFLICT (id) DO UPDATE`)는 `storage_key`를 견주지도 갱신하지도 않는다. 그래서 순서대로 올렸다면 `BUNDLE_INVALID`로 막혔을 묶음이 경합에서는 조용히 들어간다.
- **범위 판단**: testcase.md의 "판정하지 않는 것"과 ADR-065가 받아들인 경합은 "서로 다른 두 곡이 같은 음원 파일을 가리키는 묶음 둘이 동시에 올라와 한쪽이 500이 되는 것"뿐이다. 이 경우는 같은 곡이 서로 다른 음원을 가리키는 것이고, 500이 아니라 데이터가 어긋난 채 성공한다. 그래서 범위 안이다.
- **심각도**: sub-agent는 minor로 올렸다. 그러나 경합 경로에서 재현되는 결함이고, 결과가 묶음을 올린 사람이 알아챌 수 없는 데이터 어긋남이다. 그래서 major로 올렸다.
- 잠근 뒤에 키를 다시 읽어 견주는 방법도 된다. 어느 방법이든 TC-5.1.11처럼 두 세션을 겹쳐 돌리는 통합 테스트로 고정한다.

#### COR-3 상세

- **근거(실측)**: 네 차원(correctness, architecture, test coverage, behavioral)이 따로 찾았다.
  - `R2_ACCOUNT_ID`가 `"bad id"`, `"abc def"`, 앞에 공백이 붙은 값, 끝에 줄바꿈이 붙은 값, 300자 문자열이면 `boto3.session.Session().client(...)`가 `ValueError("Invalid endpoint")`를 던진다.
  - architecture 리뷰어는 이 설정에서 책 묶음의 `POST /api/admin/bundles`와 `GET /api/admin/tracks`가 모두 `500 INTERNAL_ERROR`인 것을 확인했다.
- **왜 생기는가**: `_create_client`는 `BotoCoreError`만 잡는다. `get_object_storage`는 만드는 데 성공해야 담아 두므로 요청마다 다시 실패한다. 그리고 `get_bundle_service`와 `get_track_inspection_service`는 음원을 쓰지 않는 길에서도 이 의존성을 먼저 푼다.
- **문서와의 관계**: `scripts/prod_env.py`는 빈 값만 거른다. ADR-064는 값이 "비어 있을 때"만 적었으므로 문자 그대로의 위반은 아니다. 다만 ADR-064의 근거("음원을 쓰지 않는 기능은 R2의 값 없이도 동작해야")와, step 4·13이 선언한 "만드는 일은 실패하지 않는다"와는 어긋난다.
- **심각도**: 계정 ID가 32자리 16진수이고 dotenv가 따옴표 없는 값의 앞뒤 공백을 떼므로, 실제로 겪을 가능성은 낮다. 그래서 minor로 둔다.
- TST-3(이 분기를 지나는 테스트가 없음)은 이 결함을 고칠 때 함께 닫힌다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | minor | `tests/infra/test_readme_track_sql.py:401`, `:409` | step15.md 금지사항(예시는 `0123456789abcdef0123456789abcdef`) | 정해진 예시가 아닌 32자리 16진수 `9f3c2a1b4d5e6f708192a3b4c5d6e7f8`가 `R2_ACCOUNT_ID=` 꼴로 공개 레포의 테스트에 들어갔다. 지어낸 값으로 보이지만, 실제 계정 ID와 다른지는 대조하지 못했다 (추정) | 사람이 실제 계정 ID가 아님을 확인하고, `"ab" * 16`처럼 누가 봐도 지어낸 값으로 바꾼다 | — |

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-2 | minor | `README.md:62`, `README.md:242`, `docs/API.md:723` | D-20 | 이 phase가 쓴 세 줄이 다른 문서의 정보를 다시 적는다. README:62는 CONFIGURATION 3.5절을, README:242는 4.2절을, API.md:723은 INFRA 3.3절의 CORS 규칙을 다시 적는다 | 사실 문장을 빼고 그 정보를 맡은 절로 링크만 둔다. README:242는 `tests/infra/test_readme_track_sql.py`의 단언도 함께 고친다 | — |
| ARC-3 | minor | `docs/CONFIGURATION.md:194` | D-42, CLAUDE.md "결정을 기록하는 규칙" | "`R2_`로 시작하는 네 값은 음악 묶음을 적재하는 Epic(E5)부터 필수입니다"는 변경 경위다. 최신 결정만 담아야 하는 문서에 이력이 들어갔다 | 이 문장을 지운다. 필수 값의 목록은 같은 줄의 앞부분에 이미 있다 | — |

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | major | `tests/music/test_repository.py:745-751`, `tests/support/statements.py:36` | TC-5.1.14, step2.md 반증 조건, E5 못 박을 것(문장 수) | 문장 기록기는 executemany를 한 번으로 센다. 그래서 벡터 저장을 서버에서 벡터마다 실행되는 executemany로 바꿔도 TC-5.1.14가 초록이다 | TC-5.1.14가 executemany가 하나도 없다고 단언하거나, executemany의 매개변수 묶음 수만큼 센다 | — |
| TST-2 | minor | `app/admin/tracks_router.py:131`, `tests/admin/test_tracks_router.py:751`, `tests/admin/test_tracks_router_integration.py:322` | TC-5.5.13, D-62 | 곡 하나 경로의 테스트는 모두 `is_excluded`가 `false`인 곡만 쓴다. 그래서 응답의 `is_excluded`를 `False`로 고정해도 102개가 초록이다 | `is_excluded`가 `true`인 곡을 넣고 `GET /api/admin/tracks/{track_id}`의 값이 `true`인지 단언한다 | — |
| TST-4 | minor | `phases/5-music-bundle/step6.md`, 커밋 `ce681bf` | DEVELOPMENT.md 4.1절 | step 6은 `app/admin/validation_common.py`에 넓어진 로직(기대하는 `bundle_type`과 `reason`의 낱말을 인자로 받음)을 만들었다. 그런데 RED 커밋이 없고, step 파일도 RED를 지시하지 않았다 | 소급할 수 없으므로 코드는 그대로 둔다. 다음 Epic의 step 설계부터 "로직을 옮기는 리팩터링 step도 RED를 남긴다"를 지킨다 | — |

#### TST-1 상세

- **근거(실측)**: test coverage 리뷰어가 복사본에서 벡터 저장을 `session.execute(insert(SegmentEmbeddingModel), list(chunk))`로 바꿨다. 이것은 SQLAlchemy 2.0의 관용적인 bulk 형태다.
  - 이때 `before_cursor_execute`는 `executemany=True`로 두 번만 불렸고, 한 번에 매개변수가 1,000개씩이었다.
  - asyncpg 방언은 RETURNING이 없는 INSERT를 DBAPI의 executemany로 넘기므로, 서버는 벡터마다 한 번씩 실행한다.
  - 그런데도 TC-5.1.14는 초록이었다. 곡마다 INSERT를 따로 보내는 반복문으로 바꾸면 빨갛게 바뀐다.
- **지금의 구현**: `app/music/repository.py:594`가 `insert(...).values(list(chunk))`로 여러 행을 한 문장에 담으므로 맞다. 결함은 테스트가 그럴듯한 리팩터링을 막지 못한다는 데 있다.
- **심각도**: TC-5.1.14가 요구한 "곡이나 구간마다 문장을 보내면 실패해야 한다"를 실제로는 보장하지 않는 가짜 초록이다. 그래서 sub-agent의 minor를 major로 올렸다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | major | `app/adapters/bundle.py:41`, `app/adapters/bundle.py:156`, `app/admin/service.py:188`, `app/admin/service.py:237` | E5 못 박을 것(책 묶음의 동작을 바꾸지 않는다), E5 S5.3, AI_CONTRACT §2 | 어댑터가 `bundle_type`과 상관없이 네 키의 JSONL을 모두 읽는다. 그래서 규격에 없는 키가 가리키는 파일이 없거나 깨져 있으면, 규격을 지킨 묶음이 그 필드를 "무시한 필드"로 알리면서 422로 거부된다 | 그 종류의 규격에 있는 파일에서 난 읽기 오류만 거부 사유로 센다(service가 거르거나, 어댑터가 종류에 맞는 키만 읽음). 책 묶음에 `files.tracks`가 있는 경우를 테스트로 고정한다 | COR-2 |
| BEH-3 | minor | `app/music/repository.py:253-257`, `app/core/ports.py:902` | API §4.12, E5 S5.5 못 박을 것 | `offset`이 64비트를 넘으면 `total_count: 0`을 낸다. API 4.12는 `total_count`가 `q`에 맞는 곡 전체의 수이고 `offset`과 상관없다고 적었다 | count 문장은 그대로 보내고 쪽만 비운다. 아니면 API §4.12에 이 예외를 적는다. 어느 쪽인지는 사람이 정한다 | — |

#### BEH-1 상세

- **근거(실측)**: behavioral과 correctness 리뷰어가 따로 재현했다.
  - 책 묶음: Epic 3의 정상 책 묶음의 manifest에 `files.tracks: "not-here.jsonl"`만 더하고 zip에는 그 파일을 넣지 않았다. 결과는 다음과 같다.
    - `ZipBundleReader`는 읽기 오류 하나(`not-here.jsonl`이 최상위에 없음)를 낸다.
    - `validate_book_bundle`은 오류 없이 `ignored_fields=[files.tracks]`를 낸다.
    - service는 둘을 합치므로(`service.py:188`) 422가 된다.
    - `main`에서는 `JSONL_FILE_KEYS`가 `("sentences", "scenes")`이므로 같은 묶음이 200과 무시한 필드 하나로 적재된다.
  - 음악 묶음: 음악 묶음에 `files.sentences: "notes.jsonl"`을 넣어도 같은 이유로 거부된다.
- **문서와의 관계**:
  - E5 Epic 전역의 "책 묶음의 적재 동작을 바꾸지 않는다"와 S5.3의 "책 묶음을 읽은 결과는 바뀌지 않습니다"를 어긴다.
  - AI_CONTRACT 2절의 "규격에 없는 필드가 들어 있어도 적재는 실패하지 않는다"와도 어긋난다.
  - step5.md는 "어댑터는 `bundle_type`을 보지 않는다"와 "책 묶음 결과 불변"을 함께 요구했는데, 이 입력에서 두 요구가 충돌한다. 그래서 해결 방법(service에서 거를지, 어댑터가 종류를 볼지)은 ADR-048의 "어댑터는 읽을 수 있는가만 판단한다"와 맞춰 고른다.
- COR-2(같은 결함을 correctness가 minor로 올린 것)는 여기에 합쳤다.

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | 규격에 없는 키가 가리키는 파일의 읽기 오류로 규격을 지킨 묶음이 거부됨(책 묶음 회귀) | BEH-1 | service의 오류 합치기나 어댑터의 키 고르기 한 곳과, 책·음악 묶음 테스트 둘 |
| 2 | 같은 새 곡을 다른 음원으로 담은 두 묶음의 경합에서 음원 불변이 깨짐 | COR-1 | upsert의 `where`와 갱신 수 확인 몇 줄, 두 세션 통합 테스트 하나 |
| 3 | 문장 수 테스트가 executemany를 한 번으로 셈 | TST-1 | TC-5.1.14에 단언 한두 줄(또는 기록기에 executemany 표시) |
| 4 | 형식이 틀린 R2 값이 음원을 쓰지 않는 경로까지 500으로 만듦 | COR-3 | 어댑터의 예외 처리 몇 줄과 회귀 테스트 |
| 5 | 곡 하나 응답의 `is_excluded`가 true인 경우를 보지 않음 | TST-2 | 테스트 하나 |
| 6 | 아주 큰 `offset`에서 `total_count`가 0 | BEH-3 | 사람이 방향을 정한 뒤 몇 줄(코드 또는 API.md 한 문장) |
| 7 | 곡 파일 훑기가 이벤트 루프에서 돎 | COR-4 | `asyncio.to_thread` 한 줄과 스레드 테스트 |
| 8 | README·API.md가 다른 문서의 정보를 다시 적음, CONFIGURATION의 이력 문장 | ARC-2, ARC-3 | 문서 문장 넷과 README 단언 하나 |
| 9 | 테스트의 계정 ID 꼴 값 | SEC-1 | 사람의 확인과 값 한 개 |
| 10 | step 6의 RED 커밋 없음 | TST-4 | 코드 변경 없음, 다음 Epic의 step 설계에 반영 |

## 이전 라운드 대조

1차 리뷰라서 대조할 이전 라운드가 없다.

## 잘 된 것 (재검증 불필요)

- testcase.md의 TC-5.1.1~TC-5.8.3이 모두 테스트에 있다. S5.3 하위 표 다섯의 행도 빠짐없이 옮겨졌고, "오류 하나"는 `(file, line_no)`가 정확히 하나인지로 센다.
- test coverage 리뷰어가 복사본에 틀린 구현을 넣어 보았다. S5.2에서 8가지, S5.4에서 5가지, S5.5·S5.6에서 13가지, S5.3·S5.7·S5.8에서 여럿을 넣었고, 위 TST-1·TST-2를 빼면 모두 빨갛게 바뀌었다.
- 음악 적재의 순서가 API 4.9절의 그림과 같다. 읽기·검증 오류가 있으면 음원 저장소에 요청하지 않고, 음원 저장소의 예외와 저장 중의 예외를 잡지 않아 500이 되며, 일부만 저장되는 길이 없다.
- `save_track_versions`는 곡 ID 순서로 잠근 뒤 `max(version_no)`를 읽는다. `RETURNING`의 키로 id의 짝을 맞추고, 1,000행 단위로 나눠 보내며, `created_at`·`storage_key`·`is_excluded`를 바꾸지 않는다. TC-5.1.11은 다른 연결로 잠금을 엇갈리게 만들어 교착을 실제로 확인한다.
- 마이그레이션 `7ef6be8f2470`과 `app/music/models.py`가 ARCHITECTURE 6절의 음악 영역과 컬럼, 타입, CHECK, UNIQUE, 부분 유니크 인덱스, CASCADE까지 같다. 벡터 컬럼은 차원을 고정하지 않았다.
- 관리자 곡 조회 세 경로는 라우터 단위로 `require_admin`을 걸어, 관문이 쿼리·번호 검증과 저장소 호출보다 먼저다. 공개 경로 목록은 바뀌지 않았다.
- `app/`에서 boto3·botocore를 import하는 곳은 `app/adapters/storage.py` 하나다. 서명은 `get_object`만, 요청은 `list_objects_v2`만 한다. boto3·botocore 로거를 WARNING으로 올린 방어가 실제 진입점의 로그 설정에서 동작하는 것을 security 리뷰어가 실측했다.
- 적재 응답은 `bundle_type`으로 갈리는 `oneOf`와 `discriminator`로 OpenAPI에 실렸다. 조회 응답의 필드가 API 4.12절 예시와 이름, 타입, nullable까지 같고, `app__`로 시작하는 스키마 이름이 없다.
- REAL 컬럼의 `valence`·`arousal`은 저장한 값의 가장 짧은 십진 표기로 나간다(Epic 4 BEH-1 전례). 조회의 문장 수는 목록 2, 곡 1, 버전 3으로 크기와 상관없고, 벡터 컬럼을 고르지 않는다.
- 새로 들어온 `# type: ignore`, `# noqa`가 없고, ruff·pyright·pytest 설정을 느슨하게 바꾸지 않았다. 새 설정값 여섯이 설정 클래스, CONFIGURATION 3.5·3.6절, `.env.example`에 모두 있다.
- step 0~5와 7~15는 RED 커밋이 구현보다 먼저이며, feat 커밋이 RED 테스트의 단언을 지운 곳이 없다.
- ADR-064가 대체한 로컬 저장소의 표현(`STORAGE_*`, `/api/dev/audio`)이 최신 문서들에 남아 있지 않다.

## 이 리뷰가 판정하지 않은 것

- `phases/5-music-bundle/MANUAL.md`의 점검(TC-5.6.14). compose로 띄운 서버에 Postman으로 보내는 요청과, 실제 R2에 서명된 주소로 보내는 Range·CORS·서명 변조 요청이다. T·E·G 항목은 TC-5.6.2/4/6/11~13과 TC-5.4.18이 이미 단언하므로, 사람에게 떠넘긴 미커버 항목은 없다고 보았다.
- PR을 합친 뒤에 확인하는 TC-5.6.15(운영 확인), TC-5.6.16(measure: 적재 시간과 버킷의 요청 수), TC-5.6.17(프론트엔드 화면의 재생).
- testcase.md의 "이 Epic에서 판정하지 않는 것" 전부. 예를 들어 서로 다른 두 곡이 같은 음원을 가리키는 묶음 둘의 동시 적재에서 한쪽이 500이 되는 것, `reason`의 문구, 실제 묶음의 적재 시간과 메모리가 여기에 든다.
- SEC-1의 값이 실제 계정 ID인지는 대조하지 않았다. 대조하려면 비밀값 파일을 읽어야 하기 때문이다. 사람이 확인한다.
- 기각한 sub-agent 지적 5건 (근거 불일치 1 · 범위 밖 0 · 중복 4)
  - 근거 불일치: ARC-4(`app/music/repository.py`가 `app/books/repository.py`의 도우미 다섯을 복사함). 기능 폴더 사이의 import를 막는 ARCHITECTURE 8절 안에서 고른 방법이고, 어긴 문서의 규칙이 없다. 리뷰어도 "위반 대상: 없음"이라고 적었다. 공유하는 표기 규칙은 `tests.books.test_repository_real`의 값을 다시 써서 테스트가 지킨다.
  - 중복: COR-2는 BEH-1에, ARC-1·BEH-2·TST-3은 COR-3에 합쳤다.

<!-- verdict: critical=0 major=3 minor=8 -->
