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