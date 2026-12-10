# Step 3: books-repository-refs

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(첫 두 항목, "저장소는 커밋하지 않습니다", 마지막 항목), S6.1의 T6.1.4와 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — 문서의 머리(`ID1`, "가짜 서비스"), TC-6.1.4(장면의 모양), TC-6.1.7, TC-6.1.8, TC-6.1.11(첫 묶음의 모양), TC-6.1.12
- `docs/API.md` 4.9절(책 묶음 적재의 응답과 상태 코드), 4.11절(관리자용 챕터 조회가 내주는 언급된 곡)
- `docs/ADR.md` — **ADR-042**, **ADR-053**(관리자용 읽기), **ADR-068**(저장하는 모양, 이 결정 전에 적재된 장면), **ADR-075**
- `app/core/ports.py` — `MentionedTrack`(step 1이 `refs`를 더했다), `StreamingTrackRef`, `SceneToStore`, `InspectedScene`
- `app/core/streaming.py` — step 1이 만든 `read_refs`, `fields_from_refs`, 모듈 독스트링의 약속
- `app/admin/validation.py` — step 2가 고친 `_mentioned_tracks`(검증을 마친 곡의 `refs`)
- `tests/support/streaming.py` — step 1이 만든 `ID1`, `ID2`, `FAKE_SERVICE`, `add_fake_service`, `fake_ref`
- `tests/admin/test_validation_refs.py` — step 2가 만든 테스트(가짜 서비스를 더한 묶음을 만드는 방법)
- `app/books/repository.py` — 모듈 독스트링의 "지키는 것", `_insert_scenes_and_embeddings`(장면을 넣는 곳), `inspect_chapter`(언급된 곡을 읽는 유일한 곳)
- `app/books/models.py`의 `SceneModel.mentioned_tracks`
- `tests/books/test_repository.py` — `expected_scene`, `stored_scenes`, 저장된 JSON을 `::text`로 읽어 견주는 방식, 언급된 곡의 JSON을 글자 그대로 적은 단언
- `tests/books/test_repository_inspector.py` — `inspect_chapter`를 실제 데이터베이스로 테스트하는 방식
- `tests/support/books.py`(`normal_book`, `save_and_commit`), `tests/support/bundles.py`(`normal_bundle`, `to_read_bundle`, `to_zip_bytes`)
- `tests/admin/test_router_integration.py`의 `execute`, `add_admin_login`, `upload`, 그리고 그것을 다른 테스트 파일이 가져다 쓰는 본보기인 `tests/infra/test_make_sample_bundles.py`의 TC-3.6.5

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

책 저장소가 언급된 곡을 저장할 때 등록표의 필드를 항목의 키로 담고, 읽을 때 쌍(`refs`)으로 되돌리게 한다. step 2까지는 검증이 쌍을 만들어도 저장소가 `title`과 `artist`만 저장해 쌍이 버려진다. 이 step이 끝나면 책 묶음에 적힌 곡 ID가 `scenes.mentioned_tracks`에 저장되고 관리자용 읽기 포트(`BookInspector.inspect_chapter`)로 다시 읽힌다.

테스트를 먼저 쓴다. 이 step은 RED 커밋을 따로 남기지 않는다(바꾸는 것은 저장소와 데이터베이스 사이의 변환이고, 실제 데이터베이스로 확인한다).

### `app/books/repository.py`에서 고칠 것

메서드의 시그니처와 보내는 SQL 문장의 수는 바뀌지 않는다. 고치는 곳은 두 군데다.

1. **저장(`_insert_scenes_and_embeddings`).** 언급된 곡의 항목을 `{"title": ..., "artist": ..., **fields_from_refs(track.refs)}`로 담는다.
2. **읽기(`inspect_chapter`).** 저장된 항목마다 `MentionedTrack(title=..., artist=..., refs=read_refs(항목).refs)`로 되돌린다. 저장된 JSON의 목록을 언급된 곡의 튜플로 바꾸는 일은 **모듈 수준의 함수 하나** `_mentioned_tracks_from_json(items: Sequence[Mapping[str, Any]]) -> tuple[MentionedTrack, ...]`로 두고 `inspect_chapter`가 그것을 부르게 한다(이름을 바꾸지 않는다). 이유: 뒤의 step이 위치 알림을 위해 장면을 읽는 기능을 이 저장소에 더하며, 그때 같은 함수를 써야 두 읽기가 같은 곡을 돌려준다.

못 박을 것:

- **저장하는 모양.** 항목의 키는 `title`, `artist`와 **등록표의 모든 필드**다. 쌍이 없는 서비스의 필드는 키를 빼지 않고 JSON의 `null`을 담는다. 그래서 지금의 표에서는 항목마다 키가 정확히 `title`, `artist`, `spotify_track_id` 셋이다(ARCHITECTURE.md 6절). 목록의 순서와 수는 받은 순서 그대로이며, 같은 ID의 곡을 하나로 줄이지 않는다. 언급된 곡이 없는 장면은 지금처럼 빈 목록이다.
- **읽는 모양.** 쌍은 등록표의 순서다. 곡의 순서는 저장된 순서 그대로다. `artist` 키가 없거나 `null`이면 `artist`는 `None`이다(지금 그대로).
- **이 Epic 전에 적재된 장면.** 그 항목에는 서비스의 키가 없다. 키가 없는 항목은 쌍이 없는 곡으로 읽으며 **오류를 내지 않는다.** 저장된 값을 고치는 마이그레이션을 만들지 않는다(ADR-068).
- **읽을 때에는 형식을 따지지 않는다.** `read_refs`가 돌려주는 `invalid_fields`는 보지 않는다. 누군가 SQL로 형식이 틀린 값을 넣어 두었더라도 읽기는 예외를 던지지 않고, 그 곡을 쌍이 없는 곡으로 돌려준다. 이유: 형식의 검사는 적재할 때 검증 로직이 끝낸 일이고, 저장소는 묶음의 규격을 검사하지 않는다(모듈 독스트링).
- **이 파일에 필드의 이름을 적지 않는다.** `spotify_track_id`를 코드, 주석, 독스트링 어디에도 적지 않고, 서비스의 이름(`"spotify"`)으로 가르는 코드도 두지 않는다. 필드와 쌍은 `fields_from_refs`와 `read_refs`로만 바꾼다. step 1의 구조 테스트(`tests/core/test_streaming.py`)가 주석까지 센다. 말해야 하면 "등록표의 필드", "스트리밍 서비스의 곡 ID"라고 쓴다.
- **표는 부를 때마다 읽는다.** `fields_from_refs`와 `read_refs`를 저장하고 읽을 때 부른다. 표에서 만든 값을 모듈의 상수에 담아 두지 않고, `from app.core.streaming import STREAMING_SERVICES`로 표의 변수를 가져오지 않는다. 표에 한 줄을 더하면 이 파일을 고치지 않아도 그 서비스의 필드를 저장하고 읽어야 한다(ADR-075).
- **그 밖의 동작은 그대로다.** 커밋하지 않는다. 보내는 SQL 문장의 수와 모양, 버전 번호를 정하는 순서, 평가 라벨과 벡터의 저장, 독자용 읽기(`list_books`, `get_book`, `get_chapter`)와 관리자용 읽기의 다른 값은 바뀌지 않는다. 독자용 읽기는 지금처럼 장면을 읽지 않는다.
- 모듈 독스트링에 "언급된 곡의 항목과 쌍은 등록표(`app/core/streaming.py`)로 서로 바꾼다(ADR-075)"를 한 줄 더한다.

### 앞 Epic의 테스트에서 고칠 것 (`tests/books/test_repository.py`)

이 파일은 저장된 `mentioned_tracks`의 JSON을 통째로 견주므로, 항목에 키가 하나 늘면 기대값이 달라진다. Epic 문서 "못 박을 것 (Epic 전역)"의 마지막 항목이 고칠 수 있다고 한 테스트다. 아래 두 곳만 고친다.

- `expected_scene()`이 만드는 `mentioned_tracks`의 항목을 `{"title": ..., "artist": ..., "spotify_track_id": None}`으로 바꾸고, 독스트링의 "`{"title", "artist"}`의 목록"을 세 키로 고친다(이 파일의 책에는 곡 ID가 없다).
- 장면 `s5`의 언급된 곡을 글자 그대로 적은 단언의 두 항목에 `"spotify_track_id": None`을 더한다.

**기대값을 등록표의 함수(`fields_from_refs`)로 만들지 마라.** 테스트는 저장된 모양을 글자 그대로 적는다. 저장소와 같은 함수로 기대값을 만들면 둘이 함께 틀려도 초록이다.

`tests/books/test_repository_inspector.py`, `tests/admin/`의 테스트, 그 밖의 앞 Epic의 테스트는 고치지 않은 채 통과해야 한다(`MentionedTrack(title=..., artist=...)`의 `refs`는 기본값이 빈 튜플이라 그대로 맞는다). 위의 두 곳 말고 다른 기대값을 고쳐야 통과한다면 고치지 말고 `blocked`로 멈춘다.

### 테스트 — `tests/books/test_repository_refs.py` (새 파일)

`integration` 테스트다(`pytestmark = pytest.mark.integration`). 실제 데이터베이스를 쓴다. 저장된 값은 저장소를 거치지 않고 SQL로 읽는다(`mentioned_tracks::text`를 JSON으로 읽는다). 값은 `tests/support/streaming.py`의 `ID1`을 쓴다.

- **TC-6.1.7**: 정상 책 묶음(`normal_bundle()`)의 한 장면에 곡 넷을 적는다. 곡 ID를 적지 않은 곡, `null`로 적은 곡, `ID1`을 적은 곡, 다시 `ID1`을 적은 곡이다. 제목은 넷이 서로 다르고, 넷 가운데 하나 이상은 `artist`를 적지 않는다. 이 묶음을 zip으로 만들어(`to_zip_bytes`) 관리자의 쿠키로 `POST /api/admin/bundles`에 올린다(`tests/admin/test_router_integration.py`의 `add_admin_login`, `upload`를 가져다 쓴다. 앱은 `create_app()`으로 만든다).
  - 응답은 `200`이고 `ignored_fields`가 빈 목록이다(API.md 4.9절). 적재 경로의 상태 코드와 응답은 바꾸지 않는다.
  - SQL로 읽은 그 장면의 `mentioned_tracks`는 항목이 넷인 목록이다. 항목마다 키가 **정확히** `title`, `artist`, `spotify_track_id` 셋이다. 앞의 두 항목은 `spotify_track_id`가 `null`이고 뒤의 두 항목은 `ID1`이다. `artist`를 적지 않은 곡은 `artist`가 `null`이다. 목록을 통째로 견준다.
  - 관리자용 읽기 포트(`BooksRepository(session).inspect_chapter(...)`)로 그 장면을 읽으면 곡이 순서대로 넷이고, 앞의 두 곡은 `refs`가 빈 튜플이며 뒤의 두 곡은 `(StreamingTrackRef("spotify", ID1),)`다. 레코드를 통째로 견준다.
- **TC-6.1.8**: 책을 저장한 뒤(`save_and_commit`), SQL로 한 장면의 `mentioned_tracks`를 `[{"title": "Old Song", "artist": null}, {"title": "Older Song"}]`로 바꾼다(이 Epic 전에 적재된 장면의 모양이다). 관리자용 읽기 포트로 그 장면을 읽으면 오류 없이 두 곡이 순서대로 나오고, 두 곡 모두 `refs`가 빈 튜플이며 `artist`가 `None`이다.
  - 같은 세션으로 이어서 다른 챕터를 한 번 더 읽어, 앞의 읽기가 트랜잭션을 망가뜨리지 않았음을 본다.
  - testcase.md의 TC-6.1.8은 `SceneReader`로도 읽으라고 하지만, 그 포트는 아직 없다. 이 step은 관리자용 읽기 포트만 본다. `SceneReader` 쪽은 그 포트를 저장소에 구현하는 뒤의 step이 같은 변환 함수를 쓰면서 단언한다.
- **형식이 틀린 값이 저장되어 있을 때**: SQL로 한 장면의 `mentioned_tracks`를 `[{"title": "Odd Song", "artist": null, "spotify_track_id": "not-an-id"}]`로 바꾼 뒤 읽는다. 예외 없이 한 곡이 나오고 `refs`가 빈 튜플이다.
- **TC-6.1.12**: `add_fake_service(monkeypatch)`로 등록표에 가짜 서비스를 더한다. 정상 책 묶음의 한 장면에 곡 둘을 적는다. 첫 곡에는 `"fake_track_id": "f123"`과 `"spotify_track_id": ID1`을 함께 적고, 둘째 곡에는 곡 ID를 적지 않는다. 이 묶음을 검증해(`validate_book_bundle`) 얻은 책을 저장소로 저장하고 커밋한다.
  - SQL로 읽은 첫 항목의 키는 정확히 `title`, `artist`, `spotify_track_id`, `fake_track_id`이고 값이 적은 것과 같다(`ID1`, `f123`). 둘째 항목도 키가 같은 넷이고 두 곡 ID가 모두 `null`이다.
  - 관리자용 읽기 포트로 읽은 첫 곡의 `refs`가 등록표의 순서대로 `(StreamingTrackRef("spotify", ID1), fake_ref("f123"))`이고, 둘째 곡의 `refs`는 빈 튜플이다(`fake_ref`는 `tests/support/streaming.py`에 있다).
  - 표를 되돌린 뒤 같은 장면을 다시 읽으면 오류 없이 첫 곡의 `refs`가 `(StreamingTrackRef("spotify", ID1),)`뿐이다(표에 없는 키는 읽지 않는다).
- **SQL 문장의 수가 그대로다.** 곡 ID가 든 장면이 여럿인 책을 저장하고 챕터를 읽을 때 보내는 문장의 수가, 곡 ID가 없는 같은 크기의 책과 같다(`tests/support/statements.py`의 `recorded_statements`). 곡이나 서비스마다 문장을 보내지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_repository_refs.py tests/books/test_repository.py tests/books/test_repository_inspector.py tests/core/test_streaming.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 값이 없을 때 `spotify_track_id` 키를 빼고 저장해도 초록이면 TC-6.1.7이 틀렸다(항목의 키를 "들어 있다"가 아니라 "정확히 이 셋"으로 견준다). `artist`가 없는 곡에서 `artist` 키를 빼도 틀렸다.
- 저장하면서 곡의 순서를 바꾸거나 같은 ID의 곡을 하나로 줄여도 초록이면 TC-6.1.7이 틀렸다(항목 넷을 순서대로 견준다).
- 저장은 하되 읽을 때 `refs`를 언제나 빈 튜플로 돌려줘도(지금의 읽기) 초록이면 TC-6.1.7이 틀렸다. 거꾸로 저장하지 않고 버려도(지금의 저장) 초록이면 틀렸다. 저장한 것을 저장소로만 다시 읽어 견주면 둘이 함께 틀려도 초록이므로, JSON은 SQL로 읽는다.
- 키가 없는 항목에서 `KeyError`를 내도 초록이면 TC-6.1.8이 틀렸다(`track["spotify_track_id"]`처럼 읽는 구현). `{"title": "Older Song"}`처럼 `artist` 키까지 없는 항목을 넣어 본다.
- 저장소가 `spotify_track_id`를 이름으로 직접 쓰고 읽어 가짜 서비스의 필드를 저장하지 않거나 읽지 못해도 초록이면 TC-6.1.12가 틀렸다. 표를 모듈을 불러올 때 복사해 두어도 틀렸다. 쌍의 순서가 표의 순서가 아니어도 틀렸다.
- 읽을 때 형식이 틀린 저장값에서 예외를 던져도 초록이면 "형식이 틀린 값" 테스트가 틀렸다.
- `app/books/repository.py`에 `spotify_track_id`를 주석으로라도 적었는데 초록이면 step 1의 구조 테스트(TC-6.1.13)가 틀렸다. 그 테스트를 고치지 말고 `blocked`로 멈춘다.
- 테스트의 기대값을 `fields_from_refs`로 만들었다면, 저장소와 등록표가 함께 틀려도 초록이다. 기대값은 글자 그대로 적는다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (저장하는 항목의 키, 저장된 JSON을 언급된 곡으로 바꾸는 모듈 수준 함수 `_mentioned_tracks_from_json`의 시그니처(뒤의 step이 장면을 읽을 때 쓴다), 고친 기존 테스트(`tests/books/test_repository.py`의 두 곳), 새 테스트 파일과 TC-6.1.8의 `SceneReader` 쪽이 남아 있다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 마이그레이션을 만들지 마라. `app/books/models.py`를 고치지 마라. 이유: 곡 ID는 `scenes.mentioned_tracks`(JSONB)의 항목에 키로 담으므로 컬럼이 늘지 않는다. 전에 저장된 값은 고치지 않고, 키가 없는 항목을 쌍이 없는 곡으로 읽는다(ADR-068).
- `app/books/repository.py`에 `spotify_track_id`를 적지 마라(주석과 독스트링도). 쌍의 서비스 이름을 `"spotify"`와 견주는 코드를 쓰지 마라. 이유: 필드 이름은 등록표에만 적는다. 서비스를 더할 때 저장소를 고치지 않아야 한다(ADR-075).
- 등록표의 변수를 직접 가져오거나, 표에서 만든 값을 모듈을 불러올 때 담아 두지 마라. 이유: 표는 부를 때마다 읽는다. 테스트가 표를 바꿔 끼워 확인한다.
- 위치 알림을 위한 장면 조회(`SceneReader`), 읽은 위치의 저장을 이 step에서 만들지 마라. 이유: 뒤의 step의 일이다. 이 step은 있는 저장과 읽기의 변환만 바꾼다.
- `app/admin/books_schemas.py`와 `app/admin/books_router.py`를 고치지 마라. 이유: 관리자용 응답에 곡 ID를 싣는 것은 다음 step이다. 이 step이 끝난 때에 응답에 그 필드가 없는 것은 정상이다.
- 저장소에서 커밋하지 마라. 이유: 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다.
- 저장소에서 곡 ID의 형식을 검사하거나, 읽을 때 형식이 틀린 값에 예외를 던지지 마라. 이유: 형식의 검사는 검증 로직의 일이고, 읽기가 저장된 값 때문에 실패하면 그 챕터를 볼 길이 없어진다.
- 적재 경로의 상태 코드나 응답을 바꾸지 마라. 이유: 책 묶음 적재의 계약(API.md 4.9절)은 이 Epic에서 바뀌지 않는다.
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 `ID1`(`0aB1cD2eF3gH4iJ5kL6mN7`)과 `ID2`(`7nM6lK5jI4hG3fE2dC1bA0`)만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 앞 Epic의 테스트는 위에 적은 `tests/books/test_repository.py`의 두 곳만 고쳐라. 이유: 앞 Epic의 테스트가 그 Epic의 계약을 지키는 유일한 장치다. 다른 기대값을 고쳐야 통과한다면 `blocked`로 멈춘다.
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 항목의 키를 정확히 견주던 것을 "들어 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
