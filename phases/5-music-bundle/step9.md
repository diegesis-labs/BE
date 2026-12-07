# Step 9: load-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.4 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, S5.4의 머리말, TC-5.4.1 ~ TC-5.4.10
- `docs/API.md` 2.3절, 4.9절 — 음악 묶음의 응답 필드, 오류의 설명, 동작 순서의 그림
- `docs/ADR.md` — **ADR-019**, **ADR-044**, **ADR-061**, **ADR-064**, **ADR-065**, **ADR-066**
- `app/admin/service.py` — **전체를 읽는다.** 책 묶음의 적재 service(`BundleService`, `BundleLoadResult`, `BUNDLE_INVALID`, `_rejected`, `_displayable`)
- `app/admin/music_validation.py` — `validate_music_bundle`, `referenced_tracks`, `MusicValidation`
- `app/core/ports.py` — `MusicStore`, `ObjectStorage`, `ObjectStorageError`, `SavedTrackVersion`, `LoadedTrack`
- `tests/admin/test_service.py` — 책 묶음 적재 service의 테스트
- `tests/support/music.py`(`FakeMusicStore`, `FakeObjectStorage`), `tests/support/music_bundles.py`, `tests/support/bundles.py`(`FakeBundleReader`, `FakeBookStore`)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

적재 service가 읽은 묶음의 종류로 책과 음악을 가르게 하고, 음악 묶음의 적재(이미 적재된 곡의 조회, 검증, 음원의 확인, 저장)를 만든다. 경로와 응답 형식은 다음 step의 일이다.

### `app/admin/service.py`

```python
@dataclass(frozen=True)
class MusicLoadResult:
    bundle_type: str                       # "music"
    track_count: int
    new_track_count: int
    segment_count: int
    tracks: tuple[SavedTrackVersion, ...]  # 곡 ID의 오름차순
    ignored_fields: tuple[IgnoredField, ...]
    normalized_embeddings: tuple[NormalizedEmbeddings, ...]

class BundleService:
    def __init__(
        self,
        *,
        reader: BundleReader,
        store: BookStore,
        book_schema_version_no: int,
        music_store: MusicStore,
        object_storage: ObjectStorage,
        music_schema_version_no: int,
    ) -> None: ...
    async def load(self, data: bytes) -> BundleLoadResult | MusicLoadResult: ...
```

`load`의 순서(API.md 4.9절의 그림):

1. 묶음을 읽는다(스레드). `manifest.json`을 읽지 못했으면 지금처럼 읽기의 오류로 거부한다. `MusicStore`와 `ObjectStorage`를 부르지 않는다.
2. `manifest.json`이 객체이고 `bundle_type`이 `"music"`이면 음악 묶음의 길로, **그 밖의 모든 경우는 지금의 책 묶음의 길로** 간다. 책 묶음의 길의 코드와 동작은 바꾸지 않는다(모르는 종류는 지금처럼 책 묶음 검증이 `manifest.json`의 오류 하나로 거부한다).
3. 음악 묶음의 길:
   1. `referenced_tracks(bundle)`로 뽑은 ID와 음원 키로 `music_store.find_loaded_tracks`를 부르고, `music_store.list_embedding_models`를 부른다.
   2. `validate_music_bundle`을 스레드에서 돌린다(받는 번호는 `music_schema_version_no`).
   3. `stopped`이면 그 오류 하나로 거부한다. 읽기의 오류나 검증의 오류가 하나라도 있으면 둘을 모두 담아 거부한다. **이때 `ObjectStorage`를 부르지 않는다.**
   4. 오류가 없으면 검증을 마친 곡들의 음원 키를 `object_storage.find_missing_keys`에 **한 번** 넘긴다(스레드). 없는 키가 있으면 곡마다 `tracks.jsonl`의 그 곡의 줄(`MusicValidation.track_line_nos`, `tracks_file`)을 가리키는 오류를 하나씩 만들어 거부한다. `reason`에는 음원 파일의 이름이 들어간다. 저장하지 않는다.
   5. 모두 있으면 `music_store.save_track_versions`로 저장하고 결과를 만든다.

못 박을 것:

- **검증 오류가 있는 묶음을 두고 음원 저장소에 요청하지 않는다.** 규격이 틀린 묶음이 저장소의 상태에 따라 `500`을 받으면 안 된다(ADR-065).
- **`ObjectStorage`가 던진 예외(`ObjectStorageError`)는 그대로 올린다.** `BUNDLE_INVALID`로 바꾸지 않고, 음원이 없는 것으로 다루지 않으며, 저장하지 않는다. 공통 에러 처리가 `500 INTERNAL_ERROR`로 응답한다(ADR-061).
- **저장 중에 난 예외도 그대로 올린다.**
- **없는 음원은 모두 알린다.** 처음 하나만 알리지 않는다. 오류의 순서는 `tracks.jsonl`의 줄 순서다.
- **묶음을 읽는 일, 검증, 음원의 확인은 스레드에서 돌린다**(`asyncio.to_thread`). `MusicStore`는 이벤트 루프에서 부른다(데이터베이스 세션은 스레드를 넘나들 수 없다).
- **service에 상태를 담아 두지 않는다.** 이미 적재된 곡과 등록된 모델은 적재할 때마다 저장소에서 읽는다(ADR-043).
- `tracks`는 저장이 돌려준 순서(곡 ID의 오름차순)다. `track_count`는 그 길이, `new_track_count`는 `is_new`인 곡의 수, `segment_count`는 이번에 저장한 구간의 수(검증을 마친 곡들의 구간의 합)다.
- `ignored_fields`와 `normalized_embeddings`는 책 묶음의 결과와 같은 방식으로(`_displayable`) 담는다. 없으면 빈 튜플이다.
- **로그.** 성공하면 곡의 수, 처음 적재한 곡의 수, 구간의 수, 무시한 필드의 수, 정규화한 벡터의 수를 남긴다. 거부하면 지금처럼 오류의 수를 남긴다. 곡의 제목, 저작자 표기, 오류의 `reason`, 음원 키의 목록은 남기지 않는다.
- **의존 방향.** 이 파일은 SQLAlchemy, `app/music/`, `app/books/`, `app/adapters/`를 import하지 않고 포트와 검증 로직에만 기댄다. R2나 boto3라는 이름을 모른다.
- 책 묶음의 적재는 `music_store`와 `object_storage`를 부르지 않는다. 음원 저장소의 설정이 비어 있어도 책 묶음은 적재된다(ADR-064).

### 테스트 — `tests/admin/test_service.py`

`unit` 테스트다. 가짜 `BundleReader`, `FakeBookStore`, `FakeMusicStore`, `FakeObjectStorage`를 끼운다. 테스트를 먼저 쓴다.

- TC-5.4.1부터 TC-5.4.10까지를 옮긴다.
  - TC-5.4.1: 호출의 **순서**를 본다. `find_missing_keys`가 `save_track_versions`보다 먼저, 한 번, 세 키로 불렸다.
  - TC-5.4.2, TC-5.4.3: `FakeObjectStorage(error=...)`를 끼워, 불리면 테스트가 실패하게 한다.
  - TC-5.4.7: 책 묶음을 적재할 때 `FakeMusicStore`와 `FakeObjectStorage`의 `calls`가 비어 있다.
  - TC-5.4.9: 가짜 reader와 `FakeObjectStorage.threads`로 이벤트 루프의 스레드와 다른 스레드에서 불렸음을 본다.
  - TC-5.4.10: `caplog`으로 로그를 모아 곡의 제목(`Quiet Streets`), 저작자 표기, `reason`의 글자가 없음을 본다.
- 기존 테스트는 `BundleService`의 생성자에 새 인자를 넘기도록만 고친다. 다만 **`bundle_type`이 `music`인 책 묶음이 거부되는 것을 기대하던 기존 케이스**(이 파일의 `pytest.param("bundle_type", "music", ...)`)는 이제 음악 묶음의 길로 가므로, 이 Epic의 동작에 맞게 고친다(여전히 `BUNDLE_INVALID`이고 `BookStore`에 저장하지 않지만, `detail`은 음악 묶음 검증의 오류다). `tests/admin/test_router.py`와 `test_router_integration.py`가 `BundleService`를 직접 만들면 같은 방식으로 인자만 맞춘다. `app/admin/router.py`의 `get_bundle_service`는 이 step에서 검사가 통과하는 데 필요한 만큼만 고치고(새 인자를 넘김), 응답 형식은 다음 step이 고친다. 다음 step 전까지 경로가 음악 묶음의 결과를 응답으로 바꾸지 못하는 것은 괜찮다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_service.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 음원을 확인하지 않고 저장해도, 저장한 뒤에 확인해도 초록이면 TC-5.4.1이 틀렸다(두 가짜의 호출 순서를 한 목록에 기록해 견준다).
- 검증 오류가 있는 묶음에서 `find_missing_keys`를 불러도 초록이면 TC-5.4.2가 틀렸다.
- 읽기의 오류만 있는 묶음에서 음원을 확인해도, 읽기의 오류가 있을 때 검증을 건너뛰어도 초록이면 TC-5.4.3이 틀렸다.
- 없는 음원을 처음 하나만 알려도, 오류가 `manifest.json`을 가리켜도 초록이면 TC-5.4.4가 틀렸다(`line_no` `2`와 `3`).
- `ObjectStorageError`를 잡아 `BUNDLE_INVALID`로 바꾸거나 "모두 없음"으로 다뤄도 초록이면 TC-5.4.5가 틀렸다.
- `find_loaded_tracks`에 빈 목록을 넘기거나(곡 전체를 읽으려는 것), 숫자인 `id`를 넘기다 예외가 나도 초록이면 TC-5.4.7이 틀렸다.
- 책 묶음을 적재하면서 `ObjectStorage`를 불러도 초록이면 TC-5.4.7이 틀렸다.
- 이미 적재된 곡의 목록을 service 객체에 담아 두어도 초록이면 TC-5.4.8이 틀렸다(같은 service로 두 번 적재한다).
- `find_missing_keys`를 이벤트 루프에서 불러도 초록이면 TC-5.4.9가 틀렸다.
- `new_track_count`를 `track_count`로 채워도 초록이면 TC-5.4.1이 틀렸다(`3`과 `2`).

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`BundleService`의 생성자 인자, `MusicLoadResult`의 필드, 종류를 가르는 곳, 기존 테스트에서 고친 케이스, `get_bundle_service`를 어디까지 고쳤는지를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 응답 형식(`app/admin/schemas.py`)과 OpenAPI를 이 step에서 고치지 마라. 이유: 다음 step의 일이다.
- 책 묶음의 길의 동작을 바꾸지 마라. 이유: Epic 3의 동작은 그대로여야 한다. 고쳐도 되는 기존 케이스는 음악 묶음이 책 묶음의 규칙으로 거부되기를 기대하던 것뿐이다.
- service에서 `app.music`, `app.adapters`, `sqlalchemy`, `boto3`를 import하지 마라. 이유: service는 포트에만 기댄다(ADR-066).
- 음원을 곡마다 따로 확인하지 마라. 이유: 저장소에 곡의 수만큼 요청하게 된다. 키를 한 번에 넘긴다(ADR-065).
- 음원이 일부 없을 때 있는 곡만 저장하지 마라. 이유: 묶음의 일부만 저장하지 않는다(ADR-019).
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
