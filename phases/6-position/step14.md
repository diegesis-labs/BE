# Step 14: recommendation-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(`spotify_track_id`를 적는 곳, 의존의 방향, 테이블과 인덱스의 항목, 마이그레이션의 항목, "저장소는 커밋하지 않습니다", 마지막 항목), S6.4의 T6.4.1과 T6.4.2, S6.4의 "못 박을 것" 가운데 선곡 기록의 저장에 관한 항목(`candidate_list_id`와 `rank_idx`, 지정 곡의 행의 `embedding_model_id`, 여러 행을 SQL 한 문장으로, `CHECK`의 내용, 선곡 ID와 사용자를 함께 조건으로 찾기, 등록된 모델의 목록을 담아 두지 않기)
- `docs/backlog/epic-6/testcase.md` — 문서 머리("정상 상태", `ID1`, `ID2`, "가짜 서비스"), TC-6.4.7 ~ TC-6.4.12, TC-6.4.13(등록표의 필드마다 같은 이름의 열이 `recommendations`에 있는지. 응답의 `track` 쪽은 뒤의 step이 본다)
- `docs/ADR.md` — **ADR-071**(`recommendations`의 열, 제약, 외래 키, 인덱스), **ADR-070**(`RecommendationStore`를 구현하는 곳), **ADR-072**(없는 선곡 ID와 다른 사용자의 선곡 ID, 한 요청의 트랜잭션), **ADR-075**(등록표와 선곡 기록의 열), **ADR-033**(저장소와 의존성 함수), **ADR-043**(임베딩 모델의 허용 목록을 담아 두지 않는다), **ADR-047**(선곡 기록이 장면을 가리키는 외래 키)
- `app/core/ports.py` — step 11이 선언한 `RecommendationStore`, `DesignatedCandidate`, `EmbeddingCandidate`, `CandidateToStore`와 독스트링의 약속, step 1이 더한 `StreamingTrackRef`
- `app/core/streaming.py` — step 1이 만든 `fields_from_refs`, `streaming_fields`와 모듈 독스트링의 약속
- `app/core/models.py` — `Base`, 제약의 이름을 짓는 규칙(`NAMING_CONVENTION`), `EmbeddingModelModel`
- `app/auth/models.py`, `app/books/models.py`, `app/music/models.py` — 선곡 기록이 가리키는 테이블(`users`, `scenes`, `tracks`, `track_segments`)의 기본 키의 타입, 모델이 컬럼과 `CheckConstraint`와 `UniqueConstraint`와 시각 컬럼을 적는 방식, step 7이 더한 `ReadingProgressModel`이 다른 폴더의 테이블(`users`)을 이름으로 가리키는 방식
- `migrations/versions/` — step 7이 더한 `reading_progress`의 리비전(지금의 head), `7ef6be8f2470_create_music_tables.py`(모델을 import하지 않고 테이블을 리비전에 적는 방식, `op.f(...)`로 제약의 이름을 적는 방식, `downgrade`)
- `migrations/env.py`, `tests/conftest.py` — `MODEL_MODULES`, `clean_db`, `db_engine`, `db_session_factory`
- `app/music/repository.py` — 저장소의 본보기(세션 하나를 받고 커밋하지 않는다는 머리말, `list_embedding_models`, 담을 수 없는 값을 가리는 `_storable_text`, 의존성 함수 `get_music_repository`)
- `tests/books/test_models_reading_progress.py` — step 7이 만든 테스트. 새 데이터베이스에서 리비전을 올리고 내리는 방식, `reading_progress`의 리비전 ID를 담은 상수
- `tests/music/test_models.py`, `tests/books/test_models.py` — `execute`, `rejection`과 `Violation`(제약 위반을 종류와 이름으로 보는 방식), `execute_autocommit`, `insert_book_with_contents`, 컬럼의 타입과 `NOT NULL`을 보는 테스트
- `tests/music/test_repository.py` — 저장소를 실제 데이터베이스로 테스트하는 방식
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — step 11의 상수(`READER_ID`, `OTHER_ID`, `BOOK_A`, `BOOK_B`, `M4`), step 12의 `add_embedding_models`, `save_normal_books`, `StoredBooks`, step 13의 `save_normal_tracks`, `StoredTracks`
- `tests/support/streaming.py` — step 1이 만든 `ID1`, `ID2`, `FAKE_SERVICE`, `add_fake_service`, `fake_ref`
- `tests/support/statements.py`(`recorded_statements`, `recorded_commits`, `locks_rows`), `tests/support/imports.py`(`imported_modules`), `tests/support/postgres.py`(`alembic_config`)
- `tests/core/test_ports.py` — step 11이 더한 `RecommendationStore`의 테스트, 저장소가 포트를 만족하는지 보는 기존 테스트(`MusicRepository`와 `MusicStore`), `public_methods`
- `tests/core/test_security.py`의 `test_only_security_module_has_a_random_source` — `app/` 아래에서 임의의 값을 만드는 곳을 한 파일로 묶는 구조 테스트. 이 step의 저장소가 ID를 만드는 방법을 정한다
- `tests/core/test_streaming.py` — step 1이 만든 구조 테스트(TC-6.1.13). `spotify_track_id`를 적어도 되는 파일을 정한다

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

선곡 기록을 담는 테이블 `recommendations`의 모델과 마이그레이션, 그리고 포트 `RecommendationStore`를 만족하는 저장소를 만든다. 장면 선택, `service`, 경로는 이후 step의 일이다.

이 step의 테스트는 대부분 통합 테스트다(`@pytest.mark.integration`). testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

테스트를 먼저 쓴다. `app/recommendation/repository.py`는 그 테스트(`tests/recommendation/test_repository.py`)가 있어야 쓸 수 있다(TDD 가드). `app/recommendation/__init__.py`와 `app/recommendation/models.py`는 가드가 통과시킨다. 이 step은 RED 커밋을 따로 남기지 않는다(만드는 것은 테이블과, 저장소와 데이터베이스 사이의 문장이며, 실제 데이터베이스로 확인한다).

### `app/recommendation/__init__.py`, `app/recommendation/models.py` (새 파일)

`app/recommendation/`에는 지금 `.gitkeep`만 있다. 빈 `__init__.py`를 만들고 `.gitkeep`은 지운다. `tests/recommendation/`은 새 폴더이며, `tests/` 아래의 다른 폴더와 같이 `__init__.py`를 두지 않는다.

```python
class RecommendationModel(Base):
    __tablename__ = "recommendations"
```

스키마는 `docs/ARCHITECTURE.md` 6절의 그림과 ADR-071 그대로다. 컬럼은 아래의 열둘이고, 순서도 이대로 둔다.

| 컬럼 | 타입 | 제약 |
| --- | --- | --- |
| `id` | `uuid` | 기본 키. 선곡 ID다. 기본값이 데이터베이스의 `gen_random_uuid()`다(`server_default`) |
| `user_id` | `uuid` | `NOT NULL`. `users.id`로 가는 외래 키 |
| `scene_id` | `uuid` | `NOT NULL`. `scenes.id`로 가는 외래 키 |
| `candidate_list_id` | `uuid` | `NOT NULL`. 기본값이 없다. 외래 키가 아니다 |
| `rank_idx` | `integer` | `NOT NULL`, `CHECK (rank_idx >= 0)`. `(candidate_list_id, rank_idx)`가 `UNIQUE` |
| `selection_reason` | `text` | `NOT NULL`, `CHECK (selection_reason IN ('designated', 'embedding'))` |
| `embedding_model_id` | `integer` | `NOT NULL`. `embedding_models.id`로 가는 외래 키 |
| `track_id` | `text` | `NULL`이 될 수 있다. `tracks.id`로 가는 외래 키 |
| `segment_id` | `uuid` | `NULL`이 될 수 있다. `track_segments.id`로 가는 외래 키 |
| `similarity` | `double precision` | `NULL`이 될 수 있다 |
| `spotify_track_id` | `text` | `NULL`이 될 수 있다 |
| `created_at` | `timestamptz` | `NOT NULL`. 기본값이 데이터베이스의 `now()`다(`server_default`) |

못 박을 것:

- **`NULL`을 받는 컬럼은 `track_id`, `segment_id`, `similarity`, `spotify_track_id` 넷뿐이다.** 나머지 여덟은 `NOT NULL`이다. 지정 곡의 행에도 `embedding_model_id`가 있어야 한다(ADR-071).
- **뽑힌 이유별 제약은 `CHECK` 하나다.** `selection_reason`이 `embedding`인 행은 `track_id`, `segment_id`, `similarity`가 모두 있고 `spotify_track_id`가 없다. `designated`인 행은 `spotify_track_id`가 있고 앞의 세 값이 모두 없다. 두 갈래를 `OR`로 이은 한 제약으로 적는다. 한쪽 갈래만 적거나 "있어야 한다"만 적고 "없어야 한다"를 빼지 않는다. 이 조건은 계약 그대로 적으며, 등록표에서 만들어 내지 않는다(ADR-071, ADR-075).
- **`CHECK`는 셋이다.** `rank_idx`가 0 이상, `selection_reason`의 두 값, 뽑힌 이유별 제약이다. 뽑힌 이유별 제약이 다른 값의 `selection_reason`도 막지만, 값의 제약을 따로 둔다(ARCHITECTURE.md 6절의 그림). `CheckConstraint`에는 이름을 붙이고, 제약의 이름은 `Base`의 이름 규칙을 따른다.
- **외래 키 다섯에 `ON DELETE CASCADE`를 걸지 않는다.** `user_id`, `scene_id`, `embedding_model_id`, `track_id`, `segment_id` 모두다. 선곡 기록이 남아 있는 사용자, 장면, 모델, 곡, 구간은 지워지지 않아야 한다. 책 영역과 음악 영역의 외래 키는 모두 `CASCADE`이므로 본보기를 그대로 베끼지 않는다.
- **외래 키는 테이블 이름의 문자열로 적는다**(`ForeignKey("users.id")`, `"scenes.id"`, `"embedding_models.id"`, `"tracks.id"`, `"track_segments.id"`). `app/auth/`, `app/books/`, `app/music/`을 import하지 않는다. 컬럼의 타입(`Uuid`, `Integer`, `Text`)을 직접 적어, 외래 키에서 타입을 추론하게 두지 않는다. 이유: 기능 폴더는 서로 import하지 않으며(ARCHITECTURE.md 8절), 다른 폴더의 모델을 불러오지 않은 채로도 이 모델로 문장을 만들 수 있어야 한다.
- **인덱스는 기본 키와 `UNIQUE (candidate_list_id, rank_idx)`가 만드는 둘뿐이다.** 외래 키의 컬럼, `created_at`, `user_id`에 인덱스를 더하지 않는다.
- **`similarity`는 `double precision`이다.** 구간의 평가 라벨처럼 `REAL`로 두지 않는다. `0.8`을 넣으면 `0.8`이 그대로 읽혀야 한다.
- `candidate_list_id`를 담는 테이블을 따로 만들지 않는다. `spotify_track_id`에 형식을 검사하는 `CHECK`를 걸지 않는다(형식은 묶음을 적재할 때 검증이 끝낸다).
- `spotify_track_id`라는 이름은 이 파일(`models.py`)과 마이그레이션에는 적어도 된다. 다른 서비스를 위한 열을 미리 만들지 않는다(ADR-075).
- 선언만 두는 파일이다. 판정하는 함수를 넣지 않는다. 모듈 독스트링에 스키마가 있는 곳(ARCHITECTURE.md 6절)과 외래 키에 `CASCADE`를 걸지 않는 이유(ADR-071)를 적는다.

### 마이그레이션 — `migrations/versions/`

- 리비전 파일을 하나 더한다. `down_revision`은 **step 7이 만든 `reading_progress`의 리비전**이다. 이 Epic의 마이그레이션은 `reading_progress`, `recommendations`의 순서로 이어진다. `uv run alembic heads`로 head가 하나이고 그것이 `reading_progress`를 만든 리비전인지 먼저 확인한다. 다르면 `blocked`로 적고 멈춘다.
- `uv run alembic revision --autogenerate -m "create recommendations table"`로 만들고 손으로 다듬는다. 자동 생성에 쓸 데이터베이스가 없으면 앞의 리비전 파일을 본보기로 손으로 쓴다. 어느 쪽이든 만들어진 파일의 내용이 위의 표와 "못 박을 것"과 같은지 읽어서 확인한다.
- 리비전은 테이블을 스스로 적는다. `app/recommendation/models.py`를 import하지 않는다(기존 리비전들과 같다).
- `upgrade`는 이 테이블 하나만 만들고, `downgrade`는 **이 테이블 하나만** 지운다. `reading_progress`와 앞 Epic의 테이블, `embedding_models`의 행, `vector` 확장을 건드리지 않는다.
- `migrations/env.py`가 `app.recommendation.models`를 import하게 하고 `MODEL_MODULES`에 더한다. `tests/conftest.py`의 `MODEL_MODULES`에도 더한다. 둘은 같은 목록을 담는다.
- 기존 리비전 파일을 고치지 않는다.

### 저장소 — `app/recommendation/repository.py` (새 파일)

```python
class RecommendationRepository:              # RecommendationStore 포트를 구조적으로 만족한다
    def __init__(self, session: AsyncSession) -> None: ...
    async def find_embedding_model_id(self, name: str) -> int | None: ...
    async def save_candidates(
        self,
        *,
        user_id: UUID,
        scene_id: UUID,
        embedding_model_id: int,
        candidates: Sequence[CandidateToStore],
    ) -> list[UUID]: ...
    async def find_scene_id(self, recommendation_id: UUID, user_id: UUID) -> UUID | None: ...

def get_recommendation_repository(session: DbSession) -> RecommendationRepository: ...   # FastAPI 의존성(ADR-033)
```

시그니처는 포트 그대로다. 못 박을 것:

- **`save_candidates`는 SQL 한 문장이다.** 받은 후보를 모두 한 `INSERT` 문장으로 넣는다. 후보마다 문장을 보내지 않고, 지정 곡과 임베딩으로 갈라 두 문장으로 보내지도 않으며, 후보 목록의 ID를 만드는 문장을 따로 보내지도 않는다. 이유: 위치 알림의 `play`는 관문 뒤에 여섯 문장 이하로 끝나야 하고, 그 가운데 저장의 몫이 한 문장이다.
- **빈 목록은 문장을 보내지 않는다.** `candidates`가 비어 있으면 아무것도 저장하지 않고 빈 목록을 돌려준다.
- **`rank_idx`는 받은 순서대로 0부터다.** 지정 곡과 임베딩이 어떤 순서로 섞여 있어도 받은 자리가 그 행의 `rank_idx`다. 순서를 바꾸거나 뽑힌 이유별로 모으지 않는다.
- **한 번의 호출로 넣은 행은 `candidate_list_id`가 같고, 호출마다 다르다.** 이 값과 선곡 ID(`id`)는 저장소가 정하며 인자로 받지 않는다.
- **돌려주는 선곡 ID는 받은 순서와 같다.** n번째로 받은 후보의 선곡 ID가 n번째다. 곧 돌려준 목록의 n번째 값은 `rank_idx`가 n인 행의 `id`다. `RETURNING`이 돌려주는 행의 순서에 기대지 않는다. `RETURNING`으로 `rank_idx`와 `id`를 함께 받아 `rank_idx`의 순서로 맞춘다.
- **모든 행에 받은 `user_id`, `scene_id`, `embedding_model_id`를 남긴다.** 지정 곡의 행에도 `embedding_model_id`를 남긴다(ADR-071).
- **뽑힌 이유별 열.** `DesignatedCandidate`의 행은 `selection_reason`이 `designated`이고, 서비스의 열을 `fields_from_refs(candidate.refs)`로 채우며, `track_id`, `segment_id`, `similarity`가 `NULL`이다. `EmbeddingCandidate`의 행은 `selection_reason`이 `embedding`이고, `track_id`, `segment_id`, `similarity`가 받은 값이며, 서비스의 열은 `fields_from_refs(())`로 채운다(모든 서비스의 열이 `NULL`이다). `similarity`는 받은 값 그대로 넣고 반올림하지 않는다.
- **이 파일에 서비스의 필드 이름을 적지 않는다.** `spotify_track_id`를 코드, 주석, 독스트링 어디에도 적지 않고, 서비스의 이름(`"spotify"`)으로 가르는 코드도 두지 않는다. 쌍을 열로 옮기는 일은 `app/core/streaming.py`의 `fields_from_refs`로만 한다. step 1의 구조 테스트(`tests/core/test_streaming.py`)가 주석까지 센다. 말해야 하면 "등록표의 필드", "서비스의 열"이라고 쓴다. 등록표의 변수 `STREAMING_SERVICES`를 직접 가져오지 않고, 표에서 만든 값을 모듈을 불러올 때 담아 두지 않는다.
- **표의 필드 가운데 이 테이블에 열이 없는 것을 조용히 빼지 않는다.** `fields_from_refs`가 돌려준 키를 그대로 문장에 담는다. 등록표에 줄을 더했는데 열을 더하지 않았다면 저장이 예외로 실패해야 하며, 그 서비스의 ID를 버린 채 저장되면 안 된다(ADR-075).
- **검증을 마친 값만 받는다.** 사용자, 장면, 모델, 곡, 구간이 있는지와 후보의 모양이 맞는지를 먼저 확인하는 문장을 더하지 않는다. 없는 대상을 받으면 외래 키 위반이, 쌍이 없는 `DesignatedCandidate`를 받으면 `CHECK` 위반이 그대로 올라간다. 잡아서 삼키거나 다른 예외로 바꾸지 않는다.
- **`find_scene_id`는 SQL 한 문장이다.** `recommendations`에서 `id`가 받은 선곡 ID이고 **`user_id`가 받은 사용자인** 행의 `scene_id`를 돌려준다. 그런 행이 없으면 `None`이다. 없는 선곡 ID와 다른 사용자의 선곡 ID는 둘 다 `None`이며 구별되지 않는다(ADR-072). 조건에서 사용자를 빼지 않고, 선곡 ID를 빼지도 않는다. 장면이 책의 최신 버전의 것인지는 보지 않는다. 옛 버전의 장면을 가리키는 기록도 그 장면의 ID를 그대로 돌려준다(고른 장면과 견주는 것은 `service`다). `scenes`, `book_versions`를 함께 읽지 않고, 행을 잠그지 않는다.
- **`find_embedding_model_id`는 SQL 한 문장이다.** `embedding_models`(`app/core/models.py`의 `EmbeddingModelModel`)에서 이름이 글자 그대로 같은 모델의 `id`를 돌려주고, 없으면 `None`이다. 이름의 대소문자를 바꾸거나 공백을 떼지 않는다. **부를 때마다 테이블을 읽는다.** 모델의 목록이나 찾은 결과를 저장소 객체, 모듈의 변수, 캐시에 담아 두지 않는다. SQL로 넣거나 뺀 모델이 다음 호출부터 반영되어야 한다(ADR-043). 데이터베이스가 담을 수 없는 이름(U+0000이나 짝이 없는 서로게이트가 든 문자열)은 문장을 보내지 않고 `None`이다. 데이터베이스의 오류를 `try`/`except`로 잡아 바꾸지 않는다(`app/music/repository.py`의 `_storable_text`와 같은 방식. 그 함수를 import하지 않고 이 파일에 둔다).
- **커밋하지 않는다.** `commit`, `rollback`, `begin`을 부르지 않는다. 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다(`app/core/database.py`). 서명이나 저장이 실패한 요청에서 선곡 기록이 한 줄도 남지 않으려면 저장소가 스스로 커밋하면 안 된다(ADR-072).
- **포트에 없는 기능을 두지 않는다.** 공개 메서드는 위의 셋뿐이다. 사용자 없이 선곡 ID만으로 찾는 기능, 기록을 나열하거나 지우는 기능을 만들지 않는다.
- **import.** 이 파일은 표준 라이브러리, `sqlalchemy`, `app.core`의 모듈(`database`, `models`, `ports`, `streaming`), `app.recommendation.models`만 import한다. `app.books`, `app.music`, `app.auth`, `app.admin`, `app.adapters`, `app.spotify`를 import하지 않는다(ADR-070, ADR-075).
- 모듈 독스트링에 이 저장소가 지키는 것(위의 항목)을 `app/music/repository.py`의 머리말과 같은 방식으로 적는다.

**선곡 ID와 후보 목록의 ID를 만드는 방법.** 아래는 이 레포의 SQLAlchemy, asyncpg, 통합 테스트용 PostgreSQL에서 확인한 사실이다.

- **`app/`에서 `uuid.uuid4()`를 쓸 수 없다.** `tests/core/test_security.py`의 `test_only_security_module_has_a_random_source`가 `app/` 아래에서 임의의 값을 만드는 곳을 `app/core/security.py` 한 파일로 묶어 두었고(`uuid.uuid1`, `uuid.uuid4`, `uuid.uuid7`, `secrets`, `random`, `os.urandom`을 모두 센다), 그 테스트는 이 Epic이 고칠 수 있는 테스트가 아니다. 그래서 두 ID는 **데이터베이스가 만든다.** `uuid.UUID`를 타입으로 쓰는 것은 세지 않는다.
- 선곡 ID는 `id`를 문장에 적지 않고 열의 기본값(`gen_random_uuid()`)에 맡긴 뒤 `RETURNING`으로 받는다.
- 후보 목록의 ID는 **한 문장 안에서 한 번만 만든 값을 모든 행이 함께 써야 한다.** 행마다 `func.gen_random_uuid()`를 적으면 행마다 다른 값이 들어간다(행 넷에 값 넷). 공통 테이블 식(CTE)으로 한 번 만든 값을 행마다 스칼라 서브쿼리로 읽으면 된다. 아래의 꼴은 문장이 하나이고, 한 호출의 모든 행이 같은 값을 가지며, 호출마다 값이 다른 것을 확인했다.

  ```python
  candidate_list = select(func.gen_random_uuid().label("id")).cte("candidate_list")
  list_id = select(candidate_list.c.id).scalar_subquery()
  statement = (
      insert(RecommendationModel)
      .values([{**row, "candidate_list_id": list_id} for row in rows])   # rows: 후보마다의 열과 값
      .returning(RecommendationModel.rank_idx, RecommendationModel.id)
  )
  ```

  이 문장은 `WITH candidate_list AS (SELECT gen_random_uuid() AS id) INSERT INTO recommendations (...) VALUES (...), (...) RETURNING ...`으로 나간다. 문장의 글자가 `INSERT`가 아니라 `WITH`로 시작하므로, 테스트는 "`INSERT`로 시작한다"가 아니라 "문장이 하나이고 그 안에 `INSERT INTO recommendations`가 있다"로 본다. 같은 결과를 내는 다른 한 문장의 꼴을 써도 된다.
- 여러 행의 `values([...])`는 모든 행의 사전이 같은 키를 가져야 한다. 그래서 임베딩의 행에도 서비스의 열을 `fields_from_refs(())`로 담고, 지정 곡의 행에도 `track_id`, `segment_id`, `similarity`를 `None`으로 담는다.
- `insert(...).values([])`처럼 빈 목록을 넘기면 SQLAlchemy가 `INSERT ... DEFAULT VALUES`를 보내 `NOT NULL` 위반이 난다. 빈 목록은 문장을 만들기 전에 가린다.
- 테이블에 없는 열 이름을 값의 키로 담으면 SQLAlchemy가 `CompileError: Unconsumed column names: <이름>`으로 거부한다. 등록표에 줄만 더하고 열을 더하지 않았을 때 저장이 실패하는 것은 이 동작 덕분이다. 키를 테이블의 열로 걸러 내면 이 실패가 사라진다.
- 한 문장에 담는 매개변수의 수는 후보의 수에 비례한다. 후보는 지정 곡 몇 개와 `RECOMMENDATION_TOP_K`개(기본 `10`)이므로 이 step에서는 문장을 나누지 않는다.

### 테스트 도우미 — `tests/support/recommendation.py`에 더할 것

```python
async def add_normal_users(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, UUID]: ...        # {"reader": READER_ID, "other": OTHER_ID}
```

- "정상 상태"의 두 사용자를 `users`에 SQL로 넣고 커밋한다. `reader`는 ID가 step 11의 `READER_ID`, 이메일이 `reader@example.com`이고, `other`는 ID가 `OTHER_ID`, 이메일이 `other@example.com`이다. `google_sub`는 서로 다른 아무 값이다. 그래서 가짜를 쓰는 테스트와 실제 데이터베이스를 쓰는 테스트가 같은 사용자 ID를 쓴다.
- 두 번 불러도 오류가 나지 않고 같은 값을 돌려준다. 허용 목록(`allowed_emails`)과 로그인 상태는 넣지 않는다(경로를 부르는 뒤의 step이 필요할 때 더한다).
- 이 step의 통합 테스트는 "정상 상태"를 `save_normal_books`(step 12), `save_normal_tracks`(step 13), `add_normal_users`로 만든다. 장면의 ID는 `StoredBooks.scene_ids`, 구간의 ID는 `StoredTracks.segment_ids`, 모델의 ID는 `model_ids`에서 꺼낸다. 책, 곡, 모델의 값을 이 step의 테스트 파일에서 다시 만들지 않는다. testcase.md의 `new4`는 `add_embedding_models(session_factory, [("new4", 4)])`로 넣는다.
- 도우미의 약속은 `tests/support/test_recommendation.py`에 더해 확인한다(`@pytest.mark.integration`). 넣은 뒤 `users`의 행이 둘이고 ID와 이메일이 위와 같은지를 SQL로 본다.

### 테스트

곡 ID는 `tests/support/streaming.py`의 `ID1`, `ID2`를, 가짜 서비스는 같은 파일의 `add_fake_service`와 `fake_ref`를 쓴다. 같은 값과 가짜 서비스의 줄을 테스트 파일에 다시 선언하지 않는다.

**`tests/recommendation/test_models.py` (새 파일, `integration`)**

`tests/music/test_models.py`와 step 7의 `tests/books/test_models_reading_progress.py`의 방식을 따른다. 그 파일들의 도우미(`execute`, `rejection`, `execute_autocommit` 등)는 import해서 쓴다. 이 파일의 테스트는 `RecommendationRepository`를 쓰지 않고 선곡 기록의 행을 SQL로 넣는다(모델의 테스트가 저장소의 결함에 가려지지 않게 한다). 이 파일의 맨 위에 이 step이 만든 리비전의 ID를 상수로 둔다.

```python
RECOMMENDATIONS_REVISION = "<이 step이 만든 리비전의 ID>"   # 뒤의 step의 마이그레이션 테스트가 가져다 쓴다
```

`reading_progress`의 리비전 ID는 step 7의 테스트 파일이 상수로 두었다. 그 이름을 확인해 import한다(그 파일에 상수가 없으면 그 리비전 파일의 `revision` 값을 이 파일에 상수로 적는다).

- **TC-6.4.7 — 컬럼과 인덱스.** 마이그레이션한 데이터베이스(`db_engine`)에서 본다.
  - `recommendations`의 컬럼이 정확히 위 표의 열둘이고, 타입이 표와 같다(`information_schema.columns`). `similarity`는 `double precision`이다.
  - `NULL`을 받는 컬럼이 정확히 `track_id`, `segment_id`, `similarity`, `spotify_track_id` 넷이다. 컬럼의 집합을 "같음"으로 견준다.
  - 이 테이블의 인덱스가 정확히 둘이다(`pg_indexes`). 기본 키의 것과 `(candidate_list_id, rank_idx)`의 유니크다. 유니크 인덱스의 컬럼이 그 둘이고 그 순서인지도 본다.
  - `id`와 `created_at`을 적지 않고 넣은 행에 두 값이 채워져 있다.
- **TC-6.4.7 — 되돌리기.** `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 동기 테스트로 둔다(Alembic 명령이 `asyncio.run()`을 부른다).
  1. 끝까지 올린다(`head`). 사용자 하나, 장면이 있는 책 하나(`tests/books/test_models.py`의 `insert_book_with_contents`), 그 둘의 `reading_progress` 행 하나, 그 사용자와 그 책의 장면을 가리키는 `designated` 선곡 기록 하나를 SQL로 넣고 상태를 읽는다.
  2. 이 테이블을 만든 리비전(`RECOMMENDATIONS_REVISION`)까지 내리고 상태를 읽는다.
  3. 한 단계 더(`reading_progress`의 리비전으로) 되돌리고 상태를 읽는다.
  4. 다시 끝까지 올리고 상태를 읽는다.
  - 1의 상태에는 `recommendations`가 있다.
  - **3의 상태는 2의 상태와 견주어 `recommendations` 하나만 없다.** 이 둘은 `public` 스키마의 테이블 전체를 읽어 "2의 테이블 집합이 3의 테이블 집합에 `recommendations`를 더한 것과 같다"로 견준다(이 리비전 아래에는 뒤의 step이 더하는 테이블이 없으므로, 뒤의 step이 테이블을 더해도 이 단언은 그대로다). 3의 상태에서 `reading_progress`, `users`, `books`, `scenes`, `tracks`, `embedding_models`가 있고, 넣어 둔 사용자와 책과 `reading_progress`의 행, `embedding_models`의 행, `vector` 확장이 그대로다.
  - 4의 상태는 테이블 집합이 1과 같고, `recommendations`의 컬럼이 1과 같으며, 앞에서 넣은 사용자와 책과 `reading_progress`의 행이 그대로다.
  - 이 리비전의 `down_revision`이 `reading_progress`의 리비전인지 본다(Alembic의 `ScriptDirectory`로 읽는다).
  - **"head가 이 리비전이다"라고 단언하지 않고, head의 테이블 집합을 글자로 적어 견주지 않는다.** 뒤의 step이 리비전과 테이블(`spotify_connections`)을 더해도 이 테스트를 고치지 않고 통과해야 한다.
- **TC-6.4.8 — 제약.** "정상 상태"를 만든 뒤 SQL로 행을 하나씩 넣어 본다. 값은 실제로 있는 사용자(`reader`), 장면(`s1`), 모델(`m4`), 곡(`track_a`), 구간(`a1`)의 ID를 쓰고, 케이스가 말한 한 곳만 바꾼다. 그래야 거부된 이유가 그 제약 하나다. 거부될 때에는 위반의 종류(asyncpg의 예외 클래스)와 제약의 이름을 본다.
  - 맞는 `embedding` 행(곡, 구간, 유사도가 있고 `spotify_track_id`가 없다)과 맞는 `designated` 행(`spotify_track_id`가 `ID1`이고 곡, 구간, 유사도가 없다)은 들어간다. 두 행의 `candidate_list_id`는 서로 다르게 준다.
  - `selection_reason`이 `random`인 행은 `CHECK` 위반이다(값의 제약과 뽑힌 이유별 제약이 함께 걸리므로, 이름은 둘 가운데 하나면 된다).
  - `rank_idx`가 `-1`인 행은 `rank_idx`의 `CHECK` 위반이고, `0`은 받는다.
  - 이미 있는 행과 `candidate_list_id`와 `rank_idx`가 모두 같은 행은 유니크 위반이다. `candidate_list_id`가 같고 `rank_idx`가 다른 행, `rank_idx`가 같고 `candidate_list_id`가 다른 행은 받는다.
  - `embedding_model_id`가 `NULL`인 행은 `NOT NULL` 위반이다. `embedding` 행과 `designated` 행으로 각각 본다. `user_id`, `scene_id`, `candidate_list_id`, `rank_idx`, `selection_reason`을 `NULL`로 넣은 행도 각각 거부된다.
  - `embedding`인데 `track_id`가 없는 행, `segment_id`가 없는 행, `similarity`가 없는 행은 각각 뽑힌 이유별 `CHECK` 위반이다. `embedding`인데 `spotify_track_id`가 있는 행도 같다.
  - `designated`인데 `spotify_track_id`가 없는 행은 뽑힌 이유별 `CHECK` 위반이다. `designated`인데 `track_id`가 있는 행, `segment_id`가 있는 행, `similarity`가 있는 행도 각각 같다. 매개변수로 옮겨 열 가지를 하나씩 본다.
  - `CHECK` 제약이 정확히 셋인지 본다(`pg_constraint`에서 이 테이블의 `contype = 'c'`인 제약의 이름).
  - 없는 사용자, 없는 장면, 없는 모델, 없는 곡, 없는 구간을 가리키는 행은 각각 외래 키 위반이다.
  - `similarity`에 `0.8`을 넣고 읽으면 정확히 `0.8`이다(`REAL`이면 `0.800000011920929`가 읽힌다).
- **TC-6.4.9 — 지우기.** "정상 상태"에 모델 `new4`(벡터가 하나도 없다)를 더하고, SQL로 선곡 기록 둘을 넣는다. `reader`가 `s1`에서 `track_a`의 `a1`을 `m4`로 받은 `embedding` 기록과, `reader`가 `t1`에서 `new4`로 받은 `designated` 기록(`spotify_track_id`는 `ID1`)이다.
  - 아래 다섯 문장을 하나씩 실행하면 **모두 `recommendations`의 외래 키 위반으로 실패한다.** 위반한 제약의 이름까지 본다. 이름은 `Base`의 이름 규칙에서 나온다.

    | 지우는 것 | 위반하는 제약 |
    | --- | --- |
    | `users`의 `reader` | `fk_recommendations_user_id_users` |
    | `books`의 `book_a`(`BOOK_A`) | `fk_recommendations_scene_id_scenes` |
    | `tracks`의 `track_a` | `fk_recommendations_track_id_tracks`(확인한 값이다. 곡을 지우면 그 구간도 함께 지워지려 하므로 `fk_recommendations_segment_id_track_segments`여도 된다) |
    | `track_segments`의 `a1` | `fk_recommendations_segment_id_track_segments` |
    | `embedding_models`의 `new4` | `fk_recommendations_embedding_model_id_embedding_models` |

  - 실패한 뒤에 아무것도 지워지지 않았다. `users`, `books`, `scenes`, `tracks`, `track_segments`, `embedding_models`, `recommendations`의 행의 수가 그대로다.
  - 선곡 기록 둘을 지운 뒤 같은 문장들을 다시 실행하면 오류가 없고, `book_a`, `track_a`(와 그 구간 `a1`), `new4`, `reader`가 없어진다.
  - **모델의 삭제는 반드시 벡터가 없는 `new4`로 시험한다.** 벡터가 있는 `m4`로 하면 `scene_embeddings`와 `segment_embeddings`의 외래 키가 대신 막아 주므로, 선곡 기록의 외래 키에 `CASCADE`가 걸려 있어도 실패해서 이 케이스가 되지 않는다.

**`tests/recommendation/test_models_streaming.py` (새 파일, `unit`)**

데이터베이스를 쓰지 않는다. `integration` 표시를 붙이지 않는다.

- **TC-6.4.13 (모델 쪽).** 등록표의 필드 가운데 `RecommendationModel`의 테이블에 같은 이름의 열이 없는 것을 돌려주는 함수를 이 테스트 파일에 따로 둔다(`streaming_fields()`와 `RecommendationModel.__table__`의 열 이름을 견준다). 지금의 표에서는 그 결과가 비어 있다. 표에 가짜 서비스를 더하면 그 결과가 `("fake_track_id",)`다. 찾는 함수가 놓치지 않는다는 것을 가짜 서비스로 먼저 확인하는 것이다. 표를 되돌리면 다시 비어 있다. 가짜 서비스는 `with monkeypatch.context() as scoped:` 안에서 `add_fake_service(scoped)`로 더하고, 블록을 나오면 표가 되돌려진다.
- `app/recommendation/models.py`가 import하는 것 가운데 `app`으로 시작하는 이름이 모두 `app.core.models`로 시작한다(`tests/support/imports.py`의 `imported_modules`. 이 도우미는 `from a.b import c`를 `a.b`와 `a.b.c`로 센다).

**`tests/recommendation/test_repository.py` (새 파일, `integration`)**

`RecommendationRepository(session)`을 `db_session_factory`의 세션으로 만들어 부른다. 저장된 값은 저장소를 거치지 않고 SQL로 읽는다. "정상 상태"는 위의 도우미 셋으로 만들어 커밋해 둔다.

- **TC-6.4.10.** 한 세션에서 `reader`, `s2`, `m4`와 후보 넷을 순서대로 넘겨 저장한다. 후보는 `DesignatedCandidate((StreamingTrackRef("spotify", ID1),))`, `DesignatedCandidate((StreamingTrackRef("spotify", ID2),))`, `EmbeddingCandidate("track_b", <b1의 ID>, 1.0)`, `EmbeddingCandidate("track_a", <a2의 ID>, 0.8)`이다. 같은 것을 한 번 더 저장한다. 그동안 보낸 문장과 커밋을 기록한다(`recorded_statements`, `recorded_commits`). 행은 **같은 세션으로** SQL로 읽는다(아직 커밋하지 않았다).
  - 한 번 저장할 때마다 행이 넷 늘어난다. 돌려준 선곡 ID가 넷이고 서로 다르며, 순서대로 `rank_idx`가 `0`, `1`, `2`, `3`인 행의 `id`다.
  - 한 호출의 네 행은 `candidate_list_id`가 같고, `user_id`, `scene_id`, `embedding_model_id`가 넘긴 값이다. 지정 곡의 두 행에도 `embedding_model_id`가 `m4`의 ID다.
  - 지정 곡의 두 행은 `selection_reason`이 `designated`, `spotify_track_id`가 `ID1`, `ID2`이고 `track_id`, `segment_id`, `similarity`가 `NULL`이다. 임베딩의 두 행은 `selection_reason`이 `embedding`, 곡과 구간과 유사도가 넘긴 값(`1.0`, `0.8`. 같음으로 견준다)이고 `spotify_track_id`가 `NULL`이다. 행을 통째로 견준다.
  - 둘째 저장의 `candidate_list_id`는 첫째와 다르고, 둘째 저장의 선곡 ID 넷은 첫째의 것과 겹치지 않는다.
  - 저장은 호출마다 SQL **한 문장**이고 그 문장에 `INSERT INTO recommendations`가 있다. 후보가 하나일 때와 서른 개일 때에도 한 문장이다(서른 개는 같은 구간을 가리키는 임베딩 후보를 되풀이해 만들어도 된다).
  - 그동안 커밋이 한 번도 없다. 커밋하지 않고 세션을 되돌린(`rollback`) 뒤 **다른 세션으로** 보면 `recommendations`에 행이 없다.
- **섞인 순서.** 후보를 임베딩, 지정 곡, 임베딩, 지정 곡의 순서로 넘기면 `rank_idx`가 받은 자리 그대로이고(`0`과 `2`가 `embedding`, `1`과 `3`이 `designated`), 돌려준 ID의 순서도 받은 순서다.
- **빈 목록.** `candidates`가 비어 있으면 빈 목록을 돌려주고, 보낸 문장이 없으며, 행이 생기지 않는다.
- **TC-6.4.11.** `reader`가 `s2`에서 받은 기록(위의 넷)과 `reader`가 `s1`에서 받은 기록 하나, `reader`가 옛 버전의 장면 `old`에서 받은 기록 하나를 저장소로 넣고 커밋한다.
  - `s2`의 선곡 ID(지정 곡의 것과 임베딩의 것을 각각)를 `reader`로 찾으면 `s2`의 장면 ID(`StoredBooks.scene_ids["s2"]`)다. `s1`의 선곡 ID는 `s1`의 장면 ID이고, `old`의 선곡 ID는 `old`의 장면 ID다.
  - 같은 선곡 ID를 `other`로 찾으면 `None`이다. 저장소에 없는 UUID(`uuid.uuid5` 같은 고정한 값)를 `reader`로 찾아도 `None`이다. 두 결과가 같다.
  - 찾기는 호출마다 SQL 한 문장이고, `SELECT`이며 행을 잠그지 않는다(`locks_rows`).
- **TC-6.4.12.** **같은 저장소 객체로** 차례로 찾는다. `m4`는 그 모델의 ID(`model_ids["m4"]`)이고, `none-model`은 `None`이며, `new4`는 아직 `None`이다. SQL로 `new4`를 넣은 뒤 `new4`를 찾으면 그 모델의 ID다. 다시 찾은 `m4`도 처음과 같다. 마이그레이션이 넣은 `muq-mulan`도 찾는다.
  - `M4`(대문자)와 앞에 공백을 붙인 ` m4`는 `None`이다.
  - U+0000이 든 이름은 `None`이고 보낸 문장이 없다. 그 뒤에 같은 세션으로 `m4`를 찾으면 정상으로 찾는다(앞의 호출이 트랜잭션을 망가뜨리지 않았다).
  - 찾기는 호출마다 SQL 한 문장이다.
- **등록표를 따른다.** `with monkeypatch.context() as scoped:` 안에서 `add_fake_service(scoped)`로 표에 가짜 서비스를 더한 채 `DesignatedCandidate((StreamingTrackRef("spotify", ID1), fake_ref("f123")))`을 저장하면 예외가 나고, 예외의 문구에 `fake_track_id`가 있으며, `recommendations`에 행이 생기지 않는다(이 테이블에 그 열이 없다). 블록을 나와 표가 되돌려진 뒤 새 세션으로 같은 후보를 저장하면 들어가고, 그 행의 `spotify_track_id`가 `ID1`이다(표에 없는 서비스의 쌍은 담지 않는다). `monkeypatch.undo()`는 쓰지 않는다. `clean_db`가 같은 `monkeypatch`로 바꿔 둔 `DATABASE_URL`까지 되돌린다.
- **삼키지 않는다.** 쌍이 없는 `DesignatedCandidate(refs=())`를 저장하면 무결성 오류(`IntegrityError`)가 올라온다. `users`에 없는 사용자 ID로 저장해도 무결성 오류가 올라온다.
- **import와 글자.** `imported_modules`로 `app/recommendation/repository.py`의 import를 본다. `app`으로 시작하는 이름이 모두 `app.core.`이나 `app.recommendation.models`로 시작하고, `app.books`, `app.music`, `app.auth`, `app.admin`, `app.adapters`, `app.spotify`로 시작하는 이름이 없다. 파일의 내용에 `spotify`라는 글자가 없다. `RecommendationRepository`의 공개 메서드가 포트의 셋과 같다(`tests/core/test_ports.py`의 `public_methods`와 같은 방식).

**`tests/core/test_ports.py`에 더할 것**

- `RecommendationRepository`가 `RecommendationStore`를 만족하고(타입을 적은 대입), `get_recommendation_repository`가 `RecommendationRepository`를 만든다. 세 메서드가 코루틴 함수다. `MusicRepository`와 `MusicStore`를 보는 기존 테스트와 같은 방식이다. 기존 단언은 고치지 않는다.

## Acceptance Criteria

```bash
uv run pytest tests/recommendation tests/core/test_ports.py tests/support/test_recommendation.py -v
uv run pytest tests/books/test_models_reading_progress.py tests/music/test_models.py tests/books/test_models.py tests/core/test_streaming.py tests/core/test_security.py -v   # 앞 리비전의 테스트와 구조 테스트가 고치지 않은 채 통과하는지
scripts/compose-smoke.sh    # 마이그레이션을 더했다. compose의 migrate가 새 리비전까지 올라가야 한다(docs/DEVELOPMENT.md 2절).
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 마이그레이션을 되돌릴 수 없어도(`downgrade`가 비어 있거나 실패), `downgrade`가 `reading_progress`나 다른 테이블을 함께 지워도, `embedding_models`의 행을 지워도 초록이면 TC-6.4.7이 틀렸다(되돌리기 전과 뒤의 테이블 집합을 "같음"으로 견준다).
- 인덱스를 하나 더해도(예: `user_id`나 `scene_id`의 인덱스), `(candidate_list_id, rank_idx)`의 유니크를 빼도 초록이면 TC-6.4.7이 틀렸다(인덱스의 수를 "둘"로 견준다).
- `embedding_model_id`나 `candidate_list_id`가 `NULL`을 받아도, `similarity`가 `real`이어도 초록이면 TC-6.4.7이 틀렸다(`NULL`을 받는 컬럼의 집합을 "정확히 이 넷"으로 견준다).
- 뽑힌 이유별 `CHECK`에서 한쪽 갈래를 빼도(`designated`에 구간이 붙은 행이 들어간다), "있어야 한다"만 적고 "없어야 한다"를 빼도(`embedding`인데 `spotify_track_id`가 있는 행이 들어간다), 세 값 가운데 하나만 검사해도 초록이면 TC-6.4.8이 틀렸다. 열 가지 행을 하나씩 본다.
- 거부되었다는 것만 보고 위반의 종류와 제약의 이름을 보지 않아, 다른 이유(없는 구간을 가리켜 난 외래 키 위반)로 거부된 것까지 통과시켜도 초록이면 TC-6.4.8이 틀렸다.
- 외래 키 다섯 가운데 하나에라도 `ON DELETE CASCADE`를 걸어도 초록이면 TC-6.4.9가 틀렸다. 다섯 문장은 각각 외래 키 하나를 가린다(하나에 `CASCADE`를 걸면 그 문장만 성공한다). 모델의 삭제를 벡터가 있는 `m4`로 시험해도 초록이면 틀렸다.
- 후보마다 `INSERT`를 보내도(`executemany`도 행마다 센다), 지정 곡과 임베딩을 두 문장으로 갈라 넣어도, 후보 목록의 ID를 만드는 문장을 따로 보내도 초록이면 TC-6.4.10이 틀렸다.
- 한 호출의 행마다 `candidate_list_id`가 달라도, 두 호출의 `candidate_list_id`가 같아도 초록이면 TC-6.4.10이 틀렸다.
- 돌려준 선곡 ID의 순서가 `rank_idx`와 어긋나도, 뽑힌 이유별로 모아 넣어 섞인 순서에서 `rank_idx`가 받은 자리와 달라도 초록이면 TC-6.4.10과 "섞인 순서"의 테스트가 틀렸다.
- 지정 곡의 행에 `embedding_model_id`가 빠지거나 다른 값이어도, 임베딩의 행에 `spotify_track_id`가 들어가도 초록이면 TC-6.4.10이 틀렸다(행을 통째로 견준다).
- 저장소가 스스로 커밋해도 초록이면 TC-6.4.10이 틀렸다(되돌린 뒤에 행이 남으면 실패해야 한다).
- 저장한 것을 저장소로만 다시 읽어 견주면, 저장과 읽기가 함께 틀려도 초록이다. 행은 SQL로 읽는다.
- `find_scene_id`가 사용자를 조건에 넣지 않아 `other`에게도 장면을 돌려줘도, 선곡 ID를 보지 않고 그 사용자의 아무 기록의 장면을 돌려줘도(`s1`의 ID에 `s2`의 장면), 옛 버전의 장면을 가리키는 기록을 `None`으로 바꿔도 초록이면 TC-6.4.11이 틀렸다.
- 모델의 목록이나 "없음"이라는 결과를 저장소 객체에 담아 두어, SQL로 넣은 `new4`를 찾지 못해도 초록이면 TC-6.4.12가 틀렸다(넣기 전에 한 번 찾아 `None`을 받은 뒤, 같은 객체로 다시 찾는다).
- 표에 줄을 더하면서 열을 더하지 않았는데 초록이면 TC-6.4.13이 틀렸다(가짜 서비스를 더했을 때 찾는 함수가 `fake_track_id`를 돌려줘야 한다). 찾는 함수가 등록표가 아니라 `"spotify_track_id"`라는 글자를 직접 찾아도 틀렸다.
- 저장소가 등록표를 거치지 않고 서비스의 열을 이름으로 직접 채워도, `fields_from_refs`의 키를 테이블의 열로 걸러 가짜 서비스의 ID를 조용히 버려도 초록이면 "등록표를 따른다"의 테스트가 틀렸다. `app/recommendation/repository.py`에 `spotify_track_id`를 주석으로라도 적었는데 초록이면 step 1의 구조 테스트(TC-6.1.13)가 틀렸다. 그 테스트를 고치지 말고 `blocked`로 멈춘다.
- 저장소가 `uuid.uuid4()`로 ID를 만들었는데 초록이면 `tests/core/test_security.py`의 구조 테스트가 틀렸다. 그 테스트를 고치지 말고 `blocked`로 멈춘다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. `scripts/compose-smoke.sh`는 Docker가 필요하고 이미지를 빌드하느라 몇 분이 걸린다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (모델 클래스의 이름, `CHECK` 셋과 유니크 제약과 외래 키 다섯의 이름, 마이그레이션 파일의 이름과 revision과 `down_revision`, 테스트 파일의 상수 `RECOMMENDATIONS_REVISION`, `RecommendationRepository`의 세 기능과 `get_recommendation_repository`, 저장이 보내는 문장의 모양과 두 ID를 만드는 방법, `tests/support/recommendation.py`에 더한 `add_normal_users`, `tests/core/test_ports.py`에 더한 것, 새 테스트 파일의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/recommendation/scene_choice.py`, `service.py`, `router.py`, `schemas.py`를 만들지 마라. `app/main.py`를 고치지 마라. 이유: 장면 선택, `service`, 경로는 이후 step의 일이며, 한 step은 한 층만 다룬다.
- `recommendations`에 인덱스, 표에 없는 컬럼, 다른 서비스를 위한 열을 더하지 마라. `candidate_list_id`를 담는 테이블을 만들지 마라. 이유: 테이블은 `docs/ARCHITECTURE.md` 6절과 ADR-071 그대로이고, 지금의 조회는 기본 키로만 찾는다. 쓰이지 않는 열은 검증되지 않은 채 남는다(ADR-075).
- 선곡 기록의 외래 키에 `ON DELETE CASCADE`를 걸지 마라. 이유: 선곡 기록은 평가의 원본이다. 책이나 곡을 지울 때 기록이 조용히 사라지는 것보다 지우는 문장이 실패해야 한다(ADR-071).
- `app/` 아래에서 `uuid.uuid4()`, `secrets`, `random`으로 ID를 만들지 마라. `tests/core/test_security.py`를 고치지 마라. 이유: `app/`에서 임의의 값을 만드는 곳은 `app/core/security.py` 하나로 묶여 있고, 그 테스트는 이 Epic이 고칠 수 있는 목록에 없다. 두 ID는 데이터베이스가 만든다.
- 저장을 두 문장 이상으로 나누지 마라. 이유: 위치 알림이 관문 뒤에 보내는 문장은 `play`에서 여섯 개 이하이고, 저장의 몫은 한 문장이다.
- 저장소에서 `commit()`이나 `rollback()`을 부르지 마라. 이유: 트랜잭션의 끝은 요청의 데이터베이스 세션이 정한다. 저장소가 커밋하면 서명이나 저장이 실패한 요청의 기록이 남는다(ADR-072).
- `app/recommendation/repository.py`에 `spotify_track_id`나 서비스의 이름을 적지 마라(주석과 독스트링도). 등록표의 변수를 직접 가져오거나 표에서 만든 값을 담아 두지 마라. 이유: 필드 이름은 등록표, `schemas` 파일, `models` 파일에만 적고, 표는 부를 때마다 읽는다(ADR-075).
- `app/recommendation/`에서 `app/books/`, `app/music/`, `app/auth/`, `app/spotify/`, `app/adapters/`를 import하지 마라. 이유: 기능 폴더는 서로 import하지 않는다. 외래 키는 테이블의 이름으로 적고, 임베딩 모델의 테이블은 `app/core/models.py`에 있다.
- `find_scene_id`의 조건에서 사용자를 빼거나, 사용자 없이 선곡 ID만으로 찾는 기능을 더하지 마라. 이유: 다른 사용자의 선곡 ID는 없는 것과 구별되지 않아야 한다(ADR-072).
- 등록된 모델의 목록이나 찾은 결과를 메모리에 담아 두지 마라. 이유: 모델은 SQL로 넣고 빼며, 다음 요청부터 반영되어야 한다(ADR-043).
- 저장소에서 사용자, 장면, 곡, 구간이 있는지를 먼저 읽어 확인하거나, 데이터베이스의 오류를 `try`/`except`로 잡아 바꾸지 마라. 이유: 저장의 문장이 늘고, 실패한 문장은 그 트랜잭션의 뒤 문장을 모두 실패시키며, 넓게 잡은 예외는 다른 오류까지 숨긴다(ADR-054).
- `app/core/ports.py`의 `RecommendationStore`와 그 레코드를 고치지 마라. 이유: 이후 step의 `service`와 가짜가 이 선언에 맞춰져 있다. 선언이 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- 기존 마이그레이션 파일을 고치지 마라. 마이그레이션에서 다른 테이블이나 행을 바꾸지 마라. 이유: 이미 적용된 리비전을 바꾸면 이미 올린 데이터베이스와 어긋나고, 되돌렸을 때 이 테이블만 없어져야 한다.
- 함께 쓰는 테스트 데이터베이스(`clean_db`)에서 마이그레이션을 내리지 마라. 이유: 도중에 실패하면 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨진다. 새로 만든 데이터베이스에서 한다.
- step 7이 만든 테스트(`tests/books/test_models_reading_progress.py`)와 앞 Epic의 마이그레이션 테스트를 고치지 마라. `tests/core/test_ports.py`에는 단언을 더하기만 하고, `tests/conftest.py`에는 `MODEL_MODULES`에 한 줄을 더하기만 한다. 이유: 고칠 수 있는 테스트의 목록은 Epic 문서가 정한다. 그 밖의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춘다.
- `tests/support/recommendation.py`에 이미 있는 상수, 가짜, 도우미의 값과 동작을 바꾸지 마라. 이유: 앞 step의 테스트가 그것에 기댄다. `add_normal_users`를 더하기만 한다.
- `docs/` 아래의 문서와 `README.md`를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐고, 선곡 기록을 지우는 SQL을 README에 적는 일은 뒤의 step이다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- Spotify 트랙 ID를 지어내지 마라. 테스트에는 `tests/support/streaming.py`의 `ID1`, `ID2`만 쓰고, 그 값과 가짜 서비스의 줄을 테스트 파일에 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트에서 R2, Spotify, 그 밖의 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 행을 통째로 견주던 것을 "행이 있다"로, 인덱스가 "둘"인 것을 "둘 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
