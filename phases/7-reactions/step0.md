# Step 0: playback-models

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-7/E7-reactions.md` — "못 박을 것 (Epic 전역)"에서 테이블, 인덱스, 마이그레이션, `spotify_track_id`와 `spotify`라는 글자를 적는 곳, 의존 방향에 관한 항목. 그리고 S7.1의 T7.1.1과 "못 박을 것"
- `docs/backlog/epic-7/testcase.md` — 문서 머리의 "정상 상태"와 `ID1`, `ID2`, 그리고 TC-7.1.1 ~ TC-7.1.4
- `docs/ADR.md` — **ADR-077**(세 테이블의 열과 제약, 멱등하게 바꾸는 방법), **ADR-075**(등록표와 `streaming_service`), **ADR-071**(`recommendations`의 외래 키에는 `CASCADE`를 걸지 않는다. 이 step의 테이블은 반대다), **ADR-022**(싫어요는 구간 단위)
- `app/core/models.py` — `Base`, 제약의 이름을 짓는 규칙(`NAMING_CONVENTION`)
- `app/recommendation/models.py` — 모델이 다른 폴더의 테이블을 이름으로 가리키는 방식, `CheckConstraint`에 이름을 붙이는 방식, `id`와 `created_at`의 `server_default`, 모듈 독스트링
- `app/books/models.py`의 `ReadingProgressModel` — 외래 키에 `ondelete="CASCADE"`를 거는 방식
- `app/core/streaming.py` — 등록표의 서비스 이름(`streaming_services()`)
- `migrations/versions/807593aff587_create_spotify_connections_table.py`와 `migrations/versions/d659ba6d81f2_create_recommendations_table.py` — 리비전 파일의 모양(모델을 import하지 않음, `op.f(...)`로 적은 제약의 이름, `downgrade`)
- `migrations/env.py`, `tests/conftest.py` — `MODEL_MODULES`, `clean_db`, `db_engine`, `db_session_factory`
- `tests/recommendation/test_models.py` — **전체를 읽는다.** 이 step의 테스트가 그대로 따를 본보기다. 컬럼과 인덱스를 보는 방법, 새 데이터베이스에서 올리고 내리는 방법(`schema_state`, 테이블 집합의 비교), 제약 위반을 종류와 이름으로 보는 방법(`rejection`, `Violation`), 지우기를 보는 방법
- `tests/spotify/test_models.py` — 가장 최근에 더한 리비전의 테스트. `SPOTIFY_CONNECTIONS_REVISION` 상수
- `tests/books/test_models.py` — `execute`, `execute_autocommit`, `rejection`, `Violation`
- `tests/support/recommendation.py` — `add_normal_users`, `save_normal_books`, `save_normal_tracks`, `StoredBooks`, `StoredTracks`, `READER_ID`, `OTHER_ID`, `M4`
- `tests/support/streaming.py` — `ID1`, `ID2`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

반응 기록의 세 테이블 `playback_events`, `likes`, `dislikes`의 모델과, 그 셋을 만드는 마이그레이션 하나를 만든다. 저장소, `service`, 경로는 뒤의 step이 만든다.

이 step의 테스트는 통합 테스트다(`@pytest.mark.integration`). testcontainers가 Docker로 PostgreSQL을 띄우므로 **Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.**

이 step은 RED 커밋을 남기지 않는다. `docs/DEVELOPMENT.md` 4.2절의 선언 파일(`models.py`)과 그 마이그레이션만 만드는 step이기 때문이다. 다만 테스트를 먼저 쓰고, 모델과 마이그레이션이 없는 상태에서 테스트가 실패하는 것을 눈으로 본 뒤에 만든다.

### `app/playback/__init__.py`, `app/playback/models.py` (새 파일)

`app/playback/`에는 지금 `.gitkeep`만 있다. 빈 `__init__.py`를 만들고 `.gitkeep`은 지운다. `tests/playback/`은 새 폴더이며, `tests/` 아래의 다른 폴더와 같이 `__init__.py`를 두지 않는다.

```python
class PlaybackEventModel(Base):
    __tablename__ = "playback_events"

class LikeModel(Base):
    __tablename__ = "likes"

class DislikeModel(Base):
    __tablename__ = "dislikes"
```

스키마는 `docs/ARCHITECTURE.md` 6절의 그림과 ADR-077 그대로다. 컬럼은 아래와 같고, 순서도 이대로 둔다.

**`playback_events`** (다섯 열)

| 컬럼 | 타입 | 제약 |
| --- | --- | --- |
| `id` | `uuid` | 기본 키. 기본값이 데이터베이스의 `gen_random_uuid()`다(`server_default`) |
| `recommendation_id` | `uuid` | `NOT NULL`. `recommendations.id`로 가는 외래 키, `ON DELETE CASCADE` |
| `type` | `text` | `NOT NULL`. `CHECK (type IN ('started', 'completed', 'liked', 'unliked', 'disliked', 'undisliked'))` |
| `position_ms` | `integer` | `NOT NULL`. `CHECK (position_ms >= 0)` |
| `created_at` | `timestamptz` | `NOT NULL`. 기본값이 데이터베이스의 `now()`다(`server_default`) |

**`likes`** (여섯 열)

| 컬럼 | 타입 | 제약 |
| --- | --- | --- |
| `id` | `uuid` | 기본 키. 기본값 `gen_random_uuid()` |
| `user_id` | `uuid` | `NOT NULL`. `users.id`로 가는 외래 키, `ON DELETE CASCADE` |
| `track_id` | `text` | `NULL`이 될 수 있다. `tracks.id`로 가는 외래 키, `ON DELETE CASCADE` |
| `streaming_service` | `text` | `NULL`이 될 수 있다 |
| `streaming_track_id` | `text` | `NULL`이 될 수 있다 |
| `created_at` | `timestamptz` | `NOT NULL`. 기본값 `now()` |

**`dislikes`** (여섯 열) — `likes`와 같고, `track_id` 대신 `segment_id`(`uuid`, `NULL`이 될 수 있다, `track_segments.id`로 가는 외래 키, `ON DELETE CASCADE`)를 둔다.

못 박을 것:

- **`NULL`을 받는 컬럼은 여섯뿐이다.** `likes`의 `track_id`, `streaming_service`, `streaming_track_id`와 `dislikes`의 `segment_id`, `streaming_service`, `streaming_track_id`다. 나머지는 모두 `NOT NULL`이다.
- **`id`와 `created_at`은 데이터베이스가 채운다.** `app/`에서 임의의 값을 만드는 곳은 `app/core/security.py` 하나이며, `tests/core/test_security.py`가 그것을 본다. 모델에 파이썬 쪽 기본값(`default=uuid.uuid4`)을 두지 않는다.
- **`CHECK`는 테이블마다 둘이다.** 이름은 아래와 같이 붙이고, 실제 이름은 `Base`의 규칙(`ck_<테이블>_<이름>`)을 따른다.
  - `playback_events`: `type_allowed`(여섯 값), `position_ms_nonnegative`(0 이상)
  - `likes`, `dislikes`: `one_target`, `streaming_service_allowed`
- **`type`은 글자 그대로 여섯 값이다.** 대소문자를 가리지 않는 비교(`lower(type)`)나 패턴을 쓰지 않는다. `LIKED`와 빈 문자열은 거부된다.
- **대상은 정확히 하나다(`one_target`).** `likes`는 "`track_id`가 있고 쌍의 두 열이 모두 없다" 또는 "`track_id`가 없고 쌍의 두 열이 모두 있다"다. 두 갈래를 `OR`로 이은 한 제약으로 적는다. `dislikes`는 `track_id` 자리에 `segment_id`다. "있어야 한다"만 적고 "없어야 한다"를 빼지 않는다. 쌍의 한 열만 있는 행도 거부되어야 한다.
- **`streaming_service_allowed`는 등록표에 있는 서비스의 이름만 받는다.** 지금은 `streaming_service IN ('spotify')`다. `NULL`은 이 제약을 통과한다(우리 곡의 행). 서비스를 더하면 등록표와 이 제약을 함께 고친다(ADR-075). `streaming_track_id`에 형식을 검사하는 `CHECK`는 걸지 않는다. 형식은 묶음을 적재할 때 검증이 끝냈다.
- **유니크 제약은 테이블마다 둘이다.** `likes`는 `UNIQUE (user_id, track_id)`와 `UNIQUE (user_id, streaming_service, streaming_track_id)`, `dislikes`는 `UNIQUE (user_id, segment_id)`와 `UNIQUE (user_id, streaming_service, streaming_track_id)`다. `NULLS NOT DISTINCT`를 쓰지 않는다. 쌍의 행은 `track_id`가 `NULL`이고 우리 곡의 행은 쌍이 `NULL`이므로, 종류가 다른 행끼리 부딪치지 않아야 하기 때문이다. 이름은 `Base`의 규칙(`uq_<테이블>_<컬럼들>`)을 따른다.
- **외래 키는 모두 `ON DELETE CASCADE`다.** `playback_events.recommendation_id`, `likes.user_id`, `likes.track_id`, `dislikes.user_id`, `dislikes.segment_id`다. `recommendations`의 외래 키(`CASCADE` 없음)를 본보기로 베끼지 않는다. 이 세 테이블은 평가의 원본인 선곡 기록이나 사용자에게 딸린 것이기 때문이다(ARCHITECTURE.md 6절, ADR-077).
- **외래 키는 테이블 이름의 문자열로 적는다.** `ForeignKey("recommendations.id", ondelete="CASCADE")`, `"users.id"`, `"tracks.id"`, `"track_segments.id"`다. `app/recommendation/`, `app/auth/`, `app/music/`을 import하지 않는다. 컬럼의 타입(`Uuid`, `Text`, `Integer`)을 직접 적는다.
- **인덱스는 기본 키와 유니크 제약이 만드는 것뿐이다.** `playback_events`는 기본 키 하나, `likes`와 `dislikes`는 기본 키와 유니크 둘씩이다. `recommendation_id`, `created_at`, `user_id`에 인덱스를 더하지 않는다(ADR-077의 재검토 조건).
- **장면을 가리키는 열을 두지 않는다.** 상태 테이블은 "사용자가 지금 이 대상을 어떻게 여기는가"만 담는다(ARCHITECTURE.md 6절).
- 선언만 두는 파일이다. 판정하는 함수를 넣지 않는다. 모듈 독스트링에 스키마가 있는 곳(ARCHITECTURE.md 6절), 외래 키에 `CASCADE`를 거는 이유, 유니크에 `NULLS NOT DISTINCT`를 쓰지 않는 이유(ADR-077)를 적는다.
- 이 파일에는 `spotify`라는 글자가 `streaming_service_allowed`에만 있다. `spotify_track_id`라는 이름은 적지 않는다. `app/playback/`에서 `spotify`라는 글자가 있는 파일은 이 파일 하나다(Epic 문서 "못 박을 것").

### 마이그레이션 — `migrations/versions/`

- 리비전 파일을 하나 더한다. `down_revision`은 **`807593aff587`**(`spotify_connections`를 만든 리비전)이다. `uv run alembic heads`로 head가 하나이고 그것이 `807593aff587`인지 먼저 확인한다. 다르면 `blocked`로 적고 멈춘다.
- `uv run alembic revision --autogenerate -m "create playback tables"`로 만들고 손으로 다듬는다. 자동 생성에 쓸 데이터베이스가 없으면 앞의 리비전 파일을 본보기로 손으로 쓴다. 어느 쪽이든 만들어진 파일의 내용이 위의 표와 "못 박을 것"과 같은지 읽어서 확인한다.
- 리비전은 테이블을 스스로 적는다. `app/playback/models.py`를 import하지 않는다(기존 리비전들과 같다).
- `upgrade`는 세 테이블만 만들고, `downgrade`는 **세 테이블만** 지운다. 앞 Epic의 테이블, `embedding_models`의 행, `vector` 확장을 건드리지 않는다.
- `migrations/env.py`가 `app.playback.models`를 import하게 하고 `MODEL_MODULES`에 더한다. `tests/conftest.py`의 `MODEL_MODULES`에도 더한다. 둘은 같은 목록을 담는다. `clean_db`는 `Base.metadata`의 테이블을 모두 비우므로, 목록에 더하면 세 테이블도 테스트마다 비워진다.
- 기존 리비전 파일을 고치지 않는다.

### 테스트 — `tests/playback/test_models.py` (새 파일, `integration`)

`tests/recommendation/test_models.py`의 방식을 따른다. 그 파일과 `tests/books/test_models.py`의 도우미(`execute`, `rejection`, `Violation`, `execute_autocommit`, `schema_state` 등)는 import해서 쓴다. 이 파일의 테스트는 행을 SQL로 넣는다. 저장소는 아직 없다.

파일 맨 위에 이 step이 만든 리비전의 ID를 상수로 둔다.

```python
PLAYBACK_REVISION = "<이 step이 만든 리비전의 ID>"   # 뒤의 step이 가져다 쓸 수 있다
```

`spotify_connections`의 리비전 ID는 `tests/spotify/test_models.py`의 `SPOTIFY_CONNECTIONS_REVISION`을 import한다.

testcase.md의 "정상 상태" 가운데 이 step에 필요한 것은 사용자(`reader`, `other`), 책(`s1`, `s2`, `t1`의 장면), 곡(`track_a`의 `a1`, `a2`, `track_b`의 `b1`), 모델 `m4`다. `add_normal_users`, `save_normal_books`, `save_normal_tracks`로 만든다. TC-7.1.2에 필요한 선곡 기록(`rb1`, `ra1`)은 `recommendations`에 SQL로 넣는다. 선곡 기록을 만드는 도우미는 step 3이 만든다. 이 step에서는 그 행의 열을 `tests/recommendation/test_models.py`의 `embedding_row`처럼 직접 적어 넣는다. 곡 ID는 `ID1`, `ID2`를 `tests/support/streaming.py`에서 가져다 쓴다.

- **TC-7.1.1 — 컬럼과 인덱스.** 마이그레이션한 데이터베이스(`db_engine`)에서 본다.
  - 세 테이블의 컬럼이 정확히 위의 표의 열이고, 타입이 표와 같다(`information_schema.columns`). `position_ms`는 `integer`이고 `created_at`은 `timestamp with time zone`이다.
  - `NULL`을 받는 컬럼의 집합이 정확히 위의 여섯이다. 세 테이블을 함께 모아 "같음"으로 견준다.
  - 인덱스는 `playback_events`가 기본 키 하나, `likes`와 `dislikes`가 기본 키와 유니크 둘씩이다(`pg_indexes`). 유니크 인덱스의 컬럼이 위의 조합이고 그 순서인지도 본다.
  - `id`와 `created_at`을 적지 않고 넣은 행에 두 값이 채워져 있다. 세 테이블 모두 본다.
- **TC-7.1.1 — 되돌리기.** `clean_db`를 거치지 않은, 같은 컨테이너에 새로 만든 데이터베이스에서 한다. 동기 테스트로 둔다(Alembic 명령이 `asyncio.run()`을 부른다).
  1. 끝까지 올린다(`head`). 앞 Epic의 행(사용자, 책, 선곡 기록 하나)을 SQL로 넣고 상태를 읽는다.
  2. 이 리비전(`PLAYBACK_REVISION`)까지 내리고 상태를 읽는다.
  3. 한 단계 더(`SPOTIFY_CONNECTIONS_REVISION`으로) 되돌리고 상태를 읽는다.
  4. 다시 끝까지 올리고 상태를 읽는다.
  - **3의 테이블 집합은 2의 테이블 집합에서 세 테이블을 뺀 것과 같다.** `public` 스키마의 테이블 전체를 읽어 견준다. 3에서 `spotify_connections`, `recommendations`, `users`, `tracks`, `embedding_models`가 있고, 넣어 둔 행과 `embedding_models`의 행, `vector` 확장이 그대로다.
  - 4의 상태는 테이블 집합이 1과 같고, 세 테이블의 컬럼이 1과 같으며, 넣어 둔 행이 그대로다.
  - 이 리비전의 `down_revision`이 `SPOTIFY_CONNECTIONS_REVISION`인지 Alembic의 `ScriptDirectory`로 읽어 본다.
  - **"head가 이 리비전이다"라고 단언하지 않고, head의 테이블 집합을 글자로 적어 견주지 않는다.** 뒤에 리비전이 더해져도 이 테스트를 고치지 않고 통과해야 한다.
- **TC-7.1.2 — `playback_events`의 제약.** 케이스마다 한 곳만 바꾸고, 거부될 때에는 위반의 종류(asyncpg의 예외 클래스)와 제약의 이름을 본다.
  - `rb1`에 여섯 `type`의 행을 하나씩, `position_ms`가 `0`인 행과 `2147483647`인 행을 넣으면 모두 들어간다.
  - `type`이 `paused`, `LIKED`, 빈 문자열인 행은 각각 `ck_playback_events_type_allowed` 위반이다.
  - `position_ms`가 `-1`인 행은 `ck_playback_events_position_ms_nonnegative` 위반이다.
  - 없는 선곡 ID의 행은 외래 키 위반이다.
  - `ra1`에도 행을 하나 넣고 `recommendations`에서 `rb1`의 행만 지우면, `rb1`의 반응은 모두 지워지고 `ra1`의 반응은 남는다.
- **TC-7.1.3 — `likes`의 제약.** 선곡 기록이 없는 상태에서 한다.
  - (`reader`, `track_a`)와, **등록표의 서비스마다**(`streaming_services()`를 돌며) 그 서비스의 쌍 하나를 넣으면 들어간다. Spotify의 쌍은 (`reader`, `spotify`, `ID2`)다. 서비스의 이름을 테스트에 적어 두지 않고 등록표에서 읽는다. 그래야 등록표에 서비스를 더하고 제약을 고치지 않았을 때 이 테스트가 빨개진다.
  - 대상이 하나도 없는 행, `track_id`와 쌍이 모두 있는 행, `track_id`와 `streaming_service`만 있는 행, `streaming_service`만 있는 행, `streaming_track_id`만 있는 행은 각각 `ck_likes_one_target` 위반이다. 매개변수로 옮겨 하나씩 본다.
  - `streaming_service`가 `apple`인 행은 `ck_likes_streaming_service_allowed` 위반이다.
  - (`reader`, `track_a`)를 한 번 더 넣으면 `uq_likes_user_id_track_id` 위반이다. (`reader`, `spotify`, `ID1`)을 두 번 넣으면 첫 행은 들어가고 둘째는 쌍의 유니크 위반이다.
  - (`other`, `track_a`)와 (`reader`, `track_b`)는 들어간다. 우리 곡의 행과 쌍의 행이 같은 사용자에게 함께 있다(유니크가 `NULL`끼리 부딪치지 않는다).
  - `users`에서 `other`를 지우면 `other`의 행이, `tracks`에서 `track_b`를 지우면 그 곡의 행이 함께 지워지고 나머지는 남는다. 지운 뒤의 `likes`를 통째로 견준다.
- **TC-7.1.4 — `dislikes`의 제약.** TC-7.1.3과 같은 것을 `dislikes`로 한다. 우리 구간의 행은 `a1`, `a2`, `b1`로 넣는다.
  - 같은 곡의 두 구간 `a1`과 `a2`의 행이 함께 있을 수 있다. 같은 구간을 두 번 넣으면 `uq_dislikes_user_id_segment_id` 위반이다.
  - 마지막으로 `users`에서 `other`를, `tracks`에서 `track_a`를 지운다. `track_a`를 지우면 그 곡의 구간이 지워지면서 `a1`과 `a2`의 행이 함께 지워지고, `b1`의 행과 쌍의 행은 남는다.
- **`CHECK`의 수.** `pg_constraint`에서 세 테이블의 `contype = 'c'`인 제약의 이름이 정확히 위의 여섯이다.

## Acceptance Criteria

```bash
uv run pytest tests/playback/test_models.py -v
uv run pytest tests/recommendation/test_models.py tests/spotify/test_models.py tests/books/test_models_reading_progress.py tests/music/test_models.py tests/core/test_security.py tests/core/test_streaming.py -v   # 앞 리비전의 테스트와 구조 테스트가 고치지 않은 채 통과하는지
scripts/compose-smoke.sh    # 마이그레이션을 더했다. compose의 migrate가 새 리비전까지 올라가야 한다(docs/DEVELOPMENT.md 2절)
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `downgrade`가 비어 있거나 실패해도, `downgrade`가 `spotify_connections`나 다른 테이블을 함께 지워도, `embedding_models`의 행을 지워도 초록이면 TC-7.1.1이 틀렸다(되돌리기 전과 뒤의 테이블 집합을 "같음"으로 견준다).
- 인덱스를 하나 더해도(`recommendation_id`, `user_id`, `created_at`), 유니크를 하나 빼도 초록이면 TC-7.1.1이 틀렸다(인덱스의 수와 컬럼을 정확히 견준다).
- `position_ms`가 `bigint`여도, `type`이나 `created_at`이 `NULL`을 받아도, `likes.user_id`가 `NULL`을 받아도 초록이면 TC-7.1.1이 틀렸다.
- `type`의 `CHECK`를 빼도, `lower(type)`으로 견주어 `LIKED`를 받아도, `position_ms`의 `CHECK`를 빼도 초록이면 TC-7.1.2가 틀렸다.
- `playback_events.recommendation_id`에 `ON DELETE CASCADE`를 걸지 않아도 초록이면 TC-7.1.2가 틀렸다(`rb1`을 지우는 문장이 외래 키 위반으로 실패해야 한다).
- `one_target`에서 "없어야 한다"를 빼도(`track_id`와 쌍이 모두 있는 행이 들어간다), 쌍의 두 열을 하나로만 검사해도(`streaming_service`만 있는 행이 들어간다) 초록이면 TC-7.1.3과 TC-7.1.4가 틀렸다. 다섯 행을 하나씩 본다.
- 거부되었다는 것만 보고 위반의 종류와 제약의 이름을 보지 않아, 다른 이유(예: 없는 곡을 가리켜 난 외래 키 위반)로 거부된 것까지 통과시켜도 초록이면 TC-7.1.3이 틀렸다.
- 유니크에 `NULLS NOT DISTINCT`를 써서 우리 곡의 행과 쌍의 행이 부딪쳐도 초록이면 TC-7.1.3이 틀렸다. 이 경우 `reader`의 쌍의 행 둘째(`ID2`와 다른 쌍)부터 거부된다.
- 등록표에 서비스를 더했는데 `streaming_service_allowed`를 고치지 않아도 초록이면 TC-7.1.3이 틀렸다(서비스의 이름을 테스트에 적지 않고 등록표에서 읽는다).
- `dislikes`의 대상을 곡(`track_id`)으로 두어도, 구간을 지울 때 `dislikes`의 행이 남아도 초록이면 TC-7.1.4가 틀렸다.
- `app/playback/models.py`가 `app/recommendation/models.py`나 `app/music/models.py`를 import해도 초록이면 뒤의 step(TC-7.3.14)에서 빨개진다. 이 step에서 import하지 않는다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. `scripts/compose-smoke.sh`는 Docker가 필요하고 이미지를 빌드하느라 몇 분이 걸린다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/7-reactions/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (모델 클래스 셋의 이름, `CHECK` 여섯과 유니크 넷과 외래 키 다섯의 이름, 마이그레이션 파일의 이름과 revision과 `down_revision`, 테스트 파일의 상수 `PLAYBACK_REVISION`, 테스트가 선곡 기록의 행을 넣은 방법, 새 테스트 파일의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/playback/`에 `repository.py`, `service.py`, `router.py`, `schemas.py`를 만들지 마라. `app/core/ports.py`와 `app/main.py`를 고치지 마라. 이유: 포트, 저장소, `service`, 경로는 뒤의 step의 일이며, 한 step은 한 층만 다룬다.
- 세 테이블에 인덱스, 장면을 가리키는 열, 표에 없는 컬럼, 다른 서비스를 위한 열을 더하지 마라. 이유: 테이블은 `docs/ARCHITECTURE.md` 6절과 ADR-077 그대로다. `playback_events`의 인덱스는 E9에서 필요할 때 더한다.
- 세 테이블의 외래 키에서 `ON DELETE CASCADE`를 빼지 마라. 이유: README의 예시 지우기 SQL이 선곡 기록, 곡, 구간을 지울 때 이 테이블의 행이 함께 지워져야 그 SQL이 그대로 동작한다(step 1).
- 유니크 제약에 `NULLS NOT DISTINCT`를 쓰지 마라. 이유: 우리 곡의 행과 쌍의 행이 서로 부딪친다.
- `app/` 아래에서 `uuid.uuid4()`, `secrets`, `random`으로 ID를 만들지 마라. `tests/core/test_security.py`를 고치지 마라. 이유: `app/`에서 임의의 값을 만드는 곳은 `app/core/security.py` 하나로 묶여 있다. ID는 데이터베이스가 만든다.
- `app/playback/models.py`에서 다른 기능 폴더(`app/recommendation/`, `app/auth/`, `app/music/`)를 import하지 마라. 이유: 기능 폴더는 서로 import하지 않는다(`docs/ARCHITECTURE.md` 8절). 외래 키는 테이블의 이름으로 적는다.
- `spotify_track_id`라는 이름을 이 step의 파일에 적지 마라. 이유: 상태 테이블은 쌍을 `streaming_service`와 `streaming_track_id`로 담는다(ADR-075, ADR-077).
- 기존 마이그레이션 파일을 고치지 마라. 마이그레이션에서 다른 테이블이나 행을 바꾸지 마라. 이유: 이미 적용된 리비전을 바꾸면 이미 올린 데이터베이스와 어긋나고, 되돌렸을 때 이 세 테이블만 없어져야 한다.
- 함께 쓰는 테스트 데이터베이스(`clean_db`)에서 마이그레이션을 내리지 마라. 이유: 도중에 실패하면 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨진다. 새로 만든 데이터베이스에서 한다.
- 앞 Epic의 모델 테스트(`tests/recommendation/test_models.py`, `tests/spotify/test_models.py` 등)를 고치지 마라. `tests/conftest.py`에는 `MODEL_MODULES`에 한 줄을 더하기만 한다. 이유: 고칠 수 있는 테스트의 목록은 Epic 문서가 정한다. 그 밖의 테스트를 고쳐야 통과한다면 `blocked`로 적고 멈춘다.
- `docs/` 아래의 문서와 `README.md`를 고치지 마라. 이유: 계약은 이 phase 전에 확정됐고, README는 step 1이 고친다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- Spotify 트랙 ID를 지어내지 마라. 테스트에는 `tests/support/streaming.py`의 `ID1`, `ID2`만 쓰고 그 값을 다시 적지 마라. 이유: 지어낸 ID가 다른 곡을 가리킬 수 있다(D-68).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: 인덱스가 "셋"인 것을 "셋 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
