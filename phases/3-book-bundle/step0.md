# Step 0: settings-and-deps

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.2(T3.2.2), S3.5(T3.5.1)
- `docs/backlog/epic-3/testcase.md` — TC-3.2.10, TC-3.2.11, TC-3.5.12
- `docs/ADR.md` — **ADR-046**(Parquet를 pyarrow로 읽는다), **ADR-049**(받는 규격 버전 번호를 설정값으로 둔다)
- `app/core/config.py` — 설정 클래스. `login_session_ttl_hours`가 0보다 커야 하는 값을 선언하는 방식
- `tests/core/test_config.py` — 설정값의 기본값과 검증을 테스트하는 방식, `SETTING_FIELDS`
- `tests/infra/test_dependencies.py` — `pyproject.toml`의 의존성을 읽어 단언하는 방식
- `tests/core/test_ports.py` — `app/` 아래의 파일을 AST로 훑는 검출기와, 그 검출기 자체를 시험하는 방식
- `pyproject.toml`, `.env.example`(3.6절의 값은 이미 들어 있다)

## 작업

이 Epic의 뒤 step들이 쓸 설정값 세 개와 의존성 두 개를 먼저 넣는다. 이 step은 설정 클래스와 `pyproject.toml`만 다루며, 값을 쓰는 코드는 만들지 않는다.

### 1. 설정값 — `app/core/config.py`

설정 클래스에 아래 세 값을 더한다. 이름, 뜻, 기본값은 CONFIGURATION.md 3.6절에 있다.

| 속성 | 환경변수 | 기본값 | 검증 |
| --- | --- | --- | --- |
| `bundle_max_size_mb: int` | `BUNDLE_MAX_SIZE_MB` | `30` | 1 이상 |
| `bundle_max_uncompressed_size_mb: int` | `BUNDLE_MAX_UNCOMPRESSED_SIZE_MB` | `100` | 1 이상 |
| `book_bundle_schema_version_no: int` | `BOOK_BUNDLE_SCHEMA_VERSION_NO` | `1` | 1 이상 |

- `0`이나 음수는 설정을 만드는 순간 검증 오류가 나야 한다.
- `MUSIC_BUNDLE_SCHEMA_VERSION_NO`는 설정 클래스에 넣지 마라. 이유: 음악 묶음을 적재하는 Epic(E5)에서 넣기로 했고(ADR-049), `.env.example`에 그 줄이 있어도 설정 클래스는 모르는 값을 무시한다.
- MB를 바이트로 바꾸는 계산은 이 파일에 넣지 않는다. 값을 쓰는 step이 `× 1024 × 1024`로 계산한다.

테스트는 `tests/core/test_config.py`에 더한다(TC-3.2.10, TC-3.5.12). `SETTING_FIELDS`도 맞춘다.

### 2. 의존성 — `pyproject.toml`, `uv.lock`

`uv add pyarrow python-multipart`로 운영 의존성에 두 패키지를 넣는다.

- `pyarrow`는 묶음의 Parquet 파일을 읽는 데 쓴다(ADR-046). `python-multipart`는 FastAPI가 `multipart/form-data` 요청을 읽는 데 필요하다.
- `pandas`와 `numpy`를 의존성에 직접 넣지 마라. 이유: ADR-046. pyarrow가 스스로 끌고 오는 것은 상관없다.
- 네트워크가 막혀 설치할 수 없거나 이 Python 버전의 pyarrow 휠이 없으면, 다른 방법을 찾지 말고 `blocked`로 적고 멈춘다.

### 3. 의존성과 import 위치의 테스트 — `tests/infra/test_dependencies.py`

- `pyarrow`와 `python-multipart`가 운영 의존성(`[project].dependencies`)에 있다. 개발 의존성에만 있으면 실패한다.
- `pandas`와 `numpy`가 운영 의존성과 개발 의존성 어디에도 직접 적혀 있지 않다.
- **TC-3.2.11**: `app/` 아래의 모든 Python 파일을 AST로 훑어, `pyarrow`를 import하는 파일이 `app/adapters/bundle.py` 말고는 없다. 지금은 그 파일이 아직 없으므로 "import하는 파일의 집합이 `{app/adapters/bundle.py}`의 부분집합"으로 단언한다.
- import를 찾는 검출기는 `import pyarrow`, `import pyarrow.parquet as pq`, `from pyarrow import parquet`, `from pyarrow.parquet import read_table`, 함수 안에서의 import를 모두 찾아야 한다. `tests/core/test_ports.py`가 하듯이, 검출기 자체를 예시 소스로 시험하는 테스트를 함께 둔다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_config.py tests/infra/test_dependencies.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 세 설정값의 검증을 빼서 `0`이나 `-1`을 받아도 초록이면 TC-3.2.10, TC-3.5.12가 틀렸다.
- 기본값을 `30`, `100`, `1`이 아닌 값으로 두어도 초록이면 틀렸다.
- `pyarrow`를 개발 의존성에만 넣어도 초록이면 틀렸다.
- import 검출기가 `from pyarrow.parquet import read_table`이나 함수 안의 import를 놓쳐도 검출기의 테스트가 초록이면 TC-3.2.11이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"`
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 설정값을 쓰는 코드(어댑터, service, router)를 이 step에서 만들지 마라. 이유: 뒤의 step의 일이다.
- 레포 최상위의 `.env`, `.env.local`, `.env.prod`를 읽거나 만들거나 고치지 마라. 이유: 개발자의 비밀값이 든 파일이며, 무인 세션은 비밀값에 닿지 않는다(HARNESS.md).
- `docs/`의 문서를 고치지 마라. 이유: 설정값의 뜻과 기본값은 CONFIGURATION.md에 이미 확정돼 있다. 문서와 어긋나는 것을 발견하면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
