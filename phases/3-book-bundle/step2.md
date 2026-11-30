# Step 2: bundle-ports

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.1(T3.1.2), S3.2(T3.2.1과 "못 박을 것"), S3.3의 검증 흐름 그림
- `docs/backlog/epic-3/testcase.md` — 문서 머리의 "정상 묶음"
- `docs/AI_CONTRACT.md` 4절 — 책 묶음의 파일과 필드
- `docs/API.md` 4.6절(`paragraphs`의 모양), 4.9절(오류 항목의 `file`, `line_no`, `reason`)
- `docs/ADR.md` — **ADR-029**(포트를 선언하는 곳), **ADR-048**(묶음 적재의 코드 배치)
- `app/core/ports.py` — 지금 있는 포트와 레코드를 선언하는 방식
- `tests/core/test_ports.py` — 포트 선언을 확인하는 테스트
- `tests/support/auth_fakes.py`, `tests/support/test_auth_fakes.py` — 가짜 구현을 두는 방식과 그 테스트
- `app/core/models.py`, `app/books/models.py` — 이전 step이 만든 테이블 선언

## 작업

`app/admin/`의 service와 검증 로직이 기댈 두 포트와 그 레코드를 선언하고, 뒤의 step들이 함께 쓸 가짜 구현과 "정상 묶음"을 만든다. 이 step은 선언과 테스트 도우미만 다루며, 구현체(어댑터, repository)는 만들지 않는다.

### 1. 포트와 레코드 — `app/core/ports.py`

아래 이름과 모양으로 선언한다. 뒤의 step 파일들이 이 이름을 그대로 쓴다. 레코드는 모두 `@dataclass(frozen=True)`다.

```python
# --- 묶음 읽기 ---

@dataclass(frozen=True)
class BundleError:
    """묶음에서 찾은 오류 하나. API.md 4.9절의 오류 항목과 같다."""
    file: str                    # zip 자체의 문제(zip이 아님, 푼 크기 초과)는 ""
    reason: str
    line_no: int | None = None   # JSONL의 줄에서 난 오류에만 있다. 1부터 센다

@dataclass(frozen=True)
class JsonLine:
    line_no: int     # 파일의 첫 줄이 1이고, 빈 줄도 센다
    value: object    # 그 줄을 JSON으로 읽은 값. 객체가 아닐 수도 있다

@dataclass(frozen=True)
class VectorRow:
    id: object                   # 벡터 파일의 id 열의 값. 문자열이 아닐 수도 있다
    embedding: Sequence[object]  # embedding 열의 값. 실수가 아닌 것이 섞였을 수도 있다

@dataclass(frozen=True)
class ReadBundle:
    manifest_read: bool          # manifest.json을 JSON으로 읽었는가
    manifest: object             # 읽은 JSON 값. 못 읽었으면 None (JSON null과는 manifest_read로 구분한다)
    jsonl_files: Mapping[str, Sequence[JsonLine]]    # 파일 이름 → 읽은 줄들
    vector_files: Mapping[str, Sequence[VectorRow]]  # 파일 이름 → 읽은 행들
    errors: Sequence[BundleError]                    # 읽다가 만난 오류

class BundleReader(Protocol):
    def read(self, data: bytes) -> ReadBundle: ...

# --- 책 저장 ---

@dataclass(frozen=True)
class EmbeddingModelInfo:
    name: str
    dim: int

@dataclass(frozen=True)
class MentionedTrack:
    title: str
    artist: str | None

@dataclass(frozen=True)
class ChapterToStore:
    chapter_no: int
    title: str
    first_sentence_idx: int
    last_sentence_idx: int
    content: Mapping[str, object]   # {"paragraphs": [...]} — API.md 4.6절의 모양

@dataclass(frozen=True)
class SceneToStore:
    external_id: str
    start_sentence_idx: int
    end_sentence_idx: int
    caption: str
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    mentioned_tracks: tuple[MentionedTrack, ...]
    embeddings: Mapping[str, Sequence[float]]   # 모델 이름 → 벡터(길이 1)

@dataclass(frozen=True)
class BookToStore:
    id: str
    title: str
    author: str | None
    language: str
    chapters: tuple[ChapterToStore, ...]
    scenes: tuple[SceneToStore, ...]

class BookStore(Protocol):
    async def list_embedding_models(self) -> list[EmbeddingModelInfo]: ...
    async def save_book_version(self, book: BookToStore) -> int: ...
```

약속(독스트링에 적는다):

- **`ReadBundle`의 파일 이름**은 `manifest.json`의 `files`에 적힌 문자열 그대로다. 읽지 못한 파일은 `jsonl_files`와 `vector_files`에 **키가 없고**, 그 대신 `errors`에 그 파일의 오류가 있다. JSON으로 읽지 못한 줄은 그 파일의 줄 목록에서 빠지고, `errors`에 그 `line_no`의 오류가 있다. 검증 로직은 이것으로 "읽지 못해서 검사할 수 없는 것"을 가려낸다.
- **`BundleReader.read`**는 예외를 던지지 않는다. 읽지 못한 것은 모두 `errors`로 돌려준다. 규격을 검사하지 않는다(필수 필드, 값의 범위, 참조는 검증 로직의 일). 동기 함수다. 부르는 쪽(service)이 스레드에서 돌린다.
- **`BookStore.list_embedding_models`**는 부를 때마다 저장소에서 읽는다. 읽은 값을 담아 두지 않는다(ADR-043).
- **`BookStore.save_book_version`**은 검증을 마친 책 한 권을 새 버전으로 저장하고 그 `version_no`를 돌려준다. 커밋하지 않는다. 트랜잭션의 경계는 요청의 데이터베이스 세션이 정한다.
- `SceneToStore.embeddings`의 벡터는 이미 길이가 1이다. 정규화는 검증 로직이 끝낸다.

이 파일에는 선언만 둔다. 판정하는 함수를 넣지 않는다. 포트는 zip, Parquet, SQLAlchemy 같은 기술의 이름을 알지 못한다.

`tests/core/test_ports.py`에 새 포트(`BundleReader`, `BookStore`)가 `ports.py`에 선언되어 있다는 단언을 더한다. Protocol이 `ports.py`에만 있다는 기존 테스트는 그대로 통과해야 한다.

### 2. 테스트 도우미 — `tests/support/bundles.py`, `tests/support/test_bundles.py`

뒤의 step(어댑터, 검증, service, router, 예시 묶음)이 함께 쓸 도우미다. 여기서 한 번 만들고, 뒤의 step은 이 도우미를 가져다 쓴다.

```python
@dataclass
class BundleDraft:
    """테스트가 한 곳씩 바꿔 쓰는 책 묶음의 초안. 바꿀 수 있는 보통의 dict와 list로 되어 있다."""
    manifest: Any                                  # dict (다른 모양으로 바꿔 끼울 수 있다)
    sentences: list[Any]                           # 줄마다의 JSON 값. n번째 항목이 n번째 줄
    scenes: list[Any]
    vectors: dict[str, list[tuple[Any, list[Any]]]]   # 벡터 파일 이름 → (id, 값들)의 목록

def normal_bundle(models: Sequence[tuple[str, int]] = (("muq-mulan", 512),)) -> BundleDraft: ...
def to_read_bundle(draft: BundleDraft, *, errors: Sequence[BundleError] = ()) -> ReadBundle: ...
def unit_vector(dim: int, seed: int) -> list[float]: ...   # 길이가 1인 벡터. 같은 인자에는 같은 값

class FakeBundleReader:   # BundleReader를 만족한다
    ...  # 돌려줄 ReadBundle을 정해 두고, 불린 횟수와 받은 바이트, 불린 스레드를 기록한다

class FakeBookStore:      # BookStore를 만족한다
    ...  # 돌려줄 모델 목록(호출마다 다르게 줄 수 있다)과 버전 번호를 정해 두고,
         # 저장을 부탁받은 BookToStore와 호출 횟수를 기록한다. 저장에서 예외를 던지게 할 수 있다
```

- `normal_bundle()`은 testcase.md 머리의 "정상 묶음"을 **적힌 값 그대로** 만든다(책 `sample-novel`, 챕터 둘, 문장 10개, 문단의 시작 `idx` 0·3·6·8, 장면 `s1` 0~2·`s2` 4~5·`s3` 6~9, 캡션은 영어, 평가 라벨 없음, `mentioned_tracks`는 `[]`, 벡터는 길이 1). `models`를 넘기면 그 모델들의 `embedding_models`, `files.embeddings`, 벡터 파일을 만든다. 벡터 파일의 이름은 `scene_embeddings.<모델 이름>.parquet`다.
- `normal_bundle()`은 부를 때마다 새 객체를 돌려준다. 한 테스트가 초안을 바꿔도 다른 테스트에 보이면 안 된다.
- `to_read_bundle()`은 초안을 "오류 없이 읽힌" `ReadBundle`로 바꾼다. `sentences`의 n번째 항목은 `line_no` n이다. `errors`를 넘기면 그대로 담는다.
- 가짜는 포트를 구조적으로 만족해야 한다. `tests/core/test_ports.py`의 `AuthRepository` 테스트처럼, 포트 타입의 변수에 대입해 pyright가 확인하게 한다.
- zip 파일의 바이트를 만드는 도우미는 이 step에서 만들지 않는다. 그것은 pyarrow가 필요하며, 어댑터 step의 일이다.

`tests/support/test_bundles.py`에서 도우미 자체를 시험한다. 적어도 다음을 단언한다.

- `normal_bundle()`의 값이 testcase.md의 "정상 묶음"과 같다(챕터의 `first_sentence_idx`가 0과 6, `is_paragraph_start`가 참인 `idx`가 정확히 0·3·6·8, 장면 셋의 범위, 문장 3이 어느 장면에도 없음, 벡터 셋의 길이가 1과 `1e-6` 안에서 같음, 값이 512개).
- 두 번 부른 결과가 서로 다른 객체이고, 하나를 바꿔도 다른 하나가 바뀌지 않는다.
- `FakeBookStore`와 `FakeBundleReader`가 받은 것을 기록한다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_ports.py tests/support/test_bundles.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `normal_bundle()`이 `is_paragraph_start`를 모든 문장에서 참으로 주거나, `s2`의 범위를 3~5로 주어도(문장 3이 장면에 속함) 초록이면 도우미의 테스트가 틀렸다.
- `normal_bundle()`이 모듈 수준의 같은 dict를 돌려주어도 초록이면 틀렸다.
- 벡터의 길이가 1이 아니어도 초록이면 틀렸다.
- `FakeBookStore`의 `save_book_version`의 시그니처가 포트와 달라도 `scripts/check.sh`(pyright)가 초록이면 구조 확인이 빠진 것이다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/core/ports.py`가 기능 폴더, `app/adapters/`, SQLAlchemy, pyarrow, zipfile을 import하지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (포트와 레코드의 이름, 도우미 함수의 이름과 시그니처를 적는다. 위의 모양에서 바꾼 것이 있으면 무엇을 왜 바꿨는지 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 포트와 레코드의 이름을 위에 적힌 것과 다르게 짓지 마라. 이유: 뒤의 step 파일들이 이 이름으로 지시한다. 필드를 더해야 하면 더하고 summary에 적는다.
- `app/adapters/bundle.py`, `app/books/repository.py`, `app/admin/`의 파일을 이 step에서 만들지 마라. 이유: 포트 선언과 구현은 서로 다른 step이다.
- `ports.py`에 검증 규칙(책 ID의 형식, 벡터의 길이 같은 것)을 넣지 마라. 이유: 이 파일에는 선언만 두며, 판정은 `app/admin/validation.py`의 일이다.
- 기존 테스트를 깨뜨리지 마라
