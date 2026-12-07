# Step 10: load-router

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.4 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, S5.4의 머리말, TC-5.4.11 ~ TC-5.4.23
- `docs/API.md` 2.2절, 2.3절, 2.4절, 4.9절 — 음악 묶음의 응답 예시와 필드
- `docs/ADR.md` — **ADR-033**, **ADR-049**, **ADR-052**(OpenAPI에 오류를 싣는 방법), **ADR-063**, **ADR-064**, **ADR-066**
- `docs/backlog/epic-3/testcase.md` — TC-3.5.1, TC-3.5.7, TC-3.5.14
- `app/admin/service.py` — step 9의 `BundleService`, `MusicLoadResult`
- `app/admin/router.py`, `app/admin/schemas.py` — 적재 경로와 응답 형식
- `app/music/repository.py`의 `get_music_repository`, `app/core/storage.py`의 `get_object_storage`
- `app/core/config.py`의 `music_bundle_schema_version_no`
- `tests/admin/test_router.py`, `tests/admin/test_router_integration.py`, `tests/test_main_openapi.py`, `tests/support/openapi.py` — 적재 경로의 테스트와, 실제 응답을 문서의 스키마에 대어 보는 도구(`mismatches`)
- `tests/support/music.py`, `tests/support/music_bundles.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

적재 경로가 음악 묶음의 결과를 응답하게 하고, `MusicStore`와 `ObjectStorage`의 구현체를 넣는다.

### `app/admin/schemas.py`

응답은 묶음의 종류에 따라 두 모양 가운데 하나다(API.md 4.9절).

```python
class LoadedTrackItem(BaseModel):      # {"id": "track_a", "version_no": 2}
    id: str
    version_no: int

class LoadedMusic(BaseModel):
    track_count: int
    new_track_count: int
    segment_count: int
    tracks: list[LoadedTrackItem]

class BookBundleLoadResponse(BaseModel):
    bundle_type: Literal["book"]
    book: LoadedBook
    ignored_fields: list[IgnoredFieldItem]
    normalized_embeddings: list[NormalizedEmbeddingsItem]

class MusicBundleLoadResponse(BaseModel):
    bundle_type: Literal["music"]
    music: LoadedMusic
    ignored_fields: list[IgnoredFieldItem]
    normalized_embeddings: list[NormalizedEmbeddingsItem]

BundleLoadResponse = Annotated[
    BookBundleLoadResponse | MusicBundleLoadResponse, Field(discriminator="bundle_type")
]
```

- **없는 쪽을 `null`로 담지 않는다.** 음악 묶음의 응답에는 `book`이라는 키가 없고, 책 묶음의 응답에는 `music`이라는 키가 없다.
- **OpenAPI 문서에는 두 모양이 `bundle_type`의 값으로 구분되는 합으로 실린다.** 프론트엔드가 문서에서 타입을 만들기 때문이다. `book`과 `music`이 모두 선택인 한 모양으로 실리면 안 된다.
- 책 묶음의 응답의 JSON은 지금과 글자 하나까지 같다. 문서의 스키마 이름에 모듈 경로가 붙지 않게, 다른 폴더의 응답 형식과 겹치지 않는 이름을 쓴다.
- `ignored_fields`와 `normalized_embeddings`는 없을 때 빈 목록이며 기본값을 두지 않는다.

### `app/admin/router.py`

- `get_bundle_service`가 `music_store`(`app/music/repository.py`의 `get_music_repository`), `object_storage`(`app/core/storage.py`의 `get_object_storage`), `music_schema_version_no`(이 요청에서 읽은 `get_settings().music_bundle_schema_version_no`)를 넘긴다.
- `_response`가 결과의 종류에 맞는 응답을 만든다. 경로는 값을 응답 형식으로 바꾸기만 한다.
- 관문(`require_admin`), 출처 확인, 크기의 상한, 오류의 문서(`@raises(CONTENT_TOO_LARGE, BUNDLE_INVALID)`)는 지금 그대로다. 관문과 출처 확인이 묶음을 읽고 저장소를 부르기 전에 끝난다.
- `app/admin/`에서 `app/music/`을 import하는 곳은 이 파일이 `app.music.repository`에서 저장소와 의존성 함수를 가져오는 것뿐이다(ADR-066).

`app/main.py`는 step 4에서 음원 저장소를 이미 이어 두었다. 더 이을 것이 있으면 잇는다.

### 테스트

테스트를 먼저 쓴다.

- `tests/admin/test_router_integration.py`(또는 같은 폴더의 `test_router_music_integration.py`) — `integration`. TC-5.4.11부터 TC-5.4.22까지. 실제 데이터베이스와 zip 어댑터를 쓰고(`music_to_zip_bytes`), **`ObjectStorage`만** 가짜로 바꾼다(`set_object_storage_factory`에 `FakeObjectStorage`를 돌려주는 함수를 넣거나 의존성을 덮어쓴다).
  - TC-5.4.11: 본문의 키를 **정확히** 견준다. `"book" not in body`를 단언한다. 네 테이블의 행 수를 SQL로 센다.
  - TC-5.4.17: `MusicStore`의 구현체를, 실제 저장소로 저장한 뒤 예외를 던지는 것으로 바꾼다(의존성 덮어쓰기). 응답 뒤에 네 테이블에 행이 없음을 본다.
  - TC-5.4.18: `BundleReader`와 `ObjectStorage`가 불린 횟수를 세어, 네 경우 모두 0임을 본다.
  - TC-5.4.20: 묶음을 둘로 나눈다. 정상 묶음에서 곡과 구간과 벡터를 `track_a`·`track_c`의 것과 `track_b`의 것으로 가른다.
  - TC-5.4.21: 설정의 `MUSIC_BUNDLE_SCHEMA_VERSION_NO`를 `2`로 둔 앱. 책 묶음(`schema_version_no` 1)이 여전히 `200`임을 함께 본다.
  - TC-5.4.22: `ObjectStorage`를 가짜로 바꾸지 **않고**, R2 값이 없는 설정으로 만든 앱을 쓴다(`app/adapters/storage.py`의 `object_storage_from_settings`가 `UnconfiguredObjectStorage`를 준다). 소켓을 여는 함수를 부르면 실패하게 바꾼 채로 돌린다.
- `tests/admin/test_router.py`와 `tests/test_main_openapi.py` — TC-5.4.23. `/api/openapi.json`에서 적재 경로의 `200` 응답 스키마가 두 모양의 합(`oneOf`나 `anyOf`)이고 `bundle_type`의 값으로 갈리는지, 음악 묶음의 모양에 `music`이 필수이고 `book`이 없는지 본다. TC-5.4.11, TC-5.4.13, TC-5.4.16과 TC-3.5.1의 **실제 응답**을 `tests/support/openapi.py`의 `mismatches`로 문서의 스키마에 대어 본다. 그 도구가 합(`oneOf`, `discriminator`)을 대조하지 못하면 도구를 넓히고 도구의 테스트(`tests/support/test_openapi.py`)를 더한다.
- **고치는 기존 테스트.** `tests/admin/test_router_integration.py`의 TC-3.5.7의 뒤의 경우(`test_music_bundle_is_bundle_invalid`)는 책 묶음의 `bundle_type`만 `music`으로 바꾼 묶음이 "manifest.json의 오류 하나"로 끝나기를 기대한다. 이제 그 묶음은 음악 묶음으로 검증되므로, 이 Epic의 동작에 맞게 고친다(`422 BUNDLE_INVALID`이고 데이터베이스에 아무것도 저장되지 않는다는 것은 그대로 단언한다). 모르는 종류(`audio`)가 `manifest.json`의 오류 하나로 끝나는 케이스가 없으면 더한다. `BundleLoadResponse`의 이름에 기대던 테스트는 새 이름에 맞춘다. 그 밖의 Epic 3 테스트는 고치지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/ tests/test_main_openapi.py tests/test_main_routes.py tests/support/test_openapi.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 음악 묶음의 응답에 `"book": null`을 담아도 초록이면 TC-5.4.11이 틀렸다(키의 집합을 정확히 견준다).
- `music.tracks`가 묶음의 줄 순서여도, 구간이 없는 `track_c`가 빠져도 초록이면 TC-5.4.11이 틀렸다(정상 묶음의 줄 순서를 섞어 올리는 케이스를 둔다).
- 오류가 있는데 일부 곡을 저장해도 초록이면 TC-5.4.13이 틀렸다(네 테이블을 모두 센다).
- 음원이 하나 없을 때 나머지 곡만 적재해도 초록이면 TC-5.4.14가 틀렸다.
- 다른 곡이 쓰는 음원을 가리키는 묶음이 유니크 제약에 걸려 `500`이 되어도 초록이면 TC-5.4.15가 틀렸다.
- 저장소의 예외를 `422`로 응답해도, 예외의 내용이 본문에 실려도 초록이면 TC-5.4.16이 틀렸다.
- 저장 중에 실패했을 때 일부 행이 남아도 초록이면 TC-5.4.17이 틀렸다.
- 관문보다 먼저 묶음을 읽어도 초록이면 TC-5.4.18이 틀렸다.
- 벡터를 정규화하지 않고 저장해도 초록이면 TC-5.4.19가 틀렸다(데이터베이스에서 벡터를 읽어 길이를 잰다).
- 음악 묶음에 `BOOK_BUNDLE_SCHEMA_VERSION_NO`를 써도 초록이면 TC-5.4.21이 틀렸다.
- R2 값이 없을 때 책 묶음까지 `500`이 되거나, 규격에 어긋난 음악 묶음이 `500`이 되거나, 정상 음악 묶음이 음원 확인 없이 `200`이 되어도 초록이면 TC-5.4.22가 틀렸다.
- 문서의 응답이 `book`과 `music`이 모두 선택인 한 모양이어도 초록이면 TC-5.4.23이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (응답 형식의 클래스 이름, 통합 테스트에서 `ObjectStorage`를 가짜로 바꾸는 방법과 도우미(로그인 쿠키, 묶음 올리기)의 이름과 위치, 고친 기존 테스트, `mismatches`를 넓혔으면 그 내용을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 음악 묶음용 경로를 따로 만들지 마라(`/api/admin/music-bundles` 등). 이유: 적재 경로는 하나다(API.md 4.9절, ADR-066).
- 관리자용 곡 조회 경로(`/api/admin/tracks`)를 만들지 마라. 이유: 이후 step의 일이다.
- 통합 테스트에서 실제 R2에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다.
- 응답에 계약에 없는 필드를 더하지 마라(곡의 제목, 음원 주소 등). 이유: 프론트엔드가 문서에서 타입을 만든다(API.md 4.9절).
- 음악 묶음이 책 묶음의 규칙으로 거부되기를 기대하던 케이스 말고는 Epic 3의 테스트를 고치지 마라. 이유: 책 묶음의 동작은 바뀌지 않아야 한다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
