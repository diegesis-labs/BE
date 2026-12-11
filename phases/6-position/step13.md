# Step 13: vector-search-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.3의 T6.3.3과 "못 박을 것"
- `docs/backlog/epic-6/testcase.md` — 문서 머리("정상 상태"의 음악과 유사도, 문장의 수를 세는 방법), TC-6.3.7 ~ TC-6.3.13
- `docs/ADR.md` — **ADR-002**(데이터베이스와 벡터 검색), **ADR-019**(벡터 인덱스 없이 정확 검색), **ADR-060**(검색의 대상은 곡마다 현재 버전), **ADR-070**(벡터 검색을 음악 저장소가 구현한다), **ADR-071**(유사도는 `1 − 코사인 거리`)
- `docs/DECISIONS.md` — **D-62**(`tracks.is_excluded`는 SQL로만 바꾼다)
- `app/core/ports.py` — step 11이 선언한 `VectorSearch`, `SegmentMatch`와 독스트링의 약속
- `app/music/repository.py` — `MusicRepository`의 저장과 관리자용 읽기, 담을 수 없는 값을 가리는 `_storable_integer`, 현재 버전을 잇는 조건
- `app/music/models.py` — 네 테이블, `SegmentEmbeddingModel.embedding`의 타입(`pgvector.sqlalchemy.VECTOR`)
- 설치된 `pgvector` 패키지의 `pgvector/sqlalchemy/vector.py` — `VECTOR.Comparator.cosine_distance`와 `bind_processor`(위치는 `uv run python -c "import pgvector.sqlalchemy.vector as m; print(m.__file__)"`로 찾는다)
- `tests/core/test_database.py`의 `test_cosine_distance_search_returns_the_row_nearest_by_cosine` — 이 레포에서 코사인 거리 연산자를 SQLAlchemy로 쓰는 본보기
- `tests/music/test_repository.py`, `tests/music/test_repository_inspector.py` — 음악 저장소를 실제 데이터베이스로 테스트하는 방식
- `tests/support/music.py`(`save_tracks_and_commit`, `sized_tracks`), `tests/support/statements.py`(`recorded_statements`, `recorded_commits`, `locks_rows`)
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — step 11의 `normal_state_tracks()`와 상수, step 12의 `add_embedding_models`, `save_normal_books`, `StoredBooks`
- `tests/core/test_ports.py` — 저장소가 포트를 만족하는지 확인하는 방식

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`MusicRepository`에 `VectorSearch` 포트의 기능을 구현하고, 통합 테스트가 "정상 상태"의 음악을 실제 데이터베이스에 만드는 도우미를 만든다. 앞 Epic이 만든 저장과 관리자용 읽기는 건드리지 않고 읽기 기능을 더하기만 한다.

### `app/music/repository.py`

```python
async def search_segments(
    self, vector: Sequence[float], embedding_model_id: int, k: int
) -> list[SegmentMatch]
```

못 박을 것:

- **대상.** 곡마다 현재 버전(`track_versions.is_current`)의 구간 가운데 `embedding_model_id`의 벡터가 있는 것이다. `tracks.is_excluded`인 곡의 구간, 옛 버전의 구간, 다른 모델의 벡터만 있는 구간은 나오지 않는다(ADR-060, D-62).
- **순서와 수.** 받은 벡터와의 코사인 거리가 가까운 순서이고, 거리가 같으면 구간 ID(`track_segments.id`)의 오름차순이다. 그래서 같은 입력에는 언제나 같은 결과가 나온다. `k`개까지 돌려주고, 조건에 맞는 구간이 `k`개보다 적으면 있는 만큼, 하나도 없으면 빈 목록이다. 구간이 모자란다고 오류를 내지 않는다.
- **유사도.** `SegmentMatch.similarity`는 `1 − 코사인 거리`다(ADR-071). 거리를 그대로 담지 않는다. 파이썬의 `float`으로 돌려준다.
- **걸러 내지 않는다.** 한 곡에서 나온 여러 구간이 함께 나올 수 있다. 곡마다 하나로 줄이지 않는다(ARCHITECTURE.md 4절).
- **SQL 한 문장.** 검색과 곡의 정보를 같은 문장으로 읽는다. 구간을 찾은 뒤에 곡의 정보를 따로 읽지 않는다. `k`와 구간의 수에 상관없이 한 문장이다. 이유: 위치 알림의 `play`는 관문 뒤에 여섯 문장 이하로 끝나야 한다.
- **곡의 정보.** `track_id`, `title`, `artist`, `duration_ms`, `license`, `attribution`은 `tracks`의 값이고, `audio_key`는 `tracks.storage_key`다. `segment_id`는 `track_segments.id`(UUID)이며 묶음의 구간 ID(`external_id`)가 아니다. `start_ms`와 `end_ms`는 저장된 값 그대로다.
- **데이터베이스 안에서 견준다.** 거리의 계산, 정렬, 자르기를 PostgreSQL이 한다. 벡터를 모두 읽어 와 파이썬에서 견주지 않는다(ADR-002, ADR-019).
- **담을 수 없는 값.** `embedding_model_id`가 32비트 정수를 벗어나면 문장을 보내지 않고 빈 목록이다. `k`가 0 이하이면 문장을 보내지 않고 빈 목록이고, 32비트 정수의 상한을 넘으면 그 상한으로 좁혀 보낸다. 설정값 `RECOMMENDATION_TOP_K`에 상한이 없기 때문이다. 데이터베이스의 오류를 `try`/`except`로 잡아 바꾸지 않는다.
- **읽기만 한다.** `SELECT` 하나만 보내고, 행을 잠그거나 커밋하지 않는다. 읽은 결과를 담아 두지 않는다.
- **사용자를 받지 않는다.** 포트의 시그니처 그대로다. 싫어요한 구간(`segment_blocks`)을 빼는 조건은 넣지 않는다.

**코사인 거리 연산자를 쓰는 방법.** 아래는 이 레포의 pgvector 0.5.1과 통합 테스트용 데이터베이스에서 확인한 사실이다. 패키지의 코드와 본보기 테스트를 직접 읽고 쓴다.

- `SegmentEmbeddingModel.embedding`의 타입 `VECTOR`의 비교자에 `cosine_distance(other)`가 있고, SQL의 `<=>`(코사인 거리) 연산자가 된다. `SegmentEmbeddingModel.embedding.cosine_distance(list(vector))`의 꼴로 쓰며, `select`의 열, `order_by`에 그대로 넣을 수 있다. pyright도 통과한다.
- **받은 벡터는 `list`로 바꿔 넘긴다.** `VECTOR`가 값을 묶을 때 `list`와 numpy 배열만 받는다. 튜플을 그대로 넘기면 `ValueError: expected list or ndarray`로 실패한다. 포트는 `Sequence[float]`를 받으므로 저장소가 바꾼다.
- **모델의 조건은 `WHERE`에 두고, 거리의 식은 `WHERE`에 넣지 않는다.** 벡터의 열은 차원을 고정하지 않아 차원이 다른 모델의 벡터가 한 테이블에 섞여 있다. 차원이 다른 벡터와 거리를 계산하면 PostgreSQL이 `different vector dimensions` 오류를 낸다. 모델로 거른 행에만 거리를 계산하면(`WHERE embedding_model_id = …`를 두고 거리를 `SELECT`와 `ORDER BY`에만 쓴다) 512차원의 벡터가 함께 저장되어 있어도 4차원의 검색이 오류 없이 끝난다.
- `1 − 거리`를 SQL에서 계산하든 파이썬에서 계산하든 된다. 정렬의 기준은 거리다.
- `track_segments.id`(PostgreSQL의 `uuid`)의 순서는 파이썬의 `UUID` 비교와 같다. 그래서 테스트는 동률인 구간의 기대 순서를 `sorted()`로 만들 수 있다.

파일 머리의 독스트링과 `MusicRepository`의 독스트링은 지금 "검색의 후보처럼 `is_excluded`인 곡을 빼고 읽는 독자용 읽기는 두지 않는다", "벡터의 값은 읽지 않는다"고 적고 있다. 이 step 뒤의 사실에 맞게 고친다.

### "정상 상태"의 음악을 데이터베이스에 만드는 도우미 — `tests/support/recommendation.py`에 더한다

```python
@dataclass(frozen=True)
class StoredTracks:
    model_ids: Mapping[str, int]      # 모델의 이름 → embedding_models.id
    segment_ids: Mapping[str, UUID]   # 현재 버전 구간의 external_id → track_segments.id ("a1", "a2", "b1")

async def save_normal_tracks(
    session_factory: async_sessionmaker[AsyncSession],
    tracks: Sequence[TrackToStore] | None = None,
) -> StoredTracks: ...

def store_normal_tracks(url: str, tracks: Sequence[TrackToStore] | None = None) -> StoredTracks: ...
```

- `save_normal_tracks`는 step 12의 `add_embedding_models()`로 `m4`와 `other4`를 넣고(이미 있으면 그대로 둔다), `tracks`(없으면 step 11의 `normal_state_tracks()`)를 `MusicRepository.save_track_versions`로 저장하고 커밋한다(`tests/support/music.py`의 `save_tracks_and_commit`). 저장한 뒤 **현재 버전의** 구간 ID를 SQL로 읽어 `segment_ids`에 담는다. `external_id`가 곡에 걸쳐 겹치면 `ValueError`를 올린다.
- `store_normal_tracks`는 같은 일을 앱과 다른 엔진으로 하는 동기 함수다. `TestClient`로 경로를 부르는 뒤 step의 통합 테스트가 쓴다.
- 책의 도우미(`save_normal_books`)와 어느 쪽을 먼저 불러도, 둘 다 불러도 된다.
- 곡은 저장 기능으로 넣는다. 음악 영역의 테이블에 SQL로 직접 넣지 않는다. `is_excluded`를 바꾸는 것만 SQL로 한다(D-62).
- 도우미의 약속은 `tests/support/test_recommendation.py`에 더해 확인한다(`@pytest.mark.integration`). 저장한 뒤 곡이 둘이고 모두 현재 버전이며 `is_excluded`가 거짓인지, `segment_ids`의 세 구간이 `track_segments.id`와 같은지, 구간의 벡터가 `m4`의 것이고 4차원인지를 SQL로 본다.

### 테스트 — `tests/music/test_repository_search.py` (새 파일)

`integration` 테스트다. **테스트를 먼저 쓴다.** 상태는 `save_normal_tracks`로 만들고, 기대하는 곡의 정보는 `normal_state_tracks()`에서 꺼내거나 testcase.md의 값과 글자 그대로 견준다. 유사도는 오차 `1e-6` 안에서 견준다(벡터가 32비트 실수로 저장되므로 `0.6`은 `0.6000000238…`로 나온다). TC-6.3.7부터 TC-6.3.13까지를 옮긴다.

- TC-6.3.7: `s1`의 벡터 `[1, 0, 0, 0]`와 `m4`, `k` `10`으로 찾으면 순서대로 `a1`, `a2`, `b1`이고 유사도가 `1.0`, `0.6`, `0.0`이다. `s2`의 벡터 `[0, 1, 0, 0]`로 찾으면 `b1`, `a2`, `a1`이고 `1.0`, `0.8`, `0.0`이다. 결과마다 곡의 ID, 제목, 아티스트, 길이, 라이선스, 저작자 표기, 음원의 키, 구간의 시작과 끝 위치가 "정상 상태"와 같고, `segment_id`가 `StoredTracks.segment_ids`의 값(`track_segments.id`)이다. 벡터를 튜플로 넘긴 호출도 하나 둔다.
- TC-6.3.8: `s1`의 벡터로 `k`를 `1`, `2`, `3`, `10`으로 바꾸면 차례로 `a1`, `a1`과 `a2`, 세 구간, 세 구간이다. 음악이 하나도 없는 데이터베이스에서는 빈 목록이다.
- TC-6.3.9: `track_a`를 구간 `a3`(`m4` 벡터 `[1, 0, 0, 0]`, 위치는 아무 값) 하나로 다시 저장한 뒤 `s1`의 벡터로 찾으면 `a3`과 `b1`뿐이다. 옛 버전의 `a1`, `a2`가 없다.
- TC-6.3.10: SQL로 `track_a`의 `is_excluded`를 `true`로 바꾸면 `b1`만 나오고, `false`로 되돌리면 세 구간이 나온다.
- TC-6.3.11: `other4`의 벡터만 가진 곡 `track_c`를 더하고 `m4`로 찾으면 `track_c`의 구간이 없고, `other4`로 찾으면 `track_c`의 구간뿐이다. 마이그레이션이 넣은 512차원의 모델(`muq-mulan`)의 벡터만 가진 곡을 하나 더 넣은 상태에서도 `m4`의 검색이 오류 없이 같은 결과를 내는지 본다.
- TC-6.3.12: `s3`의 벡터 `[0, 0, 1, 0]`로 `k` `10`과 `k` `1`로 여러 번 찾는다. 세 구간의 유사도가 모두 `0.0`이고, 순서가 구간 ID의 순서이며 부를 때마다 같다. `k` `1`의 결과는 그 순서의 첫 구간이다. 한 곡의 두 구간 `a1`과 `a2`가 함께 나온다. 구간 셋만으로는 순서를 정하지 않은 구현이 우연히 맞을 수 있으므로, 받은 벡터와 유사도가 `0.0`인 `m4`의 구간을 스무 개쯤 더 넣은 상태에서도 순서가 구간 ID의 순서인지 본다.
- TC-6.3.13: 구간이 3개일 때와 2,000개일 때(`sized_tracks`에 `model=("m4", 4)`), `k`가 `1`일 때와 `10`일 때 검색이 보낸 문장을 센다. 모든 경우 한 문장이고, 그 문장이 `SELECT`이며 `tracks`의 열을 함께 읽고, 행을 잠그지 않는다. 커밋이 없는지도 본다.
- `k`가 `0`, `-1`이면 문장을 보내지 않고 빈 목록이며, `k`가 `2**31`, `2**63`이어도 오류 없이 세 구간이 나오는지 본다.
- `tests/core/test_ports.py`에 `MusicRepository`와 `get_music_repository`가 `VectorSearch`를 만족한다는 확인을 더한다(대입은 pyright가, 메서드가 코루틴 함수인지는 실행에서 본다).

## Acceptance Criteria

```bash
uv run pytest tests/music/test_repository_search.py tests/support/test_recommendation.py tests/core/test_ports.py -v
uv run pytest tests/music -v      # 앞 Epic의 음악 저장소 테스트가 고치지 않은 채 통과하는지
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 먼 것부터 내도, `similarity`에 거리를 담아 `a2`가 `0.4`로 나와도, 곡의 정보가 다른 곡의 것이어도(`b1`의 `title`이 `Quiet Streets`), `segment_id`에 다른 UUID를 담아도 초록이면 TC-6.3.7이 틀렸다. 벡터 둘로 찾아 순서와 값과 곡의 정보를 모두 견준다.
- 코사인 거리(`<=>`)가 아니라 유클리드 거리(`<->`)나 내적(`<#>`)으로 견줘도 초록이면 TC-6.3.7이 틀렸다. "정상 상태"의 벡터는 모두 길이가 1이어서 순서는 세 방식이 같으므로, 순서만 보면 드러나지 않는다. 유사도의 값(`0.6`, `0.8`)까지 견줘야 한다.
- `k`를 무시하고 모든 구간을 내도, 구간이 `k`보다 적을 때 오류를 내도, 음악이 없을 때 오류를 내도 초록이면 TC-6.3.8이 틀렸다.
- `is_current`를 보지 않아 옛 버전의 `a1`, `a2`가 나와도 초록이면 TC-6.3.9가 틀렸다.
- `is_excluded`를 보지 않아 뺀 곡의 구간이 나와도, 한 번 뺀 곡이 되돌린 뒤에도 나오지 않아도 초록이면 TC-6.3.10이 틀렸다.
- 모델을 가리지 않아 `m4`의 검색에 `track_c`의 구간이 나와도, 512차원의 벡터가 섞여 있을 때 데이터베이스의 오류가 나도 초록이면 TC-6.3.11이 틀렸다.
- `ORDER BY`에 구간 ID가 없어 동률의 순서가 정해지지 않아도, 곡마다 구간을 하나로 줄여 `a1`과 `a2` 가운데 하나만 나와도 초록이면 TC-6.3.12가 틀렸다.
- 구간을 찾은 뒤 곡의 정보를 따로 읽어 두 문장이어도, 구간마다 곡을 읽어도 초록이면 TC-6.3.13이 틀렸다.
- 벡터를 모두 읽어 와 파이썬에서 정렬해도 초록이면 TC-6.3.13이 틀렸다. 보낸 문장에 `<=>`와 `LIMIT`이 있는지 본다.
- `save_normal_tracks`가 옛 버전의 구간 ID를 `segment_ids`에 담아도 초록이면 도우미의 테스트가 틀렸다(같은 곡을 두 번 저장한 뒤 현재 버전의 ID인지 본다).

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (`search_segments`가 보내는 문장의 모양, 유사도를 계산하는 곳, `k`와 모델 ID를 가리는 방법, `tests/support/recommendation.py`에 더한 `save_normal_tracks`, `store_normal_tracks`, `StoredTracks`의 필드, 새 테스트 파일의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 음악의 저장(`save_track_versions`, `find_loaded_tracks`, `list_embedding_models`)과 관리자용 읽기의 동작을 바꾸지 마라. 이유: 이 step은 읽기 기능을 더하기만 한다. 앞 Epic의 테스트는 고치지 않은 채 통과해야 한다.
- `tests/music/`의 이미 있는 테스트 파일을 고치지 마라. 이유: 이 step이 고칠 까닭이 없다. 고쳐야만 검사가 통과한다면 `blocked`로 적고 멈춘다. `tests/core/test_ports.py`에는 확인을 더하기만 한다.
- 벡터 인덱스(HNSW, IVFFlat)나 다른 인덱스를 만들지 말고, 마이그레이션을 만들지 마라. 이유: 정확 검색을 쓰고(ADR-019), 차원을 고정하지 않은 열에는 벡터 인덱스를 걸 수 없다.
- `app/adapters/pgvector.py`를 만들지 마라. 이유: 벡터 검색은 음악 저장소가 구현한다(ADR-070).
- 사용자 ID를 받거나 `segment_blocks`를 읽지 마라. 이유: 싫어요한 구간을 빼는 일은 반응 기록 Epic이 포트를 고치며 넣는다.
- 벡터를 읽어 와 파이썬에서 거리를 계산하거나 정렬하지 마라. 이유: 구간의 수만큼 벡터를 읽게 되고, 검색은 데이터베이스가 한다(ADR-002).
- 한 곡의 구간을 하나로 줄이거나, 이미 나온 곡을 빼지 마라. 이유: 후보의 단위는 곡이 아니라 구간이다(ARCHITECTURE.md 4절).
- 거리의 식을 `WHERE`에 넣지 마라. 이유: 모델로 거르기 전에 차원이 다른 벡터와 견주면 PostgreSQL이 오류를 낸다.
- 데이터베이스의 오류를 `try`/`except`로 잡아 빈 목록으로 바꾸지 마라. 이유: 다른 오류까지 숨긴다. 보내기 전에 값을 가린다(ADR-054).
- 서명된 주소를 발급하거나, 선곡 기록, `service`, 경로를 만들지 마라. 이유: 이후 step의 일이다. 이 step은 음원의 키까지만 돌려준다.
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 계약이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
