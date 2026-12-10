# Step 1: streaming-registry

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(첫 두 항목: 의존의 방향, `spotify_track_id`를 적는 곳), S6.1의 T6.1.1과 T6.1.2, S6.1의 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — 문서의 머리(`ID1`, `ID2`, "가짜 서비스"의 뜻), TC-6.1.1, TC-6.1.13
- `docs/ADR.md` — **ADR-029**(core는 기능 폴더를 import하지 않는다), **ADR-068**(Spotify 트랙 ID의 형식), **ADR-075**(서비스와 곡 ID의 쌍, 등록표, 의존의 방향)
- `docs/AI_CONTRACT.md` 4.3절 — `mentioned_tracks` 항목의 `spotify_track_id`
- `app/core/ports.py` — `MentionedTrack`과 그것을 담는 `SceneToStore`, `InspectedScene`, 독스트링을 쓰는 방식
- `tests/core/test_ports.py` — 레코드의 필드와 타입을 통째로 견주는 방식(`_MUSIC_RECORDS`와 그 테스트), `TrackSort`가 `Literal`임을 보는 테스트, `PORTS_ALLOWED_IMPORTS`
- `app/core/storage.py`, `tests/core/test_storage.py` — `app/core/`에 새 모듈을 두고 그 모듈의 import를 테스트로 묶는 방식
- `tests/support/imports.py`(`imported_modules`), `tests/core/test___init__.py`, `tests/core/test_security.py`의 `test_only_security_module_has_a_random_source` — `app/` 아래의 파일을 훑는 구조 테스트의 관례(찾는 함수를 따로 두고, 그 함수가 놓치지 않는지를 임시 폴더로 먼저 확인한다)
- `app/admin/validation.py`의 `BOOK_ID_PATTERN` — 정규식을 `fullmatch`로 쓰는 이유

## 작업

스트리밍 서비스의 이름, 서비스와 곡 ID의 쌍, 서비스 등록표를 만든다. 뒤의 step(묶음 검증, 책 저장소, 관리자용 응답, 위치 알림, 선곡 기록)이 지정 곡을 이 쌍으로만 다루고, 서비스마다의 필드 이름과 ID의 형식은 등록표에서만 읽는다(ADR-075). 이 step은 `app/core/`와 그 테스트만 고친다. 검증, 저장소, 응답은 고치지 않는다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다(`tests/core/test_streaming.py`, `tests/core/test_ports.py`에 더하는 단언, `tests/support/test_streaming.py`). import가 되도록 `app/core/ports.py`의 선언을 더하고, `app/core/streaming.py`에는 시그니처만 있고 몸통이 `raise NotImplementedError`인 함수와 빈 표(`STREAMING_SERVICES = ()`)를 둔다. `app/core/streaming.py`는 테스트 파일을 먼저 만든 뒤에 만든다(TDD 가드가 `tests/core/test_streaming.py`를 찾는다).
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(6-position): RED — 스트리밍 서비스 등록표`로 커밋한다. 이 커밋에는 등록표의 줄과 함수의 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/core/ports.py`에 더하고 바꿀 것

```python
StreamingService = Literal["spotify"]

@dataclass(frozen=True)
class StreamingTrackRef:
    service: StreamingService
    track_id: str

@dataclass(frozen=True)
class MentionedTrack:
    title: str
    artist: str | None
    refs: tuple[StreamingTrackRef, ...] = ()
```

- `StreamingTrackRef`는 "어느 서비스의 어느 곡"을 가리키는 값이다. 서비스의 이름이 붙은 필드를 알지 못한다.
- `MentionedTrack.refs`는 그 곡을 스트리밍 서비스에서 가리키는 쌍의 목록이다. 등록표의 순서이고, 쌍이 없는 곡은 빈 튜플이다. **기본값 `()`를 둔다.** 이유: 이 step은 `app/core/`만 고치므로, `MentionedTrack(title=..., artist=...)`로 만드는 지금의 검증, 저장소, 테스트가 그대로 통과해야 한다.
- `StreamingService`는 타입 검사에만 쓰는 이름이다. 실행할 때에는 등록표에 있는 이름이면 쌍의 서비스로 받는다(테스트가 표에 가짜 서비스를 더한다).
- 독스트링에 위의 약속을 적는다. **독스트링과 주석에도 `spotify_track_id`라는 낱말을 적지 않는다.** `app/core/ports.py`는 그 이름을 적어도 되는 파일이 아니다(아래의 구조 테스트). 필드 이름을 말해야 하면 "등록표(`app/core/streaming.py`)의 필드"라고 쓴다.
- `ports.py`가 import하는 모듈은 지금 그대로(`collections`, `dataclasses`, `datetime`, `typing`, `uuid`)다. `re`와 `app/core/streaming.py`를 import하지 않는다.

### `app/core/streaming.py` (새 파일)

```python
@dataclass(frozen=True)
class StreamingServiceEntry:
    service: str                       # 실행할 때에는 표에 있는 이름이면 받는다
    field: str                         # 묶음, 저장된 JSON, 응답, 선곡 기록의 열이 함께 쓰는 필드 이름
    track_id_pattern: re.Pattern[str]  # 문자열 전체가 맞아야 한다(fullmatch)

STREAMING_SERVICES: tuple[StreamingServiceEntry, ...]   # 지금은 spotify 한 줄. 테스트가 이 변수를 바꿔 끼운다

def streaming_services() -> tuple[StreamingServiceEntry, ...]: ...   # 부를 때마다 모듈의 변수를 읽는다
def streaming_fields() -> tuple[str, ...]: ...                       # 표의 순서

@dataclass(frozen=True)
class ReadRefs:
    refs: tuple[StreamingTrackRef, ...]   # 표의 순서
    invalid_fields: tuple[str, ...]       # 값이 형식에 맞지 않는 필드의 이름, 표의 순서

def read_refs(item: Mapping[str, object]) -> ReadRefs: ...
def fields_from_refs(refs: Sequence[StreamingTrackRef]) -> dict[str, str | None]: ...
```

못 박을 것:

- **표의 내용.** `STREAMING_SERVICES`는 한 줄이다. 서비스 `spotify`, 필드 `spotify_track_id`, 형식은 영문 대소문자와 숫자 22자다(`^[0-9A-Za-z]{22}$`, ADR-068). 정규식은 `[0-9A-Za-z]{22}`로 적고 **`fullmatch`로만 견준다.** `match`와 `$`로 견주면 끝에 줄바꿈이 붙은 값을 받아 준다. Apple Music을 비롯한 다른 서비스의 줄, 빈 줄, 쓰이지 않는 자리를 미리 만들지 않는다.
- **표는 부를 때마다 읽는다.** 네 함수는 불릴 때마다 모듈의 변수 `STREAMING_SERVICES`를 읽는다. 모듈을 불러올 때 표에서 만든 값(필드 이름의 집합, 서비스에서 줄로 가는 사전 등)을 모듈의 다른 변수나 함수의 기본 인자, 캐시에 담아 두지 않는다. 이유: 테스트는 `monkeypatch.setattr(app.core.streaming, "STREAMING_SERVICES", ...)`로 표에 가짜 서비스의 줄을 더했다가 되돌리며, 그 동안 네 함수가 모두 바뀐 표를 따라야 한다. 표에 한 줄을 더하면 코드를 고치지 않아도 그 서비스의 필드를 읽고 내야 한다(ADR-075).
- **`read_refs`.** 표의 줄을 순서대로 돌며 `item`에서 그 줄의 `field`를 읽는다.
  - 키가 없거나 값이 `None`이면 그 서비스의 쌍이 없다. 둘은 같다. 오류가 아니다.
  - 값이 문자열이고 **문자열 전체가** 형식과 맞으면 `StreamingTrackRef(그 줄의 service, 값)`을 `refs`에 담는다. 값은 받은 글자 그대로다. 앞뒤 공백을 떼거나, 주소나 URI에서 ID를 잘라 내거나, 대소문자를 바꾸지 않는다.
  - 그 밖의 값(문자열이 아닌 값, 빈 문자열, 형식이 틀린 문자열)이면 그 줄의 `field`를 `invalid_fields`에 담고 쌍은 만들지 않는다. `True`와 정수, 목록, 객체는 문자열이 아니다.
  - 표에 없는 키는 보지 않는다. 예외를 던지지 않는다. `item`을 바꾸지 않는다.
  - 쌍의 `service`에는 표의 줄에 적힌 이름을 담는다. `StreamingTrackRef.service`의 타입이 `Literal`이므로 타입 검사를 지나려면 `cast`가 필요하다. 그 `cast`는 이 함수 한 곳에만 두고, 표의 이름을 `"spotify"`와 견주어 거르지 않는다.
- **`fields_from_refs`.** 표의 **모든** 필드를 키로 가지는 사전을 표의 순서로 돌려준다. 그 서비스의 쌍이 있으면 그 곡 ID를, 없으면 `None`을 담는다. **값이 없다고 키를 빼지 않는다.** 표에 없는 서비스의 쌍은 결과에 담지 않고 예외도 던지지 않는다.
- **왕복.** 형식에 맞는 값은 `read_refs`와 `fields_from_refs`를 오가도 글자 하나 달라지지 않는다.
- **순수 함수다.** 네 함수는 데이터베이스, 파일, 네트워크, 시각, 난수, 설정을 쓰지 않는다. 이 파일이 import하는 것은 표준 라이브러리(`re`, `collections.abc`, `dataclasses`, `typing`)와 `app.core.ports`뿐이다. `fastapi`, `sqlalchemy`, `pydantic`, `app.core.config`, 기능 폴더, `app/adapters/`를 import하지 않는다.
- **다른 모듈은 표의 변수를 직접 가져가지 않는다.** 뒤의 step이 쓰는 것은 함수(`streaming_fields`, `read_refs`, `fields_from_refs`, `streaming_services`)다. 모듈의 독스트링에 "`from app.core.streaming import STREAMING_SERVICES`로 가져가면 가져간 때의 표가 굳는다. 함수를 부른다"고 적어 둔다.
- 모듈의 독스트링에 이 모듈이 지키는 것(위의 항목)과 "서비스를 더할 때 고칠 곳은 이 표의 한 줄과 `StreamingService`, 응답 형식과 테이블의 선언뿐이다(ADR-075)"를 적는다.

### 테스트 도우미 — `tests/support/streaming.py` (새 파일)

뒤의 step의 테스트가 함께 쓸 값과 "가짜 서비스"(testcase.md의 머리)를 한 곳에 둔다.

```python
ID1 = "0aB1cD2eF3gH4iJ5kL6mN7"   # testcase.md의 ID1. 형태만 맞는 값이며 실제 곡의 ID가 아니다
ID2 = "7nM6lK5jI4hG3fE2dC1bA0"   # testcase.md의 ID2

FAKE_SERVICE: StreamingServiceEntry   # service "fake", field "fake_track_id", 형식 f[0-9]{3} (fullmatch)

def add_fake_service(monkeypatch: pytest.MonkeyPatch) -> None: ...
def fake_ref(track_id: str) -> StreamingTrackRef: ...   # 서비스가 "fake"인 쌍
```

- `fake_ref`는 가짜 서비스의 쌍을 만든다. `StreamingTrackRef.service`의 타입이 `Literal["spotify"]`라 테스트가 `"fake"`를 그대로 넣으면 타입 검사(pyright는 `tests/`도 본다)에 걸리므로, `cast`를 이 함수 한 곳에 둔다. 테스트는 가짜 서비스의 쌍을 이 함수로만 만든다.
- `add_fake_service`는 `app.core.streaming`의 `STREAMING_SERVICES`를 "지금의 표 뒤에 `FAKE_SERVICE`를 붙인 튜플"로 바꾼다. `monkeypatch`로 바꾸므로 테스트가 끝나면 되돌려지고, 테스트 안에서 `monkeypatch.undo()`나 `monkeypatch.context()`로 먼저 되돌릴 수도 있다. 원래의 튜플을 고치지 않는다(새 튜플을 만든다).
- 도우미가 지키는 약속은 `tests/support/test_streaming.py`가 본다(`tests/support/`의 다른 도우미와 같은 관례). 더한 뒤에는 `streaming_services()`의 마지막 줄이 가짜 서비스이고 앞의 줄은 그대로인 것, 되돌린 뒤에는 표가 처음과 같은 객체인 것, `ID1`과 `ID2`가 서로 다르고 실제 표의 형식에 맞는 것을 본다.
- **Spotify 트랙 ID를 지어내지 않는다.** 테스트에 쓰는 ID는 `ID1`과 `ID2`뿐이다. 형식이 틀린 값은 이 둘을 고쳐서 만든다(글자를 빼거나 더하거나 바꾼다).

### 테스트 — `tests/core/test_streaming.py` (새 파일)

`unit` 테스트다. 데이터베이스와 앱을 쓰지 않는다.

- **TC-6.1.1**
  - 실제 표는 한 줄이다. 서비스가 `spotify`, 필드가 `spotify_track_id`다. 형식은 정규식의 문구가 아니라 동작으로 본다: `ID1`과 `ID2`를 받고, 21자, 23자, 한 글자를 `-`로 바꾼 22자, `_`로 바꾼 22자, 빈 문자열, 끝에 `\n`이 붙은 값을 받지 않는다(`fullmatch`).
  - `{"title": "Song A", "artist": "Artist A", "spotify_track_id": ID1}`에서 읽은 쌍은 `(StreamingTrackRef("spotify", ID1),)` 하나이고 `invalid_fields`는 비어 있다. 그 쌍을 `fields_from_refs`에 넣으면 정확히 `{"spotify_track_id": ID1}`이다.
  - 필드가 없는 항목(`{"title": "Song B"}`)과 `null`인 항목(`{"title": "Song B", "spotify_track_id": None}`)의 쌍은 빈 튜플이고 `invalid_fields`도 비어 있다. `fields_from_refs(())`는 정확히 `{"spotify_track_id": None}`이다(키가 있고 값이 `None`).
- **형식에 맞지 않는 값.** `read_refs`에 아래 값을 하나씩 넣으면 `refs`는 비어 있고 `invalid_fields`는 `("spotify_track_id",)`다: `https://open.spotify.com/track/` 뒤에 `ID1`을 붙인 주소, 그 주소에 `?si=1a2b`를 붙인 것, `spotify:track:` 뒤에 `ID1`을 붙인 URI, 21자, 23자, `-`가 든 22자, `_`가 든 22자, 빈 문자열, 앞에 공백, 뒤에 공백, 뒤에 탭, 뒤에 `\n`, 정수 `123`, `True`, 목록 `[ID1]`, 객체 `{"id": ID1}`. 매개변수로 옮긴다.
- **표를 따른다.** `add_fake_service`로 줄을 더한 뒤:
  - `streaming_fields()`가 `("spotify_track_id", "fake_track_id")`다.
  - `{"fake_track_id": "f123", "spotify_track_id": ID1}`(사전의 키 순서를 표와 반대로 둔다)에서 읽은 쌍이 표의 순서대로 `(StreamingTrackRef("spotify", ID1), fake_ref("f123"))`이다.
  - `{"fake_track_id": "x"}`는 `invalid_fields`가 `("fake_track_id",)`다.
  - `fields_from_refs`에 가짜 서비스의 쌍만 넣으면 `{"spotify_track_id": None, "fake_track_id": "f123"}`이다.
  - 되돌린 뒤에는 `streaming_fields()`가 다시 `("spotify_track_id",)`이고, `{"fake_track_id": "f123"}`에서 읽은 쌍과 `invalid_fields`가 모두 비어 있으며, `fields_from_refs`에 가짜 서비스의 쌍을 넣어도 `{"spotify_track_id": None}`이다.
- **받은 값을 바꾸지 않는다.** `read_refs`에 넘긴 사전이 부른 뒤에도 같다.
- **의존.** `app/core/streaming.py`가 import하는 `app/`의 모듈이 `app.core.ports`뿐이고, 그 밖에는 `re`, `collections`, `dataclasses`, `typing`만 import한다(`tests/support/imports.py`의 `imported_modules`).
- **TC-6.1.13 (구조 테스트)** — 이 파일에 둔다. 관례대로 찾는 함수를 테스트 파일에 따로 두고, 그 함수가 놓치지 않는지를 `tmp_path`에 만든 가짜 `app/` 폴더로 먼저 확인한 뒤 실제 `app/`에 쓴다.
  - **필드 이름을 적는 곳.** `app/` 아래의 모든 `.py` 파일의 내용을 읽어, `spotify_track_id`라는 문자열이 든 파일을 찾는다. 그 파일은 `app/core/streaming.py`, 이름이 `schemas.py`로 끝나는 파일(`schemas.py`, `books_schemas.py` 등), 이름이 정확히 `models.py`인 파일뿐이어야 한다. 주석과 독스트링에 적은 것도 센다. `app/admin/validation.py`와 `app/books/repository.py`가 있고 그 문자열이 없다는 것, `app/core/streaming.py`에는 있다는 것을 전제로 따로 단언한다(하나도 읽지 못하면 이 검사는 언제나 초록이다).
  - **의존의 방향.** `app/core/`, `app/books/`, `app/admin/`, `app/recommendation/` 아래의 모든 `.py` 파일이 `app.spotify`(와 그 아래)와 `app.adapters.spotify`를 import하지 않고, `app/spotify/` 아래의 모든 `.py` 파일이 `app.recommendation`(과 그 아래)을 import하지 않는다. `from app.adapters import spotify`와 `from app import spotify`도 잡아야 한다.
  - `app/recommendation/`과 `app/spotify/`는 아직 없다. **폴더가 없어도 통과하고, 뒤의 step이 그 폴더를 만든 뒤에도 고치지 않은 채 통과해야 한다.** 폴더가 없다는 것을 단언하지 않고, 있다는 것도 요구하지 않는다. 지금 있는 세 폴더(`app/core/`, `app/books/`, `app/admin/`)에서 파일을 실제로 훑었다는 전제는 단언한다.
  - 찾는 함수의 확인: `tmp_path`에 가짜 `app/` 폴더를 만들어 어긋난 파일만 정확히 찾아내는지 본다.
    - 필드 이름: 그 문자열을 `admin/validation.py`(주석에), `books/repository.py`(문자열 리터럴에), `core/models_extra.py`(이름이 `models.py`가 아니다), `books/streaming.py`(등록표의 자리가 아니다), `admin/books_schemas.py`, `music/models.py`, `core/streaming.py`에 적는다. 앞의 넷만 어긋난 파일로 나와야 한다.
    - 의존: `recommendation/service.py`(`from app.spotify.service import X`), `admin/x.py`(`from app.adapters import spotify`), `books/y.py`(`from app import spotify`), `spotify/service.py`(`import app.recommendation.service`), `spotify/router.py`(`from app.core.ports import X`), `core/z.py`(`from app.adapters.storage import X`)를 둔다. 앞의 넷만 어긋난 파일로 나와야 한다.

### `tests/core/test_ports.py`에 더할 것

이 파일의 지금 단언 가운데 `MentionedTrack`의 필드를 고정한 것은 없다(`InspectedScene`의 `mentioned_tracks`가 `tuple[MentionedTrack, ...]`라는 것만 본다). 그래서 **기존 단언은 고치지 않고** 아래를 더한다. 같은 파일의 음악 레코드 테스트와 `TrackSort` 테스트의 방식을 따른다.

- `StreamingService`가 `Literal`이고 값이 정확히 `("spotify",)`다.
- `StreamingTrackRef`의 필드가 순서대로 `service`, `track_id`이고 타입이 `StreamingService`, `str`이며, 값을 바꿀 수 없다(frozen).
- `MentionedTrack`의 필드가 순서대로 `title`, `artist`, `refs`이고 타입이 `str`, `str | None`, `tuple[StreamingTrackRef, ...]`이며, 값을 바꿀 수 없다. `MentionedTrack(title="t", artist=None).refs`가 `()`다.
- `PORTS_ALLOWED_IMPORTS`는 그대로다.

## Acceptance Criteria

```bash
uv run pytest tests/core/test_streaming.py tests/core/test_ports.py tests/support/test_streaming.py -v
git log --oneline | grep "test(6-position): RED — 스트리밍 서비스 등록표"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `fields_from_refs(())`가 빈 사전 `{}`를 돌려줘도 초록이면 TC-6.1.1이 틀렸다(값이 없을 때 키를 빼면 실패해야 한다. 사전을 통째로 견준다).
- `read_refs`가 값의 앞뒤 공백을 떼거나, 주소에서 마지막 22자를 잘라 받거나, 소문자로 바꿔 담아도 초록이면 TC-6.1.1이 틀렸다(쌍과 필드를 오가며 값이 달라지면 실패해야 한다).
- 형식을 길이(22자)로만 봐도, `re.match`와 `$`로 견줘 `ID1 + "\n"`을 받아도 초록이면 틀렸다.
- `True`나 `123`을 `str()`로 바꿔 견줘도, 문자열이 아닌 값을 "쌍이 없음"으로 조용히 넘겨도 초록이면 틀렸다(`invalid_fields`에 있어야 한다).
- `null`을 형식 오류로 다뤄도 초록이면 TC-6.1.1이 틀렸다.
- 모듈을 불러올 때 표를 복사해 두어(`_FIELDS = tuple(e.field for e in STREAMING_SERVICES)` 같은 것) 가짜 서비스를 더해도 네 함수 가운데 하나라도 옛 표로 답하는데 초록이면 틀렸다. 되돌린 뒤에 가짜 서비스가 남아 있어도 초록이면 틀렸다.
- `read_refs`가 `"spotify_track_id"`를 이름으로 직접 읽어 가짜 서비스의 필드를 놓쳐도, 쌍을 표의 순서가 아니라 사전의 키 순서로 담아도 초록이면 틀렸다.
- 실제 표에 줄이 둘이어도(예: 미리 넣어 둔 다른 서비스) 초록이면 TC-6.1.1이 틀렸다.
- `app/admin/validation.py`의 주석에 `spotify_track_id`를 적어도, `app/admin/x.py`가 `from app.adapters import spotify`를 해도 구조 테스트의 찾는 함수가 놓치면 TC-6.1.13이 틀렸다(임시 폴더의 확인이 이것을 본다). `app/` 아래의 파일을 하나도 훑지 못했는데 초록이어도 틀렸다.
- `MentionedTrack`에서 `refs`의 기본값을 빼도, `refs`의 타입을 `list`로 바꿔도 초록이면 `test_ports.py`에 더한 단언이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`app/core/ports.py`에 더한 이름과 `MentionedTrack.refs`의 기본값, `app/core/streaming.py`의 함수와 레코드의 이름과 시그니처, 표의 변수 이름, `tests/support/streaming.py`의 `ID1`, `ID2`, `FAKE_SERVICE`, `add_fake_service`, `fake_ref`, 구조 테스트의 이름과 그것이 `app/recommendation/`과 `app/spotify/`가 생긴 뒤에도 그대로 돈다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/admin/`, `app/books/`, `scripts/`의 코드를 고치지 마라. 이유: 검증, 저장소, 관리자용 응답, 예시 묶음이 쌍을 쓰게 하는 일은 뒤의 step이며, 한 step은 한 층만 다룬다. `refs`에 기본값이 있어 이 step만으로 검사가 통과한다.
- `app/core/ports.py`의 주석과 독스트링에 `spotify_track_id`를 적지 마라. 이유: 그 이름을 적는 곳은 등록표, `schemas` 파일, `models` 파일뿐이고(E6 "못 박을 것"), 구조 테스트가 주석까지 센다.
- 등록표에 Spotify가 아닌 서비스의 줄을 넣지 마라. `StreamingService`에 값을 더하지 마라. 이유: 이번에 붙이는 서비스는 Spotify 하나이고, 쓰이지 않는 줄은 검증되지 않은 채 남는다(ADR-075). 서비스가 늘어나는지는 테스트가 가짜 서비스로 확인한다.
- 등록표의 내용이나 그것에서 만든 값을 모듈을 불러올 때 다른 변수에 담아 두지 마라. `functools.cache`를 쓰지 마라. 이유: 테스트가 표의 변수를 바꿔 끼우며, 표에 줄을 더하면 코드를 고치지 않고 따라와야 한다.
- 서비스마다의 클래스나 전략 객체, 공통 상위 타입을 만들지 마라. 이유: 서비스마다 다른 것은 동작이 아니라 필드 이름과 ID의 형식이라는 데이터뿐이다(ADR-075).
- `read_refs`에서 값을 고쳐 받지 마라(공백을 떼기, 주소에서 ID를 잘라 내기). 이유: 받는 표기가 늘수록 무엇이 저장되는지를 올린 사람이 알기 어렵다(ADR-068).
- `app/core/streaming.py`에서 Spotify에 요청하거나 설정을 읽지 마라. 이유: 백엔드는 ID의 형식만 검사한다(ADR-068). Spotify 연결의 설정과 어댑터는 다른 Story의 일이다.
- 구조 테스트에서 `app/recommendation/`이나 `app/spotify/`가 없다고 단언하지 마라. 이유: 뒤의 step이 그 폴더를 만들며, 앞 step의 테스트를 고치지 않고 통과해야 한다.
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 testcase.md의 `ID1`(`0aB1cD2eF3gH4iJ5kL6mN7`)과 `ID2`(`7nM6lK5jI4hG3fE2dC1bA0`)만 쓴다. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 Spotify나 다른 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 사전을 통째로 견주던 것을 "키가 들어 있다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
