# Step 24: spotify-connection-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)", S6.7 전체(T6.7.1, T6.7.2와 "못 박을 것")
- `docs/backlog/epic-6/testcase.md` — 문서 머리, TC-6.7.1 ~ TC-6.7.5
- `docs/API.md` 4.13절 — 토큰 발급과 연결 해제의 동작 순서(잠그고 읽는 까닭)
- `docs/ADR.md` — **ADR-033**(repository와 의존성 함수), **ADR-073**(refresh token의 저장, `SELECT … FOR UPDATE`), **ADR-075**
- `app/core/ports.py`의 `SpotifyConnectionStore`와 `SpotifyConnection` — step 21이 선언했다. 독스트링의 약속을 읽는다
- `app/auth/models.py`, `app/music/models.py` — 모델을 선언하는 방식(`ForeignKey("users.id", ondelete="CASCADE")`, `created_at`의 `server_default=func.now()`, 기본값이 없는 `updated_at`)
- `app/books/models.py`, `app/recommendation/models.py` — 앞 step이 이 Epic에서 더한 모델(`reading_progress`, `recommendations`)
- `migrations/env.py`, `migrations/versions/` — 마이그레이션이 모델을 알게 되는 방법, 앞 step이 만든 두 리비전(지금의 head가 무엇인지 `uv run alembic heads`로 확인한다), `migrations/versions/7ef6be8f2470_create_music_tables.py`(모델을 import하지 않고 테이블을 리비전에 적는 방식)
- `tests/conftest.py` — `MODEL_MODULES`, `clean_db`, `db_engine`, `db_session_factory`
- `app/music/repository.py` — 저장소의 본보기(세션 하나를 받고 커밋하지 않는다, `get_music_repository`)
- `tests/music/test_models.py` — `test_migration_creates_music_tables_and_downgrade_leaves_earlier_epics_alone`(새 데이터베이스에서 리비전을 이름으로 올리고 내리는 방식), 컬럼의 타입과 `NOT NULL`을 보는 테스트
- `tests/music/test_repository.py` — TC-5.1.11의 테스트(두 세션으로 "커밋 전에는 끝나지 않는다"를 보는 방식, `WAIT_BEFORE_COMMIT_SECONDS`, `SAVE_TIMEOUT_SECONDS`, `wait_for_lock_waiters`)
- `tests/support/statements.py`(`recorded_statements`, `recorded_commits`, `locks_rows`), `tests/support/imports.py`(`imported_modules`), `tests/support/postgres.py`(`alembic_config`)
- `tests/auth/test_repository.py`의 `insert_user` — 사용자 행을 SQL로 넣는 방식
- `tests/core/test_ports.py` — step 21이 더한 `SpotifyConnectionStore`의 테스트, 저장소가 포트를 만족하는지 보는 기존 테스트들(`MusicRepository`와 `MusicStore`)
- 앞 step이 `tests/books/`와 `tests/recommendation/` 아래에 둔 마이그레이션 테스트 — 이 Epic의 앞 두 리비전을 가리키는 이름과, 새 데이터베이스에서 올리고 내리는 도우미

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

Spotify 연결을 담는 테이블 `spotify_connections`의 모델과 마이그레이션, 그리고 포트 `SpotifyConnectionStore`를 만족하는 저장소를 만든다. `service`와 경로는 이후 step의 일이다.

테스트를 먼저 쓴다. `app/spotify/repository.py`는 그 테스트(`tests/spotify/test_repository.py`)가 있어야 쓸 수 있다(TDD 가드). `app/spotify/__init__.py`와 `app/spotify/models.py`는 가드가 통과시킨다.

### `app/spotify/__init__.py`, `app/spotify/models.py` (새 파일)

`app/spotify/__init__.py`는 빈 파일이다. `app/spotify/models.py`에 `SpotifyConnectionModel`을 선언한다. 테이블의 이름은 `spotify_connections`이고 컬럼은 `docs/ARCHITECTURE.md` 6절의 그림과 같은 다섯이다.

| 컬럼 | 타입 | 못 박을 것 |
| --- | --- | --- |
| `user_id` | `uuid` | 기본 키이자 `users.id`를 가리키는 외래 키. `ON DELETE CASCADE` |
| `refresh_token_encrypted` | `text` | 암호화한 refresh token. 길이를 제한하지 않는다 |
| `scope` | `text` | 사용자가 동의한 권한 |
| `created_at` | `timestamptz` | 기본값이 데이터베이스의 `now()`다(`server_default`) |
| `updated_at` | `timestamptz` | 기본값이 없다. 저장소가 쓸 때마다 데이터베이스의 `now()`로 채운다 |

- **다섯 컬럼이 모두 `NOT NULL`이다.**
- **사용자마다 한 줄이다.** `user_id`가 기본 키이므로 따로 유니크 제약이나 인덱스를 두지 않는다. 기본 키 말고는 인덱스가 없다.
- 외래 키는 `ForeignKey("users.id", ondelete="CASCADE")`처럼 테이블의 이름으로 가리킨다. `app.auth`를 import하지 않는다.
- 이 테이블에 access token, 만료 시각, Spotify의 사용자 ID나 프로필, 서비스의 이름을 담는 컬럼을 두지 않는다(ADR-073, ADR-075).

### 마이그레이션

`uv run alembic revision --autogenerate -m "create spotify connections table"`로 만들고 손으로 다듬는다.

- `down_revision`은 그때의 head다. 이 Epic의 마이그레이션은 `reading_progress`, `recommendations`, `spotify_connections`의 순서로 이어진다. head가 둘 이상이거나 `recommendations`의 리비전이 아니면 `blocked`로 적고 멈춘다.
- 리비전은 테이블을 스스로 적는다. `app/spotify/models.py`를 import하지 않는다(기존 리비전들과 같다).
- `upgrade`는 이 테이블 하나만 만들고, `downgrade`는 이 테이블 하나만 지운다. `users`, `reading_progress`, `recommendations`와 그 밖의 테이블, 기본으로 넣어 둔 행, `vector` 확장을 건드리지 않는다.
- `migrations/env.py`가 `app.spotify.models`를 import하게 하고, `tests/conftest.py`의 `MODEL_MODULES`에 더한다. 둘은 같은 목록을 담는다.
- 기존 리비전 파일을 고치지 않는다.

### `app/spotify/repository.py` (새 파일)

```python
class SpotifyRepository:                     # SpotifyConnectionStore 포트를 구조적으로 만족한다
    def __init__(self, session: AsyncSession) -> None: ...
    async def lock_connection(self, user_id: UUID) -> SpotifyConnection | None: ...
    async def upsert_connection(self, user_id: UUID, *, refresh_token_encrypted: str, scope: str) -> None: ...
    async def update_refresh_token(self, user_id: UUID, refresh_token_encrypted: str) -> None: ...
    async def delete_connection(self, user_id: UUID) -> None: ...

def get_spotify_repository(session: DbSession) -> SpotifyRepository: ...   # FastAPI 의존성(ADR-033)
```

못 박을 것:

- **받고 돌려주는 토큰은 암호문뿐이다.** 저장소는 받은 문자열을 그대로 저장하고 저장된 문자열을 그대로 돌려준다. 암호화하지도 복호화하지도 않으며, 평문의 토큰을 받는 기능이 없다. `TokenCipher`와 `app.adapters`와 `cryptography`를 import하지 않는다.
- **`lock_connection`은 `SELECT … FOR UPDATE`로 그 사용자의 한 줄을 잠근다.** 조건은 `user_id`가 같은 것 하나다. 다른 트랜잭션이 그 줄을 잠그고 있으면 끝날 때까지 기다린 뒤, 그때 저장되어 있는 값을 `SpotifyConnection(refresh_token_encrypted, scope)`로 돌려준다. 연결이 없는 사용자는 기다리지 않고 `None`이다. `NOWAIT`이나 `SKIP LOCKED`를 붙이지 않는다(기다리지 않으면 동시에 온 두 요청 가운데 하나가 옛 토큰으로 Spotify에 요청한다). 테이블 전체를 잠그지 않는다(`LOCK TABLE`을 쓰지 않는다).
- **`upsert_connection`은 사용자마다 한 줄을 지킨다.** `INSERT … ON CONFLICT (user_id) DO UPDATE` 한 문장으로 한다. 줄이 없으면 넣고(`created_at`은 기본값, `updated_at`은 `now()`), 이미 있으면 암호문, 권한, `updated_at`만 바꾼다. **`created_at`은 그대로 둔다.** 먼저 읽고 나서 넣거나 바꾸는 두 문장으로 하지 않는다(동시에 온 두 요청이 둘 다 "없음"을 읽으면 하나가 기본 키 위반으로 실패한다). 지우고 다시 넣지 않는다(`created_at`이 바뀐다).
- **`update_refresh_token`은 암호문과 `updated_at`만 바꾼다.** 권한은 그대로 둔다. 조건은 `user_id`가 같은 것 하나이고, 줄이 없으면 아무것도 바꾸지 않으며 오류를 내지 않는다. 줄을 새로 넣지 않는다.
- **`delete_connection`은 그 사용자의 줄만 지운다.** 줄이 없어도 오류를 내지 않는다.
- **`updated_at`은 데이터베이스의 `now()`다.** Python의 시각을 넣지 않는다(`created_at`과 같은 시계여야 한다).
- **네 기능 모두 조건에 `user_id`를 넣는다.** 다른 사용자의 줄을 읽거나 바꾸거나 지우는 길이 없다.
- **저장소는 커밋하지도 되돌리지도 않는다.** 트랜잭션의 경계는 요청의 세션이 정한다(`app/core/database.py`). `lock_connection`의 잠금은 그 트랜잭션이 끝날 때 풀린다.
- **기능마다 SQL 한 문장이다.** 사용자가 있는지 먼저 확인하는 문장을 더하지 않는다(없는 사용자로 넣으면 외래 키 위반이 그대로 올라온다).
- **포트에 없는 기능을 두지 않는다.** 잠그지 않고 읽는 기능, 연결했는지만 답하는 기능, 모든 연결을 나열하는 기능을 만들지 않는다. 공개 메서드는 위의 넷뿐이다.
- **import.** 이 파일은 표준 라이브러리, `sqlalchemy`, `app.core`의 모듈, `app.spotify.models`만 import한다. `app.adapters`, `app.auth`, `app.books`, `app.music`, `app.recommendation`, `cryptography`, `httpx`를 import하지 않는다(ADR-073, ADR-075).
- 서비스의 이름을 인자로 받거나 컬럼에 담지 않는다. 이름과 기능은 Spotify 연결의 것 그대로다(ADR-075).

### 테스트

`tests/spotify/` 아래에 둔다(`tests/` 아래에는 `__init__.py`를 두지 않는다). TC-6.7.1 ~ TC-6.7.4는 `integration` 테스트이며 마이그레이션한 실제 PostgreSQL을 쓴다. 사용자 `reader`와 `other`의 행은 `tests/auth/test_repository.py`의 `insert_user`와 같은 방식으로 SQL로 넣는다(앞 step이 `tests/support/`에 같은 일을 하는 도우미를 두었으면 그것을 쓴다). 암호문의 자리에는 testcase.md의 표식(`enc-1`, `enc-2`, `enc-3`, `enc-9`, `enc-new`)을 그대로 쓴다. 실제 토큰이나 암호화 키를 적지 않으며, 이 테스트들은 암호화 어댑터를 쓰지 않는다. 책의 행이 필요하면 ID에 밑줄을 쓰지 않고 하이픈을 쓴다(`books.id`의 CHECK가 밑줄을 받지 않는다).

- **`tests/spotify/test_models.py`** — TC-6.7.1.
  - 마이그레이션한 데이터베이스(`db_engine`)에서 `spotify_connections`의 컬럼이 정확히 위의 다섯이고, 타입이 표와 같으며, 다섯 모두 `NOT NULL`이다(`tests/music/test_models.py`가 컬럼을 보는 방식). `created_at`을 적지 않고 넣은 줄의 `created_at`이 채워져 있다. 다섯 컬럼 각각에 `NULL`을 넣으면 데이터베이스가 거절한다. 기본 키 말고 인덱스가 없다.
  - 같은 컨테이너에 새로 만든 데이터베이스에서(`clean_db`를 거치지 않는다. 동기 테스트로 둔다) 이 리비전까지 올리고, 사용자 하나와 그 연결을 넣은 뒤, **한 단계 되돌리고**(`recommendations`의 리비전을 이름으로 가리킨다), 다시 head까지 올린다. 올린 상태의 테이블 집합에는 `spotify_connections`가 있다. 되돌린 상태는 그 직전과 견주어 **이 테이블 하나만** 없고, `reading_progress`, `recommendations`, `users`가 남아 있으며 넣어 둔 사용자의 행도 그대로다. 다시 올린 상태의 테이블 집합은 처음 올린 상태와 같다. 테이블 집합은 "같음"으로 견준다.
  - `users`의 행을 지우면 그 사용자의 연결이 함께 없어지고, 다른 사용자의 연결은 남는다(TC-6.7.4의 모델 쪽).
  - 없는 사용자의 ID로 넣으면 외래 키 위반으로 거절된다.
- **`tests/spotify/test_repository.py`** — TC-6.7.2 ~ TC-6.7.5.
  - **TC-6.7.2.** 저장소로 `other`의 연결을 (`enc-9`, `scope-9`)로 먼저 넣는다. `reader`의 연결을 (`enc-1`, `scope-1`)로 넣고, SQL로 `reader`의 줄의 `created_at`과 `updated_at`을 하루 전으로 바꾼 뒤, (`enc-2`, `scope-2`)로 다시 넣는다. `updated_at`을 다시 하루 전으로 바꾸고 `update_refresh_token`으로 암호문만 `enc-3`으로 바꾼다. 그때마다 커밋하고 두 사용자의 줄을 **다른 연결로** 읽는다. `reader`의 줄은 언제나 하나다. 다시 넣은 뒤에는 암호문과 권한이 바뀌고, `updated_at`이 하루 전의 값이 아니라 그때의 시각이며(하루 전의 값보다 크고, 데이터베이스의 지금 시각과 몇 초 안이다), `created_at`은 하루 전 그대로다. 암호문만 바꾼 뒤에는 권한이 `scope-2` 그대로이고 `updated_at`이 다시 그때의 시각이며 `created_at`은 여전히 하루 전이다. `other`의 줄은 어느 때에도 (`enc-9`, `scope-9`) 그대로이고 그 `updated_at`도 바뀌지 않는다. 연결이 없는 사용자에게 `update_refresh_token`을 부르면 오류가 없고 줄이 생기지 않는다.
  - **TC-6.7.3.** `reader`에게 (`enc-1`, `scope-1`), `other`에게 (`enc-9`, `scope-9`)의 연결이 있고 커밋된 상태에서 세션 셋을 쓴다. 첫 세션이 `reader`의 연결을 `lock_connection`으로 읽고 커밋하지 않는다. 둘째 세션이 같은 연결을 `lock_connection`으로 읽는 작업을 띄운다. 그 작업이 정해 둔 시간 안에 끝나지 않는 것을 확인한다(TC-5.1.11의 테스트와 같은 방식. 잠금을 기다리는 세션이 생겼는지를 `wait_for_lock_waiters`와 같은 방식으로 먼저 확인하면 시간에 기대지 않는다). **첫 세션이 잠금을 쥔 동안** 셋째 세션이 `other`의 연결과, 연결이 없는 새 사용자의 연결을 `lock_connection`으로 읽는다. 두 읽기가 시간 제한 안에 끝나고 `SpotifyConnection("enc-9", "scope-9")`와 `None`을 돌려준다. 그 뒤에 첫 세션이 `update_refresh_token`으로 암호문을 `enc-new`로 바꾸고 커밋한다. 둘째 세션의 읽기가 끝나고, 돌려준 암호문이 `enc-new`다. 작업은 `finally`에서 취소해 테스트가 걸린 채 남지 않게 한다. 덧붙여 `recorded_statements`로 `lock_connection`이 보낸 문장이 하나이고 `locks_rows`가 참인지 본다.
  - **TC-6.7.4.** `reader`와 `other`의 연결이 있는 상태에서 `reader`의 연결을 지우고 커밋한다. `reader`의 줄이 없고 `other`의 줄은 그대로다. 한 번 더 지워도 오류가 없다. 그다음 `users`의 `other`를 SQL로 지우면 그 연결도 없어진다. 따로, 지운 세션을 커밋하지 않고 되돌리면 지운 줄이 다시 있다(다른 연결로 읽는다). `recorded_commits`로 네 기능이 스스로 커밋하지 않는 것을 본다.
  - **TC-6.7.5(저장소 쪽).** `imported_modules`로 `app/spotify/repository.py`의 import를 본다. `app.adapters`로 시작하는 모듈, `cryptography`, `app.auth`, `app.books`, `app.music`, `app.recommendation`이 없다. 파일의 내용에 `TokenCipher`라는 글자가 없다. 저장소에 넣은 문자열(`enc-1`)이 `spotify_connections.refresh_token_encrypted`에 글자 그대로 있고, `lock_connection`이 그 글자 그대로 돌려준다. `SpotifyRepository`의 공개 메서드가 포트의 넷과 같다(`tests/core/test_ports.py`의 `public_methods`와 같은 방식).
  - 그 밖에: 네 기능이 각각 SQL 한 문장만 보낸다(`recorded_statements`).
- **`tests/core/test_ports.py`** — 더하기만 한다. `SpotifyRepository`가 `SpotifyConnectionStore`를 만족하고(타입을 적은 대입), `get_spotify_repository`가 `SpotifyRepository`를 만든다. `MusicRepository`와 `MusicStore`를 보는 기존 테스트와 같은 방식이다.

## Acceptance Criteria

```bash
uv run pytest tests/spotify/test_models.py tests/spotify/test_repository.py tests/core/test_ports.py -v
scripts/compose-smoke.sh    # 마이그레이션을 더했다. compose의 migrate가 새 리비전까지 올라가야 한다.
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- `NULL`을 받는 컬럼이 있거나, `created_at`에 기본값이 없어도 초록이면 TC-6.7.1이 틀렸다.
- `downgrade`가 비어 있거나(되돌릴 수 없거나), 이 테이블 말고 `reading_progress`나 `recommendations`를 함께 지워도 초록이면 TC-6.7.1이 틀렸다(테이블 집합을 같음으로 견준다).
- 외래 키에 `ON DELETE CASCADE`가 없어 사용자를 지울 수 없거나 연결이 남아도 초록이면 TC-6.7.1과 TC-6.7.4가 틀렸다.
- 다시 넣을 때 줄이 둘이 되거나, 지우고 다시 넣어 `created_at`이 바뀌거나, `updated_at`이 그대로여도 초록이면 TC-6.7.2가 틀렸다(SQL로 두 시각을 하루 전으로 바꿔 둔다).
- `upsert_connection`이나 `update_refresh_token`이 조건에 사용자를 넣지 않아 `other`의 줄까지 바꿔도 초록이면 TC-6.7.2가 틀렸다(`other`의 줄을 그때마다 본다).
- `update_refresh_token`이 권한까지 바꾸거나, 없는 사용자에게 줄을 새로 넣어도 초록이면 TC-6.7.2가 틀렸다.
- `lock_connection`이 `FOR UPDATE` 없이 읽어 첫 세션의 커밋을 기다리지 않고 옛 값(`enc-1`)을 돌려줘도 초록이면 TC-6.7.3이 틀렸다.
- `NOWAIT`이나 `SKIP LOCKED`를 붙여 둘째 세션이 오류나 `None`으로 바로 끝나도 초록이면 TC-6.7.3이 틀렸다.
- 그 사용자의 한 줄이 아니라 테이블 전체를 잠가 `other`의 읽기와 연결이 없는 사용자의 읽기가 기다려도 초록이면 TC-6.7.3이 틀렸다(셋째 세션의 읽기는 첫 세션이 커밋하기 **전에** 끝나야 한다).
- `delete_connection`이 조건 없이 지워 `other`의 연결이 없어지거나, 줄이 없을 때 예외를 내도 초록이면 TC-6.7.4가 틀렸다.
- 저장소가 스스로 커밋해, 되돌린 뒤에도 지운 줄이 없어도 초록이면 TC-6.7.4가 틀렸다.
- 저장소가 평문을 받아 스스로 암호화하거나(`TokenCipher`나 어댑터를 import하거나), 저장한 값이 넣은 문자열과 달라도 초록이면 TC-6.7.5가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. `scripts/compose-smoke.sh`는 Docker가 필요하고 이미지를 빌드하느라 몇 분이 걸린다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (모델 클래스의 이름, 마이그레이션 파일의 이름과 revision과 `down_revision`, `SpotifyRepository`의 네 기능과 `get_spotify_repository`, 테스트가 사용자와 연결의 행을 넣고 읽는 도우미가 있는 곳, `tests/core/test_ports.py`에 더한 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 저장소에서 토큰을 암호화하거나 복호화하지 마라. `TokenCipher`, `app.adapters`, `cryptography`를 import하지 마라. 이유: 저장소는 암호문만 받으므로 평문의 토큰이 데이터베이스로 가는 길이 없어야 한다(ADR-073).
- access token, 만료 시각, Spotify의 사용자 ID나 프로필을 담는 컬럼을 두지 마라. 이유: 저장하는 것은 암호화한 refresh token과 동의한 권한뿐이다(ADR-073).
- 서비스의 이름을 담는 컬럼이나 인자를 두지 마라. 여러 서비스의 연결을 함께 담는 테이블로 만들지 마라. 이유: 인증은 서비스마다 따로 둔 모듈이 맡고 공통으로 묶지 않는다(ADR-075).
- 잠그지 않고 읽는 기능이나 연결했는지만 답하는 기능을 더하지 마라. 이유: 포트 `SpotifyConnectionStore`의 기능은 넷이고, 읽는 길은 잠그고 읽는 기능 하나다(ADR-073).
- 저장소에서 `commit()`이나 `rollback()`을 부르지 마라. 이유: 트랜잭션의 경계는 요청의 세션이 정한다. 저장소가 커밋하면 잠금이 풀려 동시에 온 요청이 옛 토큰을 읽는다.
- `app/core/ports.py`의 `SpotifyConnectionStore`와 `SpotifyConnection`을 고치지 마라. 이유: 이후 step의 `service`와 가짜가 이 선언에 맞춰져 있다. 선언이 맞지 않아 보이면 `blocked`로 적고 멈춘다.
- `app/spotify/service.py`, `app/spotify/router.py`, `app/spotify/schemas.py`를 만들지 마라. `app/main.py`를 고치지 마라. 이유: 이후 step의 일이다.
- 기존 마이그레이션 파일을 고치지 마라. 이유: 이미 적용된 리비전을 바꾸면 이미 올린 데이터베이스와 어긋난다.
- 마이그레이션에서 다른 테이블이나 행을 바꾸지 마라. 이유: 되돌렸을 때 이 테이블만 없어져야 한다.
- 함께 쓰는 테스트 데이터베이스(`clean_db`)에서 마이그레이션을 내리지 마라. 이유: 도중에 실패하면 테이블이 없는 채로 남아 뒤의 통합 테스트가 깨진다. 새로 만든 데이터베이스에서 한다.
- `tests/core/test_ports.py`, `tests/conftest.py`의 기존 단언과 fixture를 고치거나 지우지 마라. 이유: 앞 Epic의 테스트가 기대는 것이다. `MODEL_MODULES`에 한 줄을 더하고 테스트를 더하기만 한다.
- 실제 Spotify의 토큰, 암호화 키, Client ID와 secret을 테스트, 주석, `index.json`의 summary에 적지 마라. 암호문의 자리에는 `enc-1` 같은 표식을 쓴다. 이유: 이 레포는 공개다.
- `.env`, `.env.local`, `.env.prod`를 만들거나 읽지 마라. 이유: 사람의 파일이며 비밀값이 들어 있다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라. 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
