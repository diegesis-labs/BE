# Step 1: book-models

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-3/E3-book-bundle.md` — "못 박을 것 (Epic 전역)", S3.1(T3.1.1과 "못 박을 것")
- `docs/backlog/epic-3/testcase.md` — 문서 머리의 "정상 묶음", TC-3.1.1 ~ TC-3.1.7
- `docs/ADR.md` — **ADR-012**(책 본문의 저장 방식), **ADR-013**(다시 올린 산출물의 보존), **ADR-043**(임베딩 모델의 허용 목록), **ADR-045**(책 ID의 형식), **ADR-047**(버전 번호와 지우기), **ADR-048**(코드 배치)
- `app/core/models.py` — 공통 `Base`와 제약 이름의 규칙
- `app/auth/models.py` — 모델을 선언하는 방식(CHECK 제약, 서버 기본값)
- `migrations/versions/8bb879ed9e41_create_auth_tables.py`, `migrations/versions/d98e11845e03_enable_pgvector_extension.py` — 리비전을 쓰는 방식. 새 리비전의 `down_revision`은 `8bb879ed9e41`이다
- `migrations/env.py` — `MODEL_MODULES`
- `tests/conftest.py` — `MODEL_MODULES`, `truncate_tables`, `clean_db`
- `tests/auth/test_models.py` — 제약을 SQL로 시험하는 방식, 그리고 새로 만든 데이터베이스에서 마이그레이션을 되돌렸다가 올리는 테스트(`test_downgrade_removes_auth_tables_keeping_vector_and_upgrade_restores_them`)
- `tests/infra/test_migration_template.py`

스키마(테이블, 컬럼, 타입, 제약, 인덱스, `ON DELETE`)는 프롬프트에 주입되는 `docs/ARCHITECTURE.md` 6절의 그림과 "책 영역", "임베딩 영역" 설명에 있다. 이 step 파일은 스키마를 옮겨 적지 않는다. 6절을 그대로 따른다.

## 작업

책 영역의 다섯 테이블과 임베딩 모델의 허용 목록을 선언하고 마이그레이션을 만든다. 이 step은 모델과 마이그레이션만 다루며, repository는 만들지 않는다.

### 1. 모델

- `app/core/models.py`에 `embedding_models`의 모델을 선언한다(ADR-048). 이 테이블은 책 영역과 음악 영역이 함께 참조하므로 공통 층에 둔다.
- `app/books/__init__.py`와 `app/books/models.py`를 만들고 `books`, `book_versions`, `chapters`, `scenes`, `scene_embeddings`의 모델을 선언한다. 지금 `app/books/`에는 `.gitkeep`만 있으며, 패키지를 만들면 `.gitkeep`은 지운다.
- 모델 클래스의 이름은 `app/auth/models.py`의 방식(`...Model`)을 따른다.
- `models.py`에는 선언만 둔다. 판정하는 함수를 넣지 않는다.

못 박을 것:

- `books.id`의 형식(`^[a-z0-9]+(-[a-z0-9]+)*$`)과 길이(64자 이하)를 데이터베이스의 CHECK 제약으로 건다(ADR-045).
- 한 책의 `version_no`는 유니크 제약으로, 책마다 현재 버전이 하나뿐인 것은 `is_current`가 참인 행에만 거는 부분 유니크 인덱스로 지킨다(ADR-047). `is_current` 전체에 유니크를 걸지 마라. 이유: 옛 버전이 여럿 쌓여야 한다.
- 장면의 `external_id`는 `(book_version_id, external_id)`로 유니크다.
- 책 영역 안의 외래 키는 모두 `ON DELETE CASCADE`다. `scene_embeddings`에서 `embedding_models`로 가는 외래 키에는 `CASCADE`를 걸지 마라. 이유: 벡터가 남아 있는 모델이 SQL 한 줄로 지워지면 안 된다(ADR-047).
- `scene_embeddings.embedding`은 차원을 고정하지 않은 `vector`다(`pgvector.sqlalchemy`의 타입에 차원을 넘기지 않는다). 이유: 모델마다 차원이 다를 수 있다.
- `embedding_models.dim`은 0보다 커야 한다.
- 벡터 인덱스(HNSW, IVFFlat)를 만들지 마라. 이유: 정확 검색을 쓴다(ADR-019).

### 2. 마이그레이션 — `migrations/versions/`

- 여섯 테이블을 만드는 리비전 하나를 더한다. `migrations/env.py`의 `MODEL_MODULES`에 `app.books.models`를 더한다(`app.core.models`는 이미 import된다).
- 올릴 때 `embedding_models`에 (`muq-mulan`, 512)와 (`test-random`, 512)를 넣는다(ADR-043). 다른 행은 넣지 않는다.
- 되돌릴 수 있어야 한다. 되돌리면 여섯 테이블이 없어지고, Epic 1의 세 테이블과 `vector` 확장은 남는다.
- 리비전 파일에서 `app/`의 모델을 import해 테이블을 만들지 마라. 이유: 모델이 나중에 바뀌면 옛 리비전의 뜻이 달라진다. 기존 리비전처럼 테이블을 리비전 안에 적는다.

### 3. 테스트용 데이터베이스 — `tests/conftest.py`, `tests/support/`

`clean_db`는 `Base.metadata`의 모든 테이블을 비운다. `embedding_models`가 `Base.metadata`에 실리면 마이그레이션이 넣은 두 행도 함께 지워진다. 그래서:

- `tests/conftest.py`의 `MODEL_MODULES`에 `app.books.models`를 더한다.
- `clean_db`가 끝난 뒤에는 `embedding_models`에 **마이그레이션이 넣은 두 행만** 있게 한다. 테스트가 넣은 다른 모델은 없어져야 한다. 방법은 재량이다(예: 비운 뒤 다시 넣기).
- 그 두 행의 값(이름과 차원)은 `tests/support/`에 상수로 두고(예: `tests/support/embedding_models.py`의 `SEEDED_EMBEDDING_MODELS`), 그 도우미의 테스트를 같은 폴더에 둔다. TC-3.1.1은 `clean_db`를 거치지 않은 새 데이터베이스에서 마이그레이션의 결과를 이 상수와 견준다. 그래야 마이그레이션이 모델을 넣지 않아도 `clean_db`가 넣어 줘서 초록이 되는 일이 없다.

### 4. 테스트 — `tests/books/test_models.py`, `tests/core/`

`integration` 테스트다(`pytestmark = pytest.mark.integration`). 이 step에는 repository가 없으므로, 행은 SQL로 직접 넣는다.

- **TC-3.1.1**: `tests/auth/test_models.py`의 방식대로 새로 만든 데이터베이스에서 한다. 올린 상태에 여섯 테이블과 모델 두 행이 있고, 이 리비전을 되돌리면 여섯 테이블이 없고 Epic 1의 세 테이블과 `vector` 확장이 남으며, 다시 올리면 돌아온다.
- **TC-3.1.2 ~ TC-3.1.5**: 제약을 testcase.md에 적힌 값 그대로 시험한다.
- **TC-3.1.6, TC-3.1.7**: 책 두 권을 버전, 챕터, 장면, 벡터까지 SQL로 넣고 지운다.
- 기존의 `tests/auth/test_models.py`의 되돌리기 테스트가 "가장 최신 리비전이 Epic 1의 것"이라고 가정하고 있으면, 리비전을 이름으로 가리키도록 고친다. 그 테스트가 확인하는 내용은 바꾸지 않는다.

`embedding_models`의 모델을 `app/core/models.py`에 두었으므로, 그 선언의 테스트(TC-3.1.5)는 `tests/core/test_models.py`에 두어도 되고 `tests/books/test_models.py`에 두어도 된다.

## Acceptance Criteria

```bash
uv run pytest tests/books/test_models.py tests/auth/test_models.py tests/support -v
uv run pytest tests/infra/test_migration_template.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 마이그레이션이 모델 두 개를 넣지 않아도(그리고 `clean_db`만 넣어 줘도) 초록이면 TC-3.1.1이 틀렸다.
- `downgrade`가 비어 있거나 테이블 하나를 남겨도 초록이면 TC-3.1.1이 틀렸다.
- `books.id`의 CHECK에서 길이 제약만 빼거나 형식 제약만 빼도 초록이면 TC-3.1.2가 틀렸다.
- 부분 유니크 인덱스를 빼도, 또는 `is_current` 전체에 유니크를 걸어도 초록이면 TC-3.1.3이 틀렸다.
- `external_id`에 버전 없이 유니크를 걸어도 초록이면 TC-3.1.4가 틀렸다.
- 책 영역의 외래 키 넷 가운데 하나에서 `ON DELETE CASCADE`를 빼도 초록이면 TC-3.1.6이 틀렸다. 지운 책의 행이 테이블마다 0개인지, 남긴 책의 행이 테이블마다 그대로인지를 모두 센다.
- 모델로 가는 외래 키에 `CASCADE`를 걸어도 초록이면 TC-3.1.7이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다. 통합 테스트는 Docker가 필요하다. Docker가 꺼져 있어서 실패하면 `blocked`로 적고 멈춘다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 6절의 스키마와 한 글자도 다르지 않은가? (테이블과 컬럼의 이름, 타입, `NOT NULL`, 제약, 인덱스)
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? `app/core/`가 `app/books/`를 import하지 않는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/3-book-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (리비전의 ID, 모델 클래스의 이름, `clean_db`가 모델 두 행을 지키는 방법을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 6절에 없는 테이블, 컬럼, 인덱스를 더하지 마라. 음악 영역(`tracks`, `segments`, `segment_embeddings`)과 읽기 상태, 기록 영역의 테이블도 만들지 마라. 이유: 그 테이블들은 이후 Epic의 일이다.
- 6절의 스키마가 구현할 수 없거나 서로 어긋나 보이면 스키마를 고쳐서 진행하지 마라. `blocked`로 적고 멈춘다. 이유: README의 SQL과 이후 Epic이 이 스키마에 기댄다.
- repository, 포트, service를 이 step에서 만들지 마라. 이유: 뒤의 step의 일이다.
- 개발용 데이터베이스나 운영 데이터베이스에 마이그레이션을 적용하지 마라. 이유: 테스트는 testcontainers의 데이터베이스만 쓴다(DEVELOPMENT.md 4.3절).
- 기존 테스트를 깨뜨리지 마라
