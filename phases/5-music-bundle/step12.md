# Step 12: inspector-repository

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — "못 박을 것 (Epic 전역)", S5.5 전체
- `docs/backlog/epic-5/testcase.md` — 문서 머리, S5.5의 머리말, TC-5.5.1 ~ TC-5.5.13, 하위 표 "찾을 말의 경우"
- `docs/API.md` 4.12절 — 응답의 필드와 순서, `q`와 `sort`의 뜻
- `docs/ADR.md` — **ADR-053**(실수의 표기), **ADR-054**, **ADR-060**, **ADR-063**
- `app/core/ports.py`의 `TrackInspector`와 그 레코드, 독스트링의 약속 — step 11
- `app/music/repository.py` — step 2의 `MusicRepository`(저장 기능)
- `app/music/models.py`
- `app/books/repository.py` — `inspect_books`, `inspect_version`, `inspect_chapter`, 담을 수 없는 값을 가리는 `_storable_text`와 `_storable_integer`, 32비트 실수를 그대로 읽는 방법, 모델 이름의 순서(`COLLATE "C"`)
- `tests/books/test_repository_inspector.py` — 관리자용 책 조회 저장소의 테스트
- `tests/support/music.py`(`normal_tracks`, `old_tracks`, `sized_tracks`, `save_tracks_and_commit`), `tests/support/statements.py`

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

`MusicRepository`에 `TrackInspector` 포트의 세 기능을 구현한다. 저장 기능(step 2)의 동작은 바꾸지 않고, 읽기 기능을 더하기만 한다.

### `app/music/repository.py`

```python
async def inspect_tracks(self, *, limit: int, offset: int, sort: TrackSort, query: str | None) -> InspectedTrackPage
async def inspect_track(self, track_id: str) -> InspectedTrack | None
async def inspect_track_version(self, track_id: str, version_no: int) -> InspectedTrackVersion | None
```

못 박을 것:

- **목록.**
  - 순서 `id`는 곡 ID의 오름차순, `recent`는 `updated_at`의 내림차순이며 같으면 곡 ID의 오름차순이다. 곡 ID의 순서는 데이터베이스의 로캘에 기대지 않게 한다(책 조회가 `COLLATE "C"`를 쓴 것과 같다). 쪽을 넘겨도 곡이 빠지거나 두 번 나오지 않는다.
  - `total_count`는 찾을 말에 맞는 곡 **전체의** 수다. `limit`과 `offset`의 영향을 받지 않는다. `offset`이 그 수 이상이면 곡은 빈 목록이고 수는 그대로다.
  - 곡마다 `current_version_no`(현재 버전의 번호), `version_count`(버전의 수), `segment_count`(**현재 버전의** 구간 수)를 담는다. 옛 버전의 구간을 세지 않는다. 구간이 없는 곡은 `0`이고 목록에서 빠지지 않는다. `is_excluded`인 곡도 목록에 있다.
- **찾을 말.** 곡 ID가 그 말로 시작하거나, 제목에 그 말이 들어 있거나, 아티스트에 그 말이 들어 있는 곡이다. 영문의 대소문자를 가리지 않는다. 곡 ID는 앞에서부터만 견준다. **`%`, `_`, `\`는 그 글자 그대로 찾는다.** 패턴으로 해석하지 않도록 이스케이프한다. 곡 ID에 `_`가 들어 있기 때문이다.
- **곡 하나.** 곡 정보와 버전의 목록을 돌려준다. 버전은 `version_no`의 내림차순이고, 버전마다 **그 버전의** 구간 수를 담는다.
- **버전 하나.**
  - 구간은 `start_ms`의 오름차순이고 같으면 `external_id`의 순서(로캘에 기대지 않는 순서)다. 구간의 ID는 `track_segments.external_id`다.
  - `embedding_models`에는 그 버전의 구간에 벡터가 하나라도 저장된 모델만, 모델 이름의 오름차순으로 담는다. 구간마다의 모델 이름도 오름차순이다.
  - 평가 라벨이 없는 구간의 네 값은 `None`이다. 빈 목록이나 `0`으로 바꾸지 않는다.
  - `valence`와 `arousal`은 **저장한 값 그대로** 돌려준다. `REAL` 컬럼의 값을 64비트로 넓힌 표기(`-0.6000000238418579`)로 내지 않는다. 책 조회의 장면이 쓴 방법과 같게 한다(ADR-053).
  - 구간이 없는 버전은 `None`이 아니다. 구간과 모델이 빈 튜플인 버전이다.
  - 다른 곡의 버전이나 같은 곡의 다른 버전의 구간이 섞이지 않는다.
- **담을 수 없는 값.** 32비트 정수를 넘는 `version_no`(음수 쪽도), U+0000이나 짝이 없는 서로게이트가 든 곡 ID와 찾을 말, 64비트 정수를 넘는 `offset`을 받으면 문장을 보내지 않고 `None`이나 빈 쪽(전체의 수 `0`)을 돌려준다. 데이터베이스의 오류를 잡아서 처리하지 않고, 보내기 전에 가린다.
- **문장의 수.** 세 기능 모두 곡이나 구간의 수와 상관없이 정해진 수의 문장으로 읽는다. 곡마다, 구간마다 질의하지 않는다.
- **벡터의 값을 읽지 않는다.** 어느 문장도 `segment_embeddings.embedding` 컬럼을 고르지 않는다. 필요한 컬럼만 고른다.
- **읽기만 한다.** `SELECT`만 보내고, 행을 잠그거나 커밋하지 않는다.

### 테스트 — `tests/music/test_repository_inspector.py` (새 파일)

`integration` 테스트다. 테스트를 먼저 쓴다. 곡은 step 2의 저장 기능으로 넣는다. TC-5.5.1부터 TC-5.5.13까지를 옮긴다.

- TC-5.5.3: "따로 커밋해 저장한다"는 저장할 때마다 커밋해 `updated_at`이 다르게 한다는 뜻이다. 한 트랜잭션에 넣은 세 곡은 `updated_at`이 같다.
- TC-5.5.5: 하위 표 "찾을 말의 경우"의 **모든 행**을 매개변수로 옮긴다. 곡 넷은 표의 값 그대로 저장한다(`tests/support/music.py`에 도우미를 더해도 된다). `piano` 행의 기대는 `piano_demo`와 `track_0001101` 두 곡이다.
- TC-5.5.9: 모델 `test-random`과 `muq-mulan`의 벡터를 `test-random`부터 넣는다. 책 조회의 테스트처럼, 이름의 순서와 `embedding_models.id`의 순서가 반대가 되게 해서 이름으로 정렬하는지 본다.
- TC-5.5.12: `recorded_statements`로 보낸 문장을 센다. 곡 3개·구간 3개인 상태와 곡 300개·구간 3,000개인 상태에서 세 기능의 문장 수가 각각 같고, 모든 문장이 `SELECT`이며, `embedding`이라는 컬럼을 고르지 않는다.
- `tests/core/test_ports.py`에 `MusicRepository`가 `TrackInspector`를 만족한다는 확인을 더한다.

## Acceptance Criteria

```bash
uv run pytest tests/music/ tests/core/test_ports.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 옛 버전의 구간까지 세어 `track_a`의 `segment_count`가 `5`가 되어도, 버전마다 곡이 한 번씩 나와도, 구간이 없는 `track_c`가 빠져도 초록이면 TC-5.5.2가 틀렸다.
- `created_at`으로 정렬해도, 시각이 같을 때의 순서가 정해지지 않아도 초록이면 TC-5.5.3이 틀렸다.
- `total_count`가 그 쪽의 곡 수여도 초록이면 TC-5.5.4가 틀렸다.
- 곡 ID의 중간에 든 말로 찾아져도(`0001100`, `demo`로 `piano_demo`), 대소문자를 가려도(`STREETS`), `%`나 `_`를 패턴으로 해석해 모든 곡이 나와도 초록이면 TC-5.5.5가 틀렸다.
- 찾을 말이 있을 때 `total_count`가 전체 곡의 수(`5`)여도 초록이면 TC-5.5.6이 틀렸다.
- 버전의 목록이 번호의 오름차순이어도, 버전마다의 구간 수가 최신 버전의 수로 같아도 초록이면 TC-5.5.7이 틀렸다.
- 옛 버전을 조회했는데 최신 버전의 구간이 섞여도, 구간이 없는 버전을 `None`으로 돌려줘도, 없는 라벨을 빈 튜플이나 `0.0`으로 바꿔도 초록이면 TC-5.5.8이 틀렸다.
- 구간이나 모델을 넣은 순서대로 내도 초록이면 TC-5.5.9가 틀렸다.
- `valence`가 `-0.6000000238418579`로 나와도, 소수 둘째 자리로 반올림해 `0.1234567`이 `0.12`가 되어도 초록이면 TC-5.5.10이 틀렸다.
- `version_no`가 `2147483648`이거나 곡 ID에 U+0000이 있을 때 데이터베이스의 예외가 올라와도 초록이면 TC-5.5.11이 틀렸다.
- 구간마다 모델을 따로 질의해도, 벡터의 컬럼을 읽어도 초록이면 TC-5.5.12가 틀렸다.
- `is_excluded`인 곡을 목록에서 빼도 초록이면 TC-5.5.13이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (세 기능이 각각 보내는 문장의 수와 내용, 찾을 말을 이스케이프하는 방법, 담을 수 없는 값을 가리는 도우미, 테스트 도구에 더한 것을 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- step 2의 저장 기능(`save_track_versions`, `find_loaded_tracks`, `list_embedding_models`)의 동작을 바꾸지 마라. 이유: 이 step은 읽기 기능을 더하기만 한다.
- 경로와 응답 형식을 만들지 마라. 이유: 다음 step의 일이다.
- 데이터베이스의 오류를 `try`/`except`로 잡아 "없음"으로 바꾸지 마라. 이유: 세션이 실패한 상태로 남는다. 보내기 전에 값을 가린다(책 조회와 같은 방식).
- 벡터의 값을 읽어 와 Python에서 세지 마라. 이유: 구간마다 실수 수백 개를 읽게 된다(ADR-063).
- 독자용 읽기(검색 후보, `is_excluded`를 뺀 조회)를 만들지 마라. 이유: E6의 일이다.
- 전문 검색 인덱스나 `pg_trgm` 확장을 더하지 마라. 이유: 이 Epic의 계약에 없고 마이그레이션이 늘어난다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
