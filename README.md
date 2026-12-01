# Diegesis BE

소설의 분위기에 맞는 음악을 재생해 주는 전자책 플랫폼 Diegesis의 백엔드입니다. 프론트엔드와 AI 파이프라인은 [FE](https://github.com/diegesis-labs/FE), [AI](https://github.com/diegesis-labs/AI) 레포에 있습니다. 문서의 목록은 [CLAUDE.md](CLAUDE.md)에 있습니다.

## 로컬에서 서버 띄우기

Docker Desktop을 켜 두고, 레포의 최상위 폴더에서 실행합니다.

1. `.env.local`을 만들고 `GOOGLE_CLIENT_ID`와 `GOOGLE_CLIENT_SECRET`을 채웁니다. Google 로그인을 쓰지 않으면 건너뛰고, 2번에서 `--env-file .env.local`을 뺍니다.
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

### 예시 묶음 만들고 올리기

프론트엔드 레포의 견본 본문으로 예시 책 묶음을 만들어 올립니다. 묶음의 벡터는 `test-random` 모델의 무작위 값입니다([DECISIONS.md](docs/DECISIONS.md)의 D-58).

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

### 예시 책 지우기

예시 책 세 권과 `test-random` 모델은 실사용 테스트 전에 지웁니다([DECISIONS.md](docs/DECISIONS.md)의 D-58). 데이터베이스에 접속해 `BEGIN`부터 `COMMIT`까지 한 번에 실행합니다. 운영에서는 [운영의 허용 목록](#운영의-허용-목록)의 1, 2번처럼 Neon 콘솔의 SQL Editor에서 실행합니다.

```sql
-- 책을 지우면 그 책의 버전, 챕터, 장면, 장면의 벡터가 함께 지워집니다(ADR-047).
-- test-random은 그 벡터를 가진 책이 없어야 지워지므로, 책을 먼저 지웁니다.
BEGIN;
DELETE FROM books WHERE id IN ('unsu-joeun-nal', 'bombom', 'memilkkot');
DELETE FROM embedding_models WHERE name = 'test-random';
COMMIT;
```

`test-random`의 벡터를 가진 다른 책이 남아 있으면 모델을 지우는 문장이 실패하고, 아무것도 지워지지 않습니다.

### 알아 둘 것

- 서버는 `.env.local`에서 `FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`만 받습니다([CONFIGURATION.md](docs/CONFIGURATION.md#2-처음-시작할-때) 2절).
- 이미지는 compose로만 빌드합니다. `docker build`는 쓰지 않습니다([DEVELOPMENT.md](docs/DEVELOPMENT.md#1-개발-환경-준비) 1절).
- 로그아웃처럼 상태를 바꾸는 요청은 [http://localhost:8080/api/docs](http://localhost:8080/api/docs) 에서 보내면 `403 ORIGIN_MISMATCH`로 거절됩니다. 프론트엔드 개발 서버의 [http://localhost:5173/api/docs](http://localhost:5173/api/docs) 에서 보냅니다.

## 운영

- 백엔드 서버: 는 Cloud Run 서비스 `diegesis-be`(GCP 프로젝트 `diegesis-front`, asia-southeast1) 
- 데이터베이스: Neon. 

코드가 `main`에 병합되면 CI가 DB migration 후 최신 코드를 서비스에 반영합니다. 

### 운영의 환경변수 값을 바꾸기

1. `.env.prod`를 고칩니다. 형식은 [CONFIGURATION.md](docs/CONFIGURATION.md#42-envprod-파일의-예시) 4.2절에 있습니다.
2. 반영합니다.
   ```bash
    uv run python -m scripts.prod_env
   ```
3. `FRONTEND_URL`을 바꿨으면 Google 콘솔에서 승인된 리디렉션 URI도 바꿔야 합니다([INFRA.md](docs/INFRA.md#35-google-로그인-설정) 3.5절).

### 운영의 허용 목록

1. [Neon 콘솔](https://console.neon.tech)에서 `diegesis` 프로젝트의 SQL Editor를 엽니다.
2. 운영의 `DATABASE_URL`이 가리키는 브랜치와 데이터베이스를 고릅니다.
3. [허용 목록에 사람 넣고 빼기](#허용-목록에-사람-넣고-빼기)의 SQL을 실행합니다. 사람을 뺄 때에는 `BEGIN`부터 `COMMIT`까지 한 번에 실행합니다.