# Step 2: bundle-validation-refs

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(첫 두 항목과 마지막 항목), S6.1의 T6.1.3과 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — 문서의 머리(`ID1`, `ID2`, "오류 하나", "가짜 서비스"의 뜻), S6.1의 머리말("정상 책 묶음"), TC-6.1.2 ~ TC-6.1.6, TC-6.1.11
- `docs/AI_CONTRACT.md` 2절(규격에 없는 필드), 4.3절(`mentioned_tracks` 항목의 `spotify_track_id`), 5절(검증 항목)
- `docs/API.md` 4.9절 — 오류 항목의 형식과 무시한 필드
- `docs/ADR.md` — **ADR-042**, **ADR-044**(오류를 모두 모은다, 규격에 없는 필드), **ADR-048**, **ADR-049**, **ADR-066**, **ADR-068**, **ADR-075**
- `app/core/ports.py` — step 1이 더한 `StreamingTrackRef`와 `MentionedTrack.refs`
- `app/core/streaming.py` — step 1이 만든 등록표와 `streaming_fields`, `read_refs`(`ReadRefs`), 모듈 독스트링의 약속
- `tests/support/streaming.py` — step 1이 만든 `ID1`, `ID2`, `FAKE_SERVICE`, `add_fake_service`, `fake_ref`
- `app/admin/validation.py` — 모듈 독스트링의 "지키는 것", `_TRACK_FIELDS`, 장면 한 줄을 검사하는 곳의 `note_ignored` 호출, `_mentioned_tracks`
- `app/admin/validation_common.py` — `Report`, `as_object`, `required_text`, `show`, `type_mismatch`, 무시한 필드를 모으는 방법
- `tests/admin/test_validation.py` — 도우미(`validate_draft`, `changed`, `put_field`, `assert_single_error`, `assert_passes`, `scene_of`, `error_keys`), `test_validation_imports_only_ports_from_app`
- `tests/admin/test_validation_vectors.py` — 다른 테스트 파일이 위 도우미를 가져다 쓰는 방식, `test_unknown_fields_are_ignored_once_per_file_and_field`
- `tests/support/bundles.py` — `normal_bundle()`, `to_read_bundle()`, `normal_book_to_store()`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

책 묶음의 검증이 `scenes.jsonl`의 `mentioned_tracks` 항목에서 **등록표에 있는 필드**를 형식대로 검사해, 언급된 곡(`MentionedTrack`)의 쌍(`refs`)으로 담게 한다. 지금 표에 있는 필드는 `spotify_track_id` 하나다(AI_CONTRACT.md 4.3절, ADR-068). 저장소와 관리자용 응답은 다음 step의 일이다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다(`tests/admin/test_validation_refs.py`, 그리고 아래에 적은 `tests/admin/test_validation.py`의 한 줄). 구현 파일(`app/admin/validation.py`)은 고치지 않는다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패다. 예: 필드가 무시한 필드로 나오고 쌍이 비어 있다, 형식이 틀린 값에 오류가 없다). TC-6.1.6처럼 지금도 통과하는 단언이 섞여 있는 것은 정상이다. 그것은 동작이 바뀌지 않았는지를 지키는 단언이다.
3. 그 상태를 `test(6-position): RED — 책 묶음 검증의 스트리밍 곡 ID`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/admin/validation.py`에서 고칠 것

시그니처는 바뀌지 않는다(`validate_book_bundle`, `BookValidation`). 고치는 곳은 두 군데다.

1. **언급된 곡의 항목을 읽는 곳(`_mentioned_tracks`).** 항목마다 `read_refs(항목)`을 불러 쌍을 얻는다.
   - `invalid_fields`에 든 필드마다 그 장면의 줄을 가리키는 오류를 **하나씩** 낸다. `reason`에는 그 필드의 이름이 든 자리(`mentioned_tracks.<위치>.<필드 이름>`)와 받은 값을 담는다(공통 모듈의 `show`). 필드의 이름은 `read_refs`가 돌려준 값에서 가져온다.
   - 오류가 없는 항목은 `MentionedTrack(title=..., artist=..., refs=<읽은 쌍>)`으로 담는다. 쌍의 순서는 `read_refs`가 준 순서(등록표의 순서) 그대로다.
   - `title`, `artist`의 검사는 지금 그대로다. 한 항목에 `title`의 오류와 곡 ID의 오류가 함께 있으면 둘 다 낸다.
2. **언급된 곡의 항목에서 규격에 없는 필드를 모으는 곳.** 지금은 `_TRACK_FIELDS`(`title`, `artist`) 밖의 키를 무시한 필드로 모은다. 여기에 **부를 때 읽은** `streaming_fields()`를 더해, 등록표의 필드는 무시한 필드로 알리지 않는다. 그 밖의 모르는 키(`composer` 등)는 지금처럼 `mentioned_tracks.<키>`로 알린다.

못 박을 것:

- **형식의 검사는 등록표가 한다.** 이 파일에 정규식, 길이, "22자", 서비스의 이름, 필드의 이름을 적지 않는다. **주석과 독스트링에도 `spotify_track_id`와 `spotify`라는 낱말을 적지 않는다.** `app/` 아래에서 그 필드 이름을 적어도 되는 파일은 등록표와 `schemas` 파일과 `models` 파일뿐이고, step 1의 구조 테스트(`tests/core/test_streaming.py`)가 주석까지 센다. 말해야 하면 "등록표의 필드", "스트리밍 서비스의 곡 ID"라고 쓴다.
- **표는 부를 때마다 읽는다.** `streaming_fields()`와 `read_refs()`를 검증이 돌 때 부른다. 모듈을 불러올 때 표에서 만든 값을 모듈의 상수(`_TRACK_FIELDS`에 미리 합쳐 두기 등)에 담지 않는다. `from app.core.streaming import STREAMING_SERVICES`로 표의 변수를 가져오지 않는다. 이유: 표에 한 줄을 더하면 이 파일을 고치지 않아도 그 서비스의 필드를 받아야 하고(ADR-075), 테스트가 표를 바꿔 끼워 그것을 확인한다.
- **받는 값.** `^[0-9A-Za-z]{22}$`에 글자 하나까지 맞는 문자열만 받는다. 곡의 주소 전체, `spotify:track:`으로 시작하는 URI, 빈 문자열, 앞뒤에 공백이나 탭이 붙은 값, 끝에 줄바꿈이 붙은 값, 문자열이 아닌 값은 `scenes.jsonl`의 그 장면의 줄을 가리키는 오류다. 주소에서 ID를 잘라 받거나 공백을 떼고 받지 않는다(ADR-068). 이 규칙은 `read_refs`가 이미 지키므로, 여기서 값을 손대지 않고 그대로 넘기면 된다.
- **적지 않은 것과 `null`은 같다.** 둘 다 그 곡에 쌍이 없는 것이고 오류가 아니다.
- **한 장면에 같은 ID가 두 번 있어도 통과한다.** 곡을 하나로 줄이거나 순서를 바꾸지 않는다. 묶음에 적힌 순서와 수 그대로 담는다. 하나로 줄이는 일은 위치 알림이 후보를 만들 때 한다.
- **오류를 처음 하나만 찾고 멈추지 않는다.** 여러 줄, 여러 항목의 오류를 모두 모은다(ADR-044). 어긋난 값 하나가 오류 하나다. 한 항목의 곡 ID가 틀렸다고 그 줄에 다른 오류를 덧붙이지 않는다.
- **형식만 검사한다.** Spotify를 비롯한 네트워크에 요청하지 않는다. 검증은 지금처럼 순수 함수다(파일, 시각, 난수, 설정을 쓰지 않는다).
- **책 묶음의 규격 버전 번호를 올리지 않는다.** 받는 번호는 지금처럼 인자로만 받는다(ADR-049). 이 필드가 없는 묶음의 검증 결과(오류, 무시한 필드, 저장할 책)는 전과 글자 하나 다르지 않다.
- **import.** 이 파일이 import하는 `app/`의 모듈은 `app.core.ports`, `app.core.streaming`, `app.admin.validation_common`이다. 모듈 독스트링의 "지키는 것" 첫 항목을 이에 맞게 고친다. 공통 모듈(`validation_common.py`)과 음악 묶음의 검증(`music_validation.py`)은 고치지 않는다.

### 앞 Epic의 테스트에서 고칠 것 (한 곳)

`tests/admin/test_validation.py`의 `test_validation_imports_only_ports_from_app`이 이 파일의 import를 `{"app.core.ports", "app.admin.validation_common"}`으로 고정하고 있다. 기대하는 집합에 `"app.core.streaming"`을 더하고, 테스트의 독스트링에 등록표를 한 줄로 적는다(ADR-075). 이 테스트는 Epic 문서 "못 박을 것 (Epic 전역)"의 마지막 항목(앞 Epic의 테스트 가운데 고칠 수 있는 것)에 든다. 모듈의 import를 고정한 단언에 이 Epic이 더한 공통 모듈(`app.core.streaming`)을 더하는 만큼만 고치며, 고치는 것은 이 집합 하나다. 이 파일의 다른 단언과 `tests/admin/test_validation_vectors.py`, `test_validation_common.py`, `test_router.py`, `test_service.py`의 단언은 고치지 않은 채 통과해야 한다. 그 밖의 앞 Epic의 테스트가 깨지면 기대값을 고치지 말고 `blocked`로 멈춘다.

### 테스트 — `tests/admin/test_validation_refs.py` (새 파일)

`unit` 테스트다. `tests/admin/test_validation.py`의 도우미를 가져다 쓰고(`test_validation_vectors.py`가 하는 방식), `normal_bundle()`의 `scenes.jsonl`에서 `mentioned_tracks`만 바꿔 `to_read_bundle()`로 넘긴다. zip과 데이터베이스를 쓰지 않는다. 값은 `tests/support/streaming.py`의 `ID1`, `ID2`를 쓴다. "오류 하나"는 오류 목록에 그 `file`과 `line_no`의 항목이 정확히 하나 있고 다른 항목이 없다는 뜻이며, `reason`은 글자 그대로 견주지 않고 필드 이름이 들어 있는지만 본다.

- **TC-6.1.2**: 한 장면의 `mentioned_tracks`를 `[{"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1}, {"title": "Song B"}]`로 적는다. 오류가 없다. 그 장면의 언급된 곡이 순서대로 `MentionedTrack("Song A", "Artist A", refs=(StreamingTrackRef("spotify", ID1),))`, `MentionedTrack("Song B", None, refs=())`와 같다(레코드를 통째로 견준다). `ignored_fields`가 빈 튜플이다.
- **TC-6.1.3**: 한 장면의 한 곡의 `spotify_track_id`를 아래 값으로 바꿔 가며 검증한다. 매개변수로 옮기고 **한 값도 빼지 않는다.** 모든 경우 `scenes.jsonl`의 그 장면의 줄을 가리키는 오류 하나이고, `reason`에 `spotify_track_id`가 있으며, 저장할 책은 없다(`None`).
  - `https://open.spotify.com/track/` 뒤에 `ID1`을 붙인 주소
  - 그 주소에 `?si=1a2b`를 붙인 것
  - `spotify:track:` 뒤에 `ID1`을 붙인 URI
  - `ID1`에서 끝 글자를 뺀 21자, `ID1`에 글자 하나를 더한 23자
  - `ID1`의 한 글자를 `-`로 바꾼 22자, `_`로 바꾼 22자
  - 빈 문자열
  - `ID1`의 앞에 공백을 붙인 것, 뒤에 공백을 붙인 것, 뒤에 탭을 붙인 것, 뒤에 줄바꿈(`\n`)을 붙인 것
  - 정수 `123`, `True`, 목록 `[ID1]`, 객체 `{"id": ID1}`
- **TC-6.1.4**: 한 장면의 `mentioned_tracks`를 넷으로 적는다. `spotify_track_id`를 적지 않은 곡, `null`로 적은 곡, `ID1`을 적은 곡, 다시 `ID1`을 적은 곡이다(제목은 넷이 서로 다르게 둔다). 오류가 없다. 검증을 마친 곡이 적힌 순서대로 넷이고, 앞의 두 곡은 `refs`가 빈 튜플이며 뒤의 두 곡은 `(StreamingTrackRef("spotify", ID1),)`다.
- **TC-6.1.5**: 정상 책 묶음의 세 장면을 모두 고친다.
  - 첫째 줄: 곡 둘에 형식이 틀린 ID를 하나씩 적는다(서로 다른 틀린 값).
  - 둘째 줄: 형식이 틀린 ID를 적은 곡 하나와, `title`이 없는 곡 하나를 적는다.
  - 셋째 줄: 맞는 ID(`ID2`)와 모르는 키 `composer`를 함께 적은 곡 하나를 적는다.
  - 오류의 `(file, line_no)`는 `scenes.jsonl`의 1과 2뿐이다. 첫째 줄의 오류는 둘(곡마다 하나)이고, 둘째 줄의 오류도 둘(`reason`에 `spotify_track_id`가 든 것 하나와 `title`이 든 것 하나)이다. 셋째 줄을 가리키는 오류는 없다. 무시한 필드에는 `mentioned_tracks.composer`가 있다(오류가 있어도 모은다).
- **TC-6.1.6**
  - `spotify_track_id`가 어디에도 없는 정상 책 묶음을 그대로 검증한다. 오류가 없고 `ignored_fields`가 빈 튜플이며, 저장할 책이 `normal_book_to_store()`와 같다.
  - 정상 책 묶음의 한 장면에 ID 없는 곡 둘(`{"title": "Song A", "artist": "Artist A"}`, `{"title": "Song B"}`)을 적어 검증한다. 오류가 없고 무시한 필드가 없으며 두 곡의 `refs`가 모두 빈 튜플이다.
  - 그 한 곡에 모르는 키 `composer`만 더해 검증한다. 오류가 없고 `ignored_fields`가 정확히 `(IgnoredField(file="scenes.jsonl", field="mentioned_tracks.composer"),)`다.
  - 세 경우 모두 받는 규격 버전 번호 `1`로 넘긴다. 묶음의 `schema_version_no`도 `1` 그대로다.
- **TC-6.1.11**: `add_fake_service(monkeypatch)`로 등록표에 가짜 서비스(`fake`, `fake_track_id`, `f[0-9]{3}`)를 더한다. **모듈을 다시 불러오지 않는다**(`importlib.reload`를 쓰지 않는다).
  - 첫 묶음: 한 곡에 `"fake_track_id": "f123"`과 `"spotify_track_id": ID1`을 함께 적는다(사전의 키 순서는 가짜 서비스를 앞에 둔다). 오류가 없고, 그 곡의 `refs`가 등록표의 순서대로 `(StreamingTrackRef("spotify", ID1), fake_ref("f123"))`이며, `ignored_fields`가 빈 튜플이다. 가짜 서비스의 쌍은 `tests/support/streaming.py`의 `fake_ref`로 만든다.
  - 둘째 묶음: 그 곡의 `"fake_track_id"`를 `"x"`로 바꾼다. 그 줄의 오류 하나이고 `reason`에 `fake_track_id`가 있다.
  - 표를 되돌린 뒤(`monkeypatch.undo()`나 `monkeypatch.context()`) 첫 묶음을 다시 검증한다. 오류가 없고, `ignored_fields`가 정확히 `(IgnoredField(file="scenes.jsonl", field="mentioned_tracks.fake_track_id"),)`이며, 그 곡의 `refs`는 `(StreamingTrackRef("spotify", ID1),)`뿐이다.
- **이 파일에 서비스의 이름이 없다.** `app/admin/validation.py`의 내용에 `spotify`라는 문자열이 없다(대소문자를 가리지 않고 본다).
- **받은 묶음을 바꾸지 않는다.** 곡 ID가 든 묶음을 검증한 뒤에도 넘긴 `ReadBundle`의 줄이 그대로다(깊은 복사와 견준다).

## Acceptance Criteria

```bash
uv run pytest tests/admin/test_validation_refs.py tests/admin/test_validation.py tests/admin/test_validation_vectors.py tests/core/test_streaming.py -v
git log --oneline | grep "test(6-position): RED — 책 묶음 검증의 스트리밍 곡 ID"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 이 필드를 무시한 필드로 알리고 버려도(지금의 동작) 초록이면 TC-6.1.2가 틀렸다. 쌍을 담되 무시한 필드로도 알려도 틀렸다(`ignored_fields`를 통째로 견준다).
- 길이만 보는 검증, 주소에서 ID를 잘라 받는 검증, 공백을 떼고 받는 검증, 끝의 줄바꿈을 받아들이는 견주기(`re.match`와 `$`)로도 초록이면 TC-6.1.3이 틀렸다. `True`나 `123`을 문자열로 바꿔 견줘도, 문자열이 아닌 값을 "ID 없음"으로 넘겨도 틀렸다. 값 하나에 오류를 둘 내도 틀렸다("오류 하나"를 정확히 센다).
- `null`을 오류로 다뤄도, 같은 ID의 곡을 검증에서 하나로 줄여도, 곡의 순서를 바꿔도 초록이면 TC-6.1.4가 틀렸다(수와 순서를 통째로 견준다).
- 첫 오류에서 멈춰 첫째 줄의 오류만 내도, 한 줄에서 곡 ID의 오류를 내고 `title`의 오류를 빠뜨려도, 셋째 줄에 오류를 내도 초록이면 TC-6.1.5가 틀렸다.
- 이 필드가 없는 묶음을 거부해도, 모르는 키(`composer`)를 더는 알리지 않아도, 곡의 항목에서 모든 키를 받아들여도 초록이면 TC-6.1.6이 틀렸다. 받는 규격 버전 번호를 `2`로 올려야만 통과해도 틀렸다.
- 검증이 `spotify_track_id`를 이름으로 직접 읽어 가짜 서비스의 필드를 놓쳐도, 표를 모듈을 불러올 때 복사해 두어(`_TRACK_FIELDS`에 미리 합치기) 가짜 서비스의 필드를 무시한 필드로 알려도 초록이면 TC-6.1.11이 틀렸다. 표를 되돌린 뒤에도 `fake_track_id`를 받아들여도 틀렸다. 쌍을 표의 순서가 아니라 항목에 적힌 키의 순서로 담아도 틀렸다.
- `app/admin/validation.py`에 `spotify_track_id`를 주석으로라도 적었는데 초록이면 step 1의 구조 테스트(TC-6.1.13)가 틀렸다. 그 테스트를 고치지 말고 `blocked`로 멈춘다.
- TC-6.1.3의 값 가운데 테스트로 옮기지 않은 것이 있으면 이 step은 끝난 것이 아니다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (검증이 `read_refs`와 `streaming_fields`를 부르는 자리, 검증을 마친 곡의 `refs`가 등록표의 순서라는 것, 오류의 `reason`에 담는 것, 고친 기존 테스트(`tests/admin/test_validation.py`의 import 집합), 새 테스트 파일과 다음 step이 가져다 쓸 도우미를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/books/repository.py`, `app/admin/books_schemas.py`, `app/admin/books_router.py`, `scripts/make_sample_bundles.py`를 고치지 마라. 이유: 저장과 읽기, 관리자용 응답, 예시 묶음은 뒤의 step이다. 이 step이 끝난 때에는 검증을 마친 쌍이 아직 저장되지 않는 것이 정상이다.
- `app/admin/validation.py`에 정규식이나 `spotify_track_id`, `spotify`라는 낱말을 적지 마라(주석과 독스트링도). 이유: 필드 이름과 ID의 형식은 등록표에만 적는다. 서비스를 더할 때 고칠 곳이 표 한 줄로 끝나야 한다(ADR-075).
- 등록표(`app/core/streaming.py`)와 `app/core/ports.py`를 고치지 마라. 이유: step 1이 끝낸 일이다. 표의 함수가 이 step에 모자라 보이면 `blocked`로 멈춘다.
- 공통 모듈(`app/admin/validation_common.py`)과 음악 묶음의 검증(`app/admin/music_validation.py`)을 고치지 마라. 이유: 언급된 곡은 책 묶음에만 있고, 음악 묶음의 동작은 바뀌지 않아야 한다(ADR-066).
- 곡의 ID가 Spotify에 실제로 있는지 확인하지 마라. 네트워크에 요청하지 마라. 이유: 백엔드는 형식만 검사하고, 묶음의 적재가 바깥 서비스의 상태에 기대지 않는다(ADR-068).
- 주소나 URI에서 ID를 잘라 받거나 앞뒤 공백을 떼고 받지 마라. 이유: 받는 표기가 늘수록 무엇이 저장되는지를 올린 사람이 알기 어렵다. 거부하면 오류가 고칠 줄을 알려 준다(ADR-068).
- 같은 ID가 두 번 적힌 장면을 오류로 다루거나 하나로 줄이지 마라. 이유: 줄이는 일은 후보를 만들 때 하며, 검증은 묶음에 적힌 것을 그대로 담는다.
- 받는 규격 버전 번호를 올리거나 코드에 적지 마라. 이유: 선택 필드를 더했을 뿐이라 받을 수 있는 묶음의 범위가 줄지 않는다(ADR-068, ADR-049).
- `reason`의 문구를 글자 그대로 견주는 테스트를 쓰지 마라. 이유: 문구는 판정하지 않는다. 필드 이름이 들어 있는지만 본다.
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 `ID1`(`0aB1cD2eF3gH4iJ5kL6mN7`)과 `ID2`(`7nM6lK5jI4hG3fE2dC1bA0`), 그리고 이 둘을 고쳐 만든 틀린 값만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 앞 Epic의 테스트는 위에 적은 한 곳(`test_validation_imports_only_ports_from_app`의 집합)만 고쳐라. 이유: 앞 Epic의 테스트가 그 Epic의 계약을 지키는 유일한 장치다. 다른 기대값을 고쳐야 통과한다면 `blocked`로 멈춘다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
