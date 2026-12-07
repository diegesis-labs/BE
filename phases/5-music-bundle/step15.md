# Step 15: readme-sql

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-5/E5-music-bundle.md` — S5.8 전체, "끝나는 조건"
- `docs/backlog/epic-5/testcase.md` — TC-5.8.1 ~ TC-5.8.3
- `docs/DECISIONS.md` — **D-58**, **D-62**(곡을 SQL로 빼거나 지운다), **D-65**
- `docs/ADR.md` — **ADR-047**, **ADR-060**, **ADR-062**(음원을 올리고 지우는 방법), **ADR-064**
- `docs/INFRA.md` 3.3절 — 버킷, 토큰 둘, 음원을 올리는 방법
- `README.md` — **전체를 읽는다.** 특히 예시 묶음을 만들고 올리는 절, 예시 책을 지우는 절, 허용 목록의 SQL 절, 로컬에서 서버를 띄우는 절, 운영의 환경변수 값을 바꾸는 절
- `tests/infra/test_readme_bundle_sql.py`, `tests/infra/test_readme_allowlist.py`, `tests/support/readme.py` — README의 SQL을 읽어 실행하는 테스트와 도구(`section_sql`, `run_blocks`)
- `docs/backlog/epic-3/testcase.md` — TC-3.7.2
- `scripts/make_sample_music_bundle.py` — step 14의 스크립트
- `tests/support/music.py` — 곡을 저장하는 도우미

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라.

## 작업

README에 음악을 운영하는 방법을 쓰고, README의 SQL이 실제 스키마에서 동작하는지 확인하는 테스트를 만든다.

### `README.md`

기존 절의 문체와 형식을 따른다. 아래의 절을 더하거나 넓힌다.

1. **"곡을 검색에서 빼고 되돌리기"** (새 절, 이름은 이 글자 그대로)
   - 빼는 SQL과 되돌리는 SQL을 `sql` 코드 블록으로 **이 순서대로** 싣는다. `tracks.is_excluded`만 바꾼다. 곡의 버전과 구간은 건드리지 않는다.
   - 예로 드는 곡 ID를 하나 정해 두 블록에 똑같이 쓴다.
   - 뺀 곡은 다시 올려도 뺀 채로 남는다는 것, 관리자의 목록에는 계속 보인다는 것을 적는다(D-62).
2. **"곡 지우기"** (새 절, 이름은 이 글자 그대로)
   - `tracks`의 행만 지우는 SQL을 `sql` 코드 블록으로 싣는다. 딸린 버전, 구간, 벡터는 `ON DELETE CASCADE`로 지워진다. 딸린 테이블을 하나씩 지우는 문장을 적지 않는다.
   - 저장소의 음원 파일은 SQL로 지워지지 않는다. 음원을 지우는 방법(음악팀용 토큰으로 `rclone`을 쓰거나 Cloudflare 콘솔에서 지움)을 같은 절에 적는다. 키는 `audio/<음원 파일 이름>`이다.
3. **예시 음악 묶음을 만들고 올리는 방법.** 예시 묶음을 만들고 올리는 기존 절에 더한다.
   - 스크립트의 명령, 출력 경로(`samples/sample-music.zip`).
   - 올리기 전에 버킷에 `audio/sample_moonlight_sonata.mp3`가 있어야 한다는 것. 없으면 `422`가 난다.
   - 올리는 명령은 예시 책과 같은 경로(`POST /api/admin/bundles`)다.
4. **로컬에서 음원 기능을 쓰는 방법.** 로컬에서 서버를 띄우는 절에 더한다.
   - `.env.local`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`를 넣는다. 값은 팀에서 받는다. 로컬도 운영과 같은 버킷을 읽기 전용 토큰으로 읽는다(ADR-064).
   - compose로 띄울 때 그 값을 넘기는 방법(`docker compose --env-file .env.local up ...`).
   - 값이 없어도 서버는 뜨고, 음악 묶음의 적재와 곡 조회의 음원 주소만 `500`으로 실패한다는 것.
5. **예시 책을 지우는 절을 예시 음악도 함께 지우는 절로 넓힌다.**
   - SQL은 **책과 곡을 먼저 지우고 `test-random` 모델을 나중에 지운다.** 벡터가 남아 있는 모델은 지워지지 않기 때문이다(ADR-047).
   - 절의 이름을 바꾸면, 그 절을 이름으로 읽는 기존 테스트(`tests/infra/test_readme_bundle_sql.py`, TC-3.7.2)도 새 이름으로 고친다. README의 다른 곳이나 문서에서 그 절로 가는 링크가 있으면 함께 고친다.
   - 예시 음원 파일을 버킷에서 지우는 일은 2번의 방법을 가리킨다.
6. 운영의 환경변수 값을 바꾸는 절에, `.env.prod`에 `R2_`로 시작하는 네 값이 반드시 있어야 한다는 것을 한 줄 더한다.

못 박을 것:

- **README에 실제 값을 적지 않는다.** Cloudflare 계정 ID, 토큰의 값, 실제 쿠키 값, 운영의 주소를 적지 않는다. 계정 ID의 예시가 필요하면 `0123456789abcdef0123456789abcdef`를 쓴다.
- README는 사용법을 적는 문서다. 결정의 이유를 길게 적지 않고 `docs/`의 문서로 링크한다. 이전 설계나 변경 경위를 적지 않는다.
- SQL은 README에만 있다. 테스트 코드에 옮겨 적지 않는다.

### 테스트

테스트를 먼저 쓴다. `integration` 테스트이며, 마이그레이션한 실제 데이터베이스에서 README의 `sql` 블록을 **읽어서** 적힌 순서대로 실행한다(`tests/support/readme.py`).

- `tests/infra/test_readme_track_sql.py`(새 파일) — TC-5.8.1, TC-5.8.2. README가 예로 든 곡 ID는 README의 SQL에서 읽어 내거나, 테스트가 그 ID의 곡을 저장한다. 다른 곡 하나를 함께 저장해 그 곡이 그대로인지 본다. TC-5.8.1은 빼는 블록 뒤와 되돌리는 블록 뒤에 각각 `tracks`를 본다. TC-5.8.2는 그 절에 음원 파일을 지우는 방법이 적혀 있는지(`rclone`이나 Cloudflare 콘솔이라는 말이 있는지)도 본다.
- `tests/infra/test_readme_bundle_sql.py` — TC-5.8.3. `test-random`의 벡터를 가진 예시 책 세 권과 예시 곡 `sample_moonlight_sonata`, `muq-mulan`의 벡터를 가진 책 `keep-me`와 곡 `keep_me`를 저장한 뒤 절의 SQL을 실행한다. TC-3.7.2의 기존 케이스는 절의 이름만 맞춰 고친다.
- README에 32자리 16진수(계정 ID의 모양)가 예시 값 말고는 없는지 확인하는 테스트를 하나 둔다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_readme_track_sql.py tests/infra/test_readme_bundle_sql.py tests/infra/test_readme_allowlist.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 테스트가 SQL을 코드에 옮겨 적어 실행해도 초록이면 틀렸다(README의 그 절에서 SQL을 지우면 테스트가 빨개져야 한다).
- 빼는 SQL이 다른 곡까지 바꾸거나 버전을 지워도 초록이면 TC-5.8.1이 틀렸다.
- 되돌리는 SQL이 없어도 초록이면 TC-5.8.1이 틀렸다.
- 곡을 지운 뒤 버전, 구간, 벡터가 남아도 초록이면 TC-5.8.2가 틀렸다.
- 예시 곡을 지우지 않은 채 `test-random` 모델을 지우게 적어 그 문장이 외래 키 위반으로 실패하는데도 초록이면 TC-5.8.3이 틀렸다(`run_blocks`가 오류 없이 끝나야 한다).
- `muq-mulan`의 책과 곡까지 지워도 초록이면 TC-5.8.3이 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가?
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
3. 결과에 따라 `phases/5-music-bundle/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (README에 더하거나 이름을 바꾼 절의 이름, 예로 든 곡 ID, 고친 기존 테스트를 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- `is_excluded`를 바꾸거나 곡을 지우는 API나 스크립트를 만들지 마라. 이유: SQL로 하기로 했다(D-62).
- README에 실제 계정 ID, 토큰, 쿠키 값, 운영의 주소를 적지 마라. 이유: 이 레포는 공개다.
- `docs/` 아래의 문서를 고치지 마라(README의 절 이름을 바꿔 생긴 링크만 예외). 이유: 계약과 결정은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- `app/`의 코드를 고치지 마라. 이유: 이 step은 문서와 그 테스트만 다룬다. 스키마가 README의 SQL과 맞지 않으면 README를 고친다.
- `phases/5-music-bundle/MANUAL.md`와 `manual.postman_collection.json`을 고치지 마라. 이유: 사람이 쓰는 점검표다.
- 실제 Cloudflare 계정 ID, R2 토큰의 값을 코드, 테스트, 주석, `index.json`의 summary에 적지 마라. 예시에는 `0123456789abcdef0123456789abcdef`를 쓴다. 이유: 이 레포는 공개다.
- 테스트에서 R2나 다른 네트워크에 요청하지 마라. 이유: 검사는 토큰이 없는 CI에서 돈다(ADR-064).
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "오류 하나"를 "오류가 하나 이상"으로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
