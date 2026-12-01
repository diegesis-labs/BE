# Step 5: validation-structure

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.3 전체(검증 흐름 그림과 "못 박을 것")
- `docs/backlog/epic-3/testcase.md` — 문서 머리("정상 묶음", "오류 하나"의 뜻), TC-3.3.1 ~ TC-3.3.4, TC-3.3.6(뒤의 경우), TC-3.3.11 ~ TC-3.3.13, 하위 표 "`manifest.json`의 경우", "`sentences.jsonl`의 경우", "`scenes.jsonl`의 경우", 그리고 "이 Epic에서 판정하지 않는 것"
- `docs/AI_CONTRACT.md` 2절(공통 규칙, "라벨에 대한 규칙"), 4절(책 묶음), 5절(백엔드가 검증하는 것)
- `docs/API.md` 4.9절 — 오류 항목의 형식
- `docs/ADR.md` — **ADR-016**(챕터와 문단), **ADR-041**(평가 라벨은 선택), **ADR-042**(직접 언급된 곡), **ADR-043**, **ADR-044**(오류를 모두 모음), **ADR-045**, **ADR-048**, **ADR-049**
- `app/core/ports.py` — `ReadBundle`, `JsonLine`, `VectorRow`, `BundleError`, `EmbeddingModelInfo`, `BookToStore`, `ChapterToStore`, `SceneToStore`, `MentionedTrack`와 그 독스트링의 약속
- `tests/support/bundles.py`, `tests/support/test_bundles.py` — `normal_bundle()`, `to_read_bundle()`

## 작업

읽은 책 묶음을 검증하는 순수 로직을 만든다. 이 step은 **종류와 버전, `manifest.json`, 문장, 챕터, 장면**까지 만든다. 벡터의 검사, 정규화, 무시한 필드, 챕터 본문의 조립은 다음 step의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. `tests/admin/test_validation.py`에 이 step의 테스트를 먼저 쓴다. `app/admin/__init__.py`와, import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 `app/admin/validation.py`를 함께 만든다(`app/admin/`의 `.gitkeep`은 지운다).
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(3-book-bundle): RED — 책 묶음 검증의 구조 검사`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/admin/validation.py`

```python
@dataclass(frozen=True)
class IgnoredField:
    file: str
    field: str

@dataclass(frozen=True)
class NormalizedEmbeddings:
    file: str
    count: int

@dataclass(frozen=True)
class BookValidation:
    book: BookToStore | None                       # 오류가 하나라도 있으면 None
    errors: tuple[BundleError, ...]                # 이 로직이 찾은 오류. 읽기의 오류(bundle.errors)는 넣지 않는다
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]

def validate_book_bundle(
    bundle: ReadBundle,
    *,
    registered_models: Sequence[EmbeddingModelInfo],
    accepted_schema_version_no: int,
) -> BookValidation: ...
```

부르는 쪽은 `bundle.manifest_read`가 참일 때에만 이 함수를 부른다.

검사의 순서와 항목은 E3 문서 S3.3의 그림과 AI_CONTRACT.md 5절이다. 이 step이 만드는 부분은 다음과 같다.

1. **종류와 버전.** `bundle_type`이 `"book"`이 아니거나(음악 묶음, 모르는 값, 없음) `schema_version_no`가 `accepted_schema_version_no`와 다르면, `manifest.json`의 오류 **하나**로 끝내고 나머지를 검사하지 않는다. `manifest`가 객체가 아닐 때도 같다. 버전이 다를 때의 `reason`에는 받은 번호와 받는 번호가 모두 들어간다.
2. **`manifest.json`.** 필수 필드와 타입, `book.id`의 형식(`^[a-z0-9]+(-[a-z0-9]+)*$`, 64자 이하), `book.chapters`, `embedding_models`(빈 목록은 오류, 등록된 모델과 이름·차원을 글자 그대로 대조, 같은 모델을 두 번 적으면 오류), `files`와 `embedding_models`의 짝(`files.embeddings`에 모델마다 항목이 하나씩 있고 남는 것이 없음).
3. **`sentences.jsonl`.** 필수 필드와 타입, `idx`가 0부터 빠짐없이 1씩 커지는지. 줄이 하나도 없으면 `line_no` 없는 오류.
4. **챕터.** `chapter_no`가 1부터 1씩 커지는지, `first_sentence_idx`가 0에서 시작해 뒤의 챕터일수록 커지고 마지막 문장 인덱스를 넘지 않는지. 챕터의 오류는 `manifest.json`의 오류다.
5. **`scenes.jsonl`.** 장면이 하나 이상인지, `id`의 중복, 범위(시작 ≤ 끝, 실제 문장 인덱스 안), 서로 겹치지 않는지, 평가 라벨(값이 있을 때만, AI_CONTRACT.md 2절의 규칙), `mentioned_tracks`(목록이어야 하고, 항목마다 비어 있지 않은 문자열 `title`, `artist`는 문자열이거나 `null`이거나 없음).

오류가 없으면 `book`을 채워 돌려준다. 이 step에서 채우는 모양은 다음과 같고, 다음 step이 나머지를 채운다.

- `ChapterToStore`의 `chapter_no`, `title`, `first_sentence_idx`, `last_sentence_idx`는 이 step에서 맞게 채운다. `content`는 다음 step이 조립하므로, 이 step에서는 빈 `{"paragraphs": []}`로 둔다.
- `SceneToStore`의 `embeddings`는 이 step에서는 검사 없이, 벡터 파일에서 `id`가 같은 행의 값을 그대로 담는다(없으면 그 모델의 항목을 뺀다). 다음 step이 이 부분을 검사와 정규화로 바꾼다.
- `ignored_fields`와 `normalized_embeddings`는 이 step에서는 언제나 빈 튜플이다.

못 박을 것:

- **순수 함수다.** 데이터베이스, 파일, 네트워크, 시각, 난수를 쓰지 않는다. 설정(`get_settings`)을 읽지 않는다. 받은 `bundle`의 값을 바꾸지 않는다. 같은 입력에는 같은 결과(오류의 순서까지)를 낸다.
- **이 파일이 import해도 되는 `app/`의 모듈은 `app/core/ports.py`뿐이다.** SQLAlchemy, `app/books/`, `app/adapters/`, pyarrow, FastAPI를 import하지 않는다(ADR-048).
- **받는 규격 버전 번호를 코드에 적지 않는다.** `1`이라는 상수를 두지 않고 인자 `accepted_schema_version_no`와만 견준다(ADR-049).
- **오류를 처음 하나만 찾고 멈추지 않는다.** 1번(종류와 버전)에서 끝나는 경우만 빼고, 찾을 수 있는 오류를 모두 모은다. 오류의 수를 자르지 않는다(ADR-044).
- **따라 나오는 오류를 만들지 않는다.** 한 곳이 어긋나서 검사할 수 없게 된 항목은 건너뛴다. 고칠 곳 하나가 오류 하나로 보여야 한다. 구체적으로:
  - `book`이 통째로 없으면 오류는 하나다. `book.id`, `book.title` 등이 없다는 오류를 따로 내지 않는다.
  - 한 줄의 `idx`를 읽을 수 없으면(없음, 타입이 틀림) 그 줄의 오류 하나만 내고, 뒤의 줄들에 "이어지지 않는다"는 오류를 내지 않는다. 그 줄은 기대한 인덱스를 가진 것으로 치고 이어서 센다.
  - 어댑터가 읽지 못한 줄(`bundle.errors`에 그 파일과 `line_no`의 오류가 있고, 줄 목록에는 빠져 있다)도 같다. 그 줄 때문에 "이어지지 않는다"는 오류를 내지 않는다.
  - 어댑터가 읽지 못한 파일(`jsonl_files`에 키가 없다)은 "줄이 하나도 없다"는 오류를 내지 않고, 그 파일에 기대는 검사를 건너뛴다. 예를 들어 문장 파일을 읽지 못했으면 챕터와 장면의 범위가 "마지막 문장 인덱스를 넘는다"는 검사를 하지 않는다.
  - `files.sentences`가 문자열이 아니어서 어느 파일인지 알 수 없으면 `manifest.json`의 오류 하나만 내고, 문장에 기대는 검사를 건너뛴다.
  - 범위가 틀린 장면(끝이 시작보다 작음, 문장 밖)은 겹침 검사에서 뺀다. 겹친 두 장면에는 오류를 하나만 낸다(둘 가운데 한 줄을 가리키고, `reason`에 상대 장면의 ID를 담는다).
  - `id`가 중복된 장면은 뒤의 줄에 오류 하나를 낸다.
- **오류의 형식.** `manifest.json`의 오류는 `line_no`가 없다. JSONL의 줄에서 난 오류는 그 줄의 `line_no`를 담는다. `reason`은 어긋난 필드의 이름과 받은 값을 담은 한국어 문장이다. 문장의 본문이나 캡션을 `reason`에 통째로 넣지 않는다.
- **선택 필드는 없는 것과 `null`이 같다**(`book.author`, 평가 라벨 네 필드, `mentioned_tracks` 항목의 `artist`). 필수 필드는 `null`이면 오류다.
- **`bool`을 숫자로 받지 않는다.** Python에서 `True`는 `int`이기도 하므로, `isinstance(x, int)`만으로 판정하면 `true`가 정수로 통과한다. 정수 필드와 실수 필드 모두에서 `bool`을 먼저 거른다. 실수 필드(`valence`, `arousal`)는 정수도 받는다(`0`, `1`, `-1`).
- **모델의 이름은 글자 그대로 견준다.** 대소문자를 맞추거나 앞뒤 공백을 떼지 않는다(ADR-043).
- **규격에 없는 필드는 오류가 아니다.** 이 step에서는 그냥 지나친다(모으는 것은 다음 step).
- 장면의 순서와 챕터의 경계는 규칙이 아니다. 줄의 순서가 섞여 있어도, 장면이 두 챕터에 걸쳐도 통과한다.
- 책의 제목, 캡션이 빈 문자열인 것은 오류가 아니다. 비어 있으면 안 되는 문자열은 `mentioned_tracks`의 `title`뿐이다.

### 테스트 — `tests/admin/test_validation.py`

`unit` 테스트다. `normal_bundle()`을 한 곳씩 바꿔 `to_read_bundle()`로 넘긴다. zip과 데이터베이스를 쓰지 않는다.

- **TC-3.3.1**: 정상 묶음은 오류가 없고, 결과의 책 정보, 챕터의 번호·제목·범위((0, 5)와 (6, 9)), 장면 셋의 ID·범위·캡션이 묶음의 값과 같다.
- **TC-3.3.2, TC-3.3.3, TC-3.3.4**: 하위 표의 **모든 행**을 매개변수로 옮긴다. 행을 골라서 옮기지 마라. 한 칸에 `/`로 나뉜 경우가 여럿이면 각각이 케이스다. "오류 하나"는 그 `file`과 `line_no`의 항목이 정확히 하나이고 다른 항목이 없다는 뜻이다(testcase.md 머리). `reason`은 표에 적힌 이름이나 값이 들어 있는지만 본다.
- **TC-3.3.6의 뒤의 경우**: 문장이 300개인 묶음의 모든 줄에서 `text`를 빼면 오류가 300개다.
- **TC-3.3.11**: `bundle_type`이 `music`, `audio`인 묶음과 `schema_version_no`가 `2`인 묶음. 세 묶음 모두 `sentences.jsonl`에도 어긋난 줄을 넣는다.
- **TC-3.3.12**: 같은 묶음(오류가 여럿인 것)을 두 번 검증해 결과가 같음을 보고, 검증하는 동안 `builtins.open`, 시각을 읽는 함수, `random` 모듈의 함수를 부르면 실패하는 것으로 바꾼다. 넘긴 초안을 깊은 복사본과 견줘 바뀌지 않았음을 본다.
- **TC-3.3.13**: 받는 번호를 `2`로 넘긴다.
- 위의 "따라 나오는 오류를 만들지 않는다"의 항목마다 케이스를 둔다. 어댑터가 읽지 못한 줄과 파일은 `to_read_bundle(draft, errors=[...])`에 오류를 넘기고 그 줄이나 파일을 초안에서 빼서 만든다.
- 이 파일이 import하는 `app/`의 모듈이 `app.core.ports`뿐임을 AST로 확인하는 테스트를 둔다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_validation.py -v
git log --oneline | grep "test(3-book-bundle): RED"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 첫 오류에서 `return`해도 초록이면 틀렸다(문장 300개의 케이스, 그리고 `manifest.json`과 두 JSONL에 오류를 하나씩 넣은 케이스가 셋을 모두 돌려줘야 한다).
- 받는 번호를 `1`로 코드에 적어 두어도 초록이면 TC-3.3.13이 틀렸다.
- 음악 묶음을 책의 규칙으로 끝까지 검사해 오류를 여럿 내도 초록이면 TC-3.3.11이 틀렸다.
- `isinstance(x, int)`만으로 판정해 `chapter_no: true`나 `valence: true`를 받아도 초록이면 틀렸다.
- 모델의 이름을 `.lower()`나 `.strip()`으로 맞춰 견줘도 초록이면 TC-3.3.2가 틀렸다.
- `book.id`의 검사에서 64자 상한만 빼도, `sample--novel`을 받아도 초록이면 TC-3.3.2가 틀렸다.
- 챕터의 `first_sentence_idx`가 마지막 문장 인덱스를 넘는지 보지 않아도(둘째 챕터가 `10`), 또는 `9`를 거부해도 초록이면 틀렸다.
- 문장의 `idx`가 이어지는지 보지 않아도 초록이면 TC-3.3.3이 틀렸다.
- `idx`를 읽을 수 없는 줄 뒤의 모든 줄에 "이어지지 않는다"는 오류를 내도 초록이면 틀렸다. "오류 하나"를 정확히 센다.
- 장면의 겹침을 보지 않아도, 평가 라벨이 없는 장면을 거부해도, `gems: ["fear"]`를 받아도, `valence: 1.5`를 받아도, `valence`의 경계값 `-1`과 `1`을 거부해도 초록이면 TC-3.3.4가 틀렸다.
- `mentioned_tracks`가 없는 장면이나 `title`이 `""`인 항목을 받아도 초록이면 TC-3.3.4가 틀렸다.
- 오류가 있는데 `book`이 `None`이 아니어도 초록이면 틀렸다.
- 하위 표의 행 가운데 테스트로 옮기지 않은 것이 있으면 이 step은 끝난 것이 아니다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/admin/validation.py`가 `app/core/ports.py` 말고 `app/`의 다른 모듈을 import하지 않는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (함수와 레코드의 이름, 다음 step이 채워야 하는 자리(`content`, `embeddings`, `ignored_fields`, `normalized_embeddings`)가 코드의 어디인지 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 벡터의 검사(차원, NaN, 무한대, 길이 0, 빠진 벡터, 없는 장면을 가리키는 벡터), 정규화, 무시한 필드 모으기, 챕터 본문의 조립을 이 step에서 만들지 마라. 이유: 다음 step의 일이며, 그 step도 RED 커밋을 따로 남겨야 한다.
- 음악 묶음의 검증을 만들지 마라. 이유: 음악 묶음을 적재하는 Epic(E5)의 일이다. 이 Epic은 음악 묶음을 `manifest.json`의 오류 하나로 거부한다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- `reason`의 문구를 글자 그대로 견주는 테스트를 쓰지 마라. 이유: 문구는 판정하지 않는다(testcase.md의 "이 Epic에서 판정하지 않는 것").
- 기존 테스트를 깨뜨리지 마라
