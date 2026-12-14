# Diegesis BE

소설의 분위기에 맞는 음악을 재생해 주는 전자책 플랫폼 Diegesis의 백엔드입니다. 프론트엔드와 AI 파이프라인은 [FE](https://github.com/diegesis-labs/FE), [AI](https://github.com/diegesis-labs/AI) 레포에 있습니다. 문서의 목록은 [CLAUDE.md](CLAUDE.md)에 있습니다.

## 로컬에서 서버 띄우기

Docker Desktop을 켜 두고, 레포의 최상위 폴더에서 실행합니다.

1. `.env.local`을 만들고 `GOOGLE_CLIENT_ID`와 `GOOGLE_CLIENT_SECRET`을 채웁니다. 음원 기능을 쓰려면 [R2의 네 값](#로컬에서-음원-기능-쓰기)도 채웁니다. Google 로그인과 음원 기능을 쓰지 않으면 건너뛰고, 2번에서 `--env-file .env.local`을 뺍니다.
   ```bash
    cp .env.example .env.local
   ```
2. 데이터베이스, 마이그레이션, 서버를 띄웁니다. 코드나 `.env.local`을 바꾼 뒤에도 이 명령으로 다시 띄웁니다.
   ```bash
    docker compose --env-file .env.local up --build -d --wait
   ```
3. 브라우저에서 확인합니다.
   
   | 주소                                                                   | 보이는 것             |
   | -------------------------------------------------------------------- | ----------------- |
   | [http://localhost:8080/api/health](http://localhost:8080/api/health) | `{"status":"ok"}` |
   | [http://localhost:8080/api/docs](http://localhost:8080/api/docs)     | API 문서            |
   

```bash
docker compose ps -a                # 상태를 봅니다. migrate는 Exited (0)이면 정상입니다.
docker compose logs --tail 50 api   # 서버의 로그를 봅니다.
docker compose logs migrate         # 마이그레이션의 로그를 봅니다. 서버가 뜨지 않으면 먼저 봅니다.
docker compose down                 # 내립니다. 데이터는 남습니다.
```

### 데이터베이스의 데이터

```bash
docker compose down -v   # 내리고 데이터까지 지웁니다. 되돌릴 수 없습니다.
```

### 포트가 이미 쓰이고 있을 때

서버(8080)와 데이터베이스(5432)의 포트를 바꿔 띄웁니다. 확인하는 주소의 포트도 바꿉니다.

```bash
# macOS의 터미널
API_PORT=8081 DB_PORT=5433 docker compose --env-file .env.local up --build -d --wait
```

```powershell
# Windows의 PowerShell
$env:API_PORT="8081"; $env:DB_PORT="5433"; docker compose --env-file .env.local up --build -d --wait
```

### 로컬에서 음원 기능 쓰기

음악 묶음의 적재(음원이 있는지 확인)와 관리자의 곡 조회(서명된 음원 주소)는 Cloudflare R2의 음원 버킷을 씁니다. 로컬에서 띄운 서버가 읽는 버킷과 쓰는 토큰은 [INFRA.md](docs/INFRA.md#33-음원-저장소cloudflare-r2) 3.3절에 있습니다.

1. 백엔드 담당자에게 값을 받아 `.env.local`에 `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`를 넣습니다. 값의 뜻은 [CONFIGURATION.md](docs/CONFIGURATION.md#35-음원-저장소) 3.5절에 있습니다.
2. `--env-file .env.local`을 붙여 다시 띄웁니다. compose가 이 파일에서 서버에 넘기는 값은 [CONFIGURATION.md](docs/CONFIGURATION.md#2-처음-시작할-때) 2절에 있습니다.
   ```bash
    docker compose --env-file .env.local up --build -d --wait
   ```

네 값 가운데 하나라도 비어 있을 때 서버가 어떻게 동작하는지는 [CONFIGURATION.md](docs/CONFIGURATION.md#35-음원-저장소) 3.5절에 있습니다.

### 로컬에서 위치 알림 쓰기

로컬에서 띄운 서버에 위치 알림을 보내 후보 곡을 받아 보려면 아래 순서로 준비합니다. 요청과 응답의 형식은 [API.md 4.7절](docs/API.md#47-위치-알림)에 있습니다.

1. [로컬에서 음원 기능 쓰기](#로컬에서-음원-기능-쓰기)의 1번처럼 `.env.local`에 R2의 네 값을 넣습니다.
2. `.env.local`의 `DEFAULT_EMBEDDING_MODEL`을 `test-random`으로 둡니다. 예시 묶음만 적재한 환경에서 이 값을 쓰는 이유와, 등록되지 않은 모델이거나 그 모델의 벡터가 없을 때의 동작은 [CONFIGURATION.md](docs/CONFIGURATION.md#34-선곡) 3.4절에 있습니다.
   ```dotenv
   DEFAULT_EMBEDDING_MODEL=test-random
   ```
3. `--env-file .env.local`을 붙여 다시 띄웁니다.
   ```bash
    docker compose --env-file .env.local up --build -d --wait
   ```
4. 예시 책 묶음과 예시 음악 묶음을 만들어 올립니다. 방법은 [예시 묶음 만들고 올리기](#예시-묶음-만들고-올리기)에 있습니다. 책과 음악을 둘 다 올려야 벡터 검색으로 찾는 후보가 나옵니다.

실사용 테스트 전에는 [예시 책과 예시 음악 지우기](#예시-책과-예시-음악-지우기)로 예시를 지웁니다.

### 로컬에서 Spotify 연결 쓰기

지정 곡을 Spotify로 재생하려면 사용자가 자기 Spotify 계정을 연결해야 합니다. 로컬에서 띄운 서버로 Spotify 연결을 쓰려면 아래 순서로 준비합니다. 연결의 경로와 요청과 응답은 [API.md 4.13절](docs/API.md#413-spotify-연결)에 있습니다.

1. `.env.local`의 `FRONTEND_URL`을 `http://127.0.0.1:5173`으로 두고, 브라우저에서도 그 주소로 엽니다. `localhost`로 열지 않습니다. 이 주소를 쓰는 이유는 [CONFIGURATION.md](docs/CONFIGURATION.md#37-spotify-연결) 3.7절에, 이 주소에서도 Google 로그인과 음원 재생이 되도록 함께 등록해 둘 것은 [INFRA.md](docs/INFRA.md#310-spotify-연결-설정) 3.10절에 있습니다.
   ```dotenv
   FRONTEND_URL=http://127.0.0.1:5173
   ```
2. `.env.local`에 `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_TOKEN_ENCRYPTION_KEY`를 넣습니다. Client ID와 secret은 백엔드 담당자에게 받습니다. 암호화 키를 만드는 명령과 세 값의 뜻은 [CONFIGURATION.md](docs/CONFIGURATION.md#37-spotify-연결) 3.7절에 있습니다.
3. `--env-file .env.local`을 붙여 다시 띄웁니다.
   ```bash
    docker compose --env-file .env.local up --build -d --wait
   ```
4. 점검 스크립트를 실행합니다. 스크립트는 프론트엔드를 대신하는 화면을 `FRONTEND_URL`의 주소에 띄우므로, 프론트엔드의 개발 서버가 그 포트를 쓰고 있으면 먼저 내립니다.
   ```bash
   uv run python scripts/spotify_check.py
   ```
5. 브라우저에서 `http://127.0.0.1:5173`을 열고, 화면의 순서대로 로그인, Spotify 연결, 토큰 받기, 재생 기기 만들기, 지정 곡 재생, 연결 끊기를 합니다. 끝낼 때에는 스크립트를 실행한 터미널에서 Ctrl+C를 누릅니다.

- `FRONTEND_URL`이 `http://127.0.0.1:포트`의 꼴이 아니면, 스크립트는 화면을 띄우지 않고 고치는 방법을 알린 뒤 멈춥니다.
- 재생까지 보려면 허용 목록에 있는 Google 계정과, 앱에 등록된 Premium인 Spotify 계정이 필요합니다. 허용 목록은 [허용 목록에 사람 넣고 빼기](#허용-목록에-사람-넣고-빼기)에서 넣고, Spotify 계정의 등록은 [INFRA.md](docs/INFRA.md#310-spotify-연결-설정) 3.10절에 있습니다.

세 값 가운데 하나라도 비어 있을 때 서버가 어떻게 동작하는지는 [CONFIGURATION.md](docs/CONFIGURATION.md#37-spotify-연결) 3.7절에 있습니다. Spotify 연결을 쓰지 않을 때에는 `FRONTEND_URL`을 `http://localhost:5173`으로 되돌립니다.

### 허용 목록에 사람 넣고 빼기

로그인은 허용 목록에 있는 사람만 할 수 있습니다. 데이터베이스에 접속해 아래 SQL을 실행하고, `\q`로 나옵니다. 바꾼 내용은 다음 요청부터 적용됩니다.

```bash
docker compose exec db psql -U diegesis -d diegesis
```

```sql
-- 한 사람을 넣습니다. 이미 있으면 역할만 바꿉니다. 역할은 user나 admin입니다.
INSERT INTO allowed_emails (email, role)
VALUES (lower('reader@example.com'), 'user')
ON CONFLICT (email) DO UPDATE SET role = EXCLUDED.role;

-- 여러 사람을 넣습니다. 이미 있는 사람은 건너뜁니다.
INSERT INTO allowed_emails (email, role)
VALUES (lower('tester1@example.com'), 'user'),
       (lower('tester2@example.com'), 'user')
ON CONFLICT (email) DO NOTHING;

-- 역할을 바꿉니다.
UPDATE allowed_emails SET role = 'admin' WHERE email = lower('reader@example.com');

-- 한 사람을 뺍니다. 그 사람의 로그인 상태도 함께 지웁니다.
BEGIN;
DELETE FROM login_sessions
WHERE user_id IN (SELECT id FROM users WHERE email = lower('reader@example.com'));
DELETE FROM allowed_emails WHERE email = lower('reader@example.com');
COMMIT;

-- 허용 목록을 봅니다.
SELECT email, role, created_at FROM allowed_emails ORDER BY created_at;
```

뺐다가 다시 넣은 사람은 다시 로그인해야 합니다.

### 임베딩 모델 넣고 빼기

백엔드는 `embedding_models`에 있는 임베딩 모델의 벡터만 받습니다. 모델은 관리 API 없이 SQL로 넣고 뺍니다([ADR-043](docs/ADR.md#adr-043-임베딩-모델의-허용-목록)). [허용 목록](#허용-목록에-사람-넣고-빼기)과 같이 데이터베이스에 접속해 실행하며, 바꾼 내용은 서버를 다시 띄우지 않아도 다음 적재부터 적용됩니다.

```sql
-- 모델 하나를 넣습니다. dim은 그 모델이 만드는 벡터의 차원입니다.
INSERT INTO embedding_models (name, dim) VALUES ('example-model', 768);
```

```sql
-- 모델 하나를 뺍니다.
DELETE FROM embedding_models WHERE name = 'example-model';
```

```sql
-- 모델의 목록을 봅니다.
SELECT name, dim, created_at FROM embedding_models ORDER BY name;
```

- 이름은 묶음의 `manifest.json`에 적는 글자와 대소문자까지 같아야 합니다.
- 그 모델의 벡터를 가진 책이나 곡이 남아 있으면 빼는 문장이 실패합니다.

### 곡을 검색에서 빼고 되돌리기

저작권 같은 문제가 생긴 곡은 SQL로 검색에서 뺍니다([DECISIONS.md](docs/DECISIONS.md)의 D-62). 검색에서 뺀 곡은 최신 버전의 구간이 있어도 검색에 쓰이지 않습니다. [허용 목록](#허용-목록에-사람-넣고-빼기)과 같이 데이터베이스에 접속해 실행하며, 운영에서는 [운영의 허용 목록](#운영의-허용-목록)의 1, 2번처럼 Neon 콘솔의 SQL Editor에서 실행합니다. 예로 든 `track_0001100`은 그 곡의 ID로 바꿉니다.

```sql
-- 곡 하나를 검색에서 뺍니다. 곡의 버전과 구간은 그대로 남습니다.
UPDATE tracks SET is_excluded = true WHERE id = 'track_0001100';
```

```sql
-- 뺀 곡을 되돌립니다.
UPDATE tracks SET is_excluded = false WHERE id = 'track_0001100';
```

- 뺀 곡은 같은 곡 ID로 다시 올려도 뺀 채로 남습니다. 묶음의 적재는 이 값을 바꾸지 않습니다.
- 뺀 곡도 관리자의 곡 조회([API.md 4.12절](docs/API.md#412-관리자-적재된-음악-조회))에 계속 보이며, `is_excluded`가 `true`로 나옵니다.

### 곡 지우기

지운 곡은 되돌릴 수 없습니다. 검색에서만 빼려면 [곡을 검색에서 빼고 되돌리기](#곡을-검색에서-빼고-되돌리기)를 씁니다([DECISIONS.md](docs/DECISIONS.md)의 D-62). SQL을 실행하는 곳은 그 절과 같습니다.

```sql
-- 곡을 지우면 그 곡의 버전, 구간, 구간의 벡터가 함께 지워집니다(ADR-060).
DELETE FROM tracks WHERE id = 'track_0001100';
```

선곡 기록(`recommendations`)이 가리키는 곡은 지워지지 않습니다. 지우는 문장이 외래 키 위반으로 실패하고 아무것도 지워지지 않으므로, 그런 곡은 지우지 않고 [곡을 검색에서 빼고 되돌리기](#곡을-검색에서-빼고-되돌리기)로 뺍니다([ADR-071](docs/ADR.md#adr-071-읽기-상태와-선곡-기록-테이블의-제약)).

저장소의 음원 파일은 SQL로 지워지지 않으므로, 곡을 지운 뒤에 버킷에서 따로 지웁니다. 지울 음원의 키는 곡을 지우기 전에 관리자의 곡 조회(`GET /api/admin/tracks/{track_id}`)의 `storage_key`로 확인해 둡니다. 백엔드의 토큰은 읽기 전용이므로, 음악팀용 토큰으로 `rclone`을 쓰거나 Cloudflare 콘솔의 R2 화면에서 그 파일을 지웁니다([INFRA.md](docs/INFRA.md#33-음원-저장소cloudflare-r2) 3.3절).

```bash
# r2는 음악팀용 토큰으로 만든 rclone의 원격 저장소 이름입니다. 파일 하나만 지웁니다.
rclone deletefile r2:diegesis-music/audio/track_0001100.mp3
```

### 예시 묶음 만들고 올리기

실제 묶음이 오기 전에 쓰는 예시 책 묶음과 예시 음악 묶음을 만들어 올립니다. 두 묶음의 벡터는 `test-random` 모델의 무작위 값입니다([DECISIONS.md](docs/DECISIONS.md)의 D-58, D-65).

#### 예시 책 묶음

프론트엔드 레포의 견본 본문으로 예시 책 묶음을 만듭니다.

1. 견본 본문 파일을 `samples/books.json`으로 받습니다. `samples/`는 git에 올리지 않습니다.
   ```bash
   mkdir -p samples
   gh api repos/diegesis-labs/FE/contents/src/app/mocks/fixtures/books.json \
     -H 'Accept: application/vnd.github.raw' > samples/books.json
   ```
2. 묶음을 만듭니다. 책마다 `samples/<책 ID>.zip`이 만들어집니다. 다른 파일이나 폴더를 쓰려면 `--input`과 `--output-dir`을 붙입니다.
   ```bash
   uv run python -m scripts.make_sample_bundles
   ```
3. 관리자(`admin`) 계정으로 올립니다. 계정의 역할은 [허용 목록](#허용-목록에-사람-넣고-빼기)에서 바꿉니다. 프론트엔드의 관리자 화면에서 zip을 올리거나, `curl`로 올립니다. 쿠키의 값은 그 계정으로 로그인한 브라우저의 개발자 도구(Application → Cookies)에서 `diegesis_session`의 값을 복사합니다.
   ```bash
   curl -sS -w '\n걸린 시간: %{time_total}초\n' \
     -H 'Origin: http://localhost:5173' \
     -b 'diegesis_session=<diegesis_session 쿠키 값>' \
     -F 'file=@samples/unsu-joeun-nal.zip' \
     http://localhost:8080/api/admin/bundles
   ```
   - `Origin`은 그 서버의 `FRONTEND_URL`과 같아야 합니다([API.md 2.4절](docs/API.md#24-상태를-바꾸는-요청의-출처-확인)). 운영에 올릴 때에는 주소를 `<백엔드 주소>/api/admin/bundles`로, `Origin`을 운영의 `FRONTEND_URL`로 바꿉니다.
   - 다른 책은 `file=@` 뒤의 파일만 바꿔 올립니다.

성공하면 책의 ID와 `version_no`가 응답으로 옵니다([API.md 4.9절](docs/API.md#49-관리자-산출물-묶음-적재)). 같은 묶음을 다시 올리면 `version_no`가 1 커집니다.

운영에 올릴 때에는 묶음마다 걸린 시간을 재서 [INFRA.md](docs/INFRA.md#31-백엔드를-gcp의-어느-서비스에-올릴-것인가)의 "요청 시간 제한" 항목에 적습니다.

#### 예시 음악 묶음

예시 음악 묶음에는 곡 하나(`sample_moonlight_sonata`)가 들어 있습니다.

1. 버킷에 `audio/sample_moonlight_sonata.mp3`가 있어야 올라갑니다. 음원은 묶음에 들어 있지 않으며, 백엔드 담당자가 버킷에 올려 두었습니다. Cloudflare 콘솔의 R2 화면에서 확인할 수 있습니다. 음원이 없으면 올릴 때 `422`(`BUNDLE_INVALID`)가 나고 아무것도 적재되지 않습니다.
2. 묶음을 만듭니다. `samples/sample-music.zip`이 만들어집니다. 다른 경로에 만들려면 `--out`을 붙입니다.
   ```bash
   uv run python -m scripts.make_sample_music_bundle
   ```
3. 예시 책 묶음과 같은 경로(`POST /api/admin/bundles`)에 같은 방법으로 올립니다. 로컬의 서버에 올리려면 서버에 [R2의 네 값](#로컬에서-음원-기능-쓰기)이 있어야 합니다.
   ```bash
   curl -sS -w '\n걸린 시간: %{time_total}초\n' \
     -H 'Origin: http://localhost:5173' \
     -b 'diegesis_session=<diegesis_session 쿠키 값>' \
     -F 'file=@samples/sample-music.zip' \
     http://localhost:8080/api/admin/bundles
   ```

성공하면 곡의 ID와 `version_no`가 응답으로 옵니다([API.md 4.9절](docs/API.md#49-관리자-산출물-묶음-적재)). 적재된 곡과 서명된 음원 주소는 관리자의 곡 조회([API.md 4.12절](docs/API.md#412-관리자-적재된-음악-조회))로 봅니다.

### 예시 책과 예시 음악 지우기

예시 책 세 권, 예시 곡, `test-random` 모델은 실사용 테스트 전에 지웁니다([DECISIONS.md](docs/DECISIONS.md)의 D-58, D-65). 데이터베이스에 접속해 `BEGIN`부터 `COMMIT`까지 한 번에 실행합니다. 운영에서는 [운영의 허용 목록](#운영의-허용-목록)의 1, 2번처럼 Neon 콘솔의 SQL Editor에서 실행합니다.

```sql
-- 선곡 기록이 가리키는 장면, 곡, 모델은 지워지지 않으므로(ADR-071),
-- 예시 책의 장면(옛 버전 포함), 예시 곡, test-random을 가리키는 선곡 기록을 조건마다 먼저 지웁니다.
-- 책을 지우면 그 책의 버전, 챕터, 장면, 장면의 벡터가 함께 지워지고(ADR-047),
-- 곡을 지우면 그 곡의 버전, 구간, 구간의 벡터가 함께 지워집니다(ADR-060).
-- test-random은 그 벡터를 가진 책과 곡이 없어야 지워지므로, 책과 곡을 먼저 지웁니다.
BEGIN;
DELETE FROM recommendations
WHERE scene_id IN (SELECT s.id FROM scenes s
                   JOIN book_versions v ON v.id = s.book_version_id
                   WHERE v.book_id IN ('unsu-joeun-nal', 'bombom', 'memilkkot'));
DELETE FROM recommendations WHERE track_id = 'sample_moonlight_sonata';
DELETE FROM recommendations
WHERE embedding_model_id = (SELECT id FROM embedding_models WHERE name = 'test-random');
DELETE FROM books WHERE id IN ('unsu-joeun-nal', 'bombom', 'memilkkot');
DELETE FROM tracks WHERE id = 'sample_moonlight_sonata';
DELETE FROM embedding_models WHERE name = 'test-random';
COMMIT;
```

선곡 기록은 예시 책의 장면, 예시 곡, `test-random` 가운데 하나라도 가리키는 것만 지워지고, 그 밖의 기록은 남습니다. 사용자와 읽은 위치는 지우지 않습니다.

지워지는 선곡 기록에 달린 반응(`playback_events`)도 함께 지워지고, 예시 곡의 좋아요(`likes`)와 예시 곡의 구간에 누른 싫어요(`dislikes`)도 함께 지워집니다. 지정 곡(Spotify 곡)의 좋아요와 싫어요는 책이나 곡을 가리키지 않으므로 남습니다([ADR-077](docs/ADR.md#adr-077-반응-기록의-계약과-테이블)).

`test-random`의 벡터를 가진 다른 책이나 곡이 남아 있으면 모델을 지우는 문장이 실패하고, 아무것도 지워지지 않습니다.

예시 곡의 음원 파일(`audio/sample_moonlight_sonata.mp3`)은 SQL로 지워지지 않으므로, [곡 지우기](#곡-지우기)의 방법으로 버킷에서 지웁니다.

### 저장된 Spotify 연결 지우기

실사용 테스트가 끝나면 저장된 Spotify 연결을 모두 지웁니다([INFRA.md](docs/INFRA.md#310-spotify-연결-설정) 3.10절, [DECISIONS.md](docs/DECISIONS.md)의 D-69). [허용 목록](#허용-목록에-사람-넣고-빼기)과 같이 데이터베이스에 접속해 `BEGIN`부터 `COMMIT`까지 한 번에 실행합니다. 운영에서는 [운영의 허용 목록](#운영의-허용-목록)의 1, 2번처럼 Neon 콘솔의 SQL Editor에서 실행합니다.

```sql
-- 모든 사용자의 Spotify 연결(암호화한 refresh token과 동의한 권한)을 지웁니다.
BEGIN;
DELETE FROM spotify_connections;
COMMIT;
```

사용자, 선곡 기록, 읽은 위치는 지워지지 않습니다. 지운 뒤에도 사용자는 Spotify를 다시 연결할 수 있습니다. 사용자는 그 전에도 화면에서 연결을 스스로 끊을 수 있습니다.

### 알아 둘 것

- 서버는 `.env.local`의 값 가운데 일부만 받습니다. 어느 값인지는 [CONFIGURATION.md](docs/CONFIGURATION.md#2-처음-시작할-때) 2절에 있습니다.
- 이미지는 compose로만 빌드합니다. `docker build`는 쓰지 않습니다([DEVELOPMENT.md](docs/DEVELOPMENT.md#1-개발-환경-준비) 1절).
- 로그아웃처럼 상태를 바꾸는 요청은 [http://localhost:8080/api/docs](http://localhost:8080/api/docs) 에서 보내면 `403 ORIGIN_MISMATCH`로 거절됩니다. 프론트엔드 개발 서버의 [http://localhost:5173/api/docs](http://localhost:5173/api/docs) 에서 보냅니다.

## 운영

- 백엔드 서버: 는 Cloud Run 서비스 `diegesis-be`(GCP 프로젝트 `diegesis-front`, asia-southeast1) 
- 데이터베이스: Neon. 

코드가 `main`에 병합되면 CI가 DB migration 후 최신 코드를 서비스에 반영합니다. 

### 운영의 환경변수 값을 바꾸기

1. `.env.prod`를 고칩니다. 형식과 반드시 있어야 하는 값은 [CONFIGURATION.md](docs/CONFIGURATION.md#42-envprod-파일의-예시) 4.2절에 있습니다.
2. 반영합니다.
   ```bash
    uv run python -m scripts.prod_env
   ```
3. `FRONTEND_URL`을 바꿨으면 Google 콘솔에서 승인된 리디렉션 URI도 바꿔야 합니다([INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절).

### 운영의 허용 목록

1. [Neon 콘솔](https://console.neon.tech)에서 `diegesis` 프로젝트의 SQL Editor를 엽니다.
2. 운영의 `DATABASE_URL`이 가리키는 브랜치와 데이터베이스를 고릅니다.
3. [허용 목록에 사람 넣고 빼기](#허용-목록에-사람-넣고-빼기)의 SQL을 실행합니다. 사람을 뺄 때에는 `BEGIN`부터 `COMMIT`까지 한 번에 실행합니다.