# Step 1: music-ports

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.1의 T5.1.2, S5.2의 T5.2.1과 "못 박을 것"
- `docs/ADR.md` — **ADR-029**(core는 기능 폴더를 import하지 않는다), **ADR-048**, **ADR-064**, **ADR-065**, **ADR-066**
- `docs/API.md` 4.9절(음악 묶음의 응답과 동작 순서) — 포트가 돌려줘야 하는 값
- `app/core/ports.py` — 책 영역의 포트(`BookStore`, `BookToStore`, `SceneToStore`, `EmbeddingModelInfo`)와 독스트링을 쓰는 방식
- `app/core/gate.py`의 `set_login_lookup_factory`, `app/admin/router.py`의 `set_bundle_reader_factory`와 `get_bundle_reader` — 어댑터를 앱에 넣고 꺼내는 방식
- `tests/core/test_ports.py`, `tests/support/bundles.py`의 `FakeBookStore` — 포트와 가짜를 테스트하는 방식
- `app/music/models.py` — step 0이 만든 모델

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

음악을 저장하는 포트 `MusicStore`, 음원 저장소의 포트 `ObjectStorage`, 음원 저장소를 앱에 넣고 꺼내는 함수, 그리고 이후 step의 테스트가 쓸 가짜를 만든다. 구현체(저장소, R2 어댑터)는 만들지 않는다.

### `app/core/ports.py`에 더할 것

```python
@dataclass(frozen=True)
class SegmentToStore:
    external_id: str                 # 묶음의 구간 ID 그대로
    start_ms: int
    end_ms: int
    valence: float | None            # 평가 라벨 네 값은 묶음에 없으면 None (ADR-041)
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    embeddings: Mapping[str, Sequence[float]]   # 모델 이름 → 이미 길이가 1인 벡터

@dataclass(frozen=True)
class TrackToStore:
    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    storage_key: str                 # "audio/" + 음원 파일 이름 (ADR-062)
    segments: tuple[SegmentToStore, ...]   # 없으면 빈 튜플

@dataclass(frozen=True)
class LoadedTrack:                   # 이미 적재된 곡
    id: str
    storage_key: str

@dataclass(frozen=True)
class SavedTrackVersion:
    id: str
    version_no: int
    is_new: bool                     # 이번 저장으로 처음 적재된 곡인가

class MusicStore(Protocol):
    async def list_embedding_models(self) -> list[EmbeddingModelInfo]: ...
    async def find_loaded_tracks(
        self, *, track_ids: Sequence[str], storage_keys: Sequence[str]
    ) -> list[LoadedTrack]: ...
    async def save_track_versions(self, tracks: Sequence[TrackToStore]) -> list[SavedTrackVersion]: ...

class ObjectStorageError(Exception): ...

@dataclass(frozen=True)
class SignedUrl:
    url: str
    expires_at: datetime             # 시간대가 UTC인 값

class ObjectStorage(Protocol):
    def sign_get_url(self, key: str) -> SignedUrl: ...
    def find_missing_keys(self, keys: Sequence[str]) -> list[str]: ...
```

독스트링에 아래의 약속을 적는다. 구현하는 step과 가짜가 이 약속을 근거로 삼는다.

- `list_embedding_models`: 부를 때마다 저장소에서 읽고, 읽은 값을 담아 두지 않는다(ADR-043).
- `find_loaded_tracks`: `track_ids`에 든 ID를 가졌거나 `storage_keys`에 든 음원 키를 가진 이미 적재된 곡을 돌려준다. 두 목록이 모두 비어 있으면 빈 목록이다. 전체 곡을 읽지 않는다. 데이터베이스가 담을 수 없는 문자열(U+0000, 짝이 없는 서로게이트)이 들어 있어도 예외를 올리지 않고 그 값을 없는 것으로 다룬다.
- `save_track_versions`: 곡마다 새 버전으로 저장한다. 돌려주는 목록은 **곡 ID의 오름차순**이다. 처음 저장하는 곡은 버전 1이고 `is_new`가 참이다. 이미 있는 곡은 제목, 아티스트, 길이, 라이선스, 저작자 표기와 `updated_at`만 바꾸고 `created_at`, `storage_key`, `is_excluded`는 바꾸지 않는다. 이전 버전의 행은 `is_current`만 내리고 지우거나 고치지 않는다(ADR-060). 구간이 없는 곡도 새 버전을 만든다. 커밋하지 않는다.
- `ObjectStorage`: 두 기능 모두 **동기 함수**다. `sign_get_url`은 네트워크에 요청하지 않는다. `find_missing_keys`는 네트워크를 기다리므로 부르는 `service`가 스레드에서 부른다. 받은 키 가운데 저장소에 없는 키를 받은 순서대로 돌려주고, 모두 있으면 빈 목록이다. 저장소에 닿지 못했거나 설정이 없어 쓸 수 없으면 두 기능 모두 `ObjectStorageError`를 던지며, "모두 있음"이나 "모두 없음"으로 답하지 않는다(ADR-061, ADR-064).

### `app/core/storage.py` (새 파일)

```python
ObjectStorageFactory = Callable[[Settings], ObjectStorage]

def set_object_storage_factory(app: FastAPI, factory: ObjectStorageFactory) -> None: ...
def get_object_storage(request: Request) -> ObjectStorage: ...   # FastAPI 의존성
```

- `set_object_storage_factory`는 설정을 읽지 않는다. `create_app()`은 `DATABASE_URL` 없이도 불려야 하기 때문이다.
- `get_object_storage`는 그 앱에서 처음 불릴 때 `factory(get_settings())`로 한 번 만들어 앱에 담아 두고, 다음부터는 같은 객체를 돌려준다. 이유: 음원 저장소의 클라이언트는 만드는 데 시간이 걸리고 요청 사이에 함께 써도 되는 객체다.
- 넣어 둔 함수가 없으면 `set_bundle_reader_factory`가 없을 때와 같은 방식으로 실패한다.
- 이 파일은 `app/adapters/`와 기능 폴더를 import하지 않는다.

테스트를 먼저 쓴다(`tests/core/test_storage.py`): 넣은 함수가 처음 요청에서 한 번만 불리는지, 두 요청이 같은 객체를 받는지, `set_object_storage_factory`만 부르고 요청이 없으면 함수가 불리지 않는지, 서로 다른 두 앱이 서로의 객체를 쓰지 않는지를 본다.

### 가짜 — `tests/support/music.py` (새 파일)

```python
class FakeMusicStore:
    def __init__(
        self,
        *,
        models: Sequence[EmbeddingModelInfo] = (EmbeddingModelInfo("muq-mulan", 512), EmbeddingModelInfo("test-random", 512)),
        loaded: Sequence[LoadedTrack] = (),
        saved: Sequence[SavedTrackVersion] | None = None,
        save_error: Exception | None = None,
    ) -> None: ...
    calls: list[tuple[object, ...]]
    # ("list_embedding_models",), ("find_loaded_tracks", tuple(track_ids), tuple(storage_keys)),
    # ("save_track_versions", tuple(tracks))

class FakeObjectStorage:
    def __init__(
        self,
        keys: Iterable[str] = (),
        *,
        error: Exception | None = None,
        signed: Sequence[SignedUrl] | None = None,
    ) -> None: ...
    keys: set[str]                    # 가지고 있는 키. 테스트가 더하고 뺄 수 있다
    calls: list[tuple[object, ...]]   # ("find_missing_keys", tuple(keys)), ("sign_get_url", key)
    threads: list[int]                # 불린 스레드의 ident
```

- `FakeMusicStore.find_loaded_tracks`는 `loaded` 가운데 ID나 음원 키가 받은 목록에 든 것을 돌려준다. `save_track_versions`는 `saved`가 있으면 그것을, 없으면 받은 곡을 ID의 오름차순으로 버전 1, `is_new` 참으로 돌려준다. `save_error`가 있으면 던진다. `loaded`는 테스트가 호출 사이에 바꿀 수 있는 속성으로 둔다.
- `FakeObjectStorage.find_missing_keys`는 `keys`에 없는 키를 받은 순서대로 돌려준다. `sign_get_url`은 `signed`가 있으면 차례대로 하나씩, 없으면 부를 때마다 다른 주소(키와 순번이 든 `https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com/...` 모양)와 고정된 UTC 시각을 돌려준다. `error`가 있으면 두 기능 모두 던진다.
- 가짜도 테스트한다(`tests/support/test_music.py`). `tests/core/test_ports.py`에 두 가짜가 각 포트를 구조적으로 만족한다는 확인을 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_storage.py tests/core/test_ports.py tests/support/test_music.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `get_object_storage`가 요청마다 `factory`를 불러도 초록이면 틀렸다(불린 횟수를 센다).
- `set_object_storage_factory`가 설정을 읽어도 초록이면 틀렸다(`DATABASE_URL` 없이 `create_app()`과 이 함수를 부르는 테스트가 있어야 한다).
- `FakeObjectStorage.find_missing_keys`가 언제나 빈 목록을 돌려줘도 초록이면 가짜의 테스트가 틀렸다.
- `FakeMusicStore.save_track_versions`가 받은 순서대로 돌려줘도 초록이면 가짜의 테스트가 틀렸다(ID가 내림차순인 곡들을 넘겨 본다).

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (포트와 레코드의 이름과 필드, `app/core/storage.py`의 두 함수, 가짜의 생성자 인자와 `calls`의 모양을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/music/repository.py`, `app/adapters/storage.py`를 만들지 마라. 이유: 이후 step의 일이며, 포트 선언과 구현은 서로 다른 step이다.
- `app/main.py`에서 `set_object_storage_factory`를 부르지 마라. 이유: 넣을 어댑터가 아직 없다. 어댑터를 만드는 step이 잇는다.
- 포트에 객체를 올리거나 지우는 기능을 넣지 마라. 이유: 백엔드는 버킷에 쓰지 않는다(ADR-062, ADR-064).
- `TrackInspector` 포트를 만들지 마라. 이유: 관리자 조회의 step이 선언한다.
- `app/core/storage.py`에서 boto3나 `app/adapters/`를 import하지 마라. 이유: core는 어댑터를 모른다(ARCHITECTURE.md 8절).
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
