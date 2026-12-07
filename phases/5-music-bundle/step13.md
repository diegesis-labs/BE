# Step 13: inspector-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.6 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, S5.6의 머리말, TC-5.6.2 ~ TC-5.6.13
- `docs/API.md` 2.1절(시각의 형식), 2.2절, 2.3절, 3절, 4.7절(`audio_url`), 4.12절 — 세 경로의 요청, 응답 예시, 필드
- `docs/ADR.md` — **ADR-033**, **ADR-052**, **ADR-054**, **ADR-055**, **ADR-057**(검증이 실패할 수 없는 경로에는 400을 싣지 않는다), **ADR-058**(경로의 번호), **ADR-063**, **ADR-066**
- `app/admin/tracks_service.py` — step 11의 `TrackInspectionService`, `TrackWithAudio`
- `app/music/repository.py`의 `MusicRepository`, `get_music_repository`
- `app/core/storage.py`의 `get_object_storage`
- `app/admin/books_router.py`, `app/admin/books_schemas.py` — 관리자용 책 조회의 경로와 응답 형식(같은 모양으로 만든다)
- `app/core/schemas.py`의 `UtcDateTime`, `PathInt`, `app/core/errors.py`의 `NOT_FOUND`, `raises`, `validation_error_openapi_response`, `app/core/gate.py`의 `require_admin`
- `app/main.py`
- `tests/admin/test_books_router.py`, `tests/admin/test_books_router_integration.py`, `tests/test_main_routes.py`, `tests/test_main_openapi.py`, `tests/support/openapi.py`, `tests/support/gated_app.py`
- `tests/support/music.py`, `tests/support/music_bundles.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

관리자용 곡 조회의 세 경로와 응답 형식을 만들어 앱에 등록한다.

| 경로 | service의 기능 |
| --- | --- |
| `GET /api/admin/tracks` | `list_tracks` |
| `GET /api/admin/tracks/{track_id}` | `get_track` |
| `GET /api/admin/tracks/{track_id}/versions/{version_no}` | `get_version` |

### `app/admin/tracks_schemas.py` (새 파일)

응답의 필드와 이름은 API.md 4.12절의 예시 그대로다. 이름은 `AdminTrack`으로 시작하게 지어 다른 폴더의 응답 형식과 겹치지 않게 한다(문서의 스키마 이름에 모듈 경로가 붙으면 안 된다).

- 목록: `{"total_count", "tracks": [...]}`. 항목은 정확히 `id`, `title`, `artist`, `duration_ms`, `license`, `is_excluded`, `current_version_no`, `version_count`, `segment_count`, `created_at`, `updated_at`이다. `attribution`과 `audio_url`은 없다.
- 곡: 정확히 `id`, `title`, `artist`, `duration_ms`, `license`, `attribution`, `storage_key`, `is_excluded`, `audio_url`, `audio_url_expires_at`, `created_at`, `updated_at`, `versions`. `versions`의 항목은 정확히 `version_no`, `is_current`, `created_at`, `segment_count`다.
- 버전: 정확히 `track_id`, `version_no`, `is_current`, `created_at`, `segment_count`, `embedding_models`, `segments`. `embedding_models`의 항목은 `name`, `dim`, `segment_count`이고, `segments`의 항목은 정확히 `id`, `start_ms`, `end_ms`, `valence`, `arousal`, `tags`, `gems`, `embedding_models`다.
- 시각(`created_at`, `updated_at`, `audio_url_expires_at`)은 `UtcDateTime`이다.
- 평가 라벨 네 필드는 `null`이 될 수 있다. **`null`인 필드를 응답에서 빼지 않고, 기본값을 두지 않는다.** 빈 목록은 빈 목록으로 담는다.
- 이 파일은 선언만 한다. 판정하는 함수를 넣지 않는다(TDD 가드가 이 파일을 선언 파일로 통과시킨다).

### `app/admin/tracks_router.py` (새 파일)

```python
router = APIRouter(prefix="/api/admin/tracks", tags=["admin"], dependencies=[Depends(require_admin)])

def get_track_inspection_service(
    inspector: Annotated[MusicRepository, Depends(get_music_repository)],
    storage: Annotated[ObjectStorage, Depends(get_object_storage)],
) -> TrackInspectionService: ...
```

못 박을 것:

- **관문이 먼저다.** `require_admin`이 저장소를 읽거나 주소를 발급하거나 쿼리와 번호를 검사하기 전에 끝난다. 관리자가 아닌 사람의 요청은 없는 곡을 조회해도 `404`가 아니라 `401`이나 `403`이고, `limit=0`이나 `versions/abc`를 보내도 `400`이 아니라 `403 ADMIN_ONLY`다. `books_router.py`가 이것을 어떻게 지켰는지 보고 같은 방법을 쓴다.
- **쿼리.** `limit`은 1 이상 200 이하의 정수이고 기본값 `50`, `offset`은 0 이상의 정수이고 기본값 `0`, `sort`는 `id`와 `recent` 가운데 하나이고 기본값 `id`다. 어긋나면 `400 VALIDATION_ERROR`이고 `detail`의 `field`가 그 매개변수의 이름이다. 범위를 벗어난 값을 가까운 값으로 고쳐 받지 않는다. FastAPI의 기본 `422`가 나가지 않는다(공통 에러 처리가 `400`으로 바꾼다).
- **`q`.** **받은 값 그대로의 길이**가 100자를 넘으면 `400 VALIDATION_ERROR`다(`field`는 `q`). 그다음에 앞뒤 공백을 뗀다. 뗀 뒤 빈 값이면 `q`를 보내지 않은 것과 같게(`query=None`) 다루고, 그렇지 않으면 공백을 뗀 값으로 찾는다. 가운데의 공백은 그대로 둔다. 공백 99개 뒤에 글자 둘이 붙은 101자는 `400`이다.
- **`version_no`**는 `PathInt`로 받는다. 정수가 아니면(`abc`, `1.5`, `+1`, `1.0`) `400 VALIDATION_ERROR`이고, 정수이면 `0`이나 음수나 아주 큰 수여도 저장소가 없다고 답해 `404`다(ADR-058).
- **`track_id`의 형식은 검사하지 않는다.** 제약 없는 문자열로 받으며, 형식에 맞지 않는 값(`Track A`, U+0000)은 없는 곡이므로 `404`다(ADR-054).
- **`audio_url`은 곡 하나의 경로만 담는다.** service가 돌려준 주소를 글자 하나도 고치지 않고 담고, `audio_url_expires_at`은 service가 돌려준 만료 시각이다. 목록과 버전의 응답에는 `audio_url`이라는 키가 없다. 주소를 로그에 남기지 않는다.
- **경로는 레코드를 응답 형식으로 바꾸기만 한다.** 구간의 `id`는 `external_id`다.
- **문서(OpenAPI).** 세 경로에 `401`, `403`(`NOT_ALLOWED`, `ADMIN_ONLY`), `500`이 실린다. `404 NOT_FOUND`는 곡과 버전의 경로에만(`@raises(NOT_FOUND)`), `400 VALIDATION_ERROR`는 목록과 버전의 경로에만 실린다. 곡 하나의 경로는 검증이 실패할 수 없으므로 `400`이 없다(ADR-057). `sort`는 문서에서 `id`와 `recent`만 받는 값으로 실린다.
- 메서드는 `GET`뿐이다. 새 경로를 공개 경로의 목록에 더하지 않는다.
- **import.** `app/admin/` 안에서 `app.music`을 import하는 파일은 `router.py`와 이 파일 둘뿐이고, 둘 다 `app.music.repository`만 import한다. 묶음 적재의 파일(`router.py`, `service.py`, `schemas.py`)과 `books_`로 시작하는 파일에 `/tracks` 경로나 음악 조회의 코드를 넣지 않는다(ADR-066).

### `app/main.py`

`tracks_router`를 `admin_tracks_router`라는 이름으로 따로 등록한다.

### 테스트

테스트를 먼저 쓴다.

- `tests/admin/test_tracks_router.py` — `unit`. `TrackInspector`와 `ObjectStorage`를 가짜로 바꾼다(의존성 덮어쓰기). TC-5.6.2부터 TC-5.6.10까지.
  - TC-5.6.2, TC-5.6.4, TC-5.6.6: 관문에서 거절된 요청에서 두 가짜의 `calls`가 비어 있음을 본다.
  - TC-5.6.3: 가짜가 받은 인자(`limit`, `offset`, `sort`, `query`)를 본다.
  - TC-5.6.5: 가짜가 받은 `query`가 차례로 `"quiet"`, `None`, `None`, `"Quiet Streets"`다.
  - TC-5.6.7: `FakeObjectStorage(signed=[...])`로 부를 때마다 다른 주소를 준다.
  - TC-5.6.9: 문서의 대조와 Epic 1의 관문 테스트(TC-1.5.2, TC-1.5.4)가 공개 경로의 목록을 고치지 않은 채 통과함을 본다.
  - TC-5.6.10: import를 AST로 본다. 기존의 `tests/admin/test_router.py`에 "`app.books`나 `app.music`을 import하는 파일"을 세는 단언이 있으면 이 Epic의 규칙에 맞게 고친다.
- `tests/admin/test_tracks_router_integration.py` — `integration`. 실제 데이터베이스를 쓰고 `ObjectStorage`만 가짜로 바꾼다. TC-5.6.11부터 TC-5.6.13까지. 곡은 **묶음 적재 경로로** 올린다(옛 묶음, 정상 묶음의 순서). 본문의 키를 정확히 견주고, 응답의 어디에도 길이가 512인 숫자 목록이 없음을 본다. 실제 응답을 `tests/support/openapi.py`의 `mismatches`로 문서의 스키마에 대어 본다(TC-5.6.9의 뒤 부분).
- `tests/test_main_routes.py`의 `EXPECTED_ROUTES`와 `tests/test_main_openapi.py`의 `EXPECTED_ERRORS`에 세 경로를 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_tracks_router.py tests/admin/test_tracks_router_integration.py tests/admin/test_router.py tests/test_main_routes.py tests/test_main_openapi.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 관문을 걸지 않거나 `require_user`만 걸어도 초록이면 TC-5.6.2가 틀렸다(역할이 `user`인 사람이 `403 ADMIN_ONLY`).
- 관문보다 쿼리나 번호의 검사가 먼저여서 `user`의 `limit=0`이 `400`이 되어도 초록이면 TC-5.6.4와 TC-5.6.6이 틀렸다.
- `limit=201`을 `200`으로 고쳐 받아도, `sort=name`을 기본값으로 받아도 초록이면 TC-5.6.4가 틀렸다.
- 공백만 든 `q`로 저장소를 불러 빈 목록을 내도, 가운데의 공백까지 떼도, 공백을 뗀 뒤의 길이로 100자를 검사해도 초록이면 TC-5.6.5가 틀렸다.
- `+1`이나 `1.0`을 정수로 받아도 초록이면 TC-5.6.6이 틀렸다.
- 주소를 담아 두었다가 다시 써도, 목록의 곡마다 주소를 발급해도, 목록이나 버전의 응답에 `audio_url`이 있어도 초록이면 TC-5.6.7이 틀렸다(가짜가 불린 횟수가 정확히 둘).
- `ObjectStorage`가 실패했을 때 주소 없이 `200`을 주거나, 목록과 버전의 경로까지 `500`이 되어도 초록이면 TC-5.6.8이 틀렸다.
- 곡 하나의 경로의 문서에 `400`이 실려도, 평가 라벨이 `null`이 될 수 없다고 실려도 초록이면 TC-5.6.9가 틀렸다.
- `null`인 평가 라벨을 응답에서 빼도, 옛 버전의 구간 대신 최신 버전의 구간을 내도 초록이면 TC-5.6.12가 틀렸다.
- 곡 ID의 형식을 검사해 `Track%20A`에 `400`을 줘도, `versions/0`에 `400`을 줘도, `99999999999999999999`에 `500`이 나도 초록이면 TC-5.6.13이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (경로와 응답 형식의 클래스 이름, 의존성 함수, 통합 테스트의 도우미, `EXPECTED_ROUTES`와 `EXPECTED_ERRORS`에 더한 것, 고친 기존 단언을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `is_excluded`를 바꾸는 경로, 곡을 지우는 경로, 음원을 올리는 경로를 만들지 마라. 이유: 만들지 않기로 했다. README의 SQL로 한다(D-62, ADR-062).
- 독자용 곡 조회 경로를 만들지 마라. 이유: E6의 일이다.
- 응답에 계약에 없는 필드(벡터의 값, 구간의 UUID, 올린 사람)를 더하지 마라. 이유: 프론트엔드가 문서에서 타입을 만든다(ADR-063).
- 서명된 주소를 캐시하거나 로그에 남기지 마라. 이유: 로그를 볼 수 있는 사람이 음원을 받을 수 있게 되면 안 된다.
- 음악 조회의 코드를 `app/admin/router.py`, `schemas.py`, `books_*.py`에 넣지 마라. 이유: 조회는 `tracks_`로 시작하는 세 파일에 둔다(ADR-066).
- `scripts/hooks/tdd-guard.sh`를 고치지 마라. 이유: `app/admin/tracks_schemas.py`의 예외는 이미 들어 있다. 다른 예외가 필요하면 `blocked`로 멈춘다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
