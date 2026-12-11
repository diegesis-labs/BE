# Epic 6 — 사람이 확인하는 점검표

> **에이전트에게 시키지 마라.** 여기 있는 것은 사람이 직접 보고 체크한다.
> 근거는 `docs/backlog/epic-6/testcase.md`의 `manual` 항목(TC-6.4.37, TC-6.9.4)이다.
> 전부 체크되기 전까지 `execute.py`는 종료 코드 5로 끝난다 — 정상이다.
>
> 모든 step과 리뷰가 끝나 `scripts/harness-run.sh 6-position`이 종료 코드 5로 끝난 뒤에 한다. 앞의 두 항목(TC-6.4.37)은 이 worktree에서 compose로 띄운 서버에 예시 책과 예시 음악을 올리고 Postman으로 위치 알림과 읽은 위치의 저장을 보내는 점검이다. 뒤의 세 항목(TC-6.9.4)은 점검 스크립트로 실제 Spotify 계정을 연결해 지정 곡을 재생하는 점검이다. 운영에서 확인하는 TC-6.9.5와 TC-6.9.6, 등록하지 않은 계정으로 보는 TC-6.9.7은 여기에 없으며 PR을 `main`에 합친 뒤에 확인한다.

## 점검을 준비하는 순서

이 worktree의 최상위 폴더에서 아래 순서대로 한다. 서버는 한 번만 띄우고 두 점검에 함께 쓴다.

**1. `.env.local`의 값과 콘솔의 등록.** 이 점검은 자동 테스트와 달리 실제 R2와 실제 Spotify에 요청한다. 아래가 준비되어 있어야 한다(`docs/INFRA.md` 3.3절과 3.10절, `docs/CONFIGURATION.md` 3.4절과 3.7절). `.env.local`이 메인 체크아웃에만 있으면 이 worktree의 최상위 폴더에 복사한다. 점검 스크립트가 이 폴더의 `.env.local`을 읽기 때문이다.


| 준비할 것                                                                                                                                      | 쓰는 점검     |
| ------------------------------------------------------------------------------------------------------------------------------------------ | --------- |
| `.env.local`의 `FRONTEND_URL`이 `http://127.0.0.1:5173`이다. Spotify가 `localhost`를 돌아올 주소로 받지 않기 때문이다.                                         | 둘 다       |
| `.env.local`의 `DEFAULT_EMBEDDING_MODEL`이 `test-random`이다. 예시 묶음의 벡터가 이 모델의 것이다.                                                            | TC-6.4.37 |
| `.env.local`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`가 있고, 버킷에 `audio/sample_moonlight_sonata.mp3`가 있다.   | TC-6.4.37 |
| 음원 버킷의 CORS 규칙이 출처 `http://127.0.0.1:5173`을 허용한다.                                                                                          | TC-6.4.37 |
| `.env.local`에 `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`이 있고, Google 콘솔에 돌아올 주소 `http://127.0.0.1:5173/api/auth/google/callback`이 등록되어 있다. | TC-6.9.4  |
| `.env.local`에 `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`가 있다. 암호화 키를 만드는 명령은 CONFIGURATION.md 3.7절에 있다.  | TC-6.9.4  |
| Spotify 개발자 대시보드의 앱에 돌아올 주소 `http://127.0.0.1:5173/api/spotify/callback`이 등록되어 있다.                                                         | TC-6.9.4  |
| 앱을 만든 Spotify 계정(Premium)으로 로그인할 수 있다.                                                                                                     | TC-6.9.4  |


이 값들을 이 파일, 컬렉션, 커밋, PR에 적지 않는다. Cloudflare 계정 ID와 Spotify의 Client ID도 적지 않는다(이 레포는 공개다).

**2. 서버.** Docker Desktop을 켜 두고 데이터베이스, 마이그레이션, 서버를 띄운다. 다른 worktree의 서버가 8080이나 5432 포트를 쓰고 있으면 그 서버를 내리거나, README의 "포트가 이미 쓰이고 있을 때"처럼 포트를 바꿔 띄운다. 포트를 바꾸면 컬렉션의 `base_url`도 바꾼다. 이 worktree의 데이터베이스에 전에 올린 책과 곡이 남아 있어도 된다.

```bash
docker compose --env-file .env.local up --build -d --wait
```

**3. 예시 묶음.** 견본 본문을 받아 예시 책 묶음을 만들고, 예시 음악 묶음을 만든다(README의 "예시 묶음 만들고 올리기"). `samples/`는 git에 올리지 않는다. 올리는 것은 5번의 컬렉션이 한다.

```bash
mkdir -p samples
gh api repos/diegesis-labs/FE/contents/src/app/mocks/fixtures/books.json \
  -H 'Accept: application/vnd.github.raw' > samples/books.json
uv run python -m scripts.make_sample_bundles
uv run python scripts/make_sample_music_bundle.py
```

`make_sample_bundles`의 출력에서 `unsu-joeun-nal.zip`의 줄이 `문장 204개, 장면 28개`여야 한다. 수가 다르면 견본 본문이 바뀐 것이므로, 아래 표의 문장 범위가 맞지 않는다. 그때에는 점검을 멈추고 표와 컬렉션의 범위를 다시 정한다.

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

**5. Postman.** 데스크톱 앱에서 한다. `Origin`과 `Range` 헤더를 직접 붙여야 하기 때문이다. 이 폴더의 `manual.postman_collection.json`을 가져온다(Import). 컬렉션에는 아래 표의 요청(U, L, P, E, S)이 표의 번호대로 폴더별로 들어 있고, 요청마다 쿠키와 `Origin` 헤더, 본문이 이미 붙어 있다. 이 컬렉션은 이 점검표의 표에서 만든 것이므로, 표를 고치면 컬렉션도 함께 고친다.


| 변수               | 값                                                    |
| ---------------- | ---------------------------------------------------- |
| `base_url`       | `http://localhost:8080`                              |
| `origin`         | `http://127.0.0.1:5173`. 서버의 `FRONTEND_URL`과 같아야 한다. |
| `admin`          | `manual-admin-token`                                 |
| `reader`         | `manual-reader-token`                                |
| `rec_designated` | 비어 있다. P1을 보내면 지정 곡 후보의 선곡 ID로 채워진다.                 |
| `audio_url`      | 비어 있다. P1을 보내면 첫 임베딩 후보의 서명된 주소로 채워진다.               |


업로드는 `samples/` 아래의 zip을 상대 경로로 보낸다. Postman 설정(Settings → General)의 Working directory를 이 worktree의 최상위 폴더로 바꾸면 그대로 보낼 수 있다. 바꾸지 않으려면 U1과 U2의 Body에서 `file`의 파일을 직접 고른다.

시작하기 전에 Postman의 Cookies 창에서 `localhost`에 저장된 쿠키가 없는지 확인하고, 있으면 지운다. P1을 보낸 뒤에는 변수에 서명된 주소가 남으므로, 이 컬렉션을 다시 내보내 커밋하지 않는다.

## 표를 읽는 법

"요청" 칸의 경로 앞에 `{{base_url}}`을 붙인다. 쿠키는 따로 적지 않으면 `diegesis_session={{reader}}`이고, U1과 U2만 `{{admin}}`이다. `GET`이 아닌 요청에는 `Origin: {{origin}}`이 붙어 있다.

**Postman의 스크립트가 확인해 주는 것.** 요청마다 Tests 스크립트가 표의 "기대"를 단언으로 확인한다. 상태 코드, 오류의 `code`와 `detail`의 `field`, `action`, 후보의 순서와 뽑힌 이유, 지정 곡 후보의 제목과 아티스트와 `spotify_track_id`, 임베딩 후보의 곡 ID와 서명된 주소의 모양, `last_position`의 값이 여기에 든다. 그래서 사람은 응답 아래의 Test Results가 모두 통과(PASS)인지를 보면 되고, 본문을 표와 한 줄씩 대조하지 않아도 된다. 실패한 줄이 있으면 그 줄의 이름과 응답의 본문을 "관찰한 값"에 적는다. 스크립트가 확인하지 못하는 것은 받은 주소에서 실제로 음원이 들리는지와 Spotify의 화면과 재생이며, 이것이 아래 체크 항목이다.

**보지 않는 것.** 오류의 `message`와 `reason`의 문구는 보지 않는다. 고른 곡이 장면에 어울리는지도 보지 않는다. 예시 묶음의 벡터는 무작위이므로 어울리지 않는 것이 결함이 아니다(testcase.md의 "이 Epic에서 판정하지 않는 것"). 임베딩 후보의 수와 순서도 표에 적지 않았다. `RECOMMENDATION_TOP_K`를 바꾸지 않았으면 열 개다.

**예시 책의 범위.** 요청은 예시 책 `unsu-joeun-nal`(운수 좋은 날)에 보낸다. 챕터의 문장 범위는 1장 0~68, 2장 69~111, 3장 112~172, 4장 173~203이다. 요청이 쓰는 장면은 아래와 같다.


| 문장 범위             | 장면  | 언급된 곡                                                                 |
| ----------------- | --- | --------------------------------------------------------------------- |
| 1\~11 (1장)        | 있음  | `Gymnopédies: No. 1` (Erik Satie, Spotify 트랙 ID 있음)                   |
| 12\~19 (1장)       | 있음  | 없음                                                                    |
| 32\~41 (1장)       | 있음  | `Clair de lune` (Claude Debussy, Spotify 트랙 ID 있음), `Arirang` (ID 없음) |
| 69\~71 (2장의 첫 문단) | 없음  |                                                                       |


## 위치 알림과 읽은 위치 (TC-6.4.37)

아래 요청을 표의 순서대로 보낸다. 컬렉션 전체를 순서대로 한 번에 돌려도 된다(Run collection). P2와 P4는 P1이 변수에 담은 선곡 ID를 쓰므로 P1보다 먼저 보내지 않는다.


| 번호  | 요청                                                       | 본문                                  | 기대                                                                                                                                                                               |
| --- | -------------------------------------------------------- | ----------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| U1  | `POST /api/admin/bundles` (`samples/unsu-joeun-nal.zip`) | 파일                                  | `200`. `bundle_type`이 `book`이고 `ignored_fields`가 `[]`이다. `spotify_track_id`를 규격의 필드로 읽었다는 뜻이다.                                                                                   |
| U2  | `POST /api/admin/bundles` (`samples/sample-music.zip`)   | 파일                                  | `200`. 곡은 `sample_moonlight_sonata` 하나이고 `segment_count`가 `10`이다.                                                                                                                |
| L1  | `PUT /api/books/unsu-joeun-nal/last-position`            | 2장, 문장 80                           | `204`. 본문이 없다.                                                                                                                                                                   |
| L2  | `GET /api/books/unsu-joeun-nal`                          | 없음                                  | `200`. `last_position`이 `{"chapter_no": 2, "first_sentence_idx": 80}`이고, 챕터의 문장 범위가 위에 적은 값이다.                                                                                   |
| L3  | `PUT /api/books/unsu-joeun-nal/last-position`            | 1장, 문장 69                           | `400` `VALIDATION_ERROR`. `field`는 `first_sentence_idx`다. 문장 69는 2장의 것이다.                                                                                                        |
| L4  | `GET /api/books/unsu-joeun-nal`                          | 없음                                  | `200`. `last_position`이 L2와 같다. 실패한 저장이 값을 바꾸지 않았다.                                                                                                                              |
| P1  | `POST /api/books/unsu-joeun-nal/position`                | 1장, 문장 1\~11, 선곡 ID `null`          | `200` `play`. 맨 앞의 후보가 `designated`이고 제목이 `Gymnopédies: No. 1`, `spotify_track_id`가 `0hZBK2IS2uKdWVwEWXX1vB`다. 그 뒤의 후보는 모두 `embedding`이고 `track.id`가 `sample_moonlight_sonata`다. |
| P2  | 위와 같은 경로                                                 | 1장, 문장 6\~11, 선곡 ID는 P1의 지정 곡 후보의 것 | `200`. 본문이 `{"action": "keep"}`뿐이다. 같은 장면이다.                                                                                                                                     |
| P3  | 위와 같은 경로                                                 | 2장, 문장 69\~71, 선곡 ID `null`         | `200` `keep`. 장면이 없는 범위다.                                                                                                                                                        |
| P4  | 위와 같은 경로                                                 | 1장, 문장 12\~19, 선곡 ID는 P1의 것         | `200` `play`. 다른 장면이다. `designated`인 후보가 없고 모두 `embedding`이다.                                                                                                                    |
| P5  | 위와 같은 경로                                                 | 1장, 문장 32\~41, 선곡 ID `null`         | `200` `play`. `designated`인 후보가 맨 앞에 하나뿐이고 제목이 `Clair de lune`, `spotify_track_id`가 `6Er8Fz6fuZNi5cvwQjv1ya`다. ID가 없는 `Arirang`은 후보가 아니다.                                        |
| E1  | `POST /api/books/no-such-book/position`                  | 1장, 문장 1\~11                        | `404` `NOT_FOUND`                                                                                                                                                                |
| E2  | `POST /api/books/unsu-joeun-nal/position`                | 1장, 문장 60\~69                       | `400` `VALIDATION_ERROR`. `field`는 `last_sentence_idx` 하나다.                                                                                                                      |
| E3  | 위와 같은 경로                                                 | `chapter_no`가 문자열 `"1"`             | `400` `VALIDATION_ERROR`. `field`는 `chapter_no`다.                                                                                                                                |
| E4  | 위와 같은 경로, 쿠키 없음                                          | 1장, 문장 1\~11                        | `401` `NOT_AUTHENTICATED`                                                                                                                                                        |


P1, P4, P5에서 임베딩 후보가 하나도 없으면 서버에 `DEFAULT_EMBEDDING_MODEL=test-random`이 들어갔는지부터 본다.

- [x] U1부터 E4까지 열다섯 요청의 Test Results가 모두 통과다(위치 알림과 읽은 위치, TC-6.4.37).
  - 테스트로 덮을 수 없는 이유: 자동 테스트는 테스트가 만든 4차원 벡터의 책과 곡으로 앱을 프로세스 안에서 부르고, 음원 저장소를 가짜로 바꾼다. compose로 빌드한 서버가 `.env.local`의 모델 이름과 R2의 값으로 실제 예시 묶음에서 후보를 고르고 주소를 서명하는 것은 그 값을 가진 사람이 서버를 띄워야 볼 수 있다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-11
    - P1의 후보 수(`designated`, `embedding`): 11개
    - 실패한 테스트(요청의 번호, 테스트의 이름, 실제 상태 코드와 본문. 없으면 "없음"): 없음.

## 서명된 주소로 음원 듣기 (TC-6.4.37)

P1을 보낸 뒤에 한다. S1은 `GET {{audio_url}}`에 `Range: bytes=0-1023`과 `Origin: {{origin}}`을 붙여 보내며, 쿠키는 붙이지 않는다. 받는 곳은 백엔드가 아니라 R2다. 주소는 한 시간 뒤에 만료되므로, S1이 `403`이면 P1을 다시 보내고 한다.


| 번호  | 주소              | 기대                                                                                                               |
| --- | --------------- | ---------------------------------------------------------------------------------------------------------------- |
| S1  | `{{audio_url}}` | `206`. 응답 헤더의 `Content-Range`가 `bytes 0-1023/`으로 시작하고, `Access-Control-Allow-Origin`이 `http://127.0.0.1:5173`이다. |


Postman이 주소의 쿼리를 다시 인코딩해 S1이 `403`이면, P1의 응답에서 `embedding`인 후보의 `audio_url`을 복사해 아래 명령으로 대신 확인한다. 출력의 첫 줄(상태)과 `content-range`, `access-control-allow-origin` 헤더를 본다.

```bash
curl -s -o /dev/null -D - -H 'Range: bytes=0-1023' -H 'Origin: http://127.0.0.1:5173' '<P1의 audio_url>'
```

그다음 P1의 응답에서 `embedding`인 후보 하나의 `audio_url`을 복사해 브라우저의 주소창에 붙여 넣고 듣는다. 복사한 주소를 이 파일이나 다른 곳에 붙여 두지 않는다.

- [x] S1의 Test Results가 모두 통과이고, 브라우저에서 연 `audio_url`에서 예시 곡(베토벤의 "월광" 소나타 1악장, 피아노)이 들린다(서명된 주소, TC-6.4.37).
  - 테스트로 덮을 수 없는 이유: 서명을 확인하고 음원을 내주는 것은 백엔드가 아니라 실제 R2이며, 자동 테스트는 R2에 요청하지 않는다. 받은 것이 그 곡의 소리인지는 사람이 들어야 안다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-11
    - S1의 `Content-Range`: bytes 0-1023/10741745
    - 들린 곡: 
      ```json
      Piano Sonata No. 14 \"Moonlight\", Op. 27 No. 2: I. Adagio sostenuto
      ```
    - 실패한 테스트(없으면 "없음"): 없음

## Spotify 연결과 지정 곡 재생 (TC-6.9.4)

실제 Spotify 계정으로 한다. 준비 1번의 값과 등록이 모두 되어 있어야 하고, 서버는 위에서 띄운 것을 그대로 쓴다.

**1. 허용 목록.** 로그인할 Google 계정을 허용 목록에 넣는다. SQL은 README의 "허용 목록에 사람 넣고 빼기"에 있다. 이메일을 이 파일에 적지 않는다.

**2. 점검 스크립트.** 프론트엔드의 개발 서버가 5173 포트를 쓰고 있으면 먼저 내린다. 스크립트가 띄우는 대역 서버가 `FRONTEND_URL`의 주소에 떠야 하기 때문이다. 스크립트가 `FRONTEND_URL` 때문에 멈추면 준비 1번의 값을 고치고 서버를 다시 띄운다.

```bash
uv run python scripts/spotify_check.py
```

**3. 브라우저.** `http://127.0.0.1:5173`을 연다. `localhost`로 열지 않는다. 쿠키가 호스트마다 따로이기 때문이다. Google로 로그인한 뒤 화면의 순서대로 아래를 한다. Spotify의 동의 화면에서는 앱을 만든 Premium 계정으로 로그인한다.


| 순서  | 하는 일                                  | 보이면 통과인 것                                                                                                                 |
| --- | ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| 1   | Spotify를 연결한다.                        | Spotify의 동의 화면을 지나 주소가 `/?spotify=connected`로 돌아온다.                                                                       |
| 2   | 아래 SQL로 `spotify_connections`를 본다.    | 행이 하나이고 `token_prefix`가 `gAAAA`다.                                                                                         |
| 3   | 토큰을 받는다.                              | `200`이고 만료 시각이 지금부터 한 시간쯤 뒤다.                                                                                             |
| 4   | 예시 책 묶음의 지정 곡 둘을 차례로 재생한다.            | Web Playback SDK가 재생 기기를 만들고, 두 곡이 처음부터 재생된다. 들리는 곡이 Erik Satie의 `Gymnopédies: No. 1`과 Claude Debussy의 `Clair de lune`이다. |
| 5   | 토큰을 한 번 더 받는다.                        | `200`이고 만료 시각이 한 시간쯤 뒤다.                                                                                                  |
| 6   | 연결을 끊는다.                              | `204`다.                                                                                                                   |
| 7   | 아래 SQL로 `spotify_connections`를 다시 본다. | 행이 없다(`(0 rows)`).                                                                                                        |
| 8   | 토큰을 받는다.                              | `404` `SPOTIFY_NOT_CONNECTED`다.                                                                                           |
| 9   | 연결을 다시 시작해 Spotify의 동의 화면에서 취소한다.     | 주소가 `/?spotify=denied`로 돌아온다. 7번의 SQL로 보면 행이 여전히 없다.                                                                      |


```bash
docker compose exec -T db psql -U diegesis -d diegesis -c \
  "SELECT left(refresh_token_encrypted, 5) AS token_prefix, scope, created_at, updated_at FROM spotify_connections;"
```

관찰한 값에 토큰, 쿠키, 암호문, 이메일을 적지 않는다.

- [x] 순서 1~3대로 Spotify를 연결하면 `/?spotify=connected`로 돌아오고, 행이 하나 생기며, 토큰 요청이 `200`이다(Spotify 연결, TC-6.9.4).
  - 테스트로 덮을 수 없는 이유: Spotify의 동의 화면은 실제 Spotify 계정으로 사람이 로그인해야 지나간다. 자동 테스트는 Spotify에 요청하지 않고 가짜 `SpotifyProvider`로 돈다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-11
    - 돌아온 주소의 쿼리: /?spotify=connected
    - `token_prefix`와 `scope`: prefix: `BQAA-` 개발자도구 Network tab에서 확인. scope: `streaming user-modify-playback-state user-read-email user-read-private` DB의 spotify_connections.scope 값.
    - 3번의 상태 코드와 만료 시각: 상태: 200, 만료 시각(expires_at): `2026-12-11T05:51:44Z`, 받은 때 브라우저의 지금 시각(UTC): `2026-12-11T04:51:44Z`
- [x] 순서 4~5대로 지정 곡 둘이 처음부터 재생되고, 들리는 곡이 `Gymnopédies: No. 1`과 `Clair de lune`이며, 재생한 뒤의 토큰 요청도 `200`이다(지정 곡 재생, TC-6.9.4).
  - 테스트로 덮을 수 없는 이유: Web Playback SDK의 재생은 브라우저와 Premium 계정이 있어야 한다. 백엔드는 Spotify 트랙 ID의 형식만 보므로(ADR-068), 예시 책 묶음에 넣은 두 ID가 그 곡인지는 사람이 들어야 안다.
  - 관찰한 값:
    - 체크한 날짜: 2026-12-11
    - 재생 기기가 만들어졌는가: yes
    - 첫 곡으로 들린 곡: `Gymnopédies: No. 1`
    - 둘째 곡으로 들린 곡: `Clair de lune`
    - 5번의 상태 코드와 만료 시각: 상태: 200, 만료 시각(expires_at): `2026-12-11T05:57:55Z`, 받은 때 브라우저의 지금 시각(UTC): `2026-12-11T04:57:55Z`
- [x] 순서 6~9대로 연결을 끊으면 `204`이고 행이 없으며, 그 뒤의 토큰 요청이 `404` `SPOTIFY_NOT_CONNECTED`이고, 동의 화면에서 취소하면 `/?spotify=denied`로 돌아온다(연결 끊기와 취소, TC-6.9.4).
  - 테스트로 덮을 수 없는 이유: 위와 같다. 실제 계정으로 만든 연결을 끊는 것과 Spotify의 동의 화면에서 취소하는 것은 사람이 브라우저에서 해야 한다.
  - 관찰한 값:
    - 체크한 날짜: yes
    - 6번과 8번의 상태 코드: 6번: 204. 8번: 404 SPOTIFY_NOT_CONNECTED
    - 9번에서 돌아온 주소의 쿼리: `/?spotify=denied`

## 점검을 끝낸 뒤

점검 스크립트를 끝내고 서버를 내린다. 데이터베이스의 데이터는 남는다. 데이터까지 지우려면 `docker compose down -v`를 쓴다. 이 명령은 이 worktree의 데이터베이스만 지우며, R2의 음원은 그대로다.

```bash
docker compose down
```

Spotify 연결을 쓰지 않는 로컬 개발로 돌아가려면 `.env.local`의 `FRONTEND_URL`을 `http://localhost:5173`으로 되돌린다(CONFIGURATION.md 3.7절).

통과하지 못한 것이 있으면 그 항목을 체크하지 않고, "관찰한 값"에 적은 뒤 원인을 고친다. 코드를 고치면 다음 실행에서 리뷰가 다시 뜬다.

다섯 항목을 모두 체크했으면 `scripts/harness-run.sh 6-position`을 다시 돌린다. 마지막 리뷰 뒤로 `phases/` 밖의 코드가 바뀌지 않았으면 리뷰를 다시 띄우지 않고 종료 코드 0으로 끝난다.
