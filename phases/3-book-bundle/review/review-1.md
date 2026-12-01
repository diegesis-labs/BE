# Epic 3 코드 리뷰 — 1차

대상 `feat-3-book-bundle` · `main...HEAD` (66파일, +14055/-286) · 커밋 `5e108f8..bb8f02e`
리뷰 일시 2026-12-01 · 차원별 모델 correctness=opus, security=opus, architecture=opus, test-coverage=opus, behavioral=opus (diff가 1,000줄을 넘고, security는 zip 적재·관리자 관문·SQL을, architecture는 `app/core/ports.py`·`app/main.py`·`pyproject.toml`을 건드려 모두 opus로 올렸다)
근거 문서: `docs/backlog/epic-3/` · `docs/DEVELOPMENT.md` · `docs/ARCHITECTURE.md` · `docs/ADR.md`(ADR-041~049) · `docs/API.md` 4.9절 · `docs/AI_CONTRACT.md` 2·4·5·6절 · `docs/CONFIGURATION.md` 3.6절 · `phases/3-book-bundle/step*.md`

## 종합 판정

| 차원 | critical | major | minor | 판정 |
|---|---|---|---|---|
| correctness | 0 | 1 | 2 | ⚠️ |
| security | 0 | 1 | 2 | ⚠️ |
| architecture | 0 | 0 | 4 | ✅ |
| test coverage | 0 | 2 | 2 | ⚠️ |
| behavioral | 0 | 0 | 2 | ✅ |
| **합계** | **0** | **4** | **12** | |

판정: critical 있으면 ❌ · major만 있으면 ⚠️ · minor 이하면 ✅ · 차원이 안 돌았으면 `미완`

**phase를 닫아도 되는가**: major 4건(SEC-1, COR-1, TST-1, TST-2)을 닫은 뒤에 닫을 수 있다. critical은 없다. 일부만 저장되는 경로와 관리자 관문을 건너뛰는 경로는 다섯 차원 모두 찾지 못했다.

## 실측

| 명령 | 결과 |
|---|---|
| `ruff check` | exit 0 — 위반 0 |
| `ruff format --check` | exit 0 — 138파일 |
| `pyright` | exit 0 — 오류 0, 경고 0 |
| `pytest` | exit 0 — 2015개 통과, 건너뜀 0, xfail 0 (75.47s). 통합 테스트(testcontainers)도 실제로 돌았다. 경고 1(starlette TestClient의 deprecation) |

orchestrator가 직접 재현한 것: SEC-1. 546바이트 zip(bzip2 항목, 목차 크기 100B, 실제 0으로 512MiB)을 `ZipBundleReader(상한 100MB)`에 넣자 최대 RSS가 63MB에서 1,109MB로 올랐다(0.4s).

## 결함

### correctness

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| COR-1 | major | `app/admin/validation.py:1131`, `app/books/repository.py:129`, `app/books/repository.py:152`, `app/books/repository.py:177` | ADR-044, AI_CONTRACT §2, E3 못 박을 것(로그) | U+0000이나 짝 없는 서로게이트가 든 문자열(문장 text, 제목, 캡션, 장면 id 등)이 검증을 통과한다. 그 뒤 저장에서 DB 오류가 나 위치 없는 500으로 끝나고, 캡션의 앞 40자가 에러 로그에 남는다 | 저장하는 모든 문자열 필드에서 NUL이나 UTF-8로 인코딩되지 않는 글자를 그 줄과 필드의 BUNDLE_INVALID로 거부한다 | SEC-3 |
| COR-2 | minor | `app/adapters/bundle.py:105`, `app/adapters/bundle.py:180`, `app/admin/validation.py:933`, `app/core/errors.py:156` | API §4.9 | manifest의 파일 이름이나 JSON 키에 짝 없는 서로게이트가 있으면 `BundleError.file`, `reason`, `IgnoredField.field`에 그대로 실려 422 또는 200 대신 500이 된다(실측) | 이름과 키도 `_show`처럼 backslashreplace로 담거나, 인코딩되지 않는 이름을 manifest.json 오류로 낸다 | |
| COR-3 | minor | `app/adapters/bundle.py:262`, `app/core/ports.py`(`VectorRow.embedding`) | E3 S3.2 못 박을 것(어댑터는 규격을 검사하지 않음), E3 못 박을 것(오류를 모두 모음), TC-3.3.5 | embedding이 null인 행이 하나라도 있으면 어댑터가 벡터 파일 전체를 읽지 못한 것으로 친다. 같은 파일의 다른 오류(NaN, 차원, 빠진 장면)가 가려지고, reason에 장면 ID가 없다(실측) | 목록이 아닌 행도 VectorRow로 넘기고, 판정은 `_check_vector`의 기존 갈래에 맡긴다 | BEH-2 |

#### COR-1 상세

- **재현**: correctness agent가 `/tmp/claude-review-3bb/cor_strings.py`로 재현했다(testcontainers DB). 문장 text `"a\u0000b"`·`"a\ud800b"`, 제목 `"t\u0000"`, 캡션 `"c\udfff"`, 장면 id `"s\u00001"`의 다섯 경우 모두 결과가 같았다. `ZipBundleReader`와 `validate_book_bundle`은 오류 없이 책을 돌려줬고, `save_book_version`은 DBAPIError를 냈다.
- **결과**: 트랜잭션은 되돌려지므로 일부만 저장되지는 않는다. 다만 텍스트팀은 문장 수만 개 가운데 어디를 고쳐야 할지 알 수 없다. PDF나 OCR에서 뽑은 본문에는 NUL이 섞이기 쉽다.
- **SEC-3을 여기에 합쳤다**: 서로게이트가 든 캡션은 asyncpg의 DataError 메시지에 인자 repr의 앞 40자가 직접 실린다. 그래서 `hide_parameters=True`로도 막히지 않고, `app/core/errors.py:232`의 `logger.exception`이 그 메시지를 남긴다(security agent가 실측, `/tmp/claude-review-3bb/test_sec_surrogate.py`). 문장 text(JSONB)와 NUL은 PG 오류에 값이 실리지 않았다. 원인과 고치는 자리가 COR-1과 같다.

### security

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| SEC-1 | major | `app/adapters/bundle.py:162`, `app/adapters/bundle.py:164`, `app/adapters/bundle.py:12` | E3 못 박을 것(푼 크기를 확인하기 전에 풀지 않음), ADR-045 | bzip2·LZMA·Zstandard 항목은 목차 크기를 작게 적어도 zipfile이 읽은 압축 덩어리를 끝까지 푼 뒤에 자른다. 수백 바이트짜리 묶음 하나로 인스턴스의 메모리를 GB 단위로 쓴다(실측) | `_extract`에서 `archive.open` 전에 `info.compress_type`이 STORED·DEFLATED가 아니면 그 파일의 오류로 거부하고, bzip2 회귀 테스트를 더한다 | |
| SEC-2 | minor | `app/adapters/bundle.py:254`, `app/adapters/bundle.py:255`, `app/adapters/bundle.py:256` | ADR-045의 취지, E3 못 박을 것(작게 압축된 큰 파일) | Parquet 안쪽의 압축과 사전 인코딩은 zip 목차의 크기 상한 밖에 있다. 1KB 남짓한 벡터 파일이 `to_pylist`에서 실수 수천만 개로 펼쳐진다(실측: 839B에서 RSS +440~870MB) | 읽기 전에 `parquet.metadata`의 행 수와 embedding 열의 값 수를 남은 예산과 견주고, 넘으면 그 파일의 오류로 낸다 | COR-4 |
| SEC-4 | minor | `app/adapters/bundle.py:151`, `app/adapters/bundle.py:180` | 없음 | `_unique_names`가 목록에서 `in`을 쓰고, `_missing_reason`이 이름마다 모든 항목을 훑는다. 그래서 manifest에 적힌 이름 수에 따라 시간이 이차로 는다(실측: 2만 개에서 1.3s). 스레드는 취소되지 않는다 | `dict.fromkeys`를 쓰고, 항목의 basename 집합을 한 번만 만든다 | |

#### SEC-1 상세

- **원인**: CPython 3.14의 `zipfile.ZipExtFile._read1`은 DEFLATED에서만 `decompress(data, max_length)`를 쓴다. 나머지 방식에서는 `decompress(data)`로 끝까지 푼 뒤에 `data[:self._left]`로 자른다. orchestrator가 소스로 확인했다.
- **어댑터의 docstring과 어긋난다**: 12~14줄은 "항목을 읽을 때에도 목차에 적힌 크기보다 많이 풀지 않는다"고 적었다. 이 말은 DEFLATED와 STORED에서만 참이다. `app/` 어디에도 `compress_type`을 보는 코드가 없다.
- **테스트가 보지 못한 이유**: 기존 테스트(`tests/adapters/test_bundle.py:295` 부근)는 deflate로만 크기를 거짓으로 적는다.
- **심각도**: 관리자 관문 뒤라서 관리자(또는 관리자의 쿠키를 훔친 사람)만 발동할 수 있다. 하지만 이 phase가 만든 방어("작게 압축된 큰 파일로 메모리를 바닥내는 공격을 막는다")를 정면으로 무너뜨리고, 서버가 죽으면 모든 사용자가 영향을 받는다. 그래서 major로 둔다.

### architecture

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| ARC-1 | minor | `app/books/models.py:91`, `app/admin/validation.py`(`_chapter_content`), `docs/ARCHITECTURE.md:389` | ARCHITECTURE §6 | `ChapterModel.content`는 `list[...]`로 선언됐는데, 실제로 저장하는 값은 `{"paragraphs": [...]}`(객체)다. §6의 "그 모양은 4.6절의 `paragraphs`와 같습니다"는 배열로 읽힌다 | 최상위 모양을 사람이 정한다. 그다음 모델의 타입과 §6의 문구를 그 모양에 맞춘다 | BEH-3 |
| ARC-2 | minor | `app/admin/router.py:141`, `app/admin/router.py:144` | API §6.4(서버가 생긴 뒤의 세부 형식은 `/api/openapi.json`이 기준) | 요청 본문을 `openapi_extra`로 적은 탓에 errors.py의 훅이 다른 입력 경로에 싣는 400 `ValidationErrorResponse`가 이 경로에는 빠졌다. `BUNDLE_INVALID`의 detail 형식(`{file, line_no?, reason}`)도 문서에 없다(실측: responses가 200 하나뿐이다) | 경로의 `responses=`에 400과 422(BUNDLE_INVALID의 detail 스키마)를 싣고 그것을 단언한다 | |
| ARC-3 | minor | `docs/ARCHITECTURE.md:479`, `docs/ARCHITECTURE.md:481` | D-42, ARCHITECTURE §8 | §8의 포트 표에 이 phase가 만든 `BookStore`(구현체 `BooksRepository`)가 없다. docs 전체에 `BookStore`라는 이름이 없다 | 표에 `BookStore` 행을 더한다 | |
| ARC-4 | minor | `docs/backlog/epic-3/testcase.md:34`, `docs/backlog/epic-3/testcase.md:35` | D-17, GLOSSARY("세션"을 단독으로 쓰지 않음) | TC-3.1.10은 "첫 세션", "둘째 세션"이라고 쓰고, TC-3.1.11은 "책을 저장한 세션"이라고 쓴다 | "데이터베이스 세션"으로 한정한다 | |

#### ARC-1 상세

- **어긋난 경위**: step1(모델)은 §6을 배열로 읽었고, step2·step6(`phases/3-book-bundle/step2.md:74`, `step6.md:74`)은 `{"paragraphs": [...]}`로 지시했다. 두 쪽이 끝내 맞춰지지 않았다.
- **타입 검사가 걸린다**: pyright로 보면 `row.content["paragraphs"]`가 타입 오류다. E4가 모델의 표기나 §6을 믿고 읽으면 틀린다.
- **지금 정해야 하는 이유**: PR을 합친 뒤 TC-3.6.6으로 운영에 예시 책을 올리면, 이 모양이 데이터로 굳는다.
- **기록할 곳**: 데이터 모델의 결정이다. 그래서 모양을 정하면 CLAUDE.md의 규칙에 따라 ADR.md에 기록할 대상인지를 함께 판단한다.

#### ARC-2 정정

sub-agent는 "400, 413, 422가 모두 문서에 없다"고 올렸다. 그런데 기존 경로(`/api/me` 등)도 401·403을 OpenAPI에 싣지 않는다. 그래서 관례와 어긋나는 것은 두 가지로 줄였다. 다른 입력 경로에는 있는 400이 이 경로에만 빠진 것, 그리고 프론트엔드가 오류 목록의 타입을 만들 근거인 422의 형식이 없는 것이다.

### test coverage

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| TST-1 | major | `tests/adapters/test_bundle.py:657`, `tests/adapters/test_bundle.py:701` | TC-3.2.8, E3 못 박을 것(디스크에 풀지 않음) | TC-3.2.8의 테스트는 extract 가짜와 "끝난 뒤 새 파일이 없다"는 스냅숏만 본다. 그래서 manifest의 항목을 임시 폴더에 썼다가 지우는 구현이나 Parquet를 임시 파일로 읽는 구현도 초록이다(실측: 돌연변이에서 1883개 통과) | read()가 도는 동안 `open`·`os.open`·`tempfile`의 생성 함수를 부르면 실패하는 가짜로 바꾼다 | |
| TST-2 | major | `tests/admin/test_service.py:211`, `tests/admin/test_service.py:238`, `app/admin/service.py:86` | AI_CONTRACT §5, API §4.9, DEVELOPMENT.md 반드시 지킬 규칙 5 | "manifest는 읽었고 읽기 오류만 있다"는 경로(적힌 파일이 없음, Parquet가 깨짐)를 service나 경로 수준에서 보는 테스트가 없다. `if validation.errors:`로 바꿔 422가 500이 되어도 초록이다(실측: 467개 통과) | reader가 manifest_read=True와 읽기 오류만 돌려주는 service 케이스와, 적힌 파일이 빠진 zip을 올리는 통합 케이스를 더한다 | |
| TST-3 | minor | `app/main.py:56`, `tests/admin/test_router_integration.py` | API §4.9, AI_CONTRACT §5 첫 항목 | `create_app()`이 푼 크기 상한이 걸린 reader를 끼우는지 보는 테스트가 없다. 상한을 2^62로 바꿔도 초록이다(실측) | `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB=1`로 둔 앱에 1MiB+1의 zip을 올려 422와 `file: ""`를 단언한다 | |
| TST-4 | minor | `tests/admin/test_service.py:257`, `tests/admin/test_validation.py:965` | TC-3.3.6, E3 못 박을 것(오류 수를 자르지 않음) | "자르지 않음"을 service에서는 150개, 검증에서는 300개로만 본다. `[:200]`으로 자르는 service도 초록이다(실측) | service 경로에도 오류가 수백 개를 넘는 묶음을 지나가게 하고, 흔한 상한(1000)을 넘는 수로 한 번 더 본다 | |

#### TST-2 상세

돌연변이를 넣어도 저장은 일어나지 않는다. `validation.book`이 None이라 RuntimeError가 나기 때문이다. 하지만 텍스트팀은 어느 파일이 빠졌는지 담긴 422 대신 detail 없는 500을 받는다. TC-3.4.3은 읽기 오류와 검증 오류를 언제나 함께 넣고, TC-3.4.4는 manifest를 읽지 못한 경우만 본다. 그래서 둘 사이의 경로가 비어 있다.

### behavioral

| ID | 심각도 | 위치 | 위반 | 문제점 | 해결 제안 | 연관 |
|---|---|---|---|---|---|---|
| BEH-1 | minor | `app/admin/service.py:86`, `app/adapters/bundle.py:97` | E3 S3.3 못 박을 것(받을 수 없는 종류·버전은 manifest.json의 오류 하나로 끝냄), API §4.9 동작 순서의 Note | 어댑터는 종류와 버전을 판정하기 전에 적힌 파일을 모두 읽고, service는 그 읽기 오류를 검증 오류 앞에 붙인다. 그래서 받을 수 없는 종류·버전의 묶음에도 다른 파일의 오류가 함께 나간다(실측: 오류 2개) | 검증이 종류·버전 오류로 멈췄으면 service가 읽기 오류를 버리고 그 오류 하나만 응답한다. 이 경우를 service 테스트로 재현한다 | |
| BEH-4 | minor | `scripts/make_sample_bundles.py:124`, `scripts/make_sample_bundles.py:527` | 없음(TC-3.6.6이 막힐 위험) | 장면 하나를 문단 3개로 묶고 장면이 3개 미만인 책이 하나라도 있으면 입력 전체를 거부한다. 견본 한 권이 짧으면 세 권 모두 만들어지지 않는다. S3.6의 최소 조건은 문단 4개로도 채울 수 있다 (추정) | 머지 전에 실제 `samples/books.json`으로 한 번 돌려 보거나, 문단이 모자라면 장면에 담는 문단 수를 줄인다 | |

## 수정 우선순위

| # | 결함 | ID | 규모 |
|---|---|---|---|
| 1 | bzip2·LZMA·Zstandard 항목이 푼 크기 상한을 우회 | SEC-1 | `_extract`에 압축 방식 확인 몇 줄과 회귀 테스트 하나 |
| 2 | NUL·서로게이트 문자열이 검증을 통과해 500이 나고 캡션이 로그에 남음 | COR-1 (SEC-3 포함) | 문자열 검사 도우미 하나를 `_required_str`와 tags·mentioned_tracks에 걸고, 필드별 테스트를 더한다 |
| 3 | 읽기 오류만 있는 묶음의 422를 지키는 테스트가 없음 | TST-2 | service 테스트 3~4개와 통합 테스트 1개 |
| 4 | 디스크에 썼다가 지우는 구현을 TC-3.2.8이 잡지 못함 | TST-1 | 기존 두 테스트에 금지 가짜를 더한다 |
| 5 | Parquet 안쪽의 압축이 메모리 상한 밖에 있음 | SEC-2 | 메타데이터로 값의 수를 미리 보는 10~20줄 |
| 6 | null 행 하나가 벡터 파일의 다른 오류를 가림 | COR-3 | 포트 타입을 넓히고 어댑터 몇 줄을 고치며, 검증 테스트는 이미 있는 갈래를 쓴다 |
| 7 | 받을 수 없는 종류·버전에도 읽기 오류가 함께 나감 | BEH-1 | service 분기 하나와 테스트 |
| 8 | 서로게이트가 든 파일 이름·키로 500 | COR-2 | 이름을 담는 세 곳에 escape를 건다 |
| 9 | `content`의 최상위 모양 | ARC-1 | 사람이 판단한 뒤 모델의 타입 한 줄과 §6의 문구 한 줄 |
| 10 | OpenAPI의 400·422 | ARC-2 | `responses=`와 테스트 하나 |
| 11 | 조립된 앱의 푼 크기 상한, 자르지 않음의 테스트 | TST-3, TST-4 | 테스트 각 1~2개 |
| 12 | 이름 처리의 이차 복잡도 | SEC-4 | 두 줄 |
| 13 | 문서의 포트 표, "세션" 단독 사용 | ARC-3, ARC-4 | 문서 각 한 줄. 결정이 아니므로 ADR과 DECISIONS에는 기록하지 않는다 |
| 14 | 실제 견본으로 예시 묶음 만들기 | BEH-4 | 사람이 TC-3.6.6 전에 한 번 돌려 본다 |

## 이전 라운드 대조

1차이므로 해당 없음.

## 잘 된 것 (재검증 불필요)

- **트랜잭션 경계**: 422, 저장 중의 예외, 응답 직렬화 실패가 모두 롤백되며, 일부만 저장되는 경로가 없다(COR-2 (B)의 직렬화 실패 뒤 행 0개 실측).
- **관리자 관문**: 본문보다 먼저 돈다(`dependencies=[Depends(require_admin)]`, 본문 매개변수 없음). raw ASGI 테스트가 관리자가 아니면 receive를 부르지 않는 것까지 단언한다. 관문보다 먼저 본문을 읽게 하는 돌연변이는 실패했다.
- **출처 확인**: 앱 전체의 미들웨어가 관문 앞에서 확인한다. 이 경로는 공개 경로 목록에 없다.
- **동시 적재**: `INSERT ... ON CONFLICT DO UPDATE`로 books 행을 잠근 뒤 max+1, is_current 내림, INSERT의 순서로 간다. 잠금 전에 max를 읽게 하면 TC-3.1.10이 새 책과 기존 책 모두에서 실패한다(돌연변이 실측).
- **커밋하지 않는 repository**: repository가 커밋하게 바꾸면 TC-3.1.11과 TC-3.5.8이 실패한다. TC-3.5.8은 실제 repository로 저장한 뒤 실패시킨다.
- **일괄 INSERT**: insertmanyvalues의 1000행 경계를 넘긴 2500장면×2모델에서도 벡터가 맞는 장면과 모델에 붙었다(실측).
- **모델과 마이그레이션**: alembic `compare_metadata`로 대조한 차이가 0건이다. 6개 테이블의 제약, 인덱스, CASCADE가 §6과 맞는다. 벡터 컬럼은 `VECTOR()`이고 차원을 고정하지 않았다.
- **의존 방향과 import 경계**: admin의 service와 검증은 SQLAlchemy, `app/books/`, `app/adapters/`를 import하지 않는다. pyarrow를 import하는 곳은 어댑터 하나다. core는 기능 폴더를 import하지 않는다. 새 `noqa`와 `type: ignore`는 0건이다.
- **AI_CONTRACT §5의 책 묶음 항목**: 모두 구현돼 있다. 따라 나오는 오류를 막는 자리마다 근원 오류가 반드시 있다.
- **정규화 수치**: 극단값(1.7e308, 5e-324)에서도 넘침이나 0 나눗셈이 없다. 경계 0.001은 돌연변이로 지켜진다.
- **API §4.9의 응답과 순서**: 200의 빈 목록, 422의 line_no 생략, 413과 400의 code·message, 관문→400→413→읽기→모델 조회→검증→저장의 순서가 계약과 같다. Content-Length만 믿게 하는 돌연변이는 chunked 케이스를 포함해 실패했다.
- **TDD 순서**: step0~10 모두 RED 커밋이 구현 커밋보다 앞에 있다. 뒤 step에서 고친 테스트는 강화하는 방향이었다.
- **TC 번호**: TC-3.1.1~3.7.2가 모두 테스트에 있다(3.6.6·3.6.7은 범위 밖). skip과 xfail은 없다.
- **예시 묶음 스크립트**: 다른 해시 시드와 다른 가짜 시각에서도 바이트까지 같은 zip이 나온다. 네트워크, DB, app/에 닿지 않는다.
- **README의 SQL**: 테스트가 README를 읽어서 실행하고, README를 틀리게 바꾸면 테스트가 실패한다.
- **설정 3곳**: 새 설정 3개가 설정 클래스, CONFIGURATION 3.6절, `.env.example`에 일치한다. `MUSIC_BUNDLE_SCHEMA_VERSION_NO`는 문서대로 E5에서 클래스에 넣는다.

## 이 리뷰가 판정하지 않은 것

- `testcase.md`의 "이 Epic에서 판정하지 않는 것": 음악 묶음 적재(E5), 적재된 책의 조회(E4), `mentioned_tracks`의 실재, 캡션과 장면 분할의 품질, reason의 문구, 목록 안의 순서, Parquet의 여분 열, 적히지 않은 여분 파일, 빈 제목과 빈 캡션, 장편 적재의 시간과 메모리, 프론트엔드의 화면과 호스팅, 삭제·모델·dry_run API가 없는 것.
- TC-3.6.6(manual)과 TC-3.6.7(measure)은 PR을 합친 뒤 운영에서 사람이 확인한다. 이 phase에는 `MANUAL.md`가 없다(E3 문서의 "끝나는 조건").
- **COR-5 (기각, 범위 밖)**: 저장할 때 pgvector가 벡터를 글자로 바꾸는 일이 이벤트 루프에서 돈다. 3000×512 벡터에 0.46s가 걸렸다(실측). S3.4의 못 박을 것은 읽기와 검증만 스레드로 빼라고 요구하며, 적재 시간과 부하는 측정 항목이다. 다른 요청이 막히는지는 위치 알림이 생기는 Epic(E6)에서 동시 요청과 함께 보고, TC-3.6.7을 잴 때 묶음 크기와 함께 확인한다.
- **BEH-4의 실제 영향**: 로컬에 프론트엔드의 견본 본문이 없어 확인하지 못했다. behavioral agent가 `gh api`로 받으려 했으나 인증 실패(401)로 아무것도 받지 못했다.
- **기각한 sub-agent 지적 5건** (근거 불일치 0 · 범위 밖 1 · 중복 4):
  - 범위 밖: COR-5
  - 중복: COR-4(SEC-2로), SEC-3(COR-1로), BEH-2(COR-3로), BEH-3(ARC-1로)
  - 문구를 정정해 실은 것: ARC-2

<!-- verdict: critical=0 major=4 minor=12 -->
