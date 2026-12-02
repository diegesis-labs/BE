# Epic 4 — 사람이 확인하는 점검표

> **에이전트에게 시키지 마라.** 여기 있는 것은 사람이 직접 보고 체크한다.
> 근거는 `docs/backlog/epic-4/testcase.md`의 `manual` 항목(TC-4.3.10, TC-4.5.15)이다.
> 전부 체크되기 전까지 `execute.py`는 종료 코드 5로 끝난다 — 정상이다.
>
> 모든 step과 리뷰가 끝나 `scripts/harness-run.sh 4-books-reader`가 종료 코드 5로 끝난 뒤에 한다. 이 worktree에서 compose로 띄운 서버에 예시 책을 올리고, Postman으로 이 Epic의 일곱 경로에 정상 요청과 예외 요청을 보낸다. 운영에서 확인하는 TC-4.5.14는 여기에 없으며, PR을 `main`에 합친 뒤에 확인한다.

## 점검을 준비하는 순서

이 worktree의 최상위 폴더에서 아래 순서대로 한다. Google 로그인은 쓰지 않으며, 로그인 상태는 3번에서 데이터베이스에 직접 만든다.

**1. 서버.** Docker Desktop을 켜 두고 데이터베이스, 마이그레이션, 서버를 띄운다. 메인 체크아웃이나 다른 worktree의 서버가 8080이나 5432 포트를 쓰고 있으면 그 서버를 내리거나, README의 "포트가 이미 쓰이고 있을 때"처럼 포트를 바꿔 띄운다. 포트를 바꾸면 아래의 `base_url`도 바꾼다.

```bash
docker compose up --build -d --wait
```

`.env.local`은 넘기지 않는다. 그러면 `FRONTEND_URL`은 기본값인 `http://localhost:5173`이다. 이 worktree의 데이터베이스는 메인 체크아웃의 데이터베이스와 따로 있다.

아래 표의 기대는 책이 하나도 없는 데이터베이스에서 시작한 값이다. 이 worktree에서 전에 서버를 띄워 책을 올린 적이 있으면, 띄우기 전에 아래 명령으로 이 worktree의 데이터를 지운다. 되돌릴 수 없지만 이 worktree의 데이터베이스만 지운다.

```bash
docker compose down -v
```

**2. 예시 묶음.** README의 "예시 묶음 만들고 올리기" 1, 2번대로 이 worktree의 `samples/`에 `unsu-joeun-nal.zip`, `bombom.zip`, `memilkkot.zip`을 만든다. `samples/`는 git에 올리지 않는다.

**3. 점검용 로그인 상태.** 아래 명령으로 세 사람의 로그인 상태를 만든다. 다시 실행해도 된다. 이 쿠키 값은 이 worktree의 로컬 데이터베이스에서만 통한다. 운영의 데이터베이스에서는 실행하지 않는다.

| 사람 | 이메일 | 허용 목록의 역할 | 쿠키 값 |
| --- | --- | --- | --- |
| 관리자 | `manual-admin@example.com` | `admin` | `manual-admin-token` |
| 일반 사용자 | `manual-reader@example.com` | `user` | `manual-reader-token` |
| 허용 목록 밖의 사람 | `manual-outsider@example.com` | 없음 | `manual-outsider-token` |

```bash
docker compose exec -T db psql -U diegesis -d diegesis -v ON_ERROR_STOP=1 <<'SQL'
-- 허용 목록. 허용 목록 밖의 사람은 넣지 않는다.
INSERT INTO allowed_emails (email, role)
VALUES ('manual-admin@example.com', 'admin'),
       ('manual-reader@example.com', 'user')
ON CONFLICT (email) DO NOTHING;

INSERT INTO users (email, google_sub)
VALUES ('manual-admin@example.com', 'manual-admin'),
       ('manual-reader@example.com', 'manual-reader'),
       ('manual-outsider@example.com', 'manual-outsider')
ON CONFLICT (email) DO NOTHING;

-- 로그인 상태에는 쿠키 값의 SHA-256(16진수 소문자)을 저장한다(app/core/security.py의 hash_token).
-- 허용 목록에 넣은 문장과 다른 트랜잭션이어야 관문을 통과한다(API.md 2.2절).
INSERT INTO login_sessions (token_hash, user_id, expires_at)
SELECT encode(sha256(convert_to(t.token, 'UTF8')), 'hex'), u.id, now() + interval '1 day'
FROM (VALUES ('manual-admin@example.com', 'manual-admin-token'),
             ('manual-reader@example.com', 'manual-reader-token'),
             ('manual-outsider@example.com', 'manual-outsider-token')) AS t (email, token)
JOIN users u ON u.email = t.email
ON CONFLICT (token_hash) DO UPDATE SET expires_at = EXCLUDED.expires_at;
SQL
```

출력의 마지막 줄이 `INSERT 0 3`이면 된다. 로그인 상태는 하루 뒤에 만료된다. 만료되면 이 명령을 다시 실행한다.

**4. Postman.** 데스크톱 앱에서 한다. 5번의 요청에 `Origin` 헤더를 직접 붙여야 하기 때문이다. 이 폴더의 `manual.postman_collection.json`을 가져온다(Import).

컬렉션에는 5번의 업로드(U1~U4)와 아래 표의 요청(R, A, G)이 표의 번호대로 폴더별로 들어 있다. 요청마다 표의 "쿠키" 칸에 맞는 `Cookie` 헤더가 이미 붙어 있고, 요청의 이름 끝은 기대하는 상태 코드다. 응답을 판정하는 스크립트는 넣지 않았으므로, 응답은 사람이 표의 "기대"와 대조한다. 이 컬렉션은 이 점검표의 표에서 만든 것이므로, 표를 고치면 컬렉션도 함께 고친다.

컬렉션에는 아래 변수 넷이 들어 있다. 포트를 바꿔 띄웠으면 컬렉션의 Variables 탭에서 `base_url`을 바꾼다.

| 변수 | 값 |
| --- | --- |
| `base_url` | `http://localhost:8080` |
| `admin` | `manual-admin-token` |
| `reader` | `manual-reader-token` |
| `outsider` | `manual-outsider-token` |

5번의 업로드는 `samples/` 아래의 zip을 상대 경로로 보낸다. Postman 설정(Settings → General)의 Working directory를 이 worktree의 최상위 폴더로 바꾸면 그대로 보낼 수 있다. 바꾸지 않으려면 네 요청의 Body에서 `file`의 파일을 직접 고른다.

시작하기 전에 Postman의 Cookies 창에서 `localhost`에 저장된 쿠키가 없는지 확인하고, 있으면 지운다. Postman이 저장된 쿠키를 요청에 붙이면 쿠키가 없어야 하는 요청이 쿠키를 갖고 가기 때문이다.

**5. 예시 책 올리기.** 아래 요청을 표의 순서대로 네 번 보낸다. 운수 좋은 날은 두 번 올려서 버전 1과 2를 만든다. 첫 번째와 네 번째 요청은 1초 넘게 띄워 보낸다. 응답의 시각은 초 단위이므로, 같은 초에 올리면 A1과 A2에서 두 시각의 앞뒤를 볼 수 없다.

| 항목 | 값 |
| --- | --- |
| 요청 | `POST {{base_url}}/api/admin/bundles` |
| Headers | `Cookie`: `diegesis_session={{admin}}`, `Origin`: `http://localhost:5173` |
| Body | form-data. 키는 `file`이고 종류는 File이며, 값으로 아래 표의 파일을 고른다. |

| 순서 | 파일 | 기대하는 응답 |
| --- | --- | --- |
| 1 | `samples/unsu-joeun-nal.zip` | `200`. `book`이 `{"id": "unsu-joeun-nal", "version_no": 1}`이다. |
| 2 | `samples/bombom.zip` | `200`. `book`이 `{"id": "bombom", "version_no": 1}`이다. |
| 3 | `samples/memilkkot.zip` | `200`. `book`이 `{"id": "memilkkot", "version_no": 1}`이다. |
| 4 | `samples/unsu-joeun-nal.zip` | `200`. `book`이 `{"id": "unsu-joeun-nal", "version_no": 2}`이다. |

## 표를 읽는 법

아래 표의 요청은 모두 `GET`이며, "요청" 칸의 경로 앞에 `{{base_url}}`을 붙인다. "쿠키" 칸은 `Cookie` 헤더에 넣을 값이다. 변수 이름이면 `diegesis_session={{변수}}`를 넣고, "없음"이면 `Cookie` 헤더를 넣지 않는다.

"기대" 칸의 오류는 상태 코드와 본문의 `code`를 보고, `400`은 `detail`의 첫 항목의 `field`도 본다. 오류의 `message`와 `reason`의 문구는 보지 않는다(testcase.md의 "이 Epic에서 판정하지 않는 것"). "필드는 ~뿐이다"는 응답의 JSON에 적힌 필드만 있고 다른 필드가 없다는 뜻이다.

챕터의 수, 문장 범위, 장면의 수와 ID는 2026-12-01에 받은 견본 본문으로 만든 묶음의 값이다. 견본 본문이 그 뒤에 바뀌어 숫자가 다르면, 숫자 대신 서로 같아야 하는 값끼리 맞는지를 본다. 예를 들어 책 정보(R2)의 챕터 범위와 챕터 본문(R3)의 첫 문장과 마지막 문장, 버전 요약(A3)의 챕터별 `scene_count`와 챕터 조회(A5)의 `scenes`의 길이가 같아야 한다.

## 독자용 세 경로 (TC-4.3.10)

**정상 요청**

| 번호 | 요청 | 쿠키 | 기대 |
| --- | --- | --- | --- |
| R1 | `/api/books` | `reader` | `200`. `books`의 `id`가 `unsu-joeun-nal`, `bombom`, `memilkkot`의 순서다. 운수 좋은 날을 다시 올렸어도 맨 앞이다. 항목의 필드는 `id`, `title`, `author`, `language`, `chapter_count`뿐이다. 운수 좋은 날의 항목은 `운수 좋은 날`, `현진건`, `ko`, `4`다. |
| R2 | `/api/books/unsu-joeun-nal` | `reader` | `200`. 필드는 `id`, `title`, `author`, `language`, `version_no`, `chapters`, `last_position`뿐이다. `version_no`는 `2`, `last_position`은 `null`이다. `chapters`는 넷이고, (`chapter_no`, `title`, `first_sentence_idx`, `last_sentence_idx`)가 (1, `1장`, 0, 68), (2, `2장`, 69, 111), (3, `3장`, 112, 172), (4, `4장`, 173, 203)이다. |
| R3 | `/api/books/unsu-joeun-nal/chapters/1` | `reader` | `200`. 필드는 `book_id`, `version_no`, `chapter_no`, `title`, `paragraphs`뿐이며, 장면이 없다. `version_no`는 `2`, `title`은 `1장`이다. `paragraphs`는 20개이고 `paragraph_idx`가 0부터 19까지다. 첫 문단의 첫 문장의 `idx`가 `0`, 마지막 문단의 마지막 문장의 `idx`가 `68`이다. |
| R4 | `/api/books/unsu-joeun-nal/chapters/4` | `reader` | `200`. `paragraphs`는 14개이고 `paragraph_idx`가 0부터 다시 센다. 첫 문장의 `idx`가 `173`, 마지막 문장의 `idx`가 `203`이다. |

**없는 대상과 잘못된 번호**

| 번호 | 요청 | 쿠키 | 기대 |
| --- | --- | --- | --- |
| R5 | `/api/books/no-such-book` | `reader` | `404` `NOT_FOUND` |
| R6 | `/api/books/UNSU-JOEUN-NAL` | `reader` | `404` `NOT_FOUND`. 책 ID의 형식은 검사하지 않으므로 `400`이 아니다. |
| R7 | `/api/books/no-such-book/chapters/1` | `reader` | `404` `NOT_FOUND` |
| R8 | `/api/books/unsu-joeun-nal/chapters/0` | `reader` | `404` `NOT_FOUND` |
| R9 | `/api/books/unsu-joeun-nal/chapters/5` | `reader` | `404` `NOT_FOUND` |
| R10 | `/api/books/unsu-joeun-nal/chapters/-1` | `reader` | `404` `NOT_FOUND` |
| R11 | `/api/books/unsu-joeun-nal/chapters/abc` | `reader` | `400` `VALIDATION_ERROR`. `field`는 `chapter_no`다. |
| R12 | `/api/books/unsu-joeun-nal/chapters/1.0` | `reader` | `400` `VALIDATION_ERROR`. `field`는 `chapter_no`다. |
| R13 | `/api/books/unsu-joeun-nal/chapters/+1` | `reader` | `400` `VALIDATION_ERROR`. `field`는 `chapter_no`다. |

- [x] 독자용 정상 요청(TC-4.3.10): R1~R4의 응답이 표의 "기대"와 모두 같다.
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 테스트 안에서 만든 책으로 앱을 프로세스 안에서 부른다. compose로 빌드한 서버에 예시 묶음을 올린 뒤 HTTP로 부른 응답은 사람이 Postman으로 직접 보기로 했다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-02
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"): 없음
- [x] 독자용 예외 요청(TC-4.3.10): R5~R13의 응답이 표의 "기대"와 모두 같다.
  - 테스트로 덮을 수 없는 이유: 위와 같다. 실제로 띄운 서버에서 없는 대상과 잘못된 번호의 응답을 사람이 직접 본다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-02
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"): 없음

## 관리자용 네 경로 (TC-4.5.15)

**정상 요청**

| 번호 | 요청 | 쿠키 | 기대 |
| --- | --- | --- | --- |
| A1 | `/api/admin/books` | `admin` | `200`. 책의 순서가 R1과 같다. 항목의 필드는 `id`, `title`, `author`, `language`, `current_version_no`, `version_count`, `created_at`, `updated_at`뿐이다. 운수 좋은 날은 `current_version_no`와 `version_count`가 모두 `2`이고, 봄·봄과 메밀꽃 필 무렵은 모두 `1`이다. 시각은 모두 `2026-12-02T05:12:33Z`처럼 초까지만 있고 `Z`로 끝난다. 운수 좋은 날의 `updated_at`이 `created_at`보다 늦다. |
| A2 | `/api/admin/books/unsu-joeun-nal` | `admin` | `200`. 필드는 `id`, `title`, `author`, `language`, `created_at`, `updated_at`, `versions`뿐이다. `versions`는 (`version_no` 2, `is_current` `true`), (1, `false`)의 순서다. 버전의 `created_at`도 초까지만 있고 `Z`로 끝나며, 버전 2가 버전 1보다 늦다. |
| A3 | `/api/admin/books/unsu-joeun-nal/versions/2` | `admin` | `200`. `is_current`는 `true`, `chapter_count`는 `4`, `sentence_count`는 `204`, `scene_count`는 `28`이다. `chapters`는 R2의 `chapters`와 번호, 제목, 문장 범위가 같고, 거기에 `scene_count`가 차례로 7, 4, 12, 5로 붙어 있다. `embedding_models`는 `[{"name": "test-random", "dim": 512, "scene_count": 28}]`이다. |
| A4 | `/api/admin/books/unsu-joeun-nal/versions/1` | `admin` | `200`. `is_current`는 `false`다. 같은 묶음을 두 번 올렸으므로 나머지 수는 A3과 같다. |
| A5 | `/api/admin/books/unsu-joeun-nal/versions/2/chapters/1` | `admin` | `200`. 필드는 `book_id`, `version_no`, `chapter_no`, `title`, `first_sentence_idx`, `last_sentence_idx`, `paragraphs`, `scenes`뿐이다. 문장 범위는 0과 68이고, `paragraphs`는 R3의 `paragraphs`와 같다. `scenes`는 7개이고, `id`가 `scene_0001`부터 `scene_0007`까지 시작 문장의 순서로 나온다. 아래 "A5의 장면"과 같다. |
| A6 | `/api/admin/books/unsu-joeun-nal/versions/1/chapters/4` | `admin` | `200`. 옛 버전의 챕터도 조회된다. 문장 범위는 173과 203이고, `scenes`는 `scene_0024`부터 `scene_0028`까지 5개다. `scene_0024`는 문장 176에서 시작하고, `scene_0028`은 문장 203 하나뿐이다. |

A5의 장면은 다음과 같아야 한다. 평가 라벨은 `valence`, `arousal`, `tags`, `gems`의 네 필드다. 장면마다 `embedding_models`는 `["test-random"]`이고, `caption`은 `placeholder caption:`으로 시작한다. 문장 0은 챕터의 첫 문단이라 어느 장면에도 속하지 않는다.

| 장면 | 문장 범위 | 평가 라벨 | `mentioned_tracks` |
| --- | --- | --- | --- |
| `scene_0001` | 1~11 | 넷 모두 `null` | `Gymnopédies: No. 1`(`Erik Satie`) |
| `scene_0002` | 12~19 | `valence` `-0.6`, `arousal` `-0.35`, `tags` `["sad", "quiet"]`, `gems` `["sadness", "nostalgia"]` | `[]` |
| `scene_0003` | 20~31 | 넷 모두 `null` | `[]` |
| `scene_0004` | 32~41 | 넷 모두 `null` | `Clair de lune`(`Claude Debussy`), `Arirang`(`artist`가 `null`) |
| `scene_0005` | 42~51 | `valence` `0.5`, `arousal` `0.4`, `tags` `["warm", "hopeful"]`, `gems` `["tenderness", "joyful_activation"]` | `[]` |
| `scene_0006` | 52~65 | 넷 모두 `null` | `[]` |
| `scene_0007` | 66~68 | 넷 모두 `null` | `Gymnopédies: No. 1`(`Erik Satie`) |

**없는 대상과 잘못된 번호**

| 번호 | 요청 | 쿠키 | 기대 |
| --- | --- | --- | --- |
| A7 | `/api/admin/books/no-such-book` | `admin` | `404` `NOT_FOUND` |
| A8 | `/api/admin/books/no-such-book/versions/1` | `admin` | `404` `NOT_FOUND` |
| A9 | `/api/admin/books/unsu-joeun-nal/versions/3` | `admin` | `404` `NOT_FOUND` |
| A10 | `/api/admin/books/unsu-joeun-nal/versions/0` | `admin` | `404` `NOT_FOUND` |
| A11 | `/api/admin/books/bombom/versions/2` | `admin` | `404` `NOT_FOUND`. 봄·봄은 버전 1뿐이다. |
| A12 | `/api/admin/books/unsu-joeun-nal/versions/2/chapters/0` | `admin` | `404` `NOT_FOUND` |
| A13 | `/api/admin/books/unsu-joeun-nal/versions/2/chapters/5` | `admin` | `404` `NOT_FOUND` |
| A14 | `/api/admin/books/unsu-joeun-nal/versions/abc` | `admin` | `400` `VALIDATION_ERROR`. `field`는 `version_no`다. |
| A15 | `/api/admin/books/unsu-joeun-nal/versions/+1` | `admin` | `400` `VALIDATION_ERROR`. `field`는 `version_no`다. |
| A16 | `/api/admin/books/unsu-joeun-nal/versions/2/chapters/1.0` | `admin` | `400` `VALIDATION_ERROR`. `field`는 `chapter_no`다. |

- [x] 관리자용 정상 요청(TC-4.5.15): A1~A6의 응답이 표의 "기대"와 "A5의 장면"과 모두 같다.
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 테스트 안에서 만든 책으로 앱을 프로세스 안에서 부른다. compose로 빌드한 서버에 예시 묶음을 두 번 올린 뒤 HTTP로 부른 응답은 사람이 Postman으로 직접 보기로 했다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-02
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"): 없음
- [x] 관리자용 예외 요청(TC-4.5.15): A7~A16의 응답이 표의 "기대"와 모두 같다.
  - 테스트로 덮을 수 없는 이유: 위와 같다. 실제로 띄운 서버에서 없는 대상과 잘못된 번호의 응답을 사람이 직접 본다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-02
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"): 없음

## 로그인과 권한 (TC-4.3.10, TC-4.5.15)

G2의 쿠키는 변수가 아니라 `diegesis_session=unknown-token`을 글자 그대로 넣는다.

| 번호 | 요청 | 쿠키 | 기대 |
| --- | --- | --- | --- |
| G1 | `/api/books` | 없음 | `401` `NOT_AUTHENTICATED` |
| G2 | `/api/books` | `unknown-token` | `401` `NOT_AUTHENTICATED` |
| G3 | `/api/books` | `outsider` | `403` `NOT_ALLOWED` |
| G4 | `/api/books/unsu-joeun-nal/chapters/abc` | 없음 | `401` `NOT_AUTHENTICATED`. 관문이 번호의 검사보다 먼저다. |
| G5 | `/api/books/bombom` | `admin` | `200`. 관리자도 독자용 경로를 부를 수 있다. `version_no`는 `1`이고 `chapters`는 셋이다. |
| G6 | `/api/admin/books` | 없음 | `401` `NOT_AUTHENTICATED` |
| G7 | `/api/admin/books` | `outsider` | `403` `NOT_ALLOWED` |
| G8 | `/api/admin/books` | `reader` | `403` `ADMIN_ONLY` |
| G9 | `/api/admin/books/unsu-joeun-nal/versions/abc` | `reader` | `403` `ADMIN_ONLY`. 관문이 번호의 검사보다 먼저다. |
| G10 | `/api/admin/books/unsu-joeun-nal/versions/2/chapters/1` | `reader` | `403` `ADMIN_ONLY` |

- [x] 로그인과 권한(TC-4.3.10, TC-4.5.15): G1~G10의 응답이 표의 "기대"와 모두 같다.
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 관문을 앱 안에서 부른다. 실제로 띄운 서버에서 쿠키가 없거나, 모르는 값이거나, 허용 목록 밖이거나, 역할이 `user`인 요청의 응답을 사람이 Postman으로 직접 보기로 했다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-02
    - 표와 다른 응답(번호, 실제 상태 코드와 본문. 없으면 "없음"): 없음

## 점검을 끝낸 뒤

서버를 내린다. 데이터베이스의 데이터는 남는다. 데이터까지 지우려면 `docker compose down -v`를 쓴다. 이 명령은 이 worktree의 데이터베이스만 지운다.

```bash
docker compose down
```

표와 다른 응답이 있으면 그 항목을 체크하지 않고, "표와 다른 응답"에 적은 뒤 원인을 고친다. 코드를 고치면 다음 실행에서 리뷰가 다시 뜬다.

다섯 항목을 모두 체크했으면 `scripts/harness-run.sh 4-books-reader`를 다시 돌린다. 마지막 리뷰 뒤로 `phases/` 밖의 코드가 바뀌지 않았으면 리뷰를 다시 띄우지 않고 종료 코드 0으로 끝난다.
