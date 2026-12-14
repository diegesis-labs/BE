# Epic 7 — 사람이 확인하는 점검표

> **에이전트에게 시키지 마라.** 여기 있는 것은 사람이 직접 보고 체크한다.
> 근거는 `docs/backlog/epic-7/testcase.md`의 `manual` 항목(TC-7.4.10)이다.
> 전부 체크되기 전까지 `execute.py`는 종료 코드 5로 끝난다 — 정상이다.
>
> 모든 step과 리뷰가 끝나 `scripts/harness-run.sh 7-reactions`가 종료 코드 5로 끝난 뒤에 한다. 이 worktree에서 compose로 띄운 서버에 예시 책과 예시 음악을 올리고, Postman으로 위치 알림과 반응 기록을 보내며, 단계마다 세 테이블의 행을 SQL로 보는 점검이다. 운영에서 확인하는 TC-7.4.11은 여기에 없으며 PR을 `main`에 합친 뒤에 확인한다.

## 점검을 준비하는 순서

이 worktree의 최상위 폴더에서 아래 순서대로 한다.

**1. `.env.local`의 값.** 위치 알림이 임베딩 후보의 음원 주소를 서명하므로 R2의 값이 있어야 한다. 음원을 듣지는 않으므로 버킷의 CORS 규칙과 Google, Spotify의 값은 이 점검에 쓰지 않는다. `.env.local`이 메인 체크아웃에만 있으면 이 worktree의 최상위 폴더에 복사한다.


| 준비할 것                                                                                                    | 이유                                                         |
| -------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `.env.local`의 `DEFAULT_EMBEDDING_MODEL`이 `test-random`이다.                                                | 예시 묶음의 벡터가 이 모델의 것이다(`docs/CONFIGURATION.md` 3.4절).        |
| `.env.local`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`가 있다.              | 값이 비어 있으면 임베딩 후보가 있는 위치 알림이 `500`이다(ADR-064).              |
| `.env.local`의 `FRONTEND_URL`이 컬렉션의 `origin` 변수(`http://127.0.0.1:5173`)와 같다. 다르면 `origin` 변수를 그 값으로 바꾼다. | 상태를 바꾸는 요청은 `Origin`이 `FRONTEND_URL`과 같아야 한다(API.md 2.4절). |


이 값들을 이 파일, 컬렉션, 커밋, PR에 적지 않는다. Cloudflare 계정 ID도 적지 않는다(이 레포는 공개다).

**2. 서버.** Docker Desktop을 켜 두고 데이터베이스, 마이그레이션, 서버를 띄운다. 이 Epic의 마이그레이션(세 테이블)이 이때 올라간다. 다른 worktree의 서버가 8080이나 5432 포트를 쓰고 있으면 그 서버를 내리거나, README의 "포트가 이미 쓰이고 있을 때"처럼 포트를 바꿔 띄운다. 포트를 바꾸면 컬렉션의 `base_url`도 바꾼다.

```bash
docker compose --env-file .env.local up --build -d --wait
```

**3. 예시 묶음.** 견본 본문을 받아 예시 책 묶음을 만들고, 예시 음악 묶음을 만든다(README의 "예시 묶음 만들고 올리기"). `samples/`는 git에 올리지 않는다. 올리는 것은 6번의 컬렉션이 한다.

```bash
mkdir -p samples
gh api repos/diegesis-labs/FE/contents/src/app/mocks/fixtures/books.json \
  -H 'Accept: application/vnd.github.raw' > samples/books.json
uv run python -m scripts.make_sample_bundles
uv run python scripts/make_sample_music_bundle.py
```

`make_sample_bundles`의 출력에서 `unsu-joeun-nal.zip`의 줄이 `문장 204개, 장면 28개`여야 한다. 수가 다르면 견본 본문이 바뀐 것이므로, 아래의 문장 범위가 맞지 않는다. 그때에는 점검을 멈추고 범위를 다시 정한다.

**4. 점검용 로그인 상태.** 아래 명령으로 두 사람의 로그인 상태를 만든다. 다시 실행해도 된다. 이 쿠키 값은 이 worktree의 로컬 데이터베이스에서만 통한다. 운영의 데이터베이스에서는 실행하지 않는다.


| 사람     | 이메일                         | 허용 목록의 역할 | 쿠키 값                  |
| ------ | --------------------------- | --------- | --------------------- |
| 관리자    | `manual-admin@example.com`  | `admin`   | `manual-admin-token`  |
| 일반 사용자 | `manual-reader@example.com` | `user`    | `manual-reader-token` |


```bash
docker compose exec -T db psql -U diegesis -d diegesis -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO allowed_emails (email, role)
VALUES ('manual-admin@example.com', 'admin'),
       ('manual-reader@example.com', 'user')
ON CONFLICT (email) DO NOTHING;

INSERT INTO users (email, google_sub)
VALUES ('manual-admin@example.com', 'manual-admin'),
       ('manual-reader@example.com', 'manual-reader')
ON CONFLICT (email) DO NOTHING;

-- 로그인 상태에는 쿠키 값의 SHA-256(16진수 소문자)을 저장한다(app/core/security.py의 hash_token).
-- 허용 목록에 넣은 문장과 다른 트랜잭션이어야 관문을 통과한다(API.md 2.2절).
INSERT INTO login_sessions (token_hash, user_id, expires_at)
SELECT encode(sha256(convert_to(t.token, 'UTF8')), 'hex'), u.id, now() + interval '1 day'
FROM (VALUES ('manual-admin@example.com', 'manual-admin-token'),
             ('manual-reader@example.com', 'manual-reader-token')) AS t (email, token)
JOIN users u ON u.email = t.email
ON CONFLICT (token_hash) DO UPDATE SET expires_at = EXCLUDED.expires_at;
SQL
```

출력의 마지막 줄이 `INSERT 0 2`이면 된다. 로그인 상태는 하루 뒤에 만료된다. 만료되면 이 명령을 다시 실행한다.

**5. 앞선 점검의 흔적.** 이 점검을 다시 하는 경우에만 한다. 두 사람의 선곡 기록과 좋아요, 싫어요를 지운다. 선곡 기록을 지우면 그 반응 기록도 함께 지워진다(`ON DELETE CASCADE`). 처음 하는 점검이면 지울 것이 없다.

```bash
docker compose exec -T db psql -U diegesis -d diegesis -v ON_ERROR_STOP=1 <<'SQL'
DELETE FROM likes WHERE user_id IN (SELECT id FROM users WHERE email LIKE 'manual-%@example.com');
DELETE FROM dislikes WHERE user_id IN (SELECT id FROM users WHERE email LIKE 'manual-%@example.com');
DELETE FROM recommendations WHERE user_id IN (SELECT id FROM users WHERE email LIKE 'manual-%@example.com');
SQL
```

**6. Postman.** 데스크톱 앱에서 한다. 이 폴더의 `manual.postman_collection.json`을 가져온다(Import). 컬렉션에는 아래 표의 요청이 표의 번호대로 폴더별로 들어 있고, 요청마다 쿠키와 `Origin` 헤더, 본문이 이미 붙어 있다. 이 컬렉션은 이 점검표의 표에서 만든 것이므로, 표를 고치면 컬렉션도 함께 고친다.


| 변수               | 값                                                    |
| ---------------- | ---------------------------------------------------- |
| `base_url`       | `http://localhost:8080`                              |
| `origin`         | `http://127.0.0.1:5173`. 서버의 `FRONTEND_URL`과 같아야 한다. |
| `admin`          | `manual-admin-token`                                 |
| `reader`         | `manual-reader-token`                                |
| `rec_designated` | 비어 있다. P1을 보내면 지정 곡 후보의 선곡 ID로 채워진다.                 |
| `rec_embedding`  | 비어 있다. P1을 보내면 첫 임베딩 후보의 선곡 ID로 채워진다.                |
| `seg_start`      | 비어 있다. P1을 보내면 첫 임베딩 후보의 `segment.start_ms`로 채워진다.   |
| `seg_end`        | 비어 있다. P1을 보내면 첫 임베딩 후보의 `segment.end_ms`로 채워진다.     |
| `p1_shape`       | 비어 있다. P1을 보내면 후보의 순서와 곡과 구간이 담긴다. P2와 P3이 이것과 견준다.  |


업로드는 `samples/` 아래의 zip을 상대 경로로 보낸다. Postman 설정(Settings → General)의 Working directory를 이 worktree의 최상위 폴더로 바꾸면 그대로 보낼 수 있다. 바꾸지 않으려면 U1과 U2의 Body에서 `file`의 파일을 직접 고른다.

시작하기 전에 Postman의 Cookies 창에서 `localhost`에 저장된 쿠키가 없는지 확인하고, 있으면 지운다. P1을 보낸 뒤에는 변수에 선곡 ID가 남으므로, 이 컬렉션을 다시 내보내 커밋하지 않는다.

## 표를 읽는 법

"요청" 칸의 경로 앞에 `{{base_url}}`을 붙인다. 쿠키는 따로 적지 않으면 `diegesis_session={{reader}}`이고, U1과 U2, X1만 `{{admin}}`이다. 모든 요청에 `Origin: {{origin}}`이 붙어 있다.

**Postman의 스크립트가 확인해 주는 것.** 요청마다 Tests 스크립트가 표의 "기대"를 단언으로 확인한다. 상태 코드, 본문이 없는지, 오류의 `code`와 `detail`의 `field`, `action`, 후보의 순서와 곡과 구간, 후보마다의 `liked`와 `disliked`가 여기에 든다. 그래서 사람은 응답 아래의 Test Results가 모두 통과(PASS)인지를 보면 된다. 실패한 줄이 있으면 그 줄의 이름과 응답의 본문을 "관찰한 값"에 적는다. 스크립트가 보지 못하는 것은 데이터베이스의 행이며, 이것은 D1~D3의 SQL로 사람이 본다.

**보지 않는 것.** 오류의 `message`와 `reason`의 문구, 고른 곡이 장면에 어울리는지, 임베딩 후보의 수는 보지 않는다. 예시 묶음의 벡터는 무작위다.

**예시 묶음의 모양.** 요청은 예시 책 `unsu-joeun-nal`(운수 좋은 날)의 1장, 문장 1~11에 보낸다. 이 범위의 장면에는 지정 곡 `Gymnopédies: No. 1`(Erik Satie, `spotify_track_id`는 `0hZBK2IS2uKdWVwEWXX1vB`)이 있다. 예시 음악은 곡 `sample_moonlight_sonata` 하나에 구간이 열 개이므로, 임베딩 후보는 모두 같은 곡의 서로 다른 구간이다. 그래서 임베딩 후보 하나에 좋아요를 누르면 모든 임베딩 후보의 `liked`가 `true`가 되고(좋아요는 곡에 단다), 싫어요를 누르면 그 구간의 후보만 `disliked`가 `true`가 된다(싫어요는 구간에 단다).

## 반응과 표시 (TC-7.4.10)

아래 요청을 표의 순서대로 보낸다. **폴더 하나를 돌린 뒤(Run folder) 표의 D 줄이 있으면 그 SQL을 실행하고 다음 폴더로 간다.** D1과 D2는 그 자리에서만 볼 수 있으므로 컬렉션 전체를 한 번에 돌리지 않는다. R과 X의 요청은 P1이 변수에 담은 값을 쓰므로 P1보다 먼저 보내지 않는다.


| 번호  | 요청                                                                    | 본문                            | 기대                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| --- | --------------------------------------------------------------------- | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| U1  | `POST /api/admin/bundles` (`samples/unsu-joeun-nal.zip`)              | 파일                            | `200`. `bundle_type`이 `book`이다.                                                                                                                                                                                                                                                                                                                                                                                                            |
| U2  | `POST /api/admin/bundles` (`samples/sample-music.zip`)                | 파일                            | `200`. 곡은 `sample_moonlight_sonata` 하나이고 `segment_count`가 `10`이다.                                                                                                                                                                                                                                                                                                                                                                          |
| P1  | `POST /api/books/unsu-joeun-nal/position`                             | 1장, 문장 1\~11, 선곡 ID `null`    | `200` `play`. 맨 앞이 지정 곡 후보 하나이고 그 뒤는 모두 임베딩 후보다. 모든 후보의 `liked`와 `disliked`가 `false`다.                                                                                                                                                                                                                                                                                                                                                     |
| R1  | `POST /api/recommendations/{{rec_designated}}/events`                 | `started`, `0`                | `204`. 본문이 없다.                                                                                                                                                                                                                                                                                                                                                                                                                             |
| R2  | 위와 같은 경로                                                              | `liked`, `15000`              | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R3  | 위와 같은 경로                                                              | `disliked`, `30000`           | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R4  | `POST /api/recommendations/{{rec_embedding}}/events`                  | `started`, `{{seg_start}}`    | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R5  | 위와 같은 경로                                                              | `liked`, `{{seg_start}}`      | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R6  | 위와 같은 경로                                                              | `disliked`, `{{seg_start}}`   | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| D1  | 아래의 SQL                                                               |                               | 반응 기록은 `manual-reader`의 여섯 줄이다. 앞의 세 줄은 차례로 (`started`, `0`, `designated`), (`liked`, `15000`, `designated`), (`disliked`, `30000`, `designated`)이고, 뒤의 세 줄은 `started`, `liked`, `disliked`이며 위치가 모두 변수 `seg_start`의 값이고 `embedding`이다. 좋아요는 두 줄로, 곡 `sample_moonlight_sonata`의 줄과 (`spotify`, `0hZBK2IS2uKdWVwEWXX1vB`)의 줄이다. 싫어요는 두 줄로, 우리 구간의 줄(`our_segment`가 `t`)과 (`spotify`, `0hZBK2IS2uKdWVwEWXX1vB`)의 줄이다. `manual-admin`의 줄은 없다. |
| P2  | `POST /api/books/unsu-joeun-nal/position`                             | P1과 같다                        | `200` `play`. 후보의 순서, 곡, 구간이 P1과 같다. 지정 곡 후보는 (`liked`, `disliked`)가 (`true`, `true`)다. 임베딩 후보는 모두 `liked`가 `true`이고, `disliked`는 R6의 구간(`segment.start_ms`가 `{{seg_start}}`)인 후보 하나만 `true`다. 싫어요한 두 후보도 목록에 그대로 있다.                                                                                                                                                                                                                      |
| R7  | `POST /api/recommendations/{{rec_designated}}/events`                 | `unliked`, `40000`            | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R8  | 위와 같은 경로                                                              | `undisliked`, `45000`         | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R9  | `POST /api/recommendations/{{rec_embedding}}/events`                  | `unliked`, `{{seg_start}}`    | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R10 | 위와 같은 경로                                                              | `undisliked`, `{{seg_start}}` | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R11 | 위와 같은 경로                                                              | `completed`, `{{seg_end}}`    | `204`                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| P3  | `POST /api/books/unsu-joeun-nal/position`                             | P1과 같다                        | `200` `play`. 후보의 순서, 곡, 구간이 P1과 같고, 모든 후보의 `liked`와 `disliked`가 `false`다.                                                                                                                                                                                                                                                                                                                                                                 |
| D2  | 아래의 SQL                                                               |                               | 반응 기록은 `manual-reader`의 열한 줄이고, 앞의 여섯 줄이 D1과 같다. 좋아요와 싫어요는 한 줄도 없다.                                                                                                                                                                                                                                                                                                                                                                        |
| X1  | `POST /api/recommendations/{{rec_designated}}/events`, 쿠키 `{{admin}}` | `liked`, `0`                  | `404` `NOT_FOUND`. 다른 사람의 선곡 기록이다.                                                                                                                                                                                                                                                                                                                                                                                                         |
| X2  | `POST /api/recommendations/not-a-uuid/events`                         | `liked`, `0`                  | `400` `VALIDATION_ERROR`. `field`는 `id`다.                                                                                                                                                                                                                                                                                                                                                                                                  |
| X3  | `POST /api/recommendations/{{rec_designated}}/events`                 | `liked`, `2147483648`         | `400` `VALIDATION_ERROR`. `field`는 `position_ms`다.                                                                                                                                                                                                                                                                                                                                                                                         |
| X4  | 위와 같은 경로                                                              | `type`이 `"LIKED"`, `0`        | `400` `VALIDATION_ERROR`. `field`는 `type`이다.                                                                                                                                                                                                                                                                                                                                                                                               |
| X5  | 위와 같은 경로, 쿠키 없음                                                       | `liked`, `0`                  | `401` `NOT_AUTHENTICATED`                                                                                                                                                                                                                                                                                                                                                                                                                  |
| D3  | 아래의 SQL                                                               |                               | D2와 같다. X1\~X5는 아무 행도 남기지 않았다.                                                                                                                                                                                                                                                                                                                                                                                                             |


P1에서 임베딩 후보가 하나도 없으면 서버에 `DEFAULT_EMBEDDING_MODEL=test-random`이 들어갔는지부터 본다. P1이 `500`이면 `.env.local`의 R2 값이 서버에 들어갔는지 본다.

D1~D3에서 실행하는 SQL은 아래와 같다. 반응 기록, 좋아요, 싫어요의 순서로 세 표가 나온다.

```bash
docker compose exec -T db psql -U diegesis -d diegesis -v ON_ERROR_STOP=1 <<'SQL'
SELECT u.email, e.type, e.position_ms, r.selection_reason
FROM playback_events e
JOIN recommendations r ON r.id = e.recommendation_id
JOIN users u ON u.id = r.user_id
WHERE u.email LIKE 'manual-%@example.com'
ORDER BY e.created_at;

SELECT u.email, l.track_id, l.streaming_service, l.streaming_track_id
FROM likes l JOIN users u ON u.id = l.user_id
WHERE u.email LIKE 'manual-%@example.com'
ORDER BY l.created_at;

SELECT u.email, d.segment_id IS NOT NULL AS our_segment, d.streaming_service, d.streaming_track_id
FROM dislikes d JOIN users u ON u.id = d.user_id
WHERE u.email LIKE 'manual-%@example.com'
ORDER BY d.created_at;
SQL
```

- [x] U1부터 X5까지 스물한 요청의 Test Results가 모두 통과다(반응과 표시, TC-7.4.10).
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 테스트가 만든 4차원 벡터의 책과 곡으로 앱을 프로세스 안에서 부르고 음원 저장소를 가짜로 바꾼다. compose로 빌드한 서버가 새 마이그레이션을 올리고, `.env.local`의 모델 이름과 R2의 값으로 실제 예시 묶음(곡 하나에 구간 열 개, 지정 곡이 있는 장면)에서 반응을 받아 표시를 바꾸는 것은 그 값을 가진 사람이 서버를 띄워야 볼 수 있다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-14
    - P1의 후보 수(지정 곡, 임베딩): 11(1, 10)
    - 실패한 테스트(요청의 번호, 테스트의 이름, 실제 상태 코드와 본문. 없으면 "없음"): 없음
- [x] D1, D2, D3의 SQL 결과가 표의 기대와 같다(세 테이블, TC-7.4.10).
  - 테스트로 덮을 수 없는 이유: Postman의 스크립트는 데이터베이스를 읽지 못한다. compose로 띄운 서버의 데이터베이스에 반응이 어떤 행으로 남는지는 사람이 SQL로 봐야 한다.
  - 관찰한 값: 
    - D1의 줄 수(반응 기록, 좋아요, 싫어요): (6, 2, 2)
    - D2의 줄 수(반응 기록, 좋아요, 싫어요): (11, 0, 0)
    - D3의 줄 수(반응 기록, 좋아요, 싫어요): (11, 0, 0)
    - 표와 다른 줄(없으면 "없음"): 없음