# Step 11: inspector-service

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.5의 T5.5.1과 "못 박을 것", S5.6의 T5.6.1과 "못 박을 것"
- `docs/backlog/epic-5/testcase.md` — S5.6의 머리말, TC-5.6.1
- `docs/API.md` 4.7절(`audio_url`을 다루는 규칙), 4.12절 — 세 경로의 응답 필드와 순서
- `docs/ADR.md` — **ADR-054**, **ADR-056**, **ADR-063**, **ADR-064**, **ADR-066**
- `app/core/ports.py` — 책 조회의 `BookInspector`와 그 레코드, 그리고 `ObjectStorage`, `SignedUrl`
- `app/admin/books_service.py`, `tests/admin/test_books_service.py` — 관리자용 책 조회 service와 그 테스트
- `app/core/errors.py`의 `NOT_FOUND`
- `tests/support/books.py`의 `FakeBookInspector`, `tests/support/music.py`의 `FakeObjectStorage`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

관리자용 읽기 포트 `TrackInspector`를 선언하고, 그 포트와 `ObjectStorage`로 곡을 조회하는 service를 만든다. 저장소의 구현과 경로는 이후 step의 일이다.

### `app/core/ports.py`에 더할 것

```python
TrackSort = Literal["id", "recent"]

@dataclass(frozen=True)
class InspectedTrackEntry:
    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    is_excluded: bool
    current_version_no: int
    version_count: int
    segment_count: int               # 최신 버전의 구간 수
    created_at: datetime
    updated_at: datetime

@dataclass(frozen=True)
class InspectedTrackPage:
    total_count: int                 # 조건에 맞는 곡 전체의 수. limit과 offset의 영향을 받지 않는다
    tracks: tuple[InspectedTrackEntry, ...]

@dataclass(frozen=True)
class InspectedTrackVersionEntry:
    version_no: int
    is_current: bool
    created_at: datetime
    segment_count: int               # 그 버전의 구간 수

@dataclass(frozen=True)
class InspectedTrack:
    id: str
    title: str
    artist: str
    duration_ms: int
    license: str
    attribution: str
    storage_key: str
    is_excluded: bool
    created_at: datetime
    updated_at: datetime
    versions: tuple[InspectedTrackVersionEntry, ...]   # version_no의 내림차순

@dataclass(frozen=True)
class InspectedSegmentModel:
    name: str
    dim: int
    segment_count: int               # 그 버전에서 이 모델의 벡터가 저장된 구간의 수

@dataclass(frozen=True)
class InspectedSegment:
    external_id: str                 # 묶음의 구간 ID. 데이터베이스의 UUID가 아니다
    start_ms: int
    end_ms: int
    valence: float | None
    arousal: float | None
    tags: tuple[str, ...] | None
    gems: tuple[str, ...] | None
    embedding_models: tuple[str, ...]   # 이 구간에 벡터가 저장된 모델의 이름. 이름의 오름차순

@dataclass(frozen=True)
class InspectedTrackVersion:
    track_id: str
    version_no: int
    is_current: bool
    created_at: datetime
    segment_count: int
    embedding_models: tuple[InspectedSegmentModel, ...]   # 이름의 오름차순
    segments: tuple[InspectedSegment, ...]                # start_ms의 오름차순, 같으면 external_id

class TrackInspector(Protocol):
    async def inspect_tracks(
        self, *, limit: int, offset: int, sort: TrackSort, query: str | None
    ) -> InspectedTrackPage: ...
    async def inspect_track(self, track_id: str) -> InspectedTrack | None: ...
    async def inspect_track_version(
        self, track_id: str, version_no: int
    ) -> InspectedTrackVersion | None: ...
```

독스트링에 아래의 약속을 적는다. 구현하는 step이 이것을 근거로 삼는다(E5 문서 S5.5의 "못 박을 것"과 같다).

- 없는 대상은 예외가 아니라 `None`이다. 데이터베이스가 담을 수 없는 값(32비트 정수를 넘는 버전 번호, U+0000이 든 곡 ID나 찾을 말, 64비트 정수를 넘는 `offset`)도 예외 없이 `None`이나 빈 목록(전체의 수 `0`)이다.
- 목록의 순서: `id`는 곡 ID의 오름차순, `recent`는 `updated_at`의 내림차순이며 같으면 곡 ID의 오름차순이다.
- 찾을 말(`query`): `None`이면 조건이 없다. 있으면 곡 ID가 그 말로 **시작하거나**, 제목에 그 말이 **들어 있거나**, 아티스트에 그 말이 들어 있는 곡이다. 영문의 대소문자를 가리지 않고, `%`, `_`, `\`는 그 글자 그대로 찾는다.
- 벡터의 값과 구간의 UUID는 어느 레코드에도 없다. 곡 정보는 어느 버전을 조회하든 `tracks`의 값이다.

### `app/admin/tracks_service.py` (새 파일)

```python
@dataclass(frozen=True)
class TrackWithAudio:
    track: InspectedTrack
    audio: SignedUrl

class TrackInspectionService:
    def __init__(self, *, inspector: TrackInspector, storage: ObjectStorage) -> None: ...
    async def list_tracks(
        self, *, limit: int, offset: int, sort: TrackSort, query: str | None
    ) -> InspectedTrackPage: ...
    async def get_track(self, track_id: str) -> TrackWithAudio: ...
    async def get_version(self, track_id: str, version_no: int) -> InspectedTrackVersion: ...
```

못 박을 것:

- 포트가 `None`을 돌려주면 `NOT_FOUND.error()`를 올린다. 있으면 받은 값을 그대로 돌려준다.
- **서명된 주소는 `get_track`만 발급한다.** 곡을 찾은 **뒤에** 그 곡의 `storage_key`로 `storage.sign_get_url`을 부른다. 없는 곡에는 발급하지 않는다. 목록과 버전의 기능은 `ObjectStorage`를 부르지 않는다(ADR-063).
- **요청할 때마다 새로 발급한다.** 주소를 service에 담아 두지 않는다.
- `ObjectStorage`가 던진 예외는 그대로 올린다. 주소 없이 곡만 돌려주지 않는다(ADR-064).
- `sign_get_url`은 네트워크를 쓰지 않는 계산이므로 이벤트 루프에서 바로 불러도 된다.
- 이 파일은 SQLAlchemy, `app/music/`, `app/books/`, `app/adapters/`를 import하지 않는다. `app/`에서 import하는 것은 `app.core`뿐이다(ADR-066).

### 가짜 — `tests/support/music.py`에 더한다

```python
class FakeTrackInspector:
    def __init__(
        self,
        tracks: Sequence[InspectedTrack] = (),
        versions: Sequence[InspectedTrackVersion] = (),
        *,
        page: InspectedTrackPage | None = None,
    ) -> None: ...
    calls: list[tuple[object, ...]]
    # ("inspect_tracks", limit, offset, sort, query), ("inspect_track", id), ("inspect_track_version", id, version_no)
```

`inspect_tracks`는 `page`가 있으면 그것을, 없으면 `tracks`로 만든 쪽을 돌려준다(가짜는 정렬과 찾기를 하지 않는다. 받은 인자를 기록할 뿐이다). `inspect_track`과 `inspect_track_version`은 ID와 번호가 같은 넘겨받은 객체 그대로나 `None`을 돌려준다. 가짜도 테스트하고(`tests/support/test_music.py`), `tests/core/test_ports.py`에 가짜가 포트를 만족한다는 확인을 더한다.

### 테스트 — `tests/admin/test_tracks_service.py` (새 파일)

`unit` 테스트다. 테스트를 먼저 쓴다. TC-5.6.1을 옮긴다. 없는 곡과 없는 버전에서 `NOT_FOUND`가 올라오고 `FakeObjectStorage.calls`가 비어 있는지, 있는 곡에서 `sign_get_url`이 그 곡의 음원 키로 한 번 불리고 돌려준 주소와 만료 시각이 그대로 담기는지, 버전과 목록에서 `ObjectStorage`가 불리지 않는지, 두 번 조회하면 두 번 발급하는지, `ObjectStorage`가 예외를 던지면 그대로 올라오는지를 본다. 이 파일이 import하는 `app/`의 모듈이 `app.core`뿐임을 AST로 확인한다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_tracks_service.py tests/core/test_ports.py tests/support/test_music.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 곡을 찾기 전에 주소를 발급해도 초록이면 TC-5.6.1이 틀렸다(없는 곡에서 `sign_get_url`이 불리지 않아야 한다).
- 버전이나 목록을 조회하면서 주소를 발급해도 초록이면 TC-5.6.1이 틀렸다.
- 발급한 주소를 service에 담아 두고 다시 써도 초록이면 틀렸다(같은 service로 같은 곡을 두 번 조회해 가짜가 두 번 불렸는지 본다).
- `ObjectStorage`의 예외를 잡아 주소 없이 돌려줘도 초록이면 틀렸다.
- 포트가 `None`을 줬을 때 `None`을 그대로 돌려줘도 초록이면 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (포트와 레코드의 이름과 필드, service의 세 기능과 `TrackWithAudio`, `FakeTrackInspector`의 생성자와 `calls`의 모양을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/music/repository.py`에 읽기 기능을 구현하지 마라. 이유: 다음 step의 일이다.
- 경로와 응답 형식(`tracks_router.py`, `tracks_schemas.py`)을 만들지 마라. 이유: 이후 step의 일이다.
- 음악 조회의 코드를 `app/admin/service.py`나 `books_service.py`에 넣지 마라. 이유: 조회는 `tracks_`로 시작하는 파일에 둔다(ADR-066).
- service에서 `limit`이나 `q`의 형식을 검사하지 마라. 이유: 요청의 형식은 경로가 검사한다.
- 레코드에 벡터의 값이나 구간의 UUID 필드를 넣지 마라. 이유: 조회는 벡터의 값을 내주지 않는다(ADR-063).
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
