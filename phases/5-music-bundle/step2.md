# Step 2: music-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.1 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리("정상 묶음", "옛 묶음"의 곡과 구간의 값), TC-5.1.8 ~ TC-5.1.15
- `docs/API.md` 4.9절 — 음악 묶음의 동작 순서(곡 ID 순으로 잠그는 그림)
- `docs/AI_CONTRACT.md` 6절 — 다시 올릴 때의 동작
- `docs/ADR.md` — **ADR-019**, **ADR-043**, **ADR-047**, **ADR-060**
- `app/core/ports.py` — step 1이 선언한 `MusicStore`, `TrackToStore`, `SegmentToStore`, `LoadedTrack`, `SavedTrackVersion`과 독스트링의 약속
- `app/music/models.py` — step 0의 모델
- `app/books/repository.py` — `BooksRepository`의 `list_embedding_models`, `save_book_version`, 의존성 함수 `get_books_repository`, 담을 수 없는 값을 가리는 `_storable_text`
- `tests/books/test_repository.py`, `tests/support/books.py`(`save_and_commit`, `sized_book`), `tests/support/statements.py`(`recorded_statements`, `locks_rows`) — 저장소를 실제 데이터베이스로 테스트하는 방법

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`MusicStore` 포트를 구현하는 저장소를 만든다. 관리자용 읽기 기능은 이후 step이 같은 클래스에 더한다.

### `app/music/repository.py`

```python
class MusicRepository:
    def __init__(self, session: AsyncSession) -> None: ...
    async def list_embedding_models(self) -> list[EmbeddingModelInfo]: ...
    async def find_loaded_tracks(
        self, *, track_ids: Sequence[str], storage_keys: Sequence[str]
    ) -> list[LoadedTrack]: ...
    async def save_track_versions(self, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]: ...

def get_music_repository(session: ...) -> MusicRepository: ...   # FastAPI 의존성. get_books_repository와 같은 모양
```

`save_track_versions`의 순서(API.md 4.9절의 그림):

1. 받은 곡을 **곡 ID의 오름차순으로** `tracks`에 넣거나 갱신해 그 행들을 잠근다. 처음 넣는 곡은 `is_excluded`가 `false`이고 `storage_key`가 받은 값이다. 이미 있는 곡은 `title`, `artist`, `duration_ms`, `license`, `attribution`, `updated_at`만 바꾼다. `created_at`, `storage_key`, `is_excluded`는 바꾸지 않는다.
2. **잠근 뒤에** 곡마다 가장 큰 `version_no`를 읽어 1을 더한다. 버전이 없던 곡이 처음 적재한 곡이다.
3. 이전 현재 버전의 `is_current`를 내린다. 이전 버전의 구간과 벡터는 건드리지 않는다.
4. 새 버전(`is_current` 참), 구간, 벡터를 넣는다. 구간이 없는 곡도 새 버전을 만든다.
5. 곡 ID의 오름차순으로 `SavedTrackVersion`을 돌려준다.

못 박을 것:

- **문장의 수는 곡과 구간의 수에 비례하지 않는다.** 곡이나 구간마다 문장을 하나씩 보내지 않고 여러 행을 한 문장으로 다룬다. 한 문장에 담을 수 있는 매개변수의 수에 걸려 나눠야 하면 정해진 크기로 나누되, 곡 200개에 구간 2,000개인 묶음이 곡 3개인 묶음보다 20문장 넘게 많아지면 안 된다(TC-5.1.14).
- **행은 언제나 곡 ID의 오름차순으로 잠근다.** 넘겨받은 순서대로 잠그면 곡이 겹치는 두 묶음이 서로를 기다리며 멈춘다. 잠그기 전에 `version_no`를 읽으면 두 적재가 같은 번호를 계산한다(ADR-060).
- **커밋하지 않는다.** 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다(ADR-019).
- `find_loaded_tracks`는 ID가 받은 목록에 있거나 음원 키가 받은 목록에 있는 행만 읽는다. 조건 없이 `tracks` 전체를 읽지 않는다. 두 목록이 비어 있으면 문장을 보내지 않고 빈 목록을 돌려준다. U+0000이나 짝이 없는 서로게이트가 든 값은 질의에 넣기 전에 거른다.
- `list_embedding_models`는 부를 때마다 읽는다. 모델의 목록을 저장소에 담아 두지 않는다.
- 벡터는 모델의 이름으로 `embedding_models`의 행을 찾아 넣는다. 차원이 서로 다른 모델의 벡터가 한 테이블에 함께 들어간다(TC-5.1.15).

### 테스트 도구 — `tests/support/music.py`에 더한다

```python
def normal_tracks() -> tuple[TrackToStore, ...]      # testcase.md 머리의 정상 묶음: track_a, track_b, track_c
def old_tracks() -> tuple[TrackToStore, ...]         # 옛 묶음: track_a 하나 (구간 old1, old2, old3)
def sized_tracks(*, track_count: int, segment_count: int, model: tuple[str, int]) -> tuple[TrackToStore, ...]
async def save_tracks_and_commit(session_factory, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]
```

값은 testcase.md 머리에 적힌 그대로다(제목, 아티스트, 길이, 라이선스, 저작자 표기, 구간의 ID와 범위, `a2`의 평가 라벨, `muq-mulan` 벡터). 벡터는 `tests/support/bundles.py`의 `unit_vector`로 만든다.

### 테스트 — `tests/music/test_repository.py`

`integration` 테스트다. TC-5.1.8부터 TC-5.1.15까지를 옮긴다. `tests/core/test_ports.py`에 `MusicRepository`가 `MusicStore`를 만족한다는 확인을 더한다.

- TC-5.1.11은 두 데이터베이스 세션으로 한다. 둘째 세션의 저장이 첫 세션이 커밋하기 전에는 끝나지 않는다는 것을 시간 제한을 둔 대기로 확인하고, 두 저장 모두 교착 오류 없이 끝나는지 본다.
- TC-5.1.13과 TC-5.1.14는 `recorded_statements`로 보낸 문장을 본다.

## Acceptance Criteria

```bash
uv run pytest tests/music/test_repository.py tests/core/test_ports.py tests/support/test_music.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 넘겨받은 순서대로 돌려주거나 구간이 없는 곡의 버전을 만들지 않아도 초록이면 TC-5.1.8이 틀렸다(`track_c`, `track_a`, `track_b`의 순서로 넘긴다).
- 다시 저장하면서 `is_excluded`를 `false`로 되돌려도, `storage_key`나 `created_at`을 바꿔도, 이전 버전의 구간을 지워도 초록이면 TC-5.1.9가 틀렸다.
- 묶음에 없는 곡의 `updated_at`이나 버전을 건드려도 초록이면 TC-5.1.10이 틀렸다.
- 넘겨받은 순서대로 잠가도(교착), 잠그지 않고 `max(version_no)`를 읽어도 초록이면 TC-5.1.11이 틀렸다.
- 저장소가 스스로 커밋해도 초록이면 TC-5.1.12가 틀렸다.
- ID로만 찾아 다른 곡이 쓰는 음원 키를 놓쳐도, 조건 없이 전체를 읽어도 초록이면 TC-5.1.13이 틀렸다.
- 곡이나 구간마다 `INSERT`를 하나씩 보내도 초록이면 TC-5.1.14가 틀렸다.
- 모델의 목록을 저장소 객체에 담아 두어도 초록이면 TC-5.1.15가 틀렸다(같은 저장소 객체로 두 번 읽는다).

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`MusicRepository`의 세 기능과 의존성 함수의 이름, 저장이 보내는 문장의 수와 나누는 크기, `tests/support/music.py`에 더한 도우미의 시그니처를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 관리자용 읽기 기능(곡의 목록, 곡, 버전)을 만들지 마라. 이유: `TrackInspector` 포트를 선언한 뒤의 step이 만든다.
- `app/admin/`의 파일을 고치지 마라. 이유: 적재 service와 경로는 이후 step의 일이다.
- 저장소에서 음원 저장소(`ObjectStorage`)를 부르지 마라. 이유: 음원이 있는지는 service가 저장 전에 확인한다.
- 저장하면서 `is_excluded`를 바꾸지 마라. 이유: 저작권 문제로 뺀 곡이 다시 올렸다는 이유로 되살아나면 안 된다(D-62).
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
