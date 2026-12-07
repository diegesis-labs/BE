# Step 5: bundle-reader-music

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — S5.3의 T5.3.1과 "못 박을 것"의 어댑터 항목
- `docs/backlog/epic-5/testcase.md` — 문서 머리("정상 묶음", "옛 묶음"의 파일과 값 전부), TC-5.3.1, TC-5.3.2
- `docs/AI_CONTRACT.md` 2절(공통 규칙), 3절(음악 묶음의 파일 규격)
- `docs/ADR.md` — **ADR-044**, **ADR-045**, **ADR-048**
- `app/adapters/bundle.py` — `JSONL_FILE_KEYS`, `_named_files`, `_read_archive`
- `app/core/ports.py`의 `ReadBundle`, `JsonLine`, `VectorRow`, `BundleError`
- `tests/adapters/test_bundle.py` — 어댑터의 기존 테스트
- `tests/support/bundles.py`, `tests/support/test_bundles.py` — `BundleDraft`, `normal_bundle()`, `to_read_bundle()`, `to_zip_bytes()`, `unit_vector()`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

zip 어댑터가 음악 묶음의 JSONL 파일도 읽게 하고, 이후 step의 테스트가 쓸 음악 묶음의 초안 도구를 만든다.

### `app/adapters/bundle.py`

지금은 `manifest.json`의 `files`에서 `sentences`와 `scenes`에 적힌 JSONL 파일만 읽는다(`JSONL_FILE_KEYS`). `files.tracks`와 `files.segments`에 적힌 파일도 같은 규칙으로 읽게 한다. `files.embeddings`의 벡터 파일은 이미 묶음의 종류와 상관없이 읽는다.

- 어댑터는 묶음의 종류(`bundle_type`)를 보지 않는다. `files`에 적혀 있는 키의 파일을 읽을 뿐이다. 규격은 검사하지 않는다.
- 읽지 못한 파일은 `errors`에 그 파일의 오류로 돌려주고 나머지를 계속 읽는다. JSON으로 읽지 못한 줄은 그 줄만 빠지고 `errors`에 그 `line_no`의 오류가 남는다.
- **책 묶음을 읽은 결과는 바뀌지 않는다.** `tests/adapters/test_bundle.py`의 기존 테스트를 고치지 않은 채 통과해야 한다.
- 묶음을 디스크에 풀지 않고, 푼 크기를 확인하기 전에 파일을 풀지 않는 기존의 규칙(ADR-045)이 새로 읽는 파일에도 그대로 적용된다.

### 테스트 도구 — `tests/support/music_bundles.py` (새 파일)

```python
TRACKS_FILE = "tracks.jsonl"
SEGMENTS_FILE = "segments.jsonl"

def segment_vector_file_name(model_name: str) -> str      # "segment_embeddings.<모델>.parquet"

@dataclass
class MusicBundleDraft:
    manifest: Any
    tracks: list[Any]                  # tracks.jsonl의 줄
    segments: list[Any]                # segments.jsonl의 줄
    vectors: dict[str, list[tuple[Any, list[Any]]]]   # 벡터 파일 이름 → (구간 ID, 값) 목록

def normal_music_bundle(models: Sequence[tuple[str, int]] = (("muq-mulan", 512),)) -> MusicBundleDraft
def old_music_bundle() -> MusicBundleDraft
def music_to_read_bundle(draft: MusicBundleDraft, *, errors: Sequence[BundleError] = ()) -> ReadBundle
def music_to_zip_bytes(draft: MusicBundleDraft, ...) -> bytes
def normal_audio_keys() -> set[str]    # {"audio/track_a.mp3", "audio/track_b.mp3", "audio/track_c.mp3"}
```

- `normal_music_bundle()`과 `old_music_bundle()`의 값은 **testcase.md 머리에 적힌 그대로다.** 곡 셋의 필드 값, 구간 셋의 ID와 범위, `a2`의 평가 라벨, 구간이 없는 `track_c`, 길이가 1인 32비트 실수 벡터, `created_at` `2026-12-10T09:00:00Z`를 옮긴다. 평가 라벨이 없는 구간은 그 필드를 적지 않는다.
- `tests/support/bundles.py`의 `BundleDraft`와 같은 방식으로 만든다. zip으로 만드는 부분, JSONL과 Parquet의 바이트를 만드는 부분은 기존의 도우미를 가져다 쓰고 다시 적지 않는다(필요하면 기존 도우미를 두 초안이 함께 쓰게 넓히되, 책 묶음의 기존 도구가 내는 바이트는 바뀌지 않아야 한다).
- `music_to_zip_bytes`는 `to_zip_bytes`와 같은 선택 인자(벡터를 64비트로 담기 등)를 받는다. 이후 step이 쓴다.
- 도구도 테스트한다(`tests/support/test_music_bundles.py`): 초안의 값이 testcase.md 머리와 같은지, 두 번 불러 받은 초안이 서로 독립인지(하나를 바꿔도 다른 하나가 바뀌지 않음), 벡터의 길이가 1인지 본다.

### 테스트 — `tests/adapters/test_bundle.py`에 더한다

테스트를 먼저 쓴다. TC-5.3.1(정상 음악 묶음의 zip을 읽은 값, 그리고 책 묶음을 읽은 결과가 그대로임)과 TC-5.3.2(`segments.jsonl`이 빠진 zip, `tracks.jsonl`의 2번째 줄이 JSON이 아닌 zip)를 옮긴다.

## Acceptance Criteria

```bash
uv run pytest tests/adapters/test_bundle.py tests/support/test_music_bundles.py tests/support/test_bundles.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `files.tracks`나 `files.segments`의 파일을 읽지 않아도 초록이면 TC-5.3.1이 틀렸다(읽은 줄의 값과 줄 번호를 견준다).
- 한 파일을 읽지 못했을 때 나머지 파일을 읽지 않아도 초록이면 TC-5.3.2가 틀렸다(`tracks.jsonl`과 벡터 파일에 읽은 값이 있어야 한다).
- 한 줄을 JSON으로 읽지 못했을 때 그 파일을 통째로 버려도 초록이면 TC-5.3.2가 틀렸다(1번째와 3번째 줄이 남아야 한다).
- 어댑터가 `bundle_type`이 `music`일 때에만 새 파일을 읽어도 초록이면 틀렸다. 어댑터는 종류를 보지 않는다(`bundle_type`이 없는 묶음에 `files.tracks`만 적어 읽어 본다).
- `normal_music_bundle()`이 `track_c`에 구간을 달아 두어도 초록이면 도구의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (어댑터에서 바꾼 곳, `tests/support/music_bundles.py`의 도우미 시그니처와 초안의 필드, 기존 도우미를 넓혔으면 그 내용을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 어댑터에서 규격을 검사하지 마라(필수 필드, 곡 ID의 형식, 범위). 이유: 어댑터가 하는 판단은 "읽을 수 있는가"뿐이고, 검증은 `app/admin/`의 순수 로직이 한다(ADR-048).
- `tests/adapters/test_bundle.py`의 기존 테스트를 고치지 마라. 이유: 책 묶음을 읽은 결과는 바뀌지 않아야 한다.
- `app/admin/`의 파일을 고치지 마라. 이유: 검증은 다음 step들의 일이다.
- 음악 묶음의 초안 도구를 `tests/support/bundles.py`의 `BundleDraft`에 필드를 더하는 방식으로 만들지 마라. 이유: 책 묶음의 테스트가 그 모양에 기대고 있다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
