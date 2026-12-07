# Step 7: music-validation-tracks

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.3 전체(검증 순서의 그림과 "못 박을 것")
- `docs/backlog/epic-5/testcase.md` — 문서 머리("정상 묶음", "오류 하나"의 뜻), TC-5.3.4 ~ TC-5.3.7, TC-5.3.13, TC-5.3.15, TC-5.3.16(곡의 문자열), 하위 표 "`manifest.json`의 경우", "`tracks.jsonl`의 경우", "음원 파일 이름의 경우", 그리고 "이 Epic에서 판정하지 않는 것"
- `docs/AI_CONTRACT.md` 2절, 3.1절, 3.2절, 3.5절, 5절
- `docs/API.md` 4.9절 — 오류 항목의 형식과 음악 묶음의 오류 설명
- `docs/ADR.md` — **ADR-043**, **ADR-044**, **ADR-049**, **ADR-050**, **ADR-061**, **ADR-062**(음원의 키), **ADR-065**
- `app/admin/validation_common.py` — step 6이 옮긴 공통 검사
- `app/admin/validation.py` — 책 묶음 검증이 공통 검사를 쓰는 방식(`_BookChecker`)
- `app/core/ports.py` — `ReadBundle`, `BundleError`, `EmbeddingModelInfo`, `TrackToStore`, `SegmentToStore`, `LoadedTrack`
- `tests/support/music_bundles.py` — step 5의 `normal_music_bundle()`, `music_to_read_bundle()`
- `tests/admin/test_validation.py` — 하위 표를 매개변수로 옮긴 방식

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

읽은 음악 묶음을 검증하는 순수 로직을 만든다. 이 step은 **종류와 버전, `manifest.json`, `tracks.jsonl`, 음원 파일 이름**까지 만든다. 구간(`segments.jsonl`), 벡터, 정규화, 무시한 필드는 다음 step의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다. import가 되도록 시그니처만 있고 몸통이 `raise NotImplementedError`인 구현 파일을 함께 둔다(이미 있는 함수는 그대로 둔다).
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(5-music-bundle): RED — 음악 묶음 검증의 곡 검사`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/admin/music_validation.py` (새 파일)

```python
MUSIC_BUNDLE_TYPE = "music"
TRACK_ID_PATTERN = re.compile(r"[a-z0-9_-]{1,64}")          # fullmatch로 쓴다
AUDIO_FILE_PATTERN = re.compile(r"[a-z0-9_.-]{1,100}")      # fullmatch로 쓴다
AUDIO_PREFIX = "audio/"
MAX_MS = 2_147_483_647

@dataclass(frozen=True)
class ReferencedTracks:
    track_ids: tuple[str, ...]
    storage_keys: tuple[str, ...]

def referenced_tracks(bundle: ReadBundle) -> ReferencedTracks: ...

@dataclass(frozen=True)
class MusicValidation:
    tracks: tuple[TrackToStore, ...] | None        # 오류가 하나라도 있으면 None. 묶음의 줄 순서
    track_line_nos: Mapping[str, int]              # 곡 ID → tracks.jsonl의 줄 번호
    tracks_file: str                               # manifest.json의 files.tracks에 적힌 이름
    errors: tuple[BundleError, ...]                # 이 로직이 찾은 오류. 읽기의 오류(bundle.errors)는 넣지 않는다
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]
    stopped: bool = False                          # 종류나 버전을 받을 수 없어 1번에서 끝났는가

def validate_music_bundle(
    bundle: ReadBundle,
    *,
    registered_models: Sequence[EmbeddingModelInfo],
    accepted_schema_version_no: int,
    loaded_tracks: Sequence[LoadedTrack],
) -> MusicValidation: ...
```

부르는 쪽(service)은 `bundle.manifest_read`가 참일 때에만 이 함수들을 부른다.

- `referenced_tracks`는 검증에 앞서 service가 "이미 적재된 곡"을 물을 때 넘길 값을 뽑는다. `files.tracks`의 파일에서 **문자열로 읽히는** `id`와 `audio_file`만 모으고, 음원 키는 `audio/` 뒤에 그 이름을 붙인 값이다. 형식은 검사하지 않고 예외를 던지지 않는다. 파일을 읽지 못했거나 줄이 객체가 아니면 그 줄은 건너뛴다. 같은 값은 한 번만 담는다.
- `track_line_nos`와 `tracks_file`은 service가 "음원이 저장소에 없다"는 오류를 `tracks.jsonl`의 그 곡의 줄에 올릴 때 쓴다.
- `loaded_tracks`는 이미 적재된 곡의 ID와 음원 키다. 검증은 데이터베이스를 읽지 않고 이 인자만 본다.

검사의 순서와 항목은 E5 문서 S5.3의 그림과 AI_CONTRACT.md 5절이다. 이 step이 만드는 부분은 다음과 같다.

1. **종류와 버전.** `bundle_type`이 `"music"`이 아니거나(책 묶음, 모르는 값, 없음) `schema_version_no`가 `accepted_schema_version_no`와 다르면, `manifest.json`의 오류 **하나**로 끝내고 나머지를 검사하지 않는다(`stopped`가 참). 공통 모듈의 검사를 쓴다.
2. **`manifest.json`.** 필수 필드와 타입(`schema_version_no`, `bundle_type`, `created_at`, `embedding_models`, `files`), `embedding_models`(빈 목록은 오류, 등록된 모델과 이름·차원을 글자 그대로 대조, 같은 모델을 두 번 적으면 오류), `files.tracks`와 `files.segments`(문자열), `files.embeddings`와 `embedding_models`의 짝. 모델의 대조와 파일의 짝은 공통 모듈의 것을 쓴다.
3. **`tracks.jsonl`.** 곡이 하나 이상인지(없으면 그 파일의 `line_no` 없는 오류), 줄마다 필수 필드와 타입(`id`, `title`, `artist`, `duration_ms`, `audio_file`, `license`, `attribution`), 곡 ID의 형식과 중복, `artist`·`license`·`attribution`이 빈 문자열이 아닌지, `duration_ms`가 1 이상 `MAX_MS` 이하의 정수인지, `audio_file`의 형식, 저장할 수 없는 글자(U+0000, 짝이 없는 서로게이트).
4. **음원 파일 이름.** 묶음 안의 두 곡이 같은 파일을 가리키는지, 이미 적재된 곡의 파일 이름이 바뀌었는지, 이미 적재된 **다른** 곡의 파일을 가리키는지.

오류가 없으면 `tracks`를 채워 돌려준다. 이 step에서는 곡마다 `segments`를 빈 튜플로 두고(다음 step이 채운다), `ignored_fields`와 `normalized_embeddings`는 빈 튜플이다. `storage_key`는 `audio/` 뒤에 `audio_file`을 붙인 값이다.

못 박을 것:

- **순수 함수다.** 데이터베이스, 저장소, 파일, 네트워크, 시각, 난수를 쓰지 않는다. 설정을 읽지 않는다. 받은 `bundle`과 `loaded_tracks`의 값을 바꾸지 않는다. 같은 입력에는 같은 결과(오류의 순서까지)를 낸다.
- **이 파일이 import해도 되는 `app/`의 모듈은 `app.core.ports`와 `app.admin.validation_common`뿐이다.** `app.admin.validation`(책 묶음 검증)을 import하지 않는다. 평가 라벨, 벡터, 저장할 수 없는 글자, 타입을 가리는 규칙을 이 파일에 다시 적지 않는다(ADR-066).
- **받는 규격 버전 번호를 코드에 적지 않는다.** 인자 `accepted_schema_version_no`와만 견준다(ADR-049).
- **오류를 처음 하나만 찾고 멈추지 않는다.** 1번에서 끝나는 경우만 빼고 찾을 수 있는 오류를 모두 모은다. 오류의 수를 자르지 않는다(ADR-044).
- **오류의 위치.** `manifest.json`의 오류는 `line_no`가 없다. `tracks.jsonl`의 줄에서 난 오류는 그 줄의 `line_no`를 담는다. 곡이 하나도 없다는 오류는 `tracks.jsonl`의 `line_no` 없는 오류다. `reason`은 어긋난 필드의 이름과 받은 값을 담은 한국어 문장이다.
- **음원 파일 이름의 오류.**
  - 묶음 안의 두 곡이 같은 파일을 가리키면 **뒤의 줄에** 오류를 올리고 `reason`에 앞의 곡의 ID를 담는다. 세 곡이 같으면 둘째와 셋째 줄에 하나씩이다.
  - 이미 적재된 곡(`loaded_tracks`에 같은 ID)의 음원 키가 묶음의 것과 다르면 그 줄에 오류를 올리고 `reason`에 **기존의 파일 이름**을 담는다(ADR-061). 같으면 통과다.
  - 묶음의 곡의 음원 키를 이미 적재된 **다른 ID의** 곡이 쓰고 있으면 그 줄에 오류를 올리고 `reason`에 그 곡의 ID를 담는다(ADR-065).
  - 형식이 틀린 `audio_file`로는 위의 세 가지를 견주지 않는다. 형식 오류 하나만 난다.
- **따라 나오는 오류를 만들지 않는다.** 고칠 곳 하나가 오류 하나로 보여야 한다.
  - 한 줄의 필드 하나가 어긋났으면 그 필드의 오류만 낸다. `duration_ms`를 읽을 수 없는 줄에 다른 오류를 덧붙이지 않는다.
  - `id`가 중복된 곡은 뒤의 줄에 오류 하나를 낸다.
  - 어댑터가 읽지 못한 파일(`jsonl_files`에 키가 없다)은 "곡이 하나도 없다"는 오류를 내지 않는다. 어댑터가 읽지 못한 줄만 있는 파일도 같다.
  - `files.tracks`가 문자열이 아니어서 어느 파일인지 알 수 없으면 `manifest.json`의 오류 하나만 낸다.
- **`bool`을 정수로 받지 않는다.** `duration_ms: true`는 오류다. `60000.5`와 `"60000"`도 오류다.
- **모델의 이름은 글자 그대로 견준다**(ADR-043). `license`의 값이 무엇인지는 검사하지 않는다(D-62). `title`이 빈 문자열인 것은 오류가 아니다.
- 규격에 없는 필드는 오류가 아니다. 이 step에서는 그냥 지나친다(모으는 것은 다음 step).

### 테스트 — `tests/admin/test_music_validation.py` (새 파일)

`unit` 테스트다. `normal_music_bundle()`을 한 곳씩 바꿔 `music_to_read_bundle()`로 넘긴다. zip과 데이터베이스와 저장소를 쓰지 않는다.

- **TC-5.3.4**(이 step의 범위): 정상 묶음은 오류가 없고, 결과에 곡이 셋이며 곡마다의 정보와 음원 키가 묶음의 값과 같다. `track_line_nos`가 1, 2, 3이다. (구간과 벡터는 다음 step이 본다. 이 step에서 `segments.jsonl`과 벡터 파일은 읽되 검사하지 않으므로, 정상 묶음은 오류 없이 통과해야 한다.)
- **TC-5.3.5, TC-5.3.6, TC-5.3.7**: 하위 표의 **모든 행**을 매개변수로 옮긴다. 행을 골라서 옮기지 마라. 한 칸에 `/`로 나뉜 경우가 여럿이면 각각이 케이스다. "오류 하나"는 그 `file`과 `line_no`의 항목이 정확히 하나이고 다른 항목이 없다는 뜻이다. `reason`은 표에 적힌 이름이나 값이 들어 있는지만 본다. 표의 기대에 "`segments.jsonl`을 가리키는 오류는 세지 않습니다"라고 적힌 행은 `tracks.jsonl`의 오류만 센다(구간의 검사는 다음 step에서 생긴다).
- **TC-5.3.13**: `bundle_type`이 `book`, `audio`인 묶음과 `schema_version_no`가 `2`인 묶음. 세 묶음 모두 `tracks.jsonl`에도 어긋난 줄을 넣는다.
- **TC-5.3.15**: 받는 번호를 `2`로 넘긴다.
- **TC-5.3.16**(곡의 문자열): `title`, `artist`, `license`, `attribution`에 U+0000과 짝이 없는 서로게이트, 그리고 이모지와 한글.
- `referenced_tracks`: 정상 묶음에서 ID 셋과 키 셋, `id`가 숫자인 줄은 빠짐, 파일을 읽지 못한 묶음에서 빈 값, 예외가 나지 않음.
- 이 파일이 import하는 `app/`의 모듈이 `app.core.ports`와 `app.admin.validation_common`뿐임을 AST로 확인한다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_music_validation.py -v
git log --oneline | grep "test(5-music-bundle): RED — 음악 묶음 검증의 곡 검사"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 첫 오류에서 `return`해도 초록이면 틀렸다(`manifest.json`과 `tracks.jsonl`의 두 줄에 오류를 하나씩 넣은 케이스가 셋을 모두 돌려줘야 한다).
- 받는 번호를 `1`로 코드에 적어 두어도 초록이면 TC-5.3.15가 틀렸다.
- 책 묶음을 음악의 규칙으로 끝까지 검사해 오류를 여럿 내도 초록이면 TC-5.3.13이 틀렸다.
- 곡 ID의 검사에서 64자 상한만 빼도, `Track_C`나 `track.c`를 받아도, `track-c_1`을 거부해도 초록이면 TC-5.3.6이 틀렸다. `match`를 써서 `track_c!`를 받아도 틀렸다.
- `audio_file`에 `audio/track_c.mp3`나 `../track_c.mp3`를 받아도, `track_c.v2.ogg`를 거부해도 초록이면 TC-5.3.6이 틀렸다.
- `artist`, `license`, `attribution`의 빈 문자열을 받아도 초록이면 TC-5.3.6이 틀렸다. 거꾸로 `license`의 값을 목록과 견줘 `아무 말`을 거부해도 틀렸다.
- `duration_ms`의 `0`, `2147483648`, `true`를 받아도, 경계값 `1`과 `2147483647`을 거부해도 초록이면 TC-5.3.6이 틀렸다.
- 곡이 하나도 없는 묶음을 받아도 초록이면 TC-5.3.6이 틀렸다.
- `loaded_tracks`를 보지 않아도 초록이면 TC-5.3.7이 틀렸다. 같은 곡을 같은 음원으로 다시 올린 것을 거부해도 틀렸다.
- 두 곡이 같은 파일을 가리킬 때 앞의 줄에 오류를 올리거나 두 줄 모두에 올려도 초록이면 TC-5.3.7이 틀렸다("오류 하나"를 정확히 센다).
- 형식이 틀린 같은 이름의 `audio_file` 둘에 "같은 파일"의 오류까지 내도 초록이면 TC-5.3.7이 틀렸다.
- 오류가 있는데 `tracks`가 `None`이 아니어도 초록이면 틀렸다.
- 하위 표의 행 가운데 테스트로 옮기지 않은 것이 있으면 이 step은 끝난 것이 아니다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (함수와 레코드의 이름과 필드, 다음 step이 채워야 하는 자리(`segments`, `ignored_fields`, `normalized_embeddings`)가 코드의 어디인지, 테스트 파일에서 다음 step이 가져다 쓸 도우미를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 구간(`segments.jsonl`)의 검사, 벡터의 검사, 정규화, 무시한 필드 모으기를 이 step에서 만들지 마라. 이유: 다음 step의 일이며, 그 step도 RED 커밋을 따로 남겨야 한다.
- 음원이 저장소에 있는지를 이 로직에서 확인하지 마라. `ObjectStorage`를 import하지 마라. 이유: 검증은 순수 로직이고, 음원의 확인은 service가 검증 오류가 없을 때에만 한다(ADR-065).
- 책 묶음 검증(`app/admin/validation.py`)을 고치지 마라. 이유: 책 묶음의 동작은 바뀌지 않아야 한다.
- 평가 라벨, 벡터, 타입을 가리는 규칙을 이 파일에 다시 적지 마라. 이유: 같은 규칙은 공통 모듈 한 곳에만 둔다(ADR-066).
- `reason`의 문구를 글자 그대로 견주는 테스트를 쓰지 마라. 이유: 문구는 판정하지 않는다(testcase.md의 "이 Epic에서 판정하지 않는 것").
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
