# Step 12: scene-reader-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.3의 T6.3.2와 "못 박을 것", S6.1의 "못 박을 것" 가운데 저장된 언급 곡을 읽는 항목(서비스의 키가 없는 항목은 쌍이 없는 곡이다)
- `docs/backlog/epic-6/testcase.md` — 문서 머리("정상 상태", `ID1`, `ID2`, 문장의 수를 세는 방법), TC-6.3.2 ~ TC-6.3.6, TC-6.1.8(이 Epic 전에 적재된 장면을 `SceneReader`로 읽는 쪽)
- `docs/API.md` 4.7절 — `POST …/position`의 동작 순서(책과 챕터, 범위, 겹치는 장면을 읽는 자리)
- `docs/ADR.md` — **ADR-054**(없는 대상과 담을 수 없는 값), **ADR-070**(`SceneReader`를 책 저장소가 구현한다), **ADR-072**(장면은 최신 버전에서만 찾는다), **ADR-047**(`scenes`의 인덱스)
- `app/core/ports.py` — step 11이 선언한 `SceneReader`, `ChapterScenes`, `SceneSpan`과 독스트링의 약속
- `app/books/repository.py` — `get_chapter`(최신 버전의 챕터를 찾는 조건), `inspect_chapter`(장면과 언급된 곡을 읽는 방식), step 3이 만든 모듈 수준 함수 `_mentioned_tracks_from_json`(저장된 JSON의 목록을 언급된 곡의 튜플로 되돌린다), `_SCENE_SPANS_CHAPTER`, 담을 수 없는 값을 가리는 `_storable_text`와 `_storable_integer`, step 7이 더한 `save_position`과 `get_position`
- `tests/books/test_repository_refs.py` — step 3이 만든 테스트. TC-6.1.8의 관리자용 읽기 포트 쪽(SQL로 `mentioned_tracks`를 옛 항목으로 바꾸고 읽는 방식)과, step 3이 `tests/books/test_repository.py`에서 고친 기대값(저장된 항목의 키)
- `app/books/models.py` — `chapters`, `scenes`, `scene_embeddings`
- `tests/books/test_repository_reader.py`, `tests/books/test_repository_inspector.py` — 책 저장소의 읽기를 실제 데이터베이스로 테스트하는 방식(한 세션으로 이어 부르기, 문장을 보내지 않았는지 보기)
- `tests/support/books.py`(`save_and_commit`, `store_book`, `sized_book`), `tests/support/statements.py`(`recorded_statements`, `recorded_commits`, `locks_rows`), `tests/support/embedding_models.py`, `tests/conftest.py`(`clean_db`가 `embedding_models`를 마이그레이션 직후로 되돌린다)
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — step 11이 만든 상수, `normal_state_books()`, 가짜
- `tests/support/streaming.py` — step 1이 만든 `ID1`, `ID2`. 테스트는 이 값을 다시 선언하지 않고 가져다 쓴다(`tests/support/recommendation.py`가 같은 이름을 import해 두었다)
- `tests/core/test_ports.py` — 저장소가 포트를 만족하는지 확인하는 방식

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`BooksRepository`에 `SceneReader` 포트의 두 기능을 구현하고, 통합 테스트가 "정상 상태"의 책을 실제 데이터베이스에 만드는 도우미를 만든다. 앞 Epic이 만든 저장, 독자용 읽기, 관리자용 읽기와 step 7의 읽은 위치는 건드리지 않고 읽기 기능을 더하기만 한다.

### `app/books/repository.py`

```python
async def find_scenes(
    self, book_id: str, chapter_no: int, first_sentence_idx: int, last_sentence_idx: int
) -> ChapterScenes | None
async def get_scene_vector(self, scene_id: UUID, embedding_model_id: int) -> Sequence[float] | None
```

못 박을 것:

- **`find_scenes`는 SQL 한 문장이다.** 챕터의 문장 범위와 겹치는 장면을 한 문장으로 읽는다. 챕터를 찾는 문장과 장면을 찾는 문장을 따로 보내지 않고, 장면마다 문장을 보내지 않는다. 예를 들어 챕터의 행에 겹치는 장면을 바깥 조인하면, 장면이 없는 챕터도 행 하나로 나온다. 이유: 위치 알림은 쪽을 넘길 때마다 오는 요청이고, `keep`이면 관문 뒤에 두 문장 이하로 끝나야 한다.
- **최신 버전만.** 책의 `is_current`인 버전의 챕터와 장면만 읽는다. 옛 버전의 챕터 범위, 옛 버전의 장면, 다른 책의 장면이 섞이지 않는다(ADR-072).
- **없는 대상은 `None`.** 책이 없거나 최신 버전에 그 번호의 챕터가 없으면 예외가 아니라 `None`이다. `0`, 음수, 마지막 번호보다 큰 번호가 모두 그렇다. 챕터를 찾는 규칙은 `get_chapter`와 같다.
- **겹침의 조건.** 장면의 `start_sentence_idx`가 받은 `last_sentence_idx` 이하이고, 장면의 `end_sentence_idx`가 받은 `first_sentence_idx` 이상이다. 양 끝의 문장도 범위에 든다. 한 문장만 겹쳐도 겹치고, 맞닿기만 한 장면은 겹치지 않는다.
- **범위를 검사하지 않는다.** 받은 범위가 그 챕터 안에 있는지, 순서가 뒤바뀌었는지를 보지 않고, 장면을 챕터의 범위로 다시 자르지 않는다. 그것은 돌려받은 챕터의 범위로 `service`가 가린다.
- **순서.** `scenes`는 `start_sentence_idx`의 오름차순이고, 같으면 장면 ID(`scenes.id`)의 순서다. 겹치는 장면이 없으면 빈 튜플이다. 장면이 없다고 `None`을 돌려주지 않는다.
- **장면의 값.** `SceneSpan.id`는 `scenes.id`(UUID)이고, 범위는 저장된 값 그대로다. `mentioned_tracks`는 저장된 순서 그대로, 쌍(`refs`)과 함께 돌려준다. 저장된 JSON의 목록은 step 3이 이 파일에 만든 모듈 수준 함수 `_mentioned_tracks_from_json(items: Sequence[Mapping[str, Any]]) -> tuple[MentionedTrack, ...]`로 되돌린다. `inspect_chapter`가 쓰는 바로 그 함수이며, **같은 변환을 한 번 더 만들지 않는다.** 이유: 두 읽기가 같은 장면에서 다른 곡을 돌려주면 관리자가 본 것과 독자가 받는 후보가 어긋난다. 그 함수가 없거나 시그니처가 다르면 새로 만들지 말고 `blocked`로 적고 멈춘다. 서비스의 키가 없는 항목(이 Epic 전에 적재된 장면)은 쌍이 없는 곡이며 오류가 아니다. `artist` 키가 없는 항목은 `artist`가 `None`이다. 이 파일에 서비스의 필드 이름을 적지 않는다.
- **담을 수 없는 값.** U+0000이나 짝이 없는 서로게이트가 든 책 ID, 32비트 정수를 넘는 챕터 번호(음수 쪽도)는 문장을 보내지 않고 `None`이다. 32비트나 64비트 정수를 넘는 `first_sentence_idx`, `last_sentence_idx`는 데이터베이스의 오류 없이 **챕터의 범위를 돌려준다.** 그때의 `scenes`의 내용은 정하지 않는다(`service`가 범위 위반으로 끝낸다). 값을 보내기 전에 가린다. 방법은 맡긴다(예: 32비트 정수의 범위로 좁혀서 견준다). 데이터베이스의 오류를 `try`/`except`로 잡아 바꾸지 않는다. `integer` 열과 견줄 값이 32비트를 넘으면 asyncpg가 그 값을 보내지 못하고 오류를 낸다.
- **`get_scene_vector`도 SQL 한 문장이다.** `scene_embeddings`에서 그 장면과 그 모델의 행을 찾아 벡터를 돌려주고, 없으면 `None`이다. 없는 장면, 다른 모델의 벡터만 있는 장면이 모두 `None`이다. 조건에서 모델을 빼지 않는다. 32비트 정수를 넘는 `embedding_model_id`는 문장을 보내지 않고 `None`이다. 벡터의 열(`SceneEmbeddingModel.embedding`)을 고르면 pgvector의 타입이 값을 `list[float]`로 돌려주므로 그대로 돌려준다.
- **읽기만 한다.** 두 기능 모두 `SELECT`만 보내고, 행을 잠그거나 커밋하지 않는다. 읽은 결과를 담아 두지 않는다.
- **사용자를 받지 않는다.** 두 기능은 포트의 시그니처 그대로다.

파일 머리의 독스트링과 `BooksRepository`의 독스트링은 지금 "벡터의 값은 읽지 않는다", "장면을 읽는 기능은 관리자용 포트에만 있다"고 적고 있다. 이 step 뒤의 사실에 맞게 고친다(독자용과 관리자용 읽기는 벡터의 값을 읽지 않고, 위치 알림용 `get_scene_vector`만 읽는다).

### "정상 상태"의 책을 데이터베이스에 만드는 도우미 — `tests/support/recommendation.py`에 더한다

```python
@dataclass(frozen=True)
class StoredBooks:
    model_ids: Mapping[str, int]     # 모델의 이름 → embedding_models.id
    scene_ids: Mapping[str, UUID]    # 장면의 external_id → scenes.id ("old", "s1" … "s4", "t1", "t2")

async def add_embedding_models(
    session_factory: async_sessionmaker[AsyncSession],
    models: Sequence[tuple[str, int]] = NORMAL_MODELS,
) -> dict[str, int]: ...

async def save_normal_books(
    session_factory: async_sessionmaker[AsyncSession],
    books: Sequence[BookToStore] | None = None,
) -> StoredBooks: ...

def store_normal_books(url: str, books: Sequence[BookToStore] | None = None) -> StoredBooks: ...
```

- `add_embedding_models`는 받은 (이름, 차원)의 모델 가운데 아직 없는 것만 `embedding_models`에 SQL로 넣고 커밋한 뒤, 받은 이름마다의 ID를 돌려준다. 두 번 불러도 오류가 나지 않고 같은 ID를 돌려준다. `clean_db`가 테스트마다 이 테이블을 마이그레이션이 넣은 두 모델로 되돌리므로, 테스트가 넣은 모델은 다음 테스트에 남지 않는다.
- `save_normal_books`는 `add_embedding_models()`로 `m4`와 `other4`를 넣고, `books`(없으면 step 11의 `normal_state_books()`)를 **받은 순서대로** `BooksRepository.save_book_version`으로 저장하며 책마다 커밋한다(`tests/support/books.py`의 `save_and_commit`). 그래서 `book_a`는 버전이 둘이고 최신 버전이 2다. 저장한 뒤 모든 버전의 장면 ID를 SQL로 읽어 `scene_ids`에 담는다. `external_id`가 책과 버전에 걸쳐 겹치면 `ValueError`를 올린다.
- `store_normal_books`는 같은 일을 앱과 다른 엔진으로 하는 동기 함수다(`tests/support/books.py`의 `store_book`과 같은 방식). `TestClient`로 경로를 부르는 뒤 step의 통합 테스트가 쓴다.
- 책은 저장 기능으로 넣는다. 책 영역의 테이블에 SQL로 직접 넣지 않는다. 이유: 저장된 값의 모양(언급된 곡의 키)이 저장소가 쓰는 것과 같아야 읽기의 테스트가 뜻이 있다.
- 도우미의 약속은 `tests/support/test_recommendation.py`에 더해 확인한다(`@pytest.mark.integration`을 그 테스트에 붙인다). 저장한 뒤 `book_a`의 버전이 둘이고 최신이 2인지, `scene_ids`의 일곱 장면이 `scenes.id`와 같은지, `m4`와 `other4`의 차원이 4인지, `book_b`의 장면에 `m4`의 벡터가 없는지를 SQL로 본다.

### 테스트 — `tests/books/test_repository_scenes.py` (새 파일)

`integration` 테스트다. **테스트를 먼저 쓴다.** 상태는 `save_normal_books`로 만들고, 기대하는 값(장면의 범위, 언급된 곡)은 `normal_state_books()`에서 꺼내거나 testcase.md의 값과 글자 그대로 견준다. TC-6.3.2부터 TC-6.3.6까지와 TC-6.1.8의 `SceneReader` 쪽을 옮긴다. 곡 ID는 `tests/support/streaming.py`의 `ID1`, `ID2`를 쓰고 같은 값을 이 파일에 다시 적지 않는다.

- TC-6.3.2: 없는 책, U+0000이 든 책 ID, `book_a`의 챕터 `3`, `0`, `-1`, `2147483648`, `9223372036854775808`을 범위 `(0, 9)`로 읽으면 모두 `None`이다. `book_a`의 1장을 `(0, 9)`, `(0, 1099511627776)`, `(0, 9223372036854775808)`로 읽으면 세 경우 모두 챕터의 범위가 `(0, 99)`이고, 첫 경우의 `scenes`는 빈 튜플이다. 2장을 `(100, 119)`로 읽으면 범위가 `(100, 149)`이고 장면이 `s4` 하나다. **이 호출들을 한 세션으로 이어서 부른다.** 앞의 호출이 실패한 문장을 보내 트랜잭션을 망가뜨리면 뒤의 호출이 실패하므로 드러난다. 담을 수 없는 책 ID와 챕터 번호에서는 문장을 하나도 보내지 않았는지도 본다(`recorded_statements`).
- TC-6.3.3: `book_a`의 1장을 `(29, 30)`, `(30, 30)`, `(50, 59)`, `(49, 60)`, `(0, 99)`로 읽으면 장면이 차례로 `s1`과 `s2`, `s2`, 없음, `s2`와 `s3`, `s1`과 `s2`와 `s3`이다. 장면마다 ID(`StoredBooks.scene_ids`), 시작과 끝의 문장 인덱스를 견주고, `s2`의 언급된 곡 셋이 순서와 쌍 그대로인지 본다(`Song A`/`Artist A`/(`spotify`, `ID1`), `Song B`/아티스트 없음/쌍 없음, `Song C`/`Artist C`/(`spotify`, `ID2`)).
- TC-6.3.4: `book_a`의 1장을 `(0, 99)`로 읽은 결과에 옛 버전의 장면 `old`(문장 0~199)와 `book_b`의 장면이 없다. `book_b`의 1장을 `(0, 39)`로 읽으면 `t1`, `t2`뿐이다.
- TC-6.3.5: 장면이 3개인 책과 300개인 책(`sized_book`)에서 `find_scenes`를 부르며 보낸 문장을 센다. 두 경우 모두 호출 하나에 한 문장이고, 300개인 책에서는 돌려받은 장면이 300개다. 그 문장이 `SELECT`이고 행을 잠그지 않으며(`locks_rows`), 커밋이 없는지도 본다(`recorded_commits`). `get_scene_vector`도 호출 하나에 한 문장이다.
- TC-6.3.6: 벡터를 (`s1`, `m4`), (`t1`, `m4`), (`s1`, `other4`), (없는 장면, `m4`)로 읽으면 첫 경우는 `[1, 0, 0, 0]`이고 나머지는 `None`이다.
- **TC-6.1.8 (`SceneReader` 쪽)**: SQL로 `s2`의 `mentioned_tracks`를 `[{"title": "Old Song", "artist": null}, {"title": "Older Song"}]`로 바꾼다(이 Epic 전에 적재된 장면의 모양이다. 서비스의 키가 없고, 둘째 항목에는 `artist` 키도 없다). `book_a`의 1장을 `(30, 49)`로 `find_scenes`로 읽으면 오류 없이 `s2`가 나오고, 그 `mentioned_tracks`가 순서대로 `MentionedTrack("Old Song", None)`, `MentionedTrack("Older Song", None)`이며 두 곡 모두 `refs`가 빈 튜플이다. 레코드를 통째로 견준다. 같은 세션으로 이어서 2장을 한 번 더 읽어, 앞의 읽기가 트랜잭션을 망가뜨리지 않았음을 본다. 관리자용 읽기 포트 쪽은 step 3의 `tests/books/test_repository_refs.py`가 이미 본다. 여기서 다시 쓰지 않는다.
- **두 읽기가 같은 곡을 돌려준다.** "정상 상태"의 `s2`와 위의 옛 항목으로 바꾼 `s2`를 각각 `inspect_chapter(BOOK_A, 2, 1)`(최신 버전의 1장)과 `find_scenes(BOOK_A, 1, 30, 49)`로 읽으면, 그 장면의 `mentioned_tracks`가 두 읽기에서 같다(튜플을 통째로 견준다).
- `tests/core/test_ports.py`에 `BooksRepository`와 `get_books_repository`가 `SceneReader`를 만족한다는 확인을 더한다(대입은 pyright가, 두 메서드가 코루틴 함수인지는 실행에서 본다).

## Acceptance Criteria

```bash
uv run pytest tests/books/test_repository_scenes.py tests/support/test_recommendation.py tests/core/test_ports.py -v
uv run pytest tests/books -v      # 앞 Epic의 책 저장소 테스트가 고치지 않은 채 통과하는지
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 없는 책이나 없는 챕터에 예외를 올려도, 챕터 번호 `2147483648`이나 문장 인덱스 `1099511627776`, `9223372036854775808`에서 데이터베이스의 오류가 나도, `book_a`의 1장의 범위로 옛 버전의 `(0, 199)`를 돌려줘도 초록이면 TC-6.3.2가 틀렸다.
- 데이터베이스의 오류를 `try`/`except`로 잡아 `None`으로 바꿔도 초록이면 TC-6.3.2가 틀렸다(담을 수 없는 책 ID와 챕터 번호에서는 보낸 문장이 하나도 없어야 한다).
- 큰 문장 인덱스를 받았을 때 챕터의 범위 대신 `None`을 돌려줘도 초록이면 TC-6.3.2가 틀렸다(그러면 `service`가 `400` 대신 `404`를 낸다).
- 맞닿기만 한 장면을 겹친다고 봐서 `(50, 59)`에 `s2`나 `s3`이 나와도, 장면의 끝 문장을 범위에서 빼서 `(49, 60)`에 `s2`가 없거나 `(29, 30)`에 `s1`이 없어도 초록이면 TC-6.3.3이 틀렸다.
- 겹침을 장면이 아니라 챕터의 범위로 가려서 `(30, 30)`에 `s1`, `s2`, `s3`이 모두 나와도 초록이면 TC-6.3.3이 틀렸다.
- `s2`의 언급된 곡의 순서가 바뀌거나 쌍이 빠져도 초록이면 TC-6.3.3이 틀렸다.
- 서비스의 키가 없는 항목에서 `KeyError`를 내도(항목에서 키를 `[]`로 꺼내는 구현), `artist` 키가 없는 항목에서 오류를 내도, 옛 항목의 곡을 건너뛰어 곡이 둘보다 적게 나와도 초록이면 TC-6.1.8이 틀렸다. `{"title": "Older Song"}`처럼 `artist` 키까지 없는 항목을 넣어 본다.
- `find_scenes`가 `_mentioned_tracks_from_json`을 쓰지 않고 `title`과 `artist`만 읽어 `refs`를 언제나 빈 튜플로 돌려줘도 초록이면 틀렸다(TC-6.3.3의 `s2`가 쌍을 통째로 견주고, 두 읽기를 견주는 테스트가 `inspect_chapter`와 다른 값을 잡는다).
- 버전을 가리지 않아 `old`가 나와도, 책을 가리지 않아 `book_b`의 `t1`이 `book_a`의 결과에 나와도 초록이면 TC-6.3.4가 틀렸다.
- 챕터를 찾는 문장과 장면을 찾는 문장을 따로 보내 두 문장이어도, 장면마다 문장을 보내도 초록이면 TC-6.3.5가 틀렸다.
- 모델을 조건에서 빼서 (`t1`, `m4`)에 `other4`의 벡터를 돌려줘도, (`s1`, `other4`)에 `m4`의 벡터를 돌려줘도 초록이면 TC-6.3.6이 틀렸다.
- `save_normal_books`가 책을 받은 순서와 다르게 저장해 `book_a`의 최신 버전이 옛 버전의 내용이어도 초록이면 도우미의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`find_scenes`와 `get_scene_vector`가 보내는 문장의 수와 모양, 큰 문장 인덱스를 가리는 방법, `tests/support/recommendation.py`에 더한 `add_embedding_models`, `save_normal_books`, `store_normal_books`, `StoredBooks`의 필드, 새 테스트 파일의 이름, 언급된 곡을 `_mentioned_tracks_from_json`으로 되돌린다는 것과 TC-6.1.8의 `SceneReader` 쪽을 단언했다는 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 책의 저장(`save_book_version`), 독자용 읽기, 관리자용 읽기, 읽은 위치의 저장과 읽기의 동작을 바꾸지 마라. 이유: 이 step은 읽기 기능을 더하기만 한다. 앞 Epic의 테스트는 고치지 않은 채 통과해야 한다.
- `tests/books/`의 이미 있는 테스트 파일을 고치지 마라. 이유: 이 step이 고칠 까닭이 없다. 고쳐야만 검사가 통과한다면 `blocked`로 적고 멈춘다. `tests/core/test_ports.py`에는 확인을 더하기만 한다.
- `BookReader`와 `BookInspector`에 기능을 더하거나, 독자용 `service`가 장면을 읽게 하지 마라. 이유: 독자용 조회는 장면을 읽지 않는다(ADR-056).
- 데이터베이스의 오류를 `try`/`except`로 잡아 "없음"으로 바꾸지 마라. 이유: 실패한 문장은 그 트랜잭션의 뒤 문장을 모두 실패시키고, 예외를 넓게 잡으면 다른 오류까지 숨긴다. 보내기 전에 값을 가린다(ADR-054).
- 받은 범위가 챕터 안에 있는지를 저장소에서 검사해 `None`이나 예외로 바꾸지 마라. 이유: 범위 위반은 `400`이고 없는 챕터는 `404`다. 둘을 가르는 것은 `service`다.
- 장면을 읽으며 벡터의 값, 캡션, 평가 라벨을 함께 읽지 마라. 이유: 장면 선택에 쓰지 않는 값이고, 벡터는 고른 장면 하나의 것만 `get_scene_vector`로 읽는다.
- 인덱스를 더하거나 마이그레이션을 만들지 마라. 이유: 스키마는 ARCHITECTURE.md 6절 그대로이며, `scenes(book_version_id, start_sentence_idx)`의 인덱스가 이미 있다.
- 이 파일에 `spotify_track_id`라는 이름이나 서비스의 이름을 적지 마라. 이유: 쌍과 필드는 등록표(`app/core/streaming.py`)의 기능으로 바꾼다(ADR-075).
- 저장된 언급 곡을 `MentionedTrack`으로 되돌리는 코드를 `find_scenes` 안이나 새 함수에 한 번 더 쓰지 마라. `_mentioned_tracks_from_json`의 동작을 바꾸지도 마라. 이유: 그 변환은 step 3이 한 곳에 두었고, 관리자용 읽기와 같은 결과여야 한다. 고쳐야만 테스트가 통과한다면 `blocked`로 적고 멈춘다.
- 벡터 검색, 선곡 기록, `service`, 경로를 만들지 마라. 이유: 이후 step의 일이다.
- Spotify 트랙 ID를 지어내지 마라. 테스트에는 `tests/support/streaming.py`의 `ID1`, `ID2`만 쓰고, 그 값을 테스트 파일에 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
