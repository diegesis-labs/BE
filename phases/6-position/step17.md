# Step 17: position-service-play

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(로그에 남기지 않는 것, SQL 문장의 수), S6.4 전체("못 박을 것"의 임베딩 모델, 지정 곡 후보, 임베딩 후보의 순서, `track`의 필드, 서명과 저장의 순서, 로그에 관한 항목)
- `docs/backlog/epic-6/testcase.md` — 문서의 머리("정상 상태"의 책과 음악과 유사도, `ID1`, `ID2`, "가짜 서비스", 가짜 `ObjectStorage`의 설명), S6.4의 머리말, TC-6.4.17 ~ TC-6.4.27, 그리고 TC-6.4.35의 로그에 관한 부분
- `docs/API.md` 4.7절 — `play` 응답의 예시, `track`의 필드 표, "설명"의 `selection_reason`, 임베딩 모델, `audio_url`에 관한 항목, "동작 순서"의 그림
- `docs/ADR.md` — **ADR-020**(후보 k개를 가까운 순서로 모두 응답), **ADR-064**(R2의 설정이 비어 있을 때), **ADR-069**(지정 곡 후보의 형식과 순서), **ADR-071**(선곡 기록에 남기는 것), **ADR-072**("결정"의 임베딩 모델, 서명과 기록의 순서), **ADR-075**(가운데의 코드는 쌍으로만 다룬다)
- `docs/DECISIONS.md` — **D-70**(묶음에 적힌 순서가 재생의 우선순위)
- `app/recommendation/service.py`, `tests/recommendation/test_service_keep.py` — **전체를 읽는다.** step 16이 만든 `PositionService`, 레코드, `play`의 자리, 그리고 그 테스트가 `service`와 가짜를 만드는 방법
- `app/recommendation/scene_choice.py` — step 15의 `choose_scene`
- `app/core/ports.py` — `SceneReader`(`get_scene_vector`), `VectorSearch`와 `SegmentMatch`, `RecommendationStore`, `DesignatedCandidate`, `EmbeddingCandidate`, `MentionedTrack`, `StreamingTrackRef`, `ObjectStorage`, `SignedUrl`, `ObjectStorageError`
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — step 11의 가짜 셋(`FakeSceneReader`, `FakeVectorSearch`, `FakeRecommendationStore`와 그 `models`, `issued`, `add_record`), "정상 상태"를 가짜에 담는 `normal_fakes`와 `NormalFakes`(`calls`, `model_ids`, `scene_ids`, `segment_ids`), `normal_state_books`, `normal_state_tracks`, 상수 `BOOK_A`, `BOOK_B`, `M4`, `READER_ID`, `OTHER_ID`
- `tests/support/music.py`, `tests/support/test_music.py` — `FakeObjectStorage`(`signed`, `error`, `calls`)
- `tests/support/streaming.py` — step 1의 `ID1`, `ID2`, `FAKE_SERVICE`, `add_fake_service`, `fake_ref`
- `app/admin/tracks_service.py`, `tests/admin/test_tracks_service.py` — `ObjectStorage.sign_get_url`을 부르고 그 예외를 그대로 올리는 `service`와, 주소를 로그에 남기지 않음을 보는 테스트의 본보기
- `tests/admin/test_service.py`의 `share_calls`와 `caplog`을 쓰는 테스트 — 가짜들의 호출 순서와 로그를 보는 본보기

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

위치 알림의 `service`에서 step 16이 비워 둔 `play`의 자리를 채운다. 임베딩 모델 찾기, 지정 곡 후보의 조립(순수 함수), 벡터 검색, 서명, 선곡 기록의 저장, 로그를 만든다. 검증의 순서, 장면 선택, `keep`의 판단은 step 16이 만든 그대로 둔다. 생성자와 레코드(`PositionNotice`, `Candidate`, `CandidateSegment`, `Keep`, `Play`)의 모양을 바꾸지 않는다.

**이 step은 TDD의 RED를 커밋으로 남긴다.** 순서는 다음과 같다.

1. 테스트를 먼저 쓴다. import가 되도록 `designated_tracks`는 시그니처만 있고 몸통이 `raise NotImplementedError`인 채로 둔다. `play`의 자리는 step 16의 것(`Play(candidates=())`) 그대로 둔다.
2. 테스트를 돌려 **기대한 이유로** 실패하는 것을 눈으로 확인한다(수집 오류가 아니라 단언의 실패나 `NotImplementedError`).
3. 그 상태를 `test(6-position): RED — 지정 곡 후보의 조립과 play`로 커밋한다. 이 커밋에는 구현이 없어야 한다.
4. 구현해서 초록으로 만든다.

### `app/recommendation/service.py`

지정 곡 후보가 될 곡을 고르는 순수 함수를 이 파일에 둔다.

```python
def designated_tracks(mentioned: Sequence[MentionedTrack]) -> tuple[MentionedTrack, ...]: ...
```

- 받은 언급된 곡 가운데 지정 곡 후보가 되는 곡을 **받은 순서 그대로** 돌려준다.
- **쌍이 하나라도 있는 곡만 후보가 된다.** `refs`가 빈 곡은 후보가 되지 않는다.
- **앞에 둔 후보와 쌍이 하나라도 겹치면 뺀다.** 곡의 쌍 가운데 하나라도, 이미 후보로 둔 곡들의 쌍 가운데 하나와 같으면(서비스와 곡 ID가 모두 같으면) 그 곡을 뺀다. 견주는 대상은 **후보로 둔** 곡의 쌍이다. 빠진 곡의 쌍은 뒤의 곡을 빼는 데 쓰지 않는다.
- 순수 함수다. 받은 값을 바꾸지 않고, 데이터베이스, 시각, 난수, 설정, 등록표를 쓰지 않는다. 서비스의 이름을 보지 않으며 쌍을 값으로만 견준다.

`play`의 자리의 순서(API.md 4.7절의 그림). 고른 장면은 step 16이 `choose_scene`으로 고른 장면이다.

1. **임베딩 모델.** 쓸 모델의 이름을 정하고(`default_embedding_model`), `store.find_embedding_model_id(이름)`으로 ID를 찾는다. `None`이면 예외를 올린다.
2. **지정 곡 후보.** `designated_tracks(고른 장면의 mentioned_tracks)`로 고른다.
3. **장면의 벡터.** `scenes.get_scene_vector(고른 장면의 id, 모델 ID)`를 부른다. `None`이면 벡터를 검색하지 않고 임베딩 후보는 0개다.
4. **벡터 검색.** 벡터가 있으면 `search.search_segments(벡터, 모델 ID, top_k)`를 부른다.
5. **서명.** 검색이 돌려준 구간마다, 돌려준 순서대로 `storage.sign_get_url(구간의 audio_key)`를 부른다.
6. **저장.** 후보가 하나 이상이면 `store.save_candidates(user_id=…, scene_id=고른 장면의 id, embedding_model_id=모델 ID, candidates=[…])`를 **한 번** 부르고, 돌려받은 선곡 ID를 같은 순서의 후보에 붙인다. 후보가 하나도 없으면 저장을 부르지 않는다.
7. **로그**를 남기고 `Play(candidates=…)`를 돌려준다.

못 박을 것:

- **임베딩 모델을 정하는 곳은 한 곳이다.** "이 요청에 어느 모델을 쓰는가"를 정하는 코드를 비공개 메서드 하나에 두고, 다른 곳에서 `default_embedding_model`을 읽지 않는다. 이유: 사용자의 선곡 설정이 생기면(Epic 8) 그곳만 바꾼다(ADR-072).
- **모델이 등록되어 있지 않으면 예외다.** `find_embedding_model_id`가 `None`을 돌려주면 이 파일에 선언한 예외(예: `class EmbeddingModelNotRegisteredError(Exception)`)를 올린다. `AppError`로 만들지 않는다. 이유: 처리되지 않은 예외는 공통 에러 처리가 스택과 함께 로그에 남기고 `500 INTERNAL_ERROR`로 응답하며, 운영의 설정이 틀린 것은 로그에 드러나야 한다. 예외의 문구에는 모델의 이름만 담는다. 고른 장면에 지정 곡 후보가 있어도 같다. 빈 후보 목록이나 지정 곡 후보만으로 조용히 응답하지 않으며, 저장하지 않는다. 모델을 찾는 일은 지정 곡 후보를 조립하기 전에 한다.
- **모델의 ID를 담아 두지 않는다.** `play`를 낼 때마다 저장소에서 찾는다. `service` 객체나 모듈의 변수에 모델의 목록이나 ID를 담지 않는다.
- **`keep`과 오류의 요청은 모델을 찾지 않는다.** 모델을 찾는 일은 `play`의 자리 안에서만 한다. 그래서 모델이 등록되지 않은 환경에서도 겹치는 장면이 없는 요청은 `Keep()`이다.
- **지정 곡 후보는 목록의 맨 앞이다.** 묶음에 적힌 순서(`mentioned_tracks`의 순서)대로 두고, 그 뒤에 임베딩 후보를 둔다(ADR-069, D-70).
- **지정 곡 후보는 k에 세지 않는다.** `search_segments`에는 지정 곡 후보의 수와 상관없이 언제나 생성자가 받은 `top_k`를 넘긴다.
- **임베딩 후보의 순서는 벡터 검색이 돌려준 순서 그대로다.** 섞거나 다시 정렬하지 않는다. 한 곡의 여러 구간을 하나로 줄이지 않는다(ADR-020, `docs/ARCHITECTURE.md` 4절).
- **후보의 값.**
  - 임베딩 후보: `selection_reason`은 `"embedding"`, `track_id`·`title`·`artist`·`duration_ms`·`license`·`attribution`은 검색이 돌려준 그 구간의 곡의 값, `segment`는 그 구간의 `start_ms`와 `end_ms`, `refs`는 빈 튜플이다.
  - 지정 곡 후보: `selection_reason`은 `"designated"`, `title`과 `artist`는 묶음에 적힌 값(`artist`는 없으면 `None`), `refs`는 그 곡의 쌍 전부(받은 순서)이고, `track_id`·`audio_url`·`audio_url_expires_at`·`duration_ms`·`segment`·`license`·`attribution`은 `None`이다.
  - `liked`는 모든 후보에서 `False`다(ADR-072).
- **서명은 후보마다 한다.** 한 곡의 두 구간이 후보에 함께 있으면 `sign_get_url`을 그 키로 두 번 부르고, 받은 두 주소를 그 순서의 후보에 하나씩 담는다. 한 번 서명한 주소를 여러 후보에 함께 쓰지 않는다. 주소를 `service`에 담아 두었다가 다음 요청에 다시 쓰지 않는다.
- **`audio_url`은 `ObjectStorage`가 준 값을 글자 하나도 고치지 않고 담는다.** `audio_url_expires_at`은 `SignedUrl.expires_at` 그대로다. 만료 시각을 `service`가 계산하지 않는다.
- **`sign_get_url`은 동기 함수이고 네트워크에 요청하지 않으므로 그대로 부른다.** 스레드로 넘기지 않는다.
- **서명을 저장보다 먼저 한다.** 모든 구간의 서명이 끝난 뒤에 `save_candidates`를 부른다. `ObjectStorage`가 던진 예외(`ObjectStorageError`)와 저장소가 던진 예외는 잡지 않고 그대로 올린다. 서명에 실패한 후보만 빼고 응답하지 않는다(ADR-072).
- **지정 곡 후보만 있는 장면은 서명하지 않는다.** 장면에 그 모델의 벡터가 없으면 `search`와 `storage`를 부르지 않는다. 그래서 R2의 설정이 비어 있어도 지정 곡 후보만의 `play`는 성공한다(ADR-064).
- **저장에 넘기는 것.** `candidates`는 응답에 담는 순서와 같고, 지정 곡은 `DesignatedCandidate(refs=그 곡의 쌍 전부)`, 임베딩은 `EmbeddingCandidate(track_id, segment_id, similarity)`다. `similarity`는 검색이 돌려준 값 그대로다. 지정 곡의 후보도 같은 호출에 함께 넘기므로, 지정 곡의 기록에도 모델이 남는다(ADR-071). `candidate_list_id`와 `rank_idx`는 저장소가 만든다.
- **선곡 ID는 저장이 돌려준 순서대로 후보에 붙인다.** 돌려받은 ID의 수가 후보의 수와 다르면 조용히 잘라 맞추지 않는다(`zip(..., strict=True)`).
- **후보가 하나도 없으면 `Play(candidates=())`를 돌려주고 저장하지 않는다.** `Keep()`으로 바꾸지 않는다.
- **포트의 기능마다 한 요청에 한 번까지만 부른다**(`sign_get_url`만 구간의 수만큼이다). 이유: 위치 알림이 보내는 SQL 문장은 `play`이면 여섯 개 이하이고, 그 수가 장면과 구간의 수, k와 상관없이 같아야 한다(E6 "못 박을 것").
- **로그.** 위치 알림이 `Keep`이나 `Play`로 끝나면 `logging`으로 한 줄을 남긴다.
  - `play`의 로그에는 책 ID, 사용자 ID, 고른 장면의 ID, 응답의 종류(`play`), 뽑힌 이유별 후보의 수(지정 곡의 수와 임베딩의 수), 임베딩 모델의 이름을 담는다.
  - `keep`의 로그에는 책 ID, 사용자 ID, 응답의 종류(`keep`), 고른 장면의 ID를 담는다. 겹치는 장면이 없었으면 장면이 없었다는 것이 드러나게 적는다. `keep`은 모델을 정하지 않으므로 모델의 이름을 담지 않는다.
  - **곡의 제목과 아티스트, 서명된 주소(전체든 쿼리든), 음원의 키, 지정 곡의 곡 ID를 로그에 남기지 않는다.** 예외의 문구에도 넣지 않는다. 남기는 것은 ID, 수, 결과의 종류, 모델의 이름이다.
- **의존 방향과 이름.** 이 파일이 import하는 것은 표준 라이브러리, `app.core`, 같은 폴더의 `app.recommendation.scene_choice`뿐이다. 이 파일의 코드, 주석, 독스트링, 로그의 문구에 `spotify`라는 글자를 적지 않는다(대소문자를 가리지 않는다). 등록표(`app/core/streaming.py`)를 쓰지 않는다. 쌍을 응답의 필드와 선곡 기록의 열로 옮기는 일은 응답 형식과 저장소가 등록표로 한다(ADR-075).
- **사용자가 Spotify를 연결했는지를 보지 않는다.** 지정 곡 후보는 모든 사용자에게 똑같이 낸다(ADR-069).

### 테스트 — `tests/recommendation/test_service_play.py` (새 파일)

`unit` 테스트다. step 16의 테스트와 같은 방법으로 `normal_fakes()`의 가짜 셋과 `FakeObjectStorage`를 끼운다. `default_embedding_model`은 `m4`, `top_k`는 따로 적지 않으면 `10`이다.

- **이름.** 책 ID는 `tests/support/recommendation.py`의 `BOOK_A`(`book-a`), `BOOK_B`(`book-b`)를 쓴다. testcase.md와 아래 케이스의 `book_a`, `book_b`는 책을 부르는 이름이고, `books.id`는 밑줄을 받지 않는다. 사용자는 `READER_ID`, `OTHER_ID`, 장면과 구간과 모델의 ID는 `NormalFakes`의 `scene_ids`, `segment_ids`, `model_ids`에서 꺼낸다. 케이스가 "정상 상태"의 한 곳을 바꾸면 `normal_state_books()`의 책을 `dataclasses.replace`로 바꿔 `normal_fakes(books=…)`에 넘긴다. 이미 있는 선곡 기록(`other`가 받은 것, 옛 버전의 장면 `old`에서 받은 것)은 `store.add_record(user_id=…, scene_id=…)`로 심는다. 이 값과 도우미를 테스트 파일에서 다시 만들지 않는다.
- **가짜 `ObjectStorage`.** `tests/support/music.py`의 `FakeObjectStorage`는 부를 때마다 키와 순번이 든 서로 다른 주소와 고정한 만료 시각(`FAKE_SIGNED_EXPIRES_AT`)을 돌려주고 `calls`에 호출을 남긴다. 이것을 그대로 쓴다. testcase.md의 머리가 적은 주소의 모양(`https://signed.example/<키>?sig=<순번>`)은 "키와 순번이 든 주소"의 예이며, 이 가짜의 주소도 같은 구실을 한다. 주소를 글자 그대로 정해 주고 싶으면 `signed=[...]`를 쓴다.
- **둘째 호출에서 실패하는 가짜**(TC-6.4.25). `FakeObjectStorage`의 `error`는 모든 호출에서 던진다. "n번째 `sign_get_url`에서만 `ObjectStorageError`를 던지는" 선택 인자를 `FakeObjectStorage`에 더하고(기본값은 지금의 동작을 바꾸지 않는다), 그 약속의 테스트를 `tests/support/test_music.py`에 더한다. 실패한 호출도 `calls`에 남는다.
- **호출의 순서.** 서명과 저장의 앞뒤는 네 가짜가 한 목록에 남긴 호출로 본다. step 11의 세 가짜는 생성자의 `calls`로 받은 목록에 호출을 남기며, `normal_fakes()`가 돌려준 `NormalFakes.calls`가 세 가짜가 함께 쓰는 그 목록이다. `FakeObjectStorage`는 자기 `calls`에만 남기므로, 호출을 남길 목록을 받는 선택 인자(`calls=`. 세 가짜와 같은 방식이고, 넘기지 않으면 지금처럼 새 목록이다)를 `FakeObjectStorage`에 더해 `NormalFakes.calls`를 넘긴다. 그 약속의 테스트를 `tests/support/test_music.py`에 더한다. 있는 테스트와 단언은 고치지 않는다.
- **가짜 서비스의 쌍.** `tests/support/streaming.py`의 `fake_ref(track_id)`로만 만든다(예: `fake_ref("f123")`). `StreamingTrackRef.service`의 타입이 `Literal`이라 필요한 `cast`는 그 함수 한 곳에 있다. 테스트 파일에 `cast`를 두거나 `StreamingTrackRef("fake", …)`를 직접 적지 않는다. 등록표에 가짜 서비스의 줄을 더할 때에는 같은 파일의 `add_fake_service(monkeypatch)`를 쓰고, 그 줄을 테스트 파일에 다시 선언하지 않는다.
- **후보는 통째로 견준다.** 기대하는 `Candidate`를 testcase.md의 "정상 상태"의 값으로 직접 적어 `==`로 견준다. `len`이나 일부 필드만 보지 않는다. 선곡 ID는 가짜 저장소가 돌려준 값이다.

옮기는 케이스:

- **`designated_tracks`(순수 함수)**
  - 쌍이 있는 곡, 쌍이 없는 곡, 쌍이 있는 곡의 순서 → 쌍이 있는 두 곡이 그 순서로 나온다.
  - 빈 목록과, 쌍이 없는 곡만 든 목록 → 빈 튜플이다.
  - TC-6.4.22의 넷: (`Song A`, `ID1`), (`Song A live`, `ID1`), (`Song C`, `ID2`), (`Song A again`, `ID1`) → `Song A`, `Song C`.
  - TC-6.4.27의 넷: (`Song F`, 쌍 `fake_ref("f123")`), (`Song G`, 쌍 `fake_ref("f123")`), (`Song H`, 쌍 `fake_ref("f456")`과 `StreamingTrackRef("spotify", ID1)`), (`Song I`, 쌍 `StreamingTrackRef("spotify", ID1)`) → `Song F`, `Song H`.
  - 곡 ID의 글자가 같아도 서비스가 다르면 다른 쌍이다. `StreamingTrackRef("spotify", ID1)`을 가진 곡과 `fake_ref(ID1)`을 가진 곡을 넘기면 둘 다 후보다. 쌍의 레코드와 `designated_tracks`는 곡 ID의 형식을 검사하지 않으므로, 가짜 서비스의 쌍에 `ID1`을 넣어도 된다.
  - 빠진 곡의 쌍은 뒤의 곡을 빼지 않는다: (`P`, 쌍 x), (`Q`, 쌍 x와 y), (`R`, 쌍 y) → `P`, `R`. `Q`는 x가 `P`와 겹쳐 빠지고, `R`의 y는 후보로 둔 곡의 쌍이 아니므로 남는다.
  - 받은 목록과 곡을 바꾸지 않는다. 돌려준 곡은 받은 객체 그대로다.
- **TC-6.4.19**: 범위 (10, 20)으로 `s1`의 후보를 받는다.
  - `candidates`는 순서대로 `a1`, `a2`, `b1`의 후보 셋이고 모두 `selection_reason`이 `"embedding"`이다.
  - `track_id`는 `track_a`, `track_a`, `track_b`이고, `segment`는 (0, 40000), (40000, 95000), (10000, 70000)이며, `title`·`artist`·`duration_ms`·`license`·`attribution`이 "정상 상태"의 그 곡의 값이다. 세 후보 모두 `refs`가 빈 튜플이고 `liked`가 `False`다.
  - `FakeObjectStorage`는 `audio/track_a.mp3`로 두 번, `audio/track_b.mp3`로 한 번, 이 순서로 불렸다. 가짜가 돌려준 세 주소가 그 순서의 후보의 `audio_url`에 글자 하나까지 그대로 담겨 있고 서로 다르다. `audio_url_expires_at`은 가짜가 준 값이다.
  - `FakeVectorSearch`가 받은 벡터는 `s1`의 벡터 `[1, 0, 0, 0]`이고 모델은 `m4`의 ID이며 k는 `10`이다. `FakeSceneReader`의 `get_scene_vector`가 받은 장면은 `s1`이고 모델은 `m4`의 ID다.
- **TC-6.4.20**: 범위 (30, 40)으로 `s2`의 후보를 받는다.
  - `candidates`는 순서대로 `Song A`(지정 곡), `Song C`(지정 곡), `b1`, `a2`, `a1`이다. `Song B`는 후보가 아니다.
  - 지정 곡 후보는 `title`과 `artist`가 묶음의 값이고 `refs`가 `((spotify, ID1),)`과 `((spotify, ID2),)`이며, `track_id`·`audio_url`·`audio_url_expires_at`·`duration_ms`·`segment`·`license`·`attribution`이 `None`이고 `liked`가 `False`다.
  - `book_b`의 범위 (0, 10)으로 `t1`을 받되 `Song D`의 아티스트를 없앤 장면으로 받으면 그 후보의 `artist`가 `None`이다.
- **TC-6.4.21**: `top_k`를 `2`로 두고 범위 (30, 40) → 후보는 지정 곡 둘과 임베딩 둘(`b1`, `a2`)로 넷이고, `FakeVectorSearch`가 받은 k는 `2`다. `top_k`를 `1`로 두면 지정 곡 둘과 `b1`로 셋이고 받은 k는 `1`이다.
- **TC-6.4.22**: `s2`의 언급된 곡을 위의 넷으로 바꾸고 범위 (30, 40) → 지정 곡 후보는 `Song A`와 `Song C` 둘이고 이 순서다. 저장에 넘긴 지정 곡 후보도 둘이다.
- **TC-6.4.23**: `book_b`의 범위 (0, 10)으로 `t1` → `Play`이고 후보가 `Song D`의 지정 곡 하나이며, 저장에 넘긴 후보도 하나다. 범위 (20, 30)으로 `t2` → `Play(candidates=())`와 같고 저장이 불리지 않았다. 두 경우 모두 `FakeVectorSearch`와 `FakeObjectStorage`가 한 번도 불리지 않았다. `get_scene_vector`는 불렸고 `None`을 받았다(`book_b`의 장면에는 `m4`의 벡터가 없다).
- **TC-6.4.24**: `default_embedding_model`을 등록되지 않은 `none-model`로 두고 범위 (10, 20)과 `book_b`의 범위 (0, 10) → 이 파일의 예외가 올라가고(`AppError`가 아니다), `save_candidates`, `search_segments`, `sign_get_url`이 불리지 않았다. 범위 (50, 59) → `Keep()`이고 `find_embedding_model_id`가 불리지 않았다. 같은 `service` 객체로 `m4`가 등록된 상태에서 `play`를 한 번 받은 뒤, 가짜 저장소의 `models`에서 `m4`를 빼고 다시 부르면 예외가 올라간다.
- **TC-6.4.25**: `FakeObjectStorage`가 둘째 `sign_get_url`에서 `ObjectStorageError`를 던지게 하고 범위 (10, 20) → 그 예외가 그대로 올라가고 `save_candidates`가 한 번도 불리지 않았다. 정상인 가짜로 받을 때에는 한 목록에 남긴 호출에서 `sign_get_url` 셋이 모두 `save_candidates`보다 앞에 있다.
- **TC-6.4.26**: 범위 (30, 40)으로 받을 때 `save_candidates`는 한 번 불렸고, 받은 `user_id`는 `reader`, `scene_id`는 `s2`, `embedding_model_id`는 `m4`의 ID다. 받은 후보는 다섯이고 응답의 순서와 같다. 지정 곡은 `DesignatedCandidate(refs=…)`이고, 임베딩은 `EmbeddingCandidate`이며 곡과 구간과 유사도가 (`track_b`, `b1`, `1.0`), (`track_a`, `a2`, `0.8`), (`track_a`, `a1`, `0.0`)이다. 응답의 `recommendation_id` 다섯은 가짜가 돌려준 ID와 순서대로 같다.
- **TC-6.4.27**: `add_fake_service(monkeypatch)`로 등록표에 가짜 서비스의 줄을 더하고, `s1`의 언급된 곡을 위의 `Song F`~`Song I`로 바꿔 범위 (10, 20)으로 받는다 → 지정 곡 후보는 `Song F`와 `Song H` 둘이고(그 뒤에 임베딩 후보 셋이 온다), 응답의 후보와 저장에 넘긴 지정 곡 후보의 `refs`가 `(fake_ref("f123"),)`과 `(fake_ref("f456"), StreamingTrackRef("spotify", ID1))` 그대로다. 표에 줄을 더하지 않은 채로 같은 요청을 받아도 결과가 같다(`service`는 등록표를 읽지 않는다). 그리고 `app/recommendation/service.py`와 `app/recommendation/scene_choice.py`의 **내용에 `spotify`라는 글자가 없고**(소문자로 바꿔 찾는다), `scene_choice.py`가 import하는 것은 표준 라이브러리와 `app.core`뿐이며, `service.py`가 import하는 것은 표준 라이브러리, `app.core`, `app.recommendation.scene_choice`뿐이다. `service.py`가 `sqlalchemy`, `fastapi`, `app.books`, `app.music`, `app.adapters`, `app.spotify`, `app.recommendation.repository`, `app.recommendation.models`, `app.core.streaming`을 import하지 않음을 따로 단언한다.
- **TC-6.4.17의 남은 단언**: 범위 (10, 20)을 `None`으로 두 번 → 두 번 모두 `save_candidates`가 불렸고, 두 응답의 선곡 ID에 겹치는 값이 없다.
- **TC-6.4.18의 남은 단언**: 범위 (10, 20)의 네 경우(`s2`에서 받은 ID, 없는 UUID, `other`의 ID, 옛 장면 `old`의 ID)의 후보가 선곡 ID를 빼면 모두 같고, TC-6.4.19의 셋이다. 범위 (20, 32)에 `reader`가 `s1`에서 받은 ID를 넘기면 후보가 `s2`의 다섯(TC-6.4.20)이다.
- **로그**(`caplog`. TC-6.4.35 가운데 `service`가 맡는 부분): 범위 (30, 40)의 `play`와 범위 (50, 59)의 `keep`, 같은 장면의 `keep`을 받은 뒤 이 모듈의 로그를 본다. `play`의 로그에 `s2`의 장면 ID, `play`, 지정 곡의 수 `2`와 임베딩의 수 `3`, `m4`가 있다. `keep`의 로그에 `keep`이 있고, 같은 장면의 `keep`에는 `s2`의 장면 ID가 있다. 어느 로그에도 곡의 제목(`Song A`, `Quiet Streets`, `Moonlight Sonata`), 가짜가 돌려준 주소, 주소의 쿼리(`?` 뒤의 글자), 음원의 키(`audio/track_a.mp3`), `ID1`과 `ID2`가 없다. 서명이 실패한 요청에서 올라간 예외의 문구에도 주소가 없다.

**step 16의 테스트(`tests/recommendation/test_service_keep.py`)를 다루는 방법:**

- `keep`과 오류를 단언한 테스트는 **고치지 않는다.** 이 step의 구현 뒤에 그 테스트가 빨개지면 구현이 틀린 것이다(예: `keep`을 판단하기 전에 모델을 찾았다).
- 그 파일에 `play`인 결과가 빈 후보라고 단언한 곳(`== Play(candidates=())`, `candidates == ()`), 또는 `play`인 요청에서 `search`나 `storage`나 `save_candidates`가 불리지 않았다고 단언한 곳이 남아 있으면, 그 단언만 `isinstance(result, Play)`로 고치거나 그 요청의 실제 후보(TC-6.4.19, TC-6.4.20의 기대)로 고친다. 무엇을 고쳤는지 `summary`에 적는다.
- TC-6.4.17과 TC-6.4.18의 남은 단언은 이 step의 파일에 새 테스트로 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/recommendation/ tests/support/test_music.py tests/support/test_recommendation.py -v
git log --oneline | grep "test(6-position): RED — 지정 곡 후보의 조립과 play"
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 임베딩 후보를 섞거나 유사도가 아닌 다른 기준으로 다시 정렬해도 초록이면 TC-6.4.19가 틀렸다(순서를 통째로 견준다).
- 한 곡의 두 구간(`a1`, `a2`)을 하나로 줄여도 초록이면 TC-6.4.19가 틀렸다.
- 곡마다 한 번만 서명해 `a1`과 `a2`에 같은 주소를 담아도 초록이면 TC-6.4.19가 틀렸다(서명 호출이 셋이고 세 주소가 서로 다르다).
- 주소를 고쳐서(쿼리를 떼거나 호스트를 바꿔) 담아도, 만료 시각을 `service`가 따로 계산해도 초록이면 TC-6.4.19가 틀렸다.
- 벡터 검색에 다른 장면의 벡터나 다른 모델을 넘겨도 초록이면 TC-6.4.19가 틀렸다(가짜가 받은 인자를 견준다).
- 지정 곡 후보를 임베딩 후보의 뒤에 두어도, 쌍이 없는 `Song B`를 후보로 만들어도, 묶음의 순서를 바꿔 `Song C`를 앞에 두어도 초록이면 TC-6.4.20이 틀렸다.
- 지정 곡 후보에 구간이나 음원 주소를 채워도, 지정 곡 후보의 수만큼 서명해도 초록이면 TC-6.4.20이 틀렸다(서명 호출은 임베딩 후보의 수와 같다).
- 묶음에 아티스트가 없는 곡의 `artist`를 빈 문자열로 채워도 초록이면 TC-6.4.20이 틀렸다.
- 지정 곡을 k에 세어 `search_segments`에 `top_k − 지정 곡의 수`를 넘기거나, 받은 임베딩 후보를 그만큼 잘라도 초록이면 TC-6.4.21이 틀렸다(k가 `2`일 때 후보 넷, `1`일 때 셋).
- 같은 쌍의 곡을 두 번 내도, 앞의 것이 아니라 뒤의 것을 남겨도 초록이면 TC-6.4.22가 틀렸다(`Song A`가 남고 `Song A live`와 `Song A again`이 빠진다).
- 곡의 첫 쌍만 견주어 `Song I`를 남겨도(`Song H`의 둘째 쌍과 겹친다), 빠진 곡의 쌍까지 기억해 `R`을 빼도 초록이면 `designated_tracks`의 테스트가 틀렸다.
- 서비스의 이름이 `spotify`인 쌍이 있는 곡만 후보로 만들어 `Song F`를 빼도 초록이면 TC-6.4.27이 틀렸다.
- 저장에 넘기는 지정 곡 후보의 쌍을 첫 쌍 하나로 줄여도 초록이면 TC-6.4.27이 틀렸다(`Song H`의 쌍 둘이 그대로다).
- 벡터가 없는 장면에서 예외를 올리거나 `Keep()`을 내도, 벡터가 없는데 `search_segments`를 불러도 초록이면 TC-6.4.23이 틀렸다.
- 후보가 하나도 없는데 `save_candidates`를 빈 목록으로 불러도 초록이면 TC-6.4.23이 틀렸다.
- 모델이 등록되지 않았을 때 빈 후보 목록을 내거나 지정 곡 후보만 내도 초록이면 TC-6.4.24가 틀렸다(`book_b`의 `t1`은 지정 곡 후보가 있지만 예외다).
- 모델의 ID를 `service` 객체에 담아 두어도 초록이면 TC-6.4.24가 틀렸다(같은 객체로 두 번 부르는 사이에 모델을 없앤다).
- `keep`을 판단하기 전에 모델을 찾아, 모델이 없는 환경에서 장면이 없는 요청까지 예외가 되어도 초록이면 TC-6.4.24가 틀렸다.
- 서명하기 전에 저장해도, 서명에 실패한 후보만 빼고 나머지를 저장하고 응답해도 초록이면 TC-6.4.25가 틀렸다.
- `ObjectStorageError`를 잡아 다른 예외나 빈 후보로 바꿔도 초록이면 TC-6.4.25가 틀렸다.
- 저장에 넘긴 순서와 응답의 순서가 달라도, 선곡 ID를 순서와 다르게 붙여도 초록이면 TC-6.4.26이 틀렸다(가짜가 돌려준 ID와 응답의 ID를 자리마다 견준다).
- 지정 곡 후보와 임베딩 후보를 두 번의 호출로 나눠 저장하거나, 지정 곡 후보를 저장에서 빼도 초록이면 TC-6.4.26이 틀렸다(호출이 한 번이고 후보가 다섯이다).
- 유사도를 `1 − 값`으로 다시 계산하거나 반올림해 넘겨도 초록이면 TC-6.4.26이 틀렸다.
- `service.py`가 `app.spotify`나 `app.recommendation.repository`, `app.core.streaming`을 import해도, 파일의 주석에 `Spotify`라고 적어도 초록이면 TC-6.4.27이 틀렸다.
- `None`으로 두 번 부를 때 둘째에 저장을 건너뛰거나 첫째의 선곡 ID를 다시 내도 초록이면 TC-6.4.17이 틀렸다.
- 로그에 곡의 제목이나 서명된 주소를 남겨도 초록이면 로그의 테스트가 틀렸다. 거꾸로 장면의 ID, 응답의 종류, 후보의 수, 모델의 이름 가운데 하나를 빼도 초록이면 틀렸다.
- step 16의 `keep`과 오류의 테스트를 고쳐서 초록으로 만들었다면 이 step은 끝난 것이 아니다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. RED 커밋이 로그에 있는지 확인한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`designated_tracks`의 시그니처, 모델이 없을 때 올리는 예외의 이름, 모델을 정하는 메서드의 이름, 로그를 남기는 logger의 이름과 담는 값, `FakeObjectStorage`에 더한 인자의 이름, `test_service_keep.py`에서 고친 단언이 있으면 그 내용, 다음 step이 가져다 쓸 테스트 도우미의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `PositionService`의 생성자, `notify`의 시그니처, 레코드의 필드를 바꾸지 마라. 이유: step 16이 정한 모양이며, 다음 step의 경로가 그대로 쓴다.
- step 16이 만든 검증의 순서, 장면 선택, `keep`의 판단을 바꾸지 마라. `test_service_keep.py`의 `keep`과 오류의 단언을 고치지 마라. 이유: 그 테스트가 이 step의 틀린 구현을 걸러 내는 장치다.
- 경로(`app/recommendation/router.py`), 응답 형식(`schemas.py`), `app/main.py`를 이 step에서 만들거나 고치지 마라. 이유: 다음 step의 일이다.
- `service`에서 `sqlalchemy`, `fastapi`, `app.books`, `app.music`, `app.adapters`, `app.spotify`, `app.recommendation.repository`, `app.core.streaming`을 import하지 마라. 이유: `service`는 포트와 쌍에만 기댄다(ADR-070, ADR-075).
- 이 파일에 `spotify`라는 글자를 적지 마라(주석, 독스트링, 로그의 문구도 같다). 쌍의 서비스 이름으로 갈라 처리하지 마라. 이유: 서비스를 더할 때 이 파일을 고치지 않아야 한다(ADR-075).
- 사용자가 Spotify를 연결했는지, 그 곡을 재생할 수 있는지를 보고 지정 곡 후보를 가르지 마라. 이유: 지정 곡 후보는 모든 사용자에게 똑같이 낸다(ADR-069).
- 후보를 무작위로 섞거나 하나만 골라 응답하지 마라. 이유: 무엇을 틀지는 프론트엔드가 정한다(ADR-020).
- 한 곡의 여러 구간을 하나로 줄이거나, 앞에 나온 곡을 빼지 마라. 이유: 후보의 단위는 구간이다(`docs/ARCHITECTURE.md` 4절).
- 서명된 주소를 `service`나 모듈의 변수에 담아 두었다가 다시 쓰지 마라. 이유: 주소는 요청할 때마다 새로 서명한다.
- 서명된 주소(쿼리 포함), 음원의 키, 곡의 제목, 지정 곡의 곡 ID를 로그와 예외의 문구에 남기지 마라. 이유: 로그를 볼 수 있는 사람이 음원을 받을 수 있게 되면 안 된다(E6 "못 박을 것").
- 모델이 등록되지 않은 것을 `AppError`나 `404`, 빈 후보 목록으로 바꾸지 마라. 이유: 운영의 설정이 틀린 것이며 `500`으로 드러나야 한다(ADR-072).
- `sign_get_url`을 `asyncio.to_thread`로 넘기거나 `find_missing_keys`를 부르지 마라. 이유: 서명은 계산만으로 끝나고, 위치 알림은 음원이 저장소에 있는지를 확인하지 않는다.
- 읽은 위치(`reading_progress`)를 읽거나 쓰는 포트를 이 `service`에 더하지 마라. 이유: 위치 알림은 읽은 위치를 저장하지 않는다(ADR-072).
- Spotify 트랙 ID를 지어내지 마라. 테스트의 값은 `tests/support/streaming.py`의 `ID1`과 `ID2`만 쓰고, 그 값과 가짜 서비스의 줄, 가짜 서비스의 쌍을 만드는 `cast`를 테스트 파일에 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68). 같은 값을 여러 곳에 적으면 한쪽만 바뀐다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 후보를 통째로 견주던 것을 후보의 수만 보는 것으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
