# Step 4: bundle-adapter

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.2(T3.2.2와 "못 박을 것")
- `docs/backlog/epic-3/testcase.md` — 문서 머리의 "정상 묶음", TC-3.2.1 ~ TC-3.2.9, TC-3.2.11
- `docs/AI_CONTRACT.md` 2절(공통 규칙: 묶음의 형식, 푼 크기의 상한), 4절(책 묶음의 파일), 5절
- `docs/API.md` 4.9절 — 오류 항목의 형식
- `docs/ADR.md` — **ADR-045**(푼 크기의 상한), **ADR-046**(pyarrow), **ADR-048**(어댑터는 읽는 데까지만)
- `app/core/ports.py` — `BundleReader`, `ReadBundle`, `JsonLine`, `VectorRow`, `BundleError`와 그 독스트링의 약속
- `app/core/config.py` — `bundle_max_uncompressed_size_mb`
- `app/adapters/google.py` — 어댑터를 쓰는 방식과 `from_settings`
- `tests/adapters/test_google.py` — 어댑터의 테스트를 두는 방식
- `tests/support/bundles.py`, `tests/support/test_bundles.py` — `BundleDraft`, `normal_bundle()`
- `tests/infra/test_dependencies.py` — pyarrow를 import하는 파일을 찾는 테스트(TC-3.2.11)

## 작업

zip 파일의 바이트를 `ReadBundle`로 읽는 어댑터를 만든다. 이 어댑터가 하는 판단은 "읽을 수 있는가"뿐이다.

### 1. 어댑터 — `app/adapters/bundle.py`

```python
class ZipBundleReader:
    """BundleReader(app/core/ports.py)를 구조적으로 만족한다."""
    def __init__(self, *, max_uncompressed_bytes: int) -> None: ...

    @classmethod
    def from_settings(cls, settings: Settings) -> "ZipBundleReader": ...   # MB × 1024 × 1024

    def read(self, data: bytes) -> ReadBundle: ...
```

`read`의 순서:

1. 바이트를 zip으로 연다(메모리에서). 열 수 없으면 `file`이 `""`인 오류 하나를 담아 돌려준다.
2. zip의 목차에 적힌 **푼 크기**(압축된 크기가 아니다)를 모든 항목에 대해 더한다. 합이 상한을 넘으면 `file`이 `""`인 오류 하나를 담아 돌려주고, 어떤 파일도 풀지 않는다. 합이 상한과 같으면 받는다.
3. 최상위의 `manifest.json`을 읽어 JSON으로 푼다. 없거나 JSON이 아니면 `file`이 `manifest.json`인 오류 하나를 담아 돌려준다(`manifest_read`는 거짓). 폴더 안의 `manifest.json`은 최상위의 것이 아니다.
4. 읽은 `manifest`의 `files`에서 읽을 파일의 이름을 꺼낸다. `files.sentences`와 `files.scenes`는 JSONL이고, `files.embeddings`의 값들은 벡터 파일이다. **모양이 기대와 다르면 꺼낼 수 있는 것만 꺼내고 오류를 내지 않는다**(`manifest`가 객체가 아님, `files`가 객체가 아님, 이름이 문자열이 아님). 그것을 오류로 올리는 것은 검증 로직이다(TC-3.2.9).
5. 파일마다 읽는다. 묶음에 없는 파일은 그 `file`의 오류다. 한 파일을 읽지 못해도 나머지 파일은 읽는다.
   - JSONL: UTF-8로 읽어 줄마다 JSON으로 푼다. `line_no`는 첫 줄이 1이고 빈 줄도 센다. 빈 줄(공백뿐인 줄)은 오류가 아니며 건너뛴다. JSON이 아닌 줄은 그 `line_no`의 오류이고, 나머지 줄은 계속 읽는다. UTF-8로 읽을 수 없으면 그 파일의 오류(`line_no` 없음)다.
   - 벡터 파일: pyarrow로 Parquet를 읽는다. Parquet가 아니거나 `id` 열이나 `embedding` 열이 없으면 그 파일의 오류(`line_no` 없음)다. 행마다 `VectorRow(id=..., embedding=[...])`로 돌려주며, `embedding`은 32비트 실수의 목록과 64비트 실수의 목록을 모두 받아 Python의 실수 목록으로 준다. 다른 열은 무시한다.

못 박을 것:

- **예외를 던지지 않는다.** `zipfile`, `json`, `pyarrow`, 디코딩의 예외가 `read` 밖으로 나가면 안 된다. 읽지 못한 것은 모두 `BundleError`로 돌려준다.
- **디스크에 풀지 않는다.** `extract`, `extractall`을 부르지 않고, 임시 파일을 만들지 않으며, zip 안의 파일 이름을 파일시스템의 경로로 쓰지 않는다. 이름은 zip 안에서 항목을 찾는 열쇠로만 쓴다. 이유: `../`가 든 이름으로 서버의 파일을 덮어쓰는 공격을 원천적으로 없앤다.
- **푼 크기를 확인하기 전에 어떤 항목도 열지 않는다.** 이유: 작게 압축된 큰 파일로 메모리를 바닥내는 공격을 막는다(ADR-045). 그리고 항목을 읽을 때 목차에 적힌 크기보다 많이 풀리지 않게 한다(읽는 양에 상한을 두거나, 풀린 양이 적힌 크기와 다르면 그 파일의 오류로 한다).
- **규격을 검사하지 않는다.** 필수 필드, 값의 타입과 범위, 참조, 벡터의 차원과 값은 보지 않는다. `manifest.json`에 적히지 않은 파일은 읽지 않으며 오류도 아니다.
- 읽지 못한 파일은 `jsonl_files`와 `vector_files`에 키를 넣지 않는다. 읽지 못한 줄은 그 파일의 줄 목록에서 뺀다(`ports.py`의 약속).
- `reason`은 무엇을 읽지 못했는지 알려 주는 한국어 문장이다. 묶음의 본문(문장, 캡션)을 `reason`에 통째로 넣지 않는다.
- `app/` 안에서 pyarrow를 import하는 파일은 이 파일뿐이다(ADR-046). pandas와 numpy를 import하지 않는다.
- pyright가 pyarrow의 타입을 알지 못해 오류를 내면, 이 파일 안에서 좁게 처리한다(값을 받는 자리에서 타입을 좁힘). `pyproject.toml`의 pyright 설정을 느슨하게 풀지 마라.

`app/main.py`에는 아직 잇지 않는다. `create_app()`이 이 어댑터를 넣는 것은 그것을 쓰는 경로를 만드는 step의 일이다.

### 2. zip을 만드는 테스트 도우미 — `tests/support/bundles.py`

이전 step의 도우미에 zip을 만드는 함수를 더하고 `tests/support/test_bundles.py`에서 시험한다.

```python
def to_zip_bytes(draft: BundleDraft, *, float_type: Literal["float32", "float64"] = "float32") -> bytes: ...
```

- 초안의 `manifest`를 `manifest.json`으로, `sentences`와 `scenes`를 `manifest`의 `files`에 적힌 이름의 JSONL로, `vectors`를 Parquet(`id`는 문자열, `embedding`은 실수의 목록)로 담은 zip의 바이트를 만든다. 테스트는 pyarrow로 Parquet를 만들어도 된다.
- 한 곳을 깨뜨린 zip(파일을 뺌, 줄을 깨진 글자로 바꿈, 임의의 바이트를 벡터 파일로 넣음, 이름이 `../evil.txt`인 항목을 더함)을 만들 수 있도록, 항목별 바이트를 바꿔 끼우는 수단을 둔다(예: `overrides: Mapping[str, bytes | None]`, `extra: Mapping[str, bytes]`). 모양은 재량이다.

### 3. 테스트 — `tests/adapters/test_bundle.py`

`unit` 테스트다. TC-3.2.1 ~ TC-3.2.9를 testcase.md의 합격 기준 그대로 확인한다.

- **TC-3.2.3**: 상한을 1MB(1,048,576바이트)로 둔 어댑터로, 푼 크기의 합이 정확히 1,048,576바이트인 zip과 1,048,577바이트인 zip을 읽는다. 0으로 채운 파일은 압축하면 아주 작아지므로, 압축된 크기로 판정하면 이 테스트가 드러낸다. 넘은 경우에는 zip 안의 항목을 여는 함수(`ZipFile.open`, `ZipFile.read`)가 한 번도 불리지 않았음을 단언한다.
- **TC-3.2.8**: 작업 폴더를 빈 임시 폴더로 옮기고, `ZipFile.extract`와 `ZipFile.extractall`을 부르면 실패하는 것으로 바꾼 뒤 읽는다. 임시 폴더와 그 부모 폴더에 새 파일이 없음을 단언한다.
- `ZipBundleReader`가 `BundleReader`를 구조적으로 만족하는지 `tests/core/test_ports.py`의 방식으로 확인한다.
- `from_settings`가 MB를 1024×1024로 바꾸는지 확인한다.
- 이 step이 끝나면 `tests/infra/test_dependencies.py`의 TC-3.2.11이 "pyarrow를 import하는 파일은 정확히 `app/adapters/bundle.py` 하나"를 단언하도록 조인다.

## Acceptance Criteria

```bash
uv run pytest tests/adapters/test_bundle.py tests/support/test_bundles.py tests/infra/test_dependencies.py tests/core/test_ports.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 압축된 크기(`compress_size`)의 합으로 판정해도, 파일을 다 푼 뒤에 크기를 재도, 1MB를 1,000,000바이트로 세어도, 상한과 같은 크기를 거부해도 초록이면 TC-3.2.3이 틀렸다.
- `zipfile.BadZipFile`이 그대로 밖으로 나가도 초록이면 TC-3.2.2가 틀렸다. 빈 바이트, 임의의 바이트, 중간에서 잘린 zip 셋을 모두 본다.
- `scenes.jsonl`이 없다는 이유로 `sentences.jsonl`과 벡터 파일을 읽지 않아도 초록이면 TC-3.2.5가 틀렸다.
- 줄 번호를 0부터 세어도, 빈 줄을 세지 않아도, 깨진 줄에서 읽기를 멈춰도 초록이면 TC-3.2.6이 틀렸다. 빈 줄 뒤의 줄들의 `line_no`를 값으로 견준다.
- 64비트 실수의 `embedding` 열을 거부해도, 32비트 실수의 값을 다른 값으로 돌려줘도 초록이면 TC-3.2.7이 틀렸다.
- `extractall`로 임시 폴더에 푼 뒤 읽어도 초록이면 TC-3.2.8이 틀렸다.
- `files`가 목록인 `manifest.json`에서 예외가 나거나 어댑터가 오류를 올려도 초록이면 TC-3.2.9가 틀렸다.
- 읽지 못한 파일을 빈 목록으로 `jsonl_files`에 넣어도 초록이면 틀렸다. 키가 없음을 단언한다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/adapters/bundle.py`가 기능 폴더를 import하지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가? (pandas, numpy를 쓰지 않았는가)
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (어댑터 클래스의 이름과 생성 방법, `to_zip_bytes`의 시그니처를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 어댑터에 규격 검증을 넣지 마라(예: `bundle_type`을 보고 거부, 벡터의 차원 확인). 이유: 검증은 `app/admin/validation.py`의 순수 로직이 하며, 두 곳에 있으면 서로 어긋난다(ADR-048).
- `ports.py`의 레코드를 바꿔야 할 것 같으면, 필드를 더하는 것까지만 하고 summary에 적는다. 이름을 바꾸거나 필드를 빼지 마라. 이유: 뒤의 step 파일들이 그 이름으로 지시한다.
- `app/admin/`의 파일과 `app/main.py`를 이 step에서 고치지 마라. 이유: 뒤의 step의 일이다.
- 테스트에서 네트워크를 쓰거나 레포 밖의 파일을 읽지 마라. 이유: 테스트에 쓰는 묶음은 테스트 안에서 만든다(Epic 전역의 못 박을 것).
- 기존 테스트를 깨뜨리지 마라
