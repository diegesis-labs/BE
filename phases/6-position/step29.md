# Step 29: readme-spotify

## 읽어야 할 파일

먼저 아래 파일들을 읽고 이 step의 근거와 설계 의도를 파악하라:

- `docs/backlog/epic-6/E6-position.md` — "못 박을 것 (Epic 전역)"(특히 앞 Epic의 테스트 가운데 고칠 수 있는 것의 목록), S6.9의 T6.9.2와 "못 박을 것", "끝나는 조건"
- `docs/backlog/epic-6/testcase.md` — "정상 상태", TC-6.9.3, 그리고 사람이 README를 보고 무엇을 하는지 알기 위해 TC-6.9.4
- `docs/INFRA.md` 3.10절 — Spotify 연결 설정. 대시보드의 등록, 돌아올 주소, 로컬에서 쓸 때 함께 등록할 것, "테스트가 끝난 뒤"
- `docs/API.md` 4.13절 — Spotify 연결의 네 경로
- `docs/ADR.md` — **ADR-073**(연결의 흐름과 토큰의 저장), **ADR-074**(로컬의 프론트엔드 주소), **ADR-026**(로컬 점검의 방법)
- `docs/DECISIONS.md` — **D-69**(연결 정보를 지운다), **D-20**(한 정보는 한 문서에만 적는다)
- `README.md` — **전체를 읽는다.** 특히 "로컬에서 음원 기능 쓰기", 앞 step이 더한 위치 알림의 절, "허용 목록에 사람 넣고 빼기", "예시 책과 예시 음악 지우기", "운영의 허용 목록"(운영에서 SQL을 실행하는 방법)
- `tests/support/readme.py`, `tests/support/test_readme.py` — README의 절을 제목으로 찾아 `sql` 블록을 읽고 실행하는 도구(`read_readme`, `section_lines`, `section_sql`, `code_blocks`, `run_blocks`, `fetch`, `mutate`)
- `tests/infra/test_readme_bundle_sql.py`, `tests/infra/test_readme_track_sql.py`, `tests/infra/test_readme_allowlist.py` — README의 SQL을 읽어 실행하는 테스트의 본보기. 앞 step이 선곡 기록이 있는 상태에서 "예시 책과 예시 음악 지우기"를 확인하게 고쳤다. **선곡 기록을 넣는 방법**과, README를 일부러 틀리게 바꿔(`mutate`) 확인이 실패하는지 보는 방법을 본다. README에 실제 값처럼 보이는 글자가 없는지 보는 테스트(`long_hex_values`)도 본다.
- `tests/support/recommendation.py`, `tests/support/test_recommendation.py` — testcase.md의 "정상 상태"를 실제 데이터베이스에 만드는 도우미(`BOOK_A`, `add_embedding_models`, `save_normal_books`, `save_normal_tracks`, `StoredBooks`, `StoredTracks`)
- `app/spotify/models.py`, `app/spotify/repository.py`, 그 마이그레이션 — `spotify_connections`의 열과 제약, 연결을 저장하는 메서드
- `app/recommendation/models.py`, `app/recommendation/repository.py` — `recommendations`의 열과 선곡 기록을 저장하는 메서드
- `app/books/models.py`의 `ReadingProgressModel`, `app/books/repository.py`의 `save_position` — `reading_progress`의 열과 읽은 위치를 저장하는 메서드
- `tests/books/test_router_integration.py`의 `add_login` — 테스트가 `users`의 행을 넣는 방법
- `scripts/spotify_check.py`의 독스트링 — 앞 step이 만든 점검 스크립트. 실행하는 명령, 실행하기 전에 필요한 것, 종료 코드
- `phases/6-position/MANUAL.md` — "점검을 준비하는 순서"와 "Spotify 연결과 지정 곡 재생 (TC-6.9.4)". 사람이 README의 어느 절을 보라고 안내받는지 본다. **읽기만 하고 고치지 않는다.**

이전 step에서 만들어진 코드를 꼼꼼히 읽고, 설계 의도를 이해한 뒤 작업하라. 도우미와 저장소의 정확한 시그니처는 `phases/6-position/index.json`에 적힌 앞 step들의 summary와 위 파일에서 확인한다.

## 작업

README에 Spotify 연결을 쓰는 방법과 저장된 연결을 지우는 SQL을 쓰고, 그 SQL이 마이그레이션한 스키마에서 동작하는지 확인하는 테스트를 만든다. `app/`의 코드는 고치지 않는다.

### `README.md`

기존 절의 문체와 형식을 따른다(존댓말, 번호를 매긴 순서, 다른 문서로 가는 링크의 모양). 절을 둘 더한다. **이미 있는 절의 이름은 바꾸지 않는다.** 앞 Epic의 테스트가 절을 이름으로 찾는다.

1. **"로컬에서 Spotify 연결 쓰기"** (새 절, 이름은 이 글자 그대로). "로컬에서 서버 띄우기" 아래의 "로컬에서 음원 기능 쓰기"(와 앞 step이 더한 위치 알림의 절이 있으면 그 절) 뒤에 둔다. 담는 것은 다음과 같다.
   - 이 절이 무엇을 위한 것인지 한 문장. 지정 곡을 Spotify로 재생하려면 사용자가 Spotify 계정을 연결해야 한다는 것과 [API.md 4.13절](docs/API.md#413-spotify-연결)로 가는 링크.
   - **로컬에서 쓸 때의 주소.** `.env.local`의 `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 두고, 브라우저에서도 그 주소로 연다는 것(`localhost`로 열지 않는다). 그 이유와, 이 주소에서 Google 로그인과 음원 재생이 되도록 함께 등록해 둘 것은 적지 않고 [CONFIGURATION.md 3.7절](docs/CONFIGURATION.md#37-spotify-연결)과 [INFRA.md 3.10절](docs/INFRA.md#310-spotify-연결-설정)로 링크한다. Spotify 연결을 쓰지 않을 때에는 `http://localhost:5173`으로 되돌린다는 것도 한 줄 적는다.
   - **`.env.local`의 값.** `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`의 세 이름. Client ID와 secret은 백엔드 담당자에게 받는다. **암호화 키를 만드는 명령은 README에 옮겨 적지 않고** CONFIGURATION.md 3.7절을 가리킨다. 세 값이 비어 있을 때 서버가 어떻게 동작하는지도 그 절로 링크한다.
   - 값을 넣은 뒤 서버를 다시 띄우는 명령. "로컬에서 음원 기능 쓰기"와 같은 명령(`docker compose --env-file .env.local up --build -d --wait`)이다.
   - **점검 스크립트를 실행하는 방법.** 명령은 `bash` 코드 블록에 `uv run python scripts/spotify_check.py`로 적는다(인자가 없다). 스크립트가 프론트엔드를 대신하는 화면을 `FRONTEND_URL`의 주소에 띄운다는 것, 그래서 프론트엔드의 개발 서버가 그 포트를 쓰고 있으면 먼저 내린다는 것, 브라우저에서 `http://127.0.0.1:5173`을 열어 화면의 순서대로 로그인, Spotify 연결, 토큰 받기, 지정 곡 재생, 연결 끊기를 한다는 것, `FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면 스크립트가 멈춘다는 것, 끝낼 때에는 Ctrl+C를 누른다는 것을 적는다. 재생까지 보려면 앱에 등록된 Premium인 Spotify 계정과 허용 목록에 있는 Google 계정이 필요하다는 것을 적고, 등록은 INFRA.md 3.10절로, 허용 목록은 README의 "허용 목록에 사람 넣고 빼기"로 링크한다. 스크립트의 실제 동작은 `scripts/spotify_check.py`의 독스트링과 맞춘다(독스트링과 다르게 적지 않는다).
2. **"저장된 Spotify 연결 지우기"** (새 절, 이름은 이 글자 그대로). "예시 책과 예시 음악 지우기"의 뒤, "알아 둘 것"의 앞에 둔다.
   - `sql` 코드 블록 하나에 **`spotify_connections`의 모든 행을 지우는** SQL을 싣는다. 조건(`WHERE`)이 없다. 다른 테이블을 건드리는 문장을 적지 않는다. 트랜잭션을 여닫는 방식은 "예시 책과 예시 음악 지우기"의 블록을 따른다.
   - 언제 실행하는지(실사용 테스트가 끝난 뒤. [INFRA.md 3.10절](docs/INFRA.md#310-spotify-연결-설정), [DECISIONS.md](docs/DECISIONS.md)의 D-69), 운영에서는 "운영의 허용 목록"처럼 Neon 콘솔의 SQL Editor에서 실행한다는 것을 적는다.
   - **사용자, 선곡 기록, 읽은 위치는 지워지지 않는다**는 것을 적는다. 지운 뒤에 사용자가 다시 연결할 수 있다는 것, 사용자는 그 전에도 화면에서 스스로 연결을 끊을 수 있다는 것도 적는다.

못 박을 것:

- **README에 실제 값을 적지 않는다.** Spotify의 Client ID와 secret, 암호화 키, 토큰, 암호문, 쿠키의 값, 운영의 주소, 사람의 이메일을 적지 않는다. Client ID의 예시가 꼭 필요하면 `0123456789abcdef0123456789abcdef`만 쓴다. Fernet의 키나 암호문처럼 보이는 예시 값도 만들어 적지 않는다.
- **README는 사용법을 적는 문서다.** 한 정보는 한 문서에만 적는다(D-20). 설정값의 뜻과 기본값, 암호화 키를 만드는 명령, 값이 비어 있을 때의 동작은 CONFIGURATION.md 3.7절에, 대시보드의 등록과 돌아올 주소는 INFRA.md 3.10절에, 경로의 요청과 응답은 API.md 4.13절에 있다. README는 그것을 옮겨 적지 않고 링크한다. 결정의 이유, 이전 설계, 변경 경위를 적지 않는다.
- **SQL은 README에만 있다.** 테스트 코드에 옮겨 적지 않는다(E6 S6.9 "못 박을 것").
- README의 다른 절에서 이 두 절로 가는 링크를 더하는 것은 된다. 다른 절의 내용을 고쳐 쓰지는 않는다.

### 테스트 — `tests/infra/test_readme_spotify_sql.py` (새 파일)

**테스트를 먼저 쓴다.** README에 절이 없는 상태에서 기대한 이유(그 제목의 절이 없다는 `ValueError`)로 실패하는 것을 본 뒤 README를 쓴다. 이 step은 RED를 커밋으로 남기지 않는다.

**TC-6.9.3** (`integration`. 마이그레이션한 실제 데이터베이스, `clean_db`)

- 상태를 만든다.
  - `users`에 `reader`와 `other`를 넣는다. step 14가 `tests/support/recommendation.py`에 만든 `add_normal_users`를 쓰고, 사용자를 이 파일에서 다시 만들지 않는다. 로그인 상태는 필요 없다.
  - **`reader`와 `other`의 Spotify 연결**을 실제 저장소(`app/spotify/repository.py`)로 넣고 커밋한다. 암호문의 자리에는 `enc(refresh-1)` 같은 가짜 글자를 넣는다. 실제 키로 암호화하지 않아도 된다.
  - **`reader`의 선곡 기록과 읽은 위치.** 책과 음악은 `tests/support/recommendation.py`의 `save_normal_books`와 `save_normal_tracks`로 만든다. **"정상 상태"를 이 파일에서 다시 만들지 않는다.** 책 ID는 그 파일의 상수 `BOOK_A`를 쓴다(testcase.md의 `book_a`를 글자 그대로 쓰지 않는다. `books.id`가 밑줄을 받지 않는다). 선곡 기록은 `reader`가 `book_a`의 장면에서 받은 후보로 실제 저장소(`RecommendationRepository`)로 넣고, 읽은 위치는 (`reader`, `book_a`)에 `BooksRepository.save_position`으로 넣는다. 선곡 기록은 step 19가 `tests/infra/test_readme_bundle_sql.py`에 만든 도우미 `save_recommendation`을 import해 넣는다(그 이름이 없으면 그 파일에서 선곡 기록을 넣는 도우미를 찾아 쓴다).
- 실행하기 전에 `users`, `recommendations`, `reading_progress`, `spotify_connections`의 행을 읽어 둔다(`fetch`). 넷 모두 비어 있지 않아야 한다(`spotify_connections`는 두 행이다). 빈 상태에서 "그대로"를 단언하면 아무것도 확인하지 못한다.
- README의 "저장된 Spotify 연결 지우기" 절의 `sql` 블록을 `section_sql`로 **읽어서** `run_blocks`로 적힌 그대로 실행한다. 오류와 경고 없이 끝난다.
- 실행한 뒤 **다른 연결로**(`fetch`) 읽는다. `spotify_connections`에 행이 없다. `users`, `recommendations`, `reading_progress`의 행은 실행하기 전과 **행 하나하나가 같다**(행의 수만 견주지 않는다).
- **README를 일부러 틀리게 바꾼 문서로 같은 확인을 돌려 실패하는지 본다**(`mutate`. 확인하는 부분을 함수 하나로 두고 README 그대로와 바꾼 문서에 함께 쓴다. `tests/infra/test_readme_bundle_sql.py`의 `check_delete_section`과 `test_delete_check_fails_on_wrong_readme`의 구성이다). 적어도 아래의 경우를 둔다.
  - 한 사용자의 연결만 지우게 바꾼 경우(지우는 문장에 `reader`만 고르는 조건을 붙인다) → `other`의 연결이 남아 실패한다.
  - 사용자를 함께 지우게 바꾼 경우 → 외래 키 위반으로 SQL이 실패하거나 `users`가 달라져 실패한다.
  - 선곡 기록을 함께 지우게 바꾼 경우, 읽은 위치를 함께 지우게 바꾼 경우 → 그 테이블이 달라져 실패한다.
  - 테이블의 이름을 틀리게 바꾼 경우 → SQL이 실패한다.
  - 블록에 `COMMIT`이 있으면 그것을 뺀 경우 → 다른 연결에서 행이 그대로 보여 실패한다.
- 절의 제목을 바꾸거나 `sql` 블록을 지운 문서에서는 확인이 조용히 통과하지 않고 `ValueError`로 실패한다(`tests/infra/test_readme_bundle_sql.py`의 `test_renamed_section_is_not_silently_skipped`와 같은 방식).

**README의 내용** (`unit`. 데이터베이스를 쓰지 않는다)

- "저장된 Spotify 연결 지우기" 절: `sql` 블록이 하나이고, 주석과 `BEGIN`, `COMMIT`을 뺀 문장이 `spotify_connections`를 지우는 문장 하나뿐이며 `WHERE`가 없다. 절의 글에 사용자와 선곡 기록이 지워지지 않는다는 안내, INFRA.md 3.10절로 가는 링크, D-69가 있다.
- "로컬에서 Spotify 연결 쓰기" 절:
  - `http://127.0.0.1:5173`, `.env.local`, 백틱으로 감싼 `FRONTEND_URL`, `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 있다. 세 이름은 이 테스트에 적는다(`scripts/prod_env.py`의 `PROD_REQUIRED_KEYS`에서 읽지 않는다. 그 목록에는 R2의 값도 있다).
  - `(docs/CONFIGURATION.md#37-spotify-연결)`과 `(docs/INFRA.md#310-spotify-연결-설정)`으로 가는 링크가 있고, 그 두 제목의 절이 실제로 그 문서에 있다(문서를 읽어 `### 3.7 Spotify 연결`, `### 3.10 Spotify 연결 설정`을 찾는다).
  - `bash` 블록에 `uv run python scripts/spotify_check.py`가 인자 없이 한 줄로 있고, 그 파일이 레포에 있다.
  - `bash` 블록의 `docker compose`로 시작하는 줄마다 `--env-file .env.local`이 있다(`tests/infra/test_readme_track_sql.py`의 같은 단언과 같은 방식).
  - 절에 `Fernet.generate_key`가 없다(암호화 키를 만드는 명령은 CONFIGURATION.md에만 있다).
- README 전체: Fernet의 키처럼 보이는 값(base64url 43자 뒤에 `=`)과 Fernet의 암호문처럼 보이는 값(`gAAAA`로 시작하는 긴 글자)이 없다. 검출기가 그런 값을 실제로 찾아내는지도 가짜 문서로 본다(`test_long_hex_detector_finds_them`과 같은 방식. 가짜 값은 테스트가 실행할 때 만들고, 실제 키처럼 보이는 글자를 테스트 파일에 적지 않는다). 32자리 16진수는 이미 있는 테스트가 본다. 그 테스트가 README에 더한 글로 빨개지지 않아야 한다.

앞 Epic의 테스트 가운데 이 step이 고칠 수 있는 것은 Epic 문서의 목록에 있는 README의 테스트(`tests/infra/test_readme_bundle_sql.py`, `tests/infra/test_readme_track_sql.py`)뿐이며, 이 step에서는 그것도 고칠 일이 없어야 한다(절의 이름을 바꾸지 않기 때문이다). 기존 테스트의 기대값을 고쳐야 통과한다면 고치지 말고 `blocked`로 적고 멈춘다.

## Acceptance Criteria

```bash
uv run pytest tests/infra/test_readme_spotify_sql.py -v
uv run pytest tests/infra/test_readme_bundle_sql.py tests/infra/test_readme_track_sql.py tests/infra/test_readme_allowlist.py tests/support/test_readme.py -v
scripts/check.sh
```

**반증 조건** — 아래의 틀린 구현으로도 초록이면 그 테스트가 틀린 것이다.

- 테스트가 SQL을 코드에 옮겨 적어 실행해도 초록이면 TC-6.9.3이 틀렸다(README의 그 절에서 `sql` 블록을 지우거나 절의 제목을 바꾸면 테스트가 빨개져야 한다).
- README의 SQL이 한 사용자의 연결만 지워도 초록이면 TC-6.9.3이 틀렸다(상태에 `reader`와 `other`의 연결이 둘 다 있어야 잡힌다).
- README의 SQL이 사용자나 선곡 기록이나 읽은 위치를 함께 지워도 초록이면 TC-6.9.3이 틀렸다. 상태에 선곡 기록과 읽은 위치가 없어 "그대로"가 빈 것끼리의 비교여도 틀렸다.
- 행의 수만 견주어, 행을 지우고 다른 행을 넣은 것을 잡지 못해도 틀렸다.
- `COMMIT`이 빠져 지운 것이 남지 않는데도 초록이면 TC-6.9.3이 틀렸다(실행한 연결과 다른 연결로 읽는다).
- README에 `spotify_connections`가 아닌 테이블의 이름을 적어 SQL이 실패하는데도 초록이면 TC-6.9.3이 틀렸다.
- "로컬에서 Spotify 연결 쓰기" 절이 `http://localhost:5173`으로 띄우라고 안내하거나, 세 값 가운데 하나의 이름을 빠뜨리거나, 점검 스크립트의 명령이 없거나 다른 파일 이름이어도 초록이면 README의 내용 테스트가 틀렸다.
- README에 Fernet의 키나 암호문처럼 보이는 값을 적어도 초록이면 값의 테스트가 틀렸다.

## 검증 절차

1. 위 AC 커맨드를 실행한다.
2. 아키텍처 체크리스트를 확인한다:
   - `docs/ARCHITECTURE.md` 8절의 코드 구조와 의존 방향을 따르는가? (`app/`을 고치지 않았는가)
   - `docs/ADR.md`의 기술 스택을 벗어나지 않았는가?
   - `docs/DEVELOPMENT.md`의 "반드시 지킬 규칙"을 위반하지 않았는가?
   - README가 `scripts/spotify_check.py`의 독스트링, `phases/6-position/MANUAL.md`의 안내(실행 명령, `FRONTEND_URL`, 허용 목록의 절 이름)와 어긋나지 않는가?
3. 결과에 따라 `phases/6-position/index.json`의 해당 step을 업데이트한다:
   - 성공 → `"status": "completed"`, `"summary": "산출물 한 줄 요약"` (README에 더한 두 절의 이름과 놓은 자리, 지우는 SQL이 건드리는 테이블, 새 테스트 파일의 이름과 `mutate`로 본 경우, 고친 기존 테스트가 없다는 것을 적는다. `MANUAL.md`와 어긋나는 곳을 보았으면 그것도 적는다)
   - 수정 3회 시도 후에도 실패 → `"status": "error"`, `"error_message": "구체적 에러 내용"`
   - 사용자 개입 필요 (API 키, 외부 인증, 수동 설정 등) → `"status": "blocked"`, `"blocked_reason": "구체적 사유"` 후 즉시 중단

## 금지사항

- 저장된 연결을 지우는 API나 스크립트를 만들지 마라. 이유: SQL로 지우기로 했다(INFRA.md 3.10절). 사용자가 스스로 끊는 경로(`DELETE /api/spotify/connection`)는 이미 있다.
- 지우는 SQL에 `users`, `recommendations`, `reading_progress`를 비롯한 다른 테이블을 건드리는 문장을 넣지 마라. 이유: 지우는 것은 Spotify 연결 정보뿐이다(D-69, E6 S6.9).
- README의 SQL을 테스트 코드에 옮겨 적지 마라. 이유: 옮겨 적으면 README가 스키마와 어긋나도 테스트가 통과한다.
- README에 실제 Client ID, secret, 암호화 키, 토큰, 암호문, 쿠키의 값, 운영의 주소, 이메일을 적지 마라. 이유: 이 레포는 공개다.
- 암호화 키를 만드는 명령, 설정값의 표, 대시보드에 등록하는 방법을 README에 옮겨 적지 마라. 이유: 한 정보는 한 문서에만 적는다(D-20). 그 정보는 CONFIGURATION.md 3.7절과 INFRA.md 3.10절이 맡는다.
- README의 이미 있는 절의 이름을 바꾸지 마라. 이유: 앞 Epic의 테스트와 다른 문서의 링크가 절을 이름으로 찾는다.
- "정상 상태"의 책과 음악을 이 테스트 파일에서 다시 만들지 마라. 이유: `tests/support/recommendation.py`의 도우미가 testcase.md의 값을 한 곳에서 맡는다.
- `docs/` 아래의 문서를 고치지 마라. 이유: 계약과 결정은 이 phase 전에 확정됐다. 문서와 구현이 어긋나 보이면 `blocked`로 멈춘다.
- `app/`과 `scripts/`의 코드를 고치지 마라. 이유: 이 step은 README와 그 테스트만 다룬다. 스키마가 README의 SQL과 맞지 않으면 README를 고친다.
- `phases/6-position/MANUAL.md`와 `manual.postman_collection.json`을 고치지 마라. 이유: 사람이 쓰는 점검표다.
- 점검 스크립트를 실제 서버를 상대로 실행해 보지 마라. 이유: 실제 Google 계정과 Spotify 계정, 사람의 조작이 필요하다. 그 확인은 사람이 MANUAL 점검(TC-6.9.4)에서 한다.
- 테스트에서 Spotify나 다른 바깥 네트워크에 요청하지 마라. 이유: 검사는 자격 증명이 없는 CI에서 돈다.
- 실제 Spotify의 Client ID와 secret, 암호화 키, 토큰의 값을 테스트, 주석, `index.json`의 summary에 적지 마라. 이유: 이 레포는 공개다.
- 테스트를 구현에 맞춰 느슨하게 고치지 마라(예: "행 하나하나가 같다"를 "행의 수가 같다"로). 이유: testcase.md의 합격 기준이 기준이다. 합격 기준과 규격이 서로 어긋나 보이면 `blocked`로 적고 멈춘다.
- 기존 테스트를 깨뜨리지 마라
- `MANUAL.md`의 항목을 체크하지 마라. 이유: 그 항목은 사람이 직접 본 것만 체크한다.
