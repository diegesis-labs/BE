# Step 0: music-models

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.1 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, TC-5.1.1 ~ TC-5.1.7
- `docs/ADR.md` — **ADR-047**(모델로 가는 외래 키), **ADR-060**(곡마다 버전으로 쌓는다), **ADR-062**(음원의 키), **ADR-066**(코드 배치)
- `app/books/models.py`, `app/core/models.py`, `app/core/database.py` — 책 영역의 모델과 `embedding_models`, `Base`
- `migrations/env.py`, `migrations/versions/e4251c1bcbc8_create_book_tables.py` — 마이그레이션이 모델을 알게 되는 방법과 책 테이블의 마이그레이션
- `tests/books/test_models.py`, `tests/support/postgres.py`, `tests/support/embedding_models.py` — 모델과 마이그레이션을 실제 데이터베이스로 확인하는 방법

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

음악 영역의 테이블 넷의 모델과 마이그레이션을 만든다. 저장하고 읽는 코드는 이후 step의 일이다.

### `app/music/models.py`

`tracks`, `track_versions`, `track_segments`, `segment_embeddings`의 모델을 선언한다(`app/music/__init__.py`도 만들고, `.gitkeep`이 있으면 지운다). **테이블의 이름, 컬럼, 타입, 제약, 인덱스는 `docs/ARCHITECTURE.md` 6절의 음악 영역의 그림과 설명을 그대로 따른다.** 이 파일에 옮겨 적지 않았으니 6절을 읽고 만든다. 6절에 적혀 있지 않은 것을 더하지 않는다. 반드시 있어야 하는 것은 다음과 같다.

- `tracks.id`는 묶음의 곡 ID(문자열)이며 `^[a-z0-9_-]{1,64}$`를 데이터베이스의 CHECK 제약으로 건다. `duration_ms`는 1 이상이라는 CHECK 제약을 건다. `storage_key`는 유니크다. `is_excluded`는 적지 않으면 `false`다(서버 기본값).
- `track_versions`는 (곡, `version_no`)가 유니크이고, 곡마다 `is_current`가 참인 행이 하나뿐이도록 **부분 유니크 인덱스**를 건다(`is_current` 전체에 유니크를 걸지 않는다).
- `track_segments`는 (버전, `external_id`)가 유니크이고, `start_ms >= 0`과 `end_ms > start_ms`의 CHECK 제약을 건다. 평가 라벨 네 컬럼(`valence`, `arousal`, `tags`, `gems`)은 `NULL`이 될 수 있다. 타입은 책 영역의 `scenes`와 같게 둔다.
- `segment_embeddings.embedding`은 **차원을 고정하지 않은** `vector`다. 구간으로 가는 외래 키는 `ON DELETE CASCADE`, **모델(`embedding_models`)로 가는 외래 키에는 CASCADE를 걸지 않는다**(ADR-047).
- 곡 → 버전 → 구간 → 벡터로 내려가는 외래 키는 모두 `ON DELETE CASCADE`다. `DELETE FROM tracks WHERE id = ...` 한 문장으로 딸린 행이 모두 지워져야 한다(D-62).

### 마이그레이션

`uv run alembic revision --autogenerate -m "create music tables"`로 만들고 손으로 다듬는다. `migrations/env.py`가 `app.music.models`를 import하게 한다. 되돌리기(`downgrade`)는 네 테이블만 지우고, Epic 1과 Epic 3의 테이블, `embedding_models`의 행, `vector` 확장은 건드리지 않는다.

### 테스트 — `tests/music/test_models.py`

`integration` 테스트다(`tests/books/test_models.py`와 같은 방식으로 실제 PostgreSQL에 마이그레이션을 올려 SQL로 확인한다). TC-5.1.1부터 TC-5.1.7까지를 옮긴다. TC-5.1.6과 TC-5.1.7은 저장소가 아직 없으므로 행을 SQL이나 모델로 직접 넣는다.

## Acceptance Criteria

```bash
uv run pytest tests/music/test_models.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 곡 ID의 CHECK 제약을 빼거나 길이만 검사해도 초록이면 TC-5.1.2가 틀렸다(`Track`, `a.b`, 빈 문자열, 65자를 모두 넣어 본다).
- 부분 유니크 인덱스를 빼도, `is_current` 컬럼 전체에 유니크를 걸어도 초록이면 TC-5.1.3이 틀렸다(서로 다른 두 곡이 각각 현재 버전을 가질 수 있어야 하고, 한 곡에 `false`인 버전이 둘 있을 수 있어야 한다).
- `external_id`에 버전 없이 유니크를 걸어도 초록이면 TC-5.1.4가 틀렸다.
- 외래 키의 `ON DELETE CASCADE`를 하나라도 빼도 초록이면 TC-5.1.6이 틀렸다(버전, 구간, 벡터를 각각 센다).
- 모델로 가는 외래 키에 CASCADE를 걸어도 초록이면 TC-5.1.7이 틀렸다.
- `downgrade`가 비어 있거나 책 영역의 테이블을 지워도 초록이면 TC-5.1.1이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (모델 클래스의 이름, 마이그레이션 파일의 이름과 revision, 제약과 인덱스의 이름을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `app/music/repository.py`와 포트를 만들지 마라. 이유: 다음 step들의 일이다.
- `embedding_models`의 모델을 `app/music/`으로 옮기거나 다시 선언하지 마라. 이유: 책과 음악이 함께 쓰는 테이블이며 `app/core/models.py`에 있다(ADR-066).
- 벡터 인덱스(HNSW, IVFFlat)를 만들지 마라. 이유: 검색은 E6의 일이고, 차원을 고정하지 않은 컬럼에는 인덱스를 걸 수 없다.
- 좋아요, 싫어요, 선곡 기록의 테이블을 만들지 마라. 이유: E6과 E7의 일이다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
