# Step 4: admin-chapter-refs

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(첫 두 항목, "응답의 필드를 계약에 없는 이름으로 더하거나, 값이 없는 필드를 빼지 않습니다", 마지막 항목), S6.1의 T6.1.5와 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — 문서의 머리(`ID1`, "본문이 정확히 ~이다"의 뜻), TC-6.1.4(장면의 모양), TC-6.1.9
- `docs/API.md` 4.11절 — 챕터 조회의 응답 예시와, `mentioned_tracks` 항목의 `artist`와 `spotify_track_id`가 `null`이 되는 때
- `docs/ADR.md` — **ADR-052**(OpenAPI 문서), **ADR-053**, **ADR-056**, **ADR-068**(조회), **ADR-075**(응답 형식의 필드는 이름을 적어 선언하고 값만 표로 옮긴다)
- `app/core/ports.py` — `MentionedTrack.refs`, `StreamingTrackRef`, `InspectedScene`
- `app/core/streaming.py` — step 1이 만든 `fields_from_refs`, `streaming_fields`
- `app/books/repository.py` — step 3이 고친 `inspect_chapter`(언급된 곡을 쌍과 함께 돌려준다)
- `tests/support/streaming.py` — step 1이 만든 `ID1`, `ID2`
- `tests/books/test_repository_refs.py` — step 3이 만든 테스트(곡 ID가 든 묶음을 올리는 방법)
- `app/admin/books_schemas.py` — 모듈 독스트링(기본값을 두지 않는 이유), `AdminMentionedTrack`, `AdminScene`
- `app/admin/books_router.py` — 모듈 독스트링, 장면을 응답으로 담는 `_scene`
- `tests/admin/test_books_router.py` — 고정물(`inspector`, `app`, `client`, `document`), `MENTIONED_TRACK_FIELDS`, `test_chapter_scenes_carry_the_bundle_scene_id_and_nulls`, `test_response_schemas_have_exactly_the_contract_fields_all_required`, `test_exactly_the_contract_nullable_fields_are_documented_as_nullable`
- `tests/admin/test_books_router_integration.py` — `scene_body`, 언급된 곡을 글자 그대로 적은 단언, 묶음을 올리고 조회하는 방식
- `tests/support/inspected_books.py`(`sample_chapter`, `full_inspector`), `tests/support/books.py`(`FakeBookInspector`)

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

관리자용 챕터 조회(`GET /api/admin/books/{book_id}/versions/{version_no}/chapters/{chapter_no}`)의 응답에서, 장면의 언급된 곡마다 `spotify_track_id`를 함께 내준다(API.md 4.11절). step 3까지 저장소는 곡의 쌍(`refs`)을 돌려주지만 응답 형식에 그 필드가 없어 버려진다.

테스트를 먼저 쓴다. 이 step은 RED 커밋을 따로 남기지 않는다(응답 형식의 선언과 값을 옮기는 한 줄이다).

### `app/admin/books_schemas.py`

```python
class AdminMentionedTrack(BaseModel):
    title: str
    artist: str | None
    spotify_track_id: str | None
```

- `spotify_track_id`는 **이름을 적어 선언한다.** OpenAPI 문서에 실려야 프론트엔드가 문서에서 타입을 만들 수 있기 때문이다(ADR-075). 이 파일은 그 이름을 적어도 되는 `schemas` 파일이다.
- **기본값을 두지 않는다.** `= None`을 두면 OpenAPI 문서에서 없어도 되는 필드가 된다. 값이 없으면 필드를 빼지 않고 `null`로 담는다.
- 모듈 독스트링의 "값이 없으면 필드를 빼지 않고 null로 담는" 필드의 목록에 언급된 곡의 `spotify_track_id`를 더한다. 이 파일은 선언만 두며 판정하는 로직을 넣지 않는다.
- 다른 응답 형식(`AdminScene` 등)의 필드는 바꾸지 않는다.

### `app/admin/books_router.py`

`_scene`이 언급된 곡을 응답으로 담을 때, 그 곡의 쌍을 `fields_from_refs(track.refs)`로 필드와 값으로 바꿔 채운다.

못 박을 것:

- **이 파일에 필드의 이름을 적지 않는다.** `spotify_track_id`와 `spotify`라는 낱말을 코드, 주석, 독스트링 어디에도 적지 않는다. 값은 등록표의 기능(`fields_from_refs`)으로 쌍에서 꺼낸다. 이 파일은 `schemas` 파일이 아니므로 step 1의 구조 테스트(`tests/core/test_streaming.py`)가 주석까지 센다. `track.refs`를 돌며 `service == "spotify"`인 쌍을 직접 찾지 않는다.
- **응답의 항목은 정확히 `title`, `artist`, `spotify_track_id`다.** 쌍이 없는 곡의 `spotify_track_id`는 `null`이고, 아티스트가 없는 곡의 `artist`도 지금처럼 `null`이다. `null`인 필드를 빼지 않는다(`response_model_exclude_none` 같은 것을 쓰지 않는다). 계약에 없는 필드(`refs`, `service` 등)를 더하지 않는다.
- **순서와 수는 저장소가 준 그대로다.** 같은 ID의 곡을 하나로 줄이거나 순서를 바꾸지 않는다. 경로는 받은 레코드를 응답의 형식으로 바꾸기만 한다.
- **관문과 그 밖의 동작은 그대로다.** 네 경로의 관문(`require_admin`), 오류, 다른 필드, 문서에 실린 오류 응답은 바뀌지 않는다. 책 목록, 책 정보, 버전 요약의 응답은 고치지 않는다.
- 모듈 독스트링에 "언급된 곡의 스트리밍 서비스 필드의 값은 등록표(`app/core/streaming.py`)로 쌍에서 꺼낸다(ADR-075)"를 한 줄 더한다(필드 이름은 적지 않는다).

### 앞 Epic의 테스트에서 고칠 것

응답의 항목에 필드가 하나 늘어, 본문과 문서의 필드를 통째로 견주는 Epic 4의 단언이 달라진다. Epic 문서 "못 박을 것 (Epic 전역)"의 마지막 항목이 고칠 수 있다고 한 테스트다. 아래만 고친다.

`tests/admin/test_books_router.py`:

- `MENTIONED_TRACK_FIELDS`에 `"spotify_track_id"`를 더한다.
- `test_chapter_scenes_carry_the_bundle_scene_id_and_nulls`의 기대하는 본문에서 언급된 곡의 항목마다 `"spotify_track_id": None`을 더하고, 글자 그대로 적은 항목(`{"title": "Michelle", "artist": None}`)에도 더한다(가짜가 돌려주는 곡에는 쌍이 없다).
- `test_exactly_the_contract_nullable_fields_are_documented_as_nullable`의 `AdminMentionedTrack`에 `"spotify_track_id"`(문자열)를 더하고 독스트링을 맞춘다.

`tests/admin/test_books_router_integration.py`:

- `scene_body()`가 만드는 언급된 곡의 항목과, 장면 `s2`의 언급된 곡을 글자 그대로 적은 단언의 두 항목에 `"spotify_track_id": None`을 더한다.

**기대값을 `fields_from_refs`로 만들지 마라.** 테스트는 응답의 모양을 글자 그대로 적는다. 위에 적은 곳 말고 다른 기대값을 고쳐야 통과한다면 고치지 말고 `blocked`로 멈춘다. `tests/test_main_openapi.py`, `tests/test_main_routes.py`는 이 step에서 고칠 것이 없어야 한다(경로가 늘지 않는다).

### 테스트

`tests/admin/test_books_router.py`에 더한다(`unit`. 가짜 저장소와 가짜 로그인 저장소를 끼우는 지금의 고정물을 쓴다). 값은 `tests/support/streaming.py`의 `ID1`을 쓴다.

- **TC-6.1.9 (응답)**: 가짜 저장소(`FakeBookInspector`)가 한 챕터에서 아래의 장면을 돌려주게 한다. 언급된 곡이 순서대로 넷이다. 쌍이 없는 곡(아티스트 있음), 쌍이 없는 곡(아티스트 없음), 쌍이 `(spotify, ID1)`인 곡, 다시 쌍이 `(spotify, ID1)`인 곡이다(제목은 넷이 서로 다르다). 관리자의 쿠키로 챕터 조회를 부른다.
  - 응답은 `200`이고, 그 장면의 `mentioned_tracks`는 항목이 넷인 목록이다. **목록을 통째로 견준다**: 항목마다 키가 정확히 `title`, `artist`, `spotify_track_id`이고, 앞의 두 항목은 `spotify_track_id`가 `None`, 뒤의 두 항목은 `ID1`이며, 아티스트가 없는 곡의 `artist`는 `None`이다.
- **TC-6.1.9 (문서)**: OpenAPI 문서의 `AdminMentionedTrack` 스키마에서 `spotify_track_id`가 `null`이 될 수 있는 문자열(`anyOf`가 문자열과 `null`)로 실려 있고, `required`에 들어 있다. 위에서 고친 기존의 두 문서 테스트가 이것을 본다. 고친 뒤에 그 두 테스트가 이 필드를 실제로 판정하는지(필드를 `= None`으로 선언해 보면 실패하는지)를 한 번 확인하고 되돌린다.
- **등록표와 선언이 맞는다**: `streaming_fields()`의 모든 필드가 `AdminMentionedTrack.model_fields`에 있다. 이유: 서비스를 더할 때 표에만 줄을 더하고 응답 형식의 선언을 빠뜨리면, 그 서비스의 곡 ID가 응답에서 조용히 빠진다(ADR-075의 "고칠 곳").
- **경로 파일에 이름이 없다**: `app/admin/books_router.py`의 내용에 `spotify`라는 문자열이 없다(대소문자를 가리지 않는다).

`tests/admin/test_books_router_integration.py`에 더한다(`integration`).

- **적재에서 조회까지**: 정상 책 묶음의 한 장면에 곡 둘을 적는다. `{"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1}`과 `{"title": "Song B"}`다. 관리자의 쿠키로 묶음을 올리고 그 챕터를 조회한다. 그 장면의 `mentioned_tracks`가 정확히 `[{"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1}, {"title": "Song B", "artist": None, "spotify_track_id": None}]`이다. 응답이 문서의 스키마와 맞는지도 이 파일의 지금 방식(`mismatches`)으로 본다.

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_books_router.py tests/admin/test_books_router_integration.py tests/core/test_streaming.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `null`인 `spotify_track_id`를 응답에서 빼도(`exclude_none`) 초록이면 TC-6.1.9가 틀렸다(항목의 키를 "정확히 이 셋"으로 견준다).
- 경로가 `spotify_track_id`를 언제나 `null`로 담아도 초록이면 TC-6.1.9가 틀렸다(쌍이 있는 곡이 둘 있고 값이 `ID1`이어야 한다). 거꾸로 쌍이 없는 곡에 빈 문자열을 담아도 틀렸다.
- 같은 ID의 두 곡을 하나로 줄이거나 곡의 순서를 바꿔도 초록이면 TC-6.1.9가 틀렸다(목록을 통째로 견준다).
- 응답 형식에 `spotify_track_id: str | None = None`으로 기본값을 두어 문서에서 없어도 되는 필드가 되어도 초록이면 문서 테스트가 틀렸다(`required`를 본다). `null`이 될 수 없는 문자열로 실려도 틀렸다.
- 응답에 `refs`나 `service` 같은 계약에 없는 필드가 더 나가도 초록이면 틀렸다.
- 경로 파일이 `spotify_track_id`를 이름으로 적어 값을 채웠는데 초록이면 step 1의 구조 테스트(TC-6.1.13)가 틀렸다. 그 테스트를 고치지 말고 `blocked`로 멈춘다.
- 가짜 저장소로만 확인해, 저장소가 쌍을 돌려주지 않아도(step 3이 빠져도) 초록이면 "적재에서 조회까지"의 통합 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`AdminMentionedTrack`에 더한 필드, 경로가 `fields_from_refs`로 값을 채우는 방식(뒤의 step이 위치 알림의 응답에서 같은 방식을 쓴다), 고친 기존 테스트의 파일과 단언, 더한 테스트를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/admin/books_router.py`에 `spotify_track_id`나 `spotify`라는 낱말을 적지 마라(주석과 독스트링도). 이유: 필드의 이름은 응답 형식의 선언과 등록표에만 적고, 값은 등록표로 옮긴다(ADR-075).
- 응답 형식의 필드에 기본값을 두지 마라. `null`인 필드를 응답에서 빼지 마라. 이유: 프론트엔드가 OpenAPI 문서에서 만든 타입으로 응답을 읽는다. 없어도 되는 필드는 `undefined`가 될 수 있다(ADR-052).
- 독자용 조회(`app/books/router.py`, `app/books/schemas.py`)의 응답에 곡 ID를 싣지 마라. 이유: 계약에서 곡 ID를 내주는 조회는 관리자용 챕터 조회뿐이다(API.md 4.11절). 독자에게는 위치 알림의 후보로 나간다.
- `docs/API.md`를 고치지 마라. 이유: 4.11절에는 이 필드가 이미 적혀 있고, 구현이 문서를 따른다.
- 저장소(`app/books/repository.py`), 검증(`app/admin/validation.py`), 등록표(`app/core/streaming.py`), 조회 service(`app/admin/books_service.py`)를 고치지 마라. 이유: 앞의 step이 끝낸 일이고, service는 레코드를 그대로 넘긴다. 모자란 것이 보이면 `blocked`로 멈춘다.
- 위치 알림의 응답 형식이나 `app/recommendation/`을 만들지 마라. 이유: 뒤의 Story의 일이다.
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 `ID1`(`0aB1cD2eF3gH4iJ5kL6mN7`)과 `ID2`(`7nM6lK5jI4hG3fE2dC1bA0`)만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 앞 Epic의 테스트는 위에 적은 곳만 고쳐라. 이유: 앞 Epic의 테스트가 그 Epic의 계약을 지키는 유일한 장치다. 다른 기대값을 고쳐야 통과한다면 `blocked`로 멈춘다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 본문을 통째로 견주던 것을 "필드가 들어 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
